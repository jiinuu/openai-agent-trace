# OpenAI Agent Trace

**Extended skill 0.6.5** · [Branch input and file trace guide](skills/openai-agent-trace/references/branch-trace.md) · [Integration guide](skills/openai-agent-trace/references/host-observation.md)

- Link tool executions to later requests, separate repeat deliveries and compare observed Docker file versions.
- Read Responses streams from an existing HTTP request with no second POST.
- Keep text, official summaries and tool arguments separate. Detect interrupted responses.
- Trace Docker lifecycle events on the host for explicitly registered containers.
- Distinguish Docker OOM events from requested cleanup and reconcile retained events after interruption.

The Python SDK helper and V3 launcher still enable streaming by default.
Private `stream-deltas.jsonl` records contain official summary text, output text/code and tool input fragments.
Run `python skills/openai-agent-trace/scripts/stream_deltas.py TRACE_DIR` to verify them offline.
Use `stream=False` or `--no-stream` to reproduce a non-streaming run.
See [field meanings](skills/openai-agent-trace/references/trace-fields.md) and
[the real V3 casting verification](docs/verification/v3-stream-20261212.md).

Agent Skills for verifiable OpenAI model-call records. Start with the lightweight edition when your harness already records code and tool execution.

## Install

One-line installation for Codex, into the current project:

```sh
npx skills add jiinuu/openai-agent-trace --skill openai-trace-lite -a codex -y
```

Then ask:

> Use $openai-trace-lite to audit my existing OpenAI integration. Reuse its current execution logs. Check request/response IDs, storage, returned reasoning summaries, usage and safe API errors without changing the model, task, tools or retry policy.

Installation makes instructions available to the agent; it does not automatically intercept API calls. Other Agent Skills hosts need their own registration. The bundled offline helper needs only Python 3.10+; the installation command needs Node.js 22.20+.

## Choose an edition

**Cross-host extended skill:** Claude Code, Antigravity and Codex can use the same `SKILL.md` and Python helpers. See [installation and host boundaries](skills/openai-agent-trace/references/host-setup.md). The coding assistant that connects tracing and the application/model being traced are separate choices. Version 0.3.3 adds host-neutral setup; it does not claim automatic access to native host conversations or a universal runtime adapter.

| Edition | What it adds | When to use it |
|---|---|---|
| **[openai-trace-lite](skills/openai-trace-lite/SKILL.md)** | OpenAI call IDs, storage/summary checks, usage, safe API errors and model-span correlation; an offline saved-response helper | Harbor or another harness already owns execution records |
| **[openai-agent-trace](skills/openai-agent-trace/SKILL.md)** | Extended stack plus PR45 input preparation and V3 transport/workspace tracing | You need model and actual Python execution records |

**The lightweight edition has no Python code/stdout/stderr collector, shell logger, worker monitor or task evaluator.** Generated code inside a model response is still model output, not evidence of execution. Harbor's existing trajectory stays the execution record.

The extended skill is preserved at its original path. To install it explicitly, use `npx skills add jiinuu/openai-agent-trace --skill openai-agent-trace -a codex -y`.

**PR45/V3 tracing is included in the extended skill on `main`.** It provides offline public-input preparation, model request/response capture and actual Docker workspace/Python records. Follow the [V3 runtime guide](skills/openai-agent-trace/references/v3-runtime.md) to attach it to the existing Runner. Installation alone does not attach an arbitrary agent or activate remote collectors.

**Live verified:** Luna low and actual Docker completed a two-call failure → feedback → repair diagnostic. Both Python outputs matched the native Runner results. See [verification evidence and limits](docs/verification/v3-trace-20261205.md). This is a synthetic trace diagnostic, not a manufacturing benchmark or evaluator validation.

Existing local installations need an explicit update; a repository push does not update their files automatically. Version 0.3.1 also handles Windows Git text checkouts without accepting code edits. Local capture starts no collector services; optional background startup and ignore-file protection require explicit flags.

**Extended skill 0.3.2:** SDK and live V3 calls now share the Responses Logs request policy (`store=true`, supported reasoning summary requests). V3 records the configured outbound request and a separate storage/summary receipt. Use `--preserve-response-settings` to reproduce an explicitly fixed/local-only policy. Existing 0.3.1 results are unchanged. See [settings](skills/openai-agent-trace/references/responses-logs.md) and [live read-back verification](docs/verification/responses-logs-20261211.md).

## Harbor

For a diagnostic task, inject only the lightweight directory:

```sh
harbor run -p <task-directory> -a codex -m openai/<available-model> --skill https://github.com/jiinuu/openai-agent-trace/tree/v0.1.0-lite/skills/openai-trace-lite
```

