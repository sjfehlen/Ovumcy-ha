"""Thin async client for the HearthCycle API, authenticated with a per-account API key.

HearthCycle accepts `Authorization: Bearer <key>` on a list of endpoints. Keys
carry one of four ordered scopes: `read` reaches the reads, `period` also logs
period days, `log` writes any day field and pregnancy mode, and `manage` also
changes notification settings. There is no login, no session cookie and no CSRF
token: every request names the key and is authorised by it alone. Keys are
created in HearthCycle under Settings → API keys and are shown once.

Every request names Home Assistant's timezone (X-Timezone) so "today" agrees
with HA, and labels its writes (X-Source) so HearthCycle shows who changed a day.

Endpoints referenced (see docs/openapi.yaml in HearthCycle):
  GET    /api/v1/api-key/current            - the account and the key's scope (read)
  GET    /api/v1/stats/overview             - cycle day/phase/predictions (read)
  GET    /api/v1/days?from=&to=             - logged days in a range (read)
  GET    /api/v1/changes?since=             - change feed (read)
  GET    /api/v1/cycles                     - cycle history (read)
  GET    /api/v1/predictions?from=&to=      - projected calendar (read)
  GET    /api/v1/users/current/settings     - cycle and tracking settings (read)
  GET    /api/v1/pregnancy                  - pregnancy status (read)
  PATCH  /api/v1/days/{date}                - period flag and flow (period), any field (log)
  POST   /api/v1/days/{date}/cycle-start    - mark a new cycle (period)
  DELETE /api/v1/days/{date}/cycle-start    - remove a cycle start, keep the period (period)
  PUT    /api/v1/users/current/pregnancy    - start pregnancy mode (log)
  DELETE /api/v1/users/current/pregnancy    - end pregnancy mode (log)
  GET    /api/v1/days/{date}                - one day's full entry (read)
  GET    /api/v1/symptoms                   - symptom names (read)
  POST   /api/v1/users/current/change-webhook - change notices to HA (manage)
  DELETE /api/v1/users/current/change-webhook - stop change notices (manage)
"""
from __future__ import annotations

from datetime import date
import logging
from typing import Any
from urllib.parse import urlparse

import aiohttp

from .const import API_KEY_PREFIX
from .resolver import StaticHostResolver

_LOGGER = logging.getLogger(__name__)


def build_session(hass, base_url: str, ip_override: str | None) -> aiohttp.ClientSession:
    """Build a client session, optionally pinning base_url's host to an IP.

    Without `ip_override`, uses Home Assistant's shared `async_create_clientsession`
    helper (closed by HA itself on shutdown). With it, connector customization is
    required, which that helper doesn't expose, so this returns a dedicated session
    the caller owns and must close (see `async_unload_entry` in __init__.py).
    """
    if not ip_override:
        from homeassistant.helpers.aiohttp_client import async_create_clientsession

        return async_create_clientsession(hass)

    hostname = urlparse(base_url).hostname
    if not hostname:
        raise ValueError(f"could not parse hostname out of base_url: {base_url}")
    connector = aiohttp.TCPConnector(resolver=StaticHostResolver(hostname, ip_override))
    return aiohttp.ClientSession(connector=connector)


def looks_like_api_key(value: str) -> bool:
    """Cheap shape check so an obviously wrong paste is caught before a request."""
    return value.startswith(API_KEY_PREFIX) and len(value) > len(API_KEY_PREFIX)


class HearthCycleAuthError(Exception):
    """Raised when the key is rejected (revoked, replaced, or never valid)."""


