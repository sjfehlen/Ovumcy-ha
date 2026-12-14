"""Config flow for HearthCycle.

Setup asks for the instance URL and an API key created in HearthCycle under
Settings → API key. The key is validated live against
GET /api/v1/stats/overview before the entry is created. A key that is later
revoked or replaced starts Home Assistant's re-authentication flow; a key can
also be swapped on purpose (for example read-only → period) with Reconfigure.
Options hold the people who can see the account in the panel.
"""
from __future__ import annotations

import hashlib
import logging
from collections.abc import Mapping
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.const import CONF_NAME
from homeassistant.helpers import entity_registry as er, selector
from homeassistant.util import slugify

from .api import (
    HearthCycleApiError,
    HearthCycleAuthError,
    HearthCycleClient,
    build_session,
    looks_like_api_key,
)
from .const import (
    CONF_API_KEY,
    CONF_BASE_URL,
    CONF_IP_OVERRIDE,
    CONF_PEOPLE,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

STEP_USER_SCHEMA = vol.Schema(
    {
        vol.Optional(CONF_NAME): str,
        vol.Required(CONF_BASE_URL): str,
        vol.Required(CONF_API_KEY): str,
        vol.Optional(CONF_IP_OVERRIDE): str,
    }
)


def entry_title(name: str) -> str:
    """The entry title, which is also the device name entity IDs start from."""
    return f"HearthCycle ({name})"


def account_name(entry: config_entries.ConfigEntry) -> str:
    """The name the user gave this account (older entries: their title)."""
    if entry.data.get(CONF_NAME):
        return entry.data[CONF_NAME]
    title = entry.title
    if title.startswith("HearthCycle (") and title.endswith(")"):
        return title[len("HearthCycle (") : -1]
    return title


def _name_taken(hass, name: str, exclude: str | None = None) -> bool:
    """Two accounts with one name would collide on entity IDs (…_2)."""
    wanted = slugify(name)
    return any(
        slugify(account_name(e)) == wanted
        for e in hass.config_entries.async_entries(DOMAIN)
        if e.entry_id != exclude
    )


@callback
def _rename_entity_ids(hass, entry: config_entries.ConfigEntry, old_title: str, new_title: str) -> None:
    """Move entity IDs that still use the old automatic prefix to the new one.

    IDs the user customised (not starting with the old prefix) are left alone,
    and so is any rename whose target ID is already taken.
    """
    old_prefix, new_prefix = f"{slugify(old_title)}_", f"{slugify(new_title)}_"
    if old_prefix == new_prefix:
        return
    registry = er.async_get(hass)
    for ent in er.async_entries_for_config_entry(registry, entry.entry_id):
        domain, object_id = ent.entity_id.split(".", 1)
        if not object_id.startswith(old_prefix):
            continue
        target = f"{domain}.{new_prefix}{object_id[len(old_prefix):]}"
        if registry.async_get(target) is not None or hass.states.get(target) is not None:
            _LOGGER.warning("Not renaming %s: %s already exists", ent.entity_id, target)
            continue
        registry.async_update_entity(ent.entity_id, new_entity_id=target)

STEP_REAUTH_SCHEMA = vol.Schema({vol.Required(CONF_API_KEY): str})


async def _validate_key(
    hass, base_url: str, api_key: str, ip_override: str | None
) -> str | None:
    """Return a config-flow error key, or None when the key works."""
    error, _ = await _check_key(hass, base_url, api_key, ip_override)
    return error


async def _check_key(
    hass, base_url: str, api_key: str, ip_override: str | None
) -> tuple[str | None, dict[str, Any] | None]:
    """Test the key: (error key or None, the server's /api-key/current answer)."""
    if not looks_like_api_key(api_key):
        return "invalid_key_format", None
    # A throwaway session just for the connection test; the integration's real
    # runtime session is created in __init__.py.
    session = build_session(hass, base_url, ip_override)
    current = None
    try:
        current = await HearthCycleClient(session, base_url, api_key).async_test_connection()
    except HearthCycleAuthError:
        return "invalid_auth", None
    except (HearthCycleApiError, aiohttp.ClientError) as err:
        # Log the real exception so a DNS failure, a TLS error and a refused
        # connection do not all look identical.
        _LOGGER.error(
            "HearthCycle connection test failed for %s (ip_override=%s): %r",
            base_url,
            ip_override,
            err,
        )
        return "cannot_connect", None
    finally:
        # build_session may have returned HA's shared session (not ours to
        # close) or a dedicated one (ip_override case) — only close what we own.
        if ip_override:
            await session.close()
    return None, current


class HearthCycleConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle the initial setup and re-authentication steps."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        return HearthCycleOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            base_url = user_input[CONF_BASE_URL].rstrip("/")
            api_key = user_input[CONF_API_KEY].strip()
            ip_override = user_input.get(CONF_IP_OVERRIDE) or None

            # One entry per instance and key. The key itself is never used as the
            # id: a short digest tells two accounts on one instance apart without
            # copying any of the secret into the registry.
            fingerprint = hashlib.sha256(api_key.encode()).hexdigest()[:12]
            await self.async_set_unique_id(f"{base_url}::{fingerprint}")
            self._abort_if_unique_id_configured()

            error, current = await _check_key(self.hass, base_url, api_key, ip_override)
            # An empty name takes the HearthCycle account's display name.
            name = (user_input.get(CONF_NAME) or "").strip()
            if not name and current:
                name = ((current.get("account") or {}).get("display_name") or "").strip()
            if error is not None:
                errors["base"] = error
            elif not name:
                errors[CONF_NAME] = "name_required"
            elif _name_taken(self.hass, name):
                errors[CONF_NAME] = "name_in_use"
            else:
                return self.async_create_entry(
                    title=entry_title(name),
                    data={
                        CONF_NAME: name,
                        CONF_BASE_URL: base_url,
                        CONF_API_KEY: api_key,
                        CONF_IP_OVERRIDE: ip_override,
                    },
                )

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(STEP_USER_SCHEMA, user_input or {}),
            errors=errors
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> config_entries.ConfigFlowResult:
        """Start re-authentication: the key was revoked, replaced or never set."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()

        if user_input is not None:
            api_key = user_input[CONF_API_KEY].strip()
            error = await _validate_key(
                self.hass,
                entry.data[CONF_BASE_URL],
                api_key,
                entry.data.get(CONF_IP_OVERRIDE),
            )
            if error is None:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_API_KEY: api_key}
                )
            errors["base"] = error

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=STEP_REAUTH_SCHEMA,
            description_placeholders={"base_url": entry.data[CONF_BASE_URL]},
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Rename the account and/or replace its API key (e.g. with a period key)."""
        errors: dict[str, str] = {}
        entry = self._get_reconfigure_entry()
        current_name = account_name(entry)

        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            api_key = (user_input.get(CONF_API_KEY) or "").strip()
            if not name:
                errors[CONF_NAME] = "name_required"
            elif _name_taken(self.hass, name, exclude=entry.entry_id):
                errors[CONF_NAME] = "name_in_use"
            elif api_key and (
                error := await _validate_key(
                    self.hass,
                    entry.data[CONF_BASE_URL],
                    api_key,
                    entry.data.get(CONF_IP_OVERRIDE),
                )
            ):
                errors["base"] = error
            else:
                updates: dict[str, Any] = {CONF_NAME: name}
                if api_key:
                    updates[CONF_API_KEY] = api_key
                new_title = entry_title(name)
                _rename_entity_ids(self.hass, entry, entry.title, new_title)
                return self.async_update_reload_and_abort(
                    entry, title=new_title, data_updates=updates
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_NAME, default=current_name): str,
                vol.Optional(CONF_API_KEY): str,
            }
        )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=schema,
            description_placeholders={"base_url": entry.data[CONF_BASE_URL]},
            errors=errors,
        )


class HearthCycleOptionsFlow(config_entries.OptionsFlowWithReload):
    """Who can see the account. Saving reloads the entry, which re-registers
    the panel (admin-only until some account is shared) and pushes a new
    snapshot to open panels."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                data={CONF_PEOPLE: list(user_input.get(CONF_PEOPLE) or [])}
            )
        current = list(self.config_entry.options.get(CONF_PEOPLE) or [])
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_PEOPLE, default=current): selector.EntitySelector(
                        selector.EntitySelectorConfig(domain="person", multiple=True)
                    )
                }
            ),
            description_placeholders={"account": self.config_entry.title},
        )
