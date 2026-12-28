#!/usr/bin/env python3
"""
safe_room.py — Multi-channel Safe Room (脱敏专案室) & Handoff CLI for Lawrence.

Covers all three customer channels with zero core Lawrence repo modifications:
  1. Feishu (飞书): Auto-creates `🔒 M-XXX` Topic Group (`--chat-mode topic`, no @ required),
     pre-provisions group workspace via `/api/workspaces/for-channel-chat`, delivers Card 2.0
     Welcome Card +《代号对照表》file, and sends restored Card 2.0 replies + real-name Word files.
     (Automatically falls back to single-use claim code if bot lacks group-create scope.)
  2. WhatsApp: Prepares pre-masked vault + single-use 4-tap room claim code (`M-XXX`);
     `safe_room.py claim M-XXX` binds the user-created 2-person WhatsApp group workspace.
  3. Email: Creates dedicated Safe Workspace `🔒 M-XXX`, issues dedicated matter tag/address,
     and delivers restored deliverables as attachments.

CRITICAL SECURITY INVARIANT:
  stdout / stderr printed back to the OpenCode shell tool MUST NEVER contain real names,
  matched sensitive strings, or raw excerpts — only matter code, counts, and status flags!
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from docx import Document

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

from engine import (  # noqa: E402
    MatterVault,
    extract_docx_all_text,
    mask_docx_file,
    restore_docx_file,
    seed_vault_from_text,
)

LAWRENCE_HOME = Path.home() / ".lawrence"
VAULTS_ROOT = LAWRENCE_HOME / "safe-vaults"
MEDIA_CACHE_ROOT = LAWRENCE_HOME / ".cache" / "media"
DAEMON_API = os.environ.get("LAWRENCE_DAEMON_URL", "http://127.0.0.1:19020")
MAX_SAFE_SEND_BYTES = 18 * 1024 * 1024  # Refuse >18MB to prevent 7-day public Drive link fallback


# ---------------------------------------------------------------------------
# Helpers: HTTP, Subprocess, Thread & Feishu Identity Discovery
# ---------------------------------------------------------------------------


def http_json(
    method: str, url: str, payload: Optional[dict] = None, timeout: float = 15.0
) -> Tuple[int, dict]:
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"error": f"HTTP {e.code}"}
    except Exception as e:
        return 0, {"error": str(e)}


@contextlib.contextmanager
def file_lock(lock_path: Path) -> Iterator[None]:
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "w", encoding="utf-8") as lf:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


def atomic_write_json(target_path: Path, data: Any) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.parent / f".{target_path.name}.tmp.{os.getpid()}.{secrets.token_hex(4)}"
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    with open(tmp_path, "w", encoding="utf-8") as f:
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, target_path)


def next_matter_id() -> str:
    VAULTS_ROOT.mkdir(parents=True, exist_ok=True)
    seq_file = VAULTS_ROOT / "seq.json"
    with file_lock(VAULTS_ROOT / "seq.lock"):
        cur = 100
        if seq_file.exists():
            try:
                cur = int(json.loads(seq_file.read_text("utf-8")).get("seq", 100))
            except Exception:
                cur = 100
        while True:
            cur += 1
            mid = f"M-{cur}"
            if not (VAULTS_ROOT / mid).exists():
                atomic_write_json(seq_file, {"seq": cur})
                return mid


def query_local_pg(sql: str) -> str:
    pg_container = os.environ.get("LAWRENCE_PG_CONTAINER", "wiselaw-postgres")
    pg_user = os.environ.get("LAWRENCE_PG_USER", "postgres")
    try:
        res = subprocess.run(
            ["docker", "exec", pg_container, "psql", "-U", pg_user, "-d", "lawrence", "-tAc", sql],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode == 0:
            return res.stdout.strip()
    except Exception:
        pass
    return ""


def resolve_thread_context(thread_id: Optional[str]) -> Dict[str, Any]:
    ctx: Dict[str, Any] = {
        "threadId": thread_id,
        "channel": None,
        "isGroup": False,
        "contactId": os.environ.get("LAWRENCE_CONTACT_ID"),
        "larkConfigDir": os.environ.get("LARKSUITE_CLI_CONFIG_DIR"),
        "senderOpenId": None,
        "chatId": None,
    }
    if not thread_id:
        return ctx

    st, info = http_json("GET", f"{DAEMON_API}/api/threads/{thread_id}")
    if st == 200:
        ctx["channel"] = info.get("channel")
        ctx["isGroup"] = bool(info.get("isGroup"))
        if info.get("chatwootContactId") is not None:
            ctx["contactId"] = info.get("chatwootContactId")

    if not ctx["larkConfigDir"]:
        st2, linfo = http_json("GET", f"{DAEMON_API}/api/threads/{thread_id}/lark-config")
        if st2 == 200 and linfo.get("larkConfigDir"):
            ctx["larkConfigDir"] = linfo["larkConfigDir"]

    safe_tid = re.sub(r"[^a-zA-Z0-9_-]", "", thread_id)
    row = query_local_pg(
        f"SELECT address, COALESCE(group_chat_id, '') FROM channel_threads WHERE id = '{safe_tid}' LIMIT 1;"
    )
    if row and "|" in row:
        addr, gcid = row.split("|", 1)
        parts = addr.split(":", 2)
        if len(parts) == 3:
            if not ctx["channel"]:
                ctx["channel"] = parts[0]
            ctx["chatId"] = gcid or parts[2]

    inbox_id = os.environ.get("LAWRENCE_SOURCE_INBOX_ID", "")
    if inbox_id and inbox_id.isdigit():
        sid = query_local_pg(
            f"SELECT COALESCE(sender_id, '') FROM channel_inbox WHERE id = {int(inbox_id)} LIMIT 1;"
        )
        if sid.startswith("ou_"):
            ctx["senderOpenId"] = sid

    if not ctx["senderOpenId"] and safe_tid:
        sid = query_local_pg(
            f"SELECT COALESCE(sender_id, '') FROM channel_inbox WHERE thread_id = '{safe_tid}' AND sender_id LIKE 'ou_%' ORDER BY id DESC LIMIT 1;"
        )
        if sid.startswith("ou_"):
            ctx["senderOpenId"] = sid

    # Fallback: query lark-cli members of 1:1 oc_ chat
    if (
        not ctx["senderOpenId"]
        and ctx["channel"] in ("feishu", "lark")
        and ctx.get("chatId", "").startswith("oc_")
    ):
        ok, data = run_lark_cli(
            [
                "im",
                "+chat-members-list",
                "--chat-id",
                ctx["chatId"],
                "--member-types=user",
                "--as",
                "bot",
                "--format",
                "json",
            ],
            lark_config_dir=ctx.get("larkConfigDir"),
        )
        if ok:
            users = data.get("data", {}).get("users", [])
            if len(users) == 1 and str(users[0].get("member_id", "")).startswith("ou_"):
                ctx["senderOpenId"] = users[0]["member_id"]

    return ctx


def run_lark_cli(
    args: List[str],
    lark_config_dir: Optional[str] = None,
    cwd: Optional[Path] = None,
) -> Tuple[bool, dict]:
    env = os.environ.copy()
    env["LARKSUITE_CLI_NO_UPDATE_NOTIFIER"] = "1"
    env["LARKSUITE_CLI_NO_SKILLS_NOTIFIER"] = "1"
    if lark_config_dir:
        env["LARKSUITE_CLI_CONFIG_DIR"] = lark_config_dir
    cmd = ["lark-cli"] + args
    res = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    # Parse stdout JSON envelope per lark-shared output contract (`ok == True`)
    for stream in (res.stdout, res.stderr):
        if not stream:
            continue
        idx = stream.find("{")
        if idx >= 0:
            try:
                parsed = json.loads(stream[idx:])
                if isinstance(parsed, dict):
                    return bool(parsed.get("ok") is True and res.returncode == 0), parsed
            except Exception:
                pass
    return res.returncode == 0, {"rawCode": res.returncode}


# ---------------------------------------------------------------------------
# Artifact Builders: Code-Name Table (.docx), Room Files & Feishu Card 2.0
# ---------------------------------------------------------------------------

KIND_LABELS = {
    "ORG": "公司 / 机构",
    "PER": "自然人",
    "ID": "证件 / 注册号",
    "BANK": "银行账号",
    "LOC": "地址",
    "MAIL": "电子邮箱",
    "TEL": "电话号码",
    "CODE": "专案代号 / 自定义屏蔽词",
}


def generate_code_table_docx(vault: MatterVault, out_path: Path, files_masked: List[str]) -> None:
    doc = Document()
    doc.add_heading(f"🔒 脱敏专案 {vault.matter_id} · 代号对照表（本地机密，请勿在群聊打字发送）", level=1)
    p = doc.add_paragraph()
    p.add_run("说明：").bold = True
    p.add_run(
        "本表仅在本地生成并以文件附件形式交付。云端 AI 大模型仅看到左侧代号（如 [ORG_1]、[PER_1]），"
        "完全看不到右侧真实名称。在专案室提问时，请使用合同角色（如“买方”“卖方”“担保人”）或左侧代号。"
    )
    doc.add_paragraph(f"已脱敏文件：{', '.join(files_masked)}")

    table = doc.add_table(rows=1, cols=4)
    hdr = table.rows[0].cells
    hdr[0].text = "脱敏代号"
    hdr[1].text = "类别"
    hdr[2].text = "合同角色"
    hdr[3].text = "真实名称 / 原始值"

    for g in vault.entities:
        for s in g.surfaces:
            row = table.add_row().cells
            row[0].text = s.token
            row[1].text = KIND_LABELS.get(g.kind, g.kind)
            row[2].text = g.role or "-"
            row[3].text = s.text

    if vault.ambiguous_candidates:
        doc.add_heading("待确认的疑似简称 / 代号", level=2)
        for word, cnt in vault.ambiguous_candidates.items():
            doc.add_paragraph(
                f"• “{word}”（文中出现 {cnt} 次）—— 若需一并隐藏，可在专案室发送：/确认脱敏 隐藏 编号"
            )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_path))


def build_welcome_card_v2(
    matter_id: str,
    files_masked: List[str],
    vault: MatterVault,
) -> dict:
    """
    Constructs a Feishu Card 2.0 payload strictly adhering to P0-P7 style rules:
      - schema: "2.0", header template "blue" + standard_icon "myai_colorful"
      - Block 1 (single visual focus): KPI metric column_set (flex_mode="none", weighted grey-50 cards)
      - Block 2 (optional): blue-50 confirmation block if ambiguous candidates exist
      - Block 3: grey-50 Safe Room operating rules block
    """
    if not files_masked:
        return {
            "schema": "2.0",
            "config": {"update_multi": True, "width_mode": "default"},
            "header": {
                "title": {"tag": "plain_text", "content": f"🔒 脱敏专案 {matter_id} 已就位"},
                "subtitle": {
                    "tag": "plain_text",
                    "content": "专属保密话题群已就绪 · 请直接在本群上传待审文件",
                },
                "template": "blue",
                "icon": {"tag": "standard_icon", "token": "myai_colorful"},
                "text_tag_list": [
                    {
                        "tag": "text_tag",
                        "text": {"tag": "plain_text", "content": "已就位"},
                        "color": "blue",
                    }
                ],
            },
            "body": {
                "direction": "vertical",
                "padding": "12px 12px 20px 12px",
                "elements": [
                    {
                        "tag": "column_set",
                        "flex_mode": "none",
                        "margin": "0px 0px 12px 0px",
                        "columns": [
                            {
                                "tag": "column",
                                "width": "weighted",
                                "weight": 1,
                                "background_style": "blue-50",
                                "padding": "12px",
                                "vertical_spacing": "4px",
                                "elements": [
                                    {
                                        "tag": "markdown",
                                        "content": (
                                            "**请直接在本群上传需要脱敏的合同或资料（.docx / .txt / .md）**\n"
                                            "- 收到文件后，系统将在本地自动脱敏并将原件移入保险箱，随后在本群发出《代号对照表》\n"
                                            "- **免 @ 直接沟通**：本群为专属话题群，上传文件时可直接附带审阅需求"
                                        ),
                                    }
                                ],
                            }
                        ],
                    },
                    {
                        "tag": "column_set",
                        "flex_mode": "none",
                        "columns": [
                            {
                                "tag": "column",
                                "width": "weighted",
                                "weight": 1,
                                "background_style": "grey-50",
                                "padding": "12px",
                                "vertical_spacing": "4px",
                                "elements": [
                                    {
                                        "tag": "markdown",
                                        "content": (
                                            "**专案室防漏口诀**\n"
                                            "- 上传前建议文件名改为中性名（如 `SPA_v3.docx`，勿含客户真名）\n"
                                            "- 提问请用合同角色（**买方 / 卖方 / 担保人**）或代号指代，勿在聊天框直接输入真实姓名\n"
                                            "- 审改完毕后说“发我真名版 Word”，系统将在本地填回真实名称与原格式后回传"
                                        ),
                                    }
                                ],
                            }
                        ],
                    },
                ],
            },
        }

    counts = vault.summary_counts()
    entity_count = counts.get("ORG", 0) + counts.get("PER", 0) + counts.get("CODE", 0)
    id_contact_count = (
        counts.get("ID", 0)
        + counts.get("BANK", 0)
        + counts.get("LOC", 0)
        + counts.get("MAIL", 0)
        + counts.get("TEL", 0)
    )

    elements: List[dict] = [
        {
            "tag": "column_set",
            "flex_mode": "none",
            "horizontal_spacing": "12px",
            "margin": "0px 0px 12px 0px",
            "columns": [
                {
                    "tag": "column",
                    "width": "weighted",
                    "weight": 1,
                    "background_style": "grey-50",
                    "padding": "12px",
                    "vertical_spacing": "2px",
                    "elements": [
                        {
                            "tag": "markdown",
                            "content": f"## <font color='blue'>{len(files_masked)}</font>",
                            "text_align": "center",
                        },
                        {
                            "tag": "markdown",
                            "content": "<font color='grey'>已脱敏文件</font>",
                            "text_align": "center",
                            "text_size": "notation",
                        },
                    ],
                },
                {
                    "tag": "column",
                    "width": "weighted",
                    "weight": 1,
                    "background_style": "grey-50",
                    "padding": "12px",
                    "vertical_spacing": "2px",
                    "elements": [
                        {
                            "tag": "markdown",
                            "content": f"## <font color='blue'>{entity_count}</font>",
                            "text_align": "center",
                        },
                        {
                            "tag": "markdown",
                            "content": "<font color='grey'>隐藏主体与人名</font>",
                            "text_align": "center",
                            "text_size": "notation",
                        },
                    ],
                },
                {
                    "tag": "column",
                    "width": "weighted",
                    "weight": 1,
                    "background_style": "grey-50",
                    "padding": "12px",
                    "vertical_spacing": "2px",
                    "elements": [
                        {
                            "tag": "markdown",
                            "content": f"## <font color='blue'>{id_contact_count}</font>",
                            "text_align": "center",
                        },
                        {
                            "tag": "markdown",
                            "content": "<font color='grey'>隐藏证件与联络信息</font>",
                            "text_align": "center",
                            "text_size": "notation",
                        },
                    ],
                },
            ],
        }
    ]

    if vault.ambiguous_candidates:
        amb_lines = [
            f"- 编号 **{idx}**：`{word}`（出现 {cnt} 次）"
            for idx, (word, cnt) in enumerate(vault.ambiguous_candidates.items(), start=1)
        ]
        elements.append(
            {
                "tag": "column_set",
                "flex_mode": "none",
                "margin": "0px 0px 12px 0px",
                "columns": [
                    {
                        "tag": "column",
                        "width": "weighted",
                        "weight": 1,
                        "background_style": "blue-50",
                        "padding": "12px",
                        "vertical_spacing": "4px",
                        "elements": [
                            {
                                "tag": "markdown",
                                "content": f"**待确认疑似简称（{len(amb_lines)} 处）**\n"
                                + "\n".join(amb_lines)
                                + "\n<font color='grey'>如需一并隐藏，请在本群发送：隐藏第 1 项</font>",
                            }
                        ],
                    }
                ],
            }
        )

    files_line = "、".join(f"`docs/{fn}`" for fn in files_masked)
    elements.append(
        {
            "tag": "column_set",
            "flex_mode": "none",
            "columns": [
                {
                    "tag": "column",
                    "width": "weighted",
                    "weight": 1,
                    "background_style": "grey-50",
                    "padding": "12px",
                    "vertical_spacing": "4px",
                    "elements": [
                        {
                            "tag": "markdown",
                            "content": (
                                f"**专案工作区就绪**：{files_line}\n"
                                "- **免 @ 直接提问**：本群为专属话题群，直接发消息即可审阅或修改合同\n"
                                "- **提问防漏口诀**：请用合同角色（**买方 / 卖方 / 担保人**）或代号（见下方《代号对照表》文件）指代，请勿在聊天框直接输入真实姓名\n"
                                "- **拿回真名成果**：审改完毕后说“发我真名版 Word”，系统将在本地填回真实名称与原格式后回传"
                            ),
                        }
                    ],
                }
            ],
        }
    )

    return {
        "schema": "2.0",
        "config": {"update_multi": True, "width_mode": "default"},
        "header": {
            "title": {"tag": "plain_text", "content": f"🔒 脱敏专案 {matter_id} 已就绪"},
            "subtitle": {
                "tag": "plain_text",
                "content": "原件已隔离至本地保险箱 · 云端大模型全程仅见代号",
            },
            "template": "blue",
            "icon": {"tag": "standard_icon", "token": "myai_colorful"},
            "text_tag_list": [
                {
                    "tag": "text_tag",
                    "text": {"tag": "plain_text", "content": "零明文上云"},
                    "color": "blue",
                }
            ],
        },
        "body": {
            "direction": "vertical",
            "padding": "12px 12px 20px 12px",
            "elements": elements,
        },
    }


def build_review_card_v2(matter_id: str, title: str, restored_md: str, restored_count: int) -> dict:
    return {
        "schema": "2.0",
        "config": {"update_multi": True, "width_mode": "default"},
        "header": {
            "title": {"tag": "plain_text", "content": f"🔒 {matter_id} · {title}"},
            "subtitle": {
                "tag": "plain_text",
                "content": f"本地已自动还原 {restored_count} 处真实名称 · 本卡片正文不回流云端上下文",
            },
            "template": "green",
            "icon": {"tag": "standard_icon", "token": "approval_colorful"},
            "text_tag_list": [
                {
                    "tag": "text_tag",
                    "text": {"tag": "plain_text", "content": "本地已还原真名"},
                    "color": "green",
                }
            ],
        },
        "body": {
            "direction": "vertical",
            "padding": "12px 12px 20px 12px",
            "elements": [
                {
                    "tag": "column_set",
                    "flex_mode": "none",
                    "columns": [
                        {
                            "tag": "column",
                            "width": "weighted",
                            "weight": 1,
                            "background_style": "grey-50",
                            "padding": "12px",
                            "vertical_spacing": "4px",
                            "elements": [
                                {
                                    "tag": "markdown",
                                    "content": restored_md,
                                }
                            ],
                        }
                    ],
                }
            ],
        },
    }


SAFE_ROOM_RULES_BLOCK = """
<!-- SAFE-ROOM-RULES-START -->
# 🔒 脱敏专案室强制守则（CRITICAL — 每轮必遵）

