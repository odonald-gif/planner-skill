# Planner Protocol

Version: `5`

This document defines the host-neutral protocol. `SKILL.md` is the agent-facing implementation guidance; this file is the portable contract that another harness can implement directly.

## Lifecycle

1. **Research:** inspect the repository and record facts, assumptions, and open questions.
2. **Contract:** write a versioned architecture contract and record its SHA-256 digest.
3. **Decompose:** create tasks with structured specs, bidirectional `requirements`/`requirement_ids`, `reads`, `writes`, dependencies, and substantive evidence declarations.
4. **Validate:** run structural, amendment, traceability, evidence, decision, and projection validation (`--write` for projections only, then `--check`).
5. **Independent review gate:** run a fresh reviewer context against `references/quality-checklist.md` (`review --start` then `review --record`). Degraded same-context review requires explicit user approval (`WAIVED_DEGRADED`).
6. **Approval gate:** pause and obtain explicit user approval recorded via `--approve` (binds canonical plan content hash).
7. **Amend (existing plans):** revise an existing plan strictly in plan-only mode using `/planner amend <plan-dir> <review>`, incrementing `amendments.count` via `amend` (decomposition required at `5`, hard stop at `6`).
8. **Frontier & Execute:** inspect runnable tasks via `next [--json]` and run ready tasks in dependency order with fresh context where available.
9. **Verify:** run `verify <node-id>` for `executable` leaves to produce a harness-recorded `verification_record` (and `--mark-done` only after a passing record). For `manual`, `external`, or `deferred` leaves, record structured `evidence` (starting at `UNVERIFIED`) and checkpoint verification.
10. **Integrate:** run the terminal build/typecheck/config/test checkpoint.

## Three separate controls

Planner v5 keeps approval, independent review, and execution verification strictly separate — none substitutes for another:

1. **Approval (`state.approval`):** proves the **user approved** the canonical plan content hash (`--approve`).
2. **Independent review (`state.review`):** proves an **independent reviewer** (or explicitly approved degraded mode) evaluated the 8-point checklist in `references/quality-checklist.md` against the canonical content hash (`review --start` / `review --record`).
3. **Verification (`node.evidence.verification_record`):** proves the **local harness executed** `verify.cmd` and recorded the command, exit code, Git `HEAD`, timestamp, and output digests (`verify <node-id>`).

`--write` writes generated projections **only** and never modifies `state.json`, `approval`, `review`, or `evidence`. State-mutating operations are explicitly `--approve`, `verify`, `review`, `--mark-done`, `amend`, and `--record`.

## Canonical approval-hash projection

`compute_content_hash(state)` computes the lowercase SHA-256 hex digest of the canonical UTF-8 JSON serialization (`json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")`, with **no trailing newline**) over the exact projection below.

**Included fields:**
- Top-level: `schema_version`, `mode`, `goal`, `limits`, `contract_version`, `contract_sha256`, `validator_path`, `validator_sha256`, `base_commit`, `working_tree_dirty_at_plan`, `git_execution_mode`, `integration_node_id`, `requirements`, `decisions`.
- Per-node (keyed by node ID): `id`, `title`, `depth`, `parent`, `children`, `file`, `symbol`, `reads`, `writes`, `depends_on`, `research`, `spec`, `verify`, `requirement_ids`, `decision`.

**Excluded fields (progress, execution, and gate receipts):**
- Top-level: `status`, `queue`, `plan_dir`, `leaf_ids`, `approval`, `review`, `amendments`.
- Per-node: `status`, `evidence`, `result`, `attempts`.

When `contract.md` exists on disk and `state.contract_sha256` is non-null, `validate_approval()` also verifies that `sha256(contract.md)` (exact UTF-8 file bytes; normalize line endings to LF before hashing) matches `state.contract_sha256`. Splitting, adding, or removing a node changes `nodes` keys, `children`, `spec`, and `verify`, so structural changes invalidate both approval and review even though `leaf_ids` and `node.status` are excluded. Progress-only edits (`status`, `queue`, `node.status`, `evidence`, `result`, `attempts`) preserve both approval and review hashes.

**Amendment iteration rule:** The amendment iteration counter increments on any change to the approval-hash projection.

## Portable artifacts

Full, quick, and deep plans require:

