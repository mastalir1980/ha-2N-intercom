"""Unit tests for the settings stored in the device configuration."""

from __future__ import annotations

import asyncio
import json
import sys
import types
import unittest
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, Mock

from _stubs import (
    API_PATH,
    CONST_PATH,
    DOOR_SETTINGS_PATH,
    NUMBER_PATH,
    ensure_package,
    install_api_stubs,
    load_module,
)

PKG = "custom_components.2n_intercom"
CONFIG = b"""<?xml version="1.0" encoding="UTF-8"?>
<DeviceDatabase Version="35">
  <HttpApi><Account At="0"><Password>hash-to-drop</Password></Account></HttpApi>
  <Audio><MasterVolume>-2</MasterVolume></Audio>
  <Camera><Brightness>5</Brightness><Contrast>auto</Contrast></Camera>
</DeviceDatabase>"""


def _load():
    ensure_package("custom_components")
    ensure_package(PKG)
    install_api_stubs()
    load_module(f"{PKG}.const", CONST_PATH)
    api = load_module(f"{PKG}.api", API_PATH)
    return api, load_module(f"{PKG}.door_settings", DOOR_SETTINGS_PATH)


def _load_number():
    """Load number.py with only the HA names it needs."""
    ensure_package("homeassistant")
    ensure_package("homeassistant.components")
    ensure_package("homeassistant.helpers")

    class HomeAssistantError(Exception):
        def __init__(self, *, translation_domain, translation_key) -> None:
            super().__init__(translation_key)
            self.translation_key = translation_key

    class Entity:
        def __init__(self, coordinator, config_entry) -> None:
            self.coordinator = coordinator

    for name, attrs in {
        "homeassistant.components.number": {"NumberEntity": type("NumberEntity", (), {})},
        "homeassistant.const": {"EntityCategory": types.SimpleNamespace(CONFIG="config")},
        "homeassistant.core": {"HomeAssistant": object, "callback": lambda fn: fn},
        "homeassistant.exceptions": {"HomeAssistantError": HomeAssistantError},
        "homeassistant.helpers.entity_platform": {"AddEntitiesCallback": object},
        f"{PKG}.entity": {"TwoNIntercomEntity": Entity},
    }.items():
        module = types.ModuleType(name)
        module.__dict__.update(attrs)
        sys.modules[name] = module
    return load_module(f"{PKG}.number", NUMBER_PATH)


class _Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        # The stubs are private to this file; other files install their own.
        saved = dict(sys.modules)

        def restore() -> None:
            for name in set(sys.modules) - set(saved):
                del sys.modules[name]
            sys.modules.update(saved)

        self.addCleanup(restore)
        self.api_module, self.module = _load()
        setting = self.module.DoorSetting
        self.volume = setting("volume", "Audio/MasterVolume", minimum=-8, maximum=8, step=2)
        self.brightness = setting(
            "brightness", "Camera/Brightness", minimum=1, maximum=12, offset=1
        )
        self.settings = (
            self.volume,
            self.brightness,
            setting("missing", "Audio/Nope"),
            setting("not_a_number", "Camera/Contrast"),
        )
        self.tasks: list[asyncio.Task] = []
        self.entry = types.SimpleNamespace(
            entry_id="e1",
            async_create_background_task=lambda _h, coro, _n: self.tasks.append(
                asyncio.ensure_future(coro)
            ),
            async_on_unload=Mock(),
        )
        self.coordinator = types.SimpleNamespace(
            api=types.SimpleNamespace(
                async_get_config=AsyncMock(return_value=CONFIG),
                async_put_config=AsyncMock(),
            ),
            async_update_listeners=Mock(),
            async_add_listener=Mock(),
        )
        self.door = self.module.DoorSettings(
            None, self.entry, self.coordinator, self.settings
        )
        self.coordinator.door_settings = self.door

    async def drain(self) -> None:
        while self.tasks:
            await self.tasks.pop(0)


