"""Entities, button, action and diagnostics with a faked transfer."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock, patch

from homeassistant.components.button import DOMAIN as BUTTON_DOMAIN, SERVICE_PRESS
from homeassistant.components.media_player import BrowseMedia, MediaClass
from homeassistant.components.number import (
    ATTR_VALUE,
    DOMAIN as NUMBER_DOMAIN,
    SERVICE_SET_VALUE,
)
from homeassistant.components.select import (
    ATTR_OPTION,
    DOMAIN as SELECT_DOMAIN,
    SERVICE_SELECT_OPTION,
)
from homeassistant.const import ATTR_ENTITY_ID, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util
from PIL import Image
import probatio
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.vidabay import protocol as sp
from custom_components.vidabay.compose import ElementError, async_compose
from custom_components.vidabay.const import DOMAIN
from custom_components.vidabay.device import SendError, image_name
from custom_components.vidabay.diagnostics import async_get_config_entry_diagnostics
from custom_components.vidabay.transfer import TransferResult

from .conftest import ADDRESS

BUTTON = "button.vidabay_dock_send_image"
SELECT = "select.vidabay_dock_source"
SENSOR = "sensor.vidabay_dock_status"
STEP = "sensor.vidabay_dock_step"
PROGRESS = "sensor.vidabay_dock_progress"

SOURCES = {
    "Album: Urlaub": "media-source://immich/u|albums|a1",
    "Ordner: Fotos": "media-source://media_source/local/.",
}
INFO = sp.DeviceInfo("SY11-109", 400, 400, 4, 0x10, 200, 0)


def image_item(name: str = "beach.jpg") -> BrowseMedia:
    return BrowseMedia(
        media_class=MediaClass.IMAGE,
        media_content_id=f"media-source://media_source/local/{name}",
        media_content_type="image/jpeg",
        title=name,
        can_play=False,
        can_expand=False,
    )


@pytest.fixture
def mock_send():
    """Fake image loading and the BLE transfer."""
    with (
        patch(
            "custom_components.vidabay.device.async_load_image",
            AsyncMock(return_value=Image.new("RGB", (10, 10))),
        ) as load,
        patch(
            "custom_components.vidabay.device.VidaBayDock._async_transfer",
            AsyncMock(return_value=TransferResult(INFO, 200, 29.1)),
        ) as transfer,
    ):
        yield load, transfer


async def _select_source(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.runtime_data.sources = dict(SOURCES)
    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: SELECT, ATTR_OPTION: "Album: Urlaub"},
        blocking=True,
    )


async def test_entities_created(hass: HomeAssistant, setup_dock) -> None:
    """Button, select and status sensor exist; the device is linked by MAC."""
    assert hass.states.get(BUTTON).state != STATE_UNAVAILABLE
    assert hass.states.get(SENSOR).state == "ready"
    assert hass.states.get(SELECT) is not None
    device = dr.async_get(hass).async_get_device_by_connection(
        (dr.CONNECTION_BLUETOOTH, ADDRESS), setup_dock.entry_id
    )
    assert device is not None and device.manufacturer == "VidaBay"


async def test_button_sends_random_image(
    hass: HomeAssistant, setup_dock, mock_send
) -> None:
    """Pressing the button picks an image of the selected source and sends it."""
    load, transfer = mock_send
    await _select_source(hass, setup_dock)
    assert hass.states.get(SELECT).state == "Album: Urlaub"
    with patch(
        "custom_components.vidabay.device.async_random_image",
        AsyncMock(return_value=image_item()),
    ) as pick:
        await hass.services.async_call(
            BUTTON_DOMAIN, SERVICE_PRESS, {ATTR_ENTITY_ID: BUTTON}, blocking=True
        )
        await hass.async_block_till_done(wait_background_tasks=True)
    assert pick.call_args.args[1] == SOURCES["Album: Urlaub"]
    load.assert_awaited_once()
    transfer.assert_awaited_once()
    state = hass.states.get(SENSOR)
    assert state.state == "ready"
    assert state.attributes["last_image"] == "beach.jpg"
    assert state.attributes["last_error"] is None


async def test_button_without_source(hass: HomeAssistant, setup_dock) -> None:
    """Without a selected source the button explains why nothing happens."""
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            BUTTON_DOMAIN, SERVICE_PRESS, {ATTR_ENTITY_ID: BUTTON}, blocking=True
        )
    assert err.value.translation_key == "no_source"


async def test_button_while_sending(hass: HomeAssistant, setup_dock) -> None:
    """A second press during a transfer is refused."""
    await _select_source(hass, setup_dock)
    gate = asyncio.Event()

    async def slow(*_args, **_kwargs):
        await gate.wait()
        return image_item()

    with (
        patch("custom_components.vidabay.device.async_random_image", slow),
        patch(
            "custom_components.vidabay.device.async_load_image",
            AsyncMock(return_value=Image.new("RGB", (10, 10))),
        ),
        patch(
            "custom_components.vidabay.device.VidaBayDock._async_transfer",
            AsyncMock(return_value=TransferResult(INFO, 200, 1.0)),
        ),
    ):
        await hass.services.async_call(
            BUTTON_DOMAIN, SERVICE_PRESS, {ATTR_ENTITY_ID: BUTTON}, blocking=True
        )
        assert hass.states.get(SENSOR).state == "sending"
        with pytest.raises(HomeAssistantError) as err:
            await hass.services.async_call(
                BUTTON_DOMAIN, SERVICE_PRESS, {ATTR_ENTITY_ID: BUTTON}, blocking=True
            )
        assert err.value.translation_key == "busy"
        gate.set()
        await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(SENSOR).state == "ready"


async def test_button_error_sets_status(
    hass: HomeAssistant, setup_dock, mock_send
) -> None:
    """Errors in the background end up in the status sensor."""
    _load, transfer = mock_send
    transfer.side_effect = SendError("refresh_failed", "result 3")
    await _select_source(hass, setup_dock)
    with patch(
        "custom_components.vidabay.device.async_random_image",
        AsyncMock(return_value=image_item()),
    ):
        await hass.services.async_call(
            BUTTON_DOMAIN, SERVICE_PRESS, {ATTR_ENTITY_ID: BUTTON}, blocking=True
        )
        await hass.async_block_till_done(wait_background_tasks=True)
    state = hass.states.get(SENSOR)
    assert state.state == "error"
    assert state.attributes["last_error"] == "refresh_failed"


async def test_no_images_in_source(hass: HomeAssistant, setup_dock) -> None:
    """An empty source is reported."""
    await _select_source(hass, setup_dock)
    with patch(
        "custom_components.vidabay.device.async_random_image",
        AsyncMock(return_value=None),
    ):
        await hass.services.async_call(
            BUTTON_DOMAIN, SERVICE_PRESS, {ATTR_ENTITY_ID: BUTTON}, blocking=True
        )
        await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(SENSOR).attributes["last_error"] == "no_images"


async def test_action_send_image(hass: HomeAssistant, setup_dock, mock_send) -> None:
    """The action sends the given image and waits for it."""
    load, transfer = mock_send
    media_id = "media-source://media_source/local/snap.png"
    await hass.services.async_call(
        DOMAIN,
        "send_image",
        {"media": {"media_content_id": media_id, "media_content_type": "image/png"}},
        blocking=True,
    )
    assert load.call_args.args[1] == media_id
    transfer.assert_awaited_once()
    assert hass.states.get(SENSOR).attributes["last_image"] == "snap.png"


async def test_action_raises_errors(hass: HomeAssistant, setup_dock, mock_send) -> None:
    """The action reports errors to the caller."""
    _load, transfer = mock_send
    transfer.side_effect = SendError("dock_not_found")
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            DOMAIN,
            "send_image",
            {
                "config_entry_id": setup_dock.entry_id,
                "media": {
                    "media_content_id": "media-source://media_source/local/a.jpg",
                    "media_content_type": "image/jpeg",
                },
            },
            blocking=True,
        )
    assert err.value.translation_key == "dock_not_found"
    assert hass.states.get(SENSOR).state == "error"


async def test_firmware_from_device_info(hass: HomeAssistant, setup_dock) -> None:
    """The firmware the dock reports lands in the device registry."""
    setup_dock.runtime_data._remember_device(INFO)
    device = dr.async_get(hass).async_get_device_by_connection(
        (dr.CONNECTION_BLUETOOTH, ADDRESS), setup_dock.entry_id
    )
    assert device.sw_version == "SY11-109"


async def test_select_restores_unknown_source(hass: HomeAssistant, setup_dock) -> None:
    """A chosen source stays selectable while the sources are not loaded yet."""
    dock = setup_dock.runtime_data
    dock.async_select_source("Album: Später")
    await hass.async_block_till_done(wait_background_tasks=True)
    state = hass.states.get(SELECT)
    assert state.state == "Album: Später"
    assert "Album: Später" in state.attributes["options"]


async def test_diagnostics_hide_mac(hass: HomeAssistant, setup_dock) -> None:
    """Diagnostics do not contain the dock's address."""
    setup_dock.runtime_data.last_error_detail = f"Device {ADDRESS} not found"
    data = await async_get_config_entry_diagnostics(hass, setup_dock)
    text = str(data).upper()
    assert ADDRESS not in text
    assert ADDRESS.replace(":", " ") not in text
    assert data["advertisement"]["width"] == 400
    assert data["tuning"]["dithering"] == sp.DITHER_SOFT


