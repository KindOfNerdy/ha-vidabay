"""Actions vidabay.send_image and vidabay.preview."""

from __future__ import annotations

import base64
from typing import Any

from homeassistant.const import CommonServiceArgument
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import service
from homeassistant.helpers.selector import MediaSelector
import probatio

from . import protocol as sp
from .compose import ELEMENT_TYPES, MAX_ELEMENTS
from .const import (
    ATTR_CROP,
    ATTR_ELEMENTS,
    ATTR_MEDIA,
    DOMAIN,
    SERVICE_PREVIEW,
    SERVICE_SEND_IMAGE,
)
from .device import VidaBayDock


def _element(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise probatio.Invalid("each element must be a mapping")
    if value.get("type") not in ELEMENT_TYPES:
        raise probatio.Invalid(
            f"unknown element type {value.get('type')!r}; "
            f"use one of {', '.join(sorted(ELEMENT_TYPES))}"
        )
    return value


_PERCENT = probatio.All(probatio.Coerce(float), probatio.Range(min=0, max=100))

SCHEMA = probatio.Schema(
    {
        probatio.Optional(CommonServiceArgument.CONFIG_ENTRY_ID): str,
        probatio.Optional(ATTR_MEDIA): MediaSelector({"accept": ["image/*"]}),
        probatio.Optional(ATTR_ELEMENTS): probatio.All(
            [_element], probatio.Length(max=MAX_ELEMENTS)
        ),
        probatio.Optional(ATTR_CROP): {
            probatio.Optional("x"): _PERCENT,
            probatio.Optional("y"): _PERCENT,
            probatio.Optional("zoom"): probatio.All(
                probatio.Coerce(float), probatio.Range(min=1, max=10)
            ),
        },
    }
)


def _target(
    call: ServiceCall,
) -> tuple[VidaBayDock, str | None, list[dict[str, Any]], sp.Crop]:
    entry = service.async_get_config_entry(
        call.hass, DOMAIN, call.data.get(CommonServiceArgument.CONFIG_ENTRY_ID)
    )
    media = call.data.get(ATTR_MEDIA)
    media_id = media["media_content_id"] if media else None
    elements = call.data.get(ATTR_ELEMENTS) or []
    if media_id is None and not elements:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="nothing_to_send"
        )
    crop = sp.Crop(**call.data.get(ATTR_CROP) or {})
    return entry.runtime_data, media_id, elements, crop


async def _async_send_image(call: ServiceCall) -> None:
    dock, media_id, elements, crop = _target(call)
    await dock.async_send_media(media_id, elements, crop)


async def _async_preview(call: ServiceCall) -> ServiceResponse:
    dock, media_id, elements, crop = _target(call)
    png = await dock.async_preview(media_id, elements, crop)
    if not call.return_response:
        return None
    return {"image": "data:image/png;base64," + base64.b64encode(png).decode()}


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""
    hass.services.async_register(DOMAIN, SERVICE_SEND_IMAGE, _async_send_image, SCHEMA)
    hass.services.async_register(
        DOMAIN,
        SERVICE_PREVIEW,
        _async_preview,
        SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
