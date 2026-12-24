"""Buttons: send a random image of the selected source, or the preview."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import VidaBayConfigEntry
from .entity import VidaBayEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VidaBayConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the send buttons."""
    dock = entry.runtime_data
    async_add_entities(
        [SendImageButton(dock, "send_image"), SendPreviewButton(dock, "send_preview")]
    )


class SendImageButton(VidaBayEntity, ButtonEntity):
    """Send a random image; the status sensor shows how it went."""

    @property
    def available(self) -> bool:
        """Available while the dock can be reached."""
        return self.dock.available

    async def async_press(self) -> None:
        """Start sending in the background."""
        await self.dock.async_start_random()


class SendPreviewButton(SendImageButton):
    """Send the photo of the preview again, e.g. after changing a setting."""

    async def async_press(self) -> None:
        """Start sending in the background."""
        await self.dock.async_send_preview()
