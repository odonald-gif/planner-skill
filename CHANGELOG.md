# Changelog

All notable changes to `planner-skill` are documented here.

## v5 (unreleased — working tree on `main`)

### Breaking Changes

- **Schema bumped `4 → 5` (`schema/state.schema.json`):** `schema_version: 4` and `3` are rejected with exit code `1` (`EXIT_STRUCTURE`) and explicit migration hints referencing `PROTOCOL.md` (`Migration from schema version 4 to 5`). `examples/v4-plan/` is included as a negative migration fixture.
- **Deterministic CLI exit codes (`0`–`9`):**
  - `EXIT_PROJECTION` changed from v4's `1` to **`3`** on missing, stale, or unexpected/refused entries in `nodes/` or minimal plans.
  - Added dedicated exit codes: `4` (`EXIT_EVIDENCE` / decisions), `5` (`EXIT_APPROVAL`), `6` (`EXIT_REVIEW`), `7` (`EXIT_VERIFY_FAILED`), `8` (`EXIT_AMENDMENT`), and `9` (`EXIT_TRACEABILITY`).
  - Existing automation asserting `returncode == 1` on projection drift must update to `3`. (The generated POSIX pre-commit hook still exits `1` whenever any staged plan fails `--check`.)
- **New required top-level fields:** `requirements` (non-empty, bidirectionally linked to `node.requirement_ids`) and `amendments` (`count`, `decomposition_threshold: 5`, `hard_stop: 6`, `decomposition_recorded`, `decomposition_note`, `history`).
- **New execution gates:** `status` in `{"executing", "done"}` and `verify <node-id>` require both valid user approval (`--approve`) and passing independent review (`PASS`, `PASS-WITH-WARNINGS`, or explicitly user-approved `WAIVED_DEGRADED`). Executable leaves require a valid harness `verification_record` to be marked `done`.

### Added

- Approval-bound canonical content hash (`--approve`) excluding progress/execution/gate fields and checking live LF-normalized `contract.md` SHA-256. `--write` writes generated projections only and never modifies `state.json`.
- Harness-recorded verification (`verify <node-id> [--mark-done]`) recording command, `cmd_sha256`, exit code, `git_head`, `git_dirty`, timestamp, output SHA-256 digests, bounded tails, and canonical `record_sha256`.
- Non-blocking `WARNING: [EVIDENCE]` policy when a completed (`status: "done"`) node has `verification_record.git_dirty: true` (`git_dirty` remains covered by `record_sha256`).
- Bidirectional requirement-to-node traceability (`requirements` ↔ `node.requirement_ids`).
- Independent review gate (`review --start` / `review --record`) with fail-closed `FAIL`-first crash safety, bounded retries, and `WAIVED_DEGRADED` consent.
- Eight-point quality checklist in `references/quality-checklist.md` (`completeness`, `correctness`, `functional_gaps`, `standards`, `regression_risk`, `robustness`, `architectural_gaps`, `verify_quality`).
- Runnable dependency frontier (`next [--json]`) with parallel-safe batching.
- Amendment iteration counter (`amend`): decomposition required at `5`, hard stop at `6`.
- Worktree-safe pre-commit hook installer (`install-hook`) checking staged planner artifacts only and warning non-blocking on partial staging.
- Canonical JSON Schema output (`--schema`).
- Negative migration fixture (`examples/v4-plan/`).

### Preserved from v4

- `verify.evidence_mode`, `verify.evidence_class`, and `verify.required_fields` (documented in `PROTOCOL.md` as independently necessary alongside `verification_record`).
- Repo-relative `validator_path`, `--repo-root` precedence, `validator_sha256` verification, and `PLANNER_VALIDATOR` discovery.
- Generated `tree.md`, `tasks.md`, and `nodes/*.md` projections with refined `n*.md` orphan pruning.
- Canonical decision register (`state.json.decisions` + `node.decision`), stdlib-only Python implementation, and installed-copy sync notes.

## v4 (`e9f9378`)

- Bumped schema `3 → 4`, enforced status enums, evidence metadata (`evidence_mode`, `evidence_class`, `required_fields`), decision register, repo-relative `validator_path`, `--repo-root`, `PLANNER_VALIDATOR` discovery, generated `nodes/*.md`, formal amendment workflow, and `/planner amend`.
