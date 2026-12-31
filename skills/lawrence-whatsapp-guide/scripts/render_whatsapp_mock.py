#!/usr/bin/env python3
"""Authentic WhatsApp Mobile UI Mockup Renderer (EN & zh-HK, Light & Dark).

Reuses the pixel-accurate WhatsApp Android template (`wa-ui/mobile.css`,
`wa-ui/symbols.js`, `wa-ui/engine.js`) and renders crisp 24-bit RGB PNGs via
headless Chrome/Chromium (~1s). Enforces EN / zh-HK only (blocks Simplified
Chinese in zh-HK mode).

Usage:
  python3 render_whatsapp_mock.py --schema
  python3 render_whatsapp_mock.py --spec custom.json --out custom.png --lang en
"""

from __future__ import annotations

import argparse
import glob
import html
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
WA_UI_DIR = SCRIPT_DIR / "wa-ui"

# Strictly Simplified-only characters that never appear in authentic zh-HK Traditional Chinese.
# Note: excludes valid Traditional chars like 准(批准/核准), 余(姓), 几, 划, 征, 吓.
STRICT_SIMP_ONLY = set(
    "这们为发会说来对时实经进过还样么种给开动题问关务业统处审签买单货违赔责权证询档编输导语简复认联请设优组协隐护险据网图页标码号节项额预迟验续涨辖诉执"
    "让从与东两严举义习书乱云亚产亲亿仅传伤伦伪伟体佣侦侧侨儿党兰兴养内册写军农决况冻净凉减凤凭凯击刘则刚创删剂削剑剥剧剩剪副割劝办劳励劲"
    "卖厂历压厌厕县参双变叙叶叹听启吴员吗呐呜响国图圆圣场坏块坚坛坝坞坟坠垄垒垦垫垮墙头夸夹夺奋奖奥妆妇妈婴婶嫁嫩孙学宁宝宠宪宫宽宾寝专寻导寿将"
    "尘尝尧尴尽层届属屡岁岂岗岛岩岭岳峡峰崭帮师帐带帧币帅广庄庆库应底庙庞废庭康廉廊异弃弊张弥弦弯弹强归当录彻径御忆忧态怂怎总恋恒恳恶恼悉悬悯闷"
    "惊惧惨惩惫惭惯懒战戏扩扫扬扰抚抛抢护报拟拢拣拥拦拧拨择"
)

SCHEMA_DOC = {
    "lang": "en | zh-HK (default: en; NO Simplified Chinese — zh-HK mode rejects Simplified chars)",
    "theme": "light | dark (default: light)",
    "doc_title": "Optional crisp top title above the phone frame (#111B21)",
    "doc_subtitle": "Optional one-line subtitle (#667781)",
    "caption": "Optional one-line footer tip below the phone frame",
    "me": {"avatar": {"text": "Y", "tone": "green"}},
    "status": {"time": "10:15", "battery": 88},
    "chat": {
        "type": "solo | group (default: solo)",
        "title": "Lawrence",
        "subtitle": "online / 線上 (for solo) or member list (for group)",
        "avatar": "wl (WiseLaw logo) | cup | {text, tone: teal|blue|green|purple|pink|orange}",
        "messages": [
            {"day": "Today"},
            {
                "from": "me | lawrence | <person_key>",
                "time": "10:15",
                "text": "Supports *bold*, _italic_, and @{Lawrence} mention chip",
                "doc": {
                    "name": "Supply_Agreement.docx",
                    "size": "42 kB",
                    "ext": "DOCX",
                    "icon": "word (default) | bin",
                    "download": False,
                },
                "quote": {"from": "me | lawrence | <person_key>", "text": "Optional quoted bubble"},
                "voice": {"duration": "0:42"},
                "ticks": "read | delivered | sent (only for from='me')",
                "annotate": {"num": "1", "label": "Short callout label", "outline": True},
            },
        ],
    },
    "people": {
        "lawrence": {
            "name": "Lawrence",
            "avatar": "wl",
            "color": "teal (choices: teal | blue | green | purple | pink | orange | red)",
        },
    },
    "word_preview": {
        "optional": "Include to append a crisp Word Track Changes review pane under the phone",
        "filename": "Supply_Redline.docx",
        "header_meta": "2 Revisions · 2 Comments",
        "clauses": [
            {
                "heading": "Clause 2. Payment Terms",
                "before": "Buyer shall pay ",
                "del": "100% upfront, non-refundable",
                "ins": "30% deposit and 70% upon acceptance; refundable on Seller breach",
                "after": ".",
            }
        ],
        "comments": [
            {
                "severity": "high | medium",
                "tag": "High Risk · Payment",
                "clause": "Clause 2",
                "body": "100% non-refundable prepayment removes Buyer leverage.",
            }
        ],
    },
}


