# Codex Adapter

Use this adapter when the host exposes Codex plan mode, shell, Git, and optional worktrees/subtasks.

1. Start in plan mode and keep source edits blocked until approval and independent review pass.
2. Load `SKILL.md`; treat `PROTOCOL.md` (v5), `references/quality-checklist.md`, and `schema/state.schema.json` (or `--schema`) as the integration surface.
3. Map Codex repository, terminal, Git, worktree, and subtask tools to the protocol responsibilities.
4. Use a dedicated branch/worktree only when the saved plan selects it.
5. Keep independent review (`review --start` / `review --record` in a fresh context, or explicitly approved `WAIVED_DEGRADED`), user approval (`--approve`), and harness verification (`verify <node-id> --mark-done`) separate.
6. Resolve the validator in order (`PLANNER_VALIDATOR` -> `<skill-root>/scripts/validate_plan.py` -> host capability lookup), store repo-relative `validator_path` and `validator_sha256` in `state.json` (absolute paths allowed only in handoff prose), and regenerate `tree.md`, `tasks.md`, and `nodes/*.md` via `--write` (projections only) then `--check` after every state update and before resume.
7. Use `next --json` for the runnable frontier and optional `install-hook` for staged planner validation.
8. Use `/planner amend` for existing plans so `base_commit`, `review_gate`, and limits are preserved unless explicitly changed (decomposition at iteration `5`, hard stop at `6`).
9. Report host limitations and do not claim a live compatibility result without the smoke checklist.
