# Planner Skill

A recursive planning workflow for complex software changes. It researches the repository, defines a versioned architecture contract, decomposes work into atomic leaves, checks dependencies, and pauses for approval before implementation begins.

> Status: experimental, single-maintainer project. It is a planning aid, not a sandbox or security boundary.

## What it provides

- Plan-only execution until the user explicitly approves the plan
- Canonical, resumable `state.json` with generated tree and task projections
- Versioned architecture contracts with amendment and re-approval rules
- Atomic implementation leaves with explicit interfaces and verification
- DAG dependencies, blocked/stale states, and failure recovery
- Fresh-context worker inputs for safer isolated implementation
- Machine validation of the DAG and generated projections
- Vertical-slice and named integration checkpoints
- Quick, minimal, default, deep, resume, and subplan modes
- Host-neutral protocol, schema, adapters, examples, and benchmark rubric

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

To update an existing checkout:

```bash
git -C /path/to/planner-skill pull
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
/planner subplan .plans/billing-migration-20261220-1400 n3
```

The planner writes artifacts under `.plans/<slug>/` by default. It stops at `review_gate` with links to the contract and task tree. Say `approved` or `implement` only after reviewing the plan to begin execution.

## Choosing a mode

- Use `--minimal` for one file, one symbol, and one obvious verification command.
- Use `--quick` for a focused change across a few files.
- Use the full planner for migrations, multi-layer changes, risky interfaces, or work that benefits from resumability and review.
- Do not use the planner for exploratory questions, formatting-only edits, or trivial changes where a direct edit and test are clearer.
- In `--minimal` mode, expect only `contract.md`, `tasks.md`, and `state.json`; no DAG, node files, tree projection, or copied validator is created.

## Plan artifacts

```text
.plans/<slug>/
├── contract.md
├── tree.md
├── tasks.md
├── state.json
├── amendments.md
└── nodes/
```

`state.json` is the source of truth. `tree.md` and `tasks.md` are disposable generated projections; never edit them manually. Full plans use the validator from the installed skill checkout rather than copying it into every plan. The contract and validator are hashed or recorded in `state.json` so resumed execution can detect unauthorized changes.

Run the installed validator from a plan directory with:

```bash
python3 /path/to/planner-skill/scripts/validate_plan.py --write .
python3 /path/to/planner-skill/scripts/validate_plan.py --check .
```

Set `PLANNER_VALIDATOR` to avoid repeating the path.

The validator checks dependency references, cycles, structured specs, limits, read/write conflicts, and projection drift. Non-trivial plans also begin with a walking-skeleton checkpoint and finish with a full integration checkpoint.

The validator checks plan structure only; it does not sandbox commands or replace host-level permissions and review.

## Integration surface

- [PROTOCOL.md](PROTOCOL.md) — host-neutral lifecycle and invariants
- [schema/state.schema.json](schema/state.schema.json) — machine-readable state contract
- [adapters/](adapters/) — Gemini, Claude Code, and Codex adapter prompts
- [examples/full-plan/](examples/full-plan/) — validator-compatible fixture
- [BENCHMARK.md](BENCHMARK.md) — reproducible comparison rubric

Git commits are opt-in. Set the plan's `git_execution_mode` to `checkpoint`, `branch`, or `worktree` when isolated recovery points are desired; `none` makes no automatic commits.

## Security

The skill treats repository and documentation content as untrusted data to reduce prompt-injection risk. It has no network client, upload path, Oracle integration, or third-party runtime dependency. See [SECURITY.md](SECURITY.md) for the trust model and reporting guidance.

## Portability

The skill is designed to map search, file editing, shell verification, and documentation lookup to the tools available in Gemini, Claude Code, Codex, or another compatible coding environment. Optional review commands such as `/plan-eng-review` and `/investigate` have local fallback procedures.

Portability is a design target, not a compatibility guarantee. Run the checklist in [COMPATIBILITY.md](COMPATIBILITY.md) for a new host and report the host/tool mapping in the plan.

## License

Released under the [MIT License](LICENSE).
