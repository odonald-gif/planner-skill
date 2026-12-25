#!/usr/bin/env python3
"""Static smoke checks for the documented host-compatibility and v4 protocol contract."""

import json
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).parent.parent
DOC_FILES = (
    "SKILL.md",
    "PROTOCOL.md",
    "README.md",
    "COMPATIBILITY.md",
    "adapters/README.md",
    "adapters/gemini.md",
    "adapters/claude-code.md",
    "adapters/codex.md",
)
PERSONAL_PATH_RE = re.compile(r"(?:/home/[A-Za-z0-9._-]+/|/Users/[A-Za-z0-9._-]+/|[A-Za-z]:\\Users\\)")


class CompatibilityDocumentationTests(unittest.TestCase):
    def test_required_documents_exist(self):
        for name in (
            "SKILL.md",
            "README.md",
            "SECURITY.md",
            "COMPATIBILITY.md",
            "PROTOCOL.md",
            "BENCHMARK.md",
            "schema/state.schema.json",
            "adapters/README.md",
            "examples/full-plan/state.json",
        ):
            self.assertTrue((ROOT / name).is_file(), name)

    def test_skill_declares_preflight_and_non_sandbox_boundary(self):
        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Host preflight", skill)
        self.assertIn("not a sandbox", skill)
        self.assertIn("--minimal", skill)

    def test_compatibility_does_not_claim_live_host_support(self):
        document = (ROOT / "COMPATIBILITY.md").read_text(encoding="utf-8")
        self.assertIn("not evidence that every host has been end-to-end tested", document)
        self.assertIn("remain unverified", document)

    def test_skill_documents_all_eight_improvements_and_overrides(self):
        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        required = (
            "nodes/*.md",
            "amendment workflow",
            "before/after dependency summary",
            "Structural validation",
            "Evidence validation",
            "existence-only",
            "PLANNER_VALIDATOR",
            "host capability lookup",
            "validator_sha256",
            "relative to the repository root",
            "handoff prose",
            "WAIVED",
            "UNVERIFIED",
            "AWAITING_USER_DECISION",
            "/planner amend <plan-dir> <review>",
            "executable",
            "deferred",
            "limit review",
            "n*.md",
            "| Node | Before `depends_on` | After `depends_on` | Change |",
        )
        for token in required:
            self.assertIn(token, skill, token)

    def test_docs_align_on_relative_validator_path_and_sync_note(self):
        for rel in ("PROTOCOL.md", "README.md", "COMPATIBILITY.md", "adapters/gemini.md", "adapters/claude-code.md", "adapters/codex.md"):
            content = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("PLANNER_VALIDATOR", content, rel)
            self.assertIn("handoff prose", content, rel)
            self.assertIn("nodes/*.md", content if rel != "PROTOCOL.md" else content.replace("nodes/<id>.md", "nodes/*.md"), rel)
            self.assertIn("amend", content, rel)

        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("Syncing the installed copy", readme)

    def test_no_hardcoded_personal_absolute_paths_in_docs(self):
        for rel in DOC_FILES:
            content = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIsNone(PERSONAL_PATH_RE.search(content), f"personal path found in {rel}")

    def test_schema_protocol_and_example_versions_match(self):
        schema = json.loads((ROOT / "schema" / "state.schema.json").read_text(encoding="utf-8"))
        example = json.loads((ROOT / "examples" / "full-plan" / "state.json").read_text(encoding="utf-8"))
        protocol = (ROOT / "PROTOCOL.md").read_text(encoding="utf-8")
        self.assertEqual(schema["properties"]["schema_version"]["const"], 4)
        self.assertEqual(example["schema_version"], 4)
        self.assertIn("Version: `4`", protocol)


if __name__ == "__main__":
    unittest.main()
