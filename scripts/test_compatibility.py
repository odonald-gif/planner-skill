#!/usr/bin/env python3
"""Static smoke checks for the documented host-compatibility and v5 protocol contract."""

import json
import re
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import validate_plan  # noqa: E402

DOC_FILES = (
    "SKILL.md",
    "PROTOCOL.md",
    "README.md",
    "COMPATIBILITY.md",
    "SECURITY.md",
    "references/quality-checklist.md",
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
            "CHANGELOG.md",
            "references/quality-checklist.md",
            "schema/state.schema.json",
            "adapters/README.md",
            "examples/full-plan/state.json",
            "examples/v4-plan/state.json",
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

    def test_skill_and_protocol_document_v5_mechanisms(self):
        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        for token in (
            "nodes/*.md",
            "amendment workflow",
            "before/after dependency summary",
            "PLANNER_VALIDATOR",
            "host capability lookup",
            "validator_sha256",
            "relative to the repository root",
            "handoff prose",
            "WAIVED",
            "UNVERIFIED",
            "AWAITING_USER_DECISION",
            "/planner amend <plan-dir> <review>",
            "n*.md",
            "| Node | Before `depends_on` | After `depends_on` | Change |",
            "--approve",
            "verify <node-id>",
            "--mark-done",
            "requirement_ids",
            "references/quality-checklist.md",
            "PASS-WITH-WARNINGS",
            "WAIVED_DEGRADED",
            "next --json",
            "hard_stop",
            "install-hook",
            "--schema",
            "--record",
            "EXIT_TRACEABILITY",
            "The amendment iteration counter increments on any change to the approval-hash projection.",
        ):
            self.assertIn(token, skill, f"missing in SKILL.md: {token}")

        protocol = (ROOT / "PROTOCOL.md").read_text(encoding="utf-8")
        for token in (
            "Version: `5`",
            "The amendment iteration counter increments on any change to the approval-hash projection.",
            "Migration from schema version 4 to 5",
            "Migration from schema version 3 to 4",
            "Included fields:",
            "Excluded fields",
            "PASS-WITH-WARNINGS",
            "WAIVED_DEGRADED",
            "install-hook",
            "EXIT_TRACEABILITY",
            "`record_sha256` algorithm:",
            "git_dirty: true",
            "Why `evidence_mode`, `evidence_class`, and `required_fields` remain independently necessary in v5",
        ):
            self.assertIn(token, protocol, f"missing in PROTOCOL.md: {token}")

    def test_docs_and_adapters_align(self):
        for rel in ("PROTOCOL.md", "README.md", "COMPATIBILITY.md", "adapters/gemini.md", "adapters/claude-code.md", "adapters/codex.md"):
            content = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("PLANNER_VALIDATOR", content, rel)
            self.assertIn("handoff prose", content, rel)
            self.assertIn("nodes/*.md", content if rel != "PROTOCOL.md" else content.replace("nodes/<id>.md", "nodes/*.md"), rel)
            self.assertIn("amend", content, rel)
            self.assertIn("v5" if rel != "PROTOCOL.md" else "`5`", content, rel)
        for rel in ("adapters/gemini.md", "adapters/claude-code.md", "adapters/codex.md"):
            content = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("unless explicitly changed", content, rel)
            self.assertIn("--approve", content, rel)
            self.assertIn("verify <node-id>", content, rel)
            self.assertIn("WAIVED_DEGRADED", content, rel)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("Syncing the installed copy", readme)
        self.assertIn("CHANGELOG.md", readme)
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("EXIT_PROJECTION", changelog)

    def test_no_hardcoded_personal_absolute_paths_in_docs(self):
        for rel in DOC_FILES:
            content = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIsNone(PERSONAL_PATH_RE.search(content), f"personal path found in {rel}")

    def test_schema_protocol_examples_and_checklist_parity(self):
        schema = json.loads((ROOT / "schema" / "state.schema.json").read_text(encoding="utf-8"))
        example = json.loads((ROOT / "examples" / "full-plan" / "state.json").read_text(encoding="utf-8"))
        v4_example = json.loads((ROOT / "examples" / "v4-plan" / "state.json").read_text(encoding="utf-8"))
        protocol = (ROOT / "PROTOCOL.md").read_text(encoding="utf-8")
        checklist_doc = (ROOT / "references" / "quality-checklist.md").read_text(encoding="utf-8")

        self.assertEqual(schema["properties"]["schema_version"]["const"], 5)
        self.assertEqual(example["schema_version"], 5)
        self.assertEqual(v4_example["schema_version"], 4)
        self.assertIn("Version: `5`", protocol)

        schema_checklist = tuple(schema["$defs"]["checklist"]["required"])
        self.assertEqual(schema_checklist, validate_plan.QUALITY_CHECKLIST_IDS)
        self.assertEqual(len(schema_checklist), 8)
        for cid in schema_checklist:
            self.assertIn(f"`{cid}`", checklist_doc, cid)


if __name__ == "__main__":
    unittest.main()
