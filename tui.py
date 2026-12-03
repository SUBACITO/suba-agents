from datetime import datetime
import os
from pathlib import Path
import shutil
import subprocess
import threading
import time
from typing import Callable
from urllib.parse import unquote, urlparse

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.events import Key, Paste
from textual.widgets import Input, Markdown, Static

from agent.agent import Agent
from config import MODEL, VERSION
from tools import MUTATING_TOOLS, TOOL_MAP
from updater import REPO_URL, check_latest_version, run_self_update

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
PASTE_DIR = Path.home() / ".suba-agent" / "images"

SLASH_COMMANDS: list[tuple[str, str]] = [
    ("/clear", "Làm mới cuộc trò chuyện"),
    ("/compact", "Tóm tắt bớt context cũ"),
    ("/model", "Đổi model Ollama (/model <tên>)"),
    ("/mode", "Chuyển chế độ hỏi xác nhận / tự chạy"),
    ("/tools", "Xem danh sách tools đang bật"),
    ("/update", "Kiểm tra & cập nhật bản mới"),
    ("/help", "Xem phím tắt và lệnh"),
    ("/exit", "Thoát ứng dụng"),
]

_CONFIRM_OPTIONS: list[tuple[str, str]] = [
    ("yes", "1. Yes (y)"),
    ("always", "2. Always allow this session (a)"),
    ("no", "3. No (n)"),
]

_UPDATE_OPTIONS: list[tuple[str, str]] = [
    ("yes", "1. Update now (y)"),
    ("no", "2. Skip (n)"),
]

# 6-row pixel-art 'S' logo
_LOGO_ROWS = [
    "  ███████  ",
    " ███   ███ ",
    "  █████    ",
    "    █████  ",
    " ███   ███ ",
    "  ███████  ",
]
_LOGO_COLORS = [
    "#ff6b4a",
    "#ff9f43",
    "#feca57",
    "#48dbfb",
    "#54a0ff",
    "#5f7cff",
]


def _build_logo() -> Text:
    text = Text()
    for r_idx, row in enumerate(_LOGO_ROWS):
        text.append(row, style=_LOGO_COLORS[r_idx])
        if r_idx < len(_LOGO_ROWS) - 1:
            text.append("\n")
    return text


def extract_image_paths(text: str) -> list[str]:
    """Extract existing local image file paths from pasted text or file:// URIs."""
    found: list[str] = []
    for raw in text.strip().splitlines():
        item = raw.strip().strip("'\"")
        if not item:
            continue
        if item.startswith("file://"):
            item = unquote(urlparse(item).path)
        p = Path(item).expanduser()
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
            found.append(str(p.resolve()))
    return found


def _save_clipboard_png(data: bytes) -> str:
    PASTE_DIR.mkdir(parents=True, exist_ok=True)
    name = f"paste_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.png"
    target = PASTE_DIR / name
    target.write_bytes(data)
    return str(target)


