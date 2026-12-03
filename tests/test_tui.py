import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from textual.widgets import Input, Markdown, Static

from tui import ConfirmToolScreen, SubaTUI


class TestSubaTUI(unittest.IsolatedAsyncioTestCase):
    async def test_slash_commands_and_chat_with_tool_confirmation(self) -> None:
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

        app = SubaTUI(model="test-model", auto_approve=False)

        with patch("ollama.chat", side_effect=fake_chat):
            async with app.run_test() as pilot:
                await pilot.pause()

                # Check initial widgets
                inp = app.query_one("#prompt-input", Input)
                self.assertFalse(inp.disabled)

                # Test /model command
                inp.value = "/model custom-9b"
                await pilot.press("enter")
                await pilot.pause()
                self.assertEqual(app.agent.model, "custom-9b")

                # Test /tools command
                inp.value = "/tools"
                await pilot.press("enter")
                await pilot.pause()
                sys_msgs = [str(w.content) for w in app.query(".system-msg") if isinstance(w, Static)]
                self.assertTrue(any("run_command" in m for m in sys_msgs))

                # Submit user prompt that triggers ConfirmToolScreen
                inp.value = "create test file"
                await pilot.press("enter")

                # Wait until ConfirmToolScreen appears
                for _ in range(40):
                    if isinstance(app.screen, ConfirmToolScreen):
                        break
                    await asyncio.sleep(0.05)
                self.assertIsInstance(app.screen, ConfirmToolScreen)

                # Deny the tool via 'n' key so no file is written
                await pilot.press("n")

                # Wait for worker completion
                for _ in range(40):
                    if not app._busy:
                        break
                    await asyncio.sleep(0.05)
                self.assertFalse(app._busy)

                tool_msgs = [str(w.content) for w in app.query(".tool-msg") if isinstance(w, Static)]
                self.assertTrue(any("write_file" in m and "denied" in m for m in tool_msgs))

                md_widgets = list(app.query(Markdown))
                self.assertGreaterEqual(len(md_widgets), 1)

                # Test /clear command
                inp.value = "/clear"
                await pilot.press("enter")
                await pilot.pause()
                self.assertEqual(len(app.agent.messages), 1)


if __name__ == "__main__":
    unittest.main()
