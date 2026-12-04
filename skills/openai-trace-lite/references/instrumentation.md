# Model-call instrumentation

Instrument the existing OpenAI client/transport boundary. The harness continues to own Python/tool execution, worker state, task records and evaluation. Reuse existing exact model records instead of starting another body logger.

| Observation | Source and interpretation |
|---|---|
| Run/trial/attempt/call identity | Existing harness IDs; a batch run_id is not necessarily one execution |
| Requested model, reasoning, tools, storage, limits and input reference | Actual outgoing request, not a proposed configuration |
| Provider request ID | SDK response._request_id or allowlisted x-request-id header |
| Response ID, returned model, status and incomplete reason | Same response delivered to the application; HTTP success and completion differ |
| Official summary | output[] reasoning items, then summary[] summary_text entries; empty is a real state |
| Usage | Input/output/total plus cached-input and reasoning details; missing is unknown |
| Model-call duration | Monotonic time around the existing call, not total task or hidden internal branch time |
| API failure | Safe exception class, HTTP status/code and available request ID; never print the provider error body |
| Stream | Existing ordered SSE receipts and observed terminal event; never consume the iterator twice |

Reasoning tokens are part of output usage and cached tokens are part of input usage; do not add nested counts again. Native tool-request metadata does not prove executor activity.

For requested Platform Logs, explicitly set store=True. For supported reasoning settings, merge summary="auto" while retaining effort/mode. Preserve the chosen model and fixed protocol; check the selected model's support rather than changing it to get a summary. Retrieve the same stored response in the same project, and check actual nonempty returned summaries separately.

Existing Agents SDK runs already trace model calls. RunConfig(trace_include_sensitive_data=False) suppresses built-in model/function bodies; it does not sanitize custom span data. Redacted spans for official OpenAI endpoints can retain response IDs for correlation. Reuse these spans and keep existing exporters. Any extra custom span is limited to model-call IDs/status; do not add executor spans.

Verify that the instrumented request preserves input, model, tools, response format, reasoning, budgets and retry behavior, except explicitly selected storage/summary settings. Never send a second model request to inspect the first. Record recorder failure/overhead without replacing the original application exception.

- [Responses create](https://developers.openai.com/api/reference/resources/responses/methods/create)
- [Stored-response retrieval](https://developers.openai.com/api/reference/resources/responses/methods/retrieve)
- [Reasoning summaries](https://developers.openai.com/api/docs/guides/reasoning#reasoning-summaries)
- [Agents SDK tracing](https://openai.github.io/openai-agents-python/tracing/)

Reviewed 2026-12-04; verify the installed SDK and selected model before live changes.
