"""Fixtures for the VidaBay tests."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.vidabay.const import DOMAIN

# Made-up address; the dock repeats it in bytes 2-7 of its manufacturer data.
ADDRESS = "AA:BB:CC:DD:EE:01"
FEE7 = "0000fee7-0000-1000-8000-00805f9b34fb"
# "LM" + MAC + 2 unknown bytes + 400x400, colour model 4, type 0x10, rest
DOCK_ADV = (
    b"LM"
    + bytes.fromhex(ADDRESS.replace(":", ""))
    + bytes.fromhex("0000 0190 0190 04 10 00c8 00c8 64 04")
)


def service_info(
    address: str = ADDRESS, payload: bytes = DOCK_ADV, name: str = "VB-1234"
) -> BluetoothServiceInfoBleak:
    """Return the advertisement of a dock (or another 'LM' device)."""
    from pytest_homeassistant.components.bluetooth import (
        generate_advertisement_data,
        generate_ble_device,
    )

    company_id = int.from_bytes(payload[:2], "little")
    manufacturer_data = {company_id: payload[2:]}
    return BluetoothServiceInfoBleak(
        name=name,
        address=address,
        rssi=-60,
        manufacturer_data=manufacturer_data,
        service_data={},
        service_uuids=[FEE7],
        source="local",
        device=generate_ble_device(address, name),
        advertisement=generate_advertisement_data(
            local_name=name,
            manufacturer_data=manufacturer_data,
            service_uuids=[FEE7],
        ),
        connectable=True,
        time=0,
        tx_power=None,
    )


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load integrations from custom_components."""


@pytest.fixture(autouse=True)
def mock_frontend(hass: HomeAssistant) -> None:
    """Stand in for the frontend, whose package is large and not needed here."""
    hass.data[DATA_EXTRA_MODULE_URL] = set()
    hass.config.components.add("frontend")


@pytest.fixture
def mock_entry() -> MockConfigEntry:
    """Config entry of one dock."""
    return MockConfigEntry(
        domain=DOMAIN, unique_id=ADDRESS, title="VidaBay Dock", data={}
    )


@pytest.fixture
async def setup_dock(
    hass: HomeAssistant, enable_bluetooth: None, mock_entry: MockConfigEntry
) -> MockConfigEntry:
    """Set up the integration with a visible dock and no sources."""
    from pytest_homeassistant.components.bluetooth import (
        inject_bluetooth_service_info_bleak,
    )

    inject_bluetooth_service_info_bleak(hass, service_info())
    mock_entry.add_to_hass(hass)
    with patch("custom_components.vidabay.device.async_list_sources", return_value={}):
        assert await hass.config_entries.async_setup(mock_entry.entry_id)
        await hass.async_block_till_done()
    return mock_entry
