"""Observe a synchronous existing transport(payload, timeout) exactly once.

No provider client, retry, tool execution, storage setting or prompt is added.
Private JSON bodies are content-addressed; events contain references only.
"""
from __future__ import annotations

from collections import Counter
import hashlib
import argparse
import json
from pathlib import Path
import re
import sys
import threading
import time

if __package__:
    from .trace_runtime import TraceLog
    from .stream_deltas import audit_deltas, describe
else:
    from trace_runtime import TraceLog
    from stream_deltas import audit_deltas, describe

VERSION = "0.2.0"
SECRET = re.compile(r"\b(?:sk-(?:proj-|svcacct-|admin-)?|ghp_|github_pat_|vcp_)[\w-]{16,}")


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


class ObservedTransport:
    """One observer directory per run. Thread-safe within this process.

    For V3, obtain its real run ID lazily from run_manifest.json. The sequential
    call number then matches the reviewed runner's request_id. Verify that join
    afterwards; this is not a generic guarantee for an arbitrary runner.
    """
    def __init__(self, transport, directory, *, run_id=None, run_manifest=None, enabled=True):
        self.transport, self.directory = transport, Path(directory)
        self.run_id, self.run_manifest = run_id, Path(run_manifest) if run_manifest else None
        self.enabled = enabled
        self.lock = threading.RLock()
        self.trace = None
        self.unavailable = False
        self.closed = False
        self.known_blobs = set()
        self.tool_call_origins = {}
        self.last_call_id = None
        self.last_tool_call_id = None
        self.source_sha256 = {}
        self.counts = Counter(started=0, completed=0, transport_errors=0, write_errors=0,
                              observer_ns=0, transport_ns=0, new_body_bytes=0, reused_blobs=0)

    def _open(self):
        if self.trace is not None or self.unavailable:
            return
        if self.run_id is None:
            self.run_id = json.loads(self.run_manifest.read_text(encoding="utf-8"))["run_id"]
        if not isinstance(self.run_id, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", self.run_id):
            raise ValueError("invalid_run_id")
        self.directory.mkdir(parents=True, exist_ok=False)
        (self.directory / "blobs").mkdir()
        self.trace = TraceLog(self.directory / "events.jsonl", self.run_id,
                              self.run_id + "-boundary", "existing-runner-transport")
        for path in (Path(__file__), Path(sys.modules[TraceLog.__module__].__file__)):
            self.source_sha256[path.name] = sha(path.read_bytes())

    def _guard(self, function):
        before = time.perf_counter_ns()
        with self.lock:
            try:
                return function()
            except Exception:
                self.counts["write_errors"] += 1
                if self.counts["write_errors"] == 1:
                    print("Trace boundary capture degraded; original execution continues.", file=sys.stderr, flush=True)
                return None
            finally:
                self.counts["observer_ns"] += time.perf_counter_ns() - before

    def _blob(self, value):
        original = encoded(value)
        safe = SECRET.sub("[REDACTED_CREDENTIAL]", original.decode()).encode()
        key = sha(safe)
        if key not in self.known_blobs:
            with (self.directory / "blobs" / (key + ".json")).open("xb") as stream:
                stream.write(safe)
            self.known_blobs.add(key)
            self.counts["new_body_bytes"] += len(safe)
        else:
            self.counts["reused_blobs"] += 1
        return {"body_ref": "blobs/" + key + ".json", "body_sha256": key,
                "body_bytes": len(safe), "redacted": safe != original}

    def _emit(self, kind, **values):
        result = self.trace.emit(kind, **values)
        if result is None:
            self.counts["write_errors"] += 1
        return result

    def _health(self):
        if self.trace is None:
            return
        value = {"schema": "trace-boundary/1", "adapter_version": VERSION, "run_id": self.run_id,
                 "observer_source_sha256": self.source_sha256,
                 "closed": self.closed, "counts": dict(self.counts),
                 "status": "degraded" if self.counts["write_errors"] or self.trace.failed_writes else "ok",
                 "network_delivery": "not_verified_by_this_observer",
                 "http_request_id": "not_exposed_by_reviewed_transport",
                 "timing_note": "observer_ns is measured guard work; includes in-process lock wait, excludes uninstrumented shutdown/runtime work"}
        temp = self.directory / "health.tmp"
        temp.write_bytes(encoded(value))
        temp.replace(self.directory / "health.json")

    def __call__(self, payload, timeout):
        if not self.enabled:
            return self.transport(payload, timeout)
        with self.lock:
            self.counts["started"] += 1
            number = self.counts["started"]
        context = {"call_id": None, "span_id": None}
        def begin():
            if self.closed:
                raise RuntimeError("observer_closed")
            try:
                self._open()
            except Exception:
                self.unavailable = True
                raise
            if self.trace is None:
                return
            context["call_id"] = f"{self.run_id}:{number}"
            self.last_call_id = context["call_id"]
            self.last_tool_call_id = None
            context["span_id"] = self._emit("span_start", operation="model_call", call_id=context["call_id"],
                                             stage="transport_boundary")
            ref = self._blob(payload)
            self._emit("boundary_request", call_id=context["call_id"], parent_span_id=context["span_id"],
                       delivery_state="passed_to_existing_transport", **ref)
            if isinstance(payload.get("input"), list):
                for index, item in enumerate(payload["input"]):
                    if not isinstance(item, dict) or item.get("type") != "function_call_output":
                        continue
                    output = item.get("output", "")
                    try:
                        envelope = json.loads(output)
                    except (ValueError, TypeError):
                        envelope = {}
                    self._emit("feedback_in_transport_input", call_id=context["call_id"],
                               parent_span_id=context["span_id"], input_pointer=f"/input/{index}",
                               provider_tool_call_id=item.get("call_id"),
                               producer_call_id=self.tool_call_origins.get(item.get("call_id")),
                               source_harness_event_id=envelope.get("event_id") if isinstance(envelope, dict) else None,
                               feedback_sha256=sha(SECRET.sub("[REDACTED_CREDENTIAL]", encoded(output).decode()).encode()))
            self._health()
        self._guard(begin)
        started = time.perf_counter_ns()
        try:
            response = self.transport(payload, timeout)
        except BaseException as error:
            elapsed = time.perf_counter_ns() - started
            with self.lock:
                self.counts["transport_ns"] += elapsed
                self.counts["completed"] += 1
                self.counts["transport_errors"] += 1
            def failed():
                if self.trace is None:
                    return
                self._emit("span_end", span_id=context["span_id"], operation="model_call", call_id=context["call_id"],
                           status="error", error_type=type(error).__name__, transport_ns=elapsed)
                self._health()
            self._guard(failed)
            raise
        elapsed = time.perf_counter_ns() - started
        with self.lock:
            self.counts["transport_ns"] += elapsed
            self.counts["completed"] += 1
        def finish():
            if self.trace is None:
                return
            ref = self._blob(response)
            response_id = response.get("id") if isinstance(response, dict) else None
            offered = [v for v in response.get("output", []) if isinstance(v, dict)
                       and v.get("type") == "function_call"] if isinstance(response, dict) else []
            self.last_tool_call_id = offered[0].get("call_id") if len(offered) == 1 else None
            for item in response.get("output", []) if isinstance(response, dict) else []:
                if isinstance(item, dict) and item.get("type") == "function_call" and item.get("call_id"):
                    self.tool_call_origins[item["call_id"]] = context["call_id"]
            self._emit("boundary_response", call_id=context["call_id"], parent_span_id=context["span_id"],
                       response_id=response_id, **ref)
            self._emit("span_end", span_id=context["span_id"], operation="model_call", call_id=context["call_id"],
                       response_id=response_id, response_status=response.get("status") if isinstance(response, dict) else None,
                       status="ok", transport_ns=elapsed)
            self._health()
        self._guard(finish)
        return response

    def close(self):
        if not self.enabled or self.closed:
            return
        def closing():
            self.closed = True
            if self.trace is not None:
                self.trace.finish("observer_closed")
                self._health()
        self._guard(closing)
        # Include the closing guard's measured cost in the persisted health.
        self._guard(self._health)

    def stream_record(self, kind, *, event=None, **values):
        def record():
            if self.trace is None:
                return
            details = dict(values)
            delta = None
            if event is not None:
                fields, delta = describe(event)
                details.update(fields)
                details.update(self._blob(event))
            event_id = self._emit(kind, call_id=self.last_call_id, **details)
            self.trace.stream_delta(event_id, self.last_call_id, details, delta)
        self._guard(record)


def read_body(directory, row):
    path = Path(directory) / row["body_ref"]
    if not path.resolve().is_relative_to(Path(directory).resolve()) or path.is_symlink():
        raise ValueError("unsafe_body_reference")
    raw = path.read_bytes()
    if sha(raw) != row["body_sha256"]:
        raise ValueError("body_hash_mismatch")
    return json.loads(raw)


def audit_boundary(directory, *, harness_events=None):
    """Read only: detects missing/truncated/duplicate events and broken body refs."""
    directory = Path(directory)
    issues, rows = [], []
    try:
        health = json.loads((directory / "health.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        health = {}
        issues.append("missing_or_invalid_health")
    try:
        for index, line in enumerate((directory / "events.jsonl").read_text(encoding="utf-8").splitlines()):
            try:
                rows.append(json.loads(line))
            except ValueError:
                issues.append(f"invalid_json_line:{index + 1}")
    except OSError:
        issues.append("missing_journal")
    ids = [x.get("event_id") for x in rows]
    if len(ids) != len(set(ids)):
        issues.append("duplicate_event_id")
    if any(x.get("run_id") != health.get("run_id") for x in rows):
        issues.append("foreign_run_id")
    if health.get("status") != "ok" or health.get("counts", {}).get("write_errors", 0):
        issues.append("collector_degraded")
    if not health.get("closed"):
        issues.append("observer_not_closed")
    requests = [x for x in rows if x.get("kind") == "boundary_request"]
    responses = [x for x in rows if x.get("kind") == "boundary_response"]
    starts = [x for x in rows if x.get("kind") == "span_start"]
    ends = [x for x in rows if x.get("kind") == "span_end"]
    if len(starts) != health.get("counts", {}).get("started") or len(ends) != len(starts):
        issues.append("unpaired_calls")
    if len(requests) != len(starts):
        issues.append("missing_requests")
    if len(responses) + health.get("counts", {}).get("transport_errors", 0) != len(ends):
        issues.append("missing_responses")
    start_map = {r["event_id"]: r.get("call_id") for r in starts}
    if len({r.get("call_id") for r in starts}) != len(starts):
        issues.append("duplicate_call_id")
    for row in ends:
        if start_map.get(row.get("span_id")) != row.get("call_id"):
            issues.append("wrong_span_parent")
    by_call = {}
    for row in requests + responses:
        try:
            body = read_body(directory, row)
            by_call.setdefault(row["call_id"], {})[row["kind"]] = body
        except (OSError, ValueError, KeyError, TypeError):
            issues.append("missing_or_corrupt_body")
    stream_calls = [call for call,pair in by_call.items() if pair.get("boundary_request",{}).get("stream") is True]
    if __package__:
        from .streaming_transport import stream_report
    else:
        from streaming_transport import stream_report
    streams = stream_report(rows, stream_calls)
    deltas, _ = audit_deltas(directory, rows)
    if deltas["issues"]:
        issues.append("missing_or_corrupt_stream_delta")
    for row in (r for r in rows if r["kind"] == "stream_receipt"):
        try:
            read_body(directory, row)
        except (OSError, ValueError, KeyError, TypeError):
            issues.append("missing_or_corrupt_stream_body")
    for stream in streams:
        if (not stream["end_count_matches"] or not stream["receipt_order_valid"] or
                stream["terminal"] not in {"response.completed","response.incomplete","response.failed"} or
                any(stream[k] != 0 for k in ("sequence_gaps","duplicate_receipts","out_of_order"))):
            issues.append("stream_incomplete_or_sequence_problem")
    for row in requests + responses + [r for r in rows if r.get("kind") == "feedback_in_transport_input"]:
        if start_map.get(row.get("parent_span_id")) != row.get("call_id"):
            issues.append("wrong_event_parent")
    feedback = [r for r in rows if r.get("kind") == "feedback_in_transport_input"]
    harness = {}
    if harness_events is not None:
        harness = {r["event_id"]: r for r in harness_events}
        native_requests = {r["request_id"] for r in harness_events if r["event"] == "model_request"}
        if native_requests != {r["call_id"] for r in requests}:
            issues.append("harness_request_id_join_mismatch")
    for row in feedback:
        try:
            payload = by_call[row["call_id"]]["boundary_request"]
            index = int(row["input_pointer"].rsplit("/", 1)[1])
            item = payload["input"][index]
            if item["call_id"] != row["provider_tool_call_id"] or sha(encoded(item["output"])) != row["feedback_sha256"]:
                raise ValueError("feedback_pointer_mismatch")
            producer = by_call[row["producer_call_id"]]["boundary_response"]
            if not any(v.get("type") == "function_call" and v.get("call_id") == item["call_id"]
                       for v in producer.get("output", []) if isinstance(v, dict)):
                raise ValueError("missing_producer_call")
            if harness_events is not None:
                event = harness[row["source_harness_event_id"]]
                envelope = json.loads(item["output"])
                if event["event"] != "tool" or envelope["tool_result"] != event["result"]:
                    raise ValueError("harness_feedback_mismatch")
        except (KeyError, ValueError, TypeError, IndexError):
            issues.append("feedback_link_mismatch")
    metrics = Counter(("model_call", r.get("status", "unknown")) for r in ends)
    seen, tokens, unknown = set(), 0, 0
    for pair in by_call.values():
        response = pair.get("boundary_response", {})
        response_id = response.get("id") if isinstance(response, dict) else None
        if response_id is None:
            unknown += 1
            continue
        if response_id in seen:
            continue
        seen.add(response_id)
        count = (response.get("usage") or {}).get("total_tokens")
        if type(count) is int and count >= 0:
            tokens += count
        else:
            unknown += 1
    # Never use run/call/response IDs as metric labels.
    return {"status": "verified" if not issues else "degraded", "issues": sorted(set(issues)),
            "run_id": health.get("run_id"), "calls": len(requests), "responses": len(responses),
            "feedback_links": len(feedback), "counts": health.get("counts", {}),
            "disk_bytes": sum(p.stat().st_size for p in directory.rglob("*") if p.is_file()),
            "metric_series": [{"labels": {"operation": op, "status": status}, "count": count}
                              for (op, status), count in metrics.items()],
            "usage": {"unique_response_ids": len(seen), "measured_tokens": tokens,
                      "unmeasured_responses": unknown, "money": "not_estimated"},
            "stream_deltas": deltas, "streaming": streams,
            "network_delivery": "not_verified",
            "http_request_id": "captured" if any(r.get("request_id") for r in rows if r["kind"]=="http_response") else "unavailable",
            "raw_bodies": "private_local_only"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("audit", "render"):
        command = commands.add_parser(name)
        command.add_argument("--trace-dir", type=Path, required=True)
        if name == "audit":
            command.add_argument("--harness-events", type=Path)
        else:
            command.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "render":
        if __package__:
            from .verify_trace_boundary import render_first_request
        else:
            from verify_trace_boundary import render_first_request
        render_first_request(args.trace_dir, args.out)
        print(json.dumps({"status": "rendered_private_local", "file": str(args.out)}))
        return 0
    harness = None
    if args.harness_events:
        harness = [json.loads(s) for s in args.harness_events.read_text(encoding="utf-8").splitlines()]
    report = audit_boundary(args.trace_dir, harness_events=harness)
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0 if report["status"] == "verified" else 2


if __name__ == "__main__":
    raise SystemExit(main())
