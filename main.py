import argparse
import sys

from rich.console import Console
from rich.live import Live
from rich.markdown import Markdown
from rich.panel import Panel

from agent.agent import Agent
from config import MODEL, VERSION
from tools import MUTATING_TOOLS
from tui import SubaTUI

console = Console()


def _run_one_shot(agent: Agent, prompt_text: str, auto_approve: bool) -> None:
    live: Live | None = None
    status = console.status("[dim]Đang suy nghĩ...[/dim]", spinner="dots")
    status.start()
    buf = ""
    approve_ref = [auto_approve]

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
        if name not in MUTATING_TOOLS or approve_ref[0]:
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
            approve_ref[0] = True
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
    parser.add_argument("-V", "--version", action="version", version=f"suba-agent {VERSION}")
    args = parser.parse_args()

    piped_input = ""
    if not sys.stdin.isatty():
        piped_input = sys.stdin.read().strip()

    one_shot = " ".join(args.prompt).strip()
    if one_shot or piped_input:
        agent = Agent(model=args.model)
        full_prompt = f"{one_shot}\n\n{piped_input}".strip() if piped_input else one_shot
        _run_one_shot(agent, full_prompt, args.yes)
        return

    SubaTUI(model=args.model, auto_approve=args.yes).run()


if __name__ == "__main__":
    main()
