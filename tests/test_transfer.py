"""Transfer over a fake BLE client that answers like the dock."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from custom_components.vidabay import protocol as sp
from custom_components.vidabay.transfer import (
    STEP_REFRESHING,
    STEP_TRANSFERRING,
    TransferError,
    async_send_image,
)

from .conftest import ADDRESS

VARIANT = sp.GATT_VARIANTS[0]
# Example answer: token ok, firmware "SY11-109", 400x400, model 4, 200 bytes.
VERIFY_OK = bytes.fromhex("11 00 11 00 53 59 31 31 2d 31 30 39 01 90 01 90 04 10 00 c8")


def progress(value: int) -> bytes:
    return bytes([0x16, 0x02, 0x01, value])


class FakeClient:
    """Answers the start command and reports progress after the last packet."""

    def __init__(
        self, verify: bytes | None = VERIFY_OK, after: list[bytes] | None = None
    ):
        self.verify = verify
        self.after = [progress(50), progress(100)] if after is None else after
        self.written: list[bytes] = []
        self.callback = None
        self.stopped = False
        chars = {
            VARIANT["write"]: SimpleNamespace(uuid=VARIANT["write"]),
            VARIANT["notify"]: SimpleNamespace(uuid=VARIANT["notify"]),
        }
        self.services = FakeServices([SimpleNamespace(uuid=VARIANT["service"])], chars)

    async def start_notify(self, _char, callback):
        self.callback = callback

    async def stop_notify(self, _char):
        self.stopped = True

    async def disconnect(self):
        self.disconnected = True

    async def write_gatt_char(self, _char, data, response=False):
        assert response is False
        self.written.append(bytes(data))
        loop = asyncio.get_running_loop()
        if data[0] == 0x81 and self.verify is not None:
            loop.call_soon(self.callback, None, bytearray(self.verify))
        elif data[0] == 0x86 and data[2:4] == (200).to_bytes(2, "big"):
            for frame in self.after:
                loop.call_soon(self.callback, None, bytearray(frame))


class FakeServices(list):
    def __init__(self, services, chars):
        super().__init__(services)
        self.chars = chars

    def get_characteristic(self, uuid):
        return self.chars.get(uuid)


async def build(info: sp.DeviceInfo) -> bytes:
    assert (info.width, info.height, info.version) == (400, 400, "SY11-109")
    return bytes(40000)


async def test_send_success_reports_progress() -> None:
    client = FakeClient()
    seen: list[tuple[str, int]] = []
    result = await async_send_image(
        client, ADDRESS, build, lambda *report: seen.append(report), packet_delay=0
    )
    assert client.written[0] == sp.start_command(ADDRESS)
    assert len(client.written) == 1 + 200
    assert result.packets == 200
    assert result.device_info.version == "SY11-109"
    sent = [value for step, value in seen if step == STEP_TRANSFERRING]
    assert sent[0] == 0
    assert sent[-1] == 100
    assert sent == sorted(sent)
    assert seen[-2:] == [(STEP_REFRESHING, 50), (STEP_REFRESHING, 100)]
    assert client.stopped


async def test_refresh_starts_when_the_packets_are_out() -> None:
    """The dock pauses before its first report; the step changes at once."""
    seen: list[tuple[str, int]] = []
    with pytest.raises(TransferError):
        await async_send_image(
            FakeClient(after=[]),
            ADDRESS,
            build,
            lambda *report: seen.append(report),
            packet_delay=0,
            result_timeout=0.05,
        )
    assert seen[-2:] == [(STEP_TRANSFERRING, 100), (STEP_REFRESHING, 0)]


async def test_token_rejected() -> None:
    client = FakeClient(verify=bytes([0x11, 0x00, 0x11, 0x01]) + bytes(16))
    with pytest.raises(TransferError) as err:
        await async_send_image(client, ADDRESS, build, packet_delay=0)
    assert err.value.reason == "token_rejected"
    assert len(client.written) == 1  # no image data after a rejected token
    assert client.stopped


async def test_no_answer() -> None:
    client = FakeClient(verify=None)
    with pytest.raises(TransferError) as err:
        await async_send_image(
            client, ADDRESS, build, packet_delay=0, verify_timeout=0.05
        )
    assert err.value.reason == "no_answer"


async def test_refresh_failed() -> None:
    client = FakeClient(after=[progress(20), progress(255)])
    with pytest.raises(TransferError) as err:
        await async_send_image(client, ADDRESS, build, packet_delay=0)
    assert err.value.reason == "refresh_failed"


async def test_result_frame_ends_transfer() -> None:
    client = FakeClient(after=[bytes([0x16, 0x00, 0x01, 0x00])])
    result = await async_send_image(client, ADDRESS, build, packet_delay=0)
    assert result.packets == 200


async def test_timeout_without_end() -> None:
    client = FakeClient(after=[progress(40)])
    with pytest.raises(TransferError) as err:
        await async_send_image(
            client, ADDRESS, build, packet_delay=0, result_timeout=0.05
        )
    assert err.value.reason == "timeout"


async def test_unknown_gatt_layout() -> None:
    client = FakeClient()
    client.services = FakeServices(
        [SimpleNamespace(uuid="0000180a-0000-1000-8000-00805f9b34fb")], {}
    )
    with pytest.raises(TransferError) as err:
        await async_send_image(client, ADDRESS, build)
    assert err.value.reason == "no_service"


async def test_chunk_size_from_device_info() -> None:
    verify = bytearray(VERIFY_OK)
    verify[18:20] = (100).to_bytes(2, "big")  # dock asks for 100-byte chunks
    client = FakeClient(verify=bytes(verify), after=[])
    with pytest.raises(TransferError):
        await async_send_image(
            client, ADDRESS, build, packet_delay=0, result_timeout=0.01
        )
    assert len(client.written) == 1 + 400
    assert len(client.written[1]) == 100 + sp.PACKET_OVERHEAD
