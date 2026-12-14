"""Websocket API that feeds the HearthCycle panel.

The panel subscribes once and receives a full snapshot every time the
coordinator updates. Period writes (set_period, cycle_start,
unmark_cycle_start) need a period-scope key; the full day editor
(update_day) and pregnancy mode need a log-scope key. Each write is labelled
with the Home Assistant user who made it (X-Source), which HearthCycle shows
on the day.

Each account (config entry) lists the Home Assistant people who can see it;
an empty list means admins only. Every command here checks that list, not
only the sidebar: hiding an account in the panel alone would leave its data
one websocket call away.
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

from .api import HearthCycleApiError, HearthCycleAuthError, HearthCycleConflictError, HearthCycleScopeError
from .const import (
    CERVICAL_MUCUS,
    CONF_PEOPLE,
    DOMAIN,
    FLOWS,
    MOOD_MAX,
    PREGNANCY_TEST,
    SEX_ACTIVITY,
)
from .insights import cycles, predicted_period, server_cycles, summary

_LOGGER = logging.getLogger(__name__)

SIGNAL_UPDATED = f"{DOMAIN}_updated"

ERR_READ_ONLY = "read_only"
ERR_CONFLICT = "conflict"
ERR_REFUSED = "refused"
ERR_UNAVAILABLE = "unavailable"


def people(entry: ConfigEntry) -> list[str]:
    """The person entities allowed to see this account ([] = admins only)."""
    return list(entry.options.get(CONF_PEOPLE) or [])


def can_see(hass: HomeAssistant, entry: ConfigEntry, user) -> bool:
    """Whether this Home Assistant user may see this HearthCycle account."""
    allowed = people(entry)
    if not allowed:
        return user.is_admin
    for entity_id in allowed:
        state = hass.states.get(entity_id)
        if state is not None and state.attributes.get("user_id") == user.id:
            return True
    return False


def _entries(hass: HomeAssistant) -> list[ConfigEntry]:
    return hass.config_entries.async_entries(DOMAIN)


def _pick_entry(hass: HomeAssistant, entry_id: str | None, user) -> ConfigEntry | None:
    """The account to show: the one asked for if this user may see it, else
    the first loaded account they may see."""
    visible = [e for e in _entries(hass) if can_see(hass, e, user)]
    if entry_id:
        match = next((e for e in visible if e.entry_id == entry_id), None)
        if match is not None:
            return match
        # Removed, or no longer shared with this user: fall back.
    loaded = [e for e in visible if e.state is ConfigEntryState.LOADED]
    return (loaded or visible or [None])[0]


def _coordinator(hass: HomeAssistant, entry: ConfigEntry):
    stored = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    return stored["coordinator"] if stored else None


def snapshot(hass: HomeAssistant, entry: ConfigEntry | None, user) -> dict[str, Any]:
    """Everything the panel shows for one HearthCycle account."""
    if entry is None:
        # HearthCycle is set up, but no account is shared with this user.
        return {"loaded": False, "hidden": bool(_entries(hass))}
    coordinator = _coordinator(hass, entry)
    if coordinator is None or coordinator.data is None:
        return {"loaded": False}
    overview = coordinator.data.get("overview") or {}
    days = coordinator.data.get("days") or {}
    today = dt_util.now().date()
    data = coordinator.data
    cycle_list = (
        server_cycles(data["cycles"]) if data.get("cycles") is not None else cycles(days, today)
    )
    return {
        "loaded": True,
        "entry_id": entry.entry_id,
        "title": entry.title,
        "today": today.isoformat(),
        "can_write": coordinator.can_write,
        "key": (coordinator.key_info or {}).get("key"),
        "last_update_success": coordinator.last_update_success,
        "overview": overview,
        "days": days,
        "predicted": predicted_period(overview),
        "cycles": cycle_list,
        "summary": summary(cycle_list),
        "scopes": coordinator.scopes,
        "has_feed": bool(coordinator.has_feed),
        "settings": _settings(data.get("settings")),
        "symptoms": _symptoms(data.get("symptoms")),
        "forecast": _forecast(data.get("predictions")),
        "pregnancy": _pregnancy(data.get("pregnancy")),
        "accounts": [
            {"entry_id": e.entry_id, "title": e.title}
            for e in _entries(hass)
            if e.state is ConfigEntryState.LOADED and can_see(hass, e, user)
        ],
    }


def _settings(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    """What the panel needs from GET /users/current/settings."""
    if not raw:
        return None
    tracking = raw.get("tracking") or {}
    profile = raw.get("profile") or {}
    return {
        "tracking": {k: v for k, v in tracking.items() if k.startswith("show_")},
        "temperature_unit": tracking.get("temperature_unit") or "c",
        "week_starts_on": profile.get("week_starts_on") or "monday",
        "change_webhook": bool((raw.get("notifications") or {}).get("change_webhook_configured")),
    }


def _symptoms(raw: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
    """The symptoms the day editor offers: archived ones only show if logged."""
    if raw is None:
        return None
    return [
        {
            "id": item.get("id"),
            "name": item.get("name") or "",
            "icon": item.get("icon") or "",
            "color": item.get("color") or "",
            "archived": bool(item.get("archived_at")),
        }
        for item in raw
        if item.get("id")
    ]


_MARKS = (
    ("period_predicted", "period"),
    ("period_start_window", "window"),
    ("fertile", "fertile"),
    ("fertile_peak", "peak"),
    ("ovulation", "ovulation"),
    ("tentative_ovulation", "ovulation_tentative"),
)


def _forecast(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    """GET /predictions folded to {date: [marks]} plus the disclaimer."""
    if not raw:
        return None
    marks: dict[str, list[str]] = {}
    for day in raw.get("days") or []:
        found = [name for key, name in _MARKS if day.get(key)]
        if found and day.get("date"):
            marks[str(day["date"])[:10]] = found
    return {
        "from": raw.get("from"),
        "to": raw.get("to"),
        "marks": marks,
        "disclaimer": raw.get("disclaimer") or "",
    }


def _pregnancy(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    """GET /pregnancy for the Today card: status, this week, journal totals."""
    if not raw:
        return None
    status = raw.get("status") or {}
    if not status.get("active"):
        return {"active": False}
    return {
        **status,
        "this_week": raw.get("this_week"),
        "journal": raw.get("journal"),
        "disclaimer": raw.get("disclaimer") or "",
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
    websocket_api.async_register_command(hass, ws_unmark_cycle_start)
    websocket_api.async_register_command(hass, ws_pregnancy)
    websocket_api.async_register_command(hass, ws_day)
    websocket_api.async_register_command(hass, ws_update_day)


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/subscribe", vol.Optional("entry_id"): str}
)
@callback
def ws_subscribe(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Send a snapshot now and after every update."""
    wanted = msg.get("entry_id")
    user = connection.user

    @callback
    def _send() -> None:
        # Re-checked on every update, so un-sharing takes effect immediately.
        current = _pick_entry(hass, wanted, user)
        connection.send_message(
            websocket_api.event_message(msg["id"], snapshot(hass, current, user))
        )

    connection.subscriptions[msg["id"]] = async_dispatcher_connect(hass, SIGNAL_UPDATED, _send)
    connection.send_result(msg["id"])
    _send()


