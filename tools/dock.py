# /// script
# requires-python = ">=3.11"
# dependencies = ["bleak>=0.22", "pillow>=10"]
# ///
"""VidaBay dock test tool, without Home Assistant.

Uses the integration's protocol and transfer code, so it sends exactly like
the integration does.

  uv run --script tools/dock.py scan              # read only: find docks
  uv run --script tools/dock.py gatt <ADDRESS>    # read only: list services
  uv run --script tools/dock.py testimage         # writes tools/testimage.png
  uv run --script tools/dock.py send <ADDRESS> --mac AA:BB:CC:DD:EE:FF --image photo.jpg
  uv run --script tools/dock.py send ... --dry-run   # prepare everything, send nothing

On macOS the address is a UUID; the MAC for the token is printed by "scan"
(the dock repeats it in its advertisement). Every run writes a log file to
tools/logs/.
"""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import fields
from datetime import datetime
import logging
from pathlib import Path
import re
import sys
import time
import types

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
PACKAGE = HERE.parent / "custom_components" / "vidabay"
# Load protocol.py and transfer.py without the package's __init__.py, which
# needs Home Assistant.
_pkg = types.ModuleType("vidabay")
_pkg.__path__ = [str(PACKAGE)]
sys.modules["vidabay"] = _pkg
from vidabay import protocol as sp
from vidabay import transfer

LOG_DIR = HERE / "logs"
MAC_RE = re.compile(r"^[0-9A-Fa-f]{2}([:-][0-9A-Fa-f]{2}){5}$")
log = logging.getLogger("dock")


