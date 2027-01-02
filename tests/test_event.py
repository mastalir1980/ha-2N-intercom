"""Unit tests for event entities using the real coordinator log event handling."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import sys
import types
import unittest
from unittest.mock import AsyncMock, Mock, call, patch

from _stubs import (
    ENTITY_PATH,
    EVENT_PATH,
    EventBus,
    ensure_package,
    install_event_stubs,
    load_module,
)
from test_coordinator import (
    _UNDEFINED,
    _button_press_sequence,
    _vario_button_press_sequence,
    load_coordinator_module,
)


def load_event_module():
    coordinator_module = load_coordinator_module()
    install_event_stubs()
    sys.modules["homeassistant.core"].callback = lambda func: func
    ensure_package("homeassistant.helpers.entity").EntityCategory = types.SimpleNamespace(
        DIAGNOSTIC="diagnostic"
    )
    entity_platform = types.ModuleType("homeassistant.helpers.entity_platform")
    entity_platform.AddEntitiesCallback = object
    sys.modules["homeassistant.helpers.entity_platform"] = entity_platform

    class CoordinatorEntity:
        def __class_getitem__(cls, item):
            return cls

        def __init__(self, coordinator) -> None:
            self.coordinator = coordinator
            self.hass = coordinator.hass
            self.state_writes = 0
            self.remove_callbacks = []

        @property
        def available(self):
            return self.coordinator.last_update_success

        @property
        def should_poll(self):
            return False

        async def async_added_to_hass(self) -> None:
            await super().async_added_to_hass()
            self._remove_listener = self.coordinator.async_add_listener(
                self._handle_coordinator_update
            )

        async def async_will_remove_from_hass(self) -> None:
            self._remove_listener()

        def async_on_remove(self, callback) -> None:
            self.remove_callbacks.append(callback)

        def async_write_ha_state(self) -> None:
            self.state_writes += 1

    sys.modules["homeassistant.helpers.update_coordinator"].CoordinatorEntity = CoordinatorEntity
    load_module("custom_components.2n_intercom.entity", ENTITY_PATH)
    return (
        load_module("custom_components.2n_intercom.event", EVENT_PATH),
        coordinator_module,
    )


class FakeConfigEntry:
    def __init__(self, coordinator) -> None:
        self.entry_id = "entry-1"
        self.data = {"name": "Front Door"}
        self.options = {}
        self.runtime_data = types.SimpleNamespace(coordinator=coordinator)
        self.unload_callbacks = []

    def async_on_unload(self, callback) -> None:
        self.unload_callbacks.append(callback)


class _EventTestCase(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module, cls.coordinator_module = load_event_module()

    def _coordinator(self, *, called_id=None, ring_on_keypress=False):
        coordinator = self.coordinator_module.TwoNIntercomCoordinator(
            types.SimpleNamespace(loop=asyncio.get_running_loop(), bus=EventBus()),
            types.SimpleNamespace(),
            called_id=called_id,
            ring_on_keypress=ring_on_keypress,
        )
        self.addAsyncCleanup(coordinator.async_stop_log_listener)
        coordinator.data = self.coordinator_module.TwoNIntercomData(
            call_status={}, last_ring_time=None, caller_info=None,
            active_session_id=None, available=True, phone_status={},
            switch_caps={}, switch_status={}, io_caps={}, io_status={},
        )
        listeners = []

        def add_listener(listener):
            listeners.append(listener)
            return lambda: listeners.remove(listener)

        coordinator.async_add_listener = add_listener
        coordinator.async_update_listeners = lambda: [
            listener() for listener in list(listeners)
        ]
        return coordinator


class DoorbellEventTests(_EventTestCase):

    def _entity(self, coordinator):
        entity = self.module.TwoNIntercomDoorbellEvent(
            coordinator, FakeConfigEntry(coordinator)
        )
        entity._trigger_event = Mock(wraps=entity._trigger_event)
        return entity

    def _call_pair(self, coordinator, *, incoming=False, peer="100", publish_each=True):
        for event, signal in (
            ("CallStateChanged", {"direction": "incoming" if incoming else "outgoing"}),
            ("CallSessionStateChanged", {"originator": "incoming" if incoming else "button"}),
        ):
            self.assertTrue(coordinator._process_log_event({
                "event": event,
                "params": {"state": "ringing", "session": 42, "peer": peer, **signal},
            }))
            if publish_each:
                coordinator._publish_event_state()
        if not publish_each:
            coordinator._publish_event_state()

    async def test_setup_creates_one_doorbell_event_on_the_shared_device(self) -> None:
        coordinator = self._coordinator()
        entry = FakeConfigEntry(coordinator)
        added = []
        await self.module.async_setup_entry(
            coordinator.hass, entry, lambda entities: added.extend(entities)
        )

        self.assertEqual(len(added), 1)
        entity = added[0]
        self.assertIsInstance(entity, self.module.TwoNIntercomEntity)
        self.assertEqual(entity._attr_unique_id, "entry-1_doorbell_event")
        self.assertEqual(entity._attr_translation_key, "doorbell")
        self.assertEqual(entity._attr_device_class, self.module.EventDeviceClass.DOORBELL)
        self.assertEqual(entity.event_types, ["ring"])
        self.assertTrue(entity._attr_has_entity_name)
        self.assertEqual(
            entity._attr_device_info, coordinator.get_device_info("entry-1", "Front Door")
        )
        self.assertFalse(entity.should_poll)
        self.assertEqual(self.module.PARALLEL_UPDATES, 0)

    async def test_doorbell_setting_prefers_options_and_falls_back_to_entry_data(self) -> None:
        for data, options, enabled in (
            ({}, {}, True),
            ({"enable_doorbell": False}, {}, False),
            ({"enable_doorbell": True}, {"enable_doorbell": False}, False),
            ({"enable_doorbell": False}, {"enable_doorbell": True}, True),
        ):
            with self.subTest(data=data, options=options):
                coordinator = self._coordinator()
                coordinator._log_caps = frozenset({"CardEntered"})
                entry = FakeConfigEntry(coordinator)
                entry.data.update(data)
                entry.options.update(options)
                added = []
                await self.module.async_setup_entry(coordinator.hass, entry, added.extend)
                self.assertEqual(
                    [entity._attr_unique_id for entity in added],
                    (["entry-1_doorbell_event"] if enabled else []) + ["entry-1_access_event"],
                )

    async def test_both_call_events_trigger_exactly_once(self) -> None:
        for publish_each in (True, False):
            with self.subTest(publish_each=publish_each):
                coordinator = self._coordinator()
                entity = self._entity(coordinator)
                await entity.async_added_to_hass()

                self._call_pair(coordinator, publish_each=publish_each)
                coordinator._publish_event_state()

                entity._trigger_event.assert_called_once_with("ring", {"called_peer": "100"})

    async def test_vario_answered_call_emits_doorbell_event_with_button(self) -> None:
        for publish_each in (True, False):
            with self.subTest(publish_each=publish_each):
                coordinator = self._coordinator()
                entity = self._entity(coordinator)
                await entity.async_added_to_hass()
                for event in _vario_button_press_sequence():
                    self.assertTrue(coordinator._process_log_event(event))
                    if publish_each:
                        coordinator._publish_event_state()
                coordinator._publish_event_state()
                entity._trigger_event.assert_called_once_with(
                    "ring", {"button": 1, "called_peer": "7001"}
                )

    async def test_vario_answered_call_does_not_repeat_a_keypress_ring(self) -> None:
        coordinator = self._coordinator(ring_on_keypress=True)
        entity = self._entity(coordinator)
        await entity.async_added_to_hass()
        self.assertTrue(coordinator._process_log_event({
            "event": "KeyPressed", "params": {"key": "%1"},
        }))
        coordinator._publish_event_state()
        keypress_time = coordinator.last_ring_time
        for event in _vario_button_press_sequence():
            coordinator._process_log_event(event)
            coordinator._publish_event_state()
        entity._trigger_event.assert_called_once_with("ring", {"button": 1})
        self.assertEqual(coordinator.last_ring_time, keypress_time)
        self.assertEqual(len(coordinator.hass.bus.events), 1)

    async def test_bus_and_entity_share_ring_attributes_including_button(self) -> None:
        coordinator = self._coordinator()
        coordinator.data.caller_info = {
            "name": "Test Visitor", "number": "100", "password": "not-exposed",
        }
        entity = self._entity(coordinator)
        await entity.async_added_to_hass()
        with patch.object(
            coordinator, "ring_event_attributes", wraps=coordinator.ring_event_attributes
        ) as attributes:
            for event in _button_press_sequence("2"):
                coordinator._process_log_event(event)
                coordinator._publish_event_state()
            self.assertEqual(attributes.call_count, 2)
        self.assertEqual(len(coordinator.hass.bus.events), 1)
        _, payload = coordinator.hass.bus.events[0]
        extras = {
            key: value for key, value in payload.items()
            if key not in {"device_id", "config_entry_id", "type", "timestamp"}
        }
        self.assertEqual(extras, {
            "button": 2, "called_peer": "100", "caller_name": "Test Visitor", "caller_number": "100",
        })
        entity._trigger_event.assert_called_once_with("ring", extras)

    async def test_keypress_log_pull_fires_event_without_polling(self) -> None:
        coordinator = self._coordinator(ring_on_keypress=True, called_id="200")
        coordinator._last_called_peer = "previous-peer"
        coordinator.async_request_refresh = AsyncMock()
        entity = self._entity(coordinator)
        await entity.async_added_to_hass()

        async def pull_and_stop(subscription_id, timeout):
            coordinator._log_listener_stopped = True
            return [{"event": "KeyPressed", "params": {"key": "%1"}}]

        coordinator.api.async_pull_log = AsyncMock(side_effect=pull_and_stop)
        await coordinator._async_run_log_subscription(1)

        entity._trigger_event.assert_called_once_with("ring", {"button": 1})
        self.assertEqual(coordinator.ring_count, 1)
        self.assertEqual(coordinator.data.last_ring_time, coordinator.last_ring_time)
        self.assertIsNone(coordinator.called_peer)
        coordinator.async_request_refresh.assert_not_awaited()

    async def test_keypress_and_both_call_events_emit_one_ring_in_each_order(self) -> None:
        key_event = {"event": "KeyPressed", "params": {"key": "%1"}}
        call_events = [
            {
                "event": event,
                "params": {"state": "ringing", "session": 42, "peer": "100", **signal},
            }
            for event, signal in (
                ("CallStateChanged", {"direction": "outgoing"}),
                ("CallSessionStateChanged", {"originator": "button"}),
            )
        ]
        for key_index in range(3):
            for publish_each in (True, False):
                with self.subTest(key_index=key_index, publish_each=publish_each):
                    coordinator = self._coordinator(ring_on_keypress=True)
                    entity = self._entity(coordinator)
                    await entity.async_added_to_hass()
                    events = list(call_events)
                    events.insert(key_index, key_event)

                    for event in events:
                        if coordinator._process_log_event(event) and publish_each:
                            coordinator._publish_event_state()
                    coordinator._publish_event_state()

                    expected = {} if key_index == 0 and publish_each else {"called_peer": "100"}
                    if key_index == 0:
                        expected["button"] = 1
                    entity._trigger_event.assert_called_once_with("ring", expected)
                    self.assertEqual(coordinator.ring_count, 1)

    async def test_captured_sequences_emit_optional_integer_button_with_caller_metadata(self) -> None:
        for info in ("1", "2", "12", _UNDEFINED, None, "", "abc", "0", "151"):
            for publish_each in (True, False):
                with self.subTest(info=info, publish_each=publish_each):
                    coordinator = self._coordinator()
                    coordinator.data.caller_info = {"name": "Visitor", "number": "100"}
                    entity = self._entity(coordinator)
                    await entity.async_added_to_hass()
                    for event in _button_press_sequence(info):
                        coordinator._process_log_event(event)
                        if publish_each:
                            coordinator._publish_event_state()
                    coordinator._publish_event_state()
                    expected = {
                        "called_peer": "100", "caller_name": "Visitor", "caller_number": "100",
                    }
                    if info in ("1", "2", "12"):
                        expected["button"] = int(info)
                        self.assertIs(type(entity._last_event_extra_attributes["button"]), int)
                    else:
                        self.assertNotIn("button", entity._last_event_extra_attributes)
                    entity._trigger_event.assert_called_once_with("ring", expected)
                    self.assertEqual(entity._last_event_extra_attributes, expected)

    async def test_second_press_without_info_does_not_emit_previous_button(self) -> None:
        coordinator = self._coordinator()
        entity = self._entity(coordinator)
        await entity.async_added_to_hass()
        for event in _button_press_sequence("2"):
            coordinator._process_log_event(event)
            coordinator._publish_event_state()
        self.assertEqual(entity._last_event_extra_attributes["button"], 2)
        for event in _button_press_sequence(session=33):
            coordinator._process_log_event(event)
            coordinator._publish_event_state()
        self.assertEqual(entity._trigger_event.call_count, 2)
        self.assertEqual(entity._last_event_extra_attributes, {"called_peer": "100"})

    async def test_captured_call_and_keypress_emit_same_button_in_either_order(self) -> None:
        for key_first in (True, False):
            for publish_each in (True, False):
                with self.subTest(key_first=key_first, publish_each=publish_each):
                    coordinator = self._coordinator(ring_on_keypress=True)
                    entity = self._entity(coordinator)
                    await entity.async_added_to_hass()
                    events = _button_press_sequence("2")
                    events.insert(
                        0 if key_first else 5,
                        {"event": "KeyPressed", "params": {"key": "%2"}},
                    )
                    for event in events:
                        coordinator._process_log_event(event)
                        if publish_each:
                            coordinator._publish_event_state()
                        if coordinator.ring_count:
                            self.assertEqual(coordinator.last_ring_button, 2)
                    coordinator._publish_event_state()
                    expected = {"button": 2}
                    if not key_first or not publish_each:
                        expected["called_peer"] = "100"
                    entity._trigger_event.assert_called_once_with("ring", expected)
                    self.assertEqual(coordinator.ring_count, 1)

    async def test_default_off_and_keypad_keys_do_not_emit_events(self) -> None:
        for enabled, keys in (
            (False, ["%1"]),
            (True, [*"0123456789", "*", "#"]),
        ):
            with self.subTest(enabled=enabled):
                coordinator = self._coordinator(ring_on_keypress=enabled)
                entity = self._entity(coordinator)
                await entity.async_added_to_hass()
                for key in keys:
                    self.assertFalse(coordinator._process_log_event({
                        "event": "KeyPressed", "params": {"key": key},
                    }))
                    coordinator._publish_event_state()
                entity._trigger_event.assert_not_called()
                self.assertEqual(coordinator.ring_count, 0)

    async def test_next_ring_triggers_again_even_after_pulse_expired(self) -> None:
        coordinator = self._coordinator()
        entity = self._entity(coordinator)
        await entity.async_added_to_hass()
        self._call_pair(coordinator)
        coordinator._process_log_event({
            "event": "CallSessionStateChanged",
            "params": {"state": "terminated", "session": 42},
        })
        coordinator._publish_event_state()
        coordinator._process_log_event({
            "event": "CallStateChanged",
            "params": {"state": "ringing", "direction": "outgoing", "session": 43},
        })

        # The event is independent of the coordinator's internal ring pulse.
        coordinator._ring_pulse_until = None
        coordinator._publish_event_state()
        self.assertFalse(coordinator.ring_active)
        self.assertEqual(entity._trigger_event.call_count, 2)
        self.assertEqual(coordinator.ring_count, 2)

    async def test_incoming_calls_never_trigger(self) -> None:
        for called_id in (None, "100"):
            with self.subTest(called_id=called_id):
                coordinator = self._coordinator(called_id=called_id)
                entity = self._entity(coordinator)
                await entity.async_added_to_hass()
                self._call_pair(coordinator, incoming=True)
                entity._trigger_event.assert_not_called()

    async def test_called_id_filter_applies_to_both_call_events(self) -> None:
        for called_id, rings in (("200/2", 0), ("SIPS:100@example.com/2", 1)):
            with self.subTest(called_id=called_id):
                coordinator = self._coordinator(called_id=called_id)
                entity = self._entity(coordinator)
                await entity.async_added_to_hass()
                self._call_pair(coordinator, peer="sip:100@example.com:5061")
                self.assertEqual(entity._trigger_event.call_count, rings)

    async def test_only_known_caller_attributes_are_exposed(self) -> None:
        coordinator = self._coordinator()
        coordinator.data.caller_info = {
            "name": "Visitor", "number": "100", "button": 1, "password": "not-exposed",
        }
        entity = self._entity(coordinator)
        await entity.async_added_to_hass()
        self._call_pair(coordinator, peer="sip:100:not-exposed@example.com")
        expected = {
            "called_peer": "100", "caller_name": "Visitor", "caller_number": "100",
        }

        entity._trigger_event.assert_called_once_with("ring", expected)
        self.assertEqual(
            entity._last_event_extra_attributes,
            {"called_peer": "100", "caller_name": "Visitor", "caller_number": "100"},
        )

    async def test_ring_without_caller_metadata_has_no_extra_attributes(self) -> None:
        coordinator = self._coordinator()
        entity = self._entity(coordinator)
        await entity.async_added_to_hass()
        self._call_pair(coordinator, peer=None)
        entity._trigger_event.assert_called_once_with("ring", {})

    async def test_existing_rings_are_not_replayed_at_add_time(self) -> None:
        coordinator = self._coordinator()
        self._call_pair(coordinator)
        entity = self._entity(coordinator)
        coordinator._process_log_event({
            "event": "CallSessionStateChanged",
            "params": {"state": "terminated", "session": 42},
        })
        self._call_pair(coordinator)

        await entity.async_added_to_hass()
        coordinator._publish_event_state()

        self.assertTrue(entity.event_added)
        entity._trigger_event.assert_not_called()
        self.assertIsNone(entity._last_event_type)

    async def test_readding_entity_does_not_replay_last_ring(self) -> None:
        coordinator = self._coordinator()
        entity = self._entity(coordinator)
        await entity.async_added_to_hass()
        self._call_pair(coordinator)
        await entity.async_will_remove_from_hass()
        readded = self._entity(coordinator)
        await readded.async_added_to_hass()
        coordinator._publish_event_state()

        entity._trigger_event.assert_called_once()
        readded._trigger_event.assert_not_called()

    async def test_unrelated_updates_write_availability_without_ringing(self) -> None:
        coordinator = self._coordinator()
        entity = self._entity(coordinator)
        await entity.async_added_to_hass()
        self.assertTrue(entity.available)
        coordinator.last_update_success = False
        coordinator._publish_event_state()
        self.assertFalse(entity.available)
        coordinator.last_update_success = True
        coordinator._publish_event_state()
        self.assertTrue(entity.available)
        self.assertEqual(entity.state_writes, 2)
        entity._trigger_event.assert_not_called()


class AccessEventTests(_EventTestCase):
    def _entity(self, coordinator):
        entity = self.module.TwoNIntercomAccessEvent(coordinator, FakeConfigEntry(coordinator))
        entity._trigger_event = Mock(wraps=entity._trigger_event)
        return entity

    async def test_setup_creates_access_on_shared_device_without_doorbell(self) -> None:
        coordinator = self._coordinator()
        coordinator._log_caps = frozenset({"ApiAccessRequested"})
        entry = FakeConfigEntry(coordinator)
        entry.options["enable_doorbell"] = False
        added = []
        await self.module.async_setup_entry(coordinator.hass, entry, added.extend)

        self.assertEqual(len(added), 1)
        entity = added[0]
        self.assertIsInstance(entity, self.module.TwoNIntercomAccessEvent)
        self.assertIsInstance(entity, self.module.TwoNIntercomEntity)
        self.assertEqual(entity._attr_unique_id, "entry-1_access_event")
        self.assertEqual(entity._attr_translation_key, "access")
        self.assertEqual(entity.event_types, list(self.coordinator_module.ACCESS_BUS_EVENT_TYPES.values()))
        self.assertEqual(entity._attr_device_info, coordinator.get_device_info("entry-1", "Front Door"))
        self.assertTrue(entity.available)
        self.assertFalse(entity.should_poll)

    async def test_access_discovered_once_on_caps_retry(self) -> None:
        for initial in (None, [], ["CallStateChanged", "DirectoryChanged"]):
            with self.subTest(initial=initial):
                coordinator = self._coordinator()
                coordinator.api.async_get_log_caps = AsyncMock(
                    side_effect=[RuntimeError("temporary") if initial is None else initial,
                                 ["CardEntered"], ["CardEntered", "UserRejected"]]
                )
                await coordinator.async_initialize_static_caches()
                entry = FakeConfigEntry(coordinator)
                entry.options["enable_doorbell"] = False
                add_entities = Mock()
                await self.module.async_setup_entry(coordinator.hass, entry, add_entities)
                add_entities.assert_not_called()

                async def subscribe(events):
                    self.assertIn("CardEntered", events)
                    add_entities.assert_called_once()
                    return 1

                async def pull_and_stop(subscription_id, timeout):
                    coordinator._log_listener_stopped = True
                    return []

                coordinator.api.async_subscribe_log = subscribe
                coordinator.api.async_pull_log = pull_and_stop
                coordinator.api.async_unsubscribe_log = AsyncMock()
                coordinator.hass.async_create_task = asyncio.create_task
                coordinator.async_request_refresh = AsyncMock()
                await coordinator._async_log_listener_loop()
                await coordinator._async_refresh_caps_from_event()
                coordinator._publish_event_state()

                add_entities.assert_called_once()
                (entity,) = add_entities.call_args.args[0]
                self.assertIsInstance(entity, self.module.TwoNIntercomAccessEvent)
                self.assertEqual(len(entry.unload_callbacks), 1)
                entry.unload_callbacks[0]()

    async def test_all_access_events_in_one_pull_match_bus_and_exclude_private_fields(self) -> None:
        coordinator = self._coordinator(ring_on_keypress=True)
        coordinator._directory_names["example-id"] = "Example Person"
        entity = self._entity(coordinator)
        await entity.async_added_to_hass()
        common = {"ap": 1, "session": 7, "uuid": "example-id", "direction": "OUT"}
        samples = {
            "CardEntered": {"valid": True, "uid": "example-card"},
            "CodeEntered": {"valid": False, "code": "example-code", "reason": "invalidCode"},
            "MobKeyEntered": {"valid": True, "authid": "example-key"},
            "FingerEntered": {"valid": True},
            "UserAuthenticated": {"name": "Example Person"},
            "UserRejected": {"name": "Example Person", "reason": "invalidTime"},
            "AccessTaken": {},
            "AccessBlocked": {"state": "in"},
            "AccessLimited": {"state": "out", "type": "card"},
            "ApiAccessRequested": {"valid": True},
        }

        async def pull_and_stop(subscription_id, timeout):
            coordinator._log_listener_stopped = True
            return [
                {"event": "CardEntered", "params": "malformed"},
                {"event": "KeyPressed", "params": {"key": "%1"}},
                *[
                    {"event": name, "params": {**common, **params}, "utcTime": 1548078453}
                    for name, params in samples.items()
                ],
            ]

        coordinator.api.async_pull_log = pull_and_stop
        await coordinator._async_run_log_subscription(1)
        bus_types = self.coordinator_module.ACCESS_BUS_EVENT_TYPES
        payloads = [payload for _, payload in coordinator.hass.bus.events]
        self.assertEqual([payload["type"] for payload in payloads],
                         ["ring", *(bus_types[name] for name in samples)])
        attributes = {
            "credential_type", "access_point", "direction", "granted", "reason", "state", "user_name",
        }
        self.assertEqual(entity._trigger_event.call_args_list, [
            call(payload["type"], {key: payload[key] for key in attributes})
            for payload in payloads[1:]
        ])
        self.assertEqual(entity.state_writes, len(samples))

    async def test_identical_events_in_same_millisecond_each_write_state(self) -> None:
        coordinator = self._coordinator()
        entity = self._entity(coordinator)
        await entity.async_added_to_hass()
        event = {"event": "UserAuthenticated", "params": {"name": "Example Person"}}
        with patch.object(self.coordinator_module.dt_util, "utcnow",
                          return_value=datetime(2026, 1, 1, tzinfo=timezone.utc)):
            coordinator._process_log_event(event)
            coordinator._process_log_event(event)
            coordinator._publish_event_state()

        self.assertTrue(entity._attr_force_update)
        self.assertEqual(entity._trigger_event.call_count, 2)
        self.assertEqual(entity.state_writes, 2)
        coordinator.last_update_success = False
        coordinator._publish_event_state()
        coordinator.last_update_success = True
        coordinator._publish_event_state()
        self.assertEqual(entity.state_writes, 4)
        self.assertEqual(entity._trigger_event.call_count, 2)

    async def test_restart_restores_without_replaying_and_remove_unsubscribes(self) -> None:
        coordinator = self._coordinator()
        original = self._entity(coordinator)
        await original.async_added_to_hass()
        event = {"event": "UserAuthenticated", "params": {"name": "Example Person"}}
        coordinator._process_log_event(event)
        stored = (original._last_event_triggered, original._last_event_type,
                  original._last_event_extra_attributes)
        self.assertEqual(stored[1], "user_authenticated")
        original.remove_callbacks[0]()
        await original.async_will_remove_from_hass()

        restarted = self._coordinator()
        restored = self._entity(restarted)
        restored.async_get_last_state = AsyncMock(return_value=stored)
        await restored.async_internal_added_to_hass()
        await restored.async_added_to_hass()
        restarted._publish_event_state()

        self.assertEqual((restored._last_event_triggered, restored._last_event_type,
                          restored._last_event_extra_attributes), stored)
        restored._trigger_event.assert_not_called()
        self.assertEqual(restored.state_writes, 0)
        self.assertEqual(restarted.hass.bus.events, [])
        coordinator._process_log_event(event)
        original._trigger_event.assert_called_once()
        restarted._process_log_event(event)
        restored._trigger_event.assert_called_once()


class SecurityEventTests(_EventTestCase):
    async def test_supported_entities_discover_once_with_doorbell_off(self) -> None:
        coordinator = self._coordinator()
        coordinator.api.async_get_log_caps = AsyncMock(side_effect=[
            [], ["CallStateChanged", "LoginBlocked"], ["LoginBlocked", "SilentAlarm"],
        ])
        coordinator.api.async_subscribe_log = AsyncMock(return_value=1)
        await coordinator.async_initialize_static_caches()
        entry = FakeConfigEntry(coordinator)
        entry.options["enable_doorbell"] = False
        added = []
        await self.module.async_setup_entry(coordinator.hass, entry, added.extend)
        self.assertEqual(added, [])

        async def open_subscription():
            await coordinator._async_open_log_subscription(catch_up=False)
            coordinator.async_update_listeners()

        await open_subscription()
        login, = added
        self.assertEqual(login._attr_unique_id, "entry-1_login_blocked")
        self.assertEqual(login.event_types, ["login_blocked"])
        self.assertEqual(login._attr_entity_category, self.module.EntityCategory.DIAGNOSTIC)
        self.assertTrue(login._attr_entity_registry_enabled_default)
        await open_subscription()
        _, silent = added
        self.assertEqual(silent._attr_unique_id, "entry-1_silent_alarm")
        self.assertEqual(silent.event_types, ["silent_alarm"])
        self.assertFalse(silent._attr_entity_registry_enabled_default)

    async def test_events_publish_allowlisted_attributes_and_fire_without_entity(self) -> None:
        coordinator = self._coordinator()
        coordinator._log_caps = frozenset({"SilentAlarm", "LoginBlocked"})
        entry = FakeConfigEntry(coordinator)
        entry.data["enable_doorbell"] = False
        added = []
        await self.module.async_setup_entry(coordinator.hass, entry, added.extend)
        silent, login = added
        silent_alarm = {
            "event": "SilentAlarm",
            "params": {"ap": 0, "session": 1, "name": "Test User", "uuid": "test-uuid"},
        }
        login_blocked = {"event": "LoginBlocked", "params": {"address": "192.0.2.1"}}

        # HA does not add a disabled entity to the state machine.
        await login.async_added_to_hass()
        coordinator._process_log_event(silent_alarm)
        self.assertEqual(silent.state_writes, 0)
        self.assertEqual(login.state_writes, 0)
        self.assertEqual(coordinator.hass.bus.events[0][1]["type"], "silent_alarm")

        await silent.async_added_to_hass()
        coordinator._process_log_event(silent_alarm)
        coordinator._process_log_event(login_blocked)
        coordinator.async_update_listeners()
        self.assertEqual(silent.state_writes, 1)
        self.assertEqual(silent._last_event_extra_attributes, {
            "access_point": 0, "user_name": "Test User",
        })
        self.assertEqual(login.state_writes, 1)
        self.assertEqual(login._last_event_extra_attributes, {"source_address": "192.0.2.1"})

        for cleanup in silent.remove_callbacks:
            cleanup()
        coordinator._process_log_event(silent_alarm)
        self.assertEqual(silent.state_writes, 1)
        self.assertEqual(len(coordinator.hass.bus.events), 4)


if __name__ == "__main__":
    unittest.main()
