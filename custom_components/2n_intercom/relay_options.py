"""Shared options for logical relays."""
from __future__ import annotations

from typing import TYPE_CHECKING

from .const import CONF_HIDDEN_RELAYS

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry


def get_hidden_relays(entry: ConfigEntry) -> set[int]:
    """Return the valid relay numbers omitted from Home Assistant."""
    hidden = entry.options.get(CONF_HIDDEN_RELAYS)
    if not isinstance(hidden, list):
        return set()
    return {number for number in hidden if type(number) is int and number > 0}
