"""Tests of the dock protocol (no Bluetooth)."""

import hashlib
from itertools import pairwise

from PIL import Image, ImageChops, ImageOps, ImageStat
import pytest

from custom_components.vidabay import protocol as sp


def test_token_matches_independent_calculation():
    mac = "12:34:56:78:9A:BC"
    raw = [0x12, 0x34, 0x56, 0x78, 0x9A, 0xBC]
    expected = hashlib.sha256(
        bytes(x ^ 77 for x in raw) + bytes([1, 1, 1, 1])
    ).digest()[:4]
    assert sp.token(mac) == expected
    assert sp.token("123456789abc") == expected


def test_start_command_layout():
    cmd = sp.start_command("12:34:56:78:9A:BC")
    assert len(cmd) == 13
    assert cmd[:7] == bytes.fromhex("81000401010101")
    assert cmd[7:11] == sp.token("12:34:56:78:9A:BC")
    assert cmd[11:] == b"\x00\x00"


def test_bad_mac():
    with pytest.raises(ValueError):
        sp.token("12:34")


def test_packets_split_index_and_checksum():
    data = bytes(range(256)) * 2  # 512 bytes -> 3 packets
    packets = sp.data_packets(data)
    assert len(packets) == 3
    assert packets[0][:4] == bytes([0x86, 0x00, 0x00, 0x01])
    assert packets[2][:4] == bytes([0x86, 0x00, 0x00, 0x03])
    assert len(packets[0]) == 205 and len(packets[2]) == 112 + 5
    for p in packets:
        assert p[-1] == sum(p[4:-1]) & 0xFF
    assert b"".join(p[4:-1] for p in packets) == data


def test_400_image_is_40000_bytes_200_packets():
    target = sp.Target(400, 400, color_model=4, mod_type=1)
    data = sp.image_bytes(Image.new("RGB", (800, 600), "white"), target)
    assert len(data) == 40000
    assert len(sp.data_packets(data)) == 200
    assert set(data) == {0x55}  # white = index 1 in every 2-bit slot


def _indexed(pixels, w, h):
    img = Image.new("P", (w, h))
    img.putdata(pixels)
    return img


def test_pack_2bit_row_major_reverses_columns():
    # one row: black, white, yellow, red  -> written right to left: red, yellow, white, black
    img = _indexed([0, 1, 2, 3], 4, 1)
    out = sp.pack(img, sp.Target(4, 1, color_model=4, mod_type=1))
    assert out == bytes([0b11_10_01_00])


def test_pack_2bit_column_major():
    img = _indexed([0, 1, 2, 3], 1, 4)  # one column top to bottom
    out = sp.pack(img, sp.Target(1, 4, color_model=4, mod_type=0))
    assert out == bytes([0b00_01_10_11])


def test_pack_4bit_six_colour():
    img = _indexed([5, 6], 2, 1)
    out = sp.pack(img, sp.Target(2, 1, color_model=6, mod_type=0))
    assert out == bytes([0x65])


def test_target_forces_mod_type_for_400():
    info = sp.DeviceInfo("v", 400, 400, 4, 0x00, 0, 0)
    assert sp.target_from_device_info(info).mod_type == 1


def test_parse_progress_and_result():
    assert sp.parse_frame(bytes([0x16, 0x02, 0x01, 42])).value == 42
    res = sp.parse_frame(bytes([0x16, 0x00, 0x01, 0x00]))
    assert res.kind == "result" and res.ok
    bad = sp.parse_frame(bytes([0x16, 0x01, 0x01, 0x03]))
    assert bad.kind == "result" and not bad.ok and bad.value == 3


def test_parse_verify_with_device_info():
    raw = (
        bytes([0x11, 0x00, 18, 0x00])
        + b"V1.0.0\x00\x00"
        + (400).to_bytes(2, "big")
        + (400).to_bytes(2, "big")
    )
    raw += bytes([4, 0x10]) + (1234).to_bytes(2, "big") + bytes([1])
    frame = sp.parse_frame(raw)
    assert frame.kind == "verify" and frame.ok
    di = frame.device_info
    assert (
        di.version,
        di.width,
        di.height,
        di.color_model,
        di.mod_type,
        di.content_length,
        di.flags,
    ) == ("V1.0.0", 400, 400, 4, 1, 1234, 1)


