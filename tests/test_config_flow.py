"""Config flow tests."""

from __future__ import annotations

from homeassistant.config_entries import SOURCE_BLUETOOTH, SOURCE_USER
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant.components.bluetooth import (
    inject_bluetooth_service_info_bleak,
)

from custom_components.vidabay.const import DOMAIN

from .conftest import ADDRESS, service_info

# Another device with the same company id ("LM", e.g. Aqara), no screen data.
OTHER_ADV = b"LM" + bytes(6)


async def test_bluetooth_discovery(hass: HomeAssistant, enable_bluetooth: None) -> None:
    """A discovered dock is set up after confirming."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_BLUETOOTH}, data=service_info()
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "bluetooth_confirm"
    assert result["description_placeholders"]["width"] == "400"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "VidaBay Dock"
    assert result["result"].unique_id == ADDRESS


async def test_bluetooth_discovery_not_a_dock(
    hass: HomeAssistant, enable_bluetooth: None
) -> None:
    """Devices without screen data are ignored."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_BLUETOOTH},
        data=service_info(payload=OTHER_ADV, name="lumi"),
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_supported"


async def test_user_picks_dock(hass: HomeAssistant, enable_bluetooth: None) -> None:
    """The user flow lists docks only."""
    inject_bluetooth_service_info_bleak(hass, service_info())
    inject_bluetooth_service_info_bleak(
        hass, service_info(address="AA:BB:CC:DD:EE:02", payload=OTHER_ADV, name="lumi")
    )
    await hass.async_block_till_done()
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    schema = result["data_schema"].schema
    options = next(iter(schema.values())).container
    assert list(options) == [ADDRESS]
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ADDRESS: ADDRESS}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == ADDRESS


async def test_user_no_docks(hass: HomeAssistant, enable_bluetooth: None) -> None:
    """Without docks in range the flow stops."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_devices_found"


async def test_already_configured(
    hass: HomeAssistant, enable_bluetooth: None, mock_entry
) -> None:
    """A dock is only set up once."""
    mock_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_BLUETOOTH}, data=service_info()
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
