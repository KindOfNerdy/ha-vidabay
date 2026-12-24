"""Text and emoji the button puts on its random image."""

from __future__ import annotations

from homeassistant.components.text import RestoreText, TextMode
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import VidaBayConfigEntry
from .const import (
    DOMAIN,
    MAX_EMOJI_LENGTH,
    MAX_TEXT_LENGTH,
    OVERLAY_EMOJIS,
    OVERLAY_TEXT,
)
from .emoji import MAX_EMOJIS, check_emojis
from .entity import VidaBayEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VidaBayConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the text and emoji fields."""
    dock = entry.runtime_data
    async_add_entities(
        [OverlayText(dock, OVERLAY_TEXT), OverlayEmojis(dock, OVERLAY_EMOJIS)]
    )


class OverlayText(VidaBayEntity, RestoreText):
    """Greeting at the bottom of the button's image; empty = none."""

    _attr_mode = TextMode.TEXT
    _attr_native_min = 0
    _attr_native_max = MAX_TEXT_LENGTH

    async def async_added_to_hass(self) -> None:
        """Restore the last value."""
        await super().async_added_to_hass()
        if (data := await self.async_get_last_text_data()) and data.native_value:
            self.dock.async_set_overlay(self._key, data.native_value)

    @property
    def _key(self) -> str:
        return self.translation_key or ""

    @property
    def native_value(self) -> str:
        """The current value."""
        return self.dock.overlay.get(self._key, "")

    async def async_set_value(self, value: str) -> None:
        """Change the value."""
        self.dock.async_set_overlay(self._key, value)


class OverlayEmojis(OverlayText):
    """Emoji at the top right of the button's image; empty = none."""

    _attr_native_max = MAX_EMOJI_LENGTH

    async def async_set_value(self, value: str) -> None:
        """Only accept emoji the bundled font can draw."""
        if value.strip():
            try:
                await self.hass.async_add_executor_job(check_emojis, value)
            except ValueError as err:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="no_emoji",
                    translation_placeholders={"max": str(MAX_EMOJIS)},
                ) from err
        await super().async_set_value(value)
