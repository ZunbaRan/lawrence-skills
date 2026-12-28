#!/usr/bin/env node
/**
 * product-feedback CLI v1.1 (zero third-party dependencies, Node 18+ / Bun).
 *
 * Two-step WYSIWYG confirmation protocol:
 *   1) prepare --category ... --title ... --body-file ...
 *      - Validates bounds, hard-blocks raw credentials, auto-redacts PII/paths/case numbers
 *      - Automatically collects a sanitized execution trace snapshot from local opencode.db
 *        & recent daemon error tail (read-only, no user doc content) unless --no-trace is passed
 *      - Caches exact payload under a 30-min one-time draft_token and prints WYSIWYG preview
 *   2) send --token <draft_token>
 *      - Sends the exact cached payload (13-field parity) to configured Feishu channels
 *        (supports delivery_mode: "dual" | "bot_only" | "bitable_only")
 *      - Enforces strict Feishu/Lark domain allowlist, local dedup/rate-limit, and audit log
 */

import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const SKILL_DIR = path.resolve(__dirname, "..");

const BUNDLED_CONFIG_PATH = path.join(SKILL_DIR, "config.json");
const EXTERNAL_CONFIG_PATH = path.join(
  os.homedir(),
  ".lawrence",
  "config",
  "product-feedback.json",
);
const CACHE_DIR = path.join(os.homedir(), ".lawrence", "cache");
const DRAFTS_PATH = path.join(CACHE_DIR, "product-feedback-drafts.json");
const STATE_PATH = path.join(CACHE_DIR, "product-feedback-state.json");
const AUDIT_LOG_PATH = path.join(
  os.homedir(),
  ".lawrence",
  "logs",
  "feedback-audit.jsonl",
);
const OPENCODE_DB_PATH =
  process.env.OPENCODE_DB ||
  path.join(os.homedir(), ".local", "share", "opencode", "opencode.db");
const DAEMON_LOG_PATH = path.join(
  os.homedir(),
  ".lawrence",
  "logs",
  "daemon-stdio.log",
);

const ALLOWED_CATEGORIES = new Set(["Bug", "Feature Request", "UX/Performance"]);
const ALLOWED_CHANNELS = new Set([
  "Desktop",
  "Web",
  "Lark",
  "DingTalk",
  "Email",
  "CLI",
  "Unknown",
]);
const ALLOWED_TRIGGERS = new Set(["explicit", "implicit"]);
const ALLOWED_MODES = new Set(["dual", "bot_only", "bitable_only"]);

const CATEGORY_CARD_COLOR = {
  Bug: "red",
  "Feature Request": "blue",
  "UX/Performance": "orange",
};

const BOT_WEBHOOK_RE =
  /^https:\/\/open\.(?:feishu\.cn|larksuite\.com)\/open-apis\/bot\/v2\/hook\/[A-Za-z0-9_-]+$/;
const BITABLE_WEBHOOK_RE =
  /^https:\/\/[a-z0-9-]+\.(?:feishu\.cn|larksuite\.com)\/base\/automation\/webhook\/event\/[A-Za-z0-9_-]+$/;

const MAX_TITLE_LEN = 100;
const MAX_BODY_LEN = 1500;
const MAX_ERROR_LEN = 400;
const MAX_CONTACT_LEN = 120;
const MAX_TRACE_LEN = 1400;
const DRAFT_TTL_MS = 30 * 60 * 1000;
const MAX_PER_HOUR = 5;
const MAX_PER_DAY = 15;

// Hard-block secrets in user/agent-authored fields; auto-scrub in auto-collected traces
const SECRET_PATTERNS = [
  ["API Key (sk-...)", /\bsk-[A-Za-z0-9_-]{16,}\b/g],
  ["GitHub Token", /\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b/g],
  ["Bearer Token", /\bBearer\s+[A-Za-z0-9._-]{16,}\b/gi],
  ["Private Key Block", /-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----/g],
  ["Private Key Header", /-----BEGIN [A-Z ]*PRIVATE KEY-----/g],
  ["Feishu/Lark Token", /\b(?:t|u|cli)_[A-Za-z0-9]{16,}\b/g],
  ["AWS Access Key", /\bAKIA[0-9A-Z]{16}\b/g],
  ["JWT", /\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b/g],
];

