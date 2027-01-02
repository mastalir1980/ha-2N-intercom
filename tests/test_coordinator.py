"""Unit tests for the 2N Intercom coordinator."""

from __future__ import annotations

import asyncio
import sys
import types
import unittest
from dataclasses import dataclass
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, Mock, call, patch

from _stubs import (
    API_PATH,
    CONST_PATH,
    COORDINATOR_PATH,
    EventBus,
    ensure_package,
    install_api_stubs,
    install_dt_util_stub,
    install_device_registry_stub,
    install_issue_registry_stub,
    load_module,
)

_UNDEFINED = object()


@dataclass(kw_only=True, frozen=True, slots=True)
class _DataclassDeviceInfo:
    """DeviceInfo without the transitional dict-style compatibility layer."""

    identifiers: set[tuple[str, str]]
    name: str
    manufacturer: str
    model: str
    sw_version: str
    configuration_url: object = _UNDEFINED
    serial_number: object = _UNDEFINED
    hw_version: object = _UNDEFINED
    connections: object = _UNDEFINED


def _install_homeassistant_stubs() -> None:
    ensure_package("homeassistant")

    core = types.ModuleType("homeassistant.core")
    core.HomeAssistant = object
    sys.modules["homeassistant.core"] = core

    exceptions = types.ModuleType("homeassistant.exceptions")

    class ConfigEntryNotReady(Exception):
        pass

    class ConfigEntryAuthFailed(Exception):
        pass

    exceptions.ConfigEntryNotReady = ConfigEntryNotReady
    exceptions.ConfigEntryAuthFailed = ConfigEntryAuthFailed
    sys.modules["homeassistant.exceptions"] = exceptions

    update_coordinator = types.ModuleType("homeassistant.helpers.update_coordinator")

    class DataUpdateCoordinator:
        def __class_getitem__(cls, item):
            return cls

        def __init__(self, hass, logger, name, update_interval) -> None:
            del logger, name, update_interval
            self.hass = hass
            if not hasattr(hass, "bus"):
                hass.bus = EventBus()
            self.data = None
            self.last_update_success = True

        async def async_config_entry_first_refresh(self):
            try:
                self.data = await self._async_update_data()
            except UpdateFailed as err:
                raise ConfigEntryNotReady() from err

    class UpdateFailed(Exception):
        pass

    update_coordinator.DataUpdateCoordinator = DataUpdateCoordinator
    update_coordinator.UpdateFailed = UpdateFailed
    sys.modules["homeassistant.helpers.update_coordinator"] = update_coordinator
    ensure_package("homeassistant.helpers")

    install_device_registry_stub()


def load_coordinator_module():
    install_api_stubs()
    install_dt_util_stub()
    _install_homeassistant_stubs()
    install_issue_registry_stub()
    ensure_package("custom_components")
    ensure_package("custom_components.2n_intercom")
    load_module("custom_components.2n_intercom.const", CONST_PATH)
    load_module("custom_components.2n_intercom.api", API_PATH)
    return load_module("custom_components.2n_intercom.coordinator", COORDINATOR_PATH)


class TwoNIntercomCoordinatorTests(unittest.IsolatedAsyncioTestCase):
    """Tests for coordinator call-state tracking."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.coordinator_module = load_coordinator_module()

    async def test_tracks_active_session_id_from_call_status(self) -> None:
        coordinator_module = self.coordinator_module

        class FakeAPI:
            async def async_get_system_info(self):
                return {"model": "2N"}

            async def async_get_call_status(self):
                return {
                    "state": "ringing",
                    "sessions": [
                        {
                            "session": "session-123",
                            "direction": "incoming",
                            "state": "ringing",
                            "calls": [{"peer": "100"}],
                        }
                    ],
                }

        hass = types.SimpleNamespace()
        coordinator = coordinator_module.TwoNIntercomCoordinator(hass, FakeAPI())

        data = await coordinator._async_update_data()
        coordinator.data = data

        self.assertEqual(data.active_session_id, "session-123")
        self.assertEqual(coordinator.active_session_id, "session-123")
        self.assertEqual(coordinator.call_state, "ringing")

    async def test_does_not_fall_back_to_ended_session_ids(self) -> None:
        coordinator_module = self.coordinator_module

        class FakeAPI:
            async def async_get_system_info(self):
                return {"model": "2N"}

            async def async_get_call_status(self):
                return {
                    "state": "idle",
                    "sessions": [
                        {
                            "session": "session-ended-1",
                            "direction": "incoming",
                            "state": "ended",
                            "calls": [{"peer": "100"}],
                        },
                        {
                            "session": "session-idle-2",
                            "direction": "incoming",
                            "state": "idle",
                            "calls": [{"peer": "101"}],
                        },
                    ],
                }

        hass = types.SimpleNamespace()
        coordinator = coordinator_module.TwoNIntercomCoordinator(hass, FakeAPI())

        data = await coordinator._async_update_data()
        coordinator.data = data

        self.assertIsNone(data.active_session_id)
        self.assertIsNone(coordinator.active_session_id)

    async def test_no_sessions_means_no_active_session(self) -> None:
        coordinator_module = self.coordinator_module

        class FakeAPI:
            async def async_get_system_info(self):
                return {"model": "2N"}

            async def async_get_call_status(self):
                return {"state": "idle", "sessions": []}

        hass = types.SimpleNamespace()
        coordinator = coordinator_module.TwoNIntercomCoordinator(hass, FakeAPI())

        data = await coordinator._async_update_data()
        coordinator.data = data

        self.assertIsNone(data.active_session_id)
        self.assertIsNone(coordinator.active_session_id)

    async def test_refresh_caches_phone_switch_and_io_data(self) -> None:
        coordinator_module = self.coordinator_module

        class FakeAPI:
            async def async_get_system_info(self):
                return {"model": "2N"}

            async def async_get_call_status(self):
                return {"state": "idle", "sessions": []}

            async def async_get_phone_status(self):
                return {"accounts": [{"account": 1, "registered": True}]}

            async def async_get_switch_caps(self):
                return {"switches": [{"switch": 1, "enabled": True}]}

            async def async_get_switch_status(self):
                return {"switches": [{"switch": 1, "active": False}]}

            async def async_get_io_caps(self):
                return {"ports": [{"port": "relay1", "type": "output"}]}

            async def async_get_io_status(self):
                return {"ports": [{"port": "relay1", "state": 0}]}

        hass = types.SimpleNamespace()
        coordinator = coordinator_module.TwoNIntercomCoordinator(hass, FakeAPI())

        data = await coordinator._async_update_data()
        coordinator.data = data

        self.assertEqual(data.phone_status, {"accounts": [{"account": 1, "registered": True}]})
        self.assertEqual(data.switch_caps, {"switches": [{"switch": 1, "enabled": True}]})
        self.assertEqual(data.switch_status, {"switches": [{"switch": 1, "active": False}]})
        self.assertEqual(data.io_caps, {"ports": [{"port": "relay1", "type": "output"}]})
        self.assertEqual(data.io_status, {"ports": [{"port": "relay1", "state": 0}]})
        self.assertEqual(coordinator.phone_status, data.phone_status)
        self.assertEqual(coordinator.switch_caps, data.switch_caps)
        self.assertEqual(coordinator.switch_status, data.switch_status)
        self.assertEqual(coordinator.io_caps, data.io_caps)
        self.assertEqual(coordinator.io_status, data.io_status)

    async def test_secondary_refresh_failure_keeps_previous_cache(self) -> None:
        coordinator_module = self.coordinator_module

        class FakeAPI:
            def __init__(self) -> None:
                self.calls = 0

            async def async_get_system_info(self):
                return {"model": "2N"}

            async def async_get_call_status(self):
                return {"state": "idle", "sessions": []}

            async def async_get_phone_status(self):
                self.calls += 1
                if self.calls > 1:
                    raise RuntimeError("temporary phone status failure")
                return {"accounts": [{"account": 1, "registered": True}]}

            async def async_get_switch_caps(self):
                return {"switches": [{"switch": 1, "enabled": True}]}

            async def async_get_switch_status(self):
                return {"switches": [{"switch": 1, "active": False}]}

            async def async_get_io_caps(self):
                return {"ports": [{"port": "relay1", "type": "output"}]}

            async def async_get_io_status(self):
                return {"ports": [{"port": "relay1", "state": 0}]}

        hass = types.SimpleNamespace()
        coordinator = coordinator_module.TwoNIntercomCoordinator(hass, FakeAPI())

        first = await coordinator._async_update_data()
        coordinator.data = first
        second = await coordinator._async_update_data()
        coordinator.data = second

        self.assertEqual(first.phone_status, {"accounts": [{"account": 1, "registered": True}]})
        self.assertEqual(second.phone_status, {"accounts": [{"account": 1, "registered": True}]})
        self.assertEqual(coordinator.phone_status, {"accounts": [{"account": 1, "registered": True}]})

    async def test_process_call_state_event_sets_ring_and_active_session(self) -> None:
        coordinator_module = self.coordinator_module

        class FakeAPI:
            async def async_get_system_info(self):
                return {"model": "2N"}

            async def async_get_call_status(self):
                return {"state": "idle", "sessions": []}

        hass = types.SimpleNamespace()
        coordinator = coordinator_module.TwoNIntercomCoordinator(hass, FakeAPI())

        data = await coordinator._async_update_data()
        coordinator.data = data

        coordinator._process_log_event(
            {
                "event": "CallStateChanged",
                "params": {
                    "direction": "outgoing",
                    "state": "ringing",
                    "peer": "sip:100@example.com",
                    "session": 42,
                },
            }
        )

        self.assertEqual(coordinator.active_session_id, "42")
        self.assertEqual(coordinator.called_peer, "100")
        self.assertEqual(coordinator.call_state, "ringing")
        self.assertTrue(coordinator.ring_active)
        self.assertIsNotNone(coordinator._last_ring_time.tzinfo)
        self.assertIsNotNone(coordinator._ring_pulse_until.tzinfo)

    async def test_process_call_state_event_clears_ring_and_session_on_terminated(self) -> None:
        coordinator_module = self.coordinator_module

        class FakeAPI:
            async def async_get_system_info(self):
                return {"model": "2N"}

            async def async_get_call_status(self):
                return {"state": "idle", "sessions": []}

        hass = types.SimpleNamespace()
        coordinator = coordinator_module.TwoNIntercomCoordinator(hass, FakeAPI())

        data = await coordinator._async_update_data()
        coordinator.data = data

        coordinator._process_log_event(
            {
                "event": "CallStateChanged",
                "params": {
                    "direction": "outgoing",
                    "state": "ringing",
                    "peer": "sip:100@example.com",
                    "session": 42,
                },
            }
        )
        coordinator._process_log_event(
            {
                "event": "CallStateChanged",
                "params": {
                    "direction": "outgoing",
                    "state": "terminated",
                    "session": 42,
                },
            }
        )

        self.assertIsNone(coordinator.active_session_id)
        self.assertEqual(coordinator.call_state, "terminated")
        self.assertFalse(coordinator.ring_active)

    async def test_process_call_session_state_event_sets_ring_and_active_session(self) -> None:
        coordinator_module = self.coordinator_module

        class FakeAPI:
            async def async_get_system_info(self):
                return {"model": "2N"}

            async def async_get_call_status(self):
                return {"state": "idle", "sessions": []}

        hass = types.SimpleNamespace()
        coordinator = coordinator_module.TwoNIntercomCoordinator(hass, FakeAPI())

        data = await coordinator._async_update_data()
        coordinator.data = data

        coordinator._process_log_event(
            {
                "event": "CallSessionStateChanged",
                "params": {
                    "originator": "button",
                    "state": "ringing",
                    "address": "sip:100@example.com",
                    "sessionNumber": 42,
                    "callSequenceNumber": 7,
                },
            }
        )

        self.assertEqual(coordinator.active_session_id, "42")
        self.assertEqual(coordinator.called_peer, "100")
        self.assertEqual(coordinator.call_state, "ringing")
        self.assertTrue(coordinator.ring_active)

    async def test_process_call_session_state_event_clears_ring_and_session_on_idle(self) -> None:
        coordinator_module = self.coordinator_module

        class FakeAPI:
            async def async_get_system_info(self):
                return {"model": "2N"}

            async def async_get_call_status(self):
                return {"state": "idle", "sessions": []}

        hass = types.SimpleNamespace()
        coordinator = coordinator_module.TwoNIntercomCoordinator(hass, FakeAPI())

        data = await coordinator._async_update_data()
        coordinator.data = data

        coordinator._process_log_event(
            {
                "event": "CallSessionStateChanged",
                "params": {
                    "originator": "button",
                    "state": "ringing",
                    "address": "sip:100@example.com",
                    "sessionNumber": 42,
                    "callSequenceNumber": 7,
                },
            }
        )
        self.assertEqual(coordinator.active_session_id, "42")
        self.assertTrue(coordinator.ring_active)

        coordinator._process_log_event(
            {
                "event": "CallSessionStateChanged",
                "params": {
                    "originator": "button",
                    "state": "idle",
                    "sessionNumber": 42,
                    "callSequenceNumber": 7,
                },
            }
        )

        self.assertIsNone(coordinator.active_session_id)
        self.assertEqual(coordinator.call_state, "idle")
        self.assertFalse(coordinator.ring_active)

    async def test_stop_log_listener_unsubscribes_active_channel(self) -> None:
        coordinator_module = self.coordinator_module

        class FakeAPI:
            def __init__(self) -> None:
                self.unsubscribed: list[int] = []

            async def async_get_system_info(self):
                return {"model": "2N"}

            async def async_get_call_status(self):
                return {"state": "idle", "sessions": []}

            async def async_unsubscribe_log(self, subscription_id: int) -> bool:
                self.unsubscribed.append(subscription_id)
                return True

        hass = types.SimpleNamespace(async_create_task=asyncio.create_task)
        api = FakeAPI()
        coordinator = coordinator_module.TwoNIntercomCoordinator(hass, api)

        coordinator._log_subscription_id = 287363148
        coordinator._log_listener_task = asyncio.create_task(asyncio.sleep(3600))

        await coordinator.async_stop_log_listener()

        self.assertEqual(api.unsubscribed, [287363148])
        self.assertIsNone(coordinator._log_subscription_id)
        self.assertIsNone(coordinator._log_listener_task)


def _button_press_sequence(info=_UNDEFINED, *, session=32):
    """Replay the TASK-29 captured order with neutral session and peer values."""
    session_info = {"originator": "button"}
    if info is not _UNDEFINED:
        session_info["info"] = info
    return [
        {"event": "CallSessionStateChanged", "params": {
            "state": "initialized", "session": session, **session_info,
        }},
        {"event": "CallStateChanged", "params": {
            "state": "connecting", "direction": "outgoing", "session": session,
            "peer": "sip:100@example.com",
        }},
        {"event": "CallSessionStateChanged", "params": {
            "state": "connecting", **session_info,
        }},
        {"event": "CallStateChanged", "params": {
            "state": "ringing", "direction": "outgoing", "session": session,
        }},
        {"event": "CallSessionStateChanged", "params": {
            "state": "ringing", **session_info,
        }},
        {"event": "CallStateChanged", "params": {
            "state": "terminated", "direction": "outgoing", "reason": "normal",
        }},
        {"event": "CallSessionStateChanged", "params": {
            "state": "terminated", **session_info,
        }},
    ]


def _vario_button_press_sequence(*, session=3):
    """Replay issue #147; peers in the log are accumulated from connecting."""
    return [
        {"event": "CallSessionStateChanged", "params": {
            "state": "initialized", "session": session, "originator": "button", "info": "1",
        }},
        {"event": "CallStateChanged", "params": {
            "state": "connecting", "session": session, "direction": "outgoing", "peer": "7001",
        }},
        {"event": "CallSessionStateChanged", "params": {
            "state": "connecting", "originator": "button", "info": "1",
        }},
        {"event": "CallStateChanged", "params": {
            "state": "connected", "session": session, "direction": "outgoing",
        }},
        {"event": "CallSessionStateChanged", "params": {
            "state": "connected", "originator": "button", "info": "1",
        }},
    ]


class RingBusEventTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_coordinator_module()

    async def test_one_bus_ring_per_counted_press_without_doorbell_entity(self) -> None:
        hass = types.SimpleNamespace(bus=EventBus())
        coordinator = self.module.TwoNIntercomCoordinator(
            hass, types.SimpleNamespace(),
            config_entry=types.SimpleNamespace(entry_id="entry-1", options={"enable_doorbell": False}),
        )
        for session in (32, 33):
            for event in _button_press_sequence("2", session=session):
                coordinator._process_log_event(event)
        self.assertEqual(coordinator.ring_count, 2)
        self.assertEqual(len(hass.bus.events), 2)
        for name, payload in hass.bus.events:
            self.assertEqual(name, "2n_intercom_event")
            self.assertEqual(set(payload), {
                "device_id", "config_entry_id", "type", "timestamp", "called_peer", "button",
            })
            self.assertEqual(payload["type"], "ring")
            self.assertEqual(payload["button"], 2)
            self.assertEqual(payload["called_peer"], "100")
            self.assertEqual(payload["config_entry_id"], "entry-1")
            self.assertIsNotNone(datetime.fromisoformat(payload["timestamp"]).tzinfo)
        self.assertEqual(coordinator.bus_events_fired, {"ring": 2})

    async def test_incoming_and_called_id_filtered_rings_fire_nothing(self) -> None:
        for incoming, called_id in ((True, None), (True, "100"), (False, "200")):
            with self.subTest(incoming=incoming, called_id=called_id):
                hass = types.SimpleNamespace(bus=EventBus())
                coordinator = self.module.TwoNIntercomCoordinator(
                    hass, types.SimpleNamespace(), called_id=called_id
                )
                for name, signal in (
                    ("CallStateChanged", {"direction": "incoming" if incoming else "outgoing"}),
                    ("CallSessionStateChanged", {"originator": "incoming" if incoming else "button"}),
                ):
                    coordinator._process_log_event({
                        "event": name,
                        "params": {"state": "ringing", "session": 1, "peer": "100", **signal},
                    })
                self.assertEqual(coordinator.ring_count, 0)
                self.assertEqual(hass.bus.events, [])
                self.assertEqual(coordinator.bus_events_fired, {})


