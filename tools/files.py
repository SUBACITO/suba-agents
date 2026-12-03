from pathlib import Path

WORKSPACE = Path.cwd().resolve()
IGNORE_DIRS = {".git", "venv", ".venv", ".sandbox_venv", "__pycache__", "node_modules"}

def _safe(path: str) -> Path:
    p = (WORKSPACE / path).resolve()
    if not p.is_relative_to(WORKSPACE):
        raise ValueError("Path is outside the workspace.")
    return p

def _iter_files(folder: Path):
    for f in sorted(folder.rglob("*")):
        if f.is_file() and not any(part in IGNORE_DIRS for part in f.parts):
            yield f

def list_files(folder: str = ".") -> str:
    """List all files inside a folder of the workspace."""
    try:
        p = _safe(folder)
        files = [str(f.relative_to(WORKSPACE)) for f in _iter_files(p)]
        return "\n".join(files) or "(empty)"
    except Exception as e:
        return f"Error: {e}"

def search_in_files(query: str, folder: str = ".") -> str:
    """Search for a text query across files in a folder (case-insensitive)."""
    try:
        p = _safe(folder)
        needle = query.lower()
        matches = []
        for f in _iter_files(p):
            try:
                lines = f.read_text(encoding="utf-8").splitlines()
            except UnicodeDecodeError:
                continue
            rel = f.relative_to(WORKSPACE)
            for idx, line in enumerate(lines, start=1):
                if needle in line.lower():
                    matches.append(f"{rel}:{idx}: {line.strip()}")
                    if len(matches) >= 50:
                        matches.append("... (truncated at 50 matches)")
                        return "\n".join(matches)
        return "\n".join(matches) or "No matches found."
    except Exception as e:
        return f"Error: {e}"

def read_file(path: str, start_line: int = 1, end_line: int = 200) -> str:
    """Read lines from a text file in the workspace with line numbers."""
    try:
        lines = _safe(path).read_text(encoding="utf-8").splitlines()
        total = len(lines)
        start = max(1, start_line)
        end = min(total, max(start, end_line))
        numbered = [f"{i}: {lines[i - 1]}" for i in range(start, end + 1)]
        result = "\n".join(numbered)
        if end < total:
            result += f"\n... ({total - end} more lines, total {total} lines)"
        return result[:20000]
    except Exception as e:
        return f"Error: {e}"

def edit_file(path: str, old_text: str, new_text: str) -> str:
    """Replace an exact unique text block in a file with new_text."""
    try:
        p = _safe(path)
        if not p.is_file():
            return f"Error: {path} is not a file or does not exist."
        content = p.read_text(encoding="utf-8")
        count = content.count(old_text)
        if count == 0:
            return "Error: old_text not found in file."
        if count > 1:
            return f"Error: old_text found {count} times; provide more context to make it unique."
        p.write_text(content.replace(old_text, new_text, 1), encoding="utf-8")
        return f"Edited {path}."
    except Exception as e:
        return f"Error: {e}"

def write_file(path: str, content: str) -> str:
    """Write content to a file in the workspace. Overwrites if it exists."""
    try:
        p = _safe(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return f"Wrote {len(content)} characters to {path}."
    except Exception as e:
        return f"Error: {e}"

def delete_file(path: str) -> str:
    """Delete a file in the workspace."""
    try:
        p = _safe(path)
        if not p.exists():
            return f"Error: {path} does not exist."
        if not p.is_file():
            return f"Error: {path} is not a file."
        p.unlink()
        return f"Deleted {path}."
    except Exception as e:
        return f"Error: {e}"

def rename_file(old_path: str, new_path: str) -> str:
    """Rename or move a file in the workspace."""
    try:
        src = _safe(old_path)
        dst = _safe(new_path)
        if not src.exists():
            return f"Error: {old_path} does not exist."
        if dst.exists():
            return f"Error: {new_path} already exists."
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)
        return f"Renamed {old_path} to {new_path}."
    except Exception as e:
        return f"Error: {e}"
