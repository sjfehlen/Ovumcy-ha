"""DataUpdateCoordinator for HearthCycle."""
from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import HearthCycleApiError, HearthCycleAuthError, HearthCycleClient
from .const import (
    CHANGES_INTERVAL_SECONDS,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DOMAIN,
    HISTORY_DAYS,
    PREDICTION_DAYS_AHEAD,
    PREDICTION_DAYS_BACK,
)
from .insights import apply_changes, period_days

_LOGGER = logging.getLogger(__name__)

# Statuses an older HearthCycle answers for a route it does not have.
_MISSING = (403, 404, 405)


class HearthCycleDataUpdateCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Keeps one HearthCycle account in step.

    On a server with the change feed it asks ``GET /changes`` every minute
    (a tiny read) and re-reads everything else only when a day changed, after
    a write, on a change notice (webhook), or hourly. On an older server it
    reads the overview and the days hourly, as before.

    ``data`` is ``{"overview", "days", "cycles", "predictions", "settings",
    "symptoms", "pregnancy"}``. ``days`` holds only the period fields (see
    insights.period_days); a day's other fields are read on demand.
    """

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: HearthCycleClient) -> None:
        self.client = client
        self.entry = entry
        # From the key's scope when the server reports it; otherwise None until a
        # write tells us, and False once HearthCycle refused one as read-only.
        self.can_write: bool | None = None
        # The key's {id, name, scope} and the account, from /api-key/current.
        self.key_info: dict[str, Any] | None = None
        # None until known; True on a server with GET /changes.
        self.has_feed: bool | None = None
        self._cursor: str | None = None
        self._full_at = None
        self._force_full = True
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=CHANGES_INTERVAL_SECONDS),
            request_refresh_debouncer=Debouncer(hass, _LOGGER, cooldown=2, immediate=False),
        )

    @property
    def scopes(self) -> list[str]:
        return list((self.key_info or {}).get("scopes") or [])

    def has_scope(self, scope: str) -> bool:
        """True when the key holds ``scope``; None-safe for an older server."""
        return scope in self.scopes

    async def async_full_refresh(self) -> None:
        """Re-read everything now (after a write, or a change notice)."""
        self._force_full = True
        await self.async_refresh()

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            return await self._update()
        except HearthCycleAuthError as err:
            # A revoked or replaced key will not fix itself: start Home
            # Assistant's re-authentication flow instead of retrying forever.
            raise ConfigEntryAuthFailed(str(err)) from err
        except HearthCycleApiError as err:
            raise UpdateFailed(f"HearthCycle API error: {err}") from err
        except aiohttp.ClientError as err:
            raise UpdateFailed(f"Could not reach HearthCycle: {err}") from err

    async def _update(self) -> dict[str, Any]:
        held = dict(self.data or {})
        now = dt_util.utcnow()
        full = (
            self._force_full
            or not held
            or self._full_at is None
            or now - self._full_at >= timedelta(minutes=DEFAULT_SCAN_INTERVAL_MINUTES)
        )
        days = held.get("days") or {}
        changed = False

        if self.has_feed is not False:
            try:
                feed = await self.client.async_get_changes(self._cursor)
            except HearthCycleApiError as err:
                if err.status not in _MISSING:
                    raise
                self.has_feed = False
            else:
                self.has_feed = True
                self._cursor = feed.get("cursor") or self._cursor
                new_days = apply_changes(days, feed)
                changed = new_days != days
                days = new_days

        if not (full or changed):
            return held

        self._force_full = False
        self._full_at = now
        today = dt_util.now().date()

        current = await self.client.async_get_current_key()
        if current:
            self.key_info = current
            self.can_write = "period" in self.scopes

        overview = await self.client.async_get_stats_overview()

        if self.has_feed is False:
            try:
                days = period_days(
                    await self.client.async_get_days(
                        today - timedelta(days=HISTORY_DAYS), today + timedelta(days=1)
                    )
                )
            except HearthCycleApiError as err:
                # An older HearthCycle build without GET /days: keep the sensors
                # working, and keep whatever days were read before.
                _LOGGER.debug("Could not read HearthCycle days: %s", err)

        data = {"overview": overview or {}, "days": days}
        # The newer reads: each optional, so an older server (or one read
        # failing) leaves the panel on what it had, or on its own derivations.
        extras = {
            "cycles": self.client.async_get_cycles,
            "settings": self.client.async_get_settings,
            "symptoms": self.client.async_get_symptoms,
            "pregnancy": self.client.async_get_pregnancy,
            "predictions": lambda: self.client.async_get_predictions(
                today - timedelta(days=PREDICTION_DAYS_BACK),
                today + timedelta(days=PREDICTION_DAYS_AHEAD),
            ),
        }
        for name, read in extras.items():
            if self.has_feed is False:
                data[name] = None
                continue
            try:
                data[name] = await read()
            except HearthCycleApiError as err:
                if err.status == 401:
                    raise
                _LOGGER.debug("Could not read HearthCycle %s: %s", name, err)
                data[name] = held.get(name)
        return data
