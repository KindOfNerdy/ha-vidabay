"""Put text, emoji, icons and stickers on the picture before it goes to the Snap.

Elements follow the OpenDisplay Language (ODL) and are drawn by odl-renderer,
plus an ``emoji`` element for colour emoji. Pictures (``emoji``, ``dlimg``)
are dithered together with the photo. Text, icons and shapes are drawn after
dithering in the screen's own colours, so they stay sharp; they always lie
on top of the pictures.
"""

from __future__ import annotations

from io import BytesIO
import math
from typing import Any

from homeassistant.components.media_source import is_media_source_id
from homeassistant.core import HomeAssistant
from odl_renderer import generate_image, should_show_element
from odl_renderer.coordinates import CoordinateParser
from odl_renderer.types import ElementType
from PIL import Image

from . import protocol as sp
from .emoji import render_emoji
from .images import async_load_image, is_upload

EMOJI: str = "emoji"
STICKER: str = ElementType.DLIMG.value
PICTURE_TYPES = frozenset({EMOJI, STICKER})
TURNABLE_TYPES = frozenset({"text", "icon"})  # drawn types that know "rotate"
# Only what a photo greeting needs. Other ODL types (plots, patterns, QR codes,
# debug grids) have loops and caches driven by unchecked values.
ELEMENT_TYPES = frozenset(
    {EMOJI, STICKER, "text", "icon", "rectangle", "circle", "ellipse", "line"}
)
MAX_ELEMENTS = 50
MAX_TEXT = 500  # characters per value
MAX_FONT_SIZE = 200  # text and icons; odl caches every font size it sees
MAX_SPAN = 2  # sizes and positions: at most this many screen sides
COORDINATE_KEYS = ("x", "y", "x_start", "x_end", "y_start", "y_end")
SPAN_KEYS = ("xsize", "ysize", "max_width", "radius")
# key -> (minimum, maximum) in pixels
FIXED_LIMITS = {
    "stroke_width": (0, 20),
    "width": (0, 50),
    "dash_length": (1, 400),
    "space_length": (1, 400),
}

TRANSPARENT = "#00000000"
OPAQUE = 128  # alpha from which a drawn pixel counts

_ANCHOR_X = {"l": 0.0, "m": 0.5, "r": 1.0}
_ANCHOR_Y = {"t": 0.0, "m": 0.5, "b": 1.0}

type Stickers = dict[str, Image.Image]


class ElementError(Exception):
    """An element cannot be drawn; ``reason`` is a translation key."""

    def __init__(self, reason: str, detail: str = "") -> None:
        """Store reason and detail."""
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


async def async_compose(
    hass: HomeAssistant,
    image: Image.Image | None,
    elements: list[dict[str, Any]],
    target: sp.Target,
    stickers: Stickers | None = None,
    *,
    tuning: sp.Tuning = sp.DEFAULT_TUNING,
) -> Image.Image:
    """Return the finished screen image (mode "P", palette of the target).

    ``image`` must already be fitted to the target (``protocol.fit_image``).

    ``tuning`` applies to the photo and stickers, not to drawn elements.

    Loaded stickers are kept in ``stickers`` (if given), so a second run for
    another screen does not load them again. Raises ElementError, or
    ImageError if a sticker cannot be loaded.
    """
    size = (target.width, target.height)
    elements = [e for e in elements if should_show_element(e)]
    _check_limits(elements, size)
    pictures = [e for e in elements if e.get("type") in PICTURE_TYPES]
    drawn = [e for e in elements if e.get("type") not in PICTURE_TYPES]

    stickers = {} if stickers is None else stickers
    await _async_load_stickers(hass, pictures, stickers, size)
    base = await hass.async_add_executor_job(_base, image, target)
    if pictures:
        pictures = await hass.async_add_executor_job(
            _as_images, pictures, stickers, size
        )
        layer = await _async_draw(pictures, size)
        base = await hass.async_add_executor_job(_over, base, layer)
    screen = await hass.async_add_executor_job(_dither, base, target, tuning)
    if drawn:
        layer = await _async_draw_all(drawn, size)
        screen = await hass.async_add_executor_job(_stamp, screen, layer, target)
    return screen


def to_png(screen: Image.Image) -> bytes:
    """PNG of a finished screen image (blocking)."""
    out = BytesIO()
    screen.save(out, format="PNG")
    return out.getvalue()


