"""Runtime state and behaviour of Guest Access Manager."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import logging
import secrets
import time as time_module
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import CALLBACK_TYPE, Context, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import (
    async_call_later,
    async_track_point_in_time,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import core
from .const import (
    ACTION_GATE,
    ACTION_LOCK,
    ACTION_UNLOCK,
    COMMAND_TIMEOUT,
    CONF_BASE_URL,
    CONF_DOOR_SENSOR,
    CONF_GATE_ENTITY,
    CONF_LOCK_ENTITY,
    CONF_NOTIFICATION_EVENT,
    CONF_RELOCK_MINUTES,
    CONF_SESSION_MINUTES,
    DEFAULT_NOTIFICATION_EVENT,
    DEFAULT_RELOCK_MINUTES,
    DEFAULT_SESSION_MINUTES,
    GATE_PULSE_SECONDS,
    LEAKED_LINK_FAILURES,
    LEAKED_LINK_PAUSE_SECONDS,
    STATE_CONFIRM_TIMEOUT,
    STATUS_REFRESH_SECONDS,
    STORAGE_KEY,
    STORAGE_VERSION,
)

_LOGGER = logging.getLogger(__name__)

# Login results
LOGIN_OK = "ok"
LOGIN_DENIED = "denied"
LOGIN_WAIT = "wait"

# Lock states (plain strings; the old homeassistant.const names were removed).
STATE_LOCKED = "locked"
STATE_UNLOCKED = "unlocked"
STATE_OPEN = "open"

MAX_SESSIONS = 10
DOOR_CLOSED_RELOCK_DELAY = 5  # seconds after the door closes before a delayed relock

# Notification texts sent with the notification event (owner-facing).
_MESSAGES: dict[str, dict[str, tuple[str, str, str]]] = {
    "en": {
        "guest_unlock": (
            "Guest opened the door",
            "The door was unlocked from the guest portal.",
            "mdi:lock-open-variant",
        ),
        "guest_lock": (
            "Guest locked the door",
            "The door was locked from the guest portal.",
            "mdi:lock",
        ),
        "guest_gate": (
            "Guest opened the gate",
            "The gate was released from the guest portal.",
            "mdi:gate-open",
        ),
        "guest_action_failed": (
            "Guest action failed",
            "A guest action did not complete: {action}.",
            "mdi:lock-alert",
        ),
        "relock_done": (
            "Door locked automatically",
            "The door was locked {minutes} min after the guest opened it.",
            "mdi:lock-clock",
        ),
        "relock_failed": (
            "Automatic locking failed",
            "The door could not be locked after the guest visit.",
            "mdi:lock-alert",
        ),
        "relock_waiting_door": (
            "Door is open",
            "Automatic locking is waiting for the door to close.",
            "mdi:door-open",
        ),
        "suspicious_pin": (
            "Suspicious login attempts",
            "Many wrong PINs were entered with a valid guest link. Logins are paused for 15 min. Consider revoking the invitation.",
            "mdi:shield-alert",
        ),
    },
    "pl": {
        "guest_unlock": (
            "Gość otworzył drzwi",
            "Zamek został odryglowany z portalu gościa.",
            "mdi:lock-open-variant",
        ),
        "guest_lock": (
            "Gość zamknął drzwi",
            "Zamek został zaryglowany z portalu gościa.",
            "mdi:lock",
        ),
        "guest_gate": (
            "Gość otworzył furtkę",
            "Furtka została zwolniona z portalu gościa.",
            "mdi:gate-open",
        ),
        "guest_action_failed": (
            "Nieudana akcja gościa",
            "Akcja gościa nie powiodła się: {action}.",
            "mdi:lock-alert",
        ),
        "relock_done": (
            "Automatyczne zaryglowanie",
            "Zamek zaryglowano {minutes} min po otwarciu przez gościa.",
            "mdi:lock-clock",
        ),
        "relock_failed": (
            "Nieudane automatyczne ryglowanie",
            "Nie udało się zaryglować zamka po wizycie gościa.",
            "mdi:lock-alert",
        ),
        "relock_waiting_door": (
            "Drzwi są otwarte",
            "Automatyczne ryglowanie czeka na zamknięcie drzwi.",
            "mdi:door-open",
        ),
        "suspicious_pin": (
            "Podejrzane próby logowania",
            "Wpisano wiele błędnych PIN-ów z prawidłowym linkiem. Logowanie wstrzymane na 15 min. Rozważ unieważnienie zaproszenia.",
            "mdi:shield-alert",
        ),
    },
}


class GuestAccessManager:
    """Keeps the invitation, guest sessions and the automatic relock."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        config = {**entry.data, **entry.options}
        self.lock_entity: str = config[CONF_LOCK_ENTITY]
        self.door_sensor: str | None = config.get(CONF_DOOR_SENSOR) or None
        self.gate_entity: str | None = config.get(CONF_GATE_ENTITY) or None
        self.base_url: str = (config.get(CONF_BASE_URL) or "").rstrip("/")
        self.notification_event: str = (
            config.get(CONF_NOTIFICATION_EVENT) or DEFAULT_NOTIFICATION_EVENT
        )
        self.relock_minutes: int = int(
            config.get(CONF_RELOCK_MINUTES, DEFAULT_RELOCK_MINUTES)
        )
        self.session_minutes: int = int(
            config.get(CONF_SESSION_MINUTES, DEFAULT_SESSION_MINUTES)
        )

        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{STORAGE_KEY}.{entry.entry_id}"
        )
        self._data: dict[str, Any] = {}
        self._sessions: dict[str, float] = {}
        self._limiter = core.AttemptLimiter()
        self._leaked_failures = 0
        self._login_paused_until = 0.0
        self._listeners: list[CALLBACK_TYPE] = []
        self._unsubs: list[CALLBACK_TYPE] = []
        self._relock_unsub: CALLBACK_TYPE | None = None
        self._door_unsub: CALLBACK_TYPE | None = None
        self._door_delay_unsub: CALLBACK_TYPE | None = None
        self._command_lock = asyncio.Lock()

    # ------------------------------------------------------------------ #
    # Lifecycle
    # ------------------------------------------------------------------ #

    async def async_load(self) -> None:
        """Load persisted data."""
        self._data = await self._store.async_load() or {}

    async def async_start(self) -> None:
        """Start listeners and restore a pending relock."""
        self._unsubs.append(
            async_track_state_change_event(
                self.hass, [self.lock_entity], self._handle_lock_state
            )
        )
        self._unsubs.append(
            async_track_time_interval(
                self.hass, self._handle_tick, timedelta(seconds=STATUS_REFRESH_SECONDS)
            )
        )
        if relock_at := self._parse_dt(self._data.get("relock_at")):
            # Restart-safe: a relock that became due while HA was down runs soon.
            self._schedule_relock(
                max(relock_at, dt_util.utcnow() + timedelta(seconds=30))
            )

    async def async_stop(self) -> None:
        """Stop all listeners."""
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        self._cancel_relock(clear=False)

    @callback
    def async_add_listener(self, update: CALLBACK_TYPE) -> CALLBACK_TYPE:
        """Register an entity update callback; returns the remover."""
        self._listeners.append(update)

        @callback
        def _remove() -> None:
            self._listeners.remove(update)

        return _remove

    @callback
    def _notify_listeners(self) -> None:
        for update in list(self._listeners):
            update()

    # ------------------------------------------------------------------ #
    # Invitation settings
    # ------------------------------------------------------------------ #

    @staticmethod
    def _parse_dt(value: str | None) -> datetime | None:
        if not value:
            return None
        return dt_util.parse_datetime(value)

    @property
    def valid_from(self) -> datetime | None:
        """Start of the invitation."""
        return self._parse_dt(self._data.get("valid_from"))

    @property
    def valid_until(self) -> datetime | None:
        """End of the invitation."""
        return self._parse_dt(self._data.get("valid_until"))

    @property
    def access_hours(self) -> str:
        """Access hours as text, e.g. '08:00-10:00, 17:00-19:00' (empty = all day)."""
        return self._data.get("access_hours", "")

    @property
    def has_invitation(self) -> bool:
        """True when a link and a PIN exist."""
        return bool(self._data.get("token_hash") and self._data.get("pin_hash"))

    @property
    def relock_at(self) -> datetime | None:
        """When the automatic relock is due (if pending)."""
        return self._parse_dt(self._data.get("relock_at"))

    @property
    def last_guest_access(self) -> datetime | None:
        """Last successful guest action."""
        return self._parse_dt(self._data.get("last_guest_access"))

    @property
    def active_sessions(self) -> int:
        """Number of non-expired guest sessions."""
        self._prune_sessions()
        return len(self._sessions)

    def status(self) -> str:
        """Current access status."""
        try:
            ranges = core.parse_hours(self.access_hours)
        except ValueError:
            return core.STATUS_NONE
        return core.evaluate_status(
            dt_util.now(),
            self.has_invitation,
            self.valid_from,
            self.valid_until,
            ranges,
        )

    def portal_active(self) -> bool:
        """True when the public portal may answer at all."""
        return self.status() == core.STATUS_ACTIVE

    async def async_set_datetime(self, key: str, value: datetime) -> None:
        """Set valid_from / valid_until."""
        if key not in ("valid_from", "valid_until"):
            raise ValueError(key)
        self._data[key] = dt_util.as_utc(value).isoformat()
        await self._store.async_save(self._data)
        self._notify_listeners()

    async def async_set_access_hours(self, value: str) -> None:
        """Set access hours (validated)."""
        try:
            core.parse_hours(value)
        except ValueError as err:
            raise HomeAssistantError(
                "Invalid access hours. Use e.g. 08:00-10:00, 17:00-19:00 or leave empty."
            ) from err
        self._data["access_hours"] = value.strip()
        await self._store.async_save(self._data)
        self._notify_listeners()

    async def async_create_invitation(self) -> dict[str, Any]:
        """Create a new link and PIN. Invalidates the previous ones."""
        valid_from, valid_until = self.valid_from, self.valid_until
        if valid_from is None or valid_until is None:
            raise HomeAssistantError("Set 'Valid from' and 'Valid until' first.")
        if valid_until <= valid_from:
            raise HomeAssistantError("'Valid until' must be later than 'Valid from'.")
        if valid_until <= dt_util.utcnow():
            raise HomeAssistantError("'Valid until' is in the past.")
        if not self.base_url:
            raise HomeAssistantError(
                "Set the public portal URL in the integration options."
            )

        token = core.generate_token()
        pin = core.generate_pin()
        salt = core.generate_salt()
        pin_hash = await self.hass.async_add_executor_job(core.hash_pin, pin, salt)
        self._data.update(
            token_hash=core.hash_token(token),
            pin_hash=pin_hash,
            salt=salt,
            created=dt_util.utcnow().isoformat(),
        )
        await self._store.async_save(self._data)
        self._reset_auth_state()
        self._notify_listeners()
        return {
            "link": f"{self.base_url}/#t={token}",
            "pin": pin,
            "valid_from": dt_util.as_local(valid_from).isoformat(),
            "valid_until": dt_util.as_local(valid_until).isoformat(),
            "access_hours": self.access_hours,
        }

    async def async_revoke_invitation(self) -> None:
        """Remove the link and the PIN; ends all guest sessions."""
        for key in ("token_hash", "pin_hash", "salt", "created"):
            self._data.pop(key, None)
        await self._store.async_save(self._data)
        self._reset_auth_state()
        self._notify_listeners()

    def _reset_auth_state(self) -> None:
        self._sessions.clear()
        self._limiter.reset()
        self._leaked_failures = 0
        self._login_paused_until = 0.0

    # ------------------------------------------------------------------ #
    # Guest authentication
    # ------------------------------------------------------------------ #

    async def async_login(self, client: str, token: str, pin: str) -> tuple[str, Any]:
        """Check link + PIN. Returns (LOGIN_OK, (session, expires_ts)) or (LOGIN_*, retry_after)."""
        now = time_module.time()
        if now < self._login_paused_until:
            return LOGIN_WAIT, int(self._login_paused_until - now) + 1
        if retry := self._limiter.retry_after(client, now):
            return LOGIN_WAIT, retry

        token_ok = core.secure_equals(
            core.hash_token(token), self._data.get("token_hash")
        )
        # Always run the slow hash so timing does not reveal whether the link was valid.
        salt = self._data.get("salt") or core.generate_salt()
        pin_hash = await self.hass.async_add_executor_job(core.hash_pin, pin, salt)
        pin_ok = token_ok and core.secure_equals(pin_hash, self._data.get("pin_hash"))

        if pin_ok and self.portal_active():
            self._limiter.reset(client)
            return LOGIN_OK, self._create_session()

        self._limiter.register_failure(client, now)
        if token_ok:
            self._leaked_failures += 1
            if self._leaked_failures >= LEAKED_LINK_FAILURES:
                self._leaked_failures = 0
                self._login_paused_until = now + LEAKED_LINK_PAUSE_SECONDS
                self._fire_notification("suspicious_pin")
        return LOGIN_DENIED, self._limiter.retry_after(client, now)

    def _create_session(self) -> tuple[str, float]:
        self._prune_sessions()
        if len(self._sessions) >= MAX_SESSIONS:
            oldest = min(self._sessions, key=self._sessions.__getitem__)
            del self._sessions[oldest]
        expires = time_module.time() + self.session_minutes * 60
        if self.valid_until:
            expires = min(expires, self.valid_until.timestamp())
        session = secrets.token_urlsafe(32)
        self._sessions[session] = expires
        return session, expires

    def _prune_sessions(self) -> None:
        now = time_module.time()
        for session in [s for s, exp in self._sessions.items() if exp <= now]:
            del self._sessions[session]

    def session_expiry(self, session: str | None) -> float | None:
        """Expiry timestamp of a valid session, else None."""
        if not session or not self.portal_active():
            return None
        self._prune_sessions()
        return self._sessions.get(session)

    def guest_status(self) -> dict[str, Any]:
        """State shown on the guest page (no secrets, no other entities)."""
        lock = self.hass.states.get(self.lock_entity)
        door = self.hass.states.get(self.door_sensor) if self.door_sensor else None
        return {
            "lock": lock.state if lock else "unavailable",
            "door": door.state if door else None,
            "gate": self.gate_entity is not None,
        }

    # ------------------------------------------------------------------ #
    # Guest actions
    # ------------------------------------------------------------------ #

    async def async_guest_action(self, action: str) -> bool:
        """Run a guest action. Returns True when the device confirmed it."""
        if action == ACTION_UNLOCK:
            ok = await self._async_call_and_confirm(
                "lock", "unlock", self.lock_entity, {STATE_UNLOCKED, STATE_OPEN}
            )
            if ok:
                self._schedule_relock(
                    dt_util.utcnow() + timedelta(minutes=self.relock_minutes)
                )
        elif action == ACTION_LOCK:
            ok = await self._async_call_and_confirm(
                "lock", "lock", self.lock_entity, {STATE_LOCKED}
            )
        elif action == ACTION_GATE and self.gate_entity:
            ok = await self._async_release_gate()
        else:
            return False

        if ok:
            self._data["last_guest_access"] = dt_util.utcnow().isoformat()
            self._store.async_delay_save(lambda: self._data, 2)
            self._fire_notification(f"guest_{action}")
        else:
            self._fire_notification("guest_action_failed", action=action)
        self._notify_listeners()
        return ok

    async def _async_release_gate(self) -> bool:
        entity = self.gate_entity
        assert entity is not None
        domain = entity.split(".", 1)[0]
        if domain == "button":
            return await self._async_call_and_confirm(domain, "press", entity, None)
        ok = await self._async_call_and_confirm(domain, "turn_on", entity, {STATE_ON})

        async def _release(_now: datetime) -> None:
            # Safety net in case the device has no auto-off configured.
            state = self.hass.states.get(entity)
            if state and state.state == STATE_ON:
                await self.hass.services.async_call(
                    domain, "turn_off", {"entity_id": entity}, blocking=False
                )

        async_call_later(self.hass, GATE_PULSE_SECONDS, _release)
        return ok

    async def _async_call_and_confirm(
        self, domain: str, service: str, entity_id: str, targets: set[str] | None
    ) -> bool:
        """Call a service and wait until the entity reports one of the target states."""
        async with self._command_lock:
            seen: asyncio.Future[bool] = self.hass.loop.create_future()

            @callback
            def _changed(event: Event) -> None:
                new_state = event.data.get("new_state")
                if (
                    targets
                    and new_state
                    and new_state.state in targets
                    and not seen.done()
                ):
                    seen.set_result(True)

            unsub = async_track_state_change_event(self.hass, [entity_id], _changed)
            try:
                try:
                    async with asyncio.timeout(COMMAND_TIMEOUT):
                        await self.hass.services.async_call(
                            domain,
                            service,
                            {"entity_id": entity_id},
                            blocking=True,
                            context=Context(),
                        )
                except (HomeAssistantError, TimeoutError) as err:
                    _LOGGER.warning(
                        "%s.%s on %s failed: %s", domain, service, entity_id, err
                    )
                if targets is None:
                    return True
                state = self.hass.states.get(entity_id)
                if state and state.state in targets:
                    return True
                try:
                    async with asyncio.timeout(STATE_CONFIRM_TIMEOUT):
                        return await seen
                except TimeoutError:
                    return False
            finally:
                unsub()

    # ------------------------------------------------------------------ #
    # Automatic relock (only after a guest unlock)
    # ------------------------------------------------------------------ #

    def _schedule_relock(self, when: datetime) -> None:
        self._cancel_relock(clear=False)
        self._data["relock_at"] = dt_util.as_utc(when).isoformat()
        self._store.async_delay_save(lambda: self._data, 2)
        self._relock_unsub = async_track_point_in_time(
            self.hass, self._handle_relock_due, when
        )
        self._notify_listeners()

    @callback
    def _cancel_relock(self, clear: bool = True) -> None:
        for attr in ("_relock_unsub", "_door_unsub", "_door_delay_unsub"):
            if unsub := getattr(self, attr):
                unsub()
                setattr(self, attr, None)
        if clear and self._data.pop("relock_at", None) is not None:
            self._store.async_delay_save(lambda: self._data, 2)
            self._notify_listeners()

    async def _handle_relock_due(self, _now: datetime) -> None:
        self._relock_unsub = None
        await self._async_relock()

    async def _async_relock(self) -> None:
        lock = self.hass.states.get(self.lock_entity)
        if lock and lock.state == STATE_LOCKED:
            self._cancel_relock()
            return
        door = self.hass.states.get(self.door_sensor) if self.door_sensor else None
        if door and door.state == STATE_ON:
            if self._door_unsub is None:
                self._fire_notification("relock_waiting_door")
                self._door_unsub = async_track_state_change_event(
                    self.hass, [self.door_sensor], self._handle_door_state
                )
            return
        ok = await self._async_call_and_confirm(
            "lock", "lock", self.lock_entity, {STATE_LOCKED}
        )
        self._cancel_relock()
        if ok:
            self._fire_notification("relock_done", minutes=self.relock_minutes)
        else:
            self._fire_notification("relock_failed")

    @callback
    def _handle_door_state(self, event: Event) -> None:
        new_state = event.data.get("new_state")
        if new_state is None or new_state.state != STATE_OFF:
            return
        if self._door_unsub:
            self._door_unsub()
            self._door_unsub = None

        async def _relock_later(_now: datetime) -> None:
            self._door_delay_unsub = None
            await self._async_relock()

        self._door_delay_unsub = async_call_later(
            self.hass, DOOR_CLOSED_RELOCK_DELAY, _relock_later
        )

    @callback
    def _handle_lock_state(self, event: Event) -> None:
        """Any lock (from any source) cancels a pending automatic relock."""
        new_state = event.data.get("new_state")
        if new_state and new_state.state == STATE_LOCKED and self.relock_at:
            self._cancel_relock()

    # ------------------------------------------------------------------ #
    # Misc
    # ------------------------------------------------------------------ #

    @callback
    def _handle_tick(self, _now: datetime) -> None:
        if not self.portal_active():
            self._sessions.clear()
        self._notify_listeners()

    @callback
    def _fire_notification(self, kind: str, **values: Any) -> None:
        lang = "pl" if (self.hass.config.language or "").startswith("pl") else "en"
        title, message, icon = _MESSAGES[lang][kind]
        self.hass.bus.async_fire(
            self.notification_event,
            {
                "type": kind,
                "title": title,
                "message": message.format(**values),
                "icon": icon,
            },
        )