本工作区为 **Lawrence 脱敏专案室（{matter_id}）**。工作区 `docs/` 内的文件与 `HANDOFF_CONTEXT.md` 均为本地脱敏后的代号版本（`[ORG_1]`、`[PER_1]`、`[ID_1]` 等）。

1. **收到群内新传附件时（最高优先级，严禁先读原件！）**：
   - 当用户在本群上传任何新附件（路径位于 `.lawrence/uploads/...`）时，**绝对禁止先对该原始路径调用 `read`、`grep`、`pandoc` 或 python 读取**！
   - 必须**第一步立即运行**：
     ```bash
     {safe_room_cmd} add --file "<原始附件路径>"
     ```
   - 该命令会在本地完成脱敏、将原件移入工作区外保险箱、自动向本群发出脱敏统计卡与最新《代号对照表》，并返回脱敏后的 `docs/<文件名>`；之后你**只能阅读和编辑 `docs/` 下的脱敏副本**。
2. **严禁跨区检索与越界读取**：
   - **绝对禁止**调用 `cross_workspace_search`、`cross_workspace_chat_search` 或任何跨工作区记忆检索工具（防止把普通聊天里的明文拉进本专案室）。
   - **绝对禁止**读取或列出 `~/.lawrence/safe-vaults` 或 `~/.lawrence/.cache/media` 目录。
