# Planner Skill

A recursive planning workflow for complex software changes. It researches the repository, defines a versioned architecture contract, decomposes work into atomic leaves, checks dependencies, and pauses for approval before implementation begins.

## What it provides

- Plan-only execution until the user explicitly approves the plan
- Canonical, resumable `state.json` with generated tree and task projections
- Versioned architecture contracts with amendment and re-approval rules
- Atomic implementation leaves with explicit interfaces and verification
- DAG dependencies, blocked/stale states, and failure recovery
- Fresh-context worker inputs for safer isolated implementation
- Git checkpoints and a mandatory final integration check
- Quick, default, deep, resume, and subplan modes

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
/planner --deep Migrate the billing system to a new provider
/planner resume .plans/billing-migration-20261220-1400
/planner subplan .plans/billing-migration-20261220-1400 n3
```

The planner writes artifacts under `.plans/<slug>/` by default. It stops at `review_gate` with links to the contract and task tree. Say `approved` or `implement` only after reviewing the plan to begin execution.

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

## Portability

The skill is designed to map search, file editing, shell verification, and documentation lookup to the tools available in Gemini, Claude Code, Codex, or another compatible coding environment. Optional review commands such as `/plan-eng-review` and `/investigate` have local fallback procedures.

## License

Released under the [MIT License](LICENSE).
