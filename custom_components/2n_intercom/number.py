"""Number platform for 2N Intercom: levels stored in the device configuration."""
from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.number import NumberEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import TwoNAPIError, TwoNAuthenticationError, TwoNConnectionError
from .const import DOMAIN
from .door_settings import DoorSetting, DoorSettings
from .entity import TwoNIntercomEntity

if TYPE_CHECKING:
    from .coordinator import TwoNIntercomConfigEntry, TwoNIntercomCoordinator

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: TwoNIntercomConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add a number for every level the device reports."""
    coordinator = config_entry.runtime_data.coordinator
    door_settings: DoorSettings = coordinator.door_settings
    added: set[str] = set()

    @callback
    def _async_add_reported() -> None:
        new = [
            setting
            for setting in door_settings.settings
            if setting.platform == "number"
            and setting.key not in added
            and door_settings.value(setting) is not None
        ]
        if new:
            added.update(setting.key for setting in new)
            async_add_entities(
                TwoNIntercomSettingNumber(coordinator, config_entry, setting)
                for setting in new
            )

    _async_add_reported()
    config_entry.async_on_unload(coordinator.async_add_listener(_async_add_reported))


class TwoNIntercomSettingNumber(TwoNIntercomEntity, NumberEntity):  # type: ignore[misc]
    """A level in the device configuration."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self,
        coordinator: TwoNIntercomCoordinator,
        config_entry: TwoNIntercomConfigEntry,
        setting: DoorSetting,
    ) -> None:
        """Initialise the number from its setting description."""
        super().__init__(coordinator, config_entry)
        self._setting = setting
        self._attr_translation_key = setting.key
        self._attr_unique_id = f"{config_entry.entry_id}_{setting.key}"
        self._attr_native_min_value = setting.minimum
        self._attr_native_max_value = setting.maximum
        self._attr_native_step = setting.step
        self._attr_native_unit_of_measurement = setting.unit

    @property
    def native_value(self) -> int | None:
        """Return the level stored on the device."""
        value = self.coordinator.door_settings.value(self._setting)
        return None if value is None else value + self._setting.offset

    async def async_set_native_value(self, value: float) -> None:
        """Store a new level on the device."""
        try:
            await self.coordinator.door_settings.async_set(
                self._setting, round(value) - self._setting.offset
            )
        except (TwoNAPIError, TwoNAuthenticationError, TwoNConnectionError) as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="door_setting_failed"
            ) from err