class DoorSettingsTests(_Base):
    async def test_read_keeps_only_the_listed_integers(self) -> None:
        await self.door.async_refresh()
        self.assertEqual(self.door._values, {"volume": -2, "brightness": 5})
        self.assertNotIn("hash-to-drop", repr(vars(self.door)))
        self.coordinator.async_update_listeners.assert_called_once_with()

    async def test_failed_or_broken_read_keeps_values_and_logs_no_content(self) -> None:
        await self.door.async_refresh()
        get = self.coordinator.api.async_get_config
        for effect in (
            [self.api_module.TwoNConnectionError("down")],
            [b"<DeviceDatabase><Password>hash-to-drop"],
        ):
            get.side_effect = effect
            with self.assertLogs(f"{PKG}.door_settings", "DEBUG") as logs:
                await self.door.async_refresh()
            self.assertNotIn("hash-to-drop", "".join(logs.output))
            self.assertEqual(self.door.value(self.volume), -2)

    async def test_write_sends_only_the_changed_element_then_reads_back(self) -> None:
        self.module.WRITE_SETTLE_TIME = 0
        await self.door.async_refresh()
        self.coordinator.api.async_get_config.return_value = CONFIG.replace(b"-2<", b"4<")
        schedule = self.door.schedule_refresh
        self.door.schedule_refresh = lambda: schedule(0)
        await self.door.async_set(self.volume, 4)
        root = self.module.ET.fromstring(
            self.coordinator.api.async_put_config.await_args.args[0]
        )
        self.assertEqual(root.attrib, {"Version": "35"})
        self.assertEqual(
            [node.tag for node in root.iter()], ["DeviceDatabase", "Audio", "MasterVolume"]
        )
        self.assertEqual(root.findtext("Audio/MasterVolume"), "4")
        await self.drain()
        self.assertEqual(self.coordinator.api.async_get_config.await_count, 2)
        self.assertEqual(self.door.value(self.volume), 4)

    async def test_no_read_until_a_write_has_settled(self) -> None:
        self.module.WRITE_SETTLE_TIME = 0.2
        get = self.coordinator.api.async_get_config
        await self.door.async_refresh()
        self.door.schedule_refresh(0)  # An event read already waiting.
        await self.door.async_set(self.volume, 4)
        await asyncio.sleep(0.1)
        await self.door.async_set(self.volume, 6)  # Moves the window.
        await asyncio.sleep(0.15)
        self.assertEqual(get.await_count, 1)
        self.assertEqual(self.door.value(self.volume), 6)
        await self.drain()
        self.assertEqual(get.await_count, 2)

    async def test_refused_write_keeps_the_old_value(self) -> None:
        await self.door.async_refresh()
        self.coordinator.api.async_put_config.side_effect = self.api_module.TwoNAPIError("no")
        with self.assertRaises(self.api_module.TwoNAPIError):
            await self.door.async_set(self.volume, 4)
        self.assertEqual(self.door.value(self.volume), -2)

    async def test_write_before_the_first_read_is_refused(self) -> None:
        with self.assertRaises(self.api_module.TwoNAPIError):
            await self.door.async_set(self.volume, 4)
        self.coordinator.api.async_put_config.assert_not_awaited()

    async def test_burst_of_changes_reads_once(self) -> None:
        for _ in range(3):
            self.door.schedule_refresh(0)
        self.assertEqual(len(self.tasks), 1)
        await self.drain()
        self.coordinator.api.async_get_config.assert_awaited_once()

    async def test_retries_until_the_first_read_then_stops(self) -> None:
        self.coordinator.api.async_get_config.side_effect = [
            self.api_module.TwoNConnectionError("down"),
            CONFIG,
        ]
        self.door.retry_if_unread()
        await self.drain()
        self.door.retry_if_unread()  # Too soon.
        self.assertEqual(self.tasks, [])
        self.door._last_attempt -= self.module.RETRY_INTERVAL
        self.door.retry_if_unread()
        await self.drain()
        self.assertEqual(self.door.value(self.volume), -2)
        self.door._last_attempt -= self.module.RETRY_INTERVAL
        self.door.retry_if_unread()
        self.assertEqual(self.tasks, [])


