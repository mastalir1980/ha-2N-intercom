"""Doorbell and access-control events for 2N Intercom."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.event import EventDeviceClass, EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    ACCESS_BUS_EVENT_TYPES,
    CONF_ENABLE_DOORBELL,
    DEFAULT_ENABLE_DOORBELL,
)
from .coordinator import TwoNIntercomCoordinator, TwoNIntercomRuntimeData
from .entity import TwoNIntercomEntity

if TYPE_CHECKING:
    from datetime import datetime

    from .coordinator import TwoNIntercomConfigEntry

PARALLEL_UPDATES = 0
_ACCESS_ATTRIBUTES = (
    "credential_type",
    "access_point",
    "direction",
    "granted",
    "reason",
    "state",
    "user_name",
)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: TwoNIntercomConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up doorbell and access events independently."""
    runtime: TwoNIntercomRuntimeData = config_entry.runtime_data
    coordinator = runtime.coordinator
    if config_entry.options.get(
        CONF_ENABLE_DOORBELL,
        config_entry.data.get(CONF_ENABLE_DOORBELL, DEFAULT_ENABLE_DOORBELL),
    ):
        async_add_entities([TwoNIntercomDoorbellEvent(coordinator, config_entry)])

    access_added = False

    @callback  # type: ignore[misc]
    def _async_discover_access_event() -> None:
        nonlocal access_added
        caps = coordinator.log_caps
        if not access_added and caps and not caps.isdisjoint(ACCESS_BUS_EVENT_TYPES):
            access_added = True
            async_add_entities([TwoNIntercomAccessEvent(coordinator, config_entry)])

    _async_discover_access_event()
    if not access_added:
        config_entry.async_on_unload(
            coordinator.async_add_listener(_async_discover_access_event)
        )


class TwoNIntercomDoorbellEvent(TwoNIntercomEntity, EventEntity):  # type: ignore[misc]
    """A single event for each new intercom-started doorbell ring."""

    _attr_device_class = EventDeviceClass.DOORBELL
    _attr_event_types = ["ring"]
    _attr_translation_key = "doorbell"

    def __init__(
        self,
        coordinator: TwoNIntercomCoordinator,
        config_entry: TwoNIntercomConfigEntry,
    ) -> None:
        """Initialize the doorbell event."""
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_doorbell_event"
        self._last_ring_count = coordinator.ring_count

    async def async_added_to_hass(self) -> None:
        """Ignore rings from before this entity started listening."""
        self._last_ring_count = self.coordinator.ring_count
        await super().async_added_to_hass()

    @callback  # type: ignore[misc]
    def _handle_coordinator_update(self) -> None:
        """Emit only for a new ring, not for duplicate call or poll updates."""
        if self.coordinator.ring_count > self._last_ring_count:
            self._last_ring_count = self.coordinator.ring_count
            self._trigger_event("ring", self.coordinator.ring_event_attributes())
        self.async_write_ha_state()


class TwoNIntercomAccessEvent(TwoNIntercomEntity, EventEntity):  # type: ignore[misc]
    """Mirror each accepted access event without recording credential identifiers."""

    _attr_event_types = list(ACCESS_BUS_EVENT_TYPES.values())
    _attr_translation_key = "access"
    # Identical events can share the same HA timestamp (millisecond precision).
    _attr_force_update = True

    def __init__(
        self,
        coordinator: TwoNIntercomCoordinator,
        config_entry: TwoNIntercomConfigEntry,
    ) -> None:
        """Initialize the access event."""
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_access_event"

    async def async_added_to_hass(self) -> None:
        """Listen for live events; EventEntity restores the previous state itself."""
        self._last_available = self.available
        await super().async_added_to_hass()
        self.async_on_remove(
            self.coordinator.async_add_bus_event_listener(self._handle_bus_event)
        )

    @callback  # type: ignore[misc]
    def _handle_coordinator_update(self) -> None:
        """Publish availability changes, not a duplicate event after each batch."""
        if self.available != self._last_available:
            self._last_available = self.available
            self.async_write_ha_state()

    @callback  # type: ignore[misc]
    def _handle_bus_event(
        self, event_type: str, _timestamp: datetime, data: dict[str, Any]
    ) -> None:
        """Publish one state update for each access event in device order."""
        if event_type not in self.event_types:
            return
        self._trigger_event(event_type, {key: data[key] for key in _ACCESS_ATTRIBUTES})
        self._last_available = self.available
        self.async_write_ha_state()
