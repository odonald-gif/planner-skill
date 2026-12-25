# Planner Skill

A recursive planning workflow for complex software changes. It researches the repository, defines a versioned architecture contract, maps requirements bidirectionally to atomic leaves, enforces separate independent review, user approval, and harness-recorded verification gates, and tracks progress deterministically.

> Status: experimental, single-maintainer project. It is a planning aid, not a sandbox or cryptographic security boundary.

## What it provides (v5)

- Plan-only execution until independent review (`PASS` / `PASS-WITH-WARNINGS` / approved `WAIVED_DEGRADED`) **and** explicit user approval (`--approve`) are recorded
- Canonical `state.json` (schema v5) with approval-bound canonical content hash (progress edits preserve approval; plan-content edits invalidate it)
- Generated `tree.md`, `tasks.md`, and `nodes/*.md` projections (`--write` writes projections only and never mutates `state.json`)
- Harness-recorded verification (`verify <node-id>`) capturing command, exit code, Git `HEAD`, timestamp, and output digests; `--mark-done` requires a passing `verification_record`
- Bidirectional requirement-to-node traceability (`requirements` ↔ `node.requirement_ids`)
- Independent review gate using the 8-point checklist in [references/quality-checklist.md](references/quality-checklist.md), with crash-safe `FAIL`-first recording and bounded retries
- Runnable dependency frontier (`next [--json]`) with parallel-safe batching
- Amendment iteration counter (`amend`): decomposition required at `5`, hard stop at `6`
- Worktree-safe pre-commit hook installation (`install-hook`) validating staged planner artifacts only (non-blocking warning on partial staging)
- Deterministic CLI exit codes (`0`–`9`) and `--schema` output
- Repo-relative `validator_path`, `validator_sha256`, `PLANNER_VALIDATOR` discovery, and stdlib-only Python implementation

## Installation

Clone the repository, then place the skill folder in the host agent's configured skills directory. The planner is not tied to Gemini's directory layout.

```bash
git clone https://github.com/odonald-gif/planner-skill.git \
  planner-skill
```

Examples of host layouts:

```text
Gemini CLI:  <configured Gemini skills directory>/planner/
Claude Code: <configured Claude skills directory>/planner/
Codex:       <configured Codex skills directory>/planner/
```

Copy the repository folder, or symlink it, into the selected host directory. Keep the repository checkout available because the validator is intentionally shared from its installed `scripts/` directory. Consult the host's current skill-discovery documentation for the exact directory and reload behavior.

### Syncing the installed copy

If your host skills directory holds a **separate git clone or copied folder** instead of a symlink to your working repository, updates committed in the working repo will **not** appear in the installed skill automatically. After merging/pushing changes, pull or re-copy the installed checkout manually (or replace it with a symlink once verified):

```bash
git -C <installed-skill-dir> pull
```

## Usage

Start a plan by invoking the skill with a goal:

```text
/planner Add durable session storage to the authentication service
```

Useful modes:

```text
/planner --quick Improve the login error messages
/planner --minimal Rename a single configuration key
/planner --deep Migrate the billing system to a new provider
/planner resume .plans/billing-migration-20261220-1400
/planner amend .plans/billing-migration-20261220-1400 review.md
/planner subplan .plans/billing-migration-20261220-1400 n3
```

### Validator CLI Quickstart

```bash
VAL="${PLANNER_VALIDATOR:-<skill-root>/scripts/validate_plan.py}"
python3 "$VAL" --schema
python3 "$VAL" --write --repo-root <repo-root> <plan-dir>
python3 "$VAL" --check --repo-root <repo-root> <plan-dir>
python3 "$VAL" review --start --reviewer-id rev-1 --context fresh <plan-dir>
python3 "$VAL" review --record --verdict PASS --reviewer-id rev-1 --context fresh --checklist checklist.json <plan-dir>
python3 "$VAL" --approve --approved-by <name> <plan-dir>
python3 "$VAL" next --json <plan-dir>
python3 "$VAL" verify <node-id> --mark-done --repo-root <repo-root> <plan-dir>
python3 "$VAL" amend --id A-001 --tier additive --summary "Clarify interface" <plan-dir>
python3 "$VAL" install-hook --repo-root <repo-root>
```

