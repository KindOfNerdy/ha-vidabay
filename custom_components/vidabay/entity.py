"""Base entity of the VidaBay integration."""

from __future__ import annotations

from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, MANUFACTURER, MODEL
from .device import VidaBayDock


class VidaBayEntity(Entity):
    """Entity bound to one dock, updated by the dock's listeners."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, dock: VidaBayDock, key: str) -> None:
        """Set ids and device info."""
        self.dock = dock
        self._attr_translation_key = key
        self._attr_unique_id = f"{dock.address}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, dock.address)},
            connections={(CONNECTION_BLUETOOTH, dock.address)},
            name=dock.name,
            manufacturer=MANUFACTURER,
            model=MODEL,
        )

    async def async_added_to_hass(self) -> None:
        """Follow the dock's changes."""
        await super().async_added_to_hass()
        self.async_on_remove(self.dock.async_add_listener(self.async_write_ha_state))
