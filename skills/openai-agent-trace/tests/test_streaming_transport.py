import io
import json
from email.message import Message
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from scripts.boundary_trace import ObservedTransport, audit_boundary
from scripts.streaming_transport import StreamingTransport, StreamProtocolError, stream_report
from scripts.stream_deltas import DELTA_FILE, replay
from scripts.v3_trace_launcher import attach_cli


class Reply(io.BytesIO):
    status = 200
    def __init__(self, data):
        super().__init__(data)
        self.headers = Message()
        self.headers["Content-Type"] = "text/event-stream; charset=utf-8"
        self.headers["x-request-id"] = "req_fixture"


class Opener:
    def __init__(self, events, *, partial=b""):
        self.events, self.partial, self.calls = events, partial, []
    def open(self, request, timeout):
        self.calls.append(json.loads(request.data))
        data = b": keepalive\r\n\r\n" + b"".join(
            b"event: response\r\ndata: " + json.dumps(e,ensure_ascii=False).encode() + b"\r\n\r\n"
            for e in self.events)
        return Reply(data+self.partial)


class StreamingTests(unittest.TestCase):
    def events(self):
        terminal={"id":"resp_fixture","status":"completed","output":[{"type":"function_call","name":"write_file",
            "call_id":"fc_fixture","arguments":'{"content":"가나다"}'}],"usage":{"total_tokens":7}}
        return [{"type":"response.created","sequence_number":0,"response":{"id":"resp_fixture"}},
                {"type":"response.function_call_arguments.delta","sequence_number":1,"item_id":"fc_fixture","delta":"가나다"},
                {"type":"response.completed","sequence_number":2,"response":terminal}]

    def test_captures_receipts_final_usage_and_original_response_once(self):
        opener=Opener(self.events())
        with tempfile.TemporaryDirectory() as tmp:
            wire=StreamingTransport("synthetic", "https://example.invalid/responses",opener=opener)
            observer=ObservedTransport(wire,Path(tmp)/"trace",run_id="fixture")
            wire.bind_trace(observer)
            response=observer({"model":"fixture","stream":True,"input":"fixture"},5)
            observer.close()
            self.assertEqual(response,self.events()[-1]["response"])
            self.assertEqual(len(opener.calls),1)
            audit=audit_boundary(Path(tmp)/"trace")
            self.assertEqual(audit["status"],"verified",audit)
            stream=audit["streaming"][0]
            self.assertEqual((stream["received"],stream["sequence_gaps"],stream["terminal"]),(3,0,"response.completed"))
            rows=[json.loads(x) for x in (Path(tmp)/"trace/events.jsonl").read_text().splitlines()]
            receipts=[r for r in rows if r["kind"]=="stream_receipt"]
            self.assertEqual([r["received_index"] for r in receipts],[1,2,3])
            self.assertTrue(all(a["arrival_ns"]<=b["arrival_ns"] for a,b in zip(receipts,receipts[1:])))
            self.assertEqual(receipts[1]["delta_chars"],3)
            self.assertEqual(audit["http_request_id"],"captured")
            self.assertNotIn("가나다",(Path(tmp)/"trace/events.jsonl").read_text())
            report = replay(Path(tmp)/"trace")
            self.assertEqual(report["chunks"], {"function_arguments": 1})
            self.assertEqual(report["segments"][0]["text"], "가나다")
            self.assertEqual(report["segments"][0]["event_ids"], [receipts[1]["event_id"]])
            self.assertEqual(audit["stream_deltas"]["counts"], {"function_arguments": 1})
            (Path(tmp)/"trace"/DELTA_FILE).write_text("", encoding="utf-8")
            self.assertIn("missing_or_corrupt_stream_delta", audit_boundary(Path(tmp)/"trace")["issues"])

    def test_truncated_stream_keeps_partial_evidence_and_never_retries(self):
        opener=Opener(self.events()[:2],partial=b'data: {"type":"response.completed"')
        with tempfile.TemporaryDirectory() as tmp:
            wire=StreamingTransport("synthetic","https://example.invalid/responses",opener=opener)
            observer=ObservedTransport(wire,Path(tmp)/"trace",run_id="fixture")
            wire.bind_trace(observer)
            with self.assertRaises(StreamProtocolError):
                observer({"stream":True,"input":"fixture"},5)
            observer.close()
            self.assertEqual(len(opener.calls),1)
            audit=audit_boundary(Path(tmp)/"trace")
            self.assertEqual(audit["streaming"][0]["received"],2)
            self.assertIn("stream_incomplete_or_sequence_problem",audit["issues"])

    def test_detects_missing_duplicate_and_reversed_server_sequences(self):
        rows=[{"kind":"stream_receipt","call_id":"fixture","received_index":i,"sequence_number":v,"arrival_ns":i}
              for i,v in enumerate([0,2,2,1],1)]
        rows.append({"kind":"stream_end","call_id":"fixture","received":4,"status":"response.completed"})
        report=stream_report(rows,["fixture"])[0]
        self.assertEqual((report["sequence_gaps"],report["duplicate_receipts"],report["out_of_order"]),(1,1,1))

    def test_launcher_preserves_receipts_on_the_streaming_path(self):
        opener=Opener(self.events())
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            output=root/"run"
            output.mkdir()
            (output/"run_manifest.json").write_text('{"run_id":"fixture"}')
            def episode(**kwargs):
                return kwargs["transport"]({"model":"fixture","input":"fixture","reasoning":{"effort":"low"}},5)
            module=SimpleNamespace(run_episode=episode)
            attach_cli(module,root/"observer",execution=False)
            result=module.run_episode(transport=StreamingTransport("synthetic","https://example.invalid",opener=opener),
                                     output=output,origin="luna")
            self.assertEqual(result["id"],"resp_fixture")
            receipt=json.loads((root/"observer.responses-logs.json").read_text())
            self.assertEqual(receipt["calls"][0]["response_id"],"resp_fixture")
            self.assertTrue(receipt["calls"][0]["stream_requested"])
            self.assertTrue(opener.calls[0]["store"])

    def test_does_not_report_absent_sequence_numbers_as_verified(self):
        rows=[{"kind":"stream_receipt","call_id":"fixture","received_index":1,"arrival_ns":1}]
        self.assertIsNone(stream_report(rows,["fixture"])[0]["sequence_gaps"])


if __name__=="__main__":
    unittest.main()
