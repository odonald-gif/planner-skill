#!/usr/bin/env python3
"""Static smoke checks for the documented host-compatibility contract."""

import unittest
from pathlib import Path


ROOT = Path(__file__).parent.parent


class CompatibilityDocumentationTests(unittest.TestCase):
    def test_required_documents_exist(self):
        for name in ("SKILL.md", "README.md", "SECURITY.md", "COMPATIBILITY.md", "PROTOCOL.md", "BENCHMARK.md", "schema/state.schema.json", "adapters/README.md", "examples/full-plan/state.json"):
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


if __name__ == "__main__":
    unittest.main()
