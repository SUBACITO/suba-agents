import re
import shutil
import subprocess
import sys

import httpx

from config import VERSION

REPO_URL = "https://github.com/SUBACITO/suba-agents.git"
RAW_PYPROJECT_URL = "https://raw.githubusercontent.com/SUBACITO/suba-agents/main/pyproject.toml"


def parse_version(version_str: str) -> tuple[int, ...]:
    """Convert a version string like '0.1.2' into a comparable integer tuple."""
    parts = []
    for part in version_str.strip().lstrip("v").split("."):
        match = re.match(r"(\d+)", part)
        parts.append(int(match.group(1)) if match else 0)
    return tuple(parts)


def extract_version_from_toml(text: str) -> str | None:
    """Extract the `version = "..."` field from pyproject.toml text."""
    match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    return match.group(1).strip() if match else None


def check_latest_version(
    current_version: str = VERSION,
    timeout: float = 2.5,
) -> str | None:
    """Return remote version string if GitHub has a newer version, else None."""
    try:
        resp = httpx.get(RAW_PYPROJECT_URL, timeout=timeout, follow_redirects=True)
        resp.raise_for_status()
        remote = extract_version_from_toml(resp.text)
        if remote and parse_version(remote) > parse_version(current_version):
            return remote
    except Exception:
        return None
    return None


def _build_update_command() -> list[str]:
    if shutil.which("uv"):
        return ["uv", "tool", "install", "--force", f"git+{REPO_URL}"]
    if shutil.which("pipx"):
        return ["pipx", "install", "--force", f"git+{REPO_URL}"]
    return [sys.executable, "-m", "pip", "install", "--upgrade", f"git+{REPO_URL}"]


def run_self_update() -> tuple[bool, str]:
    """Update suba-agent from GitHub using uv, pipx, or pip."""
    cmd = _build_update_command()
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
        return True, f"Updated via `{' '.join(cmd[:3])}`. Khởi động lại `suba` để dùng bản mới."
    except Exception as e:
        return False, str(e)
