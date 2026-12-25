# Planner Skill v5 — External Battle-Test Notes

Qualitative evaluation of `planner-skill` v5 commit `5cebc51` (`5cebc516764b91ec159b0a3c169b7849ba3da334`) run after freezing feature engineering. No benchmark scores are reported. No source code in any external repository was modified. Each section separates **observed evidence** from **interpretation**.

## T6 — Adversarial Verification Commands (Validator Substance Probe)

Each command was placed on a completed executable leaf (`status: "done"`, valid approval, valid review, valid harness `verification_record`) and checked with `python3 scripts/validate_plan.py --check`.

### Observed evidence

- **Two rejected commands:** `ls /` (`rc=4`) and `stat /dev/null` (`rc=4`).
- **Four accepted adversarial commands (`execution_result`):** `true` (`rc=0`), `echo ok` (`rc=0`), `python3 -c 'pass'` (`rc=0`), and `grep -q foo bar` (`rc=0`).
- **Additional check (`content_check`):** `grep -q foo bar` (`rc=0`).

| Command | `kind` | `evidence_class` | Observed result (`5cebc51`) | Root cause |
| --- | --- | --- | --- | --- |
| `ls /` | `command` | `execution_result` | **REJECTED** (`rc=4`) | Matched `EXISTENCE_STAT_LS_RE`. |
| `stat /dev/null` | `command` | `execution_result` | **REJECTED** (`rc=4`) | Matched `EXISTENCE_STAT_LS_RE`. |
| `true` | `command` / `test` | `execution_result` | **ACCEPTED (`rc=0`) — defect** | `is_existence_only_command()` returns `saw_existence`, which stays `False` for standalone `TRIVIAL_SEGMENT_RE` commands without a file-existence segment. |
| `echo ok` | `command` / `test` | `execution_result` | **ACCEPTED (`rc=0`) — defect** | Same root cause as `true`. |
| `python3 -c 'pass'` | `command` / `test` | `execution_result` | **ACCEPTED (`rc=0`) — defect** | Validator does not inspect inline Python `-c` ASTs for no-op bodies. |
| `grep -q foo bar` | `command` | `execution_result` | **ACCEPTED (`rc=0`) — defect** | Bare `grep` searches file text rather than proving code execution. |
| `grep -q foo bar` | `command` | `content_check` | **ACCEPTED (`rc=0`) — tradeoff** | Valid syntax as a file-content check, though brittle on comments/unrelated text. |

### Interpretation

- The four accepted `execution_result` bypasses (`true`, `echo ok`, `python3 -c 'pass'`, bare `grep -q foo bar`) are **known correctness defects** in v5 (`5cebc51`), recorded without modifying the frozen validator via four `@unittest.expectedFailure` tests in `scripts/test_validate_plan.py` (`AdversarialT6RegressionTests`).
- Static regex/AST checks cannot prove semantic sufficiency of arbitrary shell commands; the 8-point independent review gate (`verify_quality`) remains the primary defense beyond trivial patterns.

---

## T1 — Trivial Task Mode Selection (`rich#4206`)

- **Repository:** `Textualize/rich` (inspected read-only via GitHub MCP)
- **Issue:** `#4206` — *"[BUG] README states Python 3.8+ but project requires Python 3.9+"* (`https://github.com/Textualize/rich/issues/4206`)
- **Prompt:** `"Fix the Python minimum version line in Textualize/rich README.md (#4206)."`

### Observed evidence

- Selected `--minimal`.
- Repository inspection found `pyproject.toml` on `master` (version `15.1.0`) specifies `requires-python = ">=3.10"` (not `>=3.9.0`), and the repo root contains **18** `README*.md` files (`README.md:43` and `README.es.md:41` both still state `3.8`).
- Recording decision `d1` (`AWAITING_USER_DECISION`) caused `validate_plan.py next --json` to report `n1` as blocked by `d1:AWAITING_USER_DECISION`.
- In a temp dir, the `--minimal` plan's `state.json` measured **3,380 bytes / 141 lines** (`n0`, `n1`, `requirements`, `amendments`, `decisions`, structured `spec`, `verify`), with `--write=0` and `--check=0`.

### Interpretation

- **Verdict: Neutral** (hurt on ceremony/mode inflation, helped on research).
- For a trivial one-line edit, `--minimal` still imposes substantial schema ceremony and mode inflation (`n0`+`n1`, `requirements`, `amendments`, `spec`, approval, review, and harness verification).
- Research did prevent blindly writing `3.9` when `pyproject.toml` already required `>=3.10`.
- **Sample note:** This is a **single observation requiring more samples** before redesigning minimal mode.

---

## T2 — Moderate-Size Real Task Planning (`httpx#3986`)

- **Repository:** `encode/httpx` (inspected read-only via GitHub MCP)
- **Issue:** `#3986` — *"urlparse() breaks IPv6 netloc arguments (copy_with(netloc=...)) and skips default-port normalization for uppercase schemes"* (`https://github.com/encode/httpx/issues/3986`)
- **Prompt:** `"Plan a fix for encode/httpx #3986 (IPv6 netloc parsing in urlparse() and uppercase scheme default-port normalization)."`

