"""Setup, sensors, panel and websocket."""
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.hearthcycle.api import HearthCycleScopeError
from custom_components.hearthcycle.const import DOMAIN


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


async def test_panel_admin_only_until_shared(hass, setup):
    assert hass.data["frontend_panels"][DOMAIN].require_admin is True
    await _share(hass, setup, ["person.partner"])
    assert hass.data["frontend_panels"][DOMAIN].require_admin is False
    await _share(hass, setup, [])
    assert hass.data["frontend_panels"][DOMAIN].require_admin is True


async def _share(hass, entry, people):
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"people": people})
    await hass.async_block_till_done()
    assert result["type"] == "create_entry"


async def test_subscribe_sends_snapshot(hass, setup, hass_ws_client):
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "hearthcycle/subscribe"})
    assert (await ws.receive_json())["success"]
    event = (await ws.receive_json())["event"]
    assert event["loaded"] is True
    assert event["overview"]["current_cycle_day"] == 2
    assert event["cycles"][1]["length"] == 28
    assert event["predicted"][0] == "2027-01-11"
    assert "notes" not in str(event)


async def _result(ws, msg_id):
    """The reply to one command, skipping subscription events in between."""
    while (msg := await ws.receive_json())["id"] != msg_id or msg["type"] != "result":
        pass
    return msg


async def _snapshot(ws, msg_id=1, **extra):
    await ws.send_json({"id": msg_id, "type": "hearthcycle/subscribe", **extra})
    assert (await ws.receive_json())["success"]
    return (await ws.receive_json())["event"]


async def test_unshared_account_is_admins_only(
    hass, setup, hass_ws_client, hass_read_only_access_token
):
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    event = await _snapshot(ws)
    assert event == {"loaded": False, "hidden": True}
    await ws.send_json({"id": 2, "type": "hearthcycle/set_period", "date": "2026-12-14", "is_period": False})
    assert (await ws.receive_json())["error"]["code"] == "unauthorized"


async def test_shared_with_people_only(
    hass, setup, client, hass_ws_client, hass_read_only_user, hass_read_only_access_token
):
    hass.states.async_set("person.partner", "home", {"user_id": hass_read_only_user.id})
    hass.states.async_set("person.other", "home", {"user_id": "someone-else"})
    await _share(hass, setup, ["person.other", "person.partner"])

    # The listed non-admin user sees it and can log
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    event = await _snapshot(ws)
    assert event["loaded"] is True and event["entry_id"] == setup.entry_id
    await ws.send_json({"id": 2, "type": "hearthcycle/set_period", "date": "2026-12-14", "is_period": False})
    assert (await _result(ws, 2))["success"]

    # An admin who isn't listed does not
    admin_ws = await hass_ws_client(hass)
    assert (await _snapshot(admin_ws))["hidden"] is True


async def test_each_user_sees_only_their_accounts(
    hass, setup, client, hass_ws_client, hass_read_only_user, hass_read_only_access_token
):
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    hass.states.async_set("person.partner", "home", {"user_id": hass_read_only_user.id})
    other = MockConfigEntry(
        domain=DOMAIN, version=1, title="HearthCycle (other)",
        data={"base_url": "http://x", "api_key": "ovk_2"}, unique_id="other",
    )
    other.add_to_hass(hass)
    assert await hass.config_entries.async_setup(other.entry_id)
    await hass.async_block_till_done()
    await _share(hass, other, ["person.partner"])

    ws = await hass_ws_client(hass, hass_read_only_access_token)
    event = await _snapshot(ws)
    assert event["entry_id"] == other.entry_id
    assert [a["entry_id"] for a in event["accounts"]] == [other.entry_id]
    # Asking for the unshared account falls back to the shared one...
    assert (await _snapshot(ws, 2, entry_id=setup.entry_id))["entry_id"] == other.entry_id
    # ...and writing to it is refused
    await ws.send_json(
        {"id": 3, "type": "hearthcycle/set_period", "entry_id": setup.entry_id, "date": "2026-12-14", "is_period": False}
    )
    assert (await _result(ws, 3))["error"]["code"] == "unauthorized"

    # The admin sees the unshared account (admins only) but not the shared one
    admin = await _snapshot(await hass_ws_client(hass))
    assert [a["entry_id"] for a in admin["accounts"]] == [setup.entry_id]


async def test_set_period(hass, setup, client, hass_ws_client):
    ws = await hass_ws_client(hass)
    await ws.send_json(
        {"id": 1, "type": "hearthcycle/set_period", "date": "2026-12-14", "is_period": True, "flow": "light"}
    )
    msg = await ws.receive_json()
    assert msg["success"], msg
    args = client.set_period.call_args.args
    assert str(args[0]) == "2026-12-14" and args[1] is True and args[2] == "light"


