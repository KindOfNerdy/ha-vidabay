"""Sources and image loading against Home Assistant's real media source."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, patch

from homeassistant.components import media_source
from homeassistant.components.media_player import BrowseMedia, MediaClass
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from PIL import Image
import pytest
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.vidabay import protocol as sp, sources
from custom_components.vidabay.device import FALLBACK_INFO
from custom_components.vidabay.images import ImageError, async_load_image


def _jpeg(path: Path, colour: str = "red") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (60, 40), colour).save(path)


@pytest.fixture
async def media_dir(hass: HomeAssistant, tmp_path: Path) -> Path:
    """One local media folder with images in subfolders."""
    _jpeg(tmp_path / "top.jpg")
    _jpeg(tmp_path / "Urlaub" / "strand.jpg", "yellow")
    _jpeg(tmp_path / "Urlaub" / "2026" / "berg.jpg", "white")
    (tmp_path / "Urlaub" / "notes.txt").write_text("no image")
    (tmp_path / "Leer").mkdir()
    hass.config.media_dirs = {"local": str(tmp_path)}
    hass.config.language = "de"
    assert await async_setup_component(hass, "media_source", {})
    await hass.async_block_till_done()
    return tmp_path


async def test_local_folders_listed(hass: HomeAssistant, media_dir: Path) -> None:
    """The media folder and its first-level subfolders are sources."""
    found = await sources.async_list_sources(hass)
    assert list(found) == [
        f"Ordner: {media_dir.name}",
        f"Ordner: {media_dir.name}/Leer",
        f"Ordner: {media_dir.name}/Urlaub",
    ]


async def test_random_image_searches_subfolders(
    hass: HomeAssistant, media_dir: Path
) -> None:
    """Random images come from the folder and the folders below it."""
    found = await sources.async_list_sources(hass)
    urlaub = found[f"Ordner: {media_dir.name}/Urlaub"]
    titles = set()
    for _ in range(30):
        item = await sources.async_random_image(hass, urlaub)
        titles.add(item.title)
    assert titles == {"strand.jpg", "berg.jpg"}
    assert (
        await sources.async_random_image(hass, found[f"Ordner: {media_dir.name}/Leer"])
        is None
    )


async def test_random_image_avoids_last(hass: HomeAssistant, media_dir: Path) -> None:
    """The last image is not picked twice in a row if there is another one."""
    found = await sources.async_list_sources(hass)
    urlaub = found[f"Ordner: {media_dir.name}/Urlaub"]
    first = await sources.async_random_image(hass, urlaub)
    for _ in range(10):
        nxt = await sources.async_random_image(
            hass, urlaub, avoid=first.media_content_id
        )
        assert nxt.media_content_id != first.media_content_id


async def test_load_local_image(hass: HomeAssistant, media_dir: Path) -> None:
    """Local files are read from disk and prepared for the Snap."""
    item = await sources.async_random_image(
        hass, media_source.generate_media_source_id("media_source", "local/Urlaub/2026")
    )
    image = await async_load_image(hass, item.media_content_id)
    assert image.size == (60, 40)
    target = sp.target_from_device_info(FALLBACK_INFO)
    data = await hass.async_add_executor_job(sp.image_bytes, image, target)
    assert len(data) == 40000
    assert set(data) == {0x55}  # white everywhere


async def test_load_not_an_image(hass: HomeAssistant, media_dir: Path) -> None:
    """Text files are refused."""
    with pytest.raises(ImageError) as err:
        await async_load_image(
            hass,
            media_source.generate_media_source_id(
                "media_source", "local/Urlaub/notes.txt"
            ),
        )
    assert err.value.reason == "not_an_image"


async def test_load_missing_image(hass: HomeAssistant, media_dir: Path) -> None:
    """A deleted file is reported."""
    with pytest.raises(ImageError) as err:
        await async_load_image(
            hass,
            media_source.generate_media_source_id("media_source", "local/gone.jpg"),
        )
    assert err.value.reason == "image_not_found"


async def test_load_over_http(
    hass: HomeAssistant, media_dir: Path, aioclient_mock: AiohttpClientMocker
) -> None:
    """Sources without a file (Immich) are fetched over Home Assistant's HTTP server."""
    from io import BytesIO

    buffer = BytesIO()
    Image.new("RGB", (8, 8), "black").save(buffer, "PNG")
    hass.config.internal_url = "http://ha.local:8123"
    hass.config.external_url = "https://example.com"
    aioclient_mock.get(
        "http://ha.local:8123/immich/u/asset/fullsize/image/png",
        content=buffer.getvalue(),
    )
    play = media_source.PlayMedia("/immich/u/asset/fullsize/image/png", "image/png")
    with patch(
        "custom_components.vidabay.images.media_source.async_resolve_media",
        AsyncMock(return_value=play),
    ):
        image = await async_load_image(
            hass, "media-source://immich/u|albums|a|asset|x.png|image/png"
        )
    assert image.size == (8, 8)
    # the URL was signed, so it works without a login
    assert "authSig=" in str(aioclient_mock.mock_calls[0][1])