def find_chrome() -> str | None:
    candidates = [
        os.environ.get("CHROME_BIN", ""),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        shutil.which("google-chrome") or "",
        shutil.which("chromium") or "",
        shutil.which("chromium-browser") or "",
    ]
    for pattern in [
        os.path.expanduser("~/Library/Caches/ms-playwright/chromium-*/chrome-mac*/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"),
        os.path.expanduser("~/.cache/ms-playwright/chromium-*/chrome-linux/chrome"),
    ]:
        candidates.extend(sorted(glob.glob(pattern), reverse=True))
    for c in candidates:
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


def esc(s: object) -> str:
    return html.escape(str(s or ""), quote=True)


def check_no_simplified(spec: dict) -> None:
    raw = json.dumps(spec, ensure_ascii=False)
    hits = sorted(set(ch for ch in raw if ch in STRICT_SIMP_ONLY))
    if hits:
        raise ValueError(
            f"Simplified Chinese characters detected in spec ({''.join(hits)}). "
            "Use Traditional Chinese (zh-HK) or English only."
        )


def render_word_preview_html(wp: dict, lang: str) -> str:
    if not wp:
        return ""
    is_hk = lang.lower() in ("hk", "zh-hk", "zh-hant")
    tab_review = "審閱" if is_hk else "Review"
    tab_home = "常用" if is_hk else "Home"
    tab_insert = "插入" if is_hk else "Insert"
    tab_layout = "版面配置" if is_hk else "Layout"
    lbl_track = "追蹤修訂：開啟" if is_hk else "Track Changes: ON"
    lbl_comments = "註解" if is_hk else "Comments"

    clauses_html = []
    for cl in wp.get("clauses", []):
        h_html = f'<div class="wp-ch">{esc(cl.get("heading", ""))}</div>' if cl.get("heading") else ""
        body_parts = []
        if cl.get("before"):
            body_parts.append(esc(cl["before"]))
        if cl.get("del"):
            body_parts.append(f'<span class="wp-del">{esc(cl["del"])}</span>')
        if cl.get("ins"):
            body_parts.append(f'<span class="wp-ins">{esc(cl["ins"])}</span>')
        if cl.get("after"):
            body_parts.append(esc(cl["after"]))
        clauses_html.append(f'<div class="wp-clause">{h_html}<div class="wp-cb">{"".join(body_parts)}</div></div>')

    comments_html = []
    for cm in wp.get("comments", []):
        sev = cm.get("severity", "high")
        sev_cls = "high" if sev == "high" else "med"
        comments_html.append(
            f'<div class="wp-cm">'
            f'<div class="wp-cm-head"><span class="wp-cm-av">L</span><span class="wp-cm-au">Lawrence</span><span class="wp-cm-cl">{esc(cm.get("clause", ""))}</span></div>'
            f'<div class="wp-cm-tag {sev_cls}">{esc(cm.get("tag", ""))}</div>'
            f'<div class="wp-cm-body">{esc(cm.get("body", ""))}</div>'
            f'</div>'
        )

    return f"""
    <div class="wp-win">
      <div class="wp-top">
        <div class="wp-dots"><i class="r"></i><i class="y"></i><i class="g"></i></div>
        <div class="wp-fn">{esc(wp.get("filename", "Reviewed_Contract.docx"))} — Microsoft Word</div>
      </div>
      <div class="wp-tabs">
        <span>{tab_home}</span><span>{tab_insert}</span><span>{tab_layout}</span><span class="on">{tab_review}</span>
      </div>
      <div class="wp-bar">
        <span class="wp-pill">{lbl_track}</span>
        <span class="wp-meta">{esc(wp.get("header_meta", ""))}</span>
      </div>
      <div class="wp-grid">
        <div class="wp-page">
          {''.join(clauses_html)}
        </div>
        <div class="wp-side">
          <div class="wp-side-t">{lbl_comments}</div>
          {''.join(comments_html)}
        </div>
      </div>
    </div>
    """


