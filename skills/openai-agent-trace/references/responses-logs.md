# Responses Logs: configure the request that is actually sent

`scripts/responses_logging.py` owns the shared request policy used by both paths below. It sets `store=true`; for an existing reasoning object with effort other than `none`, it fills a missing summary with `auto`. An explicit nonempty summary setting, model, effort, mode, tools, budgets and streaming choice are preserved. It does not guess reasoning support when no reasoning object exists. Unsupported settings or organization storage restrictions are reported; do not silently disable storage/summary or retry the model to make tracing pass.

## SDK loop

Use `trace_runtime.call_responses(existing_client, trace, call_id, **existing_params)`. Its `platform_logs=True` default applies the policy before logging and before the single SDK call. Set `platform_logs=False` only to preserve an explicitly chosen original/fixed-condition storage configuration. `observed_client_options(True)` additionally attaches HTTP request/response-header hooks; those hooks alone do not configure storage.

## Existing transport or V3

The V3 launcher applies the policy to `origin=luna` calls before `ObservedTransport` records the request. It then calls the original transport once. Mock calls are unchanged. `observer.responses-logs.json` records requested settings, provider IDs and returned summary availability; the bundle links that receipt. The original runner source and its historical files are not edited.

```sh
python SKILL/scripts/v3_trace_launcher.py --v3-root REPO --trace-out NEW_TRACE/observer -- run ORIGINAL_V3_ARGUMENTS
```

Explicit preserve mode, including reproduction of old `store=false` runs:

```sh
python SKILL/scripts/v3_trace_launcher.py --preserve-response-settings --v3-root REPO --trace-out NEW_TRACE/observer -- run ORIGINAL_V3_ARGUMENTS
```

For an existing synchronous non-V3 transport, explicitly compose `ResponsesLogTransport(ObservedTransport(original_transport, ...))`. `ObservedTransport` by itself remains a passive observer and does not change requests. Asynchronous and multi-provider loops need an adapter test; do not assume the V3-specific sequential call-ID mapping applies.

## Verification and limits

1. Inspect every actual recorded request: storage, effort/mode, summary setting and unchanged tools/budgets.
2. Inspect the response's `reasoning[].summary`: a requested summary can be absent/empty. It is not private internal CoT.
3. Retrieve an existing response by ID in the same project and check ID and returned `store`. `verify_stored_response(retrieve, response_id)` checks one read-back without generating a response. The complete-stack `verify-response` command also supports existing IDs.
4. Distinguish configuration, returned response, stored-response retrieval and hosted UI rendering. The V3 receipt initially says `not_retrieved`; it is not proof of remote storage. The opt-in live diagnostic performs read-back and saves its metadata in `verification.json`. It does not verify the hosted web UI.

Responses Logs storage sends the original request/output to OpenAI under its storage policy. This is separately scoped from metadata export to SDK/OTLP collectors. Logging settings are part of experiment provenance: 0.3.1 V3 runs preserved original settings, while 0.3.2 defaults live V3 runs to Platform Logs. Keep existing results and compare runs only with that difference disclosed.

Official references: [Responses store](https://developers.openai.com/api/reference/resources/responses/methods/create) and [reasoning summaries](https://developers.openai.com/api/docs/guides/reasoning#reasoning-summaries).