async def test_http_error_hides_the_signed_url(
    hass: HomeAssistant, media_dir: Path, aioclient_mock: AiohttpClientMocker
) -> None:
    hass.config.internal_url = "http://ha.local:8123"
    aioclient_mock.get("http://ha.local:8123/immich/a", status=404)
    with (
        patch(
            "custom_components.vidabay.images.media_source.async_resolve_media",
            AsyncMock(return_value=media_source.PlayMedia("/immich/a", "image/png")),
        ),
        pytest.raises(ImageError) as err,
    ):
        await async_load_image(hass, "media-source://immich/a")
    assert (err.value.reason, err.value.detail) == ("image_not_found", "HTTP 404")


async def test_load_broken_image(hass: HomeAssistant, media_dir: Path) -> None:
    """Files Pillow cannot read are reported as unsupported."""
    (media_dir / "kaputt.jpg").write_bytes(b"not really a jpeg")
    with pytest.raises(ImageError) as err:
        await async_load_image(
            hass,
            media_source.generate_media_source_id("media_source", "local/kaputt.jpg"),
        )
    assert err.value.reason == "unsupported_image"


def _folder(content_id: str, title: str, children=None) -> BrowseMedia:
    return BrowseMedia(
        media_class=MediaClass.DIRECTORY,
        media_content_id=content_id,
        media_content_type="image",
        title=title,
        can_play=False,
        can_expand=True,
        children=children,
    )


async def test_immich_albums_and_people(hass: HomeAssistant) -> None:
    """Immich albums and named people become sources; unnamed people are skipped."""
    root = "media-source://immich"
    tree = {
        root: _folder(root, "Immich", [_folder(f"{root}/u1", "Alex")]),
        f"{root}/u1": _folder(
            f"{root}/u1",
            "Alex",
            [
                _folder(f"{root}/u1|albums", "albums"),
                _folder(f"{root}/u1|favorites|favorites", "favorites"),
                _folder(f"{root}/u1|people", "people"),
                _folder(f"{root}/u1|tags", "tags"),
            ],
        ),
        f"{root}/u1|albums": _folder(
            f"{root}/u1|albums", "albums", [_folder(f"{root}/u1|albums|a1", "Urlaub")]
        ),
        f"{root}/u1|people": _folder(
            f"{root}/u1|people",
            "people",
            [
                _folder(f"{root}/u1|people|p1", "Tim"),
                _folder(f"{root}/u1|people|p2", ""),
            ],
        ),
    }

    async def browse(_hass, media_id):
        return tree.get(media_id)

    hass.config.language = "en"
    with (
        patch.object(
            hass.config_entries, "async_loaded_entries", return_value=[object()]
        ),
        patch.object(sources, "_browse", browse),
    ):
        found = await sources.async_list_sources(hass)
    assert found == {
        "Album: Urlaub": f"{root}/u1|albums|a1",
        "Person: Tim": f"{root}/u1|people|p1",
    }


def test_same_names_get_numbers() -> None:
    """Two albums with the same name both stay selectable."""
    found: dict[str, str] = {}
    sources._add(found, "Album: Urlaub", "id1")
    sources._add(found, "Album: Urlaub", "id2")
    sources._add(found, "Album: Urlaub", "id1")
    assert found == {"Album: Urlaub": "id1", "Album: Urlaub (2)": "id2"}
