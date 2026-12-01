"""Sensor: guest access status."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .core import STATUSES
from .entity import GuestAccessEntity
from .manager import GuestAccessManager


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up the status sensor."""
    manager: GuestAccessManager = hass.data[DOMAIN]
    async_add_entities([StatusSensor(manager)])


class StatusSensor(GuestAccessEntity, SensorEntity):
    """none / scheduled / active / outside_hours / expired. Never exposes secrets."""

    _attr_icon = "mdi:account-lock"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = STATUSES

    def __init__(self, manager: GuestAccessManager) -> None:
        super().__init__(manager, "status")

    @property
    def native_value(self) -> str:
        return self._manager.status()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        def iso(value):
            return value.isoformat() if value else None

        return {
            "active_sessions": self._manager.active_sessions,
            "relock_at": iso(self._manager.relock_at),
            "last_guest_access": iso(self._manager.last_guest_access),
        }
