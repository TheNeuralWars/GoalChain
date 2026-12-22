#!/usr/bin/env python3
"""Deterministic Bilingual EN/ES SRT/VTT Caption Validator & Normalizer (Canon v7.1).

Fail-closed caption/subtitle validator and normalizer for *The Neural Wars*
(Book 1: *Fractured Code*, Canon v7.1) teasers, trailers, and shortform reels.
Validates single-track (EN or ES) or bilingual (EN + ES) SRT (`.srt`) and
WebVTT (`.vtt`) caption tracks, emits a deterministic finite JSON report with
per-gate verdicts and canonical SHA-256 checksums, and optionally writes
normalized WebVTT (`.vtt`) and/or SRT (`.srt`) files via atomic temp-file writes.

Enforced Fail-Closed Gates:
  1. I/O & Filesystem Hardening (`O_NOFOLLOW` + `O_NONBLOCK`):
     - Refuses symlinks (leaf and every ancestor directory via dir_fd + O_NOFOLLOW),
       FIFOs/named pipes, device nodes, sockets, directories, oversized files
       (`> max_bytes`), path traversal (`..`, URL-encoded, URI schemes, control
       chars, out-of-root escapes when `--root` is provided), invalid UTF-8, and
       embedded NUL bytes (`\\x00`).
     - Refuses symlinks and input/output collisions on all output paths; uses
       atomic sibling temp-file writes (`O_CREAT | O_EXCL | O_NOFOLLOW` + `os.replace`).
     - Strict finite JSON output (`allow_nan=False`, `sort_keys=True`, canonical
       SHA-256 checksums).
  2. Syntax & Structure (SRT & WebVTT):
     - Validates SubRip (`.srt`) and W3C WebVTT (`.vtt`) syntax, headers,
       timestamps (`HH:MM:SS,mmm` / `HH:MM:SS.mmm` / `MM:SS.mmm`), and non-empty
       cue text.
  3. Timing Monotonicity & Cue Duration Bounds:
     - Strictly increasing, non-overlapping timestamps (`start < end`,
       `prev.end <= next.start`) using exact integer millisecond math.
     - Configurable min/max cue duration bounds (default `0.5s` – `7.0s`).
  4. Readability (CPS & Line Layout):
     - Configurable max reading speed in characters per second (default `20.0` CPS).
     - Configurable max characters per line (default `42`) and max lines per cue
       (default `2`).
  5. Bilingual EN/ES Sync Parity (when both EN and ES tracks are supplied):
     - Cue count parity, total duration parity, end-card cue start/end alignment,
       and per-cue timing drift within configurable tolerances.
  6. Mandatory Disclosure End-Card:
     - EN tracks require genuine Latin ASCII `"Made with AI"` in the final cue(s).
     - ES tracks require genuine Latin ASCII `"Hecho con IA"` or `"Made with AI"`
       in the final cue(s).
     - Blocks homoglyph, ZWSP/Cf, combining-mark, BiDi, and negation spoofing.
  7. Zero AI Voiceover Metadata Guard:
     - Scans WebVTT headers, `NOTE`/`STYLE`/`REGION` blocks, cue IDs, cue settings,
       `<v ...>` voice spans, and all cue text (raw + confusable-folded) to reject
       AI voice, TTS, synthetic narration, voice cloning, and TTS vendor engines
       (including homoglyph/ZWSP/punctuation evasion and EN/ES phrasing).
  8. Canon v7.1 Homoglyph/ZWSP Lint:
     - Reuses `canon_lint.py` + confusable folding (`preqc.fold_canon_confusables`)
       to reject pre-v7 names (`Neo-Veridia`, `Veridia`, `Eli Roth`, `Voice of the Void`),
       Kora Vega as Mileo's sister / `Kora Chen` (including cross-cue splits),
       retail store/marketplace names (`Amazon`, `Kindle`, `KDP`, `Kobo`, etc.),
       exact launch dates / non-2027 release years, brand-separation leaks
       (`GoalChain`, `Solana`, `mainnet`, `devnet`, `token`, `crypto`, `web3`,
       `wallet`, etc.), investment/financial-return claims, wrong pricing/chapter
       counts, pragma bypass attempts, secrets, and unresolved placeholders.

Exit codes (when invoked via CLI):
  0 = PASS (all gates passed; requested normalized outputs written atomically)
  1 = FAIL (fail-closed validation gate failure; normalized caption files are NOT written)
  2 = invalid CLI usage, missing files, symlink/FIFO/device/traversal/out-of-root
      refusal, oversized file, invalid UTF-8 / NUL byte, or I/O error
"""

from __future__ import annotations

import argparse
import dataclasses
import errno
import hashlib
import json
import math
import os
import re
import stat
import sys
import unicodedata
from pathlib import Path
from typing import Any, Mapping, Sequence
from urllib.parse import unquote

if __package__ in (None, ""):
    _pkg_parent = str(Path(__file__).resolve().parents[2])
    if _pkg_parent not in sys.path:
        sys.path.insert(0, _pkg_parent)
    from tools.neural_wars_pipeline import (
        CANON_VERSION,
        canon_continuity_qc,
        canon_lint,
        festival_bundle,
        trailer_pack,
    )
    from tools.neural_wars_pipeline import visual_drift_preqc as preqc
else:
    from . import (
        CANON_VERSION,
        canon_continuity_qc,
        canon_lint,
        festival_bundle,
        trailer_pack,
    )
    from . import visual_drift_preqc as preqc

TOOL_NAME = preqc.TOOL_NAME
TOOL_VERSION = preqc.TOOL_VERSION
SCHEMA_VERSION = "1.0.0"
REPORT_TYPE = "bilingual_caption_sync_validation"

DEFAULT_REPORT_FILENAME = "caption_sync_report.json"

DEFAULT_MAX_BYTES = 2 * 1024 * 1024  # 2 MiB default cap for subtitle files
MAX_ALLOWED_BYTES = 16 * 1024 * 1024  # 16 MiB hard ceiling
DEFAULT_MAX_CPS = 20.0
DEFAULT_MAX_CHARS_PER_LINE = 42
DEFAULT_MAX_LINES = 2
DEFAULT_MIN_CUE_SEC = 0.5
DEFAULT_MAX_CUE_SEC = 7.0
DEFAULT_SYNC_MAX_CUE_DIFF = 0
DEFAULT_SYNC_DURATION_TOL_SEC = 1.0
DEFAULT_SYNC_END_CARD_TOL_SEC = 1.0
DEFAULT_SYNC_PER_CUE_TOL_SEC = 1.5
DEFAULT_END_CARD_TAIL_CUES = 2

VALID_FORMATS: frozenset[str] = frozenset({"srt", "vtt"})
VALID_LANGUAGES: frozenset[str] = frozenset({"en", "es"})
VALID_NORMALIZE_FORMATS: frozenset[str] = frozenset({"none", "vtt", "srt", "both"})

CANON_CHAPTER_COUNT = festival_bundle.CANON_CHAPTER_COUNT

_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_READ_CHUNK_SIZE = 65536
_URI_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]{1,}:")

# Timestamp regexes (strict ASCII bounds: MM and SS in [00, 59], mmm in [000, 999])
_SRT_TS_RE = re.compile(
    r"^(?P<h>\d{2,}):(?P<m>[0-5]\d):(?P<s>[0-5]\d)[,.](?P<ms>\d{3})$",
    re.ASCII,
)
_VTT_TS_RE = re.compile(
    r"^(?:(?P<h>\d{2,}):)?(?P<m>[0-5]\d):(?P<s>[0-5]\d)\.(?P<ms>\d{3})$",
    re.ASCII,
)

# WebVTT voice span extractor (speaker names audited in strict voice-field mode)
_VTT_VOICE_SPAN_RE = re.compile(r"<v([^>]*)>", re.IGNORECASE)

# Inline caption markup stripped ONLY for readability length/CPS calculation
# (raw cue text including <v ...> tags is ALWAYS scanned by AI-voice & canon gates)
_CAPTION_INLINE_TAG_RE = re.compile(
    r"</?(?:i|b|u|c(?:\.[^>\s]+)*|v(?:\.[^>\s]+)*(?:\s+[^>]*)?|ruby|rt|lang(?:\s+[^>]*)?|font(?:\s+[^>]*)?)>"
    r"|<\d{2,}:\d{2}:\d{2}\.\d{3}>|<\d{2}:\d{2}\.\d{3}>"
    r"|\{\\[^}\n]*\}",
    re.IGNORECASE,
)

# WebVTT header key: value detector
_VTT_HEADER_KV_RE = re.compile(r"^(?P<key>[A-Za-z0-9_.\-\s]{1,64})\s*:\s*(?P<val>.*)$")

# Genuine Spanish "Hecho con IA" disclosure (strict Latin ASCII, no homoglyph/ZWSP folding)
_GENUINE_HECHO_CON_IA_RE = re.compile(
    r"\bhecho\s+con\s+ia\b",
    re.IGNORECASE | re.ASCII,
)
_ES_DISCLOSURE_NEGATION_RE = re.compile(
    r"(?:^|[\s(\[;,:./\-])(?:not|never|no|without|zero|non-?|nunca|sin|ni|ningun[oa]?|"
    r"no\s+fue|no\s+esta|no\s+es)\s+"
    r"(?:actually\s+|really\s+|entirely\s+|wholly\s+|totalmente\s+)?$",
    re.IGNORECASE,
)

# Spanish & extra AI voiceover / TTS / voice-cloning patterns (applied to confusable-folded text)
_ES_AI_VOICE_PROSE_RE = re.compile(
    r"(?:^|[^a-z0-9])("
    r"voz[\s_-]+(?:de[\s_-]+|con[\s_-]+|por[\s_-]+)?ia"
    r"|voces[\s_-]+(?:de[\s_-]+|con[\s_-]+)?ia"
    r"|voz[\s_-]+sintetica"
    r"|voces[\s_-]+sinteticas"
    r"|voz[\s_-]+clonada"
    r"|voces[\s_-]+clonadas"
    r"|clon(?:acion|ado|ada)?[\s_-]+de[\s_-]+voz"
    r"|narracion[\s_-]+(?:con[\s_-]+|de[\s_-]+|por[\s_-]+)?(?:ia|sintetica|clonada)"
    r"|narrador[\s_-]+(?:de[\s_-]+|con[\s_-]+)?(?:ia|sintetico)"
    r"|locucion[\s_-]+(?:con[\s_-]+|de[\s_-]+|por[\s_-]+)?(?:ia|sintetica|clonada)"
    r"|doblaje[\s_-]+(?:con[\s_-]+|de[\s_-]+|por[\s_-]+)?(?:ia|sintetico)"
    r"|texto[\s_-]+a[\s_-]+voz"
    r"|sintesis[\s_-]+de[\s_-]+voz"
    r"|audio[\s_-]+de[\s_-]+voz[\s_-]+ia"
    r")(?=$|[^a-z0-9])",
    re.IGNORECASE,
)

# Punctuation-separated or compact evasion (e.g., "T.T.S", "T-T-S", "A.I. voice", "voz de I.A.")
_PUNCT_EVASION_TTS_RE = re.compile(
    r"(?:^|[^a-z0-9])("
    r"t[.\-_/\s]?t[.\-_/\s]?s"
    r"|a[.\-_]+i[.\-_/\s]+(?:voices?|vocals?|voice[\s._-]*overs?|narrat(?:ion|or)|speech|dubbing)"
    r"|voz[\s._-]+(?:de[\s._-]+|con[\s._-]+)?i[.\-_]+a"
    r"|i[.\-_]+a[.\-_/\s]+(?:voz|voces|narracion|locucion|doblaje)"
    r")(?=$|[^a-z0-9])",
    re.IGNORECASE,
)

# Unambiguous AI voice / TTS engines safe to match in general prose (unlike bare "neural" or "ai")
_PROSE_AI_VOICE_ENGINE_RE = re.compile(
    r"(?:^|[^a-z0-9])("
    r"xtts|rvc|fish[\s_\-]*audio|azure[\s_\-]*neural|suno[\s_\-]*vocals?|"
    r"ai[\s_\-]*dubbing|dubbing[\s_\-]*ai|wavenet|deepfake[\s_\-]*voice|"
    r"voice[\s_\-]*ai|tortoise[\s_\-]*tts|piper[\s_\-]*tts|kokoro[\s_\-]*tts|"
    r"chatterbox[\s_\-]*tts|f5[\s_\-]*tts|openvoice|heygen|synthesia|"
    r"google[\s_\-]*tts|amazon[\s_\-]*polly|synth(?:etic|esized)?[\s_\-]+vocals?|"
    r"clon(?:e|ed|ing)[\s_\-]+vocals?"
    r")(?=$|[^a-z0-9])",
    re.IGNORECASE,
)
_COMPACT_VENDOR_TOKENS: tuple[tuple[str, str], ...] = (
    ("elevenlabs", "ElevenLabs"),
    ("texttospeech", "text-to-speech"),
    ("voiceclone", "voice clone"),
    ("voicecloning", "voice cloning"),
    ("syntheticvoice", "synthetic voice"),
    ("synthesizedvoice", "synthesized voice"),
    ("clonedvoice", "cloned voice"),
    ("aivoiceover", "AI voiceover"),
    ("aivoice", "AI voice"),
    ("vozclonada", "voz clonada"),
    ("vozsintetica", "voz sintetica"),
    ("textoavoz", "texto a voz"),
)

# Voice / audio / generator metadata header keys where single-token AI/TTS values are forbidden
_STRICT_VOICE_HEADER_KEYS: frozenset[str] = frozenset({
    "voice",
    "voiceover",
    "voice_over",
    "voice-over",
    "narrator",
    "narration",
    "audio",
    "audio_source",
    "audio-source",
    "tts",
    "tts_engine",
    "tts-engine",
    "speech",
    "speaker",
    "engine",
    "voice_engine",
    "voice-engine",
    "voice_mode",
    "voice-mode",
    "voice_source",
    "voice-source",
    "voice_type",
    "voice-type",
    "provider",
    "generator",
    "model",
    "synth",
    "dubbing",
    "voz",
    "locucion",
    "narrador",
})

_POLICY_HEADER_KEYS: frozenset[str] = frozenset({
    "policy",
    "voice_policy",
    "voice-policy",
    "audio_policy",
    "audio-policy",
    "disclosure",
    "compliance",
    "notice",
})

_SINGLE_TOKEN_AI_HEADER_RE = re.compile(
    r"(?:^|[\s_\-/:.])("
    r"ai|ia|tts|synthetic|synthesized|sintetica|sintetico|cloned|clone|clonada|clonado|"
    r"generated|machine|robotic|deepfake|neural|polly|xtts|rvc|wavenet|piper|kokoro|"
    r"coqui|cartesia|murf|elevenlabs|playht|wellsaid|openvoice|heygen|synthesia"
    r")(?:$|[\s_\-/:.\d])",
    re.IGNORECASE,
)

_AI_VOICE_BILINGUAL_NEGATION_RE = re.compile(
    r"(?:^|[\s(\[;,:./\-])(?:zero|no|without|never|excludes?|forbids?|prohibits?|"
    r"free\s+of|non-?|sin|cero|nunca|ningun[oa]?|prohibid[oa])\s+"
    r"(?:any\s+|use\s+of\s+|uso\s+de\s+)?$",
    re.IGNORECASE,
)

# Ordered gate names for deterministic reporting
GATE_NAMES: tuple[str, ...] = (
    "io_and_strict_json",
    "syntax_and_parsing",
    "timing_monotonicity",
    "cue_duration_bounds",
    "readability_cps_and_layout",
    "bilingual_sync_parity",
    "mandatory_ai_disclosure",
    "zero_ai_voice",
    "canon_v7_1",
)


