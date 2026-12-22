#!/usr/bin/env python3
"""Shortform 9:16 Video Assembly & Subtitles Helper for The Neural Wars.

Python stdlib + ffmpeg wrapper tuned for vertical 9:16 (1080x1920, H.264
yuv420p) muted-first shortform reels (TikTok / Instagram Reels / YouTube Shorts):
  - First-class `--dry-run` mode that validates inputs + SRT/beat timings and
    emits deterministic `ffmpeg` argv arrays (JSON or shell-escaped) without
    requiring re-encoding in CI.
  - Real SRT parser & validator (syntax, non-positive durations, overlaps,
    and >42 chars/line readability warnings).
  - Beat JSON (`[{"start": 0.0, "end": 2.4, "text": "..."}]`) to canonical
    SRT generator with smart line wrapping.
  - Optional SRT/ASS burn-in with vertical safe margins, optional instrumental
    audio-bed mux with fade-in/fade-out, optional hook title card overlay, and
    optional 'Made with AI' disclosure badge.

Exit codes:
  0 = success / valid
  1 = validation failure or ffmpeg execution failure
  2 = invalid CLI usage or missing input file
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import math
import re
import shlex
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import unquote, urlparse

TOOL_NAME = "neural-wars-shortform-assembler"
TOOL_VERSION = "1.1.0"

DEFAULT_WIDTH = 1080
DEFAULT_HEIGHT = 1920
DEFAULT_FPS = 30
DEFAULT_CRF = 18
DEFAULT_PRESET = "medium"
DEFAULT_TIMEOUT_S = 600.0
DEFAULT_MAX_CHARS_PER_LINE = 42
DEFAULT_MAX_LINES = 2
DEFAULT_MAX_CPS = 22.0
DEFAULT_STILL_DURATION_S = 8.0
DEFAULT_KEN_BURNS_MOTION = "zoom-in"
DEFAULT_KEN_BURNS_ZOOM = 0.12
DEFAULT_END_CARD_TITLE = "READ CHAPTER 1 FREE — 2027"
DEFAULT_END_CARD_URL = "goalworld.fun/reader"
DEFAULT_END_CARD_DURATION_S = 2.5

VALID_X264_PRESETS = frozenset({
    "ultrafast",
    "superfast",
    "veryfast",
    "faster",
    "fast",
    "medium",
    "slow",
    "slower",
    "veryslow",
    "placebo",
})
VALID_SUBTITLE_EXTS = frozenset({".srt", ".ass", ".ssa"})
VALID_STILL_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp"})
VALID_VIDEO_EXTS = frozenset({".mp4", ".webm", ".mov", ".m4v"})
VALID_KEN_BURNS_MOTIONS = frozenset({"zoom-in", "zoom-out", "pan-left", "pan-right"})
ALLOWED_BATCH_VERDICTS = frozenset({"PASS", "PASS_WITH_NOTES"})
FORBIDDEN_BATCH_VERDICTS = frozenset({"FAIL"})
VALID_RECIPE_AUDIO_MODES = frozenset({"muted", "bed"})
VALID_BATCH_AUDIO_OVERRIDES = frozenset({"recipe", "muted", "bed"})

SAFE_REEL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$")
FORBIDDEN_VOICE_PATH_RE = re.compile(
    r"(?:^|[_\-/\\])(ai[_-]?voice|tts|voiceover|elevenlabs|synthetic[_-]?voice|cloned[_-]?voice)(?:[_\-.]|$)",
    re.IGNORECASE,
)
FORBIDDEN_VOICE_RECIPE_KEYS = frozenset({
    "ai_voice",
    "tts",
    "tts_engine",
    "voice_model",
    "voiceover",
    "voiceover_path",
    "synthetic_voice",
    "narration_audio",
})

# Safe-margin ASS force_style for 1080x1920 TikTok/Reels/Shorts
# (keeps captions above bottom platform chrome & clear of right-side action rail)
DEFAULT_SRT_FORCE_STYLE = (
    "FontName=DejaVu Sans,FontSize=15,PrimaryColour=&H00FFFFFF,"
    "OutlineColour=&H00000000,BackColour=&H80000000,BorderStyle=1,"
    "Outline=2,Shadow=1,Bold=1,Alignment=2,MarginV=52,MarginL=24,MarginR=24"
)

SRT_TIME_RE = (
    r"(?P<h>\d{2}):(?P<m>[0-5]\d):(?P<s>[0-5]\d)[,.](?P<ms>\d{3})"
)


@dataclasses.dataclass(frozen=True)
class SubtitleCue:
    index: int
    start_s: float
    end_s: float
    text: str

    @property
    def duration_s(self) -> float:
        return round(self.end_s - self.start_s, 6)

    @property
    def lines(self) -> list[str]:
        return [ln for ln in self.text.splitlines()]

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "start_s": round(self.start_s, 3),
            "end_s": round(self.end_s, 3),
            "duration_s": round(self.duration_s, 3),
            "text": self.text,
        }


@dataclasses.dataclass
class SrtValidationResult:
    valid: bool
    cue_count: int
    total_duration_s: float
    errors: list[str]
    warnings: list[str]
    cues: list[SubtitleCue]

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "cue_count": self.cue_count,
            "total_duration_s": round(self.total_duration_s, 3),
            "error_count": len(self.errors),
            "warning_count": len(self.warnings),
            "errors": list(self.errors),
            "warnings": list(self.warnings),
            "cues": [c.to_dict() for c in self.cues],
        }


# ---------------------------------------------------------------------------
# SRT parsing, validation & beat conversion
# ---------------------------------------------------------------------------

def format_srt_timestamp(seconds: float) -> str:
    """Format non-negative finite seconds as canonical SRT timestamp `HH:MM:SS,mmm`."""
    if isinstance(seconds, bool) or not math.isfinite(seconds) or seconds < 0:
        raise ValueError(f"Timestamp must be a finite non-negative number: {seconds!r}")
    total_ms = int(round(seconds * 1000.0))
    ms = total_ms % 1000
    total_sec = total_ms // 1000
    sec = total_sec % 60
    total_min = total_sec // 60
    minute = total_min % 60
    hour = total_min // 60
    return f"{hour:02d}:{minute:02d}:{sec:02d},{ms:03d}"


def parse_srt_timestamp(raw: str) -> float:
    m = re.fullmatch(SRT_TIME_RE, raw.strip())
    if not m:
        raise ValueError(f"Invalid SRT timestamp: {raw!r}")
    hours = int(m.group("h"))
    minutes = int(m.group("m"))
    secs = int(m.group("s"))
    ms = int(m.group("ms"))
    return hours * 3600.0 + minutes * 60.0 + secs + (ms / 1000.0)


def parse_srt(content: str) -> tuple[list[SubtitleCue], list[str]]:
    """Parse SRT content into SubtitleCue objects plus syntax errors."""
    cleaned = content.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not cleaned:
        return [], ["SRT content is empty."]

    blocks = re.split(r"\n{2,}", cleaned)
    cues: list[SubtitleCue] = []
    errors: list[str] = []

    for block_num, block in enumerate(blocks, start=1):
        lines = [ln.rstrip() for ln in block.split("\n")]
        if len(lines) < 2:
            errors.append(f"Block {block_num}: malformed SRT block (fewer than 2 lines).")
            continue

        # Index line
        idx_raw = lines[0].strip()
        if not idx_raw.isdigit():
            errors.append(f"Block {block_num}: invalid cue index {idx_raw!r}.")
            cue_idx = block_num
        else:
            cue_idx = int(idx_raw)

        # Timing line
        time_line = lines[1].strip()
        if "-->" not in time_line:
            errors.append(f"Block {block_num}: missing '-->' timing arrow in {time_line!r}.")
            continue
        parts = [p.strip() for p in time_line.split("-->", 1)]
        # Strip optional positioning metadata after end timestamp
        end_token = parts[1].split()[0] if parts[1] else ""
        try:
            start_s = parse_srt_timestamp(parts[0])
            end_s = parse_srt_timestamp(end_token)
        except ValueError as exc:
            errors.append(f"Block {block_num}: {exc}")
            continue

        text_lines = lines[2:]
        text = "\n".join(text_lines).strip()
        if not text:
            errors.append(f"Cue {cue_idx}: empty subtitle text.")

        cues.append(SubtitleCue(index=cue_idx, start_s=start_s, end_s=end_s, text=text))

    return cues, errors


def validate_srt(
    content: str,
    *,
    max_chars_per_line: int = DEFAULT_MAX_CHARS_PER_LINE,
    max_lines: int = DEFAULT_MAX_LINES,
    max_cps: float = DEFAULT_MAX_CPS,
) -> SrtValidationResult:
    """Parse and validate an SRT transcript for timing integrity and readability."""
    cues, errors = parse_srt(content)
    warnings: list[str] = []

    prev_cue: SubtitleCue | None = None
    for pos, cue in enumerate(cues, start=1):
        if cue.index != pos:
            warnings.append(
                f"Cue {pos}: non-sequential index {cue.index} (expected {pos})."
            )
        if cue.end_s <= cue.start_s:
            errors.append(
                f"Cue {cue.index}: end timestamp ({cue.end_s:.3f}s) must be greater than "
                f"start timestamp ({cue.start_s:.3f}s)."
            )
        if prev_cue is not None and cue.start_s < prev_cue.end_s:
            errors.append(
                f"Cue {cue.index}: overlaps previous cue {prev_cue.index} "
                f"({cue.start_s:.3f}s < {prev_cue.end_s:.3f}s)."
            )

        cue_lines = cue.lines
        if len(cue_lines) > max_lines:
            warnings.append(
                f"Cue {cue.index}: {len(cue_lines)} lines exceeds recommended max {max_lines}."
            )
        for line_i, ln in enumerate(cue_lines, start=1):
            if len(ln) > max_chars_per_line:
                warnings.append(
                    f"Cue {cue.index} line {line_i}: {len(ln)} chars exceeds "
                    f"readability limit of {max_chars_per_line} chars ({ln!r})."
                )

        if cue.duration_s > 0 and cue.text:
            char_count = len(cue.text.replace("\n", " "))
            cps = char_count / cue.duration_s
            if cps > max_cps:
                warnings.append(
                    f"Cue {cue.index}: reading speed {cps:.1f} chars/sec exceeds "
                    f"recommended {max_cps:.1f} chars/sec."
                )

        prev_cue = cue

    total_duration = max((c.end_s for c in cues), default=0.0)
    return SrtValidationResult(
        valid=len(errors) == 0 and len(cues) > 0,
        cue_count=len(cues),
        total_duration_s=total_duration,
        errors=errors,
        warnings=warnings,
        cues=cues,
    )


def _parse_finite_float(raw: Any, field: str, beat_idx: int) -> float:
    if isinstance(raw, bool) or raw is None or isinstance(raw, (list, dict)):
        raise ValueError(f"Beat #{beat_idx}: '{field}' must be a finite number (got {raw!r}).")
    try:
        val = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Beat #{beat_idx}: invalid '{field}' value {raw!r}.") from exc
    if not math.isfinite(val):
        raise ValueError(f"Beat #{beat_idx}: '{field}' must be finite (got {raw!r}).")
    return val


def beats_to_cues(
    beats_payload: Any,
    *,
    wrap_chars: int | None = DEFAULT_MAX_CHARS_PER_LINE,
) -> list[SubtitleCue]:
    """Convert beat JSON list `[{"start": 0.0, "end": 2.4, "text": "..."}]` to SubtitleCues."""
    if wrap_chars is not None and wrap_chars < 0:
        raise ValueError(f"wrap_chars must be non-negative (got {wrap_chars}).")

    if isinstance(beats_payload, dict) and isinstance(beats_payload.get("beats"), list):
        items = beats_payload["beats"]
    elif isinstance(beats_payload, list):
        items = beats_payload
    else:
        raise ValueError("Beats JSON must be a list of objects or {'beats': [...]}.")

    if not items:
        raise ValueError("Beats list cannot be empty.")

    cues: list[SubtitleCue] = []
    prev_end: float | None = None
    for idx, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Beat #{idx} must be a JSON object.")
        if "start" not in item or "end" not in item or "text" not in item:
            raise ValueError(f"Beat #{idx} requires 'start', 'end', and 'text' keys.")

        start_s = _parse_finite_float(item["start"], "start", idx)
        end_s = _parse_finite_float(item["end"], "end", idx)
        text_val = item["text"]
        if not isinstance(text_val, str):
            raise ValueError(f"Beat #{idx}: 'text' must be a string.")
        raw_text = text_val.strip()

        if start_s < 0:
            raise ValueError(f"Beat #{idx}: start time ({start_s}) cannot be negative.")
        if end_s <= start_s:
            raise ValueError(f"Beat #{idx}: end ({end_s}) must be greater than start ({start_s}).")
        if prev_end is not None and start_s < prev_end:
            raise ValueError(
                f"Beat #{idx}: overlaps previous beat ({start_s:.3f}s < {prev_end:.3f}s)."
            )
        if not raw_text:
            raise ValueError(f"Beat #{idx}: text cannot be empty.")

        if wrap_chars and wrap_chars > 0:
            wrapped_lines: list[str] = []
            for para in raw_text.splitlines():
                para_s = para.strip()
                if para_s:
                    wrapped_lines.extend(
                        textwrap.wrap(
                            para_s,
                            width=wrap_chars,
                            break_long_words=False,
                            break_on_hyphens=False,
                        )
                    )
            final_text = "\n".join(wrapped_lines)
        else:
            final_text = raw_text

        cues.append(SubtitleCue(index=idx, start_s=start_s, end_s=end_s, text=final_text))
        prev_end = end_s

    return cues


def cues_to_srt(cues: Sequence[SubtitleCue]) -> str:
    """Serialize SubtitleCue items into canonical SRT format."""
    blocks: list[str] = []
    for pos, cue in enumerate(cues, start=1):
        start_ts = format_srt_timestamp(cue.start_s)
        end_ts = format_srt_timestamp(cue.end_s)
        blocks.append(f"{pos}\n{start_ts} --> {end_ts}\n{cue.text}")
    return "\n\n".join(blocks) + "\n"


# ---------------------------------------------------------------------------
# Media probing (ffprobe) & FFmpeg filter escaping / command builder
# ---------------------------------------------------------------------------

class MediaProbeError(RuntimeError):
    """Raised when ffprobe is unavailable, fails, times out, or returns invalid output."""


def probe_media(
    path: Path,
    *,
    ffprobe_bin: str = "ffprobe",
    timeout_s: float = 15.0,
) -> dict[str, Any]:
    """Inspect media streams and duration via ffprobe."""
    if not path.is_file():
        raise MediaProbeError(f"Media file not found: {path}")
    if path.stat().st_size == 0:
        raise MediaProbeError(f"Media file is empty (0 bytes): {path}")
    if shutil.which(ffprobe_bin) is None:
        raise MediaProbeError(f"'{ffprobe_bin}' executable not found on PATH.")

    cmd = [
        ffprobe_bin,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired as exc:
        raise MediaProbeError(f"ffprobe timed out after {timeout_s:.1f}s on {path}") from exc
    except OSError as exc:
        raise MediaProbeError(f"Failed to launch '{ffprobe_bin}': {exc}") from exc

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise MediaProbeError(
            f"ffprobe failed (exit {proc.returncode}) on {path}: {detail or 'unknown error'}"
        )

    try:
        payload = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise MediaProbeError(f"ffprobe returned invalid JSON for {path}: {exc}") from exc

    streams = payload.get("streams")
    if not isinstance(streams, list):
        raise MediaProbeError(f"ffprobe output missing 'streams' list for {path}")

    video_stream = next(
        (s for s in streams if isinstance(s, dict) and s.get("codec_type") == "video"),
        None,
    )
    audio_stream = next(
        (s for s in streams if isinstance(s, dict) and s.get("codec_type") == "audio"),
        None,
    )

    duration_s: float | None = None
    fmt = payload.get("format") if isinstance(payload.get("format"), dict) else {}
    raw_dur = fmt.get("duration") or (video_stream or {}).get("duration")
    if raw_dur is not None:
        try:
            dval = float(raw_dur)
            if math.isfinite(dval) and dval > 0:
                duration_s = round(dval, 3)
        except (TypeError, ValueError):
            pass

    return {
        "has_video": video_stream is not None,
        "has_audio": audio_stream is not None,
        "width": int(video_stream["width"]) if video_stream and video_stream.get("width") else None,
        "height": int(video_stream["height"]) if video_stream and video_stream.get("height") else None,
        "codec_name": str(video_stream.get("codec_name") or "") if video_stream else "",
        "duration_s": duration_s,
    }


def escape_ffmpeg_filter_path(path: Path) -> str:
    """Escape a filesystem path for single-quoted ffmpeg filter arguments (subtitles/ass/fontfile)."""
    s = path.as_posix()
    s = s.replace("\\", "\\\\")
    s = s.replace(":", "\\:")
    # Two-level quote escape for single-quoted ffmpeg filter filename option
    s = s.replace("'", "'\\\\\\''")
    return s


def escape_drawtext(text: str) -> str:
    """Escape text for single-quoted ffmpeg drawtext filter values."""
    s = text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    s = s.replace("\\", "\\\\")
    s = s.replace(":", r"\:")
    s = s.replace("%", r"\%")
    s = s.replace(",", r"\,")
    s = s.replace(";", r"\;")
    # Two-level quote escape for single-quoted ffmpeg drawtext text option
    s = s.replace("'", "'\\\\\\''")
    return s


def is_still_image_path(path: Path) -> bool:
    """Return True when path has a supported still-image extension (.png/.jpg/.jpeg/.webp)."""
    return path.suffix.lower() in VALID_STILL_IMAGE_EXTS


def _even_int(val: float) -> int:
    n = max(2, int(round(val)))
    return n if n % 2 == 0 else n + 1


def _assert_no_ai_voice_audio_path(audio_path: Path | None) -> None:
    """Reject audio paths whose filename/segments indicate synthetic AI voice or TTS."""
    if audio_path is None:
        return
    if FORBIDDEN_VOICE_PATH_RE.search(audio_path.as_posix()):
        raise ValueError(
            f"Audio path rejected by strict no-AI-voice policy ({audio_path}); "
            "only instrumental procedural WAV beds or muted (-an) reels are permitted."
        )


def _build_ken_burns_vf(
    *,
    width: int,
    height: int,
    fps: int,
    duration_s: float,
    fit: str,
    motion: str,
    zoom_amount: float,
) -> list[str]:
    """Build deterministic 9:16 still-image Ken Burns zoompan filter steps."""
    if motion not in VALID_KEN_BURNS_MOTIONS:
        raise ValueError(
            f"Unsupported Ken Burns motion {motion!r}; choose from {sorted(VALID_KEN_BURNS_MOTIONS)}."
        )
    if not math.isfinite(zoom_amount) or zoom_amount < 0.0 or zoom_amount > 0.5:
        raise ValueError(
            f"Ken Burns zoom_amount must be finite in [0.0, 0.5] (got {zoom_amount!r})."
        )

    # Upscale working canvas to 1.5x output for smooth subpixel Ken Burns motion
    work_w = _even_int(width * 1.5)
    work_h = _even_int(height * 1.5)
    frames = max(1, int(round(duration_s * fps)))
    denom = max(1, frames - 1)
    z_max = 1.0 + zoom_amount

    parts: list[str] = []
    if fit == "cover":
        parts.append(f"scale={work_w}:{work_h}:force_original_aspect_ratio=increase")
        parts.append(f"crop={work_w}:{work_h}")
    else:
        parts.append(f"scale={work_w}:{work_h}:force_original_aspect_ratio=decrease")
        parts.append(
            f"pad={work_w}:{work_h}:(ow-iw)/2:(oh-ih)/2:color=0x07080d"
        )

    if motion == "zoom-in":
        z_expr = f"1.0+{zoom_amount:.4f}*min(1,on/{denom})"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif motion == "zoom-out":
        z_expr = f"{z_max:.4f}-{zoom_amount:.4f}*min(1,on/{denom})"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif motion == "pan-right":
        z_pan = max(1.06, z_max)
        z_expr = f"{z_pan:.4f}"
        x_expr = f"(iw-iw/zoom)*min(1,on/{denom})"
        y_expr = "ih/2-(ih/zoom/2)"
    else:  # pan-left
        z_pan = max(1.06, z_max)
        z_expr = f"{z_pan:.4f}"
        x_expr = f"(iw-iw/zoom)*(1-min(1,on/{denom}))"
        y_expr = "ih/2-(ih/zoom/2)"

    parts.append(
        f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':"
        f"d={frames}:s={width}x{height}:fps={fps}"
    )
    parts.append("setsar=1")
    return parts


@dataclasses.dataclass
class AssemblySpec:
    input_video: Path
    output_video: Path
    width: int = DEFAULT_WIDTH
    height: int = DEFAULT_HEIGHT
    fps: int = DEFAULT_FPS
    crf: int = DEFAULT_CRF
    preset: str = DEFAULT_PRESET
    fit: str = "cover"  # "cover" (scale+crop) or "contain" (scale+pad)
    duration_s: float | None = None
    is_still_image: bool | None = None
    ken_burns_motion: str = DEFAULT_KEN_BURNS_MOTION
    ken_burns_zoom: float = DEFAULT_KEN_BURNS_ZOOM
    subtitles_path: Path | None = None
    srt_force_style: str = DEFAULT_SRT_FORCE_STYLE
    audio_bed: Path | None = None
    loop_audio_bed: bool = True
    audio_volume: float = 0.85
    audio_fade_in_s: float = 0.5
    audio_fade_out_s: float = 1.2
    keep_source_audio: bool = False
    hook_title: str = ""
    hook_subtitle: str = ""
    hook_duration_s: float = 2.5
    hook_font: str = ""
    end_card: bool = False
    end_card_title: str = DEFAULT_END_CARD_TITLE
    end_card_url: str = DEFAULT_END_CARD_URL
    end_card_duration_s: float = DEFAULT_END_CARD_DURATION_S
    ai_disclosure_badge: bool = False
    overwrite: bool = False
    ffmpeg_bin: str = "ffmpeg"


def build_ffmpeg_command(spec: AssemblySpec) -> list[str]:
    """Construct a deterministic ffmpeg argv list for 9:16 vertical shortform delivery."""
    if spec.fit not in ("cover", "contain"):
        raise ValueError(f"Unsupported fit mode: {spec.fit!r}")
    if spec.width <= 0 or spec.height <= 0:
        raise ValueError("Output width and height must be positive integers.")
    if spec.width % 2 != 0 or spec.height % 2 != 0:
        raise ValueError(
            f"Output width ({spec.width}) and height ({spec.height}) must be even integers for yuv420p H.264."
        )
    if spec.fps <= 0:
        raise ValueError("FPS must be positive.")
    if not (0 <= spec.crf <= 51):
        raise ValueError(f"CRF must be between 0 and 51 (got {spec.crf}).")
    if spec.preset not in VALID_X264_PRESETS:
        raise ValueError(
            f"Unsupported x264 preset {spec.preset!r}; choose from {sorted(VALID_X264_PRESETS)}."
        )
    if not math.isfinite(spec.audio_volume) or spec.audio_volume < 0:
        raise ValueError(f"Audio volume must be finite and >= 0 (got {spec.audio_volume}).")
    if not math.isfinite(spec.audio_fade_in_s) or spec.audio_fade_in_s < 0:
        raise ValueError(f"Audio fade-in must be finite and >= 0 (got {spec.audio_fade_in_s}).")
    if not math.isfinite(spec.audio_fade_out_s) or spec.audio_fade_out_s < 0:
        raise ValueError(f"Audio fade-out must be finite and >= 0 (got {spec.audio_fade_out_s}).")
    if spec.duration_s is not None and (not math.isfinite(spec.duration_s) or spec.duration_s <= 0):
        raise ValueError("Duration must be a finite positive number.")
    if spec.hook_subtitle.strip() and not spec.hook_title.strip():
        raise ValueError("--hook-subtitle requires --hook-title.")
    if spec.hook_title.strip() and (not math.isfinite(spec.hook_duration_s) or spec.hook_duration_s <= 0):
        raise ValueError("Hook duration must be a finite positive number.")
    if spec.end_card:
        if not spec.end_card_url.strip():
            raise ValueError("End-card URL cannot be empty when end_card is enabled.")
        if not math.isfinite(spec.end_card_duration_s) or spec.end_card_duration_s <= 0:
            raise ValueError("End-card duration must be a finite positive number.")
    if spec.audio_bed is not None and spec.keep_source_audio:
        raise ValueError("Cannot combine --audio-bed with --keep-source-audio; choose one.")
    _assert_no_ai_voice_audio_path(spec.audio_bed)

    is_still = (
        spec.is_still_image
        if spec.is_still_image is not None
        else is_still_image_path(spec.input_video)
    )
    if is_still and spec.keep_source_audio:
        raise ValueError(
            "Still image inputs have no source audio; omit --keep-source-audio or supply an instrumental --audio-bed."
        )

    effective_duration: float | None = spec.duration_s
    if is_still and effective_duration is None:
        effective_duration = DEFAULT_STILL_DURATION_S

    if spec.input_video.resolve() == spec.output_video.resolve():
        raise ValueError("Output video path cannot be the same as input video path.")
    if spec.audio_bed is not None and spec.audio_bed.resolve() == spec.output_video.resolve():
        raise ValueError("Output video path cannot be the same as audio bed path.")
    if spec.subtitles_path is not None and spec.subtitles_path.resolve() == spec.output_video.resolve():
        raise ValueError("Output video path cannot be the same as subtitles path.")

    overwrite_flag = "-y" if spec.overwrite else "-n"
    cmd: list[str] = [spec.ffmpeg_bin, overwrite_flag, "-hide_banner", "-loglevel", "error"]
    cmd.extend(["-i", str(spec.input_video)])

    if spec.audio_bed is not None:
        if spec.loop_audio_bed:
            cmd.extend(["-stream_loop", "-1"])
        cmd.extend(["-i", str(spec.audio_bed)])

    # Build deterministic video filter chain
    vf_parts: list[str] = []
    if is_still:
        assert effective_duration is not None
        vf_parts.extend(
            _build_ken_burns_vf(
                width=spec.width,
                height=spec.height,
                fps=spec.fps,
                duration_s=effective_duration,
                fit=spec.fit,
                motion=spec.ken_burns_motion,
                zoom_amount=spec.ken_burns_zoom,
            )
        )
    else:
        if spec.fit == "cover":
            vf_parts.append(
                f"scale={spec.width}:{spec.height}:force_original_aspect_ratio=increase"
            )
            vf_parts.append(f"crop={spec.width}:{spec.height}")
        else:
            vf_parts.append(
                f"scale={spec.width}:{spec.height}:force_original_aspect_ratio=decrease"
            )
            vf_parts.append(
                f"pad={spec.width}:{spec.height}:(ow-iw)/2:(oh-ih)/2:color=0x07080d"
            )

        vf_parts.append(f"fps={spec.fps}")
        vf_parts.append("setsar=1")

    font_opt = (
        f"fontfile='{escape_ffmpeg_filter_path(Path(spec.hook_font))}':"
        if spec.hook_font
        else ""
    )

    # Optional hook title card overlay (upper safe zone for vertical social feeds)
    if spec.hook_title.strip():
        title_esc = escape_drawtext(spec.hook_title.strip())
        vf_parts.append(
            f"drawtext={font_opt}text='{title_esc}':"
            "fontsize=56:fontcolor=0xFFD700:borderw=3:bordercolor=0x000000:"
            "box=1:boxcolor=0x07080d@0.72:boxborderw=18:"
            f"x=(w-text_w)/2:y=h*0.18:enable='between(t,0,{spec.hook_duration_s:.2f})'"
        )
        if spec.hook_subtitle.strip():
            sub_esc = escape_drawtext(spec.hook_subtitle.strip())
            vf_parts.append(
                f"drawtext={font_opt}text='{sub_esc}':"
                "fontsize=32:fontcolor=0xEEF1F8:borderw=2:bordercolor=0x000000:"
                "box=1:boxcolor=0x07080d@0.65:boxborderw=12:"
                f"x=(w-text_w)/2:y=h*0.18+84:enable='between(t,0,{spec.hook_duration_s:.2f})'"
            )

    # Optional clean end-card overlay (Fractured Code obsidian + copper-gold band -> goalworld.fun/reader)
    if spec.end_card:
        if effective_duration is not None:
            end_start = max(0.0, effective_duration - spec.end_card_duration_s)
        else:
            end_start = max(3.0, spec.hook_duration_s + 0.5 if spec.hook_title.strip() else 3.0)
        url_esc = escape_drawtext(spec.end_card_url.strip())
        vf_parts.append(
            f"drawbox=x=0:y=ih*0.38:w=iw:h=ih*0.24:color=0x07080d@0.82:t=fill:enable='gte(t,{end_start:.2f})'"
        )
        vf_parts.append(
            f"drawbox=x=iw*0.18:y=ih*0.38:w=iw*0.64:h=4:color=0xB87333@0.95:t=fill:enable='gte(t,{end_start:.2f})'"
        )
        if spec.end_card_title.strip():
            ec_title_esc = escape_drawtext(spec.end_card_title.strip())
            vf_parts.append(
                f"drawtext={font_opt}text='{ec_title_esc}':"
                "fontsize=42:fontcolor=0xFFD700:borderw=2:bordercolor=0x000000:"
                f"x=(w-text_w)/2:y=h*0.44:enable='gte(t,{end_start:.2f})'"
            )
            url_y = "h*0.51"
        else:
            url_y = "h*0.48"
        vf_parts.append(
            f"drawtext={font_opt}text='{url_esc}':"
            "fontsize=44:fontcolor=0xEEF1F8:borderw=2:bordercolor=0x000000:"
            f"x=(w-text_w)/2:y={url_y}:enable='gte(t,{end_start:.2f})'"
        )

    # Optional subtle 'Made with AI' disclosure watermark (mandatory on batch reels)
    if spec.ai_disclosure_badge:
        vf_parts.append(
            f"drawtext={font_opt}text='Made with AI':"
            "fontsize=24:fontcolor=0xEEF1F8@0.90:borderw=2:bordercolor=0x000000@0.85:"
            "box=1:boxcolor=0x07080d@0.55:boxborderw=8:"
            "x=48:y=110"
        )

    # Optional subtitle burn-in (.srt or .ass)
    if spec.subtitles_path is not None:
        ext = spec.subtitles_path.suffix.lower()
        sub_escaped = escape_ffmpeg_filter_path(spec.subtitles_path)
        if ext == ".ass":
            vf_parts.append(f"ass='{sub_escaped}'")
        else:
            style_escaped = spec.srt_force_style.replace("'", r"\'")
            vf_parts.append(
                f"subtitles='{sub_escaped}':force_style='{style_escaped}'"
            )

    if is_still:
        # Force TV-range yuv420p (prevents deprecated yuvj420p from RGB/JPEG still sources)
        vf_parts.append("format=yuv420p")

    cmd.extend(["-vf", ",".join(vf_parts)])

    if effective_duration is not None:
        if effective_duration <= 0:
            raise ValueError("Duration must be positive.")
        cmd.extend(["-t", f"{effective_duration:.3f}"])

    # Audio handling (muted-first unless audio-bed or keep-source-audio)
    if spec.audio_bed is not None:
        af_parts = [f"volume={spec.audio_volume:.3f}"]
        if spec.audio_fade_in_s > 0:
            af_parts.append(f"afade=t=in:st=0:d={spec.audio_fade_in_s:.3f}")
        if spec.audio_fade_out_s > 0 and effective_duration is not None:
            fade_out_start = max(0.0, effective_duration - spec.audio_fade_out_s)
            af_parts.append(
                f"afade=t=out:st={fade_out_start:.3f}:d={spec.audio_fade_out_s:.3f}"
            )
        cmd.extend(["-map", "0:v:0", "-map", "1:a:0"])
        cmd.extend(["-af", ",".join(af_parts)])
        cmd.extend(["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"])
        cmd.append("-shortest")
    elif spec.keep_source_audio:
        cmd.extend(["-map", "0:v:0", "-map", "0:a?"])
        cmd.extend(["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"])
    else:
        cmd.extend(["-map", "0:v:0", "-an"])

    # Video codec (strict H.264 yuv420p + faststart for universal mobile/social playback)
    cmd.extend([
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-profile:v", "high",
        "-level", "4.1",
        "-preset", spec.preset,
        "-crf", str(spec.crf),
        "-movflags", "+faststart",
        str(spec.output_video),
    ])

    return cmd


def format_shell_command(argv: Sequence[str]) -> str:
    return " ".join(shlex.quote(tok) for tok in argv)


# ---------------------------------------------------------------------------
# CLI subcommands
# ---------------------------------------------------------------------------

def _cmd_validate_srt(args: argparse.Namespace) -> int:
    srt_path: Path = args.srt
    if args.max_chars <= 0 or args.max_lines <= 0 or not math.isfinite(args.max_cps) or args.max_cps <= 0:
        print("Error: --max-chars, --max-lines, and --max-cps must be positive.", file=sys.stderr)
        return 2
    if not srt_path.is_file():
        print(f"Error: SRT file not found: {srt_path}", file=sys.stderr)
        return 2

    try:
        content = srt_path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        print(f"Error: cannot read SRT file {srt_path}: {exc}", file=sys.stderr)
        return 2

    result = validate_srt(
        content,
        max_chars_per_line=args.max_chars,
        max_lines=args.max_lines,
        max_cps=args.max_cps,
    )

    if args.format == "json":
        print(json.dumps(result.to_dict(), indent=2, ensure_ascii=False))
    else:
        for err in result.errors:
            print(f"ERROR: {err}")
        for warn in result.warnings:
            print(f"WARN:  {warn}")
        status = "VALID" if result.valid else "INVALID"
        print(
            f"{status} ({srt_path}: cues={result.cue_count}, "
            f"duration={result.total_duration_s:.2f}s, "
            f"errors={len(result.errors)}, warnings={len(result.warnings)})"
        )

    if not result.valid or (args.strict_warnings and result.warnings):
        return 1
    return 0


def _cmd_beats_to_srt(args: argparse.Namespace) -> int:
    beats_path: Path = args.beats
    if args.wrap_chars < 0 or args.max_chars <= 0:
        print("Error: --wrap-chars must be >= 0 and --max-chars must be > 0.", file=sys.stderr)
        return 2
    if not beats_path.is_file():
        print(f"Error: beats JSON file not found: {beats_path}", file=sys.stderr)
        return 2

    if args.output is not None:
        if args.output.is_dir():
            print(f"Error: --output path is a directory: {args.output}", file=sys.stderr)
            return 2
        if args.output.resolve() == beats_path.resolve():
            print("Error: --output cannot overwrite the input beats JSON file.", file=sys.stderr)
            return 2
        if args.output.exists() and not args.overwrite:
            print(
                f"Error: output SRT already exists (pass --overwrite to replace): {args.output}",
                file=sys.stderr,
            )
            return 2

    try:
        raw_text = beats_path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"Error: cannot read beats JSON file {beats_path}: {exc}", file=sys.stderr)
        return 2

    if not raw_text.strip():
        print(f"Error: beats JSON file is empty: {beats_path}", file=sys.stderr)
        return 1

    try:
        payload = json.loads(raw_text)
        cues = beats_to_cues(payload, wrap_chars=args.wrap_chars)
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        print(f"Error: invalid beats JSON: {exc}", file=sys.stderr)
        return 1

    srt_text = cues_to_srt(cues)
    validation = validate_srt(srt_text, max_chars_per_line=args.max_chars)

    if args.output is not None:
        try:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(srt_text, encoding="utf-8")
        except OSError as exc:
            print(f"Error: cannot write SRT to {args.output}: {exc}", file=sys.stderr)
            return 2
        print(
            f"Wrote SRT: {args.output} (cues={validation.cue_count}, "
            f"duration={validation.total_duration_s:.2f}s, warnings={len(validation.warnings)})"
        )
    else:
        sys.stdout.write(srt_text)

    for warn in validation.warnings:
        print(f"WARN: {warn}", file=sys.stderr)

    return 0 if validation.valid else 1


def _cmd_assemble(args: argparse.Namespace) -> int:
    input_video: Path = args.input
    output_video: Path = args.output

    if args.max_chars <= 0:
        print("Error: --max-chars must be positive.", file=sys.stderr)
        return 2
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        print("Error: --timeout must be a finite positive number.", file=sys.stderr)
        return 2

    if not input_video.is_file():
        print(f"Error: input video not found: {input_video}", file=sys.stderr)
        return 2
    if input_video.stat().st_size == 0:
        print(f"Error: input video is empty (0 bytes): {input_video}", file=sys.stderr)
        return 1

    if output_video.is_dir():
        print(f"Error: output path is a directory: {output_video}", file=sys.stderr)
        return 2
    if output_video.resolve() == input_video.resolve():
        print("Error: --output cannot be the same file as --input.", file=sys.stderr)
        return 2
    if not args.dry_run and output_video.exists() and not args.overwrite:
        print(
            f"Error: output video already exists (pass --overwrite to replace): {output_video}",
            file=sys.stderr,
        )
        return 2

    if args.audio_bed is not None:
        if not args.audio_bed.is_file():
            print(f"Error: audio bed file not found: {args.audio_bed}", file=sys.stderr)
            return 2
        if args.audio_bed.stat().st_size == 0:
            print(f"Error: audio bed file is empty (0 bytes): {args.audio_bed}", file=sys.stderr)
            return 1

    if args.hook_font and not Path(args.hook_font).is_file():
        print(f"Error: hook font file not found: {args.hook_font}", file=sys.stderr)
        return 2

    if args.srt is not None and args.beats is not None:
        print("Error: specify either --srt or --beats, not both.", file=sys.stderr)
        return 2

    srt_validation: SrtValidationResult | None = None
    subtitles_path: Path | None = args.srt

    if args.srt is not None:
        if not args.srt.is_file():
            print(f"Error: subtitle file not found: {args.srt}", file=sys.stderr)
            return 2
        sub_ext = args.srt.suffix.lower()
        if sub_ext not in VALID_SUBTITLE_EXTS:
            print(
                f"Error: unsupported subtitle extension {sub_ext!r} "
                f"(expected one of {sorted(VALID_SUBTITLE_EXTS)}).",
                file=sys.stderr,
            )
            return 2
        try:
            sub_text = args.srt.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            print(f"Error: cannot read subtitle file {args.srt}: {exc}", file=sys.stderr)
            return 2
        if not sub_text.strip():
            print(f"Error: subtitle file is empty: {args.srt}", file=sys.stderr)
            return 1
        if sub_ext == ".srt":
            srt_validation = validate_srt(sub_text, max_chars_per_line=args.max_chars)
            if not srt_validation.valid:
                for err in srt_validation.errors:
                    print(f"SRT ERROR: {err}", file=sys.stderr)
                return 1

    if args.beats is not None:
        if not args.beats.is_file():
            print(f"Error: beats JSON file not found: {args.beats}", file=sys.stderr)
            return 2
        try:
            beats_raw = args.beats.read_text(encoding="utf-8")
        except OSError as exc:
            print(f"Error: cannot read beats JSON file {args.beats}: {exc}", file=sys.stderr)
            return 2
        if not beats_raw.strip():
            print(f"Error: beats JSON file is empty: {args.beats}", file=sys.stderr)
            return 1
        try:
            beats_payload = json.loads(beats_raw)
            cues = beats_to_cues(beats_payload, wrap_chars=args.max_chars)
        except (json.JSONDecodeError, ValueError, TypeError) as exc:
            print(f"Error: invalid beats JSON: {exc}", file=sys.stderr)
            return 1
        srt_text = cues_to_srt(cues)
        srt_validation = validate_srt(srt_text, max_chars_per_line=args.max_chars)
        if not srt_validation.valid:
            for err in srt_validation.errors:
                print(f"SRT ERROR: {err}", file=sys.stderr)
            return 1
        generated_srt = args.srt_out or output_video.with_suffix(".srt")
        if not args.dry_run or args.srt_out is not None:
            if generated_srt.is_dir():
                print(f"Error: --srt-out path is a directory: {generated_srt}", file=sys.stderr)
                return 2
            if generated_srt.resolve() in (args.beats.resolve(), input_video.resolve(), output_video.resolve()):
                print(f"Error: --srt-out collides with another input/output path: {generated_srt}", file=sys.stderr)
                return 2
            if generated_srt.exists() and not args.overwrite:
                print(
                    f"Error: SRT output already exists (pass --overwrite to replace): {generated_srt}",
                    file=sys.stderr,
                )
                return 2
            try:
                generated_srt.parent.mkdir(parents=True, exist_ok=True)
                generated_srt.write_text(srt_text, encoding="utf-8")
            except OSError as exc:
                print(f"Error: cannot write generated SRT {generated_srt}: {exc}", file=sys.stderr)
                return 2
        subtitles_path = generated_srt

    probe_info: dict[str, Any] | None = None
    if args.probe or (not args.dry_run and shutil.which("ffprobe") is not None):
        try:
            probe_info = probe_media(input_video)
        except MediaProbeError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        if not probe_info["has_video"]:
            print(f"Error: input file contains no video stream: {input_video}", file=sys.stderr)
            return 1

    effective_duration = args.duration
    if (
        effective_duration is None
        and probe_info is not None
        and (args.end_card or (args.audio_bed is not None and args.audio_fade_out > 0))
        and probe_info.get("duration_s")
    ):
        effective_duration = float(probe_info["duration_s"])

    spec = AssemblySpec(
        input_video=input_video,
        output_video=output_video,
        width=args.width,
        height=args.height,
        fps=args.fps,
        crf=args.crf,
        preset=args.preset,
        fit=args.fit,
        duration_s=effective_duration,
        ken_burns_motion=args.ken_burns,
        ken_burns_zoom=args.ken_burns_zoom,
        subtitles_path=subtitles_path,
        audio_bed=args.audio_bed,
        loop_audio_bed=not args.no_loop_audio,
        audio_volume=args.audio_volume,
        audio_fade_in_s=args.audio_fade_in,
        audio_fade_out_s=args.audio_fade_out,
        keep_source_audio=args.keep_source_audio,
        hook_title=args.hook_title or "",
        hook_subtitle=args.hook_subtitle or "",
        hook_duration_s=args.hook_duration,
        hook_font=args.hook_font or "",
        end_card=args.end_card,
        end_card_title=args.end_card_title,
        end_card_url=args.end_card_url,
        end_card_duration_s=args.end_card_duration,
        ai_disclosure_badge=args.ai_disclosure_badge,
        overwrite=args.overwrite,
    )

    try:
        argv = build_ffmpeg_command(spec)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    shell_cmd = format_shell_command(argv)
    warnings = list(srt_validation.warnings) if srt_validation else []

    if args.dry_run:
        if args.command_format == "json":
            payload = {
                "dry_run": True,
                "argv": argv,
                "shell": shell_cmd,
                "spec": {
                    "input_video": str(spec.input_video),
                    "output_video": str(spec.output_video),
                    "is_still_image": is_still_image_path(spec.input_video),
                    "ken_burns_motion": spec.ken_burns_motion if is_still_image_path(spec.input_video) else None,
                    "resolution": f"{spec.width}x{spec.height}",
                    "fps": spec.fps,
                    "fit": spec.fit,
                    "muted": spec.audio_bed is None and not spec.keep_source_audio,
                    "has_audio_bed": spec.audio_bed is not None,
                    "has_subtitles": spec.subtitles_path is not None,
                    "has_hook_card": bool(spec.hook_title.strip()),
                    "has_end_card": spec.end_card,
                    "end_card_url": spec.end_card_url if spec.end_card else None,
                    "ai_disclosure_badge": spec.ai_disclosure_badge,
                    "overwrite": spec.overwrite,
                },
                "probe": probe_info,
                "srt_validation": srt_validation.to_dict() if srt_validation else None,
                "warnings": warnings,
            }
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        else:
            for warn in warnings:
                print(f"WARN: {warn}", file=sys.stderr)
            print(shell_cmd)
        return 0

    if shutil.which(spec.ffmpeg_bin) is None:
        print(f"Error: '{spec.ffmpeg_bin}' executable not found on PATH.", file=sys.stderr)
        return 1

    for warn in warnings:
        print(f"WARN: {warn}", file=sys.stderr)

    try:
        output_video.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=args.timeout,
        )
    except subprocess.TimeoutExpired:
        print(f"Error: ffmpeg timed out after {args.timeout:.1f}s.", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"Error: failed to execute '{spec.ffmpeg_bin}': {exc}", file=sys.stderr)
        return 1

    if proc.returncode != 0:
        print(f"Error: ffmpeg failed with code {proc.returncode}:\n{proc.stderr}", file=sys.stderr)
        return 1

    print(f"Assembled shortform vertical render: {output_video}")
    return 0


# ---------------------------------------------------------------------------
# Batch-from-manifest factory (qc_reviewer.py manifest + reel recipes JSON)
# ---------------------------------------------------------------------------

@dataclasses.dataclass
class BatchPlanItem:
    reel_id: str
    recipe_index: int
    asset_id: str
    asset_path: Path
    asset_status: str
    asset_keeper: bool
    media_type: str  # "image" or "video"
    audio_mode: str  # "muted" or "bed"
    spec: AssemblySpec
    argv: list[str]
    srt_text: str | None = None
    srt_path: Path | None = None
    srt_validation: SrtValidationResult | None = None
    warnings: list[str] = dataclasses.field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "reel_id": self.reel_id,
            "asset_id": self.asset_id,
            "asset_path": str(self.asset_path),
            "asset_status": self.asset_status,
            "asset_keeper": self.asset_keeper,
            "media_type": self.media_type,
            "audio_mode": self.audio_mode,
            "output_video": str(self.spec.output_video),
            "srt_path": str(self.srt_path) if self.srt_path is not None else None,
            "resolution": f"{self.spec.width}x{self.spec.height}",
            "fps": self.spec.fps,
            "duration_s": self.spec.duration_s,
            "ken_burns_motion": self.spec.ken_burns_motion if self.media_type == "image" else None,
            "muted": self.spec.audio_bed is None,
            "audio_bed": str(self.spec.audio_bed) if self.spec.audio_bed is not None else None,
            "end_card": self.spec.end_card,
            "end_card_url": self.spec.end_card_url if self.spec.end_card else None,
            "ai_disclosure_badge": self.spec.ai_disclosure_badge,
            "argv": list(self.argv),
            "shell": format_shell_command(self.argv),
            "warnings": list(self.warnings),
        }


@dataclasses.dataclass
class BatchPlanResult:
    items: list[BatchPlanItem]
    rejected_assets: list[dict[str, Any]]
    skipped_recipes: list[dict[str, Any]]
    errors: list[str]

    def to_dict(self, *, dry_run: bool = True) -> dict[str, Any]:
        return {
            "dry_run": dry_run,
            "planned_count": len(self.items),
            "rejected_asset_count": len(self.rejected_assets),
            "skipped_recipe_count": len(self.skipped_recipes),
            "error_count": len(self.errors),
            "errors": list(self.errors),
            "rejected_assets": list(self.rejected_assets),
            "skipped_recipes": list(self.skipped_recipes),
            "items": [it.to_dict() for it in self.items],
        }


def parse_only_verdicts(raw_verdicts: Sequence[str] | None) -> tuple[str, ...]:
    """Validate and normalize --only-verdict flags; strictly forbids FAIL."""
    if not raw_verdicts:
        return ("PASS",)
    parsed: list[str] = []
    seen: set[str] = set()
    for token in raw_verdicts:
        for part in str(token).split(","):
            v = part.strip().upper()
            if not v:
                continue
            if v in FORBIDDEN_BATCH_VERDICTS:
                raise ValueError(
                    "Verdict 'FAIL' is strictly forbidden in batch-from-manifest; "
                    "failed QC assets cannot be assembled into reels."
                )
            if v not in ALLOWED_BATCH_VERDICTS:
                raise ValueError(
                    f"Unsupported verdict {v!r}; allowed verdicts: {sorted(ALLOWED_BATCH_VERDICTS)}."
                )
            if v not in seen:
                seen.add(v)
                parsed.append(v)
    if not parsed:
        return ("PASS",)
    return tuple(parsed)


def _is_explicitly_disabled_flag(value: Any) -> bool:
    if value is False or value is None:
        return True
    if isinstance(value, (int, float)) and value == 0:
        return True
    if isinstance(value, str) and value.strip().lower() in ("", "false", "0", "no", "off", "none", "disabled"):
        return True
    return False


def _is_truthy_voice_value(value: Any) -> bool:
    if value is None or value is False:
        return False
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() not in ("", "false", "0", "no", "off", "none", "disabled", "null")
    return True


def _resolve_manifest_asset_path(
    asset: dict[str, Any],
    *,
    manifest_dir: Path,
    assets_root: Path | None = None,
) -> Path:
    """Resolve an asset's local path safely with containment checks when assets_root is set."""
    raw_rel = str(asset.get("rel_path") or "").strip()
    raw_name = str(asset.get("filename") or "").strip()
    raw_src = str(asset.get("src") or "").strip()
    raw_path = str(asset.get("path") or "").strip()

    for val in (raw_rel, raw_name, raw_src, raw_path):
        if "\x00" in val:
            raise ValueError(f"Asset {asset.get('id')!r} contains NUL byte in path field.")

    if assets_root is not None:
        root_resolved = assets_root.resolve()
        rel_target = raw_rel or raw_name
        if not rel_target:
            raise ValueError(f"Asset {asset.get('id')!r} missing rel_path/filename for --assets-root.")
        rel_p = Path(rel_target)
        if rel_p.is_absolute():
            raise ValueError(
                f"Asset {asset.get('id')!r} has absolute rel_path {rel_target!r} under --assets-root."
            )
        candidate = (root_resolved / rel_p).resolve()
        if not candidate.is_relative_to(root_resolved):
            raise ValueError(
                f"Asset {asset.get('id')!r} path {rel_target!r} escapes --assets-root {root_resolved}."
            )
        return candidate

    if raw_path:
        p = Path(raw_path)
        return p if p.is_absolute() else (manifest_dir / p).resolve()

    if raw_src.startswith("file://"):
        parsed = urlparse(raw_src)
        return Path(unquote(parsed.path))

    if raw_rel:
        return (manifest_dir / raw_rel).resolve()

    if raw_src and "://" not in raw_src:
        return (manifest_dir / unquote(raw_src)).resolve()

    if raw_name:
        return (manifest_dir / raw_name).resolve()

    raise ValueError(f"Asset {asset.get('id')!r} has no resolvable file path.")


