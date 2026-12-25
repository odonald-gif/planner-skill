#!/usr/bin/env python3
"""Regression tests for validate_plan.py (schema v4)."""

import hashlib
import json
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


def sample_state(mode: str = "full"):
    leaf_verify = {
        "kind": "test",
        "cmd": "pytest tests/test_a.py",
        "deferred_to": "n2",
        "evidence_mode": "executable",
        "evidence_class": "execution_result",
        "required_fields": ["command", "exit_code", "summary"],
    }
    integration_verify = {
        "kind": "test",
        "cmd": "pytest",
        "deferred_to": None,
        "evidence_mode": "executable",
        "evidence_class": "execution_result",
        "required_fields": ["command", "exit_code", "summary"],
    }
    return {
        "schema_version": 4,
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
        "decisions": [],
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
                code = validate_plan.main()
            finally:
                sys.stdout = old_stdout
    finally:
        sys.argv = old_argv
    return code, stdout.getvalue(), stderr.getvalue()


class ValidatorTests(unittest.TestCase):
    def test_valid_state(self):
        self.assertEqual(validate_plan.validate(sample_state()), [])

    def test_cycle_is_rejected(self):
        state = sample_state()
        state["nodes"]["n1"]["depends_on"] = ["n2"]
        state["nodes"]["n2"]["depends_on"] = ["n1"]
        errors = validate_plan.validate(state)
        self.assertTrue(any("cycle" in error for error in errors))

    def test_projection_drift_is_rejected(self):
        state = sample_state()
        with tempfile.TemporaryDirectory() as directory:
            plan_dir = Path(directory)
            (plan_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")
            (plan_dir / "tree.md").write_text("stale\n", encoding="utf-8")
            (plan_dir / "tasks.md").write_text("stale\n", encoding="utf-8")
            code, _, err = run_cli("--check", str(plan_dir))
            self.assertEqual(code, 1)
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
            self.assertEqual(code, 1)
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
            self.assertEqual(code, 1)
            self.assertIn("n99.md", err)

            code, _, err = run_cli("--write", str(plan_dir))
            self.assertEqual(code, 0, err)
            self.assertFalse(orphan_node.exists())

            orphan_notes = plan_dir / "nodes" / "notes.md"
            orphan_notes.write_text("human notes\n", encoding="utf-8")
            code, _, err = run_cli("--check", str(plan_dir))
            self.assertEqual(code, 1)
            self.assertIn("notes.md", err)

            code, _, err = run_cli("--write", str(plan_dir))
            self.assertEqual(code, 1)
            self.assertIn("notes.md", err)
            self.assertTrue(orphan_notes.exists())
            orphan_notes.unlink()

            subdir = plan_dir / "nodes" / "subdir"
            subdir.mkdir()
            code, _, err = run_cli("--check", str(plan_dir))
            self.assertEqual(code, 1)
            self.assertIn("subdir", err)
            code, _, err = run_cli("--write", str(plan_dir))
            self.assertEqual(code, 1)
            self.assertIn("subdir", err)
            subdir.rmdir()

            target = plan_dir / "outside.md"
            target.write_text("x\n", encoding="utf-8")
            link = plan_dir / "nodes" / "n42.md"
            link.symlink_to(target)
            code, _, err = run_cli("--check", str(plan_dir))
            self.assertEqual(code, 1)
            self.assertIn("n42.md", err)
            code, _, err = run_cli("--write", str(plan_dir))
            self.assertEqual(code, 1)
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
            self.assertEqual(code, 1)
            self.assertIn("tree.md", err)

    def test_unsafe_node_id_is_rejected(self):
        state = sample_state()
        state["nodes"]["../evil"] = {
            **state["nodes"]["n1"],
            "id": "../evil",
        }
        state["nodes"]["n0"]["children"].append("../evil")
        state["leaf_ids"].append("../evil")
        errors = validate_plan.validate_structure(state)
        self.assertTrue(any("unsafe node id" in e for e in errors))

    def test_v3_migration_hint_and_strict_enums(self):
        state = sample_state()
        state["schema_version"] = 3
        errors = validate_plan.validate_structure(state)
        self.assertTrue(any("migrate to schema_version 4" in e for e in errors))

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

        state = sample_state()
        state["nodes"]["n1"]["verify"] = {
            "kind": "file-exists",
            "cmd": "test -f report.md",
            "deferred_to": None,
            "evidence_mode": "executable",
            "evidence_class": "file_existence",
            "required_fields": ["summary"],
        }
        errors = validate_plan.validate_evidence(state)
        self.assertTrue(any("substantive verify.deferred_to" in e for e in errors))

        state["nodes"]["n1"]["verify"]["deferred_to"] = "n2"
        self.assertEqual(validate_plan.validate_evidence(state), [])

        state["nodes"]["n1"]["verify"]["deferred_to"] = None
        state["nodes"]["n1"]["verify"]["existence_only_ok"] = True
        state["nodes"]["n1"]["verify"]["rationale"] = "Placeholder file creation only; content verified externally."
        self.assertEqual(validate_plan.validate_evidence(state), [])

    def test_evidence_outcomes_exit_status_and_required_fields(self):
        state = sample_state()
        state["nodes"]["n1"]["status"] = "done"
        state["nodes"]["n1"]["evidence"] = {
            "outcome": "PASS",
            "exit_status": 1,
            "checked_at": "2026-12-25T12:00:00Z",
            "command": "pytest tests/test_a.py",
            "fields": {"command": "pytest", "exit_code": 1},
            "notes": "",
        }
        errors = validate_plan.validate_evidence(state)
        self.assertTrue(any("exit_status 0" in e for e in errors))
        self.assertTrue(any("missing required field 'summary'" in e for e in errors))

        state["nodes"]["n1"]["evidence"] = {
            "outcome": "PASS",
            "exit_status": 0,
            "checked_at": "2026-12-25T12:00:00Z",
            "command": "pytest tests/test_a.py",
            "fields": {"command": "pytest", "exit_code": 0, "summary": "3 passed"},
            "notes": "",
        }
        self.assertEqual(validate_plan.validate_evidence(state), [])

        # Manual/external PASS allows exit_status null when required_fields are populated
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
        state["nodes"]["n1"]["decision"] = {"state": "WAIVED", "reason": "  ", "blocks": []}
        self.assertTrue(any("decision.reason must be non-empty" in e for e in validate_plan.validate_decisions(state)))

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

        real_sha = hashlib.sha256((REPO_ROOT / "scripts" / "validate_plan.py").read_bytes()).hexdigest()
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
            self.assertEqual(code, 1)
            self.assertIn("mismatch", err)

    def test_repo_root_precedence_and_traversal_escapes(self):
        # Windows drive and UNC absolute paths are rejected in state.json
        for bad in (
            r"C:\tools\validate_plan.py",
            r"\\server\share\validate_plan.py",
            "scripts/../../outside.py",
        ):
            state = sample_state()
            state["validator_path"] = bad
            self.assertTrue(
                any("relative path" in e for e in validate_plan.validate_structure(state)),
                f"expected rejection for {bad!r}",
            )

        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            outer_repo = base / "outer"
            inner_repo = outer_repo / "inner"
            plan_dir = inner_repo / ".plans" / "demo"
            plan_dir.mkdir(parents=True)
            (outer_repo / ".git").mkdir()
            (inner_repo / ".git").mkdir()

            # 1. Explicit --repo-root wins over nearer .git ancestor
            self.assertEqual(
                validate_plan.detect_repo_root(plan_dir, str(outer_repo)),
                outer_repo.resolve(),
            )
            # 2. Nearest .git ancestor wins over outer .git
            self.assertEqual(
                validate_plan.detect_repo_root(plan_dir),
                inner_repo.resolve(),
            )
            # 3. No .git ancestor falls back to plan_dir.parent
            no_git_plan = base / "plain" / "demo"
            no_git_plan.mkdir(parents=True)
            self.assertEqual(
                validate_plan.detect_repo_root(no_git_plan),
                no_git_plan.parent.resolve(),
            )

            # Symlink inside repo_root pointing outside repo_root is rejected
            outside_file = base / "outside_validator.py"
            outside_file.write_text("# outside\n", encoding="utf-8")
            link_path = inner_repo / "escape_validator.py"
            link_path.symlink_to(outside_file)
            _, errs = validate_plan.resolve_validator_path(
                {"validator_path": "escape_validator.py"},
                inner_repo,
            )
            self.assertTrue(any("escapes repo root" in e for e in errs), errs)

            # CLI precedence: explicit --repo-root resolves outer validator instead of inner
            real_bytes = (REPO_ROOT / "scripts" / "validate_plan.py").read_bytes()
            outer_val = outer_repo / "scripts" / "validate_plan.py"
            outer_val.parent.mkdir(parents=True)
            outer_val.write_bytes(real_bytes)
            inner_val = inner_repo / "scripts" / "validate_plan.py"
            inner_val.parent.mkdir(parents=True)
            inner_val.write_text("# different file\n", encoding="utf-8")

            state = sample_state()
            state["validator_path"] = "scripts/validate_plan.py"
            state["validator_sha256"] = hashlib.sha256(real_bytes).hexdigest()
            (plan_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")

            # Without --repo-root, nearest .git (inner_repo) is picked -> digest mismatch
            code, _, err = run_cli("--write", str(plan_dir))
            self.assertEqual(code, 1)
            self.assertIn("mismatch", err)

            # With --repo-root outer_repo, explicit flag overrides inner .git -> pass
            code, _, err = run_cli("--write", "--repo-root", str(outer_repo), str(plan_dir))
            self.assertEqual(code, 0, err)
            code, _, err = run_cli("--check", "--repo-root", str(outer_repo), str(plan_dir))
            self.assertEqual(code, 0, err)

    def test_planner_validator_env_discovery(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            custom_val = base / "custom_validate_plan.py"
            custom_val.write_text("# custom validator\n", encoding="utf-8")

            # Unset PLANNER_VALIDATOR falls back to validate_plan.py itself
            resolved, errs = validate_plan.discover_validator({})
            self.assertEqual(errs, [])
            self.assertEqual(resolved, (REPO_ROOT / "scripts" / "validate_plan.py").resolve())

            # PLANNER_VALIDATOR set to existing file is returned when state.validator_path is null
            resolved, errs = validate_plan.resolve_validator_path(
                {"validator_path": None},
                base,
                env={"PLANNER_VALIDATOR": str(custom_val)},
            )
            self.assertEqual(errs, [])
            self.assertEqual(resolved, custom_val.resolve())

            # PLANNER_VALIDATOR set to missing file returns explicit error
            _, errs = validate_plan.discover_validator({"PLANNER_VALIDATOR": str(base / "missing.py")})
            self.assertTrue(any("PLANNER_VALIDATOR points to a missing file" in e for e in errs), errs)

            # Explicit repo-relative state.validator_path takes precedence over PLANNER_VALIDATOR
            repo_val = base / "scripts" / "validate_plan.py"
            repo_val.parent.mkdir(parents=True)
            repo_val.write_text("# repo validator\n", encoding="utf-8")
            resolved, errs = validate_plan.resolve_validator_path(
                {"validator_path": "scripts/validate_plan.py"},
                base,
                env={"PLANNER_VALIDATOR": str(base / "missing.py")},
            )
            self.assertEqual(errs, [])
            self.assertEqual(resolved, repo_val.resolve())

    def test_example_full_plan_passes_check(self):
        result = subprocess.run(
            [sys.executable, str(REPO_ROOT / "scripts" / "validate_plan.py"), "--check", str(REPO_ROOT / "examples" / "full-plan")],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
