# Planner Benchmark

This is a reproducible evaluation rubric, not a claim of completed benchmark results.

## Compare

Run the same repository and task with:

1. The host's native planning workflow.
2. `/planner --minimal` where applicable.
3. `/planner --quick`.
4. Full `/planner` only for a task complex enough to justify it.

Keep model, repository commit, tool permissions, and time/token budget constant. Record the exact prompts and resulting artifacts.

## Suggested tasks

- A one-file, one-symbol change with a unit test.
- A multi-file API change with a shared type and integration test.
- A migration requiring staged rollout and rollback.
- A deliberately ambiguous feature requiring clarification.

## Metrics

| Metric | Measurement |
| --- | --- |
| Planning cost | Tokens, wall time, and number of tool calls |
| Scope accuracy | Required files/tasks present; unrelated work absent |
| Interface consistency | Imports, exports, schemas, and signatures agree |
| Verification quality | Commands are runnable and catch injected failures |
| Recovery | Resume after interruption; behavior after failed leaf |
| Reviewability | Human time to identify assumptions, risks, and approval points |
| Implementation outcome | Tests/build pass, defects, rework, and final diff size |

Do not report a win from plan quality alone. Report implementation outcomes and include failed runs.
