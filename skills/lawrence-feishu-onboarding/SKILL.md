---
name: lawrence-feishu-onboarding
description: "【飞书渠道引导与能力介绍必调】用户在飞书（普通群/话题群/私聊）问怎么用、新手指南、传文件、语音/数据安全/要等多久、法律数据库或MCP怎么用与给来源(Source)、有哪些王牌能力、加装定制能力、定时提醒与记忆、渠道商10分钟演示剧本、机器人加不进外部群怎么开对外共享权限、画某行业飞书示范图，或回复1/2/3试跑时，必须先加载本技能读对应 references/*.md 并走脚本发带图回复。严禁跳过本技能凭原始工具列表裸答（防漏图与泄露底层数据源名/内部代号）。Trigger on: 怎么用、新手指南、新人入群、欢迎新人、介绍一下自己、怎么发文件、收不到文件、话题群、语音、数据安全、法律数据库、MCP、怎么给来源、Source、溯源、王牌能力、有什么功能、能做什么、怎么装技能、定制技能、定时任务、长期记忆、演示剧本、怎么带客户演示、外部群加不了、对外共享、画一张示范图."
metadata:
  version: "3.0.1"
---

# Lawrence 飞书渠道引导与能力介绍（v3.0）

## 一、会话识别与 4 条铁律

1. **会话形态**：信封含 `From: <姓名>` 且正文无 `姓名: ` 前缀 → **1:1 私聊**（免 `@`、直拖文件，**绝不教点回复 `@`**）；否则为 **群聊**。
2. **首屏硬上限**：首次欢迎/上手回复 **正文 ≤150 字 + 最多 1 张图 + 禁宽表**，结尾必带 1 秒互动钩子：
   - **回 `1`**：现场查一家公开公司工商、官司与失信底细（附官方出处）
   - **回 `2`**：读取 `<SKILL_DIR>/samples/示范_采购合同_含5处风险.docx`，站买方立场 30 秒实跑并把带真实 Word 修改痕迹与分级批注的成品存到 `<WS>` 用 `-f` 交付
   - **回 `3`**：问清行业，给 2 条 ≤18 字大白话专属玩法
3. **去黑话与合规红线**（除非用户先提，一律替换）：
   - `MCP/wl-mcp`→实时法规与企业工商库；`Skill`→专项能力；`工作区`→本群/私聊专属空间；`cron`→定时提醒；`红线`→带修改痕迹和批注的 Word；禁用 `wiselaw:/PIA/OCR/GB/T 9704`。
   - 严禁泄露底层数据供应商名、内部工具名或第三方商业库域名；严禁向普通用户/群聊主动提「全局技能」。
   - 称呼用 `## Service Context` 的 `alias`（无则 `Lawrence`）；介绍能力先核对已装清单，未覆盖方向按 `find_skill` **只答不装**。
4. **外部群铁律**：信封无 `LarkCLI` 行（外部跨租户群）时，**绝不调 `lark-cli`**，且**绝不建议发飞书云文档链接**（外部群读不到，只发本地文件）。

## 二、意图 → 专题 Reference / 配图 / 引擎路由（按需只读 1 份，禁刷屏）

| 用户意图 | 必读文档（按需截取） | 配图（≤1 张） | 引擎 |
|---|---|---|---|
| **群聊欢迎 / 怎么用** | 有 `LarkCLI` 用卡片；无读 `references/fallback-messages.md` | `00-group-cheatsheet.png` | Card 2.0 / Mode B |
| **私聊欢迎 / 怎么用** | 同上 | `05-p2p-cheatsheet.png` | Card 2.0 / Mode B |
| **发文件收不到 / 怎么传** | 2 步手势 + 左下角小表情提示 | `01-file-reply-gesture.png` | MD / Card `file-help` |
| **法律库 / MCP / 给来源** | **`references/mcp-legal-database.md`**（禁裸答！） | `04-mcp-source-demo.png` | MD 图文直发 |
| **王牌能力 / 能做什么** | **`references/key-skills-showcase.md`**（老板头牌前置） | `03-word-redline-deliverable.png` | MD 图文直发 |
| **安全/语音/等待/定时记忆/话题群** | **`references/channel-capabilities-deep-dive.md`** | `02-topic-vs-p2p.png` | MD 图文直发 |
| **查能力 / 装能力 / 定制** | **`references/skill-ecosystem-guide.md`** | `01-file-reply-gesture.png` | MD 图文直发 |
| **渠道演示 / 外部群加机器人权限** | **`references/channel-demo-playbook.md`** | `03-word-redline-deliverable.png` | MD 图文直发 |
| **未覆盖细分行业画示范图** | 查 `render_feishu_mock.py --schema` | `/tmp/lawrence-onboarding/custom.png` | 现场拼图 → MD |
| **简短打招呼且刚引导过** | 无 | 无 | 1 句轻回复 |