class SessionButtonTests(unittest.IsolatedAsyncioTestCase):
    """Optional button metadata must not change ring detection."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.coordinator_module = load_coordinator_module()

    def _make_coordinator(self):
        return self.coordinator_module.TwoNIntercomCoordinator(
            types.SimpleNamespace(), types.SimpleNamespace()
        )

    async def test_captured_button_sequences_store_integer_for_first_ring(self) -> None:
        for info in ("1", "2", "12"):
            with self.subTest(info=info):
                coordinator = self._make_coordinator()
                self.assertIsNone(coordinator.last_ring_button)
                for index, event in enumerate(_button_press_sequence(info)):
                    self.assertTrue(coordinator._process_log_event(event))
                    self.assertEqual(coordinator.ring_count, int(index >= 3))
                    if index >= 3:
                        self.assertEqual(coordinator.last_ring_button, int(info))
                        self.assertIs(type(coordinator.last_ring_button), int)
                    else:
                        self.assertIsNone(coordinator.last_ring_button)
                self.assertEqual(coordinator._session_buttons, {})

    async def test_call_ringing_uses_earlier_initialized_session_button(self) -> None:
        coordinator = self._make_coordinator()
        coordinator._process_log_event({
            "event": "CallSessionStateChanged",
            "params": {
                "state": "initialized", "sessionNumber": 42,
                "originator": " BUTTON ", "info": "12",
            },
        })
        self.assertEqual(coordinator._session_buttons, {"42": 12})
        self.assertIsNone(coordinator.last_ring_button)
        with self.assertLogs(self.coordinator_module._LOGGER, level="DEBUG") as logs:
            coordinator._process_log_event({
                "event": "CallStateChanged",
                "params": {"state": "ringing", "session": 42, "direction": "outgoing"},
            })
        self.assertEqual(coordinator.ring_count, 1)
        self.assertEqual(coordinator.last_ring_button, 12)
        self.assertIn("button=12", logs.output[0])

    async def test_missing_and_invalid_info_leave_button_unknown(self) -> None:
        for info in (
            _UNDEFINED, None, "", " ", "abc", "0", "151", "1234", "+2",
            "2.0", "%2", "1 2", "\u00b2", "\uff12", 2, True, {}, [],
        ):
            with self.subTest(info=info):
                coordinator = self._make_coordinator()
                with self.assertLogs(self.coordinator_module._LOGGER, level="DEBUG") as logs:
                    for event in _button_press_sequence(info):
                        self.assertTrue(coordinator._process_log_event(event))
                        self.assertIsNone(coordinator.last_ring_button)
                        self.assertEqual(coordinator._session_buttons, {})
                self.assertEqual(coordinator.ring_count, 1)
                self.assertTrue(all("button=None" in message for message in logs.output))

    async def test_plain_numeric_info_is_trimmed_and_range_checked(self) -> None:
        for info, expected in ((" 12 ", 12), ("001", 1), ("54", 54), ("150", 150)):
            with self.subTest(info=info):
                coordinator = self._make_coordinator()
                coordinator._process_log_event({
                    "event": "CallSessionStateChanged",
                    "params": {
                        "state": "ringing", "session": 42,
                        "originator": "button", "info": info,
                    },
                })
                self.assertEqual(coordinator.last_ring_button, expected)

    async def test_only_button_session_events_store_info(self) -> None:
        for originator in ("incoming", "keypad", "display", "api", None):
            with self.subTest(originator=originator):
                coordinator = self._make_coordinator()
                for event_name, signal in (
                    ("CallSessionStateChanged", {"originator": originator}),
                    ("CallStateChanged", {
                        "direction": "incoming" if originator == "incoming" else "outgoing",
                    }),
                ):
                    coordinator._process_log_event({
                        "event": event_name,
                        "params": {"state": "ringing", "session": 42, "info": "2", **signal},
                    })
                self.assertEqual(coordinator._session_buttons, {})
                self.assertIsNone(coordinator.last_ring_button)
                self.assertEqual(coordinator.ring_count, int(originator != "incoming"))

    async def test_sessionless_info_is_not_stored(self) -> None:
        coordinator = self._make_coordinator()
        coordinator._process_log_event({
            "event": "CallSessionStateChanged",
            "params": {"state": "ringing", "originator": "button", "info": "2"},
        })
        self.assertEqual(coordinator.ring_count, 1)
        self.assertIsNone(coordinator.last_ring_button)
        self.assertEqual(coordinator._session_buttons, {})

    async def test_next_press_without_info_clears_previous_button(self) -> None:
        for second_session in (32, 33):
            with self.subTest(second_session=second_session):
                coordinator = self._make_coordinator()
                for event in _button_press_sequence("2"):
                    coordinator._process_log_event(event)
                self.assertEqual(coordinator.last_ring_button, 2)
                for event in _button_press_sequence(session=second_session):
                    coordinator._process_log_event(event)
                self.assertEqual(coordinator.ring_count, 2)
                self.assertIsNone(coordinator.last_ring_button)
                self.assertEqual(coordinator._session_buttons, {})

    async def test_concurrent_sessions_keep_their_own_buttons(self) -> None:
        coordinator = self._make_coordinator()
        for session, info in ((42, "2"), (43, "12")):
            coordinator._process_log_event({
                "event": "CallSessionStateChanged",
                "params": {
                    "state": "initialized", "session": session,
                    "originator": "button", "info": info,
                },
            })
        self.assertEqual(coordinator._session_buttons, {"42": 2, "43": 12})
        for count, (session, button) in enumerate(((42, 2), (43, 12)), start=1):
            coordinator._process_log_event({
                "event": "CallStateChanged",
                "params": {"state": "ringing", "session": session, "direction": "outgoing"},
            })
            self.assertEqual(coordinator.last_ring_button, button)
            self.assertEqual(coordinator.ring_count, count)
            coordinator._process_log_event({
                "event": "CallStateChanged",
                "params": {"state": "connected", "session": session, "direction": "outgoing"},
            })
            self.assertEqual(coordinator._session_buttons, {"42": 2, "43": 12})
        for session in (42, 43):
            coordinator._process_log_event({
                "event": "CallSessionStateChanged",
                "params": {"state": "terminated", "session": session},
            })
            self.assertNotIn(str(session), coordinator._session_buttons)
            if session == 42:
                self.assertEqual(coordinator._session_buttons, {"43": 12})
        self.assertEqual(coordinator._session_buttons, {})

    async def test_terminal_session_state_removes_button_not_individual_call_end(self) -> None:
        for terminal in self.coordinator_module.TwoNIntercomCoordinator._TERMINAL_CALL_STATES:
            for sessionless in (False, True):
                with self.subTest(terminal=terminal, sessionless=sessionless):
                    coordinator = self._make_coordinator()
                    coordinator._process_log_event({
                        "event": "CallSessionStateChanged",
                        "params": {
                            "state": "initialized", "session": 42,
                            "originator": "button", "info": "2",
                        },
                    })
                    params = {"state": terminal}
                    if not sessionless:
                        params["session"] = 42
                    coordinator._process_log_event({
                        "event": "CallStateChanged", "params": params,
                    })
                    self.assertEqual(coordinator._session_buttons, {"42": 2})
                    coordinator._process_log_event({
                        "event": "CallSessionStateChanged",
                        "params": {**params, "originator": "button", "info": "2"},
                    })
                    self.assertEqual(coordinator._session_buttons, {})


class CallRingDetectionTests(unittest.IsolatedAsyncioTestCase):
    """Only calls started by the intercom generate a doorbell ring."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.coordinator_module = load_coordinator_module()

    def _make_coordinator(self, **kwargs):
        tasks = []

        def create_task(coro):
            task = asyncio.create_task(coro)
            tasks.append(task)
            return task

        api = types.SimpleNamespace(
            async_get_snapshot=AsyncMock(return_value=b"ring-jpeg")
        )
        coordinator = self.coordinator_module.TwoNIntercomCoordinator(
            types.SimpleNamespace(async_create_task=create_task),
            api,
            ring_snapshot_enabled=True,
            **kwargs,
        )
        coordinator.data = self.coordinator_module.TwoNIntercomData(
            call_status={}, last_ring_time=None, caller_info=None,
            active_session_id=None, available=True, phone_status={},
            switch_caps={}, switch_status={}, io_caps={}, io_status={},
        )
        return coordinator, tasks, api

    async def test_outgoing_ring_sets_timestamp_and_captures_once(self) -> None:
        coordinator, tasks, api = self._make_coordinator()
        event = {
            "event": "CallStateChanged",
            "params": {"state": "ringing", "direction": "outgoing", "session": 42},
        }

        self.assertTrue(coordinator._process_log_event(event))
        self.assertTrue(coordinator.ring_active)
        self.assertIsNotNone(coordinator.last_ring_time.tzinfo)
        self.assertTrue(coordinator._process_log_event(event))
        await asyncio.gather(*tasks)

        self.assertEqual(len(tasks), 1)
        api.async_get_snapshot.assert_awaited_once_with(source=None)
        self.assertEqual(coordinator.ring_snapshot, b"ring-jpeg")
        self.assertEqual(coordinator.data.last_ring_time, coordinator.last_ring_time)
        self.assertEqual(coordinator.data.ring_snapshot, b"ring-jpeg")
        self.assertEqual(coordinator.active_session_id, "42")

    async def test_ring_on_device_without_camera_captures_no_snapshot(self) -> None:
        coordinator, tasks, api = self._make_coordinator()
        api.camera_present = False

        self.assertTrue(coordinator._process_log_event({
            "event": "CallStateChanged",
            "params": {"state": "ringing", "direction": "outgoing", "session": 42},
        }))

        self.assertTrue(coordinator.ring_active)
        self.assertEqual(tasks, [])
        api.async_get_snapshot.assert_not_awaited()

    async def test_ring_count_deduplicates_call_pair_and_increases_for_next_ring(self) -> None:
        coordinator, tasks, _api = self._make_coordinator()
        self.assertEqual(coordinator.ring_count, 0)
        for expected in (1, 2):
            for event, signal in (
                ("CallStateChanged", {"direction": "outgoing"}),
                ("CallSessionStateChanged", {"originator": "button"}),
            ):
                coordinator._process_log_event({
                    "event": event,
                    "params": {"state": "ringing", "session": 42, **signal},
                })
                self.assertEqual(coordinator.ring_count, expected)
            coordinator._process_log_event({
                "event": "CallSessionStateChanged",
                "params": {"state": "terminated", "session": 42},
            })
            self.assertEqual(coordinator.ring_count, expected)
        await asyncio.gather(*tasks)

    async def test_ring_count_works_without_camera_snapshots(self) -> None:
        coordinator = self.coordinator_module.TwoNIntercomCoordinator(
            types.SimpleNamespace(), types.SimpleNamespace()
        )
        coordinator._process_log_event({
            "event": "CallStateChanged",
            "params": {"state": "ringing", "direction": "outgoing"},
        })
        self.assertEqual(coordinator.ring_count, 1)

    async def test_vario_button_call_rings_at_first_connected(self) -> None:
        coordinator, tasks, api = self._make_coordinator()
        with self.assertLogs(self.coordinator_module._LOGGER, level="DEBUG") as logs:
            for index, event in enumerate(_vario_button_press_sequence()):
                self.assertTrue(coordinator._process_log_event(event))
                expected_count = int(index >= 3)
                self.assertEqual(coordinator.ring_count, expected_count)
                self.assertEqual(len(coordinator.hass.bus.events), expected_count)
                self.assertEqual(len(tasks), expected_count)
                self.assertEqual(coordinator.last_ring_button, 1 if expected_count else None)
                if index == 3:
                    first_ring_time = coordinator.last_ring_time
                    self.assertIsNotNone(first_ring_time)
        self.assertEqual(coordinator.last_ring_time, first_ring_time)
        decisions = [
            record.getMessage() for record in logs.records
            if "decision=rang (answered without ringing)" in record.getMessage()
        ]
        self.assertEqual(len(decisions), 1)
        self.assertIn("CallStateChanged state='connected'", decisions[0])
        [(name, payload)] = coordinator.hass.bus.events
        self.assertEqual(name, "2n_intercom_event")
        self.assertEqual(payload["type"], "ring")
        self.assertEqual(payload["button"], 1)
        self.assertEqual(payload["called_peer"], "7001")
        await asyncio.gather(*tasks)
        api.async_get_snapshot.assert_awaited_once_with(source=None)
        self.assertEqual(coordinator.data.ring_snapshot, b"ring-jpeg")

    async def test_button_session_active_can_ring_before_call_connected(self) -> None:
        coordinator, tasks, api = self._make_coordinator()
        events = _vario_button_press_sequence()
        events[-1]["params"]["state"] = "active"
        events[-2:] = reversed(events[-2:])
        for index, event in enumerate(events):
            self.assertTrue(coordinator._process_log_event(event))
            self.assertEqual(coordinator.ring_count, int(index >= 3))
        await asyncio.gather(*tasks)
        api.async_get_snapshot.assert_awaited_once()
        self.assertEqual(coordinator.last_ring_button, 1)

    async def test_button_call_that_rings_does_not_ring_when_answered(self) -> None:
        coordinator, tasks, api = self._make_coordinator()
        events = _button_press_sequence("1")
        events[5:5] = [
            {"event": "CallStateChanged", "params": {
                "state": "connected", "session": 32, "direction": "outgoing",
            }},
            {"event": "CallSessionStateChanged", "params": {
                "state": "connected", "originator": "button", "info": "1",
            }},
        ]
        for index, event in enumerate(events):
            self.assertTrue(coordinator._process_log_event(event))
            self.assertEqual(coordinator.ring_count, int(index >= 3))
            self.assertEqual(len(coordinator.hass.bus.events), int(index >= 3))
            if index == 4:
                ringing_time = coordinator.last_ring_time
            elif index > 4:
                self.assertEqual(coordinator.last_ring_time, ringing_time)
        await asyncio.gather(*tasks)
        api.async_get_snapshot.assert_awaited_once()

    async def test_vario_answered_call_respects_session_peer_filter(self) -> None:
        events = _vario_button_press_sequence()
        events.insert(3, {"event": "CallStateChanged", "params": {
            "state": "connecting", "session": 3, "direction": "outgoing", "peer": "7002",
        }})
        for called_id, rings in (("7001", True), ("7003", False)):
            with self.subTest(called_id=called_id):
                coordinator, tasks, api = self._make_coordinator(called_id=called_id)
                for event in events:
                    self.assertTrue(coordinator._process_log_event(event))
                self.assertEqual(coordinator.ring_count, int(rings))
                self.assertEqual(len(coordinator.hass.bus.events), int(rings))
                await asyncio.gather(*tasks)
                self.assertEqual(api.async_get_snapshot.await_count, int(rings))

    async def test_vario_button_call_can_ring_again_after_session_ends(self) -> None:
        for next_session in (3, 4):
            with self.subTest(next_session=next_session):
                coordinator, tasks, api = self._make_coordinator()
                for event in _vario_button_press_sequence():
                    self.assertTrue(coordinator._process_log_event(event))
                individual_end = {"event": "CallStateChanged", "params": {
                    "state": "terminated", "direction": "outgoing", "session": 3,
                }}
                self.assertTrue(coordinator._process_log_event(individual_end))
                self.assertTrue(coordinator._process_log_event(_vario_button_press_sequence()[-1]))
                self.assertEqual(coordinator.ring_count, 1)
                self.assertTrue(coordinator._process_log_event({
                    "event": "CallSessionStateChanged",
                    "params": {"state": "terminated", "originator": "button"},
                }))
                self.assertEqual(coordinator._rung_sessions, set())
                for event in _vario_button_press_sequence(session=next_session):
                    self.assertTrue(coordinator._process_log_event(event))
                self.assertEqual(coordinator.ring_count, 2)
                self.assertEqual(len(coordinator.hass.bus.events), 2)
                await asyncio.gather(*tasks)
                self.assertEqual(api.async_get_snapshot.await_count, 2)

    async def test_call_state_requires_outgoing_direction(self) -> None:
        for direction, rings in (
            ("incoming", False),
            (" INCOMING ", False),
            (None, False),
            ("", False),
            ("unknown", False),
            (" OUTGOING ", True),
        ):
            with self.subTest(direction=direction):
                coordinator, tasks, api = self._make_coordinator()
                params = {"state": "ringing", "session": 42}
                if direction is not None:
                    params["direction"] = direction
                self.assertTrue(coordinator._process_log_event({
                    "event": "CallStateChanged", "params": params,
                }))
                self.assertEqual(coordinator.ring_active, rings)
                self.assertEqual(coordinator.ring_count, int(rings))
                self.assertEqual(coordinator.last_ring_time is not None, rings)
                self.assertEqual(coordinator.active_session_id, "42")
                self.assertEqual(coordinator.call_state, "ringing")
                await asyncio.gather(*tasks)
                self.assertEqual(api.async_get_snapshot.await_count, int(rings))

    async def test_call_session_requires_non_incoming_originator(self) -> None:
        for originator, rings in (
            ("button", True),
            (" BUTTON ", True),
            ("keypad", True),
            ("display", True),
            ("api", True),
            ("incoming", False),
            (" INCOMING ", False),
            (None, False),
            ("", False),
            ("  ", False),
            ({}, False),
            ([], False),
        ):
            with self.subTest(originator=originator):
                coordinator, tasks, api = self._make_coordinator()
                params = {"state": "ringing", "session": 42}
                if originator is not None:
                    params["originator"] = originator
                self.assertTrue(coordinator._process_log_event({
                    "event": "CallSessionStateChanged", "params": params,
                }))
                self.assertEqual(coordinator.ring_active, rings)
                self.assertEqual(coordinator.ring_count, int(rings))
                self.assertEqual(coordinator.last_ring_time is not None, rings)
                self.assertEqual(coordinator.active_session_id, "42")
                self.assertEqual(coordinator.call_state, "ringing")
                await asyncio.gather(*tasks)
                self.assertEqual(api.async_get_snapshot.await_count, int(rings))

    async def test_ring_states_exclude_incoming(self) -> None:
        self.assertEqual(
            self.coordinator_module.TwoNIntercomCoordinator._RING_STATES,
            {"ringing", "alerting", "ring"},
        )
        for event_name, signal in (
            ("CallStateChanged", {"direction": "outgoing"}),
            ("CallSessionStateChanged", {"originator": "button"}),
        ):
            for state in ("ringing", "alerting", "ring", "incoming"):
                with self.subTest(event=event_name, state=state):
                    coordinator, tasks, api = self._make_coordinator()
                    self.assertTrue(coordinator._process_log_event({
                        "event": event_name,
                        "params": {"state": state, **signal},
                    }))
                    rings = state != "incoming"
                    self.assertEqual(coordinator.ring_active, rings)
                    self.assertEqual(coordinator.call_state, state)
                    await asyncio.gather(*tasks)
                    self.assertEqual(api.async_get_snapshot.await_count, int(rings))

    async def test_outgoing_ring_peer_filter(self) -> None:
        for peer, rings in (("sip:100@example.com", False), ("sip:200@example.com", True)):
            with self.subTest(peer=peer):
                coordinator, tasks, api = self._make_coordinator(
                    called_id="sip:200@example.com"
                )
                self.assertTrue(coordinator._process_log_event({
                    "event": "CallStateChanged",
                    "params": {
                        "state": "ringing", "direction": "outgoing",
                        "peer": peer, "session": 42,
                    },
                }))
                self.assertEqual(coordinator.ring_active, rings)
                self.assertEqual(coordinator.ring_count, int(rings))
                self.assertEqual(coordinator.last_ring_time is not None, rings)
                await asyncio.gather(*tasks)
                self.assertEqual(api.async_get_snapshot.await_count, int(rings))

    async def _replay_call_sequence(
        self, sequence, active_sessions, ring_states, **kwargs
    ) -> None:
        coordinator, tasks, api = self._make_coordinator(**kwargs)
        ring_count = 0
        for (event_name, params), active_session, ring_active in zip(
            sequence, active_sessions, ring_states, strict=True
        ):
            with self.subTest(event=event_name, params=params):
                was_ringing = coordinator.ring_active
                self.assertTrue(coordinator._process_log_event({
                    "event": event_name, "params": params,
                }))
                coordinator._publish_event_state()
                self.assertEqual(coordinator.call_state, params["state"])
                self.assertEqual(coordinator.active_session_id, active_session)
                self.assertEqual(coordinator.data.active_session_id, active_session)
                self.assertEqual(coordinator.ring_active, ring_active)
                if ring_active and not was_ringing:
                    ring_count += 1
                self.assertEqual(coordinator.ring_count, ring_count)
                await asyncio.gather(*tasks)
                self.assertEqual(api.async_get_snapshot.await_count, ring_count)

        expected_rings = int(any(ring_states))
        self.assertEqual(ring_count, expected_rings)
        self.assertEqual(len(coordinator.hass.bus.events), expected_rings)
        self.assertEqual(len(tasks), expected_rings)
        self.assertEqual(coordinator.last_ring_time is not None, bool(expected_rings))
        self.assertEqual(coordinator.data.last_ring_time, coordinator.last_ring_time)
        self.assertEqual(coordinator.called_peer, "1234567890")
        self.assertEqual(coordinator.call_state, "terminated")
        self.assertIsNone(coordinator.active_session_id)
        self.assertFalse(coordinator.ring_active)
        self.assertEqual(coordinator._called_peers, {})

    async def test_captured_button_press_sequence_respects_peer_filter(self) -> None:
        # TASK-29 capture, with a fake peer; missing session/direction keys are intentional.
        sequence = [
            ("CallSessionStateChanged", {
                "state": "initialized", "session": 32, "originator": "button", "info": "1",
            }),
            ("CallStateChanged", {
                "state": "connecting", "direction": "outgoing", "session": 32,
                "peer": "sip:1234567890@example.com:5061",
            }),
            ("CallSessionStateChanged", {
                "state": "connecting", "originator": "button", "info": "1",
            }),
            ("CallStateChanged", {
                "state": "ringing", "direction": "outgoing", "session": 32,
            }),
            ("CallSessionStateChanged", {
                "state": "ringing", "originator": "button", "info": "1",
            }),
            ("CallStateChanged", {
                "state": "terminated", "direction": "outgoing", "reason": "normal",
            }),
            ("CallSessionStateChanged", {
                "state": "terminated", "originator": "button", "info": "1",
            }),
        ]
        for called_id, rings in (
            (None, True),
            ("__all__", True),
            ("1234567890", True),
            ("SIPS:1234567890@other.example:5061", True),
            ("1234567890/2", True),
            ("1234567890/1", True),
            ("1234567891", False),
            ("1234567891/2", False),
        ):
            with self.subTest(called_id=called_id):
                with self.assertLogs(self.coordinator_module._LOGGER, level="DEBUG") as logs:
                    await self._replay_call_sequence(
                        sequence,
                        [None, None, None, "32", "32", None, None],
                        [False, False, False, rings, rings, False, False],
                        called_id=called_id,
                    )
                decision = "rang" if rings else "filtered by peer"
                ring_messages = [
                    record.getMessage() for record in logs.records
                    if "state='ringing'" in record.getMessage()
                ]
                self.assertEqual(len(ring_messages), 2)
                for message in ring_messages:
                    self.assertIn("peers=['1234567890']", message)
                    self.assertIn(f"decision={decision}", message)

    async def test_captured_incoming_call_sequence_never_rings(self) -> None:
        sequence = [
            ("CallSessionStateChanged", {
                "state": "initialized", "session": 33, "originator": "incoming",
            }),
            ("CallStateChanged", {
                "state": "ringing", "direction": "incoming", "session": 33,
                "peer": "sip:1234567890@example.com",
            }),
            ("CallSessionStateChanged", {
                "state": "ringing", "originator": "incoming",
            }),
            ("CallStateChanged", {"state": "connected", "direction": "incoming"}),
            ("CallSessionStateChanged", {"state": "connected", "originator": "incoming"}),
            ("CallStateChanged", {
                "state": "terminated", "direction": "incoming", "reason": "normal",
            }),
            ("CallSessionStateChanged", {"state": "terminated", "originator": "incoming"}),
        ]
        for called_id in (
            None, "__all__", "sip:1234567890@example.com", "200", "1234567890/2",
        ):
            with self.subTest(called_id=called_id):
                await self._replay_call_sequence(
                    sequence,
                    [None, "33", "33", "33", "33", None, None],
                    [False] * 7,
                    called_id=called_id,
                )

    async def test_parallel_peers_match_either_peer_but_not_another(self) -> None:
        for called_id, rings in (("100", True), ("200", True), ("300", False)):
            with self.subTest(called_id=called_id):
                coordinator, tasks, api = self._make_coordinator(called_id=called_id)
                for peer in ("sip:100@example.com", "sips:200@other.example:5061"):
                    coordinator._process_log_event({
                        "event": "CallStateChanged",
                        "params": {
                            "state": "connecting", "direction": "outgoing",
                            "session": 42, "peer": peer,
                        },
                    })
                for name, signal in (
                    ("CallStateChanged", {"direction": "outgoing", "session": 42}),
                    ("CallSessionStateChanged", {"originator": "button"}),
                ):
                    coordinator._process_log_event({
                        "event": name, "params": {"state": "ringing", **signal},
                    })
                    self.assertEqual(coordinator.ring_active, rings)
                await asyncio.gather(*tasks)
                self.assertEqual(coordinator._called_peers, {"42": {"100", "200"}})
                self.assertEqual(api.async_get_snapshot.await_count, int(rings))

    async def test_directory_and_event_peer_forms_are_interchangeable(self) -> None:
        forms = (
            "sip:X@proxy.my2n.com:5061", "sip:X@proxy-101.my2n.com",
            "X@host;transport=tls", "X", " SIPS:x@other.example ",
            "x:5061;transport=tls", "sip:x;user=phone@host",
            "X/1", "x/2", "SIPS:X/2@other.example:5061",
        )
        for called_id in forms:
            for peer in forms:
                with self.subTest(called_id=called_id, peer=peer):
                    coordinator, tasks, api = self._make_coordinator(called_id=called_id)
                    coordinator._process_log_event({
                        "event": "CallStateChanged",
                        "params": {
                            "state": "connecting", "direction": "outgoing",
                            "session": 42, "peer": peer,
                        },
                    })
                    coordinator._process_log_event({
                        "event": "CallSessionStateChanged",
                        "params": {"state": "ringing", "originator": "button"},
                    })
                    self.assertTrue(coordinator.ring_active)
                    self.assertEqual(coordinator._called_peers, {"42": {"x"}})
                    await asyncio.gather(*tasks)
                    api.async_get_snapshot.assert_awaited_once()

    async def test_poll_during_ring_preserves_event_peer_and_snapshot_dedup(self) -> None:
        coordinator, tasks, api = self._make_coordinator(called_id="100")
        for state in ("connecting", "ringing"):
            coordinator._process_log_event({
                "event": "CallStateChanged",
                "params": {
                    "state": state, "direction": "outgoing", "session": 42,
                    **({"peer": "sip:100@example.com"} if state == "connecting" else {}),
                },
            })
        api.async_get_system_info = AsyncMock(return_value={})
        api.async_get_call_status = AsyncMock(return_value={
            "sessions": [{
                "session": 42, "state": "ringing",
                "calls": [{"peer": "sip:200@example.com"}],
            }],
        })
        coordinator.data = await coordinator._async_update_data()
        self.assertEqual(coordinator.called_peer, "200")
        self.assertEqual(coordinator._called_peers, {"42": {"100", "200"}})
        self.assertTrue(coordinator.ring_active)
        coordinator._process_log_event({
            "event": "CallSessionStateChanged",
            "params": {"state": "ringing", "originator": "button"},
        })
        self.assertTrue(coordinator.ring_active)
        await asyncio.gather(*tasks)
        api.async_get_snapshot.assert_awaited_once()

    async def test_poll_collects_all_peers_and_keeps_sessions_separate(self) -> None:
        for session_id, peer, rings in (
            ("41", "100", True), ("41", "101", True),
            ("42", "200", True), ("42", "201", True),
            ("41", "200", False), ("42", "100", False),
        ):
            with self.subTest(session=session_id, peer=peer):
                coordinator, tasks, api = self._make_coordinator(called_id=peer)
                api.async_get_system_info = AsyncMock(return_value={})
                api.async_get_call_status = AsyncMock(return_value={
                    "sessions": [
                        {"session": 41, "state": "ringing", "calls": [
                            {"peer": "sip:100@example.com"}, {"address": "SIPS:101@host"},
                        ]},
                        {"session": 42, "state": "ringing", "calls": [
                            {"peer": "sip:200@example.com"}, {"peer": "201;transport=tls"},
                        ]},
                    ],
                })
                coordinator.data = await coordinator._async_update_data()
                self.assertFalse(coordinator.ring_active)
                self.assertIsNone(coordinator.last_ring_time)
                self.assertEqual(tasks, [])
                self.assertEqual(coordinator._called_peers, {
                    "41": {"100", "101"}, "42": {"200", "201"},
                })
                coordinator._process_log_event({
                    "event": "CallStateChanged",
                    "params": {
                        "state": "ringing", "direction": "outgoing",
                        "session": session_id,
                    },
                })
                self.assertEqual(coordinator.ring_active, rings)
                await asyncio.gather(*tasks)
                self.assertEqual(api.async_get_snapshot.await_count, int(rings))

    async def test_session_end_clears_peers_before_next_session(self) -> None:
        for terminal_state in self.coordinator_module.TwoNIntercomCoordinator._TERMINAL_CALL_STATES:
            for end_session in (42, None):
                with self.subTest(state=terminal_state, session=end_session):
                    coordinator, tasks, api = self._make_coordinator(called_id="100")
                    coordinator._process_log_event({
                        "event": "CallStateChanged",
                        "params": {"state": "connecting", "session": 42, "peer": "100"},
                    })
                    coordinator._process_log_event({
                        "event": "CallSessionStateChanged",
                        "params": {
                            "state": terminal_state,
                            **({"sessionNumber": end_session} if end_session else {}),
                        },
                    })
                    self.assertEqual(coordinator._called_peers, {})
                    coordinator._process_log_event({
                        "event": "CallStateChanged",
                        "params": {
                            "state": "ringing", "direction": "outgoing",
                            "session": 42, "peer": "200",
                        },
                    })
                    self.assertFalse(coordinator.ring_active)
                    self.assertEqual(tasks, [])
                    api.async_get_snapshot.assert_not_awaited()

    async def test_ending_one_parallel_call_does_not_forget_session_peers(self) -> None:
        coordinator, tasks, api = self._make_coordinator(called_id="100")
        for state, peer in (
            ("connecting", "100"), ("connecting", "200"),
            ("terminated", "200"), ("ringing", None),
        ):
            coordinator._process_log_event({
                "event": "CallStateChanged",
                "params": {
                    "state": state, "direction": "outgoing", "session": 42,
                    **({"peer": peer} if peer else {}),
                },
            })
        self.assertTrue(coordinator.ring_active)
        await asyncio.gather(*tasks)
        api.async_get_snapshot.assert_awaited_once()

    async def test_event_peers_and_session_end_do_not_affect_other_sessions(self) -> None:
        coordinator, tasks, api = self._make_coordinator(called_id="100")
        for session, peer in ((41, "100"), (42, "200")):
            coordinator._process_log_event({
                "event": "CallStateChanged",
                "params": {"state": "connecting", "session": session, "peer": peer},
            })
        coordinator._process_log_event({
            "event": "CallStateChanged",
            "params": {"state": "ringing", "direction": "outgoing", "session": 42},
        })
        self.assertFalse(coordinator.ring_active)
        coordinator._process_log_event({
            "event": "CallSessionStateChanged",
            "params": {"state": "terminated", "sessionNumber": 41},
        })
        self.assertEqual(coordinator._called_peers, {"42": {"200"}})
        self.assertEqual(coordinator.active_session_id, "42")
        coordinator._process_log_event({
            "event": "CallSessionStateChanged",
            "params": {"state": "ringing", "originator": "button"},
        })
        self.assertFalse(coordinator.ring_active)
        self.assertEqual(tasks, [])
        api.async_get_snapshot.assert_not_awaited()

    async def test_sessionless_connecting_peer_is_adopted_when_id_arrives(self) -> None:
        coordinator, tasks, api = self._make_coordinator(called_id="100")
        coordinator._process_log_event({
            "event": "CallSessionStateChanged",
            "params": {"state": "connecting", "address": "SIPS:100@example.com"},
        })
        coordinator._process_log_event({
            "event": "CallStateChanged",
            "params": {"state": "ringing", "direction": "outgoing", "session": 42},
        })
        self.assertTrue(coordinator.ring_active)
        self.assertEqual(coordinator._called_peers, {"42": {"100"}})
        await asyncio.gather(*tasks)
        api.async_get_snapshot.assert_awaited_once()

    async def test_poll_preserves_sessionless_event_context(self) -> None:
        coordinator, tasks, api = self._make_coordinator(called_id="200")
        coordinator._process_log_event({
            "event": "CallStateChanged",
            "params": {"state": "connecting", "session": 42, "peer": "200"},
        })
        api.async_get_system_info = AsyncMock(return_value={})
        api.async_get_call_status = AsyncMock(return_value={
            "sessions": [
                {"session": 41, "state": "ringing", "calls": [{"peer": "100"}]},
                {"session": 42, "state": "ringing", "calls": []},
            ],
        })
        coordinator.data = await coordinator._async_update_data()
        self.assertEqual(coordinator.active_session_id, "41")
        coordinator._process_log_event({
            "event": "CallSessionStateChanged",
            "params": {"state": "ringing", "originator": "button"},
        })
        self.assertTrue(coordinator.ring_active)
        self.assertEqual(coordinator._peer_session_id, "42")
        await asyncio.gather(*tasks)
        api.async_get_snapshot.assert_awaited_once()

    async def test_session_id_first_seen_at_termination_clears_anonymous_peers(self) -> None:
        coordinator, tasks, api = self._make_coordinator(called_id="100")
        coordinator._process_log_event({
            "event": "CallStateChanged",
            "params": {"state": "connecting", "peer": "100"},
        })
        coordinator._process_log_event({
            "event": "CallSessionStateChanged",
            "params": {"state": "terminated", "session": 42},
        })
        self.assertEqual(coordinator._called_peers, {})
        coordinator._process_log_event({
            "event": "CallStateChanged",
            "params": {
                "state": "ringing", "direction": "outgoing", "session": 43, "peer": "200",
            },
        })
        self.assertFalse(coordinator.ring_active)
        self.assertEqual(tasks, [])
        api.async_get_snapshot.assert_not_awaited()

    async def test_poll_clears_ended_and_absent_sessions(self) -> None:
        for status in (
            {"state": "idle", "sessions": []},
            {"sessions": [{"session": 42, "state": "ended", "calls": [{"peer": "100"}]}]},
            {"sessions": [{"session": 43, "state": "connecting", "calls": [{"peer": "200"}]}]},
        ):
            with self.subTest(status=status):
                coordinator, tasks, api = self._make_coordinator(called_id="100")
                coordinator._process_log_event({
                    "event": "CallStateChanged",
                    "params": {"state": "connecting", "session": 42, "peer": "100"},
                })
                api.async_get_system_info = AsyncMock(return_value={})
                api.async_get_call_status = AsyncMock(return_value=status)
                coordinator.data = await coordinator._async_update_data()
                self.assertNotIn("42", coordinator._called_peers)
                coordinator._process_log_event({
                    "event": "CallSessionStateChanged",
                    "params": {"state": "ringing", "originator": "button"},
                })
                self.assertFalse(coordinator.ring_active)
                self.assertEqual(tasks, [])
                api.async_get_snapshot.assert_not_awaited()

    async def test_debug_call_events_include_safe_fields_and_ring_decision(self) -> None:
        for event_name, signal, peer_field in (
            ("CallStateChanged", {"direction": "outgoing"}, "peer"),
            ("CallSessionStateChanged", {"originator": "button"}, "address"),
        ):
            for called_id, canonical_filter, decision in (
                ("x", "x", "rang"),
                ("y", "y", "filtered by peer"),
                ("X/2", "x", "rang"),
                ("Y/2", "y", "filtered by peer"),
                ("SIPS:X:filter-secret@filter.example:5061/2", "x", "rang"),
                (None, "all", "rang"),
                ("__all__", "all", "rang"),
            ):
                with self.subTest(event=event_name, called_id=called_id):
                    coordinator, tasks, api = self._make_coordinator(called_id=called_id)
                    params = {
                        "session": 42, **signal,
                        peer_field: "sip:X:peer-secret@example.com:5061;transport=tls",
                        "password": "api-secret",
                        "url": "https://api-user:api-secret@example.com/path",
                    }
                    with self.assertLogs(self.coordinator_module._LOGGER, level="DEBUG") as logs:
                        for state in ("connecting", "ringing", "terminated"):
                            coordinator._process_log_event({
                                "event": event_name, "params": {**params, "state": state},
                            })
                    self.assertEqual(len(logs.records), 3)
                    for record, state, expected_decision in zip(
                        logs.records, ("connecting", "ringing", "terminated"),
                        ("not a ring", decision, "not a ring"), strict=True,
                    ):
                        message = record.getMessage()
                        self.assertEqual(record.levelname, "DEBUG")
                        for field in (
                            event_name, f"state='{state}'", "session='42'",
                            "peers=['x']", f"filter={canonical_filter}",
                            f"decision={expected_decision}",
                            f"direction='{signal.get('direction', '')}'",
                            f"originator='{signal.get('originator', '')}'",
                        ):
                            self.assertIn(field, message)
                        for secret in (
                            "peer-secret", "filter-secret", "filter.example",
                            "example.com", "api-secret", "api-user",
                            "https://", "sip:", "sips:", "/2",
                        ):
                            self.assertNotIn(secret, message)
                    await asyncio.gather(*tasks)
                    self.assertEqual(api.async_get_snapshot.await_count, int(decision == "rang"))

    async def test_debug_incoming_call_is_not_a_ring_even_with_matching_peer(self) -> None:
        coordinator, tasks, api = self._make_coordinator(called_id="100")
        with self.assertLogs(self.coordinator_module._LOGGER, level="DEBUG") as logs:
            for event_name, signal in (
                ("CallStateChanged", {"direction": "incoming"}),
                ("CallSessionStateChanged", {"originator": "incoming"}),
            ):
                coordinator._process_log_event({
                    "event": event_name,
                    "params": {"state": "ringing", "session": 42, "peer": "100", **signal},
                })
        self.assertEqual(len(logs.records), 2)
        for record in logs.records:
            self.assertIn("decision=not a ring", record.getMessage())
        self.assertFalse(coordinator.ring_active)
        self.assertEqual(tasks, [])
        api.async_get_snapshot.assert_not_awaited()


