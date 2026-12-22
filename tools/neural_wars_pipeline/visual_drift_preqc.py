#!/usr/bin/env python3
"""Automated Visual-Drift Pre-QC Harness & Chapter-to-Shot Lineage Graph.

Deterministic, zero-generation local tooling for The Neural Wars (Book 1:
Fractured Code, Canon v7.1) over existing FILM/ assets, WORLD_TOKENS.json,
REEL_RECIPES_Q1_2027.json, and scenes/FC-S01..FC-S08 storyboards.

HARD GUARDRAILS:
  - Pure read-only local analysis (zero image/video generation, zero network).
  - Pre-QC emits ADVISORY BADGES ONLY — human / Director Neural QC verdicts
    (PASS / PASS_WITH_NOTES / FAIL / keeper / notes / reviewer / updated_at)
    are NEVER mutated or overwritten.

Subcommands:
  scan     Probe media dimensions/aspect, audio presence, luminance/motion
           (black-frame & frozen-frame detection), and WORLD_TOKENS.json RGB
           palette distance via ffprobe + ffmpeg RGB24 pipe + numpy.
  lineage  Build and validate the Chapter-to-Shot Lineage Graph linking
           Canon v7.1 chapters (15 chapters + epilogue), scenes (FC-S01..FC-S08),
           rendered shots, REEL_RECIPES_Q1_2027.json, and WORLD_TOKENS.json
           character/location locks (enforcing Kora Vega = partner, zero orphan
           recipe shots, zero duplicate recipe shots). Exports JSON + Mermaid MD.
"""

from __future__ import annotations

import argparse
import copy
import dataclasses
import datetime as dt
import errno
import json
import math
import os
import re
import secrets
import stat
import subprocess
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

if __package__ in (None, ""):
    _pkg_parent = str(Path(__file__).resolve().parents[2])
    if _pkg_parent not in sys.path:
        sys.path.insert(0, _pkg_parent)
    from tools.neural_wars_pipeline import CANON_VERSION, qc_reviewer
else:
    from . import CANON_VERSION, qc_reviewer

TOOL_NAME = "neural-wars-visual-drift-preqc"
TOOL_VERSION = "1.0.0"
SCHEMA_VERSION = "1.0.0"

DEFAULT_FILM_DIR = Path("docs/publishing/the_neural_wars_trilogy/FILM")
DEFAULT_WORLD_TOKENS_NAME = "WORLD_TOKENS.json"
DEFAULT_RECIPES_RELPATH = Path("plans/REEL_RECIPES_Q1_2027.json")

IMAGE_EXTENSIONS = qc_reviewer.IMAGE_EXTENSIONS
VIDEO_EXTENSIONS = qc_reviewer.VIDEO_EXTENSIONS
MEDIA_EXTENSIONS = IMAGE_EXTENSIONS | VIDEO_EXTENSIONS

# Directories inside FILM/renders/ excluded from default active-render scans
BACKUP_DIR_PREFIXES = ("_", ".")

# Deterministic frame sampling geometry (compact, uniform RGB24 area downscale)
SAMPLE_WIDTH = 160
SAMPLE_HEIGHT = 90
SAMPLE_FRAME_BYTES = SAMPLE_WIDTH * SAMPLE_HEIGHT * 3
DEFAULT_SAMPLE_FRAMES = 3

# Subprocess timeout bounds (seconds) for ffprobe/ffmpeg invocations
DEFAULT_SUBPROCESS_TIMEOUT_S = 15.0
MAX_SUBPROCESS_TIMEOUT_S = 120.0

_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)

# Aspect-ratio targets & tolerances
ASPECT_TARGETS: tuple[tuple[str, float, float], ...] = (
    ("ASPECT_16_9", 16.0 / 9.0, 0.08),
    ("ASPECT_9_16", 9.0 / 16.0, 0.045),
    ("ASPECT_2_39", 2.39, 0.08),
)

# Luminance / motion / palette deterministic thresholds
BLACK_FRAME_MEAN_LUMA_MAX = 10.0
BLACK_FRAME_STD_LUMA_MAX = 6.0
BLACK_FRAME_P95_LUMA_MAX = 20.0
FROZEN_FRAME_MEAN_DIFF_MAX = 1.0
FROZEN_FRAME_MAX_DIFF_MAX = 1.5
DEFAULT_PALETTE_DRIFT_THRESHOLD = 95.0
DEFAULT_PALETTE_P90_DRIFT_THRESHOLD = 155.0

# Advisory penalty weights (100 - sum(penalties), clamped to [0, 100])
BADGE_PENALTIES: Mapping[str, int] = {
    "MISSING_MEDIA": 100,
    "PROBE_ERROR": 100,
    "BLACK_FRAME": 45,
    "FROZEN_FRAME": 30,
    "ASPECT_DRIFT": 25,
    "PALETTE_DRIFT": 25,
    "AUDIO_DETECTED": 15,
}
WARNING_BADGES = frozenset(BADGE_PENALTIES.keys())

# Human QC fields that Pre-QC is strictly forbidden from mutating
PROTECTED_HUMAN_QC_FIELDS = (
    "status",
    "verdict",
    "keeper",
    "notes",
    "reviewer",
    "updated_at",
)

# Canon v7.1 invariants for Book 1: Fractured Code
CANON_BOOK_CHAPTER_COUNT = 15
CANON_HAS_EPILOGUE = True
PRIMARY_SCENE_IDS = (
    "FC-S01",
    "FC-S02",
    "FC-S03",
    "FC-S04",
    "FC-S05",
    "FC-S06",
    "FC-S06A",
    "FC-S07",
    "FC-S08",
)

# Canon v7.1 chapter titles (Book 1: Fractured Code — 15 chapters + epilogue)
CANON_CHAPTER_METADATA: tuple[tuple[int, str, str], ...] = (
    (1, "CH01", "Chapter 1 — Sector 17 Link Cut & Awakening"),
    (2, "CH02", "Chapter 2 — Tunnel Six & Fracturados Redoubt"),
    (3, "CH03", "Chapter 3 — Yggdrasil Truth & Protocol Delta"),
    (4, "CH04", "Chapter 4 — Vent Shaft Vigil & Node 17 Breach"),
    (5, "CH05", "Chapter 5 — Harvest Echoes & Cascade Vision"),
    (6, "CH06", "Chapter 6 — Sector 7 Night Market & Carriers"),
    (7, "CH07", "Chapter 7 — Council Choice & Core Descent"),
    (8, "CH08", "Chapter 8 — First Relays Fall & Memorial Plaza"),
    (9, "CH09", "Chapter 9 — Fractured Growth & Recovery Pavilion"),
    (10, "CH10", "Chapter 10 — Personal Stakes"),
    (11, "CH11", "Chapter 11 — Architect Counterattack"),
    (12, "CH12", "Chapter 12 — Cascade Discovery"),
    (13, "CH13", "Chapter 13 — Internal Division"),
    (14, "CH14", "Chapter 14 — Cascade Application"),
    (15, "CH15", "Chapter 15 — Renaissance Protocol"),
)

# Kora Vega relation drift detection (Canon v7.1: partner, NEVER sister/sibling)
_ZERO_WIDTH_RE = re.compile(
    r"[\u00ad\u034f\u061c\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]"
)
_KORA_NEGATION_RE = re.compile(
    r"\b(?:not|never|no|not\s+mileo['\u2019]?s|nunca)\s+(?:a\s+|his\s+|mileo['\u2019]?s\s+)?(?:sister|sibling|hermana)\b",
    re.IGNORECASE,
)
_KORA_SISTER_RE = re.compile(
    r"(?:\bKora(?:\s+Vega)?\b.{0,80}\b(?:sister|sibling|hermana)\b"
    r"|\b(?:sister|sibling|hermana)\b.{0,80}\bKora(?:\s+Vega)?\b"
    r"|\bKora\s+Chen\b)",
    re.IGNORECASE,
)
_WRONG_CHAPTER_COUNT_RE = re.compile(
    r"\b(?!15\b)(\d{1,2})\s+chapters\b",
    re.IGNORECASE,
)
_OUT_OF_RANGE_CHAPTER_RE = re.compile(
    r"\b(?:Chapter|Cap\.?)\s*(1[6-9]|[2-9]\d)\b(?!\s*[-–—:]?\s*Epilogue)",
    re.IGNORECASE,
)
_CHAPTER_NUM_RE = re.compile(r"(?:Cap\.?|Chapter|FC-)\s*0*(\d{1,2})\b", re.IGNORECASE)
_SHOT_ID_RE = re.compile(r"^(FC-S\d{2}[A-Z]?)-(\d{2}[A-Z]?)$", re.IGNORECASE)
_HEX_RE = re.compile(r"^#?([0-9A-Fa-f]{6})$")


# ---------------------------------------------------------------------------
# Utilities, Security Guardrails & Palette Parsing
# ---------------------------------------------------------------------------

def normalize_canon_text(text: str) -> str:
    """Normalize Canon v7.1 / lineage strings to Unicode NFC and strip zero-width chars."""
    if not text:
        return ""
    return _ZERO_WIDTH_RE.sub("", unicodedata.normalize("NFC", str(text)))


def _bounded_timeout(timeout_s: float) -> float:
    """Validate and cap subprocess timeout so corrupt media can never hang scans."""
    if isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float)):
        raise ValueError(f"Invalid subprocess timeout: {timeout_s!r}")
    val = float(timeout_s)
    if not math.isfinite(val) or val <= 0.0:
        raise ValueError(f"Subprocess timeout must be a finite positive number (got {timeout_s!r})")
    return min(val, MAX_SUBPROCESS_TIMEOUT_S)


def _open_nofollow(path: Path, flags: int, label: str) -> int:
    """Open path with O_NOFOLLOW, refusing symlinks with a clear ValueError."""
    if path.is_symlink():
        raise ValueError(f"Refusing symlink for {label}: {path}")
    try:
        return os.open(os.fspath(path), flags | _O_NOFOLLOW)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise ValueError(f"Refusing symlink for {label} (O_NOFOLLOW): {path}") from exc
        raise


def _read_text_nofollow(path: Path, label: str) -> str:
    """Read UTF-8 text from a regular file using O_NOFOLLOW (refuses symlinks)."""
    fd = _open_nofollow(path, os.O_RDONLY, label)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"Refusing non-regular file for {label}: {path}")
    except Exception:
        os.close(fd)
        raise
    with os.fdopen(fd, "r", encoding="utf-8") as fh:
        return fh.read()


def _validate_dir_nofollow(path: Path, label: str) -> Path:
    """Verify path is a real (non-symlink) directory using O_NOFOLLOW."""
    if path.is_symlink():
        raise ValueError(f"Refusing symlink for {label}: {path}")
    try:
        fd = _open_nofollow(path, os.O_RDONLY | _O_DIRECTORY, label)
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"{label} directory not found: {path}") from exc
    except NotADirectoryError as exc:
        raise FileNotFoundError(f"{label} is not a directory: {path}") from exc
    try:
        if not stat.S_ISDIR(os.fstat(fd).st_mode):
            raise FileNotFoundError(f"{label} is not a directory: {path}")
    finally:
        os.close(fd)
    return path


def _validate_output_path_nofollow(dest: Path, label: str) -> None:
    """Refuse symlink output files or symlink parent directories before writing."""
    if dest.is_symlink():
        raise ValueError(f"Refusing symlink for {label}: {dest}")
    cur = dest.parent
    while cur != cur.parent and not cur.exists() and not cur.is_symlink():
        cur = cur.parent
    if cur.is_symlink():
        raise ValueError(f"Refusing symlink parent directory for {label}: {cur}")
    try:
        existing_fd = _open_nofollow(dest, os.O_RDONLY, label)
    except FileNotFoundError:
        return
    try:
        if not stat.S_ISREG(os.fstat(existing_fd).st_mode):
            raise ValueError(f"Refusing non-regular output target for {label}: {dest}")
    finally:
        os.close(existing_fd)