class HearthCycleApiError(Exception):
    """Raised for any other non-2xx response from the HearthCycle API.

    ``status`` is the HTTP status and ``key`` the stable error key from
    HearthCycle's error envelope, when it sent one.
    """

    def __init__(self, message: str, status: int | None = None, key: str | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.key = key


class HearthCycleScopeError(HearthCycleApiError):
    """A write was refused because the key is read-only (or onboarding is unfinished)."""


class HearthCycleConflictError(HearthCycleApiError):
    """The day already holds data that the write would overwrite (409)."""


class HearthCycleClient:
    """API-key client for a single HearthCycle account."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        base_url: str,
        api_key: str,
        *,
        timezone: str | None = None,
        source: str = "Home Assistant",
    ) -> None:
        self._session = session
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._timezone = timezone
        self._source = source

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        data: dict[str, str] | None = None,
    ) -> Any:
        headers = {
            "Accept": "application/json",
            "Authorization": f"Bearer {self._api_key}",
            "X-Source": self._source,
        }
        if self._timezone:
            headers["X-Timezone"] = self._timezone
        async with self._session.request(
            method,
            f"{self._base_url}{path}",
            headers=headers,
            params=params,
            json=json,
            data=data,
        ) as resp:
            if resp.status == 401:
                # HearthCycle answers an unknown, revoked and malformed key identically.
                raise HearthCycleAuthError("the API key was rejected (revoked, replaced or invalid)")
            if resp.status >= 400:
                key = await _error_key(resp)
                if resp.status == 403:
                    # A key reaches only the routes its scope allows: on a write
                    # this means the key is read-only.
                    raise HearthCycleScopeError(
                        f"HearthCycle refused the request: {key or 'forbidden'}", 403, key
                    )
                if resp.status == 409:
                    raise HearthCycleConflictError(
                        f"HearthCycle reported a conflict: {key or 'conflict'}", 409, key
                    )
                raise HearthCycleApiError(
                    f"HearthCycle answered {resp.status}: {key or resp.reason}", resp.status, key
                )
            return await resp.json(content_type=None)

    async def async_get_stats_overview(self) -> dict[str, Any]:
        """Fetch /api/v1/stats/overview — cycle day, phase, predictions."""
        return await self._request("GET", "/api/v1/stats/overview")

    async def async_get_days(self, start: date, end: date) -> list[dict[str, Any]]:
        """Fetch the logged days between two dates, inclusive (read scope)."""
        result = await self._request(
            "GET",
            "/api/v1/days",
            params={"from": start.isoformat(), "to": end.isoformat()},
        )
        return result if isinstance(result, list) else []

    async def async_set_period(
        self, day: date, is_period: bool, flow: str | None = None
    ) -> dict[str, Any]:
        """Set or clear the period flag (and flow) on one day (period scope).

        Only the period fields are sent, so mood, notes, symptoms and the rest
        of the day keep their stored values.
        """
        body: dict[str, Any] = {"is_period": is_period}
        if is_period and flow:
            body["flow"] = flow
        return await self._request("PATCH", f"/api/v1/days/{day.isoformat()}", json=body)

    async def async_mark_cycle_start(
        self, day: date, *, replace_existing: bool = False, mark_uncertain: bool = False
    ) -> None:
        """Mark a day as the first day of a new cycle (period scope)."""
        await self._request(
            "POST",
            f"/api/v1/days/{day.isoformat()}/cycle-start",
            data={
                "replace_existing": "true" if replace_existing else "false",
                "mark_uncertain": "true" if mark_uncertain else "false",
            },
        )

    async def async_unmark_cycle_start(self, day: date) -> None:
        """Remove a day's cycle-start mark, keeping its period and flow (period scope)."""
        await self._request("DELETE", f"/api/v1/days/{day.isoformat()}/cycle-start")

    async def async_update_day(self, day: date, fields: dict[str, Any]) -> dict[str, Any]:
        """Change any of a day's fields; the rest keep their values (log scope)."""
        return await self._request("PATCH", f"/api/v1/days/{day.isoformat()}", json=fields)

    async def async_get_current_key(self) -> dict[str, Any] | None:
        """The account and the key's id, name and scope, or None on an older server."""
        try:
            return await self._request("GET", "/api/v1/api-key/current")
        except HearthCycleApiError as err:
            if err.status in (403, 404, 405):
                return None
            raise

    async def async_get_changes(self, since: str | None = None) -> dict[str, Any]:
        """Days changed and dates deleted since a cursor (read scope)."""
        params = {"since": since} if since else None
        return await self._request("GET", "/api/v1/changes", params=params)

    async def async_get_cycles(self) -> list[dict[str, Any]]:
        """The owner's cycles, oldest first (read scope)."""
        result = await self._request("GET", "/api/v1/cycles")
        return result.get("cycles", []) if isinstance(result, dict) else []

    async def async_get_predictions(self, start: date, end: date) -> dict[str, Any]:
        """The projected calendar between two dates, inclusive (read scope)."""
        return await self._request(
            "GET",
            "/api/v1/predictions",
            params={"from": start.isoformat(), "to": end.isoformat()},
        )

    async def async_get_settings(self) -> dict[str, Any]:
        """The owner's cycle and tracking settings (read scope)."""
        return await self._request("GET", "/api/v1/users/current/settings")

    async def async_get_pregnancy(self) -> dict[str, Any]:
        """Pregnancy status, this week's card and journal totals (read scope)."""
        return await self._request("GET", "/api/v1/pregnancy")

    async def async_start_pregnancy(
        self, *, due_date: date | None = None, last_period: date | None = None
    ) -> None:
        """Turn pregnancy mode on from a due date or a last-period date (log scope)."""
        body: dict[str, str] = {}
        if due_date:
            body["due_date"] = due_date.isoformat()
        if last_period:
            body["last_period_start"] = last_period.isoformat()
        await self._request("PUT", "/api/v1/users/current/pregnancy", json=body)

    async def async_end_pregnancy(self) -> None:
        """Turn pregnancy mode off (log scope)."""
        await self._request("DELETE", "/api/v1/users/current/pregnancy")

    def for_source(self, label: str) -> "HearthCycleClient":
        """The same client, labelling its writes with ``label`` (X-Source).

        HearthCycle stores the label on the day it changed and shows it there,
        so a shared account shows which Home Assistant user logged what.
        """
        clone = object.__new__(HearthCycleClient)
        clone.__dict__.update(self.__dict__)
        clone._source = label[:60]
        return clone

    async def async_get_day(self, day: date) -> dict[str, Any]:
        """One day's full entry (read scope)."""
        return await self._request("GET", f"/api/v1/days/{day.isoformat()}")

    async def async_get_symptoms(self) -> list[dict[str, Any]]:
        """The owner's symptom list, archived ones included (read scope)."""
        result = await self._request("GET", "/api/v1/symptoms")
        if isinstance(result, dict):
            result = result.get("symptoms", [])
        return result if isinstance(result, list) else []

    async def async_set_change_webhook(self, url: str) -> None:
        """Ask HearthCycle to POST a change notice to ``url`` (manage scope)."""
        await self._request("POST", "/api/v1/users/current/change-webhook", json={"url": url})

    async def async_delete_change_webhook(self) -> None:
        """Turn HearthCycle's change notices off (manage scope)."""
        await self._request("DELETE", "/api/v1/users/current/change-webhook")

    async def async_test_connection(self) -> dict[str, Any] | None:
        """Used by the config flow to validate the key before saving.

        Answers the key's description on a server that has one, so the flow can
        name the account; falls back to the stats read on an older server.
        """
        current = await self.async_get_current_key()
        if current is None:
            await self.async_get_stats_overview()
        return current


async def _error_key(resp: aiohttp.ClientResponse) -> str | None:
    """The stable error key from HearthCycle's JSON error envelope, if any."""
    try:
        body = await resp.json(content_type=None)
    except (ValueError, aiohttp.ContentTypeError):
        return None
    if not isinstance(body, dict):
        return None
    detail = body.get("error_detail")
    if isinstance(detail, dict) and detail.get("key"):
        return str(detail["key"])
    error = body.get("error")
    return str(error) if error else None
