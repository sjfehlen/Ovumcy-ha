"""Sidebar panel for the HearthCycle integration."""
from __future__ import annotations

import contextlib
import logging
from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

PANEL_URL = f"/api/{DOMAIN}"
PANEL_TITLE = "HearthCycle"
PANEL_ICON = "mdi:water-outline"
STATIC_REGISTERED = f"{DOMAIN}_static"


async def async_register_panel(hass: HomeAssistant, require_admin: bool) -> None:
    """Register (or re-register) the panel with the given visibility."""
    if not hass.data.get(STATIC_REGISTERED):
        await hass.http.async_register_static_paths(
            [
                StaticPathConfig(
                    f"{PANEL_URL}/static",
                    str(Path(__file__).parent / "panel" / "static"),
                    cache_headers=False,
                )
            ]
        )
        hass.data[STATIC_REGISTERED] = True

    existing = hass.data.get("frontend_panels", {}).get(DOMAIN)
    if existing is not None:
        if existing.require_admin == require_admin:
            return
        frontend.async_remove_panel(hass, DOMAIN)

    # Version in the module URL so browsers fetch the new panel after an update
    version = (await async_get_integration(hass, DOMAIN)).version or "0"
    await panel_custom.async_register_panel(
        hass=hass,
        frontend_url_path=DOMAIN,
        webcomponent_name="hearthcycle-panel",
        sidebar_title=PANEL_TITLE,
        sidebar_icon=PANEL_ICON,
        module_url=f"{PANEL_URL}/static/hearthcycle-panel.js?v={version}",
        embed_iframe=False,
        trust_external=False,
        require_admin=require_admin,
    )


def async_unregister_panel(hass: HomeAssistant) -> None:
    """Remove the panel from the sidebar."""
    with contextlib.suppress(KeyError, ValueError):
        frontend.async_remove_panel(hass, DOMAIN)