```text
contract.md       Human-readable architecture contract and decision summary
state.json        Canonical machine-readable state (requirements, decisions, approval, review, amendments)
tree.md           Generated hierarchy view
tasks.md          Generated leaf checklist
nodes/<id>.md     Generated node projections
amendments.md     Contract-change history with before/after dependency summary
```

Minimal plans (`mode: "minimal"`) require only `contract.md`, `tasks.md`, and `state.json`. A minimal plan has no DAG, no `tree.md`, and no `nodes/` projections.

Every generated projection (`tree.md`, `tasks.md`, and `nodes/<id>.md` in non-minimal modes) is regenerated by `validate_plan.py --write` and verified strictly by `--check`. `--check` fails with exit code `3` (`EXIT_PROJECTION`) on any missing, stale, or unexpected entry in `nodes/`. `--write` deletes orphan regular `n*.md` files (`^n(?:[0-9]|-)[A-Za-z0-9._-]*\.md$`, non-symlink) only and refuses with exit code `3` (listing entries) on any other unexpected entry.

## Supported statuses and non-status concepts

- **Plan status (`state.status`):** `planning | review_gate | executing | blocked | done`
- **Non-leaf node status:** `open | split`
- **Leaf node status:** `atomic | ready | done | failed | blocked | stale`
- **Plan mode (`state.mode`):** `full | minimal | quick | deep`
- **Git execution mode:** `none | checkpoint | branch | worktree`
- **Review state (`state.review.state`):** `PENDING | FAIL | PASS | PASS-WITH-WARNINGS | WAIVED_DEGRADED`

Never invent unsupported node statuses. Represent review concepts through dedicated canonical fields:

- **`WAIVED`:** `node.decision.state = "WAIVED"` with non-empty `reason` and affected `blocks` node IDs.
- **`AWAITING_USER_DECISION`:** `node.decision.state = "AWAITING_USER_DECISION"` with non-empty `reason` and affected `blocks` node IDs (node cannot be `done`).
- **`UNVERIFIED`:** `node.evidence.outcome = "UNVERIFIED"` (never a `node.status`).

The canonical decision register lives in `state.json` (`decisions` array and per-node `decision` objects) and is summarized in `contract.md` and `amendments.md`.

## Harness-recorded verification (`verify <node-id>`)

- `verify <node-id>` requires a valid approval-hash match **and** `state.review.state` in `{"PASS", "PASS-WITH-WARNINGS"}` (or explicitly user-approved `WAIVED_DEGRADED` with `degraded_mode_approved: true`, `degraded_reason`, and `degraded_approved_by`) bound to the current content hash before running any command.
- Executes `verify.cmd` directly inside the validator process (only on explicit `verify <node-id>` invocation — never during `--check`, `--write`, `--approve`, `next`, `review`, `amend`, or `--schema`).
- Writes `evidence.verification_record` containing `recorded_by: "planner-verify-harness/v5"`, `node_id`, `command`, `cmd_sha256`, `exit_status`, `outcome` (`PASS` iff `exit_status == 0`), `git_head` (40-hex or `null`), `git_dirty`, `checked_at` (ISO-8601 UTC), `stdout_sha256`, `stderr_sha256`, bounded tails (`stdout_tail`, `stderr_tail`), and canonical `record_sha256`.
- **`record_sha256` algorithm:** `compute_verification_record_hash(record)` computes the lowercase SHA-256 hex digest of compact UTF-8 canonical JSON (`json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")`, no trailing newline) over the exact 11 keys: `recorded_by`, `node_id`, `command`, `cmd_sha256`, `exit_status`, `outcome`, `git_head`, `git_dirty`, `checked_at`, `stdout_sha256`, `stderr_sha256`. `stdout_tail` and `stderr_tail` are bounded display excerpts excluded from `record_sha256` because `stdout_sha256` and `stderr_sha256` already cover the full stdout/stderr streams. Tampering with any covered field invalidates `record_sha256` (`EXIT_EVIDENCE`, code `4`).
- **Dirty working-tree policy (`git_dirty: true`):** When a completed (`status: "done"`) node has `verification_record.git_dirty: true`, `--check` and `--write` emit a **non-blocking `WARNING: [EVIDENCE]`** to stderr and exit `0` (so default `git_execution_mode: none` workflows remain usable while keeping dirty-tree verification auditable). `git_dirty` remains covered by `record_sha256`, so altering `true` to `false` fails validation (`EXIT_EVIDENCE`, code `4`).
- Timeouts, spawn errors, and non-zero exits record `FAIL` (never `PASS`) and set `node.status = "failed"`.
- Passing `--mark-done` requires a valid passing `verification_record` for that node with all `verify.required_fields` populated.
- Free-text claims in `node.result` are never accepted as proof of execution.