def build_html(spec: dict, lang: str, theme: str) -> str:
    is_hk = lang.lower() in ("hk", "zh-hk", "zh-hant")
    lang_param = "hk" if is_hk else "en"

    people = dict(spec.get("people") or {})
    if "lawrence" not in people:
        people["lawrence"] = {"name": "Lawrence", "avatar": "wl", "color": "teal"}

    chat = dict(spec.get("chat") or {})
    chat.setdefault("type", "solo")
    chat.setdefault("title", "Lawrence")
    if "subtitle" not in chat:
        chat["subtitle"] = "線上" if is_hk else "online"
    chat.setdefault("avatar", "wl")
    chat.setdefault("messages", [])

    wa_data = {
        "me": spec.get("me") or {"avatar": {"text": "Y", "tone": "green"}},
        "ticks": spec.get("ticks", "read"),
        "status": spec.get("status") or {"time": "10:15", "battery": 88},
        "people": people,
        "chat": chat,
    }

    mobile_css = (WA_UI_DIR / "mobile.css").read_text(encoding="utf-8")
    symbols_js = (WA_UI_DIR / "symbols.js").read_text(encoding="utf-8")
    engine_js = (WA_UI_DIR / "engine.js").read_text(encoding="utf-8")

    doc_title = spec.get("doc_title", "").strip()
    doc_subtitle = spec.get("doc_subtitle", "").strip()
    caption = spec.get("caption", "").strip()
    wp_html = render_word_preview_html(spec.get("word_preview") or {}, lang_param)

    header_block = ""
    if doc_title or doc_subtitle:
        header_block = (
            '<div class="guide-head">'
            + (f'<div class="guide-title">{esc(doc_title)}</div>' if doc_title else "")
            + (f'<div class="guide-sub">{esc(doc_subtitle)}</div>' if doc_subtitle else "")
            + "</div>"
        )

    caption_block = f'<div class="guide-cap">{esc(caption)}</div>' if caption else ""
    outer_bg = "#F5F6F7" if theme == "light" else "#0A0E12"
    title_col = "#111B21" if theme == "light" else "#F1FBFA"
    sub_col = "#667781" if theme == "light" else "#9BA6AC"

    wa_data_json = json.dumps(wa_data, ensure_ascii=False).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="{ 'zh-HK' if is_hk else 'en' }" data-theme="{esc(theme)}">
