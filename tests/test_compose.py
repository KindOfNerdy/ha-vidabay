"""Drawing text, emoji, icons and stickers onto the picture."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from PIL import Image
import pytest

from custom_components.vidabay import protocol as sp
from custom_components.vidabay.compose import ElementError, async_compose, to_png
from custom_components.vidabay.images import ImageError

TARGET = sp.Target(400, 400, 4, 1, 0, 0)
BLACK, WHITE, YELLOW, RED = range(4)

UPLOAD = "vidabay-upload://abc"


def gradient() -> Image.Image:
    """A photo stand-in that dithers into all colours."""
    image = Image.new("RGB", (400, 400))
    image.putdata(
        [(x % 256, y % 256, (x + y) % 256) for y in range(400) for x in range(400)]
    )
    return image


def indices(screen: Image.Image, box: tuple[int, int, int, int]) -> set[int]:
    return set(screen.crop(box).getdata())


async def test_no_elements_is_unchanged(hass: HomeAssistant) -> None:
    """Without elements the result is byte for byte the old image."""
    photo = gradient()
    screen = await async_compose(hass, photo, [], TARGET)
    assert screen.mode == "P"
    assert sp.screen_bytes(screen, TARGET) == sp.image_bytes(photo, TARGET)


async def test_tuning_is_applied(hass: HomeAssistant) -> None:
    """The picture settings reach the photo, the drawn elements stay solid."""
    photo = gradient()
    tuning = sp.Tuning(brightness=30, dithering=sp.DITHER_NONE)
    screen = await async_compose(
        hass,
        photo,
        [
            {
                "type": "rectangle",
                "x_start": 0,
                "y_start": 0,
                "x_end": 99,
                "y_end": 99,
                "fill": "black",
            }
        ],
        TARGET,
        tuning=tuning,
    )
    expected = sp.prepare_image(photo, TARGET, tuning)
    assert (
        screen.crop((200, 200, 400, 400)).tobytes()
        == expected.crop((200, 200, 400, 400)).tobytes()
    )
    assert indices(screen, (0, 0, 99, 99)) == {0}


async def test_drawn_elements_are_solid(hass: HomeAssistant) -> None:
    """Shapes and text use pure screen colours, without dither noise."""
    screen = await async_compose(
        hass,
        gradient(),
        [
            {
                "type": "rectangle",
                "x_start": 20,
                "y_start": 20,
                "x_end": 120,
                "y_end": 120,
                "fill": "red",
                "outline": "red",
            },
            {
                "type": "text",
                "value": "Hi",
                "x": 200,
                "y": 200,
                "size": 60,
                "color": "yellow",
            },
        ],
        TARGET,
    )
    assert indices(screen, (25, 25, 115, 115)) == {RED}
    assert YELLOW in indices(screen, (200, 200, 280, 270))
    # the photo around stays dithered
    assert len(indices(screen, (300, 0, 400, 100))) > 1


async def test_only_elements_on_white(hass: HomeAssistant) -> None:
    """Without an image the elements are drawn on white."""
    screen = await async_compose(
        hass,
        None,
        [
            {
                "type": "icon",
                "value": "mdi:heart",
                "x": 0,
                "y": 0,
                "size": 100,
                "color": "red",
            }
        ],
        TARGET,
    )
    assert indices(screen, (300, 300, 400, 400)) == {WHITE}
    assert RED in indices(screen, (0, 0, 100, 100))


async def test_emoji_in_colour_and_anchor(hass: HomeAssistant) -> None:
    """An emoji keeps its colours; the anchor places it."""
    screen = await async_compose(
        hass,
        None,
        [
            {
                "type": "emoji",
                "value": "🤗",
                "x": "100%",
                "y": "100%",
                "anchor": "rb",
                "size": 100,
            }
        ],
        TARGET,
    )
    assert YELLOW in indices(screen, (300, 300, 400, 400))
    assert indices(screen, (0, 0, 200, 200)) == {WHITE}


@pytest.mark.parametrize(
    "element",
    [
        {"type": "emoji", "value": "abc"},
        {"type": "emoji", "value": "🤗", "anchor": "xx"},
        {"type": "text", "value": "Hi", "x": 0, "y": 0, "font": "/config/secrets.yaml"},
        {"type": "dlimg", "x": 0, "y": 0, "xsize": 10, "ysize": 10},
    ],
)
async def test_invalid_elements(hass: HomeAssistant, element: dict) -> None:
    """Broken elements and file sources are refused."""
    with pytest.raises(ElementError) as err:
        await async_compose(hass, None, [element], TARGET)
    assert err.value.reason == "invalid_elements"


@pytest.mark.parametrize("url", ["https://example.com/a.png", "/config/www/a.png"])
async def test_sticker_only_from_media_sources(hass: HomeAssistant, url: str) -> None:
    """Stickers do not reach arbitrary hosts or files."""
    element = {"type": "dlimg", "url": url, "x": 0, "y": 0, "xsize": 10, "ysize": 10}
    with pytest.raises(ElementError) as err:
        await async_compose(hass, None, [element], TARGET)
    assert err.value.reason == "sticker_source"


async def test_sticker_from_media_source(hass: HomeAssistant) -> None:
    """A sticker is loaded once per id and keeps its transparency."""
    sticker = Image.new("RGBA", (50, 50), (0, 0, 0, 0))
    sticker.paste((255, 0, 0, 255), (0, 0, 25, 50))  # left half red
    url = "media-source://media_source/local/sticker.png"
    element = {"type": "dlimg", "url": url, "x": 0, "y": 0, "xsize": 100, "ysize": 100}
    with patch(
        "custom_components.vidabay.compose.async_load_image",
        AsyncMock(return_value=sticker),
    ) as load:
        screen = await async_compose(
            hass, None, [element, {**element, "x": 200}], TARGET
        )
    load.assert_awaited_once()
    assert indices(screen, (5, 5, 45, 95)) == {RED}
    assert indices(screen, (55, 5, 95, 95)) == {WHITE}  # transparent half
    assert indices(screen, (205, 5, 245, 95)) == {RED}


async def test_sticker_load_error(hass: HomeAssistant) -> None:
    """Load errors come through as they are."""
    element = {
        "type": "dlimg",
        "url": "media-source://x/y",
        "x": 0,
        "y": 0,
        "xsize": 1,
        "ysize": 1,
    }
    with (
        patch(
            "custom_components.vidabay.compose.async_load_image",
            AsyncMock(side_effect=ImageError("image_not_found", "y")),
        ),
        pytest.raises(ImageError) as err,
    ):
        await async_compose(hass, None, [element], TARGET)
    assert err.value.reason == "image_not_found"


async def test_png(hass: HomeAssistant) -> None:
    """The preview is a PNG in screen colours."""
    screen = await async_compose(hass, None, [], TARGET)
    assert to_png(screen).startswith(b"\x89PNG")


async def test_button_layout_wraps_centred(hass: HomeAssistant) -> None:
    """The button's text wraps, stays centred and ends at the bottom."""
    from custom_components.vidabay.const import (
        BUTTON_EMOJI_ELEMENT,
        BUTTON_TEXT_ELEMENT,
    )

    text = {
        **BUTTON_TEXT_ELEMENT,
        "value": "Schöne Feiertage und einen guten Rutsch ins neue Jahr",
    }
    emoji = {**BUTTON_EMOJI_ELEMENT, "value": "❤️"}
    screen = await async_compose(hass, None, [emoji, text], TARGET)
    rows = [y for y in range(400) if indices(screen, (0, y, 400, y + 1)) != {WHITE}]
    text_rows = [y for y in rows if y > 200]
    assert max(text_rows) > 370  # down at the bottom
    assert max(text_rows) - min(text_rows) > 80  # three lines
    left = indices(screen, (0, 250, 200, 400))
    right = indices(screen, (200, 250, 400, 400))
    assert BLACK in left and BLACK in right  # centred, not shifted off one side
    assert RED in indices(screen, (300, 0, 400, 100))  # heart top right


