# Claude Code Adapter

Use this adapter when the host exposes Claude Code skills, plan mode, shell, and file tools.

1. Enter the host's plan/read-only workflow before research.
2. Load `SKILL.md` and use `PROTOCOL.md` (v4) as the portable artifact contract.
3. Map search, read, edit, shell, Git, and subagent operations to native tools.
4. Pass the contract, structured leaf spec, target file, evidence requirements, and declared interfaces to each fresh worker when available.
5. Resolve the validator in order (`PLANNER_VALIDATOR` -> `<skill-root>/scripts/validate_plan.py` -> host capability lookup), store repo-relative `validator_path` and `validator_sha256` in `state.json` (absolute paths allowed only in handoff prose), and regenerate `tree.md`, `tasks.md`, and `nodes/*.md` via `--write` then `--check` after every state change.
6. Use `/planner amend` for existing plans so `base_commit`, `review_gate`, and limits are preserved unless explicitly changed.
7. Record unsupported capabilities instead of silently substituting behavior.
