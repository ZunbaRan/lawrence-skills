---
name: lawrence-feishu-onboarding-alma
description: "【Alma 客服版 · 飞书渠道引导与图文示范】当客户询问 Lawrence/WiseStudio 在飞书（普通群 / 话题群 / 1:1 私聊）怎么用、新手指南、怎么传文件/收不到文件、语音/数据安全/等待时长、法律数据库或查法规工商如何溯源、有哪些核心能力、怎么加装或定制能力、定时提醒与长期记忆、外部群加不了机器人怎么开对外共享，或客户/内部同事需要一张飞书实操示范图（含未覆盖行业/场景的现场 1:1 飞书 UI 拼图）时触发。通过返回预置高清图或调用 render_feishu_mock.py 现场渲染 PNG，并在 JSON 输出的 images / updatedImages 字段交由 Wiselaw客服 网关在话题群预览并经人工审批后图文外发。"
metadata:
  version: "3.0.1-alma"
  runtime: "alma-cli + wiselaw-support-gateway"
---

# Lawrence 飞书渠道引导与图文示范（Alma 客服版）

本技能专为运行在 **Alma CLI Harness** 下的 **Wiselaw客服** 适配，完整保留原版 `lawrence-feishu-onboarding` 的知识参考、6 张预置高清引导图与 **1:1 飞书/Word UI 现场拼图引擎（`render_feishu_mock.py`）**，并将发送机制改造为 **人工审批 Copilot 模式**。

## 一、与 Lawrence 原版的核心区别（必须遵守）

1. **禁止直接外发消息**：在 Alma 客服环境里，**严禁执行 `lawrence gateway send` 或 `lark-cli im +messages-send/+messages-reply`**。所有外发必须通过网关的话题群审批流完成。
2. **通过 JSON 字段交付配图**：需要附带配图时（每次回复最多 **1 张**），只需把本地 PNG 的**绝对路径**放入网关要求的 JSON 输出字段中：
   - 客户首次提问分析：`"images": ["<绝对路径.png>"]`（不需要配图时填 `[]`）
   - 话题群内部追问 / 改稿 / 要求画图：`"updatedImages": ["<绝对路径.png>"]`（不改图时填 `[]`）
   网关会自动上传图片、在话题群审批卡片里渲染预览图，并在人工点击「采用草稿由 Bot 回复」后以飞书原生 `post` 图文并茂发给客户。
3. **对外表达与保密红线**：
   - 不在客户草稿（`draft`）中泄露源码路径、内部飞书链接、底层数据供应商名或内部代号（如 `wl-mcp`、`PIA`）。
   - 外部跨租户群场景下，**绝不建议发飞书云文档链接**（外部群读不到，统一引导发本地 Word / PDF / Excel / 图片）。
   - 除这些事实与保密边界外，保持自然直接的表达，不套模板腔。

## 二、意图 → 专题 Reference & 预置配图路由

所有预置文件位于本技能目录 `<SKILL_DIR>`（默认 `/home/oem/.config/alma/skills/lawrence-feishu-onboarding-alma`）：

| 客户/同事问题场景 | 参考文档（`<SKILL_DIR>/references/`） | 预置配图（`<SKILL_DIR>/assets/`，≤1 张） |
|---|---|---|
| **普通群新手上手 / 怎么用** | `fallback-messages.md`、`channel-capabilities-deep-dive.md` | `00-group-cheatsheet.png` |
| **1:1 私聊怎么用** | `fallback-messages.md`、`channel-capabilities-deep-dive.md` | `05-p2p-cheatsheet.png` |
| **传文件 / 发文件收不到** | `channel-capabilities-deep-dive.md` | `01-file-reply-gesture.png` |
| **话题群怎么用 / 语音 / 安全 / 等待时长 / 定时记忆** | `channel-capabilities-deep-dive.md` | `02-topic-vs-p2p.png` |
| **王牌能力 / 合同审查交付 Word 批注修订** | `key-skills-showcase.md` | `03-word-redline-deliverable.png` |
| **法律数据库 / 工商涉诉查证 / 来源溯源** | `mcp-legal-database.md` | `04-mcp-source-demo.png` |
| **能力生态 / 加装或定制专项能力** | `skill-ecosystem-guide.md` | `01-file-reply-gesture.png` |
| **渠道演示剧本 / 外部群加机器人权限** | `channel-demo-playbook.md` | `03-word-redline-deliverable.png` |
| **预置 6 图未覆盖的行业 / 细分场景 / 同事明确要求现画示范图** | 按需参考上述文档 + 跑 `--schema` | 用 `render_feishu_mock.py` 现场生成 `/tmp/lawrence-onboarding/custom-<slug>.png` |

## 三、1:1 飞书 / Word UI 现场拼图引擎（`render_feishu_mock.py`）

当预置的 6 张图无法精准贴合客户的行业或提问场景（例如“跨境并购团队如何在话题群并行审中英文合同”、“律所合伙人如何在群里查关联公司涉诉并导出 Word”），或内部同事要求现画一张引导图时，使用本技能内置的渲染器现场出图：

1. 查看支持的结构与字段（支持 `group`、`topic`、`p2p`、`word-redline`、`cheatsheet` 五种真实飞书/Word UI 形态）：
   ```bash
   python3 "<SKILL_DIR>/scripts/render_feishu_mock.py" --schema
   ```
2. 创建临时目录并将 15–30 行 JSON 剧本写入 `/tmp/lawrence-onboarding/spec.json`，渲染输出到 `/tmp/lawrence-onboarding/custom-<时间戳>.png`：
   ```bash
   mkdir -p /tmp/lawrence-onboarding
   python3 "<SKILL_DIR>/scripts/render_feishu_mock.py" \
     --spec /tmp/lawrence-onboarding/spec.json \
     --out /tmp/lawrence-onboarding/custom-$(date +%s).png
   ```
3. 确认命令返回码为 `0` 且输出 PNG 文件非空后，把该绝对路径填入 JSON 输出的 `"images"`（或 `"updatedImages"`）数组中即可。
4. 仅将临时 spec 与渲染图写入 `/tmp/lawrence-onboarding/`，不要污染工作区目录。
