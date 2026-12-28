---
name: safe-room
description: "脱敏专案室与脱敏转交（/脱敏转交、/认领专案、脱敏审合同、保密专案群）：收到「/脱敏转交」时立即自动拉起飞书脱敏专案话题群（已就位欢迎卡直接落在新群内）、生成 WhatsApp 专案认领码或邮件专案工作区，在本地对中英文（新加坡/香港/内地）合同执行无损 OOXML 脱敏并自动输出《代号对照表》，在交付成果时于本地自动填回真实名称与原排版（含 Word 修订痕迹与批注）。当用户发送「/脱敏转交」「开脱敏专案」「/认领专案 M-xxx」或在「🔒 M-xxx」脱敏专案室中上传文件、要求审阅修订并回传真名 Word 时必须立即加载本技能。"
metadata:
  version: "1.0.0"
---

# 脱敏专案室与转交（Safe Room & Desensitize-Handoff）

本技能提供**按需开启、用户自主抉择、零常驻内存负担**的本地脱敏专案室工作流（支持新加坡 / 香港 / 中国内地中英繁三语合同、证件号校验位与 Word 修订批注无损还原）。

> 调用说明：下方命令中的 `<SKILL_DIR>` 请替换为加载本 Skill 时系统注入的 Base directory 绝对路径（同时兼容 `--scope global` 全局安装与 `-w <ws-id>` 工作区安装）。

## 核心铁律（执行前必读，违反即泄密）

1. **收到 `/脱敏转交` 时，必须当场直接建群就位——不追问、不等文件！**
   - 只要用户发送 `/脱敏转交`（哪怕只有这四个字、没有任何文件），**第一步直接执行 `safe_room.py handoff` 自动拉起新群**，不要先停下来反问“带不带背景”或“请先传文件”！让“已就位，请上传合同”直接出现在**新建的 `🔒 M-xxx` 专案群里**。
   - 仅当用户在 `/脱敏转交` 消息里**明确要求携带前文背景**（如“/脱敏转交 带上刚才聊的背景”）时，才把前文讨论的立场与待决问题写入 `./handoff_raw_summary.md` 传给 `--summary-file`（执行完立即删掉该临时文件）；否则一律默认按全新干净专案直接拉群。
   - 若用户发 `/脱敏转交` 时恰好随消息附带了文件，**严禁调用 `read`/`grep` 读取原文件**，直接把路径传给 `safe_room.py handoff --file <路径> --move-originals` 一并脱敏带入新群。
2. **在 `🔒 M-xxx` 专案群内收到新上传附件时，先调 `safe_room.py add` 再阅读！**
   - 严禁直接 `read` 位于 `.lawrence/uploads/...` 的原始附件！必须第一步运行 `safe_room.py add --file "<原始路径>"` 将原件移入保险箱、生成 `docs/<文件名>` 脱敏副本并自动发出《代号对照表》，随后只读 `docs/` 下的脱敏副本。
3. **绝不触碰保险箱与媒体缓存，绝不跨区搜索**：
   - 严禁读取或列出 `~/.lawrence/safe-vaults/` 与 `~/.lawrence/.cache/media/`；专案室内严禁调用 `cross_workspace_search` 或 `cross_workspace_chat_search`。

---

## 场景一：用户发起 `/脱敏转交`（立即自动拉起新群）

### 1. 立即执行建群脚本

```bash
PY_BIN="$([ -x ~/.lawrence/venv/bin/python3 ] && echo ~/.lawrence/venv/bin/python3 || echo python3)"

# 默认：用户只发了 /脱敏转交 —— 0 文件直接自动建新群，欢迎卡直接落在新群内！
"$PY_BIN" "<SKILL_DIR>/scripts/safe_room.py" handoff

# 若用户明确要求带前文背景：追加 --summary-file ./handoff_raw_summary.md（跑完即删）
# 若用户恰好同时附带了文件：追加 --file "<消息中的原始附件路径>" --move-originals
```

### 2. 在原会话只回一句引路提示（只报专案号！）

- **`mode == "feishu_auto_group"`**：
  新群 `🔒 M-xxx` 已经建好，且“已就位，请直接在本群上传待审文件”的欢迎卡片已经发在**新群里面**了。你在原会话只需简短回复：
  > ✅ 已为您自动拉起飞书专属脱敏群 **`🔒 M-xxx`**（专案室已在新群就位）。请直接前往新群上传合同文件并提问（免 `@`）。
- **`mode == "claim_code"`**（WhatsApp 默认，或飞书未开建群权限时自动兜底）：
  > ✅ 脱敏专案 **`M-xxx`** 已备好（认领码 1 小时内单次有效）。请新建一个**只有您和我**的群组，在新群里发送：`/认领专案 M-xxx`，随后直接在新群上传文件。
- **`mode == "email_room_address"`**（邮件渠道）：
  发送专案工作区标识与收件指引，告知后续在专案会话内上传附件即可。

---

## 场景二：用户在新建群组发送 `/认领专案 M-xxx`

当用户在自建的 2 人群（WhatsApp 或未开放机器人自动建群权限的飞书租户）发送 `/认领专案 M-xxx` 时，立即运行：

```bash
PY_BIN="$([ -x ~/.lawrence/venv/bin/python3 ] && echo ~/.lawrence/venv/bin/python3 || echo python3)"
"$PY_BIN" "<SKILL_DIR>/scripts/safe_room.py" claim M-xxx
```

---

## 场景三：用户在 `🔒 M-xxx` 专案室内上传文件、审改并回传真名成果

1. **群内收文件即脱敏（`safe_room.py add`）**：
   每当消息信封里带有新上传附件（`.lawrence/uploads/...`）时，第一步先跑：
   ```bash
   PY_BIN="$([ -x ~/.lawrence/venv/bin/python3 ] && echo ~/.lawrence/venv/bin/python3 || echo python3)"
   "$PY_BIN" "<SKILL_DIR>/scripts/safe_room.py" add \
     --file "<.lawrence/uploads/下的原始附件路径>"
   ```
   脚本会自动完成本地脱敏、把原件移出工作区存入保险箱、并在本群发出脱敏统计卡与《代号对照表》。如果用户上传文件时同时写了审阅要求，紧接着直接读取 `docs/` 下刚生成的脱敏文件继续完成审阅；如果用户只传了文件没写要求，简短提示文件已在本地完成脱敏入库、可以直接提审阅要求即可。
2. **全程保留代号审阅与改稿**：
   阅读和修改 `docs/` 下的合同时，严格保留 `[ORG_1]`、`[PER_1]`、`[ID_1]` 等代号，严禁自行编造代号。
3. **本地还原真名交付（`safe_room.py send`）**：
   将包含代号的审阅意见写入 `./review_summary_masked.md`，连同修改后的脱敏 Word（如有）交给 `safe_room.py send`：
   ```bash
   PY_BIN="$([ -x ~/.lawrence/venv/bin/python3 ] && echo ~/.lawrence/venv/bin/python3 || echo python3)"
   "$PY_BIN" "<SKILL_DIR>/scripts/safe_room.py" send \
     --title "合同核心风险与修订建议" \
     --summary-file ./review_summary_masked.md \
     --file ./docs/SPA_reviewed_masked.docx \
     --output-name "SPA_审阅修订版.docx"
   ```
   脚本会在本地无损还原所有真名并以**飞书真名互动卡片 + 真名 Word 附件**（WhatsApp/邮件为真名结论文档 + 真名 Word 附件）发出，且不会让真名回流进下一轮群聊历史。