async def test_unload(hass: HomeAssistant, setup_dock) -> None:
    """The entry unloads cleanly."""
    assert await hass.config_entries.async_unload(setup_dock.entry_id)


def test_image_name() -> None:
    """Readable names for the status sensor."""
    assert image_name("media-source://media_source/local/a/b.jpg") == "b.jpg"
    assert (
        image_name("media-source://immich/u|albums|a1|x9|IMG_1.HEIC|image/heic")
        == "IMG_1.HEIC"
    )


async def test_full_send_over_fake_dock(hass: HomeAssistant, setup_dock) -> None:
    """Button -> image -> connection -> transfer, with a fake BLE client."""
    from functools import partial

    from custom_components.vidabay.transfer import async_send_image

    from .test_transfer import FakeClient

    client = FakeClient()
    await _select_source(hass, setup_dock)
    dock = setup_dock.runtime_data
    steps: list[tuple[str, int]] = []
    dock.async_add_listener(lambda: steps.append((dock.step, dock.step_progress)))
    with (
        patch(
            "custom_components.vidabay.device.async_random_image",
            AsyncMock(return_value=image_item()),
        ),
        patch(
            "custom_components.vidabay.device.async_load_image",
            AsyncMock(return_value=Image.new("RGB", (800, 600), "white")),
        ),
        patch(
            "custom_components.vidabay.device.establish_connection",
            AsyncMock(return_value=client),
        ) as connect,
        patch(
            "custom_components.vidabay.device.async_send_image",
            partial(async_send_image, packet_delay=0),
        ),
    ):
        await hass.services.async_call(
            BUTTON_DOMAIN, SERVICE_PRESS, {ATTR_ENTITY_ID: BUTTON}, blocking=True
        )
        await hass.async_block_till_done(wait_background_tasks=True)
    connect.assert_awaited_once()
    assert client.written[0] == sp.start_command(ADDRESS)
    assert len(client.written) == 201
    assert set(b"".join(p[4:-1] for p in client.written[1:])) == {0x55}  # white
    assert client.disconnected
    state = hass.states.get(SENSOR)
    assert state.state == "ready"
    assert state.attributes["progress"] == 100
    assert list(dict.fromkeys(steps)) == [
        ("preparing", 0),
        ("connecting", 0),
        *(("transferring", value) for value in range(0, 101, 5)),
        ("refreshing", 50),
        ("refreshing", 100),
        ("idle", 0),
    ]
    assert hass.states.get(STEP).state == "idle"
    assert hass.states.get(PROGRESS).state == "0"
    device = dr.async_get(hass).async_get_device_by_connection(
        (dr.CONNECTION_BLUETOOTH, ADDRESS), setup_dock.entry_id
    )
    assert device.sw_version == "SY11-109"


