"""Optional device restart button for 2N Intercom."""
from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import (
    TWON_ERROR_CODES_PRIVILEGE,
    TwoNAPIError,
    TwoNAuthenticationError,
    TwoNConnectionError,
    TwoNDeviceRejectedError,
)
from .const import DOMAIN
from .coordinator import TwoNIntercomCoordinator
from .entity import TwoNIntercomEntity

if TYPE_CHECKING:
    from .coordinator import TwoNIntercomConfigEntry

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: TwoNIntercomConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Register a restart button without probing restart privileges."""
    async_add_entities(
        [TwoNIntercomRestartButton(config_entry.runtime_data.coordinator, config_entry)]
    )


class TwoNIntercomRestartButton(TwoNIntercomEntity, ButtonEntity):  # type: ignore[misc]
    """Restart the intercom on demand."""

    _attr_device_class = ButtonDeviceClass.RESTART
    _attr_entity_category = EntityCategory.CONFIG
    _attr_entity_registry_enabled_default = False
    _attr_translation_key = "restart"

    def __init__(
        self,
        coordinator: TwoNIntercomCoordinator,
        config_entry: TwoNIntercomConfigEntry,
    ) -> None:
        """Bind the button to this intercom."""
        super().__init__(coordinator, config_entry)
        self._attr_unique_id = f"{config_entry.entry_id}_restart"

    async def async_press(self) -> None:
        """Request a restart; leave reconnection to the coordinator."""
        try:
            await self._config_entry.runtime_data.api.async_restart()
        except TwoNAuthenticationError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="restart_unauthorized",
            ) from err
        except (TwoNConnectionError, TwoNAPIError) as err:
            if (
                isinstance(err, TwoNDeviceRejectedError)
                and err.error.code in TWON_ERROR_CODES_PRIVILEGE
            ):
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="restart_unauthorized",
                ) from err
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="restart_failed",
                translation_placeholders={"error": str(err)},
            ) from err
