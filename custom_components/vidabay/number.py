"""Picture settings of a dock: brightness, contrast, saturation, sharpness."""

from __future__ import annotations

from homeassistant.components.number import (
    NumberEntityDescription,
    NumberMode,
    RestoreNumber,
)
from homeassistant.const import PERCENTAGE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import VidaBayConfigEntry
from .device import VidaBayDock
from .entity import VidaBayEntity

PARALLEL_UPDATES = 0


def _setting(key: str, low: float, high: float, step: float) -> NumberEntityDescription:
    return NumberEntityDescription(
        key=key,
        translation_key=key,
        native_min_value=low,
        native_max_value=high,
        native_step=step,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        entity_category=EntityCategory.CONFIG,
    )


# Keys are the fields of protocol.Tuning.
SETTINGS = (
    _setting("brightness", -50, 50, 5),
    _setting("contrast", 50, 200, 5),
    _setting("saturation", 0, 400, 10),
    _setting("sharpness", 0, 300, 10),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VidaBayConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the picture settings."""
    async_add_entities(
        TuningNumber(entry.runtime_data, description) for description in SETTINGS
    )


class TuningNumber(VidaBayEntity, RestoreNumber):
    """One picture setting, applied to every image the dock sends."""

    def __init__(self, dock: VidaBayDock, description: NumberEntityDescription) -> None:
        """Bind the setting."""
        super().__init__(dock, description.key)
        self.entity_description = description

    async def async_added_to_hass(self) -> None:
        """Restore the last value."""
        await super().async_added_to_hass()
        data = await self.async_get_last_number_data()
        if data is not None and data.native_value is not None:
            self.dock.async_set_tuning(self.entity_description.key, data.native_value)

    @property
    def native_value(self) -> float:
        """The current value."""
        return getattr(self.dock.tuning, self.entity_description.key)

    async def async_set_native_value(self, value: float) -> None:
        """Change the setting."""
        self.dock.async_set_tuning(self.entity_description.key, value)
