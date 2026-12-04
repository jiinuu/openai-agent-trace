"""Synthetic contract tests: no model, Docker, credentials or network."""
import json
import importlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import task_input_trace as adapter


class TaskPreparationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.task = self.root / "source/dataset/kamp_diecasting"
        (self.task / "input").mkdir(parents=True)
        (self.task / "evaluator").mkdir()
        (self.task / "evaluator/test_labels.csv").write_text("SECRET_GOLD_NOT_TO_COPY", encoding="utf-8")
        self.matrix_file = self.root / "source/benchmark/kamp_diecasting_experiment_matrix.json"
        self.matrix_file.parent.mkdir()
        self.card = {
            "task_id": "kamp-diecasting-quality@v1", "objective": {"statement": "SYNTHETIC task"},
            "input_contract": {"root": "./input", "resources": [{"path": n} for n in sorted(adapter.RESOURCES)]},
            "unit_contract": {"output_unit": "row", "key_fields": ["row_id"]},
            "output_contract": {"root": "./submission", "artifacts": []},
            "execution_contract": {"command": "python run.py"}, "constraints": ["No hidden labels"],
            "evaluation_contract": {"private_rule": "PRIVATE_EVALUATION_SENTINEL"}}
        self.matrix = {"task_id": self.card["task_id"], "task_card": "dataset/kamp_diecasting/task_card.yaml",
                       "domain_levels": [{"id": "task_card", "agent_visible": list(adapter.PUBLIC_FIELDS)}]}
        (self.task / "input/train.csv").write_text("row_id,x,defect\n1,10,0\n2,20,1\n", encoding="utf-8")
        (self.task / "input/test_inputs.csv").write_text("row_id,x\n3,30\n", encoding="utf-8")
        (self.task / "input/data_dictionary.md").write_text("Synthetic numeric sensor x.", encoding="utf-8")
        (self.task / "input/decision_report_schema.json").write_text('{"type":"object"}', encoding="utf-8")
        self.save()

    def save(self):
        # JSON is a YAML subset; no production task prose or private rows in fixtures.
        (self.task / "task_card.yaml").write_text(json.dumps(self.card), encoding="utf-8")
        self.matrix_file.write_text(json.dumps(self.matrix), encoding="utf-8")

    def prepare(self, **kwargs):
        return adapter.prepare_task(task_root=self.task, matrix_file=self.matrix_file,
                                    out=self.root / "prepared", **kwargs)

    def invalid(self, reason):
        with self.assertRaisesRegex(adapter.InputContractError, reason):
            self.prepare()
        failure = json.loads((self.root / "prepared/failure.json").read_text())
        self.assertEqual(failure["status"], "preparation_failed")

    def test_exact_public_projection_and_bytes_with_no_execution(self):
        before = {p.name: p.read_bytes() for p in (self.task / "input").iterdir()}
        with patch("socket.socket", side_effect=AssertionError("network forbidden")), \
             patch("subprocess.Popen", side_effect=AssertionError("process forbidden")):
            manifest = self.prepare()
        out = self.root / "prepared"
        view = json.loads((out / "task_card.agent.json").read_text())
        self.assertEqual(view, {k: self.card[k] for k in adapter.PUBLIC_FIELDS})
        self.assertNotIn("PRIVATE_EVALUATION_SENTINEL", json.dumps(view))
        self.assertEqual(before, {p.name: p.read_bytes() for p in (out / "public").iterdir()})
        self.assertEqual(before, {p.name: p.read_bytes() for p in (self.task / "input").iterdir()})
        self.assertFalse(any("SECRET_GOLD_NOT_TO_COPY" in p.read_text(encoding="utf-8") for p in out.rglob("*") if p.is_file()))
        self.assertFalse(manifest["launch_allowed"])
        self.assertEqual(manifest["runtime"]["delivery"], "not_sent")
        self.assertEqual(adapter.verify_bundle(out)["public_fields"], 7)

    def test_events_are_bound_to_one_preparation_not_model_calls(self):
        manifest = self.prepare()
        events = [json.loads(s) for s in (self.root / "prepared/events.jsonl").read_text().splitlines()]
        self.assertTrue(all(e["run_id"] == manifest["run_id"] for e in events))
        self.assertFalse(any(e.get("call_id") for e in events))
        self.assertFalse(any(e["kind"] in {"model_request", "model_response", "python_execution"} for e in events))
        self.assertEqual(adapter.verify_bundle(self.root / "prepared")["events"], len(events))

    def test_launcher_can_import_helper_as_a_module(self):
        module = importlib.import_module("scripts.task_input_trace")
        self.assertTrue(callable(module.prepare_task))
        self.assertEqual(module.VERSION, adapter.VERSION)

    def test_failed_bundle_cannot_be_reported_as_verified(self):
        self.prepare()
        adapter.write_json(self.root / "prepared/failure.json", {"status": "preparation_failed"})
        with self.assertRaisesRegex(adapter.InputContractError, "preparation_failed"):
            adapter.verify_bundle(self.root / "prepared")

    def test_evaluator_files_are_not_even_read(self):
        original = Path.read_bytes
        def guarded(path):
            if "evaluator" in path.parts:
                raise AssertionError("evaluator file was read")
            return original(path)
        with patch.object(Path, "read_bytes", guarded):
            self.prepare()

    def test_nonobject_card_is_rejected_with_failure_evidence(self):
        (self.task / "task_card.yaml").write_text("- not-a-card\n", encoding="utf-8")
        self.invalid("invalid_contract_object")

    def test_cannot_expose_evaluation_contract(self):
        self.matrix["domain_levels"][0]["agent_visible"].append("evaluation_contract")
        self.save()
        self.invalid("invalid_public_field_allowlist")

    def test_duplicate_public_field_is_rejected(self):
        self.matrix["domain_levels"][0]["agent_visible"].append("task_id")
        self.save()
        self.invalid("invalid_public_field_allowlist")

    def test_unknown_domain_level_is_rejected(self):
        with self.assertRaisesRegex(adapter.InputContractError, "unknown_or_duplicate"):
            self.prepare(level="unknown")

    def test_task_identity_must_match(self):
        self.matrix["task_id"] = "kamp-molding-quality@v1"
        self.save()
        self.invalid("task_identity_mismatch")

    def test_matrix_card_path_must_match(self):
        self.matrix["task_card"] = "dataset/other/task_card.yaml"
        self.save()
        self.invalid("matrix_card_path_mismatch")

    def test_undeclared_input_file_is_rejected(self):
        (self.task / "input/secret.csv").write_text("do not copy")
        self.invalid("undeclared_public_file")

    def test_resource_traversal_is_rejected(self):
        with self.assertRaises(adapter.InputContractError):
            adapter.checked_file(self.task / "input", "../evaluator/test_labels.csv")

    def test_linked_input_file_is_rejected(self):
        target = self.task / "input/data_dictionary.md"
        target.unlink()
        try:
            target.symlink_to(self.task / "evaluator/test_labels.csv")
        except OSError:
            self.skipTest("OS did not permit a symlink fixture")
        self.invalid("resource_escapes_root|linked_resource")

    def test_test_labels_are_rejected(self):
        (self.task / "input/test_inputs.csv").write_text("row_id,x,defect\n3,30,1\n")
        self.invalid("test_label_present")

    def test_missing_training_label_is_rejected(self):
        (self.task / "input/train.csv").write_text("row_id,x\n1,10\n")
        self.invalid("training_label_missing")

    def test_duplicate_prediction_units_are_rejected(self):
        (self.task / "input/test_inputs.csv").write_text("row_id,x\n3,30\n3,40\n")
        self.invalid("duplicate_or_empty_unit_key")

    def test_manifest_attestation_checks_actual_bytes(self):
        selected = {f"dataset/kamp_diecasting/input/{p.name}": p.read_bytes() for p in (self.task / "input").iterdir()}
        selected["dataset/kamp_diecasting/task_card.yaml"] = (self.task / "task_card.yaml").read_bytes()
        selected["benchmark/" + self.matrix_file.name] = self.matrix_file.read_bytes()
        manifest = {"head": adapter.PR45_COMMIT, "files": [{"path": k, "git_blob_sha": adapter.blob(v)} for k, v in selected.items()]}
        path = self.root / "source-manifest.json"
        adapter.write_json(path, manifest)
        result = self.prepare(source_manifest=path)
        self.assertEqual(result["source_attestation"]["status"], "matched_supplied_manifest")
        self.assertEqual(len(result["source_attestation"]["checked_files"]), 6)

    def test_manifest_mismatch_is_blocking(self):
        path = self.root / "source-manifest.json"
        adapter.write_json(path, {"head": adapter.PR45_COMMIT, "files": []})
        with self.assertRaisesRegex(adapter.InputContractError, "source_blob_mismatch"):
            self.prepare(source_manifest=path)

    def test_prepared_data_tampering_is_detected(self):
        self.prepare()
        (self.root / "prepared/public/train.csv").write_text("changed")
        with self.assertRaisesRegex(adapter.InputContractError, "artifact_integrity_mismatch"):
            adapter.verify_bundle(self.root / "prepared")

    def test_foreign_run_event_is_detected(self):
        self.prepare()
        path = self.root / "prepared/events.jsonl"
        lines = path.read_text().splitlines()
        event = json.loads(lines[2])
        event["run_id"] = "foreign-run"
        lines[2] = json.dumps(event)
        path.write_text("\n".join(lines) + "\n")
        with self.assertRaisesRegex(adapter.InputContractError, "event_run_mismatch"):
            adapter.verify_bundle(self.root / "prepared")

    def test_existing_output_is_preserved(self):
        self.prepare()
        before = (self.root / "prepared/manifest.json").read_bytes()
        with self.assertRaises(FileExistsError):
            self.prepare()
        self.assertEqual(before, (self.root / "prepared/manifest.json").read_bytes())

    def test_duplicate_yaml_and_json_keys_are_rejected(self):
        for raw, yaml in [(b"a: 1\na: 2\n", True), (b'{"a":1,"a":2}', False)]:
            with self.subTest(yaml=yaml), self.assertRaises(adapter.InputContractError):
                adapter.parse(raw, yaml=yaml)

    def test_output_cannot_contaminate_source_task(self):
        with self.assertRaisesRegex(adapter.InputContractError, "output_inside_source_task"):
            adapter.prepare_task(task_root=self.task, matrix_file=self.matrix_file, out=self.task / "out")


if __name__ == "__main__":
    unittest.main()