@pytest.mark.parametrize(
    "element",
    [
        {
            "type": "line",
            "x_start": 0,
            "x_end": 10,
            "dashed": True,
            "dash_length": 0,
            "space_length": 0,
        },
        {"type": "line", "x_start": 0, "x_end": 1e9, "dashed": True, "dash_length": 1},
        {
            "type": "rectangle_pattern",
            "x_start": 0,
            "x_size": 1,
            "y_start": 0,
            "y_size": 1,
            "x_repeat": 10**6,
            "y_repeat": 10**6,
            "x_offset": 1,
            "y_offset": 1,
        },
        {"type": "qrcode", "data": "hi", "x": 0, "y": 0, "border": 1000},
        {"type": "debug_grid"},
        {"type": "emoji", "value": "😀" * 8, "size": 400},
        {"type": "text", "value": "Hi", "x": 0, "y": 0, "size": 300},
        {"type": "text", "value": "Hi", "x": 0, "y": 0, "size": -5},
        {"type": "emoji", "value": "😀", "size": 50000},
        {
            "type": "dlimg",
            "url": "media-source://x/y",
            "x": 0,
            "y": 0,
            "xsize": 100000,
            "ysize": 10,
        },
        {"type": "text", "value": "Hi", "x": 0, "y": 0, "size": "1e400"},
        {"type": "text", "value": "x" * 501, "x": 0, "y": 0},
        {"type": "emoji", "value": "😀", "rotate": "inf"},
    ],
)
async def test_limits(hass: HomeAssistant, element: dict) -> None:
    """Huge sizes and texts are refused before anything is drawn."""
    with (
        patch("custom_components.vidabay.compose.async_load_image") as load,
        pytest.raises(ElementError) as err,
    ):
        await async_compose(hass, None, [element], TARGET)
    assert err.value.reason == "invalid_elements"
    load.assert_not_called()