Use the full subdirectory URL: a repository-root shorthand can load both editions. Pin a release or commit for reproducibility. See the [integration boundary](skills/openai-trace-lite/references/harbor.md) and the [reproducible Docker smoke task](examples/harbor/README.md).

**Verified in a real Harbor Docker trial:** native Codex with Luna low read the skill and ran its helper; the task verifier returned **1.0**, with no trial exception. See the [verification report](docs/verification/harbor-20261204.md) for exact versions, evidence and limits.

For fixed-condition benchmarks, use this skill during operator-side instrumentation. Injecting extra instructions into an evaluated agent changes its input condition and should be reported separately.

### Job YAML

From a clone's repository root, place the local skill path in `agents[].skills`:

```yaml
schema_version: 2
environment:
  type: docker
agents:
  - name: codex
    model_name: openai/gpt-6-luna
    skills:
      - ./skills/openai-trace-lite
    kwargs:
      reasoning_effort: low
      reasoning_summary: auto
      web_search: disabled
tasks:
  - path: ./examples/harbor/response-audit
```

Save as `job.yaml` and run `harbor run --config job.yaml`. Use a model available to your account. The version-pinned [complete example](examples/harbor/job.yaml) can be run with `harbor run --config examples/harbor/job.yaml` from the repository root.

For a Git source, replace only the skill entry with `https://github.com/jiinuu/openai-agent-trace/tree/v0.1.0-lite/skills/openai-trace-lite`. Harbor resolves and copies it into the sandbox; a separate Docker bind mount is not required. A task-bundled alternative needs both the skill files copied into the image and `environment.skills_dir` configured in `task.toml`.

## Distribution status

| Channel | Current status |
|---|---|
| Public GitHub release | Extended [v0.3.3](https://github.com/jiinuu/openai-agent-trace/releases/tag/v0.3.3) and lightweight [v0.1.0-lite](https://github.com/jiinuu/openai-agent-trace/releases/tag/v0.1.0-lite), with verification evidence |
| One-line Agent Skills installation | Tested; installs the lightweight skill alone |
| Harbor local/Git skill injection | Tested in real Docker trials; job YAML example included |
| Harbor core contribution | No upstream PR submitted; this skill uses Harbor's existing extension mechanism |
| Harbor Hub | No task/dataset published; the diagnostic example currently uses job-injected skills |
| GitHub topics | `agent-skills`, `claude-skills`, `openai-agents`, `harbor` applied |
| skills.sh | CLI installation tested; external listing visibility not verified |
| Community lists | No `awesome-agent-skills` submission or acceptance claimed |

See [distribution guidance](docs/distribution.md) for the distinction between direct installation, Hub task publishing and upstream contribution. Repository topics help GitHub discovery; they do not establish official integration or acceptance by an external directory.

## Verify without an API key

```sh
cd skills/openai-trace-lite
python3 scripts/trace_artifacts.py response-report assets/synthetic_response.json
python3 -m unittest discover -s tests -v
```

The helper reads saved JSON without network access. It can extract an already returned official summary, validate one trace payload, or prepare a local summary attachment. It does not upload records, rerun a model or expose internal chain of thought. A synthetic check does not establish live storage or hosted UI visibility.

## Write research updates

**[write-korean-research-update](skills/write-korean-research-update/SKILL.md)** turns research progress and implementation evidence into readable Korean Markdown. It adds short lines, collapsible sections, consistent diagram references and explicit implementation/verification status. It is a writing skill; it does not start experiments or install trace collectors.

```sh
npx skills add jiinuu/openai-agent-trace --skill write-korean-research-update -a codex -y
```

Then ask: `$write-korean-research-update로 이번 주 진행 내용을 정리해주세요. 기존 그림과 번호를 연결하고, 큰 제목은 토글로 구성해주세요.`

The bundled read-only checker validates line length, collapsible-section structure and HTTPS image references. Factual accuracy and actual hosting access still require evidence checks.

## Project and maintainer

Developed through work on [Science Agent Leaderboard at PseudoLab](https://pseudo-lab.com/projects/18aed256-63fa-4ba0-8de0-bb9ce34fde93), a community project investigating scientific agents, evaluation and harness behavior. This skill grew out of practical work comparing ClinTox harnesses and auditing model-call traces. It is a community contribution, not an official OpenAI or Harbor integration.

**Jinwoo Park** — Department of Mathematical Data Science, Hanyang University ERICA. My current focus is **benchmark construction**, with interests in Harbor-based evaluation and AI for Science. In PseudoLab's Science Agent Leaderboard project, I work on benchmark/task analysis, ClinTox harness comparisons, and trace collection and auditing.

[GitHub profile](https://github.com/jiinuu) · [Contact: jinpark6029@gmail.com](mailto:jinpark6029@gmail.com)

The lightweight skill carries its own [MIT license](skills/openai-trace-lite/LICENSE). Existing extended-edition files are retained unchanged.
