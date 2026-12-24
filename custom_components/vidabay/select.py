"""Selects of a dock: image source of the button, kind of dithering."""

from __future__ import annotations

from typing import ClassVar

from homeassistant.components.select import SelectEntity
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import VidaBayConfigEntry, protocol as sp
from .const import DITHERING
from .entity import VidaBayEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VidaBayConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the source and dithering selects."""
    dock = entry.runtime_data
    async_add_entities([SourceSelect(dock, "source"), DitheringSelect(dock, DITHERING)])


class SourceSelect(VidaBayEntity, SelectEntity, RestoreEntity):
    """Immich albums and people, local media folders."""

    async def async_added_to_hass(self) -> None:
        """Restore the last choice; the sources may load later (Immich)."""
        await super().async_added_to_hass()
        if (state := await self.async_get_last_state()) is not None and (
            state.state not in (STATE_UNKNOWN, STATE_UNAVAILABLE)
        ):
            self.dock.selected = state.state

    @property
    def options(self) -> list[str]:
        """All known sources; a restored choice stays until it is gone for good."""
        options = list(self.dock.sources)
        if self.dock.selected and self.dock.selected not in options:
            options.append(self.dock.selected)
        return options

    @property
    def current_option(self) -> str | None:
        """The selected source."""
        return self.dock.selected

    async def async_select_option(self, option: str) -> None:
        """Choose a source."""
        self.dock.async_select_source(option)


class DitheringSelect(VidaBayEntity, SelectEntity, RestoreEntity):
    """How a photo is put onto the few screen colours."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_options: ClassVar[list[str]] = list(sp.DITHER_MODES)

    async def async_added_to_hass(self) -> None:
        """Restore the last choice."""
        await super().async_added_to_hass()
        if (state := await self.async_get_last_state()) is not None and (
            state.state in self.options
        ):
            self.dock.async_set_tuning(DITHERING, state.state)

    @property
    def current_option(self) -> str:
        """The chosen kind."""
        return self.dock.tuning.dithering

    async def async_select_option(self, option: str) -> None:
        """Choose a kind."""
        self.dock.async_set_tuning(DITHERING, option)
