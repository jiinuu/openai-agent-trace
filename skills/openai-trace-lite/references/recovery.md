# Missing model records

Start from existing records; do not rerun a model, task or evaluator to repair observability.

| Symptom | Check | Valid conclusion |
|---|---|---|
| Missing Responses Log | Outgoing store flag, response ID, project, access and retention | Retrieved, or explicitly unavailable |
| Summary absent | Requested setting and returned reasoning summary array | returned or not_returned; never substitute prose/encrypted content |
| SDK span absent | Existing tracing/export/flush receipt and destination | ACK, read-back and rendered are distinct |
| Failure before response | Logical call ID, attempt and safe error metadata | Response ID/usage can be unknown |
| Repeated viewer records | Call/request/response identity | One logical call, separate HTTP attempts |
| Interrupted stream | Captured ordered receipts and terminal state | Partial or terminal-unobserved |

The bundled response-report helper handles saved Responses-shaped documents, not arbitrary HTTP error logs. It emits metadata only; full model bodies stay in the existing private artifact.

From this skill directory:

~~~sh
python scripts/trace_artifacts.py response-report assets/synthetic_response.json
python scripts/trace_artifacts.py response-report RESPONSE.json --summary-out LOCAL_SUMMARY.json
~~~

Summary extraction is explicit, only writes when a nonempty summary exists, and does not overwrite an existing output.

plan-summary-span prepares a local deterministic attachment for an already recorded response and an existing trace. --include-summary-text explicitly includes the saved text. check-payload --existing-trace-id checks structure without resending a trace root. Neither command uploads or proves API acceptance.

After any separately authorized export, retain the real receipt and verify its destination. A planned span is not a stored/rendered span.
