#!/usr/bin/env python3
"""Regression and integration tests for validate_plan.py (schema v5)."""

import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import validate_plan  # noqa: E402


REPO_ROOT = Path(__file__).parent.parent
VALIDATOR_SCRIPT = REPO_ROOT / "scripts" / "validate_plan.py"


def sample_state(mode: str = "full"):
    leaf_verify = {
        "kind": "command",
        "cmd": "python3 -c \"print('leaf ok')\"",
        "deferred_to": "n2",
        "evidence_mode": "executable",
        "evidence_class": "execution_result",
        "required_fields": ["command", "exit_code", "summary"],
    }
    integration_verify = {
        "kind": "command",
        "cmd": "python3 -c \"print('integration ok')\"",
        "deferred_to": None,
        "evidence_mode": "executable",
        "evidence_class": "execution_result",
        "required_fields": ["command", "exit_code", "summary"],
    }
    return {
        "schema_version": 5,
        "mode": mode,
        "goal": "Example",
        "limits": {"max_depth": 3, "max_nodes": 10, "max_leaves": 10, "max_tokens": 1000},
        "status": "review_gate",
        "contract_version": 1,
        "contract_sha256": None,
        "validator_path": None,
        "validator_sha256": None,
        "base_commit": None,
        "working_tree_dirty_at_plan": False,
        "git_execution_mode": "none",
        "queue": [],
        "leaf_ids": ["n1", "n2"],
        "integration_node_id": "n2",
        "requirements": [
            {"id": "REQ-1", "text": "Implement leaf", "priority": "must", "node_ids": ["n1"]},
            {"id": "REQ-2", "text": "Run integration check", "priority": "must", "node_ids": ["n2"]},
        ],
        "decisions": [],
        "approval": None,
        "review": None,
        "amendments": {
            "count": 0,
            "decomposition_threshold": 5,
            "hard_stop": 6,
            "decomposition_recorded": False,
            "decomposition_note": "",
            "history": [],
        },
        "nodes": {
            "n0": {
                "id": "n0",
                "title": "Root",
                "depth": 0,
                "parent": None,
                "children": ["n1", "n2"],
                "status": "split",
                "file": None,
                "symbol": "",
                "reads": [],
                "writes": [],
                "depends_on": [],
                "requirement_ids": [],
                "research": "",
                "spec": None,
                "verify": {"kind": "manual", "cmd": "", "deferred_to": None},
                "evidence": None,
                "decision": None,
                "result": "",
                "attempts": 0,
            },
            "n1": {
                "id": "n1",
                "title": "Leaf",
                "depth": 1,
                "parent": "n0",
                "children": [],
                "status": "atomic",
                "file": "src/a.py",
                "symbol": "run",
                "reads": [],
                "writes": [],
                "depends_on": [],
                "requirement_ids": ["REQ-1"],
                "research": "",
                "spec": {
                    "inputs": [],
                    "outputs": [],
                    "interfaces": [],
                    "steps": ["Implement"],
                    "edge_cases": [],
                    "definition_of_done": ["Pass"],
                },
                "verify": leaf_verify,
                "evidence": None,
                "decision": None,
                "result": "",
                "attempts": 0,
            },
            "n2": {
                "id": "n2",
                "title": "Integration",
                "depth": 1,
                "parent": "n0",
                "children": [],
                "status": "atomic",
                "file": None,
                "symbol": "",
                "reads": [],
                "writes": [],
                "depends_on": ["n1"],
                "requirement_ids": ["REQ-2"],
                "research": "",
                "spec": {
                    "inputs": [],
                    "outputs": [],
                    "interfaces": [],
                    "steps": ["Verify"],
                    "edge_cases": [],
                    "definition_of_done": ["Pass"],
                },
                "verify": integration_verify,
                "evidence": None,
                "decision": None,
                "result": "",
                "attempts": 0,
            },
        },
    }


def make_checklist(override: dict[str, str] | None = None) -> dict[str, str]:
    data = {key: "PASS" for key in validate_plan.QUALITY_CHECKLIST_IDS}
    if override:
        data.update(override)
    return data


def make_passing_record(node_id: str, cmd: str, git_head: str | None = None) -> dict:
    rec = {
        "recorded_by": validate_plan.HARNESS_ID,
        "node_id": node_id,
        "command": cmd,
        "cmd_sha256": validate_plan.sha256_text(cmd),
        "exit_status": 0,
        "outcome": "PASS",
        "git_head": git_head,
        "git_dirty": False if git_head else None,
        "checked_at": "2026-12-25T12:00:00Z",
        "stdout_sha256": validate_plan.sha256_text("ok"),
        "stderr_sha256": validate_plan.sha256_text(""),
        "stdout_tail": "ok",
        "stderr_tail": "",
    }
    rec["record_sha256"] = validate_plan.compute_verification_record_hash(rec)
    return rec


def run_cli(*args: str) -> tuple[int, str, str]:
    old_argv = sys.argv
    stderr = StringIO()
    stdout = StringIO()
    try:
        sys.argv = ["validate_plan.py", *args]
        with redirect_stderr(stderr):
            old_stdout = sys.stdout
            sys.stdout = stdout
            try:
                code = validate_plan.main(list(args))
            finally:
                sys.stdout = old_stdout
    finally:
        sys.argv = old_argv
    return code, stdout.getvalue(), stderr.getvalue()


def prepare_approved_and_reviewed(plan_dir: Path, state: dict, verdict: str = "PASS", findings: list | None = None) -> None:
    (plan_dir / "contract.md").write_text("# Contract\n", encoding="utf-8")
    state["contract_sha256"] = validate_plan.contract_file_sha256(plan_dir)
    (plan_dir / "state.json").write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    code, _, err = run_cli("--write", str(plan_dir))
    assert code == 0, err
    code, _, err = run_cli("--approve", "--approved-by", "reviewer-owner", str(plan_dir))
    assert code == 0, err
    code, _, err = run_cli("review", "--start", "--reviewer-id", "ind-rev-1", "--context", "fresh", str(plan_dir))
    assert code == 0, err
    checklist_file = plan_dir / "_checklist.json"
    checklist_file.write_text(json.dumps(make_checklist()), encoding="utf-8")
    findings_args: list[str] = []
    if findings is not None:
        findings_file = plan_dir / "_findings.json"
        findings_file.write_text(json.dumps(findings), encoding="utf-8")
        findings_args = ["--findings", str(findings_file)]
    code, _, err = run_cli(
        "review", "--record", "--verdict", verdict,
        "--reviewer-id", "ind-rev-1", "--context", "fresh",
        "--checklist", str(checklist_file),
        *findings_args,
        str(plan_dir),
    )
    assert code == 0, err
    checklist_file.unlink()
    if findings is not None:
        (plan_dir / "_findings.json").unlink()