def _date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as err:
        raise vol.Invalid("not a date") from err


def source_label(user) -> str:
    """The X-Source label for a write: Home Assistant and who made it."""
    name = (getattr(user, "name", None) or "").strip()
    return f"Home Assistant · {name}" if name else "Home Assistant"


def _target(hass, connection, msg):
    """The entry and coordinator a command acts on, or None after an error."""
    entry = _pick_entry(hass, msg.get("entry_id"), connection.user)
    if entry is None or (msg.get("entry_id") and entry.entry_id != msg["entry_id"]):
        connection.send_error(
            msg["id"], websocket_api.ERR_UNAUTHORIZED, "This HearthCycle account isn't shared with you"
        )
        return None
    coordinator = _coordinator(hass, entry)
    if coordinator is None:
        connection.send_error(msg["id"], ERR_UNAVAILABLE, "HearthCycle isn't loaded")
        return None
    return entry, coordinator


async def _write(hass, connection, msg, action) -> None:
    """Run one write against the entry, refresh, and answer the panel."""
    target = _target(hass, connection, msg)
    if target is None:
        return
    entry, coordinator = target
    try:
        result = await action(coordinator.client.for_source(source_label(connection.user)))
    except HearthCycleScopeError:
        # With the key's scope known, one refused write (say pregnancy mode
        # with a period key) does not make the account read-only.
        if coordinator.key_info is None:
            coordinator.can_write = False
        connection.send_error(
            msg["id"],
            ERR_READ_ONLY,
            "This API key can't make that change. Create a key with a wider scope in HearthCycle ('period' for period days, 'log' for every other field and pregnancy mode) and enter it under the integration's Reconfigure.",
        )
        _notify(hass)
        return
    except HearthCycleConflictError as err:
        connection.send_error(msg["id"], ERR_CONFLICT, err.key or str(err))
        return
    except HearthCycleAuthError:
        connection.send_error(msg["id"], ERR_UNAVAILABLE, "HearthCycle rejected the API key")
        entry.async_start_reauth(hass)
        return
    except HearthCycleApiError as err:
        connection.send_error(msg["id"], ERR_REFUSED, err.key or str(err))
        return
    except aiohttp.ClientError as err:
        connection.send_error(msg["id"], ERR_UNAVAILABLE, f"Could not reach HearthCycle: {err}")
        return
    coordinator.can_write = True
    await coordinator.async_full_refresh()
    connection.send_result(msg["id"], result if isinstance(result, dict) else None)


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


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/unmark_cycle_start",
        vol.Optional("entry_id"): str,
        vol.Required("date"): _date,
    }
)
@websocket_api.async_response
async def ws_unmark_cycle_start(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Remove a day's cycle-start mark; its period and flow stay."""

    async def action(client):
        await client.async_unmark_cycle_start(msg["date"])

    await _write(hass, connection, msg, action)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/pregnancy",
        vol.Optional("entry_id"): str,
        vol.Required("active"): bool,
        vol.Optional("due_date"): _date,
        vol.Optional("last_period_start"): _date,
    }
)
@websocket_api.async_response
async def ws_pregnancy(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Turn pregnancy mode on (from a due date or last-period date) or off."""

    async def action(client):
        if msg["active"]:
            await client.async_start_pregnancy(
                due_date=msg.get("due_date"), last_period=msg.get("last_period_start")
            )
        else:
            await client.async_end_pregnancy()

    await _write(hass, connection, msg, action)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/day",
        vol.Optional("entry_id"): str,
        vol.Required("date"): _date,
    }
)
@websocket_api.async_response
async def ws_day(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """One day's full entry, for the day editor.

    Read on demand rather than kept in the snapshot, so notes and the rest of
    a day only travel when someone opens that day.
    """
    target = _target(hass, connection, msg)
    if target is None:
        return
    entry, coordinator = target
    try:
        day = await coordinator.client.async_get_day(msg["date"])
    except HearthCycleAuthError:
        connection.send_error(msg["id"], ERR_UNAVAILABLE, "HearthCycle rejected the API key")
        entry.async_start_reauth(hass)
        return
    except HearthCycleApiError as err:
        connection.send_error(msg["id"], ERR_REFUSED, err.key or str(err))
        return
    except aiohttp.ClientError as err:
        connection.send_error(msg["id"], ERR_UNAVAILABLE, f"Could not reach HearthCycle: {err}")
        return
    connection.send_result(msg["id"], day if isinstance(day, dict) else {})


_DAY_FIELDS = {
    vol.Optional("is_period"): bool,
    vol.Optional("flow"): vol.In(("none", *FLOWS)),
    vol.Optional("mood"): vol.All(vol.Coerce(int), vol.Range(min=0, max=MOOD_MAX)),
    vol.Optional("sex_activity"): vol.In(SEX_ACTIVITY),
    # In the account's display unit (°C or °F); None clears it.
    vol.Optional("bbt"): vol.Any(None, vol.All(vol.Coerce(float), vol.Range(min=0, max=120))),
    vol.Optional("cervical_mucus"): vol.In(CERVICAL_MUCUS),
    vol.Optional("pregnancy_test"): vol.In(PREGNANCY_TEST),
    vol.Optional("cycle_factor_keys"): vol.All(
        [vol.All(str, vol.Length(min=1, max=40))], vol.Length(max=20)
    ),
    vol.Optional("symptom_ids"): vol.All([vol.All(int, vol.Range(min=1))], vol.Length(max=100)),
    vol.Optional("notes"): vol.All(str, vol.Length(max=5000)),
}


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/update_day",
        vol.Optional("entry_id"): str,
        vol.Required("date"): _date,
        vol.Required("fields"): vol.All(vol.Schema(_DAY_FIELDS), vol.Length(min=1)),
    }
)
@websocket_api.async_response
async def ws_update_day(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Change any of a day's fields (log scope); the rest keep their values."""
    fields = dict(msg["fields"])
    if fields.get("is_period") is False:
        fields["flow"] = "none"

    async def action(client):
        return await client.async_update_day(msg["date"], fields)

    await _write(hass, connection, msg, action)