async def test_dock_out_of_range(hass: HomeAssistant, setup_dock) -> None:
    """Without the dock in Bluetooth range the action fails clearly."""
    with (
        patch(
            "custom_components.vidabay.device.async_load_image",
            AsyncMock(return_value=Image.new("RGB", (10, 10))),
        ),
        patch(
            "custom_components.vidabay.device.bluetooth.async_ble_device_from_address",
            return_value=None,
        ),
        pytest.raises(HomeAssistantError) as err,
    ):
        await hass.services.async_call(
            DOMAIN,
            "send_image",
            {
                "media": {
                    "media_content_id": "media-source://media_source/local/a.jpg",
                    "media_content_type": "image/jpeg",
                }
            },
            blocking=True,
        )
    assert err.value.translation_key == "dock_not_found"


async def test_dock_goes_away(hass: HomeAssistant, setup_dock) -> None:
    """The button becomes unavailable when the dock is gone and back when seen."""
    dock = setup_dock.runtime_data
    dock._async_on_unavailable(None)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(BUTTON).state == STATE_UNAVAILABLE
    assert hass.states.get(SENSOR).attributes["reachable"] is False
    from .conftest import service_info

    dock._async_on_advertisement(service_info(), None)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(BUTTON).state != STATE_UNAVAILABLE


