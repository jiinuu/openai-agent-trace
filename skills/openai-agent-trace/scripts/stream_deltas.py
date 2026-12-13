"""Local, opt-in reading of streamed Responses text. No model calls or uploads."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re

if __package__:
    from .streaming_transport import stream_report
else:
    from streaming_transport import stream_report


DELTA_FILE = "stream-deltas.jsonl"
KINDS = {
    "response.reasoning_summary_text.delta": "reasoning_summary",
    "response.output_text.delta": "output_text",
    "response.code_interpreter_call_code.delta": "code_interpreter_code",
    "response.function_call_arguments.delta": "function_arguments",
    "response.custom_tool_call_input.delta": "custom_tool_input",
}
INDEXES = ("sequence_number", "item_id", "output_index", "content_index", "summary_index")
LINKS = ("event_id", "run_id", "attempt_id", "call_id", "response_id", "event_type",
         "received_index", "received_at", "arrival_ns", "gap_ns", *INDEXES, "delta_kind", "delta_chars")
CREDENTIAL = re.compile(r"\b(?:sk-(?:proj-|svcacct-|admin-)?|ghp_|github_pat_|vcp_)[\w-]{16,}")


def body_hash(text):
    return hashlib.sha256(text.encode("utf-8", errors="surrogatepass")).hexdigest()


def describe(event):
    """Public receipt fields and a separate private string, for SDK and wire events."""
    get = event.get if isinstance(event, dict) else lambda key: getattr(event, key, None)
    kind, delta = get("type"), get("delta")
    fields = {"event_type": kind, **{key: get(key) for key in INDEXES if get(key) is not None}}
    if isinstance(delta, str):
        fields["delta_chars"] = len(delta)
        if kind in KINDS:
            fields["delta_kind"] = KINDS[kind]
            return fields, delta
    return fields, None


def _lines(path):
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError("invalid_record")
            yield row


def audit_deltas(directory, receipts, *, collect=False):
    """Match every expected private row to its public receipt, even across interleaved calls."""
    expected = {r["event_id"]: r for r in receipts if r.get("delta_kind")}
    path = Path(directory) / DELTA_FILE
    counts, values, issues = Counter(), {}, Counter()
    if path.is_file():
        try:
            for row in _lines(path):
                receipt = expected.pop(row.get("event_id"), None)
                if receipt is None:
                    issues["unexpected_or_duplicate"] += 1
                    continue
                delta = row.get("delta")
                if (any(row.get(k) != receipt.get(k) for k in LINKS)
                        or not isinstance(delta, str)
                        or row.get("delta_sha256") != body_hash(delta)
                        or (len(delta) != receipt["delta_chars"] and "[REDACTED_CREDENTIAL]" not in delta)):
                    issues["invalid_body_or_link"] += 1
                    continue
                counts[receipt["delta_kind"]] += 1
                if collect:
                    values[row["event_id"]] = delta
        except (OSError, ValueError, KeyError, TypeError):
            issues["unreadable_delta_log"] += 1
    if expected:
        issues["missing_body"] = len(expected)
    return {"counts": dict(counts), "issues": dict(issues)}, values


def _legacy_events(directory, rows):
    """Read existing private raw events for pre-0.5 captures only."""
    wanted = {r["event_id"]: r for r in rows if r.get("event_type") in KINDS and not r.get("delta_kind")}
    if not wanted:
        return {}
    events = {}
    if (directory / "bodies.jsonl").is_file():
        for body in _lines(directory / "bodies.jsonl"):
            key = body.get("event_id")
            if key in wanted and "event" in body["parts"]:
                events[key] = json.loads(body["parts"]["event"]["text"])
    if __package__:
        from .boundary_trace import read_body
    else:
        from boundary_trace import read_body
    for key, row in wanted.items():
        if "body_ref" in row:
            events[key] = read_body(directory, row)
    return events


def replay(journal, *, call_id=None):
    """Reassemble by output part in receipt order. Never append .done or terminal text."""
    journal = Path(journal)
    if journal.is_dir():
        journal /= "events.jsonl"
    directory = journal.parent
    rows = [r for r in _lines(journal) if r.get("kind") in ("stream_receipt", "stream_end")]
    check, values = audit_deltas(directory, rows, collect=True)
    issues = Counter(check["issues"])
    if call_id is not None:
        rows = [r for r in rows if r.get("call_id") == call_id]
    calls = list(dict.fromkeys(r["call_id"] for r in rows))
    reports = stream_report(rows, calls)
    if not calls:
        issues["no_stream"] += 1
    for report in reports:
        if (not report["end_count_matches"] or not report["receipt_order_valid"]
                or report["terminal"] != "response.completed"
                or any(report[k] != 0 for k in ("sequence_gaps", "duplicate_receipts", "out_of_order"))):
            issues["partial_or_unverified_stream"] += 1
    legacy = _legacy_events(directory, rows)
    parts, counts, responses = {}, Counter(), {}
    for row in rows:
        if row.get("response_id"):
            responses[row["call_id"]] = row["response_id"]
        if row.get("event_type") not in KINDS:
            continue
        eid = row["event_id"]
        if row.get("delta_kind"):
            if eid not in values:
                continue
            text = values[eid]
        else:
            meta, text = describe(legacy.get(eid, {}))
            if text is None or meta["event_type"] != row["event_type"]:
                issues["missing_legacy_body"] += 1
                continue
            row = {**row, **meta}
        fields = {k: row.get(k) for k in ("run_id", "attempt_id", "call_id", "item_id", "output_index",
                                           "content_index", "summary_index", "delta_kind")}
        fields["response_id"] = responses.get(row["call_id"])
        part = parts.setdefault(tuple(fields.values()), {**fields, "pieces": [], "event_ids": []})
        part["pieces"].append(text)
        part["event_ids"].append(eid)
        counts[row["delta_kind"]] += 1
    for part in parts.values():
        # A credential can span multiple SSE frames. Sanitize again after joining.
        part["text"] = CREDENTIAL.sub("[REDACTED_CREDENTIAL]", "".join(part.pop("pieces")))
    return {"status": "partial" if issues else "complete", "issues": dict(issues),
            "calls": len(calls), "chunks": dict(counts), "segments": list(parts.values())}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("journal", type=Path, help="Trace directory or path to its event journal")
    parser.add_argument("--call-id")
    parser.add_argument("--out", type=Path, help="Create a new private JSON file containing the reconstructed text")
    args = parser.parse_args(argv)
    try:
        report = replay(args.journal, call_id=args.call_id)
        if args.out:
            with open(args.out, "x", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)) as handle:
                json.dump(report, handle, ensure_ascii=False, indent=2)
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.exit(2, f"Unable to read the trace or create the output ({type(error).__name__}).\n")
    print(json.dumps({**report, "segments": len(report["segments"])}))
    return int(report["status"] != "complete")


if __name__ == "__main__":
    raise SystemExit(main())
