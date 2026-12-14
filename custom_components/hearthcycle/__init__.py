"""The HearthCycle integration."""
from __future__ import annotations

import logging

import aiohttp

from homeassistant.components import webhook
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed

from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .api import HearthCycleApiError, HearthCycleAuthError, HearthCycleClient, build_session
from .const import CONF_API_KEY, CONF_BASE_URL, CONF_IP_OVERRIDE, CONF_WEBHOOK_ID, DOMAIN
from .coordinator import HearthCycleDataUpdateCoordinator
from .panel import async_register_panel, async_unregister_panel
from .websocket_api import SIGNAL_UPDATED, async_register, people

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up HearthCycle from a config entry."""
    api_key = entry.data.get(CONF_API_KEY)
    if not api_key:
        # No key stored: ask for one through re-authentication.
        raise ConfigEntryAuthFailed("a HearthCycle API key is required")

    ip_override = entry.data.get(CONF_IP_OVERRIDE)
    # When ip_override is set, this session is self-owned (not HA's shared
    # one) and must be closed explicitly on unload, below.
    session = build_session(hass, entry.data[CONF_BASE_URL], ip_override)
    client = HearthCycleClient(
        session, entry.data[CONF_BASE_URL], api_key, timezone=hass.config.time_zone
    )

    coordinator = HearthCycleDataUpdateCoordinator(hass, entry, client)
    try:
        await coordinator.async_config_entry_first_refresh()
    except BaseException:
        # Setup failed (bad key, instance down): do not leak a session we own.
        if ip_override:
            await session.close()
        raise

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        "coordinator": coordinator,
        "session": session,
        "owns_session": bool(ip_override),
    }
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _setup_change_webhook(hass, entry, coordinator)

    # Panel: websocket feed, pushed on every coordinator update
    async_register(hass)
    await async_register_panel(hass, _panel_admin_only(hass))
    entry.async_on_unload(
        coordinator.async_add_listener(lambda: async_dispatcher_send(hass, SIGNAL_UPDATED))
    )
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    async_dispatcher_send(hass, SIGNAL_UPDATED)
    return True


def _setup_change_webhook(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: HearthCycleDataUpdateCoordinator
) -> None:
    """With a manage-scope key, have HearthCycle tell Home Assistant when a day changes.

    HearthCycle posts a notice with no health data in it and no signature, so
    the handler trusts nothing it carries: it only asks the change feed now
    instead of at the next minute's poll (debounced in the coordinator).
    """
    if not coordinator.has_scope("manage"):
        return
    webhook_id = entry.data.get(CONF_WEBHOOK_ID)
    if not webhook_id:
        webhook_id = webhook.async_generate_id()
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_WEBHOOK_ID: webhook_id}
        )

    async def _handle(hass: HomeAssistant, _webhook_id: str, _request) -> None:
        await coordinator.async_request_refresh()

    webhook.async_register(
        hass, DOMAIN, entry.title, webhook_id, _handle, allowed_methods=["POST"]
    )
    entry.async_on_unload(lambda: webhook.async_unregister(hass, webhook_id))

    async def _tell_hearthcycle() -> None:
        try:
            # HearthCycle usually shares the LAN with Home Assistant, so the
            # internal URL comes first.
            base = get_url(hass, allow_cloud=False, prefer_external=False)
        except NoURLAvailableError:
            _LOGGER.warning(
                "HearthCycle change notices are off: Home Assistant has no URL "
                "set (Settings → System → Network); polling every minute instead"
            )
            return
        try:
            await coordinator.client.async_set_change_webhook(
                f"{base}{webhook.async_generate_path(webhook_id)}"
            )
        except (HearthCycleApiError, HearthCycleAuthError, aiohttp.ClientError) as err:
            _LOGGER.warning("Could not register HearthCycle's change webhook: %s", err)

    entry.async_create_background_task(hass, _tell_hearthcycle(), "hearthcycle_change_webhook")


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Removing the account: stop HearthCycle posting to a webhook that is gone."""
    if not entry.data.get(CONF_WEBHOOK_ID) or not entry.data.get(CONF_API_KEY):
        return
    ip_override = entry.data.get(CONF_IP_OVERRIDE)
    session = build_session(hass, entry.data[CONF_BASE_URL], ip_override)
    try:
        await HearthCycleClient(
            session, entry.data[CONF_BASE_URL], entry.data[CONF_API_KEY]
        ).async_delete_change_webhook()
    except (HearthCycleApiError, HearthCycleAuthError, aiohttp.ClientError) as err:
        _LOGGER.debug("Could not remove HearthCycle's change webhook: %s", err)
    finally:
        if ip_override:
            await session.close()


def _panel_admin_only(hass: HomeAssistant) -> bool:
    """The sidebar entry is admin-only until some account is shared with people.

    Home Assistant can only hide a panel from non-admins as a whole; which
    accounts a user sees inside it is decided per account (websocket_api).
    """
    return not any(people(e) for e in hass.config_entries.async_entries(DOMAIN))


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await async_register_panel(hass, _panel_admin_only(hass))
    async_dispatcher_send(hass, SIGNAL_UPDATED)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        stored = hass.data[DOMAIN].pop(entry.entry_id)
        if stored["owns_session"]:
            await stored["session"].close()
        if not hass.data[DOMAIN]:
            async_unregister_panel(hass)
        async_dispatcher_send(hass, SIGNAL_UPDATED)
    return unload_ok
