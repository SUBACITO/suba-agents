from pathlib import Path
import threading

from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.events import Key
from textual.screen import ModalScreen
from textual.widgets import Button, Footer, Header, Input, Markdown, Static

from agent.agent import Agent
from config import MODEL
from tools import MUTATING_TOOLS, TOOL_MAP


class ConfirmToolScreen(ModalScreen[str]):
    """Modal confirmation dialog for mutating or shell tools."""

    BINDINGS = [
        Binding("y", "choose('yes')", "Đồng ý"),
        Binding("n", "choose('no')", "Từ chối"),
        Binding("escape", "choose('no')", "Từ chối"),
        Binding("a", "choose('always')", "Luôn cho phép"),
    ]

    DEFAULT_CSS = """
    ConfirmToolScreen {
        align: center middle;
        background: rgba(0, 0, 0, 0.65);
    }
    #confirm-dialog {
        width: 80%;
        max-width: 90;
        height: auto;
        border: round $warning;
        background: $surface;
        padding: 1 2;
    }
    #confirm-title {
        text-style: bold;
        color: $warning;
        margin-bottom: 1;
    }
    #confirm-body {
        max-height: 16;
        overflow-y: auto;
        margin-bottom: 1;
        padding: 1;
        background: $panel;
    }
    #confirm-actions {
        height: auto;
        align-horizontal: right;
    }
    #confirm-actions Button {
        margin-left: 1;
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
            yield Static(f"Xác nhận chạy tool: {self.tool_name}", id="confirm-title")
            yield Static(args_preview, id="confirm-body")
            with Horizontal(id="confirm-actions"):
                yield Button("Đồng ý [y]", id="btn-yes", variant="success")
                yield Button("Từ chối [N]", id="btn-no", variant="error")
                yield Button("Luôn cho phép [a]", id="btn-always", variant="warning")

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
    """Full-screen TUI for suba-agent."""

    TITLE = "suba-agent"
    BINDINGS = [
        Binding("ctrl+l", "clear_chat", "Làm mới"),
        Binding("ctrl+c", "quit", "Thoát"),
    ]

    CSS = """
    Screen {
        layout: vertical;
    }
    #chat-log {
        height: 1fr;
        padding: 1 2;
    }
    .welcome-box {
        border: round $primary;
        padding: 1 2;
        margin-bottom: 1;
        color: $text;
    }
    .user-msg {
        border-left: thick $accent;
        padding: 0 1;
        margin: 1 0 0 0;
        background: $panel;
    }
    .agent-msg {
        border-left: thick $success;
        padding: 0 1;
        margin: 1 0 0 0;
    }
    .tool-msg {
        color: $warning;
        padding: 0 2;
        margin: 0;
    }
    .system-msg {
        color: $text-muted;
        padding: 0 1;
        margin: 1 0 0 0;
    }
    .error-msg {
        color: $error;
        padding: 0 1;
        margin: 1 0 0 0;
    }
    #status-bar {
        height: 1;
        padding: 0 2;
        background: $panel;
        color: $text-muted;
    }
    #prompt-input {
        dock: bottom;
        margin: 0 1 1 1;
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

    def compose(self) -> ComposeResult:
        yield Header()
        yield VerticalScroll(id="chat-log")
        yield Static(self._ready_status(), id="status-bar")
        yield Input(
            placeholder="Nhập câu hỏi hoặc /clear, /compact, /model, /tools, /exit...",
            id="prompt-input",
        )
        yield Footer()

    def on_mount(self) -> None:
        self._update_subtitle()
        self._mount_welcome()
        self.query_one("#prompt-input", Input).focus()

    def _ready_status(self) -> str:
        mode = "auto-approve" if self.auto_approve else "hỏi xác nhận"
        return f"Sẵn sàng | model: {self.agent.model} | mode: {mode}"

    def _update_subtitle(self) -> None:
        self.sub_title = f"{self.agent.model} · {Path.cwd()}"

    def _mount_welcome(self) -> None:
        chat = self.query_one("#chat-log", VerticalScroll)
        chat.mount(
            Static(
                f"Workspace: {Path.cwd()}\n"
                f"Model: {self.agent.model}\n"
                "Lệnh nhanh: /clear · /compact · /model <tên> · /tools · /exit",
                classes="welcome-box",
            )
        )

    def _set_status(self, text: str) -> None:
        self.query_one("#status-bar", Static).update(text)

    def _scroll_bottom(self) -> None:
        self.query_one("#chat-log", VerticalScroll).scroll_end(animate=False)

    def action_clear_chat(self) -> None:
        if self._busy:
            return
        self.agent = Agent(model=self.agent.model)
        chat = self.query_one("#chat-log", VerticalScroll)
        chat.remove_children()
        self._mount_welcome()
        chat.mount(Static("Đã làm mới context.", classes="system-msg"))

    @on(Key)
    def _handle_history_keys(self, event: Key) -> None:
        inp = self.query_one("#prompt-input", Input)
        if not inp.has_focus or not self._history:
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
    def _on_submit(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        event.input.value = ""
        if not text or self._busy:
            return

        self._history.append(text)
        self._history_idx = len(self._history)

        if text in ("/exit", "/quit", "exit", "quit"):
            self.exit()
            return
        if text == "/clear":
            self.action_clear_chat()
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
                self._update_subtitle()
                self._set_status(self._ready_status())
                chat.mount(Static(f"Đã đổi model sang: {self.agent.model}", classes="system-msg"))
            else:
                chat.mount(Static(f"Model hiện tại: {self.agent.model}. Dùng: /model <tên_model>", classes="system-msg"))
            self._scroll_bottom()
            return
        if text == "/compact":
            self._run_compact_worker()
            return

        chat = self.query_one("#chat-log", VerticalScroll)
        chat.mount(Static(f"You: {text}", classes="user-msg"))
        self._scroll_bottom()
        self._run_agent_worker(text)

    def _append_token_ui(self, token: str) -> None:
        if self._current_md is None:
            self._current_buf = ""
            self._current_md = Markdown("", classes="agent-msg")
            self.query_one("#chat-log", VerticalScroll).mount(self._current_md)
        self._current_buf += token
        self._current_md.update(self._current_buf)
        self._scroll_bottom()

    def _append_tool_ui(self, name: str, args: dict, result: str) -> None:
        self._current_md = None
        self._current_buf = ""
        args_str = ", ".join(f"{k}={repr(v)[:60]}" for k, v in args.items())
        preview = result.replace("\n", " ")[:100]
        if len(result) > 100:
            preview += "..."
        chat = self.query_one("#chat-log", VerticalScroll)
        chat.mount(Static(f"⚙ {name}({args_str}) → {preview}", classes="tool-msg"))
        self._scroll_bottom()

    def _finish_turn_ui(self, reply: str | None, error: str | None = None) -> None:
        chat = self.query_one("#chat-log", VerticalScroll)
        if error:
            chat.mount(Static(f"Lỗi: {error}", classes="error-msg"))
        elif self._current_md is None and reply:
            chat.mount(Markdown(reply, classes="agent-msg"))
        self._current_md = None
        self._current_buf = ""
        self._busy = False
        self.query_one("#prompt-input", Input).disabled = False
        self.query_one("#prompt-input", Input).focus()
        self._set_status(self._ready_status())
        self._scroll_bottom()

    def _ask_confirm_sync(self, name: str, args: dict) -> bool:
        if name not in MUTATING_TOOLS or self.auto_approve:
            return True
        done = threading.Event()
        decision_box = ["no"]

        def _on_decision(choice: str | None) -> None:
            decision_box[0] = choice or "no"
            done.set()

        self.call_from_thread(self.push_screen, ConfirmToolScreen(name, args), _on_decision)
        done.wait()
        if decision_box[0] == "always":
            self.auto_approve = True
            self.call_from_thread(self._set_status, "Đang chạy (auto-approve)...")
            return True
        return decision_box[0] == "yes"

    @work(thread=True)
    def _run_agent_worker(self, prompt: str) -> None:
        self._busy = True
        self.call_from_thread(setattr, self.query_one("#prompt-input", Input), "disabled", True)
        self.call_from_thread(self._set_status, f"Đang suy nghĩ ({self.agent.model})...")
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
        self.call_from_thread(self._set_status, "Đang nén context...")
        try:
            msg = self.agent.compact()
        except Exception as e:
            msg = f"Lỗi khi nén context: {e}"

        def _done() -> None:
            chat = self.query_one("#chat-log", VerticalScroll)
            chat.mount(Static(msg, classes="system-msg"))
            self._busy = False
            inp = self.query_one("#prompt-input", Input)
            inp.disabled = False
            inp.focus()
            self._set_status(self._ready_status())
            self._scroll_bottom()

        self.call_from_thread(_done)
