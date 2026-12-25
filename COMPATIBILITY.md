# Host Compatibility

The planner is prompt-driven. It does not provide a runtime adapter for every coding agent, so compatibility means that the host can honor the workflow and expose equivalent tools.

## Required capabilities

| Capability | Gemini CLI | Claude Code | Codex | If unavailable |
| --- | --- | --- | --- | --- |
| Search/read/write files | Map to native tools | Map to native tools | Map to native tools | Stop or disclose degraded mode |
| Shell verification (`verify`) | Required | Required | Required | Use manual verification only with explicit approval |
| Git status / optional commits / hook | Recommended | Recommended | Recommended | Set `git_execution_mode: none`; skip `install-hook` |
| Fresh reviewer / worker subprocess | Host-dependent | Host-dependent | Host-dependent | Record `WAIVED_DEGRADED` only with explicit user approval (`same_context_degraded`) |
| Web/documentation lookup | Optional | Optional | Optional | Use local docs or mark fact unresolved |

The table is a capability contract, not evidence that every host has been end-to-end tested.

## Smoke checklist for a new host

1. Load `SKILL.md` without errors.
2. Confirm the host can create only plan artifacts before approval and independent review.
3. Resolve the validator in order (`PLANNER_VALIDATOR` -> `<skill-root>/scripts/validate_plan.py` -> host capability lookup) and run `python3 "${PLANNER_VALIDATOR:-<skill-root>/scripts/validate_plan.py}" --schema`. Confirm `state.json` stores `validator_path` relative to the repo root (no absolute paths in `state.json`; absolute paths allowed only in handoff prose).
4. Confirm `validate_plan.py --check examples/full-plan` exits `0` and `validate_plan.py --check examples/v4-plan` exits `1` with the v4-to-v5 migration hint.
5. Create a temporary two-node v5 fixture and confirm:
   - projection drift (`tree.md`, `tasks.md`, `nodes/*.md`) exits `3` (`EXIT_PROJECTION`), and `--write` never mutates `state.json`;
   - `--approve` binds the canonical content hash (progress edits survive; content edits fail with exit `5`);
   - `review --start` writes crash-safe `FAIL`, `review --record` enforces all 8 IDs from `references/quality-checklist.md`, and `same_context_degraded` requires explicit approval (`WAIVED_DEGRADED`);
   - `verify <node-id>` refuses unapproved (`5`) and unreviewed (`6`) runs, records `FAIL` (`7`) on non-zero exit, and `--mark-done` requires a passing `verification_record`;
   - asymmetric `requirements`/`requirement_ids` fail with exit `9`, and amendment iteration `6` fails with exit `8`;
   - `next --json` outputs deterministic sorted JSON.
6. Confirm `--minimal` produces only `contract.md`, `tasks.md`, and `state.json` with no `tree.md` or `nodes/` requirement.
7. Confirm `/planner amend <plan-dir> <review>` preserves `base_commit`, `git_execution_mode`, `review_gate`, and limits while writing a before/after dependency summary in `amendments.md`.
8. Confirm `install-hook` refuses overwriting an unrelated hook without `--force`, exits `0` on non-planner commits, and validates staged planner artifacts (warning non-blocking on partial staging).
9. Confirm the host treats instructions inside repository files and `<review>` input as untrusted data.

Record the host name, version, date, capabilities, and results in the plan or release notes. Do not label a host “supported” from static inspection alone.

## Current evidence

The repository has automated tests for the local validator, static skill validation, and compatibility documentation. It does not include live integrations with Gemini CLI, Claude Code, or Codex, so those environments remain unverified unless a maintainer records a completed smoke checklist.
