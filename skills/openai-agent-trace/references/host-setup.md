# Host-neutral installation and invocation

The coding host reads this skill and performs operator-side integration. The runtime observer is Python code attached to the target application's model client/transport and executor. Claude Code or Antigravity can therefore instrument a Luna/OpenAI application without using Codex. This does not capture the host's own internal reasoning or all of its native activity.

## Install only this edition

From the target project, use the Agent Skills CLI:

```sh
# Claude Code
npx skills add jiinuu/openai-agent-trace --skill openai-agent-trace -a claude-code --copy -y
# Antigravity
npx skills add jiinuu/openai-agent-trace --skill openai-agent-trace -a antigravity --copy -y
# Codex
npx skills add jiinuu/openai-agent-trace --skill openai-agent-trace -a codex --copy -y
```

These commands select the extended skill explicitly; the repository also contains a separate lightweight edition. CLI installation locations can change with host/CLI versions. Inspect the reported destination and restart/refresh the host's skill discovery. A repository push alone does not update an existing local installation. Pin `https://github.com/jiinuu/openai-agent-trace/tree/v0.3.3/skills/openai-agent-trace` instead of the repository shorthand when reproducing this release.

Manual installation: copy the complete `openai-agent-trace` directory, not only `SKILL.md`.

| Host | Project path | Invocation |
|---|---|---|
| Claude Code | `.claude/skills/openai-agent-trace/` | `/openai-agent-trace` or request it by name |
| Antigravity | `.agents/skills/openai-agent-trace/` | `/openai-agent-trace` or request it by name |
| Codex | Use its installer/CLI; a project `.agents/skills/openai-agent-trace/` can be used where supported | `$openai-agent-trace` or request it by name |
| Other Agent Skills hosts | Host-documented discovery path | Request `openai-agent-trace` by name |

Antigravity retains compatibility with `.agent/skills`; prefer its current `.agents/skills` path. Local skills are not automatically present in a remote/cloud session: install/upload the bundle in that session using its documented mechanism. `agents/openai.yaml` is optional Codex UI metadata, not a runtime dependency or a restriction to OpenAI coding hosts.

## Ask the host to connect the existing application

> Use openai-agent-trace on this project's existing harness. First locate the real model request, executor and evaluator. Keep the task, model, effort/mode, tools, retries and budget unchanged. Configure Responses Logs at the actual outbound boundary, capture model and tool I/O with shared run/call IDs, and validate using a synthetic fixture. Reuse a verified adapter; report unsupported runtime paths. Preserve existing results and show which files or runtime connections changed.

Never require a host-specific file-reading or shell tool by name. Use the host's available tools and shell conventions. Resolve `SKILL` from this installed bundle; resolve the target interpreter from the project. Do not hardcode the author's filesystem. Core offline helpers require Python 3.10+; task-input preparation/tests also need PyYAML. Install optional observer dependencies separately from the benchmark environment. Terminal, network, Docker, credential and remote-export permissions remain controlled by the host and user; the skill does not bypass them.

## Verify without a model call

From the installed skill directory, using the project's interpreter (`python3` or the appropriate absolute interpreter path):

```sh
python scripts/trace_artifacts.py response-report assets/synthetic_response.json
python -m unittest discover -s tests -q
```

The V3 launcher still supports only the reviewed synchronous V3 execution contract. A new framework or async/multi-provider loop needs its own tested adapter. The common logging modules and schema can be reused; installation does not make an unknown framework compatible.

## Evidence levels

Report separately: bundle installed/discoverable, scripts runnable, host actually loaded the skill, target application instrumented, records captured, external storage retrieved, dashboard rendered. Cross-directory script tests and CLI installation tests do not prove native Claude/Antigravity invocation or a hosted dashboard. Do not claim those without observing them.

Official host references: [Claude Code skills](https://code.claude.com/docs/en/skills), [Antigravity skills](https://antigravity.google/docs/skills/).