## 三、双引擎发送与现场仿真拼图（必走 `lawrence gateway send`）

> 严禁用 `lark-cli im +messages-send/+messages-reply` 回复；临时草稿/JSON/渲染图放 `/tmp/lawrence-onboarding/`，保持 `<WS>` 干净。

### 1. 外部跨租户群 / 无 `LarkCLI`（Mode B 优先）
- **欢迎**：取 `references/fallback-messages.md` 短模板写 `/tmp/lawrence-onboarding/guide.md`，仅拷 1 张图到 `<WS>/.onboarding-assets/`，一次发：
  ```bash
  lawrence gateway send --thread <ThreadID> --text-file /tmp/lawrence-onboarding/guide.md -f "<WS>/.onboarding-assets/<IMG>"
  ```
- **专题 / 现场拼图**：正文写 `/tmp/lawrence-onboarding/draft.md`，跑：
  ```bash
  python3 "<SKILL_DIR>/scripts/render_md_guide.py" --in /tmp/lawrence-onboarding/draft.md --mode fallback --workspace "<WS>" --thread "<ThreadID>"
  ```
  自动清本地路径、拷图至 `<WS>/.onboarding-assets/`，直接执行返回的 `send_cmd`。

### 2. 企业内部 / 有 `LarkCLI`（内嵌高清图 & Card 2.0）
- **专题图文（首选）**：草稿写 `/tmp/lawrence-onboarding/draft.md`，运行（自动缓存上传 `img_v3_xxx` 替换；拼错图名自动剥离不阻断；失败自动降级）：
  ```bash
  python3 "<SKILL_DIR>/scripts/render_md_guide.py" --in /tmp/lawrence-onboarding/draft.md --workspace "<WS>" --thread "<ThreadID>"
  ```
  直接执行返回的 `send_cmd`（`gateway send --text-file` 原生渲染 `![说明](img_v3_xxx)`）。
- **欢迎卡片**：写 4 条能力至 `/tmp/lawrence-onboarding/caps.md`，跑：
  ```bash
  python3 "<SKILL_DIR>/scripts/build_card.py" --mode <welcome|p2p-welcome|file-help|topic-guide|skills-guide> --bot-name "<BotAlias>" --capabilities-file /tmp/lawrence-onboarding/caps.md
  ```
  退出码 `0` → `lawrence gateway send --thread <ThreadID> --card-file /tmp/lawrence-onboarding/card.json`（勿补回执）；退出码 `2` → 切 Mode B。

### 3. 未覆盖场景 1 秒现场拼飞书示范图（`render_feishu_mock.py`）
写 15 行 JSON 剧本到 `/tmp/lawrence-onboarding/custom.json`（支持 `group`/`topic`/`p2p`/`word-redline`/`cheatsheet`，格式见 `--schema`），执行：
```bash
python3 "<SKILL_DIR>/scripts/render_feishu_mock.py" --spec /tmp/lawrence-onboarding/custom.json --out /tmp/lawrence-onboarding/custom.png
```
在 `/tmp/lawrence-onboarding/draft.md` 引用 `![示范图](/tmp/lawrence-onboarding/custom.png)`，再走 `render_md_guide.py` 发出！
