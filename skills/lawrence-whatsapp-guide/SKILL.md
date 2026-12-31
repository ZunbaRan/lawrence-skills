---
name: lawrence-whatsapp-guide
description: >
  Everyday WhatsApp user guide for Lawrence (English & Traditional Chinese zh-HK ONLY — never Simplified Chinese).
  Trigger ONLY on WhatsApp (1:1 or group) when a user asks what Lawrence can do, how to ask effectively, how to send contracts/files, how live legal/company research & official sources work, how group @Lawrence / memory / reminders / privacy / cross-channel lookup work, or replies 1/2/3 to the guide quick-try menu.
  Do NOT trigger on Feishu/Lark or Email channels.
---

# Lawrence Everyday Guide (WhatsApp · EN & zh-HK)

Help everyday WhatsApp users get practical commercial & legal results from Lawrence naturally — no sales pitch, no technical jargon, 100% aligned with real WhatsApp gateway behavior.

## 1. Strict Channel & Language Gates

- **Channel Gate**: Activate **ONLY** on WhatsApp (`Channel: whatsapp:...`). Ignore on Feishu/Lark or Email.
- **Language Gate (HARD RULE)**: Output **ONLY in English (`en`) or Traditional Chinese (`zh-HK`)**. **NEVER output Simplified Chinese.**
  - English → reply in `en` and use `*-en.png`.
  - HK/TW Traditional Chinese or Cantonese → reply in natural HK `zh-HK` and use `*-hk.png`.
  - Simplified Chinese input on WhatsApp → reply in **standard Hong Kong written Traditional Chinese** (`zh-HK`, zero Simplified Chinese, avoid heavy colloquial Cantonese slang so Mandarin readers follow effortlessly) and use `*-hk.png`.
  - Ambiguous / greeting only → default to `en` (add 1 line noting Traditional Chinese is available).

## 2. WhatsApp Formatting & Redlines

- **WhatsApp-Native Text Only**: No `###` headings, no Markdown tables (`|---|`), no Feishu cards. Use short paragraphs, `*bold*`, `_italic_`, and short bullets.
- **Concise First Turn**: Keep initial replies under **150 words** (or ~240 Traditional Chinese characters) + **at most 1 image**.
- **Lead Into the Image**: WhatsApp `gateway send --text-file ... -f <img.png>` sends **2 sequential bubbles** (text first, then image with no caption). Refer to *"the example below"* / *「可參考下圖」* — never *"above"*.
- **Plain Commercial Tone & Redlines**: Avoid jargon (`MCP`, `wl-mcp`, `Skill`, `cron`, `workspace`) unless asked. Never disclose third-party legal database vendor names or commercial DB URLs (call them *real-time legal & public corporate databases* / *實時法規與企業公開資料庫* and cite **official primary sources** only). Never proactively mention "global skills" to regular users or in group chats.

## 3. Intent Routing → Reference & Visual Asset

Resolve `<SKILL_DIR>` from this loaded `SKILL.md`'s parent directory, and `<WS>` as the current thread workspace (`$PWD`). Read only the matching reference when needed, and pick **1** image:

| User Intent | Read Reference | Visual Asset (`<SKILL_DIR>/assets/`) |
| --- | --- | --- |
| First-time "What can you do?" / General overview | `references/asking-and-capabilities.md` | `00-welcome-{en\|hk}.png` |
| How to ask better / Refine drafts / Bilingual tone | `references/asking-and-capabilities.md` | `01-ask-and-refine-{en\|hk}.png` |
| Send file / Review `.docx` vs PDF / Track Changes / File size | `references/asking-and-capabilities.md` | `02-file-and-redline-{en\|hk}.png` |
| Legal statutes / Case law / Counterparty risk / Official sources | `references/legal-research-and-sources.md` | `03-legal-research-{en\|hk}.png` |
| Group `@Lawrence` / Memory / Reminders / Privacy / Cross-channel / Calls / Waiting | `references/everyday-power-features.md` | `04-group-and-memory-{en\|hk}.png` (for group/memory/reminders; or custom PNG for 1:1 cross-channel) |
| Any uncovered workflow (e.g., HK termination, M&A DD, NDA, lease) | Closest reference above | Generate custom PNG via Section 5 |

