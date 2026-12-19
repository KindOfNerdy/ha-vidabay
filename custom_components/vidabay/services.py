"""Action vidabay.send_image: send one given image to a dock."""

from __future__ import annotations

from homeassistant.const import CommonServiceArgument
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.helpers import service
from homeassistant.helpers.selector import MediaSelector
import probatio

from .const import ATTR_MEDIA, DOMAIN, SERVICE_SEND_IMAGE

SEND_IMAGE_SCHEMA = probatio.Schema(
    {
        probatio.Optional(CommonServiceArgument.CONFIG_ENTRY_ID): str,
        probatio.Required(ATTR_MEDIA): MediaSelector({"accept": ["image/*"]}),
    }
)


async def _async_send_image(call: ServiceCall) -> None:
    entry = service.async_get_config_entry(
        call.hass, DOMAIN, call.data.get(CommonServiceArgument.CONFIG_ENTRY_ID)
    )
    await entry.runtime_data.async_send_media(call.data[ATTR_MEDIA]["media_content_id"])


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""
    hass.services.async_register(
        DOMAIN, SERVICE_SEND_IMAGE, _async_send_image, SEND_IMAGE_SCHEMA
    )
