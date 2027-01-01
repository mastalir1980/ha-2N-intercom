"""Unit tests for the optional intercom restart button."""
from __future__ import annotations

import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

from _stubs import ENTITY_PATH, INTEGRATION_DIR, ensure_package, load_module
from test_init import FakeConfigEntry, FakeHass, load_init_module


def load_button_module():
    load_init_module()

    class CoordinatorEntity:
        def __class_getitem__(cls, item):
            return cls

        def __init__(self, coordinator):
            self.coordinator = coordinator
            self.hass = coordinator.hass

    sys.modules["homeassistant.helpers.update_coordinator"].CoordinatorEntity = CoordinatorEntity
    sys.modules["homeassistant.const"].EntityCategory = SimpleNamespace(CONFIG="config")
    ensure_package("homeassistant.helpers.entity_platform").AddEntitiesCallback = object
    ensure_package("homeassistant.components")
    button = ensure_package("homeassistant.components.button")
    button.ButtonDeviceClass = SimpleNamespace(RESTART="restart")
    button.ButtonEntity = type("ButtonEntity", (), {})

    load_module("custom_components.2n_intercom.entity", ENTITY_PATH)
    return load_module("custom_components.2n_intercom.button", INTEGRATION_DIR / "button.py")


class RestartButtonTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.button_module = load_button_module()
        cls.api_module = sys.modules["custom_components.2n_intercom.api"]

    async def asyncSetUp(self) -> None:
        entry = FakeConfigEntry(
            "entry-1", {"name": "Front door"},
            options={"enable_camera": False, "enable_doorbell": False},
        )
        entry.async_start_reauth = Mock()
        self.hass = FakeHass([entry])
        self.device_info = {"identifiers": {("2n_intercom", "entry-1")}}
        coordinator = SimpleNamespace(
            hass=self.hass,
            get_device_info=Mock(return_value=self.device_info),
            async_request_refresh=AsyncMock(),
        )
        self.restart = AsyncMock()
        entry.runtime_data = SimpleNamespace(
            coordinator=coordinator, api=SimpleNamespace(async_restart=self.restart)
        )
        add_entities = Mock()
        await self.button_module.async_setup_entry(self.hass, entry, add_entities)
        add_entities.assert_called_once()
        (entities,), kwargs = add_entities.call_args
        self.assertEqual(kwargs, {})
        (self.button,) = entities
        self.entry = entry

    async def test_setup_creates_disabled_config_button_on_device_without_probe(self) -> None:
        self.assertIsInstance(self.button, self.button_module.TwoNIntercomEntity)
        self.assertEqual(self.button._attr_unique_id, "entry-1_restart")
        self.assertEqual(self.button._attr_device_class, "restart")
        self.assertEqual(self.button._attr_entity_category, "config")
        self.assertEqual(self.button._attr_translation_key, "restart")
        self.assertTrue(self.button._attr_has_entity_name)
        self.assertFalse(self.button._attr_entity_registry_enabled_default)
        self.assertEqual(self.button._attr_device_info, self.device_info)
        self.button.coordinator.get_device_info.assert_called_once_with("entry-1", "Front door")
        self.restart.assert_not_called()

    async def test_press_delegates_once_without_refreshing(self) -> None:
        await self.button.async_press()
        self.restart.assert_awaited_once_with()
        self.button.coordinator.async_request_refresh.assert_not_called()

    async def test_press_translates_failures_without_reauth_or_repair(self) -> None:
        api = self.api_module
        for error, key, detail in (
            (api.TwoNAuthenticationError("HTTP 401"), "restart_unauthorized", None),
            (
                api.TwoNDeviceRejectedError(api.TwoNDeviceError(10, "insufficient privileges", None)),
                "restart_unauthorized", None,
            ),
            (
                api.TwoNDeviceRejectedError(api.TwoNDeviceError(14, "restart rejected", None)),
                "restart_failed", "restart rejected",
            ),
            (
                api.TwoNDeviceRejectedError(api.TwoNDeviceError(7, "invalid connection type", None)),
                "restart_failed", "invalid connection type",
            ),
            (
                api.TwoNDeviceRejectedError(
                    api.TwoNDeviceError(None, "HTTP 404 (endpoint not available)", None),
                    unsupported=True,
                ),
                "restart_failed", "HTTP 404",
            ),
            (api.TwoNConnectionError("timed out"), "restart_failed", "timed out"),
            (api.TwoNConnectionError("connection refused"), "restart_failed", "connection refused"),
            (api.TwoNAPIError("Invalid restart response"), "restart_failed", "Invalid restart response"),
        ):
            with self.subTest(error=error):
                self.restart.reset_mock()
                self.restart.side_effect = error
                with self.assertRaises(self.button_module.HomeAssistantError) as ctx:
                    await self.button.async_press()
                self.assertEqual(ctx.exception.translation_domain, "2n_intercom")
                self.assertEqual(ctx.exception.translation_key, key)
                if detail is not None:
                    self.assertIn(detail, ctx.exception.translation_placeholders["error"])
                self.restart.assert_awaited_once_with()
                self.entry.async_start_reauth.assert_not_called()
                self.button.coordinator.async_request_refresh.assert_not_called()
                self.assertFalse(getattr(self.hass, "_test_issues", {}))