### Why `evidence_mode`, `evidence_class`, and `required_fields` remain independently necessary in v5

| Field | Distinct responsibility not replaced by `verification_record` |
| --- | --- |
| `verify.evidence_mode` | Gates **execution eligibility**: only `executable` leaves run through `verify <node-id>` and require a harness `verification_record` when `done`; `manual`, `external`, and `deferred` leaves allow `exit_status: null` and structured non-shell evidence. |
| `verify.evidence_class` | Gates **semantic substance**: `verification_record` proves a command exited `0`, not whether it was substantive. `evidence_class` lets the validator reject existence-only commands (`test -f`, `stat`, `ls`) when `execution_result` or `content_check` is required, require a substantive `deferred_to` (or `existence_only_ok` + `rationale`) for `file_existence`, and distinguish `manual_review` from `external_attestation`. |
| `verify.required_fields` | Declares **domain-specific outcome keys**: enforces required fields for `manual`/`external`/`deferred` leaves (e.g., `reviewer`, `artifact_ref`) and allows `executable` leaves to require additional fields beyond the harness defaults (`--mark-done` and `--check` reject `PASS` if any declared field is missing or empty). |

## Bidirectional requirement-to-node traceability

- Top-level `state.requirements` must be non-empty; each entry has unique safe `id`, non-empty `text`, `priority` (`must | should | could`), and non-empty `node_ids` referencing at least one leaf node.
- Every leaf node must declare non-empty `requirement_ids`.
- Exact symmetry is enforced: `node_id in req.node_ids` **iff** `req_id in nodes[node_id].requirement_ids`.
- Violations emit `[TRACEABILITY]` errors and exit `9` (`EXIT_TRACEABILITY`).

## Independent review gate & 8-point quality checklist

- Exact checklist IDs defined in `references/quality-checklist.md`:
  `completeness`, `correctness`, `functional_gaps`, `standards`, `regression_risk`, `robustness`, `architectural_gaps`, `verify_quality`.
- `review --start` is **crash-safe / fail-closed**: before returning for reviewer execution, it atomically writes `state: "FAIL"`, `in_progress: true`, `attempts += 1`, clears any prior `PASS` / `PASS-WITH-WARNINGS` / `WAIVED_DEGRADED` verdict and `completed_at`, resets all 8 checklist items to `UNVERIFIED`, writes a `blocker` finding (`review-in-progress`), and binds the current content hash.
- Bounded retries: `max_attempts` defaults to `3` (range `1..10`); starting another review once `attempts >= max_attempts` exits `6` (`EXIT_REVIEW`).
- `review --record` strictly validates all 8 checklist keys. `PASS` and `PASS-WITH-WARNINGS` require all 8 items set to `PASS` and zero `blocker` findings (`PASS-WITH-WARNINGS` requires non-blocking warning findings). `same_context_degraded` cannot record `PASS` or `PASS-WITH-WARNINGS`; it requires explicit `--degraded-reason` and `--degraded-approved-by` and records `WAIVED_DEGRADED`.

## Runnable dependency frontier (`next [--json]`)

- `next` computes deterministic sorted `ready`, `waiting` (with unmet dependencies), `blocked` (including `AWAITING_USER_DECISION` blocks), `failed`, `completed`, `parallel_batches`, `approval_valid`, `review_valid`, and `gate_reasons`.
- `next --json` outputs canonical JSON (`sort_keys=True`, `indent=2`, trailing newline).

## Amendment iteration limits

- Top-level `state.amendments` tracks `count`, `decomposition_threshold: 5`, `hard_stop: 6`, `decomposition_recorded`, `decomposition_note`, and `history` (`len(history) == count`).
- At `count >= 5`, `decomposition_recorded: true` and a non-empty `decomposition_note` are required.
- At `count >= 6`, validation fails with a hard stop (`EXIT_AMENDMENT`, code `8`): stop amending and decompose into a new plan or subplan.
- Use `validate_plan.py amend` to append history entries deterministically alongside `validate_amendments()`.

