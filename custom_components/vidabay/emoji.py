"""Colour emoji from the bundled Noto Color Emoji font.

The bitmaps are read straight from the font's CBDT table. That handles skin
tones, ZWJ sequences and flags without a text shaping library, which Pillow
does not always have.
"""

from __future__ import annotations

from functools import cache
import io
from pathlib import Path
import threading

from fontTools.ttLib import TTFont
from PIL import Image

FONT_PATH = Path(__file__).parent / "fonts" / "NotoColorEmoji.ttf"
VARIATION_SELECTOR = 0xFE0F  # "show as emoji"; the font maps sequences without it
PLAIN_TEXT_END = 0x2000  # below: letters, digits, ©; emoji only with 0xFE0F
MAX_EMOJIS = 8


class EmojiFont:
    """Glyph lookup (cmap + ligatures) and bitmaps of one colour emoji font."""

    def __init__(self, path: Path) -> None:
        """Read the tables needed for lookup; bitmaps decode on demand."""
        font = TTFont(path, lazy=True)
        self._cmap: dict[int, str] = font.getBestCmap()
        self._ligatures = _ligatures(font)
        self._strike = font["CBDT"].strikeData[0]
        self._lock = threading.Lock()

    def glyphs(self, text: str) -> list[str]:
        """Glyph names of the emoji in text; characters without emoji are skipped."""
        names: list[str] = []
        shown: list[bool] = []  # drawn on its own, without a ligature
        for char in text:
            code = ord(char)
            if code == VARIATION_SELECTOR:
                if shown:
                    shown[-1] = True  # "show as emoji", e.g. ©️
                continue
            if code in self._cmap:
                names.append(self._cmap[code])
                # Digits, # and © are in the font only as parts of sequences.
                shown.append(code >= PLAIN_TEXT_END)
        result: list[str] = []
        i = 0
        while i < len(names):
            for components, ligature in self._ligatures.get(names[i], ()):
                end = i + 1 + len(components)
                if tuple(names[i + 1 : end]) == components:
                    result.append(ligature)
                    i = end
                    break
            else:
                if shown[i]:
                    result.append(names[i])
                i += 1
        # Joiners and modifiers left over from unknown sequences have no bitmap.
        return [name for name in result if name in self._strike]

    def bitmap(self, glyph: str) -> Image.Image:
        """The glyph's bitmap as RGBA image."""
        with self._lock:  # fontTools decodes lazily and is not thread-safe
            data = self._strike[glyph].imageData
        return Image.open(io.BytesIO(data)).convert("RGBA")


def _ligatures(font: TTFont) -> dict[str, list[tuple[tuple[str, ...], str]]]:
    """First glyph -> (following glyphs, ligature), longest sequence first."""
    table: dict[str, list[tuple[tuple[str, ...], str]]] = {}
    for lookup in font["GSUB"].table.LookupList.Lookup:
        for subtable in lookup.SubTable:
            if lookup.LookupType == 7:  # extension lookup wrapping the real one
                subtable = subtable.ExtSubTable  # noqa: PLW2901
            for first, ligatures in getattr(subtable, "ligatures", {}).items():
                table.setdefault(first, []).extend(
                    (tuple(lig.Component), lig.LigGlyph) for lig in ligatures
                )
    for entries in table.values():
        entries.sort(key=lambda entry: len(entry[0]), reverse=True)
    return table


@cache
def emoji_font() -> EmojiFont:
    """The bundled font, loaded once (blocking: call from the executor)."""
    return EmojiFont(FONT_PATH)


def check_emojis(text: str) -> list[str]:
    """Glyphs of 1 to MAX_EMOJIS emoji in text, else ValueError (blocking)."""
    glyphs = emoji_font().glyphs(text)
    if not glyphs:
        raise ValueError(f"no emoji in {text!r}")
    if len(glyphs) > MAX_EMOJIS:
        raise ValueError(f"at most {MAX_EMOJIS} emoji per element")
    return glyphs


def render_emoji(text: str, height: int) -> Image.Image:
    """Draw the emoji in text side by side, scaled to height pixels (blocking)."""
    font = emoji_font()
    glyphs = check_emojis(text)
    tiles = [font.bitmap(glyph) for glyph in glyphs]
    strip = Image.new(
        "RGBA",
        (sum(tile.width for tile in tiles), max(tile.height for tile in tiles)),
        (0, 0, 0, 0),
    )
    x = 0
    for tile in tiles:
        strip.paste(tile, (x, (strip.height - tile.height) // 2))
        x += tile.width
    height = max(1, height)
    width = max(1, round(strip.width * height / strip.height))
    return strip.resize((width, height), Image.Resampling.LANCZOS)