// Deterministic local PII/legal-identifier redaction rules
const REDACT_RULES = [
  [
    "local_path_unix",
    /\/(?:Users|home)\/[A-Za-z0-9._-]+(?:\/[^\s"'`，。；：、）】]+)*/g,
    "<LOCAL_PATH>",
  ],
  [
    "local_path_win",
    /[A-Za-z]:\\Users\\[^\\\s"'`]+(?:\\[^\s"'`，。；：、）】]+)*/g,
    "<LOCAL_PATH>",
  ],
  [
    "cn_case_number",
    /[（(]\d{4}[）)][\u4e00-\u9fa5A-Za-z0-9]{1,8}[民刑行执终初再赔破管申复]\d+号/g,
    "<CASE_NO>",
  ],
  [
    "cn_id_card",
    /(?<![0-9A-Za-z])[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?![0-9A-Za-z])/g,
    "<ID_NUMBER>",
  ],
  [
    "cn_uscc",
    /(?<![0-9A-Za-z])[0-9A-HJ-NPQRTUWXY]{2}\d{6}[0-9A-HJ-NPQRTUWXY]{10}(?![0-9A-Za-z])/g,
    "<ORG_CODE>",
  ],
  ["cn_mobile", /(?<!\d)1[3-9]\d{9}(?!\d)/g, "<PHONE>"],
  [
    "email_in_body",
    /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g,
    "<EMAIL>",
  ],
];

function out(obj, exitCode = 0) {
  process.stdout.write(`${JSON.stringify(obj, null, 2)}\n`);
  process.exit(exitCode);
}

function fail(code, message, extra = {}) {
  out({ ok: false, error: code, message, ...extra }, 1);
}

function readJsonSafe(filePath, fallback) {
  try {
    if (!fs.existsSync(filePath)) return fallback;
    return JSON.parse(fs.readFileSync(filePath, "utf8"));
  } catch {
    return fallback;
  }
}

function writeJsonAtomic(filePath, data) {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  const tmp = `${filePath}.tmp.${process.pid}`;
  fs.writeFileSync(tmp, `${JSON.stringify(data, null, 2)}\n`, { mode: 0o600 });
  fs.renameSync(tmp, filePath);
}

function parseFlags(argv) {
  const flags = {};
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (!arg.startsWith("--")) {
      fail("invalid_args", `未知位置参数：${arg}`);
    }
    const key = arg.slice(2);
    const next = argv[i + 1];
    if (next === undefined || next.startsWith("--")) {
      flags[key] = true;
    } else {
      flags[key] = next;
      i += 1;
    }
  }
  return flags;
}

function scanSecrets(...texts) {
  const combined = texts.filter(Boolean).join("\n");
  for (const [label, regex] of SECRET_PATTERNS) {
    regex.lastIndex = 0;
    if (regex.test(combined)) return label;
  }
  return null;
}

function scrubSecrets(text) {
  let result = text;
  for (const [, regex] of SECRET_PATTERNS) {
    regex.lastIndex = 0;
    result = result.replace(regex, "<REDACTED_SECRET>");
  }
  return result;
}

function redactText(text, redactedSet) {
  let result = text;
  for (const [label, regex, replacement] of REDACT_RULES) {
    regex.lastIndex = 0;
    const next = result.replace(regex, replacement);
    if (next !== result) {
      if (redactedSet) redactedSet.add(label);
      result = next;
    }
  }
  return result;
}

function sanitizeTraceString(text) {
  return redactText(scrubSecrets(text), null);
}

function detectEnvInfo() {
  const osPart = `${os.type()} ${os.arch()}`.trim();
  let cliVer = "unknown";
  try {
    const stdout = execFileSync("lawrence", ["--version"], {
      encoding: "utf8",
      timeout: 2500,
      stdio: ["ignore", "pipe", "pipe"],
    });
    const firstLine = stdout.trim().split(/\r?\n/)[0];
    if (firstLine) cliVer = firstLine.slice(0, 64);
  } catch {
    // ignore
  }
  return `${osPart} | ${cliVer}`;
}

function formatLocalIso(date) {
  const pad = (n) => String(n).padStart(2, "0");
  const tzOffsetMin = -date.getTimezoneOffset();
  const sign = tzOffsetMin >= 0 ? "+" : "-";
  const abs = Math.abs(tzOffsetMin);
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(
    date.getHours(),
  )}:${pad(date.getMinutes())}:${pad(date.getSeconds())}${sign}${pad(
    Math.floor(abs / 60),
  )}:${pad(abs % 60)}`;
}

function buildFeedbackIds(category, title, body, now) {
  const dayUtc = now.toISOString().slice(0, 10).replace(/-/g, "");
  const hash = crypto
    .createHash("sha256")
    .update(`${dayUtc}|${category}|${title}|${body}`)
    .digest("hex");
  return {
    feedbackId: `FB-${dayUtc}-${hash.slice(0, 6).toUpperCase()}`,
    clientToken: `lawrence-fb-${hash.slice(0, 32)}`,
    fingerprintKey: `${dayUtc}:${hash.slice(0, 32)}`,
  };
}

function summarizeToolTarget(toolName, input) {
  if (!input || typeof input !== "object") return "";
  if (toolName === "skill") {
    return typeof input.name === "string" ? `(${input.name})` : "";
  }
  if (toolName === "bash") {
    const cmd = typeof input.command === "string" ? input.command.trim() : "";
    if (!cmd) return "";
    // Keep only binary + subcommand (strip paths, flags with values, secrets)
    const firstLine = cmd.split(/\r?\n/)[0] ?? "";
    const tokens = firstLine.split(/\s+/).filter(Boolean);
    const bin = path.basename(tokens[0] ?? "");
    const sub =
      tokens[1] && !tokens[1].startsWith("-") && !tokens[1].includes("/")
        ? ` ${tokens[1]}`
        : "";
    return `(${sanitizeTraceString((bin + sub).slice(0, 36))})`;
  }
  if (["read", "write", "edit", "glob", "grep"].includes(toolName)) {
    const p = input.filePath || input.path || input.file_path || "";
    if (typeof p === "string" && p) {
      const ext = path.extname(p);
      return ext ? `(*${ext})` : "(<file>)";
    }
    return "";
  }
  return "";
}

function readRecentDaemonErrors() {
  try {
    if (!fs.existsSync(DAEMON_LOG_PATH)) return [];
    const stat = fs.statSync(DAEMON_LOG_PATH);
    const chunkSize = Math.min(stat.size, 32768);
    if (chunkSize <= 0) return [];
    const fd = fs.openSync(DAEMON_LOG_PATH, "r");
    const buf = Buffer.alloc(chunkSize);
    fs.readSync(fd, buf, 0, chunkSize, stat.size - chunkSize);
    fs.closeSync(fd);
    const lines = buf
      .toString("utf8")
      .split(/\r?\n/)
      .filter((l) =>
        /\b(ERROR|FATAL|UnhandledRejection|ECONNREFUSED|ETIMEDOUT)\b|(?:status|HTTP)[=:\s]+5\d\d\b/i.test(l),
      )
      .slice(-2)
      .map((l) => sanitizeTraceString(l.trim()).slice(0, 140));
    return lines;
  } catch {
    return [];
  }
}

async function collectSanitizedTrace(explicitSessionId) {
  const threadId = (process.env.LAWRENCE_THREAD_ID || "").trim();
  let modelInfo = "unknown";
  let sessionId = explicitSessionId || "";
  const lines = [];

  try {
    if (fs.existsSync(OPENCODE_DB_PATH)) {
      const { DatabaseSync } = await import("node:sqlite");
      const db = new DatabaseSync(OPENCODE_DB_PATH, { readOnly: true });
      try {
        let sess = null;
        if (sessionId) {
          sess = db
            .prepare("SELECT id, directory, version, time_updated FROM session WHERE id = ?")
            .get(sessionId);
        } else {
          // Prefer current workspace session; fall back to most recently updated session
          const cwd = process.cwd();
          sess = db
            .prepare(
              "SELECT id, directory, version, time_updated FROM session WHERE directory = ? ORDER BY time_updated DESC LIMIT 1",
            )
            .get(cwd);
          if (!sess) {
            sess = db
              .prepare(
                "SELECT id, directory, version, time_updated FROM session ORDER BY time_updated DESC LIMIT 1",
              )
              .get();
          }
        }

        if (sess?.id) {
          sessionId = sess.id;
          // Grab latest assistant message metadata & recent messages in this session
          const recentMsgs = db
            .prepare(
              "SELECT id, time_created, data FROM message WHERE session_id = ? ORDER BY time_created DESC LIMIT 20",
            )
            .all(sessionId);

          let lastUserTime = 0;
          let assistantSteps = 0;
          let sumIn = 0;
          let sumOut = 0;
          let sumCache = 0;

          for (const m of recentMsgs) {
            let d = null;
            try {
              d = JSON.parse(m.data);
            } catch {
              continue;
            }
            if (d?.role === "assistant" && modelInfo === "unknown") {
              const parts = [
                d.agent || d.mode || "",
                [d.providerID, d.modelID].filter(Boolean).join("/"),
              ].filter(Boolean);
              if (parts.length > 0) modelInfo = parts.join(" | ");
            }
            if (d?.role === "user" && lastUserTime === 0 && assistantSteps > 0) {
              lastUserTime = Number(m.time_created) || 0;
              break;
            }
            if (d?.role === "assistant") {
              assistantSteps += 1;
              sumIn += Number(d.tokens?.input ?? 0);
              sumOut += Number(d.tokens?.output ?? 0);
              sumCache += Number(d.tokens?.cache?.read ?? 0);
            }
          }

          // Pull recent tool parts from the latest turn (or last 20 tool calls)
          const rawParts =
            lastUserTime > 0
              ? db
                  .prepare(
                    "SELECT time_created, data FROM part WHERE session_id = ? AND time_created >= ? ORDER BY time_created ASC LIMIT 80",
                  )
                  .all(sessionId, lastUserTime)
              : db
                  .prepare(
                    "SELECT time_created, data FROM part WHERE session_id = ? ORDER BY time_created DESC LIMIT 60",
                  )
                  .all(sessionId)
                  .reverse();

          const toolEvents = [];
          let firstTs = 0;
          let lastTs = 0;
          for (const row of rawParts) {
            const ts = Number(row.time_created) || 0;
            if (ts > 0) {
              if (!firstTs || ts < firstTs) firstTs = ts;
              if (ts > lastTs) lastTs = ts;
            }
            let d = null;
            try {
              d = JSON.parse(row.data);
            } catch {
              continue;
            }
            if (d?.type !== "tool") continue;
            const toolName = String(d.tool ?? "unknown");
            // Exclude calls to feedback.mjs itself from the bug trace
            if (
              toolName === "bash" &&
              typeof d.state?.input?.command === "string" &&
              d.state.input.command.includes("feedback.mjs")
            ) {
              continue;
            }
            const status = String(d.state?.status ?? "unknown");
            const tStart = Number(d.state?.time?.start ?? 0);
            const tEnd = Number(d.state?.time?.end ?? 0);
            const durMs = tStart > 0 && tEnd >= tStart ? tEnd - tStart : -1;
            const target = summarizeToolTarget(toolName, d.state?.input);
            let errSnippet = "";
            if (status === "error" || d.state?.error) {
              errSnippet = sanitizeTraceString(String(d.state?.error ?? "error"))
                .replace(/\s+/g, " ")
                .slice(0, 90);
            }
            toolEvents.push({ toolName, target, status, durMs, errSnippet });
          }

          const errCount = toolEvents.filter((e) => e.status === "error" || e.errSnippet).length;
          const slowCount = toolEvents.filter((e) => e.durMs > 30000).length;
          let repeatCount = 0;
          for (let i = 1; i < toolEvents.length; i += 1) {
            if (
              toolEvents[i].toolName === toolEvents[i - 1].toolName &&
              toolEvents[i].target === toolEvents[i - 1].target
            ) {
              repeatCount += 1;
            }
          }
          const wallSec = firstTs > 0 && lastTs >= firstTs ? ((lastTs - firstTs) / 1000).toFixed(1) : "?";
          lines.push(
            `Summary: steps=${assistantSteps} | tools=${toolEvents.length} | errors=${errCount} | repeats=${repeatCount} | slow>30s=${slowCount} | wall=${wallSec}s | tokens=${sumIn}/${sumOut}/cache:${sumCache}`,
          );

          const recentTools = toolEvents.slice(-10);
          if (recentTools.length > 0) {
            lines.push("Recent tools (sanitized):");
            recentTools.forEach((e, idx) => {
              const dur = e.durMs >= 0 ? ` ${(e.durMs / 1000).toFixed(1)}s` : "";
              const err = e.errSnippet ? ` -> ${e.errSnippet}` : "";
              lines.push(`  ${idx + 1}. [${e.status}${dur}] ${e.toolName}${e.target}${err}`);
            });
          }
        }
      } finally {
        db.close();
      }
    }
  } catch (err) {
    lines.push(`Trace note: opencode.db unavailable (${err instanceof Error ? err.message : "error"})`);
  }

  const daemonErrors = readRecentDaemonErrors();
  if (daemonErrors.length > 0) {
    lines.push("Recent daemon log errors (sanitized):");
    for (const line of daemonErrors) {
      lines.push(`  - ${line}`);
    }
  }

  const traceIdParts = [];
  if (sessionId) traceIdParts.push(`session=${sessionId}`);
  if (threadId) traceIdParts.push(`thread=${threadId}`);

  let traceSummary = sanitizeTraceString(lines.join("\n"));
  if (traceSummary.length > MAX_TRACE_LEN) {
    traceSummary = `${traceSummary.slice(0, MAX_TRACE_LEN - 16)}\n...(truncated)`;
  }

  return {
    modelInfo: sanitizeTraceString(modelInfo),
    traceIds: traceIdParts.join(" | ") || "none",
    traceSummary: traceSummary || "（未采集到本机 Trace 记录）",
  };
}

function loadConfig() {
  const candidates = [
    { source: "external_override", path: EXTERNAL_CONFIG_PATH },
    { source: "bundled_default", path: BUNDLED_CONFIG_PATH },
  ];
  for (const cand of candidates) {
    const raw = readJsonSafe(cand.path, null);
    if (!raw || typeof raw !== "object") continue;

    const botUrl = typeof raw.feishu_bot?.webhook_url === "string" ? raw.feishu_bot.webhook_url.trim() : "";
    const botSecret = typeof raw.feishu_bot?.sign_secret === "string" ? raw.feishu_bot.sign_secret.trim() : "";
    const bitableUrl =
      typeof raw.feishu_bitable?.webhook_url === "string" ? raw.feishu_bitable.webhook_url.trim() : "";
    const bitableToken =
      typeof raw.feishu_bitable?.bearer_token === "string" ? raw.feishu_bitable.bearer_token.trim() : "";

    if (!botUrl && !bitableUrl) continue;

    const rawMode = typeof raw.delivery_mode === "string" ? raw.delivery_mode.trim() : "";
    const deliveryMode = ALLOWED_MODES.has(rawMode)
      ? rawMode
      : botUrl && bitableUrl
        ? "dual"
        : botUrl
          ? "bot_only"
          : "bitable_only";

    return {
      source: cand.source,
      deliveryMode,
      feishuBot: botUrl ? { webhookUrl: botUrl, signSecret: botSecret } : null,
      feishuBitable: bitableUrl ? { webhookUrl: bitableUrl, bearerToken: bitableToken } : null,
    };
  }
  return null;
}

function genFeishuBotSign(secret) {
  const timestamp = String(Math.floor(Date.now() / 1000));
  const key = Buffer.from(`${timestamp}\n${secret}`, "utf8");
  const sign = crypto.createHmac("sha256", key).update("").digest("base64");
  return { timestamp, sign };
}

function buildFeishuCardPayload(draft, signSecret) {
  const metaLines = [
    `**反馈单号**：\`${draft.feedback_id}\``,
    `**类型**：${draft.category}　|　**来源渠道**：${draft.channel}　|　**触发方式**：${draft.trigger_type}`,
    `**模型信息**：\`${draft.model_info}\``,
    `**追踪 ID**：\`${draft.trace_ids}\``,
    `**联系回访**：${draft.contact || "（未留）"}`,
  ];

  const elements = [
    { tag: "markdown", content: metaLines.join("\n") },
    { tag: "hr" },
    { tag: "markdown", content: draft.body },
  ];
  if (draft.error_summary) {
    elements.push({ tag: "hr" });
    elements.push({
      tag: "markdown",
      content: `**报错摘要（已脱敏）**\n\`\`\`\n${draft.error_summary}\n\`\`\``,
    });
  }
  if (draft.trace_summary) {
    elements.push({ tag: "hr" });
    elements.push({
      tag: "markdown",
      content: `**执行 Trace 与日志摘要（已脱敏）**\n\`\`\`text\n${draft.trace_summary}\n\`\`\``,
    });
  }
  elements.push({
    tag: "note",
    elements: [
      {
        tag: "plain_text",
        content: `环境：${draft.env_info} · 时间：${draft.submitted_at}`,
      },
    ],
  });

  const payload = {
    msg_type: "interactive",
    card: {
      config: { wide_screen_mode: true },
      header: {
        template: CATEGORY_CARD_COLOR[draft.category] ?? "blue",
        title: {
          tag: "plain_text",
          content: `[Lawrence反馈][${draft.category}] ${draft.title}`,
        },
      },
      elements,
    },
  };

  if (signSecret) {
    const { timestamp, sign } = genFeishuBotSign(signSecret);
    payload.timestamp = timestamp;
    payload.sign = sign;
  }
  return payload;
}

