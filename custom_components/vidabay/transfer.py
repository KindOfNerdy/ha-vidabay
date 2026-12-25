"""Send an image over an open BLE connection (no Home Assistant dependency).

Used by the integration and by ``tools/dock.py``, so both send the same way.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
import logging
import time
from typing import Any

from . import protocol as sp

_LOGGER = logging.getLogger(__name__)

PACKET_DELAY = 0.03  # seconds between image packets
VERIFY_TIMEOUT = 10.0  # seconds for the dock to answer the start command
RESULT_TIMEOUT = 90.0  # seconds for the Snap refresh after the last packet

# Steps of a transfer that report a percentage, each from 0 to 100.
STEP_TRANSFERRING = "transferring"  # packets to the dock, counted here
STEP_REFRESHING = "refreshing"  # the Snap's refresh, reported by the dock


class TransferError(Exception):
    """Sending failed; ``reason`` is a short key for translations."""

    def __init__(self, reason: str, detail: str = "") -> None:
        """Store reason and detail."""
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


@dataclass
class TransferResult:
    """What a finished transfer reports."""

    device_info: sp.DeviceInfo
    packets: int
    duration: float


# Builds the packed image for the screen the dock reports.
ImageBuilder = Callable[[sp.DeviceInfo], Awaitable[bytes]]
ProgressCallback = Callable[[str, int], None]  # step, percent


def find_variant(client: Any) -> dict[str, str] | None:
    """Return the GATT layout the connected dock offers."""
    uuids = {service.uuid.lower() for service in client.services}
    for variant in sp.GATT_VARIANTS:
        if variant["service"] in uuids:
            return variant
    return None


async def async_send_image(
    client: Any,
    mac: str,
    build_image: ImageBuilder,
    on_progress: ProgressCallback | None = None,
    *,
    packet_delay: float = PACKET_DELAY,
    verify_timeout: float = VERIFY_TIMEOUT,
    result_timeout: float = RESULT_TIMEOUT,
) -> TransferResult:
    """Run one transfer on a connected bleak client and wait for the Snap.

    Steps: notifications on, start command with the token from the MAC,
    wait for the dock's DeviceInfo, build the image for it, send the packets,
    wait until the dock reports 100 % (success) or an error.
    """
    started = time.monotonic()
    variant = find_variant(client)
    if variant is None:
        raise TransferError("no_service")
    write_char = client.services.get_characteristic(variant["write"])
    notify_char = client.services.get_characteristic(variant["notify"])
    if write_char is None or notify_char is None:
        raise TransferError("no_service", variant["name"])
    max_size = getattr(write_char, "max_write_without_response_size", None)
    _LOGGER.debug("GATT %s, max write without response %s", variant["name"], max_size)

    frames: asyncio.Queue[sp.Frame] = asyncio.Queue()

    def on_notify(_char: Any, data: bytearray) -> None:
        frame = sp.parse_frame(bytes(data))
        _LOGGER.debug("<- %s [%s]", frame.describe(), bytes(data).hex(" "))
        frames.put_nowait(frame)

    await client.start_notify(notify_char, on_notify)
    try:
        device_info = await _handshake(client, write_char, frames, mac, verify_timeout)
        data = await build_image(device_info)
        chunk = device_info.content_length or sp.CHUNK_SIZE
        packets = sp.data_packets(data, chunk)
        if max_size is not None and max_size < chunk + sp.PACKET_OVERHEAD:
            # Linux and proxies often report this before the MTU exchange.
            _LOGGER.debug("Reported write size %s < packet size", max_size)
        end = await _send_packets(
            client,
            write_char,
            frames,
            packets,
            packet_delay=packet_delay,
            on_progress=on_progress,
        )
        if end is None:
            if on_progress is not None:  # the dock takes seconds to report itself
                on_progress(STEP_REFRESHING, 0)
            end = await _wait_for(frames, {"result"}, result_timeout, on_progress)
        if end is None:
            raise TransferError("timeout")
        if not end.ok:
            raise TransferError("refresh_failed", end.describe())
    finally:
        try:
            await client.stop_notify(notify_char)
        except Exception as err:  # noqa: BLE001 - the dock may already be gone
            _LOGGER.debug("Stopping notifications failed: %s", err)
    return TransferResult(device_info, len(packets), time.monotonic() - started)


async def _handshake(
    client: Any,
    write_char: Any,
    frames: asyncio.Queue[sp.Frame],
    mac: str,
    wait_seconds: float,
) -> sp.DeviceInfo:
    """Send the start command and return the screen data the dock reports."""
    await client.write_gatt_char(write_char, sp.start_command(mac), response=False)
    answer = await _wait_for(frames, {"verify"}, wait_seconds)
    if answer is None:
        raise TransferError("no_answer")
    if answer.kind != "verify" or not answer.ok:
        raise TransferError("token_rejected", answer.describe())
    if answer.device_info is None:
        raise TransferError("no_device_info")
    return answer.device_info


async def _send_packets(
    client: Any,
    write_char: Any,
    frames: asyncio.Queue[sp.Frame],
    packets: list[bytes],
    *,
    packet_delay: float,
    on_progress: ProgressCallback | None,
) -> sp.Frame | None:
    """Write all packets; return early if the dock already ended (e.g. error)."""
    _LOGGER.debug("-> %s packets", len(packets))
    if on_progress is not None:
        on_progress(STEP_TRANSFERRING, 0)
    for index, packet in enumerate(packets, 1):
        await client.write_gatt_char(write_char, packet, response=False)
        if on_progress is not None:
            on_progress(STEP_TRANSFERRING, index * 100 // len(packets))
        await asyncio.sleep(packet_delay)
        if end := _drain_for_end(frames, on_progress):
            _LOGGER.debug("Dock ended after packet %s: %s", index, end.describe())
            return end
    return None


def _report(frame: sp.Frame, on_progress: ProgressCallback | None) -> None:
    if (
        on_progress is not None
        and frame.kind == "progress"
        and frame.value is not None
        and frame.value <= 100
    ):
        on_progress(STEP_REFRESHING, frame.value)


def _drain_for_end(
    frames: asyncio.Queue[sp.Frame], on_progress: ProgressCallback | None
) -> sp.Frame | None:
    """Non-blocking: report progress and return the end frame if there is one."""
    while not frames.empty():
        frame = frames.get_nowait()
        _report(frame, on_progress)
        if end := sp.end_of_refresh(frame):
            return end
    return None


async def _wait_for(
    frames: asyncio.Queue[sp.Frame],
    kinds: set[str],
    wait_seconds: float,
    on_progress: ProgressCallback | None = None,
) -> sp.Frame | None:
    """Wait for a frame of the given kinds.

    A refresh end (100 %, 255, result frame) counts as "result"; a failed end
    is returned for any kind, so callers stop early on errors.
    """
    deadline = time.monotonic() + wait_seconds
    while (left := deadline - time.monotonic()) > 0:
        try:
            frame = await asyncio.wait_for(frames.get(), left)
        except TimeoutError:
            break
        _report(frame, on_progress)
        if frame.kind in kinds and frame.kind != "result":
            return frame
        end = sp.end_of_refresh(frame)
        if end and ("result" in kinds or not end.ok):
            return end
    return None
