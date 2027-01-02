"""Synthetic examples only. No provider, file, or Docker calls."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from branch_trace import inspect_input, observe


class BranchTests(unittest.TestCase):
    def test_utf8_sections(self):
        text = "History\n\n[]\n\nFeedback\n\n확인"
        parts = [("history", "History", "[]"), ("feedback", "Feedback", "확인")]
        b = inspect_input({"input":text}, parts)["blocks"]["feedback"]
        self.assertEqual(text.encode()[b["start_byte"]:b["end_byte"]].decode(), "확인")
        with self.assertRaises(ValueError):
            inspect_input({"input":text+"!"}, parts)
        with self.assertRaises(ValueError):
            inspect_input({"input":text}, parts, expected_payload_sha256="wrong")

    def test_repeat(self):
        e = dict(event="tool", event_id="e1", request_id="r1", name="count",
                 timestamp=1, args={}, result={"status":"ok", "stdout":"2"})
        action = dict(type="function_call", name="count", arguments="{}", call_id="a1")
        output = dict(type="function_call_output", call_id="a1",
                      output=json.dumps(dict(event_id="e1", tool_result=e["result"])))
        requests = {"r1":{"payload":{"input":"count"}}}
        responses = {"r1":{"output":[action]}}
        for key in ["r2", "r3"]:
            requests[key] = {"payload":{"input":[action,output]}}
            responses[key] = {"output":[]}
        report = observe([e], requests, responses)
        self.assertEqual(len(report["actions"]), 1)
        self.assertEqual([x["repeated"] for x in report["call_feedback_link"]], [False, True])
        self.assertFalse(report["gaps"])