async def test_cancelled_action_resets_status(
    hass: HomeAssistant, setup_dock, mock_send
) -> None:
    """A cancelled transfer does not leave the dock in 'sending'."""
    _load, transfer = mock_send
    transfer.side_effect = asyncio.CancelledError
    with pytest.raises(asyncio.CancelledError):
        await setup_dock.runtime_data.async_send_media(
            "media-source://media_source/local/a.jpg", []
        )
    assert setup_dock.runtime_data.status == "error"
    assert setup_dock.runtime_data.last_error == "cancelled"


async def test_missing_source_is_refreshed(
    hass: HomeAssistant, setup_dock, mock_send
) -> None:
    """A selected source missing after a failed refresh is looked up again."""
    dock = setup_dock.runtime_data
    dock.async_select_source("Album: Urlaub")
    with (
        patch(
            "custom_components.vidabay.device.async_list_sources",
            AsyncMock(return_value=dict(SOURCES)),
        ) as refresh,
        patch(
            "custom_components.vidabay.device.async_random_image",
            AsyncMock(return_value=image_item()),
        ),
    ):
        await hass.services.async_call(
            BUTTON_DOMAIN, SERVICE_PRESS, {ATTR_ENTITY_ID: BUTTON}, blocking=True
        )
        await hass.async_block_till_done(wait_background_tasks=True)
    refresh.assert_awaited_once()
    assert hass.states.get(SENSOR).state == "ready"


async def test_user_errors_are_validation_errors(
    hass: HomeAssistant, setup_dock
) -> None:
    """Wrong use is a validation error, not an integration failure."""
    from homeassistant.exceptions import ServiceValidationError

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            BUTTON_DOMAIN, SERVICE_PRESS, {ATTR_ENTITY_ID: BUTTON}, blocking=True
        )


def test_redact_mac_any_form() -> None:
    """The address is removed whatever its case and separators."""
    from custom_components.vidabay.diagnostics import REDACTED, _redact_mac

    for form in (
        ADDRESS,
        ADDRESS.lower(),
        ADDRESS.replace(":", ""),
        ADDRESS.replace(":", "-"),
    ):
        assert _redact_mac(f"Device {form} gone", ADDRESS) == f"Device {REDACTED} gone"


TEXT = "text.vidabay_dock_text"
EMOJIS = "text.vidabay_dock_emojis"
PREVIEW = "image.vidabay_dock_preview"


async def _set_text(hass: HomeAssistant, entity_id: str, value: str) -> None:
    await hass.services.async_call(
        "text", "set_value", {ATTR_ENTITY_ID: entity_id, "value": value}, blocking=True
    )


