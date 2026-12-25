"""Sensors: status with details, step of sending and its progress."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import VidaBayConfigEntry
from .const import STATUSES, STEPS
from .entity import VidaBayEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VidaBayConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors."""
    dock = entry.runtime_data
    async_add_entities(
        [
            StatusSensor(dock, "status"),
            StepSensor(dock, "step"),
            ProgressSensor(dock, "progress"),
        ]
    )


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


class StepSensor(VidaBayEntity, SensorEntity):
    """Which part of sending is running."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = STEPS

    @property
    def native_value(self) -> str:
        """Current step."""
        return self.dock.step


class ProgressSensor(VidaBayEntity, SensorEntity):
    """How far the current step is; 0 when nothing is sent."""

    _attr_native_unit_of_measurement = PERCENTAGE

    @property
    def native_value(self) -> int:
        """Progress of the current step."""
        return self.dock.step_progress
