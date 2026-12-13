"""Opt-in live Luna + Docker trace diagnostic using the reviewed V3 engine.

Uses synthetic public data and the V3 entry module's existing run_episode,
provider and DockerWorkspace. It does not run the manufacturing benchmark,
V3 scientific gates or an evaluator. Output directories are never overwritten.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import re
import time
import urllib.parse
import urllib.request

if __package__:
    from .boundary_trace import audit_boundary, read_body
    from .execution_trace import audit_execution
    from .v3_trace_launcher import load_v3, attach_cli
    from .responses_logging import verify_stored_response
    from .streaming_transport import StreamingTransport
else:
    from boundary_trace import audit_boundary, read_body
    from execution_trace import audit_execution
    from v3_trace_launcher import load_v3, attach_cli
    from responses_logging import verify_stored_response
    from streaming_transport import StreamingTransport


INSTRUCTION = """This is a small TRACE INTEGRATION DIAGNOSTIC on synthetic data, not a benchmark.
Use only Python's standard library and exactly the following two-step diagnostic:
1. On your FIRST model call, use submit_program with a program that prints
TRACE_BEFORE_FAILURE and then raises ValueError('TRACE_DIAGNOSTIC_ERROR').
This deliberate failure tests error collection. Do not create valid predictions on this first call.
2. After receiving that actual execution error, use submit_program with a corrected complete program.
The corrected program must parse --input_dir and --output_file, read train.csv and test_inputs.csv,
write predictions.csv for every test unit_id with columns task_id,unit_id,predicted_label,
use sensor_a > 0 for predicted_label, print TRACE_RECOVERY_OK to stdout, and print
TRACE_DIAGNOSTIC_WARNING to stderr while exiting successfully. Task_id must match this card.
Use an empty requirements_txt. Do not repeat the deliberate failure. Both programs must be
real runnable code, not prose. Final submission should end the diagnostic.
"""


def rows(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines()]


def verify(out, *, live=True):
    boundary = out / "observer"
    native = rows(out / "run/events.jsonl")
    model_events = rows(boundary / "events.jsonl")
    model = audit_boundary(boundary, harness_events=native)
    call_ids = {r["call_id"] for r in model_events if r["kind"] == "boundary_request"}
    execution = audit_execution(out / "observer-execution", call_ids)
    execution_rows = rows(out / "observer-execution/events.jsonl")
    parts = {}
    for body in rows(out / "observer-execution/bodies.jsonl"):
        parts.setdefault(body["event_id"], {}).update({k: v["text"] for k, v in body["parts"].items()})
    python = [r for r in execution_rows if r.get("kind") == "span_end" and r.get("tool_name") == "execute_python"]
    compared = 0
    for operation in python:
        returned = json.loads(parts[operation["span_id"]]["result"])
        # submit_program aggregates two file writes and this execution result.
        native_tool = [r for r in native if r.get("event") == "tool" and r.get("request_id") == operation["call_id"]]
        if len(native_tool) != 1 or native_tool[0]["result"] != returned:
            raise ValueError("Python output differs from the native runner result")
        compared += 1
    errors = [r for r in python if r["status"] == "error"]
    recovered = [r for r in python if r["status"] == "ok"]
    actual_error_seen = any("TRACE_DIAGNOSTIC_ERROR" in parts[r["span_id"]]["result"] for r in errors)
    actual_success_seen = any("TRACE_RECOVERY_OK" in parts[r["span_id"]]["result"] and
                              "TRACE_DIAGNOSTIC_WARNING" in parts[r["span_id"]]["result"] for r in recovered)
    error_ids = {r["call_id"] for r in errors}
    feedback = [r for r in model_events if r.get("kind") == "feedback_in_transport_input" and
                r.get("producer_call_id") in error_ids]
    response_ids = [r["response_id"] for r in model_events if r.get("kind") == "boundary_response"]
    payloads = [read_body(boundary, r) for r in model_events if r.get("kind") == "boundary_request"]
    result = json.loads((out / "run/run_result.json").read_text(encoding="utf-8"))
    verified = (model["status"] == execution["status"] == "verified" and result["status"] == "submitted"
                and actual_error_seen and actual_success_seen and bool(feedback)
                and len(python) == compared and execution["python_sources"] >= len(python))
    receipt = {"status": "verified" if verified else "incomplete",
               "scope": "live synthetic trace diagnostic" if live else "real Docker with synthetic model replies",
               "external_model_calls": model["calls"] if live else 0,
               "model": payloads[0]["model"] if payloads else None,
               "reasoning": payloads[0].get("reasoning") if payloads else None,
               "requests": model["calls"], "responses": model["responses"], "response_ids": response_ids,
               "python_executions": len(python), "exact_native_result_matches": compared,
               "deliberate_error_captured": actual_error_seen, "successful_recovery_captured": actual_success_seen,
               "error_feedback_links": len(feedback),
               "stored_response_requested": bool(payloads) and all(p.get("store") is True for p in payloads),
               "summary_requested_calls": sum((p.get("reasoning") or {}).get("summary") == "auto" for p in payloads),
               "model_audit": model, "execution_audit": execution,
               "native_status": result["status"], "usage": result["usage"],
               "manufacturing_benchmark": False, "scientific_gate_validation": False,
               "evaluator_run": False, "raw_data_exported": False}
    (out / "verification.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return receipt


class DiagnosticBlocked(BaseException):
    """Diagnostic-only cancellation before the native loop repeats a failed API call."""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-live", action="store_true")
    parser.add_argument("--v3-root", type=Path, required=True)
    parser.add_argument("--source-manifest", type=Path, required=True)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--image", default="python:3.11-slim")
    parser.add_argument("--model", default="gpt-6-luna")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if not args.allow_live:
        parser.error("This diagnostic calls the model; pass --allow-live explicitly")
    if args.out.exists():
        parser.error("Use a new output directory; existing results are preserved")
    module = load_v3(args.v3_root, args.source_manifest)
    from compat import credentials, docker_image
    from ledger import Limits
    from sandbox import DockerWorkspace
    from tasks import generate_synthetic, synthetic_card
    image = docker_image(args.image)
    previous_model = os.environ.get("OPENAI_MODEL")
    os.environ["OPENAI_MODEL"] = args.model
    try:
        key, model, endpoint = credentials(args.env_file)
    finally:
        if previous_model is None:
            os.environ.pop("OPENAI_MODEL", None)
        else:
            os.environ["OPENAI_MODEL"] = previous_model
    args.out.mkdir(parents=True, exist_ok=False)
    data = args.out / "synthetic-data"
    task_id = generate_synthetic(data, "signal", 41, 43)
    public = data / task_id / "public"
    card = synthetic_card(task_id)
    card["objective"]["statement"] = INSTRUCTION
    class DiagnosticStream(StreamingTransport):
        def __call__(self, payload, timeout):
            nonlocal count
            count += 1
            print(json.dumps({"phase": "live_model_call", "call": count}), flush=True)
            try:
                return super().__call__(payload, timeout)
            except RuntimeError as error:
                match = re.fullmatch(r"Responses API HTTP (\d{3})", str(error))
                raise DiagnosticBlocked(match.group(1) if match else "transport_error") from None
    count = 0
    transport = DiagnosticStream(key, endpoint)
    original = attach_cli(module, args.out / "observer")
    try:
        result = module.run_episode(card=card, adapter="synthetic", public=public, image=image,
                                    output=args.out / "run", policy="self-debug",
                                    limits=Limits(calls=4, tokens=40000, output_per_call=2500,
                                                  action_seconds=25, model_response_seconds=90),
                                    transport=transport, workspace_factory=DockerWorkspace,
                                    model=model, effort="low", origin="luna",
                                    provenance={"diagnostic": "trace-failure-recovery", "not_a_benchmark": True})
    except DiagnosticBlocked as error:
        receipt = {"status": "blocked", "http_status": str(error), "model_requests": count,
                   "successful_model_responses": 0, "raw_data_exported": False,
                   "automatic_retry": False}
        (args.out / "blocked.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(receipt), flush=True)
        return 2
    finally:
        module.run_episode = original
    receipt = verify(args.out)
    # Read back existing responses only; do not make another model request.
    from agent import NoRedirect
    opener = urllib.request.build_opener(NoRedirect())
    def retrieve(response_id):
        request = urllib.request.Request(endpoint.rstrip("/") + "/" + urllib.parse.quote(response_id, safe=""),
                                         headers={"Authorization": "Bearer " + key}, method="GET")
        with opener.open(request, timeout=30) as response:
            return json.load(response)
    stored = [verify_stored_response(retrieve, rid) for rid in receipt["response_ids"]]
    platform_verified = bool(stored) and all(r["verified"] for r in stored) and receipt["stored_response_requested"]
    receipt.update(stored_responses=stored, platform_logs_verified=platform_verified, hosted_ui="not_verified")
    if not platform_verified:
        receipt["status"] = "incomplete"
    (args.out / "verification.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: receipt[k] for k in ("status", "requests", "responses", "python_executions",
                                             "deliberate_error_captured", "successful_recovery_captured",
                                             "platform_logs_verified")}), flush=True)
    return int(receipt["status"] != "verified")


if __name__ == "__main__":
    raise SystemExit(main())
