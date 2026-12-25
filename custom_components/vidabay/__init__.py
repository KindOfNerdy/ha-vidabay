"""The VidaBay Snap Dock integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN
from .device import VidaBayDock
from .frontend import async_setup_frontend
from .services import async_setup_services

PLATFORMS = [
    Platform.BUTTON,
    Platform.IMAGE,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.TEXT,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type VidaBayConfigEntry = ConfigEntry[VidaBayDock]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the integration's actions and its dashboard card."""
    async_setup_services(hass)
    await async_setup_frontend(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: VidaBayConfigEntry) -> bool:
    """Set up a dock."""
    dock = VidaBayDock(hass, entry)
    entry.runtime_data = dock
    dock.async_start()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: VidaBayConfigEntry) -> bool:
    """Unload a dock."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
