"""Shared test helpers and stubs for the 2N Intercom unit tests.

This module exists to dedupe the boilerplate that every ``test_*.py`` file
needs in order to load integration sources without a real Home Assistant or
``aiohttp`` install.

The unit tests use ``unittest.IsolatedAsyncioTestCase`` (not pytest), so
``conftest.py`` is not auto-loaded — each test module imports the pieces it
needs from ``_stubs`` explicitly. ``unittest discover -s tests -t tests``
puts the ``tests`` directory on ``sys.path``, which is what makes the import
work from sibling files.

What lives here:
    * filesystem layout constants (``REPO_ROOT`` and the source paths)
    * ``ensure_package`` and ``load_module`` helpers
    * ``install_api_stubs`` — registers fake ``aiohttp`` and ``async_timeout``
      modules so ``custom_components.2n_intercom.api`` can be imported
    * ``install_event_stubs`` — minimal HA event entity API, installed explicitly

What does NOT live here:
    * Most Home Assistant component stubs. Each test file stubs only the HA
      modules it actually exercises (camera, lock, sensor, ...) and those
      vary widely between files. Pulling them all into one mega-stub creates
      cross-test coupling without saving meaningful LOC.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
INTEGRATION_DIR = REPO_ROOT / "custom_components" / "2n_intercom"

API_PATH = INTEGRATION_DIR / "api.py"
CONST_PATH = INTEGRATION_DIR / "const.py"
COORDINATOR_PATH = INTEGRATION_DIR / "coordinator.py"
ENTITY_PATH = INTEGRATION_DIR / "entity.py"
INIT_PATH = INTEGRATION_DIR / "__init__.py"
CAMERA_PATH = INTEGRATION_DIR / "camera.py"
SENSOR_PATH = INTEGRATION_DIR / "sensor.py"
LOCK_PATH = INTEGRATION_DIR / "lock.py"
BINARY_SENSOR_PATH = INTEGRATION_DIR / "binary_sensor.py"
CONFIG_FLOW_PATH = INTEGRATION_DIR / "config_flow.py"
COVER_PATH = INTEGRATION_DIR / "cover.py"
SWITCH_PATH = INTEGRATION_DIR / "switch.py"
IMAGE_PATH = INTEGRATION_DIR / "image.py"
EVENT_PATH = INTEGRATION_DIR / "event.py"
DIAGNOSTICS_PATH = INTEGRATION_DIR / "diagnostics.py"
UPDATE_PATH = INTEGRATION_DIR / "update.py"
FIRMWARE_PATH = INTEGRATION_DIR / "firmware.py"


def ensure_package(name: str) -> types.ModuleType:
    """Create an empty namespace package in ``sys.modules`` if missing."""

    module = sys.modules.get(name)
    if module is None:
        module = types.ModuleType(name)
        module.__path__ = (  # type: ignore[attr-defined]
            [str(INTEGRATION_DIR)] if name == "custom_components.2n_intercom" else []
        )
        sys.modules[name] = module
    return module


def load_module(module_name: str, path: Path) -> types.ModuleType:
    """Load a Python file as ``module_name`` and register it in ``sys.modules``."""

    spec = importlib.util.spec_from_file_location(module_name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def install_api_stubs() -> None:
    """Register fake ``aiohttp`` + ``async_timeout`` modules.

    The integration's ``api.py`` imports these at module level, so they must
    be present in ``sys.modules`` *before* ``api.py`` is loaded.
    """

    aiohttp = types.ModuleType("aiohttp")

    class BasicAuth:
        def __init__(self, login: str, password: str) -> None:
            self.login = login
            self.password = password

    class TCPConnector:
        def __init__(self, ssl: bool) -> None:
            self.ssl = ssl
            self.closed = False

        async def close(self) -> None:
            self.closed = True

    class ClientSession:
        def __init__(self, *args, **kwargs) -> None:
            self.connector = kwargs.get("connector", TCPConnector(ssl=True))

        @property
        def closed(self):
            return self.connector is None or self.connector.closed

        async def close(self) -> None:
            if self.connector is not None:
                await self.connector.close()
            self.detach()

        def detach(self) -> None:
            self.connector = None

    class ClientResponse:
        status = 200
        headers: dict[str, str] = {}

    class ClientError(Exception):
        """Stub aiohttp client error."""

    class ClientOSError(ClientError, OSError):
        """Stub connection failure."""

    class ServerDisconnectedError(ClientError):
        """Stub device disconnect."""

    class ContentTypeError(ClientError):
        """Stub non-JSON response."""

    def digest_auth_middleware(*args, **kwargs):
        return object()

    aiohttp.BasicAuth = BasicAuth
    aiohttp.TCPConnector = TCPConnector
    aiohttp.ClientSession = ClientSession
    aiohttp.ClientResponse = ClientResponse
    aiohttp.ClientError = ClientError
    aiohttp.ClientOSError = ClientOSError
    aiohttp.ServerDisconnectedError = ServerDisconnectedError
    aiohttp.ContentTypeError = ContentTypeError
    aiohttp.DigestAuthMiddleware = digest_auth_middleware
    sys.modules["aiohttp"] = aiohttp

    async_timeout = types.ModuleType("async_timeout")

    class _Timeout:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

    def timeout(*args, **kwargs):
        return _Timeout()

    async_timeout.timeout = timeout
    sys.modules["async_timeout"] = async_timeout


def install_issue_registry_stub() -> types.ModuleType:
    """Register an entry-independent issue registry with stable issue IDs."""
    helpers = ensure_package("homeassistant.helpers")
    registry = types.ModuleType("homeassistant.helpers.issue_registry")
    registry.IssueSeverity = types.SimpleNamespace(WARNING="warning")

    def async_create_issue(hass, domain, issue_id, **kwargs):
        if not hasattr(hass, "_test_issues"):
            hass._test_issues = {}
        hass._test_issues[(domain, issue_id)] = kwargs

    def async_delete_issue(hass, domain, issue_id):
        getattr(hass, "_test_issues", {}).pop((domain, issue_id), None)

    registry.async_create_issue = async_create_issue
    registry.async_delete_issue = async_delete_issue
    helpers.issue_registry = registry
    sys.modules["homeassistant.helpers.issue_registry"] = registry
    return registry


class EventBus:
    """Record bus events in firing order without a Home Assistant instance."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def async_fire(self, event_type: str, event_data: dict) -> None:
        self.events.append((event_type, dict(event_data)))


