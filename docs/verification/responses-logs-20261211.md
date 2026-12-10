# Responses Logs coverage verification — 2026-12-11

Extended skill version: **0.3.2**. This patch closes the live V3 request-policy gap while preserving an explicit original-settings mode. Private repository source, credentials, response IDs and raw request/response/code bodies are not published here.

## What changed

- `scripts/responses_logging.py` defines one storage/summary policy. The SDK `call_responses` helper and live V3 attachment both use it.
- The actual configured payload passes through `ObservedTransport` before the original provider is called once. The native V3 source files are not edited.
- Live Luna defaults to `store=true` and an `auto` summary request when reasoning is configured and effort is not `none`. Explicit summary choices and model/effort/mode/tools/budgets are preserved.
- Mock calls and explicit `--preserve-response-settings` mode keep the original payload. Passive `ObservedTransport` alone remains non-mutating.
- `observer.responses-logs.json` separates requested settings, returned summary availability and remote retrieval. A receipt alone does not prove server storage.

## Verification

| Check | Observed result |
|---|---|
| Offline tests | 83 run: 82 passed, 1 Windows symlink-permission skip |
| Skill format | `quick_validate.py` passed |
| Real frozen V3 CLI + synthetic HTTP | Off and preserve-mode requests/responses equal; 6 platform-mode requests changed only expected storage/summary settings |
| Preserve-mode identity | Original caller payload, model, effort/mode, tools and timeout preserved; no additional retry |
| Live model | Actual OpenAI Responses API · `gpt-6-luna` · low |
| Live environment | Actual Docker, isolated non-network workspace; synthetic task, not a benchmark |
| Requests / responses | 2 / 2 |
| Storage requests | `store=true` on both actual outbound requests |
| Stored response read-back | 2 / 2 matching IDs with returned `store=true` |
| Summary requests | `summary=auto` on both actual requests |
| Summary bodies | Empty/absent on both returned and retrieved responses; this is recorded separately from collection failure |
| Python execution | 2 executions; intentional error → feedback in next request → repaired execution |
| Native result integrity | Both Python results exactly matched the original runner's results |
| Measured tokens | 3,036 across 2 actual model calls; monetary cost not estimated |
| Hosted OpenAI web UI | Not inspected; server retrieval is independently verified |

The read-back step retrieves the two existing responses and does not generate another response. Unsupported requests are not retried with storage or summary silently removed. Internal chain-of-thought is not exposed.

The offline CLI fixture deliberately ends at its call limit. It verifies integration and payloads, not task success. The live diagnostic intentionally induces one error and uses a synthetic decision rule; it is not evidence of manufacturing or ClinTox predictive performance. Existing experiment artifacts were preserved.

## Reproduce

From the extended skill directory:

```sh
python -m unittest discover -s tests -v
python scripts/verify_trace_boundary.py --out NEW_OFFLINE_DIR --v3-root REVIEWED_V3_SOURCE --source-manifest PRIVATE_SOURCE_MANIFEST
```

An authorized operator with the reviewed V3 source, existing credentials and a trusted Docker image may run:

```sh
python scripts/live_v3_trace_smoke.py --allow-live --v3-root REVIEWED_V3_SOURCE --source-manifest PRIVATE_SOURCE_MANIFEST --env-file EXISTING_ENV --image TRUSTED_IMAGE --out NEW_PRIVATE_DIR
```

The output is kept private. `verification.json` contains response IDs and per-response retrieval receipts; the public report intentionally omits IDs and bodies. The V3 source manifest and source availability remain prerequisites.
