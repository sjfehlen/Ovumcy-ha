"""Setup, sensors, panel and websocket."""
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.ovumcy.api import OvumcyScopeError
from custom_components.ovumcy.const import DOMAIN


def _state(hass, key):
    ent = er.async_get(hass).async_get_entity_id(
        "sensor" if key != "period_active" else "binary_sensor", DOMAIN, f"{{}}_{key}".format(hass.config_entries.async_entries(DOMAIN)[0].entry_id)
    )
    return hass.states.get(ent)


async def test_sensors_have_valid_states(hass: HomeAssistant, setup):
    assert _state(hass, "current_fertility").state == "outside_estimated_window"
    assert _state(hass, "next_period_start").state == "2027-01-11"
    assert _state(hass, "ovulation_date").state == "2026-12-28"
    assert _state(hass, "current_cycle_day").state == "2"
    assert _state(hass, "period_active").state == "on"


async def test_unknown_enum_value_is_unknown_not_unavailable(hass, entry, client):
    client.overview.return_value = {"current_phase": "something_new", "current_fertility": "maybe"}
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert _state(hass, "current_phase").state == "unknown"
    assert _state(hass, "current_fertility").state == "unknown"


async def test_panel_registered_admin_only_by_default(hass, setup):
    panel = hass.data["frontend_panels"][DOMAIN]
    assert panel.require_admin is True


async def test_options_make_panel_visible_to_everyone(hass, setup):
    result = await hass.config_entries.options.async_init(setup.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"admin_only": False}
    )
    await hass.async_block_till_done()
    assert result["type"] == "create_entry"
    assert hass.data["frontend_panels"][DOMAIN].require_admin is False


async def test_subscribe_sends_snapshot(hass, setup, hass_ws_client):
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "ovumcy/subscribe"})
    assert (await ws.receive_json())["success"]
    event = (await ws.receive_json())["event"]
    assert event["loaded"] is True
    assert event["overview"]["current_cycle_day"] == 2
    assert event["cycles"][1]["length"] == 28
    assert event["predicted"][0] == "2027-01-11"
    assert "notes" not in str(event)


async def test_non_admin_refused_when_admin_only(hass, setup, hass_ws_client, hass_admin_user):
    hass_admin_user.groups = []
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "ovumcy/subscribe"})
    msg = await ws.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "unauthorized"
    await ws.send_json({"id": 2, "type": "ovumcy/set_period", "date": "2026-12-14", "is_period": False})
    msg = await ws.receive_json()
    assert msg["error"]["code"] == "unauthorized"


async def test_set_period(hass, setup, client, hass_ws_client):
    ws = await hass_ws_client(hass)
    await ws.send_json(
        {"id": 1, "type": "ovumcy/set_period", "date": "2026-12-14", "is_period": True, "flow": "light"}
    )
    msg = await ws.receive_json()
    assert msg["success"], msg
    args = client.set_period.call_args.args
    assert str(args[0]) == "2026-12-14" and args[1] is True and args[2] == "light"


async def test_cycle_start_also_sets_period(hass, setup, client, hass_ws_client):
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "ovumcy/cycle_start", "date": "2026-12-14", "flow": "medium"})
    msg = await ws.receive_json()
    assert msg["success"], msg
    assert client.cycle_start.await_count == 1
    assert client.set_period.call_args.args[1:] == (True, "medium")


async def test_read_only_key(hass, setup, client, hass_ws_client):
    client.set_period.side_effect = OvumcyScopeError("forbidden", 403, "forbidden")
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "ovumcy/set_period", "date": "2026-12-14", "is_period": False})
    msg = await ws.receive_json()
    assert msg["error"]["code"] == "read_only"
    assert hass.data[DOMAIN][setup.entry_id]["coordinator"].can_write is False


async def test_reconfigure_replaces_key(hass, setup, client):
    from unittest.mock import AsyncMock, patch

    result = await setup.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    with patch("custom_components.ovumcy.api.OvumcyClient.async_test_connection", AsyncMock()):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"api_key": "ovk_period"}
        )
    assert result["reason"] == "reconfigure_successful"
    assert setup.data["api_key"] == "ovk_period"
