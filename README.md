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

## Installation

Copy or clone this directory into the Gemini skills directory:

```bash
git clone https://github.com/odonald-gif/planner-skill.git \
  ~/.gemini/config/skills/planner
```

If the directory already exists, update it with:

```bash
git -C ~/.gemini/config/skills/planner pull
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

`state.json` is the source of truth. `tree.md` and `tasks.md` are generated projections. The contract is hashed in `state.json` so resumed execution can detect unauthorized changes.

Full plans include `scripts/validate_plan.py`. Run it from a plan directory with:

```bash
python3 scripts/validate_plan.py --check
python3 scripts/validate_plan.py --write
```

The validator checks dependency references, cycles, structured specs, limits, read/write conflicts, and projection drift. Non-trivial plans also begin with a walking-skeleton checkpoint and finish with a full integration checkpoint.

The validator checks plan structure only; it does not sandbox commands or replace host-level permissions and review.

Git commits are opt-in. Set the plan's `git_execution_mode` to `checkpoint`, `branch`, or `worktree` when isolated recovery points are desired; `none` makes no automatic commits.

## Security

The skill treats repository and documentation content as untrusted data to reduce prompt-injection risk. It has no network client, upload path, Oracle integration, or third-party runtime dependency. See [SECURITY.md](SECURITY.md) for the trust model and reporting guidance.

## Portability

The skill is designed to map search, file editing, shell verification, and documentation lookup to the tools available in Gemini, Claude Code, Codex, or another compatible coding environment. Optional review commands such as `/plan-eng-review` and `/investigate` have local fallback procedures.

Portability is a design target, not a compatibility guarantee. Run the checklist in [COMPATIBILITY.md](COMPATIBILITY.md) for a new host and report the host/tool mapping in the plan.

## License

Released under the [MIT License](LICENSE).