class ExtractCallPeerTests(unittest.TestCase):
    """Tests for _extract_called_peer static method."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.coordinator_module = load_coordinator_module()

    def test_no_sessions(self) -> None:
        result = self.coordinator_module.TwoNIntercomCoordinator._extract_called_peer(
            {"sessions": []}
        )
        self.assertIsNone(result)

    def test_sessions_none(self) -> None:
        result = self.coordinator_module.TwoNIntercomCoordinator._extract_called_peer({})
        self.assertIsNone(result)

    def test_no_calls(self) -> None:
        result = self.coordinator_module.TwoNIntercomCoordinator._extract_called_peer(
            {"sessions": [{"calls": []}]}
        )
        self.assertIsNone(result)

    def test_calls_none(self) -> None:
        result = self.coordinator_module.TwoNIntercomCoordinator._extract_called_peer(
            {"sessions": [{}]}
        )
        self.assertIsNone(result)

    def test_extracts_peer(self) -> None:
        result = self.coordinator_module.TwoNIntercomCoordinator._extract_called_peer(
            {"sessions": [{"calls": [{"peer": "sip:100@device"}]}]}
        )
        self.assertEqual(result, "sip:100@device")


class ExtractCallStateTests(unittest.TestCase):
    """Tests for _extract_call_state static method."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.coordinator_module = load_coordinator_module()

    def test_top_level_state(self) -> None:
        result = self.coordinator_module.TwoNIntercomCoordinator._extract_call_state(
            {"state": "ringing"}
        )
        self.assertEqual(result, "ringing")

    def test_session_level_state(self) -> None:
        result = self.coordinator_module.TwoNIntercomCoordinator._extract_call_state(
            {"sessions": [{"state": "incoming"}]}
        )
        self.assertEqual(result, "incoming")

    def test_call_level_state(self) -> None:
        result = self.coordinator_module.TwoNIntercomCoordinator._extract_call_state(
            {"sessions": [{"calls": [{"state": "active"}]}]}
        )
        self.assertEqual(result, "active")

    def test_call_level_status(self) -> None:
        result = self.coordinator_module.TwoNIntercomCoordinator._extract_call_state(
            {"sessions": [{"calls": [{"status": "connected"}]}]}
        )
        self.assertEqual(result, "connected")

    def test_call_level_callState(self) -> None:
        result = self.coordinator_module.TwoNIntercomCoordinator._extract_call_state(
            {"sessions": [{"calls": [{"callState": "alerting"}]}]}
        )
        self.assertEqual(result, "alerting")

    def test_no_state_anywhere(self) -> None:
        result = self.coordinator_module.TwoNIntercomCoordinator._extract_call_state(
            {"sessions": [{"calls": [{}]}]}
        )
        self.assertIsNone(result)

    def test_empty_sessions(self) -> None:
        result = self.coordinator_module.TwoNIntercomCoordinator._extract_call_state(
            {"sessions": []}
        )
        self.assertIsNone(result)


