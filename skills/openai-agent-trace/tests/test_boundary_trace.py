import concurrent.futures
import copy
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from scripts.boundary_trace import ObservedTransport, audit_boundary, read_body
from scripts.trace_runtime import TraceLog
from scripts.trace_exporters import metadata


class BoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def complete(self, calls=1):
        response = {"id": "fixture-response", "status": "completed", "usage": {"total_tokens": 7}, "output": []}
        observer = ObservedTransport(lambda p, t: response, self.root / "trace", run_id="fixture-run")
        for _ in range(calls):
            observer({"model": "fixture", "input": "synthetic"}, 5)
        observer.close()
        return observer

    def test_identity_payload_and_timeout_preserved(self):
        payload = {"model": "fixture", "store": False, "input": "x", "reasoning": {"effort": "low"}}
        original = copy.deepcopy(payload)
        response = {"id": "fixture", "output": []}
        seen = []
        def transport(p, t):
            seen.append((p is payload, t))
            return response
        observer = ObservedTransport(transport, self.root / "trace", run_id="r1")
        self.assertIs(observer(payload, 7), response)
        observer.close()
        self.assertEqual(seen, [(True, 7)])
        self.assertEqual(payload, original)
        self.assertEqual(audit_boundary(self.root / "trace")["status"], "verified")

    def test_body_dedup_and_usage_dedup(self):
        self.complete(10)
        result = audit_boundary(self.root / "trace")
        self.assertEqual(result["status"], "verified")
        self.assertEqual(len(list((self.root / "trace/blobs").iterdir())), 2)
        self.assertEqual(result["counts"]["reused_blobs"], 18)
        self.assertEqual(result["usage"]["measured_tokens"], 7)
        self.assertEqual(len(result["metric_series"]), 1)
        self.assertEqual(set(result["metric_series"][0]["labels"]), {"operation", "status"})

    def test_original_error_and_single_attempt_preserved(self):
        error = TimeoutError("synthetic timeout")
        calls = []
        def transport(p, t):
            calls.append(1)
            raise error
        observer = ObservedTransport(transport, self.root / "trace", run_id="r2")
        with self.assertRaises(TimeoutError) as raised:
            observer({"input": "x"}, 1)
        observer.close()
        self.assertIs(raised.exception, error)
        self.assertEqual(len(calls), 1)
        self.assertEqual(audit_boundary(self.root / "trace")["status"], "verified")

    def test_capture_failure_does_not_stop_transport(self):
        response = {"id": "fixture-response", "output": []}
        observer = ObservedTransport(lambda p, t: response, self.root / "trace", run_id="r3")
        with patch.object(observer, "_blob", side_effect=OSError("synthetic full disk")):
            self.assertIs(observer({"input": "x"}, 1), response)
        observer.close()
        self.assertEqual(audit_boundary(self.root / "trace")["status"], "degraded")

    def test_journal_failure_does_not_stop_transport(self):
        observer = ObservedTransport(lambda p, t: "original result", self.root / "trace", run_id="journal-fault")
        with patch.object(TraceLog, "_append", return_value=False):
            self.assertEqual(observer({"input": "x"}, 1), "original result")
        observer.close()
        self.assertEqual(audit_boundary(self.root / "trace")["status"], "degraded")

    def test_wrong_parent_is_detected(self):
        self.complete()
        p = self.root / "trace/events.jsonl"
        rows = [json.loads(s) for s in p.read_text().splitlines()]
        next(r for r in rows if r["kind"] == "boundary_request")["parent_span_id"] = "unrelated"
        p.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
        self.assertIn("wrong_event_parent", audit_boundary(self.root / "trace")["issues"])

    def test_redaction_does_not_change_outgoing_payload(self):
        secret = "sk-proj-" + "x" * 32
        observer = ObservedTransport(lambda p, t: {"id": "fixture", "output": []}, self.root / "trace", run_id="r4")
        payload = {"input": secret}
        observer(payload, 1)
        observer.close()
        self.assertEqual(payload["input"], secret)
        self.assertFalse(any(secret in p.read_text(encoding="utf-8") for p in (self.root / "trace").rglob("*.json")))

    def test_missing_body_and_truncated_journal_detected(self):
        self.complete()
        next((self.root / "trace/blobs").iterdir()).unlink()
        self.assertIn("missing_or_corrupt_body", audit_boundary(self.root / "trace")["issues"])
        with (self.root / "trace/events.jsonl").open("a") as stream:
            stream.write('{"incomplete":')
        self.assertTrue(any(x.startswith("invalid_json_line") for x in audit_boundary(self.root / "trace")["issues"]))

    def test_duplicate_and_foreign_event_detected(self):
        self.complete()
        p = self.root / "trace/events.jsonl"
        row = json.loads(p.read_text().splitlines()[0])
        row["run_id"] = "another-run"
        with p.open("a") as stream:
            stream.write(json.dumps(row) + "\n")
        issues = audit_boundary(self.root / "trace")["issues"]
        self.assertIn("duplicate_event_id", issues)
        self.assertIn("foreign_run_id", issues)

    def test_parallel_calls_do_not_mix(self):
        observer = ObservedTransport(lambda p, t: {"id": p["input"], "output": []}, self.root / "trace", run_id="parallel")
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda i: observer({"input": str(i)}, 1), range(40)))
        observer.close()
        report = audit_boundary(self.root / "trace")
        self.assertEqual(report["status"], "verified")
        self.assertEqual(report["calls"], 40)

    def test_second_owner_cannot_overwrite_first_run(self):
        self.complete()
        original = (self.root / "trace/events.jsonl").read_bytes()
        observer = ObservedTransport(lambda p, t: "unchanged", self.root / "trace", run_id="foreign")
        self.assertEqual(observer({"input": "x"}, 1), "unchanged")
        observer.close()
        self.assertEqual((self.root / "trace/events.jsonl").read_bytes(), original)
        self.assertGreater(observer.counts["write_errors"], 0)

    def test_disabled_has_no_files_and_calls_original(self):
        observer = ObservedTransport(lambda p, t: p, self.root / "trace", enabled=False)
        payload = {"input": "x"}
        self.assertIs(observer(payload, 1), payload)
        observer.close()
        self.assertFalse((self.root / "trace").exists())

    def test_transport_time_is_measured(self):
        def transport(p, t):
            time.sleep(.01)
            return {"id": "fixture", "output": []}
        observer = ObservedTransport(transport, self.root / "trace", run_id="timed")
        observer({"input": "x"}, 1)
        observer.close()
        self.assertGreaterEqual(audit_boundary(self.root / "trace")["counts"]["transport_ns"], 8_000_000)

    def test_span_records_elapsed_even_on_exception(self):
        trace = TraceLog(self.root / "span.jsonl", "span-r", "span-a", "fixture")
        with self.assertRaises(ValueError):
            with trace.span("python_execution"):
                time.sleep(.003)
                raise ValueError("fixture")
        rows = [json.loads(s) for s in (self.root / "span.jsonl").read_text().splitlines()]
        end = next(r for r in rows if r["kind"] == "span_end")
        self.assertEqual(end["status"], "error")
        self.assertGreater(end["elapsed_ns"], 0)
        self.assertEqual(end["elapsed_ms"], end["elapsed_ns"] / 1_000_000)

    def test_duration_metadata_is_not_dropped_or_leaked(self):
        value = metadata({"elapsed_ms": 1.25, "elapsed_ns": 1250000, "transport_ns": 1000000,
                          "execution_ns": 900000, "input": "private text", "status": "ok"})
        self.assertEqual(value["agent.elapsed_ms"], 1.25)
        self.assertEqual(value["agent.execution_ns"], 900000)
        self.assertNotIn("agent.input", value)
        self.assertEqual(metadata({"elapsed_ms": float("nan")}), {})


if __name__ == "__main__":
    unittest.main()
