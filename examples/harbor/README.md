# Harbor smoke task

This is a small diagnostic task for **skill injection and use**, not a scientific benchmark or a model-quality result. A native Codex agent reads the injected skill and uses its offline helper to audit a synthetic saved Responses object.

From the repository root, with Docker running, Harbor installed and the agent's API credentials already configured:

```sh
harbor run -p examples/harbor/response-audit -a codex -m openai/<available-model> --skill ./skills/openai-trace-lite --ak version=0.174.0 --ak reasoning_effort=low --ak reasoning_summary=auto --ak web_search=disabled
```

Replace `<available-model>` with a model available to your account. The native agent makes paid model calls; the saved-response helper does not. The image pins Codex CLI 0.174.0. The release was tested with Harbor 0.28.0.

The equivalent [job.yaml](job.yaml) uses `agents[].skills` to inject the local skill. From the repository root:

```sh
harbor run --config examples/harbor/job.yaml --print-config
harbor run --config examples/harbor/job.yaml --dry-run
harbor run --config examples/harbor/job.yaml
```

The dry run checks configuration and preflight; it does not replace the actual Docker trial. For a remote skill, replace the local skill entry with the pinned full subdirectory URL documented in the repository README.

The verifier checks:

- response/request identity, HTTP status and exact usage from the fixture;
- returned summary availability and a separate local summary extract;
- a rootless attachment to the specified trace and its local validation;
- exclusion of tool arguments and summary text from metadata and the attachment.

Inspect Harbor's native trajectory as well: verifier success alone does not prove the agent read `SKILL.md` or invoked the helper. Keep the skill source digest, the actual tool commands and the verifier result together.

This test does **not** establish live Responses storage, a server-accepted Agents SDK export, hosted UI rendering, all-host compatibility or benchmark performance. Skill-injected tasks are a separate evaluation condition. The image and task contain only synthetic data, with no credentials bundled.