class ExtractActiveSessionIdTests(unittest.TestCase):
    """Tests for _extract_active_session_id static method."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.coordinator_module = load_coordinator_module()

    def _extract(self, call_status):
        return self.coordinator_module.TwoNIntercomCoordinator._extract_active_session_id(
            call_status
        )

    def test_not_a_dict(self) -> None:
        self.assertIsNone(self._extract("bad"))
        self.assertIsNone(self._extract(None))

    def test_session_not_dict(self) -> None:
        self.assertIsNone(self._extract({"sessions": ["bad"]}))

    def test_session_no_candidate(self) -> None:
        self.assertIsNone(self._extract({"sessions": [{"state": "ringing"}]}))

    def test_session_empty_candidate(self) -> None:
        self.assertIsNone(
            self._extract({"sessions": [{"session": "  ", "state": "ringing"}]})
        )

    def test_session_inactive_state(self) -> None:
        self.assertIsNone(
            self._extract({"sessions": [{"session": "s1", "state": "idle"}]})
        )

    def test_top_level_active_with_session(self) -> None:
        result = self._extract({"state": "active", "session": "top-1"})
        self.assertEqual(result, "top-1")

    def test_top_level_active_no_session(self) -> None:
        self.assertIsNone(self._extract({"state": "active"}))

    def test_top_level_active_empty_session(self) -> None:
        self.assertIsNone(self._extract({"state": "active", "session": "  "}))


class ExtractFirstNonemptyStringTests(unittest.TestCase):
    """Tests for _extract_first_nonempty_string static method."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.coordinator_module = load_coordinator_module()

    def _extract(self, params, *keys):
        return self.coordinator_module.TwoNIntercomCoordinator._extract_first_nonempty_string(
            params, *keys
        )

    def test_first_key_present(self) -> None:
        self.assertEqual(self._extract({"a": "val"}, "a", "b"), "val")

    def test_falls_through_to_second(self) -> None:
        self.assertEqual(self._extract({"b": "val"}, "a", "b"), "val")

    def test_skips_none(self) -> None:
        self.assertEqual(self._extract({"a": None, "b": "x"}, "a", "b"), "x")

    def test_skips_empty_string(self) -> None:
        self.assertEqual(self._extract({"a": "  ", "b": "x"}, "a", "b"), "x")

    def test_all_missing(self) -> None:
        self.assertIsNone(self._extract({}, "a", "b"))

    def test_converts_int(self) -> None:
        self.assertEqual(self._extract({"a": 42}, "a"), "42")


class ProcessLogEventEdgeCaseTests(unittest.IsolatedAsyncioTestCase):
    """Tests for _process_log_event edge cases."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.coordinator_module = load_coordinator_module()

    def _make_coordinator(self, **kwargs):
        hass = types.SimpleNamespace()
        api = types.SimpleNamespace()
        return self.coordinator_module.TwoNIntercomCoordinator(hass, api, **kwargs)

    def test_non_dict_event_returns_false(self) -> None:
        c = self._make_coordinator()
        self.assertFalse(c._process_log_event("not a dict"))

    def test_unsupported_event_name(self) -> None:
        c = self._make_coordinator()
        self.assertFalse(
            c._process_log_event({"event": "DoorOpened", "params": {"state": "open"}})
        )

    def test_params_not_dict(self) -> None:
        c = self._make_coordinator()
        self.assertFalse(
            c._process_log_event({"event": "CallStateChanged", "params": "bad"})
        )

    def test_no_state_in_params(self) -> None:
        c = self._make_coordinator()
        self.assertFalse(
            c._process_log_event({"event": "CallStateChanged", "params": {"peer": "a"}})
        )

    def test_empty_state_string(self) -> None:
        c = self._make_coordinator()
        self.assertFalse(
            c._process_log_event(
                {"event": "CallStateChanged", "params": {"state": "  "}}
            )
        )

    def test_invalid_call_events_are_logged_without_raw_parameters(self) -> None:
        for event_name in ("CallStateChanged", "CallSessionStateChanged"):
            for params in (
                "https://api-user:api-secret@example.com",
                {"password": "api-secret"},
                {"state": "  ", "password": "api-secret"},
            ):
                with self.subTest(event=event_name, params=params):
                    c = self._make_coordinator(
                        called_id="SIPS:X:filter-secret@filter.example/2"
                    )
                    with self.assertLogs(self.coordinator_module._LOGGER, level="DEBUG") as logs:
                        self.assertFalse(c._process_log_event({
                            "event": event_name, "params": params,
                        }))
                    self.assertEqual(len(logs.records), 1)
                    message = logs.records[0].getMessage()
                    for field in (
                        event_name, "state=", "direction=", "originator=",
                        "session=", "peers=[]", "filter=x", "decision=not a ring",
                    ):
                        self.assertIn(field, message)
                    self.assertNotIn("api-secret", message)
                    self.assertNotIn("api-user", message)
                    self.assertNotIn("filter-secret", message)
                    self.assertNotIn("filter.example", message)
                    self.assertNotIn("sips:", message)
                    self.assertNotIn("/2", message)

    def test_incoming_ring_does_not_trigger(self) -> None:
        c = self._make_coordinator()
        c.data = self.coordinator_module.TwoNIntercomData(
            call_status={}, last_ring_time=None, caller_info=None,
            active_session_id=None, available=True, phone_status={},
            switch_caps={}, switch_status={}, io_caps={}, io_status={},
        )
        c._process_log_event({
            "event": "CallStateChanged",
            "params": {"state": "ringing", "direction": "incoming", "session": "s1"},
        })
        self.assertFalse(c._ring_detected)

    def test_ring_filter_blocks_non_matching_peer(self) -> None:
        c = self._make_coordinator(called_id="sip:200@device")
        c.data = self.coordinator_module.TwoNIntercomData(
            call_status={}, last_ring_time=None, caller_info=None,
            active_session_id=None, available=True, phone_status={},
            switch_caps={}, switch_status={}, io_caps={}, io_status={},
        )
        c._process_log_event({
            "event": "CallStateChanged",
            "params": {"state": "ringing", "direction": "outgoing",
                       "peer": "sip:100@device", "session": "s1"},
        })
        self.assertFalse(c._ring_detected)

    def test_terminated_clears_session_when_no_session_id(self) -> None:
        c = self._make_coordinator()
        c._active_session_id = "s1"
        c._process_log_event({
            "event": "CallStateChanged",
            "params": {"state": "terminated"},
        })
        self.assertIsNone(c._active_session_id)

    def test_terminated_does_not_clear_different_session(self) -> None:
        c = self._make_coordinator()
        c._active_session_id = "s1"
        c._process_log_event({
            "event": "CallStateChanged",
            "params": {"state": "terminated", "session": "s2"},
        })
        # Different session ID → don't clear
        self.assertEqual(c._active_session_id, "s1")

    # --- Motion detection event tests ---

    def test_motion_detected_in_event(self) -> None:
        c = self._make_coordinator()
        self.assertFalse(c._motion_detected)
        result = c._process_log_event({
            "event": "MotionDetected",
            "params": {"state": "in"},
        })
        self.assertTrue(result)
        self.assertTrue(c._motion_detected)
        self.assertIsNotNone(c._last_motion_time)
        self.assertIsNotNone(c._last_motion_time.tzinfo)

    def test_motion_detected_out_event(self) -> None:
        c = self._make_coordinator()
        c._motion_detected = True
        result = c._process_log_event({
            "event": "MotionDetected",
            "params": {"state": "out"},
        })
        self.assertTrue(result)
        self.assertFalse(c._motion_detected)

    def test_motion_detected_unknown_state(self) -> None:
        c = self._make_coordinator()
        result = c._process_log_event({
            "event": "MotionDetected",
            "params": {"state": "unknown"},
        })
        self.assertFalse(result)
        self.assertFalse(c._motion_detected)

    def test_motion_detected_no_params(self) -> None:
        c = self._make_coordinator()
        result = c._process_log_event({
            "event": "MotionDetected",
        })
        self.assertFalse(result)

    def test_motion_detected_params_not_dict(self) -> None:
        c = self._make_coordinator()
        result = c._process_log_event({
            "event": "MotionDetected",
            "params": "bad",
        })
        self.assertFalse(result)

    def test_motion_detection_available_property(self) -> None:
        c = self._make_coordinator()
        c._system_caps = {"motionDetection": "active,licensed"}
        self.assertTrue(c.motion_detection_available)

    def test_motion_detection_not_available_when_inactive(self) -> None:
        c = self._make_coordinator()
        c._system_caps = {"motionDetection": "inactive,licensed"}
        self.assertFalse(c.motion_detection_available)

    def test_motion_detection_not_available_when_missing(self) -> None:
        c = self._make_coordinator()
        c._system_caps = {}
        self.assertFalse(c.motion_detection_available)

    # --- RTSP server capability tests ---

    def test_rtsp_server_available_when_active(self) -> None:
        c = self._make_coordinator()
        c._system_caps = {"rtspServer": "active,licensed"}
        self.assertTrue(c.rtsp_server_available)

    def test_rtsp_server_not_available_when_inactive(self) -> None:
        c = self._make_coordinator()
        c._system_caps = {"rtspServer": "inactive,licensed"}
        self.assertFalse(c.rtsp_server_available)

    def test_rtsp_server_not_available_when_missing(self) -> None:
        c = self._make_coordinator()
        c._system_caps = {}
        self.assertFalse(c.rtsp_server_available)

    def test_camera_transport_overrides_includes_rtsp_capable_true(self) -> None:
        c = self._make_coordinator()
        c._system_caps = {"rtspServer": "active,licensed"}
        overrides = c._camera_transport_overrides()
        self.assertTrue(overrides["rtsp_capable"])

    def test_camera_transport_overrides_includes_rtsp_capable_false(self) -> None:
        c = self._make_coordinator()
        c._system_caps = {"rtspServer": "inactive,licensed"}
        overrides = c._camera_transport_overrides()
        self.assertFalse(overrides["rtsp_capable"])

    def test_camera_transport_overrides_omits_rtsp_capable_without_caps(self) -> None:
        c = self._make_coordinator()
        c._system_caps = {}
        overrides = c._camera_transport_overrides()
        self.assertNotIn("rtsp_capable", overrides)


class _SwitchCapsAPI:
    """Counting API for switch caps refresh tests."""

    def __init__(self) -> None:
        self.caps = {"switches": [{"switch": 1, "enabled": True}]}
        self.switch_caps_calls = 0
        self.switch_status_calls = 0
        self.io_caps_calls = 0
        self.io_status_calls = 0
        self.fail_switch_caps = False

    async def async_get_system_info(self):
        return {"model": "2N"}

    async def async_get_system_caps(self):
        return {}

    async def async_get_phone_status(self):
        return {}

    async def async_get_call_status(self):
        return {"state": "idle", "sessions": []}

    async def async_get_switch_caps(self):
        self.switch_caps_calls += 1
        if self.fail_switch_caps:
            raise RuntimeError("temporary switch caps failure")
        return self.caps

    async def async_get_switch_status(self):
        self.switch_status_calls += 1
        return {"switches": [{"switch": 1, "active": False}]}

    async def async_get_io_caps(self):
        self.io_caps_calls += 1
        return {"ports": [{"port": "input1", "type": "input"}]}

    async def async_get_io_status(self):
        self.io_status_calls += 1
        return {"ports": [{"port": "input1", "state": 0}]}


class SwitchCapsRefreshTests(unittest.IsolatedAsyncioTestCase):
    """Switch caps refresh only on cache misses, events, reconnects or expiry."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.coordinator_module = load_coordinator_module()

    def _make_coordinator(self, scan_interval=60):
        api = _SwitchCapsAPI()
        coordinator = self.coordinator_module.TwoNIntercomCoordinator(
            types.SimpleNamespace(async_create_task=asyncio.create_task),
            api,
            scan_interval=scan_interval,
        )
        return coordinator, api

    async def test_cached_normal_polls_keep_caps_and_poll_states(self) -> None:
        c, api = self._make_coordinator()
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        with patch.object(self.coordinator_module.dt_util, "utcnow", return_value=now):
            await c.async_initialize_static_caches()
            for _ in range(3):
                c.data = await c._async_update_data()

        self.assertEqual(api.switch_caps_calls, 1)
        self.assertEqual(c._switch_caps_refresh_time, now)
        self.assertEqual(c.data.switch_caps, api.caps)
        self.assertEqual(api.switch_status_calls, 3)
        self.assertEqual(api.io_status_calls, 3)
        self.assertEqual(api.io_caps_calls, 1)

    async def test_uncached_poll_fetches_caps_and_caches_empty_result(self) -> None:
        c, api = self._make_coordinator()
        api.caps = {}
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        with patch.object(self.coordinator_module.dt_util, "utcnow", return_value=now):
            for _ in range(2):
                c.data = await c._async_update_data()

        self.assertEqual(api.switch_caps_calls, 1)
        self.assertEqual(c._switch_caps, {})
        self.assertEqual(c._switch_caps_refresh_time, now)

    async def test_safety_net_uses_elapsed_time_not_scan_interval(self) -> None:
        self.assertEqual(self.coordinator_module.SWITCH_CAPS_SAFETY_INTERVAL, 600)
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        for scan_interval in (2, 60, 600):
            with self.subTest(scan_interval=scan_interval):
                c, api = self._make_coordinator(scan_interval)
                with patch.object(
                    self.coordinator_module.dt_util, "utcnow", return_value=start,
                ) as clock:
                    c.data = await c._async_update_data()
                    for elapsed in range(scan_interval, 600, scan_interval):
                        clock.return_value = start + timedelta(seconds=elapsed)
                        c.data = await c._async_update_data()
                    clock.return_value = start + timedelta(seconds=599)
                    c.data = await c._async_update_data()
                    self.assertEqual(api.switch_caps_calls, 1)

                    api.caps = {"switches": [{"switch": 2, "enabled": True}]}
                    clock.return_value = start + timedelta(seconds=600)
                    c.data = await c._async_update_data()
                    self.assertEqual(api.switch_caps_calls, 2)
                    self.assertEqual(c.data.switch_caps, api.caps)
                    self.assertEqual(c._switch_caps_refresh_time, clock.return_value)

                    clock.return_value = start + timedelta(seconds=1199)
                    c.data = await c._async_update_data()
                    self.assertEqual(api.switch_caps_calls, 2)
                    clock.return_value = start + timedelta(seconds=1200)
                    c.data = await c._async_update_data()
                    self.assertEqual(api.switch_caps_calls, 3)

    async def test_failed_refresh_retains_caps_and_last_success_for_retry(self) -> None:
        c, api = self._make_coordinator()
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        with patch.object(
            self.coordinator_module.dt_util, "utcnow", return_value=start,
        ) as clock:
            c.data = await c._async_update_data()
            cached = c.switch_caps
            api.fail_switch_caps = True
            clock.return_value = start + timedelta(seconds=600)
            c.data = await c._async_update_data()
            self.assertIs(c.data.switch_caps, cached)
            self.assertEqual(c._switch_caps_refresh_time, start)

            api.fail_switch_caps = False
            api.caps = {"switches": [{"switch": 2, "enabled": True}]}
            clock.return_value = start + timedelta(seconds=602)
            c.data = await c._async_update_data()
            self.assertEqual(api.switch_caps_calls, 3)
            self.assertEqual(c.data.switch_caps, api.caps)
            self.assertEqual(c._switch_caps_refresh_time, clock.return_value)

    async def test_failed_initial_fetch_retries_on_next_poll(self) -> None:
        c, api = self._make_coordinator()
        api.fail_switch_caps = True
        c.data = await c._async_update_data()
        self.assertIsNone(c._switch_caps)
        self.assertIsNone(c._switch_caps_refresh_time)
        api.fail_switch_caps = False
        c.data = await c._async_update_data()
        self.assertEqual(api.switch_caps_calls, 2)
        self.assertEqual(c.data.switch_caps, api.caps)

    async def test_config_and_capability_events_refresh_and_reset_safety_net(self) -> None:
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        for event_name in ("ConfigurationChanged", "CapabilitiesChanged"):
            with self.subTest(event=event_name):
                c, api = self._make_coordinator()
                tasks = []

                def create_task(coro):
                    task = asyncio.create_task(coro)
                    tasks.append(task)
                    return task

                c.hass.async_create_task = create_task
                c.async_update_listeners = Mock()
                with patch.object(
                    self.coordinator_module.dt_util, "utcnow", return_value=start,
                ) as clock:
                    c.data = await c._async_update_data()
                    api.caps = {"switches": [{"switch": 2, "enabled": True}]}
                    clock.return_value = start + timedelta(seconds=100)
                    self.assertFalse(c._process_log_event({"event": event_name}))
                    await asyncio.gather(*tasks)
                    self.assertEqual(api.switch_caps_calls, 2)
                    self.assertEqual(c.switch_caps, api.caps)
                    c.async_update_listeners.assert_called_once_with()
                    self.assertEqual(api.io_caps_calls, 2)
                    self.assertEqual(c._switch_caps_refresh_time, clock.return_value)

                    clock.return_value = start + timedelta(seconds=699)
                    c.data = await c._async_update_data()
                    self.assertEqual(api.switch_caps_calls, 2)
                    clock.return_value = start + timedelta(seconds=700)
                    c.data = await c._async_update_data()
                    self.assertEqual(api.switch_caps_calls, 3)

    async def test_each_subscription_refreshes_caps_once_before_baseline(self) -> None:
        c, api = self._make_coordinator()
        baseline_tasks = []
        baseline_caps = []
        subscriptions = []

        def create_task(coro):
            task = asyncio.create_task(coro)
            baseline_tasks.append(task)
            return task

        async def baseline_refresh():
            c.data = await c._async_update_data()
            baseline_caps.append(c.data.switch_caps)

        async def subscribe(events, *, include_seconds=None):
            subscriptions.append(len(subscriptions) + 1)
            if len(subscriptions) == 2:
                api.caps = {"switches": [{"switch": 2, "enabled": True}]}
            return subscriptions[-1]

        async def run_subscription(subscription_id):
            await asyncio.gather(*baseline_tasks)
            if subscription_id == 1:
                raise self.coordinator_module.TwoNLogPullError("transport")
            c._log_listener_stopped = True

        c.hass.async_create_task = create_task
        c.async_request_refresh = baseline_refresh
        c._async_run_log_subscription = run_subscription
        api.async_subscribe_log = subscribe
        api.async_unsubscribe_log = AsyncMock()
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        with patch.object(self.coordinator_module.dt_util, "utcnow", return_value=now):
            await c.async_initialize_static_caches()
            await c._async_log_listener_loop()

        self.assertEqual(subscriptions, [1, 2])
        self.assertEqual(api.switch_caps_calls, 3)  # startup + two subscriptions
        self.assertEqual(baseline_caps, [
            {"switches": [{"switch": 1, "enabled": True}]},
            {"switches": [{"switch": 2, "enabled": True}]},
        ])
        self.assertEqual(api.async_unsubscribe_log.await_count, 2)
        self.assertIsNone(c._log_subscription_id)

    async def test_failed_subscription_does_not_refresh_caps(self) -> None:
        c, api = self._make_coordinator()

        async def subscribe(events):
            c._log_listener_stopped = True
            return None

        api.async_subscribe_log = subscribe
        with patch.object(self.coordinator_module.asyncio, "sleep", AsyncMock()):
            await c._async_log_listener_loop()
        self.assertEqual(api.switch_caps_calls, 0)
        self.assertIsNone(c._switch_caps_refresh_time)

    async def test_cancellation_during_subscription_caps_refresh_unsubscribes(self) -> None:
        c, api = self._make_coordinator()
        api.async_subscribe_log = AsyncMock(return_value=42)
        api.async_get_switch_caps = AsyncMock(side_effect=asyncio.CancelledError)
        api.async_unsubscribe_log = AsyncMock()

        with self.assertRaises(asyncio.CancelledError):
            await c._async_log_listener_loop()

        api.async_unsubscribe_log.assert_awaited_once_with(42)
        self.assertIsNone(c._log_subscription_id)
        self.assertIsNone(c._switch_caps_refresh_time)


