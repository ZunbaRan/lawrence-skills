#!/usr/bin/env python3
"""
render_feishu_mock.py — 1:1 Authentic Feishu & Microsoft Word UI documentation renderer.

Design principles (Feishu Official Help Center style):
- Zero marketing banners, zero gradient headers, zero invented UI cards, zero watermarks.
- Exact Feishu desktop/mobile design tokens:
    * Pure white chat canvas (#FFFFFF), topic canvas (#F5F6F7), Help-Center mat (#F5F6F7)
    * User bubble: #E1EAFF (borderless, 10px radius); Bot bubble: #F0F1F2 (borderless, 10px radius)
    * Native @Lawrence mention: transparent background + #3370FF text (never a pill)
    * Separate white file card bubble (#FFFFFF, 1px solid #DEE0E3) with cloud/preview/download icons
    * Native quote bar: 2px solid #8F959E left line + #646A73 gray text inside bubble
    * Restrained red 2px (#F54A45) outline + circled step markers for Help-Center annotations
- True 24-bit RGB PNG output (ZERO 256-color quantization / zero banding or noise).

Usage:
  python3 render_feishu_mock.py --spec spec.json --out out.png [--width 1040]
  python3 render_feishu_mock.py --schema
"""

from __future__ import annotations

import argparse
import glob
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

try:
    from PIL import Image, ImageChops, ImageDraw, ImageFont
except ImportError:
    Image = None  # type: ignore

# Sentinel color outside #card-root for exact bounding-box cropping
SENTINEL_BG = (229, 231, 235)  # #e5e7eb
SENTINEL_HEX = "#e5e7eb"

SCHEMA_DOC = """{
  "type": "group | topic | p2p | word-redline | cheatsheet",
  "logical_width": 760,
  "doc_title": "克制的文档主标题（#1F2329）",
  "doc_subtitle": "可选一句话副标题（#646A73）",
  "chat_header": { "name": "企业法务协作示范群", "members": 3, "bots": 1, "icon": "协", "color": "#3370FF" },
  "messages": [
    {
      "role": "user | bot",
      "sender": "陈总",
      "avatar": "陈",
      "time": "10:15",
      "file": { "name": "设备采购合同.docx", "size": "36.3 KB", "ext": "docx" },
      "quote": { "sender": "陈总", "text": "[文件] 设备采购合同.docx" },
      "text": "@Lawrence 请帮我按买方立场审查这份合同，标出最致命的风险。",
      "gesture": "mobile_longpress | desktop_hover",
      "typing_reaction": "左下角亮起正在输入 = 已收到，请稍等 30秒~2分钟",
      "annotate": { "num": "1", "label": "先发文件到群里", "outline": true }
    }
  ],
  "input_placeholder": "发送给 企业法务协作示范群",
  "caption": "底部克制一行灰字提示"
}
Notes:
- File and text are ALWAYS rendered as separate authentic Feishu bubbles (if both are provided on one message object, two separate bubbles are rendered automatically).
- @Lawrence renders in authentic Feishu style (transparent bg, #3370FF text).
- Supports type="topic" (threads or compare={top, bottom}), type="word-redline" (top_chat + authentic Microsoft Word review pane), and type="cheatsheet" (clean Apple/Feishu Help Center white sheet).
"""


# ---------------------------------------------------------------------------
# Crisp Hairline SVG Icons (Feishu native monochrome style)
# ---------------------------------------------------------------------------
SVG_SEARCH = '<svg viewBox="0 0 20 20" width="17" height="17" fill="none" stroke="#646A73" stroke-width="1.6" stroke-linecap="round"><circle cx="9" cy="9" r="5.5"/><line x1="13.2" y1="13.2" x2="17" y2="17"/></svg>'
SVG_VIDEO = '<svg viewBox="0 0 20 20" width="17" height="17" fill="none" stroke="#646A73" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="2.5" y="5" width="10.5" height="10" rx="2"/><path d="M13 8.5l4.5-2.5v8L13 11.5z"/></svg>'
SVG_ADD_USER = '<svg viewBox="0 0 20 20" width="17" height="17" fill="none" stroke="#646A73" stroke-width="1.6" stroke-linecap="round"><circle cx="8.5" cy="7" r="3"/><path d="M3 16c.8-2.6 3-4 5.5-4s4.7 1.4 5.5 4"/><line x1="15.5" y1="6.5" x2="15.5" y2="11.5"/><line x1="13" y1="9" x2="18" y2="9"/></svg>'
SVG_MORE = '<svg viewBox="0 0 20 20" width="17" height="17" fill="#646A73"><circle cx="4.5" cy="10" r="1.3"/><circle cx="10" cy="10" r="1.3"/><circle cx="15.5" cy="10" r="1.3"/></svg>'
SVG_USERS_SM = '<svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="#8F959E" stroke-width="1.4"><circle cx="6.2" cy="5.5" r="2.2"/><path d="M2.2 13c.6-2 2.2-3 4-3s3.4 1 4 3"/><circle cx="11.3" cy="6" r="1.7"/><path d="M11.3 9.8c1.4.2 2.4 1 2.8 2.4"/></svg>'
SVG_BOT_SM = '<svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="#8F959E" stroke-width="1.4"><rect x="3" y="5" width="10" height="7.5" rx="2"/><line x1="8" y1="2.5" x2="8" y2="5"/><circle cx="6.2" cy="8.7" r="0.8" fill="#8F959E"/><circle cx="9.8" cy="8.7" r="0.8" fill="#8F959E"/></svg>'
SVG_CLOUD = '<svg viewBox="0 0 20 20" width="18" height="18" fill="none" stroke="#646A73" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M6 15h8.5a3.5 3.5 0 0 0 .6-6.95A4.8 4.8 0 0 0 5.8 7.2 3.3 3.3 0 0 0 6 15z"/><path d="M10 12.5V8.5m0 0l-1.8 1.8M10 8.5l1.8 1.8"/></svg>'
SVG_DOC_PREVIEW = '<svg viewBox="0 0 20 20" width="18" height="18" fill="none" stroke="#646A73" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M5.5 3.5h6l3 3v10a1 1 0 0 1-1 1h-8a1 1 0 0 1-1-1v-12a1 1 0 0 1 1-1z"/><line x1="7.5" y1="9.5" x2="12.5" y2="9.5"/><line x1="7.5" y1="12.5" x2="12.5" y2="12.5"/></svg>'
SVG_DOWNLOAD = '<svg viewBox="0 0 20 20" width="18" height="18" fill="none" stroke="#646A73" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M10 4v8.5m0 0l-3-3m3 3l3-3"/><path d="M4.5 15.5h11"/></svg>'
SVG_REPLY = '<svg viewBox="0 0 20 20" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polyline points="7.5 11.5 3.5 7.5 7.5 3.5"/><path d="M16.5 16v-4.5a4 4 0 0 0-4-4h-9"/></svg>'
SVG_FORWARD = '<svg viewBox="0 0 20 20" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><polyline points="12.5 11.5 16.5 7.5 12.5 3.5"/><path d="M3.5 16v-4.5a4 4 0 0 1 4-4h9"/></svg>'
SVG_MULTI = '<svg viewBox="0 0 20 20" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="3.5" y="3.5" width="13" height="13" rx="2.5"/><polyline points="7 10 9.2 12.2 13.5 7.8"/></svg>'
SVG_STAR = '<svg viewBox="0 0 20 20" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"><polygon points="10 3 12.2 7.4 17 8.1 13.5 11.5 14.3 16.3 10 14 5.7 16.3 6.5 11.5 3 8.1 7.8 7.4 10 3"/></svg>'
SVG_THUMB = '<svg viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="#646A73" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M6.5 9.5v6.5h-2a1 1 0 0 1-1-1v-4.5a1 1 0 0 1 1-1h2zm0 0l2.3-5.2a1.3 1.3 0 0 1 2.4.7v2.5h3.5a1.5 1.5 0 0 1 1.4 2l-1.2 5a1.5 1.5 0 0 1-1.4 1.5H6.5"/></svg>'
SVG_COMMENT = '<svg viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="#646A73" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M4 5.5A1.5 1.5 0 0 1 5.5 4h9A1.5 1.5 0 0 1 16 5.5v7a1.5 1.5 0 0 1-1.5 1.5H9l-3.5 2.5V14H5.5A1.5 1.5 0 0 1 4 12.5v-7z"/></svg>'
SVG_BOOKMARK = '<svg viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="#646A73" stroke-width="1.5" stroke-linejoin="round"><path d="M5.5 4h9a1 1 0 0 1 1 1v12l-5.5-3.2L4.5 17V5a1 1 0 0 1 1-1z"/></svg>'
SVG_TYPING = '<svg viewBox="0 0 20 20" width="15" height="15" fill="none" stroke="#646A73" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="2.5" y="5" width="15" height="10" rx="2"/><circle cx="6.2" cy="8.5" r="0.7" fill="#646A73"/><circle cx="10" cy="8.5" r="0.7" fill="#646A73"/><circle cx="13.8" cy="8.5" r="0.7" fill="#646A73"/><line x1="6.5" y1="12" x2="13.5" y2="12"/></svg>'
SVG_SEND = '<svg viewBox="0 0 20 20" width="17" height="17" fill="#C9CDD4"><path d="M3 16.5L17.5 10 3 3.5l1.5 5.2L12 10l-7.5 1.3L3 16.5z"/></svg>'
SVG_SMILE = '<svg viewBox="0 0 20 20" width="17" height="17" fill="none" stroke="#646A73" stroke-width="1.5"><circle cx="10" cy="10" r="6.8"/><circle cx="7.7" cy="8.5" r="0.8" fill="#646A73"/><circle cx="12.3" cy="8.5" r="0.8" fill="#646A73"/><path d="M7.3 12c.7 1.1 1.6 1.6 2.7 1.6s2-.5 2.7-1.6" stroke-linecap="round"/></svg>'
SVG_PLUS_CIRCLE = '<svg viewBox="0 0 20 20" width="17" height="17" fill="none" stroke="#646A73" stroke-width="1.5"><circle cx="10" cy="10" r="6.8"/><line x1="10" y1="6.8" x2="10" y2="13.2" stroke-linecap="round"/><line x1="6.8" y1="10" x2="13.2" y2="10" stroke-linecap="round"/></svg>'
SVG_SCISSORS = '<svg viewBox="0 0 20 20" width="17" height="17" fill="none" stroke="#646A73" stroke-width="1.5" stroke-linecap="round"><circle cx="6" cy="14" r="2"/><circle cx="6" cy="6" r="2"/><line x1="7.5" y1="7.4" x2="15.5" y2="14.2"/><line x1="7.5" y1="12.6" x2="15.5" y2="5.8"/></svg>'
SVG_FOLDER_SM = '<svg viewBox="0 0 16 16" width="13" height="13" fill="#F5A623"><path d="M2 4a1.2 1.2 0 0 1 1.2-1.2h3.1l1.2 1.4h5.3A1.2 1.2 0 0 1 14 5.4v6.4A1.2 1.2 0 0 1 12.8 13H3.2A1.2 1.2 0 0 1 2 11.8V4z"/></svg>'
SVG_MSG_SM = '<svg viewBox="0 0 16 16" width="13" height="13" fill="#3370FF"><path d="M2.5 4.2A1.7 1.7 0 0 1 4.2 2.5h7.6a1.7 1.7 0 0 1 1.7 1.7v5.6a1.7 1.7 0 0 1-1.7 1.7H6.8L4 13.6v-2.1h-.1A1.4 1.4 0 0 1 2.5 10.1V4.2z"/></svg>'


