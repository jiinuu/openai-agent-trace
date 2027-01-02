"""Offline checks for file event provenance and unavailable monitoring."""
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from file_access import attach_episode
from branch_trace import link_files


class Tests(unittest.TestCase):
    def test_lost_monitor_never_retries_and_marks_gap(self):
        executed=[]
        class Workspace:
            container="mock"
            def tool(self,name,args,*,timeout):
                executed.append(name)
                return {"status":"ok"}
        original=Workspace.tool
        def run(output,transport):
            self.assertEqual(transport({"input":"x"},1,request_id="r:1"), "fake")
            return Workspace().tool("read_file",{"path":"train.csv"},timeout=2)
        with tempfile.TemporaryDirectory() as d, patch("file_access.subprocess.Popen",side_effect=OSError):
            ep=Path(d)
            (ep/"run_manifest.json").write_text('{"run_id":"r"}')
            result=attach_episode(run,Workspace)(output=ep, transport=lambda *a,**k:"fake")
            row=json.loads((ep/"file_access.jsonl").read_text())
        self.assertEqual(result,{"status":"ok"})
        self.assertEqual(executed,["read_file"])
        self.assertIs(Workspace.tool,original)
        self.assertEqual(row["issues"],["watcher_unavailable"])
        self.assertEqual(row["request_id"],"r:1")
        r={"actions":[],"call_feedback_link":[]}
        link_files(r,[row],{"run_id":"r"},{})
        self.assertEqual(r["file_trace"]["status"],"partial")
        link_files(r,None,{"run_id":"r"},{})
        self.assertEqual(r["file_trace"]["status"],"not_recorded")

    def test_file_version_and_scope(self):
        r={"actions":[],"call_feedback_link":[]}
        rows=[]
        for i,(version,ws) in enumerate([("a","work"),("a","work"),("b","work"),("b","other")]):
            r["actions"].append(dict(producer_call_id=str(i),tool="read_file",args_sha256="args",
                                     event_id=str(i),output_hash="same"))
            rows.append(dict(schema="file-access/1",run_id="r",workspace_id=ws,tool="read_file",
                             request_id=str(i),args_sha256="args",issues=[],observer_ns=1,
                             files=[dict(path="/work/x",access=True,change="unchanged",
                                         write=False,before=version,after=version)]))
        link_files(r,rows,{"run_id":"r"},{})
        self.assertEqual(rows[1]["files"][0]["previous_read_event_id"],"0")
        self.assertNotIn("previous_read_event_id",rows[2]["files"][0])
        self.assertNotIn("previous_read_event_id",rows[3]["files"][0])


if __name__=="__main__":
    unittest.main()