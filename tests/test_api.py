"""HTTP layer: request shapes and error mapping."""
from datetime import date

import pytest

from custom_components.hearthcycle.api import (
    HearthCycleAuthError,
    HearthCycleClient,
    HearthCycleConflictError,
    HearthCycleScopeError,
)

BASE = "http://hearthcycle.test"


@pytest.fixture
async def api(hass, aioclient_mock):
    return HearthCycleClient(aioclient_mock.create_session(hass.loop), BASE, "ovk_x")


async def test_get_days(api, aioclient_mock):
    aioclient_mock.get(f"{BASE}/api/v1/days?from=2026-01-01&to=2026-02-01", json=[{"date": "2026-01-02"}])
    assert await api.async_get_days(date(2026, 1, 1), date(2026, 2, 1)) == [{"date": "2026-01-02"}]
    headers = aioclient_mock.mock_calls[0][3]
    assert headers["Authorization"] == "Bearer ovk_x"


async def test_set_period_sends_only_period_fields(api, aioclient_mock):
    aioclient_mock.patch(f"{BASE}/api/v1/days/2026-12-14", json={})
    await api.async_set_period(date(2026, 12, 14), True, "light")
    assert aioclient_mock.mock_calls[0][2] == {"is_period": True, "flow": "light"}
    await api.async_set_period(date(2026, 12, 14), False, "light")
    assert aioclient_mock.mock_calls[1][2] == {"is_period": False}


async def test_cycle_start_form(api, aioclient_mock):
    aioclient_mock.post(f"{BASE}/api/v1/days/2026-12-14/cycle-start", json={"ok": True})
    await api.async_mark_cycle_start(date(2026, 12, 14), mark_uncertain=True)
    assert aioclient_mock.mock_calls[0][2] == {"replace_existing": "false", "mark_uncertain": "true"}


@pytest.mark.parametrize(
    ("status", "exc"),
    [(401, HearthCycleAuthError), (403, HearthCycleScopeError), (409, HearthCycleConflictError)],
)
async def test_error_mapping(api, aioclient_mock, status, exc):
    aioclient_mock.patch(
        f"{BASE}/api/v1/days/2026-12-14",
        status=status,
        json={"error": "x", "error_detail": {"key": "cycle start replace required"}},
    )
    with pytest.raises(exc) as err:
        await api.async_set_period(date(2026, 12, 14), True)
    if status != 401:
        assert err.value.key == "cycle start replace required"



async def test_requests_name_timezone_and_source(api, aioclient_mock):
    api._timezone = "America/Chicago"
    aioclient_mock.get(f"{BASE}/api/v1/stats/overview", json={})
    await api.async_get_stats_overview()
    headers = aioclient_mock.mock_calls[-1][3]
    assert headers["X-Timezone"] == "America/Chicago"
    assert headers["X-Source"] == "Home Assistant"


async def test_current_key_is_none_on_an_older_server(api, aioclient_mock):
    aioclient_mock.get(f"{BASE}/api/v1/api-key/current", status=403, json={"error": "api key route"})
    assert await api.async_get_current_key() is None
