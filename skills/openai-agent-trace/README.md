# OpenAI Agent Trace

[0.6.5 · Branch input provenance and Docker file activity](references/branch-trace.md)

[0.6.3 · Stream reader and Docker monitoring](references/host-observation.md)

A host-neutral Agent Skill for Claude Code, Antigravity, Codex and compatible coding assistants to connect or audit observability in an existing OpenAI API application. It covers local events, Responses Logs, Agents SDK Traces, returned reasoning summaries, no-model replay, and failure-case handoffs. It does not replace the runner. Storage/summary policy changes are recorded explicitly.

## Use

Use the [host setup guide](references/host-setup.md) for installation paths, CLI commands and invocation in Claude Code, Antigravity and Codex. The complete skill folder, including scripts and references, must be installed. Installing the skill does not automatically capture unrelated API requests; it guides integration at the target application's execution boundaries.

Example request:

> Use $openai-agent-trace to make new Responses calls visible in OpenAI Platform Logs. Store every response and request the official reasoning summary for supported efforts.

## Offline quick start

Run the artifact helper from this skill directory with Python 3.10 or newer. It needs no dependencies, credentials, or network. The optional task-input helper/tests additionally require PyYAML; install `scripts/task-input-requirements.txt` in the observer environment when using that feature.

```sh
python3 scripts/trace_artifacts.py response-report assets/synthetic_response.json
python3 -m unittest discover -s tests -v
```

- [Add instrumentation](references/instrumentation.md)
- [Troubleshoot Logs, Traces, or replay](references/recovery.md)
- [Read a run and hand off a failure case](references/evidence.md)
- [Prepare and trace PR45 public task inputs before V3 integration](references/task-input.md)
- [Connect actual V3 model/Docker execution records, audit and reproduce the live diagnostic](references/v3-runtime.md)
- [Read streaming, token, timing and body-integrity fields](references/trace-fields.md)

Do not commit generated trace files or summary text. The included response fixture is synthetic.