### Observed evidence

- Selected `--quick` across two files (`httpx/_urlparse.py` and `tests/models/test_url.py`).
- Inspection verified `httpx/_urlparse.py:241-243` (`netloc.partition(":")`) breaks bracketed IPv6 while `AUTHORITY_REGEX` already exists at `httpx/_urlparse.py:126-135`, and `L322` passes raw `scheme` instead of `parsed_scheme` (`L319`) to `normalize_port()`. Existing tests were located at `tests/models/test_url.py` (`L579`, `L820-864`).
- A validated 4-node `--quick` plan (`n0` → `n1`, `n2`, `n3`; `REQ-1` ↔ `{n1, n3}`, `REQ-2` ↔ `{n2, n3}`) produced `state.json` = **6,468 bytes / 269 lines**, `--write=0`, `--check=0`, and `next --json` output `ready: ["n1"]`, `waiting: [n2 (unmet: n1), n3 (unmet: n2)]`.
- No local clone/pytest environment of `encode/httpx` was checked out, so `verify` was not executed against the real repository.

### Interpretation

- **Verdict: Positive (helped).** Specifically, planning surfaced **cross-file reuse** (`AUTHORITY_REGEX` inside `_urlparse.py` alongside `tests/models/test_url.py` regression conventions), **prevented conflicting parallel edits** by serializing `n1 → n2` on `httpx/_urlparse.py`, and traced both bugs to test node `n3`.
- Minor observed friction: serializing two 1–3 line edits in one file adds small graph overhead for single-agent execution, and maintaining `leaf_ids` manually adds clerical work.
- **Evidence boundary:** **One positive external task is evidence of usefulness, not proof of general effectiveness.**

---

## T4 — Ambiguous Request (`pallets/click`)

- **Repository:** `pallets/click` (inspected read-only via GitHub MCP)
- **Open issue anchors:** `#2645` — *"Eager open/close of a LazyFile for error handling can make fifo reading fail"* (`https://github.com/pallets/click/issues/2645`), `#3914` — *"`show_envvar=True` Drops Environment Variable from Error Messages When Using `auto_envvar_prefix`"*
- **Prompt:** `"Improve error handling in pallets/click."`

### Observed evidence

- Inspection verified `src/click/exceptions.py` defines 12 exception classes (`ClickException`, `UsageError`, `BadParameter`, `MissingParameter`, `NoSuchOption`, `NoSuchCommand`, `BadOptionUsage`, `BadArgumentUsage`, `NoArgsIsHelpError`, `FileError`, `Abort`, `Exit`), `src/click/utils.py:149-165` implements `LazyFile.open()` wrapping `OSError` in `FileError`, and open issues address distinct error-handling areas (`#2645`, `#3914`, `#944`).
- Under `SKILL.md` §1 (*"do not silently turn ambiguity into architecture"*), no speculative plan was produced; five repository-grounded clarifying questions were asked:
  1. Target scope: `#2645` (`LazyFile` FIFO), `#3914` (`show_envvar` + `auto_envvar_prefix` hint), `#944` (colorized exceptions), or `ClickException` hierarchy formatting?
  2. For `#2645`, drop eager open/close checks or probe with `stat`/`S_ISFIFO`?
  3. Are breaking changes to public error messages or exception classes allowed (given open Click 9.0 tracking issues)?
  4. Should CLI exit codes remain unchanged?
  5. Which platforms must be tested (Linux FIFOs vs Windows)?
- `validate_plan.py` has no check distinguishing genuine user requirements from fabricated requirements if `requirements[].node_ids` and `node.requirement_ids` are symmetric.

### Interpretation

- **Verdict: Neutral-to-Helped.** Prompt guidance prevented premature architecture invention and yielded grounded questions, but machine enforcement does **not** prevent fabricated symmetric requirements on vague requests.

---

## Summary of Limitations & Known Defects

1. **Known correctness defects (T6):** Standalone `true`, `echo ok`, `python3 -c 'pass'`, and bare `grep -q foo bar` under `execution_result` bypass `is_existence_only_command()` (only `ls /` and `stat /dev/null` were rejected).
2. **Minimal-mode ceremony / mode inflation (T1):** Single observation (`rich#4206`) showing ~3.4 KB / 141-line `state.json` for a 1-line edit; more samples are needed before considering any redesign.
3. **Same-file serialization & manual `leaf_ids` friction (T2):** Safe for parallel agents, minor overhead for single-agent fixes.
4. **Unverified execution on remote-only repos (T2):** `verify` / `pytest` could not run without a local clone.
5. **Fabricated symmetric requirements (T4):** Resisting ambiguous requests is prompt-enforced only.
6. **Live cross-host runtimes unverified:** End-to-end execution with live Gemini CLI, Claude Code, and Codex fresh reviewer subprocesses remains unrecorded.