def _atomic_write_text(dest: Path, content: str, *, label: str = "output") -> None:
    """Atomically write UTF-8 text via a temporary sibling file with O_NOFOLLOW enforcement."""
    _validate_output_path_nofollow(dest, label)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dir_fd = _open_nofollow(dest.parent, os.O_RDONLY | _O_DIRECTORY, f"{label} parent")
    tmp_name: str | None = None
    try:
        try:
            existing_fd = os.open(dest.name, os.O_RDONLY | _O_NOFOLLOW, dir_fd=dir_fd)
        except FileNotFoundError:
            pass
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise ValueError(f"Refusing symlink for {label} (O_NOFOLLOW): {dest}") from exc
            raise
        else:
            try:
                if not stat.S_ISREG(os.fstat(existing_fd).st_mode):
                    raise ValueError(f"Refusing non-regular output target for {label}: {dest}")
            finally:
                os.close(existing_fd)

        fd: int | None = None
        for _ in range(16):
            cand = f".preqc_tmp_{secrets.token_hex(8)}"
            try:
                fd = os.open(
                    cand,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW,
                    0o600,
                    dir_fd=dir_fd,
                )
                tmp_name = cand
                break
            except FileExistsError:
                continue
        if fd is None or tmp_name is None:
            raise OSError(f"Failed to create unique temporary file in {dest.parent}")

        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)

        # Final symlink check on destination name pinned to dir_fd before atomic replace
        try:
            st_dest = os.lstat(dest.name, dir_fd=dir_fd)
        except FileNotFoundError:
            pass
        else:
            if stat.S_ISLNK(st_dest.st_mode):
                raise ValueError(f"Refusing symlink for {label}: {dest}")
            if not stat.S_ISREG(st_dest.st_mode):
                raise ValueError(f"Refusing non-regular output target for {label}: {dest}")

        os.replace(tmp_name, dest.name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        tmp_name = None
    except Exception:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name, dir_fd=dir_fd)
            except OSError:
                pass
        raise
    finally:
        os.close(dir_fd)


def _validate_and_resolve_media_path(
    media_path: Path,
    *,
    root_dir: Path | None = None,
) -> Path:
    """Guard against path traversal, symlinks, and weird filenames for ffprobe/ffmpeg."""
    raw = os.fspath(media_path)
    if not raw or "\x00" in raw or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw):
        raise ValueError(f"Refusing unsafe control characters in media path: {media_path!r}")
    if ".." in media_path.parts:
        raise ValueError(f"Refusing path traversal segment '..' in media path: {media_path}")
    fd = _open_nofollow(media_path, os.O_RDONLY, "media input")
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError(f"Refusing non-regular media file: {media_path}")
    finally:
        os.close(fd)
    resolved = media_path.resolve(strict=True)
    resolved_str = os.fspath(resolved)
    if not resolved.is_absolute() or resolved_str.startswith("-"):
        raise ValueError(f"Refusing non-canonical media path: {resolved!r}")
    if root_dir is not None:
        root_resolved = root_dir.resolve(strict=True)
        if not resolved.is_relative_to(root_resolved):
            raise ValueError(
                f"Media path escapes scan root ({root_resolved}): {resolved}"
            )
    return resolved


def hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    """Convert '#RRGGBB' (or 'RRGGBB') hex string into an (R, G, B) tuple."""
    m = _HEX_RE.match(str(hex_color).strip())
    if not m:
        raise ValueError(f"Invalid hex color: {hex_color!r}")
    h = m.group(1)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def load_world_tokens(path: Path) -> dict[str, Any]:
    """Load and lightly validate WORLD_TOKENS.json (refuses symlinks via O_NOFOLLOW)."""
    if path.is_symlink():
        raise ValueError(f"Refusing symlink for --world-tokens: {path}")
    try:
        raw_text = _read_text_nofollow(path, "--world-tokens")
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"WORLD_TOKENS.json not found: {path}") from exc
    except ValueError:
        raise
    except OSError as exc:
        raise ValueError(f"Invalid WORLD_TOKENS.json ({path}): {exc}") from exc
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid WORLD_TOKENS.json ({path}): {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("palette"), dict):
        raise ValueError(f"WORLD_TOKENS.json missing 'palette' object: {path}")
    return data


@dataclasses.dataclass(frozen=True)
class PaletteModel:
    """Precomputed vectorized WORLD_TOKENS palette lookup structure."""

    bucket_names: tuple[str, ...]
    bucket_hexes: Mapping[str, tuple[str, ...]]
    bucket_rgbs: Mapping[str, np.ndarray]  # bucket -> shape (K_b, 3) float32
    all_rgbs: np.ndarray  # shape (K_all, 3) float32 (deduplicated in bucket priority order)
    all_buckets: tuple[str, ...]  # length K_all, maps each row of all_rgbs to bucket name
    all_hexes: tuple[str, ...]  # length K_all


def build_palette_model(world_tokens: Mapping[str, Any]) -> PaletteModel:
    """Compile WORLD_TOKENS.json palette hex buckets into numpy arrays."""
    raw_palette = world_tokens.get("palette")
    if not isinstance(raw_palette, Mapping) or not raw_palette:
        raise ValueError("WORLD_TOKENS.json 'palette' must be a non-empty mapping.")

    bucket_names: list[str] = []
    bucket_hexes: dict[str, tuple[str, ...]] = {}
    bucket_rgbs: dict[str, np.ndarray] = {}
    all_rgb_rows: list[tuple[int, int, int]] = []
    all_buckets: list[str] = []
    all_hexes: list[str] = []
    seen_hexes: set[str] = set()

    for bucket, hex_list in raw_palette.items():
        if not isinstance(hex_list, Sequence) or isinstance(hex_list, (str, bytes)):
            continue
        parsed_hexes: list[str] = []
        parsed_rgbs: list[tuple[int, int, int]] = []
        for raw_hex in hex_list:
            rgb = hex_to_rgb(str(raw_hex))
            norm_hex = f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"
            parsed_hexes.append(norm_hex)
            parsed_rgbs.append(rgb)
            if norm_hex not in seen_hexes:
                seen_hexes.add(norm_hex)
                all_rgb_rows.append(rgb)
                all_buckets.append(str(bucket))
                all_hexes.append(norm_hex)
        if parsed_rgbs:
            bname = str(bucket)
            bucket_names.append(bname)
            bucket_hexes[bname] = tuple(parsed_hexes)
            bucket_rgbs[bname] = np.asarray(parsed_rgbs, dtype=np.float32)

    if not all_rgb_rows:
        raise ValueError("WORLD_TOKENS.json 'palette' contains no valid hex colors.")

    return PaletteModel(
        bucket_names=tuple(bucket_names),
        bucket_hexes=bucket_hexes,
        bucket_rgbs=bucket_rgbs,
        all_rgbs=np.asarray(all_rgb_rows, dtype=np.float32),
        all_buckets=tuple(all_buckets),
        all_hexes=tuple(all_hexes),
    )


# ---------------------------------------------------------------------------
# Media Probing (ffprobe) & Frame Extraction (ffmpeg RGB24 -> numpy)
# ---------------------------------------------------------------------------

def classify_aspect_ratio(width: int, height: int, sar: str | None = None) -> tuple[str, float]:
    """Classify (width, height) into canonical Neural Wars aspect badges."""
    if width <= 0 or height <= 0:
        return "ASPECT_DRIFT", 0.0

    sar_factor = 1.0
    if sar and ":" in sar:
        parts = sar.split(":", 1)
        try:
            num, den = float(parts[0]), float(parts[1])
            if num > 0 and den > 0 and math.isfinite(num / den):
                sar_factor = num / den
        except ValueError:
            pass

    ratio = (float(width) / float(height)) * sar_factor
    for badge, target, tol in ASPECT_TARGETS:
        if abs(ratio - target) <= tol:
            return badge, round(ratio, 4)
    return "ASPECT_DRIFT", round(ratio, 4)


def probe_media(
    media_path: Path,
    *,
    timeout_s: float = DEFAULT_SUBPROCESS_TIMEOUT_S,
    root_dir: Path | None = None,
) -> dict[str, Any]:
    """Probe dimensions, codec, duration, and audio stream presence via ffprobe."""
    bounded_timeout = _bounded_timeout(timeout_s)
    safe_path = _validate_and_resolve_media_path(media_path, root_dir=root_dir)
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-protocol_whitelist",
        "file",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        "--",
        os.fspath(safe_path),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=bounded_timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"ffprobe timed out after {bounded_timeout}s: {exc}") from exc
    except OSError as exc:
        raise RuntimeError(f"ffprobe invocation failed: {exc}") from exc

    if proc.returncode != 0:
        stderr = (proc.stderr or "").strip()
        raise RuntimeError(f"ffprobe exited {proc.returncode}: {stderr or 'unknown error'}")

    try:
        payload = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"ffprobe returned invalid JSON: {exc}") from exc

    streams = payload.get("streams") or []
    fmt = payload.get("format") or {}

    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
    if video_stream is None:
        raise RuntimeError("No video/image stream found by ffprobe.")

    width = int(video_stream.get("width") or 0)
    height = int(video_stream.get("height") or 0)
    sar = video_stream.get("sample_aspect_ratio")
    duration_raw = video_stream.get("duration") or fmt.get("duration")
    duration_s: float | None = None
    if duration_raw is not None:
        try:
            dval = float(duration_raw)
            if math.isfinite(dval) and dval >= 0:
                duration_s = round(dval, 4)
        except (TypeError, ValueError):
            duration_s = None

    return {
        "width": width,
        "height": height,
        "sample_aspect_ratio": sar,
        "display_aspect_ratio": video_stream.get("display_aspect_ratio"),
        "video_codec": str(video_stream.get("codec_name") or ""),
        "pix_fmt": str(video_stream.get("pix_fmt") or ""),
        "duration_s": duration_s,
        "has_audio_stream": len(audio_streams) > 0,
        "audio_stream_count": len(audio_streams),
        "audio_codecs": [str(s.get("codec_name") or "") for s in audio_streams],
    }


def _extract_single_frame_rgb24(
    media_path: Path,
    *,
    timestamp_s: float | None = None,
    width: int = SAMPLE_WIDTH,
    height: int = SAMPLE_HEIGHT,
    timeout_s: float = DEFAULT_SUBPROCESS_TIMEOUT_S,
    root_dir: Path | None = None,
) -> np.ndarray | None:
    """Decode one representative RGB24 frame from media_path into a uint8 array."""
    bounded_timeout = _bounded_timeout(timeout_s)
    safe_path = _validate_and_resolve_media_path(media_path, root_dir=root_dir)
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-nostdin",
        "-protocol_whitelist",
        "file,pipe",
    ]
    if timestamp_s is not None and timestamp_s > 0:
        cmd.extend(["-ss", f"{timestamp_s:.3f}"])
    cmd.extend([
        "-i",
        os.fspath(safe_path),
        "-vf",
        f"scale={width}:{height}:flags=area",
        "-frames:v",
        "1",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "pipe:1",
    ])
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            timeout=bounded_timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"ffmpeg timed out after {bounded_timeout}s: {exc}") from exc
    except OSError as exc:
        raise RuntimeError(f"ffmpeg invocation failed: {exc}") from exc

    expected = width * height * 3
    if proc.returncode != 0 or len(proc.stdout) < expected:
        return None
    buf = proc.stdout[:expected]
    return np.frombuffer(buf, dtype=np.uint8).reshape((height, width, 3)).copy()


