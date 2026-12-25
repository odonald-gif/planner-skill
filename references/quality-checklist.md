# Eight-Point Plan Quality Checklist (v5)

Every independent plan review (`validate_plan.py review --record`) **must** evaluate all eight exact checklist IDs below. Each item takes one of `PASS`, `FAIL`, or `UNVERIFIED`.

- Verdict `PASS` requires **all 8 items** set to `PASS` and **zero** `blocker` findings.
- Verdict `PASS-WITH-WARNINGS` requires **all 8 items** set to `PASS`, **zero** `blocker` findings, and one or more documented non-blocking `warning` findings.
- Any `FAIL` or `UNVERIFIED` item forces the review verdict to `FAIL` (fail-closed).
- `same_context_degraded` reviews cannot record `PASS` or `PASS-WITH-WARNINGS`; they require explicit user approval (`WAIVED_DEGRADED` with `degraded_mode_approved: true`, `degraded_reason`, and `degraded_approved_by`).

## Checklist Criteria

| ID | Focus | `PASS` Criteria | `FAIL` Triggers |
| --- | --- | --- | --- |
| `completeness` | Scope & deliverables | Goal, non-goals, assumptions, constraints, migration notes, integration checkpoints, and Definition of Done cover the entire request with no silent omissions. | Missing deliverable, unrecorded assumption, missing migration step, or unaddressed open question. |
| `correctness` | Technical accuracy | Schemas, signatures, CLI flags, exit codes, canonical hash rules, and existing repository facts agree with inspected code and tests. | Wrong API/schema field, mismatched hash include/exclude list, hallucinated path, or contradictory invariant. |
| `functional_gaps` | Missing edge behaviors | Error paths, empty/boundary inputs, invalid state transitions, partial failures, timeouts, and non-happy-path flows are explicitly specified. | Happy-path-only design, unhandled failure mode, missing recovery path, or ambiguous gate behavior. |
| `standards` | Repo & protocol conventions | Follows repository style, stdlib-only rule, host-neutral phrasing, repo-relative `validator_path`, zero personal absolute paths, and canonical artifact naming. | New unapproved dependency, hardcoded personal absolute path, invented node status, or stale cross-reference. |
| `regression_risk` | Backward compatibility & drift | Existing tests, fixtures, contracts, and unrelated files are protected; breaking changes have migration hints and explicit failure windows. | Silent breaking change, untracked drift risk, missing regression test, or unintended side effect on existing behavior. |
| `robustness` | Atomicity, DAG & failure safety | Leaves are right-sized (one primary file/symbol), acyclic, conflict-free (transitive `reads`/`writes`), and gates fail closed with bounded retries and atomic writes. | Un-ordered path overlap, cycle, oversized leaf, unbounded retry loop, or stale `PASS` surviving a crash/failure. |
| `architectural_gaps` | Boundaries & separation of controls | Approval, independent review, and harness verification remain strictly separate; module boundaries, traceability, and data ownership are clear. | Conflated controls, circular ownership, split-only fake requirement coverage, orphan leaf, or missing terminal integration node. |
| `verify_quality` | Substantive evidence | Executable leaves have concrete non-existence-only checks tied to DoD; manual/external/deferred leaves define structured evidence and substantive checkpoints. | Bare `test -f` / `ls` / `stat` for execution/content DoD, unrunnable command, or free-text `PASS` claims accepted as proof. |

## Required Checklist JSON Shape (`--checklist <file>`)

```json
{
  "completeness": "PASS",
  "correctness": "PASS",
  "functional_gaps": "PASS",
  "standards": "PASS",
  "regression_risk": "PASS",
  "robustness": "PASS",
  "architectural_gaps": "PASS",
  "verify_quality": "PASS"
}
```

## Optional Findings JSON Shape (`--findings <file>`)

```json
[
  {
    "id": "F-001",
    "severity": "warning",
    "checklist_id": "regression_risk",
    "message": "Document mid-plan v4 test failure window in amendments.md."
  }
]
```

Allowed `severity` values: `blocker`, `warning`, `info`. Any `blocker` finding prohibits `PASS` and `PASS-WITH-WARNINGS`.
