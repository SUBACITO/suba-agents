import re
import shutil
import subprocess
import sys

import httpx

from config import VERSION

REPO_URL = "https://github.com/SUBACITO/suba-agents.git"
GITHUB_TAGS_URL = "https://api.github.com/repos/SUBACITO/suba-agents/tags?per_page=20"


def is_version_tag(tag: str) -> bool:
    """Return True when tag matches semver-like format such as 'v0.2.0' or '0.2.0'."""
    return bool(re.fullmatch(r"v?\d+(?:\.\d+)*", tag.strip()))


def parse_version(version_str: str) -> tuple[int, ...]:
    """Convert a version or tag string like 'v0.1.2' into a comparable integer tuple."""
    parts = []
    for part in version_str.strip().lstrip("v").split("."):
        match = re.match(r"(\d+)", part)
        parts.append(int(match.group(1)) if match else 0)
    return tuple(parts)


def pick_latest_tag(tags: list[dict], current_version: str = VERSION) -> str | None:
    """Return the highest version tag newer than current_version, or None."""
    candidates = [
        t.get("name", "").strip()
        for t in tags
        if isinstance(t, dict) and is_version_tag(str(t.get("name", "")))
    ]
    if not candidates:
        return None
    best = max(candidates, key=parse_version)
    if parse_version(best) > parse_version(current_version):
        return best
    return None


def check_latest_version(
    current_version: str = VERSION,
    timeout: float = 2.5,
) -> str | None:
    """Return latest GitHub tag (e.g. 'v0.2.0') if newer than current_version, else None."""
    try:
        resp = httpx.get(
            GITHUB_TAGS_URL,
            timeout=timeout,
            follow_redirects=True,
            headers={"Accept": "application/vnd.github+json"},
        )
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, list):
            return pick_latest_tag(data, current_version)
    except Exception:
        return None
    return None


def _build_update_command(tag: str | None = None) -> list[str]:
    source = f"git+{REPO_URL}@{tag}" if tag else f"git+{REPO_URL}"
    if shutil.which("uv"):
        return ["uv", "tool", "install", "--force", source]
    if shutil.which("pipx"):
        return ["pipx", "install", "--force", source]
    return [sys.executable, "-m", "pip", "install", "--upgrade", source]


def run_self_update(tag: str | None = None) -> tuple[bool, str]:
    """Update suba-agent from GitHub (at specific tag if provided) using uv, pipx, or pip."""
    cmd = _build_update_command(tag=tag)
    try:
        res = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=120,
        )
        output = (res.stdout + "\n" + res.stderr).strip()
        if res.returncode != 0:
            return False, output[-1000:] or f"Exit {res.returncode}"
        target_label = tag or "main"
        return True, f"Updated to {target_label} via `{' '.join(cmd[:3])}`. Khởi động lại `suba` để dùng bản mới."
    except Exception as e:
        return False, str(e)
