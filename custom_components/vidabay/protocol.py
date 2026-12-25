"""Protocol of the VidaBay Bluetooth image dock (pure functions, no Bluetooth).

The dock receives an image over BLE and writes it to the Snap via NFC.
This module builds the commands and image packets and parses the dock's
notifications. It has no Home Assistant dependency, so the command line
tool in ``tools/`` uses the same code.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import math

from PIL import Image, ImageEnhance, ImageOps

# GATT layouts: the standard one (used by the dock) and an alternative one.
GATT_VARIANTS = (
    {
        "name": "FEE7",
        "service": "0000fee7-0000-1000-8000-00805f9b34fb",
        "write": "000036f5-0000-1000-8000-00805f9b34fb",
        "notify": "000036f6-0000-1000-8000-00805f9b34fb",
    },
    {
        "name": "50c1fff0",
        "service": "50c1fff0-43e6-47b7-9cb0-5fc21d4ae340",
        "write": "50c1fff2-43e6-47b7-9cb0-5fc21d4ae340",
        "notify": "50c1fff1-43e6-47b7-9cb0-5fc21d4ae340",
    },
)

ADV_PREFIX = b"LM"  # first two bytes of the manufacturer data (AD type 0xFF)
MANUFACTURER_ID = int.from_bytes(ADV_PREFIX, "little")  # 0x4D4C
CHUNK_SIZE = 200
PACKET_OVERHEAD = 5  # 0x86, 0x00, index hi, index lo, ..., checksum

# Palette indices: 0 black, 1 white, 2 yellow, 3 red (+5 blue, 6 green).
PALETTE_4 = [(0, 0, 0), (255, 255, 255), (255, 255, 0), (255, 0, 0)]
UNUSED_INDEX = 4  # the six-colour model skips it
PALETTE_6 = [*PALETTE_4, (0, 0, 0), (0, 0, 255), (0, 255, 0)]
SIX_COLOR_MODEL = 6

# Ways to put a photo onto the few screen colours.
DITHER_SOFT = "soft"  # like the app: part of the error, calm areas
DITHER_FINE = "fine"  # Floyd-Steinberg: all of the error, fine grain
DITHER_NONE = "none"  # nearest colour, flat areas
DITHER_MODES = (DITHER_SOFT, DITHER_FINE, DITHER_NONE)

# Soft error diffusion as (right, below left, below, below right): inside
# the image only 8.5/16 of a pixel's error moves on, which gives calmer
# areas than Floyd-Steinberg, close to the look of the VidaBay app. The
# first and last column pass on all of it.
_SOFT = (3.5 / 16, 1.5 / 16, 2.5 / 16, 1.0 / 16)
_FIRST_COLUMN = (7 / 16, 0.0, 7 / 16, 2 / 16)
_LAST_COLUMN = (0.0, 7 / 16, 9 / 16, 0.0)

RESULT_TEXT = {
    0: "success",
    1: "refresh failed",
    2: "handshake failed",
    3: "Snap not reached",
    255: "refresh failed",
}


# --- Advertising -----------------------------------------------------------


@dataclass
class AdvInfo:
    """Screen data the dock announces in its advertisement."""

    raw: bytes  # full AD payload incl. the "LM" company bytes
    width: int | None = None
    height: int | None = None
    color_model: int | None = None
    type_byte: int | None = None
    percent: int | None = None
    ratio: int | None = None
    rotate: int = 0
    mirror: int = 0


def adv_payload_from_bleak(manufacturer_data: dict[int, bytes]) -> bytes | None:
    """Rebuild the full AD payload; bleak strips the 2 company-id bytes (little endian)."""
    for company_id, value in manufacturer_data.items():
        full = company_id.to_bytes(2, "little") + bytes(value)
        if full.startswith(ADV_PREFIX):
            return full
    return None


def parse_adv(full: bytes) -> AdvInfo:
    """Parse the manufacturer data; width is None if it is no dock."""
    info = AdvInfo(raw=full)
    if len(full) < 16:
        return info
    info.width = int.from_bytes(full[10:12], "big")
    info.height = int.from_bytes(full[12:14], "big")
    info.color_model = full[14]
    info.type_byte = full[15]
    if len(full) > 20:
        info.percent = min(full[20], 100)
    if len(full) > 21:
        info.ratio = full[21]
    if len(full) > 22:
        info.rotate = (full[22] >> 6) & 3
        info.mirror = (full[22] >> 2) & 3
    return info


# --- Handshake -------------------------------------------------------------


def mac_to_bytes(mac: str) -> bytes:
    """Return the 6 bytes of a MAC address."""
    cleaned = mac.replace(":", "").replace("-", "").strip()
    raw = bytes.fromhex(cleaned)
    if len(raw) != 6:
        raise ValueError(f"MAC address needs 6 bytes: {mac!r}")
    return raw


def token(mac: str) -> bytes:
    """4-byte check value: SHA-256 over (MAC bytes XOR 0x4D) + 01 01 01 01."""
    data = bytes(b ^ 0x4D for b in mac_to_bytes(mac)) + b"\x01\x01\x01\x01"
    return hashlib.sha256(data).digest()[:4]


def start_command(mac: str) -> bytes:
    """13-byte command that asks the dock to verify the token and report DeviceInfo."""
    return bytes([0x81, 0x00, 0x04, 0x01, 0x01, 0x01, 0x01]) + token(mac) + b"\x00\x00"


# --- Image -----------------------------------------------------------------


@dataclass
class Target:
    """Screen the image is prepared for."""

    width: int
    height: int
    color_model: int
    mod_type: int
    rotate: int = 0  # quarter turns clockwise
    mirror: int = 0  # 1 horizontal, 2 vertical, 3 both


def target_from_device_info(
    info: DeviceInfo, rotate: int = 0, mirror: int = 0
) -> Target:
    """Build the target screen from the dock's DeviceInfo."""
    mod_type = info.mod_type
    if info.width == 400 and info.height == 400 and mod_type == 0:
        mod_type = 1  # 400x400 screens always use row-major packing
    return Target(info.width, info.height, info.color_model, mod_type, rotate, mirror)