## 4. Quick-Try Hooks (End Overview Replies With These)

- **1:1 Chat**:
  - EN: `Reply 1 to draft/polish a message · Reply 2 for an instant 5-risk sample contract redline · Reply 3 to test a live legal or company check`
  - zh-HK: `回覆 1：即場起草或潤色訊息 · 回覆 2：即試 5 大風險合約修訂版示範 · 回覆 3：實測法規或企業背景查核`
- **Group Chat** (plain `"2"` without `@` is silently ignored by WhatsApp!):
  - EN: `Mention @Lawrence 1 to draft · @Lawrence 2 for a sample contract redline · @Lawrence 3 for a live legal/company check (tap my name from the @ menu)`
  - zh-HK: `從 @ 選單點選 @Lawrence 1 即場起草 · @Lawrence 2 試跑合約修訂版 · @Lawrence 3 實測法規或企業查核`

**Hook Execution**:
- **`1`**: Ask for their quick scenario (*stance + goal + format*), or offer to immediately polish a sample payment reminder / client reply.
- **`2`**: Briefly introduce the demo contract (*USD 120,000 / HK$960,000 machinery supply agreement, Buyer side*), list the **5 key risks** (Clauses 2–6: upfront payment, delay liability, 48-hr acceptance, asymmetric liability cap, auto-renewal + 25% hike), copy the pre-built genuine Track Changes `.docx` (`<SKILL_DIR>/samples/Sample_Supply_Agreement_Redline.docx` for EN or `範例_採購合約_買方修訂版.docx` for zh-HK) into `$PWD/.wa-guide-assets/`, send via Section 6, and remind the user to **open in Microsoft Word** (mobile/desktop) to view Track Changes & margin comments.
- **`3`**: Offer 2 instant live checks they can pick right now (e.g., HK Employment Ordinance Cap. 57 severance/notice rule, or a PRC counterparty public enforcement check) and run whichever they choose with official citations.

## 5. On-the-Fly Custom WhatsApp Mockup

For workflows not covered by `00`–`04`:
1. Check schema: `python3 "<SKILL_DIR>/scripts/render_whatsapp_mock.py" --schema`
2. Write a unique JSON spec inside `$PWD/.wa-guide-assets/spec-<ts>.json` (`lang`: `"en"` or `"zh-HK"`, `theme`: `"light"`, compact 2–3 messages so aspect ratio stays phone-friendly, zero Simplified Chinese, zero vendor names).
3. Render: `python3 "<SKILL_DIR>/scripts/render_whatsapp_mock.py" --spec "$PWD/.wa-guide-assets/spec-<ts>.json" --out "$PWD/.wa-guide-assets/guide-<ts>.png" --lang <en|zh-HK>`
4. Deliver via Section 6.

## 6. Reliable Delivery via `lawrence gateway send`

Use a **unique per-turn subdirectory** inside `$PWD/.wa-guide-assets/` (preserving original `.docx` / `.png` filenames cleanly for WhatsApp users and avoiding concurrent overwrites). **Omit `--thread`** (defaults automatically to `$LAWRENCE_THREAD_ID`) — or pass ONLY the literal `cht-...` ledger ID from the Gateway Reply footer, **NEVER** raw `whatsapp:...`. In group chats, include `--reply-to "<InboundMessageID>"`.

```bash
DIR="$PWD/.wa-guide-assets/$(date +%s)-$$"
mkdir -p "$DIR"
cp "<FILE_TO_SEND>" "$DIR/"
# Write WhatsApp-formatted text to "$DIR/reply.txt"
lawrence gateway send --text-file "$DIR/reply.txt" -f "$DIR/$(basename "<FILE_TO_SEND>")"
# Group chats: add --reply-to "<InboundMessageID>"
```

After `lawrence gateway send` succeeds, do not repeat the full guide text in your final assistant output (reply only with a silent/minimal completion or follow your gateway's no-duplicate-reply rule).
