"""DataUpdateCoordinator for HearthCycle."""
from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import HearthCycleApiError, HearthCycleAuthError, HearthCycleClient
from .const import DEFAULT_SCAN_INTERVAL_MINUTES, DOMAIN, HISTORY_DAYS
from .insights import period_days

_LOGGER = logging.getLogger(__name__)


class HearthCycleDataUpdateCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Polls the stats overview and the period days on an interval.

    ``data`` is ``{"overview": {...}, "days": {iso_date: {...}}}``. ``days``
    holds only the period fields (see insights.period_days).
    """

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: HearthCycleClient) -> None:
        self.client = client
        self.entry = entry
        # From the key's scope when the server reports it; otherwise None until a
        # write tells us, and False once HearthCycle refused one as read-only.
        self.can_write: bool | None = None
        # The key's {id, name, scope} and the account, from /api-key/current.
        self.key_info: dict[str, Any] | None = None
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(minutes=DEFAULT_SCAN_INTERVAL_MINUTES),
        )

    async def _async_update_data(self) -> dict[str, Any]:
        today = dt_util.now().date()
        try:
            current = await self.client.async_get_current_key()
            if current:
                self.key_info = current
                scopes = current.get("scopes") or []
                self.can_write = "period" in scopes
            overview = await self.client.async_get_stats_overview()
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
                days = (self.data or {}).get("days", {})
        except HearthCycleAuthError as err:
            # A revoked or replaced key will not fix itself: start Home
            # Assistant's re-authentication flow instead of retrying forever.
            raise ConfigEntryAuthFailed(str(err)) from err
        except HearthCycleApiError as err:
            raise UpdateFailed(f"HearthCycle API error: {err}") from err
        except aiohttp.ClientError as err:
            raise UpdateFailed(f"Could not reach HearthCycle: {err}") from err
        return {"overview": overview or {}, "days": days}
