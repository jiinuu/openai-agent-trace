# Branch input and file traces

These opt-in helpers target one synchronous run per process and one tool action per model request. They do not call a provider or modify the model input. Treat local traces as private. File names and IDs can reveal sensitive information.

## Check a first request

From the skill's scripts directory, compare the recorded text with independently supplied values from the input builder. Use unique labels, each followed by two newlines and the exact value. Pass the expected canonical payload hash to check the full request.

```python
from branch_trace import inspect_input

recorded = {"input": "History\n\n[]\n\nFeedback\n\nCheck dates"}
parts = [("history", "History", "[]"), ("feedback", "Feedback", "Check dates")]
report = inspect_input(recorded, parts)
```

The report includes each section's SHA-256 and half-open byte range in the UTF-8 input. Preserve parent run, source request, original event IDs and input builder version in your own manifest. Check these identifiers before joining branches. A matching value alone does not identify its source.

## Observe Linux Docker tools

Use `file_access.attach_episode(engine, Workspace)` to wrap an existing engine accepting keyword arguments `output` (episode folder) and `transport` (a callable accepting payload, timeout and request_id). Write run_manifest.json with run_id before starting the workspace. Workspace must expose a running Docker container name in .container and tool(name, args, *, timeout=...). Only enable this for your own workspace. The class hook is process-wide while active. Do not share it between concurrent episodes. If using a separate code reader, put its reads outside the monitored tool interval.

The recorder runs a temporary unprivileged Python observer through docker exec under the existing container user. Use a non-root container with Python, Linux inotify, /input and /work. It stores intervals, file names and before/after hashes in file_access.jsonl on the host. It excludes snapshots. It adds overhead and shares the workspace resource limits. Compare runs with identical instrumentation.

## Link the records

Use `indexed(rows, "request_id")` on ordered request and response logs separately. Call `result = observe(events, requests, responses)`, then `link_files(result, file_rows, manifest, initial_files)`. The manifest needs run_id and public_sha256 keyed by relative input paths. initial_files maps relative work paths to their original text. Pass None for file_rows when monitoring was disabled.

- Tool events carry event, event_id, request_id, timestamp, name, args and result. Responses carry output items with function_call, call_id, name and serialized arguments.
- Later request payload.input items of type function_call_output contain the call_id and JSON output with event_id and tool_result. Inspect call_feedback_link for delivery positions and repeated flags. Tool execution and response delivery are separate.
- file_trace.records links to actions and consuming requests. Check issues and gaps before reporting. Same path and digest within a workspace show a repeated file read. This cannot tell which values affected the model's decision.

Memory-mapped access, new subdirectories, background processes, interrupted tools and watch limits can leave gaps. Reads within one tool window are grouped per path. File hashes are capped at 64 MiB total per scan with an inventory limit of 1,024 entries. Changes in the same window make read versions ambiguous. A missing record is not evidence of zero reads.
