"""Constants for Guest Access Manager."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "guest_access_manager"

# Config / options keys
CONF_LOCK_ENTITY: Final = "lock_entity"
CONF_DOOR_SENSOR: Final = "door_sensor"
CONF_GATE_ENTITY: Final = "gate_entity"
CONF_BASE_URL: Final = "base_url"
CONF_NOTIFICATION_EVENT: Final = "notification_event"
CONF_RELOCK_MINUTES: Final = "relock_minutes"
CONF_SESSION_MINUTES: Final = "session_minutes"

DEFAULT_NOTIFICATION_EVENT: Final = "guest_access_manager_notification"
DEFAULT_RELOCK_MINUTES: Final = 30
DEFAULT_SESSION_MINUTES: Final = 15

# Storage
STORAGE_KEY: Final = DOMAIN
STORAGE_VERSION: Final = 1

# HTTP paths (registered in Home Assistant's HTTP server)
URL_PAGE: Final = "/guest_access_manager/"
URL_ASSET: Final = "/guest_access_manager/{asset}"
URL_API: Final = "/api/guest_access_manager/{endpoint}"
ASSETS: Final = {
    "app.js": "application/javascript",
    "app.css": "text/css",
}
API_ENDPOINTS: Final = ("login", "status", "action")
MAX_BODY_BYTES: Final = 2048

# Actions available to a guest
ACTION_UNLOCK: Final = "unlock"
ACTION_LOCK: Final = "lock"
ACTION_GATE: Final = "gate"

# Timeouts (seconds)
COMMAND_TIMEOUT: Final = 30
STATE_CONFIRM_TIMEOUT: Final = 20
GATE_PULSE_SECONDS: Final = 2
STATUS_REFRESH_SECONDS: Final = 30

# Suspicious activity: wrong PINs entered with a VALID link
LEAKED_LINK_FAILURES: Final = 10
LEAKED_LINK_PAUSE_SECONDS: Final = 900

SERVICE_CREATE_INVITATION: Final = "create_invitation"
SERVICE_REVOKE_INVITATION: Final = "revoke_invitation"