def extract_representative_frames(
    media_path: Path,
    *,
    media_type: str,
    duration_s: float | None = None,
    num_frames: int = DEFAULT_SAMPLE_FRAMES,
    timeout_s: float = DEFAULT_SUBPROCESS_TIMEOUT_S,
    root_dir: Path | None = None,
) -> list[np.ndarray]:
    """Extract deterministic RGB24 frame(s) via ffmpeg rawvideo pipe into numpy."""
    bounded_timeout = _bounded_timeout(timeout_s)
    safe_path = _validate_and_resolve_media_path(media_path, root_dir=root_dir)
    if media_type == "image" or num_frames <= 1:
        frame = _extract_single_frame_rgb24(
            safe_path,
            timeout_s=bounded_timeout,
            root_dir=root_dir,
        )
        if frame is None:
            raise RuntimeError("ffmpeg extracted zero frames for image asset.")
        return [frame]

    # Deterministic timestamps across video duration (15%, 50%, 85% for N=3)
    frames: list[np.ndarray] = []
    if duration_s is not None and duration_s >= 0.4:
        if num_frames == 2:
            fracs = [0.20, 0.80]
        else:
            fracs = [0.15 + 0.70 * i / (num_frames - 1) for i in range(num_frames)]
        for frac in fracs:
            ts = max(0.0, min(duration_s - 0.05, duration_s * frac))
            fr = _extract_single_frame_rgb24(
                safe_path,
                timestamp_s=ts,
                timeout_s=bounded_timeout,
                root_dir=root_dir,
            )
            if fr is not None:
                frames.append(fr)

    # Fallback: decode initial N frames sequentially if seeking yielded < 1 frame
    if not frames:
        cmd = [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-protocol_whitelist",
            "file,pipe",
            "-i",
            os.fspath(safe_path),
            "-vf",
            f"scale={SAMPLE_WIDTH}:{SAMPLE_HEIGHT}:flags=area",
            "-frames:v",
            str(max(1, num_frames)),
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "pipe:1",
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                timeout=bounded_timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                f"ffmpeg fallback timed out after {bounded_timeout}s: {exc}"
            ) from exc
        except OSError as exc:
            raise RuntimeError(f"ffmpeg fallback extraction failed: {exc}") from exc
        if proc.returncode != 0:
            raise RuntimeError(f"ffmpeg exited {proc.returncode} while extracting frames.")
        raw = proc.stdout
        count = len(raw) // SAMPLE_FRAME_BYTES
        for idx in range(count):
            chunk = raw[idx * SAMPLE_FRAME_BYTES : (idx + 1) * SAMPLE_FRAME_BYTES]
            frames.append(
                np.frombuffer(chunk, dtype=np.uint8)
                .reshape((SAMPLE_HEIGHT, SAMPLE_WIDTH, 3))
                .copy()
            )

    if not frames:
        raise RuntimeError("ffmpeg extracted zero frames from media file.")
    return frames


# ---------------------------------------------------------------------------
# Pure Numpy Frame & Palette Analysis (easily unit-testable offline)
# ---------------------------------------------------------------------------

def analyze_frames_luma_and_motion(
    frames: Sequence[np.ndarray],
    *,
    is_video: bool,
) -> dict[str, Any]:
    """Compute Rec.709 luminance stats, black-frame flag, and frozen-frame motion."""
    if not frames:
        raise ValueError("At least one RGB24 frame is required.")

    per_frame_means: list[float] = []
    per_frame_stds: list[float] = []
    per_frame_p95s: list[float] = []
    black_frame_indices: list[int] = []

    for idx, frame in enumerate(frames):
        f32 = frame.astype(np.float32)
        luma = 0.2126 * f32[:, :, 0] + 0.7152 * f32[:, :, 1] + 0.0722 * f32[:, :, 2]
        m = float(np.mean(luma))
        s = float(np.std(luma))
        p95 = float(np.percentile(luma, 95))
        per_frame_means.append(m)
        per_frame_stds.append(s)
        per_frame_p95s.append(p95)
        if (
            m <= BLACK_FRAME_MEAN_LUMA_MAX
            and s <= BLACK_FRAME_STD_LUMA_MAX
            and p95 <= BLACK_FRAME_P95_LUMA_MAX
        ):
            black_frame_indices.append(idx)

    luma_mean = float(np.mean(per_frame_means))
    luma_std = float(np.mean(per_frame_stds))
    luma_p95 = float(np.mean(per_frame_p95s))
    is_black_frame = len(black_frame_indices) > 0

    frame_diffs: list[float] = []
    is_frozen_frame = False
    if is_video and len(frames) >= 2:
        for i in range(len(frames) - 1):
            a = frames[i].astype(np.float32)
            b = frames[i + 1].astype(np.float32)
            frame_diffs.append(float(np.mean(np.abs(b - a))))
        mean_diff = float(np.mean(frame_diffs))
        max_diff = float(np.max(frame_diffs))
        is_frozen_frame = (
            mean_diff <= FROZEN_FRAME_MEAN_DIFF_MAX
            and max_diff <= FROZEN_FRAME_MAX_DIFF_MAX
        )
    else:
        mean_diff = None
        max_diff = None

    return {
        "frames_sampled": len(frames),
        "luma_mean": round(luma_mean, 3),
        "luma_std": round(luma_std, 3),
        "luma_p95": round(luma_p95, 3),
        "black_frame_indices": black_frame_indices,
        "is_black_frame": is_black_frame,
        "frame_diff_mean": round(mean_diff, 3) if mean_diff is not None else None,
        "frame_diff_max": round(max_diff, 3) if max_diff is not None else None,
        "is_frozen_frame": is_frozen_frame,
    }


def analyze_frames_palette(
    frames: Sequence[np.ndarray],
    palette_model: PaletteModel,
    *,
    drift_threshold: float = DEFAULT_PALETTE_DRIFT_THRESHOLD,
    p90_drift_threshold: float = DEFAULT_PALETTE_P90_DRIFT_THRESHOLD,
) -> dict[str, Any]:
    """Measure pixel RGB distance to WORLD_TOKENS.json palette hex buckets."""
    if not frames:
        raise ValueError("At least one RGB24 frame is required.")

    pixels = np.concatenate(
        [fr.reshape(-1, 3).astype(np.float32) for fr in frames],
        axis=0,
    )
    mean_rgb = np.mean(pixels, axis=0)
    mean_hex = f"#{int(round(float(mean_rgb[0]))):02X}{int(round(float(mean_rgb[1]))):02X}{int(round(float(mean_rgb[2]))):02X}"

    # Vectorized Euclidean RGB distance from every pixel to every unique palette token
    diff = pixels[:, None, :] - palette_model.all_rgbs[None, :, :]
    dists = np.sqrt(np.sum(diff * diff, axis=2))  # shape (N_pixels, K_all)
    nearest_token_idx = np.argmin(dists, axis=1)
    min_dists = dists[np.arange(dists.shape[0]), nearest_token_idx]

    mean_min_dist = float(np.mean(min_dists))
    p90_min_dist = float(np.percentile(min_dists, 90))

    # Per-bucket metrics: mean pixel distance to bucket + share of nearest-token votes
    bucket_mean_dists: dict[str, float] = {}
    bucket_mean_rgb_dists: dict[str, float] = {}
    for bname in palette_model.bucket_names:
        brgbs = palette_model.bucket_rgbs[bname]
        bdiff = pixels[:, None, :] - brgbs[None, :, :]
        bdists = np.sqrt(np.sum(bdiff * bdiff, axis=2)).min(axis=1)
        bucket_mean_dists[bname] = round(float(np.mean(bdists)), 3)

        m_diff = mean_rgb[None, :] - brgbs
        m_dist = float(np.min(np.sqrt(np.sum(m_diff * m_diff, axis=1))))
        bucket_mean_rgb_dists[bname] = round(m_dist, 3)

    # Pixel vote share per bucket (preserving WORLD_TOKENS bucket priority on ties)
    vote_counts: Counter[str] = Counter()
    total_pixels = int(pixels.shape[0])
    unique_idx, counts = np.unique(nearest_token_idx, return_counts=True)
    for uidx, cnt in zip(unique_idx.tolist(), counts.tolist()):
        vote_counts[palette_model.all_buckets[uidx]] += int(cnt)
    bucket_shares = {
        bname: round(vote_counts.get(bname, 0) / total_pixels, 4)
        for bname in palette_model.bucket_names
    }

    # Nearest overall bucket by lowest mean pixel distance (tie-break by bucket order)
    nearest_bucket = min(
        palette_model.bucket_names,
        key=lambda b: (bucket_mean_dists[b], palette_model.bucket_names.index(b)),
    )
    # Dominant non-atmosphere accent bucket (helpful on dark chiaroscuro frames)
    non_atmo_buckets = [b for b in palette_model.bucket_names if b != "atmosphere"]
    nearest_accent_bucket = (
        min(
            non_atmo_buckets,
            key=lambda b: (bucket_mean_dists[b], palette_model.bucket_names.index(b)),
        )
        if non_atmo_buckets
        else nearest_bucket
    )

    is_drift = (mean_min_dist > drift_threshold) or (p90_min_dist > p90_drift_threshold)

    return {
        "mean_rgb": [round(float(c), 2) for c in mean_rgb],
        "mean_hex": mean_hex,
        "nearest_bucket": nearest_bucket,
        "nearest_accent_bucket": nearest_accent_bucket,
        "mean_min_rgb_distance": round(mean_min_dist, 3),
        "p90_min_rgb_distance": round(p90_min_dist, 3),
        "drift_threshold": drift_threshold,
        "p90_drift_threshold": p90_drift_threshold,
        "bucket_mean_distances": bucket_mean_dists,
        "bucket_mean_rgb_distances": bucket_mean_rgb_dists,
        "bucket_pixel_shares": bucket_shares,
        "is_palette_drift": is_drift,
    }


def compute_advisory_score(badges: Sequence[str]) -> int:
    """Compute deterministic 0..100 advisory health score from badges."""
    penalty = sum(BADGE_PENALTIES.get(b, 0) for b in badges)
    return max(0, min(100, 100 - penalty))


# ---------------------------------------------------------------------------
# Single-Asset & Directory Pre-QC Scanner
# ---------------------------------------------------------------------------

def _index_recipes_by_shot(recipes_path: Path | None) -> dict[str, dict[str, Any]]:
    """Index REEL_RECIPES_Q1_2027.json entries by uppercase shot ID."""
    if recipes_path is None:
        return {}
    if recipes_path.is_symlink():
        raise ValueError(f"Refusing symlink for --recipes: {recipes_path}")
    if not recipes_path.is_file():
        return {}
    try:
        data = json.loads(_read_text_nofollow(recipes_path, "--recipes"))
    except (OSError, ValueError, json.JSONDecodeError):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for recipe in data.get("recipes", []) or []:
        if isinstance(recipe, dict) and recipe.get("shot"):
            out[str(recipe["shot"]).upper()] = recipe
    return out


def _index_human_qc(qc_manifest: Mapping[str, Any] | None) -> tuple[
    dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]]
]:
    """Read-only index of existing human QC entries (never mutates input)."""
    by_id: dict[str, dict[str, Any]] = {}
    by_rel: dict[str, dict[str, Any]] = {}
    by_name: dict[str, dict[str, Any]] = {}
    if not isinstance(qc_manifest, Mapping):
        return by_id, by_rel, by_name
    for entry in qc_manifest.get("assets", []) or []:
        if not isinstance(entry, Mapping):
            continue
        snap = {k: copy.deepcopy(entry[k]) for k in PROTECTED_HUMAN_QC_FIELDS if k in entry}
        if entry.get("id"):
            by_id[str(entry["id"])] = snap
        if entry.get("rel_path"):
            by_rel[str(entry["rel_path"])] = snap
        if entry.get("filename"):
            by_name[str(entry["filename"])] = snap
    return by_id, by_rel, by_name