async def test_data_uri_sticker_refused(hass: HomeAssistant) -> None:
    """Data the caller passes in is not decoded either."""
    element = {
        "type": "dlimg",
        "url": "data:image/png;base64,AAAA",
        "x": 0,
        "y": 0,
        "xsize": 1,
        "ysize": 1,
    }
    with pytest.raises(ElementError) as err:
        await async_compose(hass, None, [element], TARGET)
    assert err.value.reason == "sticker_source"


async def test_hidden_elements_are_skipped(hass: HomeAssistant) -> None:
    """visible: false switches an element off before it is loaded."""
    element = {
        "type": "dlimg",
        "url": "https://example.com/a.png",
        "x": 0,
        "y": 0,
        "xsize": 1,
        "ysize": 1,
        "visible": "false",
    }
    screen = await async_compose(hass, None, [element], TARGET)
    assert indices(screen, (0, 0, 400, 400)) == {WHITE}


async def test_rotated_emoji_keeps_its_shape(hass: HomeAssistant) -> None:
    """A rotated emoji strip stands upright instead of being squashed."""
    element = {
        "type": "emoji",
        "value": "😀😀😀",
        "x": 0,
        "y": 0,
        "size": 50,
        "rotate": 90,
    }
    screen = await async_compose(hass, None, [element], TARGET)
    box = screen.point(lambda v: 0 if v == WHITE else 255).getbbox()
    width, height = box[2] - box[0], box[3] - box[1]
    assert height > 2 * width  # upright strip


def _box(screen: Image.Image) -> tuple[int, int, int, int]:
    return screen.point(lambda v: 0 if v == WHITE else 255).getbbox()


