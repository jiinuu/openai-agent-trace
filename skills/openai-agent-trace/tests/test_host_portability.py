"""Verify bundle-relative helpers without using any coding host or API key."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class HostPortabilityTests(unittest.TestCase):
    def test_helpers_work_from_host_specific_paths_outside_current_directory(self):
        source = Path(__file__).resolve().parents[1]
        for hostpath in (".claude/skills", ".agents/skills", ".codex/skills"):
            with self.subTest(host=hostpath), tempfile.TemporaryDirectory() as temp:
                project = Path(temp)
                bundle = project / hostpath / "openai-agent-trace"
                shutil.copytree(source, bundle, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
                result = subprocess.run([sys.executable, str(bundle / "scripts/trace_artifacts.py"),
                    "response-report", str(bundle / "assets/synthetic_response.json")],
                    cwd=project, capture_output=True, text=True, encoding="utf-8", timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(result.stdout.strip())
                probe = "import sys,json;sys.path.insert(0,sys.argv[1]);from responses_logging import configure_response_logging;print(json.dumps(configure_response_logging({'store':False,'reasoning':{'effort':'low'}})))"
                result = subprocess.run([sys.executable, "-c", probe, str(bundle / "scripts")],
                    cwd=project, capture_output=True, text=True, encoding="utf-8", timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                request = json.loads(result.stdout)
                self.assertTrue(request["store"])
                self.assertEqual(request["reasoning"]["summary"], "auto")


if __name__ == "__main__":
    unittest.main()
