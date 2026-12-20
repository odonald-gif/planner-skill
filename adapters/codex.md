# Codex Adapter

Use this adapter when the host exposes Codex plan mode, shell, Git, and optional worktrees/subtasks.

1. Start in plan mode and keep source edits blocked until approval.
2. Load `SKILL.md`; treat `PROTOCOL.md` and `schema/state.schema.json` as the integration surface.
3. Map Codex repository, terminal, Git, worktree, and subtask tools to the protocol responsibilities.
4. Use a dedicated branch/worktree only when the saved plan selects it.
5. Run the installed validator after every state update and before resume.
6. Report host limitations and do not claim a live compatibility result without the smoke checklist.
