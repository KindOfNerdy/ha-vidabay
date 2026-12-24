"""The image last prepared for the Snap (preview or sent)."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.image import ImageEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import VidaBayConfigEntry
from .device import VidaBayDock
from .entity import VidaBayEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VidaBayConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the preview image."""
    async_add_entities([PreviewImage(hass, entry.runtime_data, "preview")])


class PreviewImage(VidaBayEntity, ImageEntity):
    """Shows the Snap's picture in its four colours."""

    _attr_content_type = "image/png"

    def __init__(self, hass: HomeAssistant, dock: VidaBayDock, key: str) -> None:
        """Set up both base classes."""
        VidaBayEntity.__init__(self, dock, key)
        ImageEntity.__init__(self, hass)

    @property
    def image_last_updated(self) -> datetime | None:
        """When the picture last changed."""
        return self.dock.picture_updated

    async def async_image(self) -> bytes | None:
        """The picture as PNG."""
        return self.dock.picture