async def test_overlay_entities(hass: HomeAssistant, setup_dock) -> None:
    """Text and emoji fields exist and feed the button's elements."""
    dock = setup_dock.runtime_data
    assert dock.button_elements() == []
    await _set_text(hass, TEXT, "Hallo")
    await _set_text(hass, EMOJIS, "❤️🤗")
    assert hass.states.get(TEXT).state == "Hallo"
    assert hass.states.get(EMOJIS).state == "❤️🤗"
    kinds = [(e["type"], e["value"]) for e in dock.button_elements()]
    assert kinds == [("emoji", "❤️🤗"), ("text", "Hallo")]
    await _set_text(hass, TEXT, "")
    assert [e["type"] for e in dock.button_elements()] == ["emoji"]


async def test_emoji_field_needs_emoji(hass: HomeAssistant, setup_dock) -> None:
    """Letters only, or too many emoji, are refused."""
    for value in ("abc", "🤗" * 9):
        with pytest.raises(ServiceValidationError) as err:
            await _set_text(hass, EMOJIS, value)
        assert err.value.translation_key == "no_emoji"
    await _set_text(hass, EMOJIS, "")  # empty is fine
    assert hass.states.get(EMOJIS).state == ""


async def test_button_sends_overlay(hass: HomeAssistant, setup_dock, mock_send) -> None:
    """The button draws the text fields onto its random image."""
    _load, transfer = mock_send
    await _select_source(hass, setup_dock)
    await _set_text(hass, TEXT, "Frohe Weihnachten")
    with patch(
        "custom_components.vidabay.device.async_random_image",
        AsyncMock(return_value=image_item()),
    ):
        await hass.services.async_call(
            BUTTON_DOMAIN, SERVICE_PRESS, {ATTR_ENTITY_ID: BUTTON}, blocking=True
        )
        await hass.async_block_till_done(wait_background_tasks=True)
    elements = transfer.call_args.args[1]
    assert [(e["type"], e["value"]) for e in elements] == [
        ("text", "Frohe Weihnachten")
    ]
    assert hass.states.get(TEXT).state == ""  # emptied after a successful send


async def test_overlay_kept_after_failed_send(
    hass: HomeAssistant, setup_dock, mock_send
) -> None:
    """After an error the text stays, so pressing again retries it."""
    _load, transfer = mock_send
    transfer.side_effect = SendError("dock_not_found")
    await _select_source(hass, setup_dock)
    await _set_text(hass, TEXT, "Hallo")
    with patch(
        "custom_components.vidabay.device.async_random_image",
        AsyncMock(return_value=image_item()),
    ):
        await hass.services.async_call(
            BUTTON_DOMAIN, SERVICE_PRESS, {ATTR_ENTITY_ID: BUTTON}, blocking=True
        )
        await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(TEXT).state == "Hallo"


async def test_action_elements_only(hass: HomeAssistant, setup_dock, mock_send) -> None:
    """Elements without an image are sent on white."""
    load, transfer = mock_send
    elements = [{"type": "text", "value": "Hi", "x": 10, "y": 10}]
    await hass.services.async_call(
        DOMAIN, "send_image", {"elements": elements}, blocking=True
    )
    load.assert_not_awaited()
    assert transfer.call_args.args == (None, elements, None)
    assert hass.states.get(SENSOR).attributes["last_image"] is None


async def test_action_needs_something(hass: HomeAssistant, setup_dock) -> None:
    """Neither image nor elements is a validation error."""
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(DOMAIN, "send_image", {}, blocking=True)
    assert err.value.translation_key == "nothing_to_send"


@pytest.mark.parametrize(
    "elements",
    [
        [{"type": "video"}],
        ["text"],
        [{"type": "text", "value": "x", "x": 0, "y": 0}] * 51,
    ],
)
async def test_action_checks_elements(
    hass: HomeAssistant, setup_dock, elements: list
) -> None:
    """Unknown types, non-mappings and too many elements are refused."""
    with pytest.raises((probatio.Invalid, ServiceValidationError)):
        await hass.services.async_call(
            DOMAIN, "send_image", {"elements": elements}, blocking=True
        )


