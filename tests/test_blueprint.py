"""Offline YAML and template checks for the doorbell notification blueprint."""

from __future__ import annotations

import types
import unittest

from jinja2 import StrictUndefined
from jinja2.nativetypes import NativeEnvironment
import yaml

from _stubs import REPO_ROOT


class BlueprintLoader(yaml.SafeLoader):
    """Keep HA input tags while validating the rest as safe YAML."""


BlueprintLoader.add_constructor("!input", lambda loader, node: {"input": loader.construct_scalar(node)})


class DoorbellBlueprintTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.source = (
            REPO_ROOT / "blueprints" / "doorbell_notification_answer_hangup.yaml"
        ).read_text(encoding="utf-8")
        cls.blueprint = yaml.load(cls.source, Loader=BlueprintLoader)

    def setUp(self) -> None:
        self.env = NativeEnvironment(undefined=StrictUndefined)

    def _render(self, value, variables, inputs=None):
        if isinstance(value, dict):
            if set(value) == {"input"}:
                return inputs[value["input"]]
            return {key: self._render(item, variables, inputs) for key, item in value.items()}
        if isinstance(value, str) and "{{" in value:
            return self.env.from_string(value).render(variables)
        return value

    def _state(self, state, **attributes):
        return types.SimpleNamespace(state=state, attributes=attributes)

    def _ring_condition(self, old, new):
        template = self.blueprint["condition"][0]["value_template"]
        return self.env.from_string(template).render(
            trigger=types.SimpleNamespace(from_state=old, to_state=new)
        )

    def test_selects_only_2n_doorbell_events(self) -> None:
        inputs = self.blueprint["blueprint"]["input"]
        self.assertEqual(inputs["doorbell_entity"]["selector"]["entity"]["filter"], [{
            "domain": "event", "integration": "2n_intercom", "device_class": "doorbell",
        }])
        self.assertNotIn("call_state_entity", inputs)
        self.assertNotIn("camera_entity", inputs)
        trigger = self.blueprint["trigger"][0]
        self.assertEqual(trigger["platform"], "state")
        self.assertEqual(trigger["entity_id"], {"input": "doorbell_entity"})
        self.assertNotIn("to", trigger)
        self.assertNotIn("replace(", self.source)

    def test_door_relay_input_is_an_optional_single_2n_switch(self) -> None:
        relay = self.blueprint["blueprint"]["input"]["unlock_entity"]
        self.assertEqual(relay["name"], "Door relay")
        self.assertEqual(relay["default"], "")
        selector = relay["selector"]["entity"]
        self.assertFalse(selector.get("multiple", False))
        self.assertEqual(selector["filter"], [{"domain": "switch", "integration": "2n_intercom"}])

    def test_first_and_subsequent_ring_timestamp_changes_trigger(self) -> None:
        new = self._state("2026-10-18T10:00:00+00:00", event_type="ring")
        for old in (
            self._state("unknown"),
            self._state("2026-10-18T09:59:00+00:00", event_type="ring"),
        ):
            with self.subTest(old=old.state):
                self.assertTrue(self._ring_condition(old, new))

    def test_startup_restore_availability_and_attribute_updates_do_not_trigger(self) -> None:
        ring = self._state("2026-10-18T10:00:00+00:00", event_type="ring")
        for old, new in (
            (None, ring),
            (self._state("unavailable"), ring),
            (ring, self._state("unknown")),
            (ring, self._state("unavailable")),
            (ring, None),
            (ring, self._state(ring.state, event_type="ring", caller_name="Visitor")),
            (self._state("unknown"), self._state(ring.state, event_type="other")),
            (self._state("unknown"), self._state(ring.state, event_type="ring", restored=True)),
        ):
            with self.subTest(old=old, new=new):
                self.assertFalse(self._ring_condition(old, new))

    def _run_to_notification(
        self, *, camera=True, session=True, unlock_entity=None, context_id="run-one"
    ):
        states = {
            "event.custom_button": types.SimpleNamespace(domain="event", attributes={}),
            "sensor.renamed_call": types.SimpleNamespace(
                domain="sensor", attributes={"active_session_id": "session-one"} if session else {}
            ),
            "sensor.registration": types.SimpleNamespace(domain="sensor", attributes={}),
            "camera.renamed_live": types.SimpleNamespace(domain="camera", attributes={}),
            "camera.unrelated_integration": types.SimpleNamespace(domain="camera", attributes={}),
            "sensor.other_intercom": types.SimpleNamespace(
                domain="sensor", attributes={"active_session_id": "session-two"}
            ),
            "camera.other_intercom": types.SimpleNamespace(domain="camera", attributes={}),
            "switch.renamed_relay": types.SimpleNamespace(domain="switch", attributes={}),
            "switch.other_intercom": types.SimpleNamespace(domain="switch", attributes={}),
            "switch.unrelated_integration": types.SimpleNamespace(domain="switch", attributes={}),
        }
        for entity_id, state in states.items():
            state.entity_id = entity_id
        device_entities = [
            "event.custom_button", "sensor.renamed_call", "sensor.registration",
            "camera.unrelated_integration", "switch.renamed_relay", "switch.unrelated_integration",
        ]
        if camera:
            device_entities.append("camera.renamed_live")
        self.env.globals.update(
            device_id=lambda eid: "device-one" if eid == "event.custom_button" else None,
            device_entities=lambda device: device_entities if device == "device-one" else [],
            integration_entities=lambda integration: [
                eid for eid in states if not eid.endswith(".unrelated_integration")
            ] if integration == "2n_intercom" else [],
            config_entry_id=lambda eid: "entry-one" if eid == "event.custom_button" else None,
            expand=lambda eids: [states[eid] for eid in eids],
            state_attr=lambda eid, attr: states[eid].attributes.get(attr),
        )
        inputs = {
            key: value["default"]
            for key, value in self.blueprint["blueprint"]["input"].items()
            if "default" in value
        }
        inputs["notify_service"] = "notify.mobile_app_test"
        if unlock_entity is not None:
            inputs["unlock_entity"] = unlock_entity
        variables = {
            "trigger": types.SimpleNamespace(entity_id="event.custom_button"),
            "context": types.SimpleNamespace(id=context_id),
        }
        for action in self.blueprint["action"]:
            for key, template in action.get("variables", {}).items():
                variables[key] = self._render(template, variables, inputs)
            if "if" in action and self._render(action["if"][0]["value_template"], variables):
                return variables, action["then"][0]
            if "service" in action:
                return variables, self._render(action, variables, inputs)
        self.fail("No notification service or stop action reached")

    def _active_wait_triggers(self, variables):
        wait = next(action for action in self.blueprint["action"] if "wait_for_trigger" in action)
        return [
            trigger
            for rule in wait["wait_for_trigger"]
            if (trigger := self._render(rule, variables)).get("enabled", True)
        ]

    def _selected_action(self, variables, action_name, remaining=20):
        trigger = None
        if action_name is not None:
            trigger = types.SimpleNamespace(
                event=types.SimpleNamespace(data={"action": action_name})
            )
        variables = {**variables, "wait": types.SimpleNamespace(trigger=trigger, remaining=remaining)}
        for choice in self.blueprint["action"][-1]["choose"]:
            if self._render(choice["conditions"][0]["value_template"], variables):
                return [self._render(step, variables) for step in choice["sequence"]]
        return []

    def test_renamed_entities_and_service_target_belong_to_trigger_device(self) -> None:
        variables, notification = self._run_to_notification()
        self.assertEqual(variables["call_state_entities"], ["sensor.renamed_call"])
        self.assertEqual(variables["camera_entities"], ["camera.renamed_live"])
        self.assertEqual(variables["session_id"], "session-one")
        self.assertEqual(variables["config_entry"], "entry-one")
        self.assertEqual(
            notification["data"]["data"]["image"],
            "/api/camera_proxy/camera.renamed_live",
        )

    def test_missing_camera_or_session_surfaces_a_clear_error(self) -> None:
        for camera, session in ((False, True), (True, False)):
            with self.subTest(camera=camera, session=session):
                _, stop = self._run_to_notification(camera=camera, session=session)
                self.assertTrue(stop["error"])
                self.assertIn("call state", stop["stop"])

    def test_empty_door_relay_preserves_answer_and_hang_up_only(self) -> None:
        for unlock_entity in (None, ""):
            with self.subTest(unlock_entity=unlock_entity):
                variables, notification = self._run_to_notification(unlock_entity=unlock_entity)
                self.assertEqual(notification["data"]["data"]["actions"], [
                    {"action": "ANSWER_CALL", "title": "Answer"},
                    {"action": "HANGUP_CALL", "title": "Hang Up"},
                ])
                self.assertEqual(
                    [rule["event_data"]["action"] for rule in self._active_wait_triggers(variables)],
                    ["ANSWER_CALL", "HANGUP_CALL"],
                )
                self.assertEqual(self._selected_action(variables, variables["unlock_action"]), [])

    def test_answer_and_hang_up_keep_their_actions_and_service_data(self) -> None:
        for unlock_entity in ("", "switch.renamed_relay"):
            with self.subTest(unlock_entity=unlock_entity):
                variables, _ = self._run_to_notification(unlock_entity=unlock_entity)
                data = {"config_entry_id": "entry-one", "session_id": "session-one"}
                self.assertEqual(self._selected_action(variables, "ANSWER_CALL"), [
                    {"service": "2n_intercom.answer_call", "data": data},
                ])
                self.assertEqual(self._selected_action(variables, "HANGUP_CALL"), [
                    {"service": "2n_intercom.hangup_call", "data": {**data, "reason": "rejected"}},
                ])

    def test_unlock_action_matches_only_the_current_run_within_the_wait(self) -> None:
        wait = next(action for action in self.blueprint["action"] if "wait_for_trigger" in action)
        self.assertEqual(wait["timeout"], "00:00:30")
        self.assertTrue(wait["continue_on_timeout"])
        relay = "switch.renamed_relay"
        action_names = []
        for context_id in ("run-one", "run-two"):
            with self.subTest(context_id=context_id):
                variables, notification = self._run_to_notification(
                    unlock_entity=relay, context_id=context_id
                )
                actions = notification["data"]["data"]["actions"]
                self.assertEqual(len(actions), 3)
                self.assertEqual(
                    [action["action"] for action in actions[:2]], ["ANSWER_CALL", "HANGUP_CALL"],
                )
                name = actions[-1]["action"]
                self.assertIn(context_id, name)
                self.assertEqual(actions[-1], {
                    "action": name, "title": "Unlock", "authenticationRequired": True,
                })
                triggers = self._active_wait_triggers(variables)
                self.assertEqual(
                    [trigger["event_data"]["action"] for trigger in triggers],
                    ["ANSWER_CALL", "HANGUP_CALL", name],
                )
                for trigger in triggers:
                    self.assertEqual(trigger["platform"], "event")
                    self.assertEqual(trigger["event_type"], "mobile_app_notification_action")
                self.assertEqual(self._selected_action(variables, name, remaining=0.1), [
                    {"service": "switch.turn_on", "target": {"entity_id": relay}},
                ])
                self.assertEqual(self._selected_action(variables, None, remaining=0), [])
                self.assertEqual(self._selected_action(variables, name, remaining=0), [])
                self.assertEqual(self._selected_action(variables, "UNLOCK"), [])
                for old_name in action_names:
                    self.assertNotEqual(name, old_name)
                    self.assertEqual(self._selected_action(variables, old_name), [])
                action_names.append(name)

    def test_foreign_or_non_switch_door_relay_stops_before_notification(self) -> None:
        for relay in ("switch.other_intercom", "switch.unrelated_integration", "camera.renamed_live"):
            with self.subTest(relay=relay):
                _, stop = self._run_to_notification(unlock_entity=relay)
                self.assertTrue(stop["error"])
                self.assertIn("Door relay", stop["stop"])
                self.assertIn("intercom device that rang", stop["stop"])


