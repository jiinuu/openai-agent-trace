import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from scripts.execution_trace import ExecutionObserver, ObservedWorkspace, audit_execution


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name) / "execution"
        self.model = SimpleNamespace(run_id="fixture", last_call_id="fixture:1", last_tool_call_id="call_1")

    def observer(self, **kwargs):
        return ExecutionObserver(self.directory, self.model, **kwargs)

    def test_exact_code_arguments_results_and_single_execution(self):
        code, returned, calls = 'print("hi")\n', {"status": "ok", "stdout": "hi\n", "stderr": "", "exit_code": 0}, []
        def source(*args):
            return {"status": "captured", "code": code, "sha256": hashlib.sha256(code.encode()).hexdigest()}
        observer = self.observer(source_reader=source)
        def execute():
            calls.append(1)
            return returned
        self.assertIs(observer.observe("workspace_tool", execute, {"path": "run.py"},
                                       tool_name="execute_python"), returned)
        observer.close()
        self.assertEqual(calls, [1])
        result = audit_execution(self.directory, {"fixture:1"})
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["python_sources"], 1)

    def test_original_exception_identity_and_no_retry(self):
        observer = self.observer(source_reader=lambda *a: None)
        error, calls = RuntimeError("synthetic"), []
        def fail():
            calls.append(1)
            raise error
        with self.assertRaises(RuntimeError) as raised:
            observer.observe("workspace_tool", fail, {}, tool_name="read_file")
        observer.close()
        self.assertIs(raised.exception, error)
        self.assertEqual(calls, [1])
        self.assertEqual(audit_execution(self.directory)["tool_errors"], 1)

    def test_capture_failure_preserves_original_result(self):
        observer = self.observer(source_reader=lambda *a: None)
        returned = {"status": "ok"}
        with patch("scripts.execution_trace.TraceLog.body", side_effect=OSError("synthetic")):
            self.assertIs(observer.observe("workspace_tool", lambda: returned, {}, tool_name="read_file"), returned)
        observer.close()
        self.assertEqual(audit_execution(self.directory)["status"], "degraded")

    def test_workspace_context_and_snapshot_bytes_are_preserved(self):
        class Workspace:
            def __enter__(self): return self
            def __exit__(self, *exc): return False
            def snapshot(self, files): return {"run.py": b"print(1)\n"}
        observer = self.observer()
        with ObservedWorkspace(Workspace(), observer) as proxy:
            self.assertEqual(proxy.snapshot(["run.py"]), {"run.py": b"print(1)\n"})
        observer.close()
        self.assertEqual(audit_execution(self.directory)["status"], "verified")

    def test_changed_code_and_missing_model_join_are_detected(self):
        observer = self.observer(source_reader=lambda *a: {"status": "captured", "code": "print(1)", "sha256": "wrong"})
        observer.observe("workspace_tool", lambda: {"status": "ok"}, {}, tool_name="execute_python")
        observer.close()
        issues = audit_execution(self.directory, {"different:1"})["issues"]
        self.assertIn("missing_or_changed_execution_code", issues)
        self.assertIn("unknown_model_call", issues)

    def test_tool_timeout_value_is_not_changed(self):
        class Workspace:
            def tool(self, name, args, *, timeout):
                self.received = (name, args, timeout)
                return {"status": "error", "exit_code": 1}
        workspace = Workspace()
        observer = self.observer(source_reader=lambda *a: None)
        proxy = ObservedWorkspace(workspace, observer)
        args = {"path": "run.py", "args": []}
        proxy.tool("execute_python", args, timeout=13)
        observer.close()
        self.assertEqual(workspace.received, ("execute_python", args, 13))

    def test_credential_redaction_is_not_reported_as_corrupt_code(self):
        code = 'key = "sk-proj-' + 'x' * 32 + '"\n'
        observer = self.observer(source_reader=lambda *a: {"status": "captured", "code": code,
                                                           "sha256": hashlib.sha256(code.encode()).hexdigest()})
        observer.observe("workspace_tool", lambda: {"status": "ok"}, {}, tool_name="execute_python")
        observer.close()
        self.assertEqual(audit_execution(self.directory)["status"], "verified")
        saved = (self.directory / "bodies.jsonl").read_text(encoding="utf-8")
        self.assertNotIn("sk-proj-" + "x" * 32, saved)
        self.assertIn("REDACTED_CREDENTIAL", saved)


if __name__ == "__main__":
    unittest.main()
