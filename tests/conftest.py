"""Fixtures for HearthCycle tests."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hearthcycle.api import HearthCycleApiError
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


MISSING = HearthCycleApiError("not found", 404)

SETTINGS = {
    "cycle": {"cycle_length": 28, "period_length": 5},
    "tracking": {
        "show_bbt": True,
        "show_cervical_mucus": False,
        "show_sex_chip": True,
        "show_cycle_factors": True,
        "show_notes_field": True,
        "temperature_unit": "f",
        "show_historical_phases": False,
    },
    "profile": {"display_name": "Sam", "week_starts_on": "sunday", "timezone": "America/Chicago"},
    "notifications": {"change_webhook_configured": False},
    "pregnancy": {"active": False},
}

SYMPTOMS = [
    {"id": 1, "name": "Cramps", "icon": "⚡", "color": "#E8474F", "archived_at": None},
    {"id": 2, "name": "Old one", "archived_at": "2026-01-01T00:00:00Z"},
]

PREDICTIONS = {
    "from": "2026-11-09",
    "to": "2027-06-17",
    "days": [
        {"date": "2027-01-11", "period_predicted": True, "period_start_window": True},
        {"date": "2026-12-27", "fertile": True, "fertile_peak": True, "ovulation": True},
    ],
    "periods": [],
    "fertile_windows": [],
    "ovulation_days": ["2026-12-27"],
    "disclaimer": "Estimates only.",
}

CYCLES = [
    {"start": "2026-11-15", "end": "2026-12-12", "cycle_length": 28, "period_length": 3,
     "completed": True, "uncertain": False},
    {"start": "2026-12-13", "end": None, "cycle_length": None, "days_so_far": 2,
     "period_length": 2, "completed": False, "uncertain": False},
]

CURRENT_KEY = {
    "account": {"display_name": "Sam", "timezone": "America/Chicago", "language": "en",
                "onboarding_completed": True},
    "key": {"id": 3, "name": "Home Assistant", "scope": "log", "created_at": "2026-12-14T00:00:00Z"},
    "scopes": ["read", "period", "log"],
    "request_timezone": "America/Chicago",
}


@pytest.fixture
def client():
    """Patch the API client methods used at runtime.

    By default the server is an older HearthCycle (no change feed, no
    /api-key/current); the ``modern`` fixture switches to the current API.
    """
    base = "custom_components.hearthcycle.api.HearthCycleClient"
    mocks = {
        "overview": ("async_get_stats_overview", AsyncMock(return_value=dict(OVERVIEW))),
        "days": ("async_get_days", AsyncMock(return_value=list(DAYS))),
        "set_period": ("async_set_period", AsyncMock(return_value={})),
        "cycle_start": ("async_mark_cycle_start", AsyncMock(return_value=None)),
        "unmark": ("async_unmark_cycle_start", AsyncMock(return_value=None)),
        "start_pregnancy": ("async_start_pregnancy", AsyncMock(return_value=None)),
        "end_pregnancy": ("async_end_pregnancy", AsyncMock(return_value=None)),
        # None is what an older HearthCycle without /api-key/current answers.
        "current_key": ("async_get_current_key", AsyncMock(return_value=None)),
        "changes": ("async_get_changes", AsyncMock(side_effect=MISSING)),
        "cycles": ("async_get_cycles", AsyncMock(side_effect=MISSING)),
        "settings": ("async_get_settings", AsyncMock(side_effect=MISSING)),
        "symptoms": ("async_get_symptoms", AsyncMock(side_effect=MISSING)),
        "pregnancy": ("async_get_pregnancy", AsyncMock(side_effect=MISSING)),
        "predictions": ("async_get_predictions", AsyncMock(side_effect=MISSING)),
        "day": ("async_get_day", AsyncMock(return_value={})),
        "update_day": ("async_update_day", AsyncMock(return_value={"date": "2026-12-14"})),
        "set_webhook": ("async_set_change_webhook", AsyncMock(return_value=None)),
        "delete_webhook": ("async_delete_change_webhook", AsyncMock(return_value=None)),
    }
    patches = [patch(f"{base}.{method}", mock) for method, mock in mocks.values()]
    for item in patches:
        item.start()
    try:
        yield SimpleNamespace(**{name: mock for name, (_, mock) in mocks.items()})
    finally:
        for item in patches:
            item.stop()


@pytest.fixture
def modern(client):
    """A current HearthCycle: change feed, key description and the newer reads."""
    client.current_key.return_value = CURRENT_KEY
    client.changes.side_effect = None
    client.changes.return_value = {"days": list(DAYS), "deleted": [], "reset": True,
                                   "cursor": "2026-12-14T12:00:00Z"}
    for name, value in (
        ("cycles", CYCLES), ("settings", SETTINGS), ("symptoms", SYMPTOMS),
        ("pregnancy", {"status": {"active": False}, "disclaimer": "x"}),
        ("predictions", PREDICTIONS),
    ):
        mock = getattr(client, name)
        mock.side_effect = None
        mock.return_value = value
    return client


@pytest.fixture
async def setup(hass, entry, client):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
