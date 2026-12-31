"""Offline release metadata and user-facing upgrade documentation checks."""

from __future__ import annotations

from datetime import date
import json
import re
import unittest

from _stubs import INTEGRATION_DIR, REPO_ROOT


class ReleaseDocumentationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.manifest = json.loads(
            (INTEGRATION_DIR / "manifest.json").read_text(encoding="utf-8")
        )
        cls.changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        cls.releases = re.findall(
            r"^## (\d+\.\d+\.\d+) - (\d{4}-\d{2}-\d{2})\n(.*?)(?=^## |\Z)",
            cls.changelog,
            flags=re.MULTILINE | re.DOTALL,
        )
        cls.docs = {
            name: " ".join(
                (REPO_ROOT / name).read_text(encoding="utf-8").replace("**", "").split()
            )
            for name in ("README.md", "INSTALLATION.md")
        }

    def test_manifest_version_matches_latest_dated_changelog(self) -> None:
        self.assertTrue(self.releases)
        version, released_on, _ = self.releases[0]
        self.assertEqual(self.manifest["version"], version)
        self.assertEqual(date.fromisoformat(released_on).isoformat(), released_on)

    def test_v161_documents_fixes_and_docs(self) -> None:
        version, _, release = self.releases[0]
        self.assertEqual(version, "1.6.1")
        self.assertEqual(re.findall(r"^### (.+)$", release, flags=re.MULTILINE),
                         ["Fixes", "Docs"])
        fixes, docs = release.split("### Docs\n", 1)
        github = "https://github.com/mastalir1980/ha-2N-intercom"
        for detail in (
            "without telephony", "2N Access Unit", "v1.5.2", "v1.6.0",
            "Relays and inputs/outputs work again", "does not create SIP registration or call state sensors",
            "`answer_call` and `hangup_call` report that the device has no telephony",
            f"[#145]({github}/issues/145)",
            "button press", "without a ringing phase", "rings the doorbell once",
            "2N Helios IP Vario", "SaschaDe", "first patch",
            f"[#147]({github}/issues/147)", f"[#148]({github}/pull/148)",
            "HTTP 401 with correct credentials no longer makes entities unavailable",
            "retries the request once", "separate session for the event log",
            "Incorrect credentials still trigger reauthentication",
            f"[#149]({github}/issues/149)",
        ):
            with self.subTest(fix=detail):
                self.assertIn(detail, fixes)
        self.assertNotIn("two-way audio", fixes.lower())
        for detail in (
            "documentation and issue links now point to this repository",
            "Doorbells & intercoms", "Local network",
            "[Marketplace installation steps](README.md#marketplace-home-assistant-202611)",
            "[two-way audio via SIP](README.md#two-way-audio-via-sip-optional)",
            "separately from this integration",
            "camera stream still does not support two-way audio",
            "[Control4 door station notes](README.md#control4-door-stations-rebranded-2n)",
            "reported DS2 and DS2 Mini firmware", "DS3 as untested",
            "DS2 has no firmware update entity",
        ):
            with self.subTest(doc=detail):
                self.assertIn(detail, docs)

    def test_v160_documents_features_fixes_and_docs(self) -> None:
        self.assertEqual([version for version, _, _ in self.releases[1:5]],
                         ["1.6.0", "1.5.2", "1.5.1", "1.5.0"])
        release = self.releases[1][2]
        for detail in (
            "### Features", "### Fixes", "### Docs",
            "2n_intercom_event", "recorder.exclude.event_types",
            "Save event pictures", "Keep pictures for (days)", "has no default",
            "access-granted", "access-denied", "backups include them",
            "`button` attribute", "ring_on_keypress", "off by default",
            "once instead of twice", "switch/caps", "random client nonce",
        ):
            with self.subTest(detail=detail):
                self.assertIn(detail, release)
        # 1.5.2 fixes are on main too, but must not be announced again.
        for repeated in ("2N IP Uni", "missing privilege", "#105"):
            with self.subTest(repeated=repeated):
                self.assertNotIn(repeated, release)
        # No audio feature ships in 1.6.0.
        for unreleased in ("live talk", "two-way audio", "media player"):
            with self.subTest(unreleased=unreleased):
                self.assertNotIn(unreleased, release.lower())
        for name, text in self.docs.items():
            for option in (
                "ring_on_keypress", "save_event_pictures",
                "event_picture_retention_days", "2n_intercom_event", "button",
                "Media → My media → 2n_intercom",
            ):
                with self.subTest(doc=name, option=option):
                    self.assertIn(option, text)

    def test_v152_documents_camera_and_refused_call_fixes(self) -> None:
        self.assertEqual([version for version, _, _ in self.releases[2:5]],
                         ["1.5.2", "1.5.1", "1.5.0"])
        release = self.releases[2][2]
        self.assertNotIn("### Features", release)
        for detail in (
            "### Fixes", "without a camera", "2N IP Uni", "last-ring image",
            "Repair issue", "missing privilege", "unavailable",
            "code=7 invalid connection type", "warning once", "#105",
        ):
            with self.subTest(detail=detail):
                self.assertIn(detail, release)
        for name in ("README.md",):
            self.assertIn("lacks the … privilege", self.docs[name])

    def test_v151_documents_log_subscription_fix(self) -> None:
        self.assertEqual([version for version, _, _ in self.releases[3:5]],
                         ["1.5.1", "1.5.0"])
        release = self.releases[3][2]
        for detail in (
            "### Fixes", "log subscriptions", "2N IP Uni",
            "Unsupported events", "doorbell ring detection", "#105",
        ):
            with self.subTest(detail=detail):
                self.assertIn(detail, release)

    def test_v150_has_user_facing_release_groups(self) -> None:
        releases = {version: body for version, _, body in self.releases}
        self.assertIn("1.5.0", releases)
        for heading in (
            "### Features", "### Fixes", "### Docs", "### Security - Breaking change",
        ):
            with self.subTest(heading=heading):
                self.assertIn(heading, releases["1.5.0"])

    def test_v150_security_explains_breaking_change_and_upgrade(self) -> None:
        release = next(body for version, _, body in self.releases if version == "1.5.0")
        security = " ".join(release.split("### Features", 1)[0].split())
        for instruction in (
            "HTTPS with certificate verification enabled",
            "unverified or factory self-signed certificate is treated as insecure",
            "Existing installations using Basic over unverified HTTPS will stop connecting",
            "Digest",
            "certificate Home Assistant trusts",
            "Reconfigure > Allow insecure connection",
            "Initial setup has no insecure opt-in",
            "Repair issue",
            "Digest authentication is unchanged",
            'supersedes the 1.4.0 rule that "Basic stays enabled over HTTPS"',
        ):
            with self.subTest(instruction=instruction):
                self.assertIn(instruction, security)

    def test_both_guides_cover_new_entities_options_and_service(self) -> None:
        for name, doc in self.docs.items():
            for feature in (
                "SSDP", "image.", "_last_ring", "event.", "_doorbell", "tamper",
                "firmwarePackage", "Firmware channel", "firmware_channel",
                "active_track", "lts", "beta", "grant_access_user",
                "2n_intercom.grant_access", "access_point", "access-control events",
                "System - Control", "Access Control - Control",
            ):
                with self.subTest(file=name, feature=feature):
                    self.assertIn(feature, doc)

    def test_both_guides_explain_direct_output_safety(self) -> None:
        for name, doc in self.docs.items():
            for warning in (
                "disabled by default", "latching", "unlocked until",
                "led_secured", "I/O - Control",
            ):
                with self.subTest(file=name, warning=warning):
                    self.assertIn(warning, doc)

    def test_both_guides_explain_doorbell_migration(self) -> None:
        for name, doc in self.docs.items():
            for instruction in (
                "binary sensor", "without a deprecation period", "blueprint inputs",
                "event_type: ring",
            ):
                with self.subTest(file=name, instruction=instruction):
                    self.assertIn(instruction, doc)
            self.assertNotIn("flip the binary sensor", doc)


if __name__ == "__main__":
    unittest.main()
