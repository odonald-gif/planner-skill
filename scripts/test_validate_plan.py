#!/usr/bin/env python3
"""Small regression tests for validate_plan.py."""

import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import validate_plan  # noqa: E402


def sample_state():
    return {
        "schema_version": 3,
        "goal": "Example",
        "limits": {"max_depth": 3, "max_nodes": 10, "max_leaves": 10, "max_tokens": 1000},
        "status": "review_gate",
        "contract_version": 1,
        "contract_sha256": "abc",
        "base_commit": None,
        "working_tree_dirty_at_plan": False,
        "git_execution_mode": "none",
        "queue": [],
        "leaf_ids": ["n1", "n2"],
        "integration_node_id": "n2",
        "nodes": {
            "n0": {"id": "n0", "title": "Root", "depth": 0, "parent": None, "children": ["n1", "n2"], "status": "split", "file": None, "symbol": "", "reads": [], "writes": [], "depends_on": [], "research": "", "spec": None, "verify": {"kind": "manual", "cmd": "", "deferred_to": None}, "result": "", "attempts": 0},
            "n1": {"id": "n1", "title": "Leaf", "depth": 1, "parent": "n0", "children": [], "status": "atomic", "file": "src/a.py", "symbol": "run", "reads": [], "writes": [], "depends_on": [], "research": "", "spec": {"inputs": [], "outputs": [], "interfaces": [], "steps": ["Implement"], "edge_cases": [], "definition_of_done": ["Pass"]}, "verify": {"kind": "test", "cmd": "pytest", "deferred_to": "n2"}, "result": "", "attempts": 0},
            "n2": {"id": "n2", "title": "Integration", "depth": 1, "parent": "n0", "children": [], "status": "atomic", "file": None, "symbol": "", "reads": [], "writes": [], "depends_on": ["n1"], "research": "", "spec": {"inputs": [], "outputs": [], "interfaces": [], "steps": ["Verify"], "edge_cases": [], "definition_of_done": ["Pass"]}, "verify": {"kind": "test", "cmd": "pytest", "deferred_to": None}, "result": "", "attempts": 0},
        },
    }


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
            old_argv = sys.argv
            try:
                sys.argv = ["validate_plan.py", "--check", str(plan_dir)]
                with redirect_stderr(StringIO()):
                    result = validate_plan.main()
            finally:
                sys.argv = old_argv
            self.assertEqual(result, 1)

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


if __name__ == "__main__":
    unittest.main()
