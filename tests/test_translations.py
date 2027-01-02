"""Consistency checks for strings.json, translations and icons."""

from __future__ import annotations

import json
import re
import unittest

import yaml

from _stubs import INTEGRATION_DIR, REPO_ROOT, load_module


def _load(name: str) -> dict:
    return json.loads((INTEGRATION_DIR / name).read_text(encoding="utf-8"))


def _keys(node: object, prefix: str = "") -> set[str]:
    if not isinstance(node, dict):
        return {prefix}
    keys: set[str] = set()
    for key, value in node.items():
        keys |= _keys(value, f"{prefix}.{key}" if prefix else key)
    return keys


class TranslationConsistencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.strings = _load("strings.json")
        cls.languages = {
            lang: _load(f"translations/{lang}.json") for lang in ("en", "de", "cs")
        }

    def test_english_translation_matches_strings(self) -> None:
        strings = json.loads(json.dumps(self.strings))
        strings["config"].pop("progress", None)
        self.assertEqual(self.languages["en"], strings)

    def test_insecure_basic_error_repair_and_opt_in_are_translated(self) -> None:
        for lang, data in {"strings": self.strings, **self.languages}.items():
            with self.subTest(lang=lang):
                self.assertIn("basic_auth_refused", data["config"]["error"])
                error = data["config"]["error"]["basic_auth_refused"]
                self.assertIn("Digest", error)
                self.assertIn("Home Assistant", error)
                self.assertNotIn("allow_insecure", data["config"]["step"]["user"]["data"])
                opt_in = data["config"]["step"]["reconfigure"]["data_description"]["allow_insecure"]
                self.assertIn("HTTP", opt_in)
                self.assertIn("HTTPS", opt_in)
                self.assertIn("Digest", opt_in)
                issue = data["issues"]["basic_auth_refused"]
                self.assertEqual(set(issue), {"title", "description"})
                for value in issue.values():
                    self.assertEqual(set(re.findall(r"\{(\w+)\}", value)), {"name"})
                self.assertIn("Digest", issue["description"])
                self.assertIn("Home Assistant", issue["description"])
                label = data["config"]["step"]["reconfigure"]["data"]["allow_insecure"]
                self.assertIn(label, error)
                self.assertIn(label, issue["description"])
        error = self.strings["config"]["error"]["basic_auth_refused"]
        for instruction in (
            "HTTP API services", "Digest", "certificate Home Assistant trusts",
            "Reconfigure > Allow insecure connection",
        ):
            self.assertIn(instruction, error)

    def test_missing_privilege_repair_is_translated(self) -> None:
        for name in ("strings.json", "translations/en.json",
                     "translations/de.json", "translations/cs.json"):
            with self.subTest(file=name):
                issue = _load(name)["issues"]["api_privilege_missing"]
                for field in ("title", "description"):
                    self.assertTrue(issue[field].strip())
                self.assertIn("{name}", issue["title"])
                for placeholder in ("{privilege}", "{error}"):
                    self.assertIn(placeholder, issue["description"])

    def test_all_languages_share_the_same_keys(self) -> None:
        expected = _keys(self.languages["en"])
        for lang, data in self.languages.items():
            with self.subTest(lang=lang):
                self.assertEqual(_keys(data), expected)

    def test_relay_selection_help_explains_the_effect_of_removing_entities(self) -> None:
        texts = {
            "strings": ("Relays in Home Assistant", "keeps working on the intercom",
                        "automations, dashboards, and the doorbell blueprint stop working"),
            "en": ("Relays in Home Assistant", "keeps working on the intercom",
                   "automations, dashboards, and the doorbell blueprint stop working"),
            "de": ("Relais in Home Assistant", "Gegensprechanlage weiterhin",
                   "Automatisierungen, Dashboards und die Türklingel-Blaupause funktionieren für dieses Relais nicht mehr"),
            "cs": ("Relé v Home Assistantu", "Relé na interkomu dál funguje",
                   "Automatizace, nástěnky a šablona automatizace pro zvonek přestanou toto relé ovládat"),
        }
        for lang, data in {"strings": self.strings, **self.languages}.items():
            with self.subTest(lang=lang):
                label, device_effect, ha_effect = texts[lang]
                step = data["options"]["step"]["device"]
                self.assertEqual(step["data"]["relays_in_ha"], label)
                help_text = step["data_description"]["relays_in_ha"]
                self.assertIn(device_effect, help_text)
                self.assertIn(ha_effect, help_text)

    def test_relay_selection_is_documented(self) -> None:
        for filename in ("README.md", "INSTALLATION.md"):
            with self.subTest(filename=filename):
                text = " ".join((REPO_ROOT / filename).read_text(encoding="utf-8").split())
                self.assertIn("**Relays in Home Assistant**", text)
                self.assertIn("one per selected relay" if filename == "README.md"
                              else "one step per selected relay", text)
                self.assertIn("removes its switch or cover entity", text)

    def test_restart_button_name_errors_icon_and_docs(self) -> None:
        for lang, data in {"strings": self.strings, **self.languages}.items():
            with self.subTest(lang=lang):
                self.assertTrue(data["entity"]["button"]["restart"]["name"].strip())
                exceptions = data["exceptions"]
                self.assertIn("System - Control", exceptions["restart_unauthorized"]["message"])
                self.assertIn("{error}", exceptions["restart_failed"]["message"])
        self.assertEqual(_load("icons.json")["entity"]["button"]["restart"]["default"], "mdi:restart")
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        section = readme.split("### Restart button", 1)[1].split("###", 1)[0]
        for text in ("button.<intercom>_restart", "disabled by default", "System - Control"):
            self.assertIn(text, section)
        for text in ("README.md", "docs/API_REFERENCE.md"):
            doc = (REPO_ROOT / text).read_text(encoding="utf-8")
            self.assertIn("| `/api/system/restart` |", doc)

    def test_event_picture_options_and_errors_are_translated(self) -> None:
        fields = {"save_event_pictures", "event_picture_retention_days"}
        errors = {"retention_required", "media_dir_unavailable"}
        for lang, data in {"strings": self.strings, **self.languages}.items():
            with self.subTest(lang=lang):
                camera = data["options"]["step"]["camera"]
                for section in ("data", "data_description"):
                    self.assertTrue(fields <= set(camera[section]))
                    for field in fields:
                        self.assertTrue(camera[section][field].strip())
                        if lang in ("de", "cs"):
                            self.assertNotEqual(
                                camera[section][field],
                                self.strings["options"]["step"]["camera"][section][field],
                            )
                self.assertTrue(errors <= set(data["options"]["error"]))
                for error in errors:
                    text = data["options"]["error"][error]
                    self.assertTrue(text.strip())
                    if lang in ("de", "cs"):
                        self.assertNotEqual(text, self.strings["options"]["error"][error])
                for step in ("device", "relay"):
                    self.assertTrue(fields.isdisjoint(data["options"]["step"][step]["data"]))

    def test_placeholders_match_across_languages(self) -> None:
        placeholder = re.compile(r"\{(\w+)\}")
        english = self.languages["en"]["exceptions"]
        for lang, data in self.languages.items():
            for key, value in data["exceptions"].items():
                with self.subTest(lang=lang, key=key):
                    self.assertEqual(
                        set(placeholder.findall(value["message"])),
                        set(placeholder.findall(english[key]["message"])),
                    )

    def test_grant_access_and_last_ring_are_translated(self) -> None:
        source = (INTEGRATION_DIR / "__init__.py").read_text(encoding="utf-8")
        used = set(re.findall(r'"(grant_access_[a-z_]+)"', source)) - {
            "grant_access_user"
        }
        self.assertEqual(
            used,
            {
                "grant_access_no_user",
                "grant_access_user_not_allowed",
                "grant_access_invalid_access_point",
                "grant_access_denied",
                "grant_access_unauthorized",
                "grant_access_ap_disabled",
                "grant_access_unsupported",
                "grant_access_failed",
            },
        )
        for lang, data in self.languages.items():
            with self.subTest(lang=lang):
                self.assertTrue(used <= set(data["exceptions"]))
                self.assertIn("grant_access", data["services"])
                self.assertEqual(
                    set(data["services"]["grant_access"]["fields"]),
                    {"config_entry_id", "access_point", "user"},
                )
                self.assertIn("last_ring", data["entity"]["image"])
                self.assertTrue(data["entity"]["image"]["last_access"]["name"].strip())
                self.assertEqual(
                    set(data["selector"]["access_point"]["options"]), {"0", "1"}
                )
                self.assertIn(
                    "grant_access_user",
                    data["options"]["step"]["device"]["data"],
                )

    def test_grant_access_override_error_and_service_descriptions(self) -> None:
        key = "grant_access_user_not_allowed"
        for lang, data in {"strings": self.strings, **self.languages}.items():
            with self.subTest(lang=lang):
                message = data["exceptions"][key]["message"]
                self.assertTrue(message.strip())
                self.assertNotIn("{", message)
                if lang in ("de", "cs"):
                    self.assertNotEqual(message, self.strings["exceptions"][key]["message"])

        services = yaml.safe_load(
            (INTEGRATION_DIR / "services.yaml").read_text(encoding="utf-8")
        )
        description = services["grant_access"]["description"]
        self.assertEqual(description, self.strings["services"]["grant_access"]["description"])
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        section = readme.split("### Grant access vs. switch entities", 1)[1].split("\n## ", 1)[0]
        for text in (description, section):
            self.assertIn("Home Assistant user ID", text)
            self.assertIn("when no default is configured", text)
            self.assertIn("A script started by a non-admin", text)

    def test_icons_cover_new_entities_and_services(self) -> None:
        icons = _load("icons.json")
        self.assertEqual(icons["entity"]["image"]["last_ring"]["default"], "mdi:doorbell-video")
        self.assertEqual(icons["entity"]["image"]["last_access"]["default"], "mdi:door-open")
        self.assertEqual(icons["services"]["grant_access"], "mdi:door-open")
        self.assertEqual(set(icons["services"]), set(self.strings["services"]))

    def test_doorbell_event_translations_and_icon(self) -> None:
        for lang, data in {"strings": self.strings, **self.languages}.items():
            with self.subTest(lang=lang):
                self.assertNotIn("doorbell", data["entity"]["binary_sensor"])
                event = data["entity"]["event"]["doorbell"]
                self.assertTrue(event["name"])
                self.assertEqual(
                    set(event["state_attributes"]["event_type"]["state"]), {"ring"}
                )
                self.assertTrue(event["state_attributes"]["event_type"]["state"]["ring"])
        self.assertEqual(
            _load("icons.json")["entity"]["event"]["doorbell"]["default"], "mdi:doorbell"
        )
        self.assertNotIn("doorbell", _load("icons.json")["entity"]["binary_sensor"])

    def test_access_event_translations_and_icons_match_supported_types(self) -> None:
        const = load_module("custom_components.2n_intercom.const", INTEGRATION_DIR / "const.py")
        expected = set(const.ACCESS_BUS_EVENT_TYPES.values())
        for lang, data in {"strings": self.strings, **self.languages}.items():
            with self.subTest(lang=lang):
                access = data["entity"]["event"]["access"]
                self.assertTrue(access["name"].strip())
                labels = access["state_attributes"]["event_type"]["state"]
                self.assertEqual(set(labels), expected)
                self.assertTrue(all(label.strip() for label in labels.values()))
        access_icons = _load("icons.json")["entity"]["event"]["access"]
        self.assertTrue(access_icons["default"].startswith("mdi:"))
        icons = access_icons["state_attributes"]["event_type"]["state"]
        self.assertEqual(set(icons), expected)
        self.assertTrue(all(icon.startswith("mdi:") for icon in icons.values()))

    def test_security_entity_translations_and_icons_match_supported_types(self) -> None:
        const = load_module("custom_components.2n_intercom.const", INTEGRATION_DIR / "const.py")
        event_types = {
            const.SECURITY_BUS_EVENT_TYPES[event] for event in ("SilentAlarm", "LoginBlocked")
        }
        binary_sensors = {"tamper", "unauthorized_door_open", "door_open_too_long"}
        icons = _load("icons.json")["entity"]
        for lang, data in {"strings": self.strings, **self.languages}.items():
            with self.subTest(lang=lang):
                for key in binary_sensors:
                    self.assertTrue(data["entity"]["binary_sensor"][key]["name"].strip())
                for key in event_types:
                    event = data["entity"]["event"][key]
                    self.assertTrue(event["name"].strip())
                    labels = event["state_attributes"]["event_type"]["state"]
                    self.assertEqual(set(labels), {key})
                    self.assertTrue(labels[key].strip())
        for key in binary_sensors:
            icon = icons["binary_sensor"][key]
            self.assertTrue(icon["default"].startswith("mdi:"))
            self.assertTrue(icon["state"]["on"].startswith("mdi:"))
        for key in event_types:
            icon = icons["event"][key]
            self.assertTrue(icon["default"].startswith("mdi:"))
            states = icon["state_attributes"]["event_type"]["state"]
            self.assertEqual(set(states), {key})
            self.assertTrue(states[key].startswith("mdi:"))

    def test_io_output_names_errors_and_icons(self) -> None:
        for lang, data in self.languages.items():
            with self.subTest(lang=lang):
                self.assertEqual(
                    set(re.findall(r"\{(\w+)\}", data["entity"]["switch"]["io_output"]["name"])),
                    {"port"},
                )
                self.assertIn("io_control_failed", data["exceptions"])
        self.assertEqual(
            _load("icons.json")["entity"]["switch"]["io_output"],
            {
                "default": "mdi:electric-switch",
                "state": {"on": "mdi:electric-switch-closed"},
            },
        )

    def test_io_input_names_placeholders_and_icons(self) -> None:
        names = {
            "en": ("Input {port}", "Tamper {port}"),
            "de": ("Eingang {port}", "Sabotage {port}"),
            "cs": ("Vstup {port}", "Sabotáž {port}"),
        }
        for lang, data in self.languages.items():
            for key, name in zip(("io_input", "io_tamper"), names[lang]):
                with self.subTest(lang=lang, key=key):
                    translated_name = data["entity"]["binary_sensor"][key]["name"]
                    self.assertEqual(translated_name, name)
                    self.assertEqual(set(re.findall(r"\{(\w+)\}", translated_name)), {"port"})
        icons = _load("icons.json")["entity"]["binary_sensor"]
        self.assertEqual(
            icons["io_input"],
            {"default": "mdi:import", "state": {"on": "mdi:electric-switch-closed"}},
        )
        self.assertEqual(
            icons["io_tamper"],
            {"default": "mdi:shield-check", "state": {"on": "mdi:shield-alert"}},
        )


if __name__ == "__main__":
    unittest.main()