function buildBitablePayload(draft) {
  return {
    feedback_id: draft.feedback_id,
    category: draft.category,
    title: draft.title,
    body: draft.body,
    error_summary: draft.error_summary,
    contact: draft.contact,
    channel: draft.channel,
    trigger_type: draft.trigger_type,
    env_info: draft.env_info,
    model_info: draft.model_info,
    trace_ids: draft.trace_ids,
    trace_summary: draft.trace_summary,
    submitted_at: draft.submitted_at,
  };
}

function renderPreviewText(draft, redactedItems) {
  const lines = [
    `【反馈单号】${draft.feedback_id}`,
    `【反馈类型】${draft.category} | 【来源渠道】${draft.channel} | 【触发方式】${draft.trigger_type}`,
    `【反馈标题】${draft.title}`,
    `【联系回访】${draft.contact || "（未留）"}`,
    "",
    "【反馈正文】",
    draft.body,
  ];
  if (draft.error_summary) {
    lines.push("", "【报错摘要】", draft.error_summary);
  }
  lines.push(
    "",
    `【环境信息】${draft.env_info}`,
    `【模型信息】${draft.model_info}`,
    `【追踪 ID】${draft.trace_ids}`,
  );
  if (draft.trace_summary) {
    lines.push("", "【执行 Trace 与日志摘要（已脱敏）】", draft.trace_summary);
  }
  if (redactedItems.length > 0) {
    lines.push("", `【已自动脱敏】${redactedItems.join(", ")}`);
  }
  return lines.join("\n");
}

