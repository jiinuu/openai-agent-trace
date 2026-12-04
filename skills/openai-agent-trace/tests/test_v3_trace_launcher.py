import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest

from scripts.boundary_trace import audit_boundary
from scripts.execution_trace import audit_execution
from scripts.task_input_trace import attest, InputContractError
from scripts.v3_trace_launcher import attach_cli, manifest_from_git, canonical_git_sources


class LauncherTests(unittest.TestCase):
    def test_git_manifest_excludes_unrelated_files_and_detects_changed_code(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("science_agent_v3/cli.py", "science_agent_v2/runner.py",
                         "science_agent_v2/sandbox.py", "kamp_rq2/Dockerfile", ".env"):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("synthetic\n", encoding="utf-8")
            def git(*args):
                return subprocess.check_output(["git", *args], cwd=root, stderr=subprocess.DEVNULL).decode().strip()
            git("init")
            git("add", "science_agent_v3", "science_agent_v2", "kamp_rq2")
            git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                "commit", "-m", "synthetic fixture")
            commit = git("rev-parse", "HEAD")
            manifest = manifest_from_git(root, commit=commit)
            self.assertNotIn(".env", {f["path"] for f in manifest["files"]})
            target = root / "manifest.json"
            target.write_text(json.dumps(manifest), encoding="utf-8")
            selected = {v["path"]: (root / v["path"]).read_bytes() for v in manifest["files"]}
            self.assertEqual(attest(target, commit, canonical_git_sources(manifest, selected))["status"],
                             "matched_supplied_manifest")
            path = "science_agent_v3/cli.py"
            (root / path).write_text("changed\n", encoding="utf-8")
            with self.assertRaises(InputContractError):
                attest(target, commit, canonical_git_sources(manifest, {path: (root / path).read_bytes()}))

    def test_crlf_is_only_accepted_for_matching_local_git_blobs(self):
        from scripts.task_input_trace import blob
        expected = b"print(1)\n"
        source = {"origin": "local_git_object_database", "files": [{"path": "a.py", "git_blob_sha": blob(expected)}]}
        self.assertEqual(canonical_git_sources(source, {"a.py": b"print(1)\r\n"})["a.py"], expected)
        changed = b"print(2)\r\n"
        self.assertEqual(canonical_git_sources(source, {"a.py": changed})["a.py"], changed)
        self.assertEqual(canonical_git_sources({}, {"a.py": b"print(1)\r\n"})["a.py"], b"print(1)\r\n")

    def test_model_and_workspace_are_correlated_without_changing_return(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            returned, calls = {"status": "same object"}, []
            class Workspace:
                def __enter__(self): return self
                def __exit__(self, *exc): return False
                def tool(self, name, args, *, timeout): return {"status": "ok", "stdout": "synthetic"}
            def original(**kwargs):
                output = kwargs["output"]
                output.mkdir()
                (output / "run_manifest.json").write_text('{"run_id":"fixture"}', encoding="utf-8")
                (output / "events.jsonl").write_text("", encoding="utf-8")
                with kwargs["workspace_factory"]() as workspace:
                    kwargs["transport"]({"input": "synthetic"}, 7)
                    workspace.tool("read_file", {"path": "/input/data.csv"}, timeout=11)
                return returned
            def transport(payload, timeout):
                calls.append((payload, timeout))
                return {"id": "fixture_response", "output": [{"type": "function_call", "call_id": "tool_1"}]}
            module = SimpleNamespace(run_episode=original)
            attach_cli(module, root / "observer")
            self.assertIs(module.run_episode(output=root / "run", transport=transport,
                                            workspace_factory=Workspace), returned)
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][1], 7)
            self.assertEqual(audit_boundary(root / "observer")["status"], "verified")
            self.assertEqual(audit_execution(root / "observer-execution", {"fixture:1"})["status"], "verified")
            bundle = json.loads((root / "observer.bundle.json").read_text(encoding="utf-8"))
            self.assertEqual(bundle["run_id"], "fixture")
            self.assertNotIn("\\", bundle["harness_events"])
            self.assertTrue((root / bundle["execution_events"]).is_file())

    def test_live_diagnostic_needs_explicit_opt_in_before_reading_env(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "new-output"
            helper = Path(__file__).resolve().parents[1] / "scripts/live_v3_trace_smoke.py"
            result = subprocess.run([sys.executable, "-X", "utf8", str(helper),
                                     "--v3-root", "missing", "--source-manifest", "missing",
                                     "--env-file", "missing", "--out", str(out)],
                                    capture_output=True, text=True, encoding="utf-8", timeout=10)
            self.assertEqual(result.returncode, 2)
            self.assertIn("--allow-live", result.stderr)
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