async def test_rotated_text_turns_around_its_position(hass: HomeAssistant) -> None:
    """A long text at the edge is turned as a whole, not cut off before."""
    element = {
        "type": "text",
        "value": "HELLO SNAP",
        "x": "95%",
        "y": "50%",
        "anchor": "mm",
        "size": "10%",
    }
    flat = _box(await async_compose(hass, None, [{**element, "x": "50%"}], TARGET))
    turned = _box(await async_compose(hass, None, [{**element, "rotate": 90}], TARGET))
    assert abs((flat[2] - flat[0]) - (turned[3] - turned[1])) <= 4
    assert abs((flat[3] - flat[1]) - (turned[2] - turned[0])) <= 4
    assert abs((turned[0] + turned[2]) / 2 - 380) < 8


async def test_turned_element_leaves_the_others_alone(hass: HomeAssistant) -> None:
    """Texts without y still flow below each other next to a turned one."""
    flow = [
        {"type": "text", "value": "A", "x": 0, "size": 60},
        {"type": "text", "value": "B", "x": 0, "size": 60},
    ]
    turned = {"type": "text", "value": "C", "x": 300, "y": 5, "size": 20, "rotate": 10}
    left = (0, 0, 200, 400)
    alone = await async_compose(hass, None, flow, TARGET)
    together = await async_compose(hass, None, [*flow, turned], TARGET)
    assert together.crop(left).tobytes() == alone.crop(left).tobytes()
    assert together.tobytes() != alone.tobytes()


async def test_rotation_is_clockwise(hass: HomeAssistant) -> None:
    """Emoji, stickers and text turn the same way as in the card."""
    arrow = Image.new("RGBA", (100, 100))
    arrow.paste((0, 0, 0, 255), (0, 0, 100, 20))  # bar at the top
    place = {"x": "50%", "y": "50%", "anchor": "mm", "size": "50%", "rotate": 90}
    with patch(
        "custom_components.vidabay.compose.async_load_image",
        AsyncMock(return_value=arrow),
    ):
        screen = await async_compose(
            hass, None, [{"type": "dlimg", "url": UPLOAD, **place}], TARGET
        )
    left, _, right, _ = _box(screen)
    assert left > 200  # the top is on the right now
    assert abs(right - 300) <= 1


@pytest.mark.parametrize("angle", ["x", "inf"])
async def test_bad_text_angle(hass: HomeAssistant, angle: str) -> None:
    element = {"type": "text", "value": "a", "x": 0, "y": 0, "rotate": angle}
    with pytest.raises(ElementError) as err:
        await async_compose(hass, None, [element], TARGET)
    assert err.value.reason == "invalid_elements"


async def test_sticker_by_height(hass: HomeAssistant) -> None:
    """With size and anchor a sticker keeps its shape and may come from the card."""
    sticker = Image.new("RGBA", (200, 100), (0, 0, 0, 255))
    element = {
        "type": "dlimg",
        "url": UPLOAD,
        "x": "50%",
        "y": "50%",
        "anchor": "mm",
        "size": "25%",
    }
    with patch(
        "custom_components.vidabay.compose.async_load_image",
        AsyncMock(return_value=sticker),
    ):
        screen = await async_compose(hass, None, [element], TARGET)
    assert _box(screen) == (100, 150, 300, 250)


async def test_flat_sticker_is_refused_before_scaling(hass: HomeAssistant) -> None:
    """One pixel high and as tall as the screen would be 160000 pixels wide."""
    element = {"type": "dlimg", "url": UPLOAD, "x": 0, "y": 0, "size": "100%"}
    with (
        patch(
            "custom_components.vidabay.compose.async_load_image",
            AsyncMock(return_value=Image.new("RGBA", (400, 1))),
        ),
        patch("PIL.Image.Image.resize") as resize,
        pytest.raises(ElementError) as err,
    ):
        await async_compose(hass, None, [element], TARGET)
    assert err.value.reason == "invalid_elements"
    resize.assert_not_called()
