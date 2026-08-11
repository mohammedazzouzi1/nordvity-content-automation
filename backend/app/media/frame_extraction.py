"""Extracts still frames from a locally-stored video file via ffmpeg/ffprobe.

Pure subprocess/filesystem layer, no AI/network code -- mirrors
app/storage/local_storage.py's role for the download pipeline. Real frames
(not a caption-only guess) are what let ai_filter_service honestly evaluate
"quality"/"brand suitability", which cannot be judged from text alone.

Requires the `ffmpeg` and `ffprobe` binaries. Not a Python dependency
(nothing in requirements.txt provides them) -- installed as a system
package in the Docker image (see backend/Dockerfile) and must be installed
separately for host-based (Option B) local dev.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

FFMPEG_TIMEOUT_SECONDS = 30.0
FFPROBE_TIMEOUT_SECONDS = 15.0


class FrameExtractionError(Exception):
    """Raised when frames cannot be extracted from a video file."""


def _resolve_binary(explicit: str | None, name: str) -> str:
    # `shutil.which` also validates an explicit absolute/relative path (not
    # just a bare command name search on PATH) -- it returns None if the
    # given path doesn't exist or isn't executable, so a bogus
    # FFMPEG_BINARY_PATH/FFPROBE_BINARY_PATH override is caught here rather
    # than surfacing as a raw, unmapped OSError from subprocess.run later.
    binary = shutil.which(explicit or name)
    if not binary:
        raise FrameExtractionError(
            f"'{name}' binary not found ({'at ' + explicit if explicit else 'on PATH'}). "
            f"Install ffmpeg, or set {name.upper()}_BINARY_PATH to its location."
        )
    return binary


def _probe_duration_seconds(video_path: Path, *, ffprobe_binary: str | None) -> float:
    binary = _resolve_binary(ffprobe_binary, "ffprobe")
    try:
        result = subprocess.run(
            [
                binary,
                "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            timeout=FFPROBE_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise FrameExtractionError("ffprobe timed out reading video duration.") from exc

    if result.returncode != 0 or not result.stdout.strip():
        raise FrameExtractionError(
            f"ffprobe could not read video duration: {result.stderr.strip() or 'no output'}"
        )
    try:
        return float(result.stdout.strip())
    except ValueError as exc:
        raise FrameExtractionError(
            f"ffprobe returned a non-numeric duration: {result.stdout.strip()!r}"
        ) from exc


def extract_frames(
    video_path: str | Path,
    *,
    count: int = 3,
    ffmpeg_binary: str | None = None,
    ffprobe_binary: str | None = None,
) -> list[bytes]:
    """Extracts `count` JPEG frames, evenly spaced through the video
    (skipping the very first/last instants, which are disproportionately
    often black/transition frames on real social video content).

    Raises FrameExtractionError on any failure (missing binaries, missing
    file, corrupt/zero-duration video, a frame ffmpeg couldn't produce) --
    the caller (ai_filter_service.execute_ai_filter) is expected to map
    this into a FAILED job/AI_FAILED video status, the same way
    download_service maps ProviderError.
    """
    path = Path(video_path)
    if not path.exists():
        raise FrameExtractionError(f"Video file not found: {path}")

    ffmpeg = _resolve_binary(ffmpeg_binary, "ffmpeg")
    duration = _probe_duration_seconds(path, ffprobe_binary=ffprobe_binary)
    if duration <= 0:
        raise FrameExtractionError(f"Video has no usable duration ({duration}s).")

    # Evenly spaced within the middle 80% of the video, e.g. for count=3:
    # 10%, 50%, 90%.
    fractions = [(i + 1) / (count + 1) for i in range(count)]
    timestamps = [duration * f for f in fractions]

    frames: list[bytes] = []
    with tempfile.TemporaryDirectory(prefix="nordvity-frames-") as tmp_dir:
        for index, timestamp in enumerate(timestamps):
            out_path = Path(tmp_dir) / f"frame_{index}.jpg"
            try:
                result = subprocess.run(
                    [
                        ffmpeg,
                        "-ss", f"{timestamp:.3f}",
                        "-i", str(path),
                        "-frames:v", "1",
                        "-q:v", "2",
                        "-y",
                        str(out_path),
                    ],
                    capture_output=True,
                    timeout=FFMPEG_TIMEOUT_SECONDS,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise FrameExtractionError(
                    f"ffmpeg timed out extracting frame at {timestamp:.1f}s."
                ) from exc

            if result.returncode != 0 or not out_path.exists() or out_path.stat().st_size == 0:
                stderr = result.stderr.decode("utf-8", errors="replace").strip()
                raise FrameExtractionError(
                    f"ffmpeg could not extract a frame at {timestamp:.1f}s: {stderr or 'no output produced'}"
                )
            frames.append(out_path.read_bytes())

    return frames
