"""Thin async client for the HearthCycle API, authenticated with a per-account API key.

HearthCycle (a split of Ovumcy, with the same API and per-account API keys)
accepts `Authorization: Bearer <key>` on a short list of endpoints. A
`read` key reaches the reads; a `period` key also logs period days. There
is no login, no session cookie and no CSRF token: every request names the key
and is authorised by it alone. A key is created in HearthCycle under
Settings → API key and is shown once.

Endpoints referenced (see docs/openapi.yaml in HearthCycle):
  GET   /api/v1/stats/overview             - cycle day/phase/predictions (read)
  GET   /api/v1/days?from=&to=             - logged days in a range (read)
  PATCH /api/v1/days/{date}                - period flag and flow only (period)
  POST  /api/v1/days/{date}/cycle-start    - mark a new cycle (period)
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

    def __init__(self, session: aiohttp.ClientSession, base_url: str, api_key: str) -> None:
        self._session = session
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key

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
        }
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

    async def async_test_connection(self) -> None:
        """Used by the config flow to validate the key before saving."""
        await self.async_get_stats_overview()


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
