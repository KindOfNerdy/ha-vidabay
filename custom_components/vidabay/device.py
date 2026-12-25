"""State and sending logic of one dock (shared by all entities and the action)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from datetime import datetime
import logging
from typing import TYPE_CHECKING, Any

from bleak.exc import BleakError
from bleak_retry_connector import (
    BLEAK_RETRY_EXCEPTIONS,
    BleakClientWithServiceCache,
    establish_connection,
)
from homeassistant.components import bluetooth
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util
from PIL import Image

from . import protocol as sp
from .compose import ElementError, Stickers, async_compose, to_png
from .const import (
    BUTTON_EMOJI_ELEMENT,
    BUTTON_TEXT_ELEMENT,
    DOMAIN,
    OVERLAY_EMOJIS,
    OVERLAY_TEXT,
    PREVIEW_DELAY,
    SEND_TIMEOUT,
    SOURCE_REFRESH_INTERVAL,
    STATUS_ERROR,
    STATUS_READY,
    STATUS_SENDING,
    STEP_CONNECTING,
    STEP_IDLE,
    STEP_PREPARING,
)
from .images import ImageError, async_load_image, is_upload
from .sources import async_list_sources, async_random_image
from .transfer import (
    STEP_REFRESHING,
    TransferError,
    TransferResult,
    async_send_image,
)

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry

_LOGGER = logging.getLogger(__name__)

# Reasons caused by what the caller asked for, not by a failure.
INPUT_ERRORS = frozenset(
    {
        "invalid_elements",
        "sticker_source",
        "image_not_found",
        "not_an_image",
        "image_too_large",
        "unsupported_image",
        "upload_expired",
    }
)


@dataclass(frozen=True)
class PreviewInput:
    """What the last prepared image was made from."""

    image: Image.Image | None  # fitted to the screen in info
    elements: list[dict[str, Any]]
    stickers: Stickers
    info: sp.DeviceInfo
    name: str | None  # shown as the last image once sent


# Screen assumed until the dock reports its own data (what the dock sends).
FALLBACK_INFO = sp.DeviceInfo("", 400, 400, 4, 0x10, sp.CHUNK_SIZE, 0)


class SendError(HomeAssistantError):
    """Sending failed; translated through the integration's exceptions."""

    def __init__(self, reason: str, detail: str = "") -> None:
        """Store the reason as translation key."""
        super().__init__(
            translation_domain=DOMAIN,
            translation_key=reason,
            translation_placeholders={"detail": detail},
        )
        self.reason = reason
        self.detail = detail


def _user_error(reason: str, detail: str = "") -> ServiceValidationError:
    """Wrong use (busy, no source): shown to the user, not logged as error."""
    return ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key=reason,
        translation_placeholders={"detail": detail},
    )


