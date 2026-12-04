"""Offline PR45 task preparation. Does not run or modify the V3 agent.

Public inputs are copied byte-for-byte. Full cards stay outside the public
mount. Runtime compatibility remains blocked until the staged integration is
reviewed; a successful preparation is never reported as a successful trial.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import sys
from uuid import uuid4

if __package__:
    from . import trace_runtime
else:
    import trace_runtime

TraceLog = trace_runtime.TraceLog

VERSION = "0.1.0"
SCHEMA = "openai-agent-trace/task-input/1"
PR45_COMMIT = "94b23fc1a4dad1fa5f18e81b20ece5c80a2c8fba"
V3_COMMIT = "a6fb4832a647aae7af215d20601c4719e1e86c47"
PUBLIC_FIELDS = ("task_id", "objective", "input_contract", "unit_contract",
                 "output_contract", "execution_contract", "constraints")
TASKS = {"kamp-diecasting-quality@v1": ("kamp_diecasting", "casting", "label"),
         "kamp-molding-quality@v1": ("kamp_molding", "injection", "defect")}
RESOURCES = {"train.csv", "test_inputs.csv", "data_dictionary.md", "decision_report_schema.json"}


class InputContractError(ValueError):
    pass


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def blob(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InputContractError("duplicate_mapping_key")
        result[key] = value
    return result


def parse(raw, *, yaml=False):
    if not yaml:
        return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_pairs)
    import yaml as pyyaml
    class UniqueLoader(pyyaml.SafeLoader):
        pass
    def mapping(loader, node):
        return unique_pairs([(loader.construct_object(k), loader.construct_object(v))
                             for k, v in node.value])
    UniqueLoader.add_constructor(pyyaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)
    try:
        return pyyaml.load(raw.decode("utf-8-sig"), Loader=UniqueLoader)
    except pyyaml.YAMLError:
        raise InputContractError("malformed_yaml") from None


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def checked_file(root, relative):
    if not isinstance(relative, str):
        raise InputContractError("invalid_resource_path")
    rel = PurePosixPath(relative)
    if (rel.is_absolute() or not rel.parts or any(p in {".", "..", "evaluator", "scripts", "private", "gold"}
                                               for p in rel.parts) or "\\" in relative or ":" in relative):
        raise InputContractError("unsafe_resource_path")
    path = root.joinpath(*rel.parts)
    if not path.resolve().is_relative_to(root.resolve()):
        raise InputContractError("resource_escapes_root")
    if path.resolve() != path.absolute():
        raise InputContractError("linked_resource")
    for part in [path, *path.parents]:
        if part == root.parent:
            break
        if part.is_symlink() or getattr(part, "is_junction", lambda: False)():
            raise InputContractError("linked_resource")
    if not path.is_file():
        raise InputContractError("missing_resource")
    return path


def attest(manifest_path, commit, files):
    if manifest_path is None:
        return {"status": "unattested", "declared_commit": commit}
    manifest = parse(Path(manifest_path).read_bytes())
    if manifest.get("head", manifest.get("commit")) != commit:
        raise InputContractError("source_commit_mismatch")
    expected = {f["path"]: f["git_blob_sha"] for f in manifest["files"]}
    if any(expected.get(name) != blob(raw) for name, raw in files.items()):
        raise InputContractError("source_blob_mismatch")
    return {"status": "matched_supplied_manifest", "declared_commit": commit,
            "checked_files": {k: blob(v) for k, v in files.items()},
            "manifest_sha256": digest(Path(manifest_path).read_bytes()), "remote_ref_checked": False}


def inspect_csv(raw, keys, *, labeled):
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
    fields = reader.fieldnames or []
    if len(fields) != len(set(fields)) or not set(keys) <= set(fields):
        raise InputContractError("invalid_csv_columns")
    if labeled and "defect" not in fields:
        raise InputContractError("training_label_missing")
    if not labeled and {"defect", "label"} & set(fields):
        raise InputContractError("test_label_present")
    seen = set()
    count = 0
    for row in reader:
        if None in row or any(v is None for v in row.values()):
            raise InputContractError("malformed_csv_row")
        key = tuple(row[k] for k in keys)
        if any(not k for k in key) or key in seen:
            raise InputContractError("duplicate_or_empty_unit_key")
        if labeled and row["defect"] not in {"0", "1"}:
            raise InputContractError("nonbinary_training_label")
        seen.add(key)
        count += 1
    if not count:
        raise InputContractError("empty_csv")
    return {"columns": fields, "rows": count, "key_fields": keys, "unique_keys": len(seen)}


def compatibility(card, headers, v3_root=None, v3_manifest=None):
    """Inspect saved code/config only; never import the harness or run its checks."""
    report = {"status": "not_checked", "launch_allowed": False,
              "reason": "stage1_preparation_only", "harness_commit": V3_COMMIT,
              "protocol_changes_applied": False}
    if v3_root is None:
        return report
    folder, profile, label = TASKS[card["task_id"]]
    names = ["science_agent_v2/tasks.py", "science_agent_v2/runner.py", "science_agent_v3/cli.py",
             "science_agent_v3/contracts.py", "science_agent_v3/lifecycle.py",
             f"science_agent_v3/contracts/tasks/{profile}.json",
             f"kamp_rq2/task_cards/{card['task_id']}.json"]
    sources = {name: checked_file(Path(v3_root).resolve(), name).read_bytes() for name in names}
    report["source_attestation"] = attest(v3_manifest, V3_COMMIT, sources)
    native = parse(sources[names[-1]])
    config = parse(sources[names[-2]])
    report.update(status="blocked_pending_integration_review", profile=profile,
                  source_sha256={k: digest(v) for k, v in sources.items()},
                  key_fields_match=native["unit_contract"]["key_fields"] == card["unit_contract"]["key_fields"],
                  label_field={"pr45": "defect", "v3": label, "direct_match": label in headers},
                  units={"pr45_output": card["unit_contract"]["output_unit"],
                         "v3_prediction": config["public_spec"]["prediction_unit"],
                         "equivalence_verified": False},
                  additional_v3_outputs=["prediction_scores.csv"],
                  additional_v3_prompt_evidence=["splits.csv", "validation_predictions.csv", "decision_rule.json"],
                  blockers=["V3 loader selects internal JSON cards, not this public view",
                            "V3 prompt and Gate evidence requirements need explicit review",
                            "PR45 and V3 final evaluation semantics must remain separate",
                            "runtime delivery and path mapping are not implemented in stage 1"])
    if label not in headers:
        report["blockers"].append("V3 public training parser expects a different label column")
    return report


def prepare_task(*, task_root, matrix_file, out, level="task_card", source_commit=PR45_COMMIT,
                 source_manifest=None, v3_root=None, v3_manifest=None):
    task_root, matrix_file, out = Path(task_root).resolve(), Path(matrix_file).resolve(), Path(out).resolve()
    if out.is_relative_to(task_root):
        raise InputContractError("output_inside_source_task")
    out.mkdir(parents=True, exist_ok=False)
    run_id = "prep-" + uuid4().hex
    trace = TraceLog(out / "events.jsonl", run_id, run_id + "-input", "task-input-preparation")
    try:
        with trace.span("task_input_prepare", adapter_version=VERSION) as (span_id, outcome):
            matrix_raw, card_raw = matrix_file.read_bytes(), (task_root / "task_card.yaml").read_bytes()
            matrix, card = parse(matrix_raw), parse(card_raw, yaml=True)
            if not isinstance(matrix, dict) or not isinstance(card, dict):
                raise InputContractError("invalid_contract_object")
            task_id = card.get("task_id")
            if task_id not in TASKS or matrix.get("task_id") != task_id:
                raise InputContractError("task_identity_mismatch")
            folder = TASKS[task_id][0]
            if matrix.get("task_card") != f"dataset/{folder}/task_card.yaml":
                raise InputContractError("matrix_card_path_mismatch")
            levels = [x for x in matrix.get("domain_levels", []) if x.get("id") == level]
            if len(levels) != 1:
                raise InputContractError("unknown_or_duplicate_domain_level")
            visible = levels[0].get("agent_visible")
            if not isinstance(visible, list) or len(visible) != len(set(visible)) or set(visible) != set(PUBLIC_FIELDS):
                raise InputContractError("invalid_public_field_allowlist")
            if set(card) != {*PUBLIC_FIELDS, "evaluation_contract"}:
                raise InputContractError("unsupported_card_fields")
            view = {k: card[k] for k in visible}
            if card["input_contract"]["root"] != "./input" or card["output_contract"]["root"] != "./submission":
                raise InputContractError("unsupported_contract_roots")
            resources = [x["path"] for x in card["input_contract"]["resources"]]
            if len(resources) != len(set(resources)) or set(resources) != RESOURCES:
                raise InputContractError("unsupported_resource_inventory")
            public_source = task_root / "input"
            inventory = {p.relative_to(public_source).as_posix() for p in public_source.rglob("*") if p.is_file() or p.is_symlink()}
            if inventory != set(resources):
                raise InputContractError("undeclared_public_file")
            data = {name: checked_file(public_source, name).read_bytes() for name in resources}
            keys = card["unit_contract"]["key_fields"]
            if not isinstance(keys, list) or not keys or len(keys) != len(set(keys)):
                raise InputContractError("invalid_key_fields")
            csv_info = {name: inspect_csv(data[name], keys, labeled=name == "train.csv")
                        for name in ("train.csv", "test_inputs.csv")}
            parse(data["decision_report_schema.json"])
            selected_sources = {f"dataset/{folder}/task_card.yaml": card_raw,
                                f"benchmark/{matrix_file.name}": matrix_raw,
                                **{f"dataset/{folder}/input/{k}": v for k, v in data.items()}}
            attestation = attest(source_manifest, source_commit, selected_sources)
            trace.emit("task_source_validated", parent_span_id=span_id, task_id=task_id,
                       attestation=attestation["status"], source_commit=source_commit)
            private = out / "private"
            private.mkdir()
            (private / "task_card.source.yaml").write_bytes(card_raw)
            (private / "matrix.source.json").write_bytes(matrix_raw)
            write_json(out / "task_card.agent.json", view)
            trace.emit("task_public_view_created", parent_span_id=span_id, task_id=task_id,
                       artifact_ref="task_card.agent.json", fields=visible,
                       sha256=digest((out / "task_card.agent.json").read_bytes()),
                       delivery_state="prepared_not_sent")
            (out / "public").mkdir()
            for name, raw in data.items():
                (out / "public" / name).write_bytes(raw)
                trace.emit("public_input_materialized", parent_span_id=span_id,
                           artifact_ref="public/" + name, sha256=digest(raw), bytes=len(raw))
            report = compatibility(card, csv_info["train.csv"]["columns"], v3_root, v3_manifest)
            write_json(out / "compatibility.json", report)
            protected_files = {p.relative_to(out).as_posix(): digest(p.read_bytes()) for p in out.rglob("*")
                               if p.is_file() and p.name != "events.jsonl"}
            manifest = {"schema": SCHEMA, "adapter_version": VERSION, "run_id": run_id,
                        "observer_source_sha256": {p.name: digest(p.read_bytes()) for p in
                                                   (Path(__file__), Path(trace_runtime.__file__))},
                        "stage": "input_preparation", "preparation_status": "prepared", "launch_allowed": False,
                        "task_id": task_id, "domain_level": level, "visible_fields": visible,
                        "source_attestation": attestation, "files_sha256": protected_files,
                        "csv": csv_info, "public_mount": "public", "model_card_ref": "task_card.agent.json",
                        "runtime": {"api_calls": 0, "python_executions": 0, "docker_executions": 0,
                                    "delivery": "not_sent", "collectors": "not_exported"},
                        "path_mapping_proposal": {"./input": "/input (read-only)",
                                                  "./submission": "/work (requires runner integration)"}}
            write_json(out / "manifest.json", manifest)
            trace.emit("task_inputs_prepared", parent_span_id=span_id, task_id=task_id,
                       manifest_ref="manifest.json", launch_allowed=False)
            outcome.update(status="prepared", launch_allowed=False)
        trace.finish("prepared", launch_allowed=False)
        if trace.failed_writes:
            raise InputContractError("trace_write_failed")
        verify_bundle(out)
        return manifest
    except BaseException as error:
        write_json(out / "failure.json", {"status": "preparation_failed", "error_type": type(error).__name__,
                                         "reason": str(error) if isinstance(error, InputContractError) else "see_source_contract"})
        trace.finish("preparation_failed", error_type=type(error).__name__)
        raise


def verify_bundle(out):
    out = Path(out).resolve()
    if (out / "failure.json").exists():
        raise InputContractError("preparation_failed")
    manifest = parse((out / "manifest.json").read_bytes())
    if manifest.get("schema") != SCHEMA or manifest.get("launch_allowed") is not False:
        raise InputContractError("invalid_preparation_manifest")
    for name, expected in manifest["files_sha256"].items():
        # Private source evidence is intentionally outside the public mount.
        path = out.joinpath(*PurePosixPath(name).parts)
        if (path.is_symlink() or path.resolve() != path.absolute() or not path.resolve().is_relative_to(out)
                or digest(path.read_bytes()) != expected):
            raise InputContractError("artifact_integrity_mismatch")
    public_files = {p.relative_to(out / "public").as_posix() for p in (out / "public").rglob("*") if p.is_file() or p.is_symlink()}
    if public_files != RESOURCES:
        raise InputContractError("public_inventory_mismatch")
    view = parse((out / "task_card.agent.json").read_bytes())
    original = parse((out / "private/task_card.source.yaml").read_bytes(), yaml=True)
    if view != {k: original[k] for k in PUBLIC_FIELDS}:
        raise InputContractError("public_view_mismatch")
    events = [parse(line.encode()) for line in (out / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    if not events or any(x["run_id"] != manifest["run_id"] for x in events):
        raise InputContractError("event_run_mismatch")
    ids = [x["event_id"] for x in events]
    if len(ids) != len(set(ids)):
        raise InputContractError("duplicate_event_id")
    starts = {x["event_id"] for x in events if x["kind"] == "span_start"}
    ends = [x["span_id"] for x in events if x["kind"] == "span_end"]
    if (len(starts) != 1 or set(ends) != starts or len(ends) != 1
            or any(x.get("status") != "prepared" for x in events if x["kind"] == "span_end")):
        raise InputContractError("unpaired_preparation_span")
    expected_counts = {"task_source_validated": 1, "task_public_view_created": 1,
                       "public_input_materialized": 4, "task_inputs_prepared": 1}
    for kind, count in expected_counts.items():
        rows = [x for x in events if x["kind"] == kind]
        if len(rows) != count or any(x.get("parent_span_id") not in starts for x in rows):
            raise InputContractError("missing_or_unbound_preparation_event")
    if not events[-1]["kind"] == "collector_health" or events[-1].get("failed_writes") != 0:
        raise InputContractError("trace_not_healthy")
    return {"status": "verified", "run_id": manifest["run_id"], "events": len(events),
            "public_files": len(public_files), "public_fields": len(view), "launch_allowed": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("--task-root", type=Path, required=True)
    prep.add_argument("--matrix-file", type=Path, required=True)
    prep.add_argument("--out", type=Path, required=True)
    prep.add_argument("--level", default="task_card")
    prep.add_argument("--source-commit", default=PR45_COMMIT)
    prep.add_argument("--source-manifest", type=Path)
    prep.add_argument("--v3-root", type=Path)
    prep.add_argument("--v3-manifest", type=Path)
    verify = commands.add_parser("verify")
    verify.add_argument("--out", type=Path, required=True)
    args = vars(parser.parse_args(argv))
    command = args.pop("command")
    try:
        result = prepare_task(**{k.replace("-", "_"): v for k, v in args.items()}) if command == "prepare" else verify_bundle(args["out"])
        print(json.dumps({k: result[k] for k in ("run_id", "launch_allowed")}
                         | {"status": result.get("preparation_status", result.get("status"))}, ensure_ascii=True))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(json.dumps({"status": "failed", "error_type": type(error).__name__}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
