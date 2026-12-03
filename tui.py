from pathlib import Path
import threading

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.events import Key
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Markdown, Static

from agent.agent import Agent
from config import MODEL
from tools import MUTATING_TOOLS, TOOL_MAP

SLASH_COMMANDS: list[tuple[str, str]] = [
    ("/clear", "Làm mới cuộc trò chuyện"),
    ("/compact", "Tóm tắt bớt context cũ"),
    ("/model", "Đổi model Ollama (/model <tên>)"),
    ("/mode", "Chuyển chế độ hỏi xác nhận / tự chạy"),
    ("/tools", "Xem danh sách tools đang bật"),
    ("/help", "Xem phím tắt và lệnh"),
    ("/exit", "Thoát ứng dụng"),
]

# 6-row pixel-art 'S' logo rendered with half-blocks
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
    for r_idx, row in enumerate( _LOGO_ROWS):
        color = _LOGO_COLORS[r_idx]
        text.append(row, style=color)
        if r_idx < len(_LOGO_ROWS) - 1:
            text.append("\n")
    return text


class ConfirmToolScreen(ModalScreen[str]):
    """Minimalist dark modal confirmation dialog for mutating or shell tools."""

    BINDINGS = [
        Binding("y", "choose('yes')", "Allow"),
        Binding("n", "choose('no')", "Deny"),
        Binding("escape", "choose('no')", "Deny"),
        Binding("a", "choose('always')", "Always"),
    ]

    DEFAULT_CSS = """
    ConfirmToolScreen {
        align: center middle;
        background: rgba(10, 12, 16, 0.78);
    }
    #confirm-dialog {
        width: 78%;
        max-width: 88;
        height: auto;
        border: round #3b4252;
        background: #141820;
        padding: 1 2;
    }
    #confirm-title {
        text-style: bold;
        color: #feca57;
        margin-bottom: 1;
    }
    #confirm-body {
        max-height: 15;
        overflow-y: auto;
        margin-bottom: 1;
        padding: 1;
        background: #0d1016;
        border-left: thick #3b4252;
        color: #d8dee9;
    }
    #confirm-actions {
        height: auto;
        align-horizontal: right;
    }
    #confirm-actions Button {
        margin-left: 1;
        min-width: 14;
    }
    """

    def __init__(self, tool_name: str, tool_args: dict) -> None:
        super().__init__()
        self.tool_name = tool_name
        self.tool_args = tool_args

    def compose(self) -> ComposeResult:
        args_preview = "\n".join(
            f"{k} = {repr(v)[:300]}" for k, v in self.tool_args.items()
        ) or "(no arguments)"
        with Vertical(id="confirm-dialog"):
            yield Static(f"Allow tool `{self.tool_name}`?", id="confirm-title")
            yield Static(args_preview, id="confirm-body")
            with Horizontal(id="confirm-actions"):
                yield Button("Yes (y)", id="btn-yes", variant="success")
                yield Button("No (n)", id="btn-no", variant="error")
                yield Button("Always (a)", id="btn-always", variant="warning")

    def action_choose(self, decision: str) -> None:
        self.dismiss(decision)

    @on(Button.Pressed, "#btn-yes")
    def _yes(self) -> None:
        self.dismiss("yes")

    @on(Button.Pressed, "#btn-no")
    def _no(self) -> None:
        self.dismiss("no")

    @on(Button.Pressed, "#btn-always")
    def _always(self) -> None:
        self.dismiss("always")


