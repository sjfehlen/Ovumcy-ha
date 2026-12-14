"""The current HearthCycle API: change feed, day editor, forecasts, webhook."""
from datetime import timedelta
from unittest.mock import AsyncMock, patch

from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.hearthcycle.api import HearthCycleClient
from custom_components.hearthcycle.const import CONF_WEBHOOK_ID, DOMAIN
from custom_components.hearthcycle.insights import apply_changes, server_cycles

from .conftest import CURRENT_KEY


async def _setup(hass, entry):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return hass.data[DOMAIN][entry.entry_id]["coordinator"]


async def _result(ws, msg_id):
    while True:
        msg = await ws.receive_json()
        if msg["id"] == msg_id and msg["type"] == "result":
            return msg


def test_apply_changes_is_idempotent_and_handles_deletes():
    held = {"2026-12-13": {"period": True, "flow": "medium", "start": True, "uncertain": False}}
    feed = {
        "days": [
            {"date": "2026-12-14", "is_period": True, "flow": "light", "changed_by": "Home Assistant · Sam"},
            {"date": "2026-12-14", "is_period": True, "flow": "light"},
            {"date": "2026-12-13", "is_period": False, "mood": 3},
        ],
        "deleted": ["2026-12-01"],
        "reset": False,
    }
    result = apply_changes(held, feed)
    assert "2026-12-13" not in result  # no longer a period day
    assert result["2026-12-14"]["flow"] == "light"
    assert apply_changes(result, feed) == result
    assert apply_changes(result, {"days": [], "deleted": [], "reset": True}) == {}


def test_server_cycles_newest_first():
    raw = [
        {"start": "2026-11-15", "cycle_length": 28, "period_length": 3, "completed": True,
         "from_stored_start": True},
        {"start": "2026-12-13", "cycle_length": None, "days_so_far": 2, "period_length": 2, "completed": False},
    ]
    result = server_cycles(raw)
    assert result[0]["start"] == "2026-12-13" and result[0]["current"]
    assert result[1]["length"] == 28 and not result[1]["current"]
    assert result[1]["stored_start"] and not result[0]["stored_start"]


async def test_feed_polls_cheaply_and_rereads_on_change(hass, entry, modern):
    coordinator = await _setup(hass, entry)
    assert coordinator.has_feed is True
    assert modern.days.await_count == 0  # the feed replaces GET /days
    assert "2026-12-14" in coordinator.data["days"]
    reads = modern.overview.await_count

    # Nothing changed: only the feed is asked.
    modern.changes.return_value = {"days": [], "deleted": [], "reset": False, "cursor": "c2"}
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
    await hass.async_block_till_done()
    assert modern.changes.call_args.args == ("2026-12-14T12:00:00Z",)
    assert modern.overview.await_count == reads

    # A day changed: everything is re-read.
    modern.changes.return_value = {
        "days": [{"date": "2026-12-15", "is_period": True, "flow": "light"}],
        "deleted": [],
        "reset": False,
        "cursor": "c3",
    }
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=122))
    await hass.async_block_till_done()
    assert modern.overview.await_count == reads + 1
    assert coordinator.data["days"]["2026-12-15"]["flow"] == "light"


async def test_snapshot_carries_new_reads(hass, entry, modern, hass_ws_client):
    await _setup(hass, entry)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "hearthcycle/subscribe"})
    await _result(ws, 1)
    snap = (await ws.receive_json())["event"]
    assert snap["scopes"] == ["read", "period", "log"]
    assert snap["settings"]["week_starts_on"] == "sunday"
    assert snap["settings"]["temperature_unit"] == "f"
    assert snap["settings"]["tracking"]["show_cervical_mucus"] is False
    assert [s["id"] for s in snap["symptoms"]] == [1, 2] and snap["symptoms"][1]["archived"]
    assert snap["forecast"]["marks"]["2027-01-11"] == ["period", "window"]
    assert snap["forecast"]["disclaimer"] == "Estimates only."
    assert snap["cycles"][0]["start"] == "2026-12-13"  # HearthCycle's own list
    assert snap["pregnancy"] == {"active": False}


async def test_day_editor_reads_and_writes_with_user_label(hass, entry, modern, hass_ws_client):
    await _setup(hass, entry)
    modern.day.return_value = {"date": "2026-12-14", "mood": 4, "notes": "hi"}
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "hearthcycle/day", "date": "2026-12-14"})
    msg = await _result(ws, 1)
    assert msg["result"]["notes"] == "hi"

    seen = []

    async def update(self, day, fields):
        seen.append((self._source, str(day), fields))
        return {"date": str(day)}

    with patch.object(HearthCycleClient, "async_update_day", update):
        await ws.send_json(
            {
                "id": 2,
                "type": "hearthcycle/update_day",
                "date": "2026-12-14",
                "fields": {"mood": 5, "symptom_ids": [1], "notes": "ok", "is_period": False},
            }
        )
        msg = await _result(ws, 2)
    assert msg["success"], msg
    source, day, fields = seen[0]
    assert source.startswith("Home Assistant · ")
    assert fields == {"mood": 5, "symptom_ids": [1], "notes": "ok", "is_period": False, "flow": "none"}

    await ws.send_json(
        {"id": 3, "type": "hearthcycle/update_day", "date": "2026-12-14", "fields": {"mood": 9}}
    )
    assert not (await _result(ws, 3))["success"]


async def test_change_webhook_registered_with_manage_key(hass, entry, modern):
    await hass.config.async_update(internal_url="http://10.5.1.107:8123")
    modern.current_key.return_value = {**CURRENT_KEY, "scopes": ["read", "period", "log", "manage"]}
    coordinator = await _setup(hass, entry)
    webhook_id = entry.data[CONF_WEBHOOK_ID]
    url = modern.set_webhook.call_args.args[0]
    assert url == f"http://10.5.1.107:8123/api/webhook/{webhook_id}"

    # A notice only makes the coordinator ask the feed sooner.
    with patch.object(coordinator, "async_request_refresh", AsyncMock()) as refresh:

        handler = hass.data["webhook"][webhook_id].handler
        await handler(hass, webhook_id, None)
    refresh.assert_awaited_once()

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    modern.delete_webhook.assert_awaited_once()


async def test_no_webhook_without_manage(hass, entry, modern):
    await _setup(hass, entry)
    assert CONF_WEBHOOK_ID not in entry.data
    modern.set_webhook.assert_not_awaited()


async def test_name_defaults_to_display_name(hass, modern):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    with patch.object(HearthCycleClient, "async_test_connection", AsyncMock(return_value=CURRENT_KEY)):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"base_url": "http://10.5.1.57:30463", "api_key": "ovk_a"}
        )
        await hass.async_block_till_done()
    assert result["title"] == "HearthCycle (Sam)"