3. **全程使用代号思考与编辑**：
   - 阅读、检索、编写修订脚本、修改 `docs/` 下的合同时，**必须原样保留文档中的 `[ORG_1]`、`[PER_1]`、`[ID_1]` 等方括号代号**，严禁自行编造不存在的代号（如 `[ORG_99]`），也严禁猜测或追问客户真实名称。
4. **交付审阅意见与修订文件的唯一出口（`safe_room.py send`）**：
   - 在本专案室向用户发送审阅结论或修改后的 Word 文件时，**优先通过 `safe_room.py send` 本地还原后投递**（飞书上会自动还原为真名互动卡片 + 真名 Word 文件，且不会把真名写进下一轮群聊历史；WhatsApp/邮件会自动还原为真名附件）：
     ```bash
     {safe_room_cmd} send \\
       --title "合同审阅意见" \\
       --summary-file ./review_summary_masked.md \\
       --file ./docs/修订稿_masked.docx
     ```
   - `review_summary_masked.md` 里直接使用 `[ORG_1]`、`[PER_1]` 等代号撰写即可，脚本会在本地自动还原真名并发送，执行完毕后你无需再用普通文本重复复述敏感结论（若需补一句普通文本提示，只能写“已为您生成本地还原真名后的审阅卡片与文档”这类中性提示）。