def find_browser() -> str | None:
    env_p = os.environ.get("CHROME_PATH")
    if env_p and os.path.isfile(env_p) and os.access(env_p, os.X_OK):
        return env_p
    for c in (
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    ):
        if os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    for cmd in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(cmd)
        if found:
            return found
    for base in (
        os.path.expanduser("~/Library/Caches/ms-playwright"),
        os.path.expanduser("~/.cache/ms-playwright"),
    ):
        if os.path.isdir(base):
            for pat in (
                "chromium-*/chrome-mac*/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing",
                "chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium",
                "chromium-*/chrome-linux/chrome",
            ):
                for m in sorted(glob.glob(os.path.join(base, pat)), reverse=True):
                    if os.path.isfile(m) and os.access(m, os.X_OK):
                        return m
    return None


def fmt_inline(text: str) -> str:
    """Escape HTML and format **bold**, `code`, native transparent blue @Lawrence, and blue citation spans."""
    s = html.escape(text)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"`([^`]+)`", r'<span class="feishu-code">\1</span>', s)
    # Authentic Feishu @mention: transparent bg, pure #3370FF blue text!
    s = re.sub(r"(@Lawrence[^\s，。！？、；,.:：」』）)（(]*)", r'<span class="feishu-mention">\1</span>', s)
    # Optional [cite]...[/cite] for official citation blue text
    s = re.sub(r"\[cite\](.+?)\[/cite\]", r'<span class="feishu-link">\1</span>', s)
    return s.replace("\n", "<br/>")


def avatar_lawrence() -> str:
    return (
        '<div class="av av-bot">'
        '<svg viewBox="0 0 36 36" width="34" height="34" xmlns="http://www.w3.org/2000/svg">'
        '<rect width="36" height="36" rx="18" fill="#1F2329"/>'
        '<path d="M9.5 12L13.6 24.2L18 14.8L22.4 24.2L26.5 12" '
        'stroke="#FFFFFF" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" fill="none"/>'
        '</svg></div>'
    )


def file_icon_svg(ext: str) -> str:
    ext_l = (ext or "docx").lower()
    if ext_l in ("doc", "docx"):
        bg, ch = "#3370FF", "W"
    elif ext_l in ("xls", "xlsx", "csv"):
        bg, ch = "#2EA121", "X"
    elif ext_l in ("ppt", "pptx"):
        bg, ch = "#F56C2C", "P"
    elif ext_l == "pdf":
        bg, ch = "#F54A45", "PDF"
    else:
        bg, ch = "#646A73", "F"
    fs = "11px" if len(ch) > 1 else "19px"
    return (
        f'<div class="f-ico" style="background:{bg};">'
        f'<span class="f-ico-fold"></span>'
        f'<span style="font-size:{fs};font-weight:700;color:#fff;margin-top:2px;">{ch}</span>'
        f'</div>'
    )


def render_feishu_file_card(
    file_obj: dict[str, Any],
    gesture: str | None = None,
    quote_html: str = "",
    outline_red: bool = False,
) -> str:
    name = html.escape(str(file_obj.get("name", "合同文件.docx")))
    size = html.escape(str(file_obj.get("size", "36.3 KB")))
    ext = str(file_obj.get("ext", name.rsplit(".", 1)[-1] if "." in name else "docx"))

    gesture_html = ""
    extra_cls = ""
    if gesture == "desktop_hover":
        extra_cls = " fc-desktop-hover"
        gesture_html = (
            '<div class="desk-hover-bar">'
            '<span class="dh-emoji">👍</span>'
            '<span class="dh-emoji">👌</span>'
            '<span class="dh-emoji">❤️</span>'
            '<span class="dh-sep"></span>'
            f'<span class="dh-ico dh-reply-ring" title="回复">{SVG_REPLY}</span>'
            f'<span class="dh-ico">{SVG_FORWARD}</span>'
            f'<span class="dh-ico">{SVG_MORE}</span>'
            '</div>'
            '<div class="dh-callout">'
            '<span class="ann-txt">← 点红圈「回复」图标</span>'
            '</div>'
        )
    elif gesture == "mobile_longpress":
        extra_cls = " fc-mobile-lp"
        gesture_html = (
            '<div class="mob-lp-sheet">'
            '<div class="mob-emoji-row">'
            '<span>👍</span><span>👌</span><span>❤️</span><span>😂</span><span>🎉</span><span class="mob-e-plus">+</span>'
            '</div>'
            '<div class="mob-act-row">'
            f'<div class="mob-act mob-act-ring"><div class="mob-act-ico">{SVG_REPLY}</div><span>回复</span></div>'
            f'<div class="mob-act"><div class="mob-act-ico">{SVG_FORWARD}</div><span>转发</span></div>'
            f'<div class="mob-act"><div class="mob-act-ico">{SVG_MULTI}</div><span>多选</span></div>'
            f'<div class="mob-act"><div class="mob-act-ico">{SVG_STAR}</div><span>收藏</span></div>'
            '</div>'
            '</div>'
            '<div class="mob-callout">'
            '<span class="ann-txt">← 长按文件点红圈「回复」</span>'
            '</div>'
        )

    red_cls = " red-outline" if outline_red else ""
    if quote_html:
        # Quoted deliverable file bubble (as seen in raw_std_group.png bottom!)
        return (
            f'<div class="file-card-quoted{red_cls}">'
            f'{quote_html}'
            f'<div class="fc-inner">'
            f'{file_icon_svg(ext)}'
            f'<div class="fc-meta"><div class="fc-name">{name}</div><div class="fc-size">{size}</div></div>'
            f'<div class="fc-icons">{SVG_CLOUD}{SVG_DOC_PREVIEW}{SVG_DOWNLOAD}</div>'
            f'</div></div>'
        )
    return (
        f'<div class="file-card{extra_cls}{red_cls}">'
        f'{file_icon_svg(ext)}'
        f'<div class="fc-meta"><div class="fc-name">{name}</div><div class="fc-size">{size}</div></div>'
        f'<div class="fc-icons">{SVG_CLOUD}{SVG_DOC_PREVIEW}{SVG_DOWNLOAD}</div>'
        f'{gesture_html}'
        f'</div>'
    )


