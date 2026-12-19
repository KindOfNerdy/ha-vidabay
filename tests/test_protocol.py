"""Tests of the dock protocol (no Bluetooth)."""

import hashlib

from PIL import Image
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
    from PIL import Image

    img = Image.new("RGB", (40, 40), (170, 120, 110))  # muted skin tone
    target = sp.Target(40, 40, 4, 1, 0, 0)

    def coloured(im):
        raw = im.tobytes()
        return raw.count(2) + raw.count(3)  # yellow, red

    assert coloured(sp.prepare_image(img, target, saturation=2.5)) > coloured(
        sp.prepare_image(img, target)
    )