Deterministic exit codes: `0` OK, `1` structure, `2` usage, `3` projection, `4` evidence/decision, `5` approval, `6` review, `7` verify failed, `8` amendment limit, `9` traceability.

## Choosing a mode

- Use `--minimal` for one file, one symbol, and one obvious verification command.
- Use `--quick` for a focused change across a few files.
- Use the full planner for migrations, multi-layer changes, risky interfaces, or work that benefits from resumability and review.
- When reviewing or amending an **existing plan**, do not select a new planning mode — use `/planner amend <plan-dir> <review>` and preserve existing limits unless scope materially expands (which requires an explicit limit review).
- In `--minimal` mode, expect only `contract.md`, `tasks.md`, and `state.json`; no DAG, node files, tree projection, or copied validator is created.

## Plan artifacts

`state.json` is the source of truth (including `requirements`, `decisions`, `approval`, `review`, and `amendments`). Every generated projection — `tree.md`, `tasks.md`, and `nodes/*.md` (in non-minimal modes) — is regenerated by `--write` (never modifying `state.json`) and checked strictly by `--check` (exiting `3` on drift or unexpected entries). During `--write`, orphan regular `n*.md` files (`^n(?:[0-9]|-)[A-Za-z0-9._-]*\.md$`) are removed while any other unexpected entry in `nodes/` fails with exit code `3`.

### Portable validator discovery

Resolve the validator in this order:

1. `PLANNER_VALIDATOR` environment variable (trusted installed checkout only; honored by `validate_plan.py` when `state.validator_path` is `null`).
2. The current skill installation's `<skill-root>/scripts/validate_plan.py`.
3. A host capability lookup for the installed `planner` / `planner-skill` package.

Inside `state.json`, store `validator_path` **relative to the repository root** (absolute paths and `..` escapes are banned in `state.json`; absolute paths are allowed only in handoff prose) and record the 64-character lowercase hex `validator_sha256`.

## Integration surface

- [PROTOCOL.md](PROTOCOL.md) — host-neutral v5 lifecycle, canonical hash spec, exit codes, trust limits, and v4→v5 (plus v3→v4) migration guides
- [references/quality-checklist.md](references/quality-checklist.md) — 8-point independent review checklist
- [schema/state.schema.json](schema/state.schema.json) — machine-readable state contract (v5)
- [adapters/](adapters/) — Gemini, Claude Code, and Codex adapter prompts
- [examples/full-plan/](examples/full-plan/) — validator-compatible v5 fixture
- [examples/v4-plan/](examples/v4-plan/) — intentional v4 negative migration fixture
- [BENCHMARK.md](BENCHMARK.md) — reproducible comparison rubric
- [CHANGELOG.md](CHANGELOG.md) — v4-to-v5 release notes and exit-code compatibility changes

Git commits are opt-in. Set the plan's `git_execution_mode` to `checkpoint`, `branch`, or `worktree` when isolated recovery points are desired; `none` makes no automatic commits.

## Security

The skill treats repository content, `<review>` input, and documentation as untrusted data to reduce prompt-injection risk. It has no network client, upload path, telemetry, or third-party runtime dependency. See [SECURITY.md](SECURITY.md) for the trust model and honest limitations of local unkeyed SHA-256 verification and host-managed reviewer contexts.

## Portability

Portability is a design target, not a compatibility guarantee. Run the checklist in [COMPATIBILITY.md](COMPATIBILITY.md) for a new host and report the host/tool mapping in the plan.

## License

Released under the [MIT License](LICENSE).