# ---------------------------------------------------------------------------
# Configuration, Models & Exceptions
# ---------------------------------------------------------------------------

def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_strict_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _canon_float(value: float, digits: int = 3) -> float:
    rounded = round(float(value), digits)
    return 0.0 if rounded == 0.0 else rounded


@dataclasses.dataclass(frozen=True)
class CaptionSyncConfig:
    """Validated, strictly finite configuration for caption validation & sync."""

    max_bytes: int = DEFAULT_MAX_BYTES
    max_cps: float = DEFAULT_MAX_CPS
    max_chars_per_line: int = DEFAULT_MAX_CHARS_PER_LINE
    max_lines: int = DEFAULT_MAX_LINES
    min_cue_sec: float = DEFAULT_MIN_CUE_SEC
    max_cue_sec: float = DEFAULT_MAX_CUE_SEC
    sync_max_cue_diff: int = DEFAULT_SYNC_MAX_CUE_DIFF
    sync_duration_tol_sec: float = DEFAULT_SYNC_DURATION_TOL_SEC
    sync_end_card_tol_sec: float = DEFAULT_SYNC_END_CARD_TOL_SEC
    sync_per_cue_tol_sec: float = DEFAULT_SYNC_PER_CUE_TOL_SEC
    end_card_tail_cues: int = DEFAULT_END_CARD_TAIL_CUES

    def __post_init__(self) -> None:
        if not _is_strict_int(self.max_bytes) or not (1 <= self.max_bytes <= MAX_ALLOWED_BYTES):
            raise CaptionSyncError(
                f"max_bytes must be an integer in [1, {MAX_ALLOWED_BYTES}] (got {self.max_bytes!r}).",
                exit_code=2,
            )
        if not _is_strict_finite_number(self.max_cps) or float(self.max_cps) <= 0.0:
            raise CaptionSyncError(
                f"max_cps must be a positive finite number (got {self.max_cps!r}).",
                exit_code=2,
            )
        if not _is_strict_int(self.max_chars_per_line) or self.max_chars_per_line < 1:
            raise CaptionSyncError(
                f"max_chars_per_line must be a positive integer (got {self.max_chars_per_line!r}).",
                exit_code=2,
            )
        if not _is_strict_int(self.max_lines) or self.max_lines < 1:
            raise CaptionSyncError(
                f"max_lines must be a positive integer (got {self.max_lines!r}).",
                exit_code=2,
            )
        if not _is_strict_finite_number(self.min_cue_sec) or float(self.min_cue_sec) <= 0.0:
            raise CaptionSyncError(
                f"min_cue_sec must be a positive finite number (got {self.min_cue_sec!r}).",
                exit_code=2,
            )
        if not _is_strict_finite_number(self.max_cue_sec) or float(self.max_cue_sec) <= 0.0:
            raise CaptionSyncError(
                f"max_cue_sec must be a positive finite number (got {self.max_cue_sec!r}).",
                exit_code=2,
            )
        if float(self.min_cue_sec) > float(self.max_cue_sec):
            raise CaptionSyncError(
                f"min_cue_sec ({self.min_cue_sec}) cannot exceed max_cue_sec ({self.max_cue_sec}).",
                exit_code=2,
            )
        if not _is_strict_int(self.sync_max_cue_diff) or self.sync_max_cue_diff < 0:
            raise CaptionSyncError(
                f"sync_max_cue_diff must be a non-negative integer (got {self.sync_max_cue_diff!r}).",
                exit_code=2,
            )
        for field_name in (
            "sync_duration_tol_sec",
            "sync_end_card_tol_sec",
            "sync_per_cue_tol_sec",
        ):
            val = getattr(self, field_name)
            if not _is_strict_finite_number(val) or float(val) < 0.0:
                raise CaptionSyncError(
                    f"{field_name} must be a non-negative finite number (got {val!r}).",
                    exit_code=2,
                )
        if not _is_strict_int(self.end_card_tail_cues) or self.end_card_tail_cues < 1:
            raise CaptionSyncError(
                f"end_card_tail_cues must be an integer >= 1 (got {self.end_card_tail_cues!r}).",
                exit_code=2,
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "end_card_tail_cues": int(self.end_card_tail_cues),
            "max_bytes": int(self.max_bytes),
            "max_chars_per_line": int(self.max_chars_per_line),
            "max_cps": _canon_float(float(self.max_cps), 3),
            "max_cue_sec": _canon_float(float(self.max_cue_sec), 3),
            "max_lines": int(self.max_lines),
            "min_cue_sec": _canon_float(float(self.min_cue_sec), 3),
            "sync_duration_tol_sec": _canon_float(float(self.sync_duration_tol_sec), 3),
            "sync_end_card_tol_sec": _canon_float(float(self.sync_end_card_tol_sec), 3),
            "sync_max_cue_diff": int(self.sync_max_cue_diff),
            "sync_per_cue_tol_sec": _canon_float(float(self.sync_per_cue_tol_sec), 3),
        }


@dataclasses.dataclass(frozen=True)
class CaptionViolation:
    """Single fail-closed validation, timing, readability, disclosure, or canon finding."""

    gate: str
    code: str
    track: str
    location: str
    message: str
    severity: str = "error"

    def to_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "gate": self.gate,
            "location": self.location,
            "message": self.message,
            "severity": self.severity,
            "track": self.track,
        }


class CaptionSyncError(ValueError):
    """Fail-closed I/O, security, configuration, or strict-JSON error."""

    def __init__(
        self,
        message: str,
        *,
        violations: Sequence[CaptionViolation] = (),
        exit_code: int = 2,
    ) -> None:
        super().__init__(message)
        self.violations: tuple[CaptionViolation, ...] = tuple(violations)
        self.exit_code: int = int(exit_code)


@dataclasses.dataclass(frozen=True)
class CaptionCue:
    """Parsed subtitle cue with exact integer millisecond timestamps."""

    index: int
    raw_index: int | None
    start_ms: int
    end_ms: int
    text: str
    raw_text: str
    cue_id: str | None = None
    settings: str = ""
    line_number: int = 0

    @property
    def start_sec(self) -> float:
        return _canon_float(self.start_ms / 1000.0, 3)

    @property
    def end_sec(self) -> float:
        return _canon_float(self.end_ms / 1000.0, 3)

    @property
    def duration_ms(self) -> int:
        return self.end_ms - self.start_ms

    @property
    def duration_sec(self) -> float:
        return _canon_float(self.duration_ms / 1000.0, 3)

    @property
    def lines(self) -> list[str]:
        return [ln for ln in self.text.split("\n") if ln]

    @property
    def visible_lines(self) -> list[str]:
        out: list[str] = []
        for ln in self.lines:
            cleaned = _CAPTION_INLINE_TAG_RE.sub("", ln).strip()
            out.append(cleaned)
        return out

    @property
    def visible_text(self) -> str:
        return " ".join(ln for ln in self.visible_lines if ln)

    @property
    def char_count(self) -> int:
        return len(self.visible_text)

    @property
    def cps(self) -> float | None:
        if self.duration_ms <= 0:
            return None
        return _canon_float(self.char_count / (self.duration_ms / 1000.0), 3)


@dataclasses.dataclass(frozen=True)
class ParsedCaptionTrack:
    """Parsed SRT or WebVTT caption track with extracted metadata & notes."""

    language: str
    source_format: str
    source_name: str
    cues: tuple[CaptionCue, ...]
    header_lines: tuple[tuple[int, str], ...]
    metadata_headers: tuple[tuple[int, str, str], ...]
    note_blocks: tuple[tuple[int, str], ...]
    raw_sha256: str
    raw_bytes: int


# ---------------------------------------------------------------------------
# Strict Finite JSON & Canonical SHA-256 Helpers
# ---------------------------------------------------------------------------

def dump_json_strict(payload: Mapping[str, Any]) -> str:
    """Serialize payload deterministically with sort_keys=True and allow_nan=False."""
    bad_paths = preqc._find_non_finite_paths(payload)
    if bad_paths:
        raise CaptionSyncError(
            f"Non-finite floating-point value(s) forbidden in JSON output: {', '.join(bad_paths)}",
            violations=[
                CaptionViolation(
                    gate="io_and_strict_json",
                    code="NON_FINITE_NUMBER",
                    track="report",
                    location=p,
                    message="NaN/Infinity is forbidden in strict finite JSON.",
                )
                for p in bad_paths
            ],
            exit_code=2,
        )
    return (
        json.dumps(
            payload,
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    )


def compute_report_sha256(report: Mapping[str, Any]) -> str:
    """Compute canonical deterministic SHA-256 digest over report excluding `report_sha256`."""
    canonical_body = {k: v for k, v in report.items() if k != "report_sha256"}
    bad_paths = preqc._find_non_finite_paths(canonical_body)
    if bad_paths:
        raise CaptionSyncError(
            f"Non-finite floating-point value(s) forbidden in JSON report: {', '.join(bad_paths)}",
            exit_code=2,
        )
    encoded = json.dumps(
        canonical_body,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _parse_utc_iso_timestamp(raw_ts: Any) -> str:
    try:
        return festival_bundle._parse_utc_iso_timestamp(raw_ts)
    except festival_bundle.FestivalBundleError as exc:
        raise CaptionSyncError(
            str(exc),
            violations=[
                CaptionViolation(
                    gate="io_and_strict_json",
                    code=v.code,
                    track="cli",
                    location=v.location,
                    message=v.message,
                )
                for v in exc.violations
            ],
            exit_code=2,
        ) from exc


# ---------------------------------------------------------------------------
# Fail-Closed Path, Symlink, FIFO (O_NONBLOCK), Size & UTF-8 I/O Hardening
# ---------------------------------------------------------------------------

def _decode_iterative(raw: str) -> str:
    decoded = raw
    for _ in range(5):
        nxt = unquote(decoded)
        if nxt == decoded:
            break
        decoded = nxt
    return decoded


def _reject_unsafe_path_syntax(path: Path | str, label: str) -> Path:
    """Refuse empty paths, control/NUL chars, URI schemes, and any `..` traversal segment."""
    raw = os.fspath(path)
    if not isinstance(raw, str) or not raw.strip():
        raise CaptionSyncError(
            f"Refusing empty path for {label}",
            violations=[CaptionViolation("io_and_strict_json", "EMPTY_PATH", label, label, "Path cannot be empty.")],
            exit_code=2,
        )
    decoded = _decode_iterative(raw)
    if (
        "\x00" in raw
        or "\x00" in decoded
        or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw)
        or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in decoded)
    ):
        raise CaptionSyncError(
            f"Refusing control/NUL characters in {label}: {raw!r}",
            violations=[
                CaptionViolation("io_and_strict_json", "CONTROL_CHAR_PATH", label, label, f"Unsafe characters in {raw!r}")
            ],
            exit_code=2,
        )
    if _URI_SCHEME_RE.match(raw) or _URI_SCHEME_RE.match(decoded):
        raise CaptionSyncError(
            f"Refusing URI scheme in {label}: {raw!r}",
            violations=[
                CaptionViolation("io_and_strict_json", "URI_SCHEME_PATH", label, label, f"Forbidden URI scheme in {raw!r}")
            ],
            exit_code=2,
        )
    raw_segs = re.split(r"[/\\]+", raw)
    dec_segs = re.split(r"[/\\]+", decoded)
    p = Path(raw)
    if ".." in p.parts or ".." in raw_segs or ".." in dec_segs:
        raise CaptionSyncError(
            f"Refusing path traversal ('..') for {label}: {raw!r}",
            violations=[
                CaptionViolation("io_and_strict_json", "PATH_TRAVERSAL", label, label, f"Forbidden '..' segment in {raw!r}")
            ],
            exit_code=2,
        )
    return p


def _validate_dir_chain_nofollow(path: Path, label: str) -> Path:
    """Verify every component of an existing directory is a real non-symlink directory."""
    safe_path = _reject_unsafe_path_syntax(path, label)
    if safe_path.is_symlink():
        raise CaptionSyncError(
            f"Refusing symlink for {label}: {safe_path}",
            violations=[
                CaptionViolation("io_and_strict_json", "SYMLINK_REFUSED", label, label, f"Symlink refused: {safe_path}")
            ],
            exit_code=2,
        )
    try:
        dir_fd = preqc._open_dir_chain_nofollow(safe_path, label, create=False)
    except ValueError as exc:
        raise CaptionSyncError(
            str(exc),
            violations=[CaptionViolation("io_and_strict_json", "SYMLINK_PARENT_REFUSED", label, label, str(exc))],
            exit_code=2,
        ) from exc
    except OSError as exc:
        raise CaptionSyncError(
            f"Cannot open directory for {label} ({safe_path}): {exc}",
            violations=[CaptionViolation("io_and_strict_json", "DIR_OPEN_ERROR", label, label, str(exc))],
            exit_code=2,
        ) from exc
    if dir_fd is None:
        raise CaptionSyncError(
            f"{label} directory not found: {safe_path}",
            violations=[
                CaptionViolation("io_and_strict_json", "DIR_NOT_FOUND", label, label, f"Directory not found: {safe_path}")
            ],
            exit_code=2,
        )
    try:
        st = os.fstat(dir_fd)
        if not stat.S_ISDIR(st.st_mode):
            raise CaptionSyncError(
                f"{label} is not a directory: {safe_path}",
                violations=[CaptionViolation("io_and_strict_json", "NOT_A_DIRECTORY", label, label, str(safe_path))],
                exit_code=2,
            )
    finally:
        os.close(dir_fd)
    return safe_path.resolve(strict=True)


