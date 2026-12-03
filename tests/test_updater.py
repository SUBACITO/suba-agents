import subprocess
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import updater


class TestUpdater(unittest.TestCase):
    def test_parse_and_pick_latest_tag(self) -> None:
        self.assertEqual(updater.parse_version("0.1.0"), (0, 1, 0))
        self.assertEqual(updater.parse_version("v1.2.10"), (1, 2, 10))
        self.assertTrue(updater.is_version_tag("v0.2.0"))
        self.assertFalse(updater.is_version_tag("beta-test"))

        tags = [
            {"name": "experimental"},
            {"name": "v0.1.0"},
            {"name": "v0.2.0"},
            {"name": "v0.1.9"},
        ]
        self.assertEqual(updater.pick_latest_tag(tags, "0.1.0"), "v0.2.0")
        self.assertIsNone(updater.pick_latest_tag(tags, "0.2.0"))

    def test_check_latest_version_tags_and_offline(self) -> None:
        newer_resp = SimpleNamespace(
            json=lambda: [{"name": "v0.1.0"}, {"name": "v0.2.0"}],
            raise_for_status=lambda: None,
        )
        with patch("updater.httpx.get", return_value=newer_resp):
            self.assertEqual(updater.check_latest_version("0.1.0"), "v0.2.0")

        same_resp = SimpleNamespace(
            json=lambda: [{"name": "v0.1.0"}],
            raise_for_status=lambda: None,
        )
        with patch("updater.httpx.get", return_value=same_resp):
            self.assertIsNone(updater.check_latest_version("0.1.0"))

        with patch("updater.httpx.get", side_effect=OSError("offline")):
            self.assertIsNone(updater.check_latest_version("0.1.0"))

    def test_run_self_update_with_tag_and_failure(self) -> None:
        ok_proc = subprocess.CompletedProcess(["uv"], 0, stdout="Installed", stderr="")
        with patch("updater.shutil.which", side_effect=lambda name: "/usr/bin/uv" if name == "uv" else None):
            with patch("updater.subprocess.run", return_value=ok_proc) as mock_run:
                ok, msg = updater.run_self_update(tag="v0.2.0")
        self.assertTrue(ok)
        self.assertIn("v0.2.0", msg)
        called_cmd = mock_run.call_args[0][0]
        self.assertIn(f"git+{updater.REPO_URL}@v0.2.0", called_cmd)

        fail_proc = subprocess.CompletedProcess(["pip"], 1, stdout="", stderr="network error")
        with patch("updater.shutil.which", return_value=None):
            with patch("updater.subprocess.run", return_value=fail_proc):
                ok, msg = updater.run_self_update()
        self.assertFalse(ok)
        self.assertIn("network error", msg)


if __name__ == "__main__":
    unittest.main()