def render_annotate_tag(ann: dict[str, Any] | None) -> str:
    if not ann:
        return ""
    num = html.escape(str(ann.get("num", "1")))
    label = html.escape(str(ann.get("label", "")))
    if not label:
        return ""
    return f'<div class="ann-inline"><span class="ann-dot">{num}</span><span class="ann-txt">{label}</span></div>'


def render_message(msg: dict[str, Any]) -> str:
    """Render an authentic Feishu message row. File and text are ALWAYS separate bubbles!"""
    role = msg.get("role", "user")
    is_bot = role == "bot"
    sender = html.escape(str(msg.get("sender", "Lawrence" if is_bot else "陈总")))
    time_s = html.escape(str(msg.get("time", "")))
    av_ch = html.escape(str(msg.get("avatar", sender[:1] if sender else "陈")))
    av_bg = str(msg.get("avatar_bg", "#3370FF" if not is_bot else "#1F2329"))

    av_html = (
        avatar_lawrence()
        if is_bot
        else f'<div class="av av-user" style="background:{av_bg};">{av_ch}</div>'
    )
    bot_badge = '<span class="bot-badge">智能体</span>' if is_bot else ""
    time_html = f'<span class="m-time">{time_s}</span>' if time_s else ""

    quote_html = ""
    if msg.get("quote"):
        q = msg["quote"]
        qs = html.escape(str(q.get("sender", "陈总")))
        qt = html.escape(str(q.get("text", "")))
        quote_html = f'<div class="feishu-quote">回复 {qs}: {qt}</div>'

    ann = msg.get("annotate")
    # Support legacy callout key gracefully for backward compatibility
    if not ann and msg.get("callout"):
        c = msg["callout"]
        ann = {"num": c.get("num", "1"), "label": c.get("text", ""), "outline": bool(msg.get("highlight"))}
    outline_red = bool(ann and ann.get("outline"))
    ann_html = render_annotate_tag(ann)

    bubbles: list[str] = []
    has_text = bool(msg.get("text"))
    has_file = bool(msg.get("file"))
    file_first = bool(msg.get("file_first", False))

    text_bubble = ""
    if has_text:
        bcls = "b-bot" if is_bot else "b-user"
        if outline_red and not (has_file and not has_text):
            bcls += " red-outline"
        # If sources list passed (legacy schema compat), render cleanly as plain markdown lines inside bot bubble!
        src_lines = ""
        if msg.get("sources"):
            lis = "".join(
                f'<li><strong>{html.escape(str(s.get("label", "出处")))}：</strong>{fmt_inline(str(s.get("text", "")))}</li>'
                for s in msg["sources"]
            )
            src_lines = f'<div class="md-src-title">来源出处</div><ul class="md-list">{lis}</ul>'
        text_bubble = f'<div class="bubble {bcls}">{quote_html}<div class="b-text">{fmt_inline(str(msg["text"]))}{src_lines}</div></div>'

    file_bubble = ""
    if has_file:
        fq = quote_html if (not has_text or msg.get("file_quoted")) else ""
        file_bubble = render_feishu_file_card(
            msg["file"],
            gesture=msg.get("gesture"),
            quote_html=fq,
            outline_red=(outline_red and not has_text),
        )

    if file_first:
        if file_bubble:
            bubbles.append(file_bubble)
        if text_bubble:
            bubbles.append(text_bubble)
    else:
        if text_bubble:
            bubbles.append(text_bubble)
        if file_bubble:
            bubbles.append(file_bubble)

    typing_html = ""
    if msg.get("typing_reaction"):
        tr_txt = (
            msg["typing_reaction"]
            if isinstance(msg["typing_reaction"], str)
            else "左下角亮起正在输入 = 已收到，请稍等 30 秒～2 分钟"
        )
        typing_html = (
            '<div class="typing-row">'
            f'<span class="typing-pill">{SVG_TYPING}<span>1</span></span>'
            f'<span class="ann-txt-sm">← {html.escape(tr_txt)}</span>'
            '</div>'
        )

    return (
        '<div class="m-row">'
        f'{av_html}'
        '<div class="m-col">'
        f'<div class="m-hdr"><span class="m-sender">{sender}</span>{bot_badge}{time_html}{ann_html}</div>'
        f'<div class="m-bubbles">{"".join(bubbles)}</div>'
        f'{typing_html}'
        '</div></div>'
    )


def render_feishu_header(hdr: dict[str, Any] | None, mode: str = "group") -> str:
    if not hdr:
        return ""
    name = html.escape(str(hdr.get("name", "Lawrence")))
    is_p2p = mode == "p2p"
    is_topic = mode == "topic"

    if is_p2p:
        ico = avatar_lawrence()
        meta = '<span class="bot-badge">智能体</span>'
        tabs = (
            f'<div class="fh-tabs">'
            f'<span class="fh-tab fh-tab-active">{SVG_MSG_SM}<span>消息</span></span>'
            f'<span class="fh-tab">{SVG_FOLDER_SM}<span>文件</span></span>'
            f'<span class="fh-tab-plus">+</span>'
            f'</div>'
        )
        right = f'<div class="fh-right">{SVG_SEARCH}{SVG_MORE}</div>'
    elif is_topic:
        gcol = html.escape(str(hdr.get("color", "#F59E0B")))
        gch = html.escape(str(hdr.get("icon", name[:1] if name else "话")))
        ico = f'<div class="fh-grp-av" style="background:{gcol};">{gch}</div>'
        m_cnt = html.escape(str(hdr.get("members", 3)))
        b_cnt = html.escape(str(hdr.get("bots", 1)))
        meta = f'<span class="fh-cnt">{SVG_USERS_SM}<span>{m_cnt}</span><span class="fh-vsep">|</span>{SVG_BOT_SM}<span>{b_cnt}</span></span>'
        tabs = (
            '<div class="fh-topic-tabs">'
            '<span class="ftt ftt-active">全部</span>'
            '<span class="ftt">我订阅的</span>'
            '</div>'
        )
        right = f'<div class="fh-right">{SVG_ADD_USER}{SVG_SEARCH}{SVG_MORE}</div>'
    else:
        gcol = html.escape(str(hdr.get("color", "#2EB589")))
        gch = html.escape(str(hdr.get("icon", name[:1] if name else "群")))
        ico = f'<div class="fh-grp-av" style="background:{gcol};">{gch}</div>'
        m_cnt = html.escape(str(hdr.get("members", 3)))
        b_cnt = html.escape(str(hdr.get("bots", 1)))
        meta = f'<span class="fh-cnt">{SVG_USERS_SM}<span>{m_cnt}</span><span class="fh-vsep">|</span>{SVG_BOT_SM}<span>{b_cnt}</span></span>'
        tabs = (
            f'<div class="fh-tabs">'
            f'<span class="fh-tab fh-tab-active">{SVG_MSG_SM}<span>消息</span></span>'
            f'<span class="fh-tab">{SVG_FOLDER_SM}<span>文件</span></span>'
            f'<span class="fh-tab-plus">+</span>'
            f'</div>'
        )
        right = f'<div class="fh-right">{SVG_SEARCH}{SVG_VIDEO}{SVG_ADD_USER}{SVG_MORE}</div>'

    return (
        '<div class="feishu-hdr">'
        '<div class="fh-top">'
        f'{ico}'
        f'<div class="fh-mid"><div class="fh-name-row"><span class="fh-name">{name}</span>{meta}</div>{tabs if not is_topic else ""}</div>'
        f'{right}'
        '</div>'
        f'{tabs if is_topic else ""}'
        '</div>'
    )


def render_feishu_input(placeholder: str) -> str:
    ph = html.escape(placeholder)
    return (
        '<div class="feishu-input-wrap">'
        '<div class="feishu-input">'
        f'<span class="fi-ph">{ph}</span>'
        f'<div class="fi-icons"><span class="fi-aa">Aa</span>{SVG_SMILE}<span class="fi-at">@</span>{SVG_SCISSORS}{SVG_PLUS_CIRCLE}{SVG_SEND}</div>'
        '</div></div>'
    )