class NumberTests(_Base):
    async def test_entities_appear_after_the_first_read_with_offset(self) -> None:
        number = _load_number()
        self.entry.runtime_data = types.SimpleNamespace(coordinator=self.coordinator)
        added: list = []
        await number.async_setup_entry(None, self.entry, added.extend)
        self.assertEqual(added, [])
        listener = self.coordinator.async_add_listener.call_args.args[0]
        await self.door.async_refresh()
        listener()
        listener()
        self.assertEqual([e._attr_translation_key for e in added], ["volume", "brightness"])
        volume, brightness = added
        self.assertEqual(
            (volume.native_value, volume._attr_native_min_value, volume._attr_native_step),
            (-2, -8, 2),
        )
        self.assertEqual(brightness.native_value, 6)
        self.door.async_set = AsyncMock()
        await brightness.async_set_native_value(8.0)
        self.door.async_set.assert_awaited_once_with(self.brightness, 7)

    async def test_failed_write_is_shown_to_the_user(self) -> None:
        number = _load_number()
        entity = number.TwoNIntercomSettingNumber(self.coordinator, self.entry, self.volume)
        self.door.async_set = AsyncMock(side_effect=self.api_module.TwoNAPIError("no"))
        with self.assertRaises(number.HomeAssistantError) as caught:
            await entity.async_set_native_value(2)
        self.assertEqual(caught.exception.translation_key, "door_setting_failed")


class ConfigApiTests(_Base):
    def _api(self, body: bytes, status: int = 200):
        requests: list[dict] = []

        class Response:
            def __init__(self) -> None:
                self.status = status

            async def read(self):
                return body

            async def json(self, content_type=None):
                return json.loads(body)

            def raise_for_status(self):
                return None

        class Api(self.api_module.TwoNIntercomAPI):
            @asynccontextmanager
            async def _async_request(self, method, path, **kwargs):
                requests.append({"method": method, "path": path, **kwargs})
                yield Response()

        api = Api(host="intercom.local", username="user", password="secret", port=443, protocol="https")
        return api, requests

    async def test_get_returns_xml_and_rejects_json_refusal(self) -> None:
        api, requests = self._api(CONFIG)
        self.assertEqual(await api.async_get_config(), CONFIG)
        self.assertEqual(requests, [{"method": "GET", "path": "/api/config"}])
        api, _ = self._api(b'{"success": false, "error": {"code": 10}}')
        with self.assertRaises(self.api_module.TwoNAPIError):
            await api.async_get_config()

    async def test_put_sends_one_multipart_file_as_reusable_bytes(self) -> None:
        api, requests = self._api(b'{"success": true}')
        await api.async_put_config(b"<DeviceDatabase/>")
        request = requests[0]
        boundary = request["headers"]["Content-Type"].split("boundary=")[1]
        self.assertEqual((request["method"], request["path"]), ("PUT", "/api/config"))
        self.assertIsInstance(request["data"], bytes)
        self.assertIn(b'name="blob-cfg"', request["data"])
        self.assertIn(b"\r\n\r\n<DeviceDatabase/>\r\n--" + boundary.encode(), request["data"])

    async def test_refusals_raise(self) -> None:
        for body, status, error in (
            (b'{"success": false, "error": {"code": 10, "description": "x"}}', 200, "TwoNAPIError"),
            (b"not json", 200, "TwoNAPIError"),
            (b"", 401, "TwoNAuthenticationError"),
        ):
            with self.subTest(body=body):
                api, _ = self._api(body, status)
                with self.assertRaises(getattr(self.api_module, error)):
                    await api.async_put_config(b"<DeviceDatabase/>")


if __name__ == "__main__":
    unittest.main()
