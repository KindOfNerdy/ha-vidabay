"""Constants for the VidaBay integration."""

from datetime import timedelta
from typing import Final

DOMAIN: Final = "vidabay"

MANUFACTURER: Final = "VidaBay"
MODEL: Final = "Bluetooth Image Dock"

SERVICE_SEND_IMAGE: Final = "send_image"
ATTR_MEDIA: Final = "media"

STATUS_READY: Final = "ready"
STATUS_SENDING: Final = "sending"
STATUS_ERROR: Final = "error"
STATUSES: Final = [STATUS_READY, STATUS_SENDING, STATUS_ERROR]

SOURCE_REFRESH_INTERVAL: Final = timedelta(hours=1)
# Folders are searched this deep for a random image, and at most this many
# images are collected, so a huge media folder cannot stall Home Assistant.
RANDOM_MAX_DEPTH: Final = 3
RANDOM_MAX_IMAGES: Final = 2000

MAX_IMAGE_BYTES: Final = 50 * 1024 * 1024
SEND_TIMEOUT: Final = 180  # seconds for one whole transfer
