# Task-input tracing · stage 1 · adapter 0.1.0

Use this optional helper when connecting the reviewed PR45 YAML/matrix tasks to the reviewed V3 prototype. It prepares local inputs and records their provenance. **It does not hook V3, send a model request, run Python/Docker, score a submission, or export a trace.** Existing Responses/SDK/executor tracing remains independent.

## Implemented boundary

```mermaid
flowchart LR
  T["Task YAML + matrix"] --> A["1 · prepare_task<br/>allowlist + hashes"]
  A --> P["public/ + task_card.agent.json<br/>prepared, not sent"]
  P -. "later integration" .-> R["V3 agent runner"]
  R <--> M["Responses"]
  R <--> W["Docker / Python"]
  R --> G["candidate / Gate / freeze"]
  G --> E["clean replay / final evaluation"]
  A --> J["existing TraceLog<br/>events.jsonl"]
  J -. "later export" .-> C["SDK / Relay / Phoenix / Weave / Docent"]
  C -.-> D["team dashboard"]
  classDef done fill:#dbeafe,stroke:#2563eb,color:#172554;
  classDef later fill:#f1f5f9,stroke:#94a3b8,color:#334155;
  class A,P,J done;
  class T,R,M,W,G,E,C,D later;
```

Blue marks the implemented preparation boundary. Grey nodes are existing external code or later integration. Arrows past the prepared inputs are plans, not evidence of execution.

## Run offline

Use Python 3.10+ with PyYAML 6.x in an observer environment; do not upgrade the benchmark environment. Resolve the paths for the user's workspace. The output directory must be new and outside the source task.

```text
<python> <skill>/scripts/task_input_trace.py prepare
  --task-root <task-repo>/dataset/kamp_diecasting
  --matrix-file <task-repo>/benchmark/kamp_diecasting_experiment_matrix.json
  --source-commit <reviewed-task-commit>
  --source-manifest <audit>/source-manifest.json
  --v3-root <v3-snapshot>
  --v3-manifest <v3-audit>/source-manifest.json
  --out <private-output>/new-preparation

<python> <skill>/scripts/task_input_trace.py verify --out <private-output>/new-preparation
```

The multiline example is an argument list, not shell-specific continuation syntax. For molding, use its task directory and matrix. `--level task_card` is the reviewed public domain level. No key or `.env` is needed. Manifests contain `head` or `commit` plus `files:[{path,git_blob_sha}]`; the helper compares selected source bytes against that supplied manifest. This is not a fresh authenticated GitHub ref lookup. Without a manifest, provenance is explicitly `unattested`.

Reviewed task commit: `94b23fc1a4dad1fa5f18e81b20ece5c80a2c8fba`. V3 comparison is scoped to `a6fb4832a647aae7af215d20601c4719e1e86c47`; a changed harness needs a new comparison before integration. The helper reports known V3 requirements without executing the harness. A matching task ID alone does not prove matching data, splits, units, or checks.

## Artifacts and exact trace hooks

| Hook in `scripts/task_input_trace.py` | Recorded evidence | What it proves |
| --- | --- | --- |
| `prepare_task` → `trace.span("task_input_prepare")` | run/attempt/event IDs and paired start/end | One preparation operation; not an agent trial |
| `attest` → `task_source_validated` | selected card, matrix, public-file Git blob comparisons | Bytes match a supplied manifest; not an independent remote attestation |
| `task_public_view_created` | seven-field card reference/hash, `prepared_not_sent` | What is prepared for the model; not that the model received it |
| `public_input_materialized` | one event per file, exact byte count and SHA-256 | Which declared input files were copied unchanged |
| `task_inputs_prepared` + `verify_bundle` | manifest, checksums, event/run/parent consistency | The saved preparation is reconstructable and locally consistent |
| `compatibility` | JSON loader, label, evidence, evaluation, path blockers | Known remaining integration work; not a runtime compatibility test |

The helper reuses the installed skill's `trace_runtime.TraceLog`; it does not start another collector. Events carry metadata and private artifact references. `private/task_card.source.yaml` retains the complete source card, including evaluator-only instructions, **outside** the `public/` mount. Hidden labels and evaluator/scripts directories are never read or copied. Actual contents of arbitrary public documents are not certified safe by a filename allowlist; the reviewed task provenance remains essential.

Only `public/` is the future data mount. `task_card.agent.json` is a separate seven-field model view. Never mount or upload the whole preparation directory. `compatibility.json` and `manifest.json` describe the proposed paths without rewriting CSV labels, task instructions, evidence requirements, Gate policy, or scores. Existing output directories are rejected to preserve earlier records. A failed preparation retains failure events for diagnosis.

All successful preparations keep `launch_allowed=false`. The runtime delivery adapter and review of V3's added evidence requirements are later stages. Treat this as a staged release with an explicit coverage boundary, not as full-stack completion.

## Who can use it

| Role | Inspect | Useful decision |
| --- | --- | --- |
| Task author | public card, file inventory, rows/keys, hashes | Whether intended inputs and rules are represented faithfully |
| Harness developer | compatibility report and proposed path mapping | Which loader/parser/evidence differences must be resolved before running |
| Evaluator | public/private boundary, distinct contract versions | Which criteria belong to which evaluator; what remains unverified |
| Trace maintainer | event IDs, parents, artifact refs, verify result | Whether this boundary can join later model/executor traces |

For reuse in other agents, call `prepare_task(...)` or the CLI from the launcher before execution. A Codex skill is guidance and executable helpers, not an automatically registered Harbor/MCP plugin. No general harness compatibility is claimed by this PR45-specific adapter.

## Verification and staged delivery

Run `python -m unittest discover -s tests -p test_task_input_trace.py -v` from the skill folder. Fixtures are synthetic. Symlink creation may be skipped where OS permissions disallow it; report that limitation. Verify each real prepared task separately with `verify`.

Distribute code, synthetic tests and this reference. Keep real task cards, CSVs, preparation directories and trace bodies private. Team members can install the skill from the reviewed Git commit or use the source ZIP; record that commit in experiments. Show the implementation diff, structure and evidence, then follow the user's checkpoint before advancing to model/executor tracing.
