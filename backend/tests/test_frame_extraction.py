"""Tests for app/media/frame_extraction.py.

Uses ffmpeg itself (via its `lavfi` synthetic source) to generate a tiny
real test video under tmp_path -- no fixture binary checked into the repo,
no network access. Skipped if ffmpeg/ffprobe aren't on PATH (or pointed to
via FFMPEG_BINARY_PATH/FFPROBE_BINARY_PATH), since this is a real system
dependency the host running tests may not have installed -- same posture
as this codebase's `integration` marker for tests needing an unavailable
external resource, just via skip instead of an opt-in marker, since ffmpeg
is a normal (not credentialed) dependency that CI/Docker always have.
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from app.media.frame_extraction import FrameExtractionError, extract_frames

FFMPEG = os.environ.get("FFMPEG_BINARY_PATH") or shutil.which("ffmpeg")
FFPROBE = os.environ.get("FFPROBE_BINARY_PATH") or shutil.which("ffprobe")

pytestmark = pytest.mark.skipif(
    not FFMPEG or not FFPROBE, reason="ffmpeg/ffprobe not available on this host"
)


def _make_test_video(tmp_path: Path, *, duration: float = 3.0) -> Path:
    video_path = tmp_path / "synthetic.mp4"
    subprocess.run(
        [
            FFMPEG,
            "-f", "lavfi",
            "-i", f"testsrc=duration={duration}:size=64x64:rate=10",
            "-pix_fmt", "yuv420p",
            "-y",
            str(video_path),
        ],
        capture_output=True,
        check=True,
        timeout=30,
    )
    return video_path


def test_extract_frames_returns_requested_count_of_valid_jpegs(tmp_path):
    video_path = _make_test_video(tmp_path)

    frames = extract_frames(video_path, count=3, ffmpeg_binary=FFMPEG, ffprobe_binary=FFPROBE)

    assert len(frames) == 3
    for frame in frames:
        assert isinstance(frame, bytes)
        assert len(frame) > 0
        assert frame[:2] == b"\xff\xd8"  # JPEG magic bytes


def test_extract_frames_missing_file_raises(tmp_path):
    with pytest.raises(FrameExtractionError, match="not found"):
        extract_frames(tmp_path / "does-not-exist.mp4", ffmpeg_binary=FFMPEG, ffprobe_binary=FFPROBE)


def test_extract_frames_unreadable_video_raises(tmp_path):
    bogus = tmp_path / "not-a-video.mp4"
    bogus.write_bytes(b"this is not a video file")

    with pytest.raises(FrameExtractionError):
        extract_frames(bogus, ffmpeg_binary=FFMPEG, ffprobe_binary=FFPROBE)


def test_extract_frames_unknown_binary_raises_configuration_style_error(tmp_path):
    video_path = _make_test_video(tmp_path)

    with pytest.raises(FrameExtractionError, match="not found"):
        extract_frames(
            video_path, ffmpeg_binary="/definitely/not/a/real/ffmpeg", ffprobe_binary=FFPROBE
        )