async def test_preview_action(hass: HomeAssistant, setup_dock, hass_client) -> None:
    """The preview renders without sending, shows it and returns a data URL."""
    assert hass.states.get(PREVIEW).state == "unknown"
    with patch(
        "custom_components.vidabay.device.VidaBayDock._async_transfer"
    ) as transfer:
        response = await hass.services.async_call(
            DOMAIN,
            "preview",
            {"elements": [{"type": "emoji", "value": "🤗", "x": 0, "y": 0}]},
            blocking=True,
            return_response=True,
        )
    transfer.assert_not_called()
    assert response["image"].startswith("data:image/png;base64,")
    assert hass.states.get(PREVIEW).state != "unknown"
    assert hass.states.get(SENSOR).state == "ready"
    client = await hass_client()
    result = await client.get(f"/api/image_proxy/{PREVIEW}")
    assert result.status == 200
    assert (await result.read()).startswith(b"\x89PNG")


async def test_preview_errors_are_validation_errors(
    hass: HomeAssistant, setup_dock
) -> None:
    """A broken element in the preview is the caller's mistake."""
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN,
            "preview",
            {"elements": [{"type": "emoji", "value": "abc"}]},
            blocking=True,
        )
    assert err.value.translation_key == "invalid_elements"


async def test_full_send_with_text(hass: HomeAssistant, setup_dock) -> None:
    """Elements reach the dock: a red bar changes the white packets."""
    from functools import partial

    from custom_components.vidabay.transfer import async_send_image

    from .test_transfer import FakeClient

    client = FakeClient()
    with (
        patch(
            "custom_components.vidabay.device.establish_connection",
            AsyncMock(return_value=client),
        ),
        patch(
            "custom_components.vidabay.device.async_send_image",
            partial(async_send_image, packet_delay=0),
        ),
    ):
        await hass.services.async_call(
            DOMAIN,
            "send_image",
            {
                "elements": [
                    {
                        "type": "rectangle",
                        "x_start": 0,
                        "y_start": 0,
                        "x_end": 399,
                        "y_end": 9,
                        "fill": "red",
                        "outline": "red",
                    }
                ]
            },
            blocking=True,
        )
    data = b"".join(p[4:-1] for p in client.written[1:])
    assert set(data) == {0x55, 0xFF}  # white and red rows
    assert hass.states.get(PREVIEW).state != "unknown"


async def test_overlay_restored(hass: HomeAssistant, setup_dock) -> None:
    """The text fields keep their value over a reload."""
    await _set_text(hass, TEXT, "Hallo")
    await hass.config_entries.async_reload(setup_dock.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(TEXT).state == "Hallo"
    assert setup_dock.runtime_data.overlay["text"] == "Hallo"


async def test_preview_while_sending(hass: HomeAssistant, setup_dock) -> None:
    """The preview keeps showing what is being sent."""
    setup_dock.runtime_data.status = "sending"
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN,
            "preview",
            {"elements": [{"type": "emoji", "value": "🤗"}]},
            blocking=True,
        )
    assert err.value.translation_key == "busy"


async def test_preview_failure_is_not_a_validation_error(
    hass: HomeAssistant, setup_dock
) -> None:
    """Real failures in the preview stay errors."""
    with (
        patch(
            "custom_components.vidabay.device.async_compose",
            AsyncMock(side_effect=RuntimeError("boom")),
        ),
        pytest.raises(RuntimeError),
    ):
        await hass.services.async_call(
            DOMAIN,
            "preview",
            {"elements": [{"type": "emoji", "value": "🤗"}]},
            blocking=True,
        )


BRIGHTNESS = "number.vidabay_dock_brightness"
DITHERING = "select.vidabay_dock_dithering"


async def _set_number(hass: HomeAssistant, entity_id: str, value: float) -> None:
    await hass.services.async_call(
        NUMBER_DOMAIN,
        SERVICE_SET_VALUE,
        {ATTR_ENTITY_ID: entity_id, ATTR_VALUE: value},
        blocking=True,
    )


