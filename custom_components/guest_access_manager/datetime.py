"""Date-time entities: invitation validity."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.datetime import DateTimeEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import GuestAccessEntity
from .manager import GuestAccessManager


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up the validity entities."""
    manager: GuestAccessManager = hass.data[DOMAIN]
    async_add_entities(
        [
            ValidityDateTime(manager, "valid_from"),
            ValidityDateTime(manager, "valid_until"),
        ]
    )


class ValidityDateTime(GuestAccessEntity, DateTimeEntity):
    """Start or end of the invitation."""

    _attr_icon = "mdi:calendar-clock"

    def __init__(self, manager: GuestAccessManager, key: str) -> None:
        super().__init__(manager, key)
        self._key = key

    @property
    def native_value(self) -> datetime | None:
        return getattr(self._manager, self._key)

    async def async_set_value(self, value: datetime) -> None:
        await self._manager.async_set_datetime(self._key, value)
