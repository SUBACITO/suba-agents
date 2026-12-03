import subprocess
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import updater


class TestUpdater(unittest.TestCase):
    def test_parse_and_extract_version(self) -> None:
        self.assertEqual(updater.parse_version("0.1.0"), (0, 1, 0))
        self.assertEqual(updater.parse_version("v1.2.10"), (1, 2, 10))
        self.assertTrue(updater.parse_version("0.2.0") > updater.parse_version("0.1.9"))

        toml = '[project]\nname = "suba-agent"\nversion = "0.2.1"\n'
        self.assertEqual(updater.extract_version_from_toml(toml), "0.2.1")

    def test_check_latest_version_newer_same_and_offline(self) -> None:
        newer_resp = SimpleNamespace(
            text='[project]\nversion = "0.2.0"\n',
            raise_for_status=lambda: None,
        )
        with patch("updater.httpx.get", return_value=newer_resp):
            self.assertEqual(updater.check_latest_version("0.1.0"), "0.2.0")

        same_resp = SimpleNamespace(
            text='[project]\nversion = "0.1.0"\n',
            raise_for_status=lambda: None,
        )
        with patch("updater.httpx.get", return_value=same_resp):
            self.assertIsNone(updater.check_latest_version("0.1.0"))

        with patch("updater.httpx.get", side_effect=OSError("offline")):
            self.assertIsNone(updater.check_latest_version("0.1.0"))

    def test_run_self_update_success_and_failure(self) -> None:
        ok_proc = subprocess.CompletedProcess(["uv"], 0, stdout="Installed", stderr="")
        with patch("updater.shutil.which", side_effect=lambda name: "/usr/bin/uv" if name == "uv" else None):
            with patch("updater.subprocess.run", return_value=ok_proc):
                ok, msg = updater.run_self_update()
        self.assertTrue(ok)
        self.assertIn("Updated via", msg)

        fail_proc = subprocess.CompletedProcess(["uv"], 1, stdout="", stderr="network error")
        with patch("updater.shutil.which", return_value=None):
            with patch("updater.subprocess.run", return_value=fail_proc):
                ok, msg = updater.run_self_update()
        self.assertFalse(ok)
        self.assertIn("network error", msg)


if __name__ == "__main__":
    unittest.main()
