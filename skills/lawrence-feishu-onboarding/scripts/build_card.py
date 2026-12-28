#!/usr/bin/env python3
"""Build crisp, mobile-friendly Feishu Card 2.0 JSON for Lawrence Onboarding (v3.0).

Design principles (v3.0):
  - First-screen body <= 150 Chinese characters, zero internal jargon, max 1 hero image.
  - Interactive 1-second reply hook (`回 1 / 2 / 3`) so users without a file on hand can
    experience a real deliverable in 30 seconds.
  - Default `--out` writes to `/tmp/lawrence-onboarding/card.json` (zero workspace pollution).
  - Uses the 6 new watermark-free mobile-readable assets (`00`–`05`).

Exit codes:
  0 - Card JSON written to --out successfully.
  2 - lark-cli unavailable or image upload failed (caller should use Mode B fallback).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from _lark_media import (
    ASSETS_DIR,
    detect_bot_app_id,
    ensure_tmp_dir,
    load_cache,
    upload_image as _upload_image_path,
)

MODE_IMAGES = {
    "welcome": ["00-group-cheatsheet.png"],
    "p2p-welcome": ["05-p2p-cheatsheet.png"],
    "file-help": ["01-file-reply-gesture.png"],
    "topic-guide": ["02-topic-vs-p2p.png"],
    "skills-guide": ["03-word-redline-deliverable.png"],
}

DEFAULT_CAPABILITIES = """- **查合作方底细**：核对工商股权、官司记录、失信与行政处罚，逐条给官方出处
- **审合同改 Word**：直接交付带修改痕迹和分级批注的 Word 成品，点开就能逐条接受或拒绝
- **用工与日常合规**：劳动解除避坑、新公司法与财税政策核验、合同/函件起草
- **公文与报表**：按标准格式排版 Word，生成带公式 Excel、汇报 PPT 与扫描件识字"""


def upload_image(filename: str, app_id: str, cache: dict) -> str:
    return _upload_image_path(ASSETS_DIR / filename, app_id, cache)


def make_img_element(img_key: str, alt: str) -> dict:
    return {
        "tag": "img",
        "img_key": img_key,
        "alt": {"tag": "plain_text", "content": alt},
        "scale_type": "fit_horizontal",
        "corner_radius": "8px",
        "preview": True,
    }


def make_hook_box(title: str, items: list[str]) -> dict:
    lines = [f"**{title}**"] + items
    return {
        "tag": "column_set",
        "flex_mode": "none",
        "background_style": "blue-50",
        "horizontal_spacing": "8px",
        "columns": [
            {
                "tag": "column",
                "width": "weighted",
                "weight": 1,
                "padding": "10px 12px 10px 12px",
                "elements": [{"tag": "markdown", "content": "\n".join(lines)}],
            }
        ],
    }


def make_collapsible_caps(capabilities_md: str) -> dict:
    return {
        "tag": "collapsible_panel",
        "expanded": False,
        "background_color": "grey-100",
        "border": {"color": "grey-300", "corner_radius": "8px"},
        "padding": "8px 12px 10px 12px",
        "header": {
            "title": {"tag": "plain_text", "content": "展开查看：我能帮你做哪些事？"},
            "width": "fill",
            "icon": {
                "tag": "standard_icon",
                "token": "down-small-ccm_outlined",
                "size": "16px 16px",
            },
            "icon_position": "right",
            "icon_expanded_angle": -180,
        },
        "elements": [{"tag": "markdown", "content": capabilities_md}],
    }


def build_welcome_card(
    bot_name: str,
    welcome_line: str,
    capabilities_md: str,
    keys: dict[str, str],
) -> dict:
    return {
        "schema": "2.0",
        "config": {
            "update_multi": True,
            "width_mode": "default",
            "summary": {"content": f"【{bot_name} 上手速查】发文件回复 @我，回 1/2/3 立刻体验"},
        },
        "header": {
            "title": {"tag": "plain_text", "content": f"欢迎体验 {bot_name} · 30 秒上手"},
            "subtitle": {"tag": "plain_text", "content": "查公司底细 · 审合同改 Word · 写公文报表"},
            "template": "blue",
            "text_tag_list": [
                {"tag": "text_tag", "text": {"tag": "plain_text", "content": "群聊速查"}, "color": "blue"}
            ],
        },
        "body": {
            "direction": "vertical",
            "padding": "12px 14px 14px 14px",
            "vertical_spacing": "10px",
            "elements": [
                {
                    "tag": "markdown",
                    "content": (
                        f"{welcome_line}\n"
                        f"- **发消息**：普通群先 **@{bot_name}**；习惯语音请长按语音点**「转文字」**后再 @。\n"
                        f"- **发文件**：先发文件 → 长按/悬停点**「回复」** → **@{bot_name} + 需求**。\n"
                        "- **看进度 & 隐私**：消息左下角亮小表情即已收到，约等 30 秒～2 分钟别重发；本群资料独立隔离，不放心发真合同可先试用模拟样本。"
                    ),
                },
                make_img_element(keys["00-group-cheatsheet.png"], "飞书群 30 秒上手速查图"),
                make_collapsible_caps(capabilities_md),
                make_hook_box(
                    f"想马上看效果？直接 @{bot_name} 回复数字：",
                    [
                        "- **回 `1`**：现场查一家公开公司工商、官司与失信底细（附官方出处）",
                        "- **回 `2`**：用内置模拟采购合同，30 秒交你一份带修改痕迹与批注的 Word",
                        "- **回 `3`**：告诉我你的行业，我给专属用法示范",
                    ],
                ),
            ],
        },
    }


def build_p2p_welcome_card(
    bot_name: str,
    welcome_line: str,
    capabilities_md: str,
    keys: dict[str, str],
) -> dict:
    return {
        "schema": "2.0",
        "config": {
            "update_multi": True,
            "width_mode": "default",
            "summary": {"content": f"【{bot_name} 私聊速查】全程免 @ · 拖文件即读 · 回 1/2/3 立刻体验"},
        },
        "header": {
            "title": {"tag": "plain_text", "content": f"欢迎使用 {bot_name} · 私聊 30 秒上手"},
            "subtitle": {"tag": "plain_text", "content": "全程免 @ · 文件直接拖进来 · 资料仅你本人可见"},
            "template": "turquoise",
            "text_tag_list": [
                {"tag": "text_tag", "text": {"tag": "plain_text", "content": "私聊速查"}, "color": "turquoise"}
            ],
        },
        "body": {
            "direction": "vertical",
            "padding": "12px 14px 14px 14px",
            "vertical_spacing": "10px",
            "elements": [
                {
                    "tag": "markdown",
                    "content": (
                        f"{welcome_line}\n"
                        "- **免 @ 直说**：直接打字或拖入 Word / PDF / Excel / 图片即可开始。\n"
                        "- **安全隔离**：私聊资料仅你本人可见，不放心发真合同可先试用模拟样本。\n"
                        "- **进度预期**：查库或做 Word 成品约需 30 秒～2 分钟，看到消息左下角亮小表情稍等即可；初稿不合意直接说怎么改。"
                    ),
                },
                make_img_element(keys["05-p2p-cheatsheet.png"], "飞书私聊 30 秒上手速查图"),
                make_collapsible_caps(capabilities_md),
                make_hook_box(
                    "想马上看效果？直接回复数字（无需 @）：",
                    [
                        "- **回 `1`**：现场查一家公开公司工商、官司与失信底细（附官方出处）",
                        "- **回 `2`**：用内置模拟采购合同，30 秒交你一份带修改痕迹与批注的 Word",
                        "- **回 `3`**：告诉我你的行业，我给专属用法示范",
                    ],
                ),
            ],
        },
    }


def build_file_help_card(bot_name: str, keys: dict[str, str]) -> dict:
    return {
        "schema": "2.0",
        "config": {
            "update_multi": True,
            "width_mode": "default",
            "summary": {"content": f"【发文件 2 步法】先发文件 → 点文件「回复」→ @{bot_name} 写需求"},
        },
        "header": {
            "title": {"tag": "plain_text", "content": f"群里怎么把文件发给 {bot_name}？"},
            "subtitle": {"tag": "plain_text", "content": "按下面 2 步发文件，100% 收到不漏件"},
            "template": "orange",
            "text_tag_list": [
                {"tag": "text_tag", "text": {"tag": "plain_text", "content": "传文件必看"}, "color": "orange"}
            ],
        },
        "body": {
            "direction": "vertical",
            "padding": "12px 14px 14px 14px",
            "vertical_spacing": "10px",
            "elements": [
                {
                    "tag": "markdown",
                    "content": (
                        "1. 先把合同或材料直接发到群里（建议 ≤20MB，勿用「合并转发」）；\n"
                        f"2. **手机长按**或**电脑悬停**那条文件点**「回复」**，在回复里 **@{bot_name}** 并写需求。\n"
                        "<font color='grey'>看到消息左下角亮起小表情就说明收到了，审合同约需 30 秒～2 分钟，稍等即可别重发。</font>"
                    ),
                },
                make_img_element(keys["01-file-reply-gesture.png"], "手机长按与电脑悬停点回复手势示范"),
            ],
        },
    }


def build_topic_guide_card(bot_name: str, keys: dict[str, str]) -> dict:
    return {
        "schema": "2.0",
        "config": {
            "update_multi": True,
            "width_mode": "default",
            "summary": {"content": f"【话题群 vs 私聊】免 @ 对话，多份合同并行不串线"},
        },
        "header": {
            "title": {"tag": "plain_text", "content": f"话题群 & 私聊高效用 {bot_name}"},
            "subtitle": {"tag": "plain_text", "content": "全程免 @ · 一件事一个话题，互不串线"},
            "template": "indigo",
            "text_tag_list": [
                {"tag": "text_tag", "text": {"tag": "plain_text", "content": "免 @ 用法"}, "color": "indigo"}
            ],
        },
        "body": {
            "direction": "vertical",
            "padding": "12px 14px 14px 14px",
            "vertical_spacing": "10px",
            "elements": [
                {
                    "tag": "markdown",
                    "content": (
                        "- **话题群**：点右下角「+」每份合同开一个话题，全程免 @，多人协作不串线。\n"
                        "- **1:1 私聊**：全程免 @、直接拖文件，资料仅你本人可见。\n"
                        f"- **普通群小技巧**：对某条消息点「话题回复」并 @{bot_name} 激活后，该话题内后续追问也免 @。"
                    ),
                },
                make_img_element(keys["02-topic-vs-p2p.png"], "话题群与私聊高效用法对比图"),
            ],
        },
    }


def build_skills_guide_card(bot_name: str, capabilities_md: str, keys: dict[str, str]) -> dict:
    return {
        "schema": "2.0",
        "config": {
            "update_multi": True,
            "width_mode": "default",
            "summary": {"content": f"【{bot_name} 成品交付与能力扩展】查底细 · 改 Word · 按需加装能力"},
        },
        "header": {
            "title": {"tag": "plain_text", "content": f"{bot_name} 能帮你交付什么成品？"},
            "subtitle": {"tag": "plain_text", "content": "不是泛泛聊天，直接交付可用 Word / Excel / 核查报告"},
            "template": "turquoise",
            "text_tag_list": [
                {"tag": "text_tag", "text": {"tag": "plain_text", "content": "核心能力"}, "color": "turquoise"}
            ],
        },
        "body": {
            "direction": "vertical",
            "padding": "12px 14px 14px 14px",
            "vertical_spacing": "10px",
            "elements": [
                {
                    "tag": "markdown",
                    "content": (
                        f"{capabilities_md}\n\n"
                        "<font color='grey'>想做其他细分场景？直接用大白话问「你能做 XX 吗」，我会自动查能力库，确认后再按需加装。</font>"
                    ),
                },
                make_img_element(keys["03-word-redline-deliverable.png"], "飞书交付带修改痕迹与批注的 Word 成品示范"),
                make_hook_box(
                    "想马上体验成品效果？回复数字即可：",
                    [
                        "- **回 `1`**：现场查一家公开公司底细（附官方出处）",
                        "- **回 `2`**：用内置模拟合同，30 秒看真 Word 修改痕迹与批注",
                        "- **回 `3`**：报你的行业，我给专属用法示范",
                    ],
                ),
            ],
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Lawrence Feishu onboarding Card 2.0 JSON (v3.0)")
    parser.add_argument("--mode", choices=list(MODE_IMAGES.keys()), default="welcome")
    parser.add_argument("--bot-name", default="Lawrence", help="Bot display name / alias shown to users")
    parser.add_argument("--welcome-line", default="", help="Optional custom welcome opening line")
    parser.add_argument("--capabilities-file", default="", help="Path to markdown bullet list of currently installed capabilities")
    parser.add_argument(
        "--out",
        default="",
        help="Output path for Card 2.0 JSON (defaults to /tmp/lawrence-onboarding/card.json)",
    )
    args = parser.parse_args()

    bot_name = args.bot_name.strip() or "Lawrence"
    if args.welcome_line.strip():
        welcome_line = args.welcome_line.strip()
    elif args.mode == "p2p-welcome":
        welcome_line = f"你好！我是 **{bot_name}**，你的个人业务与法务助理——直接说需求或发文件，我帮你查底细、审合同并交付可用 Word。"
    else:
        welcome_line = f"你好！我是 **{bot_name}**，直接帮你在群里查公司底细、审合同改 Word、写公文报表。"

    capabilities_md = DEFAULT_CAPABILITIES
    if args.capabilities_file:
        p = Path(args.capabilities_file)
        if p.exists():
            txt = p.read_text(encoding="utf-8").strip()
            if txt:
                capabilities_md = txt

    app_id = detect_bot_app_id()
    cache = load_cache()
    needed = MODE_IMAGES[args.mode]
    keys: dict[str, str] = {}

    try:
        for fname in needed:
            keys[fname] = upload_image(fname, app_id, cache)
    except Exception as e:
        print(f"FALLBACK_NEEDED: {e}", file=sys.stderr)
        return 2

    if args.mode == "welcome":
        card = build_welcome_card(bot_name, welcome_line, capabilities_md, keys)
    elif args.mode == "p2p-welcome":
        card = build_p2p_welcome_card(bot_name, welcome_line, capabilities_md, keys)
    elif args.mode == "file-help":
        card = build_file_help_card(bot_name, keys)
    elif args.mode == "topic-guide":
        card = build_topic_guide_card(bot_name, keys)
    else:
        card = build_skills_guide_card(bot_name, capabilities_md, keys)

    out_path = Path(args.out).resolve() if args.out.strip() else (ensure_tmp_dir() / "card.json").resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(card, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"ok": True, "mode": args.mode, "app_id": app_id, "card_path": str(out_path), "images": keys}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