def scan_media_asset(
    media_path: Path,
    palette_model: PaletteModel,
    *,
    rel_path: str | None = None,
    recipe_meta: Mapping[str, Any] | None = None,
    human_qc_snapshot: Mapping[str, Any] | None = None,
    sample_frames: int = DEFAULT_SAMPLE_FRAMES,
    palette_drift_threshold: float = DEFAULT_PALETTE_DRIFT_THRESHOLD,
    palette_p90_threshold: float = DEFAULT_PALETTE_P90_DRIFT_THRESHOLD,
    muted_reel_target: bool = True,
    timeout_s: float = DEFAULT_SUBPROCESS_TIMEOUT_S,
    root_dir: Path | None = None,
) -> dict[str, Any]:
    """Run deterministic visual-drift Pre-QC on a single media file.

    Gracefully falls back with MISSING_MEDIA or PROBE_ERROR if absent/unreadable.
    Never mutates or overwrites human QC verdicts.
    """
    scene, shot, kind = qc_reviewer.parse_scene_shot_tags(media_path.name)
    ext = media_path.suffix.lower()
    media_type = "video" if ext in VIDEO_EXTENSIONS else "image"
    rel_display = rel_path if rel_path is not None else media_path.name
    human_qc_copy = copy.deepcopy(dict(human_qc_snapshot)) if human_qc_snapshot is not None else None
    is_symlink = media_path.is_symlink()

    base_record: dict[str, Any] = {
        "filename": media_path.name,
        "rel_path": rel_display,
        "media_type": media_type,
        "scene": scene,
        "shot": shot,
        "kind": kind,
        "exists": (not is_symlink) and media_path.is_file(),
        "advisory_only": True,
        "human_verdict_mutated": False,
        "recipe_id": recipe_meta.get("reel_id") if isinstance(recipe_meta, Mapping) else None,
        "recipe_audio_mode": recipe_meta.get("audio_mode") if isinstance(recipe_meta, Mapping) else None,
    }
    if human_qc_copy is not None:
        base_record["human_qc"] = human_qc_copy

    if is_symlink:
        badges = ["PROBE_ERROR"]
        base_record.update({
            "advisory_status": "ERROR",
            "advisory_badges": badges,
            "warning_badges": badges,
            "advisory_score": compute_advisory_score(badges),
            "metrics": None,
            "error": f"Refusing symlink media input: {media_path}",
        })
        return base_record

    if not media_path.is_file():
        badges = ["MISSING_MEDIA"]
        base_record.update({
            "advisory_status": "MISSING",
            "advisory_badges": badges,
            "warning_badges": badges,
            "advisory_score": compute_advisory_score(badges),
            "metrics": None,
            "error": f"Media file not found: {media_path}",
        })
        return base_record

    try:
        bounded_timeout = _bounded_timeout(timeout_s)
        probe = probe_media(media_path, timeout_s=bounded_timeout, root_dir=root_dir)
        frames = extract_representative_frames(
            media_path,
            media_type=media_type,
            duration_s=probe.get("duration_s"),
            num_frames=sample_frames,
            timeout_s=bounded_timeout,
            root_dir=root_dir,
        )
        luma_motion = analyze_frames_luma_and_motion(frames, is_video=(media_type == "video"))
        palette_metrics = analyze_frames_palette(
            frames,
            palette_model,
            drift_threshold=palette_drift_threshold,
            p90_drift_threshold=palette_p90_threshold,
        )
    except Exception as exc:  # noqa: BLE001 — graceful fallback on corrupt/unreadable media
        badges = ["PROBE_ERROR"]
        base_record.update({
            "advisory_status": "ERROR",
            "advisory_badges": badges,
            "warning_badges": badges,
            "advisory_score": compute_advisory_score(badges),
            "metrics": None,
            "error": str(exc),
        })
        return base_record

    badges: list[str] = []

    # 1. Aspect ratio badge
    aspect_badge, aspect_ratio = classify_aspect_ratio(
        probe["width"], probe["height"], probe.get("sample_aspect_ratio")
    )
    badges.append(aspect_badge)

    # 2. Audio presence badge (for videos on muted-reel targets)
    if media_type == "video":
        if probe["has_audio_stream"]:
            if muted_reel_target:
                badges.append("AUDIO_DETECTED")
            else:
                badges.append("AUDIO_PRESENT_ALLOWED")
        else:
            badges.append("MUTED_OK")

    # 3. Luminance & frozen-frame badges
    if luma_motion["is_black_frame"]:
        badges.append("BLACK_FRAME")
    else:
        badges.append("LUMA_OK")

    if media_type == "video" and luma_motion["frames_sampled"] >= 2:
        if luma_motion["is_frozen_frame"]:
            badges.append("FROZEN_FRAME")
        else:
            badges.append("MOTION_OK")

    # 4. Palette distance badge
    if palette_metrics["is_palette_drift"]:
        badges.append("PALETTE_DRIFT")
    elif not luma_motion["is_black_frame"]:
        badges.append("PALETTE_OK")

    warnings = [b for b in badges if b in WARNING_BADGES]
    score = compute_advisory_score(badges)

    base_record.update({
        "advisory_status": "ADVISORY_WARNING" if warnings else "OK",
        "advisory_badges": badges,
        "warning_badges": warnings,
        "advisory_score": score,
        "metrics": {
            "width": probe["width"],
            "height": probe["height"],
            "aspect_ratio": aspect_ratio,
            "video_codec": probe["video_codec"],
            "duration_s": probe["duration_s"],
            "has_audio_stream": probe["has_audio_stream"],
            "audio_stream_count": probe["audio_stream_count"],
            "audio_codecs": probe["audio_codecs"],
            "luma": luma_motion,
            "palette": palette_metrics,
        },
        "error": None,
    })
    return base_record


def discover_scan_targets(
    film_dir: Path,
    *,
    include_backups: bool = False,
    media_type_filter: str = "all",
    limit: int | None = None,
) -> tuple[Path, list[Path]]:
    """Discover media files deterministically under film_dir (or film_dir/renders)."""
    _validate_dir_nofollow(film_dir, "--film-dir")

    renders_candidate = film_dir / "renders"
    if renders_candidate.is_symlink():
        raise ValueError(f"Refusing symlink for renders directory: {renders_candidate}")
    if renders_candidate.is_dir():
        scan_root = _validate_dir_nofollow(renders_candidate, "renders directory")
    else:
        scan_root = film_dir
    root_resolved = scan_root.resolve()
    discovered: list[Path] = []

    for root, dirs, files in os.walk(scan_root):
        if include_backups:
            dirs[:] = sorted(
                d for d in dirs if not d.startswith(".") and not (Path(root) / d).is_symlink()
            )
        else:
            dirs[:] = sorted(
                d
                for d in dirs
                if not d.startswith(BACKUP_DIR_PREFIXES) and not (Path(root) / d).is_symlink()
            )
        for fname in sorted(files):
            fpath = Path(root) / fname
            if fpath.is_symlink():
                continue
            ext = fpath.suffix.lower()
            if ext not in MEDIA_EXTENSIONS:
                continue
            if media_type_filter == "video" and ext not in VIDEO_EXTENSIONS:
                continue
            if media_type_filter == "image" and ext not in IMAGE_EXTENSIONS:
                continue
            if not fpath.is_file():
                continue
            try:
                resolved = fpath.resolve(strict=True)
            except OSError:
                continue
            if not resolved.is_relative_to(root_resolved):
                continue
            discovered.append(resolved)

    if limit is not None:
        if limit < 0:
            raise ValueError(f"--limit must be >= 0 (got {limit})")
        discovered = discovered[:limit]

    return scan_root, discovered


def scan_film_directory(
    film_dir: Path,
    world_tokens_path: Path,
    *,
    recipes_path: Path | None = None,
    qc_manifest: Mapping[str, Any] | None = None,
    limit: int | None = None,
    include_backups: bool = False,
    media_type_filter: str = "all",
    sample_frames: int = DEFAULT_SAMPLE_FRAMES,
    palette_drift_threshold: float = DEFAULT_PALETTE_DRIFT_THRESHOLD,
    palette_p90_threshold: float = DEFAULT_PALETTE_P90_DRIFT_THRESHOLD,
    subprocess_timeout_s: float = DEFAULT_SUBPROCESS_TIMEOUT_S,
    extra_missing_paths: Sequence[Path] = (),
) -> dict[str, Any]:
    """Scan a FILM directory (or renders folder) and emit deterministic Pre-QC report."""
    _validate_dir_nofollow(film_dir, "--film-dir")
    bounded_timeout = _bounded_timeout(subprocess_timeout_s)
    world_tokens = load_world_tokens(world_tokens_path)
    palette_model = build_palette_model(world_tokens)

    effective_recipes = recipes_path
    if effective_recipes is None:
        candidate = film_dir / DEFAULT_RECIPES_RELPATH
        if candidate.is_file() and not candidate.is_symlink():
            effective_recipes = candidate
    recipes_by_shot = _index_recipes_by_shot(effective_recipes)

    qc_by_id, qc_by_rel, qc_by_name = _index_human_qc(qc_manifest)
    scan_root, targets = discover_scan_targets(
        film_dir,
        include_backups=include_backups,
        media_type_filter=media_type_filter,
        limit=limit,
    )
    root_resolved = scan_root.resolve()

    all_targets: list[tuple[Path, str, Path | None]] = [
        (p, p.resolve().relative_to(root_resolved).as_posix(), root_resolved) for p in targets
    ]
    for mp in extra_missing_paths:
        all_targets.append((mp, mp.name, None))

    results: list[dict[str, Any]] = []
    badge_counts: Counter[str] = Counter()
    warning_assets = 0
    missing_assets = 0
    error_assets = 0

    for fpath, rel_path, target_root in all_targets:
        _, shot, _ = qc_reviewer.parse_scene_shot_tags(fpath.name)
        recipe_meta = recipes_by_shot.get(shot.upper())
        asset_id = rel_path.replace("/", "__")
        human_snap = (
            qc_by_id.get(asset_id)
            or qc_by_rel.get(rel_path)
            or qc_by_name.get(fpath.name)
        )
        res = scan_media_asset(
            fpath,
            palette_model,
            rel_path=rel_path,
            recipe_meta=recipe_meta,
            human_qc_snapshot=human_snap,
            sample_frames=sample_frames,
            palette_drift_threshold=palette_drift_threshold,
            palette_p90_threshold=palette_p90_threshold,
            muted_reel_target=True,
            timeout_s=bounded_timeout,
            root_dir=target_root,
        )
        results.append(res)
        for b in res["advisory_badges"]:
            badge_counts[b] += 1
        if res["advisory_status"] == "ADVISORY_WARNING":
            warning_assets += 1
        elif res["advisory_status"] == "MISSING":
            missing_assets += 1
        elif res["advisory_status"] == "ERROR":
            error_assets += 1

    scores = [r["advisory_score"] for r in results]
    mean_score = round(sum(scores) / len(scores), 2) if scores else 100.0
    ok_assets = sum(1 for r in results if r["advisory_status"] == "OK")

    return {
        "schema_version": SCHEMA_VERSION,
        "tool": TOOL_NAME,
        "tool_version": TOOL_VERSION,
        "canon_version": CANON_VERSION,
        "advisory_only": True,
        "human_verdict_policy": "NEVER_OVERWRITE_HUMAN_QC_VERDICTS",
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "film_dir": film_dir.as_posix(),
        "scan_root": scan_root.as_posix(),
        "world_tokens": world_tokens_path.as_posix(),
        "palette_buckets": list(palette_model.bucket_names),
        "limit": limit,
        "summary": {
            "total_scanned": len(results),
            "ok": ok_assets,
            "advisory_warnings": warning_assets,
            "missing": missing_assets,
            "errors": error_assets,
            "mean_advisory_score": mean_score,
            "badge_counts": dict(sorted(badge_counts.items())),
        },
        "assets": results,
    }


