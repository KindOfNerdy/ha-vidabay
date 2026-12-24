"""Colour emoji from the bundled font."""

from __future__ import annotations

import pytest

from custom_components.vidabay.emoji import (
    MAX_EMOJIS,
    emoji_font,
    render_emoji,
)


@pytest.mark.parametrize(
    ("text", "count"),
    [
        ("🤗", 1),
        ("❤️", 1),  # with variation selector
        ("❤", 1),
        ("👍🏽", 1),  # skin tone
        ("👨‍👩‍👧", 1),  # ZWJ family
        ("🇩🇪", 1),  # flag
        ("🎄❤️🤗", 3),
        ("Hallo 🤗!", 1),  # letters are not drawn
        ("Hallo", 0),
        ("Hi 1", 0),  # digits only as keycap
        ("1️⃣", 1),
        ("©", 0),
        ("©️", 1),
        ("", 0),
    ],
)
def test_count(text: str, count: int) -> None:
    """Sequences count as one emoji, other characters as none."""
    assert len(emoji_font().glyphs(text)) == count


def test_render_size_and_colour() -> None:
    """The strip has the asked height and the emoji's colours."""
    image = render_emoji("🤗🤗", 64)
    assert image.mode == "RGBA"
    assert image.height == 64
    assert image.width > 100  # two emoji side by side
    yellow = [
        p
        for p in image.getdata()
        if p[3] > 200 and p[0] > 200 and p[1] > 150 and p[2] < 100
    ]
    assert yellow


def test_render_errors() -> None:
    """No emoji or too many are refused."""
    with pytest.raises(ValueError, match="no emoji"):
        render_emoji("abc", 64)
    with pytest.raises(ValueError, match="at most"):
        render_emoji("🤗" * (MAX_EMOJIS + 1), 64)


def test_font_is_loaded_once() -> None:
    """The font is cached."""
    assert emoji_font() is emoji_font()