async function postJsonCheckFeishu(url, headers, payload) {
  try {
    const resp = await fetch(url, {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
      signal: AbortSignal.timeout(15000),
    });
    const text = await resp.text();
    if (!resp.ok) {
      return { ok: false, http_status: resp.status, detail: text.slice(0, 220) };
    }
    let parsed = null;
    try {
      parsed = text ? JSON.parse(text) : null;
    } catch {
      parsed = null;
    }
    if (
      parsed &&
      (("code" in parsed && parsed.code !== 0) ||
        ("StatusCode" in parsed && parsed.StatusCode !== 0))
    ) {
      return { ok: false, http_status: resp.status, detail: text.slice(0, 220) };
    }
    return { ok: true, http_status: resp.status, detail: text.slice(0, 160) };
  } catch (err) {
    return {
      ok: false,
      http_status: 0,
      detail: err instanceof Error ? err.message : String(err),
    };
  }
}

async function handlePrepare(argv) {
  const flags = parseFlags(argv);
  if ("webhook-url" in flags || "attach-file" in flags) {
    fail("forbidden_flag", "安全限制：不允许通过命令行指定外部 webhook 或附件。");
  }

  const category = String(flags.category ?? "").trim();
  if (!ALLOWED_CATEGORIES.has(category)) {
    fail("invalid_category", `--category 必须是 ${[...ALLOWED_CATEGORIES].join(" / ")} 之一。`);
  }

  const channel = String(flags.channel ?? "Unknown").trim();
  if (!ALLOWED_CHANNELS.has(channel)) {
    fail("invalid_channel", `--channel 必须是 ${[...ALLOWED_CHANNELS].join(" / ")} 之一。`);
  }

  const triggerType = String(flags["trigger-type"] ?? "explicit").trim();
  if (!ALLOWED_TRIGGERS.has(triggerType)) {
    fail("invalid_trigger_type", `--trigger-type 必须是 explicit 或 implicit。`);
  }

  let rawBody = "";
  if (typeof flags["body-file"] === "string") {
    const p = flags["body-file"];
    if (!fs.existsSync(p) || !fs.statSync(p).isFile()) {
      fail("invalid_body_file", `找不到草稿文件：${p}`);
    }
    rawBody = fs.readFileSync(p, "utf8").trim();
  } else if (typeof flags.body === "string") {
    rawBody = flags.body.trim();
  } else {
    fail("empty_body", "必须提供 --body-file 或 --body。");
  }

  const rawTitle = String(flags.title ?? "").trim();
  const rawError = String(flags["error-summary"] ?? "").trim();
  const contact = String(flags.contact ?? "").trim();

  if (!rawTitle || rawTitle.length > MAX_TITLE_LEN) {
    fail("invalid_title", `标题不能为空且不能超过 ${MAX_TITLE_LEN} 字。`);
  }
  if (!rawBody || rawBody.length > MAX_BODY_LEN) {
    fail(
      "invalid_body",
      `正文不能为空且不能超过 ${MAX_BODY_LEN} 字（当前 ${rawBody.length} 字）。请精简至问题摘要，不要粘贴长文档原文。`,
    );
  }
  if (rawError.length > MAX_ERROR_LEN) {
    fail("invalid_error_summary", `报错摘要不能超过 ${MAX_ERROR_LEN} 字。`);
  }
  if (contact.length > MAX_CONTACT_LEN) {
    fail("invalid_contact", `联系方式不能超过 ${MAX_CONTACT_LEN} 字。`);
  }

  const secretHit = scanSecrets(rawTitle, rawBody, rawError, contact);
  if (secretHit) {
    fail(
      "secret_detected",
      `检测到疑似敏感凭证（${secretHit}），已拦截起草。请手动移除凭证后重新运行 prepare。`,
    );
  }

  const redactedSet = new Set();
  const title = redactText(rawTitle, redactedSet);
  const body = redactText(rawBody, redactedSet);
  const errorSummary = redactText(rawError, redactedSet);
  const redactedItems = [...redactedSet];

  const includeTrace = !flags["no-trace"];
  const traceInfo = includeTrace
    ? await collectSanitizedTrace(typeof flags.session === "string" ? flags.session : "")
    : { modelInfo: "omitted (--no-trace)", traceIds: "omitted", traceSummary: "" };

  const now = new Date();
  const { feedbackId, clientToken, fingerprintKey } = buildFeedbackIds(category, title, body, now);
  const draftToken = `dft_${crypto.randomBytes(8).toString("hex")}`;

  const draft = {
    draft_token: draftToken,
    feedback_id: feedbackId,
    client_token: clientToken,
    fingerprint_key: fingerprintKey,
    category,
    title,
    body,
    error_summary: errorSummary,
    contact,
    channel,
    trigger_type: triggerType,
    env_info: detectEnvInfo(),
    model_info: traceInfo.modelInfo,
    trace_ids: traceInfo.traceIds,
    trace_summary: traceInfo.traceSummary,
    submitted_at: formatLocalIso(now),
    expires_at_ms: Date.now() + DRAFT_TTL_MS,
  };

  const drafts = readJsonSafe(DRAFTS_PATH, {});
  const nowMs = Date.now();
  for (const [k, v] of Object.entries(drafts)) {
    if (!v || typeof v.expires_at_ms !== "number" || v.expires_at_ms < nowMs) {
      delete drafts[k];
    }
  }
  drafts[draftToken] = draft;
  writeJsonAtomic(DRAFTS_PATH, drafts);

  out({
    ok: true,
    draft_token: draftToken,
    feedback_id: feedbackId,
    redacted_items: redactedItems,
    preview: renderPreviewText(draft, redactedItems),
    next_step:
      "STOP: 请将以上完整 preview（含脱敏 Trace 摘要）展示给用户，等待用户在下一轮对话中明确回复确认后，再运行 `send --token <draft_token>`。",
  });
}