class LogListenerTests(unittest.IsolatedAsyncioTestCase):
    """Tests for log subscription lifecycle."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.coordinator_module = load_coordinator_module()

    def _listener(self):
        api = types.SimpleNamespace(
            async_subscribe_log=AsyncMock(),
            async_pull_log=AsyncMock(),
            async_unsubscribe_log=AsyncMock(),
        )
        hass = types.SimpleNamespace(async_create_task=asyncio.create_task)
        coordinator = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        coordinator.async_request_refresh = AsyncMock()
        return coordinator, api

    def _assert_safe_warnings(self, records, *messages: str) -> None:
        self.assertEqual(
            [(r.levelname, r.getMessage(), r.exc_info) for r in records],
            [("WARNING", message, None) for message in messages],
        )

    async def test_run_log_subscription_processes_events(self) -> None:
        events_pulled = []

        class FakeAPI:
            def __init__(self):
                self.pull_count = 0

            async def async_pull_log(self, sub_id, timeout=1):
                self.pull_count += 1
                if self.pull_count == 1:
                    return [
                        {
                            "event": "CallStateChanged",
                            "params": {"state": "ringing", "session": "s1",
                                       "direction": "outgoing"},
                        }
                    ]
                raise RuntimeError("done")

        hass = types.SimpleNamespace()
        api = FakeAPI()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        c.data = self.coordinator_module.TwoNIntercomData(
            call_status={}, last_ring_time=None, caller_info=None,
            active_session_id=None, available=True, phone_status={},
            switch_caps={}, switch_status={}, io_caps={}, io_status={},
        )

        with self.assertRaises(RuntimeError):
            await c._async_run_log_subscription(42)

        self.assertTrue(c._ring_detected)

    async def test_unexpected_event_error_skips_only_the_failing_event(self) -> None:
        module = self.coordinator_module
        c, api = self._listener()
        motion_out = {"event": "MotionDetected", "params": {"state": "out"}}
        motion_in = {"event": "MotionDetected", "params": {"state": "in"}}
        broken = {"event": "PrivateEvent", "params": {"name": "private name"}}
        process = c._process_log_event

        def process_event(event):
            if event is broken:
                raise KeyError("private credential")
            return process(event)

        c._process_log_event = Mock(side_effect=process_event)
        c._publish_event_state = Mock()
        api.async_subscribe_log.side_effect = [42]
        batch = [motion_out, broken, motion_in, broken]
        api.async_pull_log.side_effect = [batch, asyncio.CancelledError]

        with self.assertLogs(module._LOGGER, "WARNING") as logs:
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(c._async_log_listener_loop(), timeout=1)

        self.assertEqual(c._process_log_event.call_args_list, [call(event) for event in batch])
        self.assertTrue(c._motion_detected)
        c._publish_event_state.assert_called_once_with()
        self.assertEqual(api.async_pull_log.await_args_list, [call(42, timeout=1)] * 2)
        api.async_subscribe_log.assert_awaited_once()
        api.async_unsubscribe_log.assert_awaited_once_with(42)
        self._assert_safe_warnings(
            logs.records, "Unexpected 2N log event processing error (KeyError)",
        )

    async def test_unexpected_publish_error_keeps_pulling_on_same_subscription(self) -> None:
        module = self.coordinator_module
        c, api = self._listener()
        api.async_subscribe_log.side_effect = [42]
        api.async_pull_log.side_effect = [
            [{"event": "MotionDetected", "params": {"state": state}}]
            for state in ("in", "out", "in")
        ] + [asyncio.CancelledError]
        published = []

        def update_listeners():
            if api.async_pull_log.await_count == 0:
                raise AttributeError("private entity name")
            published.append(c._motion_detected)
            if len(published) < 3:
                raise AttributeError("private entity name")

        c.async_update_listeners = update_listeners

        with self.assertLogs(module._LOGGER, "WARNING") as logs:
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(c._async_log_listener_loop(), timeout=1)

        self.assertEqual(published, [True, False, True])
        self.assertEqual(api.async_pull_log.await_args_list, [call(42, timeout=1)] * 4)
        api.async_subscribe_log.assert_awaited_once()
        api.async_unsubscribe_log.assert_awaited_once_with(42)
        self.assertIsNone(c._log_subscription_id)
        self._assert_safe_warnings(
            logs.records,
            "Unexpected 2N log security state reset error (AttributeError)",
            "Unexpected 2N log state publication error (AttributeError)",
        )

    async def test_unexpected_cycle_errors_retry_with_backoff_and_catch_up(self) -> None:
        module = self.coordinator_module
        c, api = self._listener()
        now = 100
        api.async_subscribe_log.side_effect = [KeyError("private credentials"), 1, 2, 3]
        api.async_pull_log.side_effect = [
            [{"event": "MotionDetected", "params": {"state": "out"}}],
            AttributeError("private response"),
            AttributeError("different private response"),
            [{"event": "MotionDetected", "params": {"state": "in"}}],
            asyncio.CancelledError,
        ]

        async def sleep(delay):
            nonlocal now
            now += delay

        with (
            patch.object(module, "time", types.SimpleNamespace(monotonic=lambda: now)),
            patch.object(asyncio, "sleep", AsyncMock(side_effect=sleep)) as sleep_mock,
            self.assertLogs(module._LOGGER, "WARNING") as logs,
        ):
            with self.assertRaises(asyncio.CancelledError):
                await c._async_log_listener_loop()

        events = list(c.subscribed_log_events)
        self.assertEqual(api.async_subscribe_log.await_args_list, [
            call(events), call(events),
            call(events, include_seconds=5), call(events, include_seconds=10),
        ])
        self.assertEqual(api.async_pull_log.await_args_list, [
            call(1, timeout=1), call(1, timeout=1), call(2, timeout=1),
            call(3, timeout=1), call(3, timeout=1),
        ])
        self.assertEqual(api.async_unsubscribe_log.await_args_list, [call(1), call(2), call(3)])
        self.assertEqual(sleep_mock.await_args_list, [call(5), call(0), call(5), call(0)])
        self.assertTrue(c._motion_detected)
        self.assertIsNone(c._log_subscription_id)
        self.assertEqual(c.log_resubscriptions, 2)
        self._assert_safe_warnings(
            logs.records,
            "Unexpected 2N log subscription cycle error (KeyError)",
            "Unexpected 2N log subscription cycle error (AttributeError)",
        )

    async def test_unexpected_close_error_retries_but_does_not_mask_cancellation(self) -> None:
        module = self.coordinator_module
        c, api = self._listener()
        api.async_subscribe_log.side_effect = [1, 2]
        api.async_unsubscribe_log.side_effect = KeyError("private response")

        async def pull(sub_id, timeout):
            if sub_id == 1:
                c._log_resubscribe_requested = True
                return []
            raise asyncio.CancelledError

        api.async_pull_log.side_effect = pull
        with (
            patch.object(module, "time", types.SimpleNamespace(monotonic=lambda: 100)),
            patch.object(asyncio, "sleep", AsyncMock()),
            self.assertLogs(module._LOGGER, "WARNING") as logs,
        ):
            with self.assertRaises(asyncio.CancelledError):
                await c._async_log_listener_loop()

        events = list(c.subscribed_log_events)
        self.assertEqual(api.async_subscribe_log.await_args_list, [
            call(events), call(events, include_seconds=5),
        ])
        self.assertEqual(api.async_unsubscribe_log.await_args_list, [call(1), call(2)])
        self.assertIsNone(c._log_subscription_id)
        self._assert_safe_warnings(
            logs.records, "Unexpected 2N log unsubscribe error (KeyError)",
        )

    def test_unexpected_error_can_warn_again_after_one_minute(self) -> None:
        module = self.coordinator_module
        c, _api = self._listener()
        clock = Mock(side_effect=[0, 59, 60])
        with (
            patch.object(module, "time", types.SimpleNamespace(monotonic=clock)),
            self.assertLogs(module._LOGGER, "WARNING") as logs,
        ):
            c._warn_unexpected_log_error("state publication", AttributeError())
            c._warn_unexpected_log_error("state publication", AttributeError())
            self.assertEqual(len(logs.records), 1)
            c._warn_unexpected_log_error("state publication", AttributeError())

        message = "Unexpected 2N log state publication error (AttributeError)"
        self._assert_safe_warnings(logs.records, message, message)

    async def _sleeps_for_pulls(self, pulls: list[list[dict]]) -> list[float]:
        """Run the pull loop over ``pulls`` and return the sleep delays used."""
        coord_mod = sys.modules["custom_components.2n_intercom.coordinator"]
        c = self.coordinator_module.TwoNIntercomCoordinator(
            types.SimpleNamespace(), None
        )
        remaining = list(pulls)

        class FakeAPI:
            async def async_pull_log(self, sub_id, timeout=1):
                events = remaining.pop(0)
                if not remaining:
                    c._log_listener_stopped = True
                return events

        c.api = FakeAPI()
        sleep = AsyncMock()
        with patch.object(coord_mod.asyncio, "sleep", sleep):
            await c._async_run_log_subscription(42)
        return [call.args[0] for call in sleep.await_args_list]

    async def test_empty_pull_waits_idle_delay(self) -> None:
        coord_mod = sys.modules["custom_components.2n_intercom.coordinator"]
        self.assertEqual(coord_mod.LOG_LISTENER_IDLE_DELAY, 1)

        delays = await self._sleeps_for_pulls([[], []])

        self.assertEqual(delays, [coord_mod.LOG_LISTENER_IDLE_DELAY] * 2)

    async def test_pull_with_events_only_yields(self) -> None:
        coord_mod = sys.modules["custom_components.2n_intercom.coordinator"]
        event = {"event": "KeyPressed", "params": {"key": "1"}}

        delays = await self._sleeps_for_pulls([[event], [event], []])

        self.assertEqual(delays, [0, 0, coord_mod.LOG_LISTENER_IDLE_DELAY])

    async def test_log_listener_loop_resubscribes_on_failure(self) -> None:
        module = self.coordinator_module
        for kind, elapsed, include in (
            ("timeout", 2.25, 8),
            ("transport", 7, 12),
            ("device_error", 0, 5),
            ("malformed", 28, 30),
            ("auth", 12, 17),
        ):
            with self.subTest(kind=kind):
                c, api = self._listener()
                clock = Mock(return_value=100)
                api.async_subscribe_log.side_effect = [1, 2]

                async def pull(sub_id, timeout):
                    if api.async_pull_log.await_count == 1:
                        clock.return_value = 110
                        return []
                    if sub_id == 1:
                        clock.return_value += elapsed
                        if kind == "auth":
                            raise module.TwoNAuthenticationError("untrusted response text")
                        raise module.TwoNLogPullError(kind)
                    api.async_unsubscribe_log.assert_awaited_once_with(1)
                    c._log_listener_stopped = True
                    return []

                api.async_pull_log.side_effect = pull
                sleep = AsyncMock()
                with (
                    patch.object(module, "time", types.SimpleNamespace(monotonic=clock)),
                    patch.object(module.asyncio, "sleep", sleep),
                    self.assertLogs(module._LOGGER, "DEBUG") as logs,
                ):
                    await c._async_log_listener_loop()
                events = list(c.subscribed_log_events)
                self.assertEqual(api.async_subscribe_log.await_args_list, [
                    call(events), call(events, include_seconds=include),
                ])
                self.assertEqual(api.async_pull_log.await_args_list, [
                    call(1, timeout=1), call(1, timeout=1), call(2, timeout=1),
                ])
                self.assertEqual(api.async_unsubscribe_log.await_args_list, [call(1), call(2)])
                self.assertEqual(sleep.await_args_list, [call(1), call(1)])
                self.assertEqual(c.log_resubscriptions, 1)
                self.assertEqual(c.last_log_failure_kind, kind)
                self.assertTrue(all(record.levelname == "DEBUG" for record in logs.records))
                self.assertNotIn("untrusted response text", "\n".join(logs.output))

    async def test_log_listener_loop_subscribe_exception(self) -> None:
        c, api = self._listener()
        api.async_subscribe_log.side_effect = [
            self.coordinator_module.TwoNAuthenticationError, None, 99,
        ]

        async def pull(sub_id, timeout):
            c._log_listener_stopped = True
            return []

        api.async_pull_log.side_effect = pull
        sleep = AsyncMock()
        with patch.object(asyncio, "sleep", sleep):
            await c._async_log_listener_loop()
        self.assertEqual(sleep.await_args_list, [call(5), call(10), call(1)])
        api.async_pull_log.assert_awaited_once_with(99, timeout=1)
        self.assertEqual(c.log_resubscriptions, 0)

    async def test_log_listener_falls_back_when_device_rejects_history(self) -> None:
        module = self.coordinator_module
        c, api = self._listener()
        api.async_subscribe_log.side_effect = [1, module.TwoNLogIncludeRejectedError, 2]

        async def pull(sub_id, timeout):
            if sub_id == 1:
                raise module.TwoNLogPullError("device_error")
            c._log_listener_stopped = True
            return []

        api.async_pull_log.side_effect = pull
        with (
            patch.object(module, "time", types.SimpleNamespace(monotonic=lambda: 100)),
            patch.object(asyncio, "sleep", AsyncMock()) as sleep,
        ):
            await c._async_log_listener_loop()
        events = list(c.subscribed_log_events)
        self.assertEqual(api.async_subscribe_log.await_args_list, [
            call(events), call(events, include_seconds=5), call(events),
        ])
        self.assertEqual(api.async_unsubscribe_log.await_args_list, [call(1), call(2)])
        self.assertEqual(c.log_resubscriptions, 1)
        sleep.assert_awaited_once_with(1)

    async def test_backoff_grows_across_open_subscriptions_and_resets_on_success(self) -> None:
        c, api = self._listener()
        module = self.coordinator_module
        active = set()

        async def subscribe(events, *, include_seconds=None):
            self.assertFalse(active)
            sub_id = api.async_subscribe_log.await_count
            active.add(sub_id)
            return sub_id

        async def unsubscribe(sub_id):
            active.remove(sub_id)

        async def pull(sub_id, timeout):
            self.assertEqual(active, {sub_id})
            if sub_id == 9:
                c._log_listener_stopped = True
                return []
            if sub_id == 8 and api.async_pull_log.await_count == 8:
                return []
            raise module.TwoNLogPullError("timeout")

        api.async_subscribe_log.side_effect = subscribe
        api.async_unsubscribe_log.side_effect = unsubscribe
        api.async_pull_log.side_effect = pull
        with patch.object(asyncio, "sleep", AsyncMock()) as sleep:
            await c._async_log_listener_loop()
        self.assertFalse(active)
        self.assertEqual(sleep.await_args_list, [call(t) for t in (5, 10, 20, 40, 60, 60, 1, 1)])
        self.assertEqual(c.log_resubscriptions, 8)

    async def test_stop_during_backoff_cleans_up_without_subscribing_again(self) -> None:
        c, api = self._listener()
        api.async_subscribe_log.side_effect = [1, 2]
        api.async_pull_log.side_effect = self.coordinator_module.TwoNLogPullError("timeout")
        waiting = asyncio.Event()

        async def sleep(delay):
            self.assertEqual(delay, 5)
            waiting.set()
            await asyncio.Future()

        with patch.object(asyncio, "sleep", sleep):
            await c.async_start_log_listener()
            try:
                await asyncio.wait_for(waiting.wait(), timeout=1)
            finally:
                await c.async_stop_log_listener()

        self.assertTrue(c._log_listener_stopped)
        self.assertIsNone(c._log_listener_task)
        self.assertIsNone(c._log_subscription_id)
        self.assertEqual(api.async_unsubscribe_log.await_args_list, [call(1), call(2)])
        self.assertEqual(api.async_subscribe_log.await_count, 2)

    async def test_log_stall_warns_once_during_retry_and_recovers_on_a_pull(self) -> None:
        module = self.coordinator_module
        c, api = self._listener()
        clock = Mock(return_value=100)
        api.async_subscribe_log.side_effect = [1, 2, 3]
        timers = []

        def capture_timer(delay, callback):
            timer = Mock()
            timers.append((delay, callback, timer))
            return timer

        async def pull(sub_id, timeout):
            if sub_id == 3:
                c._log_listener_stopped = True
                return []
            raise module.TwoNLogPullError("transport")

        async def sleep(delay):
            if delay == 5:
                clock.return_value = 161
                timers[-1][1]()
                clock.return_value = 221
                timers[-1][1]()

        api.async_pull_log.side_effect = pull
        loop = asyncio.get_running_loop()
        with (
            patch.object(module, "time", types.SimpleNamespace(monotonic=clock)),
            patch.object(loop, "call_later", side_effect=capture_timer),
            patch.object(asyncio, "sleep", sleep),
            self.assertLogs(module._LOGGER, "DEBUG") as logs,
        ):
            await c._async_log_listener_loop()

        self.assertEqual(timers[0][0], 60)
        timers[-1][2].cancel.assert_called_once()
        important = [record for record in logs.records if record.levelname != "DEBUG"]
        self.assertEqual([record.levelname for record in important], ["WARNING", "INFO"])
        self.assertIn("no successful pulls", important[0].getMessage())
        self.assertIn("recovered", important[1].getMessage())
        self.assertFalse(c._log_stall_warned)

    async def test_event_memory_is_bounded_and_uses_the_whole_key(self) -> None:
        c, _api = self._listener()
        event = {"id": 900, "utcTime": 100, "event": "CallStateChanged"}
        self.assertFalse(c._is_replayed_log_event(event))
        self.assertTrue(c._is_replayed_log_event(event.copy()))
        self.assertFalse(c._is_replayed_log_event({**event, "utcTime": 101}))
        self.assertFalse(c._is_replayed_log_event({**event, "event": "CallSessionStateChanged"}))
        limit = self.coordinator_module.LOG_EVENT_MEMORY
        for event_id in range(limit):
            self.assertFalse(c._is_replayed_log_event({**event, "id": event_id}))
        self.assertEqual(len(c._seen_log_events), limit)
        self.assertFalse(c._is_replayed_log_event(event))

    async def test_start_log_listener_noop_when_running(self) -> None:
        hass = types.SimpleNamespace(async_create_task=asyncio.create_task)
        api = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        c._log_listener_task = asyncio.create_task(asyncio.sleep(3600))

        await c.async_start_log_listener()
        # Should not replace the existing task
        self.assertIsNotNone(c._log_listener_task)

        c._log_listener_task.cancel()
        try:
            await c._log_listener_task
        except asyncio.CancelledError:
            pass

    async def test_stop_log_listener_handles_unsubscribe_failure(self) -> None:
        class FakeAPI:
            async def async_unsubscribe_log(self, sub_id):
                raise RuntimeError("unsubscribe failed")

        hass = types.SimpleNamespace(async_create_task=asyncio.create_task)
        api = FakeAPI()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        c._log_subscription_id = 123
        c._log_listener_task = asyncio.create_task(asyncio.sleep(3600))

        await c.async_stop_log_listener()
        # Should not raise; clears state despite failure
        self.assertIsNone(c._log_subscription_id)


class RefreshSecondaryCacheTests(unittest.IsolatedAsyncioTestCase):
    """Tests for _refresh_secondary_cache."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.coordinator_module = load_coordinator_module()

    async def test_missing_api_method_uses_cached(self) -> None:
        hass = types.SimpleNamespace()
        api = types.SimpleNamespace()  # no methods
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        c._phone_status = {"cached": True}

        result = await c._refresh_secondary_cache(
            "_phone_status", "async_get_phone_status", "phone status"
        )
        self.assertEqual(result, {"cached": True})

    async def test_missing_api_method_no_cache(self) -> None:
        hass = types.SimpleNamespace()
        api = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)

        result = await c._refresh_secondary_cache(
            "_phone_status", "async_get_phone_status", "phone status"
        )
        self.assertEqual(result, {})

    async def test_warning_log_level(self) -> None:
        class FakeAPI:
            async def async_get_switch_caps(self):
                raise RuntimeError("fail")

        hass = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, FakeAPI())
        c._switch_caps = {"cached": True}

        result = await c._refresh_secondary_cache(
            "_switch_caps", "async_get_switch_caps", "switch caps",
            log_level="warning",
        )
        self.assertEqual(result, {"cached": True})


