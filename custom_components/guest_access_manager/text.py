"""Text entity: access hours."""

from __future__ import annotations

from homeassistant.components.text import TextEntity, TextMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .core import HOURS_PATTERN
from .entity import GuestAccessEntity
from .manager import GuestAccessManager


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up the access hours entity."""
    manager: GuestAccessManager = hass.data[DOMAIN]
    async_add_entities([AccessHoursText(manager)])


class AccessHoursText(GuestAccessEntity, TextEntity):
    """Access hours, e.g. '08:00-10:00, 17:00-19:00'. Empty means all day."""

    _attr_icon = "mdi:clock-outline"
    _attr_mode = TextMode.TEXT
    _attr_native_min = 0
    _attr_native_max = 100
    _attr_pattern = HOURS_PATTERN

    def __init__(self, manager: GuestAccessManager) -> None:
        super().__init__(manager, "access_hours")

    @property
    def native_value(self) -> str:
        return self._manager.access_hours

    async def async_set_value(self, value: str) -> None:
        await self._manager.async_set_access_hours(value)