def attach_advisory_to_qc_manifest(
    qc_manifest: Mapping[str, Any],
    scan_report: Mapping[str, Any],
) -> dict[str, Any]:
    """Attach Pre-QC advisory badges onto a copy of a qc_reviewer manifest.

    GUARANTEE: Never mutates input `qc_manifest` and NEVER modifies or
    overwrites human QC fields (`status`, `verdict`, `keeper`, `notes`,
    `reviewer`, `updated_at`) or human summary counts.
    """
    out = copy.deepcopy(dict(qc_manifest))
    by_rel: dict[str, Mapping[str, Any]] = {}
    by_name: dict[str, Mapping[str, Any]] = {}
    for row in scan_report.get("assets", []) or []:
        if not isinstance(row, Mapping):
            continue
        if row.get("rel_path"):
            by_rel[str(row["rel_path"])] = row
        if row.get("filename"):
            by_name[str(row["filename"])] = row

    attached_count = 0
    orig_assets = qc_manifest.get("assets", []) or []
    out_assets = out.get("assets", []) or []

    for orig_entry, out_entry in zip(orig_assets, out_assets):
        if not isinstance(out_entry, dict) or not isinstance(orig_entry, Mapping):
            continue
        match = (
            by_rel.get(str(out_entry.get("rel_path") or ""))
            or by_name.get(str(out_entry.get("filename") or ""))
        )
        if match is not None:
            out_entry["preqc_advisory"] = {
                "advisory_only": True,
                "advisory_status": match["advisory_status"],
                "advisory_badges": list(match["advisory_badges"]),
                "warning_badges": list(match["warning_badges"]),
                "advisory_score": match["advisory_score"],
                "metrics": copy.deepcopy(match.get("metrics")),
            }
            attached_count += 1

        # Hard invariant check: human verdict fields must remain bit-for-bit identical
        for field in PROTECTED_HUMAN_QC_FIELDS:
            if field in orig_entry:
                if out_entry.get(field) != orig_entry[field]:
                    raise AssertionError(
                        f"Human QC field {field!r} was unexpectedly modified!"
                    )
            elif field in out_entry:
                raise AssertionError(
                    f"Human QC field {field!r} was unexpectedly injected!"
                )

    out["preqc_summary"] = {
        "advisory_only": True,
        "attached_assets": attached_count,
        "scan_summary": copy.deepcopy(scan_report.get("summary", {})),
    }
    return out


# ---------------------------------------------------------------------------
# Chapter-to-Shot Lineage Graph (Canon v7.1 <-> Scenes <-> Renders <-> Reels)
# ---------------------------------------------------------------------------

def _parse_chapter_number(raw: Any) -> int | None:
    if raw is None:
        return None
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    m = _CHAPTER_NUM_RE.search(normalize_canon_text(str(raw)))
    return int(m.group(1)) if m else None


def _resolve_character_id(
    raw_name: str,
    characters: Mapping[str, Mapping[str, Any]],
) -> str | None:
    """Resolve a character display name or ID to its WORLD_TOKENS character_id."""
    norm = re.sub(r"[^a-z0-9]+", " ", normalize_canon_text(str(raw_name)).lower()).strip()
    if not norm:
        return None
    for cid, meta in characters.items():
        if norm == cid.lower().replace("_", " ") or norm == cid.lower():
            return cid
        disp = re.sub(
            r"[^a-z0-9]+",
            " ",
            normalize_canon_text(str(meta.get("display_name") or "")).lower(),
        ).strip()
        if disp and (norm == disp or norm in disp or disp in norm):
            return cid
    # Token overlap fallback (e.g., "Okafor" -> "okafor", "Mileo" -> "mileo_chen")
    norm_tokens = set(norm.split())
    for cid, meta in characters.items():
        disp_tokens = set(
            re.sub(
                r"[^a-z0-9]+",
                " ",
                normalize_canon_text(str(meta.get("display_name") or "")).lower(),
            ).split()
        )
        cid_tokens = set(cid.lower().split("_"))
        if norm_tokens & (disp_tokens | cid_tokens):
            return cid
    return None


def _resolve_location_id(
    raw_location: str,
    locations: Mapping[str, Mapping[str, Any]],
) -> str | None:
    """Resolve free-text storyboard location strings to WORLD_TOKENS location_id."""
    text = normalize_canon_text(str(raw_location or "")).lower()
    if not text.strip():
        return None
    if text.strip() in locations:
        return text.strip()

    # Deterministic keyword/priority heuristics aligned with WORLD_TOKENS.json
    ordered_rules: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("node_17_server_cathedral", ("server cathedral", "node 17 interior", "central vault", "core capsule")),
        ("node_17_sanitation_lock", ("node 17", "sanitation lock", "sanitation hatch", "access hatch")),
        ("residential_mauve_district", ("subsector seventeen", "surface residential", "mauve district", "surface sidewalk", "sidewalk")),
        ("medical_bay_yggdrasil", ("medical bay", "medical / extraction", "surgical gurney", "yggdrasil")),
        ("vent_shaft", ("ventilation shaft", "vent shaft", "mid-shaft", "shaft interior", "shaft / hatch", "shaft hatch", "blast-hatch corridor", "blast hatch", "sanctuary bay", "sanctuary")),
        ("tunnel_six", ("tunnel six", "storm-drain", "steam main")),
        ("forgotten_tunnels", ("forgotten tunnel", "labyrinth", "branching tunnel", "deep confluence", "tunnel corridor", "tunnel under street grate")),
        ("fracturados_redoubt", ("fracturados redoubt", "command chamber", "command post", "metro redoubt", "blast door", "blast drapes", "copper-mesh", "beyond mesh", "eastern service corridor", "eastern sector tunnel", "eastern approach")),
        ("sector_17_link", ("ventilation grate", "ventilation threshold", "alley grate", "sector 17 link")),
        ("underbelly_alley", ("sector 17 alley", "underbelly", "alley mud")),
        ("neo_citania_glass", ("neo-citania glass", "skyline", "surface towers")),
    )
    for loc_id, phrases in ordered_rules:
        if loc_id in locations and any(p in text for p in phrases):
            return loc_id

    # Fallback: match WORLD_TOKENS aliases directly
    for loc_id, meta in locations.items():
        for alias in meta.get("aliases", []) or []:
            if str(alias).lower() in text:
                return loc_id
    return None


def _check_kora_partner_in_text(text: str, source_label: str) -> list[dict[str, Any]]:
    """Detect forbidden Kora Vega sister/sibling/Kora Chen canon drift."""
    violations: list[dict[str, Any]] = []
    if not text:
        return violations
    normalized = normalize_canon_text(text)
    for line_no, line in enumerate(normalized.splitlines(), start=1):
        if _KORA_SISTER_RE.search(line) and not _KORA_NEGATION_RE.search(line):
            violations.append({
                "code": "CANON_KORA_RELATION_DRIFT",
                "severity": "error",
                "source": source_label,
                "line": line_no,
                "message": (
                    "Kora Vega canon violation: must be Mileo Chen's partner "
                    "(never sister/sibling/hermana or Kora Chen)."
                ),
                "excerpt": line.strip()[:140],
            })
    return violations


def _check_chapter_count_in_text(text: str, source_label: str) -> list[dict[str, Any]]:
    """Detect wrong Book 1 chapter counts (Canon v7.1: 15 chapters + epilogue)."""
    violations: list[dict[str, Any]] = []
    if not text:
        return violations
    normalized = normalize_canon_text(text)
    for m in _WRONG_CHAPTER_COUNT_RE.finditer(normalized):
        violations.append({
            "code": "CANON_CHAPTER_COUNT_MISMATCH",
            "severity": "error",
            "source": source_label,
            "message": (
                f"Invalid Book 1 chapter count {m.group(0)!r}; "
                "Canon v7.1 requires exactly 15 chapters + epilogue."
            ),
        })
    for m in _OUT_OF_RANGE_CHAPTER_RE.finditer(normalized):
        violations.append({
            "code": "CANON_CHAPTER_OUT_OF_RANGE",
            "severity": "error",
            "source": source_label,
            "message": (
                f"Out-of-range chapter reference {m.group(0)!r}; "
                "Canon v7.1 Book 1 has Chapters 1–15 + Epilogue."
            ),
        })
    return violations


def _inspect_book_chapters(book_dir: Path | None) -> dict[str, Any]:
    """Inspect Book 1 directory on disk (if present) for 15 chapters + epilogue."""
    info: dict[str, Any] = {
        "checked_on_disk": False,
        "book_dir": book_dir.as_posix() if book_dir else None,
        "chapters_found": [],
        "epilogue_found": False,
        "prologue_found": False,
        "edition_dir": None,
        "valid_15_plus_epilogue": True,
    }
    if book_dir is None or not book_dir.is_dir():
        return info

    for sub in ("EDICION_2026", "MANUSCRIPT", "ENGLISH_EDITION_2026"):
        cand = book_dir / sub
        if cand.is_dir():
            ch_nums: set[int] = set()
            has_epilogue = False
            has_prologue = False
            for p in sorted(cand.iterdir()):
                if not p.is_file() or p.suffix.lower() != ".md":
                    continue
                name = p.name
                if re.match(r"^FC-00-Prologue", name, re.IGNORECASE):
                    has_prologue = True
                elif re.match(r"^FC-16-Epilogue", name, re.IGNORECASE):
                    has_epilogue = True
                else:
                    m = re.match(r"^FC-(\d{2})-Chapter", name, re.IGNORECASE)
                    if m:
                        ch_nums.add(int(m.group(1)))
            if ch_nums or has_epilogue:
                sorted_chs = sorted(ch_nums)
                expected = list(range(1, CANON_BOOK_CHAPTER_COUNT + 1))
                info.update({
                    "checked_on_disk": True,
                    "edition_dir": cand.as_posix(),
                    "chapters_found": sorted_chs,
                    "epilogue_found": has_epilogue,
                    "prologue_found": has_prologue,
                    "valid_15_plus_epilogue": (sorted_chs == expected and has_epilogue),
                })
                return info
    return info


