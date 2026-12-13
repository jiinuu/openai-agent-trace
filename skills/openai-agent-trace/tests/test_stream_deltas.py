"""Private-logging integration tests. No external endpoint, key or agent is used."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts import v3_trace_launcher as launcher
from scripts.stream_deltas import DELTA_FILE, describe, main, replay
from scripts.streaming_transport import StreamingTransport
from scripts.trace_runtime import TraceLog, call_responses, trace_http_hooks
from scripts.trace_stack import audit

try:
    import httpx
    from openai import OpenAI
except ImportError:
    OpenAI = None


def read(path):
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle]


class DeltaTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.journal = self.root / "events.jsonl"
        self.private = self.root / DELTA_FILE
        self.trace = TraceLog(self.journal, "synthetic", "try", "fixture")

    def capture(self, events, call="first", terminal=True):
        trace = self.trace
        sent = []
        response = SimpleNamespace(id="resp_"+call, status="completed", usage=None, output=[],
                                   model_dump=lambda **_: {"id": "resp_"+call, "output": []})

        class Stream:
            response = SimpleNamespace(headers={"x-request-id": "req_fixture"})

            def __enter__(self):
                return self

            def __exit__(self, *_):
                pass

            def __iter__(self):
                items = [{"type": "response.created"}, *events]
                if terminal:
                    items.append({"type": "response.completed"})
                for seq, item in enumerate(items):
                    data = {"sequence_number": seq, **item}
                    obj = SimpleNamespace(**data, model_dump=lambda **_: data)
                    if item["type"] in {"response.created", "response.completed"}:
                        obj.response = response
                    yield obj

        def create(**params):
            sent.append(params)
            return Stream()

        client = SimpleNamespace(responses=SimpleNamespace(create=create))
        reply, _ = call_responses(client, trace, call, input="fixture", model="fixture",
                                  reasoning={"effort": "low"})
        self.assertIs(reply, response)
        self.assertEqual(len(sent), 1)
        self.assertTrue(sent[0]["stream"])

    def test_interleaved_summary_indexes_and_fenced_code_are_not_merged(self):
        summary = dict(type="response.reasoning_summary_text.delta", item_id="rs", output_index=0)
        code = dict(type="response.output_text.delta", item_id="msg", output_index=1, content_index=0)
        self.capture([dict(summary, summary_index=0, delta="검사 "),
                      dict(code, delta="~~~python\n"),
                      dict(summary, summary_index=1, delta="다른 항목"),
                      dict(summary, summary_index=0, delta="계획"),
                      dict(code, delta="print('private_value')\n~~~"),
                      {"type": "response.output_text.done", "text": "must not be appended"}])
        rows = read(self.private)
        self.assertEqual([r["received_index"] for r in rows], [2, 3, 4, 5, 6])
        self.assertTrue(all(r["response_id"] == "resp_first" and r["received_at"] for r in rows))
        self.assertTrue(all(r["gap_ns"] >= 0 and r["arrival_ns"] >= 0 for r in rows))
        self.assertEqual([r["delta"] for r in rows if r["delta_kind"] == "reasoning_summary"],
                         ["검사 ", "다른 항목", "계획"])
        self.assertNotIn("private_value", self.journal.read_text(encoding="utf-8"))
        self.assertNotIn("검사", self.journal.read_text(encoding="utf-8"))
        report = replay(self.root)
        self.assertEqual(report["status"], "complete", report["issues"])
        self.assertEqual([p["text"] for p in report["segments"]],
                         ["검사 계획", "~~~python\nprint('private_value')\n~~~", "다른 항목"])
        self.assertEqual(audit(self.journal)[0]["stream_deltas"]["counts"], report["chunks"])
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(main([str(self.root), "--call-id", "first"]), 0)
        self.assertNotIn("private_value", out.getvalue())
        self.assertNotIn("검사", out.getvalue())

    def test_code_and_arguments_without_summary_and_no_private_reasoning(self):
        self.capture([{"type": "response.code_interpreter_call_code.delta", "delta": "a=3\n"},
                      {"type": "response.function_call_arguments.delta", "delta": '{"code":'},
                      {"type": "response.custom_tool_call_input.delta", "delta": "print(a)"}])
        self.assertEqual(replay(self.journal)["chunks"],
                         {"code_interpreter_code": 1, "function_arguments": 1, "custom_tool_input": 1})
        self.assertIsNone(describe({"type": "response.reasoning_text.delta", "delta": "hidden"})[1])

    def test_partial_stream_is_not_retried_or_treated_as_complete(self):
        with self.assertRaisesRegex(RuntimeError, "without a terminal"):
            self.capture([{"type": "response.output_text.delta", "delta": "partial"}], terminal=False)
        report = replay(self.root)
        self.assertEqual(report["status"], "partial")
        self.assertEqual(report["segments"][0]["text"], "partial")
        end = [r for r in read(self.journal) if r["kind"] == "stream_end"]
        self.assertEqual(len(end), 1)
        self.assertEqual(end[0]["status"], "terminal_unobserved")
        self.assertEqual(end[0]["error_type"], "RuntimeError")

    def test_integrity_and_missing_or_duplicate_private_rows(self):
        self.capture([{"type": "response.output_text.delta", "delta": "original"}])
        original = self.private.read_text(encoding="utf-8")
        for problem in ("", original+original, original.replace("original", "modified"), original[:-4]):
            self.private.write_text(problem, encoding="utf-8")
            self.assertEqual(replay(self.root)["status"], "partial")
            self.assertIn("missing_or_corrupt_stream_delta", {e["code"] for e in audit(self.journal)[0]["errors"]})

    def test_call_boundaries_and_masking_after_join(self):
        self.capture([{"type": "response.output_text.delta", "delta": v} for v in ["sk-", "X"*24]])
        self.capture([{"type": "response.output_text.delta", "delta": "unrelated"}], call="second")
        self.assertEqual(replay(self.root, call_id="first")["segments"][0]["text"], "[REDACTED_CREDENTIAL]")
        self.assertEqual(replay(self.root, call_id="second")["segments"][0]["text"], "unrelated")
        self.assertEqual(replay(self.root, call_id="absent")["status"], "partial")

    def test_explicit_opt_out(self):
        response = SimpleNamespace(id="resp_1", status="completed", output=[], model_dump=lambda **_: {})
        sent = []
        client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kw: sent.append(kw) or response))
        reply, http = call_responses(client, self.trace, "call", model="fixture", input="fixture", stream=False)
        self.assertIs(reply, response)
        self.assertIsNone(http)
        self.assertFalse(sent[0].get("stream"))
        self.assertFalse(self.private.exists())
        self.assertFalse(any(r["kind"] == "stream_receipt" for r in read(self.journal)))

    def test_launcher_default_and_explicit_opt_out_restore_provider(self):
        for extra, wanted in (([], True), (["--stream"], True), (["--no-stream"], False)):
            provider = lambda *_: object()
            episode = lambda **_: None
            module = SimpleNamespace(v2=SimpleNamespace(provider=provider), run_episode=episode)
            module.cli = lambda _: isinstance(module.v2.provider("fixture", "https://example.invalid"),
                                               StreamingTransport)
            with patch.object(launcher, "load_v3", return_value=module):
                actual = launcher.main(["--v3-root", ".", "--source-manifest", "fixture",
                                        "--trace-out", str(self.root), *extra, "--", "run"])
            self.assertEqual(actual, wanted)
            self.assertIs(module.v2.provider, provider)
            self.assertIs(module.run_episode, episode)

    @unittest.skipIf(OpenAI is None, "optional OpenAI SDK not installed")
    def test_actual_sdk_parser_with_offline_sse_wire(self):
        seen = []
        terminal = {"id": "resp_fixture", "object": "response", "created_at": 1, "model": "fixture",
                    "status": "completed", "store": True, "output": [
                        {"type": "reasoning", "id": "rs", "summary": [{"type": "summary_text", "text": "Plan"}]},
                        {"type": "message", "role": "assistant", "id": "msg", "status": "completed",
                         "content": [{"type": "output_text", "text": "print(1)", "annotations": []}]}]}
        frames = [{"type": "response.created", "response": {**terminal, "status": "in_progress", "output": []}},
                  {"type": "response.reasoning_summary_text.delta", "delta": "Plan", "output_index": 0,
                   "summary_index": 0, "item_id": "rs"},
                  *[{"type": "response.output_text.delta", "output_index": 1, "content_index": 0, "item_id": "msg",
                     "delta": token} for token in ("print(", "1)")],
                  {"type": "response.completed", "response": terminal}]

        def send(request):
            seen.append(json.loads(request.content))
            wire = "".join("data: "+json.dumps(dict(e, sequence_number=i))+"\n\n" for i, e in enumerate(frames))
            return httpx.Response(200, headers={"content-type": "text/event-stream", "x-request-id": "req_test"},
                                  content=wire.encode())

        transport = httpx.Client(transport=httpx.MockTransport(send), event_hooks=trace_http_hooks())
        with OpenAI(api_key="fixture", http_client=transport, base_url="https://example.invalid/v1",
                    max_retries=0) as client:
            reply, _ = call_responses(client, self.trace, "first", model="fixture",
                                      reasoning={"effort": "low"}, input="fixture")
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0]["stream"] and seen[0]["store"])
        self.assertEqual(seen[0]["reasoning"]["summary"], "auto")
        self.assertEqual(reply.output_text, "print(1)")
        self.assertEqual([p["text"] for p in replay(self.root)["segments"]], ["Plan", reply.output_text])
        final = next(r for r in read(self.journal) if r["kind"] == "model_response")
        self.assertEqual((final["summary_fragments"], final["request_id"]), (1, "req_test"))
        self.assertFalse(audit(self.journal)[0]["errors"])


if __name__ == "__main__":
    unittest.main()
