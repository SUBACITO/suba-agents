import argparse
import sys
from pathlib import Path

from prompt_toolkit import PromptSession
from prompt_toolkit.completion import WordCompleter
from prompt_toolkit.history import FileHistory
from rich.console import Console
from rich.live import Live
from rich.markdown import Markdown
from rich.panel import Panel

from agent.agent import Agent
from config import MODEL
from tools import TOOL_MAP

MUTATING_TOOLS = {
    "write_file",
    "edit_file",
    "delete_file",
    "rename_file",
    "run_python",
    "install_package",
    "run_command",
}
SLASH_COMMANDS = ["/clear", "/compact", "/model", "/tools", "/exit", "/quit"]

console = Console()


def _print_banner(model: str) -> None:
    console.print(
        Panel.fit(
            f"[bold cyan]suba-agent[/bold cyan]  [dim]model:[/dim] [green]{model}[/green]\n"
            f"[dim]workspace:[/dim] {Path.cwd()}\n"
            f"[dim]commands: /clear, /compact, /model <name>, /tools, /exit[/dim]",
            border_style="cyan",
        )
    )


def _run_turn(agent: Agent, prompt_text: str, auto_approve_ref: list[bool]) -> None:
    live: Live | None = None
    status = console.status("[dim]Đang suy nghĩ...[/dim]", spinner="dots")
    status.start()
    buf = ""

    def _stop_indicators():
        nonlocal live
        status.stop()
        if live is not None:
            live.stop()
            live = None

    def on_token(token: str):
        nonlocal live, buf
        if live is None:
            status.stop()
            live = Live(Markdown(""), console=console, refresh_per_second=12)
            live.start()
        buf += token
        live.update(Markdown(buf))

    def confirm_tool(name: str, args: dict) -> bool:
        if name not in MUTATING_TOOLS or auto_approve_ref[0]:
            return True
        _stop_indicators()
        args_preview = ", ".join(f"{k}={repr(v)[:300]}" for k, v in args.items())
        console.print(
            Panel(
                f"[bold yellow]{name}[/bold yellow]({args_preview})",
                title="[yellow]Xác nhận chạy tool[/yellow]",
                border_style="yellow",
            )
        )
        ans = console.input("[yellow]Cho phép? \\[y] Đồng ý / \\[N] Từ chối / \\[a] Luôn cho phép: [/yellow]").strip().lower()
        if ans in ("a", "always"):
            auto_approve_ref[0] = True
            return True
        return ans in ("y", "yes")

    def on_tool(name: str, args: dict, result: str):
        nonlocal buf
        _stop_indicators()
        buf = ""
        args_str = ", ".join(f"{k}={repr(v)[:60]}" for k, v in args.items())
        preview = result.replace("\n", " ")[:100]
        if len(result) > 100:
            preview += "..."
        console.print(f"  [yellow]⚙ {name}({args_str})[/yellow] [dim]→ {preview}[/dim]")
        status.start()

    try:
        reply = agent.run(
            prompt_text,
            on_token=on_token,
            on_tool=on_tool,
            confirm_tool=confirm_tool,
        )
    finally:
        _stop_indicators()

    if not buf and reply:
        console.print(Markdown(reply))


def main() -> None:
    parser = argparse.ArgumentParser(prog="suba", description="Local AI coding agent CLI")
    parser.add_argument("prompt", nargs="*", help="One-shot prompt (optional)")
    parser.add_argument("-m", "--model", default=MODEL, help=f"Ollama model (default: {MODEL})")
    parser.add_argument("-y", "--yes", action="store_true", help="Auto-approve all tool calls")
    args = parser.parse_args()

    piped_input = ""
    if not sys.stdin.isatty():
        piped_input = sys.stdin.read().strip()

    agent = Agent(model=args.model)
    auto_approve_ref = [args.yes]

    one_shot = " ".join(args.prompt).strip()
    if one_shot or piped_input:
        full_prompt = f"{one_shot}\n\n{piped_input}".strip() if piped_input else one_shot
        _run_turn(agent, full_prompt, auto_approve_ref)
        return

    _print_banner(agent.model)
    history_file = Path.home() / ".suba-agent" / "history"
    history_file.parent.mkdir(parents=True, exist_ok=True)
    session = PromptSession(
        history=FileHistory(str(history_file)),
        completer=WordCompleter(SLASH_COMMANDS, ignore_case=True),
    )

    while True:
        try:
            question = session.prompt("\nYou > ").strip()
        except (KeyboardInterrupt, EOFError):
            console.print()
            break

        if not question:
            continue
        if question in ("/exit", "/quit", "exit", "quit"):
            break
        if question == "/clear":
            agent = Agent(model=agent.model)
            console.print("[dim]Đã làm mới context.[/dim]")
            continue
        if question == "/compact":
            with console.status("[dim]Đang nén context...[/dim]"):
                msg = agent.compact()
            console.print(f"[dim]{msg}[/dim]")
            continue
        if question == "/tools":
            console.print("[cyan]Tools:[/cyan] " + ", ".join(TOOL_MAP.keys()))
            continue
        if question.startswith("/model"):
            parts = question.split(maxsplit=1)
            if len(parts) == 2 and parts[1].strip():
                agent.model = parts[1].strip()
                console.print(f"[green]Đã đổi model sang:[/green] {agent.model}")
            else:
                console.print(f"[dim]Model hiện tại: {agent.model}. Dùng: /model <tên_model>[/dim]")
            continue

        _run_turn(agent, question, auto_approve_ref)


if __name__ == "__main__":
    main()
