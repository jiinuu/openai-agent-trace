# OpenAI Agent Trace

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

| Edition | What it adds | When to use it |
|---|---|---|
| **[openai-trace-lite](skills/openai-trace-lite/SKILL.md)** | OpenAI call IDs, storage/summary checks, usage, safe API errors and model-span correlation; an offline saved-response helper | Harbor or another harness already owns execution records |
| **[openai-agent-trace](skills/openai-agent-trace/SKILL.md)** | Existing extended stack, including model/Python I/O, resources and collector integration guidance | You need the original full observation stack |

**The lightweight edition has no Python code/stdout/stderr collector, shell logger, worker monitor or task evaluator.** Generated code inside a model response is still model output, not evidence of execution. Harbor's existing trajectory stays the execution record.

The extended skill is preserved at its original path. To install it explicitly, use `npx skills add jiinuu/openai-agent-trace --skill openai-agent-trace -a codex -y`.

## Harbor

For a diagnostic task, inject only the lightweight directory:

```sh
harbor run -p <task-directory> -a codex -m openai/<available-model> --skill https://github.com/jiinuu/openai-agent-trace/tree/v0.1.0-lite/skills/openai-trace-lite
```

Use the full subdirectory URL: a repository-root shorthand can load both editions. Pin a release or commit for reproducibility. See the [integration boundary](skills/openai-trace-lite/references/harbor.md) and the [reproducible Docker smoke task](examples/harbor/README.md).

**Verified in a real Harbor Docker trial:** native Codex with Luna low read the skill and ran its helper; the task verifier returned **1.0**, with no trial exception. See the [verification report](docs/verification/harbor-20261204.md) for exact versions, evidence and limits.

For fixed-condition benchmarks, use this skill during operator-side instrumentation. Injecting extra instructions into an evaluated agent changes its input condition and should be reported separately.

## Verify without an API key

```sh
cd skills/openai-trace-lite
python3 scripts/trace_artifacts.py response-report assets/synthetic_response.json
python3 -m unittest discover -s tests -v
```

The helper reads saved JSON without network access. It can extract an already returned official summary, validate one trace payload, or prepare a local summary attachment. It does not upload records, rerun a model or expose internal chain of thought. A synthetic check does not establish live storage or hosted UI visibility.

## Project and maintainer

Developed through work on [Science Agent Leaderboard at PseudoLab](https://pseudo-lab.com/projects/18aed256-63fa-4ba0-8de0-bb9ce34fde93), a community project investigating scientific agents, evaluation and harness behavior. This skill grew out of practical work comparing ClinTox harnesses and auditing model-call traces. It is a community contribution, not an official OpenAI or Harbor integration.

**Jinwoo Park** — Department of Mathematical Data Science, Hanyang University ERICA. My current focus is **benchmark construction**, with interests in Harbor-based evaluation and AI for Science. In PseudoLab's Science Agent Leaderboard project, I work on benchmark/task analysis, ClinTox harness comparisons, and trace collection and auditing.

[GitHub profile](https://github.com/jiinuu) · [Contact: jinpark6029@gmail.com](mailto:jinpark6029@gmail.com)

The lightweight skill carries its own [MIT license](skills/openai-trace-lite/LICENSE). Existing extended-edition files are retained unchanged.
