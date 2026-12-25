"""The dashboard card and what it needs from the server."""

from __future__ import annotations

from http import HTTPStatus
from pathlib import Path
from typing import Any

from aiohttp import web
from homeassistant.components import websocket_api
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import (
    KEY_HASS,
    HomeAssistantView,
    StaticPathConfig,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import service
from homeassistant.loader import async_get_integration
import odl_renderer
import probatio

from .const import DOMAIN, MAX_UPLOAD_BYTES
from .images import ImageError, async_read_limited, async_store_upload

CARD_URL = f"/{DOMAIN}/vidabay-card.js"
FONT_URL = f"/{DOMAIN}/text.ttf"  # what texts are drawn with
CARD_PATH = Path(__file__).parent / "www" / "vidabay-card.js"
FONT_PATH = Path(odl_renderer.__file__).parent / "assets" / "ppb.ttf"


async def async_setup_frontend(hass: HomeAssistant) -> None:
    """Load the card in every dashboard and register its endpoints."""
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(CARD_URL, str(CARD_PATH), True),
            StaticPathConfig(FONT_URL, str(FONT_PATH), True),
        ]
    )
    integration = await async_get_integration(hass, DOMAIN)
    add_extra_js_url(hass, f"{CARD_URL}?v={integration.version}")
    hass.http.register_view(UploadView)
    websocket_api.async_register_command(hass, ws_random_image)


class UploadView(HomeAssistantView):
    """Takes a photo or sticker from the card; needs a logged-in user."""

    url = f"/api/{DOMAIN}/upload"
    name = f"api:{DOMAIN}:upload"

    async def post(self, request: web.Request) -> web.Response:
        """Keep the image in the request body and return its media id."""
        try:
            raw = await async_read_limited(request.content, MAX_UPLOAD_BYTES)
            media_id = await async_store_upload(request.app[KEY_HASS], raw)
        except ImageError as err:
            too_large = err.reason == "image_too_large"
            return self.json_message(
                err.reason,  # a translation key, like the actions' errors
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE
                if too_large
                else HTTPStatus.BAD_REQUEST,
            )
        return self.json({"media_content_id": media_id})


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/random_image",
        probatio.Required("config_entry_id"): str,
        probatio.Optional("avoid"): str,
    }
)
@websocket_api.async_response
async def ws_random_image(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Pick a random image of the dock's selected source."""
    entry = service.async_get_config_entry(hass, DOMAIN, msg["config_entry_id"])
    media_id = await entry.runtime_data.async_pick_random(msg.get("avoid"))
    connection.send_result(msg["id"], {"media_content_id": media_id})