def _check_limits(elements: list[dict[str, Any]], size: tuple[int, int]) -> None:
    """Refuse values that would make drawing slow or memory-hungry."""
    coords = CoordinateParser(*size)
    span = MAX_SPAN * max(size)
    for index, element in enumerate(elements):
        if element.get("type") not in ELEMENT_TYPES:
            raise ElementError(
                "invalid_elements", f"element {index}: type {element.get('type')!r}"
            )
        if isinstance(value := element.get("value"), str) and len(value) > MAX_TEXT:
            raise ElementError(
                "invalid_elements", f"element {index}: value longer than {MAX_TEXT}"
            )
        limits = dict.fromkeys(COORDINATE_KEYS, (-span, span))
        limits |= dict.fromkeys(SPAN_KEYS, (0, span))
        limits |= FIXED_LIMITS
        limits["size"] = (
            0,
            max(size) if element["type"] in PICTURE_TYPES else MAX_FONT_SIZE,
        )
        for key, (low, high) in limits.items():
            if key not in element:
                continue
            try:
                pixels = coords.parse_size(
                    element[key], is_width=not key.startswith("y")
                )
            except (TypeError, ValueError, OverflowError) as err:
                raise ElementError(
                    "invalid_elements", f"element {index}: {key}: {err}"
                ) from err
            if not low <= pixels <= high:
                raise ElementError(
                    "invalid_elements",
                    f"element {index}: {key} must be between {low} and {high}",
                )


# --- loading -----------------------------------------------------------------


async def _async_load_stickers(
    hass: HomeAssistant,
    pictures: list[dict[str, Any]],
    stickers: Stickers,
    size: tuple[int, int],
) -> None:
    """Load each sticker's media-source id once, shrunk to the screen."""
    for element in pictures:
        if element.get("type") != STICKER:
            continue
        url = element.get("url")
        if not isinstance(url, str) or not url:
            raise ElementError("invalid_elements", "dlimg needs a url")
        if url in stickers:
            continue
        if not is_media_source_id(url) and not is_upload(url):
            # odl-renderer could fetch URLs, read files or decode data of any
            # size; anyone who may call the action must not do that with it.
            raise ElementError("sticker_source", url[:100])
        image = await async_load_image(hass, url)
        stickers[url] = await hass.async_add_executor_job(_fitted, image, size)


# --- drawing -----------------------------------------------------------------


def _base(image: Image.Image | None, target: sp.Target) -> Image.Image:
    size = (target.width, target.height)
    if image is None:
        return Image.new("RGB", size, (255, 255, 255))
    if image.size != size:
        raise ValueError(f"photo is {image.size}, not fitted to {size}")
    return image.convert("RGB")


def _as_images(
    pictures: list[dict[str, Any]], stickers: Stickers, size: tuple[int, int]
) -> list[dict[str, Any]]:
    """Emoji become images; stickers get their loaded image (odl takes PIL images)."""
    coords = CoordinateParser(*size)
    result = []
    for element in pictures:
        if element["type"] == EMOJI:
            converted = _placed(element, coords, None)
        elif "size" in element:
            converted = _placed(element, coords, stickers[element["url"]])
        else:
            converted = {**element, "url": stickers[element["url"]]}
        result.append(converted)
    return result


def _fitted(sticker: Image.Image, size: tuple[int, int]) -> Image.Image:
    sticker = sticker.convert("RGBA")
    sticker.thumbnail(size, Image.Resampling.LANCZOS)  # never larger than the screen
    return sticker


def _angle(element: dict[str, Any]) -> float:
    """Clockwise angle of an element in degrees, 0 to 360."""
    angle = float(element.get("rotate", 0))
    if not math.isfinite(angle):
        raise ValueError(f"rotate {angle}")
    return angle % 360


def _check_span(pixels: int, coords: CoordinateParser) -> None:
    if pixels > MAX_SPAN * max(coords.width, coords.height):
        raise ValueError("too large; use a smaller size or fewer emoji")


