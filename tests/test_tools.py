import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from agent.agent import Agent
from tools import TOOL_MAP, files, math_tools, time_tools


class TestFileTools(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name).resolve()
        self.patcher = patch.object(files, "WORKSPACE", self.tmp_path)
        self.patcher.start()

    def tearDown(self) -> None:
        self.patcher.stop()
        self.tmp.cleanup()

    def test_write_read_edit_search_rename_delete(self) -> None:
        res = files.write_file("sub/hello.txt", "line1\nline2\nline3")
        self.assertIn("Wrote", res)

        listed = files.list_files()
        self.assertEqual(listed, "sub/hello.txt")

        read_out = files.read_file("sub/hello.txt", 1, 2)
        self.assertIn("1: line1", read_out)
        self.assertIn("2: line2", read_out)
        self.assertIn("1 more lines", read_out)

        edit_out = files.edit_file("sub/hello.txt", "line2", "updated_line2")
        self.assertEqual(edit_out, "Edited sub/hello.txt.")
        self.assertIn("updated_line2", files.read_file("sub/hello.txt"))

        search_out = files.search_in_files("UPDATED_LINE2")
        self.assertIn("sub/hello.txt:2: updated_line2", search_out)

        rename_out = files.rename_file("sub/hello.txt", "sub/renamed.txt")
        self.assertEqual(rename_out, "Renamed sub/hello.txt to sub/renamed.txt.")

        del_out = files.delete_file("sub/renamed.txt")
        self.assertEqual(del_out, "Deleted sub/renamed.txt.")
        self.assertEqual(files.list_files(), "(empty)")

    def test_path_traversal_blocked(self) -> None:
        err = files.read_file("../../etc/passwd")
        self.assertIn("outside the workspace", err)


class TestBasicToolsAndAgent(unittest.TestCase):
    def test_math_and_time_tools(self) -> None:
        self.assertEqual(math_tools.add(2, 3), 5)
        now = time_tools.get_current_time()
        self.assertRegex(now, r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")

    def test_run_command_tool(self) -> None:
        out = TOOL_MAP["run_command"]("echo test_ok")
        self.assertEqual(out.strip(), "test_ok")

    def test_agent_streaming_tool_denial_and_compact(self) -> None:
        def fake_chat(**kwargs):
            if len(kwargs["messages"]) == 2:
                call = SimpleNamespace(
                    function=SimpleNamespace(
                        name="write_file",
                        arguments={"path": "nope.txt", "content": "x"},
                    )
                )
                return iter([SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[call]))])
            return iter([SimpleNamespace(message=SimpleNamespace(content="Done safely.", tool_calls=None))])

        tokens: list[str] = []
        tools_called: list[tuple[str, str]] = []
        with patch("ollama.chat", side_effect=fake_chat):
            agent = Agent()
            reply = agent.run(
                "write file",
                on_token=tokens.append,
                on_tool=lambda n, _a, r: tools_called.append((n, r)),
                confirm_tool=lambda _n, _a: False,
            )

        self.assertEqual(reply, "Done safely.")
        self.assertEqual("".join(tokens), "Done safely.")
        self.assertEqual(tools_called, [("write_file", "Error: user denied permission to run this tool.")])

        # Test compaction when there are enough turns
        agent.messages = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "u1"},
            {"role": "assistant", "content": "a1"},
            {"role": "user", "content": "u2"},
            {"role": "assistant", "content": "a2"},
            {"role": "user", "content": "u3"},
            {"role": "assistant", "content": "a3"},
        ]
        with patch("ollama.chat", return_value=SimpleNamespace(message=SimpleNamespace(content="summary text"))):
            msg = agent.compact()
        self.assertIn("Đã nén", msg)
        self.assertIn("summary text", agent.messages[1]["content"])

    def test_agent_loop_guard_and_images(self) -> None:
        calls_seen = []

        def infinite_loop_chat(**kwargs):
            calls_seen.append("tools" in kwargs)
            if "tools" in kwargs:
                call = SimpleNamespace(function=SimpleNamespace(name="add", arguments={"a": 1, "b": 2}))
                return iter([SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[call]))])
            return iter([SimpleNamespace(message=SimpleNamespace(content="Summary after loop.", tool_calls=None))])

        with patch("ollama.chat", side_effect=infinite_loop_chat):
            agent = Agent()
            out = agent.run("loop", images=["/tmp/pic.png"])

        self.assertEqual(out, "Summary after loop.")
        self.assertEqual(agent.messages[1]["images"], ["/tmp/pic.png"])
        # 4 tool turns + 1 final no-tools summary turn = 5 calls (instead of 40)
        self.assertEqual(calls_seen, [True, True, True, True, False])

    def test_agent_thinking_and_tool_start_callbacks(self) -> None:
        events = []

        def fake_chat(**kwargs):
            if len(kwargs["messages"]) == 2:
                call = SimpleNamespace(function=SimpleNamespace(name="add", arguments={"a": 2, "b": 4}))
                return iter([
                    SimpleNamespace(message=SimpleNamespace(content="", thinking="hmm", tool_calls=None)),
                    SimpleNamespace(message=SimpleNamespace(content="", thinking=None, tool_calls=[call])),
                ])
            return iter([SimpleNamespace(message=SimpleNamespace(content="6", thinking=None, tool_calls=None))])

        with patch("ollama.chat", side_effect=fake_chat):
            out = Agent().run(
                "2+4",
                on_thinking=lambda t: events.append(("thinking", t)),
                on_tool_start=lambda n, a: events.append(("tool_start", n)),
                on_tool=lambda n, a, r: events.append(("tool_done", n, r)),
                on_token=lambda tok: events.append(("token", tok)),
            )

        self.assertEqual(out, "6")
        self.assertEqual(
            events,
            [("thinking", "hmm"), ("tool_start", "add"), ("tool_done", "add", "6"), ("token", "6")],
        )


if __name__ == "__main__":
    unittest.main()
