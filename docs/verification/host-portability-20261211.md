# Extended skill host portability — 2026-12-11

Version **0.3.3** makes the installation/invocation contract explicitly host-neutral. No Responses request-policy behavior changed from the live-verified 0.3.2 release.

| Check | Evidence |
|---|---|
| Skill schema | `quick_validate.py` passed |
| Offline test suite | 84 tests run: 83 passed, 1 Windows symlink-permission skip |
| CLI installation | `npx skills add LOCAL_REPO --skill openai-agent-trace -a claude-code antigravity codex --copy -y` completed in an isolated test project |
| Reported CLI paths | Claude Code: `.claude/skills/openai-agent-trace`; Antigravity/Codex universal: `.agents/skills/openai-agent-trace` |
| Bundle-relative execution | Artifact helper and shared storage/summary policy worked from `.claude/skills`, `.agents/skills`, and `.codex/skills` test paths, with the current directory outside the bundle |
| Live model requests for this patch | None; [0.3.2 storage verification](responses-logs-20261211.md) remains the live request-policy evidence |
| Native host invocation | Claude Code/Antigravity chat activation not tested in this verification |
| Central DB/dashboard | Not added by this portability patch |

The CLI test and copied-bundle tests prove installation and runnable resources, not that every host can automatically instrument every runtime. The verified V3 adapter still targets its reviewed synchronous execution contract. Host-specific internal conversations, hooks and exports need separate adapters and authorization.

Official discovery references: [Claude Code skills](https://code.claude.com/docs/en/skills) and [Antigravity skills](https://antigravity.google/docs/skills/). Installation commands and invocation guidance are in [host setup](../../skills/openai-agent-trace/references/host-setup.md).
