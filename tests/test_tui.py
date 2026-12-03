import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from textual.containers import Vertical
from textual.widgets import Input, Markdown, Static

from tui import SubaTUI


class TestSubaTUI(unittest.IsolatedAsyncioTestCase):
    async def test_slash_commands_mode_toggle_and_inline_confirmation(self) -> None:
        def fake_chat(**kwargs):
            if len(kwargs["messages"]) == 2:
                call = SimpleNamespace(
                    function=SimpleNamespace(
                        name="write_file",
                        arguments={"path": "_tui_test.txt", "content": "hi"},
                    )
                )
                return iter([SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[call]))])
            return iter([SimpleNamespace(message=SimpleNamespace(content="All **done**.", tool_calls=None))])

        app = SubaTUI(model="test-model", auto_approve=False, check_updates=False)

        with patch("ollama.chat", side_effect=fake_chat):
            async with app.run_test() as pilot:
                await pilot.pause()

                # Check hero logo, footer mode label, and input
                self.assertIsNotNone(app.query_one("#hero-logo", Static))
                footer_right = app.query_one("#footer-right", Static)
                self.assertEqual(str(footer_right.content), "ask · test-model")

                inp = app.query_one("#prompt-input", Input)
                self.assertFalse(inp.disabled)

                # Test Shift+Tab toggles ask <-> auto
                await pilot.press("shift+tab")
                await pilot.pause()
                self.assertTrue(app.auto_approve)
                self.assertEqual(str(footer_right.content), "auto · test-model")
                await pilot.press("shift+tab")
                await pilot.pause()
                self.assertFalse(app.auto_approve)

                # Test slash hint bar & Tab completion
                inp.value = "/mo"
                await pilot.pause()
                hints = app.query_one("#slash-hints", Static)
                self.assertTrue(hints.has_class("visible"))
                await pilot.press("tab")
                await pilot.pause()
                self.assertEqual(inp.value, "/model ")

                # Test /model command
                inp.value = "/model custom-9b"
                await pilot.press("enter")
                await pilot.pause()
                self.assertEqual(app.agent.model, "custom-9b")
                self.assertEqual(str(footer_right.content), "ask · custom-9b")

                # Test ? help shortcut and /tools command
                inp.value = "?"
                await pilot.press("enter")
                await pilot.pause()
                inp.value = "/tools"
                await pilot.press("enter")
                await pilot.pause()
                sys_msgs = [str(w.content) for w in app.query(".system-msg") if isinstance(w, Static)]
                self.assertTrue(any("Shift+Tab" in m for m in sys_msgs))
                self.assertTrue(any("run_command" in m for m in sys_msgs))

                # Submit user prompt that triggers inline confirmation box (not a modal!)
                inp.value = "create test file"
                await pilot.press("enter")

                confirm_box = app.query_one("#confirm-box", Vertical)
                for _ in range(40):
                    if app._choice_active and confirm_box.has_class("visible"):
                        break
                    await asyncio.sleep(0.05)
                self.assertTrue(app._choice_active)
                self.assertTrue(confirm_box.has_class("visible"))

                # Navigate down twice (Yes -> Always -> No) and press Enter to deny
                await pilot.press("down", "down", "enter")

                for _ in range(40):
                    if not app._busy:
                        break
                    await asyncio.sleep(0.05)
                self.assertFalse(app._busy)
                self.assertFalse(confirm_box.has_class("visible"))

                tool_msgs = [str(w.content) for w in app.query(".tool-msg") if isinstance(w, Static)]
                self.assertTrue(any("write_file" in m and "denied" in m for m in tool_msgs))

                md_widgets = list(app.query(Markdown))
                self.assertGreaterEqual(len(md_widgets), 1)

                # Test /clear command
                inp.value = "/clear"
                await pilot.press("enter")
                await pilot.pause()
                self.assertEqual(len(app.agent.messages), 1)

    async def test_startup_update_prompt_accept_and_skip(self) -> None:
        app = SubaTUI(model="test-model", auto_approve=False, check_updates=True)

        with patch("tui.check_latest_version", return_value="v0.9.0"):
            with patch("tui.run_self_update", return_value=(True, "Updated to v0.9.0")) as mock_upd:
                async with app.run_test() as pilot:
                    confirm_box = app.query_one("#confirm-box", Vertical)
                    for _ in range(40):
                        if app._choice_active and confirm_box.has_class("visible"):
                            break
                        await asyncio.sleep(0.05)
                    self.assertTrue(app._choice_active)
                    title = str(app.query_one("#confirm-title", Static).content)
                    self.assertIn("v0.9.0", title)
                    self.assertNotIn("vv", title)

                    # Accept update via 'y'
                    await pilot.press("y")
                    for _ in range(40):
                        if not app._busy and not app._choice_active:
                            break
                        await asyncio.sleep(0.05)
                    mock_upd.assert_called_once_with(tag="v0.9.0")
                    sys_msgs = [str(w.content) for w in app.query(".system-msg") if isinstance(w, Static)]
                    self.assertTrue(any("Updated to v0.9.0" in m for m in sys_msgs))

    async def test_ctrl_v_image_paste_and_clear(self) -> None:
        seen_images = []

        def fake_chat(**kwargs):
            seen_images.append(kwargs["messages"][1].get("images"))
            return iter([SimpleNamespace(message=SimpleNamespace(content="Nice image!", tool_calls=None))])

        app = SubaTUI(model="vision-model", auto_approve=False, check_updates=False)

        with patch("tui.grab_clipboard", return_value=("image", "/tmp/screen.png")):
            with patch("ollama.chat", side_effect=fake_chat):
                async with app.run_test() as pilot:
                    await pilot.pause()
                    attach = app.query_one("#attach-bar", Static)
                    self.assertFalse(attach.has_class("visible"))

                    # Ctrl+V attaches image, Ctrl+X clears it
                    await pilot.press("ctrl+v")
                    await pilot.pause()
                    self.assertTrue(attach.has_class("visible"))
                    self.assertEqual(app._pending_images, ["/tmp/screen.png"])

                    await pilot.press("ctrl+x")
                    await pilot.pause()
                    self.assertFalse(attach.has_class("visible"))
                    self.assertEqual(app._pending_images, [])

                    # Ctrl+V again then submit prompt
                    await pilot.press("ctrl+v")
                    await pilot.pause()
                    app.query_one("#prompt-input", Input).value = "describe this"
                    await pilot.press("enter")

                    for _ in range(40):
                        if not app._busy:
                            break
                        await asyncio.sleep(0.05)

                    self.assertEqual(seen_images, [["/tmp/screen.png"]])
                    self.assertEqual(app._pending_images, [])

    async def test_live_spinner_during_thinking_and_tool_execution(self) -> None:
        import threading

        gate = threading.Event()

        def fake_chat(**kwargs):
            if len(kwargs["messages"]) == 2:
                call = SimpleNamespace(function=SimpleNamespace(name="add", arguments={"a": 1, "b": 2}))
                return iter([
                    SimpleNamespace(message=SimpleNamespace(content="Checking...", thinking="plan", tool_calls=None)),
                    SimpleNamespace(message=SimpleNamespace(content="", thinking=None, tool_calls=[call])),
                ])
            return iter([SimpleNamespace(message=SimpleNamespace(content="3", thinking=None, tool_calls=None))])

        def slow_run_tool(self_agent, call):
            gate.wait(timeout=2)
            return "3"

        app = SubaTUI(model="test-model", auto_approve=True, check_updates=False)

        with patch("ollama.chat", side_effect=fake_chat):
            with patch("agent.agent.Agent._run_tool", slow_run_tool):
                async with app.run_test() as pilot:
                    await pilot.pause()
                    app.query_one("#prompt-input", Input).value = "calc"
                    await pilot.press("enter")

                    thinking_line = app.query_one("#thinking-line", Static)
                    for _ in range(40):
                        if thinking_line.has_class("visible") and "Running add" in str(thinking_line.content):
                            break
                        await asyncio.sleep(0.05)

                    self.assertTrue(thinking_line.has_class("visible"))
                    self.assertIn("Running add", str(thinking_line.content))
                    gate.set()

                    for _ in range(40):
                        if not app._busy:
                            break
                        await asyncio.sleep(0.05)
                    self.assertFalse(thinking_line.has_class("visible"))


if __name__ == "__main__":
    unittest.main()