def render_group_or_p2p(spec: dict[str, Any], is_p2p: bool) -> str:
    mode = "p2p" if is_p2p else "group"
    out = ['<div class="feishu-win">']
    out.append(render_feishu_header(spec.get("chat_header"), mode=mode))

    if spec.get("sections"):
        # Multi-step stacked panels (e.g., 01 Mobile longpress + Desktop hover + Quoted reply)
        out.append('<div class="step-panels">')
        for sec in spec["sections"]:
            snum = html.escape(str(sec.get("num", "")))
            stitle = html.escape(str(sec.get("title", "")))
            scls = "step-panel"
            if sec.get("mobile_frame"):
                scls += " step-panel-mobile"
            out.append(f'<div class="{scls}">')
            if stitle:
                dot = f'<span class="ann-dot">{snum}</span>' if snum else ""
                out.append(f'<div class="sp-hdr">{dot}<span>{stitle}</span></div>')
            for m in sec.get("messages", []):
                out.append(render_message(m))
            out.append("</div>")
        out.append("</div>")
    else:
        out.append('<div class="chat-stream">')
        for m in spec.get("messages", []):
            out.append(render_message(m))
        out.append("</div>")

    ph = spec.get("input_placeholder")
    if ph is None:
        hname = (spec.get("chat_header") or {}).get("name", "Lawrence")
        ph = f"发送给 {hname}"
    if ph:
        out.append(render_feishu_input(str(ph)))
    out.append("</div>")
    return "".join(out)


def render_topic(spec: dict[str, Any]) -> str:
    if spec.get("compare"):
        cmp = spec["compare"]
        parts = []
        # Top: Authentic Feishu Topic Group window
        top = cmp.get("top")
        if top:
            parts.append(f'<div class="sec-kicker"><span class="ann-dot">A</span><span>{html.escape(str(top.get("title", "话题群：一件事一个话题，全程免 @")))}</span></div>')
            parts.append('<div class="feishu-win feishu-win-topic">')
            parts.append(render_feishu_header(top.get("chat_header") or {"name": "企业合同协作话题群", "members": 4, "bots": 1, "color": "#F59E0B", "icon": "话"}, mode="topic"))
            parts.append('<div class="topic-stream">')
            for th in top.get("threads", []):
                sender = html.escape(str(th.get("sender", "陈总")))
                av_ch = html.escape(str(th.get("avatar", sender[:1])))
                t_time = html.escape(str(th.get("time", "10:15")))
                parts.append('<div class="t-card">')
                parts.append(
                    f'<div class="t-card-hdr">'
                    f'<div class="av av-user av-sm" style="background:#3370FF;">{av_ch}</div>'
                    f'<span class="m-sender">{sender}</span><span class="m-time">{t_time}</span>'
                    f'</div>'
                )
                if th.get("file"):
                    parts.append('<div class="t-card-body">' + render_feishu_file_card(th["file"]) + "</div>")
                if th.get("text"):
                    parts.append(f'<div class="t-card-text">{fmt_inline(str(th["text"]))}</div>')
                if th.get("replies"):
                    rep_rows = "".join(
                        f'<div class="t-rep-line"><strong>{html.escape(str(r.get("sender", "Lawrence")))}:</strong> {fmt_inline(str(r.get("text", "")))}</div>'
                        for r in th["replies"]
                    )
                    parts.append(f'<div class="t-rep-box">{rep_rows}</div>')
                parts.append(f'<div class="t-card-actions">{SVG_THUMB}{SVG_COMMENT}{SVG_FORWARD}{SVG_BOOKMARK}</div>')
                parts.append("</div>")
            if top.get("show_plus", True):
                parts.append(
                    '<div class="topic-fab-row">'
                    '<span class="ann-txt-sm">点右下角「+」随时开新话题，多任务并行不串线 →</span>'
                    '<span class="topic-fab">+</span>'
                    '</div>'
                )
            parts.append("</div></div>")

        # Bottom: Authentic 1:1 P2P Feishu Window
        bot = cmp.get("bottom")
        if bot:
            parts.append(f'<div class="sec-kicker" style="margin-top:16px;"><span class="ann-dot">B</span><span>{html.escape(str(bot.get("title", "1:1 私聊：全程免 @，直拖文件，仅本人可见")))}</span></div>')
            parts.append('<div class="feishu-win">')
            parts.append(render_feishu_header({"name": "Lawrence"}, mode="p2p"))
            parts.append('<div class="chat-stream">')
            for m in bot.get("messages", []):
                parts.append(render_message(m))
            parts.append("</div>")
            parts.append(render_feishu_input("发送给 Lawrence"))
            parts.append("</div>")
        return "".join(parts)

    # Single topic window
    out = ['<div class="feishu-win feishu-win-topic">']
    out.append(render_feishu_header(spec.get("chat_header") or {"name": "合同协作话题群", "members": 3, "bots": 1}, mode="topic"))
    out.append('<div class="topic-stream">')
    for th in spec.get("threads", []):
        out.append('<div class="t-card">')
        if th.get("file"):
            out.append('<div class="t-card-body">' + render_feishu_file_card(th["file"]) + "</div>")
        if th.get("title"):
            out.append(f'<div class="t-card-text">{fmt_inline(str(th["title"]))}</div>')
        if th.get("replies"):
            rep_rows = "".join(
                f'<div class="t-rep-line"><strong>{html.escape(str(r.get("sender", "Lawrence")))}:</strong> {fmt_inline(str(r.get("text", "")))}</div>'
                for r in th["replies"]
            )
            out.append(f'<div class="t-rep-box">{rep_rows}</div>')
        out.append(f'<div class="t-card-actions">{SVG_THUMB}{SVG_COMMENT}{SVG_FORWARD}{SVG_BOOKMARK}</div>')
        out.append("</div>")
    if spec.get("show_plus"):
        out.append('<div class="topic-fab-row"><span class="ann-txt-sm">点右下角「+」随时开新话题 →</span><span class="topic-fab">+</span></div>')
    out.append("</div></div>")
    return "".join(out)


def render_word_redline(spec: dict[str, Any]) -> str:
    parts = []
    if spec.get("top_chat"):
        tc = spec["top_chat"]
        top_kicker = html.escape(str(spec.get("top_kicker", "飞书收到独立 Word 附件气泡，点开即可直接审阅")))
        parts.append(f'<div class="sec-kicker"><span class="ann-dot">1</span><span>{top_kicker}</span></div>')
        parts.append('<div class="feishu-win">')
        parts.append(render_feishu_header(tc.get("chat_header") or {"name": "企业法务协作示范群", "members": 3, "bots": 1}, mode="group"))
        parts.append('<div class="chat-stream">')
        for m in tc.get("messages", []):
            parts.append(render_message(m))
        parts.append("</div></div>")

    doc = spec.get("doc", {})
    fname = html.escape(str(doc.get("filename", "设备采购合同_买方修订红线稿.docx")))
    doc_title = html.escape(str(doc.get("doc_title", "办公设备采购合同（买方修订稿）")))

    clauses_html = []
    for cl in doc.get("clauses", []):
        cnum = html.escape(str(cl.get("num", "")))
        ctitle = html.escape(str(cl.get("title", "")))
        segs = []
        for sg in cl.get("segments", []):
            t = sg.get("t", "n")
            txt = html.escape(str(sg.get("text", "")))
            if t == "del":
                segs.append(f'<del class="w-del">{txt}</del>')
            elif t == "ins":
                segs.append(f'<ins class="w-ins">{txt}</ins>')
            else:
                segs.append(f'<span>{txt}</span>')
        clauses_html.append(
            '<div class="w-clause">'
            '<div class="w-change-bar"></div>'
            '<div class="w-clause-main">'
            f'<div class="w-clause-t"><strong>{cnum} {ctitle}</strong></div>'
            f'<div class="w-clause-p">{"".join(segs)}</div>'
            '</div></div>'
        )

    comments_html = []
    for cm in doc.get("comments", []):
        lvl = cm.get("level", "high")
        tag = html.escape(str(cm.get("tag", "高风险")))
        clause_ref = html.escape(str(cm.get("clause", "")))
        body = fmt_inline(str(cm.get("text", "")))
        tag_cls = "wc-tag-high" if lvl == "high" else "wc-tag-med"
        comments_html.append(
            '<div class="w-cm-card">'
            f'<div class="w-cm-top"><span class="w-cm-av">L</span><span class="w-cm-author">Lawrence</span><span class="w-cm-ref">{clause_ref}</span></div>'
            f'<div class="w-cm-lvl {tag_cls}">{tag}</div>'
            f'<div class="w-cm-body">{body}</div>'
            '</div>'
        )

    doc_kicker = html.escape(str(spec.get("doc_kicker", "在 Microsoft Word 打开后的真实修订痕迹（红删蓝增）与右侧批注")))
    edit_cnt = sum(1 for cl in doc.get("clauses", []) for sg in cl.get("segments", []) if sg.get("t") in ("del", "ins"))
    cm_cnt = len(doc.get("comments", []))
    default_stat = f"共 {edit_cnt} 处修改 · {cm_cnt} 条批注" if (edit_cnt or cm_cnt) else "修订记录"
    ribbon_stat = html.escape(str(doc.get("stat", default_stat)))
    cm_pane_title = html.escape(str(doc.get("comments_title", "批注")))

    parts.append(f'<div class="sec-kicker" style="margin-top:16px;"><span class="ann-dot">2</span><span>{doc_kicker}</span></div>')
    parts.append(
        '<div class="word-win">'
        '<div class="word-top">'
        '<div class="mac-dots"><span class="md-r"></span><span class="md-y"></span><span class="md-g"></span></div>'
        f'<div class="word-win-title">{fname} — Microsoft Word</div>'
        '<div class="word-top-spacer"></div>'
        '</div>'
        '<div class="word-ribbon-tabs">'
        '<span>开始</span><span>插入</span><span>布局</span><span class="wrt-active">审阅</span><span>视图</span>'
        '</div>'
        '<div class="word-ribbon-tools">'
        '<span class="wt-chip wt-on">修订：开启</span>'
        '<span class="wt-chip">显示：所有标记</span>'
        '<span class="wt-chip">批注：显示</span>'
        f'<span class="wt-stat">{ribbon_stat}</span>'
        '</div>'
        '<div class="word-desk">'
        f'<div class="word-a4"><div class="wa4-title">{doc_title}</div>{"".join(clauses_html)}</div>'
        f'<div class="word-cm-pane"><div class="wcp-hdr">{cm_pane_title}</div>{"".join(comments_html)}</div>'
        '</div>'
        '</div>'
    )
    return "".join(parts)


