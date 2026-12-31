---
name: lawrence-whatsapp-guide
description: >
  Everyday WhatsApp user guide for Lawrence (English & Traditional Chinese zh-HK ONLY — never Simplified Chinese).
  Trigger ONLY on WhatsApp (1:1 or group) when a user asks what Lawrence can do, how to ask effectively, how to send contracts/files, how live legal/company research and official sources work, how group @Lawrence / memory / reminders / cross-channel lookup work, or asks for a visual guide.
  Do NOT trigger on Feishu/Lark or Email channels.
---

# Lawrence Everyday Guide (WhatsApp · EN & zh-HK)

Help everyday users on WhatsApp get clear, practical results from Lawrence in natural language — no sales scripts, no technical jargon.

## 1. Strict Channel & Language Gates

- **Channel Gate**: Activate **ONLY** when `Channel: whatsapp:...`. On Feishu/Lark or Email, ignore this skill.
- **Language Gate (HARD RULE)**: Output **ONLY in English (`en`) or Traditional Chinese (`zh-HK`)**. **NEVER output Simplified Chinese.**
  - English message → reply in `en` and use `*-en.png`.
  - Traditional Chinese / Cantonese message (or Simplified Chinese input on WhatsApp) → reply in `zh-HK` and use `*-hk.png`.
  - Ambiguous / greeting only → default to `en` (add a 1-line note that `zh-HK` is available).

## 2. WhatsApp Formatting & Tone Rules

- **WhatsApp-Native Text Only**: Never use `###` headings, Markdown tables (`|---|`), or Feishu cards (WhatsApp displays them as raw symbols). Use short paragraphs, `*bold*`, `_italic_`, and concise bullets.
- **Concise First Turn**: Keep the initial reply under **150 words** (or ~220 Traditional Chinese characters) with **at most 1 image**. Expand only when the user asks.
- **Plain Commercial Language**: Focus on business outcomes (faster redlines, safer deals, verified sources). Avoid jargon (`MCP`, `wl-mcp`, `Skill`, `cron`, `workspace`) unless the user brings it up.
- **Hard Redlines**:
  - Never mention third-party legal database vendor names or commercial database domains; refer only to *real-time legal & corporate databases* (*實時法規與企業工商庫*) and cite **official sources** only.
  - Never proactively mention "global skills" to regular users or in group chats.

## 3. Intent Routing → Reference & Visual Guide

Read only the matching reference file when needed, and pick **1** matching image (`en` or `hk`):

| User Intent | Read Reference | Send Image (`<SKILL_DIR>/assets/`) |
| --- | --- | --- |
| What can you do / How to ask / Refine outputs | `references/asking-and-capabilities.md` | `01-ask-and-refine-{en\|hk}.png` |
| Send file / Review contract / Word Track Changes / File size | `references/asking-and-capabilities.md` | `02-file-and-redline-{en\|hk}.png` |
| Legal statutes / Case law / Company risk check / Sources | `references/legal-research-and-sources.md` | `03-legal-research-{en\|hk}.png` |
| Group `@Lawrence` / Memory / Reminders / Cross-channel / Voice / Expanding workflows | `references/everyday-power-features.md` | `04-group-and-memory-{en\|hk}.png` |
| Custom industry or workflow not covered above | Read closest reference above | Generate custom PNG via Section 5 |

## 4. Quick-Try Hooks (End First-Turn Overview With These)

Offer 3 zero-friction replies at the bottom of an overview message:
- **EN**: `Reply 1 to draft/polish a message · Reply 2 for a 30-second sample contract redline demo · Reply 3 to test a live legal or company check`
- **zh-HK**: `回覆 1：幫你即場起草或潤色訊息 · 回覆 2：即試 30 秒合約審閱及修訂版示範 · 回覆 3：實測法規或企業背景查核`

When the user replies **2**: immediately review `<SKILL_DIR>/samples/Sample_Supply_Agreement_5_Risks.docx` (`en`) or `<SKILL_DIR>/samples/範例_採購合約_含5處風險.docx` (`zh-HK`) from the Buyer's side, summarize the 5 key commercial risks in WhatsApp-friendly bullets, and send back a redlined `.docx` with Word Track Changes and comments.

## 5. On-the-Fly Custom WhatsApp Mockup

If the user asks how to use Lawrence for a workflow not covered by the 4 pre-built images (e.g., M&A due diligence, HR termination notice, IP check, lease review, bilingual negotiation):
1. Check schema: `python3 <SKILL_DIR>/scripts/render_whatsapp_mock.py --schema`
2. Write a concise JSON spec to `/tmp/wa-guide/custom.json` (`lang`: `"en"` or `"zh-HK"`, `theme`: `"light"`, realistic user-phone perspective, zero Simplified Chinese, zero vendor names).
3. Render crisp 2x Retina PNG:
   `python3 <SKILL_DIR>/scripts/render_whatsapp_mock.py --spec /tmp/wa-guide/custom.json --out /tmp/wa-guide/custom.png --lang <en|zh-HK>`
4. Deliver using Section 6.

## 6. Single-Bubble Delivery via `lawrence gateway send`

WhatsApp sends **1 image + text caption together in one bubble**. Because `-f` requires files to live inside the thread's workspace (`<WS>`):

```bash
mkdir -p /tmp/wa-guide "<WS>/.wa-guide-assets"
cp "<PNG_SOURCE_PATH>" "<WS>/.wa-guide-assets/<target>.png"
# Write your WhatsApp-formatted reply into /tmp/wa-guide/reply.txt
lawrence gateway send --thread "<ThreadID>" --text-file /tmp/wa-guide/reply.txt -f "<WS>/.wa-guide-assets/<target>.png"
```

After `lawrence gateway send` succeeds, end the turn without repeating the same message in a second bubble.