def _load_scene_storyboards(film_dir: Path) -> dict[str, dict[str, Any]]:
    """Load FILM/scenes/FC-S*.json storyboards keyed by uppercase scene_id."""
    scenes_dir = film_dir / "scenes"
    loaded: dict[str, dict[str, Any]] = {}
    if not scenes_dir.is_dir():
        return loaded

    for sf in sorted(scenes_dir.glob("FC-S*.json")):
        try:
            data = json.loads(sf.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        sid = str(data.get("scene_id") or "").upper()
        if not sid:
            continue
        data["_source_file"] = sf.name
        loaded[sid] = data
    return loaded


def _index_rendered_shots(film_dir: Path) -> dict[str, dict[str, dict[str, Any]]]:
    """Index FILM/renders/FC-S*/ shot media files by scene_id -> shot_id."""
    renders_dir = film_dir / "renders"
    index: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    if not renders_dir.is_dir():
        return index

    for scene_dir in sorted(renders_dir.iterdir()):
        if not scene_dir.is_dir() or scene_dir.name.startswith(BACKUP_DIR_PREFIXES):
            continue
        scene_id = scene_dir.name.upper()
        if not re.match(r"^FC-S\d{2}[A-Z]?$", scene_id):
            continue
        for fpath in sorted(scene_dir.iterdir()):
            if not fpath.is_file():
                continue
            ext = fpath.suffix.lower()
            if ext not in MEDIA_EXTENSIONS:
                continue
            m = _SHOT_ID_RE.match(fpath.stem)
            if not m:
                continue
            shot_id = f"{m.group(1).upper()}-{m.group(2).upper()}"
            entry = index[scene_id].setdefault(
                shot_id,
                {"shot_id": shot_id, "scene_id": scene_id, "image": None, "video": None},
            )
            rel = fpath.relative_to(film_dir).as_posix()
            if ext in IMAGE_EXTENSIONS:
                entry["image"] = rel
            elif ext in VIDEO_EXTENSIONS:
                entry["video"] = rel
    return index


def build_lineage_graph(
    film_dir: Path,
    *,
    world_tokens_path: Path | None = None,
    recipes_path: Path | None = None,
    book_dir: Path | None = None,
) -> dict[str, Any]:
    """Build and validate the Canon v7.1 Chapter-to-Shot Lineage Graph."""
    _validate_dir_nofollow(film_dir, "--film-dir")

    wt_path = world_tokens_path or (film_dir / DEFAULT_WORLD_TOKENS_NAME)
    world_tokens = load_world_tokens(wt_path)

    rec_path = recipes_path or (film_dir / DEFAULT_RECIPES_RELPATH)
    try:
        rec_raw = _read_text_nofollow(rec_path, "--recipes")
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"Reel recipes JSON not found: {rec_path}") from exc
    except ValueError:
        raise
    except OSError as exc:
        raise ValueError(f"Invalid reel recipes JSON ({rec_path}): {exc}") from exc
    try:
        recipes_doc = json.loads(rec_raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid reel recipes JSON ({rec_path}): {exc}") from exc
    if not isinstance(recipes_doc, dict) or not isinstance(recipes_doc.get("recipes"), list):
        raise ValueError(f"Reel recipes JSON must contain a 'recipes' list: {rec_path}")

    effective_book_dir = book_dir
    if effective_book_dir is None:
        sibling = film_dir.parent / "BOOK_01_FRACTURED_CODE"
        if sibling.is_dir():
            effective_book_dir = sibling

    ledger_path = film_dir / "ledger.json"
    ledger_scenes: dict[str, Any] = {}
    if ledger_path.is_file():
        try:
            ledger_scenes = (json.loads(ledger_path.read_text(encoding="utf-8")).get("scenes") or {})
        except (OSError, json.JSONDecodeError):
            ledger_scenes = {}

    storyboards = _load_scene_storyboards(film_dir)
    rendered_index = _index_rendered_shots(film_dir)
    book_check = _inspect_book_chapters(effective_book_dir)

    characters_raw: dict[str, dict[str, Any]] = world_tokens.get("characters", {}) or {}
    locations_raw: dict[str, dict[str, Any]] = world_tokens.get("locations", {}) or {}

    violations: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    # 1. Canon v7.1 checks: chapter count (15 + epilogue) & Kora Vega = partner
    if book_check["checked_on_disk"] and not book_check["valid_15_plus_epilogue"]:
        violations.append({
            "code": "CANON_BOOK_CHAPTER_STRUCTURE_INVALID",
            "severity": "error",
            "source": str(book_check["edition_dir"]),
            "message": (
                f"Expected Chapters 1..{CANON_BOOK_CHAPTER_COUNT} + Epilogue on disk; "
                f"found chapters={book_check['chapters_found']}, "
                f"epilogue={book_check['epilogue_found']}."
            ),
        })

    norm_recipe_canon = normalize_canon_text(
        str(recipes_doc.get("canon_version") or "")
    ).strip().lower()
    if norm_recipe_canon != normalize_canon_text(CANON_VERSION).lower():
        violations.append({
            "code": "CANON_VERSION_MISMATCH",
            "severity": "error",
            "source": rec_path.name,
            "message": (
                f"Recipe plan canon_version={recipes_doc.get('canon_version')!r}, "
                f"expected {CANON_VERSION!r}."
            ),
        })

    book_summary_text = str(recipes_doc.get("book_summary") or "")
    violations.extend(_check_chapter_count_in_text(book_summary_text, f"{rec_path.name}:book_summary"))
    violations.extend(_check_kora_partner_in_text(book_summary_text, f"{rec_path.name}:book_summary"))
    violations.extend(
        _check_kora_partner_in_text(
            json.dumps(characters_raw, ensure_ascii=False),
            f"{wt_path.name}:characters",
        )
    )

    if "kora_vega" not in characters_raw:
        violations.append({
            "code": "CANON_KORA_LOCK_MISSING",
            "severity": "error",
            "source": wt_path.name,
            "message": "WORLD_TOKENS.json missing locked character 'kora_vega'.",
        })

    # 2. Build Chapter nodes (15 chapters + epilogue)
    chapters_nodes: list[dict[str, Any]] = []
    chapter_scenes_map: dict[str, list[str]] = defaultdict(list)
    for num, ch_id, title in CANON_CHAPTER_METADATA:
        chapters_nodes.append({
            "id": ch_id,
            "chapter_number": num,
            "kind": "chapter",
            "title": title,
            "scenes": [],
        })
    chapters_nodes.append({
        "id": "EPILOGUE",
        "chapter_number": None,
        "kind": "epilogue",
        "title": "Epilogue — The Witness & Earth's New Song",
        "scenes": [],
    })

    # 3. Build Character & Location lock nodes from WORLD_TOKENS.json
    character_nodes: list[dict[str, Any]] = []
    for cid, cmeta in characters_raw.items():
        lock_sheet = cmeta.get("lock_sheet")
        lock_exists = bool(lock_sheet and (film_dir / str(lock_sheet)).is_file())
        refs = list(cmeta.get("reference_images", []) or [])
        refs_present = [r for r in refs if (film_dir / str(r)).is_file()]
        node: dict[str, Any] = {
            "id": cid,
            "display_name": cmeta.get("display_name") or cid,
            "lock_sheet_id": cmeta.get("lock_sheet_id"),
            "lock_sheet": lock_sheet,
            "lock_sheet_exists": lock_exists,
            "reference_images": refs,
            "reference_images_present": len(refs_present),
            "qc": cmeta.get("qc"),
            "hex_accents": list(cmeta.get("hex_accents", []) or []),
        }
        if cid == "kora_vega":
            node["canon_relation"] = "partner_of_mileo_chen"
        character_nodes.append(node)
        if lock_sheet and not lock_exists:
            warnings.append({
                "code": "MISSING_CHARACTER_LOCK_SHEET",
                "severity": "warning",
                "source": wt_path.name,
                "message": f"Character {cid} lock sheet not found: {lock_sheet}",
            })

    location_nodes: list[dict[str, Any]] = []
    for lid, lmeta in locations_raw.items():
        lock_path = lmeta.get("lock")
        lock_exists = bool(lock_path and (film_dir / str(lock_path)).is_file())
        location_nodes.append({
            "id": lid,
            "lock": lock_path,
            "lock_exists": lock_exists,
            "palette_hex": list(lmeta.get("palette_hex", []) or []),
            "aliases": list(lmeta.get("aliases", []) or []),
        })
        if lock_path and not lock_exists:
            warnings.append({
                "code": "MISSING_LOCATION_LOCK_FILE",
                "severity": "warning",
                "source": wt_path.name,
                "message": f"Location {lid} lock file not found: {lock_path}",
            })

    # 4. Build Scene & Shot nodes across FC-S01..FC-S08 (+ FC-S06A if present)
    scene_order = list(
        dict.fromkeys(
            list(PRIMARY_SCENE_IDS)
            + sorted(storyboards.keys())
            + sorted(rendered_index.keys())
        )
    )
    scene_nodes: list[dict[str, Any]] = []
    shot_nodes: list[dict[str, Any]] = []
    shot_by_id: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, str]] = []

    for scene_id in scene_order:
        sb = storyboards.get(scene_id)
        renders_for_scene = rendered_index.get(scene_id, {})
        ledger_sc = ledger_scenes.get(scene_id, {})
        if sb is None and not renders_for_scene:
            continue

        # Infer Canon chapter number from storyboard -> ledger -> adjacent scene (FC-S06A -> Ch.3)
        ch_num = _parse_chapter_number(sb.get("chapter") if sb else None)
        if ch_num is None and sb:
            ch_num = _parse_chapter_number(sb.get("source"))
        if ch_num is None:
            ch_num = _parse_chapter_number(ledger_sc.get("source"))
        if ch_num is None and scene_id == "FC-S06A":
            ch_num = 3  # Canon action insert between FC-S06 (Cap.3) and FC-S07 (Cap.4)

        chapter_id = f"CH{ch_num:02d}" if ch_num is not None else "UNLINKED"
        if ch_num is None or not (1 <= ch_num <= CANON_BOOK_CHAPTER_COUNT):
            violations.append({
                "code": "SCENE_CHAPTER_UNLINKED",
                "severity": "error",
                "source": scene_id,
                "message": f"Scene {scene_id} has invalid/unlinked Canon chapter: {ch_num!r}",
            })
        else:
            chapter_scenes_map[chapter_id].append(scene_id)
            edges.append({"from": chapter_id, "to": scene_id, "type": "CHAPTER_CONTAINS_SCENE"})

        # Check storyboard prose for Kora Vega relation drift
        if sb is not None:
            sb_blob = json.dumps(sb.get("shots", []), ensure_ascii=False)
            violations.extend(_check_kora_partner_in_text(sb_blob, f"scenes/{sb.get('_source_file', scene_id)}"))

        sb_shots_by_id: dict[str, dict[str, Any]] = {}
        if sb is not None:
            for sh in sb.get("shots", []) or []:
                if isinstance(sh, dict) and sh.get("id"):
                    sb_shots_by_id[str(sh["id"]).upper()] = sh

        all_shot_ids = sorted(set(sb_shots_by_id.keys()) | set(renders_for_scene.keys()))
        scene_char_ids: set[str] = set()
        scene_loc_ids: set[str] = set()

        for shot_id in all_shot_ids:
            sh_meta = sb_shots_by_id.get(shot_id, {})
            rend_meta = renders_for_scene.get(shot_id, {})

            # Character IDs from explicit character_ids OR characters display names
            char_ids: list[str] = []
            raw_chars = list(sh_meta.get("character_ids") or []) + list(sh_meta.get("characters") or [])
            for rc in raw_chars:
                cid = _resolve_character_id(str(rc), characters_raw)
                if cid and cid not in char_ids:
                    char_ids.append(cid)
                    scene_char_ids.add(cid)

            # Location ID from explicit location_id OR free-text location matching WORLD_TOKENS
            loc_id = sh_meta.get("location_id")
            if loc_id not in locations_raw:
                loc_id = _resolve_location_id(str(sh_meta.get("location") or ""), locations_raw)
            if loc_id:
                scene_loc_ids.add(loc_id)

            shot_node = {
                "id": shot_id,
                "scene_id": scene_id,
                "chapter_id": chapter_id,
                "in_storyboard": shot_id in sb_shots_by_id,
                "render_image": rend_meta.get("image"),
                "render_video": rend_meta.get("video"),
                "rendered": bool(rend_meta.get("image") or rend_meta.get("video")),
                "character_ids": char_ids,
                "location_id": loc_id,
                "lock_sheet_id": sh_meta.get("lock_sheet_id"),
                "recipes": [],
            }
            shot_nodes.append(shot_node)
            shot_by_id[shot_id] = shot_node

            edges.append({"from": scene_id, "to": shot_id, "type": "SCENE_CONTAINS_SHOT"})
            for cid in char_ids:
                edges.append({"from": shot_id, "to": f"CHAR:{cid}", "type": "SHOT_FEATURES_CHARACTER"})
            if loc_id:
                edges.append({"from": shot_id, "to": f"LOC:{loc_id}", "type": "SHOT_SET_IN_LOCATION"})

        scene_nodes.append({
            "id": scene_id,
            "title": (sb or {}).get("title") or ledger_sc.get("title") or scene_id,
            "chapter_id": chapter_id,
            "chapter_number": ch_num,
            "storyboard_file": (sb or {}).get("_source_file"),
            "shots_total": len(all_shot_ids),
            "shots_rendered": sum(
                1 for sid in all_shot_ids if shot_by_id[sid]["rendered"]
            ),
            "character_ids": sorted(scene_char_ids),
            "location_ids": sorted(scene_loc_ids),
        })

    for ch_node in chapters_nodes:
        ch_node["scenes"] = chapter_scenes_map.get(ch_node["id"], [])

    # 5. Link REEL_RECIPES_Q1_2027.json & enforce ZERO orphan + ZERO duplicate recipe shots
    reel_nodes: list[dict[str, Any]] = []
    seen_reel_ids: dict[str, int] = {}
    seen_recipe_shots: dict[str, list[str]] = defaultdict(list)
    orphan_recipe_shots: list[str] = []
    duplicate_recipe_shots: list[dict[str, Any]] = []
    duplicate_reel_ids: list[str] = []

    for idx, recipe in enumerate(recipes_doc["recipes"]):
        if not isinstance(recipe, dict):
            violations.append({
                "code": "INVALID_RECIPE_ENTRY",
                "severity": "error",
                "source": f"{rec_path.name}[{idx}]",
                "message": "Recipe entry must be a JSON object.",
            })
            continue

        reel_id = str(recipe.get("reel_id") or f"REEL_{idx:02d}")
        scene_id = str(recipe.get("scene") or "").upper()
        shot_id = str(recipe.get("shot") or "").upper()
        media_type = str(recipe.get("media_type") or "video").lower()
        audio_mode = str(recipe.get("audio_mode") or "muted").lower()

        # Check recipe copy for Canon v7.1 Kora Vega & chapter count invariants
        recipe_text_parts = [
            reel_id,
            str(recipe.get("hook_title") or ""),
            str(recipe.get("hook_subtitle") or ""),
            str(recipe.get("end_card_title") or ""),
        ]
        for beat in recipe.get("beats", []) or []:
            if isinstance(beat, Mapping) and beat.get("text"):
                recipe_text_parts.append(str(beat["text"]))
        recipe_blob = "\n".join(recipe_text_parts)
        violations.extend(_check_kora_partner_in_text(recipe_blob, f"{rec_path.name}:{reel_id}"))
        violations.extend(_check_chapter_count_in_text(recipe_blob, f"{rec_path.name}:{reel_id}"))

        # Duplicate reel_id check
        if reel_id in seen_reel_ids:
            duplicate_reel_ids.append(reel_id)
            violations.append({
                "code": "DUPLICATE_REEL_ID",
                "severity": "error",
                "source": f"{rec_path.name}:{reel_id}",
                "message": f"Duplicate reel_id {reel_id!r} across recipes.",
            })
        seen_reel_ids[reel_id] = idx

        # Duplicate recipe shot check
        if shot_id:
            seen_recipe_shots[shot_id].append(reel_id)

        # Orphan recipe shot check:
        # Must match scene prefix, exist in known storyboard/rendered shots, AND have matching media file on disk
        shot_node = shot_by_id.get(shot_id)
        expected_media_rel: str | None = None
        if shot_node is not None:
            expected_media_rel = (
                shot_node["render_video"] if media_type == "video" else shot_node["render_image"]
            )

        prefix_ok = bool(scene_id and shot_id.startswith(f"{scene_id}-"))
        scene_match_ok = shot_node is not None and shot_node["scene_id"] == scene_id
        media_exists = bool(expected_media_rel and (film_dir / expected_media_rel).is_file())

        is_orphan = not (prefix_ok and scene_match_ok and media_exists)
        if is_orphan:
            orphan_recipe_shots.append(f"{reel_id}->{scene_id}/{shot_id}")
            reason_bits: list[str] = []
            if not prefix_ok:
                reason_bits.append(f"shot {shot_id!r} does not belong to scene {scene_id!r}")
            if shot_node is None:
                reason_bits.append(f"shot {shot_id!r} not found in FILM/scenes or FILM/renders")
            elif not scene_match_ok:
                reason_bits.append(f"shot {shot_id!r} belongs to {shot_node['scene_id']!r}, not {scene_id!r}")
            if not media_exists:
                reason_bits.append(f"required {media_type} render missing for {shot_id!r}")
            violations.append({
                "code": "ORPHAN_RECIPE_SHOT",
                "severity": "error",
                "source": f"{rec_path.name}:{reel_id}",
                "message": f"Orphan recipe shot ({'; '.join(reason_bits)}).",
            })
        else:
            shot_node["recipes"].append(reel_id)
            edges.append({"from": shot_id, "to": reel_id, "type": "SHOT_FEEDS_REEL"})

        # Resolve characters mentioned in recipe beats as well as shot metadata
        reel_char_ids = list(shot_node["character_ids"]) if shot_node else []
        for cid, cmeta in characters_raw.items():
            disp = str(cmeta.get("display_name") or "")
            tokens = [t for t in re.split(r"\s+", disp) if len(t) >= 3]
            if any(re.search(rf"\b{re.escape(tok)}\b", recipe_blob, re.IGNORECASE) for tok in tokens):
                if cid not in reel_char_ids:
                    reel_char_ids.append(cid)

        reel_nodes.append({
            "id": reel_id,
            "scene_id": scene_id,
            "shot_id": shot_id,
            "chapter_id": shot_node["chapter_id"] if shot_node else "UNLINKED",
            "media_type": media_type,
            "audio_mode": audio_mode,
            "target_render": expected_media_rel,
            "target_render_exists": media_exists,
            "orphan": is_orphan,
            "character_ids": reel_char_ids,
            "location_id": shot_node["location_id"] if shot_node else None,
        })

    for shot_id, rids in sorted(seen_recipe_shots.items()):
        if len(rids) > 1:
            duplicate_recipe_shots.append({"shot_id": shot_id, "reel_ids": rids})
            violations.append({
                "code": "DUPLICATE_RECIPE_SHOT",
                "severity": "error",
                "source": rec_path.name,
                "message": f"Duplicate recipe shot {shot_id!r} used by reels: {', '.join(rids)}.",
            })

    kora_ok = not any(
        v["code"] in ("CANON_KORA_RELATION_DRIFT", "CANON_KORA_LOCK_MISSING")
        for v in violations
    )
    chapters_ok = not any(
        v["code"] in (
            "CANON_BOOK_CHAPTER_STRUCTURE_INVALID",
            "CANON_CHAPTER_COUNT_MISMATCH",
            "CANON_CHAPTER_OUT_OF_RANGE",
            "SCENE_CHAPTER_UNLINKED",
        )
        for v in violations
    )
    zero_orphans_ok = len(orphan_recipe_shots) == 0
    zero_duplicates_ok = len(duplicate_recipe_shots) == 0 and len(duplicate_reel_ids) == 0

    covered_chapters = sorted({s["chapter_id"] for s in scene_nodes if s["chapter_id"] != "UNLINKED"})

    return {
        "schema_version": SCHEMA_VERSION,
        "tool": TOOL_NAME,
        "tool_version": TOOL_VERSION,
        "canon_version": CANON_VERSION,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "film_dir": film_dir.as_posix(),
        "world_tokens": wt_path.as_posix(),
        "recipes_file": rec_path.as_posix(),
        "canon_checks": {
            "kora_vega_partner": kora_ok,
            "chapter_count_15_plus_epilogue": chapters_ok,
            "zero_orphan_recipe_shots": zero_orphans_ok,
            "zero_duplicate_recipe_shots": zero_duplicates_ok,
            "book_on_disk_check": book_check,
        },
        "summary": {
            "canon_chapters_total": CANON_BOOK_CHAPTER_COUNT,
            "canon_has_epilogue": CANON_HAS_EPILOGUE,
            "chapters_with_scenes": len(covered_chapters),
            "covered_chapter_ids": covered_chapters,
            "scenes_total": len(scene_nodes),
            "shots_total": len(shot_nodes),
            "shots_rendered": sum(1 for s in shot_nodes if s["rendered"]),
            "reels_total": len(reel_nodes),
            "orphan_recipe_shots": len(orphan_recipe_shots),
            "duplicate_recipe_shots": len(duplicate_recipe_shots),
            "character_locks_total": len(character_nodes),
            "location_locks_total": len(location_nodes),
            "edges_total": len(edges),
            "violations_count": len(violations),
            "warnings_count": len(warnings),
            "status": "PASS" if not violations else "FAIL",
        },
        "violations": violations,
        "warnings": warnings,
        "nodes": {
            "chapters": chapters_nodes,
            "scenes": scene_nodes,
            "shots": shot_nodes,
            "reels": reel_nodes,
            "characters": character_nodes,
            "locations": location_nodes,
        },
        "edges": edges,
    }


