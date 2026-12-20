# Host Adapters

These are copyable adapter prompts, not official integrations. Each adapter tells a host how to map its native tools to the neutral [Planner Protocol](../PROTOCOL.md).

| Host | Adapter | What it supplies |
| --- | --- | --- |
| Gemini CLI | [gemini.md](gemini.md) | Plan-mode and shell/file mapping |
| Claude Code | [claude-code.md](claude-code.md) | Plan mode, tools, and subagent mapping |
| Codex | [codex.md](codex.md) | Plan mode, worktree, and verification mapping |

Adapters must not claim a host is supported until the checklist in `COMPATIBILITY.md` has been run on that host.