## Pre-commit hook (`install-hook`)

- Resolves hooks directory via `git rev-parse --git-path hooks` (worktree- and `core.hooksPath`-safe).
- Refuses to overwrite an existing unrelated hook unless `--force` is passed.
- Generated POSIX `#!/bin/sh` hook inspects only staged files (`git diff --cached --name-only --diff-filter=ACMR`), validates only planner directories with staged artifacts, warns (non-blocking) to stderr on partial staging (unstaged edits in a staged plan directory), and exits `0` immediately when no planner artifacts are staged.

## Deterministic CLI exit codes & `--schema`

| Code | Constant | Meaning |
| --- | --- | --- |
| `0` | `EXIT_OK` | Success / valid / verification PASS / hook installed / `--schema` emitted |
| `1` | `EXIT_STRUCTURE` | Structural, schema, enum, DAG, limit, conflict, `validator_path`, or `validator_sha256` error |
| `2` | `EXIT_USAGE` | CLI usage error, missing `state.json`, invalid JSON, invalid target node |
| `3` | `EXIT_PROJECTION` | Projection missing, stale, or unexpected/refused entry in `nodes/` or minimal plan |
| `4` | `EXIT_EVIDENCE` | Evidence, `verification_record`, or decision-register error |
| `5` | `EXIT_APPROVAL` | Approval missing (when executing/done/verifying), malformed, stale hash, or `contract.md` digest mismatch |
| `6` | `EXIT_REVIEW` | Review missing (when executing/done/verifying), `FAIL`, stale hash, incomplete checklist, retry cap reached, or unapproved degraded mode |
| `7` | `EXIT_VERIFY_FAILED` | Harness `verify` command executed and exited non-zero, timed out, or failed to spawn |
| `8` | `EXIT_AMENDMENT` | Amendment threshold (missing decomposition at 5) or hard stop (iteration 6) violated |
| `9` | `EXIT_TRACEABILITY` | Requirement/node traceability mismatch, unmapped requirement, orphan leaf, or dangling ID |

Precedence when multiple validation errors exist: `1` → `8` → `9` → `4` → `5` → `6` → `3`.

Run `validate_plan.py --schema` to emit the canonical `schema/state.schema.json` to stdout and exit `0`.

## Portable validator discovery

Resolve the validator in this order:

1. `PLANNER_VALIDATOR` environment variable (trusted installed checkout only; also honored by `validate_plan.py` when `state.validator_path` is `null`).
2. Current skill installation's `<skill-root>/scripts/validate_plan.py`.
3. Host capability lookup for the installed `planner` / `planner-skill` package.