CS_ICONS = {
    "at": '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="#3370FF" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M16 8v5a3 3 0 0 0 6 0v-1a10 10 0 1 0-4 8"/></svg>',
    "reply": '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="#F54A45" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><polyline points="9 14 4 9 9 4"/><path d="M20 20v-7a4 4 0 0 0-4-4H4"/></svg>',
    "mic": '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="#3370FF" stroke-width="2" stroke-linecap="round"><rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10a7 7 0 0 0 14 0"/><line x1="12" y1="19" x2="12" y2="22"/></svg>',
    "typing": '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="#3370FF" stroke-width="2" stroke-linecap="round"><rect x="2" y="5" width="20" height="14" rx="2.5"/><line x1="6" y1="10" x2="6.01" y2="10"/><line x1="10" y1="10" x2="10.01" y2="10"/><line x1="14" y1="10" x2="14.01" y2="10"/><line x1="18" y1="10" x2="18.01" y2="10"/><line x1="7" y1="15" x2="17" y2="15"/></svg>',
    "file": '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="#3370FF" stroke-width="2" stroke-linecap="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>',
    "shield": '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="#3370FF" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><polyline points="9 12 11 14 15 10"/></svg>',
    "spark": '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="#3370FF" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l1.9 5.8L20 11l-6.1 2.2L12 19l-1.9-5.8L4 11l6.1-2.2z"/></svg>',
}


def render_cheatsheet(spec: dict[str, Any]) -> str:
    """Clean Apple / Feishu Help-Center white card — ZERO marketing banner, ZERO yellow box."""
    kicker = html.escape(str(spec.get("kicker", "飞书使用指南")))
    title = html.escape(str(spec.get("doc_title") or (spec.get("banner") or {}).get("title") or "飞书 30 秒上手速查卡"))
    sub = html.escape(str(spec.get("doc_subtitle") or (spec.get("banner") or {}).get("subtitle") or ""))

    rules_html = []
    for r in spec.get("rules", []):
        ico_key = str(r.get("icon", "spark"))
        ico_svg = CS_ICONS.get(ico_key, CS_ICONS["spark"])
        rt = html.escape(str(r.get("title", "")))
        rd = fmt_inline(str(r.get("desc", "")))
        rules_html.append(
            '<div class="hc-rule">'
            f'<div class="hc-rule-ico">{ico_svg}</div>'
            f'<div class="hc-rule-txt"><div class="hc-rule-t">{rt}</div><div class="hc-rule-d">{rd}</div></div>'
            '</div>'
        )

    sec_html = ""
    if spec.get("security_note"):
        sec_html = (
            '<div class="hc-note">'
            '<div class="hc-note-t">数据安全与零顾虑体验</div>'
            f'<div class="hc-note-d">{fmt_inline(str(spec["security_note"]))}</div>'
            '</div>'
        )

    qa_html = ""
    if spec.get("quick_actions"):
        qt_hdr = html.escape(str(spec.get("quick_title", "现在就能试（直接回复数字，30 秒看效果）")))
        rows = []
        for qa in spec["quick_actions"]:
            k = html.escape(str(qa.get("key", "1")))
            t = html.escape(str(qa.get("title", "")))
            d = fmt_inline(str(qa.get("desc", "")))
            rows.append(
                '<div class="hc-qa-row">'
                f'<span class="hc-qa-num">回 {k}</span>'
                f'<div class="hc-qa-text"><strong>{t}</strong>：{d}</div>'
                '</div>'
            )
        qa_html = f'<div class="hc-qa"><div class="hc-qa-hdr">{qt_hdr}</div>{"".join(rows)}</div>'

    return (
        '<div class="hc-sheet">'
        '<div class="hc-topbar"></div>'
        '<div class="hc-head">'
        f'<div class="hc-kicker">{kicker}</div>'
        f'<div class="hc-title">{title}</div>'
        f'<div class="hc-sub">{sub}</div>'
        '</div>'
        f'<div class="hc-rules">{"".join(rules_html)}</div>'
        f'{sec_html}'
        f'{qa_html}'
        '</div>'
    )