async def test_tuning_entities(hass: HomeAssistant, setup_dock) -> None:
    """Sliders and the dithering select start with the defaults and change them."""
    dock = setup_dock.runtime_data
    for key in ("brightness", "contrast", "saturation", "sharpness"):
        state = hass.states.get(f"number.vidabay_dock_{key}")
        assert float(state.state) == getattr(sp.DEFAULT_TUNING, key)
        assert state.attributes["unit_of_measurement"] == "%"
    assert hass.states.get(DITHERING).state == sp.DITHER_SOFT
    await _set_number(hass, BRIGHTNESS, 20)
    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: DITHERING, ATTR_OPTION: sp.DITHER_FINE},
        blocking=True,
    )
    assert dock.tuning == sp.Tuning(brightness=20, dithering=sp.DITHER_FINE)
    assert hass.states.get(BRIGHTNESS).state == "20.0"
    assert hass.states.get(DITHERING).state == sp.DITHER_FINE


async def test_tuning_restored(hass: HomeAssistant, setup_dock) -> None:
    """The settings keep their value over a reload."""
    await _set_number(hass, BRIGHTNESS, -15)
    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: DITHERING, ATTR_OPTION: sp.DITHER_NONE},
        blocking=True,
    )
    await hass.config_entries.async_reload(setup_dock.entry_id)
    await hass.async_block_till_done()
    tuning = setup_dock.runtime_data.tuning
    assert (tuning.brightness, tuning.dithering) == (-15, sp.DITHER_NONE)


async def test_tuning_is_used_and_redoes_preview(
    hass: HomeAssistant, setup_dock
) -> None:
    """The preview uses the settings and is redone shortly after a change."""
    dock = setup_dock.runtime_data
    elements = [{"type": "emoji", "value": "🤗", "x": 0, "y": 0}]
    await _set_number(hass, BRIGHTNESS, 10)
    with patch(
        "custom_components.vidabay.device.async_compose", wraps=async_compose
    ) as compose:
        await hass.services.async_call(
            DOMAIN, "preview", {"elements": elements}, blocking=True
        )
        assert compose.call_args.kwargs["tuning"].brightness == 10
        first = dock.picture_updated
        await _set_number(hass, BRIGHTNESS, 30)
        await _set_number(hass, BRIGHTNESS, 40)
        assert compose.call_count == 1  # waits for the last change
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
        await hass.async_block_till_done()
    assert compose.call_count == 2
    assert compose.call_args.kwargs["tuning"].brightness == 40
    assert compose.call_args.args[2] == elements
    assert dock.picture_updated != first


async def test_preview_not_redone_while_sending(
    hass: HomeAssistant, setup_dock
) -> None:
    """While sending, the preview keeps showing what is being sent."""
    dock = setup_dock.runtime_data
    await hass.services.async_call(
        DOMAIN,
        "preview",
        {"elements": [{"type": "emoji", "value": "🤗"}]},
        blocking=True,
    )
    dock.status = "sending"
    with patch("custom_components.vidabay.device.async_compose") as compose:
        await _set_number(hass, BRIGHTNESS, 30)
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
        await hass.async_block_till_done()
    compose.assert_not_called()


async def test_failed_redo_is_logged(
    hass: HomeAssistant, setup_dock, caplog: pytest.LogCaptureFixture
) -> None:
    """A redo that fails only logs; the old preview stays."""
    dock = setup_dock.runtime_data
    await hass.services.async_call(
        DOMAIN,
        "preview",
        {"elements": [{"type": "emoji", "value": "🤗"}]},
        blocking=True,
    )
    picture = dock.picture
    with patch(
        "custom_components.vidabay.device.async_compose",
        AsyncMock(side_effect=ElementError("invalid_elements")),
    ):
        await _set_number(hass, BRIGHTNESS, 30)
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
        await hass.async_block_till_done()
    assert dock.picture == picture
    assert "not redone" in caplog.text


