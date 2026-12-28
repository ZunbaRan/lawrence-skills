"""Zero-dependency shared helpers for Feishu image upload, caching, and asset path resolution.

Used by `render_md_guide.py` (Markdown inline-image + fallback engine) and `build_card.py`
(Card 2.0 interactive card engine). All temporary outputs default to `/tmp/lawrence-onboarding/`
to keep user workspaces spotless.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = SKILL_DIR / "assets"
TMP_DIR = Path("/tmp/lawrence-onboarding")
DEFAULT_CACHE_PATH = Path("/tmp/lawrence-feishu-onboarding-img-cache.json")


def get_cache_path() -> Path:
    override = os.environ.get("LAWRENCE_ONBOARDING_IMG_CACHE", "").strip()
    return Path(override) if override else DEFAULT_CACHE_PATH


def ensure_tmp_dir() -> Path:
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    return TMP_DIR


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def clean_env() -> dict[str, str]:
    env = os.environ.copy()
    env["LARKSUITE_CLI_NO_UPDATE_NOTIFIER"] = "1"
    env["LARKSUITE_CLI_NO_SKILLS_NOTIFIER"] = "1"
    env.pop("OPENCLAW_HOME", None)
    env.pop("HERMES_HOME", None)
    return env


def detect_bot_app_id() -> str:
    """Read current bot app_id from `lark-cli config show` (respects LARKSUITE_CLI_CONFIG_DIR)."""
    try:
        res = subprocess.run(
            ["lark-cli", "config", "show"],
            env=clean_env(),
            capture_output=True,
            text=True,
            timeout=10,
        )
        out = (res.stdout or "") + "\n" + (res.stderr or "")
        m = re.search(r'"appId"\s*:\s*"(cli_[A-Za-z0-9_]+)"', out)
        if m:
            return m.group(1)
        for token in out.split():
            t = token.strip('",:{}[]')
            if t.startswith("cli_") and len(t) > 8:
                return t
    except Exception:
        pass
    return "default-bot"


def load_cache() -> dict[str, str]:
    cache_path = get_cache_path()
    if cache_path.exists():
        try:
            data = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            return {}
    return {}


def save_cache(cache: dict[str, str]) -> None:
    cache_path = get_cache_path()
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(cache_path)
    except Exception:
        pass


def resolve_asset_path(
    ref: str,
    base_dir: Path | None = None,
    skill_dir: Path = SKILL_DIR,
) -> Path | None:
    """Resolve a local markdown image reference to an existing file on disk.

    Checks:
      1. Absolute path (e.g. `/tmp/lawrence-onboarding/custom.png`)
      2. Relative to input Markdown file's parent directory
      3. Relative to `<SKILL_DIR>` (including stripped leading `../` or `./`)
      4. Basename inside `<SKILL_DIR>/assets/`
      5. Basename inside `/tmp/lawrence-onboarding/` (for live-generated mock UI PNGs)
    """
    raw = ref.strip()
    if not raw:
        return None

    candidates: list[Path] = []
    p = Path(raw)
    if p.is_absolute():
        candidates.append(p)
    else:
        if base_dir is not None:
            candidates.append(base_dir / p)
        candidates.append(skill_dir / p)
        stripped = raw
        while stripped.startswith("../") or stripped.startswith("./"):
            stripped = stripped[3:] if stripped.startswith("../") else stripped[2:]
        if stripped:
            candidates.append(skill_dir / stripped)
        candidates.append(skill_dir / "assets" / p.name)
        candidates.append(TMP_DIR / p.name)

    for cand in candidates:
        try:
            resolved = cand.resolve()
            if resolved.is_file():
                return resolved
        except OSError:
            continue
    return None


def upload_image(img_path: Path, app_id: str, cache: dict[str, str]) -> str:
    """Upload a local image via `lark-cli im images create --as bot` with (app_id, sha256) caching."""
    img_path = img_path.resolve()
    if not img_path.is_file():
        raise RuntimeError(f"Asset missing: {img_path}")

    digest = sha256_file(img_path)
    cache_key = f"{app_id}:{img_path.name}:{digest}"
    cached = cache.get(cache_key)
    if isinstance(cached, str) and cached.startswith("img_"):
        return cached

    try:
        res = subprocess.run(
            [
                "lark-cli",
                "im",
                "images",
                "create",
                "--as",
                "bot",
                "--data",
                '{"image_type":"message"}',
                "--file",
                f"./{img_path.name}",
                "--format",
                "json",
            ],
            cwd=str(img_path.parent),
            env=clean_env(),
            capture_output=True,
            text=True,
            timeout=30,
        )
    except FileNotFoundError as e:
        raise RuntimeError("lark-cli not found in PATH") from e
    except subprocess.TimeoutExpired as e:
        raise RuntimeError("lark-cli image upload timed out") from e

    if res.returncode != 0:
        detail = (res.stderr or res.stdout or "").strip()[:300]
        raise RuntimeError(f"lark-cli image upload failed ({res.returncode}): {detail}")

    try:
        payload = json.loads(res.stdout)
    except Exception as e:
        raise RuntimeError(f"Invalid JSON from lark-cli: {e}") from e

    if not payload.get("ok"):
        raise RuntimeError(f"Upload rejected: {payload.get('error') or payload}")

    img_key = (payload.get("data") or {}).get("image_key") or payload.get("image_key")
    if not img_key or not isinstance(img_key, str) or not img_key.startswith("img_"):
        raise RuntimeError(f"No valid image_key in response: {payload}")

    cache[cache_key] = img_key
    save_cache(cache)
    return img_key
