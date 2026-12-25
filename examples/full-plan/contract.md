# Example Contract

This fixture demonstrates the portable planner v4 artifact shape. It is intentionally small and does not represent a production architecture.

## Goal

Add a validated `greet` function and run a terminal integration check using substantive execution evidence (not existence-only file checks).

## Interfaces

`src/greet.py` exports `greet(name: str) -> str`.

## Decision Summary

No open decisions or waivers (`state.json.decisions` is empty).

## Definition of done

The executable unit import check (`n1`) and terminal integration check (`n2`) pass with exit status `0` and populated `required_fields` (`command`, `exit_code`, `summary`). All generated projections (`tree.md`, `tasks.md`, `nodes/*.md`) pass `validate_plan.py --check`.
