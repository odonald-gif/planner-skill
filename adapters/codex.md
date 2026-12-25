# Codex Adapter

Use this adapter when the host exposes Codex plan mode, shell, Git, and optional worktrees/subtasks.

1. Start in plan mode and keep source edits blocked until approval.
2. Load `SKILL.md`; treat `PROTOCOL.md` (v4) and `schema/state.schema.json` as the integration surface.
3. Map Codex repository, terminal, Git, worktree, and subtask tools to the protocol responsibilities.
4. Use a dedicated branch/worktree only when the saved plan selects it.
5. Resolve the validator in order (`PLANNER_VALIDATOR` -> `<skill-root>/scripts/validate_plan.py` -> host capability lookup), store repo-relative `validator_path` and `validator_sha256` in `state.json` (absolute paths allowed only in handoff prose), and regenerate `tree.md`, `tasks.md`, and `nodes/*.md` via `--write` then `--check` after every state update and before resume.
6. Use `/planner amend` for existing plans so `base_commit`, `review_gate`, and limits are preserved unless explicitly changed.
7. Report host limitations and do not claim a live compatibility result without the smoke checklist.
