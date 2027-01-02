"""Unit tests for the 2N security log events."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

from _stubs import install_device_registry_stub
from test_coordinator_access import BASE_EVENTS, _CoordinatorTestCase, _FakeAPI
from test_event import FakeConfigEntry


SECURITY_CASES = {
    "TamperSwitchActivated": ("tamper_switch", {"state": "in"}, {"state": "in"}),
    "UnauthorizedDoorOpen": (
        "unauthorized_door_open", {"state": "out"}, {"state": "out"},
    ),
    "DoorOpenTooLong": ("door_open_too_long", {"state": "in"}, {"state": "in"}),
    "SilentAlarm": (
        "silent_alarm",
        {"ap": "1", "session": 7, "uuid": "TEST-UUID", "name": "Test Name"},
        {"access_point": 1, "session": "7", "user_uuid": "test-uuid", "user_name": "Test Name"},
    ),
    "LoginBlocked": (
        "login_blocked", {"address": "192.0.2.10"}, {"source_address": "192.0.2.10"},
    ),
}
STATE_EVENTS = ("TamperSwitchActivated", "UnauthorizedDoorOpen", "DoorOpenTooLong")


class SecurityLogTests(_CoordinatorTestCase):
    async def test_security_subscription_requires_explicit_log_caps(self) -> None:
        subsets = ([], ["SilentAlarm", "DoorOpenTooLong"], list(SECURITY_CASES))
        for supported in subsets:
            with self.subTest(supported=supported):
                api = _FakeAPI(log_caps=[*BASE_EVENTS, *supported, "FutureSecurityEvent"])
                coordinator, _, _ = self._make(api)
                await self._run_listener_once(coordinator)
                self.assertEqual(
                    api.subscriptions[0],
                    BASE_EVENTS + [event for event in SECURITY_CASES if event in supported],
                )
                self.assertEqual(
                    coordinator.bus_event_types,
                    sorted(["ring", *(SECURITY_CASES[event][0] for event in supported)]),
                )
        for caps in (None, [], RuntimeError("caps unavailable")):
            with self.subTest(caps=caps):
                api = _FakeAPI(log_caps=caps)
                coordinator, _, _ = self._make(api)
                coordinator._system_caps = {"motionDetection": "active,licensed"}
                await self._run_listener_once(coordinator)
                self.assertEqual(api.subscriptions[0], BASE_EVENTS + ["MotionDetected"])

    async def test_all_security_events_fire_once_with_normalized_payloads(self) -> None:
        registry = install_device_registry_stub()
        coordinator, hass, api = self._make(
            _FakeAPI(log_caps=[*BASE_EVENTS, *SECURITY_CASES])
        )
        entry = FakeConfigEntry(coordinator)
        coordinator.config_entry = entry
        device = SimpleNamespace(id="test-device-id")
        registry.async_get(hass).devices[("2n_intercom", entry.entry_id)] = device
        now = datetime(2027, 1, 2, tzinfo=timezone.utc)
        events = [
            {"id": index, "utcTime": int(now.timestamp()), "event": event,
             "params": {**params, "extra": "not forwarded"}}
            for index, (event, (_, params, _)) in enumerate(SECURITY_CASES.items())
        ]

        async def pull_and_stop(sub_id, timeout=1):
            coordinator._log_listener_stopped = True
            return [*events, *events]

        api.async_pull_log = pull_and_stop
        await coordinator._async_log_listener_loop()
        await hass.drain()
        self.assertEqual(hass.bus.events, [
            ("2n_intercom_event", {
                "device_id": device.id,
                "config_entry_id": entry.entry_id,
                "type": event_type,
                "timestamp": now.isoformat(),
                **data,
            })
            for event_type, _, data in SECURITY_CASES.values()
        ])

    async def test_resubscription_resets_states_before_catch_up_and_ignores_replays(self) -> None:
        coordinator, hass, api = self._make(_FakeAPI(log_caps=[*BASE_EVENTS, *STATE_EVENTS]))

        def states():
            return tuple(coordinator.security_state(event) for event in STATE_EVENTS)

        observed = []
        coordinator.async_update_listeners.side_effect = lambda: observed.append(states())
        self.assertEqual(states(), (None, None, None))
        starts = [
            {"id": index, "utcTime": 100, "event": event, "params": {"state": "in"}}
            for index, event in enumerate(STATE_EVENTS)
        ]
        end = {"id": 10, "utcTime": 101, "event": "DoorOpenTooLong", "params": {"state": "out"}}
        batches = iter([starts, [*starts, end], []])

        async def pull_and_stop(sub_id, timeout=1):
            self.assertEqual(states(), (None, None, None))
            coordinator._log_listener_stopped = True
            return next(batches)

        api.async_pull_log = pull_and_stop
        api.async_subscribe_log = AsyncMock(wraps=api.async_subscribe_log)
        for catch_up, expected in (
            (False, (True, True, True)), (True, (None, None, False)), (True, (None, None, None))
        ):
            coordinator._log_listener_stopped = False
            sub_id = await coordinator._async_open_log_subscription(catch_up=catch_up)
            await coordinator._async_consume_log_subscription(sub_id)
            if catch_up:
                self.assertGreater(api.async_subscribe_log.call_args.kwargs["include_seconds"], 0)
            self.assertEqual(states(), expected)
        await hass.drain()
        self.assertEqual(observed, [
            (None, None, None),  # Caps became known.
            (None, None, None), (True, True, True),
            (None, None, None), (None, None, False),
            (None, None, None),
        ])
        self.assertEqual([data["type"] for _, data in hass.bus.events], [
            "tamper_switch", "unauthorized_door_open", "door_open_too_long", "door_open_too_long",
        ])

    async def test_malformed_payloads_are_ignored_and_logs_omit_private_values(self) -> None:
        coordinator, hass, api = self._make()
        api.users = RuntimeError("Test Private Name, private-uuid, 192.0.2.20")
        events = [
            {"event": "TamperSwitchActivated", "params": None},
            {"event": "UnauthorizedDoorOpen", "params": {"state": "Test Private Name"}},
            {"event": "DoorOpenTooLong", "params": {"state": ["private-uuid"]}},
            {"event": "SilentAlarm", "params": {"ap": "bad", "name": "Test Private Name"}},
            {"event": "SilentAlarm", "params": {"ap": 1, "session": {}, "uuid": "private-uuid"}},
            {"event": "LoginBlocked", "params": {"address": ["192.0.2.20"]}},
            {"event": "SilentAlarm", "params": {"ap": 0, "session": 1, "uuid": "private-uuid"}},
            {"event": "LoginBlocked", "params": {"address": "192.0.2.20"}},
            {"event": "DoorOpenTooLong", "params": {"state": "in"}},
        ]

        async def pull_and_stop(sub_id, timeout=1):
            coordinator._log_listener_stopped = True
            return events

        api.async_pull_log = pull_and_stop
        with self.assertLogs(self.module._LOGGER, level="DEBUG") as logs:
            await coordinator._async_run_log_subscription(1)
            await hass.drain()
        log_text = "\n".join(logs.output)
        self.assertEqual(log_text.count("Ignoring "), 6)
        self.assertIn("unknown state", log_text)
        self.assertIn("malformed params", log_text)
        for private in ("Test Private Name", "private-uuid", "192.0.2.20"):
            self.assertNotIn(private, log_text)
        self.assertEqual([data["type"] for _, data in hass.bus.events], [
            "silent_alarm", "login_blocked", "door_open_too_long",
        ])
        self.assertIs(coordinator.security_state("DoorOpenTooLong"), True)
        self.assertIsNone(coordinator.security_state("UnauthorizedDoorOpen"))
        self.assertIsNone(coordinator.security_state("TamperSwitchActivated"))

    async def test_silent_alarm_uses_cached_name_if_missing_from_payload(self) -> None:
        coordinator, hass, _ = self._make()
        coordinator._directory_names["test-uuid"] = "Cached Test Name"
        coordinator._process_log_event({
            "event": "SilentAlarm", "params": {"ap": 0, "session": 1, "uuid": "TEST-UUID"},
        })
        self.assertEqual(hass.bus.events[0][1]["user_name"], "Cached Test Name")
        self.assertIsNone(coordinator.last_access_event)