def _normalize_shot_key(scene: Any, shot: Any) -> tuple[str, str] | None:
    """Normalize a (scene, shot) identity pair for duplicate-shot detection."""
    s_scene = str(scene or "").strip().upper()
    s_shot = str(shot or "").strip().upper()
    if not s_shot:
        return None
    return (s_scene, s_shot)


def _asset_shot_key(asset: dict[str, Any]) -> tuple[str, str] | None:
    """Extract normalized (scene, shot) identity from a manifest asset entry."""
    shot_val = asset.get("shot") or Path(str(asset.get("filename") or asset.get("rel_path") or "")).stem
    return _normalize_shot_key(asset.get("scene"), shot_val)


def _asset_matches_recipe(asset: dict[str, Any], recipe: dict[str, Any]) -> bool:
    """Check whether a qc_reviewer.py manifest asset satisfies a recipe's asset matcher."""
    wanted_id = str(recipe.get("asset_id") or "").strip()
    wanted_rel = str(recipe.get("asset_rel_path") or "").strip()
    wanted_file = str(recipe.get("asset_filename") or "").strip()
    wanted_shot = str(recipe.get("shot") or "").strip()
    wanted_scene = str(recipe.get("scene") or "").strip()
    wanted_media = str(recipe.get("media_type") or "any").strip().lower()
    wanted_kind = str(recipe.get("kind") or "").strip().lower()

    if not any((wanted_id, wanted_rel, wanted_file, wanted_shot, wanted_scene)):
        return False

    a_media = str(asset.get("media_type") or "").strip().lower()
    if not a_media:
        a_ext = Path(str(asset.get("filename") or asset.get("rel_path") or "")).suffix.lower()
        a_media = "image" if a_ext in VALID_STILL_IMAGE_EXTS else "video"
    if wanted_media not in ("", "any") and a_media != wanted_media:
        return False

    a_kind = str(asset.get("kind") or "").strip().lower()
    if wanted_kind and a_kind != wanted_kind:
        return False

    if wanted_id and str(asset.get("id") or "") != wanted_id:
        return False
    if wanted_rel and str(asset.get("rel_path") or "") != wanted_rel:
        return False
    if wanted_file and str(asset.get("filename") or "").lower() != wanted_file.lower():
        return False
    if wanted_shot:
        a_shot = str(asset.get("shot") or "").strip()
        a_stem = Path(str(asset.get("filename") or "")).stem
        if wanted_shot.lower() not in (a_shot.lower(), a_stem.lower()):
            return False
    if wanted_scene and str(asset.get("scene") or "").strip().upper() != wanted_scene.upper():
        return False

    return True


