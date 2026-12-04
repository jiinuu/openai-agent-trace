# Harbor integration boundary

Harbor already records supported agents' ATIF trajectories at agent/trajectory.json. Keep its messages, tool observations, task metrics and viewer as the execution record. This skill supplies complementary OpenAI call IDs, storage/summary checks, usage and API failure evidence. It adds no Python execution collector and is not an automatic Harbor plugin.

## Evaluation versus diagnostic use

Prefer using the skill in the operator/development agent before evaluation. Instrument an owned runner or adapter, then run the fixed benchmark without changing the evaluated agent's prompt. Skill injection changes context and must be recorded as a separate condition when intentional.

An installed external agent may not expose its provider transport. Report that limitation and reuse its native logs. Reading SKILL.md cannot intercept hidden requests. This edition implements no ATIF exporter; its offline helper audits saved OpenAI response objects and local attachment payloads.

## Optional skill injection

For an integration/diagnostic task, run from this repository root:

~~~sh
harbor run -p <task-directory> -a codex -m openai/<available-model> --skill ./skills/openai-trace-lite
~~~

Replace the task path and model with the intended values. This runs a job and may incur model/environment charges; the offline helper needs none.

For the published lightweight edition alone, use:

~~~sh
harbor run -p <task-directory> -a codex -m openai/<available-model> --skill https://github.com/jiinuu/openai-agent-trace/tree/v0.1.0-lite/skills/openai-trace-lite
~~~

Harbor also supports --skill owner/repo@ref, resolving the repository's skills/ directory. This repository contains two editions, so use the full subdirectory URL to avoid injecting both. Pin a tag or commit.

Merge this fragment into an existing job YAML, keeping its model and task settings:

~~~yaml
agents:
  - name: codex
    skills:
      - ./skills/openai-trace-lite
~~~

This is a fragment, not a complete task. Validate against the installed Harbor schema/resolved config. Task-bundled skills require copying the files into the image and setting environment.skills_dir to that absolute sandbox path; the setting alone does not copy files.

Harbor Hub publishes tasks/datasets, not standalone skills. Bundling this skill is appropriate when tracing/integration is the task subject. A real Harbor 0.28.0 Docker trial with native Codex 0.174.0 and Luna low passed the saved-response exercise. See the [verification scope](../../../docs/verification/harbor-20261204.md) and [reproducible task](../../../examples/harbor/README.md). This is evidence for the tested host and task, not every Agent Skills host or live trace backend.

- [Job skills](https://docs.harborframework.com/jobs/skills)
- [Job config](https://docs.harborframework.com/jobs/configs)
- [Task skills](https://docs.harborframework.com/tasks/skills)
- [ATIF](https://docs.harborframework.com/agents/atif)
- [Hub publishing](https://docs.harborframework.com/harbor-hub/publish)

Reviewed 2026-12-04.