def read_caption_file_safe(
    path: Path,
    *,
    label: str,
    allowed_root: Path | None = None,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> tuple[str, str, int, Path]:
    """Read a UTF-8 regular caption file via O_NOFOLLOW + O_NONBLOCK with strict safety gates.

    Returns (decoded_text, raw_sha256_hex, raw_byte_count, resolved_path).
    Refuses symlinks (leaf & ancestors), FIFOs, device nodes, directories,
    path traversal / out-of-root escapes, oversized files, invalid UTF-8, and NUL bytes.
    """
    if not _is_strict_int(max_bytes) or not (1 <= max_bytes <= MAX_ALLOWED_BYTES):
        raise CaptionSyncError(
            f"max_bytes must be an integer in [1, {MAX_ALLOWED_BYTES}] (got {max_bytes!r}).",
            exit_code=2,
        )

    safe_path = _reject_unsafe_path_syntax(path, label)
    if not safe_path.name or safe_path.name in (".", ".."):
        raise CaptionSyncError(
            f"Refusing invalid file path for {label}: {safe_path}",
            violations=[CaptionViolation("io_and_strict_json", "INVALID_FILE_PATH", label, label, str(safe_path))],
            exit_code=2,
        )

    root_resolved: Path | None = None
    target_path = safe_path
    if allowed_root is not None:
        root_resolved = _validate_dir_chain_nofollow(allowed_root, "--root")
        if not safe_path.is_absolute():
            # Accept either a path relative to allowed_root (e.g. "captions/en.srt")
            # or a cwd-relative path that already lives under allowed_root.
            cwd_abs = Path(os.path.abspath(os.fspath(safe_path)))
            if cwd_abs.is_relative_to(root_resolved):
                target_path = safe_path
            else:
                target_path = root_resolved / safe_path

    if target_path.is_symlink():
        raise CaptionSyncError(
            f"Refusing symlink for {label}: {target_path}",
            violations=[
                CaptionViolation("io_and_strict_json", "SYMLINK_REFUSED", label, label, f"Symlink refused: {target_path}")
            ],
            exit_code=2,
        )

    try:
        parent_fd = preqc._open_dir_chain_nofollow(target_path.parent, label, create=False)
    except ValueError as exc:
        raise CaptionSyncError(
            str(exc),
            violations=[CaptionViolation("io_and_strict_json", "SYMLINK_PARENT_REFUSED", label, label, str(exc))],
            exit_code=2,
        ) from exc
    if parent_fd is None:
        raise CaptionSyncError(
            f"{label} not found: {target_path}",
            violations=[CaptionViolation("io_and_strict_json", "FILE_NOT_FOUND", label, label, f"Not found: {target_path}")],
            exit_code=2,
        )

    fd: int | None = None
    try:
        try:
            fd = os.open(
                target_path.name,
                os.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK,
                dir_fd=parent_fd,
            )
        except FileNotFoundError as exc:
            raise CaptionSyncError(
                f"{label} not found: {target_path}",
                violations=[
                    CaptionViolation("io_and_strict_json", "FILE_NOT_FOUND", label, label, f"Not found: {target_path}")
                ],
                exit_code=2,
            ) from exc
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise CaptionSyncError(
                    f"Refusing symlink for {label} (O_NOFOLLOW): {target_path}",
                    violations=[
                        CaptionViolation("io_and_strict_json", "SYMLINK_REFUSED", label, label, str(target_path))
                    ],
                    exit_code=2,
                ) from exc
            raise CaptionSyncError(
                f"Cannot open {label} ({target_path}): {exc}",
                violations=[CaptionViolation("io_and_strict_json", "FILE_OPEN_ERROR", label, label, str(exc))],
                exit_code=2,
            ) from exc

        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise CaptionSyncError(
                f"Refusing non-regular file (FIFO/device/socket/dir) for {label}: {target_path}",
                violations=[
                    CaptionViolation(
                        "io_and_strict_json",
                        "NON_REGULAR_FILE",
                        label,
                        label,
                        f"Non-regular file refused: {target_path}",
                    )
                ],
                exit_code=2,
            )
        if st.st_size > max_bytes:
            raise CaptionSyncError(
                f"{label} exceeds maximum allowed size ({max_bytes} bytes; actual {st.st_size} bytes): {target_path}",
                violations=[
                    CaptionViolation(
                        "io_and_strict_json",
                        "FILE_TOO_LARGE",
                        label,
                        label,
                        f"File size {st.st_size} exceeds cap {max_bytes}.",
                    )
                ],
                exit_code=2,
            )

        resolved = target_path.resolve(strict=True)
        if root_resolved is not None and not resolved.is_relative_to(root_resolved):
            raise CaptionSyncError(
                f"Refusing out-of-root input path for {label}: {target_path} (allowed root: {root_resolved})",
                violations=[
                    CaptionViolation(
                        "io_and_strict_json",
                        "PATH_OUT_OF_ROOT",
                        label,
                        label,
                        f"Input {target_path} escapes allowed root {root_resolved}.",
                    )
                ],
                exit_code=2,
            )

        st_resolved = os.stat(resolved)
        if (st.st_dev, st.st_ino) != (st_resolved.st_dev, st_resolved.st_ino):
            raise CaptionSyncError(
                f"Concurrent path modification detected while reading {label}: {target_path}",
                violations=[
                    CaptionViolation("io_and_strict_json", "FILE_RACE_DETECTED", label, label, str(target_path))
                ],
                exit_code=2,
            )

        raw_chunks: list[bytes] = []
        hasher = hashlib.sha256()
        total_read = 0
        while True:
            chunk = os.read(fd, _READ_CHUNK_SIZE)
            if not chunk:
                break
            total_read += len(chunk)
            if total_read > max_bytes:
                raise CaptionSyncError(
                    f"{label} exceeds maximum allowed size ({max_bytes} bytes) while reading: {target_path}",
                    violations=[
                        CaptionViolation(
                            "io_and_strict_json",
                            "FILE_TOO_LARGE",
                            label,
                            label,
                            f"Read bytes exceeded cap {max_bytes}.",
                        )
                    ],
                    exit_code=2,
                )
            hasher.update(chunk)
            raw_chunks.append(chunk)

        raw_bytes = b"".join(raw_chunks)
        if b"\x00" in raw_bytes:
            raise CaptionSyncError(
                f"Refusing NUL byte (\\x00) in {label}: {target_path}",
                violations=[
                    CaptionViolation(
                        "io_and_strict_json",
                        "NULL_BYTE_FORBIDDEN",
                        label,
                        label,
                        "NUL bytes are strictly forbidden in UTF-8 caption files.",
                    )
                ],
                exit_code=2,
            )

        decode_payload = raw_bytes[3:] if raw_bytes.startswith(b"\xef\xbb\xbf") else raw_bytes
        try:
            decoded = decode_payload.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise CaptionSyncError(
                f"Invalid UTF-8 text in {label} ({target_path}): {exc}",
                violations=[CaptionViolation("io_and_strict_json", "INVALID_UTF8", label, label, str(exc))],
                exit_code=2,
            ) from exc

        if "\x00" in decoded:
            raise CaptionSyncError(
                f"Refusing NUL character in {label}: {target_path}",
                violations=[
                    CaptionViolation(
                        "io_and_strict_json",
                        "NULL_BYTE_FORBIDDEN",
                        label,
                        label,
                        "NUL characters are strictly forbidden in caption text.",
                    )
                ],
                exit_code=2,
            )

        return decoded, hasher.hexdigest(), total_read, resolved
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        os.close(parent_fd)


def _validate_output_target(
    dest: Path,
    label: str,
    *,
    output_root: Path | None = None,
) -> Path:
    safe_dest = _reject_unsafe_path_syntax(dest, label)
    try:
        preqc._validate_output_path_nofollow(safe_dest, label)
    except ValueError as exc:
        raise CaptionSyncError(
            str(exc),
            violations=[CaptionViolation("io_and_strict_json", "OUTPUT_SYMLINK_OR_INVALID", label, label, str(exc))],
            exit_code=2,
        ) from exc

    abs_dest = Path(os.path.realpath(os.fspath(safe_dest)))
    if output_root is not None:
        root_resolved = _validate_dir_chain_nofollow(output_root, "--output-root")
        if not abs_dest.is_relative_to(root_resolved):
            raise CaptionSyncError(
                f"Refusing out-of-root output path for {label}: {safe_dest} (allowed root: {root_resolved})",
                violations=[
                    CaptionViolation(
                        "io_and_strict_json",
                        "OUTPUT_OUT_OF_ROOT",
                        label,
                        label,
                        f"Output {safe_dest} escapes allowed output root {root_resolved}.",
                    )
                ],
                exit_code=2,
            )
    return safe_dest


def _validate_out_dir_target(
    out_dir: Path,
    label: str,
    *,
    output_root: Path | None = None,
) -> Path:
    safe_dir = _reject_unsafe_path_syntax(out_dir, label)
    if safe_dir.is_symlink():
        raise CaptionSyncError(
            f"Refusing symlink for {label}: {safe_dir}",
            violations=[CaptionViolation("io_and_strict_json", "SYMLINK_REFUSED", label, label, str(safe_dir))],
            exit_code=2,
        )
    try:
        dir_fd = preqc._open_dir_chain_nofollow(safe_dir, label, create=False)
    except ValueError as exc:
        raise CaptionSyncError(
            str(exc),
            violations=[CaptionViolation("io_and_strict_json", "SYMLINK_PARENT_REFUSED", label, label, str(exc))],
            exit_code=2,
        ) from exc
    if dir_fd is not None:
        try:
            st = os.fstat(dir_fd)
            if not stat.S_ISDIR(st.st_mode):
                raise CaptionSyncError(
                    f"Refusing non-directory target for {label}: {safe_dir}",
                    violations=[CaptionViolation("io_and_strict_json", "NOT_A_DIRECTORY", label, label, str(safe_dir))],
                    exit_code=2,
                )
        finally:
            os.close(dir_fd)

    abs_dir = Path(os.path.realpath(os.fspath(safe_dir)))
    if output_root is not None:
        root_resolved = _validate_dir_chain_nofollow(output_root, "--output-root")
        if not abs_dir.is_relative_to(root_resolved):
            raise CaptionSyncError(
                f"Refusing out-of-root output directory for {label}: {safe_dir} (allowed root: {root_resolved})",
                violations=[
                    CaptionViolation(
                        "io_and_strict_json",
                        "OUTPUT_OUT_OF_ROOT",
                        label,
                        label,
                        f"Output directory {safe_dir} escapes allowed output root {root_resolved}.",
                    )
                ],
                exit_code=2,
            )
    return safe_dir


# ---------------------------------------------------------------------------
# Timestamp Formatting & SRT / WebVTT Parsers
# ---------------------------------------------------------------------------

def parse_srt_timestamp_ms(raw: str) -> int:
    """Parse strict SRT timestamp (`HH:MM:SS,mmm` or `.`) into exact integer milliseconds."""
    m = _SRT_TS_RE.fullmatch(raw.strip())
    if not m:
        raise ValueError(f"Invalid SRT timestamp: {raw!r}")
    hours = int(m.group("h"))
    minutes = int(m.group("m"))
    secs = int(m.group("s"))
    ms = int(m.group("ms"))
    return ((hours * 3600) + (minutes * 60) + secs) * 1000 + ms


def parse_vtt_timestamp_ms(raw: str) -> int:
    """Parse strict WebVTT timestamp (`HH:MM:SS.mmm` or `MM:SS.mmm`) into exact integer milliseconds."""
    m = _VTT_TS_RE.fullmatch(raw.strip())
    if not m:
        raise ValueError(f"Invalid WebVTT timestamp: {raw!r}")
    hours = int(m.group("h")) if m.group("h") is not None else 0
    minutes = int(m.group("m"))
    secs = int(m.group("s"))
    ms = int(m.group("ms"))
    return ((hours * 3600) + (minutes * 60) + secs) * 1000 + ms


def format_timestamp_ms(ms: int, *, fmt: str) -> str:
    """Format non-negative integer milliseconds to canonical SRT (`HH:MM:SS,mmm`) or VTT (`HH:MM:SS.mmm`)."""
    if not _is_strict_int(ms) or ms < 0:
        raise ValueError(f"Timestamp milliseconds must be a non-negative integer (got {ms!r}).")
    sep = "," if fmt == "srt" else "."
    rem_ms = ms % 1000
    total_sec = ms // 1000
    sec = total_sec % 60
    total_min = total_sec // 60
    minute = total_min % 60
    hour = total_min // 60
    return f"{hour:02d}:{minute:02d}:{sec:02d}{sep}{rem_ms:03d}"


def _detect_format(path: Path | None, explicit_format: str | None, *, content: str | None = None) -> str:
    if explicit_format is not None and explicit_format.strip().lower() != "auto":
        fmt = explicit_format.strip().lower().lstrip(".")
        if fmt not in VALID_FORMATS:
            raise CaptionSyncError(
                f"Unsupported caption format {explicit_format!r}; expected 'srt' or 'vtt'.",
                exit_code=2,
            )
        return fmt
    if path is not None:
        ext = path.suffix.lower().lstrip(".")
        if ext in VALID_FORMATS:
            return ext
    if content is not None:
        first = content.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").lstrip().split("\n", 1)[0].strip()
        if first == "WEBVTT" or first.startswith(("WEBVTT ", "WEBVTT\t")):
            return "vtt"
    raise CaptionSyncError(
        f"Cannot determine caption format for {path or '<inline>'}; use a '.srt' or '.vtt' extension or pass explicit format.",
        exit_code=2,
    )


def _split_blocks_with_line_numbers(text: str) -> list[tuple[int, list[str]]]:
    """Split normalized LF text into (1-based start line, lines) blocks separated by blank lines."""
    raw_lines = text.split("\n")
    blocks: list[tuple[int, list[str]]] = []
    cur_lines: list[str] = []
    cur_start = 1
    for line_no, raw_ln in enumerate(raw_lines, start=1):
        if raw_ln.strip() == "":
            if cur_lines:
                blocks.append((cur_start, cur_lines))
                cur_lines = []
        else:
            if not cur_lines:
                cur_start = line_no
            cur_lines.append(raw_ln.rstrip("\r"))
    if cur_lines:
        blocks.append((cur_start, cur_lines))
    return blocks


def _normalize_cue_lines(lines: Sequence[str]) -> str:
    """Normalize cue text lines to NFC with stripped outer horizontal whitespace."""
    norm_lines = [unicodedata.normalize("NFC", ln.strip()) for ln in lines if ln.strip()]
    return "\n".join(norm_lines)


def parse_srt_content(
    content: str,
    *,
    language: str,
    source_name: str,
    raw_sha256: str | None = None,
    raw_bytes: int | None = None,
) -> tuple[ParsedCaptionTrack, list[CaptionViolation]]:
    """Parse SubRip (.srt) content into a ParsedCaptionTrack and syntax violations."""
    if "\x00" in content:
        raise CaptionSyncError(
            f"Refusing NUL character in SRT content ({source_name}).",
            exit_code=2,
        )
    encoded = content.encode("utf-8")
    eff_sha = raw_sha256 if raw_sha256 is not None else hashlib.sha256(encoded).hexdigest()
    eff_bytes = raw_bytes if raw_bytes is not None else len(encoded)

    cleaned = content.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    violations: list[CaptionViolation] = []
    cues: list[CaptionCue] = []
    header_lines: list[tuple[int, str]] = []
    metadata_headers: list[tuple[int, str, str]] = []
    note_blocks: list[tuple[int, str]] = []

    if not cleaned.strip():
        violations.append(
            CaptionViolation(
                gate="syntax_and_parsing",
                code="EMPTY_CAPTION_TRACK",
                track=language,
                location=f"{language}:line 1",
                message="SRT caption track is empty.",
            )
        )
        return (
            ParsedCaptionTrack(
                language=language,
                source_format="srt",
                source_name=Path(source_name).name,
                cues=(),
                header_lines=(),
                metadata_headers=(),
                note_blocks=(),
                raw_sha256=eff_sha,
                raw_bytes=eff_bytes,
            ),
            violations,
        )

    blocks = _split_blocks_with_line_numbers(cleaned)
    for block_idx, (start_line, lines) in enumerate(blocks, start=1):
        loc = f"{language}:line {start_line}"
        if len(lines) < 2:
            # Capture lone text/header lines so Zero-AI-Voice & Canon still inspect them!
            for off, ln in enumerate(lines):
                header_lines.append((start_line + off, ln))
                m_kv = _VTT_HEADER_KV_RE.match(ln.strip())
                if m_kv:
                    metadata_headers.append((start_line + off, m_kv.group("key").strip(), m_kv.group("val").strip()))
            violations.append(
                CaptionViolation(
                    gate="syntax_and_parsing",
                    code="MALFORMED_SRT_BLOCK",
                    track=language,
                    location=loc,
                    message=f"SRT block {block_idx} has fewer than 2 lines.",
                )
            )
            continue

        idx_raw = lines[0].strip()
        time_line = lines[1].strip()
        if "-->" not in time_line:
            # Could be injected metadata block or corrupted block; inspect lines anyway
            for off, ln in enumerate(lines):
                header_lines.append((start_line + off, ln))
                m_kv = _VTT_HEADER_KV_RE.match(ln.strip())
                if m_kv:
                    metadata_headers.append((start_line + off, m_kv.group("key").strip(), m_kv.group("val").strip()))
            violations.append(
                CaptionViolation(
                    gate="syntax_and_parsing",
                    code="MISSING_TIMING_ARROW",
                    track=language,
                    location=f"{language}:line {start_line + 1}",
                    message=f"SRT block {block_idx} is missing '-->' timing arrow in {time_line!r}.",
                )
            )
            continue

        raw_index: int | None
        if not (idx_raw.isascii() and idx_raw.isdigit()) or int(idx_raw) < 1:
            raw_index = None
            header_lines.append((start_line, idx_raw))
            violations.append(
                CaptionViolation(
                    gate="syntax_and_parsing",
                    code="INVALID_SRT_CUE_INDEX",
                    track=language,
                    location=loc,
                    message=f"SRT block {block_idx} has invalid cue index {idx_raw!r}.",
                )
            )
        else:
            raw_index = int(idx_raw)

        parts = [p.strip() for p in time_line.split("-->", 1)]
        end_fields = parts[1].split(None, 1) if parts[1] else []
        end_token = end_fields[0] if end_fields else ""
        settings = end_fields[1].strip() if len(end_fields) > 1 else ""

        try:
            start_ms = parse_srt_timestamp_ms(parts[0])
            end_ms = parse_srt_timestamp_ms(end_token)
        except ValueError as exc:
            violations.append(
                CaptionViolation(
                    gate="syntax_and_parsing",
                    code="INVALID_SRT_TIMESTAMP",
                    track=language,
                    location=f"{language}:line {start_line + 1}",
                    message=f"SRT block {block_idx}: {exc}",
                )
            )
            # Still capture text lines for canon/voice audit
            for off, ln in enumerate(lines[2:], start=2):
                note_blocks.append((start_line + off, ln))
            continue

        raw_text_lines = lines[2:]
        raw_text = "\n".join(raw_text_lines).strip()
        norm_text = _normalize_cue_lines(raw_text_lines)
        if not norm_text:
            violations.append(
                CaptionViolation(
                    gate="syntax_and_parsing",
                    code="EMPTY_CUE_TEXT",
                    track=language,
                    location=f"{language}:cue[{len(cues) + 1}]",
                    message=f"SRT cue {len(cues) + 1} (line {start_line}) has empty subtitle text.",
                )
            )

        cues.append(
            CaptionCue(
                index=len(cues) + 1,
                raw_index=raw_index,
                start_ms=start_ms,
                end_ms=end_ms,
                text=norm_text,
                raw_text=raw_text,
                cue_id=None,
                settings=settings,
                line_number=start_line,
            )
        )

    if not cues and not violations:
        violations.append(
            CaptionViolation(
                gate="syntax_and_parsing",
                code="EMPTY_CAPTION_TRACK",
                track=language,
                location=f"{language}:line 1",
                message="SRT caption track contains zero subtitle cues.",
            )
        )

    return (
        ParsedCaptionTrack(
            language=language,
            source_format="srt",
            source_name=Path(source_name).name,
            cues=tuple(cues),
            header_lines=tuple(header_lines),
            metadata_headers=tuple(metadata_headers),
            note_blocks=tuple(note_blocks),
            raw_sha256=eff_sha,
            raw_bytes=eff_bytes,
        ),
        violations,
    )


def parse_vtt_content(
    content: str,
    *,
    language: str,
    source_name: str,
    raw_sha256: str | None = None,
    raw_bytes: int | None = None,
) -> tuple[ParsedCaptionTrack, list[CaptionViolation]]:
    """Parse W3C WebVTT (.vtt) content into a ParsedCaptionTrack and syntax violations."""
    if "\x00" in content:
        raise CaptionSyncError(
            f"Refusing NUL character in WebVTT content ({source_name}).",
            exit_code=2,
        )
    encoded = content.encode("utf-8")
    eff_sha = raw_sha256 if raw_sha256 is not None else hashlib.sha256(encoded).hexdigest()
    eff_bytes = raw_bytes if raw_bytes is not None else len(encoded)

    cleaned = content.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    violations: list[CaptionViolation] = []
    cues: list[CaptionCue] = []
    header_lines: list[tuple[int, str]] = []
    metadata_headers: list[tuple[int, str, str]] = []
    note_blocks: list[tuple[int, str]] = []

    if not cleaned.strip():
        violations.append(
            CaptionViolation(
                gate="syntax_and_parsing",
                code="EMPTY_CAPTION_TRACK",
                track=language,
                location=f"{language}:line 1",
                message="WebVTT caption track is empty.",
            )
        )
        return (
            ParsedCaptionTrack(
                language=language,
                source_format="vtt",
                source_name=Path(source_name).name,
                cues=(),
                header_lines=(),
                metadata_headers=(),
                note_blocks=(),
                raw_sha256=eff_sha,
                raw_bytes=eff_bytes,
            ),
            violations,
        )

    blocks = _split_blocks_with_line_numbers(cleaned)
    if not blocks:
        violations.append(
            CaptionViolation(
                gate="syntax_and_parsing",
                code="EMPTY_CAPTION_TRACK",
                track=language,
                location=f"{language}:line 1",
                message="WebVTT caption track is empty.",
            )
        )
        return (
            ParsedCaptionTrack(
                language=language,
                source_format="vtt",
                source_name=Path(source_name).name,
                cues=(),
                header_lines=(),
                metadata_headers=(),
                note_blocks=(),
                raw_sha256=eff_sha,
                raw_bytes=eff_bytes,
            ),
            violations,
        )

    first_start_line, first_block = blocks[0]
    first_line = first_block[0].strip()
    is_valid_header = first_line == "WEBVTT" or first_line.startswith(("WEBVTT ", "WEBVTT\t"))
    if not is_valid_header:
        violations.append(
            CaptionViolation(
                gate="syntax_and_parsing",
                code="MISSING_WEBVTT_HEADER",
                track=language,
                location=f"{language}:line {first_start_line}",
                message=f"WebVTT file must start with a 'WEBVTT' header line (got {first_line!r}).",
            )
        )
        cue_blocks = blocks
    else:
        # Capture WEBVTT header description & any header metadata lines (e.g. Kind:, Language:, Voice:)
        header_tail = first_line[len("WEBVTT") :].strip()
        if header_tail:
            header_lines.append((first_start_line, header_tail))
        for off, hline in enumerate(first_block[1:], start=1):
            ln_no = first_start_line + off
            if "-->" in hline:
                violations.append(
                    CaptionViolation(
                        gate="syntax_and_parsing",
                        code="MISSING_HEADER_BLANK_LINE",
                        track=language,
                        location=f"{language}:line {ln_no}",
                        message="WebVTT header must be followed by a blank line before cue timing lines.",
                    )
                )
            header_lines.append((ln_no, hline))
            m_kv = _VTT_HEADER_KV_RE.match(hline.strip())
            if m_kv:
                metadata_headers.append((ln_no, m_kv.group("key").strip(), m_kv.group("val").strip()))
        cue_blocks = blocks[1:]

    for block_idx, (start_line, lines) in enumerate(cue_blocks, start=1):
        head = lines[0].strip()
        if (
            head == "NOTE"
            or head.startswith(("NOTE ", "NOTE\t"))
            or head == "STYLE"
            or head.startswith(("STYLE ", "STYLE\t"))
            or head == "REGION"
            or head.startswith(("REGION ", "REGION\t"))
        ):
            block_text = "\n".join(lines)
            note_blocks.append((start_line, block_text))
            for off, ln in enumerate(lines):
                stripped_ln = ln.strip()
                if off == 0 and (
                    stripped_ln.startswith(("NOTE ", "NOTE\t", "NOTE:"))
                ):
                    rest = re.sub(r"^NOTE(?:\s+|:\s*)", "", stripped_ln)
                    m_rest = _VTT_HEADER_KV_RE.match(rest)
                    if m_rest:
                        metadata_headers.append(
                            (start_line + off, m_rest.group("key").strip(), m_rest.group("val").strip())
                        )
                    continue
                m_kv = _VTT_HEADER_KV_RE.match(stripped_ln)
                if m_kv and not stripped_ln.startswith(("NOTE", "STYLE", "REGION")):
                    metadata_headers.append((start_line + off, m_kv.group("key").strip(), m_kv.group("val").strip()))
            continue

        cue_id: str | None = None
        raw_index: int | None = None
        if "-->" in lines[0]:
            time_line = lines[0].strip()
            time_line_no = start_line
            raw_text_lines = lines[1:]
        elif len(lines) >= 2 and "-->" in lines[1]:
            cue_id = lines[0].strip()
            raw_index = int(cue_id) if (cue_id.isascii() and cue_id.isdigit()) else None
            time_line = lines[1].strip()
            time_line_no = start_line + 1
            raw_text_lines = lines[2:]
        else:
            # Malformed block; still capture text for canon & AI voice inspection
            note_blocks.append((start_line, "\n".join(lines)))
            violations.append(
                CaptionViolation(
                    gate="syntax_and_parsing",
                    code="MALFORMED_VTT_BLOCK",
                    track=language,
                    location=f"{language}:line {start_line}",
                    message=f"WebVTT block {block_idx} is missing a '-->' cue timing line.",
                )
            )
            continue

        parts = [p.strip() for p in time_line.split("-->", 1)]
        end_fields = parts[1].split(None, 1) if parts[1] else []
        end_token = end_fields[0] if end_fields else ""
        settings = end_fields[1].strip() if len(end_fields) > 1 else ""

        try:
            start_ms = parse_vtt_timestamp_ms(parts[0])
            end_ms = parse_vtt_timestamp_ms(end_token)
        except ValueError as exc:
            violations.append(
                CaptionViolation(
                    gate="syntax_and_parsing",
                    code="INVALID_VTT_TIMESTAMP",
                    track=language,
                    location=f"{language}:line {time_line_no}",
                    message=f"WebVTT block {block_idx}: {exc}",
                )
            )
            for off, ln in enumerate(raw_text_lines, start=1):
                note_blocks.append((time_line_no + off, ln))
            continue

        raw_text = "\n".join(raw_text_lines).strip()
        norm_text = _normalize_cue_lines(raw_text_lines)
        if not norm_text:
            violations.append(
                CaptionViolation(
                    gate="syntax_and_parsing",
                    code="EMPTY_CUE_TEXT",
                    track=language,
                    location=f"{language}:cue[{len(cues) + 1}]",
                    message=f"WebVTT cue {len(cues) + 1} (line {start_line}) has empty subtitle text.",
                )
            )

        cues.append(
            CaptionCue(
                index=len(cues) + 1,
                raw_index=raw_index,
                start_ms=start_ms,
                end_ms=end_ms,
                text=norm_text,
                raw_text=raw_text,
                cue_id=cue_id,
                settings=settings,
                line_number=start_line,
            )
        )

    if not cues and not any(v.code == "EMPTY_CAPTION_TRACK" for v in violations):
        violations.append(
            CaptionViolation(
                gate="syntax_and_parsing",
                code="EMPTY_CAPTION_TRACK",
                track=language,
                location=f"{language}:line 1",
                message="WebVTT caption track contains zero subtitle cues.",
            )
        )

    return (
        ParsedCaptionTrack(
            language=language,
            source_format="vtt",
            source_name=Path(source_name).name,
            cues=tuple(cues),
            header_lines=tuple(header_lines),
            metadata_headers=tuple(metadata_headers),
            note_blocks=tuple(note_blocks),
            raw_sha256=eff_sha,
            raw_bytes=eff_bytes,
        ),
        violations,
    )


def parse_caption_content(
    content: str,
    *,
    fmt: str,
    language: str,
    source_name: str,
    raw_sha256: str | None = None,
    raw_bytes: int | None = None,
) -> tuple[ParsedCaptionTrack, list[CaptionViolation]]:
    """Dispatch SRT or WebVTT parsing cleanly."""
    lang_norm = language.strip().lower()
    if lang_norm not in VALID_LANGUAGES:
        raise CaptionSyncError(
            f"Unsupported caption language {language!r}; expected 'en' or 'es'.",
            exit_code=2,
        )
    fmt_norm = fmt.strip().lower().lstrip(".")
    if fmt_norm == "srt":
        return parse_srt_content(
            content,
            language=lang_norm,
            source_name=source_name,
            raw_sha256=raw_sha256,
            raw_bytes=raw_bytes,
        )
    if fmt_norm == "vtt":
        return parse_vtt_content(
            content,
            language=lang_norm,
            source_name=source_name,
            raw_sha256=raw_sha256,
            raw_bytes=raw_bytes,
        )
    raise CaptionSyncError(
        f"Unsupported caption format {fmt!r}; expected 'srt' or 'vtt'.",
        exit_code=2,
    )


# ---------------------------------------------------------------------------
# Deterministic Canonical SRT & WebVTT Normalizers
# ---------------------------------------------------------------------------

def render_normalized_srt(cues: Sequence[CaptionCue]) -> str:
    """Serialize cues into canonical deterministic SubRip (.srt) format."""
    blocks: list[str] = []
    for pos, cue in enumerate(cues, start=1):
        start_ts = format_timestamp_ms(cue.start_ms, fmt="srt")
        end_ts = format_timestamp_ms(cue.end_ms, fmt="srt")
        blocks.append(f"{pos}\n{start_ts} --> {end_ts}\n{cue.text}")
    return "\n\n".join(blocks) + "\n"


def render_normalized_vtt(cues: Sequence[CaptionCue]) -> str:
    """Serialize cues into canonical deterministic W3C WebVTT (.vtt) format."""
    blocks: list[str] = ["WEBVTT"]
    for pos, cue in enumerate(cues, start=1):
        start_ts = format_timestamp_ms(cue.start_ms, fmt="vtt")
        end_ts = format_timestamp_ms(cue.end_ms, fmt="vtt")
        blocks.append(f"{pos}\n{start_ts} --> {end_ts}\n{cue.text}")
    return "\n\n".join(blocks) + "\n"


# ---------------------------------------------------------------------------
# Gate Validators
# ---------------------------------------------------------------------------

def has_genuine_es_ai_disclosure(text: Any) -> bool:
    """Return True only for genuine Latin ASCII 'Hecho con IA' or 'Made with AI' (anti-spoofing)."""
    if not isinstance(text, str) or not text.strip():
        return False
    if preqc.has_genuine_made_with_ai_disclosure(text):
        return True
    if preqc._BIDI_CONTROL_RE.search(text):
        return False
    nfc = unicodedata.normalize("NFC", text)
    spaced = preqc._UNICODE_SPACES_RE.sub(" ", nfc)
    for m in _GENUINE_HECHO_CON_IA_RE.finditer(spaced):
        if m.end() < len(spaced):
            nxt = spaced[m.end()]
            if unicodedata.category(nxt) in ("Mn", "Mc", "Me", "Cf") or preqc._ZERO_WIDTH_RE.match(nxt):
                continue
        if m.start() > 0:
            prv = spaced[m.start() - 1]
            if unicodedata.category(prv) in ("Mn", "Mc", "Me", "Cf") or preqc._ZERO_WIDTH_RE.match(prv):
                continue
        pre_folded = preqc.fold_canon_confusables(spaced[max(0, m.start() - 36) : m.start()])
        if _ES_DISCLOSURE_NEGATION_RE.search(pre_folded):
            continue
        return True
    return False


def _has_negated_ai_disclosure(text: str) -> bool:
    """Detect explicit negation of 'Made with AI' or 'Hecho con IA' (even if obfuscated)."""
    folded = preqc.fold_canon_confusables(text)
    for m in preqc._GENUINE_MADE_WITH_AI_RE.finditer(folded):
        pre = folded[max(0, m.start() - 36) : m.start()]
        if _ES_DISCLOSURE_NEGATION_RE.search(pre):
            return True
    for m in _GENUINE_HECHO_CON_IA_RE.finditer(folded):
        pre = folded[max(0, m.start() - 36) : m.start()]
        if _ES_DISCLOSURE_NEGATION_RE.search(pre):
            return True
    return False


def _check_timing_and_readability(
    track: ParsedCaptionTrack,
    config: CaptionSyncConfig,
    violations: list[CaptionViolation],
) -> dict[str, Any]:
    """Gates 3 & 4: Monotonic non-overlapping timestamps, duration bounds, CPS, line length & max lines."""
    lang = track.language
    min_ms = int(round(float(config.min_cue_sec) * 1000.0))
    max_ms = int(round(float(config.max_cue_sec) * 1000.0))

    prev_cue: CaptionCue | None = None
    cps_values: list[float] = []
    dur_secs: list[float] = []
    max_line_len = 0
    max_lines_seen = 0

    for cue in track.cues:
        cloc = f"{lang}:cue[{cue.index}]"

        # Monotonic & positive duration check
        if cue.end_ms <= cue.start_ms:
            violations.append(
                CaptionViolation(
                    gate="timing_monotonicity",
                    code="NON_POSITIVE_CUE_DURATION",
                    track=lang,
                    location=cloc,
                    message=(
                        f"Cue {cue.index} end ({cue.end_sec:.3f}s) must be strictly greater "
                        f"than start ({cue.start_sec:.3f}s)."
                    ),
                )
            )
        else:
            dur_secs.append(cue.duration_sec)
            if cue.duration_ms < min_ms:
                violations.append(
                    CaptionViolation(
                        gate="cue_duration_bounds",
                        code="CUE_DURATION_TOO_SHORT",
                        track=lang,
                        location=cloc,
                        message=(
                            f"Cue {cue.index} duration {cue.duration_sec:.3f}s is below "
                            f"minimum {config.min_cue_sec:.3f}s."
                        ),
                    )
                )
            if cue.duration_ms > max_ms:
                violations.append(
                    CaptionViolation(
                        gate="cue_duration_bounds",
                        code="CUE_DURATION_TOO_LONG",
                        track=lang,
                        location=cloc,
                        message=(
                            f"Cue {cue.index} duration {cue.duration_sec:.3f}s exceeds "
                            f"maximum {config.max_cue_sec:.3f}s."
                        ),
                    )
                )

        if prev_cue is not None:
            if cue.start_ms < prev_cue.start_ms:
                violations.append(
                    CaptionViolation(
                        gate="timing_monotonicity",
                        code="NON_MONOTONIC_TIMESTAMPS",
                        track=lang,
                        location=cloc,
                        message=(
                            f"Cue {cue.index} start ({cue.start_sec:.3f}s) precedes previous "
                            f"cue {prev_cue.index} start ({prev_cue.start_sec:.3f}s)."
                        ),
                    )
                )
            elif cue.start_ms < prev_cue.end_ms:
                violations.append(
                    CaptionViolation(
                        gate="timing_monotonicity",
                        code="OVERLAPPING_TIMESTAMPS",
                        track=lang,
                        location=cloc,
                        message=(
                            f"Cue {cue.index} start ({cue.start_sec:.3f}s) overlaps previous "
                            f"cue {prev_cue.index} end ({prev_cue.end_sec:.3f}s)."
                        ),
                    )
                )
            elif cue.start_ms == prev_cue.start_ms:
                violations.append(
                    CaptionViolation(
                        gate="timing_monotonicity",
                        code="NON_MONOTONIC_TIMESTAMPS",
                        track=lang,
                        location=cloc,
                        message=(
                            f"Cue {cue.index} start ({cue.start_sec:.3f}s) is not strictly "
                            f"increasing after cue {prev_cue.index} ({prev_cue.start_sec:.3f}s)."
                        ),
                    )
                )

        prev_cue = cue

        # Readability: max lines & line length
        vis_lines = cue.visible_lines
        line_count = len(vis_lines)
        max_lines_seen = max(max_lines_seen, line_count)
        if line_count > config.max_lines:
            violations.append(
                CaptionViolation(
                    gate="readability_cps_and_layout",
                    code="MAX_LINES_EXCEEDED",
                    track=lang,
                    location=cloc,
                    message=(
                        f"Cue {cue.index} has {line_count} lines, exceeding max "
                        f"{config.max_lines} lines per cue."
                    ),
                )
            )
        for line_i, ln in enumerate(vis_lines, start=1):
            ln_len = len(ln)
            max_line_len = max(max_line_len, ln_len)
            if ln_len > config.max_chars_per_line:
                violations.append(
                    CaptionViolation(
                        gate="readability_cps_and_layout",
                        code="LINE_LENGTH_EXCEEDED",
                        track=lang,
                        location=f"{cloc}.line[{line_i}]",
                        message=(
                            f"Cue {cue.index} line {line_i} length ({ln_len} chars) exceeds "
                            f"limit of {config.max_chars_per_line} chars."
                        ),
                    )
                )

        # Readability: CPS
        if cue.duration_ms > 0 and cue.char_count > 0:
            raw_cps = cue.char_count / (cue.duration_ms / 1000.0)
            cps_rounded = _canon_float(raw_cps, 3)
            cps_values.append(raw_cps)
            if raw_cps > float(config.max_cps) + 1e-9:
                violations.append(
                    CaptionViolation(
                        gate="readability_cps_and_layout",
                        code="CPS_EXCEEDED",
                        track=lang,
                        location=cloc,
                        message=(
                            f"Cue {cue.index} reading speed {cps_rounded:.2f} CPS exceeds "
                            f"max {float(config.max_cps):.2f} CPS "
                            f"({cue.char_count} chars in {cue.duration_sec:.3f}s)."
                        ),
                    )
                )

    first_start = _canon_float(track.cues[0].start_ms / 1000.0, 3) if track.cues else 0.0
    total_dur = _canon_float(max((c.end_ms for c in track.cues), default=0) / 1000.0, 3)
    return {
        "cue_count": len(track.cues),
        "first_start_sec": first_start,
        "total_duration_sec": total_dur,
        "min_cue_duration_sec": _canon_float(min(dur_secs), 3) if dur_secs else 0.0,
        "max_cue_duration_sec": _canon_float(max(dur_secs), 3) if dur_secs else 0.0,
        "max_cps": _canon_float(max(cps_values), 3) if cps_values else 0.0,
        "mean_cps": _canon_float(sum(cps_values) / len(cps_values), 3) if cps_values else 0.0,
        "max_line_length": max_line_len,
        "max_lines_per_cue": max_lines_seen,
    }


def _select_final_cues(cues: Sequence[CaptionCue], tail_cues: int) -> list[CaptionCue]:
    """Return the final end-card cue window (never allows cue 1 to satisfy a multi-cue track)."""
    n = len(cues)
    if n == 0:
        return []
    if n == 1:
        return [cues[0]]
    # For n >= 2, cap tail window to at most n - 1 so the opening cue never counts as an end-card
    window = min(tail_cues, n - 1)
    return list(cues[-window:])


def _check_mandatory_disclosure(
    track: ParsedCaptionTrack,
    config: CaptionSyncConfig,
    violations: list[CaptionViolation],
) -> tuple[bool, int | None, str]:
    """Gate 6: Require genuine 'Made with AI' (EN) or 'Hecho con IA'/'Made with AI' (ES) in final cues."""
    lang = track.language
    # Reject explicit disclosure negation anywhere in track cues or notes
    for cue in track.cues:
        if _has_negated_ai_disclosure(cue.raw_text):
            violations.append(
                CaptionViolation(
                    gate="mandatory_ai_disclosure",
                    code="DISCLOSURE_NEGATED",
                    track=lang,
                    location=f"{lang}:cue[{cue.index}]",
                    message=f"Cue {cue.index} negates the mandatory AI disclosure.",
                )
            )
    for ln_no, note_txt in track.note_blocks:
        if _has_negated_ai_disclosure(note_txt):
            violations.append(
                CaptionViolation(
                    gate="mandatory_ai_disclosure",
                    code="DISCLOSURE_NEGATED",
                    track=lang,
                    location=f"{lang}:line {ln_no}",
                    message="Metadata/NOTE block negates the mandatory AI disclosure.",
                )
            )

    final_cues = _select_final_cues(track.cues, config.end_card_tail_cues)
    check_fn = (
        preqc.has_genuine_made_with_ai_disclosure
        if lang == "en"
        else has_genuine_es_ai_disclosure
    )

    matched_cue: CaptionCue | None = None
    for cue in reversed(final_cues):
        # Test visible text (tags stripped) AND require raw_text not to smuggle BiDi/ZWSP
        if preqc._BIDI_CONTROL_RE.search(cue.raw_text):
            continue
        candidate = _CAPTION_INLINE_TAG_RE.sub("", cue.raw_text)
        if check_fn(candidate):
            matched_cue = cue
            break

    if matched_cue is None:
        expected = "'Made with AI'" if lang == "en" else "'Hecho con IA' or 'Made with AI'"
        violations.append(
            CaptionViolation(
                gate="mandatory_ai_disclosure",
                code="MISSING_MADE_WITH_AI_END_CARD",
                track=lang,
                location=f"{lang}:end_card",
                message=(
                    f"Mandatory genuine Latin ASCII {expected} disclosure is missing "
                    "from the final end-card cue(s) (homoglyph/ZWSP/BiDi/negation spoofing rejected)."
                ),
            )
        )
        return False, None, ""

    return True, matched_cue.index, matched_cue.text


def _scan_text_for_ai_voice(
    text: str,
    *,
    allow_negation: bool,
    strict_voice_field: bool = False,
) -> str | None:
    """Return a matched forbidden AI voice / TTS indicator on confusable-folded text, or None.

    When `strict_voice_field=True` (used for dedicated voice/audio/narrator/engine metadata
    headers and WebVTT `<v ...>` speaker tags), single-token indicators like `ai`, `neural`,
    `synthetic`, `polly`, or `cloned` are also rejected. In general prose (`strict_voice_field=False`),
    only unambiguous AI-voice/TTS phrases, vendors, and engines are rejected so canon terms like
    'The Neural Wars', 'neural link', and mandatory 'Made with AI' disclosures never false-positive.
    """
    if not text or not text.strip():
        return None
    folded = preqc.fold_canon_confusables(text)

    # 1. Explicit TTS / voice-clone vendor engines (ALWAYS forbidden, even if negated)
    if strict_voice_field:
        m_s1 = _SINGLE_TOKEN_AI_HEADER_RE.search(folded)
        if m_s1:
            return m_s1.group(1)
        m_eng = trailer_pack._EXTRA_AI_VOICE_ENGINE_RE.search(folded)
        if m_eng:
            return m_eng.group(1)
        m_syn = canon_continuity_qc.SYNTHETIC_VOICE_RE.search(folded)
        if m_syn:
            return m_syn.group(0).strip()
    else:
        m_peng = _PROSE_AI_VOICE_ENGINE_RE.search(folded)
        if m_peng:
            return m_peng.group(1)

    m_vend = festival_bundle._AI_VOICE_VENDOR_RE.search(folded)
    if m_vend:
        return m_vend.group(0)

    # 2. Punctuation-split TTS / AI voice (e.g., T.T.S, T-T-S, A.I. voice, voz de I.A.)
    m_ptts = _PUNCT_EVASION_TTS_RE.search(folded)
    if m_ptts:
        pre_win = folded[max(0, m_ptts.start(1) - 36) : m_ptts.start(1)]
        if not (allow_negation and not strict_voice_field and _AI_VOICE_BILINGUAL_NEGATION_RE.search(pre_win)):
            return m_ptts.group(1)

    # 3. Compact alphanumeric-only check (defeats "E.l.e.v.e.n.L.a.b.s", "v-o-i-c-e-c-l-o-n-e")
    compact_chars: list[str] = []
    compact_to_folded: list[int] = []
    for idx, ch in enumerate(folded):
        low = ch.lower()
        if ("a" <= low <= "z") or ("0" <= low <= "9"):
            compact_chars.append(low)
            compact_to_folded.append(idx)
    compact = "".join(compact_chars)
    for needle, label in _COMPACT_VENDOR_TOKENS:
        pos = compact.find(needle)
        while pos != -1:
            orig_start = compact_to_folded[pos]
            if needle == "aivoice" and orig_start > 0 and folded[orig_start - 1].isalpha():
                pos = compact.find(needle, pos + 1)
                continue
            if needle == "elevenlabs" or not allow_negation or strict_voice_field:
                return label
            pre_win = folded[max(0, orig_start - 40) : orig_start]
            if not _AI_VOICE_BILINGUAL_NEGATION_RE.search(pre_win):
                return label
            pos = compact.find(needle, pos + 1)

    # 4. EN + ES prose patterns (multi-word AI voice / TTS / voice-cloning indicators)
    for pat in (
        festival_bundle._FORBIDDEN_AI_VOICE_PROSE_RE,
        _ES_AI_VOICE_PROSE_RE,
    ):
        for m in pat.finditer(folded):
            matched = m.group(1) if m.lastindex else m.group(0)
            m_start = m.start(1) if m.lastindex else m.start()
            if allow_negation and not strict_voice_field and not festival_bundle._AI_VOICE_VENDOR_RE.search(matched):
                pre_win = folded[max(0, m_start - 40) : m_start]
                if _AI_VOICE_BILINGUAL_NEGATION_RE.search(pre_win):
                    continue
            return matched

    return None


def _check_zero_ai_voice(
    track: ParsedCaptionTrack,
    violations: list[CaptionViolation],
) -> None:
    """Gate 7: Reject any AI voice, TTS, synthetic voice, voice cloning, or TTS vendor metadata/text."""
    lang = track.language

    # 7a. Structured metadata headers (Key: Value in WebVTT header or injected header lines)
    checked_header_lines: set[int] = set()
    for ln_no, raw_key, raw_val in track.metadata_headers:
        checked_header_lines.add(ln_no)
        fkey = re.sub(r"[\s]+", "_", preqc.fold_canon_confusables(raw_key).strip().lower())
        fval = preqc.fold_canon_confusables(raw_val).strip()
        loc = f"{lang}:header[line {ln_no}]"

        if fkey in festival_bundle.FORBIDDEN_VOICE_FLAG_KEYS:
            # e.g., "TTS: true" or "ElevenLabs: voice_123"
            if fval.lower() not in ("", "false", "0", "no", "none", "off", "disabled"):
                violations.append(
                    CaptionViolation(
                        gate="zero_ai_voice",
                        code="AI_VOICE_METADATA_FORBIDDEN",
                        track=lang,
                        location=loc,
                        message=f"Forbidden AI voice / TTS metadata header: {raw_key}: {raw_val!r}.",
                    )
                )
                continue

        is_policy_key = fkey in _POLICY_HEADER_KEYS
        if fkey in _STRICT_VOICE_HEADER_KEYS:
            if _scan_text_for_ai_voice(raw_val, allow_negation=False, strict_voice_field=True):
                violations.append(
                    CaptionViolation(
                        gate="zero_ai_voice",
                        code="AI_VOICE_METADATA_FORBIDDEN",
                        track=lang,
                        location=loc,
                        message=f"Forbidden AI voice / TTS value in header {raw_key!r}: {raw_val!r}.",
                    )
                )
                continue

        hit = _scan_text_for_ai_voice(f"{raw_key}: {raw_val}", allow_negation=is_policy_key)
        if hit:
            violations.append(
                CaptionViolation(
                    gate="zero_ai_voice",
                    code="AI_VOICE_METADATA_FORBIDDEN",
                    track=lang,
                    location=loc,
                    message=f"Forbidden AI voice / TTS indicator ({hit!r}) in metadata header.",
                )
            )

    # 7b. Unstructured header lines & NOTE/STYLE/REGION blocks
    for ln_no, hline in track.header_lines:
        if ln_no in checked_header_lines:
            continue
        hit = _scan_text_for_ai_voice(hline, allow_negation=False)
        if hit:
            violations.append(
                CaptionViolation(
                    gate="zero_ai_voice",
                    code="AI_VOICE_METADATA_FORBIDDEN",
                    track=lang,
                    location=f"{lang}:header[line {ln_no}]",
                    message=f"Forbidden AI voice / TTS indicator ({hit!r}) in caption header.",
                )
            )

    for ln_no, note_txt in track.note_blocks:
        hit = _scan_text_for_ai_voice(note_txt, allow_negation=True)
        if hit:
            violations.append(
                CaptionViolation(
                    gate="zero_ai_voice",
                    code="AI_VOICE_METADATA_FORBIDDEN",
                    track=lang,
                    location=f"{lang}:note[line {ln_no}]",
                    message=f"Forbidden AI voice / TTS indicator ({hit!r}) in NOTE/metadata block.",
                )
            )

    # 7c. Every cue's ID, settings, raw text (including <v ...> tags), and stripped text
    for cue in track.cues:
        cloc = f"{lang}:cue[{cue.index}]"
        if cue.cue_id:
            hit_id = _scan_text_for_ai_voice(cue.cue_id, allow_negation=False)
            if hit_id:
                violations.append(
                    CaptionViolation(
                        gate="zero_ai_voice",
                        code="AI_VOICE_CUE_FORBIDDEN",
                        track=lang,
                        location=f"{cloc}.id",
                        message=f"Forbidden AI voice / TTS indicator ({hit_id!r}) in cue identifier.",
                    )
                )
        if cue.settings:
            hit_set = _scan_text_for_ai_voice(cue.settings, allow_negation=False)
            if hit_set:
                violations.append(
                    CaptionViolation(
                        gate="zero_ai_voice",
                        code="AI_VOICE_CUE_FORBIDDEN",
                        track=lang,
                        location=f"{cloc}.settings",
                        message=f"Forbidden AI voice / TTS indicator ({hit_set!r}) in cue settings.",
                    )
                )

        # Check WebVTT <v ...> voice spans in strict voice-field mode (catches <v AI>, <v ElevenLabs>, <v.tts ...>)
        voice_tag_flagged = False
        for m_vspan in _VTT_VOICE_SPAN_RE.finditer(cue.raw_text):
            vspan_hit = _scan_text_for_ai_voice(
                m_vspan.group(1),
                allow_negation=False,
                strict_voice_field=True,
            )
            if vspan_hit:
                violations.append(
                    CaptionViolation(
                        gate="zero_ai_voice",
                        code="AI_VOICE_CUE_FORBIDDEN",
                        track=lang,
                        location=f"{cloc}.voice_tag",
                        message=(
                            f"Forbidden AI voice / TTS indicator ({vspan_hit!r}) in WebVTT "
                            f"<v> speaker tag of cue {cue.index}."
                        ),
                    )
                )
                voice_tag_flagged = True
                break

        # Check raw cue text in prose mode (allows 'The Neural Wars' & 'Made with AI', blocks AI voice/TTS/cloning)
        if not voice_tag_flagged:
            hit_raw = _scan_text_for_ai_voice(cue.raw_text, allow_negation=True)
            if hit_raw:
                violations.append(
                    CaptionViolation(
                        gate="zero_ai_voice",
                        code="AI_VOICE_CUE_FORBIDDEN",
                        track=lang,
                        location=cloc,
                        message=f"Forbidden AI voice / TTS / voice-clone indicator ({hit_raw!r}) in cue {cue.index}.",
                    )
                )


def _check_canon_v7_1_track(
    track: ParsedCaptionTrack,
    violations: list[CaptionViolation],
) -> None:
    """Gate 8: Canon v7.1 homoglyph/ZWSP lint, brand separation, investment, secrets & placeholders."""
    lang = track.language
    rule_code_map = {
        "CANON-KORA-RELATION": "KORA_SISTER_DRIFT",
        "CANON-NO-EXACT-DATE": "EXACT_LAUNCH_DATE",
        "CANON-NO-STORE-NAMES": "STORE_NAME_LEAK",
        "CANON-BRAND-SEPARATION": "BRAND_SEPARATION_LEAK",
        "CANON-LEGACY-NAMES": "LEGACY_CANON_NAME",
        "CANON-PRICING": "CANON_PRICING_DRIFT",
        "CANON-CHAPTER-COUNT": "CANON_CHAPTER_COUNT_DRIFT",
    }

    text_entries: list[tuple[str, str]] = []
    for ln_no, hline in track.header_lines:
        if hline.strip():
            text_entries.append((f"{lang}:header[line {ln_no}]", hline))
    for ln_no, note_txt in track.note_blocks:
        if note_txt.strip():
            text_entries.append((f"{lang}:note[line {ln_no}]", note_txt))
    for cue in track.cues:
        cloc = f"{lang}:cue[{cue.index}]"
        if cue.cue_id:
            text_entries.append((f"{cloc}.id", cue.cue_id))
        if cue.raw_text.strip():
            text_entries.append((cloc, cue.raw_text))

    for loc, raw_val in text_entries:
        folded = preqc.fold_canon_confusables(raw_val)

        # Reject canon-lint pragma bypasses
        if festival_bundle._PRAGMA_BYPASS_RE.search(folded):
            violations.append(
                CaptionViolation(
                    gate="canon_v7_1",
                    code="PRAGMA_BYPASS_FORBIDDEN",
                    track=lang,
                    location=loc,
                    message="canon-lint ignore pragmas are forbidden inside caption tracks.",
                )
            )
            continue

        # Secret & placeholder hygiene
        for desc, pat in festival_bundle._SECRET_PATTERNS:
            if pat.search(raw_val) or pat.search(folded):
                violations.append(
                    CaptionViolation(
                        gate="canon_v7_1",
                        code="SECRET_PATTERN_DETECTED",
                        track=lang,
                        location=loc,
                        message=f"Forbidden secret-like pattern detected ({desc}).",
                    )
                )
                break

        m_ph = festival_bundle._PLACEHOLDER_CI_RE.search(folded)
        if m_ph:
            violations.append(
                CaptionViolation(
                    gate="canon_v7_1",
                    code="PLACEHOLDER_DETECTED",
                    track=lang,
                    location=loc,
                    message=f"Unresolved placeholder token {m_ph.group(0)!r} is forbidden.",
                )
            )
        else:
            # In Spanish captions, uppercase "TODO" ("EVERYTHING") is valid; only flag marked [TODO]/TODO: in ES.
            m_todo = (
                festival_bundle._TODO_MARKED_RE.search(folded)
                if lang == "es"
                else (
                    festival_bundle._TODO_UPPER_RE.search(folded)
                    or festival_bundle._TODO_MARKED_RE.search(folded)
                )
            )
            if m_todo:
                violations.append(
                    CaptionViolation(
                        gate="canon_v7_1",
                        code="PLACEHOLDER_DETECTED",
                        track=lang,
                        location=loc,
                        message=f"Unresolved TODO marker {m_todo.group(0)!r} is forbidden.",
                    )
                )
            else:
                m_br = festival_bundle._BRACKET_PLACEHOLDER_RE.search(folded)
                if m_br:
                    violations.append(
                        CaptionViolation(
                            gate="canon_v7_1",
                            code="PLACEHOLDER_DETECTED",
                            track=lang,
                            location=loc,
                            message=f"Unresolved template placeholder {m_br.group(0)!r} is forbidden.",
                        )
                    )

        # Primary Canon v7.1 lint via canon_lint.py on both raw and confusable-folded text
        seen_field_codes: set[tuple[str, str]] = set()
        candidates = [raw_val] if folded == raw_val else [raw_val, folded]
        for variant in candidates:
            for finding in canon_lint.lint_text(
                variant,
                file_label=loc,
                profile="book-public",
                require_ai_disclosure=False,
            ):
                mapped = rule_code_map.get(finding.rule_id)
                if mapped:
                    sig = (mapped, preqc.fold_canon_confusables(finding.match).lower())
                    if sig not in seen_field_codes:
                        seen_field_codes.add(sig)
                        violations.append(
                            CaptionViolation(
                                gate="canon_v7_1",
                                code=mapped,
                                track=lang,
                                location=loc,
                                message=finding.message,
                            )
                        )

        # Extra Kora Chen & reverse-brother checks on folded text
        for m_kc in canon_continuity_qc.KORA_CHEN_RE.finditer(folded):
            pre_win = folded[max(0, m_kc.start() - 48) : m_kc.start()]
            if not canon_continuity_qc.KORA_NAME_NEGATION_RE.search(pre_win):
                violations.append(
                    CaptionViolation(
                        gate="canon_v7_1",
                        code="KORA_SISTER_DRIFT",
                        track=lang,
                        location=loc,
                        message=f"Canon v7.1 violation: Kora's surname is Vega, never Chen ({m_kc.group(0)!r}).",
                    )
                )
                break

        for m_kb in canon_continuity_qc.KORA_BROTHER_MILEO_EXTRA_RE.finditer(folded):
            pre_win = folded[max(0, m_kb.start() - 55) : m_kb.start()]
            if not canon_continuity_qc._KORA_REL_NEGATION_PREFIX_RE.search(pre_win):
                if not any(code == "KORA_SISTER_DRIFT" for code, _ in seen_field_codes):
                    violations.append(
                        CaptionViolation(
                            gate="canon_v7_1",
                            code="KORA_SISTER_DRIFT",
                            track=lang,
                            location=loc,
                            message="Kora Vega is Mileo Chen's partner, never his sibling.",
                        )
                    )
                break

        # Extra exact / non-2027 launch dates
        if not any(code == "EXACT_LAUNCH_DATE" for code, _ in seen_field_codes):
            for dpat in canon_continuity_qc.LAUNCH_DATE_PATTERNS:
                m_date = dpat.search(folded)
                if m_date:
                    violations.append(
                        CaptionViolation(
                            gate="canon_v7_1",
                            code="EXACT_LAUNCH_DATE",
                            track=lang,
                            location=loc,
                            message=(
                                f"Forbidden exact/non-2027 launch date ({m_date.group(0)!r}); "
                                "public copy must use '2027' only."
                            ),
                        )
                    )
                    break

        # Extra brand-separation & wallet check
        if not any(code == "BRAND_SEPARATION_LEAK" for code, _ in seen_field_codes):
            m_brand = (
                canon_continuity_qc.EXTRA_BRAND_SEPARATION_CI_RE.search(folded)
                or festival_bundle._WALLET_TERM_RE.search(folded)
            )
            if m_brand:
                violations.append(
                    CaptionViolation(
                        gate="canon_v7_1",
                        code="BRAND_SEPARATION_LEAK",
                        track=lang,
                        location=loc,
                        message=(
                            f"Strict brand-separation violation ({m_brand.group(0)!r}): "
                            "caption copy must have zero GoalChain/Solana/mainnet/token/crypto/wallet leaks."
                        ),
                    )
                )

        # Investment / financial-return claims
        m_inv = festival_bundle._INVESTMENT_CLAIM_RE.search(folded)
        if m_inv:
            violations.append(
                CaptionViolation(
                    gate="canon_v7_1",
                    code="INVESTMENT_LANGUAGE_FORBIDDEN",
                    track=lang,
                    location=loc,
                    message=(
                        f"Investment / financial-return language ({m_inv.group(0)!r}) "
                        "is strictly forbidden in Fractured Code captions."
                    ),
                )
            )

        # Wrong chapter count / Chapter 16+ / epilogue drift
        if not any(code == "CANON_CHAPTER_COUNT_DRIFT" for code, _ in seen_field_codes):
            m_ch_overflow = canon_continuity_qc.CHAPTER_OVERFLOW_RE.search(folded)
            if m_ch_overflow:
                violations.append(
                    CaptionViolation(
                        gate="canon_v7_1",
                        code="CANON_CHAPTER_COUNT_DRIFT",
                        track=lang,
                        location=loc,
                        message=(
                            f"Out-of-range chapter reference ({m_ch_overflow.group(0)!r}): "
                            "Fractured Code v7.1 has 15 chapters + epilogue."
                        ),
                    )
                )
            else:
                m_ep = canon_continuity_qc.EPILOGUE_DRIFT_RE.search(folded)
                if m_ep:
                    violations.append(
                        CaptionViolation(
                            gate="canon_v7_1",
                            code="CANON_CHAPTER_COUNT_DRIFT",
                            track=lang,
                            location=loc,
                            message=(
                                f"Epilogue count drift ({m_ep.group(0)!r}): "
                                "Fractured Code v7.1 has 15 chapters + epilogue."
                            ),
                        )
                    )
                else:
                    for m_ch in canon_continuity_qc.CHAPTER_COUNT_TOTAL_RE.finditer(folded):
                        raw_cnt = m_ch.group("count").lower()
                        cnt = (
                            int(raw_cnt)
                            if raw_cnt.isdigit()
                            else canon_continuity_qc._WORD_NUM_MAP.get(raw_cnt, -1)
                        )
                        if cnt == CANON_CHAPTER_COUNT or cnt < 0:
                            continue
                        pre_ctx = folded[max(0, m_ch.start() - 40) : m_ch.start()]
                        if cnt >= 5 or canon_continuity_qc.CHAPTER_TOTAL_CONTEXT_RE.search(pre_ctx):
                            violations.append(
                                CaptionViolation(
                                    gate="canon_v7_1",
                                    code="CANON_CHAPTER_COUNT_DRIFT",
                                    track=lang,
                                    location=loc,
                                    message=(
                                        f"Chapter count drift ({m_ch.group(0)!r}): "
                                        "Fractured Code v7.1 canon is 15 chapters + epilogue."
                                    ),
                                )
                            )
                            break

    # Cross-cue Kora-as-sister check (catches splitting "Kora Vega" and "Mileo's sister" across adjacent cues)
    if track.cues and not any(v.track == lang and v.code == "KORA_SISTER_DRIFT" for v in violations):
        joined = " ".join(c.raw_text.replace("\n", " ") for c in track.cues)
        folded_joined = preqc.fold_canon_confusables(joined)
        for finding in canon_lint.lint_text(
            folded_joined,
            file_label=f"{lang}:track",
            profile="book-public",
            require_ai_disclosure=False,
        ):
            if finding.rule_id == "CANON-KORA-RELATION":
                violations.append(
                    CaptionViolation(
                        gate="canon_v7_1",
                        code="KORA_SISTER_DRIFT",
                        track=lang,
                        location=f"{lang}:track",
                        message=finding.message,
                    )
                )
                break


def _check_bilingual_sync(
    en_track: ParsedCaptionTrack,
    es_track: ParsedCaptionTrack,
    en_disclosure_idx: int | None,
    es_disclosure_idx: int | None,
    config: CaptionSyncConfig,
    violations: list[CaptionViolation],
) -> dict[str, Any]:
    """Gate 5: Validate bilingual EN/ES cue-count parity, duration parity, end-card & per-cue alignment."""
    en_n = len(en_track.cues)
    es_n = len(es_track.cues)
    cue_diff = abs(en_n - es_n)

    if cue_diff > config.sync_max_cue_diff:
        violations.append(
            CaptionViolation(
                gate="bilingual_sync_parity",
                code="BILINGUAL_CUE_COUNT_MISMATCH",
                track="bilingual",
                location="en<->es:cue_count",
                message=(
                    f"Bilingual cue count mismatch: EN has {en_n} cues vs ES {es_n} cues "
                    f"(delta {cue_diff} > max allowed {config.sync_max_cue_diff})."
                ),
            )
        )

    en_total_ms = max((c.end_ms for c in en_track.cues), default=0)
    es_total_ms = max((c.end_ms for c in es_track.cues), default=0)
    dur_delta_ms = abs(en_total_ms - es_total_ms)
    dur_tol_ms = int(round(float(config.sync_duration_tol_sec) * 1000.0))

    if en_n > 0 and es_n > 0 and dur_delta_ms > dur_tol_ms:
        violations.append(
            CaptionViolation(
                gate="bilingual_sync_parity",
                code="BILINGUAL_DURATION_MISMATCH",
                track="bilingual",
                location="en<->es:total_duration",
                message=(
                    f"Bilingual total duration mismatch: EN={en_total_ms / 1000.0:.3f}s vs "
                    f"ES={es_total_ms / 1000.0:.3f}s (delta {dur_delta_ms / 1000.0:.3f}s > "
                    f"tolerance {config.sync_duration_tol_sec:.3f}s)."
                ),
            )
        )

    # End-card alignment: compare disclosure cues if both found, else compare final cues
    ec_start_delta_ms: int | None = None
    ec_end_delta_ms: int | None = None
    ec_tol_ms = int(round(float(config.sync_end_card_tol_sec) * 1000.0))
    if en_n > 0 and es_n > 0:
        en_ec = (
            en_track.cues[en_disclosure_idx - 1]
            if en_disclosure_idx is not None and 1 <= en_disclosure_idx <= en_n
            else en_track.cues[-1]
        )
        es_ec = (
            es_track.cues[es_disclosure_idx - 1]
            if es_disclosure_idx is not None and 1 <= es_disclosure_idx <= es_n
            else es_track.cues[-1]
        )
        ec_start_delta_ms = abs(en_ec.start_ms - es_ec.start_ms)
        ec_end_delta_ms = abs(en_ec.end_ms - es_ec.end_ms)
        if ec_start_delta_ms > ec_tol_ms or ec_end_delta_ms > ec_tol_ms:
            violations.append(
                CaptionViolation(
                    gate="bilingual_sync_parity",
                    code="BILINGUAL_END_CARD_SYNC_MISMATCH",
                    track="bilingual",
                    location="en<->es:end_card",
                    message=(
                        f"Bilingual end-card timing mismatch: EN [{en_ec.start_sec:.3f}s–{en_ec.end_sec:.3f}s] "
                        f"vs ES [{es_ec.start_sec:.3f}s–{es_ec.end_sec:.3f}s] "
                        f"(start delta {ec_start_delta_ms / 1000.0:.3f}s, end delta {ec_end_delta_ms / 1000.0:.3f}s; "
                        f"tolerance {config.sync_end_card_tol_sec:.3f}s)."
                    ),
                )
            )

    # Per-cue alignment check when cue counts match
    max_start_delta_ms = 0
    max_end_delta_ms = 0
    per_cue_tol_ms = int(round(float(config.sync_per_cue_tol_sec) * 1000.0))
    if en_n > 0 and en_n == es_n:
        for idx, (c_en, c_es) in enumerate(zip(en_track.cues, es_track.cues), start=1):
            sd = abs(c_en.start_ms - c_es.start_ms)
            ed = abs(c_en.end_ms - c_es.end_ms)
            max_start_delta_ms = max(max_start_delta_ms, sd)
            max_end_delta_ms = max(max_end_delta_ms, ed)
            if sd > per_cue_tol_ms or ed > per_cue_tol_ms:
                violations.append(
                    CaptionViolation(
                        gate="bilingual_sync_parity",
                        code="BILINGUAL_CUE_TIMING_DRIFT",
                        track="bilingual",
                        location=f"en<->es:cue[{idx}]",
                        message=(
                            f"Cue {idx} timing drift between EN [{c_en.start_sec:.3f}s–{c_en.end_sec:.3f}s] "
                            f"and ES [{c_es.start_sec:.3f}s–{c_es.end_sec:.3f}s] "
                            f"(start delta {sd / 1000.0:.3f}s, end delta {ed / 1000.0:.3f}s > "
                            f"tolerance {config.sync_per_cue_tol_sec:.3f}s)."
                        ),
                    )
                )

    return {
        "applicable": True,
        "cue_count_delta": cue_diff,
        "en_cue_count": en_n,
        "en_total_duration_sec": _canon_float(en_total_ms / 1000.0, 3),
        "end_card_end_delta_sec": _canon_float(ec_end_delta_ms / 1000.0, 3) if ec_end_delta_ms is not None else None,
        "end_card_start_delta_sec": _canon_float(ec_start_delta_ms / 1000.0, 3) if ec_start_delta_ms is not None else None,
        "es_cue_count": es_n,
        "es_total_duration_sec": _canon_float(es_total_ms / 1000.0, 3),
        "max_cue_end_delta_sec": _canon_float(max_end_delta_ms / 1000.0, 3) if (en_n > 0 and en_n == es_n) else None,
        "max_cue_start_delta_sec": _canon_float(max_start_delta_ms / 1000.0, 3) if (en_n > 0 and en_n == es_n) else None,
        "total_duration_delta_sec": _canon_float(dur_delta_ms / 1000.0, 3),
    }


# ---------------------------------------------------------------------------
# Core In-Memory Validation & Normalization Engine
# ---------------------------------------------------------------------------

def validate_and_normalize_tracks(
    tracks: Mapping[str, tuple[str, str, str] | tuple[str, str, str, str, int]],
    *,
    config: CaptionSyncConfig | None = None,
    generated_at: str | None = None,
) -> tuple[dict[str, Any], dict[str, dict[str, str]]]:
    """Validate & normalize one (EN or ES) or two (EN + ES) caption tracks in memory.

    `tracks` maps language (`"en"` and/or `"es"`) to either:
      - `(content, fmt, source_name)`
      - `(content, fmt, source_name, raw_sha256, raw_bytes)`

    Returns `(report_dict, normalized_outputs)` where:
      - `report_dict["verdict"]` is `"PASS"` or `"FAIL"`.
      - `normalized_outputs[lang]` contains `{"vtt": str, "srt": str}` ONLY when
        the overall verdict is `"PASS"` (empty dict on `"FAIL"`, fail-closed).
    """
    cfg = config if config is not None else CaptionSyncConfig()
    if not tracks:
        raise CaptionSyncError(
            "At least one caption track ('en' and/or 'es') must be provided.",
            exit_code=2,
        )

    clean_generated_at: str | None = None
    if generated_at is not None:
        clean_generated_at = _parse_utc_iso_timestamp(generated_at)

    parsed_tracks: dict[str, ParsedCaptionTrack] = {}
    violations: list[CaptionViolation] = []

    for lang_key in sorted(tracks.keys()):
        lang_norm = lang_key.strip().lower()
        if lang_norm not in VALID_LANGUAGES:
            raise CaptionSyncError(
                f"Unsupported track language {lang_key!r}; expected 'en' or 'es'.",
                exit_code=2,
            )
        entry = tracks[lang_key]
        if len(entry) == 3:
            content, fmt, src_name = entry
            raw_sha, raw_len = None, None
        elif len(entry) == 5:
            content, fmt, src_name, raw_sha, raw_len = entry
        else:
            raise CaptionSyncError(
                f"Invalid track tuple length for {lang_norm!r} (expected 3 or 5 elements).",
                exit_code=2,
            )
        parsed, parse_viols = parse_caption_content(
            content,
            fmt=fmt,
            language=lang_norm,
            source_name=src_name,
            raw_sha256=raw_sha,
            raw_bytes=raw_len,
        )
        parsed_tracks[lang_norm] = parsed
        violations.extend(parse_viols)

    track_reports: dict[str, dict[str, Any]] = {}
    checksums_out: dict[str, dict[str, str | None]] = {}
    rendered_candidates: dict[str, dict[str, str]] = {}
    disclosure_indices: dict[str, int | None] = {}

    for lang in sorted(parsed_tracks.keys()):
        tr = parsed_tracks[lang]
        stats = _check_timing_and_readability(tr, cfg, violations)
        disc_ok, disc_idx, disc_text = _check_mandatory_disclosure(tr, cfg, violations)
        disclosure_indices[lang] = disc_idx
        _check_zero_ai_voice(tr, violations)
        _check_canon_v7_1_track(tr, violations)

        can_render = bool(tr.cues) and all(c.start_ms >= 0 and c.end_ms > c.start_ms for c in tr.cues)
        norm_vtt_sha: str | None = None
        norm_srt_sha: str | None = None
        if can_render:
            norm_vtt = render_normalized_vtt(tr.cues)
            norm_srt = render_normalized_srt(tr.cues)
            norm_vtt_sha = hashlib.sha256(norm_vtt.encode("utf-8")).hexdigest()
            norm_srt_sha = hashlib.sha256(norm_srt.encode("utf-8")).hexdigest()
            rendered_candidates[lang] = {"vtt": norm_vtt, "srt": norm_srt}

        ck = {
            "normalized_srt_sha256": norm_srt_sha,
            "normalized_vtt_sha256": norm_vtt_sha,
            "raw_sha256": tr.raw_sha256,
        }
        checksums_out[lang] = ck
        track_reports[lang] = {
            "checksums": ck,
            "cue_count": stats["cue_count"],
            "disclosure_cue_index": disc_idx,
            "disclosure_found": disc_ok,
            "disclosure_text": disc_text,
            "first_start_sec": stats["first_start_sec"],
            "language": lang,
            "max_cps": stats["max_cps"],
            "max_cue_duration_sec": stats["max_cue_duration_sec"],
            "max_line_length": stats["max_line_length"],
            "max_lines_per_cue": stats["max_lines_per_cue"],
            "mean_cps": stats["mean_cps"],
            "min_cue_duration_sec": stats["min_cue_duration_sec"],
            "raw_bytes": tr.raw_bytes,
            "source_format": tr.source_format,
            "source_name": tr.source_name,
            "total_duration_sec": stats["total_duration_sec"],
        }

    is_bilingual = "en" in parsed_tracks and "es" in parsed_tracks
    if is_bilingual:
        bilingual_sync = _check_bilingual_sync(
            parsed_tracks["en"],
            parsed_tracks["es"],
            disclosure_indices.get("en"),
            disclosure_indices.get("es"),
            cfg,
            violations,
        )
    else:
        bilingual_sync = {"applicable": False}

    # Deterministically sort & deduplicate violations
    seen_viols: set[tuple[str, str, str, str, str]] = set()
    unique_violations: list[CaptionViolation] = []
    for v in sorted(violations, key=lambda x: (x.gate, x.track, x.location, x.code, x.message)):
        sig = (v.gate, v.code, v.track, v.location, v.message)
        if sig not in seen_viols:
            seen_viols.add(sig)
            unique_violations.append(v)

    gates_out: dict[str, Any] = {}
    failed_gates: list[str] = []
    for gname in GATE_NAMES:
        g_count = sum(1 for v in unique_violations if v.gate == gname)
        g_passed = g_count == 0
        if not g_passed:
            failed_gates.append(gname)
        g_entry: dict[str, Any] = {
            "passed": g_passed,
            "violation_count": g_count,
        }
        if gname == "bilingual_sync_parity":
            g_entry["applicable"] = is_bilingual
        gates_out[gname] = g_entry

    all_passed = len(unique_violations) == 0
    gates_out["all_passed"] = all_passed
    verdict = "PASS" if all_passed else "FAIL"

    languages_sorted = sorted(parsed_tracks.keys())
    total_cues = sum(len(parsed_tracks[k].cues) for k in languages_sorted)

    report: dict[str, Any] = {
        "bilingual_sync": bilingual_sync,
        "canon_version": CANON_VERSION,
        "checksums": checksums_out,
        "config": cfg.to_dict(),
        "gates": gates_out,
        "languages": languages_sorted,
        "mode": "bilingual" if is_bilingual else "single_track",
        "passed": all_passed,
        "report_type": REPORT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "summary": {
            "failed_gates": failed_gates,
            "total_cues": total_cues,
            "tracks_checked": len(languages_sorted),
            "verdict": verdict,
            "violations_count": len(unique_violations),
        },
        "tool": TOOL_NAME,
        "tool_version": TOOL_VERSION,
        "tracks": track_reports,
        "verdict": verdict,
        "violations": [v.to_dict() for v in unique_violations],
    }
    if clean_generated_at is not None:
        report["generated_at"] = clean_generated_at

    report["report_sha256"] = compute_report_sha256(report)
    normalized_outputs = rendered_candidates if all_passed else {}
    return report, normalized_outputs


# ---------------------------------------------------------------------------
# End-to-End File-Backed Runner & CLI
# ---------------------------------------------------------------------------

def run_caption_sync(
    *,
    en_path: Path | None = None,
    es_path: Path | None = None,
    en_format: str = "auto",
    es_format: str = "auto",
    allowed_root: Path | None = None,
    output_root: Path | None = None,
    out_dir: Path | None = None,
    out_json: Path | None = None,
    out_en_vtt: Path | None = None,
    out_en_srt: Path | None = None,
    out_es_vtt: Path | None = None,
    out_es_srt: Path | None = None,
    normalize_format: str = "both",
    config: CaptionSyncConfig | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Read, validate, normalize, and atomically write outputs for EN/ES caption files.

    Returns deterministic report dict (`verdict: "PASS" | "FAIL"`).
    On FAIL: does NOT write normalized VTT/SRT files (fail-closed); still writes
    explicit `--out-json` report if requested.
    Raises `CaptionSyncError` (exit_code=2) on I/O, symlink, FIFO, traversal,
    oversized file, invalid UTF-8/NUL byte, or invalid usage errors.
    """
    cfg = config if config is not None else CaptionSyncConfig()

    if en_path is None and es_path is None:
        raise CaptionSyncError(
            "At least one input track (--en and/or --es, or --track) must be provided.",
            exit_code=2,
        )

    norm_fmt = normalize_format.strip().lower()
    if norm_fmt not in VALID_NORMALIZE_FORMATS:
        raise CaptionSyncError(
            f"Invalid --normalize-format {normalize_format!r}; expected one of: {', '.join(sorted(VALID_NORMALIZE_FORMATS))}.",
            exit_code=2,
        )

    if en_path is None and (out_en_vtt is not None or out_en_srt is not None):
        raise CaptionSyncError(
            "Cannot specify --out-en-vtt/--out-en-srt without providing an EN input track (--en).",
            exit_code=2,
        )
    if es_path is None and (out_es_vtt is not None or out_es_srt is not None):
        raise CaptionSyncError(
            "Cannot specify --out-es-vtt/--out-es-srt without providing an ES input track (--es).",
            exit_code=2,
        )

    # 1. Pre-validate all output paths BEFORE reading/writing (symlink/traversal/out-of-root guard)
    json_dest: Path | None = out_json
    en_vtt_dest: Path | None = out_en_vtt
    en_srt_dest: Path | None = out_en_srt
    es_vtt_dest: Path | None = out_es_vtt
    es_srt_dest: Path | None = out_es_srt

    if out_dir is not None:
        safe_out_dir = _validate_out_dir_target(out_dir, "--out-dir", output_root=output_root)
        if json_dest is None:
            json_dest = safe_out_dir / DEFAULT_REPORT_FILENAME
        if en_path is not None:
            if en_vtt_dest is None and norm_fmt in ("vtt", "both"):
                en_vtt_dest = safe_out_dir / "captions_en.vtt"
            if en_srt_dest is None and norm_fmt in ("srt", "both"):
                en_srt_dest = safe_out_dir / "captions_en.srt"
        if es_path is not None:
            if es_vtt_dest is None and norm_fmt in ("vtt", "both"):
                es_vtt_dest = safe_out_dir / "captions_es.vtt"
            if es_srt_dest is None and norm_fmt in ("srt", "both"):
                es_srt_dest = safe_out_dir / "captions_es.srt"

    labeled_outputs: list[tuple[str, Path]] = []
    validated_dests: dict[str, Path | None] = {
        "json": None,
        "en_vtt": None,
        "en_srt": None,
        "es_vtt": None,
        "es_srt": None,
    }
    for key, label, raw_dest in (
        ("json", "--out-json", json_dest),
        ("en_vtt", "--out-en-vtt", en_vtt_dest),
        ("en_srt", "--out-en-srt", en_srt_dest),
        ("es_vtt", "--out-es-vtt", es_vtt_dest),
        ("es_srt", "--out-es-srt", es_srt_dest),
    ):
        if raw_dest is not None:
            vpath = _validate_output_target(raw_dest, label, output_root=output_root)
            validated_dests[key] = vpath
            labeled_outputs.append((label, vpath))

    # Reject collisions between output paths
    seen_out_abs: dict[str, str] = {}
    for label, out_p in labeled_outputs:
        abs_p = os.path.realpath(os.fspath(out_p))
        if abs_p in seen_out_abs:
            raise CaptionSyncError(
                f"Refusing identical output paths for {seen_out_abs[abs_p]} and {label}: {out_p}",
                violations=[
                    CaptionViolation(
                        "io_and_strict_json",
                        "OUTPUT_COLLISION",
                        label,
                        label,
                        f"Output path collision with {seen_out_abs[abs_p]}: {out_p}",
                    )
                ],
                exit_code=2,
            )
        seen_out_abs[abs_p] = label

    # 2. Safely read input files via O_NOFOLLOW + O_NONBLOCK
    tracks_in: dict[str, tuple[str, str, str, str, int]] = {}
    protected_inputs: set[str] = set()

    if en_path is not None:
        text_en, sha_en, bytes_en, res_en = read_caption_file_safe(
            en_path,
            label="--en",
            allowed_root=allowed_root,
            max_bytes=cfg.max_bytes,
        )
        fmt_en = _detect_format(res_en, en_format, content=text_en)
        tracks_in["en"] = (text_en, fmt_en, res_en.name, sha_en, bytes_en)
        protected_inputs.add(os.path.abspath(os.fspath(res_en)))

    if es_path is not None:
        text_es, sha_es, bytes_es, res_es = read_caption_file_safe(
            es_path,
            label="--es",
            allowed_root=allowed_root,
            max_bytes=cfg.max_bytes,
        )
        fmt_es = _detect_format(res_es, es_format, content=text_es)
        tracks_in["es"] = (text_es, fmt_es, res_es.name, sha_es, bytes_es)
        protected_inputs.add(os.path.abspath(os.fspath(res_es)))

    # Prevent overwriting any input file
    for label, out_p in labeled_outputs:
        if os.path.realpath(os.fspath(out_p)) in protected_inputs:
            raise CaptionSyncError(
                f"Refusing to overwrite input file via {label}: {out_p}",
                violations=[
                    CaptionViolation(
                        "io_and_strict_json",
                        "INPUT_OUTPUT_COLLISION",
                        label,
                        label,
                        f"Cannot overwrite input file {out_p}.",
                    )
                ],
                exit_code=2,
            )

    # 3. Validate & normalize tracks
    report, normalized_outputs = validate_and_normalize_tracks(
        tracks_in,
        config=cfg,
        generated_at=generated_at,
    )

    # 4. Serialize strict finite JSON report
    json_text = dump_json_strict(report)

    # 5. Atomic writes:
    #    - Normalized VTT/SRT written ONLY on PASS (fail-closed)
    #    - Explicit --out-json written on PASS or FAIL; <out-dir>/caption_sync_report.json written on PASS
    if report["verdict"] == "PASS":
        write_plan: list[tuple[str, Path | None, str | None]] = [
            ("--out-en-vtt", validated_dests["en_vtt"], normalized_outputs.get("en", {}).get("vtt")),
            ("--out-en-srt", validated_dests["en_srt"], normalized_outputs.get("en", {}).get("srt")),
            ("--out-es-vtt", validated_dests["es_vtt"], normalized_outputs.get("es", {}).get("vtt")),
            ("--out-es-srt", validated_dests["es_srt"], normalized_outputs.get("es", {}).get("srt")),
            ("--out-json", validated_dests["json"], json_text),
        ]
        for label, dest, payload_text in write_plan:
            if dest is not None and payload_text is not None:
                try:
                    preqc._atomic_write_text(dest, payload_text, label=label)
                except (ValueError, OSError) as exc:
                    raise CaptionSyncError(
                        str(exc),
                        violations=[
                            CaptionViolation("io_and_strict_json", "OUTPUT_WRITE_ERROR", label, label, str(exc))
                        ],
                        exit_code=2,
                    ) from exc
    elif out_json is not None and validated_dests["json"] is not None:
        try:
            preqc._atomic_write_text(validated_dests["json"], json_text, label="--out-json")
        except (ValueError, OSError) as exc:
            raise CaptionSyncError(
                str(exc),
                violations=[
                    CaptionViolation("io_and_strict_json", "OUTPUT_WRITE_ERROR", "--out-json", "--out-json", str(exc))
                ],
                exit_code=2,
            ) from exc

    return report


def add_caption_sync_arguments(parser: argparse.ArgumentParser) -> None:
    """Attach canonical caption-sync CLI flags to an argparse parser or subparser."""
    parser.add_argument(
        "--en",
        type=Path,
        default=None,
        help="Path to English (.srt or .vtt) caption track (O_NOFOLLOW + O_NONBLOCK enforced).",
    )
    parser.add_argument(
        "--es",
        type=Path,
        default=None,
        help="Path to Spanish (.srt or .vtt) caption track (O_NOFOLLOW + O_NONBLOCK enforced).",
    )
    parser.add_argument(
        "--track",
        "--input",
        dest="track",
        type=Path,
        default=None,
        help="Single-track convenience input (.srt or .vtt); language selected by --lang (default: en).",
    )
    parser.add_argument(
        "--lang",
        choices=("en", "es"),
        default="en",
        help="Language for --track/--input single-track mode (default: en).",
    )
    parser.add_argument(
        "--en-format",
        choices=("auto", "srt", "vtt"),
        default="auto",
        help="Format override for --en track (default: auto from extension).",
    )
    parser.add_argument(
        "--es-format",
        choices=("auto", "srt", "vtt"),
        default="auto",
        help="Format override for --es track (default: auto from extension).",
    )
    parser.add_argument(
        "--format",
        dest="track_format",
        choices=("auto", "srt", "vtt"),
        default="auto",
        help="Format override for --track/--input single-track mode (default: auto).",
    )
    parser.add_argument(
        "--root",
        "--allowed-root",
        "--asset-root",
        dest="allowed_root",
        type=Path,
        default=None,
        help="Optional allowed root directory; refuses input paths escaping this root.",
    )
    parser.add_argument(
        "--output-root",
        type=Path,
        default=None,
        help="Optional allowed output root directory; refuses output paths escaping this root.",
    )
    parser.add_argument(
        "--out-dir",
        "--output-dir",
        dest="out_dir",
        type=Path,
        default=None,
        help="Optional output directory for caption_sync_report.json and normalized .vtt/.srt tracks.",
    )
    parser.add_argument(
        "--normalize-format",
        choices=("both", "vtt", "srt", "none"),
        default="both",
        help="Which normalized track formats to write into --out-dir on PASS (default: both).",
    )
    parser.add_argument(
        "--out-json",
        "--json-out",
        dest="out_json",
        type=Path,
        default=None,
        help="Explicit output path for deterministic JSON report (atomic, O_NOFOLLOW).",
    )
    parser.add_argument(
        "--out-vtt",
        type=Path,
        default=None,
        help="Single-track convenience output path for normalized WebVTT (.vtt).",
    )
    parser.add_argument(
        "--out-srt",
        type=Path,
        default=None,
        help="Single-track convenience output path for normalized SRT (.srt).",
    )
    parser.add_argument(
        "--out-en-vtt",
        type=Path,
        default=None,
        help="Explicit output path for normalized English WebVTT (.vtt).",
    )
    parser.add_argument(
        "--out-en-srt",
        type=Path,
        default=None,
        help="Explicit output path for normalized English SRT (.srt).",
    )
    parser.add_argument(
        "--out-es-vtt",
        type=Path,
        default=None,
        help="Explicit output path for normalized Spanish WebVTT (.vtt).",
    )
    parser.add_argument(
        "--out-es-srt",
        type=Path,
        default=None,
        help="Explicit output path for normalized Spanish SRT (.srt).",
    )
    parser.add_argument(
        "--max-cps",
        type=float,
        default=DEFAULT_MAX_CPS,
        help=f"Maximum reading speed in characters per second (default: {DEFAULT_MAX_CPS}).",
    )
    parser.add_argument(
        "--max-chars-per-line",
        "--max-line-len",
        dest="max_chars_per_line",
        type=int,
        default=DEFAULT_MAX_CHARS_PER_LINE,
        help=f"Maximum characters per line (default: {DEFAULT_MAX_CHARS_PER_LINE}).",
    )
    parser.add_argument(
        "--max-lines",
        type=int,
        default=DEFAULT_MAX_LINES,
        help=f"Maximum lines per cue (default: {DEFAULT_MAX_LINES}).",
    )
    parser.add_argument(
        "--min-cue-sec",
        "--min-duration",
        dest="min_cue_sec",
        type=float,
        default=DEFAULT_MIN_CUE_SEC,
        help=f"Minimum cue duration in seconds (default: {DEFAULT_MIN_CUE_SEC}).",
    )
    parser.add_argument(
        "--max-cue-sec",
        "--max-duration",
        dest="max_cue_sec",
        type=float,
        default=DEFAULT_MAX_CUE_SEC,
        help=f"Maximum cue duration in seconds (default: {DEFAULT_MAX_CUE_SEC}).",
    )
    parser.add_argument(
        "--max-bytes",
        type=int,
        default=DEFAULT_MAX_BYTES,
        help=f"Maximum input subtitle file size in bytes (default: {DEFAULT_MAX_BYTES}, max: {MAX_ALLOWED_BYTES}).",
    )
    parser.add_argument(
        "--sync-max-cue-diff",
        type=int,
        default=DEFAULT_SYNC_MAX_CUE_DIFF,
        help=f"Maximum allowed EN/ES cue count difference (default: {DEFAULT_SYNC_MAX_CUE_DIFF}).",
    )
    parser.add_argument(
        "--sync-duration-tol",
        "--duration-tolerance",
        dest="sync_duration_tol",
        type=float,
        default=DEFAULT_SYNC_DURATION_TOL_SEC,
        help=f"Maximum allowed EN/ES total duration delta in seconds (default: {DEFAULT_SYNC_DURATION_TOL_SEC}).",
    )
    parser.add_argument(
        "--sync-end-card-tol",
        type=float,
        default=DEFAULT_SYNC_END_CARD_TOL_SEC,
        help=f"Maximum allowed EN/ES end-card timing delta in seconds (default: {DEFAULT_SYNC_END_CARD_TOL_SEC}).",
    )
    parser.add_argument(
        "--sync-per-cue-tol",
        type=float,
        default=DEFAULT_SYNC_PER_CUE_TOL_SEC,
        help=f"Maximum allowed EN/ES per-cue timing drift in seconds when cue counts match (default: {DEFAULT_SYNC_PER_CUE_TOL_SEC}).",
    )
    parser.add_argument(
        "--end-card-tail-cues",
        type=int,
        default=DEFAULT_END_CARD_TAIL_CUES,
        help=f"Number of trailing cues inspected for the mandatory AI disclosure end-card (default: {DEFAULT_END_CARD_TAIL_CUES}).",
    )
    parser.add_argument(
        "--json",
        dest="emit_json",
        action="store_true",
        help="Print deterministic JSON report to stdout (both PASS and FAIL verdicts).",
    )
    parser.add_argument(
        "--generated-at",
        type=str,
        default=None,
        help=(
            "Optional explicit deterministic UTC ISO-8601 timestamp (omitted by default "
            "for byte-identical reproducibility with zero wall-clock drift)."
        ),
    )


def run_cli_args(args: argparse.Namespace) -> int:
    """Execute caption-sync from parsed argparse arguments and return POSIX exit code."""
    en_path = args.en
    es_path = args.es
    en_fmt = args.en_format
    es_fmt = args.es_format
    out_en_vtt = args.out_en_vtt
    out_en_srt = args.out_en_srt
    out_es_vtt = args.out_es_vtt
    out_es_srt = args.out_es_srt

    try:
        if args.track is not None:
            if en_path is not None or es_path is not None:
                raise CaptionSyncError(
                    "Do not combine --track/--input with --en or --es.",
                    exit_code=2,
                )
            if args.lang == "en":
                en_path = args.track
                en_fmt = args.track_format
            else:
                es_path = args.track
                es_fmt = args.track_format

        if args.out_vtt is not None or args.out_srt is not None:
            if en_path is not None and es_path is not None:
                raise CaptionSyncError(
                    "In bilingual mode (--en and --es), use --out-en-vtt/--out-es-vtt "
                    "and --out-en-srt/--out-es-srt (or --out-dir) instead of --out-vtt/--out-srt.",
                    exit_code=2,
                )
            if en_path is not None:
                if args.out_vtt is not None:
                    if out_en_vtt is not None:
                        raise CaptionSyncError("Do not specify both --out-vtt and --out-en-vtt.", exit_code=2)
                    out_en_vtt = args.out_vtt
                if args.out_srt is not None:
                    if out_en_srt is not None:
                        raise CaptionSyncError("Do not specify both --out-srt and --out-en-srt.", exit_code=2)
                    out_en_srt = args.out_srt
            elif es_path is not None:
                if args.out_vtt is not None:
                    if out_es_vtt is not None:
                        raise CaptionSyncError("Do not specify both --out-vtt and --out-es-vtt.", exit_code=2)
                    out_es_vtt = args.out_vtt
                if args.out_srt is not None:
                    if out_es_srt is not None:
                        raise CaptionSyncError("Do not specify both --out-srt and --out-es-srt.", exit_code=2)
                    out_es_srt = args.out_srt

        cfg = CaptionSyncConfig(
            max_bytes=args.max_bytes,
            max_cps=args.max_cps,
            max_chars_per_line=args.max_chars_per_line,
            max_lines=args.max_lines,
            min_cue_sec=args.min_cue_sec,
            max_cue_sec=args.max_cue_sec,
            sync_max_cue_diff=args.sync_max_cue_diff,
            sync_duration_tol_sec=args.sync_duration_tol,
            sync_end_card_tol_sec=args.sync_end_card_tol,
            sync_per_cue_tol_sec=args.sync_per_cue_tol,
            end_card_tail_cues=args.end_card_tail_cues,
        )

        report = run_caption_sync(
            en_path=en_path,
            es_path=es_path,
            en_format=en_fmt,
            es_format=es_fmt,
            allowed_root=args.allowed_root,
            output_root=args.output_root,
            out_dir=args.out_dir,
            out_json=args.out_json,
            out_en_vtt=out_en_vtt,
            out_en_srt=out_en_srt,
            out_es_vtt=out_es_vtt,
            out_es_srt=out_es_srt,
            normalize_format=args.normalize_format,
            config=cfg,
            generated_at=args.generated_at,
        )
    except CaptionSyncError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return exc.exit_code
    except (FileNotFoundError, ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    if getattr(args, "emit_json", False):
        sys.stdout.write(dump_json_strict(report))
        return 0 if report["verdict"] == "PASS" else 1

    summ = report["summary"]
    langs_lbl = "+".join(report["languages"])
    summary_line = (
        f"[preqc:caption-sync] verdict={summ['verdict']} mode={report['mode']} "
        f"langs={langs_lbl} cues={summ['total_cues']} violations={summ['violations_count']} "
        f"failed_gates={','.join(summ['failed_gates']) or 'none'} "
        f"sha256={report['report_sha256']}"
    )
    if report["verdict"] == "PASS":
        print(summary_line)
        return 0

    print(summary_line, file=sys.stderr)
    for v in report["violations"]:
        print(
            f"  - [{v['gate']}/{v['code']}] ({v['track']}) {v['location']}: {v['message']}",
            file=sys.stderr,
        )
    return 1


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="caption-sync",
        description=(
            "Deterministic fail-closed Bilingual EN/ES SRT/VTT Caption Validator & Normalizer "
            "(Canon v7.1) for The Neural Wars: Fractured Code."
        ),
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"{TOOL_NAME}-caption-sync {TOOL_VERSION}",
    )
    add_caption_sync_arguments(parser)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
        return 0 if code == 0 else 2
    return run_cli_args(args)


if __name__ == "__main__":
    sys.exit(main())
