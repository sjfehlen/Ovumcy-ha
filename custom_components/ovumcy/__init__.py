"""The Ovumcy integration."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed

from homeassistant.helpers.dispatcher import async_dispatcher_send

from .api import OvumcyClient, build_session
from .const import CONF_API_KEY, CONF_BASE_URL, CONF_IP_OVERRIDE, DOMAIN
from .coordinator import OvumcyDataUpdateCoordinator
from .panel import async_register_panel, async_unregister_panel
from .websocket_api import SIGNAL_UPDATED, async_register, people

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR]


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Move a v1 (email/password) entry to v2 (API key).

    A password cannot be turned into a key, so the stored credentials are
    dropped — the plaintext password should not stay in the config entry — and
    the entry asks for a key through Home Assistant's re-authentication flow.
    """
    if entry.version == 1:
        data = {k: v for k, v in entry.data.items() if k not in (CONF_EMAIL, CONF_PASSWORD)}
        hass.config_entries.async_update_entry(entry, data=data, version=2)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Ovumcy from a config entry."""
    api_key = entry.data.get(CONF_API_KEY)
    if not api_key:
        # A migrated entry has no key yet: ask for one.
        raise ConfigEntryAuthFailed("an Ovumcy API key is required")

    ip_override = entry.data.get(CONF_IP_OVERRIDE)
    # When ip_override is set, this session is self-owned (not HA's shared
    # one) and must be closed explicitly on unload, below.
    session = build_session(hass, entry.data[CONF_BASE_URL], ip_override)
    client = OvumcyClient(session, entry.data[CONF_BASE_URL], api_key)

    coordinator = OvumcyDataUpdateCoordinator(hass, entry, client)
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

    # Panel: websocket feed, pushed on every coordinator update
    async_register(hass)
    await async_register_panel(hass, _panel_admin_only(hass))
    entry.async_on_unload(
        coordinator.async_add_listener(lambda: async_dispatcher_send(hass, SIGNAL_UPDATED))
    )
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    async_dispatcher_send(hass, SIGNAL_UPDATED)
    return True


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