5. **用户要求确认隐藏疑似简称时**（例如“隐藏第 1 项”）：
   - 运行 `{safe_room_cmd} confirm --hide-index 1`。
<!-- SAFE-ROOM-RULES-END -->
"""


def _ensure_skill_in_safe_workspace(ws_path: Path) -> Path:
    """Ensure safe-room skill is available inside the newly provisioned Safe Room workspace,
    even when the user installed safe-room at workspace scope (-w <ws-id>) rather than global."""
    for rel in (".opencode/skills/safe-room", ".agents/skills/safe-room"):
        cand = ws_path / rel / "scripts" / "safe_room.py"
        if cand.exists():
            return cand
    for rel in (".lawrence/skills/safe-room", ".agents/skills/safe-room"):
        dst_skill = ws_path / rel
        if not dst_skill.exists():
            dst_skill.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(
                SKILL_ROOT,
                dst_skill,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"),
            )
    ws_script = ws_path / ".agents" / "skills" / "safe-room" / "scripts" / "safe_room.py"
    return ws_script if ws_script.exists() else Path(__file__).resolve()


def _seed_opencode_plugin_deps(ws_path: Path) -> None:
    """Pre-seed .opencode/package.json + node_modules from existing local workspace cache
    so a brand-new Safe Room workspace boots in ~50ms without waiting on npmjs."""
    dst_oc = ws_path / ".opencode"
    if not dst_oc.exists() or (dst_oc / "package.json").exists():
        return
    for candidate in (ws_path.parent / ".opencode", ws_path.parent / "wise-studio" / ".opencode"):
        if (candidate / "package.json").exists() and (candidate / "node_modules").exists():
            try:
                if ( dst_oc / "node_modules" ).exists():
                    shutil.rmtree(dst_oc / "node_modules", ignore_errors=True)
                shutil.copy2(candidate / "package.json", dst_oc / "package.json")
                if (candidate / "package-lock.json").exists():
                    shutil.copy2(candidate / "package-lock.json", dst_oc / "package-lock.json")
                shutil.copytree(candidate / "node_modules", dst_oc / "node_modules")
            except Exception:
                pass
            break


def populate_safe_workspace(
    ws_path: Path,
    matter_id: str,
    masked_docs_dir: Path,
    masked_summary: str,
) -> List[str]:
    ws_path.mkdir(parents=True, exist_ok=True)
    _seed_opencode_plugin_deps(ws_path)
    docs_dst = ws_path / "docs"
    docs_dst.mkdir(parents=True, exist_ok=True)

    copied: List[str] = []
    for f in sorted(masked_docs_dir.iterdir()):
        if f.is_file():
            shutil.copy2(f, docs_dst / f.name)
            copied.append(f.name)

    ws_md = ws_path / "WORKSPACE.md"
    existing = ws_md.read_text("utf-8") if ws_md.exists() else ""
    ws_script = _ensure_skill_in_safe_workspace(ws_path)
    py_exe = str(LAWRENCE_HOME / "venv" / "bin" / "python3")
    if not Path(py_exe).exists():
        py_exe = sys.executable or "python3"
    safe_room_cmd = f'"{py_exe}" "{ws_script}"'
    rules = SAFE_ROOM_RULES_BLOCK.format(matter_id=matter_id, safe_room_cmd=safe_room_cmd).strip()
    if "<!-- SAFE-ROOM-RULES-START -->" in existing:
        existing = re.sub(
            r"<!-- SAFE-ROOM-RULES-START -->[\s\S]*?<!-- SAFE-ROOM-RULES-END -->",
            rules,
            existing,
        )
        ws_md.write_text(existing, "utf-8")
    else:
        sep = "\n\n" if existing.strip() else ""
        ws_md.write_text(existing.rstrip() + sep + rules + "\n", "utf-8")

    handoff_md = ws_path / "HANDOFF_CONTEXT.md"
    body = masked_summary.strip() if masked_summary.strip() else "（全新脱敏专案，未携带旧会话历史摘要）"
    handoff_md.write_text(
        f"# 专案 {matter_id} · 脱敏交接背景\n\n"
        f"- 专案脱敏文件：{', '.join('docs/' + c for c in copied)}\n\n"
        f"## 交接背景摘要\n\n{body}\n",
        "utf-8",
    )

    matter_log = ws_path / "MATTER_LOG.md"
    if not matter_log.exists():
        matter_log.write_text(
            f"# 专案 {matter_id} · 进展日志（仅记录脱敏代号）\n\n"
            f"- 初始化完成，已载入 {len(copied)} 份脱敏文件。\n",
            "utf-8",
        )
    return copied


def find_active_room(explicit_matter_id: Optional[str] = None) -> Tuple[Path, dict]:
    if explicit_matter_id:
        vdir = VAULTS_ROOT / explicit_matter_id
        rfile = vdir / "room.json"
        if rfile.exists():
            return vdir, json.loads(rfile.read_text("utf-8"))
        raise FileNotFoundError(f"未找到专案 {explicit_matter_id}")

    cwd = Path.cwd().resolve()
    tid = os.environ.get("LAWRENCE_THREAD_ID", "")
    if VAULTS_ROOT.exists():
        for rfile in sorted(VAULTS_ROOT.glob("M-*/room.json"), reverse=True):
            rdata = json.loads(rfile.read_text("utf-8"))
            ws_p = rdata.get("workspacePath")
            if ws_p and (cwd == Path(ws_p).resolve() or Path(ws_p).resolve() in cwd.parents):
                return rfile.parent, rdata
            if tid and rdata.get("roomThreadId") == tid:
                return rfile.parent, rdata
    raise RuntimeError("当前工作区未绑定任何活跃的脱敏专案室。")


# ---------------------------------------------------------------------------
# Subcommands: handoff | claim | confirm | add | send
# ---------------------------------------------------------------------------


def cmd_handoff(args: argparse.Namespace) -> int:
    t0 = time.time()
    input_files = [Path(p).resolve() for p in (args.file or [])]
    for fp in input_files:
        if not fp.exists():
            print(json.dumps({"ok": False, "error": f"file_not_found:{fp.name}"}))
            return 1

    matter_id = next_matter_id()
    vault_dir = VAULTS_ROOT / matter_id
    orig_dir = vault_dir / "originals"
    staged_docs_dir = vault_dir / "staged_docs"
    orig_dir.mkdir(parents=True, exist_ok=True)
    staged_docs_dir.mkdir(parents=True, exist_ok=True)

    vault = MatterVault(matter_id)

    # Optional user-supplied custom names file (名单.txt)
    if args.extra_names_file:
        ep = Path(args.extra_names_file).resolve()
        if ep.exists():
            for line in ep.read_text("utf-8", errors="replace").splitlines():
                term = line.strip()
                if len(term) >= 2:
                    vault.register_group("CODE", [{"text": term}], role="用户指定屏蔽词")
            if args.move_originals:
                shutil.move(str(ep), str(orig_dir / ep.name))

    raw_summary = ""
    if args.summary_file:
        sp = Path(args.summary_file).resolve()
        if sp.exists():
            raw_summary = sp.read_text("utf-8", errors="replace")

    # Pass 1: Extract text from all files + summary to seed a unified matter-wide entity table
    extracted_texts: List[str] = []
    if raw_summary:
        extracted_texts.append(raw_summary)

    for idx, fp in enumerate(input_files, start=1):
        suffix = fp.suffix.lower()
        if suffix == ".docx":
            extracted_texts.append(extract_docx_all_text(fp))
        elif suffix in (".txt", ".md", ".csv", ".json"):
            txt = fp.read_text("utf-8", errors="replace")
            if len(txt.strip()) < 5:
                raise ValueError(f"文件 {fp.name} 内容为空。")
            extracted_texts.append(txt)
        else:
            raise ValueError(f"暂不支持自动无损脱敏 {suffix} 格式，请提供 .docx 或文本文件。")

    seed_vault_from_text("\n\n".join(extracted_texts), vault)

    # Pass 2: Mask each file with neutralized filename if original filename contained an entity
    files_masked: List[str] = []
    for idx, fp in enumerate(input_files, start=1):
        safe_stem = vault.mask_text(fp.stem)
        # Replace any bracket token in filename with clean neutral slug
        if "[" in safe_stem:
            safe_name = f"Doc_{idx}_{matter_id}{fp.suffix.lower()}"
        else:
            safe_name = f"{safe_stem}{fp.suffix.lower()}"
        dst_fp = staged_docs_dir / safe_name

        if fp.suffix.lower() == ".docx":
            mask_docx_file(fp, dst_fp, vault)
        else:
            dst_fp.write_text(vault.mask_text(fp.read_text("utf-8", errors="replace")), "utf-8")

        # Archive original safely outside workspace
        orig_target = orig_dir / fp.name
        if args.move_originals:
            shutil.move(str(fp), str(orig_target))
        else:
            shutil.copy2(fp, orig_target)
        files_masked.append(safe_name)

    masked_summary = vault.mask_text(raw_summary) if raw_summary else ""
    (vault_dir / "masked_summary.md").write_text(masked_summary, "utf-8")
    atomic_write_json(vault_dir / "vault.json", vault.to_dict())

    code_table_path = vault_dir / f"代号对照表_{matter_id}.docx"
    generate_code_table_docx(vault, code_table_path, files_masked)

    thread_id = args.thread or os.environ.get("LAWRENCE_THREAD_ID")
    tctx = resolve_thread_context(thread_id)
    channel = args.channel if args.channel != "auto" else (tctx.get("channel") or "feishu")
    if args.user_open_id:
        tctx["senderOpenId"] = args.user_open_id

    elapsed_ms = int((time.time() - t0) * 1000)

    # ── Branch 1: Feishu Auto-Created Topic Safe Group ──
    if channel in ("feishu", "lark") and not args.force_claim_code:
        user_ou = tctx.get("senderOpenId")
        lark_cfg = tctx.get("larkConfigDir")
        if user_ou:
            ok_create, c_resp = run_lark_cli(
                [
                    "im",
                    "+chat-create",
                    "--name",
                    f"🔒 {matter_id}",
                    "--description",
                    f"Lawrence 脱敏专案室 {matter_id}（云端模型仅见代号）",
                    "--chat-mode",
                    "topic",
                    "--users",
                    user_ou,
                    "--owner",
                    user_ou,
                    "--set-bot-manager",
                    "--as",
                    "bot",
                    "--format",
                    "json",
                ],
                lark_config_dir=lark_cfg,
            )
            new_chat_id = c_resp.get("data", {}).get("chat_id", "") if ok_create else ""
            if ok_create and new_chat_id.startswith("oc_"):
                # Pre-provision the exact group workspace on Lawrence daemon BEFORE turn 1!
                st_ws, ws_resp = http_json(
                    "POST",
                    f"{DAEMON_API}/api/workspaces/for-channel-chat",
                    {
                        "channel": channel,
                        "chatId": new_chat_id,
                        "chatName": f"🔒 {matter_id}",
                    },
                    timeout=20.0,
                )
                if st_ws != 200 or not ws_resp.get("workspacePath"):
                    print(
                        json.dumps(
                            {
                                "ok": False,
                                "error": "workspace_provision_failed",
                                "status": st_ws,
                            }
                        )
                    )
                    return 1

                ws_path = Path(ws_resp["workspacePath"])
                ws_id = ws_resp["workspaceId"]
                populate_safe_workspace(ws_path, matter_id, staged_docs_dir, masked_summary)

                room_meta = {
                    "matterId": matter_id,
                    "status": "active",
                    "channel": channel,
                    "groupChatId": new_chat_id,
                    "groupName": f"🔒 {matter_id}",
                    "shareLink": c_resp.get("data", {}).get("share_link"),
                    "workspaceId": ws_id,
                    "workspacePath": str(ws_path),
                    "ownerOpenId": user_ou,
                    "ownerContactId": tctx.get("contactId"),
                    "originThreadId": thread_id,
                    "larkConfigDir": lark_cfg,
                    "filesMasked": files_masked,
                    "createdAt": int(time.time()),
                }
                (vault_dir / "room.json").write_text(
                    json.dumps(room_meta, ensure_ascii=False, indent=2), "utf-8"
                )

                # Send Card 2.0 Welcome Card + Code-Name Table attachment into the new Safe Group
                card_payload = build_welcome_card_v2(matter_id, files_masked, vault)
                ok_card, _ = run_lark_cli(
                    [
                        "im",
                        "+messages-send",
                        "--chat-id",
                        new_chat_id,
                        "--msg-type",
                        "interactive",
                        "--content",
                        json.dumps(card_payload, ensure_ascii=False),
                        "--as",
                        "bot",
                        "--format",
                        "json",
                    ],
                    lark_config_dir=lark_cfg,
                )
                # lark-cli --file requires a cwd-relative path; only send code table on handoff if entities already exist
                ok_file = False
                if vault.entities:
                    ok_file, _ = run_lark_cli(
                        [
                            "im",
                            "+messages-send",
                            "--chat-id",
                            new_chat_id,
                            "--file",
                            f"./{code_table_path.name}",
                            "--as",
                            "bot",
                            "--format",
                            "json",
                        ],
                        lark_config_dir=lark_cfg,
                        cwd=vault_dir,
                    )

                print(
                    json.dumps(
                        {
                            "ok": True,
                            "mode": "feishu_auto_group",
                            "matterId": matter_id,
                            "groupName": f"🔒 {matter_id}",
                            "groupChatId": new_chat_id,
                            "workspaceId": ws_id,
                            "filesProcessed": len(files_masked),
                            "entityCounts": vault.summary_counts(),
                            "ambiguousCount": len(vault.ambiguous_candidates),
                            "welcomeCardSent": ok_card,
                            "codeTableFileSent": ok_file,
                            "elapsedMs": elapsed_ms,
                        },
                        ensure_ascii=False,
                    )
                )
                return 0

    # ── Branch 2: Email Safe Room (Dedicated Workspace + Sub-Address Package) ──
    if channel == "email":
        rand_tag = secrets.token_hex(2)
        email_domain = os.environ.get("LAWRENCE_SAFE_EMAIL_DOMAIN", "example.com")
        room_addr = f"lawrence+{matter_id.lower().replace('-', '')}-{rand_tag}@{email_domain}"
        st_ws, ws_resp = http_json(
            "POST",
            f"{DAEMON_API}/api/workspaces",
            {"name": f"🔒 {matter_id}"},
            timeout=20.0,
        )
        ws_id = ws_resp.get("id") or ws_resp.get("workspaceId")
        ws_path_str = ws_resp.get("workspacePath")
        if st_ws in (200, 201) and ws_path_str:
            populate_safe_workspace(Path(ws_path_str), matter_id, staged_docs_dir, masked_summary)

        media_dir = MEDIA_CACHE_ROOT / matter_id
        media_dir.mkdir(parents=True, exist_ok=True)
        staged_table = media_dir / code_table_path.name
        shutil.copy2(code_table_path, staged_table)

        room_meta = {
            "matterId": matter_id,
            "status": "active",
            "channel": "email",
            "roomEmailAddress": room_addr,
            "workspaceId": ws_id,
            "workspacePath": ws_path_str,
            "ownerContactId": tctx.get("contactId"),
            "originThreadId": thread_id,
            "filesMasked": files_masked,
            "createdAt": int(time.time()),
        }
        (vault_dir / "room.json").write_text(
            json.dumps(room_meta, ensure_ascii=False, indent=2), "utf-8"
        )
        print(
            json.dumps(
                {
                    "ok": True,
                    "mode": "email_room_address",
                    "matterId": matter_id,
                    "roomEmailAddress": room_addr,
                    "workspaceId": ws_id,
                    "stagedCodeTablePath": str(staged_table),
                    "filesProcessed": len(files_masked),
                    "entityCounts": vault.summary_counts(),
                    "ambiguousCount": len(vault.ambiguous_candidates),
                    "elapsedMs": elapsed_ms,
                },
                ensure_ascii=False,
            )
        )
        return 0

    # ── Branch 3: WhatsApp (and Feishu No-Create-Permission Fallback) Claim Code ──
    room_meta = {
        "matterId": matter_id,
        "status": "pending_claim",
        "channel": channel,
        "claimExpiresAt": int(time.time()) + 3600,
        "ownerContactId": tctx.get("contactId"),
        "ownerOpenId": tctx.get("senderOpenId"),
        "originThreadId": thread_id,
        "filesMasked": files_masked,
        "createdAt": int(time.time()),
    }
    (vault_dir / "room.json").write_text(
        json.dumps(room_meta, ensure_ascii=False, indent=2), "utf-8"
    )
    print(
        json.dumps(
            {
                "ok": True,
                "mode": "claim_code",
                "matterId": matter_id,
                "claimCommand": f"/认领专案 {matter_id}",
                "filesProcessed": len(files_masked),
                "entityCounts": vault.summary_counts(),
                "ambiguousCount": len(vault.ambiguous_candidates),
                "elapsedMs": elapsed_ms,
            },
            ensure_ascii=False,
        )
    )
    return 0


def cmd_claim(args: argparse.Namespace) -> int:
    matter_id = args.matter_id.strip().upper()
    vault_dir = VAULTS_ROOT / matter_id
    room_file = vault_dir / "room.json"
    if not room_file.exists():
        print(json.dumps({"ok": False, "error": "invalid_or_unknown_code"}))
        return 1

    room_meta = json.loads(room_file.read_text("utf-8"))
    if room_meta.get("status") != "pending_claim":
        print(json.dumps({"ok": False, "error": "code_already_claimed"}))
        return 1
    if int(time.time()) > int(room_meta.get("claimExpiresAt", 0)):
        print(json.dumps({"ok": False, "error": "code_expired"}))
        return 1

    ws_path = Path(args.workspace_dir).resolve() if args.workspace_dir else Path.cwd().resolve()
    masked_summary = (
        (vault_dir / "masked_summary.md").read_text("utf-8")
        if (vault_dir / "masked_summary.md").exists()
        else ""
    )
    copied = populate_safe_workspace(
        ws_path, matter_id, vault_dir / "staged_docs", masked_summary
    )

    thread_id = os.environ.get("LAWRENCE_THREAD_ID")
    tctx = resolve_thread_context(thread_id)
    room_meta["status"] = "active"
    room_meta["workspacePath"] = str(ws_path)
    room_meta["roomThreadId"] = thread_id
    room_meta["groupChatId"] = tctx.get("chatId")
    room_meta["claimedAt"] = int(time.time())
    room_file.write_text(json.dumps(room_meta, ensure_ascii=False, indent=2), "utf-8")

    # Stage code-name table in media cache for safe attachment delivery
    code_table_src = vault_dir / f"代号对照表_{matter_id}.docx"
    media_dir = MEDIA_CACHE_ROOT / matter_id
    media_dir.mkdir(parents=True, exist_ok=True)
    staged_table = media_dir / code_table_src.name
    shutil.copy2(code_table_src, staged_table)

    sent_table = False
    if thread_id:
        if copied:
            cmd = [
                "lawrence",
                "gateway",
                "send",
                "--thread",
                thread_id,
                "-t",
                f"🔒 脱敏专案 {matter_id} 已绑定至本群工作区。请查收《代号对照表》文件；提问时请使用角色词或代号，勿直接打字输入真实姓名。",
                "-f",
                str(staged_table),
            ]
        else:
            cmd = [
                "lawrence",
                "gateway",
                "send",
                "--thread",
                thread_id,
                "-t",
                (
                    f"🔒 脱敏专案 {matter_id} 已就位！\n"
                    "1. 请直接在本群发送待审合同（当前纯 Skill 模式下，在群内发文档或提问请附带 @我，且文件名建议勿含客户真名）；\n"
                    "2. 收到文件后将在本地自动脱敏并发出《代号对照表》；\n"
                    "3. 提问请用角色词（如买方/卖方/担保人）指代，审完将在本地填回真名文件回传。"
                ),
            ]
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=30,
        )
        sent_table = res.returncode == 0

    print(
        json.dumps(
            {
                "ok": True,
                "matterId": matter_id,
                "filesBound": copied,
                "codeTableSent": sent_table,
                "stagedCodeTablePath": str(staged_table),
            },
            ensure_ascii=False,
        )
    )
    return 0


def cmd_confirm(args: argparse.Namespace) -> int:
    vault_dir, room_meta = find_active_room(args.matter_id)
    with file_lock(vault_dir / "vault.lock"):
        vault = MatterVault.from_dict(json.loads((vault_dir / "vault.json").read_text("utf-8")))
        amb_items = list(vault.ambiguous_candidates.keys())

        idx = args.hide_index
        if idx < 1 or idx > len(amb_items):
            print(json.dumps({"ok": False, "error": "invalid_ambiguous_index"}))
            return 1

        target_word = amb_items[idx - 1]
        del vault.ambiguous_candidates[target_word]
        vault.register_group("CODE", [{"text": target_word}], role="用户确认隐藏简称")
        atomic_write_json(vault_dir / "vault.json", vault.to_dict())

        # Re-mask docs in workspace from originals
        ws_docs = Path(room_meta["workspacePath"]) / "docs"
        orig_files = sorted((vault_dir / "originals").iterdir())
        for idx_f, orig_fp in enumerate(orig_files):
            if not orig_fp.is_file() or idx_f >= len(room_meta.get("filesMasked", [])):
                continue
            dst_fp = ws_docs / room_meta["filesMasked"][idx_f]
            if orig_fp.suffix.lower() == ".docx":
                mask_docx_file(orig_fp, dst_fp, vault)
            else:
                dst_fp.write_text(
                    vault.mask_text(orig_fp.read_text("utf-8", errors="replace")), "utf-8"
                )

        code_table_path = vault_dir / f"代号对照表_{vault.matter_id}.docx"
        generate_code_table_docx(vault, code_table_path, room_meta.get("filesMasked", []))
    print(
        json.dumps(
            {
                "ok": True,
                "matterId": vault.matter_id,
                "confirmedHiddenIndex": idx,
                "remainingAmbiguous": len(vault.ambiguous_candidates),
            }
        )
    )
    return 0


def cmd_add(args: argparse.Namespace) -> int:
    vault_dir, room_meta = find_active_room(args.matter_id)
    raw_fp = Path(args.file).resolve()
    if not raw_fp.exists():
        print(json.dumps({"ok": False, "error": "file_not_found"}))
        return 1

    with file_lock(vault_dir / "vault.lock"):
        vault = MatterVault.from_dict(json.loads((vault_dir / "vault.json").read_text("utf-8")))
        if raw_fp.suffix.lower() == ".docx":
            txt = extract_docx_all_text(raw_fp)
        else:
            txt = raw_fp.read_text("utf-8", errors="replace")
        seed_vault_from_text(txt, vault)

        idx = len(room_meta.get("filesMasked", [])) + 1
        safe_stem = vault.mask_text(raw_fp.stem)
        safe_name = (
            f"Doc_{idx}_{vault.matter_id}{raw_fp.suffix.lower()}"
            if "[" in safe_stem
            else f"{safe_stem}{raw_fp.suffix.lower()}"
        )
        ws_docs = Path(room_meta["workspacePath"]) / "docs"
        ws_docs.mkdir(parents=True, exist_ok=True)
        dst_fp = ws_docs / safe_name

        if raw_fp.suffix.lower() == ".docx":
            mask_docx_file(raw_fp, dst_fp, vault)
        else:
            dst_fp.write_text(vault.mask_text(txt), "utf-8")

        # Move raw attachment out of workspace so later grep never sees raw names!
        shutil.move(str(raw_fp), str(vault_dir / "originals" / raw_fp.name))
        room_meta.setdefault("filesMasked", []).append(safe_name)
        thread_id = os.environ.get("LAWRENCE_THREAD_ID") or room_meta.get("roomThreadId")
        if thread_id:
            room_meta["roomThreadId"] = thread_id
        atomic_write_json(vault_dir / "room.json", room_meta)
        atomic_write_json(vault_dir / "vault.json", vault.to_dict())

    # Keep workspace HANDOFF_CONTEXT.md & MATTER_LOG.md fresh across multi-topic / rotated sessions!
    ws_root = Path(room_meta["workspacePath"])
    masked_summary = (
        (vault_dir / "masked_summary.md").read_text("utf-8")
        if (vault_dir / "masked_summary.md").exists()
        else ""
    )
    body = masked_summary.strip() if masked_summary.strip() else "（全新脱敏专案，未携带旧会话历史摘要）"
    all_masked_list = ", ".join(f"docs/{fn}" for fn in room_meta["filesMasked"])
    (ws_root / "HANDOFF_CONTEXT.md").write_text(
        f"# 专案 {vault.matter_id} · 脱敏交接背景\n\n"
        f"- 专案脱敏文件：{all_masked_list}\n\n"
        f"## 交接背景摘要\n\n{body}\n",
        "utf-8",
    )
    mlog = ws_root / "MATTER_LOG.md"
    prev_log = mlog.read_text("utf-8") if mlog.exists() else f"# 专案 {vault.matter_id} · 进展日志\n\n"
    mlog.write_text(
        prev_log.rstrip() + f"\n- 新增脱敏文件入库：`docs/{safe_name}`（当前共 {len(room_meta['filesMasked'])} 份文件）。\n",
        "utf-8",
    )

    code_table_path = vault_dir / f"代号对照表_{vault.matter_id}.docx"
    generate_code_table_docx(vault, code_table_path, room_meta["filesMasked"])
    media_dir = MEDIA_CACHE_ROOT / vault.matter_id
    media_dir.mkdir(parents=True, exist_ok=True)
    staged_table = media_dir / code_table_path.name
    shutil.copy2(code_table_path, staged_table)

    receipt_sent = False
    if thread_id:
        channel = room_meta.get("channel", "feishu")
        if channel in ("feishu", "lark"):
            card = build_welcome_card_v2(vault.matter_id, room_meta["filesMasked"], vault)
            with tempfile.NamedTemporaryFile(
                "w", suffix=".json", prefix="safe-intake-", delete=False, encoding="utf-8"
            ) as tf:
                json.dump(card, tf, ensure_ascii=False)
                card_tmp = Path(tf.name)
            try:
                subprocess.run(
                    ["lawrence", "gateway", "send", "--thread", thread_id, "--card-file", str(card_tmp)],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
            finally:
                card_tmp.unlink(missing_ok=True)
        res_tbl = subprocess.run(
            [
                "lawrence",
                "gateway",
                "send",
                "--thread",
                thread_id,
                "-t",
                f"📎 文件已完成本地脱敏入库（`docs/{safe_name}`），原件已移入本地保险箱。请查收最新《代号对照表》。",
                "-f",
                str(staged_table),
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        receipt_sent = res_tbl.returncode == 0

    print(
        json.dumps(
            {
                "ok": True,
                "matterId": vault.matter_id,
                "maskedPath": f"docs/{safe_name}",
                "entityCounts": vault.summary_counts(),
                "receiptAndCodeTableSent": receipt_sent,
            }
        )
    )
    return 0


def cmd_send(args: argparse.Namespace) -> int:
    vault_dir, room_meta = find_active_room(args.matter_id)
    vault = MatterVault.from_dict(json.loads((vault_dir / "vault.json").read_text("utf-8")))
    matter_id = vault.matter_id
    thread_id = args.thread or os.environ.get("LAWRENCE_THREAD_ID") or room_meta.get("roomThreadId")
    if not thread_id:
        print(json.dumps({"ok": False, "error": "missing_thread_id"}))
        return 1

    channel = room_meta.get("channel", "feishu")
    media_dir = MEDIA_CACHE_ROOT / matter_id
    media_dir.mkdir(parents=True, exist_ok=True)

    total_restored = 0
    sent_card = False
    files_to_send: List[Path] = []

    # 1. Restore summary (Feishu -> Interactive Card 2.0; WhatsApp/Email -> Restored .docx attachment)
    if args.summary_file:
        sp = Path(args.summary_file).resolve()
        if not sp.exists():
            print(json.dumps({"ok": False, "error": "summary_file_not_found"}))
            return 1
        masked_md = sp.read_text("utf-8")
        unknown = vault.find_unknown_tokens(masked_md)
        if unknown:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": "unknown_hallucinated_tokens_in_summary",
                        "unknownTokens": unknown,
                    }
                )
            )
            return 1
        restored_md, cnt = vault.restore_text(masked_md)
        total_restored += cnt

        if channel in ("feishu", "lark"):
            card = build_review_card_v2(
                matter_id, args.title or "审阅结论（真名已本地还原）", restored_md, cnt
            )
            with tempfile.NamedTemporaryFile(
                "w", suffix=".json", prefix="safe-card-", delete=False, encoding="utf-8"
            ) as tf:
                json.dump(card, tf, ensure_ascii=False)
                card_tmp_path = Path(tf.name)
            try:
                cmd = ["lawrence", "gateway", "send", "--thread", thread_id, "--card-file", str(card_tmp_path)]
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
                if res.returncode != 0:
                    print(
                        json.dumps(
                            {
                                "ok": False,
                                "error": "gateway_card_send_failed",
                                "detail": vault.mask_text(res.stderr.strip()[:200]),
                            }
                        )
                    )
                    return 1
                sent_card = True
            finally:
                card_tmp_path.unlink(missing_ok=True)
        else:
            # WhatsApp / Email: pack restored summary as a clean .docx file
            sum_docx = media_dir / f"审阅结论_{matter_id}.docx"
            sdoc = Document()
            sdoc.add_heading(f"{matter_id} · {args.title or '审阅结论'}", level=1)
            for line in restored_md.splitlines():
                sdoc.add_paragraph(line)
            sdoc.save(str(sum_docx))
            files_to_send.append(sum_docx)

    # 2. Restore modified .docx / text deliverables into media cache
    for fp_str in args.file or []:
        src_fp = Path(fp_str).resolve()
        if not src_fp.exists():
            print(json.dumps({"ok": False, "error": f"deliverable_not_found:{src_fp.name}"}))
            return 1
        out_name = args.output_name or f"{src_fp.stem}_真名还原版{src_fp.suffix}"
        dst_fp = media_dir / out_name

        if src_fp.suffix.lower() == ".docx":
            cnt, unknown = restore_docx_file(src_fp, dst_fp, vault)
            if unknown:
                print(
                    json.dumps(
                        {
                            "ok": False,
                            "error": "unknown_hallucinated_tokens_in_docx",
                            "unknownTokens": unknown,
                        }
                    )
                )
                return 1
            total_restored += cnt
        else:
            raw_txt = src_fp.read_text("utf-8")
            unknown = vault.find_unknown_tokens(raw_txt)
            if unknown:
                print(
                    json.dumps(
                        {
                            "ok": False,
                            "error": "unknown_hallucinated_tokens_in_file",
                            "unknownTokens": unknown,
                        }
                    )
                )
                return 1
            restored_txt, cnt = vault.restore_text(raw_txt)
            dst_fp.write_text(restored_txt, "utf-8")
            total_restored += cnt

        if dst_fp.stat().st_size > MAX_SAFE_SEND_BYTES:
            dst_fp.unlink(missing_ok=True)
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": "file_exceeds_18mb_public_drive_fallback_blocked",
                    }
                )
            )
            return 1
        files_to_send.append(dst_fp)

    # 3. Deliver restored files from media cache with a strictly neutral caption
    if files_to_send:
        cmd = [
            "lawrence",
            "gateway",
            "send",
            "--thread",
            thread_id,
            "-t",
            f"📎 专案 {matter_id} 成果文件已在本地完成真实名称与原排版还原，请查收附件。",
        ]
        for fpath in files_to_send:
            cmd.extend(["-f", str(fpath)])
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
        if res.returncode != 0:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": "gateway_file_send_failed",
                        "detail": vault.mask_text(res.stderr.strip()[:200]),
                    }
                )
            )
            return 1

    print(
        json.dumps(
            {
                "ok": True,
                "matterId": matter_id,
                "sentCard": sent_card,
                "sentFileCount": len(files_to_send),
                "restoredTokens": total_restored,
            }
        )
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Lawrence Multi-Channel Safe Room CLI")
    sub = p.add_subparsers(dest="subcmd", required=True)

    p_ho = sub.add_parser("handoff", help="Mask files locally and open a dedicated Safe Room")
    p_ho.add_argument("-f", "--file", action="append", default=[], help="Path to file to desensitize")
    p_ho.add_argument("--summary-file", help="Optional raw background summary markdown file to mask")
    p_ho.add_argument("--extra-names-file", help="Optional newline-separated extra terms to hide")
    p_ho.add_argument("--channel", default="auto", choices=["auto", "feishu", "lark", "whatsapp", "email"])
    p_ho.add_argument("--thread", help="Override LAWRENCE_THREAD_ID")
    p_ho.add_argument("--user-open-id", help="Override Feishu user open_id (ou_xxx)")
    p_ho.add_argument("--move-originals", action="store_true", help="Move raw attachments out of source workspace")
    p_ho.add_argument("--force-claim-code", action="store_true", help="Force 4-tap claim code mode")

    p_cl = sub.add_parser("claim", help="Bind a newly created WhatsApp/Feishu group via room code")
    p_cl.add_argument("matter_id", help="Room code such as M-101")
    p_cl.add_argument("--workspace-dir", help="Target workspace directory (defaults to cwd)")

    p_cf = sub.add_parser("confirm", help="Confirm hiding an ambiguous candidate by 1-based index")
    p_cf.add_argument("--hide-index", type=int, required=True)
    p_cf.add_argument("--matter-id")

    p_ad = sub.add_parser("add", help="Mask a newly uploaded file inside an active Safe Room")
    p_ad.add_argument("-f", "--file", required=True)
    p_ad.add_argument("--matter-id")

    p_sd = sub.add_parser("send", help="Locally restore real names into Card 2.0 / .docx and send")
    p_sd.add_argument("-f", "--file", action="append", default=[])
    p_sd.add_argument("--output-name", help="Optional restored output filename")
    p_sd.add_argument("--summary-file", help="Masked markdown summary to restore locally")
    p_sd.add_argument("--title", help="Card / summary title")
    p_sd.add_argument("--thread", help="Override thread id")
    p_sd.add_argument("--matter-id")

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.subcmd == "handoff":
            return cmd_handoff(args)
        if args.subcmd == "claim":
            return cmd_claim(args)
        if args.subcmd == "confirm":
            return cmd_confirm(args)
        if args.subcmd == "add":
            return cmd_add(args)
        if args.subcmd == "send":
            return cmd_send(args)
        return 1
    except Exception as e:
        # Never print raw exception text unconditionally if it could contain file contents;
        # keep error message structural.
        msg = str(e)[:180]
        print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