class InitializeStaticCachesTests(unittest.IsolatedAsyncioTestCase):
    """Tests for async_initialize_static_caches."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.coordinator_module = load_coordinator_module()

    async def test_system_info_failure_sets_empty(self) -> None:
        class FakeAPI:
            async def async_get_system_info(self):
                raise RuntimeError("unreachable")

            async def async_get_switch_caps(self):
                return {}

            async def async_get_io_caps(self):
                return {}

        hass = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, FakeAPI())

        await c.async_initialize_static_caches()
        self.assertEqual(c._system_info, {})

    async def test_camera_transport_resolved(self) -> None:
        from dataclasses import dataclass

        @dataclass
        class FakeTransport:
            source: str = "internal"

        class FakeAPI:
            camera_transport_info = FakeTransport()

            async def async_get_system_info(self):
                return {"model": "2N"}

            async def async_get_switch_caps(self):
                return {}

            async def async_get_io_caps(self):
                return {}

            async def async_get_camera_transport_info(self, **kwargs):
                return FakeTransport(source=kwargs.get("camera_source", "internal"))

        hass = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, FakeAPI())

        await c.async_initialize_static_caches()
        self.assertIsNotNone(c._camera_transport_info)

    async def test_camera_transport_failure_fallback(self) -> None:
        from dataclasses import dataclass

        @dataclass
        class FakeTransport:
            source: str = "internal"

        class FakeAPI:
            camera_transport_info = FakeTransport()

            async def async_get_system_info(self):
                return {"model": "2N"}

            async def async_get_switch_caps(self):
                return {}

            async def async_get_io_caps(self):
                return {}

            async def async_get_camera_transport_info(self, **kwargs):
                raise RuntimeError("camera fail")

        hass = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, FakeAPI())

        await c.async_initialize_static_caches()
        self.assertEqual(c._camera_transport_info, FakeTransport())

    async def test_camera_transport_no_api_method(self) -> None:
        class FakeAPI:
            async def async_get_system_info(self):
                return {"model": "2N"}

            async def async_get_switch_caps(self):
                return {}

            async def async_get_io_caps(self):
                return {}

        hass = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, FakeAPI())

        await c.async_initialize_static_caches()
        self.assertIsNone(c._camera_transport_info)


class CameraTransportOverridesTests(unittest.TestCase):
    """Tests for _camera_transport_overrides."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.coordinator_module = load_coordinator_module()

    def test_defaults_when_no_config_entry(self) -> None:
        hass = types.SimpleNamespace()
        api = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        c.config_entry = None

        overrides = c._camera_transport_overrides()
        self.assertIn("requested_mode", overrides)

    def test_reads_options_from_config_entry(self) -> None:
        hass = types.SimpleNamespace()
        api = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        c.config_entry = types.SimpleNamespace(
            options={
                "live_view_mode": "mjpeg",
                "mjpeg_width": 640,
                "mjpeg_height": 480,
                "mjpeg_fps": 5,
                "camera_source": "external",
            }
        )

        overrides = c._camera_transport_overrides()
        self.assertEqual(overrides["requested_mode"], "mjpeg")
        self.assertEqual(overrides["mjpeg_width"], 640)
        self.assertEqual(overrides["mjpeg_height"], 480)
        self.assertEqual(overrides["mjpeg_fps"], 5)
        self.assertEqual(overrides["camera_source"], "external")

    def test_ignores_invalid_types(self) -> None:
        hass = types.SimpleNamespace()
        api = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        c.config_entry = types.SimpleNamespace(
            options={
                "live_view_mode": "",
                "mjpeg_width": "bad",
                "mjpeg_height": -1,
                "mjpeg_fps": 0,
                "camera_source": "invalid_source",
            }
        )

        overrides = c._camera_transport_overrides()
        # All invalid → only defaults
        self.assertNotIn("mjpeg_width", overrides)
        self.assertNotIn("mjpeg_height", overrides)
        self.assertNotIn("mjpeg_fps", overrides)
        self.assertNotIn("camera_source", overrides)


class AsyncUpdateDataErrorTests(unittest.IsolatedAsyncioTestCase):
    """Tests for _async_update_data error handling paths."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.coordinator_module = load_coordinator_module()
        cls.UpdateFailed = sys.modules[
            "homeassistant.helpers.update_coordinator"
        ].UpdateFailed
        cls.ConfigEntryNotReady = sys.modules[
            "homeassistant.exceptions"
        ].ConfigEntryNotReady

    def _base_api(self):
        """Return an API with all secondary methods."""

        class FullAPI:
            reset_session_calls = 0

            async def async_get_system_info(self):
                return {"model": "2N"}

            async def async_get_call_status(self):
                return {"state": "idle", "sessions": []}

            async def async_get_phone_status(self):
                return {}

            async def async_get_switch_caps(self):
                return {}

            async def async_get_switch_status(self):
                return {}

            async def async_get_io_caps(self):
                return {}

            async def async_get_io_status(self):
                return {}

            async def async_reset_session(self):
                FullAPI.reset_session_calls += 1

        return FullAPI()

    async def test_insecure_auth_repair_lifecycle_and_three_strike_reauth(self) -> None:
        api = self._base_api()
        refusal = self.coordinator_module.TwoNInsecureAuthRefusedError("Basic refused")
        api.async_get_call_status = AsyncMock(side_effect=refusal)
        entry = types.SimpleNamespace(entry_id="entry-1", title="Front door", options={})
        hass = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(
            hass, api, config_entry=entry
        )
        key = ("2n_intercom", "basic_auth_refused_entry-1")
        for attempt in range(self.coordinator_module.NUM_AUTH_ERRORS):
            expected = (
                self.UpdateFailed if attempt < self.coordinator_module.NUM_AUTH_ERRORS - 1
                else self.coordinator_module.ConfigEntryAuthFailed
            )
            with self.assertRaises(expected):
                await c._async_update_data()
            self.assertEqual(set(hass._test_issues), {key})
            self.assertEqual(hass._test_issues[key], {
                "is_fixable": False,
                "severity": "warning",
                "translation_key": "basic_auth_refused",
                "translation_placeholders": {"name": "Front door"},
            })
        self.assertEqual(c._auth_error_count, self.coordinator_module.NUM_AUTH_ERRORS)

        api.async_get_call_status = AsyncMock(return_value={"state": "idle"})
        await c._async_update_data()
        self.assertEqual(hass._test_issues, {})
        self.assertEqual(c._auth_error_count, 0)

        api.async_get_call_status = AsyncMock(side_effect=refusal)
        with self.assertRaises(self.UpdateFailed):
            await c._async_update_data()
        self.assertEqual(set(hass._test_issues), {key})

    async def test_secondary_basic_refusal_is_not_hidden_by_cached_data(self) -> None:
        api = self._base_api()
        api.async_get_switch_status = AsyncMock(
            side_effect=self.coordinator_module.TwoNInsecureAuthRefusedError("refused")
        )
        hass = types.SimpleNamespace()
        entry = types.SimpleNamespace(entry_id="entry-1", title="Front door", options={})
        c = self.coordinator_module.TwoNIntercomCoordinator(
            hass, api, config_entry=entry
        )
        with self.assertRaises(self.UpdateFailed):
            await c._async_update_data()
        self.assertIn(("2n_intercom", "basic_auth_refused_entry-1"), hass._test_issues)
        self.assertEqual(c._auth_error_count, 1)

    async def test_bad_credentials_do_not_create_insecure_auth_repair(self) -> None:
        api = self._base_api()
        api.async_get_call_status = AsyncMock(
            side_effect=self.coordinator_module.TwoNAuthenticationError("bad credentials")
        )
        hass = types.SimpleNamespace()
        entry = types.SimpleNamespace(entry_id="entry-1", title="Front door", options={})
        c = self.coordinator_module.TwoNIntercomCoordinator(
            hass, api, config_entry=entry
        )
        with self.assertRaises(self.UpdateFailed):
            await c._async_update_data()
        self.assertEqual(getattr(hass, "_test_issues", {}), {})

    async def test_single_auth_error_raises_update_failed(self) -> None:
        """A single transient 401 must NOT trip the reauth flow.

        It must also reset the HTTP session so the next poll rebuilds the
        DigestAuthMiddleware from scratch (deterministic recovery from a
        stale nonce, rather than relying on the middleware to renegotiate).
        """
        api_module = sys.modules["custom_components.2n_intercom.api"]
        api = self._base_api()
        api.async_get_call_status = lambda self=None: (_ for _ in ()).throw(
            api_module.TwoNAuthenticationError("bad creds")
        )

        hass = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)

        with self.assertRaises(self.UpdateFailed) as ctx:
            await c._async_update_data()
        self.assertIn("Authentication error", str(ctx.exception))
        self.assertEqual(c._auth_error_count, 1)
        self.assertEqual(type(api).reset_session_calls, 1)

    async def test_consecutive_auth_errors_raise_config_entry_auth_failed(self) -> None:
        """After NUM_AUTH_ERRORS consecutive 401s, the reauth flow triggers."""
        api_module = sys.modules["custom_components.2n_intercom.api"]
        attempts = []

        @asynccontextmanager
        async def request(method, url, **kwargs):
            attempts.append((method, url, kwargs))
            yield types.SimpleNamespace(
                status=401, headers={"WWW-Authenticate": "Digest realm=device"},
            )

        http_api = api_module.TwoNIntercomAPI(
            "intercom.local", "test-user", "test-password",
            session=types.SimpleNamespace(closed=False, request=request),
        )
        api = self._base_api()
        api.async_get_call_status = http_api.async_get_call_status

        hass = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)

        threshold = self.coordinator_module.NUM_AUTH_ERRORS
        for refresh in range(1, threshold):
            with self.assertRaises(self.UpdateFailed):
                await c._async_update_data()
            self.assertEqual(len(attempts), 2 * refresh)

        with self.assertRaises(self.coordinator_module.ConfigEntryAuthFailed) as ctx:
            await c._async_update_data()
        self.assertIn("Authentication failed", str(ctx.exception))
        self.assertEqual(c._auth_error_count, threshold)
        self.assertEqual(len(attempts), 2 * threshold)

    async def test_auth_error_count_resets_on_success(self) -> None:
        """A successful poll between auth errors resets the counter."""
        api_module = sys.modules["custom_components.2n_intercom.api"]
        api = self._base_api()

        fail = True

        async def maybe_fail_call():
            if fail:
                raise api_module.TwoNAuthenticationError("bad creds")
            return {"state": "idle", "sessions": []}

        api.async_get_call_status = maybe_fail_call

        hass = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)

        with self.assertRaises(self.UpdateFailed):
            await c._async_update_data()
        self.assertEqual(c._auth_error_count, 1)

        fail = False
        await c._async_update_data()
        self.assertEqual(c._auth_error_count, 0)

        fail = True
        with self.assertRaises(self.UpdateFailed):
            await c._async_update_data()
        self.assertEqual(c._auth_error_count, 1)

    async def test_first_refresh_retries_transient_auth_errors(self) -> None:
        api_module = sys.modules["custom_components.2n_intercom.api"]
        api = self._base_api()
        attempts = 0

        async def call_status():
            nonlocal attempts
            attempts += 1
            if attempts < self.coordinator_module.NUM_AUTH_ERRORS:
                raise api_module.TwoNAuthenticationError("stale nonce")
            return {"state": "idle", "sessions": []}

        api.async_get_call_status = call_status
        c = self.coordinator_module.TwoNIntercomCoordinator(types.SimpleNamespace(), api)

        await c.async_config_entry_first_refresh()

        self.assertEqual(attempts, self.coordinator_module.NUM_AUTH_ERRORS)
        self.assertEqual(type(api).reset_session_calls, attempts - 1)
        self.assertEqual(c._auth_error_count, 0)
        self.assertEqual(c.data.call_status["state"], "idle")

    async def test_first_refresh_persistent_auth_failure_triggers_reauth(self) -> None:
        api_module = sys.modules["custom_components.2n_intercom.api"]
        api = self._base_api()

        async def call_status():
            raise api_module.TwoNAuthenticationError("bad credentials")

        api.async_get_call_status = call_status
        c = self.coordinator_module.TwoNIntercomCoordinator(types.SimpleNamespace(), api)

        with self.assertRaises(self.coordinator_module.ConfigEntryAuthFailed):
            await c.async_config_entry_first_refresh()

        self.assertEqual(c._auth_error_count, self.coordinator_module.NUM_AUTH_ERRORS)
        self.assertEqual(type(api).reset_session_calls, c._auth_error_count)
        self.assertIsNone(c.data)

    async def test_first_refresh_does_not_retry_non_auth_errors(self) -> None:
        api_module = sys.modules["custom_components.2n_intercom.api"]
        for initial_auth_failure in (False, True):
            with self.subTest(initial_auth_failure=initial_auth_failure):
                api = self._base_api()
                attempts = 0

                async def call_status():
                    nonlocal attempts
                    attempts += 1
                    if initial_auth_failure and attempts == 1:
                        raise api_module.TwoNAuthenticationError("stale nonce")
                    raise api_module.TwoNConnectionError("offline")

                api.async_get_call_status = call_status
                c = self.coordinator_module.TwoNIntercomCoordinator(
                    types.SimpleNamespace(), api
                )

                with self.assertRaises(self.ConfigEntryNotReady):
                    await c.async_config_entry_first_refresh()

                self.assertEqual(attempts, 2 if initial_auth_failure else 1)

    async def test_session_reset_failure_is_not_silenced(self) -> None:
        api_module = sys.modules["custom_components.2n_intercom.api"]
        api = self._base_api()

        async def call_status():
            raise api_module.TwoNAuthenticationError("stale nonce")

        async def reset_session():
            raise RuntimeError("session cleanup failed")

        api.async_get_call_status = call_status
        api.async_reset_session = reset_session
        c = self.coordinator_module.TwoNIntercomCoordinator(types.SimpleNamespace(), api)

        with self.assertRaisesRegex(RuntimeError, "session cleanup failed"):
            await c._async_update_data()

    async def test_connection_error_raises_update_failed(self) -> None:
        api_module = sys.modules["custom_components.2n_intercom.api"]
        api = self._base_api()

        async def fail_call():
            raise api_module.TwoNConnectionError("timeout")

        api.async_get_call_status = fail_call

        hass = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)

        with self.assertRaises(self.UpdateFailed):
            await c._async_update_data()
        self.assertEqual(c._retry_count, 1)

    async def test_max_retries_raises_config_entry_not_ready(self) -> None:
        api_module = sys.modules["custom_components.2n_intercom.api"]
        api = self._base_api()

        async def fail_call():
            raise api_module.TwoNConnectionError("timeout")

        api.async_get_call_status = fail_call

        hass = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        c._retry_count = self.coordinator_module.MAX_RETRIES  # already at max

        with self.assertRaises(self.ConfigEntryNotReady):
            await c._async_update_data()

    async def test_generic_error_raises_update_failed(self) -> None:
        api = self._base_api()

        async def fail_call():
            raise ValueError("unexpected")

        api.async_get_call_status = fail_call

        hass = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)

        with self.assertRaises(self.UpdateFailed):
            await c._async_update_data()

    async def test_system_info_fallback_in_update_data(self) -> None:
        api = self._base_api()

        async def fail_info():
            raise RuntimeError("info fail")

        api.async_get_system_info = fail_info

        hass = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        # _system_info is None → triggers fallback
        data = await c._async_update_data()
        self.assertEqual(c._system_info, {})

    async def test_poll_captures_baseline_state(self) -> None:
        """Polling captures session id, peer, and call state baseline."""
        api = self._base_api()

        async def ringing_call():
            return {
                "state": "ringing",
                "sessions": [
                    {"session": "s1", "state": "ringing",
                     "calls": [{"peer": "sip:100@x"}]}
                ],
            }

        api.async_get_call_status = ringing_call

        hass = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)

        data = await c._async_update_data()
        c.data = data

        # Polling captures baseline state but does NOT do ring detection
        self.assertEqual(c._active_session_id, "s1")
        self.assertEqual(c._last_called_peer, "100")
        self.assertEqual(c._last_call_state_value, "ringing")
        self.assertFalse(c._ring_detected)  # ring detection is event-only

    async def test_poll_does_not_set_ring_detected(self) -> None:
        """Polling never sets _ring_detected; that's event-driven only."""
        call_count = 0
        api = self._base_api()

        async def changing_call():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return {
                    "state": "ringing",
                    "sessions": [
                        {"session": "s1", "state": "ringing",
                         "calls": [{"peer": "100"}]}
                    ],
                }
            return {"state": "idle", "sessions": []}

        api.async_get_call_status = changing_call

        hass = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)

        data1 = await c._async_update_data()
        c.data = data1
        # Polling does not trigger ring detection
        self.assertFalse(c._ring_detected)
        self.assertEqual(c._last_call_state_value, "ringing")
        self.assertEqual(c.ring_count, 0)

        data2 = await c._async_update_data()
        c.data = data2
        self.assertFalse(c._ring_detected)
        self.assertEqual(c._last_call_state_value, "idle")
        self.assertEqual(c.ring_count, 0)


