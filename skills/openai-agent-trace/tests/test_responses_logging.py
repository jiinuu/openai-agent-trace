import copy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from scripts.boundary_trace import read_body
from scripts.responses_logging import configure_response_logging, ResponsesLogTransport, verify_stored_response
from scripts.v3_trace_launcher import attach_cli


class ResponseLoggingTests(unittest.TestCase):
    def test_policy_preserves_model_effort_mode_and_caller_objects(self):
        payload = {"model": "same-model", "store": False, "input": [{"role": "user", "content": "synthetic"}],
                   "reasoning": {"effort": "low", "mode": "pro"}, "tools": [{"type": "function"}],
                   "max_output_tokens": 5000, "stream": False}
        before = copy.deepcopy(payload)
        actual = configure_response_logging(payload)
        self.assertEqual(payload, before)
        self.assertTrue(actual["store"])
        self.assertEqual(actual["reasoning"], {"effort": "low", "mode": "pro", "summary": "auto"})
        self.assertIsNot(actual["reasoning"], payload["reasoning"])
        self.assertEqual({k: v for k, v in actual.items() if k not in {"store", "reasoning"}},
                         {k: v for k, v in payload.items() if k not in {"store", "reasoning"}})

    def test_explicit_summary_is_preserved(self):
        actual = configure_response_logging({"reasoning": {"effort": "low", "summary": "detailed"}})
        self.assertEqual(actual["reasoning"]["summary"], "detailed")

    def test_none_and_non_reasoning_do_not_receive_guessed_settings(self):
        self.assertEqual(configure_response_logging({"reasoning": {"effort": "none"}})["reasoning"],
                         {"effort": "none"})
        self.assertNotIn("reasoning", configure_response_logging({"model": "non-reasoning"}))

    def test_explicit_preserve_mode_keeps_payload_identity(self):
        payload = {"store": False, "reasoning": {"effort": "low"}}
        self.assertIs(configure_response_logging(payload, platform_logs=False), payload)

    def test_transport_calls_once_and_does_not_confuse_requested_with_returned(self):
        calls = []
        response = {"id": "resp_fixture", "store": True, "output": []}
        def send(payload, timeout):
            calls.append((payload, timeout))
            return response
        wrapped = ResponsesLogTransport(send)
        self.assertIs(wrapped({"store": False, "reasoning": {"effort": "low"}}, 17), response)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1], 17)
        self.assertEqual(wrapped.receipts[0]["summary_requested"], "auto")
        self.assertFalse(wrapped.receipts[0]["summary_returned"])
        self.assertEqual(wrapped.receipts[0]["storage_verification"], "not_retrieved")

    def test_invalid_request_failure_is_not_retried_or_silently_downgraded(self):
        calls, error = [], RuntimeError("synthetic HTTP 400")
        def send(payload, timeout):
            calls.append(payload)
            raise error
        wrapped = ResponsesLogTransport(send)
        with self.assertRaises(RuntimeError) as caught:
            wrapped({"store": False, "reasoning": {"effort": "low"}}, 3)
        self.assertIs(caught.exception, error)
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0]["store"])
        self.assertEqual(wrapped.receipts[0]["transport_status"], "error")

    def test_bad_response_metadata_does_not_replace_original_return(self):
        response = object()
        wrapped = ResponsesLogTransport(lambda p, t: response)
        self.assertIs(wrapped({"model": "synthetic"}, 1), response)
        self.assertEqual(wrapped.receipts[0]["metadata_status"], "unavailable")

    def test_read_back_is_distinct_and_does_not_require_a_nonempty_summary(self):
        seen = []
        def retrieve(rid):
            seen.append(rid)
            return {"id": rid, "store": True, "output": []}
        result = verify_stored_response(retrieve, "resp_fixture")
        self.assertTrue(result["verified"])
        self.assertFalse(result["summary_returned"])
        self.assertEqual(seen, ["resp_fixture"])

    def test_read_back_rejects_store_false_wrong_id_and_errors(self):
        for response in ({"id": "resp_fixture", "store": False}, {"id": "resp_other", "store": True}):
            self.assertFalse(verify_stored_response(lambda _: response, "resp_fixture")["verified"])
        def fail(_):
            raise TimeoutError()
        self.assertEqual(verify_stored_response(fail, "resp_fixture")["storage_verification"], "retrieve_failed")

    def test_live_attachment_records_the_actual_configured_request_on_every_call(self):
        with tempfile.TemporaryDirectory() as temp:
            root, seen = Path(temp), []
            payload = {"model": "same", "store": False, "input": "synthetic",
                       "reasoning": {"effort": "low", "mode": "standard"}}
            before = copy.deepcopy(payload)
            def native(**kwargs):
                kwargs["output"].mkdir()
                (kwargs["output"] / "run_manifest.json").write_text('{"run_id":"fixture"}', encoding="utf-8")
                for _ in range(2):
                    kwargs["transport"](payload, 9)
                return "unchanged-return"
            def send(actual, timeout):
                seen.append((actual, timeout))
                return {"id": "resp_" + str(len(seen)), "store": True, "status": "completed", "output": [
                    {"type": "reasoning", "summary": [{"type": "summary_text", "text": "synthetic summary"}]}]}
            module = SimpleNamespace(run_episode=native)
            attach_cli(module, root / "observer", execution=False)
            self.assertEqual(module.run_episode(output=root / "run", transport=send, origin="luna"), "unchanged-return")
            self.assertEqual(payload, before)
            rows = [json.loads(x) for x in (root / "observer/events.jsonl").read_text().splitlines()]
            requests = [r for r in rows if r["kind"] == "boundary_request"]
            self.assertEqual(len(requests), 2)
            for row, (actual, timeout) in zip(requests, seen):
                self.assertEqual(read_body(root / "observer", row), actual)
                self.assertTrue(actual["store"])
                self.assertEqual(actual["reasoning"]["summary"], "auto")
                self.assertEqual(timeout, 9)
            receipt = json.loads((root / "observer.responses-logs.json").read_text())
            self.assertEqual(receipt["policy"], "platform_logs")
            self.assertTrue(all(r["summary_returned"] for r in receipt["calls"]))
            self.assertEqual(receipt["storage_verification"], "not_retrieved")

    def test_mock_and_explicit_preserve_mode_do_not_change_native_payload(self):
        for origin, enabled in (("mock", True), ("luna", False)):
            with self.subTest(origin=origin), tempfile.TemporaryDirectory() as temp:
                root, seen = Path(temp), []
                payload = {"store": False, "reasoning": {"effort": "low"}}
                def native(**kwargs):
                    kwargs["output"].mkdir()
                    (kwargs["output"] / "run_manifest.json").write_text('{"run_id":"fixture"}')
                    return kwargs["transport"](payload, 1)
                def send(actual, timeout):
                    seen.append(actual)
                    return {"id": "resp_fixture", "output": []}
                module = SimpleNamespace(run_episode=native)
                attach_cli(module, root / "observer", execution=False, platform_logs=enabled)
                module.run_episode(output=root / "run", transport=send, origin=origin)
                self.assertIs(seen[0], payload)
                self.assertEqual(json.loads((root / "observer.responses-logs.json").read_text())["policy"], "preserve")


if __name__ == "__main__":
    unittest.main()
