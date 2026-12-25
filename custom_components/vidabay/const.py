"""Constants for the VidaBay integration."""

from datetime import timedelta
from typing import Final

from .transfer import STEP_REFRESHING, STEP_TRANSFERRING

DOMAIN: Final = "vidabay"

MANUFACTURER: Final = "VidaBay"
MODEL: Final = "Bluetooth Image Dock"

SERVICE_SEND_IMAGE: Final = "send_image"
SERVICE_PREVIEW: Final = "preview"
ATTR_MEDIA: Final = "media"
ATTR_ELEMENTS: Final = "elements"
ATTR_CROP: Final = "crop"

STATUS_READY: Final = "ready"
STATUS_SENDING: Final = "sending"
STATUS_ERROR: Final = "error"
STATUSES: Final = [STATUS_READY, STATUS_SENDING, STATUS_ERROR]

# Steps of sending; the two with a percentage are in transfer.py.
STEP_IDLE: Final = "idle"
STEP_PREPARING: Final = "preparing"
STEP_CONNECTING: Final = "connecting"
STEPS: Final = [
    STEP_IDLE,
    STEP_PREPARING,
    STEP_CONNECTING,
    STEP_TRANSFERRING,
    STEP_REFRESHING,
]

SOURCE_REFRESH_INTERVAL: Final = timedelta(hours=1)
# Folders are searched this deep for a random image, and at most this many
# images are collected, so a huge media folder cannot stall Home Assistant.
RANDOM_MAX_DEPTH: Final = 3
RANDOM_MAX_IMAGES: Final = 2000

MAX_IMAGE_BYTES: Final = 50 * 1024 * 1024
# Photos the card sends from a phone; it shrinks them first. Kept in memory only.
UPLOAD_PREFIX: Final = "vidabay-upload://"
MAX_UPLOAD_BYTES: Final = 5 * 1024 * 1024
MAX_UPLOAD_PIXELS: Final = 25_000_000
MAX_UPLOADS: Final = 10
SEND_TIMEOUT: Final = 180  # seconds for one whole transfer
PREVIEW_DELAY: Final = 0.5  # seconds after the last setting change

# Text entities for the button and what it draws when they are filled.
OVERLAY_TEXT: Final = "text"
OVERLAY_EMOJIS: Final = "emojis"
DITHERING: Final = "dithering"  # select key, field of protocol.Tuning
BUTTON_EMOJI_ELEMENT: Final = {
    "type": "emoji",
    "x": "96%",
    "y": "4%",
    "anchor": "rt",
    "size": "18%",
}
BUTTON_TEXT_ELEMENT: Final = {
    "type": "text",
    "x": "50%",
    "y": "96%",
    "anchor": "md",  # wrapped text needs a middle/baseline anchor in Pillow
    "align": "center",
    "size": 32,
    "max_width": "94%",
    "color": "black",
    "stroke_width": 3,
    "stroke_fill": "white",
}
MAX_TEXT_LENGTH: Final = 100
MAX_EMOJI_LENGTH: Final = 40  # characters; sequences need several each