class TelephonyCompatibilityTests(unittest.IsolatedAsyncioTestCase):
    """Exercise real API error parsing on models without phone/call features."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.coordinator_module = load_coordinator_module()
        cls.api_module = sys.modules["custom_components.2n_intercom.api"]

    def _make(self, overrides=None):
        payloads = {
            "/api/system/info": {"success": True, "result": {"model": "2N"}},
            "/api/phone/status": {
                "success": False,
                "error": {"code": 1, "description": "function is not supported"},
            },
            "/api/call/status": {
                "success": False,
                "error": {"code": 1, "description": "function is not supported"},
            },
            "/api/switch/caps": {
                "success": True,
                "result": {"switches": [{"switch": 1, "enabled": True}]},
            },
            "/api/switch/status": {
                "success": True,
                "result": {"switches": [{"switch": 1, "active": True}]},
            },
            "/api/io/caps": {
                "success": True,
                "result": {"ports": [{"port": "input1", "type": "input"}]},
            },
            "/api/io/status": {
                "success": True,
                "result": {"ports": [{"port": "input1", "state": 1}]},
            },
        }
        payloads.update(overrides or {})
        api = self.api_module.TwoNIntercomAPI(
            "example.invalid", "test-user", "test-password"
        )
        requests = []

        @asynccontextmanager
        async def request(method, path, **kwargs):
            requests.append(path)
            payload = payloads[path]
            if isinstance(payload, Exception):
                raise payload
            yield types.SimpleNamespace(
                status=200,
                raise_for_status=lambda: None,
                json=AsyncMock(return_value=payload),
            )

        api._async_request = request
        coordinator = self.coordinator_module.TwoNIntercomCoordinator(
            types.SimpleNamespace(), api
        )
        return coordinator, api, payloads, requests

    async def test_no_telephony_refresh_reports_relays_and_io_and_stops_polling(self):
        coordinator, api, payloads, requests = self._make()
        self.assertIsNone(coordinator.telephony_supported)
        await coordinator.async_config_entry_first_refresh()
        for _poll in range(2):
            coordinator.data = await coordinator._async_update_data()
        data = coordinator.data
        self.assertTrue(data.available)
        self.assertIs(coordinator.telephony_supported, False)
        for attribute, path in (
            ("switch_caps", "/api/switch/caps"),
            ("switch_status", "/api/switch/status"),
            ("io_caps", "/api/io/caps"),
            ("io_status", "/api/io/status"),
        ):
            self.assertEqual(getattr(data, attribute), payloads[path]["result"])
            self.assertEqual(getattr(coordinator, attribute), payloads[path]["result"])
        self.assertEqual(data.phone_status, {})
        self.assertEqual(data.call_status, {})
        self.assertEqual(requests.count("/api/phone/status"), 1)
        self.assertEqual(requests.count("/api/call/status"), 1)
        self.assertEqual(requests.count("/api/switch/status"), 3)
        self.assertEqual(requests.count("/api/io/status"), 3)

        # Capability knowledge is in memory only: a fresh client probes again.
        reloaded, _api, _payloads, reload_requests = self._make()
        self.assertIsNone(reloaded.telephony_supported)
        await reloaded._async_update_data()
        self.assertEqual(reload_requests.count("/api/phone/status"), 1)
        self.assertEqual(reload_requests.count("/api/call/status"), 1)

    async def test_optional_system_caps_refusal_does_not_block_setup(self):
        coordinator, api, _payloads, requests = self._make({
            "/api/system/caps": {
                "success": False,
                "error": {"code": 7, "description": "invalid connection type"},
            },
        })
        api.async_get_camera_transport_info = AsyncMock(
            return_value=api.camera_transport_info
        )
        await coordinator.async_initialize_static_caches()
        await coordinator.async_config_entry_first_refresh()
        self.assertEqual(coordinator.system_caps, {})
        self.assertTrue(coordinator.data.available)
        self.assertIs(coordinator.telephony_supported, False)
        self.assertEqual(requests.count("/api/system/caps"), 1)

    async def test_telephony_device_keeps_phone_and_call_status_polling(self):
        coordinator, _api, payloads, requests = self._make({
            "/api/phone/status": {
                "success": True,
                "result": {"accounts": [{"registrationEnabled": True, "registered": True}]},
            },
            "/api/call/status": {
                "success": True, "result": {"state": "idle", "sessions": []},
            },
        })
        for _poll in range(2):
            coordinator.data = await coordinator._async_update_data()
        self.assertIs(coordinator.telephony_supported, True)
        self.assertEqual(
            coordinator.phone_status, payloads["/api/phone/status"]["result"]
        )
        self.assertEqual(
            coordinator.data.call_status, payloads["/api/call/status"]["result"]
        )
        self.assertEqual(requests.count("/api/phone/status"), 2)
        self.assertEqual(requests.count("/api/call/status"), 2)

    async def test_no_telephony_requires_a_successful_switch_or_io_call(self):
        paths = (
            "/api/switch/caps", "/api/switch/status",
            "/api/io/caps", "/api/io/status",
        )
        for failure in (
            {"success": False, "error": {"code": 10, "description": "refused"}},
            self.api_module.TwoNConnectionError("offline"),
            {"success": False},
        ):
            with self.subTest(failure=failure):
                coordinator, _api, _payloads, _requests = self._make(
                    {path: failure for path in paths}
                )
                with self.assertRaisesRegex(
                    self.coordinator_module.UpdateFailed,
                    "Device refused every essential API call",
                ):
                    await coordinator._async_update_data()

    async def test_any_switch_or_io_success_is_sufficient_even_with_empty_result(self):
        paths = (
            "/api/switch/caps", "/api/switch/status",
            "/api/io/caps", "/api/io/status",
        )
        for successful_path in paths:
            with self.subTest(successful_path=successful_path):
                overrides = {
                    path: {
                        "success": False,
                        "error": {"code": 10, "description": "refused"},
                    }
                    for path in paths
                }
                overrides[successful_path] = {"success": True, "result": {}}
                coordinator, _api, _payloads, _requests = self._make(overrides)
                self.assertTrue((await coordinator._async_update_data()).available)

    async def test_cached_success_does_not_prove_connection_on_later_poll(self):
        coordinator, api, payloads, requests = self._make()
        coordinator.data = await coordinator._async_update_data()
        for path in (
            "/api/switch/caps", "/api/switch/status",
            "/api/io/caps", "/api/io/status",
        ):
            payloads[path] = self.api_module.TwoNConnectionError("offline")
        with self.assertRaisesRegex(
            self.coordinator_module.UpdateFailed,
            "Device refused every essential API call",
        ):
            await coordinator._async_update_data()
        self.assertTrue(coordinator.switch_caps)
        self.assertTrue(coordinator.io_caps)
        self.assertEqual(requests.count("/api/phone/status"), 1)
        self.assertEqual(requests.count("/api/call/status"), 1)
        payloads["/api/io/status"] = {"success": True, "result": {"ports": []}}
        self.assertTrue((await coordinator._async_update_data()).available)

    async def test_other_essential_refusals_still_fail_even_when_relays_work(self):
        for phone_code, call_code in ((8, 10), (10, 8), (1, 8), (10, 1)):
            with self.subTest(phone_code=phone_code, call_code=call_code):
                coordinator, _api, _payloads, _requests = self._make({
                    path: {
                        "success": False,
                        "error": {"code": code, "description": "refused"},
                    }
                    for path, code in (
                        ("/api/phone/status", phone_code),
                        ("/api/call/status", call_code),
                    )
                })
                with self.assertRaises(self.coordinator_module.UpdateFailed) as ctx:
                    await coordinator._async_update_data()
                message = str(ctx.exception)
                self.assertIn("Device refused every essential API call", message)
                for path, code in (
                    ("/api/phone/status", phone_code),
                    ("/api/call/status", call_code),
                ):
                    self.assertIn(f"{path}: code={code}", message)

    async def test_no_telephony_auth_failures_still_trigger_reauth(self):
        for initial_failure in (False, True):
            with self.subTest(initial_failure=initial_failure):
                coordinator, api, payloads, requests = self._make()
                api.async_reset_session = AsyncMock()
                if not initial_failure:
                    coordinator.data = await coordinator._async_update_data()
                for path in (
                    "/api/switch/caps", "/api/switch/status",
                    "/api/io/caps", "/api/io/status",
                ):
                    payloads[path] = self.api_module.TwoNAuthenticationError(
                        "invalid credentials"
                    )
                for attempt in range(self.coordinator_module.NUM_AUTH_ERRORS):
                    error_type = (
                        self.coordinator_module.UpdateFailed
                        if attempt < self.coordinator_module.NUM_AUTH_ERRORS - 1
                        else self.coordinator_module.ConfigEntryAuthFailed
                    )
                    with self.assertRaises(error_type):
                        await coordinator._async_update_data()
                    self.assertEqual(coordinator._auth_error_count, attempt + 1)
                self.assertEqual(
                    api.async_reset_session.await_count,
                    self.coordinator_module.NUM_AUTH_ERRORS,
                )
                self.assertEqual(requests.count("/api/phone/status"), 1)
                self.assertEqual(requests.count("/api/call/status"), 1)


class DeviceRefusalTests(unittest.IsolatedAsyncioTestCase):
    """A device that answers 2N error bodies must not look healthy (TASK-12)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.coordinator_module = load_coordinator_module()
        cls.UpdateFailed = sys.modules[
            "homeassistant.helpers.update_coordinator"
        ].UpdateFailed

    def _error(self, code: int, description: str = "refused"):
        return self.coordinator_module.TwoNDeviceError(
            code=code, description=description, param=None
        )

    def _make(self, device_errors: dict):
        """Coordinator over an API whose calls all answer empty (as refused ones do)."""
        api = types.SimpleNamespace(device_errors=device_errors)
        for method in (
            "async_get_system_info", "async_get_call_status",
            "async_get_phone_status", "async_get_switch_caps",
            "async_get_switch_status", "async_get_io_caps",
            "async_get_io_status", "async_reset_session",
        ):
            setattr(api, method, AsyncMock(return_value={}))
        entry = types.SimpleNamespace(entry_id="entry-1", title="Front door", options={})
        hass = types.SimpleNamespace()
        coordinator = self.coordinator_module.TwoNIntercomCoordinator(
            hass, api, config_entry=entry
        )
        return coordinator, api, hass

    async def test_refresh_fails_when_every_essential_call_is_refused(self) -> None:
        errors = {
            "/api/phone/status": self._error(7, "invalid connection type"),
            "/api/call/status": self._error(7, "invalid connection type"),
        }
        coordinator, _api, _hass = self._make(errors)

        with self.assertNoLogs(self.coordinator_module._LOGGER, level="WARNING"):
            with self.assertRaises(self.UpdateFailed) as raised:
                await coordinator._async_update_data()
        message = str(raised.exception)
        self.assertIn("/api/call/status", message)
        self.assertIn("code=7", message)
        self.assertIn("invalid connection type", message)

        # One essential call answering again is enough to report data.
        del errors["/api/call/status"]
        data = await coordinator._async_update_data()
        self.assertTrue(data.available)

    async def test_refused_optional_calls_alone_do_not_fail_the_refresh(self) -> None:
        coordinator, _api, _hass = self._make({
            "/api/switch/caps": self._error(10),
            "/api/switch/status": self._error(10),
            "/api/io/caps": self._error(1),
            "/api/system/caps": self._error(10),
        })
        data = await coordinator._async_update_data()
        self.assertTrue(data.available)

    async def test_privilege_refusal_opens_one_repair_issue_and_clears_it(self) -> None:
        cases = (
            ("switch", "/api/switch/status", "Switches - Monitoring"),
            ("io", "/api/io/status", "I/O - Monitoring"),
            ("camera", "/api/camera/snapshot", "Camera - Monitoring"),
            ("directory", "/api/dir/query", "System - Control"),
        )
        registry = sys.modules["homeassistant.helpers.issue_registry"]
        for code in (8, 9, 10):
            for feature, path, privilege in cases:
                with self.subTest(code=code, feature=feature):
                    errors = {path: self._error(code, "insufficient privileges")}
                    coordinator, _api, hass = self._make(errors)
                    key = ("2n_intercom", f"api_privilege_missing_entry-1_{feature}")

                    with patch.object(
                        registry, "async_create_issue",
                        wraps=registry.async_create_issue,
                    ) as create:
                        for _poll in range(3):
                            await coordinator._async_update_data()
                    self.assertEqual(create.call_count, 1)
                    self.assertEqual(hass._test_issues, {key: {
                        "is_fixable": False,
                        "severity": "warning",
                        "translation_key": "api_privilege_missing",
                        "translation_placeholders": {
                            "name": "Front door",
                            "privilege": privilege,
                            "error": f"code={code} description='insufficient privileges'",
                        },
                    }})

                    errors.clear()  # the call succeeded
                    await coordinator._async_update_data()
                    self.assertEqual(hass._test_issues, {})

    async def test_two_refused_paths_of_one_feature_share_one_issue(self) -> None:
        coordinator, _api, hass = self._make({
            "/api/switch/caps": self._error(10),
            "/api/switch/status": self._error(10),
        })
        await coordinator._async_update_data()
        self.assertEqual(
            set(hass._test_issues),
            {("2n_intercom", "api_privilege_missing_entry-1_switch")},
        )

    async def test_not_supported_feature_is_switched_off_without_issue(self) -> None:
        """Code 1 on io stops io polling only: no Repair issue, no warning."""
        coordinator, api, hass = self._make({"/api/io/caps": self._error(1)})

        with self.assertNoLogs(self.coordinator_module._LOGGER, level="WARNING"):
            for _poll in range(2):
                data = await coordinator._async_update_data()

        api.async_get_io_caps.assert_not_awaited()
        api.async_get_io_status.assert_not_awaited()
        self.assertEqual(api.async_get_switch_status.await_count, 2)
        self.assertEqual(api.async_get_phone_status.await_count, 2)
        self.assertEqual(data.io_status, {})
        self.assertTrue(data.available)
        self.assertEqual(getattr(hass, "_test_issues", {}), {})

    async def test_api_without_refusal_tracking_behaves_as_before(self) -> None:
        coordinator, api, hass = self._make({})
        del api.device_errors
        data = await coordinator._async_update_data()
        self.assertTrue(data.available)
        self.assertEqual(getattr(hass, "_test_issues", {}), {})


class PropertyTests(unittest.IsolatedAsyncioTestCase):
    """Tests for coordinator properties."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.coordinator_module = load_coordinator_module()

    def test_ring_active_false_when_no_data(self) -> None:
        hass = types.SimpleNamespace()
        api = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        self.assertFalse(c.ring_active)

    def test_ring_active_false_when_not_detected(self) -> None:
        from datetime import datetime, timedelta

        hass = types.SimpleNamespace()
        api = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        c.data = self.coordinator_module.TwoNIntercomData(
            call_status={}, last_ring_time=None, caller_info=None,
            active_session_id=None, available=True, phone_status={},
            switch_caps={}, switch_status={}, io_caps={}, io_status={},
        )
        c._ring_detected = False
        self.assertFalse(c.ring_active)

    def test_ring_active_false_when_pulse_expired(self) -> None:
        from datetime import datetime, timedelta, timezone

        hass = types.SimpleNamespace()
        api = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        c.data = self.coordinator_module.TwoNIntercomData(
            call_status={}, last_ring_time=None, caller_info=None,
            active_session_id=None, available=True, phone_status={},
            switch_caps={}, switch_status={}, io_caps={}, io_status={},
        )
        c._ring_detected = True
        c._ring_pulse_until = datetime.now(timezone.utc) - timedelta(seconds=10)
        self.assertFalse(c.ring_active)

    def test_ring_active_true_within_pulse(self) -> None:
        from datetime import datetime, timedelta, timezone

        hass = types.SimpleNamespace()
        api = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        c.data = self.coordinator_module.TwoNIntercomData(
            call_status={}, last_ring_time=None, caller_info=None,
            active_session_id=None, available=True, phone_status={},
            switch_caps={}, switch_status={}, io_caps={}, io_status={},
        )
        c._ring_detected = True
        c._ring_pulse_until = datetime.now(timezone.utc) + timedelta(seconds=10)
        self.assertTrue(c.ring_active)

    def test_ring_active_false_when_pulse_none(self) -> None:
        hass = types.SimpleNamespace()
        api = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        c.data = self.coordinator_module.TwoNIntercomData(
            call_status={}, last_ring_time=None, caller_info=None,
            active_session_id=None, available=True, phone_status={},
            switch_caps={}, switch_status={}, io_caps={}, io_status={},
        )
        c._ring_detected = True
        c._ring_pulse_until = None
        self.assertFalse(c.ring_active)

    def test_last_ring_time(self) -> None:
        from datetime import datetime

        hass = types.SimpleNamespace()
        api = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        self.assertIsNone(c.last_ring_time)
        c._last_ring_time = datetime(2026, 1, 1)
        self.assertEqual(c.last_ring_time, datetime(2026, 1, 1))

    def test_caller_info_with_data(self) -> None:
        hass = types.SimpleNamespace()
        api = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        c.data = self.coordinator_module.TwoNIntercomData(
            call_status={}, last_ring_time=None,
            caller_info={"name": "John"},
            active_session_id=None, available=True, phone_status={},
            switch_caps={}, switch_status={}, io_caps={}, io_status={},
        )
        self.assertEqual(c.caller_info, {"name": "John"})

    def test_caller_info_empty(self) -> None:
        hass = types.SimpleNamespace()
        api = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        self.assertEqual(c.caller_info, {})

    def test_system_info_property(self) -> None:
        hass = types.SimpleNamespace()
        api = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        self.assertEqual(c.system_info, {})
        c._system_info = {"model": "Verso"}
        self.assertEqual(c.system_info, {"model": "Verso"})

    def test_camera_transport_info_from_cache(self) -> None:
        from dataclasses import dataclass

        @dataclass
        class FakeTransport:
            source: str = "internal"

        hass = types.SimpleNamespace()
        api = types.SimpleNamespace(camera_transport_info=FakeTransport())
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        c._camera_transport_info = FakeTransport(source="external")
        self.assertEqual(c.camera_transport_info.source, "external")

    def test_camera_transport_info_from_api(self) -> None:
        from dataclasses import dataclass

        @dataclass
        class FakeTransport:
            source: str = "internal"

        hass = types.SimpleNamespace()
        api = types.SimpleNamespace(camera_transport_info=FakeTransport())
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        self.assertEqual(c.camera_transport_info.source, "internal")


class DeviceInfoTests(unittest.TestCase):
    """Tests for get_device_info."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.coordinator_module = load_coordinator_module()

    def test_basic_device_info(self) -> None:
        hass = types.SimpleNamespace()
        api = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        c._system_info = {"variant": "IP Verso", "swVersion": "2.50"}

        info = c.get_device_info("e1", "Front Door")
        self.assertEqual(info["name"], "Front Door")
        self.assertEqual(info["model"], "IP Verso")
        self.assertEqual(info["sw_version"], "2.50")
        self.assertEqual(info["manufacturer"], "2N")

    def test_device_info_with_serial_hw_mac(self) -> None:
        hass = types.SimpleNamespace()
        api = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        c._system_info = {
            "variant": "IP Verso",
            "swVersion": "2.50",
            "serialNumber": "SN123",
            "hwVersion": "HW1.0",
            "macAddr": "AA:BB:CC:DD:EE:FF",
        }

        info = c.get_device_info("e1", "Door")
        self.assertEqual(info["serial_number"], "SN123")
        self.assertEqual(info["hw_version"], "HW1.0")
        self.assertIn(("mac", "AA:BB:CC:DD:EE:FF"), info["connections"])

    def test_device_info_falls_back_to_deviceName(self) -> None:
        hass = types.SimpleNamespace()
        api = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        c._system_info = {"deviceName": "2N Intercom"}

        info = c.get_device_info("e1", "Door")
        self.assertEqual(info["model"], "2N Intercom")

    def test_device_info_defaults(self) -> None:
        hass = types.SimpleNamespace()
        api = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        c._system_info = {}

        info = c.get_device_info("e1", "Door")
        self.assertEqual(info["model"], "IP Intercom")
        self.assertEqual(info["sw_version"], "1.0.0")
        self.assertNotIn("serial_number", info)
        self.assertNotIn("hw_version", info)
        self.assertNotIn("connections", info)

    def test_device_info_constructs_all_fields_once_for_both_ha_shapes(self) -> None:
        registry = sys.modules["homeassistant.helpers.device_registry"]
        entry = types.SimpleNamespace(data={
            "host": "example.invalid", "protocol": "https", "port": 8443,
        })
        base_fields = {
            "identifiers": {("2n_intercom", "e1")},
            "name": "Door",
            "manufacturer": "2N",
            "model": "IP Intercom",
            "sw_version": "1.0.0",
        }
        cases = (
            (None, {}, {}),
            (entry, {
                "variant": "IP Verso", "swVersion": "2.50",
                "serialNumber": "SN123", "hwVersion": "HW1.0",
                "macAddr": "AA:BB:CC:DD:EE:FF",
            }, {
                "model": "IP Verso", "sw_version": "2.50",
                "configuration_url": "https://example.invalid:8443/",
                "serial_number": "SN123", "hw_version": "HW1.0",
                "connections": {("mac", "AA:BB:CC:DD:EE:FF")},
            }),
            (None, {
                "serialNumber": "", "hwVersion": None, "macAddr": "",
            }, {}),
        )
        for device_info_type in (dict, _DataclassDeviceInfo):
            for config_entry, system_info, extra_fields in cases:
                with self.subTest(
                    shape=device_info_type.__name__, system_info=system_info
                ), patch.object(
                    registry, "DeviceInfo", wraps=device_info_type
                ) as constructor:
                    c = self.coordinator_module.TwoNIntercomCoordinator(
                        types.SimpleNamespace(), types.SimpleNamespace(),
                        config_entry=config_entry,
                    )
                    c._system_info = system_info
                    info = c.get_device_info("e1", "Door")
                    expected_fields = {**base_fields, **extra_fields}
                    constructor.assert_called_once_with(**expected_fields)
                    if device_info_type is dict:
                        self.assertEqual(info, expected_fields)
                    else:
                        for field, value in expected_fields.items():
                            self.assertEqual(getattr(info, field), value)
                        for field in (
                            "configuration_url", "serial_number", "hw_version", "connections"
                        ):
                            if field not in expected_fields:
                                self.assertIs(getattr(info, field), _UNDEFINED)


