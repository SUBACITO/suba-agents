import re
import subprocess
import sys
import tempfile
from pathlib import Path
from .files import WORKSPACE

SANDBOX_VENV = Path.home() / ".suba-agent" / "sandbox_venv"
SANDBOX_PYTHON = SANDBOX_VENV / "bin" / "python"
SANDBOX_PIP = SANDBOX_VENV / "bin" / "pip"


def _ensure_sandbox() -> None:
    if not SANDBOX_PYTHON.exists():
        SANDBOX_VENV.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [sys.executable, "-m", "venv", str(SANDBOX_VENV)],
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        )


def _format_result(res: subprocess.CompletedProcess[str]) -> str:
    output = ""
    if res.stdout:
        output += res.stdout
    if res.stderr:
        output += ("\n" if output else "") + res.stderr
    output = output.strip() or "(no output)"
    if res.returncode != 0:
        return f"Exit {res.returncode}:\n{output[-4000:]}"
    return output[:4000]


def install_package(package: str) -> str:
    """Install a Python package inside the isolated sandbox venv."""
    if not re.fullmatch(r"[A-Za-z0-9._\-\[\]=<>~!]+", package.strip()):
        return "Error: invalid package name."
    try:
        _ensure_sandbox()
        res = subprocess.run(
            [str(SANDBOX_PIP), "install", package.strip()],
            cwd=WORKSPACE,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if res.returncode != 0:
            out = (res.stdout + "\n" + res.stderr).strip()
            return f"Error (exit {res.returncode}):\n{out[-2000:]}"
        return f"Installed {package} in sandbox."
    except Exception as e:
        return f"Error: {e}"


def run_python(code: str) -> str:
    """Run Python code inside the isolated sandbox venv (working dir = workspace)."""
    try:
        _ensure_sandbox()
        with tempfile.NamedTemporaryFile("w", suffix=".py", encoding="utf-8", delete=True) as f:
            f.write(code)
            f.flush()
            res = subprocess.run(
                [str(SANDBOX_PYTHON), f.name],
                cwd=WORKSPACE,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=60,
            )
        return _format_result(res)
    except subprocess.TimeoutExpired:
        return "Error: Python execution timed out after 60s."
    except Exception as e:
        return f"Error: {e}"


def run_command(command: str) -> str:
    """Run a shell command in the workspace directory (non-interactive, 60s timeout)."""
    try:
        res = subprocess.run(
            command,
            cwd=WORKSPACE,
            shell=True,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )
        return _format_result(res)
    except subprocess.TimeoutExpired:
        return "Error: command timed out after 60s."
    except Exception as e:
        return f"Error: {e}"
