"""Settings stored in the intercom's own configuration (volume, brightness, ...).

The 2N HTTP API has no endpoint for a single setting. ``GET /api/config``
returns the whole configuration, including password hashes and the licence, so
the document is parsed once and dropped: only the integers listed in
``DOOR_SETTINGS`` are kept. It is read at setup and after a change, never polled.

``PUT /api/config`` accepts a document holding only the changed element and
leaves everything else alone (verified on firmware 2.43).
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
import time
from typing import TYPE_CHECKING
import xml.etree.ElementTree as ET

from .api import TwoNAPIError, TwoNAuthenticationError, TwoNConnectionError

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .coordinator import TwoNIntercomConfigEntry, TwoNIntercomCoordinator

_LOGGER = logging.getLogger(__name__)

# One UI save can emit several ConfigurationChanged events; read once for all.
REFRESH_DELAY = 2.0
# 2N documents that an upload takes about 15 s to apply. A read before that may
# return the old value, so every read waits this long after a write.
WRITE_SETTLE_TIME = 20.0
# Retry interval while no read has succeeded yet.
RETRY_INTERVAL = 300.0


@dataclass(frozen=True)
class DoorSetting:
    """One integer in the device configuration, exposed as an entity."""

    key: str
    path: str
    platform: str = "number"
    minimum: int = 0
    maximum: int = 1
    step: int = 1
    unit: str | None = None
    # Added to the stored value for display.
    offset: int = 0


DOOR_SETTINGS: tuple[DoorSetting, ...] = (
    DoorSetting("backlight_day", "Backlight/BkDayBrightness", maximum=100, unit="%"),
    DoorSetting(
        "backlight_night", "Backlight/BkNightBrightness", maximum=100, unit="%"
    ),
    DoorSetting("signal_led_day", "Backlight/SigDayBrightness", maximum=100, unit="%"),
    DoorSetting(
        "signal_led_night", "Backlight/SigNightBrightness", maximum=100, unit="%"
    ),
)


def parse_door_settings(
    document: bytes, settings: tuple[DoorSetting, ...]
) -> tuple[str | None, dict[str, int]]:
    """Return the schema version and the requested values, nothing else."""
    root = ET.fromstring(document)
    values: dict[str, int] = {}
    for setting in settings:
        text = root.findtext(setting.path)
        try:
            values[setting.key] = int((text or "").strip())
        except ValueError:
            continue  # Not on this model or firmware: no entity.
    return root.get("Version"), values


def build_door_setting(version: str, setting: DoorSetting, value: int) -> bytes:
    """Build a configuration document that holds only one setting."""
    root = ET.Element("DeviceDatabase", Version=version)
    node = root
    for tag in setting.path.split("/"):
        node = ET.SubElement(node, tag)
    node.text = str(value)
    return ET.tostring(root, encoding="UTF-8", xml_declaration=True)


class DoorSettings:
    """Read, cache and write the settings in ``DOOR_SETTINGS``."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: TwoNIntercomConfigEntry,
        coordinator: TwoNIntercomCoordinator,
        settings: tuple[DoorSetting, ...] = DOOR_SETTINGS,
    ) -> None:
        """Initialise with an empty cache."""
        self.settings = settings
        self._hass = hass
        self._entry = entry
        self._coordinator = coordinator
        self._version: str | None = None
        self._values: dict[str, int] = {}
        # Serialises reads and writes so an older read never replaces a new value.
        self._lock = asyncio.Lock()
        self._refresh_pending = False
        self._last_attempt: float | None = None
        self._settled_at = 0.0

    def value(self, setting: DoorSetting) -> int | None:
        """Return the stored value, or None when the device has not reported it."""
        return self._values.get(setting.key)

    def schedule_refresh(self, delay: float = REFRESH_DELAY) -> None:
        """Read the configuration in the background, once per burst of requests."""
        if self._refresh_pending or not self.settings:
            return
        self._refresh_pending = True
        self._entry.async_create_background_task(
            self._hass, self._async_delayed_refresh(delay), "2n_intercom door settings"
        )

    def retry_if_unread(self) -> None:
        """Read again when setup could not, for example while the device rebooted."""
        if self._version is None and (
            self._last_attempt is None
            or time.monotonic() - self._last_attempt >= RETRY_INTERVAL
        ):
            self.schedule_refresh(0)

    async def _async_delayed_refresh(self, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
            # Checked again after each wait: another write may have moved it.
            while (remaining := self._settled_at - time.monotonic()) > 0:
                await asyncio.sleep(remaining)
        finally:
            # Cleared before reading: a change during the read needs another one.
            self._refresh_pending = False
        await self.async_refresh()

    async def async_refresh(self) -> None:
        """Read the configuration; keep the previous values on failure."""
        async with self._lock:
            self._last_attempt = time.monotonic()
            try:
                document = await self._coordinator.api.async_get_config()
                version, values = await asyncio.to_thread(
                    parse_door_settings, document, self.settings
                )
            except (TwoNAPIError, TwoNAuthenticationError, TwoNConnectionError) as err:
                _LOGGER.debug("Could not read the door settings: %s", err)
                return
            except ET.ParseError:
                # The message may quote the document, so it is not logged.
                _LOGGER.debug("The device returned an unreadable configuration")
                return
            self._version = version
            self._values = values
        self._coordinator.async_update_listeners()

    async def async_set(self, setting: DoorSetting, value: int) -> None:
        """Write one value and confirm it with a new read."""
        async with self._lock:
            if self._version is None:
                raise TwoNAPIError("The device configuration has not been read yet")
            await self._coordinator.api.async_put_config(
                build_door_setting(self._version, setting, value)
            )
            self._values[setting.key] = value
            self._settled_at = time.monotonic() + WRITE_SETTLE_TIME
        self._coordinator.async_update_listeners()
        self.schedule_refresh()