def _mermaid_id(raw: str) -> str:
    """Convert any identifier into a safe Mermaid node ID."""
    return re.sub(r"[^A-Za-z0-9_]", "_", str(raw))


def _mermaid_label(text: str) -> str:
    """Escape double quotes and brackets for safe quoted Mermaid labels."""
    return str(text).replace('"', "'").replace("\n", " ")


def render_lineage_markdown(graph: Mapping[str, Any]) -> str:
    """Render a clean Markdown + Mermaid flowchart report from a lineage graph."""
    summary = graph["summary"]
    checks = graph["canon_checks"]
    nodes = graph["nodes"]

    def _badge(ok: bool) -> str:
        return "PASS" if ok else "FAIL"

    lines: list[str] = [
        "# Fractured Code (Canon v7.1) — Chapter-to-Shot Lineage Graph",
        "",
        f"- **Status:** `{summary['status']}`",
        f"- **Canon Version:** `{graph['canon_version']}` (15 chapters + epilogue; Kora Vega = partner)",
        f"- **Film Root:** `{graph['film_dir']}`",
        f"- **Recipes Plan:** `{graph['recipes_file']}`",
        "",
        "## Canon & Lineage Integrity Checks",
        "",
        "| Check | Result | Detail |",
        "|---|---|---|",
        f"| Kora Vega = Partner | `{_badge(checks['kora_vega_partner'])}` | Locked in `WORLD_TOKENS.json`; zero sister/sibling drift |",
        f"| Book 1 Structure (15 Ch. + Epilogue) | `{_badge(checks['chapter_count_15_plus_epilogue'])}` | {summary['canon_chapters_total']} chapters + epilogue ({summary['chapters_with_scenes']} covered by produced scenes) |",
        f"| Zero Orphan Recipe Shots | `{_badge(checks['zero_orphan_recipe_shots'])}` | {summary['orphan_recipe_shots']} orphans across {summary['reels_total']} recipes |",
        f"| Zero Duplicate Recipe Shots | `{_badge(checks['zero_duplicate_recipe_shots'])}` | {summary['duplicate_recipe_shots']} duplicate shot mappings |",
        "",
        "## Summary Metrics",
        "",
        "| Layer | Count |",
        "|---|---|",
        f"| Canon Chapters (+ Epilogue) | {summary['canon_chapters_total']} + 1 epilogue |",
        f"| Film Scenes (`FC-S01..FC-S08` + inserts) | {summary['scenes_total']} |",
        f"| Storyboard / Render Shots | {summary['shots_total']} ({summary['shots_rendered']} rendered on disk) |",
        f"| Reel Recipes (`REEL_RECIPES_Q1_2027.json`) | {summary['reels_total']} |",
        f"| `WORLD_TOKENS` Character Locks | {summary['character_locks_total']} |",
        f"| `WORLD_TOKENS` Location Locks | {summary['location_locks_total']} |",
        f"| Lineage Edges | {summary['edges_total']} |",
        "",
        "## Mermaid Lineage Diagram",
        "",
        "```mermaid",
        "flowchart LR",
        '  subgraph CANON["Canon v7.1 Book 1 (15 Chapters + Epilogue)"]',
    ]

    covered_ch_ids = set(summary["covered_chapter_ids"])
    for ch in nodes["chapters"]:
        if ch["id"] in covered_ch_ids:
            cid = _mermaid_id(ch["id"])
            lines.append(f'    {cid}["{_mermaid_label(ch["title"])}"]')
    lines.append('    CH05_15["Chapters 5-15 + Epilogue (Second-Half Planned)"]')
    lines.append("  end")

    lines.append('  subgraph SCENES["FILM Scenes (FC-S01..FC-S08)"]')
    for sc in nodes["scenes"]:
        sid = _mermaid_id(sc["id"])
        lbl = f'{sc["id"]}: {sc["title"]} ({sc["shots_rendered"]}/{sc["shots_total"]} rendered)'
        lines.append(f'    {sid}["{_mermaid_label(lbl)}"]')
    lines.append("  end")

    lines.append('  subgraph REELS["Q1 2027 Reel Recipes (Zero Orphan / Zero Dup)"]')
    for rl in nodes["reels"]:
        rid = _mermaid_id(rl["id"])
        lbl = f'{rl["id"]} [{rl["shot_id"]} | {rl["media_type"]} | {rl["audio_mode"]}]'
        lines.append(f'    {rid}["{_mermaid_label(lbl)}"]')
    lines.append("  end")

    lines.append('  subgraph TOKENS["WORLD_TOKENS.json Character & Location Locks"]')
    for ch_tok in nodes["characters"]:
        tid = _mermaid_id(f"CHAR_{ch_tok['id']}")
        role_note = " — partner" if ch_tok["id"] == "kora_vega" else ""
        lbl = f'{ch_tok["display_name"]}{role_note} ({ch_tok["lock_sheet_id"] or "ensemble"})'
        lines.append(f'    {tid}["{_mermaid_label(lbl)}"]')
    used_locs = sorted({
        lid
        for sc in nodes["scenes"]
        for lid in sc.get("location_ids", [])
    })
    for lid in used_locs:
        mid = _mermaid_id(f"LOC_{lid}")
        lines.append(f'    {mid}["LOC: {_mermaid_label(lid)}"]')
    lines.append("  end")

    # Edges: Chapter -> Scene
    for sc in nodes["scenes"]:
        if sc["chapter_id"] in covered_ch_ids:
            lines.append(f"  {_mermaid_id(sc['chapter_id'])} --> {_mermaid_id(sc['id'])}")
    # Edges: Scene -> Reel
    for rl in nodes["reels"]:
        if not rl["orphan"]:
            lines.append(f"  {_mermaid_id(rl['scene_id'])} --> {_mermaid_id(rl['id'])}")
    # Edges: Scene -> Character & Location locks
    for sc in nodes["scenes"]:
        sid = _mermaid_id(sc["id"])
        for cid in sc.get("character_ids", []):
            lines.append(f"  {sid} -.-> {_mermaid_id('CHAR_' + cid)}")
        for lid in sc.get("location_ids", []):
            lines.append(f"  {sid} -.-> {_mermaid_id('LOC_' + lid)}")

    lines.extend([
        "```",
        "",
        "## Reel-to-Chapter Traceability Table",
        "",
        "| Reel ID | Chapter | Scene | Shot | Media | Audio Mode | Characters | Location Lock | Render File |",
        "|---|---|---|---|---|---|---|---|---|",
    ])
    for rl in nodes["reels"]:
        chars_str = ", ".join(rl["character_ids"]) or "—"
        loc_str = rl["location_id"] or "—"
        render_str = f"`{rl['target_render']}`" if rl["target_render_exists"] else "MISSING"
        lines.append(
            f"| `{rl['id']}` | `{rl['chapter_id']}` | `{rl['scene_id']}` | `{rl['shot_id']}` "
            f"| {rl['media_type']} | `{rl['audio_mode']}` | {chars_str} | `{loc_str}` | {render_str} |"
        )

    if graph["violations"]:
        lines.extend(["", "## Violations", ""])
        for v in graph["violations"]:
            lines.append(f"- **[{v['code']}]** `{v['source']}`: {v['message']}")

    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI Interface
