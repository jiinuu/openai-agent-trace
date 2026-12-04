# Distribution channels and current status

**Direct GitHub installation and Harbor use are available now. Upstream acceptance, Hub publication and external-directory listings are separate steps.**

## Harbor job users

Use `agents[].skills` in the [job YAML](../examples/harbor/job.yaml). Harbor resolves a local directory or pinned Git source, copies it into the sandbox and lets the selected agent register it. An arbitrary bind mount is not a substitute for the agent's skill registration. The current example deliberately injects only `openai-trace-lite`.

Primary references: [Job skills](https://docs.harborframework.com/jobs/skills), [job configuration](https://docs.harborframework.com/jobs/configs), [task-bundled skills](https://docs.harborframework.com/tasks/skills).

## Harbor core contribution

No upstream PR has been submitted. The lightweight skill already uses an existing supported extension path, so no Harbor core modification is required for its current function. An upstream example or documentation contribution would need a concrete user benefit and maintainer review; acceptance is not implied by this release.

Harbor's [contribution policy](https://docs.harborframework.com/contributing/contributing) asks contributors to understand their code, explain the design and disclose agent assistance. It also asks humans to own the first and final drafts of public written communication. Integration requirements and core/interface design discussions have additional criteria. No issue, PR or community message has been posted on the maintainer's behalf.

## Harbor Hub

No Hub task or dataset has been published. Hub distributes tasks and datasets rather than a standalone skill marketplace. The included diagnostic task currently depends on job-side skill injection; uploading that task alone would not bundle this skill.

For a self-contained Hub task, first copy the lightweight skill into the task's `environment/skills/openai-trace-lite` directory, add `COPY skills /skills` to its Dockerfile, and set `skills_dir = "/skills"` inside the `[environment]` table of `task.toml`. Verify that packaged task separately before publishing. Keep the existing lightweight source as the maintained copy and record its version/digest when bundling.

The [official publishing workflow](https://docs.harborframework.com/harbor-hub/publish) uses `harbor publish <task-directory>`. Uploads are private by default; `--public` is a separate visibility choice. An authenticated account, destination and publication scope must be selected for an actual upload. This repository does not claim that step is complete.

## Agent Skills discovery

The public repository supports the tested `npx skills add` installation command without requiring a marketplace approval first. GitHub topics `agent-skills`, `claude-skills`, `openai-agents` and `harbor` are applied. They describe the repository for discovery; a topic is not a verified external-directory listing or an upstream endorsement.

The [skills.sh FAQ](https://skills.sh/docs/faq) describes automatic leaderboard tracking through anonymous CLI installation telemetry. Topic assignment alone is not that mechanism. A successful installation was verified, but this release does not claim a confirmed rendered listing or a ranking.

No submission to an `awesome-agent-skills` list has been made. Lists have their own inclusion rules, and external listings should be reported only with a confirmed listing URL. The [skills CLI](https://github.com/vercel-labs/skills) and [skills.sh](https://skills.sh/) are separate from Harbor Hub.
