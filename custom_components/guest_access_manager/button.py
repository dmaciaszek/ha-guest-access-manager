"""Buttons: create / revoke the guest invitation."""

from __future__ import annotations

from homeassistant.components import persistent_notification
from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import GuestAccessEntity
from .manager import GuestAccessManager

NOTIFICATION_ID = f"{DOMAIN}_invitation"


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up the buttons."""
    manager: GuestAccessManager = hass.data[DOMAIN]
    async_add_entities(
        [CreateInvitationButton(manager), RevokeInvitationButton(manager)]
    )


def _invitation_message(hass: HomeAssistant, invitation: dict) -> tuple[str, str]:
    hours = invitation["access_hours"] or None
    if (hass.config.language or "").startswith("pl"):
        title = "Nowe zaproszenie dla gościa"
        message = (
            f"**Link** (wyślij gościowi):\n\n{invitation['link']}\n\n"
            f"**PIN** (przekaż osobno, np. ustnie): **{invitation['pin']}**\n\n"
            f"Ważne od {invitation['valid_from'][:16].replace('T', ' ')} "
            f"do {invitation['valid_until'][:16].replace('T', ' ')}, "
            f"godziny: {hours or 'cały dzień'}.\n\n"
            "Poprzedni link przestał działać. Usuń to powiadomienie po przekazaniu danych."
        )
    else:
        title = "New guest invitation"
        message = (
            f"**Link** (send to the guest):\n\n{invitation['link']}\n\n"
            f"**PIN** (share separately, e.g. in person): **{invitation['pin']}**\n\n"
            f"Valid from {invitation['valid_from'][:16].replace('T', ' ')} "
            f"to {invitation['valid_until'][:16].replace('T', ' ')}, "
            f"hours: {hours or 'all day'}.\n\n"
            "The previous link no longer works. Dismiss this notification once shared."
        )
    return title, message


class CreateInvitationButton(GuestAccessEntity, ButtonEntity):
    """Creates a new link + PIN and shows them in a persistent notification."""

    _attr_icon = "mdi:account-key"

    def __init__(self, manager: GuestAccessManager) -> None:
        super().__init__(manager, "create_invitation")

    async def async_press(self) -> None:
        invitation = await self._manager.async_create_invitation()
        title, message = _invitation_message(self.hass, invitation)
        persistent_notification.async_create(
            self.hass, message, title=title, notification_id=NOTIFICATION_ID
        )


class RevokeInvitationButton(GuestAccessEntity, ButtonEntity):
    """Invalidates the link and the PIN immediately."""

    _attr_icon = "mdi:account-cancel"

    def __init__(self, manager: GuestAccessManager) -> None:
        super().__init__(manager, "revoke_invitation")

    async def async_press(self) -> None:
        await self._manager.async_revoke_invitation()
        persistent_notification.async_dismiss(self.hass, NOTIFICATION_ID)
