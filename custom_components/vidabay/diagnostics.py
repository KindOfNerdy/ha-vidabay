"""Diagnostics of a dock (MAC address removed)."""

from __future__ import annotations

from dataclasses import asdict
import re
from typing import Any

from homeassistant.core import HomeAssistant

from . import VidaBayConfigEntry

REDACTED = "**REDACTED**"


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: VidaBayConfigEntry
) -> dict[str, Any]:
    """Return what helps to debug a transfer, without the dock's address."""
    dock = entry.runtime_data
    adv = None
    if dock.adv is not None:
        raw = bytearray(dock.adv.raw)
        raw[2:8] = bytes(len(raw[2:8]))  # bytes 2-7 carry the MAC address
        adv = {**asdict(dock.adv), "raw": raw.hex(" ")}
    return {
        "reachable": dock.available,
        "advertisement": adv,
        "device_info": asdict(dock.device_info) if dock.device_info else None,
        "status": dock.status,
        "progress": dock.progress,
        "step": dock.step,
        "step_progress": dock.step_progress,
        "last_error": dock.last_error,
        "last_error_detail": _redact_mac(dock.last_error_detail, dock.address),
        "last_duration": dock.last_duration,
        "source_count": len(dock.sources),
        "source_selected": dock.selected is not None,
        "tuning": asdict(dock.tuning),
        "address": REDACTED,
    }


def _redact_mac(text: str | None, address: str) -> str | None:
    """Remove the address in any case and with any or no separators."""
    if not text:
        return None
    pairs = re.findall("[0-9A-Fa-f]{2}", address)
    pattern = "[:\\-_ ]?".join(pairs)
    return re.sub(pattern, REDACTED, text, flags=re.IGNORECASE)