class VidaBayDock:
    """One dock: availability, image sources, status of the last transfer."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize from the config entry."""
        self.hass = hass
        self.entry = entry
        self.address: str = entry.unique_id or ""
        self.name: str = entry.title
        self.available = bluetooth.async_address_present(
            hass, self.address, connectable=True
        )
        self.adv: sp.AdvInfo | None = None
        self.firmware: str | None = None
        self.device_info: sp.DeviceInfo | None = None

        self.sources: dict[str, str] = {}
        self.selected: str | None = None

        self.status = STATUS_READY
        self.progress = 0  # of the Snap's refresh; stays at 100 afterwards
        self.step = STEP_IDLE
        self.step_progress = 0  # of the current step
        self.last_error: str | None = None
        self.last_error_detail: str | None = None
        self.last_duration: float | None = None
        self.last_image: str | None = None
        self.last_sent: datetime | None = None
        self._last_media_id: str | None = None

        # What the button puts on its random image, by text entity key.
        self.overlay: dict[str, str] = {}
        # Picture settings for every image sent from this dock.
        self.tuning = sp.DEFAULT_TUNING
        # Last image prepared for the Snap (preview or sent), as PNG.
        self.picture: bytes | None = None
        self.picture_updated: datetime | None = None
        self._listeners: list[CALLBACK_TYPE] = []
        # What the preview was made from, to redo it when a setting changes.
        self._last_input: PreviewInput | None = None
        self._prepared = 0  # counts prepares; only the newest shows its image
        self._redo_waiting = False  # a setting changed while sending
        self._redo_preview = Debouncer(
            hass,
            _LOGGER,
            cooldown=PREVIEW_DELAY,
            immediate=False,
            function=self._async_redo_preview,
        )

    # --- listeners ---------------------------------------------------------

    @callback
    def async_add_listener(self, update: CALLBACK_TYPE) -> CALLBACK_TYPE:
        """Call update on every change; returns the function to stop."""
        self._listeners.append(update)
        return lambda: self._listeners.remove(update)

    @callback
    def _notify(self) -> None:
        for update in list(self._listeners):
            update()

    # --- setup -------------------------------------------------------------

    @callback
    def async_start(self) -> None:
        """Track the dock's advertisements and keep the source list fresh."""
        entry = self.entry
        if info := bluetooth.async_last_service_info(
            self.hass, self.address, connectable=True
        ):
            self._update_adv(info)
        entry.async_on_unload(
            bluetooth.async_register_callback(
                self.hass,
                self._async_on_advertisement,
                bluetooth.BluetoothCallbackMatcher(address=self.address),
                bluetooth.BluetoothScanningMode.PASSIVE,
            )
        )
        entry.async_on_unload(
            bluetooth.async_track_unavailable(
                self.hass, self._async_on_unavailable, self.address, connectable=True
            )
        )
        entry.async_on_unload(async_at_started(self.hass, self._async_started))
        entry.async_on_unload(self._redo_preview.async_shutdown)
        entry.async_on_unload(
            async_track_time_interval(
                self.hass, self._async_refresh_interval, SOURCE_REFRESH_INTERVAL
            )
        )

    async def _async_started(self, _hass: HomeAssistant) -> None:
        await self.async_refresh_sources()

    async def _async_refresh_interval(self, _now: datetime) -> None:
        await self.async_refresh_sources()

    @callback
    def _update_adv(self, info: bluetooth.BluetoothServiceInfoBleak) -> None:
        if (full := sp.adv_payload_from_bleak(info.manufacturer_data)) is not None:
            self.adv = sp.parse_adv(full)

    @callback
    def _async_on_advertisement(
        self,
        info: bluetooth.BluetoothServiceInfoBleak,
        _change: bluetooth.BluetoothChange,
    ) -> None:
        self._update_adv(info)
        if not self.available:
            self.available = True
            self._notify()

    @callback
    def _async_on_unavailable(self, _info: bluetooth.BluetoothServiceInfoBleak) -> None:
        self.available = False
        self._notify()

    async def async_refresh_sources(self) -> None:
        """Read the image sources again (Immich, local media folders)."""
        sources = await async_list_sources(self.hass)
        if sources != self.sources:
            self.sources = sources
            self._notify()

    @callback
    def async_select_source(self, label: str | None) -> None:
        """Remember the source the button sends from."""
        self.selected = label
        self._notify()

    @callback
    def async_set_overlay(self, key: str, value: str) -> None:
        """Set the button's text ("text") or emoji ("emojis")."""
        self.overlay[key] = value
        self._notify()

    @callback
    def async_set_tuning(self, key: str, value: float | str) -> None:
        """Change one picture setting and redo the preview shortly after."""
        self.tuning = replace(self.tuning, **{key: value})
        self._notify()
        if self._last_input is not None:
            self._redo_preview.async_schedule_call()

    def button_elements(self) -> list[dict[str, Any]]:
        """Elements for the button: emoji top right, text at the bottom."""
        elements = []
        for key, template in (
            (OVERLAY_EMOJIS, BUTTON_EMOJI_ELEMENT),
            (OVERLAY_TEXT, BUTTON_TEXT_ELEMENT),
        ):
            if value := self.overlay.get(key, "").strip():
                elements.append({**template, "value": value})
        return elements

    # --- sending -----------------------------------------------------------

    async def async_start_random(self) -> None:
        """Pick a random image of the selected source and send it in the background."""
        if self.status == STATUS_SENDING:
            raise _user_error("busy")
        media_id = await self._async_source_id()
        if self.status == STATUS_SENDING:  # pressed again while refreshing
            raise _user_error("busy")
        self._set_sending()
        self.entry.async_create_background_task(
            self.hass,
            self._async_run_button(media_id, dict(self.overlay)),
            "vidabay_send",
        )

    async def _async_source_id(self) -> str:
        """Media id of the selected source."""
        if not self.selected:
            raise _user_error("no_source")
        if self.selected not in self.sources:
            # Immich may have been down during the last refresh.
            await self.async_refresh_sources()
        if (media_id := self.sources.get(self.selected)) is None:
            raise _user_error("source_missing", self.selected)
        return media_id

    async def async_pick_random(self, avoid: str | None = None) -> str:
        """Return a random image of the selected source, without sending it."""
        media_id = await self._async_source_id()
        item = await async_random_image(self.hass, media_id, avoid=avoid)
        if item is None:
            raise _user_error("no_images", self.selected or "")
        return item.media_content_id

    async def async_send_preview(self) -> None:
        """Send what the preview shows (the same photo with today's settings)."""
        if self.status == STATUS_SENDING:
            raise _user_error("busy")
        if self._last_input is None:
            raise _user_error("no_preview")
        last = self._last_input
        self._set_sending()
        self.entry.async_create_background_task(
            self.hass,
            self._async_run(None, last.elements, random_pick=False, again=last),
            "vidabay_send",
        )

    async def async_send_media(
        self,
        media_id: str | None,
        elements: list[dict[str, Any]],
        crop: sp.Crop = sp.WHOLE,
    ) -> None:
        """Send one given image (or only elements) and wait until the Snap shows it."""
        if self.status == STATUS_SENDING:
            raise _user_error("busy")
        self._set_sending()
        await self._async_run(
            media_id, elements, random_pick=False, raise_errors=True, crop=crop
        )

    async def async_preview(
        self,
        media_id: str | None,
        elements: list[dict[str, Any]],
        crop: sp.Crop = sp.WHOLE,
    ) -> bytes:
        """Prepare the image like for sending, show it in the preview, return PNG."""
        if self.status == STATUS_SENDING:
            raise _user_error("busy")  # the preview shows what is being sent
        try:
            image = await self._async_load(media_id)
            _, png = await self._async_prepare(
                image, elements, self._assumed_info(), name=_name(media_id), crop=crop
            )
        except SendError as err:
            if err.reason in INPUT_ERRORS:
                raise _user_error(err.reason, err.detail) from err
            raise
        return png

    @callback
    def _set_sending(self) -> None:
        self.status = STATUS_SENDING
        self.progress = 0
        self._set_step(STEP_PREPARING)

    async def _async_run_button(self, media_id: str, used: dict[str, str]) -> None:
        """Send for the button; afterwards its text fields start empty again."""
        if await self._async_run(media_id, self.button_elements(), random_pick=True):
            # Leave values typed in while sending.
            for key, value in used.items():
                if self.overlay.get(key) == value:
                    self.overlay[key] = ""
            self._notify()

    async def _async_run(
        self,
        media_id: str | None,
        elements: list[dict[str, Any]],
        *,
        random_pick: bool,
        raise_errors: bool = False,
        again: PreviewInput | None = None,
        crop: sp.Crop = sp.WHOLE,
    ) -> bool:
        """Send and update the status; True if the Snap shows the image.

        ``again`` is a prepared image, sent again instead of media_id.
        """
        started = dt_util.utcnow()
        try:
            if again is not None:
                image, name = again.image, again.name
            else:
                title = None
                if random_pick and media_id is not None:
                    item = await async_random_image(
                        self.hass, media_id, avoid=self._last_media_id
                    )
                    if item is None:
                        raise SendError("no_images", self.selected or "")
                    media_id, title = item.media_content_id, item.title
                image = await self._async_load(media_id)
                name = title or _name(media_id)
            await self._async_transfer(image, elements, name, crop=crop)
        except SendError as err:
            self._finish_error(err)
            if raise_errors:
                raise
            _LOGGER.warning("Sending to %s failed: %s", self.name, err.reason)
            return False
        except asyncio.CancelledError:
            self._finish_error(SendError("cancelled"))
            raise
        except Exception as err:
            self._finish_error(SendError("unknown", str(err)))
            _LOGGER.exception("Unexpected error while sending to %s", self.name)
            if raise_errors:
                raise SendError("unknown", str(err)) from err
            return False
        self.status = STATUS_READY
        self.progress = 100
        self.step, self.step_progress = STEP_IDLE, 0
        self.last_error = self.last_error_detail = None
        self.last_duration = round((dt_util.utcnow() - started).total_seconds(), 1)
        self.last_image = name
        self.last_sent = dt_util.utcnow()
        if media_id:
            self._last_media_id = media_id
        self._notify()
        self._redo_if_waiting()
        return True

    @callback
    def _finish_error(self, err: SendError) -> None:
        self.status = STATUS_ERROR
        self.step, self.step_progress = STEP_IDLE, 0
        self.last_error = err.reason
        self.last_error_detail = err.detail or None
        self._notify()
        self._redo_if_waiting()

    @callback
    def _redo_if_waiting(self) -> None:
        """After a send, show the settings changed meanwhile."""
        if self._redo_waiting:
            self._redo_waiting = False
            self._redo_preview.async_schedule_call()

    async def _async_load(self, media_id: str | None) -> Image.Image | None:
        if media_id is None:
            return None  # only elements, on white
        try:
            return await async_load_image(self.hass, media_id)
        except ImageError as err:
            raise SendError(err.reason, err.detail) from err

    async def _async_prepare(
        self,
        image: Image.Image | None,
        elements: list[dict[str, Any]],
        info: sp.DeviceInfo,
        *,
        stickers: Stickers | None = None,
        name: str | None = None,
        crop: sp.Crop = sp.WHOLE,
    ) -> tuple[bytes, bytes]:
        """Compose for the screen in info and show it; return (packed data, PNG)."""
        self._prepared += 1
        run = self._prepared
        target = sp.target_from_device_info(info)
        stickers = {} if stickers is None else stickers
        if image is not None:  # small enough to keep for the redo
            image = await self.hass.async_add_executor_job(
                sp.fit_image, image, target, crop
            )
        try:
            screen = await async_compose(
                self.hass, image, elements, target, stickers, tuning=self.tuning
            )
        except (ElementError, ImageError) as err:
            raise SendError(err.reason, err.detail) from err
        data, png = await self.hass.async_add_executor_job(
            lambda: (sp.screen_bytes(screen, target), to_png(screen))
        )
        if run == self._prepared:  # else a newer image is on its way
            self._last_input = PreviewInput(image, elements, stickers, info, name)
            self.picture = png
            self.picture_updated = dt_util.utcnow()
            self._notify()
        return data, png

    async def _async_redo_preview(self) -> None:
        """Show the last image again with the current settings."""
        if self._last_input is None:
            return
        if self.status == STATUS_SENDING:
            self._redo_waiting = True  # the send used the old values
            return
        last = self._last_input
        try:
            await self._async_prepare(
                last.image,
                last.elements,
                last.info,
                stickers=last.stickers,
                name=last.name,
            )
        except SendError as err:
            _LOGGER.debug("Preview of %s not redone: %s", self.name, err.reason)

    async def _async_transfer(
        self,
        image: Image.Image | None,
        elements: list[dict[str, Any]],
        name: str | None = None,
        *,
        crop: sp.Crop = sp.WHOLE,
    ) -> TransferResult:
        ble_device = bluetooth.async_ble_device_from_address(
            self.hass, self.address, connectable=True
        )
        if ble_device is None:
            raise SendError("dock_not_found")

        # Prepare the image for the screen the dock announces before
        # connecting; rebuild only if the dock then reports another screen.
        assumed = self._assumed_info()
        stickers: Stickers = {}
        prepared, _ = await self._async_prepare(
            image, elements, assumed, stickers=stickers, name=name, crop=crop
        )

        async def build(info: sp.DeviceInfo) -> bytes:
            if _same_screen(info, assumed):
                return prepared
            data, _ = await self._async_prepare(
                image, elements, info, stickers=stickers, name=name, crop=crop
            )
            return data

        self._set_step(STEP_CONNECTING)
        try:
            client = await establish_connection(
                BleakClientWithServiceCache,
                ble_device,
                self.name,
                max_attempts=3,
                ble_device_callback=lambda: (
                    bluetooth.async_ble_device_from_address(
                        self.hass, self.address, connectable=True
                    )
                    or ble_device
                ),
            )
        except (BleakError, *BLEAK_RETRY_EXCEPTIONS) as err:
            raise SendError("connection_failed", str(err)) from err
        try:
            async with asyncio.timeout(SEND_TIMEOUT):
                result = await async_send_image(
                    client, self.address, build, self._on_progress
                )
        except TransferError as err:
            raise SendError(err.reason, err.detail) from err
        except TimeoutError as err:
            raise SendError("timeout") from err
        except (BleakError, *BLEAK_RETRY_EXCEPTIONS) as err:
            raise SendError("connection_failed", str(err)) from err
        finally:
            try:
                await client.disconnect()
            except (BleakError, *BLEAK_RETRY_EXCEPTIONS) as err:
                _LOGGER.debug("Disconnect failed: %s", err)
        self._remember_device(result.device_info)
        return result

    def _assumed_info(self) -> sp.DeviceInfo:
        if self.device_info is not None:
            return self.device_info
        adv = self.adv
        if adv and adv.width and adv.height and adv.color_model is not None:
            return sp.DeviceInfo(
                "",
                adv.width,
                adv.height,
                adv.color_model,
                adv.type_byte or 0,
                sp.CHUNK_SIZE,
                0,
            )
        return FALLBACK_INFO

    @callback
    def _set_step(self, step: str, progress: int = 0) -> None:
        self.step, self.step_progress = step, progress
        self._notify()

    @callback
    def _on_progress(self, step: str, value: int) -> None:
        if step == STEP_REFRESHING:
            self.progress = value = max(value, self.progress)
        elif self.step == STEP_REFRESHING:
            return  # the dock already refreshes while the last packets go out
        # Every 1 % would be 200 state writes per image; 5 % steps are enough.
        if step != self.step or value // 5 != self.step_progress // 5:
            self._set_step(step, value)

    @callback
    def _remember_device(self, info: sp.DeviceInfo) -> None:
        self.device_info = info
        if info.version and info.version != self.firmware:
            self.firmware = info.version
            registry = dr.async_get(self.hass)
            if device := registry.async_get_device_by_identifier(
                (DOMAIN, self.address), self.entry.entry_id
            ):
                registry.async_update_device(device.id, sw_version=info.version)


def _same_screen(a: sp.DeviceInfo, b: sp.DeviceInfo) -> bool:
    return (a.width, a.height, a.color_model, a.mod_type) == (
        b.width,
        b.height,
        b.color_model,
        b.mod_type,
    )


def _name(media_id: str | None) -> str | None:
    if not media_id or is_upload(media_id):
        return None
    return image_name(media_id)


def image_name(media_id: str) -> str:
    """Return a readable file name from a media source id."""
    _, _, identifier = media_id.removeprefix("media-source://").partition("/")
    if "|" in identifier:  # Immich: account|collection|id|asset|file name|mime type
        parts = identifier.split("|")
        return parts[4] if len(parts) > 4 else parts[-1]
    return identifier.rsplit("/", 1)[-1] or media_id