async def test_cycle_start_also_sets_period(hass, setup, client, hass_ws_client):
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "hearthcycle/cycle_start", "date": "2026-12-14", "flow": "medium"})
    msg = await ws.receive_json()
    assert msg["success"], msg
    assert client.cycle_start.await_count == 1
    assert client.set_period.call_args.args[1:] == (True, "medium")


async def test_read_only_key(hass, setup, client, hass_ws_client):
    client.set_period.side_effect = HearthCycleScopeError("forbidden", 403, "forbidden")
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "hearthcycle/set_period", "date": "2026-12-14", "is_period": False})
    msg = await ws.receive_json()
    assert msg["error"]["code"] == "read_only"
    assert hass.data[DOMAIN][setup.entry_id]["coordinator"].can_write is False


async def test_reconfigure_replaces_key(hass, setup, client):
    from unittest.mock import AsyncMock, patch

    result = await setup.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    with patch("custom_components.hearthcycle.api.HearthCycleClient.async_test_connection", AsyncMock()):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"name": "10.5.1.57", "api_key": "ovk_period"}
        )
    assert result["reason"] == "reconfigure_successful"
    assert setup.data["api_key"] == "ovk_period"


async def test_setup_asks_for_a_name(hass, client):
    from unittest.mock import AsyncMock, patch

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    with patch("custom_components.hearthcycle.api.HearthCycleClient.async_test_connection", AsyncMock()):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"name": "Sam", "base_url": "http://10.5.1.57:30463/", "api_key": "ovk_a"},
        )
        await hass.async_block_till_done()
    assert result["title"] == "HearthCycle (Sam)"
    assert result["data"]["name"] == "Sam"
    assert hass.states.get("sensor.hearthcycle_sam_current_cycle_day").state == "2"

    # A second account on the same server can't reuse the name
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "sam", "base_url": "http://10.5.1.57:30463", "api_key": "ovk_b"}
    )
    assert result["errors"] == {"name": "name_in_use"}


async def test_rename_moves_device_and_entity_ids(hass, setup, client):
    from homeassistant.helpers import device_registry as dr

    registry = er.async_get(hass)
    # Entity IDs as they were created from the old title, plus one the user customised
    assert hass.states.get("sensor.hearthcycle_10_5_1_57_current_phase")
    registry.async_update_entity(
        "sensor.hearthcycle_10_5_1_57_luteal_phase_length", new_entity_id="sensor.my_luteal"
    )

    result = await setup.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"name": "Sam"})
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert setup.title == "HearthCycle (Sam)"
    assert setup.data["api_key"] == "ovk_test"  # key kept when left empty

    assert hass.states.get("sensor.hearthcycle_sam_current_phase").state == "menstrual"
    assert hass.states.get("binary_sensor.hearthcycle_sam_period_active").state == "on"
    assert hass.states.get("sensor.hearthcycle_10_5_1_57_current_phase") is None
    assert registry.async_get("sensor.my_luteal") is not None  # customised ID untouched
    device = next(iter(dr.async_entries_for_config_entry(dr.async_get(hass), setup.entry_id)))
    assert device.name == "HearthCycle (Sam)"


async def test_unmark_cycle_start(hass, setup, client, hass_ws_client):
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "hearthcycle/unmark_cycle_start", "date": "2026-12-14"})
    msg = await ws.receive_json()
    assert msg["success"], msg
    assert client.unmark.call_args.args[0].isoformat() == "2026-12-14"


async def test_pregnancy_on_and_off(hass, setup, client, hass_ws_client):
    ws = await hass_ws_client(hass)
    await ws.send_json(
        {"id": 1, "type": "hearthcycle/pregnancy", "active": True, "due_date": "2027-06-01"}
    )
    msg = await ws.receive_json()
    assert msg["success"], msg
    assert client.start_pregnancy.call_args.kwargs["due_date"].isoformat() == "2027-06-01"
    await ws.send_json({"id": 2, "type": "hearthcycle/pregnancy", "active": False})
    msg = await ws.receive_json()
    assert msg["success"], msg
    assert client.end_pregnancy.called


async def test_scope_from_key_sets_can_write(hass, entry, client):
    client.current_key.return_value = {
        "key": {"id": 1, "name": "Home Assistant", "scope": "period", "created_at": "2026-12-14T00:00:00Z"},
        "scopes": ["read", "period"],
        "account": {},
        "request_timezone": "America/Chicago",
    }
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    assert coordinator.can_write is True
    assert coordinator.key_info["key"]["name"] == "Home Assistant"