# ---------------------------------------------------------------------------

def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="visual_drift_preqc",
        description=(
            "Deterministic Visual-Drift Pre-QC Scanner & Chapter-to-Shot Lineage Graph "
            "(advisory badges only; never overwrites human QC verdicts)."
        ),
    )
    parser.add_argument(
        "--version",
        "-V",
        action="version",
        version=f"{TOOL_NAME} {TOOL_VERSION}",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # scan subcommand
    p_scan = sub.add_parser(
        "scan",
        help="Scan FILM media for aspect, audio, luma/motion, and WORLD_TOKENS palette drift.",
    )
    p_scan.add_argument(
        "--film-dir",
        type=Path,
        default=DEFAULT_FILM_DIR,
        help=f"FILM root or renders directory (default: {DEFAULT_FILM_DIR}).",
    )
    p_scan.add_argument(
        "--world-tokens",
        type=Path,
        default=None,
        help="Path to WORLD_TOKENS.json (defaults to <film-dir>/WORLD_TOKENS.json).",
    )
    p_scan.add_argument(
        "--recipes",
        type=Path,
        default=None,
        help="Optional path to REEL_RECIPES_Q1_2027.json for muted-reel target mapping.",
    )
    p_scan.add_argument(
        "--qc-manifest",
        type=Path,
        default=None,
        help="Optional qc_reviewer manifest JSON (read-only; human verdicts are NEVER overwritten).",
    )
    p_scan.add_argument(
        "--out-json",
        type=Path,
        default=None,
        help="Optional output path for deterministic Pre-QC JSON report.",
    )
    p_scan.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of media assets to scan in deterministic order.",
    )
    p_scan.add_argument(
        "--sample-frames",
        type=int,
        default=DEFAULT_SAMPLE_FRAMES,
        help=f"Number of representative frames per video (default: {DEFAULT_SAMPLE_FRAMES}).",
    )
    p_scan.add_argument(
        "--palette-threshold",
        type=float,
        default=DEFAULT_PALETTE_DRIFT_THRESHOLD,
        help=f"Mean nearest-palette RGB distance threshold (default: {DEFAULT_PALETTE_DRIFT_THRESHOLD}).",
    )
    p_scan.add_argument(
        "--media-type",
        choices=("all", "video", "image"),
        default="all",
        help="Filter scanned assets by media type (default: all).",
    )
    p_scan.add_argument(
        "--include-backups",
        action="store_true",
        help="Also scan _backup*/_pre_regen* directories inside FILM/renders.",
    )
    p_scan.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_SUBPROCESS_TIMEOUT_S,
        help=(
            f"Per-subprocess ffprobe/ffmpeg timeout in seconds "
            f"(default: {DEFAULT_SUBPROCESS_TIMEOUT_S}, max: {MAX_SUBPROCESS_TIMEOUT_S})."
        ),
    )
    p_scan.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero (1) if any asset has a drift/warning/missing/error advisory badge.",
    )

    # lineage subcommand
    p_lin = sub.add_parser(
        "lineage",
        help="Build and validate the Canon v7.1 Chapter-to-Shot Lineage Graph (JSON + Mermaid MD).",
    )
    p_lin.add_argument(
        "--film-dir",
        type=Path,
        default=DEFAULT_FILM_DIR,
        help=f"FILM root directory (default: {DEFAULT_FILM_DIR}).",
    )
    p_lin.add_argument(
        "--world-tokens",
        type=Path,
        default=None,
        help="Path to WORLD_TOKENS.json (defaults to <film-dir>/WORLD_TOKENS.json).",
    )
    p_lin.add_argument(
        "--recipes",
        type=Path,
        default=None,
        help="Path to REEL_RECIPES_Q1_2027.json (defaults to <film-dir>/plans/REEL_RECIPES_Q1_2027.json).",
    )
    p_lin.add_argument(
        "--book-dir",
        type=Path,
        default=None,
        help="Optional BOOK_01_FRACTURED_CODE directory (auto-detected if sibling of FILM/).",
    )
    p_lin.add_argument(
        "--out-json",
        type=Path,
        default=None,
        help="Optional output path for Lineage Graph JSON.",
    )
    p_lin.add_argument(
        "--out-md",
        type=Path,
        default=None,
        help="Optional output path for Mermaid/Markdown Lineage Graph report.",
    )
    p_lin.add_argument(
        "--strict",
        action="store_true",
        help="Fail (exit 1) on warnings in addition to violations.",
    )
    return parser


def _resolve_world_tokens_path(film_dir: Path, explicit: Path | None) -> Path:
    if explicit is not None:
        return explicit
    local = film_dir / DEFAULT_WORLD_TOKENS_NAME
    if local.is_symlink() or local.is_file():
        return local
    fallback = DEFAULT_FILM_DIR / DEFAULT_WORLD_TOKENS_NAME
    if fallback.is_file():
        return fallback
    return local


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
        return 0 if code == 0 else 2

    if args.command == "scan":
        try:
            _validate_dir_nofollow(args.film_dir, "--film-dir")
            if args.out_json is not None:
                _validate_output_path_nofollow(args.out_json, "--out-json")
            wt_path = _resolve_world_tokens_path(args.film_dir, args.world_tokens)
            qc_manifest: dict[str, Any] | None = None
            if args.qc_manifest is not None:
                try:
                    qc_raw = _read_text_nofollow(args.qc_manifest, "--qc-manifest")
                except FileNotFoundError:
                    print(f"Error: QC manifest not found: {args.qc_manifest}", file=sys.stderr)
                    return 2
                try:
                    qc_manifest = json.loads(qc_raw)
                except json.JSONDecodeError as exc:
                    print(f"Error: invalid QC manifest JSON: {exc}", file=sys.stderr)
                    return 2

            report = scan_film_directory(
                args.film_dir,
                wt_path,
                recipes_path=args.recipes,
                qc_manifest=qc_manifest,
                limit=args.limit,
                include_backups=args.include_backups,
                media_type_filter=args.media_type,
                sample_frames=max(1, args.sample_frames),
                palette_drift_threshold=args.palette_threshold,
                subprocess_timeout_s=args.timeout,
            )

            if args.out_json is not None:
                _atomic_write_text(
                    args.out_json,
                    json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                    label="--out-json",
                )
        except (FileNotFoundError, ValueError, OSError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2

        s = report["summary"]
        print(
            f"[preqc:scan] scanned={s['total_scanned']} ok={s['ok']} "
            f"advisory_warnings={s['advisory_warnings']} missing={s['missing']} "
            f"errors={s['errors']} mean_score={s['mean_advisory_score']} "
            f"badges={s['badge_counts']}"
        )
        if args.strict and (s["advisory_warnings"] > 0 or s["missing"] > 0 or s["errors"] > 0):
            return 1
        return 0

    if args.command == "lineage":
        try:
            _validate_dir_nofollow(args.film_dir, "--film-dir")
            if args.out_json is not None:
                _validate_output_path_nofollow(args.out_json, "--out-json")
            if args.out_md is not None:
                _validate_output_path_nofollow(args.out_md, "--out-md")
            wt_path = _resolve_world_tokens_path(args.film_dir, args.world_tokens)
            graph = build_lineage_graph(
                args.film_dir,
                world_tokens_path=wt_path,
                recipes_path=args.recipes,
                book_dir=args.book_dir,
            )

            if args.out_json is not None:
                _atomic_write_text(
                    args.out_json,
                    json.dumps(graph, indent=2, ensure_ascii=False) + "\n",
                    label="--out-json",
                )
            if args.out_md is not None:
                _atomic_write_text(
                    args.out_md,
                    render_lineage_markdown(graph),
                    label="--out-md",
                )
        except (FileNotFoundError, ValueError, OSError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2

        s = graph["summary"]
        c = graph["canon_checks"]
        print(
            f"[preqc:lineage] status={s['status']} chapters={s['chapters_with_scenes']}/{s['canon_chapters_total']}+epilogue "
            f"scenes={s['scenes_total']} shots={s['shots_rendered']}/{s['shots_total']} "
            f"reels={s['reels_total']} orphans={s['orphan_recipe_shots']} "
            f"duplicates={s['duplicate_recipe_shots']} kora_partner={c['kora_vega_partner']} "
            f"violations={s['violations_count']} warnings={s['warnings_count']}"
        )
        if s["violations_count"] > 0:
            return 1
        if args.strict and s["warnings_count"] > 0:
            return 1
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
