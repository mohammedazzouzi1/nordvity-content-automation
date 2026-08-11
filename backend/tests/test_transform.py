"""Tests for app/media/transform.py.

Same posture as test_frame_extraction.py: uses ffmpeg's own `lavfi`
synthetic source to generate a tiny real test video under tmp_path, and is
skipped (not faked) if ffmpeg isn't available on this host.
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from app.media.transform import TransformError, transform_video

FFMPEG = os.environ.get("FFMPEG_BINARY_PATH") or shutil.which("ffmpeg")
FFPROBE = os.environ.get("FFPROBE_BINARY_PATH") or shutil.which("ffprobe")

pytestmark = pytest.mark.skipif(
    not FFMPEG or not FFPROBE, reason="ffmpeg/ffprobe not available on this host"
)


def _make_test_video(tmp_path: Path, *, size: str = "3840x2160", duration: float = 1.0) -> Path:
    video_path = tmp_path / "source.mp4"
    subprocess.run(
        [
            FFMPEG,
            "-f", "lavfi",
            "-i", f"testsrc=duration={duration}:size={size}:rate=10",
            "-pix_fmt", "yuv420p",
            "-y",
            str(video_path),
        ],
        capture_output=True,
        check=True,
        timeout=30,
    )
    return video_path


def _probe_dimensions(video_path: Path) -> tuple[int, int]:
    result = subprocess.run(
        [
            FFPROBE,
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height",
            "-of", "csv=s=x:p=0",
            str(video_path),
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    width, height = result.stdout.strip().split("x")
    return int(width), int(height)


def test_transform_video_downscales_oversized_source(tmp_path):
    source = _make_test_video(tmp_path, size="3840x2160")
    output = tmp_path / "out.mp4"

    transform_video(
        source, output, max_width=1920, max_height=1080, crf=28, ffmpeg_binary=FFMPEG
    )

    assert output.exists()
    assert output.stat().st_size > 0
    width, height = _probe_dimensions(output)
    assert width <= 1920
    assert height <= 1080


def test_transform_video_never_upscales_smaller_source(tmp_path):
    source = _make_test_video(tmp_path, size="320x240")
    output = tmp_path / "out.mp4"

    transform_video(
        source, output, max_width=1920, max_height=1080, crf=28, ffmpeg_binary=FFMPEG
    )

    width, height = _probe_dimensions(output)
    assert width == 320
    assert height == 240


def test_transform_video_preserves_original_file(tmp_path):
    source = _make_test_video(tmp_path)
    original_bytes = source.read_bytes()
    output = tmp_path / "out.mp4"

    transform_video(source, output, max_width=1920, max_height=1080, crf=28, ffmpeg_binary=FFMPEG)

    assert source.read_bytes() == original_bytes


def test_transform_video_missing_source_raises(tmp_path):
    with pytest.raises(TransformError, match="not found"):
        transform_video(
            tmp_path / "missing.mp4",
            tmp_path / "out.mp4",
            max_width=1920,
            max_height=1080,
            crf=28,
            ffmpeg_binary=FFMPEG,
        )


def test_transform_video_corrupt_source_raises_and_leaves_no_partial_output(tmp_path):
    bogus = tmp_path / "bogus.mp4"
    bogus.write_bytes(b"not a real video file")
    output = tmp_path / "out.mp4"

    with pytest.raises(TransformError):
        transform_video(bogus, output, max_width=1920, max_height=1080, crf=28, ffmpeg_binary=FFMPEG)

    assert not output.exists()


def test_transform_video_unknown_binary_raises_and_leaves_no_output(tmp_path):
    source = _make_test_video(tmp_path)
    output = tmp_path / "out.mp4"

    with pytest.raises(TransformError, match="not found"):
        transform_video(
            source, output, max_width=1920, max_height=1080, crf=28,
            ffmpeg_binary="/definitely/not/a/real/ffmpeg",
        )
    assert not output.exists()