def _placed(
    element: dict[str, Any], coords: CoordinateParser, sticker: Image.Image | None
) -> dict[str, Any]:
    """Emoji or sticker as image element, placed by size (height) and anchor."""
    try:
        height = coords.parse_size(element.get("size", 64), is_width=False)
        x = coords.parse_x(element.get("x", 0))
        y = coords.parse_y(element.get("y", 0))
        anchor = str(element.get("anchor", "lt"))
        if len(anchor) != 2 or anchor[0] not in _ANCHOR_X or anchor[1] not in _ANCHOR_Y:
            raise ValueError(f"anchor {anchor!r} (use l/m/r + t/m/b, e.g. 'mm')")
        if sticker is None:
            picture = render_emoji(str(element["value"]), height)
        else:
            width = max(round(sticker.width * height / sticker.height), 1)
            _check_span(width, coords)  # before a flat sticker gets huge
            picture = sticker.resize((width, max(height, 1)), Image.Resampling.LANCZOS)
        _check_span(max(picture.size), coords)
        if angle := _angle(element):
            # Rotated here, so the box below fits the turned picture.
            picture = picture.rotate(-angle, Image.Resampling.BICUBIC, expand=True)
    except (KeyError, TypeError, ValueError) as err:
        raise ElementError("invalid_elements", f"{element['type']}: {err}") from err
    converted = {
        "type": STICKER,
        "url": picture,
        "x": round(x - picture.width * _ANCHOR_X[anchor[0]]),
        "y": round(y - picture.height * _ANCHOR_Y[anchor[1]]),
        "xsize": picture.width,
        "ysize": picture.height,
    }
    return converted


async def _async_draw(
    elements: list[dict[str, Any]], size: tuple[int, int]
) -> Image.Image:
    try:
        return await generate_image(
            size[0],
            size[1],
            elements,
            background=TRANSPARENT,
            allow_source=_refuse_sources,
        )
    except ValueError as err:  # includes refused sources
        raise ElementError("invalid_elements", str(err)) from err


async def _async_turned(
    element: dict[str, Any], size: tuple[int, int]
) -> dict[str, Any] | None:
    """Text or icon turned around its position, as image element.

    odl-renderer can turn elements itself, but cuts off what lies outside the
    screen before turning. So it draws them in the middle of a larger canvas.
    """
    coords = CoordinateParser(*size)
    try:
        x, y = coords.parse_x(element["x"]), coords.parse_y(element["y"])
        middle = {
            **element,
            "x": size[0],
            "y": size[1],
            "rotation": _angle(element),
            "pivot": list(size),
        }
        # Percentages count from the real screen.
        for key, is_width in (("size", False), ("max_width", True)):
            if element.get(key) is not None:
                middle[key] = coords.parse_size(element[key], is_width=is_width)
    except (KeyError, TypeError, ValueError) as err:
        raise ElementError("invalid_elements", f"{element['type']}: {err}") from err
    layer = await _async_draw([middle], (size[0] * 2, size[1] * 2))
    if (box := layer.getbbox()) is None:
        return None
    picture = layer.crop(box)
    return {
        "type": STICKER,
        "url": picture,
        "x": x - size[0] + box[0],
        "y": y - size[1] + box[1],
        "xsize": picture.width,
        "ysize": picture.height,
    }


async def _async_draw_all(
    elements: list[dict[str, Any]], size: tuple[int, int]
) -> Image.Image:
    """Draw text, icons and shapes, including turned ones."""
    drawn = []
    for element in elements:
        if element["type"] in TURNABLE_TYPES and element.get("rotate"):
            if (turned := await _async_turned(element, size)) is not None:
                drawn.append(turned)
        else:
            drawn.append(element)
    return await _async_draw(drawn, size)


def _refuse_sources(_kind: str, _source: str) -> bool:
    """No URLs or files from elements; stickers are loaded beforehand."""
    return False


def _over(base: Image.Image, layer: Image.Image) -> Image.Image:
    return Image.alpha_composite(base.convert("RGBA"), layer.convert("RGBA")).convert(
        "RGB"
    )


def _dither(base: Image.Image, target: sp.Target, tuning: sp.Tuning) -> Image.Image:
    return sp.dither(sp.enhance(base, tuning), target, tuning.dithering)


def _stamp(screen: Image.Image, layer: Image.Image, target: sp.Target) -> Image.Image:
    """Copy the drawn pixels, mapped to the nearest screen colour, onto the screen."""
    layer = layer.convert("RGBA")
    mask = layer.getchannel("A").point(lambda alpha: 255 if alpha >= OPAQUE else 0)
    screen = screen.copy()
    screen.paste(sp.nearest(layer.convert("RGB"), target), mask=mask)
    return screen