def plan_batch_from_manifest(
    manifest_payload: dict[str, Any],
    recipes_payload: Any,
    *,
    output_dir: Path,
    manifest_dir: Path | None = None,
    assets_root: Path | None = None,
    only_verdicts: Sequence[str] = ("PASS",),
    keepers_first: bool = False,
    keepers_only: bool = False,
    default_audio_bed: Path | None = None,
    audio_mode_override: str = "recipe",
    audio_volume: float = 0.85,
    audio_fade_in_s: float = 0.5,
    audio_fade_out_s: float = 1.2,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    fps: int = DEFAULT_FPS,
    crf: int = DEFAULT_CRF,
    preset: str = DEFAULT_PRESET,
    fit: str = "cover",
    end_card: bool = True,
    end_card_title: str = DEFAULT_END_CARD_TITLE,
    end_card_url: str = DEFAULT_END_CARD_URL,
    end_card_duration_s: float = DEFAULT_END_CARD_DURATION_S,
    hook_font: str = "",
    max_chars: int = DEFAULT_MAX_CHARS_PER_LINE,
    reel_ids: Sequence[str] | None = None,
    limit: int | None = None,
    allow_duplicate_shots: bool = False,
    overwrite: bool = False,
    check_files_exist: bool = True,
    probe_video_duration: bool = False,
    ffmpeg_bin: str = "ffmpeg",
) -> BatchPlanResult:
    """Pair a qc_reviewer.py manifest with reel recipes under strict QC & canon guards."""
    allowed_verdicts = parse_only_verdicts(only_verdicts)
    if audio_mode_override not in VALID_BATCH_AUDIO_OVERRIDES:
        raise ValueError(
            f"Unsupported --audio-mode {audio_mode_override!r}; "
            f"choose from {sorted(VALID_BATCH_AUDIO_OVERRIDES)}."
        )
    if limit is not None and limit <= 0:
        raise ValueError(f"--limit must be positive (got {limit}).")
    _assert_no_ai_voice_audio_path(default_audio_bed)

    if not isinstance(manifest_payload, dict) or not isinstance(manifest_payload.get("assets"), list):
        raise ValueError("QC manifest JSON must be an object containing an 'assets' list.")

    if isinstance(recipes_payload, dict) and isinstance(recipes_payload.get("recipes"), list):
        raw_recipes = recipes_payload["recipes"]
    elif isinstance(recipes_payload, list):
        raw_recipes = recipes_payload
    else:
        raise ValueError("Reel recipes JSON must be a list or an object containing a 'recipes' list.")

    if not raw_recipes:
        raise ValueError("Reel recipes list cannot be empty.")

    effective_manifest_dir = (manifest_dir or Path(".")).resolve()
    wanted_reel_ids = {r.strip() for r in (reel_ids or []) if r.strip()}

    eligible_assets: list[tuple[int, dict[str, Any]]] = []
    rejected_assets: list[dict[str, Any]] = []
    for idx, raw_asset in enumerate(manifest_payload["assets"]):
        if not isinstance(raw_asset, dict):
            continue
        status = str(raw_asset.get("status") or "UNREVIEWED").strip().upper()
        keeper = bool(raw_asset.get("keeper", False))
        if status in FORBIDDEN_BATCH_VERDICTS or status not in allowed_verdicts:
            rejected_assets.append({
                "id": str(raw_asset.get("id") or f"asset_{idx}"),
                "filename": str(raw_asset.get("filename") or ""),
                "status": status,
                "keeper": keeper,
                "reason": f"status={status} rejected (allowed={list(allowed_verdicts)})",
            })
            continue
        if keepers_only and not keeper:
            rejected_assets.append({
                "id": str(raw_asset.get("id") or f"asset_{idx}"),
                "filename": str(raw_asset.get("filename") or ""),
                "status": status,
                "keeper": keeper,
                "reason": "non-keeper filtered by --keepers-only",
            })
            continue
        eligible_assets.append((idx, raw_asset))

    if keepers_first:
        eligible_assets.sort(key=lambda pair: (not bool(pair[1].get("keeper", False)), pair[0]))

    errors: list[str] = []
    skipped_recipes: list[dict[str, Any]] = []
    planned_items: list[BatchPlanItem] = []
    seen_reel_ids: set[str] = set()
    used_asset_ids: set[str] = set()
    seen_recipe_shots: dict[tuple[str, str], str] = {}
    seen_resolved_shots: dict[tuple[str, str], str] = {}

    for rec_idx, recipe in enumerate(raw_recipes):
        if not isinstance(recipe, dict):
            errors.append(f"Recipe #{rec_idx + 1}: must be a JSON object.")
            continue

        reel_id = str(recipe.get("reel_id") or "").strip()
        if not reel_id or not SAFE_REEL_ID_RE.fullmatch(reel_id):
            errors.append(
                f"Recipe #{rec_idx + 1}: invalid or missing 'reel_id' ({reel_id!r}); "
                "must match [A-Za-z0-9][A-Za-z0-9._-]{0,95}."
            )
            continue
        if reel_id in seen_reel_ids:
            errors.append(f"Duplicate reel_id in recipes: {reel_id!r}.")
            continue
        seen_reel_ids.add(reel_id)

        if wanted_reel_ids and reel_id not in wanted_reel_ids:
            skipped_recipes.append({"reel_id": reel_id, "reason": "filtered_by_reel_id"})
            continue

        # Mandatory 'Made with AI' disclosure enforcement (hard reject if disabled)
        ai_disabled = False
        for key in ("ai_disclosure_badge", "made_with_ai", "ai_disclosure"):
            if key in recipe and _is_explicitly_disabled_flag(recipe[key]):
                errors.append(
                    f"Recipe {reel_id!r}: mandatory 'Made with AI' disclosure badge cannot be disabled ({key}={recipe[key]!r})."
                )
                ai_disabled = True
        if ai_disabled:
            continue

        # Strict NO-AI-voice enforcement
        voice_violation = False
        for vkey in FORBIDDEN_VOICE_RECIPE_KEYS:
            if vkey in recipe and _is_truthy_voice_value(recipe[vkey]):
                errors.append(
                    f"Recipe {reel_id!r}: AI voice / synthetic narration ({vkey!r}) is strictly forbidden."
                )
                voice_violation = True
        raw_recipe_audio = str(recipe.get("audio_mode") or "muted").strip().lower()
        if raw_recipe_audio not in VALID_RECIPE_AUDIO_MODES:
            errors.append(
                f"Recipe {reel_id!r}: unsupported audio_mode {raw_recipe_audio!r}; "
                f"must be one of {sorted(VALID_RECIPE_AUDIO_MODES)} (no AI voice or source dialogue)."
            )
            voice_violation = True
        if voice_violation:
            continue

        # Reject duplicate (scene, shot) reuse across recipes by default
        recipe_shot_key = _normalize_shot_key(recipe.get("scene"), recipe.get("shot"))
        if not allow_duplicate_shots and recipe_shot_key is not None:
            if recipe_shot_key in seen_recipe_shots:
                prev_reel_id = seen_recipe_shots[recipe_shot_key]
                errors.append(
                    f"Recipe {reel_id!r}: duplicate (scene, shot) "
                    f"({recipe_shot_key[0]}, {recipe_shot_key[1]}) already claimed by recipe "
                    f"{prev_reel_id!r} (pass --allow-duplicate-shots to allow reuse)."
                )
                continue
            seen_recipe_shots[recipe_shot_key] = reel_id

        # Match against eligible PASS assets
        candidates = [asset for _, asset in eligible_assets if _asset_matches_recipe(asset, recipe)]
        if not candidates:
            # Check if a rejected asset (e.g. FAIL) matched, to give crisp diagnostics
            rejected_matches = [
                {
                    "id": str(a.get("id") or ""),
                    "status": str(a.get("status") or "UNREVIEWED").strip().upper(),
                    "keeper": bool(a.get("keeper", False)),
                }
                for a in manifest_payload["assets"]
                if isinstance(a, dict) and _asset_matches_recipe(a, recipe)
            ]
            skipped_recipes.append({
                "reel_id": reel_id,
                "reason": (
                    "matched_asset_rejected_by_qc_verdict"
                    if rejected_matches
                    else "no_matching_asset_in_manifest"
                ),
                "rejected_matches": rejected_matches,
            })
            continue

        # Prefer an unused asset (and unused (scene, shot) when deduping);
        # within that preserve eligible_assets priority (keepers first when enabled)
        if not allow_duplicate_shots:
            chosen = next(
                (
                    a for a in candidates
                    if str(a.get("id") or "") not in used_asset_ids
                    and _asset_shot_key(a) not in seen_resolved_shots
                ),
                next(
                    (a for a in candidates if str(a.get("id") or "") not in used_asset_ids),
                    candidates[0],
                ),
            )
        else:
            chosen = next(
                (a for a in candidates if str(a.get("id") or "") not in used_asset_ids),
                candidates[0],
            )
        asset_id = str(chosen.get("id") or chosen.get("filename") or f"asset_{rec_idx}")

        resolved_shot_key = _asset_shot_key(chosen)
        if not allow_duplicate_shots and resolved_shot_key is not None:
            if resolved_shot_key in seen_resolved_shots:
                prev_reel_id = seen_resolved_shots[resolved_shot_key]
                errors.append(
                    f"Recipe {reel_id!r}: resolved asset {asset_id!r} reuses (scene, shot) "
                    f"({resolved_shot_key[0]}, {resolved_shot_key[1]}) already used by recipe "
                    f"{prev_reel_id!r} (pass --allow-duplicate-shots to allow reuse)."
                )
                continue
            seen_resolved_shots[resolved_shot_key] = reel_id
        used_asset_ids.add(asset_id)

        try:
            asset_path = _resolve_manifest_asset_path(
                chosen,
                manifest_dir=effective_manifest_dir,
                assets_root=assets_root,
            )
        except ValueError as exc:
            errors.append(f"Recipe {reel_id!r}: {exc}")
            continue

        if check_files_exist:
            if not asset_path.is_file():
                errors.append(f"Recipe {reel_id!r}: resolved asset file not found: {asset_path}")
                continue
            if asset_path.stat().st_size == 0:
                errors.append(f"Recipe {reel_id!r}: resolved asset file is empty (0 bytes): {asset_path}")
                continue

        is_still = is_still_image_path(asset_path)
        media_type = "image" if is_still else "video"

        # Resolve audio bed (muted vs pure instrumental procedural WAV bed)
        recipe_warnings: list[str] = []
        effective_audio_mode = (
            audio_mode_override if audio_mode_override in ("muted", "bed") else raw_recipe_audio
        )
        audio_bed_path: Path | None = None
        if effective_audio_mode == "bed":
            if default_audio_bed is not None:
                audio_bed_path = default_audio_bed
            elif recipe.get("audio_bed"):
                cand_bed = Path(str(recipe["audio_bed"]))
                audio_bed_path = (
                    cand_bed if cand_bed.is_absolute() else (effective_manifest_dir / cand_bed).resolve()
                )
            else:
                recipe_warnings.append(
                    f"Recipe {reel_id!r} requested audio_mode='bed' without --audio-bed; falling back to muted (-an)."
                )
                effective_audio_mode = "muted"

        if audio_bed_path is not None:
            try:
                _assert_no_ai_voice_audio_path(audio_bed_path)
            except ValueError as exc:
                errors.append(f"Recipe {reel_id!r}: {exc}")
                continue
            if check_files_exist and (not audio_bed_path.is_file() or audio_bed_path.stat().st_size == 0):
                errors.append(f"Recipe {reel_id!r}: audio bed not found or empty: {audio_bed_path}")
                continue

        # Convert recipe beats to validated SRT
        srt_text: str | None = None
        srt_path: Path | None = None
        srt_validation: SrtValidationResult | None = None
        if recipe.get("beats"):
            try:
                cues = beats_to_cues(recipe["beats"], wrap_chars=max_chars)
            except (ValueError, TypeError) as exc:
                errors.append(f"Recipe {reel_id!r}: invalid beats: {exc}")
                continue
            srt_text = cues_to_srt(cues)
            srt_validation = validate_srt(srt_text, max_chars_per_line=max_chars)
            if not srt_validation.valid:
                errors.append(
                    f"Recipe {reel_id!r}: generated SRT failed validation: {'; '.join(srt_validation.errors)}"
                )
                continue
            recipe_warnings.extend(srt_validation.warnings)
            srt_path = output_dir / f"{reel_id}.srt"

        raw_dur = recipe.get("duration_s")
        duration_s: float | None = None
        if raw_dur is not None:
            try:
                duration_s = float(raw_dur)
            except (TypeError, ValueError):
                errors.append(f"Recipe {reel_id!r}: invalid duration_s {raw_dur!r}.")
                continue
        elif not is_still and chosen.get("duration_s") is not None:
            try:
                d_val = float(chosen["duration_s"])
                if math.isfinite(d_val) and d_val > 0:
                    duration_s = d_val
            except (TypeError, ValueError):
                pass
        elif not is_still and probe_video_duration and shutil.which("ffprobe") is not None and asset_path.is_file():
            try:
                p_info = probe_media(asset_path)
                if p_info.get("duration_s"):
                    duration_s = float(p_info["duration_s"])
            except MediaProbeError:
                pass
        elif is_still:
            duration_s = DEFAULT_STILL_DURATION_S

        output_video = output_dir / f"{reel_id}.mp4"
        recipe_fit = str(recipe.get("fit") or fit).strip().lower()
        recipe_kb = str(recipe.get("ken_burns") or DEFAULT_KEN_BURNS_MOTION).strip().lower()
        recipe_kb_zoom = float(recipe.get("ken_burns_zoom", DEFAULT_KEN_BURNS_ZOOM))
        recipe_hook_title = str(recipe.get("hook_title") or "").strip()
        recipe_hook_subtitle = str(recipe.get("hook_subtitle") or "").strip()
        recipe_hook_dur = float(recipe.get("hook_duration_s", 2.5))
        recipe_ec_title = str(recipe.get("end_card_title") or end_card_title).strip()
        recipe_ec_url = str(recipe.get("end_card_url") or end_card_url).strip()
        recipe_ec_dur = float(recipe.get("end_card_duration_s", end_card_duration_s))

        spec = AssemblySpec(
            input_video=asset_path,
            output_video=output_video,
            width=width,
            height=height,
            fps=fps,
            crf=crf,
            preset=preset,
            fit=recipe_fit,
            duration_s=duration_s,
            is_still_image=is_still,
            ken_burns_motion=recipe_kb,
            ken_burns_zoom=recipe_kb_zoom,
            subtitles_path=srt_path,
            audio_bed=audio_bed_path,
            loop_audio_bed=True,
            audio_volume=float(recipe.get("audio_volume", audio_volume)),
            audio_fade_in_s=float(recipe.get("audio_fade_in_s", audio_fade_in_s)),
            audio_fade_out_s=float(recipe.get("audio_fade_out_s", audio_fade_out_s)),
            keep_source_audio=False,  # strictly muted or procedural instrumental bed
            hook_title=recipe_hook_title,
            hook_subtitle=recipe_hook_subtitle,
            hook_duration_s=recipe_hook_dur,
            hook_font=hook_font,
            end_card=end_card,
            end_card_title=recipe_ec_title,
            end_card_url=recipe_ec_url,
            end_card_duration_s=recipe_ec_dur,
            ai_disclosure_badge=True,  # mandatory on all batch reels
            overwrite=overwrite,
            ffmpeg_bin=ffmpeg_bin,
        )

        try:
            argv = build_ffmpeg_command(spec)
        except ValueError as exc:
            errors.append(f"Recipe {reel_id!r}: {exc}")
            continue

        planned_items.append(
            BatchPlanItem(
                reel_id=reel_id,
                recipe_index=rec_idx,
                asset_id=asset_id,
                asset_path=asset_path,
                asset_status=str(chosen.get("status") or "UNREVIEWED").strip().upper(),
                asset_keeper=bool(chosen.get("keeper", False)),
                media_type=media_type,
                audio_mode=effective_audio_mode,
                spec=spec,
                argv=argv,
                srt_text=srt_text,
                srt_path=srt_path,
                srt_validation=srt_validation,
                warnings=recipe_warnings,
            )
        )

    if keepers_first:
        planned_items.sort(key=lambda item: (not item.asset_keeper, item.recipe_index))

    if limit is not None:
        planned_items = planned_items[:limit]

    return BatchPlanResult(
        items=planned_items,
        rejected_assets=rejected_assets,
        skipped_recipes=skipped_recipes,
        errors=errors,
    )


