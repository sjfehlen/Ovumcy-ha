"""Fixtures for HearthCycle tests."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hearthcycle.const import CONF_API_KEY, CONF_BASE_URL, DOMAIN

OVERVIEW = {
    "current_cycle_day": 2,
    "current_phase": "menstrual",
    "current_fertility": "outside_estimated_window",
    "next_period_start": "2027-01-11",
    "ovulation_date": "2026-12-28T00:00:00Z",
    "fertility_window_start": "2026-12-23",
    "fertility_window_end": "2026-12-28",
    "average_cycle_length": 28.4,
    "average_period_length": 4.6,
    "luteal_phase": 14,
    "ovulation_confirmed": False,
}

DAYS = [
    {"date": "2026-11-15", "is_period": True, "cycle_start": True, "flow": "medium"},
    {"date": "2026-11-16", "is_period": True, "flow": "heavy", "notes": "private"},
    {"date": "2026-11-17", "is_period": True, "flow": "light"},
    {"date": "2026-11-20", "is_period": False, "mood": 3, "notes": "private"},
    {"date": "2026-12-13", "is_period": True, "cycle_start": True, "flow": "medium"},
    {"date": "2026-12-14", "is_period": True, "flow": "medium"},
]


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def fake_frontend(hass):
    """Record panel registrations instead of loading the real frontend."""
    hass.http = Mock(async_register_static_paths=AsyncMock())

    async def register(hass, **kwargs):
        hass.data.setdefault("frontend_panels", {})[kwargs["frontend_url_path"]] = SimpleNamespace(**kwargs)

    def remove(hass, path, **_):
        hass.data.get("frontend_panels", {}).pop(path)

    with (
        patch("custom_components.hearthcycle.panel.panel_custom.async_register_panel", side_effect=register),
        patch("custom_components.hearthcycle.panel.frontend.async_remove_panel", side_effect=remove),
    ):
        yield


@pytest.fixture
def entry(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=1,
        title="HearthCycle (10.5.1.57)",
        data={CONF_BASE_URL: "http://10.5.1.57:30463", CONF_API_KEY: "ovk_test"},
        unique_id="http://10.5.1.57:30463::abc",
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
def client():
    """Patch the API client methods used at runtime."""
    base = "custom_components.hearthcycle.api.HearthCycleClient"
    with (
        patch(f"{base}.async_get_stats_overview", AsyncMock(return_value=dict(OVERVIEW))) as overview,
        patch(f"{base}.async_get_days", AsyncMock(return_value=list(DAYS))) as days,
        patch(f"{base}.async_set_period", AsyncMock(return_value={})) as set_period,
        patch(f"{base}.async_mark_cycle_start", AsyncMock(return_value=None)) as cycle_start,
        patch(f"{base}.async_unmark_cycle_start", AsyncMock(return_value=None)) as unmark,
        patch(f"{base}.async_start_pregnancy", AsyncMock(return_value=None)) as start_pregnancy,
        patch(f"{base}.async_end_pregnancy", AsyncMock(return_value=None)) as end_pregnancy,
        # None is what an older HearthCycle without /api-key/current answers.
        patch(f"{base}.async_get_current_key", AsyncMock(return_value=None)) as current_key,
    ):
        yield type(
            "Mocks",
            (),
            {
                "overview": overview,
                "days": days,
                "set_period": set_period,
                "cycle_start": cycle_start,
                "unmark": unmark,
                "start_pregnancy": start_pregnancy,
                "end_pregnancy": end_pregnancy,
                "current_key": current_key,
            },
        )


@pytest.fixture
async def setup(hass, entry, client):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