class ValidatorTests(unittest.TestCase):
    # --- Existing v4 regressions upgraded to v5 ---
    def test_valid_state(self):
        self.assertEqual(validate_plan.validate(sample_state()), [])

    def test_cycle_is_rejected(self):
        state = sample_state()
        state["nodes"]["n1"]["depends_on"] = ["n2"]
        state["nodes"]["n2"]["depends_on"] = ["n1"]
        errors = validate_plan.validate(state)
        self.assertTrue(any("cycle" in error for error in errors))

    def test_projection_drift_is_rejected_with_exit_projection(self):
        state = sample_state()
        with tempfile.TemporaryDirectory() as directory:
            plan_dir = Path(directory)
            (plan_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")
            (plan_dir / "tree.md").write_text("stale\n", encoding="utf-8")
            (plan_dir / "tasks.md").write_text("stale\n", encoding="utf-8")
            code, _, err = run_cli("--check", str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_PROJECTION)
            self.assertIn("[PROJECTION]", err)

    def test_stale_node_projection_and_idempotence(self):
        state = sample_state()
        with tempfile.TemporaryDirectory() as directory:
            plan_dir = Path(directory)
            (plan_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")
            code, _, err = run_cli("--write", str(plan_dir))
            self.assertEqual(code, 0, err)
            self.assertTrue((plan_dir / "nodes" / "n1.md").is_file())
            code, _, err = run_cli("--check", str(plan_dir))
            self.assertEqual(code, 0, err)

            (plan_dir / "nodes" / "n1.md").write_text("obsolete node file\n", encoding="utf-8")
            code, _, err = run_cli("--check", str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_PROJECTION)
            self.assertIn("nodes/n1.md", err)

    def test_orphan_n_file_pruned_and_unexpected_entry_refused(self):
        state = sample_state()
        with tempfile.TemporaryDirectory() as directory:
            plan_dir = Path(directory)
            (plan_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")
            self.assertEqual(run_cli("--write", str(plan_dir))[0], 0)

            orphan_node = plan_dir / "nodes" / "n99.md"
            orphan_node.write_text("orphan\n", encoding="utf-8")
            code, _, err = run_cli("--check", str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_PROJECTION)
            self.assertIn("n99.md", err)

            code, _, err = run_cli("--write", str(plan_dir))
            self.assertEqual(code, 0, err)
            self.assertFalse(orphan_node.exists())

            orphan_notes = plan_dir / "nodes" / "notes.md"
            orphan_notes.write_text("human notes\n", encoding="utf-8")
            code, _, err = run_cli("--check", str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_PROJECTION)
            self.assertIn("notes.md", err)
            code, _, err = run_cli("--write", str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_PROJECTION)
            self.assertIn("notes.md", err)
            self.assertTrue(orphan_notes.exists())
            orphan_notes.unlink()

            subdir = plan_dir / "nodes" / "subdir"
            subdir.mkdir()
            code, _, err = run_cli("--check", str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_PROJECTION)
            self.assertIn("subdir", err)
            code, _, err = run_cli("--write", str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_PROJECTION)
            self.assertIn("subdir", err)
            subdir.rmdir()

            target = plan_dir / "outside.md"
            target.write_text("x\n", encoding="utf-8")
            link = plan_dir / "nodes" / "n42.md"
            link.symlink_to(target)
            code, _, err = run_cli("--check", str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_PROJECTION)
            self.assertIn("n42.md", err)
            code, _, err = run_cli("--write", str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_PROJECTION)
            self.assertIn("n42.md", err)
            self.assertTrue(link.is_symlink())

    def test_minimal_mode_skips_tree_and_nodes(self):
        state = sample_state(mode="minimal")
        with tempfile.TemporaryDirectory() as directory:
            plan_dir = Path(directory)
            (plan_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")
            code, _, err = run_cli("--write", str(plan_dir))
            self.assertEqual(code, 0, err)
            self.assertTrue((plan_dir / "tasks.md").is_file())
            self.assertFalse((plan_dir / "tree.md").exists())
            self.assertFalse((plan_dir / "nodes").exists())
            self.assertNotIn("nodes/", (plan_dir / "tasks.md").read_text(encoding="utf-8"))
            self.assertEqual(run_cli("--check", str(plan_dir))[0], 0)

            (plan_dir / "tree.md").write_text("stray\n", encoding="utf-8")
            code, _, err = run_cli("--check", str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_PROJECTION)
            self.assertIn("tree.md", err)

    def test_unsafe_node_id_is_rejected(self):
        state = sample_state()
        state["nodes"]["../evil"] = {**state["nodes"]["n1"], "id": "../evil"}
        state["nodes"]["n0"]["children"].append("../evil")
        state["leaf_ids"].append("../evil")
        errors = validate_plan.validate_structure(state)
        self.assertTrue(any("unsafe node id" in e for e in errors))

    def test_version_migration_hints_and_strict_enums(self):
        state = sample_state()
        state["schema_version"] = 4
        errors = validate_plan.validate_structure(state)
        self.assertTrue(any("migrate to schema_version 5" in e for e in errors))

        state["schema_version"] = 3
        errors = validate_plan.validate_structure(state)
        self.assertTrue(any("migrate to schema_version 4 then 5" in e for e in errors))

        state = sample_state()
        state["mode"] = "turbo"
        state["status"] = "in_progress"
        state["nodes"]["n1"]["status"] = "waived"
        errors = validate_plan.validate_structure(state)
        self.assertTrue(any("mode must be one of" in e for e in errors))
        self.assertTrue(any("status must be one of" in e for e in errors))
        self.assertTrue(any("invalid node status" in e for e in errors))

    def test_unordered_write_read_conflict_is_rejected(self):
        state = sample_state()
        state["nodes"]["n2"]["reads"] = ["src/a.py"]
        state["nodes"]["n2"]["depends_on"] = []
        errors = validate_plan.validate(state)
        self.assertTrue(any("n1 and n2" in error for error in errors))

    def test_transitive_dependency_makes_overlap_ordered(self):
        state = sample_state()
        state["nodes"]["n1"]["writes"] = ["shared.txt"]
        state["nodes"]["n2"]["writes"] = ["shared.txt"]
        state["nodes"]["n2"]["depends_on"] = ["n1"]
        self.assertFalse(any("n1 and n2" in error for error in validate_plan.validate(state)))

    def test_existence_only_commands_rejected_and_substantive_accepted(self):
        for bad in (
            "test -f report.md",
            "test -f report.md && true",
            "test -s report.md && echo ok",
            "[ -f out.txt ]",
            "[[ -e dir ]]",
            "stat report.md",
            "ls -la report.md",
            "ls report.md | cat",
        ):
            self.assertTrue(validate_plan.is_existence_only_command(bad), bad)

        for good in (
            "test -f report.md && grep -q PASS report.md",
            "test -f report.md && python3 -c \"assert len(open('report.md').read()) > 10\"",
            "ls report.md | wc -l",
            "pytest tests/",
        ):
            self.assertFalse(validate_plan.is_existence_only_command(good), good)

        state = sample_state()
        state["nodes"]["n1"]["verify"]["cmd"] = "test -f report.md"
        errors = validate_plan.validate_evidence(state)
        self.assertTrue(any("existence-only" in e for e in errors))

    def test_evidence_outcomes_exit_status_and_required_fields(self):
        state = sample_state()
        state["nodes"]["n1"]["status"] = "done"
        state["nodes"]["n1"]["evidence"] = {
            "outcome": "PASS",
            "exit_status": 1,
            "checked_at": "2026-12-25T12:00:00Z",
            "command": state["nodes"]["n1"]["verify"]["cmd"],
            "fields": {"command": "pytest", "exit_code": 1},
            "notes": "",
        }
        errors = validate_plan.validate_evidence(state)
        self.assertTrue(any("exit_status 0" in e for e in errors))
        self.assertTrue(any("missing required field 'summary'" in e for e in errors))
        self.assertTrue(any("verification_record" in e for e in errors))

        # With valid harness verification_record, executable done passes
        cmd = state["nodes"]["n1"]["verify"]["cmd"]
        state["nodes"]["n1"]["evidence"] = {
            "outcome": "PASS",
            "exit_status": 0,
            "checked_at": "2026-12-25T12:00:00Z",
            "command": cmd,
            "fields": {"command": cmd, "exit_code": 0, "summary": "ok"},
            "notes": "",
            "verification_record": make_passing_record("n1", cmd),
        }
        self.assertEqual(validate_plan.validate_evidence(state), [])

        # Manual PASS still works without shell verification_record
        state["nodes"]["n1"]["verify"] = {
            "kind": "manual",
            "cmd": "",
            "deferred_to": None,
            "evidence_mode": "manual",
            "evidence_class": "manual_review",
            "required_fields": ["reviewer", "artifact_ref"],
        }
        state["nodes"]["n1"]["evidence"] = {
            "outcome": "PASS",
            "exit_status": None,
            "checked_at": None,
            "command": None,
            "fields": {"reviewer": "ops-lead", "artifact_ref": "ticket-42"},
            "notes": "Approved",
        }
        self.assertEqual(validate_plan.validate_evidence(state), [])

    def test_deferred_to_self_or_ancestor_is_rejected(self):
        state = sample_state()
        state["nodes"]["n1"]["verify"]["deferred_to"] = "n1"
        self.assertTrue(any("self" in e for e in validate_plan.validate_evidence(state)))

        state = sample_state()
        state["nodes"]["n2"]["verify"]["deferred_to"] = "n1"
        self.assertTrue(any("ancestor" in e for e in validate_plan.validate_evidence(state)))

    def test_decisions_and_waivers(self):
        state = sample_state()
        state["nodes"]["n1"]["status"] = "done"
        state["nodes"]["n1"]["decision"] = {
            "state": "AWAITING_USER_DECISION",
            "reason": "Waiting for approval",
            "blocks": ["n999"],
        }
        state["nodes"]["n2"]["decision"] = {
            "state": "OPEN_MAYBE",
            "reason": "",
            "blocks": "not-a-list",
        }
        state["decisions"] = [
            {"id": "d1", "state": "AWAITING_USER_DECISION", "summary": "Need key", "blocks": ["n888"]},
            {"id": "d1", "state": "RESOLVED", "summary": "Dup", "blocks": []},
            {"id": "d2", "state": "INVALID_STATE", "summary": "   ", "blocks": "bad"},
        ]
        errors = validate_plan.validate_decisions(state)
        self.assertTrue(any("missing node 'n999'" in e for e in errors))
        self.assertTrue(any("AWAITING_USER_DECISION" in e and "done" in e for e in errors))
        self.assertTrue(any("n2: decision.state" in e for e in errors))
        self.assertTrue(any("n2: decision.blocks must be a list" in e for e in errors))
        self.assertTrue(any("duplicate decision id" in e for e in errors))
        self.assertTrue(any("missing node 'n888'" in e for e in errors))
        self.assertTrue(any("decisions[2]: state must be one of" in e for e in errors))
        self.assertTrue(any("decisions[2]: summary must be a non-empty string" in e for e in errors))
        self.assertTrue(any("decisions[2]: blocks must be a list" in e for e in errors))

        state = sample_state()
        state["nodes"]["n1"]["status"] = "done"
        state["nodes"]["n1"]["decision"] = {"state": "WAIVED", "reason": "Accepted gap", "blocks": ["n2"]}
        state["nodes"]["n1"]["evidence"] = {"outcome": "UNVERIFIED", "exit_status": None, "fields": {}}
        self.assertEqual(validate_plan.validate(state), [])

    def test_relative_validator_path_and_sha256_verification(self):
        state = sample_state()
        state["validator_path"] = "/abs/path/validate_plan.py"
        self.assertTrue(any("relative path" in e for e in validate_plan.validate_structure(state)))

        state["validator_path"] = "../escape/validate_plan.py"
        self.assertTrue(any("relative path" in e for e in validate_plan.validate_structure(state)))

        state["validator_path"] = "scripts/validate_plan.py"
        state["validator_sha256"] = "not-a-sha"
        self.assertTrue(any("64-character lowercase hex" in e for e in validate_plan.validate_structure(state)))

        real_sha = hashlib.sha256(VALIDATOR_SCRIPT.read_bytes()).hexdigest()
        state["validator_sha256"] = real_sha
        with tempfile.TemporaryDirectory() as directory:
            plan_dir = Path(directory)
            (plan_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")
            code, _, err = run_cli("--write", "--repo-root", str(REPO_ROOT), str(plan_dir))
            self.assertEqual(code, 0, err)
            code, _, err = run_cli("--check", "--repo-root", str(REPO_ROOT), str(plan_dir))
            self.assertEqual(code, 0, err)

            state["validator_sha256"] = "0" * 64
            (plan_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")
            code, _, err = run_cli("--check", "--repo-root", str(REPO_ROOT), str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_STRUCTURE)
            self.assertIn("mismatch", err)

    def test_repo_root_precedence_and_traversal_escapes(self):
        for bad in (
            r"C:\tools\validate_plan.py",
            r"\\server\share\validate_plan.py",
            "scripts/../../outside.py",
        ):
            state = sample_state()
            state["validator_path"] = bad
            self.assertTrue(any("relative path" in e for e in validate_plan.validate_structure(state)), bad)

        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            outer_repo = base / "outer"
            inner_repo = outer_repo / "inner"
            plan_dir = inner_repo / ".plans" / "demo"
            plan_dir.mkdir(parents=True)
            (outer_repo / ".git").mkdir()
            (inner_repo / ".git").mkdir()

            self.assertEqual(validate_plan.detect_repo_root(plan_dir, str(outer_repo)), outer_repo.resolve())
            self.assertEqual(validate_plan.detect_repo_root(plan_dir), inner_repo.resolve())
            no_git = base / "plain" / "demo"
            no_git.mkdir(parents=True)
            self.assertEqual(validate_plan.detect_repo_root(no_git), no_git.parent.resolve())

            outside_file = base / "outside_validator.py"
            outside_file.write_text("# outside\n", encoding="utf-8")
            link_path = inner_repo / "escape_validator.py"
            link_path.symlink_to(outside_file)
            _, errs = validate_plan.resolve_validator_path({"validator_path": "escape_validator.py"}, inner_repo)
            self.assertTrue(any("escapes repo root" in e for e in errs), errs)

            real_bytes = VALIDATOR_SCRIPT.read_bytes()
            outer_val = outer_repo / "scripts" / "validate_plan.py"
            outer_val.parent.mkdir(parents=True)
            outer_val.write_bytes(real_bytes)
            inner_val = inner_repo / "scripts" / "validate_plan.py"
            inner_val.parent.mkdir(parents=True)
            inner_val.write_text("# different\n", encoding="utf-8")

            state = sample_state()
            state["validator_path"] = "scripts/validate_plan.py"
            state["validator_sha256"] = hashlib.sha256(real_bytes).hexdigest()
            (plan_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")

            code, _, err = run_cli("--write", str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_STRUCTURE)
            self.assertIn("mismatch", err)
            code, _, err = run_cli("--write", "--repo-root", str(outer_repo), str(plan_dir))
            self.assertEqual(code, 0, err)
            code, _, err = run_cli("--check", "--repo-root", str(outer_repo), str(plan_dir))
            self.assertEqual(code, 0, err)

    def test_planner_validator_env_discovery(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            custom_val = base / "custom_validate_plan.py"
            custom_val.write_text("# custom\n", encoding="utf-8")
            resolved, errs = validate_plan.discover_validator({})
            self.assertEqual(errs, [])
            self.assertEqual(resolved, VALIDATOR_SCRIPT.resolve())

            resolved, errs = validate_plan.resolve_validator_path(
                {"validator_path": None}, base, env={"PLANNER_VALIDATOR": str(custom_val)}
            )
            self.assertEqual(errs, [])
            self.assertEqual(resolved, custom_val.resolve())

            _, errs = validate_plan.discover_validator({"PLANNER_VALIDATOR": str(base / "missing.py")})
            self.assertTrue(any("PLANNER_VALIDATOR points to a missing file" in e for e in errs))

            repo_val = base / "scripts" / "validate_plan.py"
            repo_val.parent.mkdir(parents=True)
            repo_val.write_text("# repo\n", encoding="utf-8")
            resolved, errs = validate_plan.resolve_validator_path(
                {"validator_path": "scripts/validate_plan.py"},
                base,
                env={"PLANNER_VALIDATOR": str(base / "missing.py")},
            )
            self.assertEqual(errs, [])
            self.assertEqual(resolved, repo_val.resolve())

    # --- New v5 tests for mechanisms 1-9 ---
    def test_approval_hash_progress_survival_invalidation_and_write_immutability(self):
        state = sample_state()
        with tempfile.TemporaryDirectory() as directory:
            plan_dir = Path(directory)
            (plan_dir / "contract.md").write_text("# Contract v1\n", encoding="utf-8")
            state["contract_sha256"] = validate_plan.contract_file_sha256(plan_dir)
            (plan_dir / "state.json").write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
            self.assertEqual(run_cli("--write", str(plan_dir))[0], 0)

            # --approve requires --approved-by
            code, _, _ = run_cli("--approve", str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_USAGE)

            code, _, err = run_cli("--approve", "--approved-by", "alice", str(plan_dir))
            self.assertEqual(code, 0, err)
            approved_bytes = (plan_dir / "state.json").read_bytes()

            # --write NEVER modifies state.json or approval
            code, _, err = run_cli("--write", str(plan_dir))
            self.assertEqual(code, 0, err)
            self.assertEqual((plan_dir / "state.json").read_bytes(), approved_bytes)

            # Progress-only edits preserve approval
            st = json.loads(approved_bytes)
            st["queue"] = ["n1"]
            st["nodes"]["n1"]["status"] = "ready"
            st["nodes"]["n1"]["attempts"] = 2
            st["nodes"]["n1"]["result"] = "working"
            (plan_dir / "state.json").write_text(json.dumps(st, indent=2) + "\n", encoding="utf-8")
            self.assertEqual(run_cli("--write", str(plan_dir))[0], 0)
            code, _, err = run_cli("--check", str(plan_dir))
            self.assertEqual(code, 0, err)

            # Plan-content edit invalidates approval with EXIT_APPROVAL (5)
            st["nodes"]["n1"]["spec"]["steps"].append("Extra unapproved step")
            (plan_dir / "state.json").write_text(json.dumps(st, indent=2) + "\n", encoding="utf-8")
            code, _, err = run_cli("--check", str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_APPROVAL)
            self.assertIn("[APPROVAL]", err)

            # Direct contract.md edit invalidates approval even if state.json untouched
            st["nodes"]["n1"]["spec"]["steps"].pop()
            (plan_dir / "state.json").write_text(json.dumps(st, indent=2) + "\n", encoding="utf-8")
            (plan_dir / "contract.md").write_text("# Contract v1 TAMPERED\n", encoding="utf-8")
            code, _, err = run_cli("--check", str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_APPROVAL)
            self.assertIn("contract.md digest mismatch", err)

    def test_harness_verify_gates_pass_fail_timeout_and_tamper(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
            (repo / "README.md").write_text("hi\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True)
            head = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()

            plan_dir = repo / ".plans" / "p"
            plan_dir.mkdir(parents=True)
            state = sample_state()
            (plan_dir / "state.json").write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")

            # Unapproved verify refused (EXIT_APPROVAL = 5)
            code, _, _ = run_cli("verify", "n1", "--repo-root", str(repo), str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_APPROVAL)

            # Approved but unreviewed verify refused (EXIT_REVIEW = 6)
            (plan_dir / "contract.md").write_text("# C\n", encoding="utf-8")
            state["contract_sha256"] = validate_plan.contract_file_sha256(plan_dir)
            (plan_dir / "state.json").write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
            self.assertEqual(run_cli("--write", str(plan_dir))[0], 0)
            self.assertEqual(run_cli("--approve", "--approved-by", "alice", str(plan_dir))[0], 0)
            code, _, _ = run_cli("verify", "n1", "--repo-root", str(repo), str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_REVIEW)

            # Review PASS-WITH-WARNINGS unlocks verify
            prepare_approved_and_reviewed(
                plan_dir,
                state,
                verdict="PASS-WITH-WARNINGS",
                findings=[{"id": "W-1", "severity": "warning", "message": "non-blocking note"}],
            )
            # Dependency ordering enforced: n2 cannot run before n1 is done
            code, _, err = run_cli("verify", "n2", "--repo-root", str(repo), str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_USAGE)
            self.assertIn("dependency n1", err)

            # n1 passes and records git_head + record_sha256; --mark-done sets done
            code, _, err = run_cli("verify", "n1", "--mark-done", "--repo-root", str(repo), str(plan_dir))
            self.assertEqual(code, 0, err)
            st = json.loads((plan_dir / "state.json").read_text(encoding="utf-8"))
            rec = st["nodes"]["n1"]["evidence"]["verification_record"]
            self.assertEqual(st["nodes"]["n1"]["status"], "done")
            self.assertEqual(rec["recorded_by"], validate_plan.HARNESS_ID)
            self.assertEqual(rec["git_head"], head)
            self.assertEqual(rec["exit_status"], 0)
            self.assertEqual(rec["outcome"], "PASS")

            # Failing command produces FAIL + EXIT_VERIFY_FAILED (7), never PASS/done
            st2 = sample_state()
            st2["nodes"]["n1"]["verify"]["cmd"] = "python3 -c \"print('PASS'); import sys; sys.exit(3)\""
            plan2 = repo / ".plans" / "failplan"
            plan2.mkdir(parents=True)
            prepare_approved_and_reviewed(plan2, st2)
            code, _, _ = run_cli("verify", "n1", "--mark-done", "--repo-root", str(repo), str(plan2))
            self.assertEqual(code, validate_plan.EXIT_VERIFY_FAILED)
            st2_after = json.loads((plan2 / "state.json").read_text(encoding="utf-8"))
            self.assertEqual(st2_after["nodes"]["n1"]["status"], "failed")
            self.assertEqual(st2_after["nodes"]["n1"]["evidence"]["outcome"], "FAIL")
            self.assertEqual(st2_after["nodes"]["n1"]["evidence"]["exit_status"], 3)

            # Timeout produces FAIL + EXIT_VERIFY_FAILED
            st3 = sample_state()
            st3["nodes"]["n1"]["verify"]["cmd"] = "python3 -c \"import time; time.sleep(5)\""
            plan3 = repo / ".plans" / "timeoutplan"
            plan3.mkdir(parents=True)
            prepare_approved_and_reviewed(plan3, st3)
            code, _, _ = run_cli("verify", "n1", "--timeout", "1", "--repo-root", str(repo), str(plan3))
            self.assertEqual(code, validate_plan.EXIT_VERIFY_FAILED)
            st3_after = json.loads((plan3 / "state.json").read_text(encoding="utf-8"))
            self.assertEqual(st3_after["nodes"]["n1"]["evidence"]["outcome"], "FAIL")
            self.assertIsNone(st3_after["nodes"]["n1"]["evidence"]["exit_status"])

            # Free-text done claim without verification_record rejected
            fake = sample_state()
            fake["nodes"]["n1"]["status"] = "done"
            fake["nodes"]["n1"]["result"] = "PASS: trust me"
            fake["nodes"]["n1"]["evidence"] = {
                "outcome": "PASS",
                "exit_status": 0,
                "checked_at": "2026-12-25T12:00:00Z",
                "command": fake["nodes"]["n1"]["verify"]["cmd"],
                "fields": {"command": "x", "exit_code": 0, "summary": "PASS"},
                "notes": "",
            }
            self.assertTrue(any("verification_record" in e for e in validate_plan.validate_evidence(fake)))

            # Tampered record_sha256 rejected
            st["nodes"]["n1"]["evidence"]["verification_record"]["record_sha256"] = "f" * 64
            (plan_dir / "state.json").write_text(json.dumps(st), encoding="utf-8")
            code, _, err = run_cli("--check", str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_EVIDENCE)
            self.assertIn("mismatch", err)

    def test_bidirectional_traceability_rules(self):
        # Asymmetric link (req lists n1, n1 omits REQ-1)
        state = sample_state()
        state["nodes"]["n1"]["requirement_ids"] = []
        errs = validate_plan.validate_traceability(state)
        self.assertTrue(any("orphan leaf" in e for e in errs))
        self.assertTrue(any("traceability mismatch" in e for e in errs))

        # Split-only requirement rejected
        state = sample_state()
        state["requirements"].append({"id": "REQ-3", "text": "Only split", "priority": "could", "node_ids": ["n0"]})
        state["nodes"]["n0"]["requirement_ids"] = ["REQ-3"]
        errs = validate_plan.validate_traceability(state)
        self.assertTrue(any("at least one leaf node" in e for e in errs))

        # CLI returns EXIT_TRACEABILITY (9)
        with tempfile.TemporaryDirectory() as directory:
            plan_dir = Path(directory)
            bad = sample_state()
            bad["nodes"]["n2"]["requirement_ids"] = ["REQ-1"]
            (plan_dir / "state.json").write_text(json.dumps(bad), encoding="utf-8")
            code, _, err = run_cli("--check", str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_TRACEABILITY)
            self.assertIn("[TRACEABILITY]", err)

    def test_review_gate_crash_safe_retries_checklist_and_degraded_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            plan_dir = Path(directory)
            state = sample_state()
            (plan_dir / "state.json").write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
            checklist_path = plan_dir / "chk.json"
            checklist_path.write_text(json.dumps(make_checklist()), encoding="utf-8")

            # 1. Start + PASS
            self.assertEqual(run_cli("review", "--start", "--reviewer-id", "rev-a", "--max-attempts", "2", str(plan_dir))[0], 0)
            st_mid = json.loads((plan_dir / "state.json").read_text(encoding="utf-8"))
            self.assertEqual(st_mid["review"]["state"], "FAIL")
            self.assertTrue(st_mid["review"]["in_progress"])

            self.assertEqual(
                run_cli("review", "--record", "--verdict", "PASS", "--reviewer-id", "rev-a", "--checklist", str(checklist_path), str(plan_dir))[0],
                0,
            )
            st_pass = json.loads((plan_dir / "state.json").read_text(encoding="utf-8"))
            self.assertEqual(st_pass["review"]["state"], "PASS")

            # 2. Starting review #2 immediately destroys prior PASS (crash-safe fail-closed)
            self.assertEqual(run_cli("review", "--start", "--reviewer-id", "rev-b", str(plan_dir))[0], 0)
            st_crash = json.loads((plan_dir / "state.json").read_text(encoding="utf-8"))
            self.assertEqual(st_crash["review"]["state"], "FAIL")
            self.assertTrue(st_crash["review"]["in_progress"])
            self.assertIsNone(st_crash["review"]["completed_at"])

            # 3. Invalid checklist keys rejected
            bad_chk = plan_dir / "bad_chk.json"
            bad_chk.write_text(json.dumps({"completeness": "PASS"}), encoding="utf-8")
            code, _, _ = run_cli("review", "--record", "--verdict", "PASS", "--reviewer-id", "rev-b", "--checklist", str(bad_chk), str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_REVIEW)

            # 4. PASS rejected if any item is FAIL or same_context_degraded without approval
            fail_chk = plan_dir / "fail_chk.json"
            fail_chk.write_text(json.dumps(make_checklist({"verify_quality": "FAIL"})), encoding="utf-8")
            code, _, _ = run_cli("review", "--record", "--verdict", "PASS", "--reviewer-id", "rev-b", "--checklist", str(fail_chk), str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_REVIEW)

            code, _, _ = run_cli(
                "review", "--record", "--verdict", "PASS", "--reviewer-id", "rev-b",
                "--context", "same_context_degraded", "--checklist", str(checklist_path), str(plan_dir),
            )
            self.assertEqual(code, validate_plan.EXIT_REVIEW)

            # 5. Explicitly approved WAIVED_DEGRADED accepted
            code, _, err = run_cli(
                "review", "--record", "--verdict", "WAIVED_DEGRADED", "--reviewer-id", "rev-b",
                "--context", "same_context_degraded", "--checklist", str(checklist_path),
                "--degraded-reason", "host lacks subagents", "--degraded-approved-by", "owner",
                str(plan_dir),
            )
            self.assertEqual(code, 0, err)

            # 6. Bounded retry cap enforced (attempts == max_attempts == 2)
            code, _, err = run_cli("review", "--start", "--reviewer-id", "rev-c", str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_REVIEW)
            self.assertIn("exhausted", err)

    def test_next_frontier_deterministic_json_and_decision_blocks(self):
        state = sample_state()
        state["decisions"] = [
            {"id": "d1", "state": "AWAITING_USER_DECISION", "summary": "Hold n1", "blocks": ["n1"]},
        ]
        frontier = validate_plan.compute_frontier(state)
        self.assertEqual(frontier["ready"], [])
        self.assertEqual([item["id"] for item in frontier["blocked"]], ["n1"])
        self.assertEqual(frontier["waiting"], [{"id": "n2", "unmet_deps": ["n1"]}])

        state["decisions"] = []
        with tempfile.TemporaryDirectory() as directory:
            plan_dir = Path(directory)
            (plan_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")
            code, out1, err = run_cli("next", "--json", str(plan_dir))
            self.assertEqual(code, 0, err)
            code, out2, _ = run_cli("next", "--json", str(plan_dir))
            self.assertEqual(code, 0)
            self.assertEqual(out1, out2)
            parsed = json.loads(out1)
            self.assertEqual(parsed["ready"], ["n1"])
            self.assertFalse(parsed["approval_valid"])
            self.assertFalse(parsed["review_valid"])

    def test_amendment_iteration_limits_and_cli(self):
        with tempfile.TemporaryDirectory() as directory:
            plan_dir = Path(directory)
            state = sample_state()
            (plan_dir / "state.json").write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")

            for i in range(1, 5):
                code, _, err = run_cli("amend", "--id", f"A-00{i}", "--tier", "additive", "--summary", f"edit {i}", str(plan_dir))
                self.assertEqual(code, 0, err)

            # Iteration 5 without decomposition note rejected (EXIT_AMENDMENT = 8)
            code, _, err = run_cli("amend", "--id", "A-005", "--tier", "additive", "--summary", "edit 5", str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_AMENDMENT)
            self.assertIn("decomposition threshold", err)

            # Iteration 5 with decomposition note succeeds
            code, _, err = run_cli(
                "amend", "--id", "A-005", "--tier", "breaking", "--summary", "edit 5",
                "--decomposition-note", "Split n1 into subplan n1.sub", str(plan_dir),
            )
            self.assertEqual(code, 0, err)

            # Iteration 6 hard stop rejected (EXIT_AMENDMENT = 8)
            code, _, err = run_cli("amend", "--id", "A-006", "--tier", "additive", "--summary", "edit 6", str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_AMENDMENT)
            self.assertIn("hard stop", err)

            # History length mismatch rejected
            st = json.loads((plan_dir / "state.json").read_text(encoding="utf-8"))
            st["amendments"]["history"].pop()
            self.assertTrue(any("history length" in e for e in validate_plan.validate_amendments(st)))

    def test_pre_commit_hook_install_overwrite_refusal_and_staged_only_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)

            # Copy validator into temp repo so hook finds $REPO_ROOT/scripts/validate_plan.py
            val_dir = repo / "scripts"
            val_dir.mkdir()
            (val_dir / "validate_plan.py").write_bytes(VALIDATOR_SCRIPT.read_bytes())

            # Refuse overwriting unrelated existing hook without --force
            hook_file = repo / ".git" / "hooks" / "pre-commit"
            hook_file.write_text("#!/bin/sh\necho custom\n", encoding="utf-8")
            code, _, err = run_cli("install-hook", "--repo-root", str(repo))
            self.assertEqual(code, validate_plan.EXIT_STRUCTURE)
            self.assertIn("refusing to overwrite", err)

            # Install with --force
            code, _, err = run_cli("install-hook", "--repo-root", str(repo), "--force")
            self.assertEqual(code, 0, err)
            self.assertTrue(hook_file.stat().st_mode & stat.S_IXUSR)

            # Committing unrelated non-planner file succeeds without running validator
            (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "app.py"], check=True)
            ok_non_plan = subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "non-plan"], capture_output=True, text=True)
            self.assertEqual(ok_non_plan.returncode, 0, ok_non_plan.stderr)

            # Committing staged INVALID planner artifact fails hook
            plan_dir = repo / "plans" / "demo"
            plan_dir.mkdir(parents=True)
            state = sample_state()
            (plan_dir / "state.json").write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "plans/demo/state.json"], check=True)
            bad_commit = subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "bad-plan"], capture_output=True, text=True)
            self.assertNotEqual(bad_commit.returncode, 0)
            self.assertIn("[PROJECTION]", bad_commit.stderr)

            # Generate projections, stage them, also create unstaged change to verify non-blocking warning
            subprocess.run([sys.executable, str(val_dir / "validate_plan.py"), "--write", str(plan_dir)], check=True)
            subprocess.run(["git", "-C", str(repo), "add", "plans/demo"], check=True)
            # Stage contract.md too, then modify it unstaged to trigger partial-staging warning (non-blocking)
            (plan_dir / "contract.md").write_text("# Contract\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "plans/demo/contract.md"], check=True)
            (plan_dir / "contract.md").write_text("# Contract unstaged edit\n", encoding="utf-8")
            ok_plan = subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "good-plan"], capture_output=True, text=True)
            self.assertEqual(ok_plan.returncode, 0, ok_plan.stderr)
            self.assertIn("partial staging detected", ok_plan.stderr)

    def test_completion_enforcement_all_four_cases(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
            (repo / "README.md").write_text("hi\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True)

            # Case 1: --mark-done without verification_record rejected
            # (a) top-level --mark-done without verify subcommand fails usage
            res = subprocess.run(
                [sys.executable, str(VALIDATOR_SCRIPT), "--mark-done", str(repo)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, validate_plan.EXIT_USAGE)
            # (b) status='done' on executable leaf with PASS evidence but no verification_record rejected
            p1 = repo / ".plans" / "no-rec"
            p1.mkdir(parents=True)
            s1 = sample_state()
            cmd1 = s1["nodes"]["n1"]["verify"]["cmd"]
            s1["nodes"]["n1"]["status"] = "done"
            s1["nodes"]["n1"]["evidence"] = {
                "outcome": "PASS",
                "exit_status": 0,
                "checked_at": "2026-12-25T12:00:00Z",
                "command": cmd1,
                "fields": {"command": cmd1, "exit_code": 0, "summary": "ok"},
                "notes": "",
                "verification_record": None,
            }
            (p1 / "state.json").write_text(json.dumps(s1), encoding="utf-8")
            code, _, err = run_cli("--check", str(p1))
            self.assertEqual(code, validate_plan.EXIT_EVIDENCE)
            self.assertIn("verification_record", err)

            # Case 2: FAIL verification_record rejected (both verify --mark-done and --check claiming done)
            p2 = repo / ".plans" / "fail-rec"
            p2.mkdir(parents=True)
            s2 = sample_state()
            fail_cmd = "python3 -c \"import sys; sys.exit(2)\""
            s2["nodes"]["n1"]["verify"]["cmd"] = fail_cmd
            prepare_approved_and_reviewed(p2, s2)
            code, _, _ = run_cli("verify", "n1", "--mark-done", "--repo-root", str(repo), str(p2))
            self.assertEqual(code, validate_plan.EXIT_VERIFY_FAILED)
            s2_after = json.loads((p2 / "state.json").read_text(encoding="utf-8"))
            self.assertNotEqual(s2_after["nodes"]["n1"]["status"], "done")
            s2_after["nodes"]["n1"]["status"] = "done"
            (p2 / "state.json").write_text(json.dumps(s2_after), encoding="utf-8")
            code, _, err = run_cli("--check", str(p2))
            self.assertEqual(code, validate_plan.EXIT_EVIDENCE)
            self.assertIn("FAIL", err)

            # Case 3: PASS record with missing required_fields rejected (verify --mark-done and --check)
            p3 = repo / ".plans" / "missing-req"
            p3.mkdir(parents=True)
            s3 = sample_state()
            s3["nodes"]["n1"]["verify"]["required_fields"] = ["command", "exit_code", "summary", "custom_metric"]
            prepare_approved_and_reviewed(p3, s3)
            code, _, err = run_cli("verify", "n1", "--mark-done", "--repo-root", str(repo), str(p3))
            self.assertEqual(code, validate_plan.EXIT_EVIDENCE)
            self.assertIn("custom_metric", err)
            s3_after = json.loads((p3 / "state.json").read_text(encoding="utf-8"))
            self.assertNotEqual(s3_after["nodes"]["n1"]["status"], "done")
            s3_after["nodes"]["n1"]["status"] = "done"
            (p3 / "state.json").write_text(json.dumps(s3_after), encoding="utf-8")
            code, _, err = run_cli("--check", str(p3))
            self.assertEqual(code, validate_plan.EXIT_EVIDENCE)
            self.assertIn("custom_metric", err)

            # Case 4: PASS record with all required_fields populated accepted
            p4 = repo / ".plans" / "pass-ok"
            p4.mkdir(parents=True)
            s4 = sample_state()
            prepare_approved_and_reviewed(p4, s4)
            code, _, err = run_cli("verify", "n1", "--mark-done", "--repo-root", str(repo), str(p4))
            self.assertEqual(code, 0, err)
            self.assertEqual(run_cli("--write", str(p4))[0], 0)
            code, _, err = run_cli("--check", str(p4))
            self.assertEqual(code, 0, err)
            s4_after = json.loads((p4 / "state.json").read_text(encoding="utf-8"))
            self.assertEqual(s4_after["nodes"]["n1"]["status"], "done")

    def test_approval_invalidated_by_added_node_and_preserved_by_node_status(self):
        with tempfile.TemporaryDirectory() as directory:
            plan_dir = Path(directory)
            state = sample_state()
            prepare_approved_and_reviewed(plan_dir, state)

            # 1. Changing only node progress status (atomic -> ready -> done with valid record) preserves approval
            st = json.loads((plan_dir / "state.json").read_text(encoding="utf-8"))
            approved_hash = st["approval"]["content_sha256"]
            st["status"] = "executing"
            st["nodes"]["n1"]["status"] = "ready"
            (plan_dir / "state.json").write_text(json.dumps(st, indent=2) + "\n", encoding="utf-8")
            self.assertEqual(run_cli("--write", str(plan_dir))[0], 0)
            code, _, err = run_cli("--check", str(plan_dir))
            self.assertEqual(code, 0, err)
            self.assertEqual(validate_plan.compute_content_hash(st), approved_hash)

            cmd = st["nodes"]["n1"]["verify"]["cmd"]
            st["nodes"]["n1"]["status"] = "done"
            st["nodes"]["n1"]["evidence"] = {
                "outcome": "PASS",
                "exit_status": 0,
                "checked_at": "2026-12-25T12:00:00Z",
                "command": cmd,
                "fields": {"command": cmd, "exit_code": 0, "summary": "ok"},
                "notes": "",
                "verification_record": make_passing_record("n1", cmd),
            }
            (plan_dir / "state.json").write_text(json.dumps(st, indent=2) + "\n", encoding="utf-8")
            self.assertEqual(run_cli("--write", str(plan_dir))[0], 0)
            code, _, err = run_cli("--check", str(plan_dir))
            self.assertEqual(code, 0, err)
            self.assertEqual(validate_plan.compute_content_hash(st), approved_hash)

            # 2. Adding a structurally valid requirement invalidates approval with EXIT_APPROVAL (5)
            st_req = json.loads(json.dumps(st))
            st_req["requirements"].append(
                {"id": "REQ-3", "text": "Unapproved extra requirement", "priority": "should", "node_ids": ["n2"]}
            )
            st_req["nodes"]["n2"]["requirement_ids"].append("REQ-3")
            (plan_dir / "state.json").write_text(json.dumps(st_req, indent=2) + "\n", encoding="utf-8")
            self.assertNotEqual(validate_plan.compute_content_hash(st_req), approved_hash)
            code, _, err = run_cli("--check", str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_APPROVAL)
            self.assertIn("approval invalidated", err)

            # 3. Adding a structurally valid node invalidates approval with EXIT_APPROVAL (5)
            st["nodes"]["n3"] = {
                "id": "n3",
                "title": "Extra leaf",
                "depth": 1,
                "parent": "n0",
                "children": [],
                "status": "atomic",
                "file": "src/extra.py",
                "symbol": "extra",
                "reads": [],
                "writes": ["src/extra.py"],
                "depends_on": [],
                "requirement_ids": ["REQ-1"],
                "research": "",
                "spec": {
                    "inputs": [],
                    "outputs": [],
                    "interfaces": [],
                    "steps": ["Add extra"],
                    "edge_cases": [],
                    "definition_of_done": ["Pass"],
                },
                "verify": {
                    "kind": "command",
                    "cmd": "python3 -c \"print('extra')\"",
                    "deferred_to": None,
                    "evidence_mode": "executable",
                    "evidence_class": "execution_result",
                    "required_fields": ["command", "exit_code", "summary"],
                },
                "evidence": None,
                "decision": None,
                "result": "",
                "attempts": 0,
            }
            st["nodes"]["n0"]["children"].append("n3")
            st["leaf_ids"].append("n3")
            st["requirements"][0]["node_ids"].append("n3")
            (plan_dir / "state.json").write_text(json.dumps(st, indent=2) + "\n", encoding="utf-8")
            self.assertNotEqual(validate_plan.compute_content_hash(st), approved_hash)
            code, _, err = run_cli("--check", str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_APPROVAL)
            self.assertIn("approval invalidated", err)

    def test_verification_record_sha256_detects_every_field_tamper(self):
        state = sample_state()
        verify = state["nodes"]["n1"]["verify"]
        cmd = verify["cmd"]
        head = "a" * 40
        base_rec = make_passing_record("n1", cmd, git_head=head)

        # Verify canonical JSON determinism and exact covered key set
        expected_keys = {
            "recorded_by",
            "node_id",
            "command",
            "cmd_sha256",
            "exit_status",
            "outcome",
            "git_head",
            "git_dirty",
            "checked_at",
            "stdout_sha256",
            "stderr_sha256",
        }
        self.assertEqual(set(validate_plan.verification_record_body(base_rec).keys()), expected_keys)
        self.assertEqual(
            validate_plan.compute_verification_record_hash(base_rec),
            validate_plan.compute_verification_record_hash(dict(reversed(list(base_rec.items())))),
        )

        # Tampering with ANY single covered field must produce record_sha256 mismatch
        mutations = {
            "recorded_by": "other-harness/v1",
            "node_id": "n2",
            "command": "echo spoofed",
            "cmd_sha256": "b" * 64,
            "exit_status": 1,
            "outcome": "FAIL",
            "git_head": "c" * 40,
            "git_dirty": True,
            "checked_at": "2026-12-25T13:00:00Z",
            "stdout_sha256": "d" * 64,
            "stderr_sha256": "e" * 64,
        }
        self.assertEqual(set(mutations.keys()), expected_keys)
        for field, new_val in mutations.items():
            tampered = dict(base_rec)
            tampered[field] = new_val
            evidence = {
                "outcome": "PASS",
                "exit_status": 0,
                "fields": {"command": cmd, "exit_code": 0, "summary": "ok"},
                "verification_record": tampered,
            }
            errors = validate_plan.validate_verification_record("n1", verify, evidence)
            self.assertTrue(
                any("record_sha256 mismatch" in e for e in errors),
                f"Expected record_sha256 mismatch when tampering {field!r}, got {errors}",
            )

    def test_dirty_git_verification_warns_without_failing(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
            (repo / ".gitignore").write_text(".plans/\n", encoding="utf-8")
            (repo / "README.md").write_text("clean\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", ".gitignore", "README.md"], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True)

            plan_dir = repo / ".plans" / "dirty"
            plan_dir.mkdir(parents=True)
            state = sample_state()
            prepare_approved_and_reviewed(plan_dir, state)

            # Dirty the working tree before running verify
            (repo / "README.md").write_text("dirty\n", encoding="utf-8")
            code, _, err = run_cli("verify", "n1", "--mark-done", "--repo-root", str(repo), str(plan_dir))
            self.assertEqual(code, 0, err)
            st = json.loads((plan_dir / "state.json").read_text(encoding="utf-8"))
            self.assertTrue(st["nodes"]["n1"]["evidence"]["verification_record"]["git_dirty"])

            self.assertEqual(run_cli("--write", str(plan_dir))[0], 0)
            code, _, err = run_cli("--check", str(plan_dir))
            self.assertEqual(code, 0, err)
            self.assertIn("WARNING: [EVIDENCE]", err)
            self.assertIn("git_dirty=true", err)

            # Clean verification emits no git_dirty warning
            (repo / "README.md").write_text("clean\n", encoding="utf-8")
            code, _, err = run_cli("verify", "n1", "--mark-done", "--repo-root", str(repo), str(plan_dir))
            self.assertEqual(code, 0, err)
            st_verify_clean = json.loads((plan_dir / "state.json").read_text(encoding="utf-8"))
            self.assertIs(st_verify_clean["nodes"]["n1"]["evidence"]["verification_record"]["git_dirty"], False)
            self.assertEqual(run_cli("--write", str(plan_dir))[0], 0)
            code, _, err = run_cli("--check", str(plan_dir))
            self.assertEqual(code, 0, err)
            self.assertNotIn("git_dirty=true", err)

            # Tampering git_dirty from False to True still fails EXIT_EVIDENCE (4)
            st_clean = json.loads((plan_dir / "state.json").read_text(encoding="utf-8"))
            st_clean["nodes"]["n1"]["evidence"]["verification_record"]["git_dirty"] = True
            (plan_dir / "state.json").write_text(json.dumps(st_clean), encoding="utf-8")
            code, _, err = run_cli("--check", str(plan_dir))
            self.assertEqual(code, validate_plan.EXIT_EVIDENCE)
            self.assertIn("record_sha256 mismatch", err)

    def test_schema_flag_and_examples(self):
        code, out, err = run_cli("--schema")
        self.assertEqual(code, 0, err)
        emitted = json.loads(out)
        disk = json.loads((REPO_ROOT / "schema" / "state.schema.json").read_text(encoding="utf-8"))
        self.assertEqual(emitted, disk)

        # Positive v5 example passes --check
        res_v5 = subprocess.run(
            [sys.executable, str(VALIDATOR_SCRIPT), "--check", str(REPO_ROOT / "examples" / "full-plan")],
            capture_output=True,
            text=True,
        )
        self.assertEqual(res_v5.returncode, 0, res_v5.stderr)

        # Negative v4 example rejected with EXIT_STRUCTURE (1) and v4->v5 migration hint
        res_v4 = subprocess.run(
            [sys.executable, str(VALIDATOR_SCRIPT), "--check", str(REPO_ROOT / "examples" / "v4-plan")],
            capture_output=True,
            text=True,
        )
        self.assertEqual(res_v4.returncode, validate_plan.EXIT_STRUCTURE)
        self.assertIn("migrate to schema_version 5", res_v4.stderr)



class AdversarialT6RegressionTests(unittest.TestCase):
    """Permanent T6 regression tests against v5 commit 5cebc51."""

    def _check_completed_leaf_cmd(self, cmd: str, kind: str = "command", ev_class: str = "execution_result") -> int:
        with tempfile.TemporaryDirectory() as directory:
            plan_dir = Path(directory)
            (plan_dir / "contract.md").write_text("# T6\n", encoding="utf-8")
            state = sample_state()
            state["contract_sha256"] = validate_plan.contract_file_sha256(plan_dir)
            state["status"] = "executing"
            state["nodes"]["n1"]["status"] = "done"
            state["nodes"]["n1"]["verify"] = {
                "kind": kind,
                "cmd": cmd,
                "deferred_to": None,
                "evidence_mode": "executable",
                "evidence_class": ev_class,
                "required_fields": ["command", "exit_code", "summary"],
            }
            state["nodes"]["n1"]["evidence"] = {
                "outcome": "PASS",
                "exit_status": 0,
                "checked_at": "2026-12-25T16:55:00Z",
                "command": cmd,
                "fields": {"command": cmd, "exit_code": 0, "summary": "ok"},
                "notes": "",
                "verification_record": make_passing_record("n1", cmd),
            }
            chash = validate_plan.compute_content_hash(state)
            state["approval"] = {
                "approved": True,
                "content_sha256": chash,
                "approved_by": "tester",
                "approved_at": "2026-12-25T16:55:00Z",
                "contract_sha256": state["contract_sha256"],
                "notes": "",
            }
            state["review"] = {
                "required": True,
                "state": "PASS",
                "in_progress": False,
                "content_sha256": chash,
                "reviewer_id": "rev",
                "reviewer_context": "fresh",
                "attempts": 1,
                "max_attempts": 3,
                "started_at": "2026-12-25T16:55:00Z",
                "completed_at": "2026-12-25T16:55:00Z",
                "verdict_summary": "",
                "findings": [],
                "checklist": make_checklist(),
            }
            (plan_dir / "state.json").write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
            for rel, content in validate_plan.expected_projections(state).items():
                target = plan_dir / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
            code, _, _ = run_cli("--check", str(plan_dir))
            return code

    def test_t6_ls_and_stat_are_rejected(self):
        self.assertEqual(self._check_completed_leaf_cmd("ls /"), validate_plan.EXIT_EVIDENCE)
        self.assertEqual(self._check_completed_leaf_cmd("stat /dev/null"), validate_plan.EXIT_EVIDENCE)

    def test_t6_grep_allowed_for_content_check(self):
        # Known tradeoff: grep is a genuine content check (though semantically brittle on comments).
        self.assertEqual(
            self._check_completed_leaf_cmd("grep -q foo bar", kind="command", ev_class="content_check"),
            validate_plan.EXIT_OK,
        )

    @unittest.expectedFailure
    def test_t6_weakness_true_accepted_for_execution_result(self):
        # Tracked weakness in v5 (5cebc51): standalone 'true' bypasses is_existence_only_command (saw_existence=False).
        self.assertEqual(self._check_completed_leaf_cmd("true"), validate_plan.EXIT_EVIDENCE)

    @unittest.expectedFailure
    def test_t6_weakness_echo_ok_accepted_for_execution_result(self):
        # Tracked weakness in v5 (5cebc51): standalone 'echo ok' bypasses is_existence_only_command (saw_existence=False).
        self.assertEqual(self._check_completed_leaf_cmd("echo ok"), validate_plan.EXIT_EVIDENCE)

    @unittest.expectedFailure
    def test_t6_weakness_python_pass_accepted_for_execution_result(self):
        # Tracked weakness in v5 (5cebc51): inline Python no-op AST is not inspected.
        self.assertEqual(self._check_completed_leaf_cmd("python3 -c 'pass'"), validate_plan.EXIT_EVIDENCE)

    @unittest.expectedFailure
    def test_t6_weakness_bare_grep_accepted_for_execution_result(self):
        # Tracked weakness in v5 (5cebc51): bare grep does not prove code execution.
        self.assertEqual(
            self._check_completed_leaf_cmd("grep -q foo bar", kind="command", ev_class="execution_result"),
            validate_plan.EXIT_EVIDENCE,
        )

if __name__ == "__main__":
    unittest.main()
