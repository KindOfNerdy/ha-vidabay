"""Load an image from a media source and prepare it for the Snap."""

from __future__ import annotations

from datetime import timedelta
from io import BytesIO
import logging
from pathlib import Path
from urllib.parse import quote

from aiohttp import ClientError
from homeassistant.components import media_source
from homeassistant.components.http.auth import async_sign_path
from homeassistant.components.media_player import (
    CONTENT_AUTH_EXPIRY_TIME,
    async_process_play_media_url,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.network import NoURLAvailableError, get_url
from PIL import Image, UnidentifiedImageError

from . import protocol as sp
from .const import MAX_IMAGE_BYTES

_LOGGER = logging.getLogger(__name__)


class ImageError(Exception):
    """The image could not be loaded; ``reason`` is a translation key."""

    def __init__(self, reason: str, detail: str = "") -> None:
        """Store reason and detail."""
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


async def async_load_image(hass: HomeAssistant, media_id: str) -> Image.Image:
    """Return the decoded image behind a media source id."""
    raw = await _async_load_bytes(hass, media_id)
    return await hass.async_add_executor_job(decode_image, raw)


async def _async_load_bytes(hass: HomeAssistant, media_id: str) -> bytes:
    # Sources that hand out a single image directly.
    if image := await media_source.async_get_media_image(hass, media_id):
        return image.content
    try:
        play = await media_source.async_resolve_media(hass, media_id, None)
    except (media_source.Unresolvable, HomeAssistantError, ValueError) as err:
        raise ImageError("image_not_found", str(err)) from err
    if play.mime_type and not play.mime_type.startswith("image/"):
        raise ImageError("not_an_image", play.mime_type)
    if play.path is not None:
        return await hass.async_add_executor_job(_read_file, play.path)
    # Sources without a file (e.g. Immich) serve the image over Home
    # Assistant's own HTTP server: fetch it there with a signed URL.
    try:
        url, verify_ssl = _media_url(hass, play.url)
    except HomeAssistantError as err:
        raise ImageError("image_not_found", str(err)) from err
    session = async_get_clientsession(hass, verify_ssl=verify_ssl)
    try:
        async with session.get(url) as response:
            response.raise_for_status()
            raw = bytearray()
            async for chunk in response.content.iter_chunked(1 << 16):
                raw += chunk
                if len(raw) > MAX_IMAGE_BYTES:
                    raise ImageError("image_too_large")
    except (ClientError, TimeoutError) as err:
        raise ImageError("image_not_found", str(err)) from err
    return bytes(raw)


def _media_url(hass: HomeAssistant, url: str) -> tuple[str, bool]:
    """Return the URL to fetch and whether to verify its certificate.

    Paths on Home Assistant itself go to the internal URL (or the local IP),
    never through the external URL, so no hairpin NAT is needed. The
    certificate is not checked there: it is our own server, often reached by
    IP while the certificate names a domain.
    """
    if not url.startswith("/"):
        return async_process_play_media_url(hass, url), True
    signed = async_sign_path(
        hass, quote(url), timedelta(seconds=CONTENT_AUTH_EXPIRY_TIME)
    )
    try:
        base = get_url(hass, allow_external=False, allow_cloud=False, allow_ip=True)
    except NoURLAvailableError:
        return async_process_play_media_url(hass, url), True
    return f"{base}{signed}", False


def _read_file(path: Path) -> bytes:
    try:
        if path.stat().st_size > MAX_IMAGE_BYTES:
            raise ImageError("image_too_large")
        return path.read_bytes()
    except OSError as err:
        raise ImageError("image_not_found", str(err)) from err


def decode_image(raw: bytes) -> Image.Image:
    """Decode image bytes (runs in the executor)."""
    try:
        image = Image.open(BytesIO(raw))
        image.load()
    except (
        UnidentifiedImageError,
        Image.DecompressionBombError,
        OSError,
        ValueError,
    ) as err:
        raise ImageError("unsupported_image", str(err)) from err
    return image


def build_image_data(
    image: Image.Image,
    device_info: sp.DeviceInfo,
    saturation: float = sp.DEFAULT_SATURATION,
) -> bytes:
    """Prepare and pack the image for the screen the dock reported (executor)."""
    target = sp.target_from_device_info(device_info)
    return sp.image_bytes(image, target, saturation)