@dataclass(frozen=True)
class Crop:
    """Part of a photo to show: its centre in percent of the photo, and the zoom.

    Zoom 1 shows as much as fits the screen; the part never leaves the photo.
    """

    x: float = 50
    y: float = 50
    zoom: float = 1


WHOLE = Crop()


def fit_image(img: Image.Image, target: Target, crop: Crop = WHOLE) -> Image.Image:
    """Turn by EXIF, then crop/scale to fill the target size (RGB)."""
    img = ImageOps.exif_transpose(img).convert("RGB")
    size = (target.width, target.height)
    scale = min(img.width / size[0], img.height / size[1]) / crop.zoom
    width, height = size[0] * scale, size[1] * scale
    # 0 comes last: rounding can make the part a hair larger than the photo.
    left = max(min(img.width * crop.x / 100 - width / 2, img.width - width), 0)
    top = max(min(img.height * crop.y / 100 - height / 2, img.height - height), 0)
    box = (
        left,
        top,
        min(left + width, img.width),
        min(top + height, img.height),
    )
    return img.resize(size, Image.Resampling.LANCZOS, box=box)


@dataclass(frozen=True)
class Tuning:
    """Picture settings before dithering, in percent like the entities show them."""

    brightness: float = 0  # -50..50; lifts or lowers the mid tones (gamma)
    contrast: float = 100
    saturation: float = 136  # colour boost; the VidaBay app always uses this
    sharpness: float = 100
    dithering: str = DITHER_SOFT


DEFAULT_TUNING = Tuning()


# Luminance weights of the VidaBay app's colour boost.
_LUMINANCE = (0.3086, 0.6094, 0.082)


def _saturate(img: Image.Image, factor: float) -> Image.Image:
    """Boost or lower the colours like the VidaBay app; 1 = unchanged."""
    grey = [(1 - factor) * weight for weight in _LUMINANCE]
    matrix: list[float] = []
    for channel in range(3):
        row = list(grey)
        row[channel] += factor
        matrix += [*row, 0]
    return img.convert("RGB", tuple(matrix))


def enhance(img: Image.Image, tuning: Tuning = DEFAULT_TUNING) -> Image.Image:
    """Apply the picture settings (RGB); 0 or 100 % = off."""
    if tuning.brightness:
        gamma = 2 ** (-tuning.brightness / 100)
        lut = [round(255 * (i / 255) ** gamma) for i in range(256)]
        img = img.point(lut * 3)
    if tuning.contrast != 100:
        img = ImageEnhance.Contrast(img).enhance(tuning.contrast / 100)
    if tuning.saturation != 100:
        img = _saturate(img, tuning.saturation / 100)
    if tuning.sharpness != 100:
        img = ImageEnhance.Sharpness(img).enhance(tuning.sharpness / 100)
    return img


def screen_colors(target: Target) -> list[tuple[int, int, int]]:
    """Palette of the target screen, by index."""
    return PALETTE_6 if target.color_model == SIX_COLOR_MODEL else PALETTE_4