<head>
<meta charset="UTF-8">
<style>
{mobile_css}
html, body {{
  height: auto !important;
  overflow: visible !important;
  background: {outer_bg} !important;
}}
body {{
  font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang HK", "PingFang TC", "Noto Sans TC", "Segoe UI", Roboto, sans-serif;
  padding: 16px 20px 16px 20px;
  display: inline-block;
  width: 452px;
}}
.guide-head {{
  margin: 0 2px 10px 2px;
}}
.guide-title {{
  font-size: 18.5px;
  font-weight: 700;
  line-height: 24px;
  color: {title_col};
  letter-spacing: -0.2px;
}}
.guide-sub {{
  font-size: 13px;
  line-height: 18px;
  color: {sub_col};
  margin-top: 2px;
}}
.stage {{
  width: 412px !important;
  height: auto !important;
  display: block !important;
}}
.phone {{
  width: 412px !important;
  height: auto !important;
  min-height: 0 !important;
  transform: none !important;
  border-radius: 20px;
  box-shadow: 0 8px 26px rgba(17, 27, 33, 0.12), 0 0 0 1px rgba(17, 27, 33, 0.08);
}}
.body {{
  flex: none !important;
  min-height: 0 !important;
}}
.msgs {{
  flex: none !important;
  overflow: visible !important;
  padding: 6px 16px 10px 10px !important;
}}
.doc .di {{
  min-width: 0;
  flex: 1;
}}
.doc .dn {{
  word-break: break-word;
  overflow-wrap: anywhere;
}}
.day {{
  position: static !important;
  margin: 4px 0 6px 0 !important;
}}
.b {{
  font-size: 14.5px;
  line-height: 20px;
}}
.b.hi-box {{
  outline: 2px solid #E53935;
  outline-offset: 2px;
}}
.wa-ann-row {{
  display: flex;
  margin: 6px 6px 3px 6px;
}}
.wa-ann-row.out {{
  justify-content: flex-end;
}}
.wa-ann-row.in {{
  justify-content: flex-start;
}}
.wa-ann {{
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 2px 9px 2px 3px;
  background: #FFF5F5;
  border: 1px solid #FECACA;
  border-radius: 12px;
  font-size: 12px;
  font-weight: 600;
  color: #C62828;
  line-height: 17px;
}}
.wa-num {{
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 17px;
  height: 17px;
  border-radius: 50%;
  background: #E53935;
  color: #FFFFFF;
  font-size: 11px;
  font-weight: 700;
}}
/* Authentic Word review pane (larger mobile-legible type) */
.wp-win {{
  margin-top: 12px;
  width: 412px;
  background: #FFFFFF;
  border-radius: 12px;
  overflow: hidden;
  box-shadow: 0 4px 16px rgba(17, 27, 33, 0.10), 0 0 0 1px #D8DCE0;
  color: #1F2329;
}}
.wp-top {{
  height: 28px;
  background: #F3F4F6;
  border-bottom: 1px solid #E5E7EB;
  display: flex;
  align-items: center;
  padding: 0 10px;
  gap: 8px;
}}
.wp-dots {{ display:flex; gap:5px; }}
.wp-dots i {{ width:8.5px; height:8.5px; border-radius:50%; display:block; }}
.wp-dots .r {{ background:#FF5F56; }}
.wp-dots .y {{ background:#FFBD2E; }}
.wp-dots .g {{ background:#27C93F; }}
.wp-fn {{ font-size: 12px; font-weight: 600; color: #374151; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
.wp-tabs {{
  display:flex; gap:14px; padding:5px 12px 0; font-size:12px; color:#6B7280; background:#FAFAFA; border-bottom:1px solid #E5E7EB;
}}
.wp-tabs span {{ padding-bottom:4px; }}
.wp-tabs .on {{ color:#1D4ED8; font-weight:600; border-bottom:2px solid #1D4ED8; }}
.wp-bar {{
  display:flex; align-items:center; justify-content:space-between; padding:6px 12px; background:#F8FAFC; border-bottom:1px solid #E5E7EB; font-size:11.5px;
}}
.wp-pill {{ background:#EFF6FF; color:#1D4ED8; border:1px solid #BFDBFE; padding:1px 7px; border-radius:4px; font-weight:600; }}
.wp-meta {{ color:#6B7280; }}
.wp-grid {{ display:flex; background:#ECEEF1; padding:9px; gap:8px; }}
.wp-page {{ flex:1.35; background:#FFFFFF; border:1px solid #DCDFE4; padding:10px 11px; font-size:13px; line-height:19px; }}
.wp-clause {{ border-left:2.5px solid #DC2626; padding-left:7px; margin-bottom:8px; }}
.wp-clause:last-child {{ margin-bottom:0; }}
.wp-ch {{ font-weight:700; font-size:13px; margin-bottom:2px; color:#111827; }}
.wp-del {{ color:#DC2626; text-decoration:line-through; margin-right:3px; }}
.wp-ins {{ color:#1D4ED8; text-decoration:underline; }}
.wp-side {{ flex:0.95; display:flex; flex-direction:column; gap:6px; }}
.wp-side-t {{ font-size:12px; font-weight:700; color:#4B5563; }}
.wp-cm {{ background:#FFFFFF; border:1px solid #DCDFE4; border-radius:6px; padding:7px 8px; font-size:12px; line-height:16.5px; }}
.wp-cm-head {{ display:flex; align-items:center; gap:5px; margin-bottom:3px; }}
.wp-cm-av {{ width:16px; height:16px; border-radius:50%; background:#1D4ED8; color:#FFF; font-size:10px; font-weight:700; display:inline-flex; align-items:center; justify-content:center; }}
.wp-cm-au {{ font-weight:700; color:#111827; font-size:11.5px; }}
.wp-cm-cl {{ margin-left:auto; color:#6B7280; font-size:10.5px; }}
.wp-cm-tag {{ font-weight:700; font-size:11px; margin-bottom:2px; }}
.wp-cm-tag.high {{ color:#DC2626; }}
.wp-cm-tag.med {{ color:#D97706; }}
.wp-cm-body {{ color:#374151; }}
.guide-cap {{
  margin: 8px 2px 0 2px;
  font-size: 12px;
  line-height: 17.5px;
  color: {sub_col};
}}
</style>
</head>
<body>
{header_block}
<div id="wa-mount"></div>
{wp_html}
{caption_block}
<script>
if (!location.hash.includes('lang=')) {{
  location.hash = 'lang={lang_param}';
}}
{symbols_js}
window.WA_DATA = {wa_data_json};
{engine_js}
WA.mobile(window.WA_DATA);
var st = document.querySelector('body > .stage');
if (st) document.getElementById('wa-mount').appendChild(st);
</script>
</body>
</html>
"""


def crop_bottom_bg(png_path: Path, bg_hex: str, pad_px: int = 32) -> tuple[int, int]:
    from PIL import Image  # Lazy import so --schema works without Pillow

    bg_hex = bg_hex.lstrip("#")
    bg_rgb = tuple(int(bg_hex[i:i+2], 16) for i in (0, 2, 4))
    im = Image.open(png_path).convert("RGB")
    w, h = im.size
    pix = im.load()
    last_y = h - 1
    found = False
    for y in range(h - 1, -1, -1):
        for x in range(0, w, 4):
            r, g, b = pix[x, y]
            if abs(r - bg_rgb[0]) > 4 or abs(g - bg_rgb[1]) > 4 or abs(b - bg_rgb[2]) > 4:
                last_y = y
                found = True
                break
        if found:
            break
    crop_h = min(h, last_y + pad_px)
    out_im = im.crop((0, 0, w, crop_h))
    out_im.save(png_path, format="PNG", optimize=True)
    return out_im.size


def render(spec: dict, out_path: Path, lang_override: str | None = None, theme_override: str | None = None) -> dict:
    raw_lang = lang_override or spec.get("lang") or "en"
    lang = "zh-HK" if raw_lang.lower() in ("hk", "zh-hk", "zh-hant") else "en"
    theme = theme_override or spec.get("theme") or "light"
    check_no_simplified(spec)

    chrome = find_chrome()
    if not chrome:
        raise RuntimeError("No headless Chrome/Chromium found on PATH or standard locations.")

    html_content = build_html(spec, lang, theme)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    outer_bg = "#F5F6F7" if theme == "light" else "#0A0E12"

    with tempfile.TemporaryDirectory(prefix="wa-mock-") as td:
        html_file = Path(td) / "mock.html"
        html_file.write_text(html_content, encoding="utf-8")
        cmd = [
            chrome,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--hide-scrollbars",
            "--force-device-scale-factor=2",
            "--window-size=452,3600",
            f"--screenshot={out_path}",
            f"file://{html_file}#lang={'hk' if lang == 'zh-HK' else 'en'}",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if res.returncode != 0 or not out_path.exists():
            raise RuntimeError(f"Headless Chrome failed ({res.returncode}): {(res.stderr or res.stdout)[:300]}")

    w, h = crop_bottom_bg(out_path, outer_bg, pad_px=32)
    size_bytes = out_path.stat().st_size
    return {
        "ok": True,
        "out": str(out_path),
        "width": w,
        "height": h,
        "aspect_ratio": round(h / w, 2),
        "size_bytes": size_bytes,
        "lang": lang,
        "theme": theme,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Render pixel-accurate WhatsApp mobile mockups (EN / zh-HK)")
    parser.add_argument("--schema", action="store_true", help="Print JSON spec schema")
    parser.add_argument("--spec", help="Path to JSON spec file")
    parser.add_argument("--out", help="Output PNG path")
    parser.add_argument("--lang", choices=["en", "zh-HK", "hk"], help="Override language (en or zh-HK)")
    parser.add_argument("--theme", choices=["light", "dark"], help="Override theme (light or dark)")
    args = parser.parse_args()

    if args.schema:
        print(json.dumps(SCHEMA_DOC, ensure_ascii=False, indent=2))
        return 0

    if not args.spec or not args.out:
        parser.error("--spec and --out are required unless --schema is set")

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    info = render(spec, Path(args.out), lang_override=args.lang, theme_override=args.theme)
    print(json.dumps(info, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