Store `validator_path` **relative to the repository root** inside `state.json` (absolute paths and `..` escapes are banned in `state.json`). Pass `--repo-root` when running the validator outside the repository root (otherwise it resolves relative to the nearest parent containing `.git`, or the plan directory's parent). Store the 64-character lowercase hex `validator_sha256` in `state.json`; `--check` rejects malformed digests and mismatches. Absolute paths are allowed **only in handoff prose**, never in `state.json`.

## Amendment workflow invariants

1. Do not select a new planning mode when reviewing or amending an existing plan; use `/planner amend <plan-dir> <review>` and preserve existing limits unless scope materially expands (requiring an explicit limit review).
2. Identify affected nodes and transitive dependents.
3. Update `state.json` first, preserving `base_commit`, `working_tree_dirty_at_plan`, `git_execution_mode`, `review_gate`, and unresolved decisions without inventing task states.
4. Update `contract.md` and the decision summary, then synchronize `contract_version` and `contract_sha256` in `state.json`.
5. Record the amendment via `validate_plan.py amend` (enforcing thresholds `5`/`6`) and append an entry to `amendments.md` containing a **before/after dependency summary**.
6. Run `validate_plan.py --write` to regenerate all projections, then `--check` to verify structure, amendments, traceability, evidence, decisions, approval, review, and projection freshness.

## Honest trust-boundary limitations

Without external signing keys, a daemon, an LLM runner, or an OS sandbox (all excluded to stay dependency-free and portable):

1. **Unkeyed local `record_sha256`:** Catches accidental corruption, stale `verify.cmd` edits, and unharnessed free-text `PASS` claims — not a local adversary with write access to `state.json` who recomputes SHA-256.
2. **Reviewer independence:** `validate_plan.py` cannot spawn an LLM subprocess or cryptographically verify reviewer freshness; it enforces fail-closed `FAIL`-first recording, bounded retries, 8-point checklist completeness, content-hash binding, and explicit degraded-mode approval.
3. **Unsandboxed `verify.cmd`:** `verify <node-id>` runs `verify.cmd` with `shell=True` and caller privileges only after approval + review gates pass.
4. **Partial-staging hook scope:** The pre-commit hook inspects staged paths and validates the on-disk plan directory, warning (non-blocking) if unstaged changes also exist in that plan directory.

## Migration from schema version 4 to 5

Existing `schema_version: 4` plans are rejected by default with exit code `1` and a migration hint. To migrate a v4 plan to v5:

1. Bump `schema_version` from `4` to `5`.
2. Add top-level `requirements` (non-empty list of `{id, text, priority, node_ids}`) and add matching `requirement_ids` arrays to every node (non-empty on every leaf, symmetric with `requirements[].node_ids`).
3. Add top-level `amendments`: `{"count": 0, "decomposition_threshold": 5, "hard_stop": 6, "decomposition_recorded": false, "decomposition_note": "", "history": []}`.
4. Add top-level `"approval": null` and `"review": null`.
5. Run `validate_plan.py --write <plan-dir>` followed by `--check <plan-dir>` (note projection drift now exits `3`, `EXIT_PROJECTION`, instead of v4's `1`).
6. Before setting `status: "executing"`, run independent review (`review --start` then `review --record` using the 8 checklist IDs in `references/quality-checklist.md`) and user approval (`--approve --approved-by <name>`).
7. Re-run executable leaf checks through `validate_plan.py verify <node-id>` (passing `--mark-done` once verified) so `evidence.verification_record` is populated before marking nodes `done`.

## Migration from schema version 3 to 4

Existing `schema_version: 3` plans require upgrading to v4 first (then v4 → v5 above):

1. Bump `schema_version` from `3` to `4` and add `"mode": "full"` (or `"minimal" | "quick" | "deep"`).
2. Convert any absolute `validator_path` to a path relative to the repo root (or `null`), and ensure `validator_sha256` is a 64-character lowercase hex string or `null`.
3. Add `"decisions": []` (optional) and, on every leaf node, add `"evidence": null`, `"decision": null`, and extend `verify` with `evidence_mode`, `evidence_class`, and non-empty `required_fields`.
4. Replace bare `file-exists` / `test -f` checks whose acceptance criteria require execution or content outcomes with substantive checks (or set `evidence_mode: "deferred"` pointing to a substantive downstream checkpoint).
5. Move any non-standard node statuses (`waived`, `unverified`, `awaiting_user_decision`) into `node.decision` or `node.evidence.outcome`, keeping `node.status` within the allowed enum.
6. Run `validate_plan.py --write <plan-dir>` followed by `--check <plan-dir>` to regenerate `tree.md`, `tasks.md`, and every `nodes/<id>.md`.

## Non-negotiable invariants

- No source edits before explicit approval and independent review (or explicitly approved degraded mode).
- `state.json` is the machine source of truth.
- Generated projections (`tree.md`, `tasks.md`, `nodes/<id>.md`) are never hand-edited; `--write` never modifies `state.json`.
- Approval, independent review, and harness verification are separate controls.
- A task cannot run before its dependencies pass.
- A failed task blocks its transitive dependents.
- Leaves with an un-ordered read/write or write/write path overlap cannot run in parallel; transitive dependencies count as ordering.
- Contract changes are versioned, include a before/after dependency summary, increment the amendment counter, and invalidate approval/review.
- Repository drift is checked against `base_commit` before resume or execution.
- The final integration checkpoint must pass via recorded verification before the plan is complete.

## Interoperability

An adapter should map the host's native tools to the responsibilities above, preserve the artifact names and state schema, and report unsupported capabilities rather than silently weakening the protocol. Use `schema/state.schema.json` (or `validate_plan.py --schema`) for machine integrations, `examples/full-plan/` as a valid v5 fixture, and `examples/v4-plan/` as a negative v4 migration fixture.
