"""Config flow: docks are found over Bluetooth."""

from __future__ import annotations

from typing import Any

from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_ADDRESS
import probatio

from . import protocol as sp
from .const import DOMAIN


def dock_screen(info: BluetoothServiceInfoBleak) -> sp.AdvInfo | None:
    """Return the screen data if the advertisement is a dock's."""
    if (full := sp.adv_payload_from_bleak(info.manufacturer_data)) is None:
        return None
    adv = sp.parse_adv(full)
    # Other devices (e.g. Aqara) use the same company id, but no screen data.
    return adv if adv.width and adv.height else None


def _title(_info: BluetoothServiceInfoBleak) -> str:
    return "VidaBay Dock"


class VidaBayConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a dock."""

    VERSION = 1

    def __init__(self) -> None:
        """Start without a device."""
        self._discovery: BluetoothServiceInfoBleak | None = None
        self._found: dict[str, BluetoothServiceInfoBleak] = {}

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """A dock was seen over Bluetooth."""
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()
        if dock_screen(discovery_info) is None:
            return self.async_abort(reason="not_supported")
        self._discovery = discovery_info
        self.context["title_placeholders"] = {"name": _title(discovery_info)}
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm the discovered dock."""
        assert self._discovery is not None
        if user_input is not None:
            return self.async_create_entry(title=_title(self._discovery), data={})
        self._set_confirm_only()
        adv = dock_screen(self._discovery)
        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders={
                "name": _title(self._discovery),
                "width": str(adv.width if adv else "?"),
                "height": str(adv.height if adv else "?"),
            },
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick one of the docks Home Assistant sees."""
        if user_input is not None:
            address = user_input[CONF_ADDRESS]
            await self.async_set_unique_id(address, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            return self.async_create_entry(title=_title(self._found[address]), data={})

        configured = self._async_current_ids(include_ignore=False)
        for info in async_discovered_service_info(self.hass, connectable=True):
            if info.address in configured or info.address in self._found:
                continue
            if dock_screen(info) is not None:
                self._found[info.address] = info
        if not self._found:
            return self.async_abort(reason="no_devices_found")
        return self.async_show_form(
            step_id="user",
            data_schema=probatio.Schema(
                {
                    probatio.Required(CONF_ADDRESS): probatio.In(
                        {
                            address: f"{info.name or _title(info)} ({address})"
                            for address, info in self._found.items()
                        }
                    )
                }
            ),
        )