def palette_image(target: Target) -> Image.Image:
    """Palette of the target screen, as Pillow's quantize() wants it."""
    colors = screen_colors(target)
    pal_img = Image.new("P", (1, 1))
    flat = [c for rgb in colors for c in rgb]
    pal_img.putpalette(flat + flat[:3] * (256 - len(colors)))
    return pal_img


def dither(img: Image.Image, target: Target, mode: str = DITHER_SOFT) -> Image.Image:
    """Dither an RGB image onto the e-ink palette (mode "P")."""
    if mode == DITHER_SOFT:
        return _soft_dither(img, target)
    if mode == DITHER_NONE:
        return nearest(img, target)
    return img.quantize(
        palette=palette_image(target), dither=Image.Dither.FLOYDSTEINBERG
    )


def _soft_dither(img: Image.Image, target: Target) -> Image.Image:
    """Soft error diffusion, nearest colour by RGB distance (blocking)."""
    colors = screen_colors(target)
    palette = [(i, *rgb) for i, rgb in enumerate(colors) if i != UNUSED_INDEX]
    width, height = img.size
    pixels = img.convert("RGB").tobytes()
    out = bytearray(width * height)
    size = width * 3 + 6  # one spare pixel on each side
    here, below = [0.0] * size, [0.0] * size
    last = width - 1
    for y in range(height):
        below[:] = [0.0] * size
        for x in range(width):
            p = (y * width + x) * 3
            e = x * 3 + 3
            r = pixels[p] + here[e]
            g = pixels[p + 1] + here[e + 1]
            b = pixels[p + 2] + here[e + 2]
            best, dist = palette[0], math.inf
            for color in palette:
                d = (r - color[1]) ** 2 + (g - color[2]) ** 2 + (b - color[3]) ** 2
                if d < dist:
                    best, dist = color, d
            out[p // 3] = best[0]
            if x == 0:
                right, below_left, below_here, below_right = _FIRST_COLUMN
            elif x == last:
                right, below_left, below_here, below_right = _LAST_COLUMN
            else:
                right, below_left, below_here, below_right = _SOFT
            for err, c in ((r - best[1], 0), (g - best[2], 1), (b - best[3], 2)):
                i = e + c
                here[i + 3] += err * right
                below[i - 3] += err * below_left
                below[i] += err * below_here
                below[i + 3] += err * below_right
        here, below = below, here
    screen = Image.frombytes("P", (width, height), bytes(out))
    screen.putpalette(palette_image(target).getpalette())
    return screen


def nearest(img: Image.Image, target: Target) -> Image.Image:
    """Map every pixel to the closest palette colour, without dithering (mode "P")."""
    return img.quantize(palette=palette_image(target), dither=Image.Dither.NONE)


def prepare_image(
    img: Image.Image, target: Target, tuning: Tuning = DEFAULT_TUNING
) -> Image.Image:
    """Crop/scale to the target size, tune and dither (mode "P")."""
    return dither(enhance(fit_image(img, target), tuning), target, tuning.dithering)


def orient(img: Image.Image, target: Target) -> Image.Image:
    """Apply rotation/mirroring before packing."""
    extra = 0 if (target.width == 400 and target.height == 400) else 2
    turns = (target.rotate + extra) % 4
    if turns:
        img = img.rotate(-90 * turns, expand=True)  # PIL rotates counter-clockwise
    if target.mirror in (1, 3):
        img = ImageOps.mirror(img)
    if target.mirror in (2, 3):
        img = ImageOps.flip(img)
    return img


def pack(img: Image.Image, target: Target) -> bytes:
    """Pack palette indices (2 bit for 4 colours, 4 bit for the 6-colour model)."""
    w, h = img.size
    px = img.load()
    if target.color_model == SIX_COLOR_MODEL:
        bits, row_major = 4, target.mod_type != 3
    else:
        bits, row_major = 2, target.mod_type == 1
    per_byte = 8 // bits
    if row_major:
        stride = (w + per_byte - 1) // per_byte
        out = bytearray(stride * h)
        for y in range(h):
            for i in range(w):  # columns are written right to left
                v = px[w - 1 - i, y]
                out[y * stride + i // per_byte] |= v << (
                    8 - bits - (i % per_byte) * bits
                )
    else:
        stride = (h + per_byte - 1) // per_byte
        out = bytearray(stride * w)
        for x in range(w):
            for y in range(h):
                v = px[x, y]
                out[x * stride + y // per_byte] |= v << (
                    8 - bits - (y % per_byte) * bits
                )
    return bytes(out)


def image_bytes(
    img: Image.Image, target: Target, tuning: Tuning = DEFAULT_TUNING
) -> bytes:
    """Prepare, orient and pack an image for the target screen."""
    return screen_bytes(prepare_image(img, target, tuning), target)


def screen_bytes(prepared: Image.Image, target: Target) -> bytes:
    """Orient and pack an already dithered image (mode "P")."""
    return pack(orient(prepared, target), target)


# --- Transfer --------------------------------------------------------------


def data_packets(data: bytes, chunk_size: int = CHUNK_SIZE) -> list[bytes]:
    """Split into chunks: 0x86 0x00 idx_hi idx_lo <data> <sum8>, index from 1."""
    if not data:
        raise ValueError("No image data")
    if chunk_size <= 0:
        raise ValueError("Chunk size must be positive")
    count = (len(data) + chunk_size - 1) // chunk_size
    if count > 0xFFFF:
        raise ValueError("Too many packets")
    packets = []
    for idx in range(1, count + 1):
        chunk = data[(idx - 1) * chunk_size : idx * chunk_size]
        packets.append(
            bytes([0x86, 0x00, idx >> 8, idx & 0xFF])
            + chunk
            + bytes([sum(chunk) & 0xFF])
        )
    return packets


# --- Notifications ---------------------------------------------------------


@dataclass
class DeviceInfo:
    """Screen data the dock reports after accepting the token."""

    version: str
    width: int
    height: int
    color_model: int
    type_byte: int
    content_length: int
    flags: int

    @property
    def mod_type(self) -> int:
        """Packing type (upper nibble of the type byte)."""
        return (self.type_byte >> 4) & 0x0F if self.type_byte >= 16 else self.type_byte


@dataclass
class Frame:
    """A parsed notification of the dock."""

    kind: str  # "verify", "progress", "result", "other"
    raw: bytes
    ok: bool | None = None
    value: int | None = None
    device_info: DeviceInfo | None = None

    def describe(self) -> str:
        """Return a short text for logs."""
        if self.kind == "verify":
            di = self.device_info
            extra = (
                f", {di.width}x{di.height}, colour model {di.color_model}, "
                f"type 0x{di.type_byte:02X}, version {di.version!r}"
                if di
                else ""
            )
            return f"token {'accepted' if self.ok else 'rejected'}{extra}"
        if self.kind == "progress":
            return (
                "progress: error (255)"
                if self.value == 255
                else f"progress: {self.value} %"
            )
        if self.kind == "result":
            text = RESULT_TEXT.get(self.value or 0, "unknown")
            return f"result {self.value}: {text}"
        return f"unknown: {self.raw.hex(' ')}"


def end_of_refresh(frame: Frame) -> Frame | None:
    """Return a result frame if this frame ends a refresh, else None.

    Progress 100 % means success (the dock sends no separate result frame
    then), progress 255 means failure, result frames end it too.
    """
    if frame.kind == "result":
        return frame
    if frame.kind == "progress" and frame.value == 100:
        return Frame("result", frame.raw, ok=True, value=0)
    if frame.kind == "progress" and frame.value == 255:
        return Frame("result", frame.raw, ok=False, value=255)
    return None


def parse_frame(raw: bytes) -> Frame:
    """Parse one notification."""
    if len(raw) >= 4 and raw[0] == 0x16 and raw[2] >= 1 and len(raw) >= raw[2] + 3:
        kind_byte, value = raw[1], raw[3]
        if kind_byte in (0, 1):
            return Frame("result", raw, ok=value == 0, value=value)
        if kind_byte == 2:
            return Frame("progress", raw, ok=value != 255, value=value)
    if len(raw) >= 4 and raw[0] == 0x11 and raw[1] == 0x00:
        ok = raw[3] == 0  # status byte: 0 = token accepted
        info = None
        if ok and len(raw) >= 20:
            length = raw[2]
            info = DeviceInfo(
                version=raw[4:12].decode("ascii", "replace").strip("\x00 "),
                width=int.from_bytes(raw[12:14], "big"),
                height=int.from_bytes(raw[14:16], "big"),
                color_model=raw[16],
                type_byte=raw[17],
                content_length=int.from_bytes(raw[18:20], "big"),
                flags=raw[20]
                if len(raw) >= 21 and length >= 18 and len(raw) >= length + 3
                else 0,
            )
        if info is not None and (info.width == 0 or info.height == 0):
            info = None  # zero-padded frame without real device data
        return Frame("verify", raw, ok=ok, device_info=info)
    return Frame("other", raw)
