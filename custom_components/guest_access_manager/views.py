"""Public HTTP views of the guest portal.

Every view answers 404 unless an invitation is currently active (inside its dates
and access hours), so outside those windows the portal looks like it does not exist.
"""

from __future__ import annotations

from datetime import UTC, datetime
import json
from typing import Any

from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant

from .const import (
    ACTION_GATE,
    ACTION_LOCK,
    ACTION_UNLOCK,
    API_ENDPOINTS,
    ASSETS,
    DOMAIN,
    MAX_BODY_BYTES,
    URL_API,
    URL_ASSET,
    URL_PAGE,
)
from .manager import LOGIN_OK, LOGIN_WAIT, GuestAccessManager

_SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "X-Robots-Tag": "noindex, nofollow",
}
_PAGE_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
SESSION_HEADER = "X-Guest-Session"
_GUEST_ACTIONS = (ACTION_UNLOCK, ACTION_LOCK, ACTION_GATE)
_MAX_TOKEN_LEN = 128
_MAX_PIN_LEN = 12


def _not_found() -> web.Response:
    return web.Response(status=404, text="404: Not Found", headers=_SECURITY_HEADERS)


def _json(data: dict[str, Any], status: int = 200) -> web.Response:
    return web.json_response(data, status=status, headers=_SECURITY_HEADERS)


def _active_manager(hass: HomeAssistant) -> GuestAccessManager | None:
    manager: GuestAccessManager | None = hass.data.get(DOMAIN)
    if manager is None or not manager.portal_active():
        return None
    return manager


class GuestPageView(HomeAssistantView):
    """Serves the guest page."""

    url = URL_PAGE
    name = f"{DOMAIN}:page"
    requires_auth = False

    def __init__(self, hass: HomeAssistant, files: dict[str, bytes]) -> None:
        self._hass = hass
        self._files = files

    async def get(self, request: web.Request) -> web.Response:
        if _active_manager(self._hass) is None:
            return _not_found()
        return web.Response(
            body=self._files["index.html"],
            content_type="text/html",
            charset="utf-8",
            headers={**_SECURITY_HEADERS, "Content-Security-Policy": _PAGE_CSP},
        )


class GuestAssetView(HomeAssistantView):
    """Serves the page's script and stylesheet (whitelisted names only)."""

    url = URL_ASSET
    name = f"{DOMAIN}:asset"
    requires_auth = False

    def __init__(self, hass: HomeAssistant, files: dict[str, bytes]) -> None:
        self._hass = hass
        self._files = files

    async def get(self, request: web.Request, asset: str) -> web.Response:
        if asset not in ASSETS or _active_manager(self._hass) is None:
            return _not_found()
        return web.Response(
            body=self._files[asset],
            content_type=ASSETS[asset],
            charset="utf-8",
            headers=_SECURITY_HEADERS,
        )


class GuestApiView(HomeAssistantView):
    """JSON API: login, status, action."""

    url = URL_API
    name = f"{DOMAIN}:api"
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass

    async def post(self, request: web.Request, endpoint: str) -> web.Response:
        manager = _active_manager(self._hass)
        if manager is None or endpoint not in API_ENDPOINTS:
            return _not_found()

        raw = await request.content.read(MAX_BODY_BYTES + 1)
        if len(raw) > MAX_BODY_BYTES:
            return _json({"error": "too_large"}, 413)
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            return _json({"error": "bad_request"}, 400)
        if not isinstance(body, dict):
            return _json({"error": "bad_request"}, 400)

        if endpoint == "login":
            return await self._login(manager, request, body)

        # A custom header (not Authorization) keeps guest sessions fully separate from
        # Home Assistant's own authentication.
        session = request.headers.get(SESSION_HEADER)
        expires = manager.session_expiry(session)
        if expires is None:
            return _json({"error": "session"}, 401)

        if endpoint == "status":
            return _json({**manager.guest_status(), "expires_at": _iso(expires)})

        action = body.get("action")
        if action not in _GUEST_ACTIONS or (
            action == ACTION_GATE and not manager.gate_entity
        ):
            return _json({"error": "bad_request"}, 400)
        ok = await manager.async_guest_action(action)
        return _json({"ok": ok, **manager.guest_status(), "expires_at": _iso(expires)})

    async def _login(
        self, manager: GuestAccessManager, request: web.Request, body: dict[str, Any]
    ) -> web.Response:
        token, pin = body.get("token"), body.get("pin")
        if (
            not isinstance(token, str)
            or not isinstance(pin, str)
            or not 0 < len(token) <= _MAX_TOKEN_LEN
            or not 0 < len(pin) <= _MAX_PIN_LEN
            or not pin.isdigit()
        ):
            return _json({"error": "denied", "retry_after": 0}, 401)

        # request.remote is the real client address when HA trusts the reverse proxy.
        client = request.remote or "unknown"
        result, value = await manager.async_login(client, token, pin)
        if result == LOGIN_OK:
            session, expires = value
            return _json({"session": session, "expires_at": _iso(expires)})
        if result == LOGIN_WAIT:
            return _json({"error": "wait", "retry_after": value}, 429)
        return _json({"error": "denied", "retry_after": value}, 401)


def _iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, UTC).isoformat()