def install_device_registry_stub() -> types.ModuleType:
    """Register a registry whose devices are isolated per test Home Assistant."""
    helpers = ensure_package("homeassistant.helpers")
    registry = types.ModuleType("homeassistant.helpers.device_registry")
    registry.CONNECTION_NETWORK_MAC = "mac"
    registry.DeviceInfo = dict

    class DeviceRegistry:
        def __init__(self) -> None:
            self.devices: dict[tuple[str, str], types.SimpleNamespace] = {}

        def async_get_device(self, *, identifiers):
            return next(
                (self.devices[key] for key in identifiers if key in self.devices), None
            )

    def async_get(hass):
        if not hasattr(hass, "_test_device_registry"):
            hass._test_device_registry = DeviceRegistry()
        return hass._test_device_registry

    registry.async_get = async_get
    helpers.device_registry = registry
    sys.modules["homeassistant.helpers.device_registry"] = registry
    return registry


def install_dt_util_stub() -> types.ModuleType:
    """Register a minimal ``homeassistant.util.dt`` (tz-aware helpers)."""

    from datetime import datetime, timezone

    ensure_package("homeassistant")
    util = ensure_package("homeassistant.util")
    existing = sys.modules.get("homeassistant.util.dt")
    if existing is not None:
        return existing

    dt_module = types.ModuleType("homeassistant.util.dt")
    dt_module.UTC = timezone.utc

    def utcnow() -> datetime:
        return datetime.now(timezone.utc)

    def now() -> datetime:
        return datetime.now(timezone.utc)

    def utc_from_timestamp(timestamp: float) -> datetime:
        return datetime.fromtimestamp(timestamp, timezone.utc)

    dt_module.utcnow = utcnow
    dt_module.now = now
    dt_module.utc_from_timestamp = utc_from_timestamp
    util.dt = dt_module  # type: ignore[attr-defined]
    sys.modules["homeassistant.util.dt"] = dt_module
    return dt_module


def install_event_stubs() -> types.ModuleType:
    """Register the event platform API without loading Home Assistant."""
    ensure_package("homeassistant")
    ensure_package("homeassistant.components")
    event_module = types.ModuleType("homeassistant.components.event")

    class EventDeviceClass:
        DOORBELL = "doorbell"

    class EventEntity:
        _attr_event_types: list[str] = []
        _attr_entity_registry_enabled_default = True
        _last_event_triggered = None
        _last_event_type = None
        _last_event_extra_attributes = None

        @property
        def event_types(self):
            return self._attr_event_types

        async def async_added_to_hass(self) -> None:
            self.event_added = True

        async def async_internal_added_to_hass(self) -> None:
            # HA's EventEntity restores during internal add, before async_added_to_hass.
            restored = await self.async_get_last_state()
            if restored is not None:
                (
                    self._last_event_triggered,
                    self._last_event_type,
                    self._last_event_extra_attributes,
                ) = restored

        def _trigger_event(self, event_type, event_attributes=None) -> None:
            if event_type not in self.event_types:
                raise ValueError(f"Unsupported event type: {event_type}")
            self._last_event_triggered = sys.modules["homeassistant.util.dt"].utcnow()
            self._last_event_type = event_type
            self._last_event_extra_attributes = event_attributes

    event_module.EventDeviceClass = EventDeviceClass
    event_module.EventEntity = EventEntity
    sys.modules["homeassistant.components.event"] = event_module
    return event_module


def install_update_stubs() -> types.ModuleType:
    """Register the informational update entity API without Home Assistant."""
    from enum import IntFlag

    ensure_package("homeassistant")
    ensure_package("homeassistant.components")
    update_module = types.ModuleType("homeassistant.components.update")

    class UpdateDeviceClass:
        FIRMWARE = "firmware"

    class UpdateEntityFeature(IntFlag):
        INSTALL = 1
        SPECIFIC_VERSION = 2
        PROGRESS = 4
        BACKUP = 8
        RELEASE_NOTES = 16

    class UpdateEntity:
        _attr_latest_version = None

        @property
        def latest_version(self):
            return self._attr_latest_version

        @property
        def release_url(self):
            return self._attr_release_url

        @property
        def should_poll(self):
            return self._attr_should_poll

    update_module.UpdateDeviceClass = UpdateDeviceClass
    update_module.UpdateEntityFeature = UpdateEntityFeature
    update_module.UpdateEntity = UpdateEntity
    sys.modules["homeassistant.components.update"] = update_module
    return update_module
