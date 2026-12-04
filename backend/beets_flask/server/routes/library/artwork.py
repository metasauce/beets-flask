import os
from io import BytesIO
from typing import cast
from urllib.parse import urlencode, urlsplit

from beets import util as beets_util
from fastapi import APIRouter, Query, Request
from mediafile import Image, MediaFile  # comes with the beets install
from PIL import Image as PILImage
from starlette.responses import RedirectResponse, Response

from beets_flask.logger import log
from beets_flask.server.exceptions import (
    IntegrityError,
    InvalidUsageError,
    NotFoundError,
)
from beets_flask.server.responses import JSONResponse

from ..deps import LibraryDep

__all__ = ["artwork_router"]

artwork_router = APIRouter()


# Predefined thumbnail sizes; ``original`` disables resizing.
SIZE_PRESETS = {
    "small": (256, 256),
    "medium": (512, 512),
    "large": (1024, 1024),
    "original": None,
}


def parse_size(size_key: str) -> tuple[int, int] | None:
    """Return dimensions for a preset, or ``None`` for the original image.

    Raises:
        KeyError: If ``size_key`` is not a supported preset.

    """
    preset = SIZE_PRESETS.get(size_key)
    if preset is None and size_key != "original":
        raise KeyError(f"Unknown size preset '{size_key}'")
    return preset


def parse_art_params(index: int, size_key: str) -> tuple[int, tuple[int, int] | None]:
    """Resolve the requested artwork index and thumbnail size."""
    try:
        size = parse_size(size_key)
    except KeyError:
        raise InvalidUsageError(
            "Invalid size key "
            f"'{size_key}' provided. Supported keys: {', '.join(SIZE_PRESETS.keys())}"
        )
    return index, size


def get_image_data_from_file(filepath: str, index: int = 0) -> BytesIO:
    """Get image data from a file path."""
    if not os.path.exists(filepath):
        raise IntegrityError(f"File '{filepath}' does not exist.")

    mediafile = MediaFile(filepath)
    images = mediafile.images
    if not images or len(images) <= index:
        raise NotFoundError(f"File has no cover art at index {index}: '{filepath}'.")

    im: Image = cast(Image, images[index])
    return BytesIO(im.data)


def get_image_count_from_file(filepath: str) -> int:
    """Get number of images for a file."""
    mediafile = MediaFile(filepath)
    images = mediafile.images
    return len(images) if images else 0


def send_image(img_data: BytesIO, size: tuple[int, int] | None = None) -> Response:
    """Build the image response and retain the existing cache policy."""
    if size:
        img_data = _resize(img_data, size)
    response = Response(img_data.getvalue(), media_type="image/png")
    response.headers["Cache-Control"] = "public, max-age=86400"
    return response


# -------------------------------- Item Routes ------------------------------- #


@artwork_router.get("/item/{item_id:int}/nArtworks")
async def item_art_idx(item_id: int, lib: LibraryDep):
    """Get the number of images for an item."""
    log.debug(f"Item art index query for id:'{item_id}'")
    item = lib.get_item(item_id)
    if not item:
        raise NotFoundError(f"Item with beets_id:'{item_id}' not found in beets db.")
    count = get_image_count_from_file(beets_util.syspath(item.path))
    return JSONResponse({"count": count}, status_code=200)


@artwork_router.get("/item/{item_id:int}/art")
async def item_art(
    item_id: int,
    lib: LibraryDep,
    index: int = Query(0),
    size: str = Query("small"),
):
    log.debug(f"Item art query for id:'{item_id}'")
    idx, dims = parse_art_params(index, size)
    item = lib.get_item(item_id)
    if not item:
        raise NotFoundError(f"Item with beets_id:'{item_id}' not found in beets db.")
    image_data = get_image_data_from_file(beets_util.syspath(item.path), idx)
    return send_image(image_data, dims)


# ------------------------------- Album Routes ------------------------------- #


@artwork_router.get("/album/{album_id:int}/art")
async def album_art(
    request: Request,
    album_id: int,
    lib: LibraryDep,
    index: int = Query(0),
    size: str = Query("small"),
):
    log.debug(f"Album art query for id:'{album_id}'")
    idx, dims = parse_art_params(index, size)
    album = lib.get_album(album_id)
    if not album:
        raise NotFoundError(f"Album with beets_id:'{album_id}' not found in beets db.")

    # Prefer album-level cover art; fall back to embedded art on the first item.
    if album.artpath and idx == 0:
        art_path = beets_util.syspath(album.artpath)
        if not os.path.exists(art_path):
            raise IntegrityError(
                "Album art file "
                f"'{art_path}' does not exist for album beets_id:'{album_id}'."
            )
        return send_image(BytesIO(open(art_path, "rb").read()), dims)

    items = album.items()
    if not items:
        raise IntegrityError(f"Album has no items: '{album_id}'.")

    url = urlsplit(str(request.url_for("item_art", item_id=str(items[0].id)))).path
    url += "?" + urlencode({"index": idx, "size": size})
    return RedirectResponse(url, status_code=302)


# -------------------------------- File Routes ------------------------------- #


@artwork_router.get("/files/{filepath}/nArtworks")
async def file_art_idx(filepath: str):
    # Paths are hex-encoded in URLs so slashes and reserved characters survive.
    filepath = bytes.fromhex(filepath).decode("utf-8")
    count = get_image_count_from_file(filepath)
    return JSONResponse({"count": count}, status_code=200)


@artwork_router.get("/file/{filepath}/art")
async def file_art(
    filepath: str,
    index: int = Query(0),
    size: str = Query("small"),
):
    filepath = bytes.fromhex(filepath).decode("utf-8")
    idx, dims = parse_art_params(index, size)
    return send_image(get_image_data_from_file(filepath, idx), dims)


# ---------------------------------- Utils ----------------------------------- #


def _resize(img_data: BytesIO, size: tuple[int, int]) -> BytesIO:
    """Resize within the requested dimensions without enlarging the image."""
    image = PILImage.open(img_data)
    image.thumbnail(size)
    image_io = BytesIO()
    image.convert("RGB").save(image_io, format="png")
    image_io.seek(0)
    return image_io