def grab_clipboard() -> tuple[str, str]:
    """Read image or text from system clipboard.

    Returns ("image", path), ("text", content), or ("error", reason).
    """
    if shutil.which("wl-paste"):
        types_res = subprocess.run(
            ["wl-paste", "--list-types"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        types = types_res.stdout.splitlines() if types_res.returncode == 0 else []
        if "image/png" in types:
            img_res = subprocess.run(
                ["wl-paste", "--no-newline", "--type", "image/png"],
                capture_output=True,
                timeout=5,
            )
            if img_res.returncode == 0 and img_res.stdout:
                return "image", _save_clipboard_png(img_res.stdout)
        txt_res = subprocess.run(
            ["wl-paste", "--no-newline"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if txt_res.returncode == 0 and txt_res.stdout:
            imgs = extract_image_paths(txt_res.stdout)
            if imgs:
                return "image", imgs[0]
            return "text", txt_res.stdout

    if shutil.which("xclip"):
        targets_res = subprocess.run(
            ["xclip", "-selection", "clipboard", "-t", "TARGETS", "-o"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        targets = targets_res.stdout.splitlines() if targets_res.returncode == 0 else []
        if "image/png" in targets:
            img_res = subprocess.run(
                ["xclip", "-selection", "clipboard", "-t", "image/png", "-o"],
                capture_output=True,
                timeout=5,
            )
            if img_res.returncode == 0 and img_res.stdout:
                return "image", _save_clipboard_png(img_res.stdout)
        txt_res = subprocess.run(
            ["xclip", "-selection", "clipboard", "-o"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if txt_res.returncode == 0 and txt_res.stdout:
            imgs = extract_image_paths(txt_res.stdout)
            if imgs:
                return "image", imgs[0]
            return "text", txt_res.stdout

    if os.environ.get("XDG_SESSION_TYPE") == "wayland" and not shutil.which("wl-paste"):
        return "error", "Trên Wayland cần cài `wl-clipboard` (`sudo apt install wl-clipboard`) để Ctrl+V ảnh."
    return "error", "Clipboard trống hoặc không hỗ trợ định dạng ảnh."


class SubaTUI(App):
    """Minimalist Claude / Antigravity-inspired full-screen TUI for suba-agent."""

    TITLE = "suba-agent"
    BINDINGS = [
        Binding("ctrl+l", "clear_chat", "Clear", show=False, priority=True),
        Binding("shift+tab", "toggle_mode", "Toggle mode", show=False, priority=True),
        Binding("ctrl+v", "paste_clipboard", "Paste", show=False, priority=True),
        Binding("ctrl+x", "clear_attachments", "Clear images", show=False, priority=True),
        Binding("ctrl+c", "quit", "Quit", show=False, priority=True),
    ]

    CSS = """
    Screen {
        layout: vertical;
        background: #0d1016;
        color: #e5e9f0;
    }
    #chat-log {
        height: 1fr;
        padding: 1 2 0 2;
        scrollbar-size: 1 1;
    }
    #hero-row {
        height: auto;
        margin-bottom: 1;
    }
    #hero-logo {
        width: auto;
        margin-right: 3;
    }
    #hero-info {
        width: 1fr;
        height: auto;
        color: #8b949e;
    }
    .hero-divider {
        color: #30363d;
        margin-bottom: 1;
    }
    .user-msg {
        color: #79c0ff;
        background: #161b22;
        padding: 0 1;
        margin: 1 0;
    }
    .agent-msg {
        padding: 0 1;
        margin: 0 0 1 0;
        color: #e6edf3;
    }
    .tool-msg {
        color: #8b949e;
        padding: 0 2;
        margin: 0;
    }
    .system-msg {
        color: #8b949e;
        padding: 0 1;
        margin: 0 0 1 0;
    }
    .error-msg {
        color: #ff7b72;
        padding: 0 1;
        margin: 0 0 1 0;
    }
    #thinking-line {
        height: auto;
        padding: 0 3;
        color: #79c0ff;
        display: none;
    }
    #thinking-line.visible {
        display: block;
    }
    #attach-bar {
        height: auto;
        padding: 0 3;
        color: #a5d6ff;
        display: none;
    }
    #attach-bar.visible {
        display: block;
    }
    #confirm-box {
        height: auto;
        margin: 0 2 1 2;
        padding: 1 2;
        border-left: thick #d29922;
        background: #12161e;
        display: none;
    }
    #confirm-box.visible {
        display: block;
    }
    #confirm-title {
        color: #feca57;
        text-style: bold;
        margin-bottom: 1;
    }
    #confirm-args {
        color: #c9d1d9;
        margin-bottom: 1;
        max-height: 8;
        overflow-y: auto;
    }
    #confirm-options {
        color: #e6edf3;
    }
    #slash-hints {
        height: auto;
        padding: 0 3;
        color: #8b949e;
        background: #11151d;
        display: none;
    }
    #slash-hints.visible {
        display: block;
    }
    .prompt-rule {
        height: 1;
        margin: 0 2;
        color: #30363d;
    }
    .prompt-rule.hidden {
        display: none;
    }
    #prompt-row {
        height: auto;
        margin: 0 2;
        align-vertical: middle;
    }
    #prompt-row.hidden {
        display: none;
    }
    #prompt-caret {
        width: 2;
        color: #58a6ff;
        text-style: bold;
    }
    #prompt-input {
        width: 1fr;
        border: none;
        background: transparent;
        padding: 0;
        color: #e6edf3;
    }
    #prompt-input:focus {
        border: none;
        background: transparent;
    }
    #footer-bar {
        height: 1;
        margin: 0 2 1 2;
    }
    #footer-left {
        width: 1fr;
        color: #6e7681;
    }
    #footer-right {
        width: auto;
        color: #58a6ff;
    }
    """

    def __init__(
        self,
        model: str = MODEL,
        auto_approve: bool = False,
        check_updates: bool = True,
    ) -> None:
        super().__init__()
        self.agent = Agent(model=model)
        self.auto_approve = auto_approve
        self.check_updates = check_updates
        self._busy = False
        self._history: list[str] = []
        self._history_idx = 0
        self._pending_images: list[str] = []
        self._current_md: Markdown | None = None
        self._current_buf = ""
        self._spin_frames = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")
        self._spin_idx = 0
        self._spin_timer = None
        self._spin_started_at = 0.0
        self._spinner_label = "Thinking..."
        # Shared inline choice prompt state (tool confirmation & update prompt)
        self._choice_active = False
        self._choice_idx = 0
        self._choice_options: list[tuple[str, str]] = []
        self._choice_callback: Callable[[str], None] | None = None

    def compose(self) -> ComposeResult:
        yield VerticalScroll(id="chat-log")
        yield Static("", id="thinking-line")
        with Vertical(id="confirm-box"):
            yield Static("", id="confirm-title")
            yield Static("", id="confirm-args")
            yield Static("", id="confirm-options")
        yield Static("", id="attach-bar")
        yield Static("", id="slash-hints")
        yield Static("─" * 120, id="rule-top", classes="prompt-rule")
        with Horizontal(id="prompt-row"):
            yield Static(">", id="prompt-caret")
            yield Input(
                placeholder="Ask anything, Ctrl+V paste image, or / for commands...",
                id="prompt-input",
            )
        yield Static("─" * 120, id="rule-bottom", classes="prompt-rule")
        with Horizontal(id="footer-bar"):
            yield Static("? for shortcuts", id="footer-left")
            yield Static(self._mode_label(), id="footer-right")

    def on_mount(self) -> None:
        self._mount_welcome()
        self.query_one("#prompt-input", Input).focus()
        if self.check_updates:
            self._check_update_worker(manual=False)

    def _mode_label(self) -> str:
        mode = "auto" if self.auto_approve else "ask"
        return f"{mode} · {self.agent.model}"

    def _refresh_footer(self) -> None:
        self.query_one("#footer-right", Static).update(self._mode_label())

    def _refresh_attachments(self) -> None:
        bar = self.query_one("#attach-bar", Static)
        if not self._pending_images:
            bar.remove_class("visible")
            bar.update("")
            return
        labels = [f"[Image #{i + 1}: {Path(p).name}]" for i, p in enumerate(self._pending_images)]
        bar.update("📎 " + " ".join(labels) + "  (Ctrl+X bỏ ảnh)")
        bar.add_class("visible")

    def _attach_image(self, path: str) -> None:
        if path not in self._pending_images:
            self._pending_images.append(path)
        self._refresh_attachments()

    def _mount_welcome(self) -> None:
        chat = self.query_one("#chat-log", VerticalScroll)
        info = Text()
        info.append(f"suba-agent {VERSION}\n", style="bold #58a6ff")
        info.append("local · ollama\n", style="#8b949e")
        info.append(f"{self.agent.model}\n", style="#c9d1d9")
        info.append(f"{Path.cwd()}", style="#6e7681")

        chat.mount(
            Horizontal(
                Static(_build_logo(), id="hero-logo"),
                Static(info, id="hero-info"),
                id="hero-row",
            )
        )
        chat.mount(Static("─" * 64, classes="hero-divider"))

    def _scroll_bottom(self) -> None:
        self.query_one("#chat-log", VerticalScroll).scroll_end(animate=False)

    def _start_spinner(self, label: str = "Thinking...") -> None:
        self._spinner_label = label
        self._spin_started_at = time.monotonic()
        line = self.query_one("#thinking-line", Static)
        line.add_class("visible")
        self._spin_idx = 0
        line.update(f"{self._spin_frames[0]} {self._spinner_label}")
        if self._spin_timer is None:
            self._spin_timer = self.set_interval(0.1, self._tick_spinner)

    def _set_spinner_label(self, label: str) -> None:
        if self._spinner_label != label:
            self._spinner_label = label
            line = self.query_one("#thinking-line", Static)
            if not line.has_class("visible"):
                self._start_spinner(label)

    def _tick_spinner(self) -> None:
        line = self.query_one("#thinking-line", Static)
        if not line.has_class("visible"):
            return
        self._spin_idx = (self._spin_idx + 1) % len(self._spin_frames)
        elapsed = int(time.monotonic() - self._spin_started_at)
        suffix = f" ({elapsed}s)" if elapsed >= 1 else ""
        line.update(f"{self._spin_frames[self._spin_idx]} {self._spinner_label}{suffix}")

    def _stop_spinner(self) -> None:
        if self._spin_timer is not None:
            self._spin_timer.stop()
            self._spin_timer = None
        line = self.query_one("#thinking-line", Static)
        line.remove_class("visible")
        line.update("")

    def _render_choice_options(self) -> None:
        rendered = Text()
        for i, (_key, label) in enumerate(self._choice_options):
            if i == self._choice_idx:
                rendered.append(f"❯ {label}", style="bold #58a6ff")
            else:
                rendered.append(f"  {label}", style="#8b949e")
            if i < len(self._choice_options) - 1:
                rendered.append("\n")
        self.query_one("#confirm-options", Static).update(rendered)

    def _show_inline_choice(
        self,
        title: str,
        body: str,
        options: list[tuple[str, str]],
        callback: Callable[[str], None],
    ) -> None:
        self._stop_spinner()
        self._choice_active = True
        self._choice_idx = 0
        self._choice_options = options
        self._choice_callback = callback

        self.query_one("#confirm-title", Static).update(title)
        self.query_one("#confirm-args", Static).update(body)
        self._render_choice_options()

        self.query_one("#confirm-box", Vertical).add_class("visible")
        inp = self.query_one("#prompt-input", Input)
        inp.disabled = True
        self.set_focus(None)
        self.query_one("#prompt-row").add_class("hidden")
        self.query_one("#rule-top").add_class("hidden")
        self.query_one("#rule-bottom").add_class("hidden")
        self.query_one("#footer-left", Static).update("↑/↓ select · Enter confirm · y/n")
        self._scroll_bottom()

    def _resolve_inline_choice(self, choice: str) -> None:
        if not self._choice_active:
            return
        cb = self._choice_callback
        self._choice_active = False
        self._choice_callback = None
        self.query_one("#confirm-box", Vertical).remove_class("visible")
        self.query_one("#prompt-row").remove_class("hidden")
        self.query_one("#rule-top").remove_class("hidden")
        self.query_one("#rule-bottom").remove_class("hidden")
        self.query_one("#footer-left", Static).update("? for shortcuts")
        inp = self.query_one("#prompt-input", Input)
        if not self._busy:
            inp.disabled = False
            inp.focus()
        if cb is not None:
            cb(choice)

    async def action_clear_chat(self) -> None:
        if self._busy:
            return
        self.agent = Agent(model=self.agent.model)
        self._pending_images.clear()
        self._refresh_attachments()
        chat = self.query_one("#chat-log", VerticalScroll)
        await chat.remove_children()
        self._mount_welcome()

    def action_clear_attachments(self) -> None:
        if self._pending_images:
            self._pending_images.clear()
            self._refresh_attachments()

    def action_paste_clipboard(self) -> None:
        if self._busy or self._choice_active:
            return
        kind, payload = grab_clipboard()
        if kind == "image":
            self._attach_image(payload)
        elif kind == "text":
            inp = self.query_one("#prompt-input", Input)
            inp.insert_text_at_cursor(payload.replace("\n", " "))
        else:
            chat = self.query_one("#chat-log", VerticalScroll)
            chat.mount(Static(payload, classes="system-msg"))
            self._scroll_bottom()

    def action_toggle_mode(self) -> None:
        self.auto_approve = not self.auto_approve
        self._refresh_footer()
        state = "auto (tự chạy tool)" if self.auto_approve else "ask (hỏi xác nhận)"
        chat = self.query_one("#chat-log", VerticalScroll)
        chat.mount(Static(f"Mode: {state}", classes="system-msg"))
        self._scroll_bottom()

    def _show_help(self) -> None:
        lines = [
            "Shortcuts: Ctrl+V dán ảnh/text · Ctrl+X bỏ ảnh · Shift+Tab đổi mode · Ctrl+L xóa chat · ↑/↓ lịch sử · Ctrl+C thoát",
            "Commands:",
        ]
        for cmd, desc in SLASH_COMMANDS:
            lines.append(f"  {cmd:<10} {desc}")
        chat = self.query_one("#chat-log", VerticalScroll)
        chat.mount(Static("\n".join(lines), classes="system-msg"))
        self._scroll_bottom()

    @on(Paste)
    def _on_paste_event(self, event: Paste) -> None:
        if self._busy or self._choice_active:
            return
        imgs = extract_image_paths(event.text)
        if imgs:
            for img in imgs:
                self._attach_image(img)
            event.prevent_default()
            event.stop()

    @on(Input.Changed, "#prompt-input")
    def _on_input_changed(self, event: Input.Changed) -> None:
        hints = self.query_one("#slash-hints", Static)
        val = event.value.strip()
        if val.startswith("/") and " " not in val:
            matches = [(c, d) for c, d in SLASH_COMMANDS if c.startswith(val.lower())]
            if matches:
                hints.update("  ".join(f"{c} ({d})" for c, d in matches[:4]))
                hints.add_class("visible")
                return
        hints.remove_class("visible")
        hints.update("")

    @on(Key)
    def _handle_keys(self, event: Key) -> None:
        if self._choice_active:
            key = event.key.lower()
            valid_keys = {k for k, _ in self._choice_options}
            if key == "up":
                self._choice_idx = (self._choice_idx - 1) % len(self._choice_options)
                self._render_choice_options()
            elif key == "down":
                self._choice_idx = (self._choice_idx + 1) % len(self._choice_options)
                self._render_choice_options()
            elif key == "enter":
                self._resolve_inline_choice(self._choice_options[self._choice_idx][0])
            elif key in ("y", "1") and "yes" in valid_keys:
                self._resolve_inline_choice("yes")
            elif key in ("a", "2") and "always" in valid_keys:
                self._resolve_inline_choice("always")
            elif key == "2" and "always" not in valid_keys and "no" in valid_keys:
                self._resolve_inline_choice("no")
            elif key in ("n", "3", "escape") and "no" in valid_keys:
                self._resolve_inline_choice("no")
            event.prevent_default()
            event.stop()
            return

        inp = self.query_one("#prompt-input", Input)
        if not inp.has_focus:
            return
        if event.key == "tab" and inp.value.startswith("/") and " " not in inp.value:
            val = inp.value.lower()
            matches = [c for c, _ in SLASH_COMMANDS if c.startswith(val)]
            if matches:
                inp.value = matches[0] + (" " if matches[0] == "/model" else "")
                inp.cursor_position = len(inp.value)
                event.prevent_default()
                return
        if not self._history:
            return
        if event.key == "up":
            self._history_idx = max(0, self._history_idx - 1)
            inp.value = self._history[self._history_idx]
            inp.cursor_position = len(inp.value)
            event.prevent_default()
        elif event.key == "down":
            if self._history_idx < len(self._history) - 1:
                self._history_idx += 1
                inp.value = self._history[self._history_idx]
            else:
                self._history_idx = len(self._history)
                inp.value = ""
            inp.cursor_position = len(inp.value)
            event.prevent_default()

    @on(Input.Submitted, "#prompt-input")
    async def _on_submit(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        event.input.value = ""
        if (not text and not self._pending_images) or self._busy:
            return

        if text == "?":
            self._show_help()
            return

        if text:
            self._history.append(text)
            self._history_idx = len(self._history)

        if text in ("/exit", "/quit", "exit", "quit"):
            self.exit()
            return
        if text == "/clear":
            await self.action_clear_chat()
            return
        if text == "/help":
            self._show_help()
            return
        if text == "/mode":
            self.action_toggle_mode()
            return
        if text == "/update":
            self._check_update_worker(manual=True)
            return
        if text == "/tools":
            chat = self.query_one("#chat-log", VerticalScroll)
            chat.mount(Static("Tools: " + ", ".join(TOOL_MAP.keys()), classes="system-msg"))
            self._scroll_bottom()
            return
        if text.startswith("/model"):
            parts = text.split(maxsplit=1)
            chat = self.query_one("#chat-log", VerticalScroll)
            if len(parts) == 2 and parts[1].strip():
                self.agent.model = parts[1].strip()
                self._refresh_footer()
                chat.mount(Static(f"Model → {self.agent.model}", classes="system-msg"))
            else:
                chat.mount(Static(f"Model: {self.agent.model}  (dùng /model <tên>)", classes="system-msg"))
            self._scroll_bottom()
            return
        if text == "/compact":
            self._run_compact_worker()
            return

        images = list(self._pending_images)
        self._pending_images.clear()
        self._refresh_attachments()

        prompt_text = text or "Hãy xem và mô tả ảnh đính kèm."
        badge = f"[{len(images)} ảnh] " if images else ""

        chat = self.query_one("#chat-log", VerticalScroll)
        chat.mount(Static(f"> {badge}{prompt_text}", classes="user-msg"))
        self._scroll_bottom()
        self._run_agent_worker(prompt_text, images)

    def _append_token_ui(self, token: str) -> None:
        if self._current_md is None:
            self._stop_spinner()
            self._current_buf = ""
            self._current_md = Markdown("", classes="agent-msg")
            self.query_one("#chat-log", VerticalScroll).mount(self._current_md)
        self._current_buf += token
        self._current_md.update(self._current_buf)
        self._scroll_bottom()

    def _on_tool_start_ui(self, name: str, args: dict) -> None:
        preview = ", ".join(f"{k}={repr(v)[:30]}" for k, v in args.items())
        label = f"Running {name}({preview})..." if preview else f"Running {name}..."
        self._start_spinner(label)

    def _append_tool_ui(self, name: str, args: dict, result: str) -> None:
        self._stop_spinner()
        self._current_md = None
        self._current_buf = ""
        args_str = ", ".join(f"{k}={repr(v)[:60]}" for k, v in args.items())
        preview = result.replace("\n", " ")[:90]
        if len(result) > 90:
            preview += "..."
        icon = "✗" if result.startswith("Error:") or result.startswith("Exit ") else "✓"
        chat = self.query_one("#chat-log", VerticalScroll)
        chat.mount(Static(f"⚙ {name}({args_str})\n  └ {icon} {preview}", classes="tool-msg"))
        self._scroll_bottom()
        self._start_spinner("Thinking...")

    def _finish_turn_ui(self, reply: str | None, error: str | None = None) -> None:
        self._stop_spinner()
        chat = self.query_one("#chat-log", VerticalScroll)
        if error:
            chat.mount(Static(f"Error: {error}", classes="error-msg"))
        elif self._current_md is None and reply:
            chat.mount(Markdown(reply, classes="agent-msg"))
        self._current_md = None
        self._current_buf = ""
        self._busy = False
        inp = self.query_one("#prompt-input", Input)
        inp.disabled = False
        inp.focus()
        self._refresh_footer()
        self._scroll_bottom()

    def _ask_confirm_sync(self, name: str, args: dict) -> bool:
        if name not in MUTATING_TOOLS or self.auto_approve:
            return True
        done = threading.Event()
        decision_box = ["no"]

        def _on_choice(choice: str) -> None:
            decision_box[0] = choice
            done.set()

        args_preview = "\n".join(f"{k}: {repr(v)[:240]}" for k, v in args.items()) or "(no arguments)"
        self.call_from_thread(
            self._show_inline_choice,
            f"Allow {name}?",
            args_preview,
            _CONFIRM_OPTIONS,
            _on_choice,
        )
        done.wait()
        if decision_box[0] == "always":
            self.auto_approve = True
            self.call_from_thread(self._refresh_footer)
            return True
        return decision_box[0] == "yes"

    def _prompt_update_ui(self, latest: str, manual: bool) -> None:
        chat = self.query_one("#chat-log", VerticalScroll)
        if not latest:
            if manual:
                chat.mount(Static(f"Đang dùng bản mới nhất (v{VERSION}).", classes="system-msg"))
                self._scroll_bottom()
            return

        display_ver = latest.lstrip("v")
        inp = self.query_one("#prompt-input", Input)
        if not manual and (self._busy or self._choice_active or inp.value.strip()):
            chat.mount(
                Static(
                    f"Có phiên bản mới v{display_ver} (hiện tại v{VERSION}) — gõ /update để cập nhật.",
                    classes="system-msg",
                )
            )
            self._scroll_bottom()
            return

        def _on_update_choice(choice: str) -> None:
            if choice == "yes":
                self._busy = True
                self._run_update_worker(latest)
            else:
                chat.mount(Static(f"Đã bỏ qua cập nhật v{display_ver}. Có thể chạy /update sau.", classes="system-msg"))
                self._scroll_bottom()

        self._show_inline_choice(
            f"New version available: v{VERSION} → v{display_ver}",
            f"Tag: {latest} · Repo: {REPO_URL}",
            _UPDATE_OPTIONS,
            _on_update_choice,
        )

    @work(thread=True)
    def _check_update_worker(self, manual: bool = False) -> None:
        latest = check_latest_version(VERSION)
        self.call_from_thread(self._prompt_update_ui, latest or "", manual)

    @work(thread=True)
    def _run_update_worker(self, latest: str) -> None:
        self._busy = True
        self.call_from_thread(setattr, self.query_one("#prompt-input", Input), "disabled", True)
        self.call_from_thread(self._start_spinner, f"Updating to {latest}...")
        ok, msg = run_self_update(tag=latest)

        def _done() -> None:
            self._stop_spinner()
            chat = self.query_one("#chat-log", VerticalScroll)
            cls = "system-msg" if ok else "error-msg"
            chat.mount(Static(msg, classes=cls))
            self._busy = False
            inp = self.query_one("#prompt-input", Input)
            inp.disabled = False
            inp.focus()
            self._scroll_bottom()

        self.call_from_thread(_done)

    @work(thread=True)
    def _run_agent_worker(self, prompt: str, images: list[str] | None = None) -> None:
        self._busy = True
        self.call_from_thread(setattr, self.query_one("#prompt-input", Input), "disabled", True)
        self.call_from_thread(self._start_spinner, "Thinking...")
        try:
            reply = self.agent.run(
                prompt,
                images=images or None,
                on_token=lambda tok: self.call_from_thread(self._append_token_ui, tok),
                on_thinking=lambda _th: self.call_from_thread(self._set_spinner_label, "Reasoning..."),
                on_tool_start=lambda n, a: self.call_from_thread(self._on_tool_start_ui, n, a),
                on_tool=lambda n, a, r: self.call_from_thread(self._append_tool_ui, n, a, r),
                confirm_tool=self._ask_confirm_sync,
            )
            self.call_from_thread(self._finish_turn_ui, reply, None)
        except Exception as e:
            self.call_from_thread(self._finish_turn_ui, None, str(e))

    @work(thread=True)
    def _run_compact_worker(self) -> None:
        self._busy = True
        self.call_from_thread(setattr, self.query_one("#prompt-input", Input), "disabled", True)
        self.call_from_thread(self._start_spinner, "Compacting context...")
        try:
            msg = self.agent.compact()
        except Exception as e:
            msg = f"Lỗi khi nén context: {e}"

        def _done() -> None:
            self._stop_spinner()
            chat = self.query_one("#chat-log", VerticalScroll)
            chat.mount(Static(msg, classes="system-msg"))
            self._busy = False
            inp = self.query_one("#prompt-input", Input)
            inp.disabled = False
            inp.focus()
            self._refresh_footer()
            self._scroll_bottom()

        self.call_from_thread(_done)