class TriggerRelayTests(unittest.IsolatedAsyncioTestCase):
    """Tests for async_trigger_relay."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.coordinator_module = load_coordinator_module()

    async def test_trigger_success(self) -> None:
        class FakeAPI:
            async def async_switch_control(self, relay, action, duration):
                return True

        hass = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, FakeAPI())
        result = await c.async_trigger_relay(1, 2000)
        self.assertTrue(result)

    async def test_trigger_failure(self) -> None:
        class FakeAPI:
            async def async_switch_control(self, relay, action, duration):
                return False

        hass = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, FakeAPI())
        result = await c.async_trigger_relay(1)
        self.assertFalse(result)

    async def test_trigger_exception(self) -> None:
        class FakeAPI:
            async def async_switch_control(self, relay, action, duration):
                raise RuntimeError("relay error")

        hass = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, FakeAPI())
        result = await c.async_trigger_relay(1)
        self.assertFalse(result)


class SnapshotTests(unittest.IsolatedAsyncioTestCase):
    """Tests for async_get_snapshot."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.coordinator_module = load_coordinator_module()

    async def test_snapshot_returns_bytes(self) -> None:
        class FakeAPI:
            async def async_get_snapshot(self, width=None, height=None, source=None):
                return b"\xff\xd8\xff"

        hass = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, FakeAPI())
        result = await c.async_get_snapshot(640, 480)
        self.assertEqual(result, b"\xff\xd8\xff")

    async def test_snapshot_cache(self) -> None:
        call_count = 0

        class FakeAPI:
            async def async_get_snapshot(self, width=None, height=None, source=None):
                nonlocal call_count
                call_count += 1
                return b"\xff\xd8\xff"

        hass = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, FakeAPI())

        r1 = await c.async_get_snapshot(640, 480)
        r2 = await c.async_get_snapshot(640, 480)
        self.assertEqual(call_count, 1)  # second hit cache
        self.assertEqual(r1, r2)

    async def test_snapshot_cache_miss_on_different_size(self) -> None:
        call_count = 0

        class FakeAPI:
            async def async_get_snapshot(self, width=None, height=None, source=None):
                nonlocal call_count
                call_count += 1
                return b"\xff\xd8\xff"

        hass = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, FakeAPI())

        await c.async_get_snapshot(640, 480)
        await c.async_get_snapshot(320, 240)
        self.assertEqual(call_count, 2)

    async def test_snapshot_returns_none_on_error(self) -> None:
        class FakeAPI:
            async def async_get_snapshot(self, width=None, height=None, source=None):
                raise RuntimeError("camera error")

        hass = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, FakeAPI())
        result = await c.async_get_snapshot()
        self.assertIsNone(result)

    async def test_snapshot_returns_none_when_empty(self) -> None:
        class FakeAPI:
            async def async_get_snapshot(self, width=None, height=None, source=None):
                return None

        hass = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, FakeAPI())
        result = await c.async_get_snapshot()
        self.assertIsNone(result)

    async def test_snapshot_passes_camera_source(self) -> None:
        from dataclasses import dataclass

        @dataclass
        class FakeTransport:
            source: str = "external"

        captured = {}

        class FakeAPI:
            async def async_get_snapshot(self, width=None, height=None, source=None):
                captured["source"] = source
                return b"\xff"

        hass = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, FakeAPI())
        c._camera_transport_info = FakeTransport(source="external")

        await c.async_get_snapshot()
        self.assertEqual(captured["source"], "external")


class IoOutputControlTests(unittest.IsolatedAsyncioTestCase):
    """IO writes refresh only after success, without optimistic state."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.coordinator_module = load_coordinator_module()

    async def test_control_refreshes_only_after_success(self) -> None:
        for success in (True, False):
            for on in (True, False):
                with self.subTest(success=success, on=on):
                    api = types.SimpleNamespace(
                        async_io_control=AsyncMock(return_value=success),
                    )
                    coordinator = self.coordinator_module.TwoNIntercomCoordinator(
                        types.SimpleNamespace(), api
                    )
                    coordinator._io_status = {
                        "ports": [{"port": "modul1.relay1", "state": 0}]
                    }
                    coordinator.async_request_refresh = AsyncMock()
                    result = await coordinator.async_set_io_output(
                        "modul1.relay1", on
                    )
                    self.assertIs(result, success)
                    api.async_io_control.assert_awaited_once_with("modul1.relay1", on)
                    if success:
                        coordinator.async_request_refresh.assert_awaited_once_with()
                    else:
                        coordinator.async_request_refresh.assert_not_awaited()
                    self.assertEqual(
                        coordinator.io_status["ports"][0]["state"], 0
                    )


class NormalizePeerTests(unittest.TestCase):
    """Tests for _normalize_peer."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.coordinator_module = load_coordinator_module()

    def _normalize(self, peer):
        return self.coordinator_module.TwoNIntercomCoordinator._normalize_peer(peer)

    def test_none(self) -> None:
        self.assertIsNone(self._normalize(None))

    def test_empty(self) -> None:
        self.assertIsNone(self._normalize(""))

    def test_all_calls(self) -> None:
        self.assertIsNone(self._normalize("__all__"))

    def test_sip_uri(self) -> None:
        self.assertEqual(self._normalize("sip:100@device"), "100")

    def test_plain_number(self) -> None:
        self.assertEqual(self._normalize("100"), "100")

    def test_whitespace_only(self) -> None:
        self.assertIsNone(self._normalize("   "))

    def test_canonical_sip_forms(self) -> None:
        for peer in (
            "sip:X@proxy.my2n.com:5061",
            "sip:X@proxy-101.my2n.com",
            "X@host;transport=tls",
            "X",
            " SIPS:X@host:5061 ",
            "SIP:x;user=phone@host",
            "X:5061;transport=tls",
            "sip:X:peer-secret@host",
        ):
            with self.subTest(peer=peer):
                self.assertEqual(self._normalize(peer), "x")

    def test_canonical_account_suffix_forms(self) -> None:
        for peer in (
            "1234567890/2",
            "1234567890/1",
            "1234567890",
            "sip:1234567890@proxy.my2n.com:5061",
            "1234567890@host;transport=tls",
            " SIPS:1234567890/2@host:5061;transport=tls ",
            "1234567890/other-account/more",
        ):
            with self.subTest(peer=peer):
                self.assertEqual(self._normalize(peer), "1234567890")

    def test_account_suffix_does_not_merge_different_peers(self) -> None:
        for peer in ("1234567891", "1234567891/2"):
            with self.subTest(peer=peer):
                self.assertEqual(self._normalize(peer), "1234567891")
                self.assertNotEqual(self._normalize(peer), self._normalize("1234567890"))

    def test_empty_sip_users(self) -> None:
        for peer in ("sip:", "sips:", "sip:@host", ";transport=tls", " __all__ "):
            with self.subTest(peer=peer):
                self.assertIsNone(self._normalize(peer))


class EventDrivenHandlerTests(unittest.IsolatedAsyncioTestCase):
    """Tests for event-driven state handlers (SwitchStateChanged, etc.)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.coordinator_module = load_coordinator_module()

    def _make_coordinator(self, **kwargs):
        refresh_calls = []

        async def fake_request_refresh():
            refresh_calls.append(True)

        hass = types.SimpleNamespace(
            async_create_task=lambda coro: asyncio.ensure_future(coro),
        )
        api = types.SimpleNamespace()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api, **kwargs)
        c.async_request_refresh = fake_request_refresh
        c._refresh_calls = refresh_calls
        return c

    # --- SwitchStateChanged ---

    def test_process_switch_state_event(self) -> None:
        c = self._make_coordinator()
        c._switch_status = {
            "switches": [
                {"switch": 1, "active": False},
                {"switch": 2, "active": False},
            ]
        }
        result = c._process_switch_state_event({"switch": 1, "state": True})
        self.assertTrue(result)
        self.assertTrue(c._switch_status["switches"][0]["active"])
        self.assertFalse(c._switch_status["switches"][1]["active"])

    def test_process_switch_state_event_no_baseline(self) -> None:
        c = self._make_coordinator()
        c._switch_status = None
        result = c._process_switch_state_event({"switch": 1, "state": True})
        self.assertFalse(result)

    def test_process_switch_state_event_bad_params(self) -> None:
        c = self._make_coordinator()
        c._switch_status = {"switches": [{"switch": 1, "active": False}]}
        self.assertFalse(c._process_switch_state_event({"switch": "bad", "state": True}))
        self.assertFalse(c._process_switch_state_event({"switch": 1, "state": "yes"}))
        self.assertFalse(c._process_switch_state_event("not a dict"))

    def test_process_switch_state_event_unknown_switch(self) -> None:
        c = self._make_coordinator()
        c._switch_status = {"switches": [{"switch": 1, "active": False}]}
        result = c._process_switch_state_event({"switch": 99, "state": True})
        self.assertFalse(result)

    # --- InputChanged ---

    def test_process_input_changed_event(self) -> None:
        c = self._make_coordinator()
        c._io_status = {
            "ports": [
                {"port": "input1", "state": False},
                {"port": "input2", "state": False},
            ]
        }
        result = c._process_input_changed_event({"port": "input1", "state": True})
        self.assertTrue(result)
        self.assertTrue(c._io_status["ports"][0]["state"])
        self.assertFalse(c._io_status["ports"][1]["state"])

    def test_process_input_changed_event_no_baseline(self) -> None:
        c = self._make_coordinator()
        c._io_status = None
        result = c._process_input_changed_event({"port": "input1", "state": True})
        self.assertFalse(result)

    # --- OutputChanged ---

    def test_process_output_changed_event(self) -> None:
        c = self._make_coordinator()
        c._io_status = {
            "ports": [
                {"port": "relay1", "state": False},
            ]
        }
        result = c._process_output_changed_event({"port": "relay1", "state": True})
        self.assertTrue(result)
        self.assertTrue(c._io_status["ports"][0]["state"])

    def test_process_output_changed_event_no_baseline(self) -> None:
        c = self._make_coordinator()
        c._io_status = None
        result = c._process_output_changed_event({"port": "relay1", "state": True})
        self.assertFalse(result)

    def test_io_events_normalize_bool_and_binary_int_states(self) -> None:
        for handler_name in (
            "_process_input_changed_event", "_process_output_changed_event"
        ):
            for state in (True, False, 1, 0):
                with self.subTest(handler=handler_name, state=state):
                    c = self._make_coordinator()
                    c._io_status = {
                        "ports": [{"port": "modul1.relay1", "state": 1 - int(state)}]
                    }
                    handler = getattr(c, handler_name)
                    self.assertTrue(handler({"port": "modul1.relay1", "state": state}))
                    stored_state = c.io_status["ports"][0]["state"]
                    self.assertEqual(stored_state, int(state))
                    self.assertIs(type(stored_state), int)

    def test_io_events_reject_invalid_states_without_mutation(self) -> None:
        for handler_name in (
            "_process_input_changed_event", "_process_output_changed_event"
        ):
            c = self._make_coordinator()
            c._io_status = {"ports": [{"port": "relay1", "state": 0}]}
            handler = getattr(c, handler_name)
            for state in (None, "1", "on", 2, -1, 1.0, [], {}):
                with self.subTest(handler=handler_name, state=state):
                    self.assertFalse(handler({"port": "relay1", "state": state}))
                    self.assertEqual(c.io_status["ports"][0]["state"], 0)
            self.assertFalse(handler("not a dict"))
            self.assertFalse(handler({"state": True}))
            self.assertFalse(handler({"port": "unknown", "state": True}))

    # --- RegistrationStateChanged ---

    def test_process_registration_event(self) -> None:
        c = self._make_coordinator()
        c._phone_status = {
            "accounts": [
                {"sipAccount": 1, "state": "registered"},
                {"sipAccount": 2, "state": "registered"},
            ]
        }
        result = c._process_registration_event({"sipAccount": 1, "state": "unregistered"})
        self.assertTrue(result)
        self.assertEqual(c._phone_status["accounts"][0]["state"], "unregistered")
        self.assertEqual(c._phone_status["accounts"][1]["state"], "registered")

    def test_process_registration_event_no_baseline(self) -> None:
        c = self._make_coordinator()
        c._phone_status = None
        result = c._process_registration_event({"sipAccount": 1, "state": "unregistered"})
        self.assertFalse(result)

    def test_process_registration_event_bad_params(self) -> None:
        c = self._make_coordinator()
        c._phone_status = {"accounts": [{"sipAccount": 1, "state": "registered"}]}
        self.assertFalse(c._process_registration_event({"sipAccount": 1, "state": 42}))
        self.assertFalse(c._process_registration_event({"state": "registered"}))

    # --- ConfigurationChanged / CapabilitiesChanged ---

    async def test_process_config_changed_event(self) -> None:
        caps_refreshed = []

        async def fake_refresh(cache_attr, method_name, label, **kw):
            caps_refreshed.append(cache_attr)
            return {}

        c = self._make_coordinator()
        c._refresh_secondary_cache = fake_refresh
        result = c._process_config_changed_event()
        self.assertFalse(result)  # returns False (async task handles it)
        # Let the scheduled task run
        await asyncio.sleep(0.05)
        self.assertIn("_switch_caps", caps_refreshed)
        self.assertIn("_io_caps", caps_refreshed)

    # --- DeviceState ---

    async def test_process_device_state_startup(self) -> None:
        c = self._make_coordinator()
        result = c._process_device_state_event({"state": "startup"})
        self.assertFalse(result)
        # Let the scheduled refresh task run
        await asyncio.sleep(0.05)
        self.assertTrue(len(c._refresh_calls) > 0)

    def test_process_device_state_non_startup(self) -> None:
        c = self._make_coordinator()
        result = c._process_device_state_event({"state": "running"})
        self.assertFalse(result)

    def test_process_device_state_bad_params(self) -> None:
        c = self._make_coordinator()
        result = c._process_device_state_event("not a dict")
        self.assertFalse(result)

    # --- Event dispatch via _process_log_event ---

    def test_dispatch_switch_state_changed(self) -> None:
        c = self._make_coordinator()
        c._switch_status = {"switches": [{"switch": 1, "active": False}]}
        result = c._process_log_event({
            "event": "SwitchStateChanged",
            "params": {"switch": 1, "state": True},
        })
        self.assertTrue(result)
        self.assertTrue(c._switch_status["switches"][0]["active"])

    def test_dispatch_input_changed(self) -> None:
        c = self._make_coordinator()
        c._io_status = {"ports": [{"port": "input1", "state": False}]}
        result = c._process_log_event({
            "event": "InputChanged",
            "params": {"port": "input1", "state": True},
        })
        self.assertTrue(result)

    def test_dispatch_output_changed(self) -> None:
        c = self._make_coordinator()
        c._io_status = {"ports": [{"port": "relay1", "state": False}]}
        result = c._process_log_event({
            "event": "OutputChanged",
            "params": {"port": "relay1", "state": True},
        })
        self.assertTrue(result)

    def test_dispatch_registration_state_changed(self) -> None:
        c = self._make_coordinator()
        c._phone_status = {"accounts": [{"sipAccount": 1, "state": "registered"}]}
        result = c._process_log_event({
            "event": "RegistrationStateChanged",
            "params": {"sipAccount": 1, "state": "unregistered"},
        })
        self.assertTrue(result)

    # --- Subscription filter completeness ---

    async def test_log_listener_subscribes_all_events(self) -> None:
        subscribed_events = []

        class FakeAPI:
            async def async_subscribe_log(self, events):
                subscribed_events.extend(events)
                return 1

            async def async_pull_log(self, sub_id, timeout=1):
                c._log_listener_stopped = True
                return []

            async def async_unsubscribe_log(self, sub_id):
                pass

        hass = types.SimpleNamespace(
            async_create_task=lambda coro: asyncio.ensure_future(coro),
        )
        api = FakeAPI()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        c._system_caps = {"motionDetection": "active,licensed"}
        c.async_request_refresh = AsyncMock()

        with patch.object(asyncio, "sleep", AsyncMock()):
            await c._async_log_listener_loop()
        await asyncio.sleep(0)

        expected = {
            "CallStateChanged",
            "CallSessionStateChanged",
            "SwitchStateChanged",
            "InputChanged",
            "OutputChanged",
            "RegistrationStateChanged",
            "ConfigurationChanged",
            "CapabilitiesChanged",
            "DeviceState",
            "MotionDetected",
        }
        self.assertEqual(set(subscribed_events), expected)

    # --- Reconnect triggers baseline refresh ---

    async def test_reconnect_triggers_baseline_refresh(self) -> None:
        refresh_calls = []
        pull_error = self.coordinator_module.TwoNLogPullError("timeout")

        class FakeAPI:
            def __init__(self):
                self.sub_count = 0

            async def async_subscribe_log(self, events, *, include_seconds=None):
                self.sub_count += 1
                return self.sub_count

            async def async_pull_log(self, sub_id, timeout=1):
                if sub_id == 1:
                    raise pull_error
                c._log_listener_stopped = True
                return []

            async def async_unsubscribe_log(self, sub_id):
                pass

        async def fake_refresh():
            refresh_calls.append(True)

        hass = types.SimpleNamespace(
            async_create_task=lambda coro: asyncio.ensure_future(coro),
        )
        api = FakeAPI()
        c = self.coordinator_module.TwoNIntercomCoordinator(hass, api)
        c.async_request_refresh = fake_refresh

        with patch.object(asyncio, "sleep", AsyncMock()):
            await c._async_log_listener_loop()
        await asyncio.sleep(0)

        self.assertEqual(api.sub_count, 2)
        self.assertEqual(len(refresh_calls), 2)

    # --- Data rebuild from caches on event ---

    async def test_event_rebuilds_data_from_caches(self) -> None:
        c = self._make_coordinator()
        # Seed initial data
        c.data = self.coordinator_module.TwoNIntercomData(
            call_status={"state": "idle"},
            last_ring_time=None,
            caller_info=None,
            active_session_id=None,
            available=True,
            phone_status={"accounts": [{"sipAccount": 1, "state": "registered"}]},
            switch_caps={"switches": [{"switch": 1, "enabled": True}]},
            switch_status={"switches": [{"switch": 1, "active": False}]},
            io_caps={},
            io_status={"ports": [{"port": "relay1", "state": False}]},
        )
        # Seed caches
        c._phone_status = {"accounts": [{"sipAccount": 1, "state": "registered"}]}
        c._switch_caps = {"switches": [{"switch": 1, "enabled": True}]}
        c._switch_status = {"switches": [{"switch": 1, "active": False}]}
        c._io_caps = {}
        c._io_status = {"ports": [{"port": "relay1", "state": False}]}

        # Simulate pull loop processing a SwitchStateChanged event
        events = [{
            "event": "SwitchStateChanged",
            "params": {"switch": 1, "state": True},
        }]

        # Simulate _async_run_log_subscription logic
        updated = False
        for event in events:
            updated = c._process_log_event(event) or updated

        self.assertTrue(updated)

        # Rebuild data (mimicking centralized rebuild)
        if updated:
            current = c.data
            if current is not None:
                c.data = self.coordinator_module.TwoNIntercomData(
                    call_status=current.call_status,
                    last_ring_time=c._last_ring_time,
                    caller_info=current.caller_info,
                    active_session_id=c._active_session_id,
                    available=True,
                    phone_status=c._phone_status or {},
                    switch_caps=c._switch_caps or {},
                    switch_status=c._switch_status or {},
                    io_caps=c._io_caps or {},
                    io_status=c._io_status or {},
                )

        # Verify the rebuilt data reflects the cache patch
        self.assertTrue(c.data.switch_status["switches"][0]["active"])
