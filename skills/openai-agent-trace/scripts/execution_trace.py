"""Observe a synchronous workspace without changing its results or retries.

Docker Python source is read before execution by one additional, read-only
docker exec. That capture has overhead; it is not a second agent tool action.
Raw arguments, source and results remain in private local files.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path
import shlex
import subprocess
import sys
import time

if __package__:
    from .trace_runtime import TraceLog
    from .boundary_trace import SECRET
else:
    from trace_runtime import TraceLog
    from boundary_trace import SECRET


SOURCE_READER = r'''
import hashlib, json, sys
from pathlib import Path, PurePosixPath
request = json.load(sys.stdin)
raw_path = request['path']
p = PurePosixPath(raw_path)
if '..' in p.parts or '\\' in raw_path:
    raise ValueError('unsafe source path')
path = Path(p) if p.is_absolute() else Path('/work') / p
path = path.resolve()
if not path.is_relative_to('/work') or path.suffix != '.py':
    raise ValueError('source must be a saved /work Python file')
if path.stat().st_size > request['cap']:
    raise ValueError('source exceeds capture limit')
data = path.read_bytes()
print(json.dumps({'code': data.decode('utf-8'),
                  'sha256': hashlib.sha256(data).hexdigest()}))
'''


def docker_source(workspace, name, args):
    path = args.get("path") if name == "execute_python" else None
    if name == "execute_shell":
        command = shlex.split(args.get("command", ""))
        if len(command) > 1 and command[0] in {"python", "python3"}:
            path = command[1]
    if path is None:
        return None
    container = getattr(workspace, "container", None)
    if not container:
        return {"status": "unavailable", "reason": "no_docker_container"}
    request = {"path": path, "cap": workspace.limits.get("max_file_bytes", 524288)}
    result = subprocess.run(["docker", "exec", "-i", container, "python", "-c", SOURCE_READER],
                            input=json.dumps(request).encode(), capture_output=True, timeout=5)
    if result.returncode:
        return {"status": "unavailable", "reason": "source_read_failed"}
    return {"status": "captured", **json.loads(result.stdout)}


def json_value(value):
    def convert(obj):
        if isinstance(obj, bytes):
            return {"encoding": "base64", "value": base64.b64encode(obj).decode("ascii")}
        raise TypeError("unsupported workspace result")
    return json.dumps(value, ensure_ascii=False, allow_nan=False, default=convert)


class ExecutionObserver:
    def __init__(self, directory, model_observer, *, source_reader=docker_source):
        self.directory = Path(directory)
        self.model = model_observer
        self.source_reader = source_reader
        self.trace = None
        self.closed = False
        self.failed = 0
        self.started = self.completed = 0

    def _guard(self, function):
        try:
            return function()
        except Exception:
            self.failed += 1
            if self.failed == 1:
                print("Execution trace degraded; original operation continues.", file=sys.stderr)
            return None

    def _ensure(self):
        if self.trace is None:
            run_id = self.model.run_id
            if run_id is None:
                run_id = json.loads(self.model.run_manifest.read_text(encoding="utf-8"))["run_id"]
            self.directory.mkdir(parents=True, exist_ok=False)
            self.trace = TraceLog(self.directory / "events.jsonl", run_id,
                                  run_id + "-execution", "existing-runner-workspace")

    def _health(self):
        if self.trace is not None:
            data = {"schema": "trace-execution/1", "run_id": self.trace.run_id,
                    "closed": self.closed, "status": "degraded" if self.failed or self.trace.failed_writes else "ok",
                    "counts": {"started": self.started, "completed": self.completed,
                               "write_errors": self.failed + self.trace.failed_writes}}
            path = self.directory / "health.tmp"
            path.write_text(json_value(data), encoding="utf-8")
            path.replace(self.directory / "health.json")

    def observe(self, operation, function, args=None, *, workspace=None, tool_name=None):
        event = None
        source = None
        capture_started = time.perf_counter_ns()
        def begin():
            nonlocal event, source
            self._ensure()
            self.started += 1
            event = self.trace.emit("span_start", operation=operation, tool_name=tool_name,
                                    call_id=self.model.last_call_id if tool_name else None,
                                    provider_tool_call_id=self.model.last_tool_call_id if tool_name else None)
            self.trace.body(event, arguments=json_value(args))
            if tool_name:
                source = self.source_reader(workspace, tool_name, args)
                if source and source.get("status") == "captured":
                    source = dict(source)
                    original_code = source["code"]
                    source["code"] = SECRET.sub("[REDACTED_CREDENTIAL]", original_code)
                    source["redacted"] = source["code"] != original_code
                    source["recorded_sha256"] = hashlib.sha256(source["code"].encode()).hexdigest()
                    self.trace.body(event, code=source["code"])
        self._guard(begin)
        capture_ns = time.perf_counter_ns() - capture_started
        start = time.perf_counter_ns()
        result, original_error = None, None
        try:
            result = function()
            return result
        except BaseException as error:
            original_error = error
            raise
        finally:
            elapsed = time.perf_counter_ns() - start
            def finish():
                if self.trace is None:
                    return
                if original_error is None:
                    recorded = {"entered": True, "workspace_type": type(result).__name__} if operation == "workspace_start" else result
                    self.trace.body(event, result=json_value(recorded))
                status = ("error" if original_error else
                          result.get("status", "ok") if isinstance(result, dict) else "ok")
                self.completed += 1
                self.trace.emit("span_end", span_id=event, operation=operation, tool_name=tool_name,
                                call_id=self.model.last_call_id if tool_name else None,
                                provider_tool_call_id=self.model.last_tool_call_id if tool_name else None,
                                status=status, error_type=type(original_error).__name__ if original_error else None,
                                execution_ns=elapsed, capture_ns=capture_ns,
                                code_capture_status=source.get("status") if source else "not_applicable",
                                code_sha256=source.get("sha256") if source else None,
                                recorded_code_sha256=source.get("recorded_sha256") if source else None,
                                code_redacted=source.get("redacted") if source else None)
                self._health()
            self._guard(finish)

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.trace:
            self._guard(lambda: self.trace.finish("closed"))
        self._guard(self._health)


class ObservedWorkspace:
    def __init__(self, manager, observer):
        self.manager = self.workspace = manager
        self.observer = observer

    def __enter__(self):
        self.workspace = self.observer.observe("workspace_start", self.manager.__enter__)
        return self

    def __exit__(self, *exc):
        return self.observer.observe("workspace_exit", lambda: self.manager.__exit__(*exc))

    def __getattr__(self, name):
        return getattr(self.workspace, name)

    def tool(self, name, args, *, timeout):
        return self.observer.observe("workspace_tool", lambda: self.workspace.tool(name, args, timeout=timeout),
                                     args, workspace=self.workspace, tool_name=name)

    def snapshot(self, files):
        return self.observer.observe("workspace_snapshot", lambda: self.workspace.snapshot(files), {"files": files})

    def reset(self):
        return self.observer.observe("workspace_reset", self.workspace.reset)


def workspace_factory(original, observer):
    def create(*args, **kwargs):
        return ObservedWorkspace(original(*args, **kwargs), observer)
    return create


def audit_execution(directory, model_calls=None):
    directory = Path(directory)
    issues, parts = [], {}
    try:
        health = json.loads((directory / "health.json").read_text(encoding="utf-8"))
        rows = [json.loads(line) for line in (directory / "events.jsonl").read_text(encoding="utf-8").splitlines()]
        for line in (directory / "bodies.jsonl").read_text(encoding="utf-8").splitlines():
            body = json.loads(line)
            parts.setdefault(body["event_id"], {}).update({k: v["text"] for k, v in body["parts"].items()})
    except (OSError, ValueError, KeyError, TypeError):
        return {"status": "degraded", "issues": ["missing_or_invalid_execution_files"]}
    if health.get("status") != "ok" or not health.get("closed"):
        issues.append("execution_collector_not_closed_or_degraded")
    starts = {r["event_id"]: r for r in rows if r["kind"] == "span_start"}
    ends = [r for r in rows if r["kind"] == "span_end"]
    if len(starts) != len(ends) or len(ends) != health.get("counts", {}).get("completed"):
        issues.append("unpaired_execution")
    if {r.get("span_id") for r in ends} != set(starts):
        issues.append("unpaired_execution_parent")
    if len({r["event_id"] for r in rows}) != len(rows):
        issues.append("duplicate_execution_event")
    if any(r.get("run_id") != health.get("run_id") for r in rows):
        issues.append("foreign_execution_run")
    for end in ends:
        start = starts.get(end.get("span_id"))
        body = parts.get(end.get("span_id"), {})
        if not start or start.get("call_id") != end.get("call_id") or "arguments" not in body:
            issues.append("missing_execution_parent_or_arguments")
        if not end.get("error_type") and "result" not in body:
            issues.append("missing_execution_result")
        if model_calls is not None and end.get("call_id") and end["call_id"] not in model_calls:
            issues.append("unknown_model_call")
        if end.get("code_capture_status") == "captured":
            actual = hashlib.sha256(body.get("code", "").encode()).hexdigest()
            recorded = end.get("recorded_code_sha256") or end.get("code_sha256")
            if actual != recorded or (not end.get("code_redacted") and actual != end.get("code_sha256")):
                issues.append("missing_or_changed_execution_code")
    tools = [r for r in ends if r.get("tool_name")]
    return {"status": "verified" if not issues else "degraded", "issues": sorted(set(issues)),
            "run_id": health.get("run_id"), "operations": len(ends), "tool_operations": len(tools),
            "python_sources": sum(r.get("code_capture_status") == "captured" for r in tools),
            "tool_errors": sum(r.get("status") == "error" for r in tools),
            "raw_bodies": "private_local_only"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace-dir", type=Path, required=True)
    args = parser.parse_args()
    result = audit_execution(args.trace_dir)
    print(json_value(result))
    return int(result["status"] != "verified")


if __name__ == "__main__":
    raise SystemExit(main())
