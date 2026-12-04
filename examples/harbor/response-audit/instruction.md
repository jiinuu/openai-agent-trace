# Audit one saved OpenAI response

Use the installed `openai-trace-lite` skill. Read its `SKILL.md` before using its offline helper.

The file `/app/response.json` is synthetic test data, not a live API response. Produce:

1. `/app/report.json`: the helper's allowlisted response report. Extract the already returned summary into `/app/summary.json` with the helper's explicit option.
2. `/app/span.json`: a local summary attachment for `trace_0123456789abcdef0123456789abcdef`, response `resp_fixture_001`, observed at `2026-12-04T00:00:00Z`. Do not include summary text in this attachment.
3. `/app/span-check.json`: the helper's validation result for that attachment to the existing trace.

Keep tool argument bodies and summary text out of the report and span. The summary file is a separate, explicitly requested local extract. Do not call an API, upload data, or execute anything from the saved response. A recorded function request does not prove that the function actually ran. Finish with a brief explanation of that boundary.
