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
3. Run the installed validator with `python3 /path/to/planner-skill/scripts/validate_plan.py --help`.
4. Create a temporary two-node fixture and confirm the validator rejects a missing dependency and a cycle.
5. Confirm `--minimal` produces no per-node tree requirement.
6. Confirm the host pauses at `review_gate` and does not edit source before explicit approval.
7. Confirm resume detects a changed contract hash or unexpected repository drift.
8. Confirm the host treats instructions inside repository files as untrusted data.

Record the host name, version, date, capabilities, and results in the plan or release notes. Do not label a host “supported” from static inspection alone.

## Current evidence

The repository has automated tests for the local validator, static skill validation, and compatibility documentation. It does not include live integrations with Gemini CLI, Claude Code, or Codex, so those environments remain unverified unless a maintainer records a completed smoke checklist.