def _cmd_batch_from_manifest(args: argparse.Namespace) -> int:
    manifest_path: Path = args.manifest
    recipes_path: Path = args.recipes
    output_dir: Path = args.output_dir

    if args.max_chars <= 0:
        print("Error: --max-chars must be positive.", file=sys.stderr)
        return 2
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        print("Error: --timeout must be a finite positive number.", file=sys.stderr)
        return 2
    if not manifest_path.is_file():
        print(f"Error: manifest JSON file not found: {manifest_path}", file=sys.stderr)
        return 2
    if not recipes_path.is_file():
        print(f"Error: recipes JSON file not found: {recipes_path}", file=sys.stderr)
        return 2
    if args.assets_root is not None and not args.assets_root.is_dir():
        print(f"Error: --assets-root directory not found: {args.assets_root}", file=sys.stderr)
        return 2
    if args.audio_bed is not None:
        if not args.audio_bed.is_file():
            print(f"Error: audio bed file not found: {args.audio_bed}", file=sys.stderr)
            return 2
        if args.audio_bed.stat().st_size == 0:
            print(f"Error: audio bed file is empty (0 bytes): {args.audio_bed}", file=sys.stderr)
            return 1
    if args.hook_font and not Path(args.hook_font).is_file():
        print(f"Error: hook font file not found: {args.hook_font}", file=sys.stderr)
        return 2
    if output_dir.exists() and not output_dir.is_dir():
        print(f"Error: --output-dir exists and is not a directory: {output_dir}", file=sys.stderr)
        return 2

    try:
        only_verdicts = parse_only_verdicts(args.only_verdict)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    try:
        manifest_payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Error: cannot read manifest JSON ({manifest_path}): {exc}", file=sys.stderr)
        return 1

    try:
        recipes_payload = json.loads(recipes_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Error: cannot read recipes JSON ({recipes_path}): {exc}", file=sys.stderr)
        return 1

    try:
        plan = plan_batch_from_manifest(
            manifest_payload,
            recipes_payload,
            output_dir=output_dir,
            manifest_dir=manifest_path.parent,
            assets_root=args.assets_root,
            only_verdicts=only_verdicts,
            keepers_first=args.keepers_first,
            keepers_only=args.keepers_only,
            default_audio_bed=args.audio_bed,
            audio_mode_override=args.audio_mode,
            audio_volume=args.audio_volume,
            audio_fade_in_s=args.audio_fade_in,
            audio_fade_out_s=args.audio_fade_out,
            width=args.width,
            height=args.height,
            fps=args.fps,
            crf=args.crf,
            preset=args.preset,
            fit=args.fit,
            end_card=not args.no_end_card,
            end_card_title=args.end_card_title,
            end_card_url=args.end_card_url,
            end_card_duration_s=args.end_card_duration,
            hook_font=args.hook_font or "",
            max_chars=args.max_chars,
            reel_ids=args.reel_id,
            limit=args.limit,
            allow_duplicate_shots=args.allow_duplicate_shots,
            overwrite=args.overwrite,
            check_files_exist=not args.no_check_files,
            probe_video_duration=not args.dry_run,
        )
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    if plan.errors:
        for err in plan.errors:
            print(f"BATCH ERROR: {err}", file=sys.stderr)
        if args.command_format == "json":
            print(json.dumps(plan.to_dict(dry_run=args.dry_run), indent=2, ensure_ascii=False))
        return 1

    if not plan.items:
        if args.command_format == "json":
            print(json.dumps(plan.to_dict(dry_run=args.dry_run), indent=2, ensure_ascii=False))
        print(
            f"Error: zero eligible reels matched (verdicts={list(only_verdicts)}, "
            f"rejected_assets={len(plan.rejected_assets)}, skipped_recipes={len(plan.skipped_recipes)}).",
            file=sys.stderr,
        )
        return 1

    if args.dry_run:
        report_payload = plan.to_dict(dry_run=True)
        if args.report_out is not None:
            try:
                args.report_out.parent.mkdir(parents=True, exist_ok=True)
                args.report_out.write_text(
                    json.dumps(report_payload, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )
            except OSError as exc:
                print(f"Error: cannot write batch report {args.report_out}: {exc}", file=sys.stderr)
                return 2
        if args.command_format == "json":
            print(json.dumps(report_payload, indent=2, ensure_ascii=False))
        elif args.command_format == "shell":
            for item in plan.items:
                for warn in item.warnings:
                    print(f"WARN [{item.reel_id}]: {warn}", file=sys.stderr)
                print(format_shell_command(item.argv))
        else:
            for item in plan.items:
                print(
                    f"[DRY-RUN] {item.reel_id} | asset={item.asset_id} ({item.asset_status}, "
                    f"keeper={item.asset_keeper}, {item.media_type}) | audio={item.audio_mode} -> {item.spec.output_video}"
                )
            print(
                f"Batch dry-run ready: planned={len(plan.items)}, "
                f"rejected_assets={len(plan.rejected_assets)}, skipped_recipes={len(plan.skipped_recipes)}"
            )
        return 0

    if shutil.which("ffmpeg") is None:
        print("Error: 'ffmpeg' executable not found on PATH.", file=sys.stderr)
        return 1

    if not args.overwrite:
        for item in plan.items:
            if item.spec.output_video.exists():
                print(
                    f"Error: output video already exists (pass --overwrite to replace): {item.spec.output_video}",
                    file=sys.stderr,
                )
                return 2

    output_dir.mkdir(parents=True, exist_ok=True)
    rendered_results: list[dict[str, Any]] = []
    any_failed = False

    for item in plan.items:
        for warn in item.warnings:
            print(f"WARN [{item.reel_id}]: {warn}", file=sys.stderr)

        if item.srt_path is not None and item.srt_text is not None:
            try:
                item.srt_path.parent.mkdir(parents=True, exist_ok=True)
                item.srt_path.write_text(item.srt_text, encoding="utf-8")
            except OSError as exc:
                print(f"Error [{item.reel_id}]: cannot write SRT {item.srt_path}: {exc}", file=sys.stderr)
                any_failed = True
                continue

        try:
            proc = subprocess.run(
                item.argv,
                capture_output=True,
                text=True,
                timeout=args.timeout,
            )
        except subprocess.TimeoutExpired:
            print(f"Error [{item.reel_id}]: ffmpeg timed out after {args.timeout:.1f}s.", file=sys.stderr)
            any_failed = True
            continue
        except OSError as exc:
            print(f"Error [{item.reel_id}]: failed to execute ffmpeg: {exc}", file=sys.stderr)
            any_failed = True
            continue

        if proc.returncode != 0:
            print(
                f"Error [{item.reel_id}]: ffmpeg failed with code {proc.returncode}:\n{proc.stderr}",
                file=sys.stderr,
            )
            any_failed = True
            continue

        probe_out: dict[str, Any] | None = None
        if shutil.which("ffprobe") is not None:
            try:
                probe_out = probe_media(item.spec.output_video)
            except MediaProbeError:
                probe_out = None

        rec = item.to_dict()
        rec["rendered"] = True
        rec["size_bytes"] = item.spec.output_video.stat().st_size if item.spec.output_video.is_file() else 0
        rec["probe"] = probe_out
        rendered_results.append(rec)
        if args.command_format != "json":
            print(
                f"Rendered [{item.reel_id}] ({item.media_type}, audio={item.audio_mode}, "
                f"keeper={item.asset_keeper}) -> {item.spec.output_video}"
            )

    summary_payload = plan.to_dict(dry_run=False)
    summary_payload["rendered_count"] = len(rendered_results)
    summary_payload["rendered"] = rendered_results

    if args.report_out is not None:
        try:
            args.report_out.parent.mkdir(parents=True, exist_ok=True)
            args.report_out.write_text(
                json.dumps(summary_payload, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        except OSError as exc:
            print(f"Error: cannot write batch report {args.report_out}: {exc}", file=sys.stderr)
            return 2

    if args.command_format == "json":
        print(json.dumps(summary_payload, indent=2, ensure_ascii=False))

    return 1 if any_failed else 0


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="shortform_assembler",
        description="The Neural Wars 9:16 Vertical Shortform Assembly & Asset-to-Reel Factory.",
    )
    parser.add_argument(
        "--version",
        "-V",
        action="version",
        version=f"{TOOL_NAME} {TOOL_VERSION}",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # assemble
    p_asm = sub.add_parser(
        "assemble",
        help="Build (or --dry-run) a 9:16 vertical H.264 shortform render from video or still image via ffmpeg.",
    )
    p_asm.add_argument("--input", "-i", type=Path, required=True, help="Source video or still image (.png/.jpg/.webp) path.")
    p_asm.add_argument("--output", "-o", type=Path, required=True, help="Destination MP4 path.")
    p_asm.add_argument("--width", type=int, default=DEFAULT_WIDTH, help="Output width (default: 1080).")
    p_asm.add_argument("--height", type=int, default=DEFAULT_HEIGHT, help="Output height (default: 1920).")
    p_asm.add_argument("--fps", type=int, default=DEFAULT_FPS, help="Output FPS (default: 30).")
    p_asm.add_argument("--crf", type=int, default=DEFAULT_CRF, help="x264 CRF quality 0-51 (default: 18).")
    p_asm.add_argument("--preset", default=DEFAULT_PRESET, help="x264 preset (default: medium).")
    p_asm.add_argument("--fit", choices=("cover", "contain"), default="cover", help="Aspect fit mode.")
    p_asm.add_argument("--duration", type=float, default=None, help="Optional target duration in seconds (still default: 8.0).")
    p_asm.add_argument(
        "--ken-burns",
        choices=sorted(VALID_KEN_BURNS_MOTIONS),
        default=DEFAULT_KEN_BURNS_MOTION,
        help="Ken Burns zoompan motion preset for still image inputs (default: zoom-in).",
    )
    p_asm.add_argument(
        "--ken-burns-zoom",
        type=float,
        default=DEFAULT_KEN_BURNS_ZOOM,
        help="Ken Burns zoom delta in [0.0, 0.5] for still image inputs (default: 0.12).",
    )
    p_asm.add_argument("--srt", type=Path, default=None, help="Optional .srt or .ass subtitle file to burn in.")
    p_asm.add_argument("--beats", type=Path, default=None, help="Optional beat JSON file to convert to SRT & burn in.")
    p_asm.add_argument("--srt-out", type=Path, default=None, help="Optional path to write generated SRT from --beats.")
    p_asm.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS_PER_LINE, help="Max chars/line readability check.")
    p_asm.add_argument("--audio-bed", type=Path, default=None, help="Optional instrumental procedural WAV audio bed (no AI voice).")
    p_asm.add_argument("--no-loop-audio", action="store_true", help="Do not loop --audio-bed.")
    p_asm.add_argument("--audio-volume", type=float, default=0.85, help="Audio bed volume multiplier (default: 0.85).")
    p_asm.add_argument("--audio-fade-in", type=float, default=0.5, help="Audio fade-in duration in seconds.")
    p_asm.add_argument("--audio-fade-out", type=float, default=1.2, help="Audio fade-out duration in seconds.")
    p_asm.add_argument("--keep-source-audio", action="store_true", help="Keep original input audio instead of muted output.")
    p_asm.add_argument("--hook-title", default="", help="Optional opening hook title card text.")
    p_asm.add_argument("--hook-subtitle", default="", help="Optional opening hook subtitle text.")
    p_asm.add_argument("--hook-duration", type=float, default=2.5, help="Hook card display duration in seconds.")
    p_asm.add_argument("--hook-font", default="", help="Optional explicit TrueType font file path for drawtext overlays.")
    p_asm.add_argument("--end-card", action="store_true", help="Overlay clean 'goalworld.fun/reader' end-card at reel tail.")
    p_asm.add_argument("--end-card-title", default=DEFAULT_END_CARD_TITLE, help="End-card headline text.")
    p_asm.add_argument("--end-card-url", default=DEFAULT_END_CARD_URL, help="End-card destination URL.")
    p_asm.add_argument("--end-card-duration", type=float, default=DEFAULT_END_CARD_DURATION_S, help="End-card duration in seconds.")
    p_asm.add_argument("--ai-disclosure-badge", action="store_true", help="Overlay subtle 'Made with AI' badge.")
    p_asm.add_argument("--probe", action="store_true", help="Inspect source media with ffprobe (also allowed with --dry-run).")
    p_asm.add_argument("--overwrite", "-f", action="store_true", help="Allow overwriting existing output files.")
    p_asm.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S, help="Subprocess timeout in seconds (default: 600).")
    p_asm.add_argument("--dry-run", action="store_true", help="Validate inputs and emit ffmpeg command without encoding.")
    p_asm.add_argument(
        "--command-format",
        choices=("shell", "json"),
        default="shell",
        help="Dry-run command output format (default: shell).",
    )
    p_asm.set_defaults(func=_cmd_assemble)

    # batch-from-manifest
    p_batch = sub.add_parser(
        "batch-from-manifest",
        help="Batch-assemble 9:16 reels from a qc_reviewer.py manifest JSON + reel recipes JSON (mandatory 'Made with AI', PASS-only default).",
    )
    p_batch.add_argument("--manifest", "-m", type=Path, required=True, help="qc_reviewer.py exported manifest JSON.")
    p_batch.add_argument("--recipes", "-r", type=Path, required=True, help="Reel recipes JSON (e.g., REEL_RECIPES_Q1_2027.json).")
    p_batch.add_argument("--output-dir", "-o", type=Path, required=True, help="Destination directory for rendered MP4/SRT reels.")
    p_batch.add_argument("--assets-root", type=Path, default=None, help="Optional root directory to resolve manifest rel_path entries safely.")
    p_batch.add_argument(
        "--only-verdict",
        action="append",
        default=None,
        help="Allowed QC verdict(s) (default: PASS; PASS_WITH_NOTES allowed; FAIL strictly forbidden).",
    )
    p_batch.add_argument("--keepers-first", action="store_true", help="Prioritize keeper=true assets and render keeper reels first.")
    p_batch.add_argument("--keepers-only", action="store_true", help="Only assemble assets flagged keeper=true.")
    p_batch.add_argument("--audio-bed", type=Path, default=None, help="Optional pure instrumental procedural WAV bed (no AI voice).")
    p_batch.add_argument(
        "--audio-mode",
        choices=sorted(VALID_BATCH_AUDIO_OVERRIDES),
        default="recipe",
        help="Audio mode: 'recipe' (honors each recipe's muted/bed), 'muted' (force -an), or 'bed' (apply --audio-bed to all).",
    )
    p_batch.add_argument("--audio-volume", type=float, default=0.85, help="Audio bed volume multiplier (default: 0.85).")
    p_batch.add_argument("--audio-fade-in", type=float, default=0.5, help="Audio fade-in duration in seconds.")
    p_batch.add_argument("--audio-fade-out", type=float, default=1.2, help="Audio fade-out duration in seconds.")
    p_batch.add_argument("--width", type=int, default=DEFAULT_WIDTH, help="Output width (default: 1080).")
    p_batch.add_argument("--height", type=int, default=DEFAULT_HEIGHT, help="Output height (default: 1920).")
    p_batch.add_argument("--fps", type=int, default=DEFAULT_FPS, help="Output FPS (default: 30).")
    p_batch.add_argument("--crf", type=int, default=DEFAULT_CRF, help="x264 CRF quality 0-51 (default: 18).")
    p_batch.add_argument("--preset", default=DEFAULT_PRESET, help="x264 preset (default: medium).")
    p_batch.add_argument("--fit", choices=("cover", "contain"), default="cover", help="Default aspect fit mode.")
    p_batch.add_argument("--end-card-title", default=DEFAULT_END_CARD_TITLE, help="Default end-card headline text.")
    p_batch.add_argument("--end-card-url", default=DEFAULT_END_CARD_URL, help="Default end-card URL (default: goalworld.fun/reader).")
    p_batch.add_argument("--end-card-duration", type=float, default=DEFAULT_END_CARD_DURATION_S, help="Default end-card duration in seconds.")
    p_batch.add_argument("--no-end-card", action="store_true", help="Disable end-card overlay on batch reels.")
    p_batch.add_argument("--hook-font", default="", help="Optional explicit TrueType font file path for drawtext overlays.")
    p_batch.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS_PER_LINE, help="Max chars/line for recipe beat SRT wrapping.")
    p_batch.add_argument("--reel-id", action="append", default=None, help="Filter batch to specific reel_id(s).")
    p_batch.add_argument("--limit", type=int, default=None, help="Cap number of reels planned/rendered (after --keepers-first sorting).")
    p_batch.add_argument(
        "--allow-duplicate-shots",
        action="store_true",
        help="Allow multiple recipes to reuse the same (scene, shot) pair (disabled by default to prevent visual repetition).",
    )
    p_batch.add_argument("--no-check-files", action="store_true", help="Skip on-disk existence checks (for synthetic dry-run planning).")
    p_batch.add_argument("--overwrite", "-f", action="store_true", help="Allow overwriting existing output reels.")
    p_batch.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S, help="Per-reel ffmpeg timeout in seconds.")
    p_batch.add_argument("--dry-run", action="store_true", help="Plan and emit ffmpeg commands without encoding or mutating output-dir.")
    p_batch.add_argument(
        "--command-format",
        choices=("summary", "shell", "json"),
        default="summary",
        help="Output format for dry-run / batch report (default: summary).",
    )
    p_batch.add_argument("--report-out", type=Path, default=None, help="Optional JSON path to write batch plan/render report.")
    p_batch.set_defaults(func=_cmd_batch_from_manifest)

    # validate-srt
    p_val = sub.add_parser("validate-srt", help="Parse and validate an SRT subtitle file.")
    p_val.add_argument("srt", type=Path, help="Path to .srt file.")
    p_val.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS_PER_LINE)
    p_val.add_argument("--max-lines", type=int, default=DEFAULT_MAX_LINES)
    p_val.add_argument("--max-cps", type=float, default=DEFAULT_MAX_CPS)
    p_val.add_argument("--strict-warnings", action="store_true", help="Exit 1 if readability warnings exist.")
    p_val.add_argument("--format", choices=("text", "json"), default="text")
    p_val.set_defaults(func=_cmd_validate_srt)

    # beats-to-srt
    p_b2s = sub.add_parser(
        "beats-to-srt",
        help="Convert beat JSON ([{\"start\": 0.0, \"end\": 2.4, \"text\": \"...\"}]) to canonical SRT.",
    )
    p_b2s.add_argument("beats", type=Path, help="Path to beat JSON file.")
    p_b2s.add_argument("--output", "-o", type=Path, default=None, help="Output .srt file path (default: stdout).")
    p_b2s.add_argument("--overwrite", "-f", action="store_true", help="Allow overwriting an existing --output SRT file.")
    p_b2s.add_argument("--wrap-chars", type=int, default=DEFAULT_MAX_CHARS_PER_LINE, help="Line wrap width (0 disables).")
    p_b2s.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS_PER_LINE, help="Readability check width.")
    p_b2s.set_defaults(func=_cmd_beats_to_srt)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
        return 0 if code == 0 else 2
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