def setup_logging(cmd: str) -> Path:
    """Log to the console and to a file in tools/logs/."""
    LOG_DIR.mkdir(exist_ok=True)
    path = LOG_DIR / f"dock-{cmd}-{datetime.now():%Y%m%d-%H%M%S}.log"
    fmt = logging.Formatter("%(asctime)s.%(msecs)03d %(name)s %(message)s", "%H:%M:%S")
    for handler in (
        logging.FileHandler(path, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ):
        handler.setFormatter(fmt)
        for name in ("dock", "vidabay"):
            logging.getLogger(name).addHandler(handler)
    log.setLevel(logging.INFO)
    logging.getLogger("vidabay").setLevel(logging.DEBUG)
    log.info("Log: %s", path)
    return path


def countdown(text: str, seconds: int) -> None:
    """Give the user a moment to cancel."""
    log.info(text)
    for left in range(seconds, 0, -1):
        print(f"  ... {left}", flush=True)
        time.sleep(1)


# --- scan (read only) ------------------------------------------------------


async def cmd_scan(args) -> int:
    """List devices with "LM" manufacturer data and decode the dock's data."""
    from bleak import BleakScanner

    seen: dict[str, tuple] = {}

    def on_adv(device, adv):
        full = sp.adv_payload_from_bleak(adv.manufacturer_data)
        if full is None and not args.all:
            return
        if device.address not in seen:
            log.info(
                "Found: %s  name=%r  RSSI=%s", device.address, adv.local_name, adv.rssi
            )
        seen[device.address] = (adv, full)

    log.info(
        "Scanning %s s for devices with 'LM' manufacturer data (read only).",
        args.seconds,
    )
    async with BleakScanner(on_adv):
        await asyncio.sleep(args.seconds)

    if not seen:
        log.info("Nothing found. Is the dock powered and close by?")
        return 1
    for address, (adv, full) in seen.items():
        log.info("---- %s", address)
        log.info(
            "Name: %r  RSSI: %s  services: %s",
            adv.local_name,
            adv.rssi,
            adv.service_uuids,
        )
        if not full:
            continue
        info = sp.parse_adv(full)
        log.info("Payload: %s", full.hex(" "))
        if info.width is None:
            log.info("Too short for screen data: no dock (Aqara uses 'LM' too).")
            continue
        log.info("DOCK. Address for gatt/send: %s", address)
        log.info("MAC for --mac (bytes 2-7): %s", full[2:8].hex(":").upper())
        log.info(
            "Screen %sx%s, colour model %s, type byte 0x%02X",
            info.width,
            info.height,
            info.color_model,
            info.type_byte or 0,
        )
    return 0


# --- gatt (read only) ------------------------------------------------------


async def cmd_gatt(args) -> int:
    """List services and characteristics (no writes, no notifications)."""
    from bleak import BleakClient

    log.info("Connecting to %s (read only) ...", args.address)
    async with BleakClient(args.address, timeout=20) as client:
        log.info("Connected. MTU: %s", getattr(client, "mtu_size", "?"))
        for service in client.services:
            log.info("Service %s  %s", service.uuid, service.description)
            for char in service.characteristics:
                log.info(
                    "  Char %s  %s  max_write_no_resp=%s",
                    char.uuid,
                    ",".join(char.properties),
                    getattr(char, "max_write_without_response_size", "?"),
                )
        variant = transfer.find_variant(client)
        log.info("GATT layout: %s", variant["name"] if variant else "unknown")
    return 0


# --- testimage -------------------------------------------------------------


def make_testimage(path: Path, size: int = 400) -> None:
    """Four colour quadrants and an arrow pointing up."""
    img = Image.new("RGB", (size, size), "white")
    d = ImageDraw.Draw(img)
    h = size // 2
    d.rectangle([0, 0, h, h], fill="black")
    d.rectangle([h, 0, size, h], fill="red")
    d.rectangle([0, h, h, size], fill="yellow")
    cx, cy = h + h // 2, h + h // 2
    d.polygon([(cx, cy - 70), (cx - 45, cy - 10), (cx + 45, cy - 10)], fill="black")
    d.rectangle([cx - 15, cy - 10, cx + 15, cy + 60], fill="black")
    d.text((10, 10), "TOP LEFT", fill="white")
    d.text((h + 10, 10), "TOP RIGHT", fill="white")
    img.save(path)


# --- send (writes!) --------------------------------------------------------


def build_data(source: Image.Image, info: sp.DeviceInfo, args) -> bytes:
    """Prepare the image, save a preview and pack it."""
    target = sp.target_from_device_info(info, args.rotate, args.mirror)
    tuning = sp.Tuning(**{f.name: getattr(args, f.name) for f in fields(sp.Tuning)})
    prepared = sp.prepare_image(source, target, tuning)
    LOG_DIR.mkdir(exist_ok=True)
    preview = LOG_DIR / f"preview-{datetime.now():%Y%m%d-%H%M%S}.png"
    prepared.convert("RGB").save(preview)
    data = sp.pack(sp.orient(prepared, target), target)
    log.info(
        "Target %s, %s -> %s bytes, preview: %s",
        target,
        tuning,
        len(data),
        preview,
    )
    return data


async def cmd_send(args) -> int:
    """Send one image like the integration does."""
    mac = args.mac or (args.address if MAC_RE.match(args.address or "") else None)
    if not mac or not MAC_RE.match(mac):
        log.error(
            "A valid --mac (AA:BB:CC:DD:EE:FF) is needed: the token is made from it."
        )
        return 2
    try:
        source = Image.open(args.image)
        source.load()
    except (OSError, ValueError) as exc:
        log.error("Cannot read image %s (%s)", args.image, exc)
        return 2
    log.info("Image: %s (%sx%s)", args.image, *source.size)

    if args.dry_run:
        info = sp.DeviceInfo(
            "dry-run", args.size, args.size, args.color_model, 0x10, sp.CHUNK_SIZE, 0
        )
        packets = sp.data_packets(build_data(source, info, args))
        log.info(
            "Dry run: %s packets, first %s ..., start command %s",
            len(packets),
            packets[0][:8].hex(" "),
            sp.start_command(mac).hex(" "),
        )
        return 0

    from bleak import BleakClient

    countdown(f"NOW: connecting to {args.address} and sending. Ctrl+C cancels.", 5)

    async def build(info: sp.DeviceInfo) -> bytes:
        return build_data(source, info, args)

    logged: set[tuple[str, int]] = set()

    def on_progress(step: str, value: int) -> None:
        mark = (step, value // 10)
        if mark not in logged:
            logged.add(mark)
            log.info("%s %s %%", step, value)

    async with BleakClient(args.address, timeout=20) as client:
        try:
            result = await transfer.async_send_image(
                client,
                mac,
                build,
                on_progress,
                packet_delay=args.delay_ms / 1000,
                result_timeout=args.timeout_result,
            )
        except transfer.TransferError as err:
            log.error("Failed: %s", err)
            return 3
    log.info(
        "Done: %s packets in %.2f s, firmware %s",
        result.packets,
        result.duration,
        result.device_info.version,
    )
    return 0


# --- main ------------------------------------------------------------------


def main() -> int:
    """Parse arguments and run a command."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("scan")
    p.add_argument("--seconds", type=int, default=20)
    p.add_argument(
        "--all", action="store_true", help="also show devices without 'LM' data"
    )
    p = sub.add_parser("gatt")
    p.add_argument("address")
    p = sub.add_parser("testimage")
    p.add_argument("--out", type=Path, default=HERE / "testimage.png")
    p = sub.add_parser("send")
    p.add_argument("address", nargs="?", default="")
    p.add_argument("--mac", help="real MAC of the dock (for the token)")
    p.add_argument("--image", type=Path, required=True)
    p.add_argument("--rotate", type=int, default=0, help="quarter turns clockwise")
    p.add_argument(
        "--mirror", type=int, default=0, help="1 horizontal, 2 vertical, 3 both"
    )
    p.add_argument("--delay-ms", type=int, default=30)
    p.add_argument("--timeout-result", type=float, default=90)
    p.add_argument("--dry-run", action="store_true")
    for name, help_text in (
        ("brightness", "percent, -50..50 (0 = off)"),
        ("contrast", "percent (100 = off)"),
        ("saturation", "percent, colour boost (100 = off)"),
        ("sharpness", "percent (100 = off)"),
    ):
        default = getattr(sp.DEFAULT_TUNING, name)
        p.add_argument(
            f"--{name}",
            type=float,
            default=default,
            help=f"{help_text}, default {default:g}",
        )
    p.add_argument(
        "--dithering",
        choices=sp.DITHER_MODES,
        default=sp.DEFAULT_TUNING.dithering,
    )
    p.add_argument("--size", type=int, default=400, help="dry run only: edge length")
    p.add_argument(
        "--color-model", type=int, default=4, help="dry run only: colour model"
    )
    args = parser.parse_args()
    if args.cmd == "send":
        for name in ("contrast", "saturation", "sharpness"):
            if 0 < getattr(args, name) < 10:
                parser.error(f"--{name} is in percent now, e.g. 100 = off")

    if args.cmd == "testimage":
        make_testimage(args.out)
        print(f"Test image: {args.out}")
        return 0
    setup_logging(args.cmd)
    handler = {"scan": cmd_scan, "gatt": cmd_gatt, "send": cmd_send}[args.cmd]
    try:
        return asyncio.run(handler(args))
    except KeyboardInterrupt:
        log.info("Cancelled.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
