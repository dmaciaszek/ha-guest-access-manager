"""Config and options flow for Guest Access Manager."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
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
    DOMAIN,
)

_ENTITY_KEYS = (CONF_LOCK_ENTITY, CONF_DOOR_SENSOR, CONF_GATE_ENTITY)


def _schema(values: dict[str, Any]) -> vol.Schema:
    def suggested(key: str, default: Any = None) -> dict[str, Any]:
        value = values.get(key, default)
        return {"suggested_value": value} if value not in (None, "") else {}

    return vol.Schema(
        {
            vol.Required(CONF_LOCK_ENTITY, description=suggested(CONF_LOCK_ENTITY)): (
                selector.EntitySelector(selector.EntitySelectorConfig(domain="lock"))
            ),
            vol.Optional(CONF_DOOR_SENSOR, description=suggested(CONF_DOOR_SENSOR)): (
                selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="binary_sensor")
                )
            ),
            vol.Optional(CONF_GATE_ENTITY, description=suggested(CONF_GATE_ENTITY)): (
                selector.EntitySelector(
                    selector.EntitySelectorConfig(domain=["switch", "button"])
                )
            ),
            vol.Required(CONF_BASE_URL, description=suggested(CONF_BASE_URL)): (
                selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.URL)
                )
            ),
            vol.Required(
                CONF_NOTIFICATION_EVENT,
                description=suggested(
                    CONF_NOTIFICATION_EVENT, DEFAULT_NOTIFICATION_EVENT
                ),
            ): selector.TextSelector(),
            vol.Required(
                CONF_RELOCK_MINUTES,
                default=values.get(CONF_RELOCK_MINUTES, DEFAULT_RELOCK_MINUTES),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1,
                    max=240,
                    step=1,
                    unit_of_measurement="min",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_SESSION_MINUTES,
                default=values.get(CONF_SESSION_MINUTES, DEFAULT_SESSION_MINUTES),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1,
                    max=120,
                    step=1,
                    unit_of_measurement="min",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
        }
    )


def _validate(user_input: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    errors: dict[str, str] = {}
    data = dict(user_input)
    url = str(data.get(CONF_BASE_URL, "")).strip().rstrip("/")
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc or parsed.path or parsed.query:
        errors[CONF_BASE_URL] = "invalid_url"
    data[CONF_BASE_URL] = url
    data[CONF_NOTIFICATION_EVENT] = (
        str(data.get(CONF_NOTIFICATION_EVENT, "")).strip() or DEFAULT_NOTIFICATION_EVENT
    )
    data[CONF_RELOCK_MINUTES] = int(data[CONF_RELOCK_MINUTES])
    data[CONF_SESSION_MINUTES] = int(data[CONF_SESSION_MINUTES])
    return data, errors


def _split(data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Entities go to entry.data, everything else to entry.options."""
    entities = {key: data[key] for key in _ENTITY_KEYS if data.get(key)}
    options = {key: value for key, value in data.items() if key not in _ENTITY_KEYS}
    return entities, options


class GuestAccessConfigFlow(ConfigFlow, domain=DOMAIN):
    """Initial setup."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = _validate(user_input)
            if not errors:
                entities, options = _split(data)
                return self.async_create_entry(
                    title="Guest Access Manager", data=entities, options=options
                )
        return self.async_show_form(
            step_id="user", data_schema=_schema(user_input or {}), errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return GuestAccessOptionsFlow()


class GuestAccessOptionsFlow(OptionsFlow):
    """Change entities and settings later."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = _validate(user_input)
            if not errors:
                # Options override entry.data; cleared optional entities are stored as
                # None so they do not fall back to the values chosen during setup.
                return self.async_create_entry(
                    data={**data, **{key: data.get(key) for key in _ENTITY_KEYS}}
                )
        current = {**self.config_entry.data, **self.config_entry.options}
        return self.async_show_form(
            step_id="init", data_schema=_schema(user_input or current), errors=errors
        )
