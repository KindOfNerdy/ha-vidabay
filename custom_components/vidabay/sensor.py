"""Status sensor: ready, sending or error, with details as attributes."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import VidaBayConfigEntry
from .const import STATUSES
from .entity import VidaBayEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VidaBayConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the status sensor."""
    async_add_entities([StatusSensor(entry.runtime_data, "status")])


class StatusSensor(VidaBayEntity, SensorEntity):
    """What the dock is doing and how the last image went."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = STATUSES
    _unrecorded_attributes = frozenset({"progress"})

    @property
    def native_value(self) -> str:
        """Current status."""
        return self.dock.status

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Progress and the result of the last transfer."""
        dock = self.dock
        return {
            "progress": dock.progress,
            "last_image": dock.last_image,
            "last_sent": dock.last_sent.isoformat() if dock.last_sent else None,
            "last_duration": dock.last_duration,
            "last_error": dock.last_error,
            "reachable": dock.available,
        }
