"""Local filesystem storage for downloaded video files.

Pure filesystem I/O — no network code and no knowledge of any social
platform lives here. `download_service.py` owns fetching bytes from a
resolved CDN URL; this module only knows how to lay them out on disk and
verify what was written.
"""
from __future__ import annotations

import hashlib
import os
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

from app.models.enums import Platform


def build_video_path(
    *,
    storage_root: str | Path,
    platform: Platform,
    source_external_id: str,
    video_id: uuid.UUID,
    extension: str,
) -> Path:
    """Deterministic, collision-free destination path for a video file.

    Layout: {storage_root}/{platform}/{source_external_id}/{video_id}{extension}
    — one file per Video row, so re-downloads always target the same path.
    """
    return (
        Path(storage_root)
        / platform.value
        / source_external_id
        / f"{video_id}{extension}"
    )


def build_transformed_path(original_path: str | Path) -> Path:
    """Destination for a video's transformed output -- alongside the
    original download, never overwriting it. Always `.mp4` regardless of
    the original's extension, since transform_video always outputs an
    H.264/AAC MP4 container."""
    original = Path(original_path)
    return original.with_name(f"{original.stem}_transformed.mp4")


def hash_file(path: str | Path) -> tuple[str, int]:
    """Returns (sha256_hex, size_bytes) for an already-written file --
    used after transform_video writes its output directly (unlike
    write_stream, which hashes while streaming)."""
    digest = hashlib.sha256()
    size = 0
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


async def write_stream(
    dest_path: Path, chunks: AsyncIterator[bytes]
) -> tuple[str, int]:
    """Streams `chunks` to `dest_path`, returning (sha256_hex, size_bytes).

    Writes to a sibling temp file first and renames into place atomically,
    so a crash or failure mid-stream never leaves a partial file at
    `dest_path`.
    """
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_name(f"{dest_path.name}.{uuid.uuid4().hex}.part")

    digest = hashlib.sha256()
    size = 0
    try:
        with open(tmp_path, "wb") as fh:
            async for chunk in chunks:
                digest.update(chunk)
                size += len(chunk)
                fh.write(chunk)
        os.replace(tmp_path, dest_path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise

    return digest.hexdigest(), size
