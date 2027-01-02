"""Doorbell, access-control and security events for 2N Intercom."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.event import EventDeviceClass, EventEntity
from homeassistant.core import HomeAssistant, callback
try:
    from homeassistant.const import EntityCategory
except ImportError:  # pragma: no cover — test stub compat
    from homeassistant.helpers.entity import EntityCategory  # type: ignore[no-redef,assignment,attr-defined]
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    ACCESS_BUS_EVENT_TYPES,
    CONF_ENABLE_DOORBELL,
    DEFAULT_ENABLE_DOORBELL,
    SECURITY_BUS_EVENT_TYPES,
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
    """Set up doorbell, access and security events independently."""
    runtime: TwoNIntercomRuntimeData = config_entry.runtime_data
    coordinator = runtime.coordinator
    if config_entry.options.get(
        CONF_ENABLE_DOORBELL,
        config_entry.data.get(CONF_ENABLE_DOORBELL, DEFAULT_ENABLE_DOORBELL),
    ):
        async_add_entities([TwoNIntercomDoorbellEvent(coordinator, config_entry)])

    access_added = False
    security_added: set[str] = set()
    security_entities = {
        "SilentAlarm": TwoNIntercomSilentAlarmEvent,
        "LoginBlocked": TwoNIntercomLoginBlockedEvent,
    }

    @callback  # type: ignore[misc]
    def _async_discover_log_events() -> None:
        nonlocal access_added
        caps = coordinator.log_caps
        if not caps:
            return
        entities: list[EventEntity] = []
        if not access_added and not caps.isdisjoint(ACCESS_BUS_EVENT_TYPES):
            access_added = True
            entities.append(TwoNIntercomAccessEvent(coordinator, config_entry))
        for event, entity_class in security_entities.items():
            if event in caps and event not in security_added:
                security_added.add(event)
                entities.append(entity_class(coordinator, config_entry))
        if entities:
            async_add_entities(entities)

    _async_discover_log_events()
    if not access_added or len(security_added) < len(security_entities):
        config_entry.async_on_unload(
            coordinator.async_add_listener(_async_discover_log_events)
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


class _TwoNIntercomBusEvent(TwoNIntercomEntity, EventEntity):  # type: ignore[misc]
    """Expose selected attributes from each matching coordinator bus event."""

    _event_attributes: tuple[str, ...]
    # Identical events can share the same HA timestamp (millisecond precision).
    _attr_force_update = True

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
        """Publish one state update for each matching event in device order."""
        if event_type not in self.event_types:
            return
        self._trigger_event(event_type, {key: data[key] for key in self._event_attributes})
        self._last_available = self.available
        self.async_write_ha_state()


class TwoNIntercomAccessEvent(_TwoNIntercomBusEvent):
    """Mirror each accepted access event without recording credential identifiers."""

    _attr_event_types = list(ACCESS_BUS_EVENT_TYPES.values())
    _attr_translation_key = "access"
    _event_attributes = _ACCESS_ATTRIBUTES

    def __init__(
        self,
        coordinator: TwoNIntercomCoordinator,
        config_entry: TwoNIntercomConfigEntry,
    ) -> None:
        """Initialize the access event."""
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_access_event"


class _TwoNIntercomSecurityEvent(_TwoNIntercomBusEvent):
    """An individual security event entity."""

    def __init__(
        self,
        coordinator: TwoNIntercomCoordinator,
        config_entry: TwoNIntercomConfigEntry,
    ) -> None:
        """Initialize the security event."""
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_{self._attr_translation_key}"


class TwoNIntercomSilentAlarmEvent(_TwoNIntercomSecurityEvent):
    """A duress alarm, hidden by default."""

    _attr_translation_key = SECURITY_BUS_EVENT_TYPES["SilentAlarm"]
    _attr_event_types = [_attr_translation_key]
    _attr_entity_registry_enabled_default = False
    _event_attributes = ("access_point", "user_name")


class TwoNIntercomLoginBlockedEvent(_TwoNIntercomSecurityEvent):
    """Report that the web interface blocked a source address."""

    _attr_translation_key = SECURITY_BUS_EVENT_TYPES["LoginBlocked"]
    _attr_event_types = [_attr_translation_key]
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _event_attributes = ("source_address",)