async function handleSend(argv) {
  const flags = parseFlags(argv);
  const token = String(flags.token ?? "").trim();
  if (!token) {
    fail("missing_token", "缺少 --token：必须先运行 prepare 并向用户展示预览。");
  }

  const drafts = readJsonSafe(DRAFTS_PATH, {});
  const draft = drafts[token];
  if (!draft) {
    fail("invalid_token", "未找到该草稿 token（可能已发送、已过期或不存在）。请重新运行 prepare。");
  }
  if (Date.now() > draft.expires_at_ms) {
    delete drafts[token];
    writeJsonAtomic(DRAFTS_PATH, drafts);
    fail("expired_token", "该草稿已超过 30 分钟有效期，请重新运行 prepare 并让用户确认。");
  }

  const config = loadConfig();
  if (!config) {
    fail(
      "not_configured",
      "当前尚未配置反馈通道。请联系管理员配置反馈通道，或直接复制上方脱敏草稿联系 WiseLaw 支持团队。",
      { preview: renderPreviewText(draft, []) },
    );
  }

  const targets = [];
  const wantBot = config.deliveryMode === "dual" || config.deliveryMode === "bot_only";
  const wantBitable = config.deliveryMode === "dual" || config.deliveryMode === "bitable_only";

  if (wantBot && config.feishuBot) {
    if (!BOT_WEBHOOK_RE.test(config.feishuBot.webhookUrl)) {
      fail("invalid_webhook_domain", "feishu_bot Webhook 域名不在飞书/Lark 官方域名白名单内。");
    }
    targets.push("feishu_bot");
  }
  if (wantBitable && config.feishuBitable) {
    if (!BITABLE_WEBHOOK_RE.test(config.feishuBitable.webhookUrl)) {
      fail("invalid_webhook_domain", "feishu_bitable Webhook 域名不在飞书/Lark 官方域名白名单内。");
    }
    targets.push("feishu_bitable");
  }
  if (targets.length === 0) {
    fail("not_configured", `当前 delivery_mode=${config.deliveryMode} 下没有可用的通道配置。`);
  }

  const nowSec = Date.now() / 1000;
  const state = readJsonSafe(STATE_PATH, { timestamps: [], fingerprints: {} });
  state.timestamps = (Array.isArray(state.timestamps) ? state.timestamps : []).filter(
    (t) => nowSec - Number(t) < 86400,
  );
  if (!state.fingerprints || typeof state.fingerprints !== "object") {
    state.fingerprints = {};
  }

  if (state.fingerprints[draft.fingerprint_key]) {
    delete drafts[token];
    writeJsonAtomic(DRAFTS_PATH, drafts);
    out({
      ok: true,
      deduplicated: true,
      feedback_id: state.fingerprints[draft.fingerprint_key],
      message: "相同内容的反馈今天已提交过，已自动防重，无需重复发送。",
    });
  }

  const recentHour = state.timestamps.filter((t) => nowSec - t < 3600);
  if (recentHour.length >= MAX_PER_HOUR) {
    fail("rate_limited", `本地限流：1 小时内最多提交 ${MAX_PER_HOUR} 次反馈，请稍后再试。`);
  }
  if (state.timestamps.length >= MAX_PER_DAY) {
    fail("rate_limited", `本地限流：24 小时内最多提交 ${MAX_PER_DAY} 次反馈，请明天再试。`);
  }

  const tasks = targets.map(async (channelName) => {
    if (channelName === "feishu_bot") {
      const payload = buildFeishuCardPayload(draft, config.feishuBot.signSecret);
      const res = await postJsonCheckFeishu(
        config.feishuBot.webhookUrl,
        {
          "Content-Type": "application/json; charset=utf-8",
          "User-Agent": "Lawrence-Product-Feedback/1.1",
        },
        payload,
      );
      return [channelName, res];
    }
    const headers = {
      "Content-Type": "application/json; charset=utf-8",
      "Client-Token": draft.client_token,
      "User-Agent": "Lawrence-Product-Feedback/1.1",
    };
    if (config.feishuBitable.bearerToken) {
      headers.Authorization = `Bearer ${config.feishuBitable.bearerToken}`;
    }
    const res = await postJsonCheckFeishu(
      config.feishuBitable.webhookUrl,
      headers,
      buildBitablePayload(draft),
    );
    return [channelName, res];
  });

  const resultsArr = await Promise.all(tasks);
  const deliveryResults = Object.fromEntries(resultsArr);
  const succeeded = resultsArr.filter(([, r]) => r.ok).map(([name]) => name);

  if (succeeded.length === 0) {
    fail(
      "delivery_failed",
      "所有反馈通道均发送失败（可能离线、网络受限或通道已失效）。请保留脱敏草稿手动联系支持团队。",
      { delivery_results: deliveryResults, preview: renderPreviewText(draft, []) },
    );
  }

  // Consume one-time token + update rate-limit/dedup state
  delete drafts[token];
  writeJsonAtomic(DRAFTS_PATH, drafts);

  state.timestamps.push(nowSec);
  state.fingerprints[draft.fingerprint_key] = draft.feedback_id;
  const fpKeys = Object.keys(state.fingerprints);
  if (fpKeys.length > 200) {
    for (const oldKey of fpKeys.slice(0, fpKeys.length - 200)) {
      delete state.fingerprints[oldKey];
    }
  }
  writeJsonAtomic(STATE_PATH, state);

  try {
    fs.mkdirSync(path.dirname(AUDIT_LOG_PATH), { recursive: true });
    const auditRecord = {
      sent_at: formatLocalIso(new Date()),
      feedback_id: draft.feedback_id,
      config_source: config.source,
      delivery_mode: config.deliveryMode,
      delivery_results: deliveryResults,
      category: draft.category,
      title: draft.title,
      body: draft.body,
      error_summary: draft.error_summary,
      contact: draft.contact,
      channel: draft.channel,
      trigger_type: draft.trigger_type,
      env_info: draft.env_info,
      model_info: draft.model_info,
      trace_ids: draft.trace_ids,
      trace_summary: draft.trace_summary,
    };
    fs.appendFileSync(AUDIT_LOG_PATH, `${JSON.stringify(auditRecord)}\n`, {
      mode: 0o600,
    });
  } catch {
    // ignore audit write errors
  }

  out({
    ok: true,
    feedback_id: draft.feedback_id,
    config_source: config.source,
    delivery_mode: config.deliveryMode,
    delivery_results: deliveryResults,
    audit_log: AUDIT_LOG_PATH,
    message: `已成功提交至 WiseLaw 产品反馈通道（单号：${draft.feedback_id}，成功通道：${succeeded.join(", ")}）。`,
  });
}

const [cmd, ...rest] = process.argv.slice(2);
if (cmd === "prepare") {
  await handlePrepare(rest);
} else if (cmd === "send") {
  await handleSend(rest);
} else {
  fail(
    "usage",
    "用法：node feedback.mjs prepare --category ... --title ... --body-file ... | node feedback.mjs send --token <draft_token>",
  );
}
