# Model-call evidence

Use one row per logical model call and retain the harness's trial/attempt identity. HTTP attempts and SSE receipts belong beneath that call.

| Question | Minimum evidence |
|---|---|
| What was requested? | Actual model request or verified private reference |
| Did a response return? | Observed response ID/status and matching request ID when available |
| Is it stored? | store=true on the request plus same-project retrieval |
| Did a summary return? | Nonempty summary_text in a saved reasoning item's summary array |
| What usage is known? | Original usage; unknown is not zero and nested counts are not additional tokens |
| Was it visible online? | Observed matching response/span page, separate from exporter ACK |
| Why did a call fail? | Safe observed API failure metadata, not an invented response or hidden reasoning |

Python/tool execution, stdout/stderr, artifact validity and final task scores remain in Harbor or the caller's harness. Link to those records when useful; do not capture them again. Generated code in a model response remains model output and is not evidence that it ran.

A handoff includes IDs, requested settings, observed status, summary availability, usage and private-record references. Synthetic parsing tests do not prove live storage, provider delivery, model behavior or hosted UI rendering.
