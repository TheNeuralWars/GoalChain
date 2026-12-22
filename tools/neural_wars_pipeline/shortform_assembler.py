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

TOOL_NAME = "neural-wars-shortform-assembler"
TOOL_VERSION = "1.0.0"

DEFAULT_WIDTH = 1080
DEFAULT_HEIGHT = 1920
DEFAULT_FPS = 30
DEFAULT_CRF = 18
DEFAULT_PRESET = "medium"
DEFAULT_TIMEOUT_S = 600.0
DEFAULT_MAX_CHARS_PER_LINE = 42
DEFAULT_MAX_LINES = 2
DEFAULT_MAX_CPS = 22.0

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
    s = s.replace("'", r"'\''")
    return s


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
    if spec.audio_bed is not None and spec.keep_source_audio:
        raise ValueError("Cannot combine --audio-bed with --keep-source-audio; choose one.")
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

    # Optional hook title card overlay (upper safe zone for vertical social feeds)
    if spec.hook_title.strip():
        font_opt = (
            f"fontfile='{escape_ffmpeg_filter_path(Path(spec.hook_font))}':"
            if spec.hook_font
            else ""
        )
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

    # Optional subtle 'Made with AI' disclosure watermark
    if spec.ai_disclosure_badge:
        vf_parts.append(
            "drawtext=text='Made with AI':"
            "fontsize=24:fontcolor=0xEEF1F8@0.85:borderw=2:bordercolor=0x000000@0.8:"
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

    cmd.extend(["-vf", ",".join(vf_parts)])

    if spec.duration_s is not None:
        if spec.duration_s <= 0:
            raise ValueError("Duration must be positive.")
        cmd.extend(["-t", f"{spec.duration_s:.3f}"])

    # Audio handling (muted-first unless audio-bed or keep-source-audio)
    if spec.audio_bed is not None:
        af_parts = [f"volume={spec.audio_volume:.3f}"]
        if spec.audio_fade_in_s > 0:
            af_parts.append(f"afade=t=in:st=0:d={spec.audio_fade_in_s:.3f}")
        if spec.audio_fade_out_s > 0 and spec.duration_s is not None:
            fade_out_start = max(0.0, spec.duration_s - spec.audio_fade_out_s)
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
        and args.audio_bed is not None
        and args.audio_fade_out > 0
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
                    "resolution": f"{spec.width}x{spec.height}",
                    "fps": spec.fps,
                    "fit": spec.fit,
                    "muted": spec.audio_bed is None and not spec.keep_source_audio,
                    "has_audio_bed": spec.audio_bed is not None,
                    "has_subtitles": spec.subtitles_path is not None,
                    "has_hook_card": bool(spec.hook_title.strip()),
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


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="shortform_assembler",
        description="The Neural Wars 9:16 Vertical Shortform Assembly & SRT Subtitles Helper.",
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
        help="Build (or --dry-run) a 9:16 vertical H.264 shortform render via ffmpeg.",
    )
    p_asm.add_argument("--input", "-i", type=Path, required=True, help="Source video path.")
    p_asm.add_argument("--output", "-o", type=Path, required=True, help="Destination MP4 path.")
    p_asm.add_argument("--width", type=int, default=DEFAULT_WIDTH, help="Output width (default: 1080).")
    p_asm.add_argument("--height", type=int, default=DEFAULT_HEIGHT, help="Output height (default: 1920).")
    p_asm.add_argument("--fps", type=int, default=DEFAULT_FPS, help="Output FPS (default: 30).")
    p_asm.add_argument("--crf", type=int, default=DEFAULT_CRF, help="x264 CRF quality 0-51 (default: 18).")
    p_asm.add_argument("--preset", default=DEFAULT_PRESET, help="x264 preset (default: medium).")
    p_asm.add_argument("--fit", choices=("cover", "contain"), default="cover", help="Aspect fit mode.")
    p_asm.add_argument("--duration", type=float, default=None, help="Optional target duration in seconds.")
    p_asm.add_argument("--srt", type=Path, default=None, help="Optional .srt or .ass subtitle file to burn in.")
    p_asm.add_argument("--beats", type=Path, default=None, help="Optional beat JSON file to convert to SRT & burn in.")
    p_asm.add_argument("--srt-out", type=Path, default=None, help="Optional path to write generated SRT from --beats.")
    p_asm.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS_PER_LINE, help="Max chars/line readability check.")
    p_asm.add_argument("--audio-bed", type=Path, default=None, help="Optional instrumental audio bed file to mux.")
    p_asm.add_argument("--no-loop-audio", action="store_true", help="Do not loop --audio-bed.")
    p_asm.add_argument("--audio-volume", type=float, default=0.85, help="Audio bed volume multiplier (default: 0.85).")
    p_asm.add_argument("--audio-fade-in", type=float, default=0.5, help="Audio fade-in duration in seconds.")
    p_asm.add_argument("--audio-fade-out", type=float, default=1.2, help="Audio fade-out duration in seconds.")
    p_asm.add_argument("--keep-source-audio", action="store_true", help="Keep original input audio instead of muted output.")
    p_asm.add_argument("--hook-title", default="", help="Optional opening hook title card text.")
    p_asm.add_argument("--hook-subtitle", default="", help="Optional opening hook subtitle text.")
    p_asm.add_argument("--hook-duration", type=float, default=2.5, help="Hook card display duration in seconds.")
    p_asm.add_argument("--hook-font", default="", help="Optional explicit TrueType font file path for hook drawtext.")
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
