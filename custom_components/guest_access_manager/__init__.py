"""Guest Access Manager: time-limited door access for guests via a link and a PIN."""

from __future__ import annotations

from pathlib import Path

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)

from .const import (
    ASSETS,
    DOMAIN,
    SERVICE_CREATE_INVITATION,
    SERVICE_REVOKE_INVITATION,
)
from .manager import GuestAccessManager
from .views import GuestApiView, GuestAssetView, GuestPageView

PLATFORMS = [Platform.BUTTON, Platform.DATETIME, Platform.SENSOR, Platform.TEXT]
_HTTP_REGISTERED = f"{DOMAIN}_http_registered"
_FRONTEND_DIR = Path(__file__).parent / "frontend"


def _load_frontend() -> dict[str, bytes]:
    return {
        name: (_FRONTEND_DIR / name).read_bytes() for name in ("index.html", *ASSETS)
    }


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Guest Access Manager from a config entry."""
    manager = GuestAccessManager(hass, entry)
    await manager.async_load()
    hass.data[DOMAIN] = manager

    # HTTP views cannot be unregistered; they look up the current manager on each
    # request and answer 404 when the integration is not loaded.
    if not hass.data.get(_HTTP_REGISTERED):
        files = await hass.async_add_executor_job(_load_frontend)
        hass.http.register_view(GuestPageView(hass, files))
        hass.http.register_view(GuestAssetView(hass, files))
        hass.http.register_view(GuestApiView(hass))
        hass.data[_HTTP_REGISTERED] = True

    await manager.async_start()
    _register_services(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        manager: GuestAccessManager = hass.data.pop(DOMAIN)
        await manager.async_stop()
        hass.services.async_remove(DOMAIN, SERVICE_CREATE_INVITATION)
        hass.services.async_remove(DOMAIN, SERVICE_REVOKE_INVITATION)
    return unloaded


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


def _register_services(hass: HomeAssistant) -> None:
    async def create_invitation(call: ServiceCall) -> ServiceResponse:
        # Returns the link and the PIN to the caller (e.g. a script that sends them
        # to your phone). They are not stored anywhere in plain text.
        return await hass.data[DOMAIN].async_create_invitation()

    async def revoke_invitation(call: ServiceCall) -> None:
        await hass.data[DOMAIN].async_revoke_invitation()

    hass.services.async_register(
        DOMAIN,
        SERVICE_CREATE_INVITATION,
        create_invitation,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(DOMAIN, SERVICE_REVOKE_INVITATION, revoke_invitation)
