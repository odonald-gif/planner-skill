# Example Contract

This fixture demonstrates the portable planner v5 artifact shape. It is intentionally small and does not represent a production architecture.

## Goal

Add a validated `greet` function and run a terminal integration check using substantive execution evidence recorded by the v5 verification harness (`verify <node-id>`).

## Requirements

- `REQ-1` (`must`): Provide an importable `greet(name: str) -> str` function (`n1`).
- `REQ-2` (`must`): Verify `greet` end-to-end with representative and empty-string inputs (`n2`).

## Interfaces

`src/greet.py` exports `greet(name: str) -> str`.

## Decision Summary

No open decisions or waivers (`state.json.decisions` is empty).

## Plan Gates

This example sits at `status: "review_gate"` with `approval: null` and `review: null` (neither approved nor reviewed). Before executing: run `review --start` / `review --record` using `references/quality-checklist.md`, then `--approve --approved-by <name>`, then `verify <node-id> --mark-done`.

## Definition of done

Both `REQ-1` (`n1`) and `REQ-2` (`n2`) pass via `validate_plan.py verify <node-id> --mark-done` with exit status `0`, valid `verification_record`, and populated `required_fields` (`command`, `exit_code`, `summary`). All generated projections (`tree.md`, `tasks.md`, `nodes/*.md`) pass `validate_plan.py --check` with exit code `0`.
