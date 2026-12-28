#!/usr/bin/env python3
"""Render a Markdown guide with local image references into a Feishu-ready Markdown file (v3.0).

Key design guarantees:
  1. Zero workspace pollution: default `--out` writes to `/tmp/lawrence-onboarding/reply-ready.md`.
     Only in Mode 2 (`fallback`) are referenced PNGs copied into `<workspace>/.onboarding-assets/`
     because `lawrence gateway send -f` requires attachment files inside the workspace.
  2. Resilient to typos / missing assets: NEVER exits 1 when a Markdown image path does not exist!
     Instead, logs a warning to stderr, strips the broken image syntax cleanly (zero raw path leak),
     and continues rendering all remaining content & valid images with exit code 0.
  3. External-tenant first (`--mode fallback`): when the envelope has NO `LarkCLI` line (external
     cross-tenant trial groups), passing `--mode fallback` skips `lark-cli` completely, strips local
     image syntax, copies the image(s) into `<WS>/.onboarding-assets/`, and emits the exact
     `lawrence gateway send --thread <ThreadID> --text-file /tmp/... -f <ws_img>` command.
  4. Internal-tenant inline (`--mode auto` / `inline`): uploads images via `lark-cli --as bot`
     with `(app_id, filename, sha256)` caching and rewrites `![alt](path)` → `![alt](img_v3_xxx)`
     for seamless inline rendering in Feishu `post(md)` and Card 2.0 `markdown`.

Exit codes:
  0 - Ready-to-send Markdown generated (check JSON `"mode": "inline" | "fallback"` and `"send_cmd"`).
  1 - Input file itself not found / unreadable.
  2 - Upload failed while `--mode inline` or `--strict-inline` was explicitly requested.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import shutil
import sys
from pathlib import Path

from _lark_media import (
    SKILL_DIR,
    TMP_DIR,
    detect_bot_app_id,
    ensure_tmp_dir,
    load_cache,
    resolve_asset_path,
    upload_image,
)

IMG_RE = re.compile(
    r'!\[([^\]]*)\]\((?:<([^>]+)>|([^)\s]+))(?:\s+(?:"[^"]*"|\'[^\']*\'))?\)'
)
INLINE_CODE_SPLIT_RE = re.compile(r"(`+[^`]*?`+)")
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")


def is_passthrough_target(target: str) -> bool:
    t = target.strip()
    return (
        t.startswith("img_")
        or t.startswith("http://")
        or t.startswith("https://")
        or t.startswith("data:")
    )


def extract_local_images(md_text: str) -> list[tuple[str, str]]:
    """Return ordered list of (alt, raw_target) for all local markdown images outside code."""
    found: list[tuple[str, str]] = []
    in_fence = False
    fence_char = ""
    fence_len = 0

    for line in md_text.splitlines():
        m_fence = FENCE_RE.match(line)
        if m_fence:
            marker = m_fence.group(1)
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
                continue
            elif marker[0] == fence_char and len(marker) >= fence_len:
                in_fence = False
                continue
        if in_fence:
            continue

        parts = INLINE_CODE_SPLIT_RE.split(line)
        for idx, seg in enumerate(parts):
            if idx % 2 == 1:
                continue
            for m in IMG_RE.finditer(seg):
                alt = m.group(1)
                target = (m.group(2) or m.group(3) or "").strip()
                if not is_passthrough_target(target):
                    found.append((alt, target))
    return found


def transform_markdown(md_text: str, replace_fn) -> str:
    """Apply `replace_fn(alt, target, is_standalone_line) -> str | None` outside code blocks/spans."""
    out_lines: list[str] = []
    in_fence = False
    fence_char = ""
    fence_len = 0

    for line in md_text.splitlines():
        m_fence = FENCE_RE.match(line)
        if m_fence:
            marker = m_fence.group(1)
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len:
                in_fence = False
            out_lines.append(line)
            continue

        if in_fence:
            out_lines.append(line)
            continue

        stripped = line.strip()
        m_full = IMG_RE.fullmatch(stripped)
        if m_full:
            alt = m_full.group(1)
            target = (m_full.group(2) or m_full.group(3) or "").strip()
            if not is_passthrough_target(target):
                rep = replace_fn(alt, target, True)
                if rep is not None:
                    out_lines.append(rep)
                continue

        parts = INLINE_CODE_SPLIT_RE.split(line)
        changed = False
        new_parts: list[str] = []
        for idx, seg in enumerate(parts):
            if idx % 2 == 1:
                new_parts.append(seg)
                continue

            def _sub(m: re.Match[str]) -> str:
                nonlocal changed
                alt = m.group(1)
                target = (m.group(2) or m.group(3) or "").strip()
                if is_passthrough_target(target):
                    return m.group(0)
                changed = True
                rep = replace_fn(alt, target, False)
                return "" if rep is None else rep

            new_parts.append(IMG_RE.sub(_sub, seg))

        new_line = "".join(new_parts)
        if changed and not new_line.strip():
            continue
        out_lines.append(new_line)

    result = "\n".join(out_lines)
    result = re.sub(r"\n{3,}", "\n\n", result).strip() + "\n"
    return result


def build_send_cmd(
    out_path: Path,
    thread_id: str | None,
    attachments: list[Path],
) -> str:
    parts = ["lawrence", "gateway", "send"]
    parts.extend(["--thread", thread_id if thread_id else "<ThreadID>"])
    parts.extend(["--text-file", str(out_path.resolve())])
    for att in attachments:
        parts.extend(["-f", str(att.resolve())])
    return " ".join(p if p == "<ThreadID>" else shlex.quote(p) for p in parts)


def apply_placeholders(md_text: str, bot_name: str, capabilities_file: str) -> str:
    if bot_name:
        md_text = md_text.replace("<BotAlias>", bot_name).replace("{{BotAlias}}", bot_name)
    if capabilities_file:
        cap_path = Path(capabilities_file)
        if cap_path.is_file():
            cap_text = cap_path.read_text(encoding="utf-8").strip()
            if cap_text:
                md_text = (
                    md_text.replace("<CAPABILITIES>", cap_text)
                    .replace("{{CAPABILITIES}}", cap_text)
                )
    return md_text


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Render Markdown guide into Feishu inline-image Markdown or external-safe workspace fallback."
    )
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--in", dest="in_file", help="Path to source Markdown file")
    src.add_argument("--stdin", action="store_true", help="Read source Markdown from stdin")

    parser.add_argument(
        "--out",
        default="",
        help="Output path for ready-to-send Markdown (defaults to /tmp/lawrence-onboarding/reply-ready.md)",
    )
    parser.add_argument(
        "--workspace",
        default="",
        help="Current workspace root (<WS>); in fallback mode images copy into <WS>/.onboarding-assets/",
    )
    parser.add_argument(
        "--assets-dir",
        default="",
        help="Explicit directory to copy fallback image attachments into (must be inside current workspace)",
    )
    parser.add_argument("--thread", default="", help="Optional ThreadID (cht-...) to populate in send_cmd")
    parser.add_argument("--bot-name", default="", help="Optional replacement for <BotAlias> placeholder")
    parser.add_argument("--capabilities-file", default="", help="Optional file replacing <CAPABILITIES> placeholder")
    parser.add_argument(
        "--mode",
        choices=["auto", "inline", "fallback"],
        default="auto",
        help="auto (default): upload inline via lark-cli and auto-fallback on error; inline: exit 2 on error; fallback: skip lark-cli (use for external tenants)",
    )
    parser.add_argument(
        "--fallback-note",
        choices=["footer", "inline", "none"],
        default="footer",
        help="How fallback mode annotates stripped images (default: footer — cleaner on mobile)",
    )
    parser.add_argument(
        "--strict-inline",
        action="store_true",
        help="Alias for --mode inline (exit 2 if bot image upload fails)",
    )
    args = parser.parse_args()

    mode_pref = "inline" if args.strict_inline else args.mode

    if args.stdin:
        md_text = sys.stdin.read()
        base_dir: Path | None = Path.cwd()
    else:
        in_path = Path(args.in_file)
        if not in_path.is_file():
            print(f"ERROR: Input Markdown file not found: {in_path}", file=sys.stderr)
            return 1
        md_text = in_path.read_text(encoding="utf-8")
        base_dir = in_path.resolve().parent

    md_text = apply_placeholders(md_text, args.bot_name.strip(), args.capabilities_file.strip())

    out_path = Path(args.out).resolve() if args.out.strip() else (ensure_tmp_dir() / "reply-ready.md").resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    thread_id = args.thread.strip() or None

    # 1. Discover and resolve all local image references; warn & strip missing ones (NEVER exit 1!)
    local_refs = extract_local_images(md_text)
    resolved_map: dict[str, Path] = {}
    missing: list[str] = []
    for _alt, raw_target in local_refs:
        if raw_target in resolved_map or raw_target in missing:
            continue
        p = resolve_asset_path(raw_target, base_dir=base_dir, skill_dir=SKILL_DIR)
        if p is None:
            missing.append(raw_target)
        else:
            resolved_map[raw_target] = p

    if missing:
        print(
            f"WARN: Missing local image asset(s) stripped cleanly (non-fatal): {', '.join(missing)}",
            file=sys.stderr,
        )

    # No valid local images -> strip any missing ones and emit clean markdown directly without calling lark-cli
    if not resolved_map:
        cleaned = (
            transform_markdown(md_text, lambda _alt, _target, _standalone: None)
            if missing
            else (md_text.strip() + "\n")
        )
        out_path.write_text(cleaned, encoding="utf-8")
        send_cmd = build_send_cmd(out_path, thread_id, [])
        print(
            json.dumps(
                {
                    "ok": True,
                    "mode": "fallback" if mode_pref == "fallback" else "inline",
                    "app_id": None,
                    "out_path": str(out_path),
                    "images": {},
                    "attachments": [],
                    "missing_assets": missing,
                    "send_cmd": send_cmd,
                },
                ensure_ascii=False,
            )
        )
        return 0

    # 2. Try Mode 1 (inline img_key upload) unless fallback was forced
    fallback_reason = ""
    if mode_pref in ("auto", "inline"):
        app_id = detect_bot_app_id()
        cache = load_cache()
        uploaded: dict[str, str] = {}
        try:
            for raw_target, img_path in resolved_map.items():
                uploaded[raw_target] = upload_image(img_path, app_id, cache)
        except Exception as e:
            fallback_reason = str(e)
            if mode_pref == "inline":
                print(f"FALLBACK_NEEDED: {fallback_reason}", file=sys.stderr)
                return 2
        else:
            def _inline_replace(alt: str, target: str, _standalone: bool) -> str | None:
                key = uploaded.get(target)
                return f"![{alt}]({key})" if key else None

            rendered = transform_markdown(md_text, _inline_replace)
            out_path.write_text(rendered, encoding="utf-8")
            send_cmd = build_send_cmd(out_path, thread_id, [])
            print(
                json.dumps(
                    {
                        "ok": True,
                        "mode": "inline",
                        "app_id": app_id,
                        "out_path": str(out_path),
                        "images": uploaded,
                        "attachments": [],
                        "missing_assets": missing,
                        "send_cmd": send_cmd,
                    },
                    ensure_ascii=False,
                )
            )
            return 0
    else:
        fallback_reason = "forced fallback mode (external tenant / no LarkCLI)"

    # 3. Mode 2 (fallback): strip local image syntax, copy valid images into workspace, emit -f send_cmd
    if args.assets_dir.strip():
        dest_dir = Path(args.assets_dir.strip()).resolve()
    elif args.workspace.strip():
        dest_dir = Path(args.workspace.strip()).resolve() / ".onboarding-assets"
    else:
        dest_dir = out_path.parent
    dest_dir.mkdir(parents=True, exist_ok=True)

    copied: list[Path] = []
    seen_dest: set[Path] = set()
    for _alt, raw_target in local_refs:
        src_img = resolved_map.get(raw_target)
        if src_img is None:
            continue
        dst_img = (dest_dir / src_img.name).resolve()
        if dst_img not in seen_dest:
            seen_dest.add(dst_img)
            if src_img.resolve() != dst_img:
                shutil.copy2(src_img, dst_img)
            copied.append(dst_img)

    def _fallback_replace(alt: str, target: str, standalone: bool) -> str | None:
        if target not in resolved_map:
            return None
        if args.fallback_note == "inline":
            clean_alt = alt.strip()
            if standalone:
                return f"（附图：{clean_alt}，点开即可看清步骤）" if clean_alt else None
            return f"（附图：{clean_alt}）" if clean_alt else ""
        return None

    rendered = transform_markdown(md_text, _fallback_replace)
    if args.fallback_note == "footer" and copied:
        rendered = rendered.rstrip() + "\n\n（配套操作图已随消息发送，点开即可看清步骤。）\n"

    out_path.write_text(rendered, encoding="utf-8")
    send_cmd = build_send_cmd(out_path, thread_id, copied)
    print(
        json.dumps(
            {
                "ok": True,
                "mode": "fallback",
                "reason": fallback_reason,
                "out_path": str(out_path),
                "images": {},
                "attachments": [str(p) for p in copied],
                "missing_assets": missing,
                "send_cmd": send_cmd,
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