def build_html(spec: dict[str, Any]) -> tuple[str, int]:
    view_type = spec.get("type", "group")
    logical_w = int(spec.get("logical_width", 760))

    # Restrained Feishu Help Center heading (outside the window, for non-cheatsheet views)
    top_heading = ""
    if view_type != "cheatsheet":
        dt = spec.get("doc_title") or (spec.get("banner") or {}).get("title") or ""
        ds = spec.get("doc_subtitle") or (spec.get("banner") or {}).get("subtitle") or ""
        if dt:
            sub_el = f'<div class="doc-sub">{html.escape(str(ds))}</div>' if ds else ""
            top_heading = f'<div class="doc-head"><div class="doc-title">{html.escape(str(dt))}</div>{sub_el}</div>'

    if view_type == "group":
        body = render_group_or_p2p(spec, is_p2p=False)
    elif view_type == "p2p":
        body = render_group_or_p2p(spec, is_p2p=True)
    elif view_type == "topic":
        body = render_topic(spec)
    elif view_type == "word-redline":
        body = render_word_redline(spec)
    elif view_type == "cheatsheet":
        body = render_cheatsheet(spec)
    else:
        body = render_group_or_p2p(spec, is_p2p=False)

    cap = spec.get("caption")
    if not cap and spec.get("footer"):
        cap = spec["footer"]["text"] if isinstance(spec["footer"], dict) else str(spec["footer"])
    cap_html = f'<div class="doc-caption">{fmt_inline(str(cap))}</div>' if cap else ""

    html_doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: {logical_w}px;
    background: {SENTINEL_HEX};
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
    color: #1F2329;
    -webkit-font-smoothing: antialiased;
  }}
  #card-root {{
    width: {logical_w}px;
    background: #F5F6F7;
    padding: 20px 22px 18px 22px;
  }}

  /* Restrained Help-Center title (NO colored banner!) */
  .doc-head {{ margin-bottom: 14px; padding: 0 2px; }}
  .doc-title {{ font-size: 22px; font-weight: 700; color: #1F2329; line-height: 1.35; }}
  .doc-sub {{ font-size: 14px; color: #646A73; margin-top: 4px; line-height: 1.45; }}
  .doc-caption {{
    margin-top: 12px; padding: 0 4px;
    font-size: 13.5px; color: #646A73; line-height: 1.5;
  }}
  .sec-kicker {{
    display: flex; align-items: center; gap: 8px;
    margin-bottom: 8px; padding-left: 2px;
    font-size: 15px; font-weight: 600; color: #1F2329;
  }}

  /* Authentic Feishu Window Shell */
  .feishu-win {{
    background: #FFFFFF;
    border: 1px solid #DEE0E3;
    border-radius: 10px;
    box-shadow: 0 4px 16px rgba(31, 35, 41, 0.06);
    overflow: hidden;
  }}
  .feishu-win-topic {{ background: #F5F6F7; }}

  /* Authentic Feishu Header */
  .feishu-hdr {{
    background: #FFFFFF;
    border-bottom: 1px solid #DEE0E3;
  }}
  .fh-top {{
    display: flex; align-items: center; gap: 11px;
    padding: 12px 16px 10px 16px;
  }}
  .fh-grp-av {{
    width: 36px; height: 36px; border-radius: 50%;
    color: #FFFFFF; font-size: 15px; font-weight: 700;
    display: flex; align-items: center; justify-content: center;
    flex-shrink: 0;
  }}
  .fh-mid {{ flex: 1; min-width: 0; }}
  .fh-name-row {{ display: flex; align-items: center; gap: 7px; }}
  .fh-name {{ font-size: 16px; font-weight: 600; color: #1F2329; }}
  .fh-cnt {{ display: inline-flex; align-items: center; gap: 3px; font-size: 12px; color: #8F959E; margin-left: 2px; }}
  .fh-vsep {{ color: #DEE0E3; margin: 0 3px; }}
  .fh-tabs {{ display: flex; align-items: center; gap: 12px; margin-top: 5px; }}
  .fh-tab {{
    display: inline-flex; align-items: center; gap: 4px;
    font-size: 12.5px; color: #646A73; font-weight: 500;
    padding: 2px 8px; border-radius: 5px;
  }}
  .fh-tab-active {{ background: #E8F0FE; color: #3370FF; font-weight: 600; }}
  .fh-tab-plus {{ color: #646A73; font-size: 15px; padding: 0 4px; }}
  .fh-right {{ display: flex; align-items: center; gap: 14px; flex-shrink: 0; }}
  .fh-topic-tabs {{
    display: flex; align-items: center; gap: 22px;
    padding: 0 18px;
    border-top: 1px solid #F2F3F5;
  }}
  .ftt {{ font-size: 13.5px; color: #646A73; padding: 8px 0 7px 0; font-weight: 500; }}
  .ftt-active {{ color: #3370FF; font-weight: 600; border-bottom: 2px solid #3370FF; }}

  /* Message Stream */
  .chat-stream {{
    background: #FFFFFF;
    padding: 18px 18px 12px 18px;
    display: flex; flex-direction: column; gap: 16px;
  }}
  .step-panels {{ background: #FFFFFF; }}
  .step-panel {{
    padding: 14px 18px 16px 18px;
    border-bottom: 1px dashed #DEE0E3;
  }}
  .step-panel:last-child {{ border-bottom: none; }}
  .step-panel-mobile {{ background: #FAFAFB; }}
  .sp-hdr {{
    display: flex; align-items: center; gap: 8px;
    font-size: 14.5px; font-weight: 600; color: #1F2329;
    margin-bottom: 12px;
  }}

  /* Authentic Left-Aligned Feishu Message */
  .m-row {{ display: flex; align-items: flex-start; gap: 10px; }}
  .av {{
    width: 34px; height: 34px; border-radius: 50%;
    flex-shrink: 0; display: flex; align-items: center; justify-content: center;
    margin-top: 2px; overflow: hidden;
  }}
  .av-sm {{ width: 28px; height: 28px; font-size: 12px !important; margin-top: 0; }}
  .av-user {{ color: #FFFFFF; font-size: 14px; font-weight: 600; }}
  .m-col {{ flex: 1; min-width: 0; }}
  .m-hdr {{
    display: flex; align-items: center; flex-wrap: wrap; gap: 6px;
    margin-bottom: 5px;
  }}
  .m-sender {{ font-size: 12.5px; color: #646A73; font-weight: 500; }}
  .bot-badge {{
    display: inline-block; padding: 1px 6px; border-radius: 4px;
    background: #F0E6FF; color: #7F3BF5; font-size: 11px; font-weight: 600;
  }}
  .m-time {{ font-size: 11.5px; color: #8F959E; }}
  .m-bubbles {{ display: flex; flex-direction: column; align-items: flex-start; gap: 8px; }}

  /* Authentic Feishu Bubbles (Borderless!) */
  .bubble {{
    display: inline-block;
    max-width: 96%;
    border-radius: 10px;
    padding: 10px 14px;
    font-size: 15px;
    line-height: 1.62;
    color: #1F2329;
  }}
  .b-user {{ background: #E1EAFF; }}
  .b-bot {{ background: #F0F1F2; }}
  .b-text strong {{ font-weight: 600; color: #1F2329; }}
  /* Native Feishu @Mention: transparent bg, #3370FF text */
  .feishu-mention {{ color: #3370FF; font-weight: 500; }}
  .feishu-link {{ color: #3370FF; }}
  .feishu-code {{
    padding: 1px 5px; border-radius: 4px;
    background: rgba(31, 35, 41, 0.06); font-size: 13.5px;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  }}

  /* Authentic Feishu Quote Bar inside bubble */
  .feishu-quote {{
    border-left: 2px solid #8F959E;
    padding-left: 8px;
    margin-bottom: 6px;
    font-size: 12.5px;
    color: #646A73;
    line-height: 1.4;
  }}

  /* Markdown list inside bot reply (04 legal search) */
  .md-src-title {{
    margin-top: 10px; padding-top: 8px;
    border-top: 1px solid #DEE0E3;
    font-size: 14px; font-weight: 600; color: #1F2329;
    margin-bottom: 4px;
  }}
  .md-list {{ margin-left: 18px; font-size: 14px; line-height: 1.6; color: #1F2329; }}
  .md-list li {{ margin-bottom: 4px; }}

  /* Separate Authentic Feishu File Card Bubble */
  .file-card {{
    position: relative;
    display: inline-flex; align-items: center; gap: 12px;
    min-width: 340px; max-width: 440px;
    background: #FFFFFF;
    border: 1px solid #DEE0E3;
    border-radius: 10px;
    padding: 11px 14px;
  }}
  .file-card-quoted {{
    display: inline-block;
    min-width: 340px; max-width: 450px;
    background: #FFFFFF;
    border: 1px solid #DEE0E3;
    border-radius: 10px;
    padding: 10px 14px 12px 14px;
  }}
  .fc-inner {{ display: flex; align-items: center; gap: 12px; margin-top: 6px; }}
  .f-ico {{
    position: relative;
    width: 36px; height: 42px; border-radius: 6px;
    display: flex; align-items: center; justify-content: center;
    flex-shrink: 0;
  }}
  .f-ico-fold {{
    position: absolute; top: 0; right: 0;
    width: 10px; height: 10px;
    background: rgba(255,255,255,0.35);
    border-bottom-left-radius: 4px;
  }}
  .fc-meta {{ flex: 1; min-width: 0; }}
  .fc-name {{ font-size: 14.5px; font-weight: 500; color: #1F2329; line-height: 1.35; word-break: break-all; }}
  .fc-size {{ font-size: 12px; color: #8F959E; margin-top: 2px; }}
  .fc-icons {{ display: flex; align-items: center; gap: 12px; flex-shrink: 0; margin-left: 8px; }}

  /* Authentic Desktop Hover Toolbar on File Card */
  .fc-desktop-hover {{ margin-top: 28px; margin-bottom: 4px; }}
  .desk-hover-bar {{
    position: absolute;
    top: -26px; right: 8px;
    display: flex; align-items: center; gap: 4px;
    background: #FFFFFF;
    border: 1px solid #DEE0E3;
    border-radius: 8px;
    padding: 3px 8px;
    box-shadow: 0 4px 14px rgba(31, 35, 41, 0.12);
  }}
  .dh-emoji {{ font-size: 14px; padding: 1px 2px; }}
  .dh-sep {{ width: 1px; height: 15px; background: #DEE0E3; margin: 0 4px; }}
  .dh-ico {{
    display: inline-flex; align-items: center; justify-content: center;
    width: 26px; height: 26px; border-radius: 6px; color: #646A73;
  }}
  .dh-reply-ring {{
    color: #F54A45;
    border: 2px solid #F54A45;
    border-radius: 50%;
    background: rgba(245, 74, 69, 0.08);
  }}
  .dh-callout {{
    position: absolute;
    top: -24px; left: 372px;
    white-space: nowrap;
    display: inline-flex; align-items: center; gap: 5px;
  }}

  /* Authentic Mobile Long-Press Menu */
  .fc-mobile-lp {{ margin-bottom: 108px; }}
  .mob-lp-sheet {{
    position: absolute;
    left: 12px; bottom: -102px;
    background: #2C2E33;
    color: #FFFFFF;
    border-radius: 12px;
    padding: 8px 14px 10px 14px;
    box-shadow: 0 8px 24px rgba(15, 23, 42, 0.24);
    min-width: 260px;
  }}
  .mob-emoji-row {{
    display: flex; align-items: center; justify-content: space-between;
    font-size: 16px; padding-bottom: 7px; margin-bottom: 7px;
    border-bottom: 1px solid rgba(255,255,255,0.12);
  }}
  .mob-e-plus {{
    width: 20px; height: 20px; border-radius: 50%;
    background: rgba(255,255,255,0.14);
    font-size: 13px; display: inline-flex; align-items: center; justify-content: center;
  }}
  .mob-act-row {{ display: flex; align-items: center; justify-content: space-between; gap: 14px; }}
  .mob-act {{
    display: flex; flex-direction: column; align-items: center; gap: 3px;
    font-size: 11.5px; color: #E5E6EB; padding: 3px 6px;
  }}
  .mob-act-ico {{ display: flex; align-items: center; justify-content: center; width: 24px; height: 24px; color: #FFFFFF; }}
  .mob-act-ring {{
    border: 2px solid #F54A45;
    border-radius: 8px;
    background: rgba(245, 74, 69, 0.22);
    color: #FFFFFF;
    font-weight: 600;
  }}
  .mob-callout {{
    position: absolute;
    left: 286px; bottom: -66px;
    white-space: nowrap;
    display: inline-flex; align-items: center; gap: 5px;
  }}

  /* Authentic Typing Reaction Pill */
  .typing-row {{ display: flex; align-items: center; gap: 8px; margin-top: 6px; }}
  .typing-pill {{
    display: inline-flex; align-items: center; gap: 5px;
    padding: 2px 9px; border-radius: 12px;
    background: #F2F3F5; color: #646A73; font-size: 12px; font-weight: 500;
    border: 2px solid #F54A45;
  }}

  /* Help-Center Minimal Red Annotations (2px #F54A45 ONLY) */
  .red-outline {{
    outline: 2px solid #F54A45;
    outline-offset: 2px;
  }}
  .ann-inline {{ display: inline-flex; align-items: center; gap: 5px; margin-left: 6px; }}
  .ann-dot {{
    display: inline-flex; align-items: center; justify-content: center;
    width: 20px; height: 20px; border-radius: 50%;
    background: #F54A45; color: #FFFFFF;
    font-size: 12px; font-weight: 700; flex-shrink: 0;
  }}
  .ann-txt {{ font-size: 13px; font-weight: 600; color: #F54A45; }}
  .ann-txt-sm {{ font-size: 12.5px; font-weight: 600; color: #F54A45; }}

  /* Authentic Feishu Bottom Input Box */
  .feishu-input-wrap {{ padding: 8px 16px 14px 16px; background: #FFFFFF; }}
  .feishu-input {{
    border: 1px solid #DEE0E3; border-radius: 8px; background: #FFFFFF;
    padding: 9px 12px;
    display: flex; align-items: center; justify-content: space-between;
  }}
  .fi-ph {{ font-size: 13.5px; color: #8F959E; }}
  .fi-icons {{ display: flex; align-items: center; gap: 11px; color: #646A73; }}
  .fi-aa {{ font-size: 14px; font-weight: 500; font-family: Georgia, serif; }}
  .fi-at {{ font-size: 15px; font-weight: 500; }}

  /* Authentic Feishu Topic Group Cards */
  .topic-stream {{
    padding: 14px 16px 14px 16px;
    display: flex; flex-direction: column; gap: 12px;
    background: #F5F6F7;
  }}
  .t-card {{
    background: #FFFFFF;
    border: 1px solid #E5E6EB;
    border-radius: 10px;
    padding: 14px 16px 12px 16px;
  }}
  .t-card-hdr {{ display: flex; align-items: center; gap: 8px; margin-bottom: 10px; }}
  .t-card-body {{ margin-bottom: 10px; }}
  .t-card-text {{ font-size: 15px; color: #1F2329; line-height: 1.55; margin-bottom: 10px; }}
  .t-rep-box {{
    background: #F5F6F8;
    border-radius: 6px;
    padding: 9px 12px;
    font-size: 13px; color: #4E5969; line-height: 1.55;
    display: flex; flex-direction: column; gap: 4px;
    margin-bottom: 10px;
  }}
  .t-rep-line strong {{ color: #1F2329; font-weight: 600; }}
  .t-card-actions {{ display: flex; align-items: center; gap: 18px; color: #646A73; }}
  .topic-fab-row {{
    display: flex; align-items: center; justify-content: flex-end; gap: 10px;
    margin-top: 2px;
  }}
  .topic-fab {{
    width: 40px; height: 40px; border-radius: 50%;
    background: #3370FF; color: #FFFFFF;
    font-size: 24px; font-weight: 400;
    display: inline-flex; align-items: center; justify-content: center;
    box-shadow: 0 3px 10px rgba(51, 112, 255, 0.35);
    outline: 2px solid #F54A45; outline-offset: 3px;
  }}

  /* Authentic Microsoft Word Review Window (03) */
  .word-win {{
    background: #FFFFFF;
    border: 1px solid #D0D3D9;
    border-radius: 10px;
    box-shadow: 0 4px 16px rgba(31, 35, 41, 0.08);
    overflow: hidden;
  }}
  .word-top {{
    display: flex; align-items: center; justify-content: space-between;
    background: #F3F4F6;
    padding: 9px 14px;
    border-bottom: 1px solid #E2E5EA;
  }}
  .mac-dots {{ display: flex; gap: 7px; width: 54px; }}
  .md-r {{ width: 11px; height: 11px; border-radius: 50%; background: #FF5F56; }}
  .md-y {{ width: 11px; height: 11px; border-radius: 50%; background: #FFBD2E; }}
  .md-g {{ width: 11px; height: 11px; border-radius: 50%; background: #27C93F; }}
  .word-win-title {{ font-size: 13px; font-weight: 600; color: #1F2329; }}
  .word-top-spacer {{ width: 54px; }}
  .word-ribbon-tabs {{
    display: flex; align-items: center; gap: 22px;
    background: #FFFFFF; padding: 0 18px;
    border-bottom: 1px solid #E5E7EB;
    font-size: 13px; color: #4E5969;
  }}
  .word-ribbon-tabs span {{ padding: 8px 2px 7px 2px; }}
  .wrt-active {{ color: #2B579A; font-weight: 700; border-bottom: 2px solid #2B579A; }}
  .word-ribbon-tools {{
    display: flex; align-items: center; gap: 10px;
    background: #F9FAFB; padding: 7px 16px;
    border-bottom: 1px solid #E5E7EB;
    font-size: 12px; color: #4E5969;
  }}
  .wt-chip {{
    padding: 2px 9px; border-radius: 4px;
    background: #FFFFFF; border: 1px solid #D5D8DE; color: #374151; font-weight: 500;
  }}
  .wt-on {{ background: #EBF2FC; border-color: #93B8F5; color: #1D4ED8; font-weight: 600; }}
  .wt-stat {{ margin-left: auto; color: #646A73; font-size: 12px; }}
  .word-desk {{
    display: flex; gap: 14px;
    background: #E8EAED;
    padding: 16px;
  }}
  .word-a4 {{
    flex: 1.55;
    background: #FFFFFF;
    padding: 20px 22px 20px 16px;
    box-shadow: 0 1px 6px rgba(0, 0, 0, 0.10);
    font-family: "Songti SC", "STSong", "SimSun", "PingFang SC", serif;
  }}
  .wa4-title {{
    text-align: center; font-size: 17px; font-weight: 700; color: #111827;
    margin-bottom: 14px; padding-bottom: 8px; border-bottom: 1px solid #E5E7EB;
  }}
  .w-clause {{ display: flex; gap: 10px; margin-bottom: 13px; }}
  .w-clause:last-child {{ margin-bottom: 0; }}
  .w-change-bar {{ width: 3px; background: #D93025; border-radius: 1px; flex-shrink: 0; margin: 3px 0; }}
  .w-clause-main {{ flex: 1; }}
  .w-clause-t {{ font-size: 14.5px; color: #111827; margin-bottom: 3px; font-family: -apple-system, "PingFang SC", sans-serif; }}
  .w-clause-p {{ font-size: 14.5px; line-height: 1.7; color: #1F2329; }}
  .w-del {{ color: #C62828; text-decoration: line-through; text-decoration-thickness: 1.5px; }}
  .w-ins {{ color: #1565C0; text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1.5px; }}
  .word-cm-pane {{
    flex: 1;
    display: flex; flex-direction: column; gap: 10px;
  }}
  .wcp-hdr {{ font-size: 12.5px; font-weight: 600; color: #4E5969; padding-left: 2px; }}
  .w-cm-card {{
    background: #FFFFFF;
    border: 1px solid #D5D8DE;
    border-radius: 6px;
    padding: 10px 12px;
    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.05);
  }}
  .w-cm-top {{ display: flex; align-items: center; gap: 6px; margin-bottom: 5px; }}
  .w-cm-av {{
    width: 18px; height: 18px; border-radius: 50%;
    background: #2B579A; color: #FFFFFF; font-size: 11px; font-weight: 700;
    display: inline-flex; align-items: center; justify-content: center;
  }}
  .w-cm-author {{ font-size: 12px; font-weight: 600; color: #1F2329; }}
  .w-cm-ref {{ margin-left: auto; font-size: 11.5px; color: #8F959E; }}
  .w-cm-lvl {{ font-size: 12px; font-weight: 600; margin-bottom: 4px; }}
  .wc-tag-high {{ color: #D93025; }}
  .wc-tag-med {{ color: #C27803; }}
  .w-cm-body {{ font-size: 13px; line-height: 1.52; color: #374151; }}

  /* Clean Apple / Feishu Help-Center White Cheatsheet (00, 05) */
  .hc-sheet {{
    background: #FFFFFF;
    border: 1px solid #DEE0E3;
    border-radius: 14px;
    overflow: hidden;
    box-shadow: 0 4px 16px rgba(31, 35, 41, 0.05);
  }}
  .hc-topbar {{ height: 4px; background: #3370FF; }}
  .hc-head {{ padding: 24px 28px 18px 28px; border-bottom: 1px solid #EFF0F1; }}
  .hc-kicker {{ font-size: 13.5px; font-weight: 600; color: #3370FF; letter-spacing: 0.4px; margin-bottom: 6px; }}
  .hc-title {{ font-size: 28px; font-weight: 700; color: #1F2329; line-height: 1.3; }}
  .hc-sub {{ font-size: 16.5px; color: #646A73; margin-top: 6px; line-height: 1.45; }}
  .hc-rules {{ padding: 8px 28px 6px 28px; }}
  .hc-rule {{
    display: flex; align-items: flex-start; gap: 14px;
    padding: 15px 0;
    border-bottom: 1px solid #F2F3F5;
  }}
  .hc-rule:last-child {{ border-bottom: none; }}
  .hc-rule-ico {{
    width: 42px; height: 42px; border-radius: 10px;
    background: #F5F7FA;
    display: flex; align-items: center; justify-content: center;
    flex-shrink: 0; margin-top: 2px;
  }}
  .hc-rule-txt {{ flex: 1; }}
  .hc-rule-t {{ font-size: 19px; font-weight: 700; color: #1F2329; margin-bottom: 4px; }}
  .hc-rule-d {{ font-size: 16.5px; color: #4E5969; line-height: 1.55; }}
  .hc-rule-d strong {{ color: #1F2329; font-weight: 600; }}
  .hc-note {{
    margin: 6px 28px 18px 28px;
    padding: 14px 18px;
    background: #F7F8FA;
    border-radius: 10px;
    border: 1px solid #E5E6EB;
  }}
  .hc-note-t {{ font-size: 15.5px; font-weight: 700; color: #1F2329; margin-bottom: 4px; }}
  .hc-note-d {{ font-size: 15px; color: #4E5969; line-height: 1.55; }}
  .hc-qa {{
    margin: 0 28px 24px 28px;
    padding: 16px 18px;
    background: #F5F8FF;
    border: 1px solid #D6E4FF;
    border-radius: 10px;
  }}
  .hc-qa-hdr {{ font-size: 16.5px; font-weight: 700; color: #1F2329; margin-bottom: 10px; }}
  .hc-qa-row {{
    display: flex; align-items: center; gap: 12px;
    padding: 9px 12px;
    background: #FFFFFF;
    border: 1px solid #E5ECFA;
    border-radius: 8px;
    margin-bottom: 8px;
  }}
  .hc-qa-row:last-child {{ margin-bottom: 0; }}
  .hc-qa-num {{
    flex-shrink: 0; padding: 3px 11px; border-radius: 6px;
    background: #3370FF; color: #FFFFFF; font-size: 15px; font-weight: 700;
  }}
  .hc-qa-text {{ font-size: 15.5px; color: #1F2329; line-height: 1.45; }}
</style>
</head>
<body>
  <div id="card-root">
    {top_heading}
    {body}
    {cap_html}
  </div>
</body>
</html>"""
    return html_doc, logical_w


def crop_and_save_true_rgb(raw_png: str, out_png: str, target_width: int) -> tuple[int, int, int]:
    """Auto-crop sentinel margin and save as TRUE 24-bit RGB PNG (zero quantization!)."""
    if Image is None:
        shutil.copy2(raw_png, out_png)
        return (0, 0, os.path.getsize(out_png))

    im = Image.open(raw_png).convert("RGB")
    bg = Image.new("RGB", im.size, SENTINEL_BG)
    diff = ImageChops.difference(im, bg)
    bbox = diff.getbbox()
    if bbox:
        im = im.crop(bbox)

    if target_width and im.width != target_width:
        new_h = int(round(im.height * (target_width / im.width)))
        im = im.resize((target_width, new_h), Image.Resampling.LANCZOS)

    # True 24-bit RGB lossless PNG — ZERO palette quantization, ZERO banding!
    im.save(out_png, format="PNG", optimize=True, compress_level=9)
    return (im.width, im.height, os.path.getsize(out_png))


def render_pillow_fallback(spec: dict[str, Any], out_png: str, target_width: int) -> tuple[int, int, int]:
    if Image is None:
        raise RuntimeError("Neither headless Chrome/Chromium nor Pillow is available.")
    font_paths = [
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    ]
    fp = next((p for p in font_paths if os.path.isfile(p)), None)
    f_title = ImageFont.truetype(fp, 28) if fp else ImageFont.load_default()
    f_body = ImageFont.truetype(fp, 20) if fp else ImageFont.load_default()

    lines: list[str] = []
    title = str(spec.get("doc_title") or (spec.get("banner") or {}).get("title") or "Lawrence 飞书使用示范")
    for m in spec.get("messages", []):
        sender = m.get("sender") or ("Lawrence" if m.get("role") == "bot" else "用户")
        txt = m.get("text") or (f"[文件] {m['file']['name']}" if m.get("file") else "")
        lines.append(f"{sender}: {txt}")
    for r in spec.get("rules", []):
        lines.append(f"• {r.get('title', '')} — {r.get('desc', '')}")

    w = min(target_width, 960)
    h = max(320, 110 + len(lines) * 48)
    im = Image.new("RGB", (w, h), (255, 255, 255))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, w, 4), fill=(51, 112, 255))
    d.text((28, 24), title, font=f_title, fill=(31, 35, 41))
    y = 82
    for ln in lines:
        d.text((28, y), ln[:50], font=f_body, fill=(78, 89, 105))
        y += 44
    im.save(out_png, format="PNG", optimize=True)
    return (w, h, os.path.getsize(out_png))


def render_spec(spec: dict[str, Any], out_png: str, target_width: int = 1040, max_kb: int = 0) -> dict[str, Any]:
    """Render spec to a crisp true 24-bit RGB PNG. `max_kb` is kept for CLI backward compat."""
    del max_kb  # Never degrade image quality with 256-color palette quantization!
    out_path = Path(out_png).expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    browser = find_browser()
    if not browser:
        w, h, sz = render_pillow_fallback(spec, str(out_path), target_width)
        return {"ok": True, "engine": "pillow-fallback", "out": str(out_path), "width": w, "height": h, "bytes": sz}

    doc_html, logical_w = build_html(spec)
    tmp_dir = Path("/tmp/lawrence-onboarding")
    tmp_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(tmp_dir), prefix="mock-") as td:
        html_file = os.path.join(td, "mock.html")
        raw_png = os.path.join(td, "raw.png")
        with open(html_file, "w", encoding="utf-8") as fh:
            fh.write(doc_html)

        tall_h = int(spec.get("viewport_height", 3000))
        cmd = [
            browser,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--hide-scrollbars",
            "--disable-extensions",
            "--disable-background-networking",
            "--force-device-scale-factor=2",
            f"--window-size={logical_w},{tall_h}",
            f"--screenshot={raw_png}",
            f"file://{html_file}",
        ]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
        if res.returncode != 0 or not os.path.isfile(raw_png):
            w, h, sz = render_pillow_fallback(spec, str(out_path), target_width)
            return {
                "ok": True,
                "engine": "pillow-fallback",
                "warning": res.stderr.decode("utf-8", errors="ignore")[:240],
                "out": str(out_path),
                "width": w,
                "height": h,
                "bytes": sz,
            }

        w, h, sz = crop_and_save_true_rgb(raw_png, str(out_path), target_width=target_width)
        return {"ok": True, "engine": "headless-chrome", "out": str(out_path), "width": w, "height": h, "bytes": sz}


def main() -> int:
    ap = argparse.ArgumentParser(description="Render 1:1 authentic Feishu / Word UI documentation mockups (24-bit RGB PNG).")
    ap.add_argument("--spec", help="Path to JSON spec file (or '-' for stdin)")
    ap.add_argument("--out", help="Output PNG path")
    ap.add_argument("--width", type=int, default=1040, help="Target output PNG width in px (default: 1040)")
    ap.add_argument("--max-kb", type=int, default=0, help="Deprecated no-op kept for CLI compatibility (always true 24-bit RGB)")
    ap.add_argument("--schema", action="store_true", help="Print JSON spec schema and exit")
    args = ap.parse_args()

    if args.schema:
        print(SCHEMA_DOC)
        return 0
    if not args.spec or not args.out:
        ap.error("--spec and --out are required (or pass --schema)")

    if args.spec == "-":
        spec = json.load(sys.stdin)
    else:
        with open(args.spec, "r", encoding="utf-8") as fh:
            spec = json.load(fh)

    info = render_spec(spec, args.out, target_width=args.width, max_kb=args.max_kb)
    print(json.dumps(info, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
