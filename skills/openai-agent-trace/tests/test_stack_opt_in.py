from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts.trace_stack import start, watch


class StackOptInTests(unittest.TestCase):
    def test_background_start_is_blocked_before_spawning(self):
        with patch("scripts.trace_stack.spawn") as spawn:
            result = start({}, Path("unused"))
        self.assertEqual(result["status"], "blocked")
        spawn.assert_not_called()

    def test_watcher_cannot_bind_a_socket_without_opt_in(self):
        with patch("scripts.trace_stack.ThreadingHTTPServer") as server:
            with self.assertRaises(ValueError):
                watch({})
        server.assert_not_called()

    def test_init_preserves_ignore_unless_protection_is_requested(self):
        helper = Path(__file__).resolve().parents[1] / "scripts/trace_stack.py"
        for protect in (False, True):
            with self.subTest(protect=protect), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                ignore = root / ".gitignore"
                ignore.write_bytes(b"existing/\n")
                config = root / ".agent-trace/config.json"
                command = [sys.executable, "-X", "utf8", str(helper), "init", "--workspace", str(root),
                           "--config", str(config)]
                if protect:
                    command.append("--protect-gitignore")
                result = subprocess.run(command, capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(json.loads(config.read_text(encoding="utf-8"))["openai_metadata"])
                if protect:
                    self.assertIn("/.agent-trace/", ignore.read_text(encoding="utf-8"))
                else:
                    self.assertEqual(ignore.read_bytes(), b"existing/\n")

    def test_start_cli_needs_flag_before_loading_a_profile(self):
        helper = Path(__file__).resolve().parents[1] / "scripts/trace_stack.py"
        result = subprocess.run([sys.executable, "-X", "utf8", str(helper), "start",
                                 "--config", "nonexistent-profile.json"],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertIn("--allow-background-services", result.stderr)


if __name__ == "__main__":
    unittest.main()