def test_adv_roundtrip_from_bleak():
    full = (
        b"LM"
        + bytes(8)
        + (400).to_bytes(2, "big")
        + (400).to_bytes(2, "big")
        + bytes([4, 0x10])
        + bytes(5)
        + bytes([0, 0b01_00_10_00])
    )
    company_id = int.from_bytes(full[:2], "little")
    rebuilt = sp.adv_payload_from_bleak({company_id: full[2:]})
    assert rebuilt == full
    info = sp.parse_adv(rebuilt)
    assert (info.width, info.height, info.color_model, info.rotate, info.mirror) == (
        400,
        400,
        4,
        1,
        2,
    )


def test_parse_verify_zero_padded_has_no_device_info():
    frame = sp.parse_frame(bytes([0x11, 0x00, 0x01, 0x00]) + bytes(16))
    assert frame.kind == "verify" and frame.ok and frame.device_info is None


def test_parse_verify_real_dock_answer():
    raw = bytes.fromhex("11 00 11 00 53 59 31 31 2d 31 30 39 01 90 01 90 04 10 00 c8")
    frame = sp.parse_frame(raw)
    assert frame.kind == "verify" and frame.ok
    di = frame.device_info
    assert (
        di.version,
        di.width,
        di.height,
        di.color_model,
        di.mod_type,
        di.content_length,
        di.flags,
    ) == ("SY11-109", 400, 400, 4, 1, 200, 0)


def test_parse_verify_rejected():
    frame = sp.parse_frame(bytes([0x11, 0x00, 0x11, 0x01]) + bytes(16))
    assert frame.kind == "verify" and not frame.ok and frame.device_info is None


def test_end_of_refresh_like_the_app():
    def progress(v):
        return sp.parse_frame(bytes([0x16, 0x02, 0x01, v]) + bytes(16))

    assert sp.end_of_refresh(progress(50)) is None
    done = sp.end_of_refresh(progress(100))
    assert done.kind == "result" and done.ok and done.value == 0
    failed = sp.end_of_refresh(progress(255))
    assert failed.kind == "result" and not failed.ok and failed.value == 255
    res = sp.parse_frame(bytes([0x16, 0x00, 0x01, 0x03]))
    assert sp.end_of_refresh(res) is res
    assert (
        sp.end_of_refresh(sp.parse_frame(bytes([0x11, 0x00, 0x01, 0x00]) + bytes(16)))
        is None
    )


def test_prepare_image_saturation_brings_colour():
    img = Image.new("RGB", (40, 40), (170, 120, 110))  # muted skin tone
    target = sp.Target(40, 40, 4, 1, 0, 0)

    def coloured(im):
        raw = im.tobytes()
        return raw.count(2) + raw.count(3)  # yellow, red

    assert coloured(sp.prepare_image(img, target)) > coloured(
        sp.prepare_image(img, target, sp.Tuning(saturation=100))
    )


def test_saturation_works_like_the_app():
    """Worked out by hand: 1.36 * value - 0.36 * luminance (134.61)."""
    img = Image.new("RGB", (1, 1), (170, 120, 110))
    assert sp.enhance(img).getpixel((0, 0)) == (183, 115, 101)
    grey = Image.new("RGB", (1, 1), (128, 128, 128))
    assert sp.enhance(grey).getpixel((0, 0)) == (128, 128, 128)
    white = Image.new("RGB", (1, 1), (255, 255, 255))
    assert sp.enhance(white).getpixel((0, 0)) == (255, 255, 255)


def test_soft_dither_passes_on_part_of_the_error():
    """Mid grey, worked out by hand with the app's weights.

    x=0: 128 -> white, error -127; 7/16 of it to the right -> 72.44 -> black,
    error +72.44; 3.5/16 of that to the right -> 143.85 -> white.
    """
    img = Image.new("RGB", (3, 1), (128, 128, 128))
    target = sp.Target(3, 1, 4, 1)
    assert list(sp.dither(img, target).tobytes()) == [1, 0, 1]


