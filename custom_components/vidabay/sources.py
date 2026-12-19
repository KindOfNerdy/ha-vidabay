"""Image sources: Immich albums and people, local media folders."""

from __future__ import annotations

from collections import deque
import logging
import random

from homeassistant.components import media_source
from homeassistant.components.media_player import BrowseError, BrowseMedia, MediaClass
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .const import RANDOM_MAX_DEPTH, RANDOM_MAX_IMAGES

_LOGGER = logging.getLogger(__name__)

IMMICH = "immich"
LOCAL = media_source.DOMAIN
IMMICH_COLLECTIONS = {"albums": "album", "people": "person"}

# Option labels are built at runtime, so they are not part of the translations.
PREFIXES = {
    "de": {"album": "Album", "person": "Person", "folder": "Ordner"},
    "en": {"album": "Album", "person": "Person", "folder": "Folder"},
}


def _prefix(hass: HomeAssistant, kind: str) -> str:
    language = (hass.config.language or "en").split("-")[0]
    return PREFIXES.get(language, PREFIXES["en"])[kind]


async def _browse(hass: HomeAssistant, media_id: str) -> BrowseMedia | None:
    try:
        return await media_source.async_browse_media(hass, media_id)
    except (BrowseError, HomeAssistantError, ValueError) as err:
        _LOGGER.debug("Browsing %s failed: %s", media_id, err)
        return None


def is_image(item: BrowseMedia) -> bool:
    """Return True for a single image (not a folder, no video)."""
    if item.can_expand:
        return False
    return item.media_class == MediaClass.IMAGE or str(
        item.media_content_type or ""
    ).startswith("image/")


async def async_list_sources(hass: HomeAssistant) -> dict[str, str]:
    """Return {label: media content id} of all sources, sorted by label."""
    sources: dict[str, str] = {}
    await _add_immich(hass, sources)
    await _add_local(hass, sources)
    return dict(sorted(sources.items(), key=lambda item: item[0].casefold()))


def _add(sources: dict[str, str], label: str, media_id: str) -> None:
    """Add a source; same names (two albums "Holiday") get a number."""
    if media_id in sources.values():
        return
    unique, number = label, 2
    while unique in sources:
        unique, number = f"{label} ({number})", number + 1
    sources[unique] = media_id


async def _add_immich(hass: HomeAssistant, sources: dict[str, str]) -> None:
    if not hass.config_entries.async_loaded_entries(IMMICH):
        return
    root = await _browse(hass, media_source.generate_media_source_id(IMMICH, ""))
    if root is None or not root.children:
        return
    several = len(root.children) > 1
    for instance in root.children:
        browsed = await _browse(hass, instance.media_content_id)
        for collection in (browsed.children or []) if browsed else []:
            kind = IMMICH_COLLECTIONS.get(collection.media_content_id.split("|")[-1])
            if kind is None:
                continue
            items = await _browse(hass, collection.media_content_id)
            for item in (items.children or []) if items else []:
                if not item.title or not item.can_expand:
                    continue  # people without a name
                label = f"{_prefix(hass, kind)}: {item.title}"
                if several:
                    label += f" ({instance.title})"
                _add(sources, label, item.media_content_id)


async def _add_local(hass: HomeAssistant, sources: dict[str, str]) -> None:
    root = await _browse(hass, media_source.generate_media_source_id(LOCAL, ""))
    if root is None:
        return
    # One media folder: the root is that folder. Several: they are its children.
    if getattr(root, "identifier", None):
        folders = [root]
    else:
        folders = [child for child in root.children or [] if child.can_expand]
    prefix = _prefix(hass, "folder")
    for folder in folders:
        _add(sources, f"{prefix}: {folder.title}", folder.media_content_id)
        browsed: BrowseMedia | None = folder
        if folder.children is None:
            browsed = await _browse(hass, folder.media_content_id)
        for child in (browsed.children or []) if browsed else []:
            if child.can_expand:
                _add(
                    sources,
                    f"{prefix}: {folder.title}/{child.title}",
                    child.media_content_id,
                )


async def async_random_image(
    hass: HomeAssistant, media_id: str, avoid: str | None = None
) -> BrowseMedia | None:
    """Return a random image below media_id (folders searched a few levels deep)."""
    images: list[BrowseMedia] = []
    queue: deque[tuple[str, int]] = deque([(media_id, 0)])
    while queue and len(images) < RANDOM_MAX_IMAGES:
        current, depth = queue.popleft()
        browsed = await _browse(hass, current)
        if browsed is None:
            continue
        folders = []
        for child in browsed.children or []:
            if is_image(child):
                images.append(child)
            elif child.can_expand and depth + 1 < RANDOM_MAX_DEPTH:
                folders.append((child.media_content_id, depth + 1))
        # Random folder order: if the image cap is hit, no folder is favoured.
        random.shuffle(folders)
        queue.extend(folders)
    if not images:
        return None
    if avoid is not None and len(images) > 1:
        images = [image for image in images if image.media_content_id != avoid]
    return random.choice(images)
