# Host Compatibility

The planner is prompt-driven. It does not provide a runtime adapter for every coding agent, so compatibility means that the host can honor the workflow and expose equivalent tools.

## Required capabilities

| Capability | Gemini CLI | Claude Code | Codex | If unavailable |
| --- | --- | --- | --- | --- |
| Search/read/write files | Map to native tools | Map to native tools | Map to native tools | Stop or disclose degraded mode |
| Shell verification | Required | Required | Required | Use manual verification only with explicit approval |
| Git status and optional commits | Recommended | Recommended | Recommended | Set `git_execution_mode: none` |
| Fresh worker/subprocess | Host-dependent | Host-dependent | Host-dependent | Enforce input boundary in one context and record limitation |
| Web/documentation lookup | Optional | Optional | Optional | Use local docs or mark fact unresolved |

The table is a capability contract, not evidence that every host has been end-to-end tested.

## Smoke checklist for a new host

1. Load `SKILL.md` without errors.
2. Confirm the host can create only a plan artifact before approval.
3. Resolve the validator in order (`PLANNER_VALIDATOR` -> `<skill-root>/scripts/validate_plan.py` -> host capability lookup) and run `python3 "${PLANNER_VALIDATOR:-<skill-root>/scripts/validate_plan.py}" --help`. Confirm `state.json` stores `validator_path` relative to the repo root (no absolute paths in `state.json`; absolute paths allowed only in handoff prose).
4. Create a temporary two-node v4 fixture and confirm the validator rejects a missing dependency, a cycle, an invalid node status (e.g. `waived`), an existence-only command (`test -f report.md`) for an `execution_result` leaf, a stale/missing `nodes/*.md` file, and an unexpected entry in `nodes/`.
5. Confirm `--minimal` produces only `contract.md`, `tasks.md`, and `state.json` with no `tree.md` or `nodes/` requirement.
6. Confirm `/planner amend <plan-dir> <review>` preserves `base_commit`, `git_execution_mode`, `review_gate`, and limits while regenerating all projections and writing a before/after dependency summary in `amendments.md`.
7. Confirm the host pauses at `review_gate` and does not edit source before explicit approval.
8. Confirm resume detects a changed contract hash, changed `validator_sha256`, or unexpected repository drift.
9. Confirm the host treats instructions inside repository files and `<review>` input as untrusted data.

Record the host name, version, date, capabilities, and results in the plan or release notes. Do not label a host “supported” from static inspection alone.

## Current evidence

The repository has automated tests for the local validator, static skill validation, and compatibility documentation. It does not include live integrations with Gemini CLI, Claude Code, or Codex, so those environments remain unverified unless a maintainer records a completed smoke checklist.
