"""Offline checks for Marketplace listing metadata and installation guidance."""

from __future__ import annotations

import json
import re
import unittest

from _stubs import INTEGRATION_DIR, REPO_ROOT


REPOSITORY_URL = "https://github.com/mastalir1980/ha-2N-intercom"
ISSUES_URL = f"{REPOSITORY_URL}/issues"
EXCLUDE_START = "<!-- ha-marketplace:exclude-start -->"
EXCLUDE_END = "<!-- ha-marketplace:exclude-end -->"


class ListingMetadataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.manifest = json.loads(
            (INTEGRATION_DIR / "manifest.json").read_text(encoding="utf-8")
        )
        cls.readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")

    def readme_section(self, title: str) -> str:
        sections = re.findall(
            rf"^## {re.escape(title)}\n(.*?)(?=^## |\Z)",
            self.readme,
            flags=re.MULTILINE | re.DOTALL,
        )
        self.assertEqual(len(sections), 1, f"Expected one README section: {title}")
        return sections[0]

    def test_manifest_marketplace_filters(self) -> None:
        self.assertEqual(self.manifest["categories"], ["security_safety.doorbells_intercoms"])
        self.assertEqual(self.manifest["connectivity"], ["network"])

    def test_manifest_points_to_maintained_repository(self) -> None:
        self.assertEqual(self.manifest["documentation"], REPOSITORY_URL)
        self.assertEqual(self.manifest["issue_tracker"], ISSUES_URL)
        self.assertEqual(self.manifest["codeowners"], ["@mastalir1980", "@savek-cc"])

    def test_installation_paths_and_marketplace_exclusion(self) -> None:
        installation = self.readme_section("Installation")
        self.assertNotIn("savek-cc", installation.lower())
        self.assertNotRegex(installation.lower(), r"\bcustom repositor(?:y|ies)\b")
        for marker in (EXCLUDE_START, EXCLUDE_END):
            self.assertEqual(self.readme.count(marker), 1)
            self.assertIn(marker, installation.splitlines())

        before, steps = installation.split(EXCLUDE_START)
        hidden, after = steps.split(EXCLUDE_END)
        self.assertFalse(before.strip())
        self.assertIn(f"]({REPOSITORY_URL})", hidden)
        self.assertIn("default list", hidden)

        subsections = re.findall(r"^### ([^\n]+)\n(.*?)(?=^### |\Z)", hidden, re.M | re.S)
        self.assertEqual(
            [title for title, _ in subsections],
            [
                "Marketplace (Home Assistant 2026.11+)",
                "HACS (Home Assistant before 2026.11)",
                "Manual installation",
            ],
        )
        marketplace, hacs, manual = (body for _, body in subsections)
        self.assertIn("Settings \u2192 Marketplace", marketplace)
        self.assertIn("Search for **2N Intercom**", marketplace)
        self.assertIn("**Install**", marketplace)
        self.assertIn("**HACS**", hacs)
        self.assertIn("Search for **2N Intercom**", hacs)
        self.assertIn("**Download**", hacs)
        self.assertIn("config/custom_components/", manual)
        self.assertEqual(
            re.findall(r"^### (.+)$", after, re.MULTILINE),
            [
                "Removing the integration",
                "Reconfiguring or re-authenticating",
                "Doorbell migration in v1.5.0 (breaking change)",
            ],
        )

    def test_support_uses_maintained_tracker_and_credits_the_fork(self) -> None:
        support = self.readme_section("Support")
        self.assertIn(f"]({ISSUES_URL})", support)
        self.assertNotIn("savek-cc", support.lower())
        credit_line = (
            f"Originally created by [mastalir1980]({REPOSITORY_URL}) for the Home "
            "Assistant community. The HA 2026.4+ remediation, MJPEG-first camera, "
            "push-driven event handling, real-state status entities, answer/hangup "
            "services, and dual-auth client live in this "
            "[savek-cc](https://github.com/savek-cc/ha-2N-intercom) fork."
        )
        self.assertIn(credit_line, self.readme_section("Credits").splitlines())


if __name__ == "__main__":
    unittest.main()
