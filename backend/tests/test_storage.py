"""Tests for the local filesystem video storage layer.

Pure filesystem tests — everything happens under pytest's tmp_path, never
the real repo storage/ directory, and no network is involved.
"""
import hashlib
import uuid

import pytest

from app.models.enums import Platform
from app.storage import local_storage


async def _chunks(*parts: bytes):
    for part in parts:
        yield part


def test_build_video_path_is_deterministic_and_scoped(tmp_path):
    video_id = uuid.uuid4()
    path = local_storage.build_video_path(
        storage_root=tmp_path,
        platform=Platform.INSTAGRAM,
        source_external_id="acmehandle",
        video_id=video_id,
        extension=".mp4",
    )
    assert path == tmp_path / "instagram" / "acmehandle" / f"{video_id}.mp4"


def test_build_video_path_differs_per_video(tmp_path):
    path_a = local_storage.build_video_path(
        storage_root=tmp_path,
        platform=Platform.INSTAGRAM,
        source_external_id="acmehandle",
        video_id=uuid.uuid4(),
        extension=".mp4",
    )
    path_b = local_storage.build_video_path(
        storage_root=tmp_path,
        platform=Platform.INSTAGRAM,
        source_external_id="acmehandle",
        video_id=uuid.uuid4(),
        extension=".mp4",
    )
    assert path_a != path_b


async def test_write_stream_writes_bytes_and_creates_parent_dirs(tmp_path):
    dest = tmp_path / "instagram" / "acmehandle" / "vid.mp4"
    checksum, size = await local_storage.write_stream(dest, _chunks(b"hello ", b"world"))

    assert dest.exists()
    assert dest.read_bytes() == b"hello world"
    assert size == len(b"hello world")
    assert checksum == hashlib.sha256(b"hello world").hexdigest()


async def test_write_stream_leaves_no_partial_file_on_failure(tmp_path):
    dest = tmp_path / "instagram" / "acmehandle" / "vid.mp4"

    async def _failing_chunks():
        yield b"partial"
        raise RuntimeError("stream broke")

    with pytest.raises(RuntimeError):
        await local_storage.write_stream(dest, _failing_chunks())

    assert not dest.exists()
    assert list(dest.parent.glob("*.part")) == []
