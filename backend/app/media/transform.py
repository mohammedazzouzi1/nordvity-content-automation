"""Normalizes a locally-stored video file into a publication-ready output
via ffmpeg.

Pure subprocess/filesystem layer, no DB/business logic -- mirrors
app/media/frame_extraction.py's role for the AI-filter stage. Deliberately
minimal and deterministic (same input always produces the same output):
transcodes to H.264/AAC in an MP4 container (the closest thing to a
universally-accepted "safe" format/codec for republishing) and caps
resolution at a configurable maximum, preserving aspect ratio and never
upscaling. Does NOT crop/pad to a specific aspect ratio -- which platform
a given ratio (9:16, 1:1, 16:9, ...) targets is a per-platform publishing
decision this module has no basis to guess, and is left to a future
publishing-specific step once a real platform integration exists.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

DEFAULT_TIMEOUT_SECONDS = 600.0


class TransformError(Exception):
    """Raised when a video cannot be transformed."""


def _resolve_binary(explicit: str | None, name: str) -> str:
    # Same reasoning as frame_extraction._resolve_binary: shutil.which
    # validates an explicit path too, not just a bare command name.
    binary = shutil.which(explicit or name)
    if not binary:
        raise TransformError(
            f"'{name}' binary not found ({'at ' + explicit if explicit else 'on PATH'}). "
            f"Install ffmpeg, or set {name.upper()}_BINARY_PATH to its location."
        )
    return binary


def transform_video(
    input_path: str | Path,
    output_path: str | Path,
    *,
    max_width: int,
    max_height: int,
    crf: int,
    ffmpeg_binary: str | None = None,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
) -> None:
    """Writes a normalized copy of `input_path` to `output_path`.

    `output_path`'s parent directory is created if needed. The original
    file at `input_path` is only ever read, never modified or deleted --
    the caller (transform_service.py) is responsible for keeping both
    paths around afterward.

    Raises TransformError on any failure (missing binary, missing input
    file, ffmpeg exiting non-zero, or exceeding `timeout_seconds`).
    """
    source = Path(input_path)
    if not source.is_file():
        raise TransformError(f"Video file not found: {source}")

    ffmpeg = _resolve_binary(ffmpeg_binary, "ffmpeg")
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_dest = dest.with_suffix(dest.suffix + ".part")

    # scale filter: shrink to fit within max_width x max_height, preserve
    # aspect ratio, never upscale (a source already smaller than the cap
    # is left alone) -- "-2" keeps the shrunk dimension divisible by 2,
    # which H.264 requires.
    scale_filter = (
        f"scale='if(gt(iw,{max_width}),{max_width},iw)':"
        f"'if(gt(ih,{max_height}),{max_height},ih)':force_original_aspect_ratio=decrease,"
        "scale=trunc(iw/2)*2:trunc(ih/2)*2"
    )

    try:
        result = subprocess.run(
            [
                ffmpeg,
                "-i", str(source),
                "-vf", scale_filter,
                "-c:v", "libx264",
                "-preset", "medium",
                "-crf", str(crf),
                "-c:a", "aac",
                "-b:a", "128k",
                "-movflags", "+faststart",
                # Explicit muxer: the temp destination's ".part" suffix
                # (appended so a crash never leaves a real .mp4-looking
                # partial file at `dest`) means ffmpeg can't infer the
                # container format from the filename extension alone.
                "-f", "mp4",
                "-y",
                str(tmp_dest),
            ],
            capture_output=True,
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        tmp_dest.unlink(missing_ok=True)
        raise TransformError(
            f"ffmpeg timed out transforming the video after {timeout_seconds:.0f}s."
        ) from exc

    if result.returncode != 0 or not tmp_dest.exists() or tmp_dest.stat().st_size == 0:
        tmp_dest.unlink(missing_ok=True)
        stderr = result.stderr.decode("utf-8", errors="replace").strip()
        raise TransformError(f"ffmpeg could not transform the video: {stderr or 'no output produced'}")

    # Atomic rename into place, same as local_storage.write_stream -- a
    # crash mid-transform never leaves a partial file at `dest`.
    tmp_dest.replace(dest)