async def test_redo_waits_for_the_send(hass: HomeAssistant, setup_dock) -> None:
    """A setting changed while sending shows in the preview after the send."""
    dock = setup_dock.runtime_data
    await hass.services.async_call(
        DOMAIN,
        "preview",
        {"elements": [{"type": "emoji", "value": "🤗"}]},
        blocking=True,
    )
    dock.status = "sending"
    with patch(
        "custom_components.vidabay.device.async_compose", wraps=async_compose
    ) as compose:
        await _set_number(hass, BRIGHTNESS, 30)
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
        await hass.async_block_till_done()
        compose.assert_not_called()
        dock._finish_error(SendError("cancelled"))
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2))
        await hass.async_block_till_done()
    assert compose.call_count == 1
    assert compose.call_args.kwargs["tuning"].brightness == 30


async def test_late_redo_does_not_hide_newer_image(
    hass: HomeAssistant, setup_dock
) -> None:
    """A slow redo that ends after a newer preview leaves the newer one shown."""
    dock = setup_dock.runtime_data
    old = [{"type": "emoji", "value": "🤗"}]
    new = [{"type": "emoji", "value": "❤️"}]
    await hass.services.async_call(DOMAIN, "preview", {"elements": old}, blocking=True)
    release = asyncio.Event()

    async def slow_first(*args, **kwargs):
        if args[2] == old:
            await release.wait()
        return await async_compose(*args, **kwargs)

    with patch("custom_components.vidabay.device.async_compose", slow_first):
        await _set_number(hass, BRIGHTNESS, 30)
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
        await asyncio.sleep(0)
        await hass.services.async_call(
            DOMAIN, "preview", {"elements": new}, blocking=True
        )
        newer = dock.picture
        release.set()
        await hass.async_block_till_done()
    assert dock.picture == newer
    assert dock._last_input.elements == new


SEND_PREVIEW = "button.vidabay_dock_send_preview"


async def _press(hass: HomeAssistant, entity_id: str) -> None:
    await hass.services.async_call(
        BUTTON_DOMAIN, SERVICE_PRESS, {ATTR_ENTITY_ID: entity_id}, blocking=True
    )


async def test_send_preview_needs_a_preview(hass: HomeAssistant, setup_dock) -> None:
    """Without a prepared image there is nothing to send again."""
    with pytest.raises(ServiceValidationError) as err:
        await _press(hass, SEND_PREVIEW)
    assert err.value.translation_key == "no_preview"


async def test_send_preview_sends_the_preview(
    hass: HomeAssistant, setup_dock, mock_send
) -> None:
    """The button sends the preview's photo and elements, keeping its name."""
    load, transfer = mock_send
    elements = [{"type": "emoji", "value": "🤗"}]
    await hass.services.async_call(
        DOMAIN,
        "preview",
        {
            "media": {
                "media_content_id": image_item().media_content_id,
                "media_content_type": "image/jpeg",
            },
            "elements": elements,
        },
        blocking=True,
    )
    load.reset_mock()
    await _press(hass, SEND_PREVIEW)
    await hass.async_block_till_done()
    load.assert_not_called()  # the photo is not loaded again
    image, sent, _name = transfer.call_args.args
    assert image.size == (400, 400)
    assert sent == elements
    assert hass.states.get(SENSOR).state == "ready"
    assert hass.states.get(SENSOR).attributes["last_image"] == "beach.jpg"
    dock = setup_dock.runtime_data
    dock.status = "sending"
    with pytest.raises(ServiceValidationError) as err:
        await _press(hass, SEND_PREVIEW)
    assert err.value.translation_key == "busy"


async def test_failed_send_keeps_preview_name(
    hass: HomeAssistant, setup_dock, mock_send
) -> None:
    """A send that fails before preparing leaves the preview and its name."""
    _load, transfer = mock_send
    media = {"media_content_id": image_item().media_content_id}
    media["media_content_type"] = "image/jpeg"
    await hass.services.async_call(DOMAIN, "preview", {"media": media}, blocking=True)
    transfer.side_effect = SendError("dock_not_found")
    other = {**media, "media_content_id": image_item("other.jpg").media_content_id}
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN, "send_image", {"media": other}, blocking=True
        )
    transfer.side_effect = None
    transfer.return_value = TransferResult(INFO, 200, 29.1)
    await _press(hass, SEND_PREVIEW)
    await hass.async_block_till_done()
    assert hass.states.get(SENSOR).attributes["last_image"] == "beach.jpg"
