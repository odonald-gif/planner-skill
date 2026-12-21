# Planner Protocol

Version: `3`

This document defines the host-neutral protocol. `SKILL.md` is the agent-facing implementation guidance; this file is the portable contract that another harness can implement directly.

## Lifecycle

1. **Research:** inspect the repository and record facts, assumptions, and open questions.
2. **Contract:** write a versioned architecture contract and record its digest.
3. **Decompose:** create tasks with structured specs, reads, writes, and dependencies.
4. **Validate:** check the state schema, DAG, limits, conflicts, and generated projections.
5. **Review gate:** stop and request explicit approval.
6. **Execute:** run ready tasks in dependency order with fresh context where available.
7. **Verify:** run immediate or named checkpoint verification and record evidence.
8. **Integrate:** run the terminal build/typecheck/config/test checkpoint.

## Portable artifacts

Full plans require:

```text
contract.md       Human-readable architecture contract
state.json        Canonical machine-readable state
tree.md           Generated hierarchy view
tasks.md          Generated leaf checklist
nodes/<id>.md     Human-readable node projections
amendments.md     Contract-change history when needed
```

Minimal plans require only `contract.md`, `tasks.md`, and `state.json`. A minimal plan has no DAG or node projections.

## Host responsibilities

The host must provide or emulate repository search, file reads/writes, shell verification, Git status, and an approval boundary. Isolated workers and web lookup are optional. The protocol does not sandbox shell commands or grant permissions.

## Non-negotiable invariants

- No source edits before explicit approval.
- `state.json` is the machine source of truth.
- Generated projections are never hand-edited.
- A task cannot run before its dependencies pass.
- A failed task blocks its transitive dependents.
- Leaves with an un-ordered read/write or write/write path overlap cannot run in parallel; transitive dependencies count as ordering.
- Contract changes are versioned and require the appropriate re-approval.
- Repository drift is checked against `base_commit` before resume or execution.
- The final integration checkpoint must pass before the plan is complete.

## Interoperability

An adapter should map the host's native tools to the responsibilities above, preserve the artifact names and state schema, and report unsupported capabilities rather than silently weakening the protocol. Use `schema/state.schema.json` for machine integrations and `examples/full-plan/` as a fixture.