class RingingDashboardTests(unittest.TestCase):
    def test_ringing_call_card_uses_builtin_cards_and_existing_actions(self) -> None:
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        section = readme.split("### Dashboard card for a ringing call\n", 1)[1]
        card = yaml.safe_load(section.split("```yaml\n", 1)[1].split("```", 1)[0])
        self.assertEqual(card["type"], "conditional")
        self.assertEqual(card["conditions"], [{
            "condition": "state", "entity": "sensor.home_intercom_call_state", "state": "ringing",
        }])
        self.assertEqual(card["card"]["type"], "vertical-stack")
        camera, controls = card["card"]["cards"]
        self.assertEqual(camera, {"type": "picture-entity", "entity": "camera.home_intercom_camera"})
        self.assertEqual(controls["type"], "horizontal-stack")
        self.assertEqual(
            [button["name"] for button in controls["cards"]], ["Answer", "Unlock", "Hang up"],
        )
        answer, unlock, hangup = [button["tap_action"] for button in controls["cards"]]
        for button in controls["cards"]:
            self.assertEqual(button["type"], "button")
            self.assertEqual(button["tap_action"]["action"], "perform-action")
        self.assertEqual(answer["perform_action"], "2n_intercom.answer_call")
        self.assertEqual(hangup["perform_action"], "2n_intercom.hangup_call")
        self.assertRegex(answer["data"]["config_entry_id"], r"^[0-9a-f]{32}$")
        self.assertEqual(hangup["data"]["config_entry_id"], answer["data"]["config_entry_id"])
        self.assertEqual(hangup["data"]["reason"], "rejected")
        self.assertEqual(unlock["perform_action"], "switch.turn_on")
        self.assertEqual(unlock["target"], {"entity_id": "switch.home_intercom_relay_1"})

    def test_readme_documents_optional_unlock_and_its_security_limitations(self) -> None:
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        section = readme.split("### Blueprint: Doorbell notification with answer/hangup\n", 1)[1]
        section = section.split("\n### ", 1)[0]
        for text in (
            "Door relay", "`unlock_entity`", "30 seconds", "device authentication on iOS",
            "Other platforms may not ask",
        ):
            self.assertIn(text, section)


if __name__ == "__main__":
    unittest.main()
