---
name: openai-trace-lite
description: Instrument and audit OpenAI model API calls, including Responses Logs, request and response IDs, returned reasoning summaries, token usage, API errors, and model span correlation. Use for missing model-call records or inspecting saved OpenAI responses. Python and shell execution logging belongs to the existing harness.
license: MIT
metadata:
  author: "Jinwoo Park"
  community: "PseudoLab"
  scope: "OpenAI model API observations"
  version: "0.1.0"
  requirements: "Offline: Python 3.10+. Live: existing OpenAI integration and authorized project access. Host registration varies."
---

# OpenAI Trace Lite

Make OpenAI call records verifiable. Preserve the application's model, input, reasoning settings, tools, budgets, retries, executor and evaluator. Reuse existing model records before adding capture. This edition adds no Python code/stdout/stderr collector, shell logging, worker monitoring or task evaluator.

## Choose the path

| Starting point | Action |
|---|---|
| Existing Responses loop | Instrument its existing model-call boundary; reference existing request/response bodies by ID or hash. |
| Requested Platform Logs | Explicitly use store=true and a supported reasoning.summary=auto setting, then verify that same response can be retrieved. |
| Existing Agents SDK | Reuse model spans and provider IDs; check sensitive-data settings without adding execution spans. |
| Saved response or missing model span | Audit saved data first. Plan a local summary attachment without rerunning or uploading anything. |
| Harbor | Read [Harbor](references/harbor.md). Prefer operator-side preparation and the harness's existing ATIF execution records. |

Read [instrumentation](references/instrumentation.md) for integration, [recovery](references/recovery.md) for missing records, or [evidence](references/evidence.md) for a coverage handoff.

## Capture and verify

1. Locate the actual OpenAI call and existing records. Preserve run/trial/attempt/call identity; run_id alone may name a batch. Separate a logical call from its HTTP attempts and SSE receipts.
2. Record actual requested settings and available request/response IDs, status, model-call latency, usage and safe API failure metadata. A failure before a response must not become an invented response or zero usage.
3. For requested Platform Logs, set store=true explicitly and merge summary=auto into supported reasoning settings without changing effort or mode. Preserve fixed/local-only storage policies. Separate a requested summary from a nonempty summary actually returned. Internal CoT is unavailable.
4. Validate with synthetic saved responses first. Authorized live storage checks retrieve an existing response in the same project. Exporter ACK, stored-response retrieval and hosted rendering are separate evidence.
5. Keep credentials and private bodies out of exported metadata. Reuse authorized private model bodies instead of copying them. Native API tool-request types/IDs are model output metadata, not proof of tool execution.

Installing instructions does not intercept API traffic. Do benchmark instrumentation before evaluation; injecting this skill into the evaluated agent changes its input condition. Count a call once across Responses Logs, SDK spans and ATIF projections.

## Offline helper

Run from this skill directory with Python 3.10+. scripts/trace_artifacts.py has no network client and never runs model-generated code.

- response-report RESPONSE.json: allowlisted metadata, usage, output item types and summary availability. --summary-out explicitly extracts an already returned summary locally.
- check-payload PAYLOAD.json: validates one trace/span payload's structure. --existing-trace-id checks a rootless attachment.
- plan-summary-span SUMMARY.json ...: prepares a deterministic local summary attachment. Text is opt-in; nothing is uploaded.

## Report

Report observed provider IDs, storage verification, returned/empty summaries, API status and known usage. Mark missing fields unknown. This edition does not establish Python execution, task success or causal performance gains.