def test_soft_dither_is_calmer_than_fine():
    """Fewer colour changes between neighbours than Floyd-Steinberg."""
    img = Image.linear_gradient("L").resize((120, 120)).convert("RGB")
    target = sp.Target(120, 120, 4, 1)

    def changes(screen):
        raw = screen.tobytes()
        return sum(a != b for a, b in pairwise(raw))

    soft = sp.dither(img, target, sp.DITHER_SOFT)
    fine = sp.dither(img, target, sp.DITHER_FINE)
    assert changes(soft) < changes(fine)


def test_dither_none_is_nearest_and_palette_colours_stay():
    target = sp.Target(4, 4, 4, 1)
    grey = Image.new("RGB", (4, 4), (100, 100, 100))
    assert set(sp.dither(grey, target, sp.DITHER_NONE).tobytes()) == {0}
    for index, rgb in enumerate(sp.PALETTE_4):
        solid = Image.new("RGB", (4, 4), rgb)
        assert set(sp.dither(solid, target).tobytes()) == {index}


def test_soft_dither_six_colours_skips_unused_index():
    target = sp.Target(4, 4, sp.SIX_COLOR_MODEL, 1)
    blue = Image.new("RGB", (4, 4), (0, 0, 255))
    assert set(sp.dither(blue, target).tobytes()) == {5}
    black = Image.new("RGB", (4, 4), (0, 0, 0))
    assert set(sp.dither(black, target).tobytes()) == {0}


def test_brightness_lifts_and_lowers_mid_tones():
    grey = Image.new("RGB", (1, 1), (128, 128, 128))
    assert (
        sp.enhance(grey, sp.Tuning(brightness=30, saturation=100)).getpixel((0, 0))[0]
        > 128
    )
    assert (
        sp.enhance(grey, sp.Tuning(brightness=-30, saturation=100)).getpixel((0, 0))[0]
        < 128
    )
    white = Image.new("RGB", (1, 1), (255, 255, 255))
    assert sp.enhance(white, sp.Tuning(brightness=50)).getpixel((0, 0)) == (
        255,
        255,
        255,
    )


def test_neutral_tuning_changes_nothing():
    img = Image.linear_gradient("L").convert("RGB")
    neutral = sp.Tuning(brightness=0, contrast=100, saturation=100, sharpness=100)
    assert sp.enhance(img, neutral) is img


def _quarters() -> Image.Image:
    """800x400: left half red, right half yellow, black bar at the far right."""
    img = Image.new("RGB", (800, 400), (255, 0, 0))
    img.paste((255, 255, 0), (400, 0, 800, 400))
    img.paste((0, 0, 0), (760, 0, 800, 400))
    return img


@pytest.mark.parametrize("size", [(500, 380), (380, 500), (7, 7), (56, 56), (56, 356)])
def test_default_crop_is_the_middle(size):
    """Like ImageOps.fit, also where 400 * (56 / 400) is a bit more than 56."""
    target = sp.Target(400, 400, 4, 1, 0, 0)
    img = Image.effect_noise(size, 80).convert("RGB")
    expected = ImageOps.fit(img, (400, 400), Image.Resampling.LANCZOS)
    fitted = sp.fit_image(img, target)
    assert ImageStat.Stat(ImageChops.difference(fitted, expected)).extrema == (
        [(0, 0)] * 3
    )


def test_crop_moves_and_zooms():
    target = sp.Target(400, 400, 4, 1, 0, 0)
    left = sp.fit_image(_quarters(), target, sp.Crop(x=0))
    assert left.getpixel((5, 5)) == left.getpixel((395, 395)) == (255, 0, 0)
    right = sp.fit_image(_quarters(), target, sp.Crop(x=100, y=100))
    assert right.getpixel((5, 5)) == (255, 255, 0)
    assert right.getpixel((398, 5)) == (0, 0, 0)
    # Zoom 4 at the border: 100 photo pixels wide, the bar covers 40 of them.
    zoomed = sp.fit_image(_quarters(), target, sp.Crop(x=100, y=50, zoom=4))
    assert zoomed.getpixel((230, 200)) == (255, 255, 0)
    assert zoomed.getpixel((250, 200)) == (0, 0, 0)
