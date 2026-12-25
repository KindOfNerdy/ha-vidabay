"""The card's files and endpoints."""

from __future__ import annotations

from http import HTTPStatus
from io import BytesIO
import re
from unittest.mock import AsyncMock, patch

from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL
from homeassistant.core import HomeAssistant
from PIL import Image
import pytest

from custom_components.vidabay.const import DOMAIN, MAX_UPLOAD_BYTES, MAX_UPLOADS
from custom_components.vidabay.frontend import CARD_PATH
from custom_components.vidabay.images import (
    DATA_UPLOADS,
    ImageError,
    async_load_image,
    async_store_upload,
)
from custom_components.vidabay.protocol import DEFAULT_TUNING, Tuning

UPLOAD_URL = "/api/vidabay/upload"


def png(size: tuple[int, int] = (20, 10)) -> bytes:
    out = BytesIO()
    Image.new("RGB", size, "red").save(out, format="PNG")
    return out.getvalue()


async def test_card_is_loaded(hass: HomeAssistant, setup_dock, hass_client) -> None:
    """Every dashboard gets the card, with the version against old caches."""
    (url,) = hass.data[DATA_EXTRA_MODULE_URL]
    assert url.startswith("/vidabay/vidabay-card.js?v=")
    client = await hass_client()
    for path, content in ((url, b"vidabay-card"), ("/vidabay/text.ttf", b"glyf")):
        response = await client.get(path)
        assert response.status == HTTPStatus.OK
        assert content in await response.read()


async def test_upload(hass: HomeAssistant, setup_dock, hass_client) -> None:
    """A photo from the card can be used in the action."""
    client = await hass_client()
    response = await client.post(UPLOAD_URL, data=png())
    assert response.status == HTTPStatus.OK
    media_id = (await response.json())["media_content_id"]
    image = await async_load_image(hass, media_id)
    assert image.size == (20, 10)
    answer = await hass.services.async_call(
        DOMAIN,
        "preview",
        {
            "media": {"media_content_id": media_id, "media_content_type": "image/png"},
            "crop": {"x": 10, "zoom": 2},
        },
        blocking=True,
        return_response=True,
    )
    assert answer["image"].startswith("data:image/png")


async def test_upload_needs_login(
    hass: HomeAssistant, setup_dock, hass_client_no_auth
) -> None:
    client = await hass_client_no_auth()
    response = await client.post(UPLOAD_URL, data=png())
    assert response.status == HTTPStatus.UNAUTHORIZED
    assert not hass.data.get(DATA_UPLOADS)


@pytest.mark.parametrize(
    ("body", "status"),
    [
        (b"no image", HTTPStatus.BAD_REQUEST),
        (b"", HTTPStatus.BAD_REQUEST),
        (bytes(MAX_UPLOAD_BYTES + 1), HTTPStatus.REQUEST_ENTITY_TOO_LARGE),
    ],
)
async def test_bad_uploads(
    hass: HomeAssistant, setup_dock, hass_client, body: bytes, status: HTTPStatus
) -> None:
    client = await hass_client()
    response = await client.post(UPLOAD_URL, data=body)
    assert response.status == status
    assert not hass.data.get(DATA_UPLOADS)


async def test_upload_with_too_many_pixels(hass: HomeAssistant) -> None:
    """Small files can hold huge pictures; they are refused before decoding."""
    with (
        patch("custom_components.vidabay.images.MAX_UPLOAD_PIXELS", 100),
        patch("PIL.ImageFile.ImageFile.load") as decode,
        pytest.raises(ImageError) as err,
    ):
        await async_store_upload(hass, png())
    assert err.value.reason == "image_too_large"
    decode.assert_not_called()


async def test_old_uploads_are_dropped(hass: HomeAssistant) -> None:
    ids = [await async_store_upload(hass, png()) for _ in range(MAX_UPLOADS + 1)]
    assert len(hass.data[DATA_UPLOADS]) == MAX_UPLOADS
    with pytest.raises(ImageError) as err:
        await async_load_image(hass, ids[0])
    assert err.value.reason == "upload_expired"
    await async_load_image(hass, ids[-1])


async def test_random_image(hass: HomeAssistant, setup_dock, hass_ws_client) -> None:
    """The card asks for a random photo of the selected source."""
    client = await hass_ws_client(hass)
    request = {
        "type": "vidabay/random_image",
        "config_entry_id": setup_dock.entry_id,
        "avoid": "media-source://x/old",
    }
    await client.send_json_auto_id(request)
    answer = await client.receive_json()
    assert answer["error"]["translation_key"] == "no_source"

    dock = setup_dock.runtime_data
    dock.selected = "Album: A"
    dock.sources = {"Album: A": "media-source://x/a"}
    with patch(
        "custom_components.vidabay.device.async_random_image", AsyncMock()
    ) as pick:
        pick.return_value.media_content_id = "media-source://x/new"
        await client.send_json_auto_id(request)
        answer = await client.receive_json()
        pick.assert_awaited_once_with(
            hass, "media-source://x/a", avoid="media-source://x/old"
        )
        assert answer["result"] == {"media_content_id": "media-source://x/new"}
        pick.return_value = None
        await client.send_json_auto_id(request)
        answer = await client.receive_json()
        assert answer["error"]["translation_key"] == "no_images"

    await client.send_json_auto_id({**request, "config_entry_id": "other"})
    answer = await client.receive_json()
    assert answer["error"]["translation_key"] == "service_config_entry_not_found"


def test_card_knows_the_app_values() -> None:
    """The card's "like the app" button sets the integration's defaults."""
    card = CARD_PATH.read_text(encoding="utf-8")
    look = re.search(r"const APP_LOOK = \{(.*?)\};", card)
    dithering = re.search(r'const APP_DITHERING = "(.*?)";', card)
    assert look and dithering
    values = dict(re.findall(r"(\w+): (-?\d+)", look[1]))
    tuning = {key: float(value) for key, value in values.items()}
    assert Tuning(**tuning, dithering=dithering[1]) == DEFAULT_TUNING
    assert len(tuning) == 4