class SubaTUI(App):
    """Minimalist Claude / Antigravity-inspired full-screen TUI for suba-agent."""

    TITLE = "suba-agent"
    BINDINGS = [
        Binding("ctrl+l", "clear_chat", "Clear", show=False, priority=True),
        Binding("shift+tab", "toggle_mode", "Toggle mode", show=False, priority=True),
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
    #prompt-row {
        height: auto;
        margin: 0 2;
        align-vertical: middle;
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

    def __init__(self, model: str = MODEL, auto_approve: bool = False) -> None:
        super().__init__()
        self.agent = Agent(model=model)
        self.auto_approve = auto_approve
        self._busy = False
        self._history: list[str] = []
        self._history_idx = 0
        self._current_md: Markdown | None = None
        self._current_buf = ""
        self._spin_frames = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")
        self._spin_idx = 0
        self._spin_timer = None

    def compose(self) -> ComposeResult:
        yield VerticalScroll(id="chat-log")
        yield Static("", id="thinking-line")
        yield Static("", id="slash-hints")
        yield Static("─" * 120, classes="prompt-rule")
        with Horizontal(id="prompt-row"):
            yield Static(">", id="prompt-caret")
            yield Input(
                placeholder="Ask anything, or type / for commands...",
                id="prompt-input",
            )
        yield Static("─" * 120, classes="prompt-rule")
        with Horizontal(id="footer-bar"):
            yield Static("? for shortcuts", id="footer-left")
            yield Static(self._mode_label(), id="footer-right")

    def on_mount(self) -> None:
        self._mount_welcome()
        self.query_one("#prompt-input", Input).focus()

    def _mode_label(self) -> str:
        mode = "auto" if self.auto_approve else "ask"
        return f"{mode} · {self.agent.model}"

    def _refresh_footer(self) -> None:
        self.query_one("#footer-right", Static).update(self._mode_label())

    def _mount_welcome(self) -> None:
        chat = self.query_one("#chat-log", VerticalScroll)
        info = Text()
        info.append("suba-agent 0.1.0\n", style="bold #58a6ff")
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

    def _start_spinner(self) -> None:
        line = self.query_one("#thinking-line", Static)
        line.add_class("visible")
        self._spin_idx = 0
        line.update(f"{self._spin_frames[0]} Thinking...")
        if self._spin_timer is None:
            self._spin_timer = self.set_interval(0.1, self._tick_spinner)

    def _tick_spinner(self) -> None:
        line = self.query_one("#thinking-line", Static)
        if not line.has_class("visible"):
            return
        self._spin_idx = (self._spin_idx + 1) % len(self._spin_frames)
        line.update(f"{self._spin_frames[self._spin_idx]} Thinking...")

    def _stop_spinner(self) -> None:
        if self._spin_timer is not None:
            self._spin_timer.stop()
            self._spin_timer = None
        line = self.query_one("#thinking-line", Static)
        line.remove_class("visible")
        line.update("")

    async def action_clear_chat(self) -> None:
        if self._busy:
            return
        self.agent = Agent(model=self.agent.model)
        chat = self.query_one("#chat-log", VerticalScroll)
        await chat.remove_children()
        self._mount_welcome()

    def action_toggle_mode(self) -> None:
        self.auto_approve = not self.auto_approve
        self._refresh_footer()
        state = "auto (tự chạy tool)" if self.auto_approve else "ask (hỏi xác nhận)"
        chat = self.query_one("#chat-log", VerticalScroll)
        chat.mount(Static(f"Mode: {state}", classes="system-msg"))
        self._scroll_bottom()

    def _show_help(self) -> None:
        lines = ["Shortcuts: Shift+Tab đổi mode (ask/auto) · Ctrl+L xóa chat · ↑/↓ lịch sử · Ctrl+C thoát", "Commands:"]
        for cmd, desc in SLASH_COMMANDS:
            lines.append(f"  {cmd:<10} {desc}")
        chat = self.query_one("#chat-log", VerticalScroll)
        chat.mount(Static("\n".join(lines), classes="system-msg"))
        self._scroll_bottom()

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
        if not text or self._busy:
            return

        if text == "?":
            self._show_help()
            return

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

        chat = self.query_one("#chat-log", VerticalScroll)
        chat.mount(Static(f"> {text}", classes="user-msg"))
        self._scroll_bottom()
        self._run_agent_worker(text)

    def _append_token_ui(self, token: str) -> None:
        if self._current_md is None:
            self._stop_spinner()
            self._current_buf = ""
            self._current_md = Markdown("", classes="agent-msg")
            self.query_one("#chat-log", VerticalScroll).mount(self._current_md)
        self._current_buf += token
        self._current_md.update(self._current_buf)
        self._scroll_bottom()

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
        self._start_spinner()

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
        self.call_from_thread(self._stop_spinner)
        done = threading.Event()
        decision_box = ["no"]

        def _on_decision(choice: str | None) -> None:
            decision_box[0] = choice or "no"
            done.set()

        self.call_from_thread(self.push_screen, ConfirmToolScreen(name, args), _on_decision)
        done.wait()
        if decision_box[0] == "always":
            self.auto_approve = True
            self.call_from_thread(self._refresh_footer)
            return True
        return decision_box[0] == "yes"

    @work(thread=True)
    def _run_agent_worker(self, prompt: str) -> None:
        self._busy = True
        self.call_from_thread(setattr, self.query_one("#prompt-input", Input), "disabled", True)
        self.call_from_thread(self._start_spinner)
        try:
            reply = self.agent.run(
                prompt,
                on_token=lambda tok: self.call_from_thread(self._append_token_ui, tok),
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
        self.call_from_thread(self._start_spinner)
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
