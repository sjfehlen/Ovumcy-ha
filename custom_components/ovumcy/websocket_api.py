"""Websocket API that feeds the Ovumcy panel.

The panel subscribes once and receives a full snapshot every time the
coordinator updates. Writes go through ovumcy/set_period and
ovumcy/cycle_start, which need a period-scope key.

When an entry's "admin only" option is on (the default), every command here
refuses non-admin users, not only the sidebar entry: hiding the panel alone
would leave the data one websocket call away.
"""
from __future__ import annotations

from datetime import date
import logging
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import (
    async_dispatcher_connect,
    async_dispatcher_send,
)
from homeassistant.util import dt as dt_util

from .api import OvumcyApiError, OvumcyAuthError, OvumcyConflictError, OvumcyScopeError
from .const import CONF_ADMIN_ONLY, DEFAULT_ADMIN_ONLY, DOMAIN, FLOWS
from .insights import cycles, predicted_period, summary

_LOGGER = logging.getLogger(__name__)

SIGNAL_UPDATED = f"{DOMAIN}_updated"

ERR_READ_ONLY = "read_only"
ERR_CONFLICT = "conflict"
ERR_REFUSED = "refused"
ERR_UNAVAILABLE = "unavailable"


def admin_only(entry: ConfigEntry) -> bool:
    return entry.options.get(CONF_ADMIN_ONLY, DEFAULT_ADMIN_ONLY)


def _entries(hass: HomeAssistant) -> list[ConfigEntry]:
    return hass.config_entries.async_entries(DOMAIN)


def _pick_entry(hass: HomeAssistant, entry_id: str | None) -> ConfigEntry | None:
    entries = _entries(hass)
    if entry_id:
        match = next((e for e in entries if e.entry_id == entry_id), None)
        if match is not None:
            return match
        # A remembered account that was since removed: fall back to the default.
    loaded = [e for e in entries if e.state is ConfigEntryState.LOADED]
    return (loaded or entries or [None])[0]


def _visible(entry: ConfigEntry, connection: websocket_api.ActiveConnection) -> bool:
    return connection.user.is_admin or not admin_only(entry)


def _coordinator(hass: HomeAssistant, entry: ConfigEntry):
    stored = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    return stored["coordinator"] if stored else None


def snapshot(hass: HomeAssistant, entry: ConfigEntry | None) -> dict[str, Any]:
    """Everything the panel shows for one Ovumcy account."""
    coordinator = _coordinator(hass, entry) if entry else None
    if coordinator is None or coordinator.data is None:
        return {"loaded": False}
    overview = coordinator.data.get("overview") or {}
    days = coordinator.data.get("days") or {}
    today = dt_util.now().date()
    cycle_list = cycles(days, today)
    return {
        "loaded": True,
        "entry_id": entry.entry_id,
        "title": entry.title,
        "today": today.isoformat(),
        "can_write": coordinator.can_write,
        "last_update_success": coordinator.last_update_success,
        "overview": overview,
        "days": days,
        "predicted": predicted_period(overview),
        "cycles": cycle_list,
        "summary": summary(cycle_list),
        "accounts": [
            {"entry_id": e.entry_id, "title": e.title}
            for e in _entries(hass)
            if e.state is ConfigEntryState.LOADED
        ],
    }


@callback
def async_register(hass: HomeAssistant) -> None:
    """Register the websocket commands (once per Home Assistant run)."""
    if hass.data.setdefault(f"{DOMAIN}_ws", False):
        return
    hass.data[f"{DOMAIN}_ws"] = True
    websocket_api.async_register_command(hass, ws_subscribe)
    websocket_api.async_register_command(hass, ws_set_period)
    websocket_api.async_register_command(hass, ws_cycle_start)


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/subscribe", vol.Optional("entry_id"): str}
)
@callback
def ws_subscribe(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Send a snapshot now and after every update."""
    wanted = msg.get("entry_id")
    entry = _pick_entry(hass, wanted)
    if entry is not None and not _visible(entry, connection):
        connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, "Admins only")
        return

    @callback
    def _send() -> None:
        current = _pick_entry(hass, wanted)
        if current is not None and not _visible(current, connection):
            connection.send_message(websocket_api.event_message(msg["id"], {"loaded": False, "hidden": True}))
            return
        connection.send_message(websocket_api.event_message(msg["id"], snapshot(hass, current)))

    connection.subscriptions[msg["id"]] = async_dispatcher_connect(hass, SIGNAL_UPDATED, _send)
    connection.send_result(msg["id"])
    _send()


def _date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as err:
        raise vol.Invalid("not a date") from err


async def _write(hass, connection, msg, action) -> None:
    """Run one write against the entry, refresh, and answer the panel."""
    entry = _pick_entry(hass, msg.get("entry_id"))
    coordinator = _coordinator(hass, entry) if entry else None
    if coordinator is None:
        connection.send_error(msg["id"], ERR_UNAVAILABLE, "Ovumcy isn't loaded")
        return
    if not _visible(entry, connection):
        connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, "Admins only")
        return
    try:
        await action(coordinator.client)
    except OvumcyScopeError:
        coordinator.can_write = False
        connection.send_error(
            msg["id"],
            ERR_READ_ONLY,
            "This API key is read-only. Generate a 'period' key in Ovumcy and enter it under the integration's Reconfigure.",
        )
        _notify(hass)
        return
    except OvumcyConflictError as err:
        connection.send_error(msg["id"], ERR_CONFLICT, err.key or str(err))
        return
    except OvumcyAuthError:
        connection.send_error(msg["id"], ERR_UNAVAILABLE, "Ovumcy rejected the API key")
        entry.async_start_reauth(hass)
        return
    except OvumcyApiError as err:
        connection.send_error(msg["id"], ERR_REFUSED, err.key or str(err))
        return
    except aiohttp.ClientError as err:
        connection.send_error(msg["id"], ERR_UNAVAILABLE, f"Could not reach Ovumcy: {err}")
        return
    coordinator.can_write = True
    await coordinator.async_refresh()
    connection.send_result(msg["id"])


@callback
def _notify(hass: HomeAssistant) -> None:
    async_dispatcher_send(hass, SIGNAL_UPDATED)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_period",
        vol.Optional("entry_id"): str,
        vol.Required("date"): _date,
        vol.Required("is_period"): bool,
        vol.Optional("flow"): vol.In(FLOWS),
    }
)
@websocket_api.async_response
async def ws_set_period(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Set or clear the period (and flow) on one day."""

    async def action(client):
        await client.async_set_period(msg["date"], msg["is_period"], msg.get("flow"))

    await _write(hass, connection, msg, action)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/cycle_start",
        vol.Optional("entry_id"): str,
        vol.Required("date"): _date,
        vol.Optional("flow"): vol.In(FLOWS),
        vol.Optional("replace_existing", default=False): bool,
        vol.Optional("mark_uncertain", default=False): bool,
    }
)
@websocket_api.async_response
async def ws_cycle_start(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Mark a day as a new cycle's first period day."""

    async def action(client):
        await client.async_mark_cycle_start(
            msg["date"],
            replace_existing=msg["replace_existing"],
            mark_uncertain=msg["mark_uncertain"],
        )
        # Make sure the day also reads as a period day, with the flow chosen.
        await client.async_set_period(msg["date"], True, msg.get("flow"))

    await _write(hass, connection, msg, action)
