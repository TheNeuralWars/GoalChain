#!/usr/bin/env python3
"""Deterministic Storyboard Beat-Sheet & Aspect-Ratio/Pacing Continuity Validator (Canon v7.1).

Fail-closed validator and director beat-sheet exporter for *The Neural Wars*
(Book 1: *Fractured Code*, Canon v7.1) across `9:16` vertical reels
(`vertical_reel`) and `16:9` trailer cuts (`trailer_cut`).

Enforced Fail-Closed Gates:
  1. I/O, Filesystem & Strict Finite JSON Safety (`O_NOFOLLOW` + `O_NONBLOCK`):
     - Refuses symlinks (leaf and every ancestor directory via `dir_fd` + `O_NOFOLLOW`),
       FIFOs/named pipes (immediately without blocking via `O_NONBLOCK`), device nodes,
       sockets, directories, oversized files (`> max_bytes`), path traversal (`..`,
       URL-encoded, URI schemes, control chars, out-of-root escapes), invalid UTF-8,
       and embedded NUL bytes (`\\x00`).
     - Strict JSON parsing rejecting `NaN`, `Infinity`, `-Infinity` (`parse_constant`),
       overflow floats, duplicate object keys (`object_pairs_hook`), non-object roots,
       and excessive JSON nesting depth (`> 20`).
     - Deterministic JSON report (`sort_keys=True`, `allow_nan=False`, canonical
       `report_sha256`, zero volatile timestamps) and injection-safe Markdown director
       beat-sheet export written atomically via `O_CREAT | O_EXCL | O_NOFOLLOW`.
  2. Beat Ordering & Cumulative Runtime Budget:
     - Non-empty `beats` list with strictly monotonic sequential `beat_index` (`1..N`)
       and unique canonical `shot_id`.
     - Strict finite positive `duration_sec` (rejects bool-as-int/float, NaN, Inf, <= 0).
     - Optional `start_sec`/`end_sec` contiguity and `end_sec - start_sec == duration_sec`
       within tolerance, plus cumulative `MM:SS.s` timecodes.
     - Profile runtime budgets: `vertical_reel` (`9:16`) in `[15.0, 90.0]` sec,
       `trailer_cut` (`16:9`) in `[30.0, 180.0]` sec, plus optional `target_runtime_sec`
       bounds and cumulative runtime match.
  3. Aspect-Ratio Consistency:
     - Allowed aspect ratios ONLY: `"9:16"` (`vertical_reel`) and `"16:9"` (`trailer_cut`).
     - Every beat's `aspect_ratio` (if present) and optional pixel dimensions
       (`width`/`height`) must match the pack's declared aspect ratio and orientation
       (`9:16` portrait `height > width`, `16:9` landscape `width > height`) within tolerance.
  4. Transitions & Continuity Cues:
     - Every beat requires non-empty `visual_prompt`/`description`, allowlisted
       `transition_out`, and non-empty `continuity_cue` (lighting/wardrobe/camera/location).
     - Final beat must end cleanly (`fade_to_black`, `end_card`, or `cut`) with no
       dangling next-beat reference.
     - Rejects mid-reel `end_card`, invalid transition chains, and pacing whiplash.
  5. Mandatory `"Made with AI"` Disclosure:
     - Requires explicit `ai_disclosure` containing genuine Latin ASCII `"Made with AI"`
       (blocks homoglyph, ZWSP, combining-mark, BiDi, negation, and flag suppression).
  6. Zero AI Voice Provenance Guard:
     - Requires `voice_mode` in `{"human_nico", "captions_only"}` and rejects any AI voice,
       TTS, synthetic narrator, or voice-clone indicator across all fields (NFKC +
       homoglyph + ZWSP + combining-mark normalization).
  7. Canon v7.1 Lint & Hygiene:
     - Enforces 15 chapters + epilogue, Kora Vega = Mileo's partner (never sister/Chen),
       `"2027"` launch year only (no exact dates), zero store/marketplace names, strict
       brand separation (zero GoalChain/Solana/mainnet/crypto/token/wallet leaks), zero
       investment/revenue-share claims, zero legacy names, zero secrets/placeholders.

Exit codes (when invoked via CLI):
  0 = PASS (all gates passed; and zero warnings under `--strict`)
  1 = FAIL (fail-closed validation failure; or advisory warnings under `--strict`)
  2 = invalid CLI usage, missing files, invalid/non-finite/deep/duplicate-key JSON,
      symlink/FIFO/device/directory/traversal/out-of-root refusal, oversized file,
      invalid UTF-8 / NUL byte, or I/O error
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
from typing import Any, Iterator, Mapping, Sequence
from urllib.parse import unquote

if __package__ in (None, ""):
    _pkg_parent = str(Path(__file__).resolve().parents[2])
    if _pkg_parent not in sys.path:
        sys.path.insert(0, _pkg_parent)
    from tools.neural_wars_pipeline import (
        CANON_VERSION,
        audio_spec,
        canon_continuity_qc,
        canon_lint,
        festival_bundle,
    )
    from tools.neural_wars_pipeline import visual_drift_preqc as preqc
else:
    from . import (
        CANON_VERSION,
        audio_spec,
        canon_continuity_qc,
        canon_lint,
        festival_bundle,
    )
    from . import visual_drift_preqc as preqc

TOOL_NAME = preqc.TOOL_NAME
TOOL_VERSION = preqc.TOOL_VERSION
SCHEMA_VERSION = "1.0.0"
REPORT_TYPE = "storyboard_pack_validation"

DEFAULT_MAX_BYTES = 2 * 1024 * 1024  # 2 MiB default input JSON cap
MAX_ALLOWED_BYTES = 16 * 1024 * 1024  # 16 MiB hard ceiling
MAX_JSON_NESTING_DEPTH = 20  # Strict nesting depth cap (> 20 rejected)

MIN_PIXEL_DIM = 64
MAX_PIXEL_DIM = 16384
MIN_FPS = festival_bundle.MIN_FPS
MAX_FPS = festival_bundle.MAX_FPS
FPS_UNIFORMITY_TOLERANCE = 0.005
MAX_BEAT_DURATION_SEC = 3600.0
MAX_BEATS = 500
RAPID_BEAT_THRESHOLD_SEC = 1.0
MAX_CONSECUTIVE_RAPID_BEATS = 3  # 4+ consecutive beats < 1.0s triggers EXCESSIVE_CUT_FREQUENCY
MIN_PACING_BPM = 20.0
MAX_PACING_BPM = 300.0
MAX_DECLARED_CPM_CEILING = 300.0
MAX_URL_DECODE_PASSES = 16
TIME_TOLERANCE_SEC = 0.05
DEFAULT_RUNTIME_TARGET_TOLERANCE_SEC = 1.0
MAX_RUNTIME_TARGET_TOLERANCE_SEC = 5.0
ASPECT_RATIO_TOLERANCE = 0.025  # 2.5% relative tolerance
SAR_TOLERANCE = 0.01

ALLOWED_ASPECT_RATIOS: frozenset[str] = frozenset({"9:16", "16:9"})
ALLOWED_VOICE_MODES: frozenset[str] = frozenset({"human_nico", "captions_only"})
ALLOWED_TRANSITIONS: frozenset[str] = frozenset({
    "cut",
    "hard_cut",
    "match_cut",
    "dissolve",
    "whip_pan",
    "fade_to_black",
    "j_cut",
    "l_cut",
    "smash_cut",
    "end_card",
})
ALLOWED_TRANSITIONS_IN: frozenset[str] = (ALLOWED_TRANSITIONS - frozenset({"end_card"})) | frozenset({
    "fade_in",
    "none",
})
FINAL_BEAT_ALLOWED_TRANSITIONS: frozenset[str] = frozenset({
    "fade_to_black",
    "end_card",
    "cut",
})
WHIPLASH_TRANSITIONS: frozenset[str] = frozenset({"whip_pan", "smash_cut"})
MAX_CONSECUTIVE_WHIPLASH_TRANSITIONS = 2  # 3+ in a row triggers PACING_WHIPLASH

CANON_CHAPTER_COUNT = festival_bundle.CANON_CHAPTER_COUNT
CANON_LAUNCH_PRICE_USD = festival_bundle.CANON_LAUNCH_PRICE_USD
CANON_REGULAR_PRICE_USD = festival_bundle.CANON_REGULAR_PRICE_USD
CANON_RELEASE_YEAR = festival_bundle.CANON_RELEASE_YEAR

_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_READ_CHUNK_SIZE = 65536
_URI_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]{1,}:")
_SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_TIMECODE_STR_RE = re.compile(
    r"^(?:(?P<h>[0-9]{1,2}):(?P<m60>[0-5][0-9])|(?P<m>[0-9]{1,3})):(?P<s>[0-5][0-9])(?:\.(?P<frac>[0-9]{1,6}))?$",
    re.ASCII,
)
_SAR_RATIO_RE = re.compile(r"^(?P<a>[0-9]+(?:\.[0-9]+)?):(?P<b>[0-9]+(?:\.[0-9]+)?)$", re.ASCII)
_CONTROL_WS_RE = re.compile(r"[\x00-\x1f\x7f\u0085\u2028\u2029]")
_EXTRA_RATIO_SLASH_CONFUSABLES = frozenset({
    "\u2236",  # RATIO ∶
    "\ua789",  # MODIFIER LETTER COLON ꞉
    "\uff1a",  # FULLWIDTH COLON ：
    "\u2044",  # FRACTION SLASH ⁄
    "\u2215",  # DIVISION SLASH ∕
    "\u01c0",  # LATIN LETTER DENTAL CLICK ǀ
    "\u2223",  # DIVIDES ∣
})
# Squared / Negative-Circled / Negative-Squared Latin capitals (not decomposed by NFKC) + extra lookalikes
_STORYBOARD_EXTRA_CONFUSABLES: dict[int, str] = {
    **{0x1F130 + i: chr(ord("A") + i) for i in range(26)},  # 🄰..🅉
    **{0x1F150 + i: chr(ord("A") + i) for i in range(26)},  # 🅐..🅩
    **{0x1F170 + i: chr(ord("A") + i) for i in range(26)},  # 🅰..🆉
    0x0404: "E", 0x0454: "e",
    0x04D0: "A", 0x04D1: "a",
    0x04D6: "E", 0x04D7: "e",
    0x04E2: "I", 0x04E3: "i",
    0x04E6: "O", 0x04E7: "o",
    0x04EE: "Y", 0x04EF: "y",
    0x0511: "e",
    0x03B3: "y", 0x03C3: "o", 0x03C9: "w", 0x03BC: "u",
    0x0259: "e", 0x0192: "f", 0x0197: "I",
    0x01B5: "Z", 0x01B6: "z",
    0x0180: "b", 0x019A: "l",
    0x0246: "E", 0x0247: "e",
    0x0248: "J", 0x0249: "j",
    0x024C: "R", 0x024D: "r",
    0x024E: "Y", 0x024F: "y",
    0x01C0: "l", 0x2223: "l",
    0x2044: "/", 0x2215: "/",
    0x2236: ":", 0xA789: ":", 0xFF1A: ":",
}

# Strict voice engine/provider/narrator key sets (hardened anti-spoofing)
_ALWAYS_FORBIDDEN_ENGINE_KEYS: frozenset[str] = frozenset({
    "tts_engine",
    "tts_provider",
    "tts_model",
    "tts_voice",
    "tts_voice_id",
    "speech_engine",
    "speech_provider",
    "speech_model",
    "voice_engine",
    "voice_model",
    "voice_generator",
    "voice_cloner",
    "clone_model",
    "voice_api",
    "voice_service",
    "narrator_engine",
    "narration_engine",
    "audio_tts",
    "synth_engine",
    "synthesis_engine",
    "ai_voice_provider",
    "ai_voice_model",
})
_VOICE_PROVIDER_SOURCE_KEYS: frozenset[str] = frozenset({
    "voice_provider",
    "voice_source",
    "narration_source",
    "narrator_source",
    "voice_type",
    "narrator_type",
    "narration_mode",
    "audio_narrator",
})
_HUMAN_PROVENANCE_KEYS: frozenset[str] = frozenset({
    "recorded_by",
    "human_source",
    "voice_actor",
    "voice_talent",
    "narrator",
    "speaker",
    "recorder",
})
_CAPTIONS_ONLY_ALLOWED_PROVIDER_VALS: frozenset[str] = frozenset({
    "",
    "none",
    "n/a",
    "null",
    "false",
    "0",
    "off",
    "disabled",
    "captions_only",
    "captions",
    "subtitles_only",
    "silent",
    "music_only",
})
_CAPTIONS_ONLY_FORBIDDEN_BEAT_KEYS: frozenset[str] = frozenset({
    "voiceover_script",
    "spoken_dialogue",
    "dialogue",
    "dialog",
    "voiceover",
    "voice_over",
    "vo",
    "vox",
    "narration",
    "narration_text",
    "speech",
    "spoken_text",
    "audio_narration",
    "script_vo",
    "has_speech",
    "has_dialogue",
    "spoken",
    "voice_present",
})
_EXTRA_EPILOGUE_BOOL_KEYS: frozenset[str] = frozenset({
    "has_epilogue",
    "includes_epilogue",
    "epilogue_included",
})
_EXTRA_EPILOGUE_COUNT_KEYS: frozenset[str] = frozenset({
    "epilogue_count",
    "epilogues_count",
    "num_epilogues",
})
_EXTRA_BRAND_SEPARATION_RE = re.compile(
    r"\b(?:main[\s\-_]+net|mainnet[\s\-_]*beta|dev[\s\-_]+net|test[\s\-_]+net|sol[\s\-_]*mainnet)\b",
    re.IGNORECASE,
)
_EXTRA_STORE_MARKETPLACE_RE = re.compile(
    r"\b(?:bookshop\.org|waterstones|b\s*&\s*n|rakuten\s+kobo|opensea|magic\s+eden)\b",
    re.IGNORECASE,
)
_EXTRA_KORA_MILEO_SISTER_RE = re.compile(
    r"\b(?:mileo(?:\s+chen)?'s\s+(?:older\s+|younger\s+|little\s+|twin\s+)?(?:sister|sibling)|"
    r"his\s+(?:older\s+|younger\s+|little\s+|twin\s+)?sister|"
    r"su\s+hermana|hermana\s+de\s+mileo(?:\s+chen)?)\b",
    re.IGNORECASE,
)

_FPS_KEYS: tuple[str, ...] = ("fps", "frame_rate", "framerate", "frames_per_second")
_TOTAL_DURATION_KEYS: tuple[str, ...] = (
    "total_duration_sec",
    "total_runtime_sec",
    "duration_sec",
    "runtime_sec",
    "total_duration",
    "total_runtime",
)
_PACK_TIMESTAMP_KEYS: tuple[str, ...] = ("timestamp", "created_at", "updated_at", "generated_at")

GATE_NAMES: tuple[str, ...] = (
    "io_and_strict_json",
    "beat_order_and_runtime",
    "aspect_ratio_consistency",
    "transitions_and_continuity",
    "mandatory_ai_disclosure",
    "zero_ai_voice_provenance",
    "canon_v7_1",
)


# ---------------------------------------------------------------------------
# Profile Specifications, Config, Findings & Errors
# ---------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class StoryboardProfileSpec:
    """Immutable aspect-ratio and runtime budget profile."""

    name: str
    aspect_ratio: str
    aspect_decimal: float
    orientation: str  # "portrait" | "landscape"
    min_runtime_sec: float
    max_runtime_sec: float
    min_beat_sec: float
    max_beat_sec: float
    max_cuts_per_minute: float
    description: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "aspect_decimal": _canon_float(self.aspect_decimal, 4),
            "aspect_ratio": self.aspect_ratio,
            "description": self.description,
            "max_beat_sec": self.max_beat_sec,
            "max_cuts_per_minute": self.max_cuts_per_minute,
            "max_runtime_sec": self.max_runtime_sec,
            "min_beat_sec": self.min_beat_sec,
            "min_runtime_sec": self.min_runtime_sec,
            "name": self.name,
            "orientation": self.orientation,
        }


PROFILES: Mapping[str, StoryboardProfileSpec] = {
    "vertical_reel": StoryboardProfileSpec(
        name="vertical_reel",
        aspect_ratio="9:16",
        aspect_decimal=9.0 / 16.0,
        orientation="portrait",
        min_runtime_sec=15.0,
        max_runtime_sec=90.0,
        min_beat_sec=0.4,
        max_beat_sec=45.0,
        max_cuts_per_minute=60.0,
        description="Fractured Code 9:16 vertical reel (15.0s–90.0s, portrait height > width)",
    ),
    "trailer_cut": StoryboardProfileSpec(
        name="trailer_cut",
        aspect_ratio="16:9",
        aspect_decimal=16.0 / 9.0,
        orientation="landscape",
        min_runtime_sec=30.0,
        max_runtime_sec=180.0,
        min_beat_sec=0.5,
        max_beat_sec=60.0,
        max_cuts_per_minute=48.0,
        description="Fractured Code 16:9 trailer cut (30.0s–180.0s, landscape width > height)",
    ),
}
ASPECT_TO_PROFILE: Mapping[str, str] = {
    "9:16": "vertical_reel",
    "16:9": "trailer_cut",
}


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_strict_finite_number(value: Any) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except OverflowError:
        return False


def _canon_float(value: float, digits: int = 3) -> float:
    rounded = round(float(value), digits)
    return 0.0 if rounded == 0.0 else rounded


def format_timecode(seconds: float) -> str:
    """Format non-negative seconds deterministically as `MM:SS.s` (tenths precision)."""
    tenths = int(round(max(0.0, float(seconds)) * 10.0))
    mins, rem_tenths = divmod(tenths, 600)
    secs = rem_tenths / 10.0
    return f"{mins:02d}:{secs:04.1f}"


def _fold_storyboard_text(text: str) -> str:
    """Fold squared/negative-circled letters, soft hyphens, ZWSP, NFKC/NFD, and Cyrillic/Greek/Latin homoglyphs."""
    if not text:
        return ""
    pre = str(text).translate(_STORYBOARD_EXTRA_CONFUSABLES)
    folded = audio_spec.fold_audio_spec_text(pre)
    return folded.translate(_STORYBOARD_EXTRA_CONFUSABLES)


def _has_control_whitespace(text: str) -> bool:
    """Return True if text contains CR, LF, TAB, NEL, line/paragraph separators, or ASCII control chars."""
    return bool(_CONTROL_WS_RE.search(text))


def _has_storyboard_obfuscation(text: str, *, allow_whitespace_controls: bool = True) -> bool:
    """Detect ZWSP, soft hyphens, BiDi, combining marks, homoglyphs, ratio/slash lookalikes, or control chars."""
    if not text:
        return False
    if not allow_whitespace_controls and _has_control_whitespace(text):
        return True
    if audio_spec._has_adversarial_obfuscation(text):
        return True
    for ch in text:
        if ch in _EXTRA_RATIO_SLASH_CONFUSABLES or ord(ch) in _STORYBOARD_EXTRA_CONFUSABLES:
            return True
    return False


def _parse_timecode_str(raw: Any) -> float | None:
    """Parse strict ASCII `MM:SS(.s)` or `HH:MM:SS(.s)` into finite non-negative seconds."""
    if not isinstance(raw, str):
        return None
    if _has_storyboard_obfuscation(raw, allow_whitespace_controls=False):
        return None
    cleaned = raw.strip()
    if not cleaned or cleaned != raw.strip(" "):
        return None
    m = _TIMECODE_STR_RE.match(cleaned)
    if not m:
        return None
    secs = int(m.group("s"))
    frac_s = m.group("frac")
    frac = float(f"0.{frac_s}") if frac_s else 0.0
    if m.group("h") is not None:
        hours = int(m.group("h"))
        mins = int(m.group("m60"))
        total = hours * 3600.0 + mins * 60.0 + secs + frac
    else:
        mins = int(m.group("m"))
        total = mins * 60.0 + secs + frac
    if not math.isfinite(total) or total < 0.0 or total > MAX_BEAT_DURATION_SEC:
        return None
    return _canon_float(total, 3)


def _parse_timecode_range_str(raw: Any) -> tuple[float, float] | None:
    """Parse strict `MM:SS.s-MM:SS.s` or `MM:SS.s–MM:SS.s` range into `(start_sec, end_sec)`."""
    if not isinstance(raw, str) or _has_storyboard_obfuscation(raw, allow_whitespace_controls=False):
        return None
    cleaned = raw.strip()
    parts = re.split(r"\s*[\-\u2013\u2014]\s*", cleaned)
    if len(parts) != 2:
        return None
    st = _parse_timecode_str(parts[0])
    en = _parse_timecode_str(parts[1])
    if st is None or en is None:
        return None
    return st, en


def _scan_storyboard_text_for_ai_voice(
    raw_text: str,
    *,
    allow_policy_negation: bool,
    strict_voice_field: bool = False,
) -> str | None:
    """Scan raw and storyboard-folded text for AI voice, TTS, voice-cloning, and spoofed providers."""
    if not raw_text or not raw_text.strip():
        return None
    eff_allow_neg = allow_policy_negation and not _has_storyboard_obfuscation(raw_text)
    hit = audio_spec._scan_text_for_ai_voice(
        raw_text,
        allow_policy_negation=eff_allow_neg,
        strict_voice_field=strict_voice_field,
    )
    if hit:
        return hit
    folded = _fold_storyboard_text(raw_text)
    if folded != raw_text:
        return audio_spec._scan_text_for_ai_voice(
            folded,
            allow_policy_negation=eff_allow_neg,
            strict_voice_field=strict_voice_field,
        )
    return None


@dataclasses.dataclass(frozen=True)
class StoryboardPackConfig:
    """Validated configuration for storyboard-pack validation."""

    max_bytes: int = DEFAULT_MAX_BYTES
    max_depth: int = MAX_JSON_NESTING_DEPTH
    strict: bool = False

    def __post_init__(self) -> None:
        if not _is_strict_int(self.max_bytes) or not (1 <= self.max_bytes <= MAX_ALLOWED_BYTES):
            raise StoryboardPackError(
                f"max_bytes must be an integer in [1, {MAX_ALLOWED_BYTES}] (got {self.max_bytes!r}).",
                exit_code=2,
            )
        if not _is_strict_int(self.max_depth) or not (1 <= self.max_depth <= MAX_JSON_NESTING_DEPTH):
            raise StoryboardPackError(
                f"max_depth must be an integer in [1, {MAX_JSON_NESTING_DEPTH}] (got {self.max_depth!r}).",
                exit_code=2,
            )
        if not isinstance(self.strict, bool):
            raise StoryboardPackError(
                f"strict must be a boolean (got {self.strict!r}).",
                exit_code=2,
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_bytes": int(self.max_bytes),
            "max_depth": int(self.max_depth),
            "strict": bool(self.strict),
        }


@dataclasses.dataclass(frozen=True)
class StoryboardFinding:
    """Single fail-closed validation violation or advisory warning."""

    gate: str
    code: str
    location: str
    message: str
    severity: str = "error"  # "error" | "warning"

    def to_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "gate": self.gate,
            "location": self.location,
            "message": self.message,
            "severity": self.severity,
        }


class StoryboardPackError(ValueError):
    """Fail-closed I/O, security, strict-JSON, or CLI configuration error."""

    def __init__(
        self,
        message: str,
        *,
        findings: Sequence[StoryboardFinding] = (),
        exit_code: int = 2,
    ) -> None:
        super().__init__(message)
        self.findings: tuple[StoryboardFinding, ...] = tuple(findings)
        self.exit_code: int = int(exit_code)


# ---------------------------------------------------------------------------
# Strict Finite JSON, Depth/NUL Guard & Canonical SHA-256
# ---------------------------------------------------------------------------

def _reject_non_finite_json(token: str) -> Any:
    raise ValueError(f"Non-finite JSON number constant {token!r} is forbidden")


def _parse_finite_json_float(token: str) -> float:
    val = float(token)
    if not math.isfinite(val):
        raise ValueError(f"Non-finite JSON float literal {token!r} is forbidden")
    return val


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError(f"Duplicate JSON object key {k!r} is forbidden")
        obj[k] = v
    return obj


def _check_depth_nuls_and_finite(
    obj: Any,
    label: str,
    *,
    max_depth: int = MAX_JSON_NESTING_DEPTH,
) -> None:
    """Iteratively enforce container depth <= max_depth, JSON-native types, zero NUL chars, and finite floats."""
    stack: list[tuple[Any, str, int]] = [(obj, "$", 0)]
    nul_paths: list[str] = []
    non_finite_paths: list[str] = []
    invalid_type_paths: list[tuple[str, str]] = []

    while stack:
        cur, cur_path, depth = stack.pop()
        if isinstance(cur, Mapping):
            next_depth = depth + 1
            if next_depth > max_depth:
                raise StoryboardPackError(
                    f"JSON nesting depth {next_depth} exceeds maximum allowed ({max_depth}) at {cur_path} ({label}).",
                    findings=[
                        StoryboardFinding(
                            "io_and_strict_json",
                            "JSON_DEPTH_EXCEEDED",
                            cur_path,
                            f"Nesting depth {next_depth} exceeds cap {max_depth}.",
                        )
                    ],
                    exit_code=2,
                )
            for k in reversed(sorted(cur.keys(), key=lambda x: str(x))):
                if not isinstance(k, str):
                    invalid_type_paths.append((f"{cur_path}.{k!r}", f"non-string key ({type(k).__name__})"))
                    continue
                child = f"{cur_path}.{k}"
                if "\x00" in k:
                    nul_paths.append(child)
                stack.append((cur[k], child, next_depth))
        elif isinstance(cur, (list, tuple)):
            next_depth = depth + 1
            if next_depth > max_depth:
                raise StoryboardPackError(
                    f"JSON nesting depth {next_depth} exceeds maximum allowed ({max_depth}) at {cur_path} ({label}).",
                    findings=[
                        StoryboardFinding(
                            "io_and_strict_json",
                            "JSON_DEPTH_EXCEEDED",
                            cur_path,
                            f"Nesting depth {next_depth} exceeds cap {max_depth}.",
                        )
                    ],
                    exit_code=2,
                )
            for idx in range(len(cur) - 1, -1, -1):
                stack.append((cur[idx], f"{cur_path}[{idx}]", next_depth))
        elif isinstance(cur, str):
            if "\x00" in cur:
                nul_paths.append(cur_path)
        elif cur is None or isinstance(cur, (bool, int)):
            continue
        elif isinstance(cur, float):
            if not math.isfinite(cur):
                non_finite_paths.append(cur_path)
        else:
            invalid_type_paths.append((cur_path, type(cur).__name__))

    if invalid_type_paths:
        desc = ", ".join(f"{p} ({t})" for p, t in invalid_type_paths)
        raise StoryboardPackError(
            f"Unsupported non-JSON value type(s) in {label}: {desc}",
            findings=[
                StoryboardFinding(
                    "io_and_strict_json",
                    "INVALID_JSON_VALUE_TYPE",
                    p,
                    f"Unsupported non-JSON type {t}.",
                )
                for p, t in invalid_type_paths
            ],
            exit_code=2,
        )
    if nul_paths:
        raise StoryboardPackError(
            f"Refusing embedded NUL character (\\u0000) in JSON ({label}): {', '.join(nul_paths)}",
            findings=[
                StoryboardFinding(
                    "io_and_strict_json",
                    "NULL_BYTE_FORBIDDEN",
                    p,
                    "Embedded NUL characters are strictly forbidden.",
                )
                for p in nul_paths
            ],
            exit_code=2,
        )
    if non_finite_paths:
        raise StoryboardPackError(
            f"Non-finite floating-point value(s) forbidden ({label}): {', '.join(non_finite_paths)}",
            findings=[
                StoryboardFinding(
                    "io_and_strict_json",
                    "NON_FINITE_NUMBER",
                    p,
                    "NaN/Infinity is forbidden in strict finite JSON.",
                )
                for p in non_finite_paths
            ],
            exit_code=2,
        )


def parse_json_strict(
    raw_text: str,
    label: str,
    *,
    max_depth: int = MAX_JSON_NESTING_DEPTH,
) -> dict[str, Any]:
    """Parse JSON strictly: no NaN/Inf/overflow, no duplicate keys, depth <= max_depth, no NULs, dict root."""
    try:
        parsed = json.loads(
            raw_text,
            parse_constant=_reject_non_finite_json,
            parse_float=_parse_finite_json_float,
            object_pairs_hook=_reject_duplicate_json_keys,
        )
    except RecursionError as exc:
        raise StoryboardPackError(
            f"JSON nesting depth exceeded ({label}): {exc}",
            findings=[StoryboardFinding("io_and_strict_json", "JSON_DEPTH_EXCEEDED", label, str(exc))],
            exit_code=2,
        ) from exc
    except (json.JSONDecodeError, ValueError) as exc:
        code = (
            "DUPLICATE_JSON_KEY"
            if "Duplicate JSON object key" in str(exc)
            else "INVALID_OR_NON_FINITE_JSON"
        )
        raise StoryboardPackError(
            f"Invalid or non-finite JSON ({label}): {exc}",
            findings=[StoryboardFinding("io_and_strict_json", code, label, str(exc))],
            exit_code=2,
        ) from exc

    if not isinstance(parsed, dict):
        raise StoryboardPackError(
            f"Storyboard pack ({label}) must be a top-level JSON object (got {type(parsed).__name__}).",
            findings=[
                StoryboardFinding(
                    "io_and_strict_json",
                    "NON_OBJECT_TOP_LEVEL_JSON",
                    label,
                    f"Expected top-level JSON object, got {type(parsed).__name__}.",
                )
            ],
            exit_code=2,
        )

    _check_depth_nuls_and_finite(parsed, label, max_depth=max_depth)
    return parsed


def dump_json_strict(payload: Mapping[str, Any]) -> str:
    """Serialize payload deterministically with sort_keys=True and allow_nan=False."""
    bad_paths = preqc._find_non_finite_paths(payload)
    if bad_paths:
        raise StoryboardPackError(
            f"Non-finite floating-point value(s) forbidden in JSON output: {', '.join(bad_paths)}",
            findings=[
                StoryboardFinding("io_and_strict_json", "NON_FINITE_NUMBER", p, "NaN/Infinity forbidden.")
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
        raise StoryboardPackError(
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
        raise StoryboardPackError(
            str(exc),
            findings=[
                StoryboardFinding("io_and_strict_json", v.code, v.location, v.message)
                for v in exc.violations
            ],
            exit_code=2,
        ) from exc


# ---------------------------------------------------------------------------
# Fail-Closed Path, Symlink, FIFO (O_NONBLOCK), Device & Size Hardening
# ---------------------------------------------------------------------------

def _decode_iterative(raw: str, label: str = "path") -> str:
    decoded = raw
    for _ in range(MAX_URL_DECODE_PASSES):
        nxt = unquote(decoded)
        if nxt == decoded:
            return decoded
        decoded = nxt
    if unquote(decoded) != decoded:
        raise StoryboardPackError(
            f"Refusing excessively URL-encoded path for {label}: {raw!r}",
            findings=[
                StoryboardFinding(
                    "io_and_strict_json",
                    "PATH_TRAVERSAL",
                    label,
                    f"Excessive nested URL encoding in {raw!r}.",
                )
            ],
            exit_code=2,
        )
    return decoded


def _reject_unsafe_path_syntax(
    path: Path | str,
    label: str,
    *,
    forbid_trailing_sep: bool = False,
) -> Path:
    """Refuse empty paths, control/NUL chars, URI schemes, trailing slashes, and `..` traversal."""
    try:
        raw = os.fspath(path)
    except TypeError as exc:
        raise StoryboardPackError(
            f"Invalid path type for {label}: {type(path).__name__}",
            findings=[StoryboardFinding("io_and_strict_json", "INVALID_FILE_PATH", label, str(exc))],
            exit_code=2,
        ) from exc
    if not isinstance(raw, str) or not raw.strip():
        raise StoryboardPackError(
            f"Refusing empty path for {label}",
            findings=[StoryboardFinding("io_and_strict_json", "EMPTY_PATH", label, "Path cannot be empty.")],
            exit_code=2,
        )
    decoded = _decode_iterative(raw, label)
    if (
        "\x00" in raw
        or "\x00" in decoded
        or _has_control_whitespace(raw)
        or _has_control_whitespace(decoded)
    ):
        raise StoryboardPackError(
            f"Refusing control/NUL characters in {label}: {raw!r}",
            findings=[StoryboardFinding("io_and_strict_json", "CONTROL_CHAR_PATH", label, f"Unsafe characters in {raw!r}")],
            exit_code=2,
        )
    if _URI_SCHEME_RE.match(raw) or _URI_SCHEME_RE.match(decoded):
        raise StoryboardPackError(
            f"Refusing URI scheme in {label}: {raw!r}",
            findings=[StoryboardFinding("io_and_strict_json", "URI_SCHEME_PATH", label, f"Forbidden URI scheme in {raw!r}")],
            exit_code=2,
        )
    if forbid_trailing_sep and (raw.endswith(("/", "\\")) or decoded.endswith(("/", "\\"))):
        raise StoryboardPackError(
            f"Refusing directory-like trailing separator for file path {label}: {raw!r}",
            findings=[StoryboardFinding("io_and_strict_json", "INVALID_FILE_PATH", label, f"Trailing separator in {raw!r}")],
            exit_code=2,
        )
    raw_segs = re.split(r"[/\\]+", raw)
    dec_segs = re.split(r"[/\\]+", decoded)
    p = Path(raw)
    if ".." in p.parts or ".." in raw_segs or ".." in dec_segs:
        raise StoryboardPackError(
            f"Refusing path traversal ('..') for {label}: {raw!r}",
            findings=[StoryboardFinding("io_and_strict_json", "PATH_TRAVERSAL", label, f"Forbidden '..' segment in {raw!r}")],
            exit_code=2,
        )
    return p


def _validate_dir_chain_nofollow(path: Path, label: str) -> Path:
    """Verify every component of an existing directory is a real non-symlink directory."""
    safe_path = _reject_unsafe_path_syntax(path, label)
    if safe_path.is_symlink():
        raise StoryboardPackError(
            f"Refusing symlink for {label}: {safe_path}",
            findings=[StoryboardFinding("io_and_strict_json", "SYMLINK_REFUSED", label, f"Symlink refused: {safe_path}")],
            exit_code=2,
        )
    try:
        dir_fd = preqc._open_dir_chain_nofollow(safe_path, label, create=False)
    except ValueError as exc:
        raise StoryboardPackError(
            str(exc),
            findings=[StoryboardFinding("io_and_strict_json", "SYMLINK_PARENT_REFUSED", label, str(exc))],
            exit_code=2,
        ) from exc
    except OSError as exc:
        raise StoryboardPackError(
            f"Cannot open directory for {label} ({safe_path}): {exc}",
            findings=[StoryboardFinding("io_and_strict_json", "DIR_OPEN_ERROR", label, str(exc))],
            exit_code=2,
        ) from exc
    if dir_fd is None:
        raise StoryboardPackError(
            f"{label} directory not found: {safe_path}",
            findings=[StoryboardFinding("io_and_strict_json", "DIR_NOT_FOUND", label, f"Directory not found: {safe_path}")],
            exit_code=2,
        )
    try:
        st = os.fstat(dir_fd)
        if not stat.S_ISDIR(st.st_mode):
            raise StoryboardPackError(
                f"{label} is not a directory: {safe_path}",
                findings=[StoryboardFinding("io_and_strict_json", "NOT_A_DIRECTORY", label, str(safe_path))],
                exit_code=2,
            )
    finally:
        os.close(dir_fd)
    return safe_path.resolve(strict=True)


def read_json_pack_safe(
    path: Path,
    *,
    label: str = "pack",
    allowed_root: Path | None = None,
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_depth: int = MAX_JSON_NESTING_DEPTH,
) -> tuple[dict[str, Any], str, int, Path]:
    """Read & strictly parse a storyboard pack JSON via full-chain O_NOFOLLOW + O_NONBLOCK."""
    if not _is_strict_int(max_bytes) or not (1 <= max_bytes <= MAX_ALLOWED_BYTES):
        raise StoryboardPackError(
            f"max_bytes must be an integer in [1, {MAX_ALLOWED_BYTES}] (got {max_bytes!r}).",
            exit_code=2,
        )

    safe_path = _reject_unsafe_path_syntax(path, label, forbid_trailing_sep=True)
    if not safe_path.name or safe_path.name in (".", ".."):
        raise StoryboardPackError(
            f"Refusing invalid file path for {label}: {safe_path}",
            findings=[StoryboardFinding("io_and_strict_json", "INVALID_FILE_PATH", label, str(safe_path))],
            exit_code=2,
        )

    root_resolved: Path | None = None
    target_path = safe_path
    if allowed_root is not None:
        root_resolved = _validate_dir_chain_nofollow(allowed_root, "--root")
        if not safe_path.is_absolute():
            cwd_abs = Path(os.path.abspath(os.fspath(safe_path)))
            target_path = safe_path if cwd_abs.is_relative_to(root_resolved) else (root_resolved / safe_path)
        target_abs = Path(os.path.abspath(os.fspath(target_path)))
        if not target_abs.is_relative_to(root_resolved):
            raise StoryboardPackError(
                f"Refusing out-of-root input path for {label}: {target_path} (allowed root: {root_resolved})",
                findings=[
                    StoryboardFinding(
                        "io_and_strict_json",
                        "PATH_OUT_OF_ROOT",
                        label,
                        f"Input {target_path} escapes allowed root {root_resolved}.",
                    )
                ],
                exit_code=2,
            )

    if target_path.is_symlink():
        raise StoryboardPackError(
            f"Refusing symlink for {label}: {target_path}",
            findings=[StoryboardFinding("io_and_strict_json", "SYMLINK_REFUSED", label, f"Symlink refused: {target_path}")],
            exit_code=2,
        )

    try:
        parent_fd = preqc._open_dir_chain_nofollow(target_path.parent, label, create=False)
    except ValueError as exc:
        raise StoryboardPackError(
            str(exc),
            findings=[StoryboardFinding("io_and_strict_json", "SYMLINK_PARENT_REFUSED", label, str(exc))],
            exit_code=2,
        ) from exc
    if parent_fd is None:
        raise StoryboardPackError(
            f"{label} not found: {target_path}",
            findings=[StoryboardFinding("io_and_strict_json", "FILE_NOT_FOUND", label, f"Not found: {target_path}")],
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
            raise StoryboardPackError(
                f"{label} not found: {target_path}",
                findings=[StoryboardFinding("io_and_strict_json", "FILE_NOT_FOUND", label, f"Not found: {target_path}")],
                exit_code=2,
            ) from exc
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise StoryboardPackError(
                    f"Refusing symlink for {label} (O_NOFOLLOW): {target_path}",
                    findings=[StoryboardFinding("io_and_strict_json", "SYMLINK_REFUSED", label, str(target_path))],
                    exit_code=2,
                ) from exc
            raise StoryboardPackError(
                f"Cannot open {label} ({target_path}): {exc}",
                findings=[StoryboardFinding("io_and_strict_json", "FILE_OPEN_ERROR", label, str(exc))],
                exit_code=2,
            ) from exc

        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise StoryboardPackError(
                f"Refusing non-regular file (FIFO/device/socket/dir) for {label}: {target_path}",
                findings=[
                    StoryboardFinding("io_and_strict_json", "NON_REGULAR_FILE", label, f"Non-regular file refused: {target_path}")
                ],
                exit_code=2,
            )
        if st.st_size > max_bytes:
            raise StoryboardPackError(
                f"{label} exceeds maximum allowed size ({max_bytes} bytes; actual {st.st_size} bytes): {target_path}",
                findings=[
                    StoryboardFinding("io_and_strict_json", "FILE_TOO_LARGE", label, f"Size {st.st_size} exceeds cap {max_bytes}.")
                ],
                exit_code=2,
            )

        resolved = target_path.resolve(strict=True)
        if root_resolved is not None and not resolved.is_relative_to(root_resolved):
            raise StoryboardPackError(
                f"Refusing out-of-root input path for {label}: {target_path} (allowed root: {root_resolved})",
                findings=[
                    StoryboardFinding(
                        "io_and_strict_json",
                        "PATH_OUT_OF_ROOT",
                        label,
                        f"Input {target_path} escapes allowed root {root_resolved}.",
                    )
                ],
                exit_code=2,
            )

        st_resolved = os.stat(resolved)
        if (st.st_dev, st.st_ino) != (st_resolved.st_dev, st_resolved.st_ino):
            raise StoryboardPackError(
                f"Concurrent path modification detected while reading {label}: {target_path}",
                findings=[StoryboardFinding("io_and_strict_json", "FILE_RACE_DETECTED", label, str(target_path))],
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
                raise StoryboardPackError(
                    f"{label} exceeds maximum allowed size ({max_bytes} bytes) while reading: {target_path}",
                    findings=[StoryboardFinding("io_and_strict_json", "FILE_TOO_LARGE", label, f"Exceeded cap {max_bytes}.")],
                    exit_code=2,
                )
            hasher.update(chunk)
            raw_chunks.append(chunk)

        raw_bytes = b"".join(raw_chunks)
        if b"\x00" in raw_bytes:
            raise StoryboardPackError(
                f"Refusing NUL byte (\\x00) in {label}: {target_path}",
                findings=[StoryboardFinding("io_and_strict_json", "NULL_BYTE_FORBIDDEN", label, "NUL bytes are forbidden.")],
                exit_code=2,
            )

        decode_payload = raw_bytes[3:] if raw_bytes.startswith(b"\xef\xbb\xbf") else raw_bytes
        try:
            decoded = decode_payload.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise StoryboardPackError(
                f"Invalid UTF-8 text in {label} ({target_path}): {exc}",
                findings=[StoryboardFinding("io_and_strict_json", "INVALID_UTF8", label, str(exc))],
                exit_code=2,
            ) from exc

        parsed = parse_json_strict(decoded, target_path.name, max_depth=max_depth)
        return parsed, hasher.hexdigest(), total_read, resolved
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
    """Reject traversal, NULs, symlinks (leaf & ancestors), FIFOs, non-regular files, and root escapes."""
    safe_dest = _reject_unsafe_path_syntax(dest, label, forbid_trailing_sep=True)
    root_resolved: Path | None = None
    if output_root is not None:
        root_resolved = _validate_dir_chain_nofollow(output_root, "--output-root")
        dest_abs = Path(os.path.abspath(os.fspath(safe_dest)))
        if not dest_abs.is_relative_to(root_resolved):
            raise StoryboardPackError(
                f"Refusing out-of-root output path for {label}: {safe_dest} (allowed root: {root_resolved})",
                findings=[
                    StoryboardFinding(
                        "io_and_strict_json",
                        "OUTPUT_OUT_OF_ROOT",
                        label,
                        f"Output {safe_dest} escapes allowed output root {root_resolved}.",
                    )
                ],
                exit_code=2,
            )
    try:
        preqc._validate_output_path_nofollow(safe_dest, label)
    except ValueError as exc:
        raise StoryboardPackError(
            str(exc),
            findings=[StoryboardFinding("io_and_strict_json", "OUTPUT_SYMLINK_OR_INVALID", label, str(exc))],
            exit_code=2,
        ) from exc

    if root_resolved is not None:
        abs_dest = Path(os.path.realpath(os.fspath(safe_dest)))
        if not abs_dest.is_relative_to(root_resolved):
            raise StoryboardPackError(
                f"Refusing out-of-root output path for {label}: {safe_dest} (allowed root: {root_resolved})",
                findings=[
                    StoryboardFinding(
                        "io_and_strict_json",
                        "OUTPUT_OUT_OF_ROOT",
                        label,
                        f"Output {safe_dest} escapes allowed output root {root_resolved}.",
                    )
                ],
                exit_code=2,
            )
    return safe_dest


# ---------------------------------------------------------------------------
# Recursive Tree Traversal Helpers
# ---------------------------------------------------------------------------

def _iter_kv(obj: Any, path: str = "$") -> Iterator[tuple[str, str, Any]]:
    """Yield `(json_path, key_name, value)` for every mapping entry in deterministic key order."""
    if isinstance(obj, Mapping):
        for k in sorted(obj.keys(), key=lambda x: str(x)):
            v = obj[k]
            child = f"{path}.{k}"
            yield child, str(k), v
            yield from _iter_kv(v, child)
    elif isinstance(obj, Sequence) and not isinstance(obj, (str, bytes, bytearray)):
        for idx, item in enumerate(obj):
            yield from _iter_kv(item, f"{path}[{idx}]")


def _iter_strings(obj: Any, path: str = "$") -> Iterator[tuple[str, str]]:
    """Yield `(json_path, string_value)` for every string in deterministic order."""
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, Mapping):
        for k in sorted(obj.keys(), key=lambda x: str(x)):
            yield from _iter_strings(obj[k], f"{path}.{k}")
    elif isinstance(obj, Sequence) and not isinstance(obj, (str, bytes, bytearray)):
        for idx, item in enumerate(obj):
            yield from _iter_strings(item, f"{path}[{idx}]")


# ---------------------------------------------------------------------------
# Gate 2 & 3 Helpers: Profile, Aspect Ratio & Pixel Dimensions
# ---------------------------------------------------------------------------

def _extract_dimensions(
    container: Mapping[str, Any],
    base_loc: str,
    findings: list[StoryboardFinding],
    *,
    is_beat: bool,
    spec: StoryboardProfileSpec | None = None,
) -> dict[str, int] | None:
    """Validate optional width/height (top-level or nested dimensions/resolution)."""
    hits: list[tuple[str, Any, Any]] = []
    has_w = "width" in container
    has_h = "height" in container
    if has_w or has_h:
        if has_w != has_h:
            findings.append(
                StoryboardFinding(
                    gate="aspect_ratio_consistency",
                    code="INCOMPLETE_BEAT_DIMENSIONS" if is_beat else "INCOMPLETE_DIMENSIONS",
                    location=base_loc,
                    message="Both 'width' and 'height' must be specified together.",
                )
            )
        else:
            hits.append((base_loc, container["width"], container["height"]))

    for sub_k in ("dimensions", "resolution"):
        if sub_k in container:
            sub_val = container[sub_k]
            sub_loc = f"{base_loc}.{sub_k}"
            if not isinstance(sub_val, Mapping):
                findings.append(
                    StoryboardFinding(
                        gate="aspect_ratio_consistency",
                        code="INVALID_DIMENSIONS",
                        location=sub_loc,
                        message=f"Expected JSON object with 'width' and 'height' for {sub_k!r} (got {sub_val!r}).",
                    )
                )
                continue
            if "width" not in sub_val or "height" not in sub_val:
                findings.append(
                    StoryboardFinding(
                        gate="aspect_ratio_consistency",
                        code="INCOMPLETE_BEAT_DIMENSIONS" if is_beat else "INCOMPLETE_DIMENSIONS",
                        location=sub_loc,
                        message=f"{sub_k!r} must include both 'width' and 'height'.",
                    )
                )
                continue
            hits.append((sub_loc, sub_val["width"], sub_val["height"]))

    if not hits:
        return None

    validated_pairs: list[tuple[str, int, int]] = []
    for loc, raw_w, raw_h in hits:
        ok = True
        if not _is_strict_int(raw_w) or not (MIN_PIXEL_DIM <= raw_w <= MAX_PIXEL_DIM):
            findings.append(
                StoryboardFinding(
                    gate="aspect_ratio_consistency",
                    code="INVALID_DIMENSIONS",
                    location=f"{loc}.width",
                    message=(
                        f"width must be a strict integer in [{MIN_PIXEL_DIM}, {MAX_PIXEL_DIM}] "
                        f"(got {raw_w!r})."
                    ),
                )
            )
            ok = False
        if not _is_strict_int(raw_h) or not (MIN_PIXEL_DIM <= raw_h <= MAX_PIXEL_DIM):
            findings.append(
                StoryboardFinding(
                    gate="aspect_ratio_consistency",
                    code="INVALID_DIMENSIONS",
                    location=f"{loc}.height",
                    message=(
                        f"height must be a strict integer in [{MIN_PIXEL_DIM}, {MAX_PIXEL_DIM}] "
                        f"(got {raw_h!r})."
                    ),
                )
            )
            ok = False
        if ok:
            validated_pairs.append((loc, int(raw_w), int(raw_h)))

    if not validated_pairs:
        return None
    unique_wh = {(w, h) for _, w, h in validated_pairs}
    if len(unique_wh) > 1:
        findings.append(
            StoryboardFinding(
                gate="aspect_ratio_consistency",
                code="CONFLICTING_DIMENSIONS",
                location=base_loc,
                message=f"Conflicting width/height declarations: {sorted(unique_wh)}.",
            )
        )
    if spec is not None:
        for loc, w_chk, h_chk in validated_pairs:
            _check_dimensions_against_profile({"width": w_chk, "height": h_chk}, spec, loc, findings, is_beat=is_beat)
    _, w, h = validated_pairs[0]
    return {"height": h, "width": w}


def _validate_extra_aspect_fields(
    container: Mapping[str, Any],
    base_loc: str,
    spec: StoryboardProfileSpec | None,
    findings: list[StoryboardFinding],
    *,
    is_beat: bool,
) -> None:
    """Validate optional aspect_decimal / pixel_aspect_ratio / sar fields against strict numeric/ratio rules."""
    for dec_k in ("aspect_decimal", "aspect_ratio_decimal"):
        if dec_k in container:
            raw_dec = container[dec_k]
            loc = f"{base_loc}.{dec_k}"
            if not _is_strict_finite_number(raw_dec) or float(raw_dec) <= 0.0:
                findings.append(
                    StoryboardFinding(
                        gate="aspect_ratio_consistency",
                        code="INVALID_ASPECT_RATIO",
                        location=loc,
                        message=f"{dec_k} must be a finite positive number (got {raw_dec!r}).",
                    )
                )
            elif spec is not None:
                rel_err = abs(float(raw_dec) - spec.aspect_decimal) / spec.aspect_decimal
                if rel_err > ASPECT_RATIO_TOLERANCE:
                    findings.append(
                        StoryboardFinding(
                            gate="aspect_ratio_consistency",
                            code="BEAT_ASPECT_RATIO_MISMATCH" if is_beat else "ASPECT_RATIO_MISMATCH",
                            location=loc,
                            message=(
                                f"{dec_k} {float(raw_dec):.4f} conflicts with declared {spec.aspect_ratio} "
                                f"(expected {spec.aspect_decimal:.4f} ± {ASPECT_RATIO_TOLERANCE * 100:.1f}%)."
                            ),
                        )
                    )

    for sar_k in ("pixel_aspect_ratio", "sar"):
        if sar_k in container:
            raw_sar = container[sar_k]
            loc = f"{base_loc}.{sar_k}"
            sar_val: float | None = None
            if _is_strict_finite_number(raw_sar):
                sar_val = float(raw_sar)
            elif isinstance(raw_sar, str) and not _has_storyboard_obfuscation(raw_sar, allow_whitespace_controls=False):
                m_sar = _SAR_RATIO_RE.match(raw_sar.strip())
                if m_sar:
                    a_v = float(m_sar.group("a"))
                    b_v = float(m_sar.group("b"))
                    if math.isfinite(a_v) and math.isfinite(b_v) and a_v > 0.0 and b_v > 0.0:
                        sar_val = a_v / b_v
            if sar_val is None or not math.isfinite(sar_val) or sar_val <= 0.0 or abs(sar_val - 1.0) > SAR_TOLERANCE:
                findings.append(
                    StoryboardFinding(
                        gate="aspect_ratio_consistency",
                        code="INVALID_PIXEL_ASPECT_RATIO",
                        location=loc,
                        message=f"{sar_k} must be square pixels '1:1' or 1.0 (got {raw_sar!r}).",
                    )
                )


def _extract_fps_from_container(
    container: Mapping[str, Any],
    base_loc: str,
    findings: list[StoryboardFinding],
    *,
    is_beat: bool,
) -> float | None:
    """Validate optional FPS keys in a container; reject bool/None/NaN/Inf/<=0/out-of-range/conflicts."""
    vals: list[tuple[str, float]] = []
    for fk in _FPS_KEYS:
        if fk not in container:
            continue
        raw_fps = container[fk]
        floc = f"{base_loc}.{fk}"
        if not _is_strict_finite_number(raw_fps) or not (MIN_FPS <= float(raw_fps) <= MAX_FPS):
            findings.append(
                StoryboardFinding(
                    gate="beat_order_and_runtime",
                    code="INVALID_BEAT_FPS" if is_beat else "INVALID_FPS",
                    location=floc,
                    message=(
                        f"{fk} must be a finite number in [{MIN_FPS}, {MAX_FPS}] "
                        f"(rejecting bool/None/NaN/Inf/<=0; got {raw_fps!r})."
                    ),
                )
            )
            continue
        vals.append((floc, _canon_float(float(raw_fps), 3)))

    if not vals:
        return None
    ref_loc, ref_fps = vals[0]
    for other_loc, other_fps in vals[1:]:
        if abs(other_fps - ref_fps) > FPS_UNIFORMITY_TOLERANCE:
            findings.append(
                StoryboardFinding(
                    gate="beat_order_and_runtime",
                    code="CONFLICTING_FPS",
                    location=other_loc,
                    message=f"Conflicting FPS declarations: {ref_loc}={ref_fps} vs {other_loc}={other_fps}.",
                )
            )
    return ref_fps


def _check_dimensions_against_profile(
    dims: Mapping[str, int],
    spec: StoryboardProfileSpec,
    location: str,
    findings: list[StoryboardFinding],
    *,
    is_beat: bool,
) -> None:
    """Enforce orientation (portrait vs landscape) and relative ratio tolerance."""
    w = dims["width"]
    h = dims["height"]
    if spec.orientation == "portrait" and not (h > w):
        findings.append(
            StoryboardFinding(
                gate="aspect_ratio_consistency",
                code="BEAT_ORIENTATION_MISMATCH" if is_beat else "ORIENTATION_MISMATCH",
                location=location,
                message=(
                    f"Dimensions {w}x{h} are not portrait (height > width required for {spec.aspect_ratio} "
                    f"{spec.name})."
                ),
            )
        )
        return
    if spec.orientation == "landscape" and not (w > h):
        findings.append(
            StoryboardFinding(
                gate="aspect_ratio_consistency",
                code="BEAT_ORIENTATION_MISMATCH" if is_beat else "ORIENTATION_MISMATCH",
                location=location,
                message=(
                    f"Dimensions {w}x{h} are not landscape (width > height required for {spec.aspect_ratio} "
                    f"{spec.name})."
                ),
            )
        )
        return

    actual_ratio = float(w) / float(h)
    rel_err = abs(actual_ratio - spec.aspect_decimal) / spec.aspect_decimal
    if rel_err > ASPECT_RATIO_TOLERANCE:
        findings.append(
            StoryboardFinding(
                gate="aspect_ratio_consistency",
                code="BEAT_DIMENSIONS_RATIO_MISMATCH" if is_beat else "DIMENSIONS_RATIO_MISMATCH",
                location=location,
                message=(
                    f"Dimensions {w}x{h} (ratio {actual_ratio:.4f}) do not match declared "
                    f"{spec.aspect_ratio} (expected {spec.aspect_decimal:.4f} ± {ASPECT_RATIO_TOLERANCE * 100:.1f}%)."
                ),
            )
        )


def _resolve_profile_and_aspect(
    pack: Mapping[str, Any],
    profile_override: str | None,
    findings: list[StoryboardFinding],
) -> tuple[StoryboardProfileSpec | None, str | None]:
    """Resolve and cross-validate pack `aspect_ratio`, pack `profile`, and `--profile` override."""
    override_spec: StoryboardProfileSpec | None = None
    if profile_override is not None:
        if not isinstance(profile_override, str) or _has_storyboard_obfuscation(
            profile_override, allow_whitespace_controls=False
        ):
            raise StoryboardPackError(
                f"Invalid --profile value: {profile_override!r}; expected one of: {', '.join(sorted(PROFILES))}.",
                exit_code=2,
            )
        ov_norm = profile_override.strip().lower()
        if ov_norm not in PROFILES:
            raise StoryboardPackError(
                f"Invalid --profile value: {profile_override!r}; expected one of: {', '.join(sorted(PROFILES))}.",
                exit_code=2,
            )
        override_spec = PROFILES[ov_norm]

    # 1. Pack-declared `aspect_ratio` (required; ONLY "9:16" or "16:9")
    declared_aspect: str | None = None
    if "aspect_ratio" not in pack:
        findings.append(
            StoryboardFinding(
                gate="aspect_ratio_consistency",
                code="MISSING_ASPECT_RATIO",
                location="$.aspect_ratio",
                message="Pack must declare 'aspect_ratio' ('9:16' for vertical_reel or '16:9' for trailer_cut).",
            )
        )
    else:
        raw_ar = pack["aspect_ratio"]
        if not isinstance(raw_ar, str) or not raw_ar.strip():
            findings.append(
                StoryboardFinding(
                    gate="aspect_ratio_consistency",
                    code="DISALLOWED_ASPECT_RATIO",
                    location="$.aspect_ratio",
                    message=f"aspect_ratio must be '9:16' or '16:9' (got {raw_ar!r}).",
                )
            )
        elif _has_storyboard_obfuscation(raw_ar, allow_whitespace_controls=False):
            findings.append(
                StoryboardFinding(
                    gate="aspect_ratio_consistency",
                    code="SPOOFED_ASPECT_RATIO",
                    location="$.aspect_ratio",
                    message=f"aspect_ratio contains forbidden obfuscated/control characters: {raw_ar!r}.",
                )
            )
        else:
            ar_clean = raw_ar.strip()
            if ar_clean not in ALLOWED_ASPECT_RATIOS:
                findings.append(
                    StoryboardFinding(
                        gate="aspect_ratio_consistency",
                        code="DISALLOWED_ASPECT_RATIO",
                        location="$.aspect_ratio",
                        message=(
                            f"Disallowed aspect_ratio {raw_ar!r}; allowed values ONLY: '9:16' or '16:9'."
                        ),
                    )
                )
            else:
                declared_aspect = ar_clean

    # 2. Optional pack-declared `profile`
    pack_profile_spec: StoryboardProfileSpec | None = None
    if "profile" in pack:
        raw_prof = pack["profile"]
        if not isinstance(raw_prof, str) or not raw_prof.strip():
            findings.append(
                StoryboardFinding(
                    gate="aspect_ratio_consistency",
                    code="INVALID_PROFILE",
                    location="$.profile",
                    message=f"profile must be one of {sorted(PROFILES)} (got {raw_prof!r}).",
                )
            )
        elif _has_storyboard_obfuscation(raw_prof, allow_whitespace_controls=False):
            findings.append(
                StoryboardFinding(
                    gate="aspect_ratio_consistency",
                    code="SPOOFED_PROFILE",
                    location="$.profile",
                    message=f"profile contains forbidden obfuscated/control characters: {raw_prof!r}.",
                )
            )
        else:
            p_norm = raw_prof.strip().lower()
            if p_norm not in PROFILES:
                findings.append(
                    StoryboardFinding(
                        gate="aspect_ratio_consistency",
                        code="INVALID_PROFILE",
                        location="$.profile",
                        message=f"Unsupported profile {raw_prof!r}; expected one of: {', '.join(sorted(PROFILES))}.",
                    )
                )
            else:
                pack_profile_spec = PROFILES[p_norm]

    # 3. Cross-check profile vs aspect_ratio consistency
    effective_spec: StoryboardProfileSpec | None = override_spec or pack_profile_spec
    if effective_spec is None and declared_aspect is not None:
        effective_spec = PROFILES[ASPECT_TO_PROFILE[declared_aspect]]

    if override_spec is not None and pack_profile_spec is not None and override_spec.name != pack_profile_spec.name:
        findings.append(
            StoryboardFinding(
                gate="aspect_ratio_consistency",
                code="PROFILE_CONFLICT",
                location="$.profile",
                message=(
                    f"CLI --profile '{override_spec.name}' conflicts with pack profile '{pack_profile_spec.name}'."
                ),
            )
        )

    if effective_spec is not None and declared_aspect is not None and declared_aspect != effective_spec.aspect_ratio:
        findings.append(
            StoryboardFinding(
                gate="aspect_ratio_consistency",
                code="PROFILE_ASPECT_MISMATCH",
                location="$.aspect_ratio",
                message=(
                    f"aspect_ratio '{declared_aspect}' conflicts with profile '{effective_spec.name}' "
                    f"(requires '{effective_spec.aspect_ratio}')."
                ),
            )
        )

    # 4. Pack-level & metadata/tech_specs aspect_ratio, pixel dimensions, decimal ratio, and SAR
    pack_dims_list: list[tuple[str, dict[str, int]]] = []
    top_dims = _extract_dimensions(pack, "$", findings, is_beat=False, spec=effective_spec)
    if top_dims is not None:
        pack_dims_list.append(("$", top_dims))
    _validate_extra_aspect_fields(pack, "$", effective_spec, findings, is_beat=False)

    effective_aspect = declared_aspect or (effective_spec.aspect_ratio if effective_spec is not None else None)
    for sub_k in ("metadata", "tech_specs"):
        sub_obj = pack.get(sub_k)
        if not isinstance(sub_obj, Mapping):
            continue
        sub_loc = f"$.{sub_k}"
        if "aspect_ratio" in sub_obj:
            raw_sar_ar = sub_obj["aspect_ratio"]
            if not isinstance(raw_sar_ar, str) or not raw_sar_ar.strip():
                findings.append(
                    StoryboardFinding(
                        gate="aspect_ratio_consistency",
                        code="DISALLOWED_ASPECT_RATIO",
                        location=f"{sub_loc}.aspect_ratio",
                        message=f"{sub_k}.aspect_ratio must be '9:16' or '16:9' (got {raw_sar_ar!r}).",
                    )
                )
            elif _has_storyboard_obfuscation(raw_sar_ar, allow_whitespace_controls=False):
                findings.append(
                    StoryboardFinding(
                        gate="aspect_ratio_consistency",
                        code="SPOOFED_ASPECT_RATIO",
                        location=f"{sub_loc}.aspect_ratio",
                        message=f"{sub_k}.aspect_ratio contains forbidden obfuscated/control characters: {raw_sar_ar!r}.",
                    )
                )
            else:
                ar_sub = raw_sar_ar.strip()
                if ar_sub not in ALLOWED_ASPECT_RATIOS:
                    findings.append(
                        StoryboardFinding(
                            gate="aspect_ratio_consistency",
                            code="DISALLOWED_ASPECT_RATIO",
                            location=f"{sub_loc}.aspect_ratio",
                            message=f"Disallowed {sub_k}.aspect_ratio {raw_sar_ar!r}; allowed ONLY: '9:16' or '16:9'.",
                        )
                    )
                elif effective_aspect is not None and ar_sub != effective_aspect:
                    findings.append(
                        StoryboardFinding(
                            gate="aspect_ratio_consistency",
                            code="ASPECT_RATIO_MISMATCH",
                            location=f"{sub_loc}.aspect_ratio",
                            message=f"{sub_k}.aspect_ratio '{ar_sub}' conflicts with pack aspect_ratio '{effective_aspect}'.",
                        )
                    )
        sub_dims = _extract_dimensions(sub_obj, sub_loc, findings, is_beat=False, spec=effective_spec)
        if sub_dims is not None:
            pack_dims_list.append((sub_loc, sub_dims))
        _validate_extra_aspect_fields(sub_obj, sub_loc, effective_spec, findings, is_beat=False)

    if len(pack_dims_list) > 1:
        uniq_pack_dims = {(d["width"], d["height"]) for _, d in pack_dims_list}
        if len(uniq_pack_dims) > 1:
            findings.append(
                StoryboardFinding(
                    gate="aspect_ratio_consistency",
                    code="CONFLICTING_DIMENSIONS",
                    location="$",
                    message=f"Conflicting width/height declarations across pack/metadata/tech_specs: {sorted(uniq_pack_dims)}.",
                )
            )

    return effective_spec, effective_aspect


# ---------------------------------------------------------------------------
# Gates 2, 3 & 4: Beats Ordering, Runtime, Aspect Ratio, Transitions & Continuity
# ---------------------------------------------------------------------------

def _normalize_continuity_cue(
    raw_cue: Any,
    location: str,
    findings: list[StoryboardFinding],
) -> str:
    """Validate and canonically serialize a beat's continuity_cue (string or anchor dict)."""
    if raw_cue is None:
        findings.append(
            StoryboardFinding(
                gate="transitions_and_continuity",
                code="MISSING_CONTINUITY_CUE",
                location=location,
                message="Every beat must declare a non-empty 'continuity_cue' (lighting/wardrobe/camera/location anchor).",
            )
        )
        return ""
    if isinstance(raw_cue, str):
        cleaned = raw_cue.strip()
        if not cleaned:
            findings.append(
                StoryboardFinding(
                    gate="transitions_and_continuity",
                    code="MISSING_CONTINUITY_CUE",
                    location=location,
                    message="continuity_cue cannot be empty whitespace.",
                )
            )
            return ""
        return cleaned
    if isinstance(raw_cue, Mapping):
        if not raw_cue:
            findings.append(
                StoryboardFinding(
                    gate="transitions_and_continuity",
                    code="MISSING_CONTINUITY_CUE",
                    location=location,
                    message="continuity_cue object cannot be empty.",
                )
            )
            return ""
        parts: list[str] = []
        for k in sorted(raw_cue.keys(), key=lambda x: str(x)):
            v = raw_cue[k]
            if isinstance(v, str) and v.strip():
                parts.append(f"{k}: {v.strip()}")
            elif (
                isinstance(v, Sequence)
                and not isinstance(v, (str, bytes, bytearray))
                and v
                and all(isinstance(item, str) and item.strip() for item in v)
            ):
                parts.append(f"{k}: {', '.join(item.strip() for item in v)}")
            else:
                findings.append(
                    StoryboardFinding(
                        gate="transitions_and_continuity",
                        code="INVALID_CONTINUITY_CUE",
                        location=f"{location}.{k}",
                        message=f"continuity_cue.{k} must be a non-empty string or list of non-empty strings.",
                    )
                )
        if not parts:
            findings.append(
                StoryboardFinding(
                    gate="transitions_and_continuity",
                    code="MISSING_CONTINUITY_CUE",
                    location=location,
                    message="continuity_cue object must contain at least one non-empty anchor.",
                )
            )
            return ""
        return "; ".join(parts)

    findings.append(
        StoryboardFinding(
            gate="transitions_and_continuity",
            code="INVALID_CONTINUITY_CUE",
            location=location,
            message=f"continuity_cue must be a non-empty string or object (got {type(raw_cue).__name__}).",
        )
    )
    return ""


def _validate_beats_and_runtime(
    pack: Mapping[str, Any],
    spec: StoryboardProfileSpec | None,
    effective_aspect: str | None,
    findings: list[StoryboardFinding],
) -> tuple[list[dict[str, Any]], float, float | None, dict[str, Any]]:
    """Validate beats list, ordering, timing/FPS, runtime budget, aspect, transitions & pacing."""
    # Pack-level & metadata/tech_specs FPS extraction & uniformity
    pack_fps_hits: list[tuple[str, float]] = []
    top_fps = _extract_fps_from_container(pack, "$", findings, is_beat=False)
    if top_fps is not None:
        pack_fps_hits.append(("$", top_fps))
    for sub_k in ("metadata", "tech_specs"):
        sub_v = pack.get(sub_k)
        if isinstance(sub_v, Mapping):
            sub_fps = _extract_fps_from_container(sub_v, f"$.{sub_k}", findings, is_beat=False)
            if sub_fps is not None:
                pack_fps_hits.append((f"$.{sub_k}", sub_fps))

    expected_fps: float | None = None
    if pack_fps_hits:
        ref_fps_loc, expected_fps = pack_fps_hits[0]
        for other_loc, other_fps in pack_fps_hits[1:]:
            if abs(other_fps - expected_fps) > FPS_UNIFORMITY_TOLERANCE:
                findings.append(
                    StoryboardFinding(
                        gate="beat_order_and_runtime",
                        code="CONFLICTING_FPS",
                        location=other_loc,
                        message=f"Conflicting FPS between {ref_fps_loc} ({expected_fps}) and {other_loc} ({other_fps}).",
                    )
                )

    # Validate optional pack-level / metadata timestamp fields (reject bool/None/numeric/malformed)
    for ts_loc, ts_container in (
        [("$", pack)]
        + ([("$.metadata", pack["metadata"])] if isinstance(pack.get("metadata"), Mapping) else [])
    ):
        for tk in _PACK_TIMESTAMP_KEYS:
            if tk not in ts_container:
                continue
            raw_ts = ts_container[tk]
            t_path = f"{ts_loc}.{tk}"
            if not isinstance(raw_ts, str) or _has_storyboard_obfuscation(raw_ts, allow_whitespace_controls=False):
                findings.append(
                    StoryboardFinding(
                        gate="beat_order_and_runtime",
                        code="INVALID_TIMESTAMP",
                        location=t_path,
                        message=f"{tk} must be a clean UTC ISO-8601 timestamp string (got {raw_ts!r}).",
                    )
                )
                continue
            try:
                _parse_utc_iso_timestamp(raw_ts)
            except StoryboardPackError:
                findings.append(
                    StoryboardFinding(
                        gate="beat_order_and_runtime",
                        code="INVALID_TIMESTAMP",
                        location=t_path,
                        message=f"{tk} must be a valid UTC ISO-8601 timestamp ending in 'Z' or '+00:00' (got {raw_ts!r}).",
                    )
                )

    if "beats" not in pack:
        findings.append(
            StoryboardFinding(
                gate="beat_order_and_runtime",
                code="MISSING_BEATS",
                location="$.beats",
                message="Storyboard pack must include a non-empty 'beats' list.",
            )
        )
        return [], 0.0, None, {"avg_shot_length_sec": 0.0, "cuts_per_minute": 0.0, "fps": expected_fps}

    raw_beats = pack["beats"]
    if not isinstance(raw_beats, Sequence) or isinstance(raw_beats, (str, bytes, bytearray)):
        findings.append(
            StoryboardFinding(
                gate="beat_order_and_runtime",
                code="INVALID_BEATS_TYPE",
                location="$.beats",
                message=f"'beats' must be a JSON array (got {type(raw_beats).__name__}).",
            )
        )
        return [], 0.0, None, {"avg_shot_length_sec": 0.0, "cuts_per_minute": 0.0, "fps": expected_fps}

    if len(raw_beats) == 0:
        findings.append(
            StoryboardFinding(
                gate="beat_order_and_runtime",
                code="EMPTY_BEATS",
                location="$.beats",
                message="'beats' array cannot be empty.",
            )
        )
        return [], 0.0, None, {"avg_shot_length_sec": 0.0, "cuts_per_minute": 0.0, "fps": expected_fps}

    total_beats = len(raw_beats)
    if total_beats > MAX_BEATS:
        findings.append(
            StoryboardFinding(
                gate="beat_order_and_runtime",
                code="EXCESSIVE_BEAT_COUNT",
                location="$.beats",
                message=f"Beat count {total_beats} exceeds maximum allowed ({MAX_BEATS}).",
            )
        )

    seen_shot_ids: dict[str, int] = {}
    seen_beat_indices: set[int] = set()
    seen_tc_ranges: set[tuple[float, float]] = set()
    seen_beat_timestamps: set[float] = set()
    canonical_beats: list[dict[str, Any]] = []
    cum_sec = 0.0
    prev_explicit_start: float | None = None
    prev_explicit_end: float | None = None
    prev_str_tc_start: float | None = None
    prev_str_tc_end: float | None = None
    prev_beat_ts: float | None = None
    prev_transition_out: str | None = None
    prev_duration_sec: float | None = None
    consecutive_whiplash = 0
    consecutive_rapid = 0
    beat_fps_ref: float | None = expected_fps

    # Pre-collect shot_id by position for next_shot_id reference verification
    pos_shot_ids: list[str | None] = []
    for item in raw_beats:
        if isinstance(item, Mapping) and isinstance(item.get("shot_id"), str) and item["shot_id"].strip():
            pos_shot_ids.append(_fold_storyboard_text(item["shot_id"]).strip().upper())
        else:
            pos_shot_ids.append(None)

    for idx, beat in enumerate(raw_beats):
        loc = f"$.beats[{idx}]"
        expected_index = idx + 1
        is_final = idx == (total_beats - 1)

        if not isinstance(beat, Mapping):
            findings.append(
                StoryboardFinding(
                    gate="beat_order_and_runtime",
                    code="INVALID_BEAT_ENTRY",
                    location=loc,
                    message=f"Beat entry must be a JSON object (got {type(beat).__name__}).",
                )
            )
            continue

        # 1. Strictly monotonic sequential beat_index (1..N)
        beat_idx_val: int | None = None
        if "beat_index" not in beat:
            findings.append(
                StoryboardFinding(
                    gate="beat_order_and_runtime",
                    code="MISSING_BEAT_INDEX",
                    location=f"{loc}.beat_index",
                    message=f"Beat at position {expected_index} is missing required integer 'beat_index'.",
                )
            )
        else:
            raw_bi = beat["beat_index"]
            if not _is_strict_int(raw_bi) or raw_bi < 1:
                findings.append(
                    StoryboardFinding(
                        gate="beat_order_and_runtime",
                        code="INVALID_BEAT_INDEX",
                        location=f"{loc}.beat_index",
                        message=(
                            f"beat_index must be a positive strict integer >= 1 (rejecting bool/float/str/None; "
                            f"got {raw_bi!r})."
                        ),
                    )
                )
            else:
                beat_idx_val = int(raw_bi)
                if beat_idx_val > total_beats:
                    findings.append(
                        StoryboardFinding(
                            gate="beat_order_and_runtime",
                            code="BEAT_INDEX_OUT_OF_RANGE",
                            location=f"{loc}.beat_index",
                            message=f"beat_index {beat_idx_val} exceeds beat count {total_beats} (valid range 1..{total_beats}).",
                        )
                    )
                if beat_idx_val in seen_beat_indices:
                    findings.append(
                        StoryboardFinding(
                            gate="beat_order_and_runtime",
                            code="DUPLICATE_BEAT_INDEX",
                            location=f"{loc}.beat_index",
                            message=f"Duplicate beat_index {beat_idx_val} detected.",
                        )
                    )
                seen_beat_indices.add(beat_idx_val)
                if beat_idx_val != expected_index:
                    findings.append(
                        StoryboardFinding(
                            gate="beat_order_and_runtime",
                            code="BEAT_INDEX_OUT_OF_ORDER",
                            location=f"{loc}.beat_index",
                            message=(
                                f"beat_index must be strictly sequential 1..{total_beats}: "
                                f"expected {expected_index}, got {beat_idx_val}."
                            ),
                        )
                    )

        # 2. Unique canonical shot_id
        shot_id_clean = ""
        if "shot_id" not in beat:
            findings.append(
                StoryboardFinding(
                    gate="beat_order_and_runtime",
                    code="MISSING_SHOT_ID",
                    location=f"{loc}.shot_id",
                    message="Every beat must declare a non-empty unique 'shot_id'.",
                )
            )
        else:
            raw_sid = beat["shot_id"]
            if not isinstance(raw_sid, str) or not raw_sid.strip():
                findings.append(
                    StoryboardFinding(
                        gate="beat_order_and_runtime",
                        code="INVALID_SHOT_ID",
                        location=f"{loc}.shot_id",
                        message=f"shot_id must be a non-empty string (got {raw_sid!r}).",
                    )
                )
            elif _has_storyboard_obfuscation(raw_sid, allow_whitespace_controls=False):
                findings.append(
                    StoryboardFinding(
                        gate="beat_order_and_runtime",
                        code="SPOOFED_SHOT_ID",
                        location=f"{loc}.shot_id",
                        message=f"shot_id contains forbidden obfuscated/control characters: {raw_sid!r}.",
                    )
                )
            else:
                shot_id_clean = raw_sid.strip()
                canon_sid = _fold_storyboard_text(shot_id_clean).strip().upper()
                if canon_sid in seen_shot_ids:
                    findings.append(
                        StoryboardFinding(
                            gate="beat_order_and_runtime",
                            code="DUPLICATE_SHOT_ID",
                            location=f"{loc}.shot_id",
                            message=(
                                f"Duplicate shot_id {shot_id_clean!r} (already used at beat {seen_shot_ids[canon_sid]})."
                            ),
                        )
                    )
                else:
                    seen_shot_ids[canon_sid] = expected_index

        # 3. Strict finite positive duration_sec (plus optional `duration` alias)
        dur_val: float | None = None
        if "duration_sec" not in beat:
            findings.append(
                StoryboardFinding(
                    gate="beat_order_and_runtime",
                    code="MISSING_DURATION_SEC",
                    location=f"{loc}.duration_sec",
                    message="Every beat must declare a finite positive 'duration_sec'.",
                )
            )
        else:
            raw_dur = beat["duration_sec"]
            if not _is_strict_finite_number(raw_dur) or float(raw_dur) <= 0.0 or float(raw_dur) > MAX_BEAT_DURATION_SEC:
                findings.append(
                    StoryboardFinding(
                        gate="beat_order_and_runtime",
                        code="INVALID_DURATION_SEC",
                        location=f"{loc}.duration_sec",
                        message=(
                            f"duration_sec must be a finite positive number <= {MAX_BEAT_DURATION_SEC} "
                            f"(rejecting bool/None/NaN/Inf/<=0; got {raw_dur!r} of type {type(raw_dur).__name__})."
                        ),
                    )
                )
            else:
                dur_val = _canon_float(float(raw_dur), 3)

        if "duration" in beat:
            raw_dur_alias = beat["duration"]
            if (
                not _is_strict_finite_number(raw_dur_alias)
                or float(raw_dur_alias) <= 0.0
                or float(raw_dur_alias) > MAX_BEAT_DURATION_SEC
            ):
                findings.append(
                    StoryboardFinding(
                        gate="beat_order_and_runtime",
                        code="INVALID_DURATION_SEC",
                        location=f"{loc}.duration",
                        message=f"duration must be a finite positive number <= {MAX_BEAT_DURATION_SEC} (got {raw_dur_alias!r}).",
                    )
                )
            elif dur_val is not None and abs(float(raw_dur_alias) - dur_val) > TIME_TOLERANCE_SEC:
                findings.append(
                    StoryboardFinding(
                        gate="beat_order_and_runtime",
                        code="TIMECODE_DURATION_MISMATCH",
                        location=f"{loc}.duration",
                        message=f"duration ({float(raw_dur_alias):.3f}s) conflicts with duration_sec ({dur_val:.3f}s).",
                    )
                )

        # 3b. Per-beat FPS validation & uniformity
        beat_fps = _extract_fps_from_container(beat, loc, findings, is_beat=True)
        if beat_fps is not None:
            if beat_fps_ref is None:
                beat_fps_ref = beat_fps
            elif abs(beat_fps - beat_fps_ref) > FPS_UNIFORMITY_TOLERANCE:
                findings.append(
                    StoryboardFinding(
                        gate="beat_order_and_runtime",
                        code="BEAT_FPS_MISMATCH",
                        location=f"{loc}.fps",
                        message=f"Beat FPS {beat_fps} conflicts with pack/storyboard FPS {beat_fps_ref}.",
                    )
                )

        # 4. Optional start_sec / end_sec contiguity, overlap, duplication & monotonicity validation
        beat_start = _canon_float(cum_sec, 3)
        beat_end = _canon_float(cum_sec + (dur_val or 0.0), 3)

        has_start_sec = "start_sec" in beat
        has_end_sec = "end_sec" in beat
        if has_start_sec != has_end_sec:
            findings.append(
                StoryboardFinding(
                    gate="beat_order_and_runtime",
                    code="INCOMPLETE_BEAT_TIMECODE",
                    location=loc,
                    message="Both 'start_sec' and 'end_sec' must be specified together when either is present.",
                )
            )

        explicit_start: float | None = None
        explicit_end: float | None = None
        if has_start_sec:
            raw_st = beat["start_sec"]
            if (
                not _is_strict_finite_number(raw_st)
                or float(raw_st) < 0.0
                or float(raw_st) > MAX_BEAT_DURATION_SEC
            ):
                findings.append(
                    StoryboardFinding(
                        gate="beat_order_and_runtime",
                        code="INVALID_START_SEC",
                        location=f"{loc}.start_sec",
                        message=f"start_sec must be a finite non-negative number <= {MAX_BEAT_DURATION_SEC} (got {raw_st!r}).",
                    )
                )
            else:
                explicit_start = float(raw_st)
                if prev_explicit_start is not None and explicit_start <= prev_explicit_start:
                    findings.append(
                        StoryboardFinding(
                            gate="beat_order_and_runtime",
                            code="NON_MONOTONIC_START_SEC",
                            location=f"{loc}.start_sec",
                            message=(
                                f"start_sec {explicit_start:.3f}s is not strictly greater than previous beat start "
                                f"{prev_explicit_start:.3f}s."
                            ),
                        )
                    )
                if prev_explicit_end is not None:
                    if explicit_start < prev_explicit_end - 1e-6:
                        findings.append(
                            StoryboardFinding(
                                gate="beat_order_and_runtime",
                                code="TIMECODE_OVERLAP",
                                location=f"{loc}.start_sec",
                                message=(
                                    f"start_sec {explicit_start:.3f}s overlaps previous beat end_sec "
                                    f"{prev_explicit_end:.3f}s."
                                ),
                            )
                        )
                    elif explicit_start - prev_explicit_end > TIME_TOLERANCE_SEC:
                        findings.append(
                            StoryboardFinding(
                                gate="beat_order_and_runtime",
                                code="TIMECODE_DISCONTINUITY",
                                location=f"{loc}.start_sec",
                                message=(
                                    f"start_sec {explicit_start:.3f}s leaves a gap after previous beat end_sec "
                                    f"{prev_explicit_end:.3f}s (tolerance ±{TIME_TOLERANCE_SEC:.2f}s)."
                                ),
                            )
                        )
                if abs(explicit_start - beat_start) > TIME_TOLERANCE_SEC:
                    findings.append(
                        StoryboardFinding(
                            gate="beat_order_and_runtime",
                            code="TIMECODE_DISCONTINUITY",
                            location=f"{loc}.start_sec",
                            message=(
                                f"start_sec {explicit_start:.3f}s is not contiguous with cumulative timeline "
                                f"position {beat_start:.3f}s (tolerance ±{TIME_TOLERANCE_SEC:.2f}s)."
                            ),
                        )
                    )
                prev_explicit_start = explicit_start

        if has_end_sec:
            raw_en = beat["end_sec"]
            if (
                not _is_strict_finite_number(raw_en)
                or float(raw_en) <= 0.0
                or float(raw_en) > MAX_BEAT_DURATION_SEC
            ):
                findings.append(
                    StoryboardFinding(
                        gate="beat_order_and_runtime",
                        code="INVALID_END_SEC",
                        location=f"{loc}.end_sec",
                        message=f"end_sec must be a finite positive number <= {MAX_BEAT_DURATION_SEC} (got {raw_en!r}).",
                    )
                )
            else:
                explicit_end = float(raw_en)
                if prev_explicit_end is not None and explicit_end <= prev_explicit_end:
                    findings.append(
                        StoryboardFinding(
                            gate="beat_order_and_runtime",
                            code="NON_MONOTONIC_END_SEC",
                            location=f"{loc}.end_sec",
                            message=(
                                f"end_sec {explicit_end:.3f}s is not strictly greater than previous beat end "
                                f"{prev_explicit_end:.3f}s."
                            ),
                        )
                    )
                if explicit_start is not None:
                    if explicit_end <= explicit_start:
                        findings.append(
                            StoryboardFinding(
                                gate="beat_order_and_runtime",
                                code="INVALID_TIMECODE_RANGE",
                                location=f"{loc}.end_sec",
                                message=f"end_sec ({explicit_end:.3f}s) must exceed start_sec ({explicit_start:.3f}s).",
                            )
                        )
                    else:
                        tc_pair = (_canon_float(explicit_start, 3), _canon_float(explicit_end, 3))
                        if tc_pair in seen_tc_ranges:
                            findings.append(
                                StoryboardFinding(
                                    gate="beat_order_and_runtime",
                                    code="DUPLICATE_TIMECODE",
                                    location=loc,
                                    message=f"Duplicate timecode interval {tc_pair[0]:.3f}s–{tc_pair[1]:.3f}s.",
                                )
                            )
                        seen_tc_ranges.add(tc_pair)
                        if dur_val is not None and abs((explicit_end - explicit_start) - dur_val) > TIME_TOLERANCE_SEC:
                            findings.append(
                                StoryboardFinding(
                                    gate="beat_order_and_runtime",
                                    code="TIMECODE_DURATION_MISMATCH",
                                    location=f"{loc}.end_sec",
                                    message=(
                                        f"end_sec - start_sec ({explicit_end - explicit_start:.3f}s) does not match "
                                        f"duration_sec ({dur_val:.3f}s ± {TIME_TOLERANCE_SEC:.2f}s)."
                                    ),
                                )
                            )
                if dur_val is not None and abs(explicit_end - beat_end) > TIME_TOLERANCE_SEC:
                    findings.append(
                        StoryboardFinding(
                            gate="beat_order_and_runtime",
                            code="TIMECODE_DISCONTINUITY",
                            location=f"{loc}.end_sec",
                            message=(
                                f"end_sec {explicit_end:.3f}s does not match cumulative end {beat_end:.3f}s "
                                f"(tolerance ±{TIME_TOLERANCE_SEC:.2f}s)."
                            ),
                        )
                    )
                prev_explicit_end = explicit_end

        # 4b. Optional start_time / end_time and string timecode fields (start_tc/end_tc, timecode_in/out, timecode, timestamp)
        for st_k, en_k, allow_num in (
            ("start_time", "end_time", True),
            ("start_tc", "end_tc", False),
            ("timecode_in", "timecode_out", False),
        ):
            has_s = st_k in beat
            has_e = en_k in beat
            if not (has_s or has_e):
                continue
            if has_s != has_e:
                findings.append(
                    StoryboardFinding(
                        gate="beat_order_and_runtime",
                        code="INCOMPLETE_BEAT_TIMECODE",
                        location=loc,
                        message=f"Both {st_k!r} and {en_k!r} must be specified together.",
                    )
                )
            p_st: float | None = None
            p_en: float | None = None
            if has_s:
                rv = beat[st_k]
                if allow_num and _is_strict_finite_number(rv) and 0.0 <= float(rv) <= MAX_BEAT_DURATION_SEC:
                    p_st = _canon_float(float(rv), 3)
                else:
                    p_st = _parse_timecode_str(rv)
                if p_st is None:
                    findings.append(
                        StoryboardFinding(
                            gate="beat_order_and_runtime",
                            code="INVALID_TIMECODE",
                            location=f"{loc}.{st_k}",
                            message=f"Malformed {st_k} value: {rv!r}.",
                        )
                    )
            if has_e:
                rv = beat[en_k]
                if allow_num and _is_strict_finite_number(rv) and 0.0 < float(rv) <= MAX_BEAT_DURATION_SEC:
                    p_en = _canon_float(float(rv), 3)
                else:
                    p_en = _parse_timecode_str(rv)
                if p_en is None or p_en <= 0.0:
                    findings.append(
                        StoryboardFinding(
                            gate="beat_order_and_runtime",
                            code="INVALID_TIMECODE",
                            location=f"{loc}.{en_k}",
                            message=f"Malformed {en_k} value: {rv!r}.",
                        )
                    )
                    p_en = None
            if p_st is not None and p_en is not None:
                if p_en <= p_st:
                    findings.append(
                        StoryboardFinding(
                            gate="beat_order_and_runtime",
                            code="INVALID_TIMECODE_RANGE",
                            location=f"{loc}.{en_k}",
                            message=f"{en_k} ({p_en:.3f}s) must exceed {st_k} ({p_st:.3f}s).",
                        )
                    )
                else:
                    if prev_str_tc_start is not None and p_st <= prev_str_tc_start:
                        findings.append(
                            StoryboardFinding(
                                gate="beat_order_and_runtime",
                                code="NON_MONOTONIC_TIMECODE",
                                location=f"{loc}.{st_k}",
                                message=f"{st_k} ({p_st:.3f}s) is not strictly greater than previous beat ({prev_str_tc_start:.3f}s).",
                            )
                        )
                    if prev_str_tc_end is not None and p_st < prev_str_tc_end - 1e-6:
                        findings.append(
                            StoryboardFinding(
                                gate="beat_order_and_runtime",
                                code="TIMECODE_OVERLAP",
                                location=f"{loc}.{st_k}",
                                message=f"{st_k} ({p_st:.3f}s) overlaps previous beat end ({prev_str_tc_end:.3f}s).",
                            )
                        )
                    elif prev_str_tc_end is not None and p_st - prev_str_tc_end > TIME_TOLERANCE_SEC:
                        findings.append(
                            StoryboardFinding(
                                gate="beat_order_and_runtime",
                                code="TIMECODE_DISCONTINUITY",
                                location=f"{loc}.{st_k}",
                                message=f"{st_k} ({p_st:.3f}s) leaves a gap after previous beat end ({prev_str_tc_end:.3f}s).",
                            )
                        )
                    if abs(p_st - beat_start) > TIME_TOLERANCE_SEC or (
                        dur_val is not None and abs(p_en - beat_end) > TIME_TOLERANCE_SEC
                    ):
                        findings.append(
                            StoryboardFinding(
                                gate="beat_order_and_runtime",
                                code="TIMECODE_DISCONTINUITY",
                                location=f"{loc}.{st_k}",
                                message=(
                                    f"{st_k}/{en_k} ({p_st:.3f}s–{p_en:.3f}s) does not match cumulative beat window "
                                    f"({beat_start:.3f}s–{beat_end:.3f}s)."
                                ),
                            )
                        )
                    prev_str_tc_start = p_st
                    prev_str_tc_end = p_en

        for tcr_k in ("timecode", "timecode_range"):
            if tcr_k not in beat:
                continue
            raw_tcr = beat[tcr_k]
            rng = _parse_timecode_range_str(raw_tcr)
            if rng is not None:
                r_st, r_en = rng
                if r_en <= r_st:
                    findings.append(
                        StoryboardFinding(
                            gate="beat_order_and_runtime",
                            code="INVALID_TIMECODE_RANGE",
                            location=f"{loc}.{tcr_k}",
                            message=f"{tcr_k} end ({r_en:.3f}s) must exceed start ({r_st:.3f}s).",
                        )
                    )
                elif abs(r_st - beat_start) > TIME_TOLERANCE_SEC or (
                    dur_val is not None and abs(r_en - beat_end) > TIME_TOLERANCE_SEC
                ):
                    findings.append(
                        StoryboardFinding(
                            gate="beat_order_and_runtime",
                            code="TIMECODE_DISCONTINUITY",
                            location=f"{loc}.{tcr_k}",
                            message=f"{tcr_k} ({raw_tcr!r}) does not match cumulative beat window ({beat_start:.3f}s–{beat_end:.3f}s).",
                        )
                    )
            else:
                single_tc = _parse_timecode_str(raw_tcr) if tcr_k == "timecode" else None
                if single_tc is None:
                    findings.append(
                        StoryboardFinding(
                            gate="beat_order_and_runtime",
                            code="INVALID_TIMECODE",
                            location=f"{loc}.{tcr_k}",
                            message=f"Malformed {tcr_k}: {raw_tcr!r}.",
                        )
                    )
                elif abs(single_tc - beat_start) > TIME_TOLERANCE_SEC:
                    findings.append(
                        StoryboardFinding(
                            gate="beat_order_and_runtime",
                            code="TIMECODE_DISCONTINUITY",
                            location=f"{loc}.{tcr_k}",
                            message=f"{tcr_k} ({single_tc:.3f}s) does not match cumulative start ({beat_start:.3f}s).",
                        )
                    )

        if "timestamp" in beat:
            raw_bts = beat["timestamp"]
            bts_val: float | None = None
            if _is_strict_finite_number(raw_bts) and 0.0 <= float(raw_bts) <= MAX_BEAT_DURATION_SEC:
                bts_val = _canon_float(float(raw_bts), 3)
            else:
                bts_val = _parse_timecode_str(raw_bts)
            if bts_val is None:
                findings.append(
                    StoryboardFinding(
                        gate="beat_order_and_runtime",
                        code="INVALID_TIMESTAMP",
                        location=f"{loc}.timestamp",
                        message=f"Beat timestamp must be a finite non-negative number or MM:SS.s timecode (got {raw_bts!r}).",
                    )
                )
            else:
                if bts_val in seen_beat_timestamps:
                    findings.append(
                        StoryboardFinding(
                            gate="beat_order_and_runtime",
                            code="DUPLICATE_TIMECODE",
                            location=f"{loc}.timestamp",
                            message=f"Duplicate beat timestamp {bts_val:.3f}s.",
                        )
                    )
                seen_beat_timestamps.add(bts_val)
                if prev_beat_ts is not None and bts_val <= prev_beat_ts:
                    findings.append(
                        StoryboardFinding(
                            gate="beat_order_and_runtime",
                            code="NON_MONOTONIC_TIMECODE",
                            location=f"{loc}.timestamp",
                            message=f"Beat timestamp {bts_val:.3f}s is not strictly greater than previous timestamp {prev_beat_ts:.3f}s.",
                        )
                    )
                if abs(bts_val - beat_start) > TIME_TOLERANCE_SEC:
                    findings.append(
                        StoryboardFinding(
                            gate="beat_order_and_runtime",
                            code="TIMECODE_DISCONTINUITY",
                            location=f"{loc}.timestamp",
                            message=f"Beat timestamp {bts_val:.3f}s diverges from cumulative start {beat_start:.3f}s.",
                        )
                    )
                prev_beat_ts = bts_val

        if dur_val is not None:
            cum_sec += dur_val

        # 5. Per-beat aspect_ratio & pixel dimensions consistency (Gate 3)
        beat_ar: str | None = effective_aspect
        if "aspect_ratio" in beat:
            raw_bar = beat["aspect_ratio"]
            if not isinstance(raw_bar, str) or not raw_bar.strip():
                findings.append(
                    StoryboardFinding(
                        gate="aspect_ratio_consistency",
                        code="BEAT_ASPECT_RATIO_MISMATCH",
                        location=f"{loc}.aspect_ratio",
                        message=f"Beat aspect_ratio must be '9:16' or '16:9' (got {raw_bar!r}).",
                    )
                )
            elif _has_storyboard_obfuscation(raw_bar, allow_whitespace_controls=False):
                findings.append(
                    StoryboardFinding(
                        gate="aspect_ratio_consistency",
                        code="SPOOFED_ASPECT_RATIO",
                        location=f"{loc}.aspect_ratio",
                        message=f"Beat aspect_ratio contains forbidden obfuscated/control characters: {raw_bar!r}.",
                    )
                )
            else:
                bar_clean = raw_bar.strip()
                if bar_clean not in ALLOWED_ASPECT_RATIOS:
                    findings.append(
                        StoryboardFinding(
                            gate="aspect_ratio_consistency",
                            code="DISALLOWED_ASPECT_RATIO",
                            location=f"{loc}.aspect_ratio",
                            message=f"Disallowed beat aspect_ratio {raw_bar!r}; allowed ONLY: '9:16' or '16:9'.",
                        )
                    )
                elif effective_aspect is not None and bar_clean != effective_aspect:
                    findings.append(
                        StoryboardFinding(
                            gate="aspect_ratio_consistency",
                            code="BEAT_ASPECT_RATIO_MISMATCH",
                            location=f"{loc}.aspect_ratio",
                            message=(
                                f"Beat aspect_ratio '{bar_clean}' does not match pack aspect_ratio '{effective_aspect}'."
                            ),
                        )
                    )
                else:
                    beat_ar = bar_clean

        beat_dims = _extract_dimensions(beat, loc, findings, is_beat=True, spec=spec)
        _validate_extra_aspect_fields(beat, loc, spec, findings, is_beat=True)

        # 6. Visual prompt / description (Gate 4)
        vis_prompt = ""
        desc_text = ""
        has_vp = "visual_prompt" in beat and beat["visual_prompt"] is not None
        has_desc = "description" in beat and beat["description"] is not None
        if has_vp:
            if not isinstance(beat["visual_prompt"], str) or not beat["visual_prompt"].strip():
                findings.append(
                    StoryboardFinding(
                        gate="transitions_and_continuity",
                        code="INVALID_VISUAL_DESCRIPTION",
                        location=f"{loc}.visual_prompt",
                        message="visual_prompt must be a non-empty string when provided.",
                    )
                )
            else:
                vis_prompt = beat["visual_prompt"].strip()
        if has_desc:
            if not isinstance(beat["description"], str) or not beat["description"].strip():
                findings.append(
                    StoryboardFinding(
                        gate="transitions_and_continuity",
                        code="INVALID_VISUAL_DESCRIPTION",
                        location=f"{loc}.description",
                        message="description must be a non-empty string when provided.",
                    )
                )
            else:
                desc_text = beat["description"].strip()
        if not vis_prompt and not desc_text:
            findings.append(
                StoryboardFinding(
                    gate="transitions_and_continuity",
                    code="MISSING_VISUAL_DESCRIPTION",
                    location=loc,
                    message="Every beat must declare a non-empty 'visual_prompt' or 'description'.",
                )
            )

        # Optional caption / captions
        caption_text = ""
        if "caption" in beat and beat["caption"] is not None:
            if isinstance(beat["caption"], str):
                caption_text = beat["caption"].strip()
            else:
                findings.append(
                    StoryboardFinding(
                        gate="transitions_and_continuity",
                        code="INVALID_CAPTION",
                        location=f"{loc}.caption",
                        message=f"caption must be a string (got {type(beat['caption']).__name__}).",
                    )
                )
        if "captions" in beat and beat["captions"] is not None:
            raw_caps = beat["captions"]
            if isinstance(raw_caps, str):
                caption_text = f"{caption_text} / {raw_caps.strip()}" if caption_text else raw_caps.strip()
            elif (
                isinstance(raw_caps, Sequence)
                and not isinstance(raw_caps, (bytes, bytearray))
                and all(isinstance(c, str) for c in raw_caps)
            ):
                joined_c = " / ".join(c.strip() for c in raw_caps if c.strip())
                if joined_c:
                    caption_text = f"{caption_text} / {joined_c}" if caption_text else joined_c
            else:
                findings.append(
                    StoryboardFinding(
                        gate="transitions_and_continuity",
                        code="INVALID_CAPTION",
                        location=f"{loc}.captions",
                        message="captions must be a string or list of strings.",
                    )
                )

        # 7. Transition & Continuity Cues (Gate 4)
        transition_out_clean = ""
        if "transition_out" not in beat:
            findings.append(
                StoryboardFinding(
                    gate="transitions_and_continuity",
                    code="MISSING_TRANSITION_OUT",
                    location=f"{loc}.transition_out",
                    message=(
                        f"Every beat must declare 'transition_out' from allowlist: "
                        f"{sorted(ALLOWED_TRANSITIONS)}."
                    ),
                )
            )
        else:
            raw_tr = beat["transition_out"]
            if not isinstance(raw_tr, str) or not raw_tr.strip():
                findings.append(
                    StoryboardFinding(
                        gate="transitions_and_continuity",
                        code="INVALID_TRANSITION_OUT",
                        location=f"{loc}.transition_out",
                        message=f"transition_out must be a non-empty string (got {raw_tr!r}).",
                    )
                )
            elif _has_storyboard_obfuscation(raw_tr, allow_whitespace_controls=False):
                findings.append(
                    StoryboardFinding(
                        gate="transitions_and_continuity",
                        code="SPOOFED_TRANSITION_OUT",
                        location=f"{loc}.transition_out",
                        message=f"transition_out contains forbidden obfuscated/control characters: {raw_tr!r}.",
                    )
                )
            else:
                tr_norm = raw_tr.strip().lower()
                if tr_norm not in ALLOWED_TRANSITIONS:
                    findings.append(
                        StoryboardFinding(
                            gate="transitions_and_continuity",
                            code="INVALID_TRANSITION_OUT",
                            location=f"{loc}.transition_out",
                            message=(
                                f"Unsupported transition_out {raw_tr!r}; allowed values: "
                                f"{sorted(ALLOWED_TRANSITIONS)}."
                            ),
                        )
                    )
                else:
                    transition_out_clean = tr_norm

        # Optional transition_in validation
        transition_in_clean: str | None = None
        if "transition_in" in beat and beat["transition_in"] is not None:
            raw_ti = beat["transition_in"]
            if not isinstance(raw_ti, str) or not raw_ti.strip() or _has_storyboard_obfuscation(
                raw_ti, allow_whitespace_controls=False
            ):
                findings.append(
                    StoryboardFinding(
                        gate="transitions_and_continuity",
                        code="INVALID_TRANSITION_IN",
                        location=f"{loc}.transition_in",
                        message=f"transition_in must be a valid clean transition string (got {raw_ti!r}).",
                    )
                )
            else:
                ti_norm = raw_ti.strip().lower()
                if ti_norm not in ALLOWED_TRANSITIONS_IN:
                    findings.append(
                        StoryboardFinding(
                            gate="transitions_and_continuity",
                            code="INVALID_TRANSITION_IN",
                            location=f"{loc}.transition_in",
                            message=(
                                f"Unsupported transition_in {raw_ti!r}; allowed values: "
                                f"{sorted(ALLOWED_TRANSITIONS_IN)}."
                            ),
                        )
                    )
                else:
                    transition_in_clean = ti_norm

        # Continuity cue
        continuity_str = _normalize_continuity_cue(
            beat.get("continuity_cue"),
            f"{loc}.continuity_cue",
            findings,
        )

        # Transition chain & final beat rules
        if transition_out_clean:
            if is_final:
                if transition_out_clean not in FINAL_BEAT_ALLOWED_TRANSITIONS:
                    findings.append(
                        StoryboardFinding(
                            gate="transitions_and_continuity",
                            code="INVALID_FINAL_TRANSITION",
                            location=f"{loc}.transition_out",
                            message=(
                                f"Final beat transition_out {transition_out_clean!r} does not end cleanly; "
                                f"allowed final endings: {sorted(FINAL_BEAT_ALLOWED_TRANSITIONS)}."
                            ),
                        )
                    )
            else:
                if transition_out_clean == "end_card":
                    findings.append(
                        StoryboardFinding(
                            gate="transitions_and_continuity",
                            code="MID_REEL_END_CARD",
                            location=f"{loc}.transition_out",
                            message=(
                                f"Beat {expected_index} uses 'end_card' before the final beat ({total_beats}); "
                                "'end_card' is only permitted on the final beat."
                            ),
                        )
                    )

        # Next-beat reference checks (dangling on final beat; target mismatch on non-final)
        for ref_k in ("next_shot_id", "transition_target"):
            if ref_k in beat and beat[ref_k] is not None and beat[ref_k] != "":
                raw_ref = beat[ref_k]
                if is_final:
                    findings.append(
                        StoryboardFinding(
                            gate="transitions_and_continuity",
                            code="FINAL_BEAT_DANGLING_NEXT_REF",
                            location=f"{loc}.{ref_k}",
                            message=f"Final beat must not reference a non-existent next beat ({ref_k}={raw_ref!r}).",
                        )
                    )
                elif not isinstance(raw_ref, str) or not raw_ref.strip() or _has_storyboard_obfuscation(
                    raw_ref, allow_whitespace_controls=False
                ):
                    findings.append(
                        StoryboardFinding(
                            gate="transitions_and_continuity",
                            code="INVALID_NEXT_BEAT_REF",
                            location=f"{loc}.{ref_k}",
                            message=f"{ref_k} must be a clean non-empty string matching the next beat's shot_id.",
                        )
                    )
                else:
                    next_sid = pos_shot_ids[idx + 1]
                    if next_sid is not None and _fold_storyboard_text(raw_ref).strip().upper() != next_sid:
                        findings.append(
                            StoryboardFinding(
                                gate="transitions_and_continuity",
                                code="INVALID_NEXT_BEAT_REF",
                                location=f"{loc}.{ref_k}",
                                message=(
                                    f"{ref_k}={raw_ref!r} does not match the following beat's shot_id."
                                ),
                            )
                        )

        if "next_beat_index" in beat and beat["next_beat_index"] is not None:
            raw_nbi = beat["next_beat_index"]
            if is_final:
                findings.append(
                    StoryboardFinding(
                        gate="transitions_and_continuity",
                        code="FINAL_BEAT_DANGLING_NEXT_REF",
                        location=f"{loc}.next_beat_index",
                        message=f"Final beat must not reference a non-existent next beat (next_beat_index={raw_nbi!r}).",
                    )
                )
            elif not _is_strict_int(raw_nbi) or raw_nbi != expected_index + 1:
                findings.append(
                    StoryboardFinding(
                        gate="transitions_and_continuity",
                        code="INVALID_NEXT_BEAT_REF",
                        location=f"{loc}.next_beat_index",
                        message=f"next_beat_index must equal {expected_index + 1} (got {raw_nbi!r}).",
                    )
                )

        # Invalid transition chains & pacing/cadence bounds
        if prev_transition_out == "fade_to_black" and transition_in_clean in ("match_cut", "whip_pan"):
            findings.append(
                StoryboardFinding(
                    gate="transitions_and_continuity",
                    code="INVALID_TRANSITION_CHAIN",
                    location=f"{loc}.transition_in",
                    message=(
                        f"Cannot transition_in with {transition_in_clean!r} immediately after previous beat's 'fade_to_black'."
                    ),
                )
            )

        if dur_val is not None and spec is not None:
            if dur_val < spec.min_beat_sec:
                findings.append(
                    StoryboardFinding(
                        gate="transitions_and_continuity",
                        code="BEAT_DURATION_WHIPLASH",
                        location=f"{loc}.duration_sec",
                        message=(
                            f"Beat duration {dur_val:.2f}s is below profile '{spec.name}' minimum "
                            f"{spec.min_beat_sec:.2f}s (flash/whiplash cut)."
                        ),
                    )
                )
            elif dur_val > spec.max_beat_sec:
                findings.append(
                    StoryboardFinding(
                        gate="transitions_and_continuity",
                        code="BEAT_DURATION_TOO_LONG",
                        location=f"{loc}.duration_sec",
                        message=(
                            f"Beat duration {dur_val:.2f}s exceeds profile '{spec.name}' single-beat maximum "
                            f"{spec.max_beat_sec:.1f}s."
                        ),
                    )
                )

        if dur_val is not None and dur_val < RAPID_BEAT_THRESHOLD_SEC:
            consecutive_rapid += 1
            if consecutive_rapid > MAX_CONSECUTIVE_RAPID_BEATS:
                findings.append(
                    StoryboardFinding(
                        gate="transitions_and_continuity",
                        code="EXCESSIVE_CUT_FREQUENCY",
                        location=f"{loc}.duration_sec",
                        message=(
                            f"{consecutive_rapid} consecutive rapid-cut beats (< {RAPID_BEAT_THRESHOLD_SEC:.1f}s); "
                            f"max allowed in sequence is {MAX_CONSECUTIVE_RAPID_BEATS}."
                        ),
                    )
                )
        else:
            consecutive_rapid = 0

        if transition_out_clean in WHIPLASH_TRANSITIONS:
            consecutive_whiplash += 1
            if consecutive_whiplash > MAX_CONSECUTIVE_WHIPLASH_TRANSITIONS:
                findings.append(
                    StoryboardFinding(
                        gate="transitions_and_continuity",
                        code="PACING_WHIPLASH",
                        location=f"{loc}.transition_out",
                        message=(
                            f"{consecutive_whiplash} consecutive high-impact whiplash transitions "
                            f"({transition_out_clean!r}); max allowed in sequence is {MAX_CONSECUTIVE_WHIPLASH_TRANSITIONS}."
                        ),
                    )
                )
            elif (
                prev_transition_out in WHIPLASH_TRANSITIONS
                and dur_val is not None
                and prev_duration_sec is not None
                and dur_val < 1.0
                and prev_duration_sec < 1.0
            ):
                findings.append(
                    StoryboardFinding(
                        gate="transitions_and_continuity",
                        code="PACING_WHIPLASH",
                        location=f"{loc}.transition_out",
                        message=(
                            "Consecutive sub-1.0s beats chained with whip_pan/smash_cut cause pacing whiplash."
                        ),
                    )
                )
        else:
            consecutive_whiplash = 0

        # Advisory contrast warning (non-final adjacent beats with >= 8x duration jump)
        if (
            not is_final
            and dur_val is not None
            and prev_duration_sec is not None
            and dur_val > 0.0
            and prev_duration_sec > 0.0
        ):
            ratio = max(dur_val, prev_duration_sec) / min(dur_val, prev_duration_sec)
            if ratio >= 8.0:
                findings.append(
                    StoryboardFinding(
                        gate="transitions_and_continuity",
                        code="PACING_CONTRAST_WARNING",
                        location=f"{loc}.duration_sec",
                        message=(
                            f"Abrupt pacing contrast ({ratio:.1f}x duration jump from {prev_duration_sec:.2f}s "
                            f"to {dur_val:.2f}s)."
                        ),
                        severity="warning",
                    )
                )

        prev_transition_out = transition_out_clean or None
        prev_duration_sec = dur_val

        start_tc = format_timecode(beat_start)
        end_tc = format_timecode(beat_end)
        canonical_beats.append({
            "aspect_ratio": beat_ar,
            "beat_index": beat_idx_val if beat_idx_val is not None else expected_index,
            "caption": caption_text,
            "continuity_cue": continuity_str,
            "description": desc_text,
            "dimensions": beat_dims,
            "duration_sec": dur_val if dur_val is not None else 0.0,
            "end_sec": beat_end,
            "end_tc": end_tc,
            "shot_id": shot_id_clean or f"BEAT_{expected_index:02d}",
            "start_sec": beat_start,
            "start_tc": start_tc,
            "timecode_range": f"{start_tc}–{end_tc}",
            "transition_out": transition_out_clean,
            "visual_prompt": vis_prompt,
        })

    total_runtime_sec = _canon_float(cum_sec, 3)
    beat_cnt = len(canonical_beats)
    avg_shot_len = _canon_float(total_runtime_sec / beat_cnt, 3) if (beat_cnt > 0 and total_runtime_sec > 0.0) else 0.0
    cuts_per_min = _canon_float(beat_cnt / (total_runtime_sec / 60.0), 3) if (beat_cnt > 0 and total_runtime_sec > 0.0) else 0.0

    # Overall shot-cadence cut frequency limit & single-beat advisory warning
    if spec is not None and total_runtime_sec > 0.0 and cuts_per_min > spec.max_cuts_per_minute:
        findings.append(
            StoryboardFinding(
                gate="transitions_and_continuity",
                code="EXCESSIVE_CUT_FREQUENCY",
                location="$.beats",
                message=(
                    f"Cut frequency {cuts_per_min:.1f} cuts/min (avg shot length {avg_shot_len:.2f}s) "
                    f"exceeds profile '{spec.name}' ceiling {spec.max_cuts_per_minute:.1f} cuts/min."
                ),
            )
        )
    if beat_cnt == 1:
        findings.append(
            StoryboardFinding(
                gate="transitions_and_continuity",
                code="SINGLE_BEAT_STORYBOARD",
                location="$.beats",
                message="Storyboard contains only 1 beat; multi-beat narrative arc is recommended.",
                severity="warning",
            )
        )

    # Advisory dominant-beat check (for >= 3 beats)
    if beat_cnt >= 3 and total_runtime_sec > 0.0:
        for pos, b in enumerate(canonical_beats):
            share = float(b["duration_sec"]) / total_runtime_sec
            if share > 0.50:
                findings.append(
                    StoryboardFinding(
                        gate="transitions_and_continuity",
                        code="PACING_DOMINANT_BEAT",
                        location=f"$.beats[{pos}].duration_sec",
                        message=(
                            f"Beat {b['beat_index']} ({b['shot_id']}) consumes {share * 100:.1f}% of total runtime "
                            "(> 50% advisory threshold)."
                        ),
                        severity="warning",
                    )
                )

    # Cumulative runtime budget enforcement
    if spec is not None:
        if total_runtime_sec < spec.min_runtime_sec:
            findings.append(
                StoryboardFinding(
                    gate="beat_order_and_runtime",
                    code="RUNTIME_UNDER_BUDGET",
                    location="$.beats",
                    message=(
                        f"Cumulative runtime {total_runtime_sec:.2f}s is under profile '{spec.name}' "
                        f"minimum {spec.min_runtime_sec:.1f}s (budget [{spec.min_runtime_sec:.1f}s, {spec.max_runtime_sec:.1f}s])."
                    ),
                )
            )
        elif total_runtime_sec > spec.max_runtime_sec:
            findings.append(
                StoryboardFinding(
                    gate="beat_order_and_runtime",
                    code="RUNTIME_OVER_BUDGET",
                    location="$.beats",
                    message=(
                        f"Cumulative runtime {total_runtime_sec:.2f}s exceeds profile '{spec.name}' "
                        f"maximum {spec.max_runtime_sec:.1f}s (budget [{spec.min_runtime_sec:.1f}s, {spec.max_runtime_sec:.1f}s])."
                    ),
                )
            )

    # Pack-level & metadata declared total duration checks
    declared_totals: list[tuple[str, float]] = []
    for d_loc, d_container in (
        [("$", pack)]
        + ([("$.metadata", pack["metadata"])] if isinstance(pack.get("metadata"), Mapping) else [])
    ):
        for dk in _TOTAL_DURATION_KEYS:
            if dk not in d_container:
                continue
            raw_td = d_container[dk]
            tloc = f"{d_loc}.{dk}"
            if (
                not _is_strict_finite_number(raw_td)
                or float(raw_td) <= 0.0
                or float(raw_td) > MAX_BEAT_DURATION_SEC
            ):
                findings.append(
                    StoryboardFinding(
                        gate="beat_order_and_runtime",
                        code="INVALID_TOTAL_DURATION",
                        location=tloc,
                        message=(
                            f"{dk} must be a finite positive number <= {MAX_BEAT_DURATION_SEC} "
                            f"(rejecting bool/None/NaN/Inf/<=0; got {raw_td!r})."
                        ),
                    )
                )
                continue
            td_val = _canon_float(float(raw_td), 3)
            declared_totals.append((tloc, td_val))
            if spec is not None and not (spec.min_runtime_sec <= td_val <= spec.max_runtime_sec):
                findings.append(
                    StoryboardFinding(
                        gate="beat_order_and_runtime",
                        code="TOTAL_DURATION_OUT_OF_BOUNDS",
                        location=tloc,
                        message=(
                            f"{dk} {td_val:.2f}s is outside profile '{spec.name}' bounds "
                            f"[{spec.min_runtime_sec:.1f}s, {spec.max_runtime_sec:.1f}s]."
                        ),
                    )
                )
            elif abs(td_val - total_runtime_sec) > TIME_TOLERANCE_SEC:
                findings.append(
                    StoryboardFinding(
                        gate="beat_order_and_runtime",
                        code="TOTAL_DURATION_MISMATCH",
                        location=tloc,
                        message=(
                            f"Declared {dk} ({td_val:.2f}s) does not match cumulative beat duration "
                            f"({total_runtime_sec:.2f}s ± {TIME_TOLERANCE_SEC:.2f}s)."
                        ),
                    )
                )
    if len(declared_totals) > 1:
        ref_tloc, ref_tval = declared_totals[0]
        for other_tloc, other_tval in declared_totals[1:]:
            if abs(other_tval - ref_tval) > TIME_TOLERANCE_SEC:
                findings.append(
                    StoryboardFinding(
                        gate="beat_order_and_runtime",
                        code="CONFLICTING_TOTAL_DURATION",
                        location=other_tloc,
                        message=f"Conflicting total duration values: {ref_tloc}={ref_tval:.2f}s vs {other_tloc}={other_tval:.2f}s.",
                    )
                )

    # Optional target_runtime_sec & runtime_tolerance_sec (reject explicit None too)
    runtime_tol = DEFAULT_RUNTIME_TARGET_TOLERANCE_SEC
    if "runtime_tolerance_sec" in pack:
        raw_tol = pack["runtime_tolerance_sec"]
        if not _is_strict_finite_number(raw_tol) or not (0.0 <= float(raw_tol) <= MAX_RUNTIME_TARGET_TOLERANCE_SEC):
            findings.append(
                StoryboardFinding(
                    gate="beat_order_and_runtime",
                    code="INVALID_RUNTIME_TOLERANCE",
                    location="$.runtime_tolerance_sec",
                    message=(
                        f"runtime_tolerance_sec must be a finite number in [0.0, {MAX_RUNTIME_TARGET_TOLERANCE_SEC}] "
                        f"(got {raw_tol!r})."
                    ),
                )
            )
        else:
            runtime_tol = float(raw_tol)

    validated_target: float | None = None
    if "target_runtime_sec" in pack:
        raw_tr_sec = pack["target_runtime_sec"]
        if not _is_strict_finite_number(raw_tr_sec) or float(raw_tr_sec) <= 0.0:
            findings.append(
                StoryboardFinding(
                    gate="beat_order_and_runtime",
                    code="INVALID_TARGET_RUNTIME",
                    location="$.target_runtime_sec",
                    message=f"target_runtime_sec must be a finite positive number (got {raw_tr_sec!r}).",
                )
            )
        else:
            validated_target = _canon_float(float(raw_tr_sec), 3)
            if spec is not None and not (spec.min_runtime_sec <= validated_target <= spec.max_runtime_sec):
                findings.append(
                    StoryboardFinding(
                        gate="beat_order_and_runtime",
                        code="TARGET_RUNTIME_OUT_OF_BOUNDS",
                        location="$.target_runtime_sec",
                        message=(
                            f"target_runtime_sec {validated_target:.2f}s is outside profile '{spec.name}' "
                            f"bounds [{spec.min_runtime_sec:.1f}s, {spec.max_runtime_sec:.1f}s]."
                        ),
                    )
                )
            elif abs(total_runtime_sec - validated_target) > runtime_tol:
                findings.append(
                    StoryboardFinding(
                        gate="beat_order_and_runtime",
                        code="RUNTIME_TARGET_MISMATCH",
                        location="$.target_runtime_sec",
                        message=(
                            f"Cumulative runtime {total_runtime_sec:.2f}s diverges from target_runtime_sec "
                            f"{validated_target:.2f}s by more than ±{runtime_tol:.2f}s."
                        ),
                    )
                )

    # Numeric pacing fields validation (pack root, `pacing` object, and `metadata`)
    pacing_containers: list[tuple[str, Mapping[str, Any]]] = [("$", pack)]
    if "pacing" in pack:
        if isinstance(pack["pacing"], Mapping):
            pacing_containers.append(("$.pacing", pack["pacing"]))
        else:
            findings.append(
                StoryboardFinding(
                    gate="transitions_and_continuity",
                    code="INVALID_PACING_FIELD",
                    location="$.pacing",
                    message=f"pacing must be a JSON object (got {pack['pacing']!r}).",
                )
            )
    if isinstance(pack.get("metadata"), Mapping):
        pacing_containers.append(("$.metadata", pack["metadata"]))

    for p_loc, p_map in pacing_containers:
        for cpm_k in ("cuts_per_minute", "cpm"):
            if cpm_k not in p_map:
                continue
            rv = p_map[cpm_k]
            if not _is_strict_finite_number(rv) or not (0.0 < float(rv) <= MAX_DECLARED_CPM_CEILING):
                findings.append(
                    StoryboardFinding(
                        gate="transitions_and_continuity",
                        code="INVALID_PACING_FIELD",
                        location=f"{p_loc}.{cpm_k}",
                        message=f"{cpm_k} must be a finite number in (0, {MAX_DECLARED_CPM_CEILING}] (got {rv!r}).",
                    )
                )
            else:
                v_cpm = float(rv)
                if spec is not None and v_cpm > spec.max_cuts_per_minute:
                    findings.append(
                        StoryboardFinding(
                            gate="transitions_and_continuity",
                            code="EXCESSIVE_CUT_FREQUENCY",
                            location=f"{p_loc}.{cpm_k}",
                            message=f"Declared {cpm_k} ({v_cpm:.1f}) exceeds profile ceiling ({spec.max_cuts_per_minute:.1f}).",
                        )
                    )
                elif cuts_per_min > 0.0 and abs(v_cpm - cuts_per_min) > max(0.5, cuts_per_min * 0.05):
                    findings.append(
                        StoryboardFinding(
                            gate="transitions_and_continuity",
                            code="PACING_METRIC_MISMATCH",
                            location=f"{p_loc}.{cpm_k}",
                            message=f"Declared {cpm_k} ({v_cpm:.2f}) conflicts with actual cut frequency ({cuts_per_min:.2f}).",
                        )
                    )

        if "max_cuts_per_minute" in p_map:
            rv = p_map["max_cuts_per_minute"]
            if not _is_strict_finite_number(rv) or not (0.0 < float(rv) <= MAX_DECLARED_CPM_CEILING):
                findings.append(
                    StoryboardFinding(
                        gate="transitions_and_continuity",
                        code="INVALID_PACING_FIELD",
                        location=f"{p_loc}.max_cuts_per_minute",
                        message=f"max_cuts_per_minute must be a finite number in (0, {MAX_DECLARED_CPM_CEILING}] (got {rv!r}).",
                    )
                )
            elif cuts_per_min > float(rv):
                findings.append(
                    StoryboardFinding(
                        gate="transitions_and_continuity",
                        code="EXCESSIVE_CUT_FREQUENCY",
                        location=f"{p_loc}.max_cuts_per_minute",
                        message=f"Actual cut frequency ({cuts_per_min:.2f}) exceeds declared max_cuts_per_minute ({float(rv):.2f}).",
                    )
                )

        for asl_k in ("avg_shot_length_sec", "average_shot_length_sec", "asl_sec", "mean_beat_sec"):
            if asl_k not in p_map:
                continue
            rv = p_map[asl_k]
            if not _is_strict_finite_number(rv) or not (0.0 < float(rv) <= MAX_BEAT_DURATION_SEC):
                findings.append(
                    StoryboardFinding(
                        gate="transitions_and_continuity",
                        code="INVALID_PACING_FIELD",
                        location=f"{p_loc}.{asl_k}",
                        message=f"{asl_k} must be a finite positive number <= {MAX_BEAT_DURATION_SEC} (got {rv!r}).",
                    )
                )
            elif avg_shot_len > 0.0 and abs(float(rv) - avg_shot_len) > 0.1:
                findings.append(
                    StoryboardFinding(
                        gate="transitions_and_continuity",
                        code="PACING_METRIC_MISMATCH",
                        location=f"{p_loc}.{asl_k}",
                        message=f"Declared {asl_k} ({float(rv):.2f}s) conflicts with actual avg shot length ({avg_shot_len:.2f}s).",
                    )
                )

        decl_min_b: float | None = None
        decl_max_b: float | None = None
        if "min_beat_sec" in p_map:
            rv = p_map["min_beat_sec"]
            if not _is_strict_finite_number(rv) or not (0.0 < float(rv) <= MAX_BEAT_DURATION_SEC):
                findings.append(
                    StoryboardFinding(
                        gate="transitions_and_continuity",
                        code="INVALID_PACING_FIELD",
                        location=f"{p_loc}.min_beat_sec",
                        message=f"min_beat_sec must be a finite positive number (got {rv!r}).",
                    )
                )
            else:
                decl_min_b = float(rv)
                if spec is not None and decl_min_b < spec.min_beat_sec:
                    findings.append(
                        StoryboardFinding(
                            gate="transitions_and_continuity",
                            code="INVALID_PACING_FIELD",
                            location=f"{p_loc}.min_beat_sec",
                            message=f"min_beat_sec ({decl_min_b:.2f}s) is below profile minimum ({spec.min_beat_sec:.2f}s).",
                        )
                    )
        if "max_beat_sec" in p_map:
            rv = p_map["max_beat_sec"]
            if not _is_strict_finite_number(rv) or not (0.0 < float(rv) <= MAX_BEAT_DURATION_SEC):
                findings.append(
                    StoryboardFinding(
                        gate="transitions_and_continuity",
                        code="INVALID_PACING_FIELD",
                        location=f"{p_loc}.max_beat_sec",
                        message=f"max_beat_sec must be a finite positive number (got {rv!r}).",
                    )
                )
            else:
                decl_max_b = float(rv)
        if decl_min_b is not None and decl_max_b is not None and decl_min_b > decl_max_b:
            findings.append(
                StoryboardFinding(
                    gate="transitions_and_continuity",
                    code="INVALID_PACING_FIELD",
                    location=f"{p_loc}.min_beat_sec",
                    message=f"min_beat_sec ({decl_min_b:.2f}s) cannot exceed max_beat_sec ({decl_max_b:.2f}s).",
                )
            )

        for bpm_k in ("bpm", "pacing_bpm", "tempo_bpm"):
            if bpm_k not in p_map:
                continue
            rv = p_map[bpm_k]
            if not _is_strict_finite_number(rv) or not (MIN_PACING_BPM <= float(rv) <= MAX_PACING_BPM):
                findings.append(
                    StoryboardFinding(
                        gate="transitions_and_continuity",
                        code="INVALID_PACING_FIELD",
                        location=f"{p_loc}.{bpm_k}",
                        message=f"{bpm_k} must be a finite number in [{MIN_PACING_BPM}, {MAX_PACING_BPM}] (got {rv!r}).",
                    )
                )

        for cnt_k in ("beat_count", "total_beats", "shot_count"):
            if cnt_k not in p_map:
                continue
            rv = p_map[cnt_k]
            if not _is_strict_int(rv) or rv != total_beats:
                findings.append(
                    StoryboardFinding(
                        gate="beat_order_and_runtime",
                        code="BEAT_COUNT_MISMATCH",
                        location=f"{p_loc}.{cnt_k}",
                        message=f"{cnt_k} must be strict integer {total_beats} matching len(beats) (got {rv!r}).",
                    )
                )

    runtime_extras = {
        "avg_shot_length_sec": avg_shot_len,
        "cuts_per_minute": cuts_per_min,
        "fps": beat_fps_ref,
    }
    return canonical_beats, total_runtime_sec, validated_target, runtime_extras


# ---------------------------------------------------------------------------
# Gate 5: Mandatory "Made with AI" Disclosure
# ---------------------------------------------------------------------------

def _check_mandatory_ai_disclosure(
    pack: Mapping[str, Any],
    findings: list[StoryboardFinding],
) -> dict[str, Any]:
    """Require explicit genuine Latin ASCII 'Made with AI' disclosure label."""
    for kv_path, raw_key, val in _iter_kv(pack):
        k_low = re.sub(r"[\s\-]+", "_", _fold_storyboard_text(raw_key).strip().lower())
        if k_low in audio_spec._REQUIRED_TRUE_DISCLOSURE_FLAGS and val is not True:
            findings.append(
                StoryboardFinding(
                    gate="mandatory_ai_disclosure",
                    code="MADE_WITH_AI_DISABLED",
                    location=kv_path,
                    message=f"{raw_key} must be strictly boolean true when present (got {val!r}).",
                )
            )
        elif k_low in audio_spec._FORBIDDEN_TRUE_DISCLOSURE_FLAGS and audio_spec._is_truthy_forbidden_flag(val):
            findings.append(
                StoryboardFinding(
                    gate="mandatory_ai_disclosure",
                    code="MADE_WITH_AI_DISABLED",
                    location=kv_path,
                    message=f"Forbidden disclosure-suppression flag enabled: {raw_key}={val!r}.",
                )
            )

    for loc, raw_val in _iter_strings(pack):
        if raw_val.strip() and (
            audio_spec._has_negated_ai_disclosure(raw_val)
            or audio_spec._has_negated_ai_disclosure(_fold_storyboard_text(raw_val))
        ):
            findings.append(
                StoryboardFinding(
                    gate="mandatory_ai_disclosure",
                    code="DISCLOSURE_NEGATED",
                    location=loc,
                    message="Pack text negates the mandatory 'Made with AI' disclosure.",
                )
            )

    candidates: list[tuple[str, Any]] = []
    for top_k in ("ai_disclosure", "visual_disclosure", "disclosure"):
        if top_k in pack:
            val = pack[top_k]
            if isinstance(val, Mapping):
                for inner_k in ("statement", "text", "label", "notice", "ai_disclosure", "visual_disclosure"):
                    if inner_k in val:
                        candidates.append((f"$.{top_k}.{inner_k}", val[inner_k]))
            else:
                candidates.append((f"$.{top_k}", val))
    meta = pack.get("metadata")
    if isinstance(meta, Mapping):
        for mk in ("ai_disclosure", "visual_disclosure", "disclosure"):
            if mk in meta:
                val = meta[mk]
                if isinstance(val, Mapping):
                    for inner_k in ("statement", "text", "label", "notice", "ai_disclosure", "visual_disclosure"):
                        if inner_k in val:
                            candidates.append((f"$.metadata.{mk}.{inner_k}", val[inner_k]))
                else:
                    candidates.append((f"$.metadata.{mk}", val))

    verified_statement = ""
    verified_location = ""
    for cand_loc, cand_val in candidates:
        if (
            isinstance(cand_val, str)
            and not _has_storyboard_obfuscation(cand_val)
            and audio_spec.has_genuine_made_with_ai_disclosure(cand_val)
        ):
            verified_statement = cand_val.strip()
            verified_location = cand_loc
            break

    if not verified_statement:
        findings.append(
            StoryboardFinding(
                gate="mandatory_ai_disclosure",
                code="MISSING_MADE_WITH_AI_DISCLOSURE",
                location="$.ai_disclosure",
                message=(
                    "Explicit 'ai_disclosure' containing genuine Latin ASCII 'Made with AI' is required "
                    "(homoglyph/ZWSP/combining-mark/BiDi/negation spoofing rejected)."
                ),
            )
        )

    ok = bool(verified_statement) and not any(
        f.gate == "mandatory_ai_disclosure" and f.severity == "error" for f in findings
    )
    return {
        "location": verified_location or None,
        "made_with_ai": ok,
        "statement": verified_statement,
        "verified": ok,
    }


# ---------------------------------------------------------------------------
# Gate 6: Zero AI Voice Provenance Guard (FAIL-CLOSED)
# ---------------------------------------------------------------------------

def _check_zero_ai_voice_provenance(
    pack: Mapping[str, Any],
    findings: list[StoryboardFinding],
) -> dict[str, Any]:
    """Require voice_mode in {'human_nico', 'captions_only'} and reject any AI voice/TTS/clone string."""
    voice_containers: list[tuple[str, Mapping[str, Any]]] = [("$", pack)]
    for sub_k in ("voice_provenance", "voice", "audio", "metadata"):
        sub_v = pack.get(sub_k)
        if isinstance(sub_v, Mapping):
            voice_containers.append((f"$.{sub_k}", sub_v))

    mode_hits: list[tuple[str, Any]] = []
    if "voice_mode" in pack:
        mode_hits.append(("$.voice_mode", pack["voice_mode"]))
    for c_loc, c_map in voice_containers[1:]:
        for mk in ("voice_mode", "mode"):
            if mk in c_map and not isinstance(c_map[mk], Mapping):
                if c_loc == "$.metadata" and mk == "mode":
                    continue
                mode_hits.append((f"{c_loc}.{mk}", c_map[mk]))

    valid_modes: list[str] = []
    if not mode_hits:
        findings.append(
            StoryboardFinding(
                gate="zero_ai_voice_provenance",
                code="MISSING_VOICE_MODE",
                location="$.voice_mode",
                message="Required 'voice_mode' is missing; allowed values ONLY: 'human_nico' or 'captions_only'.",
            )
        )
    else:
        for m_loc, raw_mode in mode_hits:
            if not isinstance(raw_mode, str) or not raw_mode.strip():
                findings.append(
                    StoryboardFinding(
                        gate="zero_ai_voice_provenance",
                        code="DISALLOWED_VOICE_MODE",
                        location=m_loc,
                        message=f"voice_mode must be 'human_nico' or 'captions_only' (got {raw_mode!r}).",
                    )
                )
                continue
            if _has_storyboard_obfuscation(raw_mode, allow_whitespace_controls=False):
                findings.append(
                    StoryboardFinding(
                        gate="zero_ai_voice_provenance",
                        code="SPOOFED_VOICE_MODE",
                        location=m_loc,
                        message=f"voice_mode contains forbidden obfuscated/confusable/control characters: {raw_mode!r}.",
                    )
                )
                continue
            stripped = raw_mode.strip()
            if stripped not in ALLOWED_VOICE_MODES:
                findings.append(
                    StoryboardFinding(
                        gate="zero_ai_voice_provenance",
                        code="DISALLOWED_VOICE_MODE",
                        location=m_loc,
                        message=f"Disallowed voice_mode {raw_mode!r}; allowed values ONLY: 'human_nico' or 'captions_only'.",
                    )
                )
                continue
            valid_modes.append(stripped)

        if len(set(valid_modes)) > 1:
            findings.append(
                StoryboardFinding(
                    gate="zero_ai_voice_provenance",
                    code="CONFLICTING_VOICE_MODE",
                    location="$.voice_mode",
                    message=f"Conflicting voice_mode declarations in pack: {sorted(set(valid_modes))}.",
                )
            )

    effective_voice_mode: str | None = valid_modes[0] if len(set(valid_modes)) == 1 else None
    synthetic_flag_seen = False
    synthetic_flag_false = True

    # Global key/value scan for forbidden AI voice flags, engines, providers, policy disables & strict voice fields
    for kv_path, raw_key, val in _iter_kv(pack):
        k_low = re.sub(r"[\s\-]+", "_", _fold_storyboard_text(raw_key).strip().lower())
        if k_low in audio_spec._FORBIDDEN_VOICE_FLAG_KEYS:
            if k_low == "synthetic_voice_used":
                synthetic_flag_seen = True
                if val is not False:
                    synthetic_flag_false = False
                    findings.append(
                        StoryboardFinding(
                            gate="zero_ai_voice_provenance",
                            code="SYNTHETIC_VOICE_FLAG_VIOLATION",
                            location=kv_path,
                            message=f"synthetic_voice_used must be strictly boolean false (got {val!r}).",
                        )
                    )
                continue
            if audio_spec._is_truthy_forbidden_flag(val):
                findings.append(
                    StoryboardFinding(
                        gate="zero_ai_voice_provenance",
                        code="FORBIDDEN_AI_VOICE_FLAG",
                        location=kv_path,
                        message=f"Forbidden AI voice / TTS / voice-clone field enabled: {raw_key}={val!r}.",
                    )
                )
            continue

        if k_low in _ALWAYS_FORBIDDEN_ENGINE_KEYS:
            if isinstance(val, str) and val.strip():
                hit = _scan_storyboard_text_for_ai_voice(val, allow_policy_negation=False, strict_voice_field=True)
                if hit:
                    findings.append(
                        StoryboardFinding(
                            gate="zero_ai_voice_provenance",
                            code="AI_VOICE_METADATA_FORBIDDEN",
                            location=kv_path,
                            message=(
                                f"Forbidden AI voice / TTS engine indicator ({hit!r}) in {raw_key!r}: {val!r}."
                            ),
                        )
                    )
                    continue
            if audio_spec._is_truthy_forbidden_flag(val):
                findings.append(
                    StoryboardFinding(
                        gate="zero_ai_voice_provenance",
                        code="FORBIDDEN_AI_VOICE_ENGINE",
                        location=kv_path,
                        message=f"Forbidden TTS/voice synthesis engine field populated: {raw_key}={val!r}.",
                    )
                )
            continue

        if k_low in audio_spec._REQUIRED_TRUE_VOICE_POLICY_KEYS and val is not True:
            findings.append(
                StoryboardFinding(
                    gate="zero_ai_voice_provenance",
                    code="ZERO_AI_VOICE_POLICY_DISABLED",
                    location=kv_path,
                    message=f"Policy field {raw_key!r} must be strictly boolean true when present (got {val!r}).",
                )
            )
            continue

        if k_low in _VOICE_PROVIDER_SOURCE_KEYS:
            if isinstance(val, str) and val.strip():
                hit = _scan_storyboard_text_for_ai_voice(val, allow_policy_negation=False, strict_voice_field=True)
                if hit:
                    findings.append(
                        StoryboardFinding(
                            gate="zero_ai_voice_provenance",
                            code="AI_VOICE_METADATA_FORBIDDEN",
                            location=kv_path,
                            message=(
                                f"Forbidden AI voice / TTS / synthetic narrator indicator ({hit!r}) in {raw_key!r}: {val!r}."
                            ),
                        )
                    )
                elif effective_voice_mode == "captions_only":
                    if (
                        _has_storyboard_obfuscation(val)
                        or _fold_storyboard_text(val).strip().lower() not in _CAPTIONS_ONLY_ALLOWED_PROVIDER_VALS
                    ):
                        findings.append(
                            StoryboardFinding(
                                gate="zero_ai_voice_provenance",
                                code="CAPTIONS_ONLY_DIALOGUE_FORBIDDEN",
                                location=kv_path,
                                message=(
                                    f"voice_mode='captions_only' forbids active voice provider/source "
                                    f"{raw_key}={val!r}."
                                ),
                            )
                        )
                elif _has_storyboard_obfuscation(val):
                    findings.append(
                        StoryboardFinding(
                            gate="zero_ai_voice_provenance",
                            code="AI_VOICE_METADATA_FORBIDDEN",
                            location=kv_path,
                            message=f"Obfuscated characters forbidden in {raw_key!r}: {val!r}.",
                        )
                    )
            elif val is not None and audio_spec._is_truthy_forbidden_flag(val):
                findings.append(
                    StoryboardFinding(
                        gate="zero_ai_voice_provenance",
                        code=(
                            "CAPTIONS_ONLY_DIALOGUE_FORBIDDEN"
                            if effective_voice_mode == "captions_only"
                            else "AI_VOICE_METADATA_FORBIDDEN"
                        ),
                        location=kv_path,
                        message=f"Invalid non-string value for voice source field {raw_key!r}: {val!r}.",
                    )
                )
            continue

        if k_low in audio_spec._STRICT_VOICE_IDENTITY_KEYS and isinstance(val, str) and val.strip():
            hit = _scan_storyboard_text_for_ai_voice(val, allow_policy_negation=False, strict_voice_field=True)
            if hit:
                findings.append(
                    StoryboardFinding(
                        gate="zero_ai_voice_provenance",
                        code="AI_VOICE_METADATA_FORBIDDEN",
                        location=kv_path,
                        message=(
                            f"Forbidden AI voice / TTS / synthetic narrator indicator ({hit!r}) in {raw_key!r}: {val!r}."
                        ),
                    )
                )

    # Mode-specific provenance checks
    validated_recorded_by: str | None = None
    beats_seq = (
        pack.get("beats")
        if isinstance(pack.get("beats"), Sequence) and not isinstance(pack.get("beats"), (str, bytes, bytearray))
        else ()
    )
    if effective_voice_mode == "human_nico":
        prov_hits: list[tuple[str, Any]] = []
        for c_loc, c_map in voice_containers:
            for rk in sorted(c_map.keys(), key=lambda x: str(x)):
                rk_low = re.sub(r"[\s\-]+", "_", _fold_storyboard_text(str(rk)).strip().lower())
                if rk_low in _HUMAN_PROVENANCE_KEYS:
                    prov_hits.append((f"{c_loc}.{rk}", c_map[rk]))
        for b_idx, beat in enumerate(beats_seq):
            if not isinstance(beat, Mapping):
                continue
            for rk in sorted(beat.keys(), key=lambda x: str(x)):
                rk_low = re.sub(r"[\s\-]+", "_", _fold_storyboard_text(str(rk)).strip().lower())
                if rk_low in _HUMAN_PROVENANCE_KEYS and beat[rk] is not None:
                    prov_hits.append((f"$.beats[{b_idx}].{rk}", beat[rk]))

        if not prov_hits:
            findings.append(
                StoryboardFinding(
                    gate="zero_ai_voice_provenance",
                    code="MISSING_HUMAN_PROVENANCE",
                    location="$.recorded_by",
                    message=(
                        "voice_mode='human_nico' requires non-empty human recording provenance "
                        "(e.g. 'recorded_by' matching Nico Pez)."
                    ),
                )
            )
        else:
            for r_loc, r_val in prov_hits:
                if isinstance(r_val, str) and r_val.strip():
                    ai_hit = _scan_storyboard_text_for_ai_voice(
                        r_val, allow_policy_negation=False, strict_voice_field=True
                    )
                    if ai_hit:
                        findings.append(
                            StoryboardFinding(
                                gate="zero_ai_voice_provenance",
                                code="AI_VOICE_METADATA_FORBIDDEN",
                                location=r_loc,
                                message=(
                                    f"Forbidden AI voice / TTS indicator ({ai_hit!r}) in human provenance "
                                    f"field: {r_val!r}."
                                ),
                            )
                        )
                        continue
                ok_nico, nico_err = audio_spec._has_genuine_nico_provenance(r_val)
                if not ok_nico or (isinstance(r_val, str) and _has_storyboard_obfuscation(r_val)):
                    findings.append(
                        StoryboardFinding(
                            gate="zero_ai_voice_provenance",
                            code="INVALID_HUMAN_PROVENANCE",
                            location=r_loc,
                            message=nico_err or "Invalid or obfuscated human recording provenance for 'human_nico'.",
                        )
                    )
                elif validated_recorded_by is None:
                    validated_recorded_by = str(r_val).strip()
    elif effective_voice_mode == "captions_only":
        for c_loc, c_map in voice_containers:
            if "dialogue_tracks" in c_map:
                dt_val = c_map["dialogue_tracks"]
                if not _is_strict_int(dt_val) or dt_val != 0:
                    findings.append(
                        StoryboardFinding(
                            gate="zero_ai_voice_provenance",
                            code="CAPTIONS_ONLY_DIALOGUE_FORBIDDEN",
                            location=f"{c_loc}.dialogue_tracks",
                            message=f"voice_mode='captions_only' requires dialogue_tracks == 0 (got {dt_val!r}).",
                        )
                    )
            for ck in sorted(c_map.keys(), key=lambda x: str(x)):
                ck_low = re.sub(r"[\s\-]+", "_", _fold_storyboard_text(str(ck)).strip().lower())
                cv = c_map[ck]
                if ck_low in ("has_speech", "spoken", "has_dialogue", "voice_present"):
                    if audio_spec._is_truthy_forbidden_flag(cv):
                        findings.append(
                            StoryboardFinding(
                                gate="zero_ai_voice_provenance",
                                code="CAPTIONS_ONLY_DIALOGUE_FORBIDDEN",
                                location=f"{c_loc}.{ck}",
                                message=f"voice_mode='captions_only' forbids {ck}={cv!r}.",
                            )
                        )
                elif ck_low in _HUMAN_PROVENANCE_KEYS and cv is not None:
                    if isinstance(cv, str):
                        if (
                            _has_storyboard_obfuscation(cv)
                            or _fold_storyboard_text(cv).strip().lower() not in _CAPTIONS_ONLY_ALLOWED_PROVIDER_VALS
                        ):
                            findings.append(
                                StoryboardFinding(
                                    gate="zero_ai_voice_provenance",
                                    code="CAPTIONS_ONLY_DIALOGUE_FORBIDDEN",
                                    location=f"{c_loc}.{ck}",
                                    message=f"voice_mode='captions_only' forbids spoken narrator/recorder {ck}={cv!r}.",
                                )
                            )
                    elif audio_spec._is_truthy_forbidden_flag(cv):
                        findings.append(
                            StoryboardFinding(
                                gate="zero_ai_voice_provenance",
                                code="CAPTIONS_ONLY_DIALOGUE_FORBIDDEN",
                                location=f"{c_loc}.{ck}",
                                message=f"voice_mode='captions_only' forbids spoken narrator/recorder {ck}={cv!r}.",
                            )
                        )
        for b_idx, beat in enumerate(beats_seq):
            if not isinstance(beat, Mapping):
                continue
            for bk in sorted(beat.keys(), key=lambda x: str(x)):
                bk_low = re.sub(r"[\s\-]+", "_", _fold_storyboard_text(str(bk)).strip().lower())
                bv = beat[bk]
                if bk_low in _CAPTIONS_ONLY_FORBIDDEN_BEAT_KEYS and audio_spec._is_truthy_forbidden_flag(bv):
                    findings.append(
                        StoryboardFinding(
                            gate="zero_ai_voice_provenance",
                            code="CAPTIONS_ONLY_DIALOGUE_FORBIDDEN",
                            location=f"$.beats[{b_idx}].{bk}",
                            message=f"voice_mode='captions_only' forbids spoken beat field {bk!r}.",
                        )
                    )
                elif bk_low in _HUMAN_PROVENANCE_KEYS and bv is not None:
                    if isinstance(bv, str):
                        if (
                            _has_storyboard_obfuscation(bv)
                            or _fold_storyboard_text(bv).strip().lower() not in _CAPTIONS_ONLY_ALLOWED_PROVIDER_VALS
                        ):
                            findings.append(
                                StoryboardFinding(
                                    gate="zero_ai_voice_provenance",
                                    code="CAPTIONS_ONLY_DIALOGUE_FORBIDDEN",
                                    location=f"$.beats[{b_idx}].{bk}",
                                    message=f"voice_mode='captions_only' forbids beat speaker/narrator {bk}={bv!r}.",
                                )
                            )
                    elif audio_spec._is_truthy_forbidden_flag(bv):
                        findings.append(
                            StoryboardFinding(
                                gate="zero_ai_voice_provenance",
                                code="CAPTIONS_ONLY_DIALOGUE_FORBIDDEN",
                                location=f"$.beats[{b_idx}].{bk}",
                                message=f"voice_mode='captions_only' forbids beat speaker/narrator {bk}={bv!r}.",
                            )
                        )

    # Global string audit for AI voice / TTS / synthetic narrator / voice clone (NFKC + homoglyph + ZWSP + Mn/Me + squared)
    for loc, raw_val in _iter_strings(pack):
        if not raw_val.strip():
            continue
        leaf_key = loc.rsplit(".", 1)[-1]
        leaf_key_norm = re.sub(r"\[\d+\]$", "", leaf_key)
        leaf_key_low = re.sub(r"[\s\-]+", "_", _fold_storyboard_text(leaf_key_norm).strip().lower())
        if leaf_key_low in ("sha256", "expected_sha256", "report_sha256", "source_sha256") and _SHA256_HEX_RE.match(
            raw_val.strip()
        ):
            continue
        in_beat_or_credit = (".beats[" in loc) or (".credits[" in loc)
        allow_neg = (not in_beat_or_credit) and (leaf_key_low in audio_spec._POLICY_NEGATION_ELIGIBLE_KEYS)
        hit = _scan_storyboard_text_for_ai_voice(raw_val, allow_policy_negation=allow_neg, strict_voice_field=False)
        if hit:
            findings.append(
                StoryboardFinding(
                    gate="zero_ai_voice_provenance",
                    code="AI_VOICE_REFERENCE_DETECTED",
                    location=loc,
                    message=(
                        f"Forbidden AI voice / TTS / synthetic narrator / voice-clone indicator ({hit!r}) detected."
                    ),
                )
            )

    gate_passed = not any(
        f.gate == "zero_ai_voice_provenance" and f.severity == "error" for f in findings
    )
    return {
        "recorded_by": validated_recorded_by,
        "synthetic_voice_used": False if (not synthetic_flag_seen or synthetic_flag_false) else True,
        "voice_mode": effective_voice_mode,
        "zero_ai_voice_verified": gate_passed,
    }


# ---------------------------------------------------------------------------
# Gate 7: Canon v7.1, Brand Separation & Hygiene (FAIL-CLOSED)
# ---------------------------------------------------------------------------

def _check_canon_v7_1_pack(
    pack: Mapping[str, Any],
    findings: list[StoryboardFinding],
) -> None:
    """Enforce Canon v7.1 across pack title, synopsis, notes, beats, captions & continuity cues."""
    if "canon_version" in pack:
        raw_cv = pack["canon_version"]
        if (
            not isinstance(raw_cv, str)
            or _has_storyboard_obfuscation(raw_cv, allow_whitespace_controls=False)
            or _fold_storyboard_text(raw_cv).strip().lower() != "v7.1"
        ):
            findings.append(
                StoryboardFinding(
                    gate="canon_v7_1",
                    code="CANON_VERSION_MISMATCH",
                    location="$.canon_version",
                    message=f"canon_version must be 'v7.1' (got {raw_cv!r}).",
                )
            )

    for kv_path, raw_key, val in _iter_kv(pack):
        k_folded = _fold_storyboard_text(raw_key).strip()
        k_low = re.sub(r"[\s\-]+", "_", k_folded.lower())
        k_snake = re.sub(r"[\s\-]+", "_", re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", k_folded).lower())
        padded_k = f"_{k_snake}_"

        if k_low in festival_bundle._FORBIDDEN_SECRET_KEY_NAMES or any(
            k_low.endswith(suf) for suf in festival_bundle._FORBIDDEN_SECRET_KEY_SUFFIXES
        ):
            findings.append(
                StoryboardFinding(
                    gate="canon_v7_1",
                    code="SECRET_KEY_FORBIDDEN",
                    location=kv_path,
                    message=f"Forbidden secret-bearing key name {raw_key!r} is not allowed in storyboard pack.",
                )
            )
            continue

        if any(f"_{tok}_" in padded_k for tok in audio_spec._FORBIDDEN_STORE_KEY_TOKENS):
            findings.append(
                StoryboardFinding(
                    gate="canon_v7_1",
                    code="STORE_NAME_LEAK",
                    location=kv_path,
                    message=f"Forbidden store/marketplace key name {raw_key!r} is not allowed.",
                )
            )
        if any(f"_{tok}_" in padded_k for tok in audio_spec._FORBIDDEN_BRAND_KEY_TOKENS):
            findings.append(
                StoryboardFinding(
                    gate="canon_v7_1",
                    code="BRAND_SEPARATION_LEAK",
                    location=kv_path,
                    message=f"Forbidden GoalChain/Solana/mainnet/crypto key name {raw_key!r} is not allowed.",
                )
            )
        if any(f"_{tok}_" in padded_k for tok in audio_spec._FORBIDDEN_INVESTMENT_KEY_TOKENS):
            findings.append(
                StoryboardFinding(
                    gate="canon_v7_1",
                    code="INVESTMENT_LANGUAGE_FORBIDDEN",
                    location=kv_path,
                    message=f"Forbidden investment/revenue-share key name {raw_key!r} is not allowed.",
                )
            )

        if k_low in festival_bundle._EXPLICIT_CHAPTER_COUNT_KEYS or k_low == "chapters":
            if isinstance(val, Sequence) and not isinstance(val, (str, bytes, bytearray)):
                if len(val) != CANON_CHAPTER_COUNT:
                    findings.append(
                        StoryboardFinding(
                            gate="canon_v7_1",
                            code="CANON_CHAPTER_COUNT_DRIFT",
                            location=kv_path,
                            message=f"Canon v7.1 requires exactly {CANON_CHAPTER_COUNT} chapters (got {len(val)}).",
                        )
                    )
            elif not _is_strict_int(val) or val != CANON_CHAPTER_COUNT:
                findings.append(
                    StoryboardFinding(
                        gate="canon_v7_1",
                        code="CANON_CHAPTER_COUNT_DRIFT",
                        location=kv_path,
                        message=f"Canon v7.1 requires exactly {CANON_CHAPTER_COUNT} chapters (got {val!r}).",
                    )
                )

        if k_low in _EXTRA_EPILOGUE_BOOL_KEYS and val is not True:
            findings.append(
                StoryboardFinding(
                    gate="canon_v7_1",
                    code="CANON_CHAPTER_COUNT_DRIFT",
                    location=kv_path,
                    message=f"Canon v7.1 requires 15 chapters + epilogue; {raw_key!r} must be strictly true (got {val!r}).",
                )
            )

        if k_low in _EXTRA_EPILOGUE_COUNT_KEYS and (not _is_strict_int(val) or val != 1):
            findings.append(
                StoryboardFinding(
                    gate="canon_v7_1",
                    code="CANON_CHAPTER_COUNT_DRIFT",
                    location=kv_path,
                    message=f"Canon v7.1 requires exactly 1 epilogue; {raw_key!r} must be strict integer 1 (got {val!r}).",
                )
            )

        if k_low in festival_bundle._EXPLICIT_LAUNCH_DATE_KEYS:
            if (
                isinstance(val, bool)
                or (isinstance(val, int) and val != 2027)
                or (
                    isinstance(val, str)
                    and (
                        _has_storyboard_obfuscation(val, allow_whitespace_controls=False)
                        or _fold_storyboard_text(val).strip() != CANON_RELEASE_YEAR
                    )
                )
                or (val is not None and not isinstance(val, (int, str)))
            ):
                findings.append(
                    StoryboardFinding(
                        gate="canon_v7_1",
                        code="EXACT_LAUNCH_DATE",
                        location=kv_path,
                        message=f"Public launch year must be '2027' only (got {val!r}).",
                    )
                )

        if k_low in festival_bundle._EXPLICIT_LAUNCH_PRICE_KEYS:
            if not _is_strict_finite_number(val) or abs(float(val) - CANON_LAUNCH_PRICE_USD) > 1e-6:
                findings.append(
                    StoryboardFinding(
                        gate="canon_v7_1",
                        code="CANON_PRICING_DRIFT",
                        location=kv_path,
                        message=f"Canon v7.1 launch price must be ${CANON_LAUNCH_PRICE_USD:.2f} (got {val!r}).",
                    )
                )
        if k_low in festival_bundle._EXPLICIT_REGULAR_PRICE_KEYS:
            if not _is_strict_finite_number(val) or abs(float(val) - CANON_REGULAR_PRICE_USD) > 1e-6:
                findings.append(
                    StoryboardFinding(
                        gate="canon_v7_1",
                        code="CANON_PRICING_DRIFT",
                        location=kv_path,
                        message=f"Canon v7.1 regular price must be ${CANON_REGULAR_PRICE_USD:.2f} (got {val!r}).",
                    )
                )

    rule_code_map = {
        "CANON-KORA-RELATION": "KORA_SISTER_DRIFT",
        "CANON-NO-EXACT-DATE": "EXACT_LAUNCH_DATE",
        "CANON-NO-STORE-NAMES": "STORE_NAME_LEAK",
        "CANON-BRAND-SEPARATION": "BRAND_SEPARATION_LEAK",
        "CANON-LEGACY-NAMES": "LEGACY_CANON_NAME",
        "CANON-PRICING": "CANON_PRICING_DRIFT",
        "CANON-CHAPTER-COUNT": "CANON_CHAPTER_COUNT_DRIFT",
    }

    for loc, raw_val in _iter_strings(pack):
        if not raw_val.strip():
            continue
        leaf_key = loc.rsplit(".", 1)[-1].lower()
        if leaf_key in ("sha256", "expected_sha256", "report_sha256", "source_sha256") and _SHA256_HEX_RE.match(
            raw_val.strip()
        ):
            continue
        if (
            leaf_key in _PACK_TIMESTAMP_KEYS
            and loc in (f"$.{leaf_key}", f"$.metadata.{leaf_key}")
            and not _has_storyboard_obfuscation(raw_val, allow_whitespace_controls=False)
        ):
            try:
                _parse_utc_iso_timestamp(raw_val)
            except StoryboardPackError:
                pass
            else:
                continue

        folded = _fold_storyboard_text(raw_val)

        if festival_bundle._PRAGMA_BYPASS_RE.search(folded):
            findings.append(
                StoryboardFinding(
                    gate="canon_v7_1",
                    code="PRAGMA_BYPASS_FORBIDDEN",
                    location=loc,
                    message="canon-lint ignore pragmas are forbidden inside storyboard packs.",
                )
            )
            continue

        for desc, pat in festival_bundle._SECRET_PATTERNS:
            if pat.search(raw_val) or pat.search(folded):
                findings.append(
                    StoryboardFinding(
                        gate="canon_v7_1",
                        code="SECRET_PATTERN_DETECTED",
                        location=loc,
                        message=f"Forbidden secret-like pattern detected ({desc}).",
                    )
                )
                break

        m_ph = (
            festival_bundle._PLACEHOLDER_CI_RE.search(folded)
            or festival_bundle._TODO_UPPER_RE.search(folded)
            or festival_bundle._TODO_MARKED_RE.search(folded)
            or festival_bundle._BRACKET_PLACEHOLDER_RE.search(folded)
        )
        if m_ph:
            findings.append(
                StoryboardFinding(
                    gate="canon_v7_1",
                    code="PLACEHOLDER_DETECTED",
                    location=loc,
                    message=f"Unresolved placeholder token {m_ph.group(0)!r} is forbidden.",
                )
            )

        seen_field_codes: set[tuple[str, str]] = set()
        variants = [raw_val] if folded == raw_val else [raw_val, folded]
        for variant in variants:
            for finding in canon_lint.lint_text(
                variant,
                file_label=loc,
                profile="book-public",
                require_ai_disclosure=False,
            ):
                mapped = rule_code_map.get(finding.rule_id)
                if mapped:
                    sig = (mapped, _fold_storyboard_text(finding.match).lower())
                    if sig not in seen_field_codes:
                        seen_field_codes.add(sig)
                        findings.append(
                            StoryboardFinding(
                                gate="canon_v7_1",
                                code=mapped,
                                location=loc,
                                message=finding.message,
                            )
                        )

        for m_kc in canon_continuity_qc.KORA_CHEN_RE.finditer(folded):
            pre_win = folded[max(0, m_kc.start() - 48) : m_kc.start()]
            if not canon_continuity_qc.KORA_NAME_NEGATION_RE.search(pre_win):
                findings.append(
                    StoryboardFinding(
                        gate="canon_v7_1",
                        code="KORA_SISTER_DRIFT",
                        location=loc,
                        message=f"Canon v7.1 violation: Kora's surname is Vega, never Chen ({m_kc.group(0)!r}).",
                    )
                )
                seen_field_codes.add(("KORA_SISTER_DRIFT", m_kc.group(0).lower()))
                break

        if not any(code == "KORA_SISTER_DRIFT" for code, _ in seen_field_codes):
            for m_kb in canon_continuity_qc.KORA_BROTHER_MILEO_EXTRA_RE.finditer(folded):
                pre_win = folded[max(0, m_kb.start() - 55) : m_kb.start()]
                if not canon_continuity_qc._KORA_REL_NEGATION_PREFIX_RE.search(pre_win):
                    findings.append(
                        StoryboardFinding(
                            gate="canon_v7_1",
                            code="KORA_SISTER_DRIFT",
                            location=loc,
                            message="Kora Vega is Mileo Chen's partner, never his sibling.",
                        )
                    )
                    seen_field_codes.add(("KORA_SISTER_DRIFT", m_kb.group(0).lower()))
                    break

        if not any(code == "KORA_SISTER_DRIFT" for code, _ in seen_field_codes):
            for m_ms in _EXTRA_KORA_MILEO_SISTER_RE.finditer(folded):
                pre_win = folded[max(0, m_ms.start() - 55) : m_ms.start()]
                if canon_continuity_qc._KORA_REL_NEGATION_PREFIX_RE.search(pre_win):
                    continue
                matched_low = m_ms.group(0).lower()
                if "mileo" in matched_low or "mileo" in folded.lower() or canon_lint.KORA_CONTEXT_RE.search(folded):
                    findings.append(
                        StoryboardFinding(
                            gate="canon_v7_1",
                            code="KORA_SISTER_DRIFT",
                            location=loc,
                            message=(
                                f"Canon v7.1 violation ({m_ms.group(0)!r}): Kora Vega is Mileo Chen's partner, "
                                "never his sister/sibling."
                            ),
                        )
                    )
                    seen_field_codes.add(("KORA_SISTER_DRIFT", matched_low))
                    break

        if not any(code == "EXACT_LAUNCH_DATE" for code, _ in seen_field_codes):
            for dpat in canon_continuity_qc.LAUNCH_DATE_PATTERNS:
                m_date = dpat.search(folded)
                if m_date:
                    findings.append(
                        StoryboardFinding(
                            gate="canon_v7_1",
                            code="EXACT_LAUNCH_DATE",
                            location=loc,
                            message=(
                                f"Forbidden exact/non-2027 launch date ({m_date.group(0)!r}); "
                                "public copy must use '2027' only."
                            ),
                        )
                    )
                    break

        if not any(code == "STORE_NAME_LEAK" for code, _ in seen_field_codes):
            m_store_split = audio_spec._PUNCT_SPLIT_STORE_RE.search(folded)
            m_store_extra = _EXTRA_STORE_MARKETPLACE_RE.search(folded)
            if m_store_split or m_store_extra:
                store_match = m_store_split.group(1) if m_store_split else m_store_extra.group(0)
                findings.append(
                    StoryboardFinding(
                        gate="canon_v7_1",
                        code="STORE_NAME_LEAK",
                        location=loc,
                        message=f"Forbidden store/marketplace name ({store_match!r}).",
                    )
                )

        if not any(code == "BRAND_SEPARATION_LEAK" for code, _ in seen_field_codes):
            m_brand = (
                canon_continuity_qc.EXTRA_BRAND_SEPARATION_CI_RE.search(folded)
                or festival_bundle._WALLET_TERM_RE.search(folded)
                or audio_spec._PUNCT_SPLIT_BRAND_RE.search(folded)
                or _EXTRA_BRAND_SEPARATION_RE.search(folded)
            )
            if m_brand:
                findings.append(
                    StoryboardFinding(
                        gate="canon_v7_1",
                        code="BRAND_SEPARATION_LEAK",
                        location=loc,
                        message=(
                            f"Strict brand-separation violation ({m_brand.group(0)!r}): "
                            "Fractured Code storyboards must contain zero GoalChain/Solana/mainnet/crypto/token/wallet leaks."
                        ),
                    )
                )

        for m_prem in audio_spec._PREMATURE_LAUNCH_CLAIM_RE.finditer(folded):
            pre_win = folded[max(0, m_prem.start() - 48) : m_prem.start()]
            if (
                _has_storyboard_obfuscation(raw_val)
                or audio_spec._DOUBLE_NEGATION_EVASION_RE.search(pre_win)
                or not audio_spec._PREMATURE_CLAIM_NEGATION_RE.search(pre_win)
            ):
                findings.append(
                    StoryboardFinding(
                        gate="canon_v7_1",
                        code="PREMATURE_LAUNCH_CLAIM",
                        location=loc,
                        message=f"Forbidden premature launch/pre-order claim ({m_prem.group(1)!r}).",
                    )
                )
                break

        m_inv = (
            festival_bundle._INVESTMENT_CLAIM_RE.search(folded)
            or audio_spec._EXTRA_INVESTMENT_CLAIM_RE.search(folded)
        )
        if m_inv:
            findings.append(
                StoryboardFinding(
                    gate="canon_v7_1",
                    code="INVESTMENT_LANGUAGE_FORBIDDEN",
                    location=loc,
                    message=f"Investment / revenue-share language ({m_inv.group(0)!r}) is strictly forbidden.",
                )
            )

        if not any(code == "CANON_CHAPTER_COUNT_DRIFT" for code, _ in seen_field_codes):
            m_ov = canon_continuity_qc.CHAPTER_OVERFLOW_RE.search(folded)
            if m_ov:
                findings.append(
                    StoryboardFinding(
                        gate="canon_v7_1",
                        code="CANON_CHAPTER_COUNT_DRIFT",
                        location=loc,
                        message=f"Out-of-range chapter reference ({m_ov.group(0)!r}); Canon v7.1 has 15 chapters + epilogue.",
                    )
                )
            else:
                m_ep = canon_continuity_qc.EPILOGUE_DRIFT_RE.search(folded)
                if m_ep:
                    findings.append(
                        StoryboardFinding(
                            gate="canon_v7_1",
                            code="CANON_CHAPTER_COUNT_DRIFT",
                            location=loc,
                            message=f"Epilogue count drift ({m_ep.group(0)!r}); Canon v7.1 has 15 chapters + epilogue.",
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
                            findings.append(
                                StoryboardFinding(
                                    gate="canon_v7_1",
                                    code="CANON_CHAPTER_COUNT_DRIFT",
                                    location=loc,
                                    message=(
                                        f"Chapter count drift ({m_ch.group(0)!r}): "
                                        "Fractured Code v7.1 canon is 15 chapters + epilogue."
                                    ),
                                )
                            )
                            break

    # Cross-field Kora-as-sister check across pack copy, title+beat fields, and adjacent beats
    if not any(f.code == "KORA_SISTER_DRIFT" for f in findings):
        pack_copy_bits: list[str] = []
        for k in ("title", "subtitle", "synopsis", "logline", "description", "notes"):
            v = pack.get(k)
            if isinstance(v, str) and v.strip():
                pack_copy_bits.append(v.strip())

        beat_texts: list[str] = []
        beat_field_vals: list[str] = []
        beats = pack.get("beats")
        if isinstance(beats, Sequence) and not isinstance(beats, (str, bytes, bytearray)):
            for b in beats:
                if not isinstance(b, Mapping):
                    continue
                b_parts: list[str] = []
                for bk in ("visual_prompt", "description", "caption", "notes"):
                    bv = b.get(bk)
                    if isinstance(bv, str) and bv.strip():
                        b_parts.append(bv.strip())
                        beat_field_vals.append(bv.strip())
                raw_caps = b.get("captions")
                if isinstance(raw_caps, str) and raw_caps.strip():
                    b_parts.append(raw_caps.strip())
                    beat_field_vals.append(raw_caps.strip())
                elif isinstance(raw_caps, Sequence) and not isinstance(raw_caps, (bytes, bytearray)):
                    for cap_item in raw_caps:
                        if isinstance(cap_item, str) and cap_item.strip():
                            b_parts.append(cap_item.strip())
                            beat_field_vals.append(cap_item.strip())
                cue = b.get("continuity_cue")
                if isinstance(cue, str) and cue.strip():
                    b_parts.append(cue.strip())
                    beat_field_vals.append(cue.strip())
                if b_parts:
                    beat_texts.append(" ".join(b_parts))

        cross_candidates: list[str] = []
        pack_has_kora = False
        if pack_copy_bits:
            joined_pack = " ".join(pack_copy_bits)
            cross_candidates.append(joined_pack)
            pack_has_kora = bool(
                canon_lint.KORA_CONTEXT_RE.search(_fold_storyboard_text(joined_pack))
            )
        for idx_bt, bt in enumerate(beat_texts):
            cross_candidates.append(bt)
            if idx_bt + 1 < len(beat_texts):
                cross_candidates.append(f"{bt} {beat_texts[idx_bt + 1]}")
        if pack_has_kora:
            for fv in beat_field_vals:
                if canon_lint.SISTER_TERM_RE.search(_fold_storyboard_text(fv)):
                    cross_candidates.append(f"Kora Vega {fv}")

        for cand in cross_candidates:
            joined_folded = _fold_storyboard_text(cand)
            hit = False
            for finding in canon_lint.lint_text(
                joined_folded,
                file_label="$.storyboard_copy",
                profile="book-public",
                require_ai_disclosure=False,
            ):
                if finding.rule_id == "CANON-KORA-RELATION":
                    findings.append(
                        StoryboardFinding(
                            gate="canon_v7_1",
                            code="KORA_SISTER_DRIFT",
                            location="$.storyboard_copy",
                            message=finding.message,
                        )
                    )
                    hit = True
                    break
            if hit:
                break


# ---------------------------------------------------------------------------
# Deterministic Injection-Safe Markdown Director Beat-Sheet Renderer
# ---------------------------------------------------------------------------

def render_storyboard_markdown(report: Mapping[str, Any]) -> str:
    """Render a deterministic, injection-safe Markdown director beat sheet."""
    esc = preqc.escape_markdown_text
    code = preqc._format_markdown_code

    meta = report.get("metadata") or {}
    rt = report.get("runtime") or {}
    disc = report.get("disclosure") or {}
    vp = report.get("voice_provenance") or {}
    prof_spec = report.get("profile_spec") or {}
    beats = report.get("beat_table") or []
    gates = report.get("gates") or {}
    violations = report.get("violations") or []
    warnings = report.get("warnings") or []

    title = meta.get("title") or "The Neural Wars: Fractured Code — Storyboard Pack"
    aspect = report.get("aspect_ratio") or "unknown"
    profile_name = report.get("profile") or "unknown"
    orient = prof_spec.get("orientation") or "unknown"
    budget_lbl = (
        f"`{prof_spec['min_runtime_sec']}s–{prof_spec['max_runtime_sec']}s`"
        if "min_runtime_sec" in prof_spec and "max_runtime_sec" in prof_spec
        else "`—`"
    )
    target_rt = rt.get("target_runtime_sec")
    target_suffix = f" · target `{target_rt}s`" if target_rt is not None else ""
    rec_by = vp.get("recorded_by")
    voice_suffix = f" (recorded by: {esc(rec_by)})" if rec_by else ""

    lines: list[str] = [
        f"# Director Beat Sheet — {esc(title)}",
        "",
        f"- **Verdict:** {code(report.get('verdict'))}",
        f"- **Report SHA-256 (`sha256`):** {code(report.get('report_sha256'))}",
        f"- **Profile / Aspect Ratio:** {code(profile_name)} · {code(aspect)} (`{orient}`)",
        f"- **Total Runtime:** `{rt.get('total_runtime_tc', '00:00.0')}` (`{rt.get('total_runtime_sec', 0.0)}s`, `{rt.get('beat_count', len(beats))}` beats · budget {budget_lbl}{target_suffix})",
        f"- **AI Disclosure:** {esc(disc.get('statement') or 'MISSING')}",
        f"- **Voice Mode:** {code(vp.get('voice_mode') or 'invalid')}{voice_suffix} · `zero_ai_voice={str(bool(vp.get('zero_ai_voice_verified'))).lower()}`",
        f"- **Canon Baseline:** {code(report.get('canon_version'))} (*Book 1: Fractured Code* — 15 chapters + epilogue; Kora Vega = partner; 2027 only; zero store names)",
    ]
    if meta.get("pack_id"):
        lines.append(f"- **Pack ID:** {code(meta.get('pack_id'))}")
    if meta.get("director"):
        lines.append(f"- **Director:** {esc(meta.get('director'))}")
    if meta.get("synopsis"):
        lines.append(f"- **Synopsis:** {esc(meta.get('synopsis'))}")
    if report.get("generated_at"):
        lines.append(f"- **Generated At:** {code(report.get('generated_at'))}")

    lines.extend([
        "",
        "## 1. Fail-Closed Validation Gates",
        "",
        "| Gate | Status | Violations | Warnings |",
        "|---|---|---:|---:|",
    ])
    for gname in GATE_NAMES:
        ginfo = gates.get(gname) or {}
        g_status = "PASS" if ginfo.get("passed") else "FAIL"
        lines.append(
            f"| {code(gname)} | `{g_status}` | `{int(ginfo.get('violation_count', 0))}` | `{int(ginfo.get('warning_count', 0))}` |"
        )

    lines.extend([
        "",
        f"## 2. Beat Sheet ({len(beats)} Beats)",
        "",
        "| # | Shot ID | Timecode | Dur (s) | Transition Out | Continuity Cue | Visual / Caption Notes |",
        "|---:|---|---|---:|---|---|---|",
    ])
    for b in beats:
        note_parts: list[str] = []
        vp_txt = (b.get("visual_prompt") or "").strip()
        desc_txt = (b.get("description") or "").strip()
        cap_txt = (b.get("caption") or "").strip()
        if vp_txt:
            note_parts.append(esc(vp_txt))
        if desc_txt and desc_txt != vp_txt:
            note_parts.append(esc(desc_txt))
        if cap_txt:
            note_parts.append(f"Caption: {esc(cap_txt)}")
        notes_cell = " — ".join(note_parts) if note_parts else "—"
        lines.append(
            f"| `{b.get('beat_index')}` | {code(b.get('shot_id'))} "
            f"| `{b.get('timecode_range')}` | `{b.get('duration_sec')}s` "
            f"| {code(b.get('transition_out'))} | {esc(b.get('continuity_cue') or '—')} "
            f"| {notes_cell} |"
        )

    if violations:
        lines.extend(["", f"## Violations ({len(violations)})", ""])
        for v in violations:
            lines.append(
                f"- `[{v.get('gate')}/{v.get('code')}]` {code(v.get('location'))}: {esc(v.get('message'))}"
            )

    if warnings:
        lines.extend(["", f"## Advisory Warnings ({len(warnings)})", ""])
        for w in warnings:
            lines.append(
                f"- `[{w.get('gate')}/{w.get('code')}]` {code(w.get('location'))}: {esc(w.get('message'))}"
            )

    lines.extend([
        "",
        "## Director Neural & Obra Checklist",
        "",
        f"- [{'x' if report.get('passed') else ' '}] Report SHA-256 verified: {code(report.get('report_sha256'))}",
        f"- [{'x' if (gates.get('beat_order_and_runtime') or {}).get('passed') else ' '}] Beat ordering & runtime budget ({rt.get('total_runtime_tc', '00:00.0')}) verified.",
        f"- [{'x' if (gates.get('aspect_ratio_consistency') or {}).get('passed') else ' '}] Aspect ratio ({aspect}) & pixel orientation consistency verified.",
        f"- [{'x' if (gates.get('mandatory_ai_disclosure') or {}).get('passed') and (gates.get('zero_ai_voice_provenance') or {}).get('passed') else ' '}] Mandatory 'Made with AI' disclosure & Zero AI Voice ({vp.get('voice_mode') or 'invalid'}) verified.",
        f"- [{'x' if (gates.get('canon_v7_1') or {}).get('passed') else ' '}] Canon v7.1 guardrails verified (15 chapters + epilogue; Kora Vega = partner; 2027 only; zero store names).",
        "- [ ] Human / October QUALITY_BAR review (`REVIEW: approved`) before any external publishing.",
        "",
    ])
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Core In-Memory Validator & File-Backed Runner
# ---------------------------------------------------------------------------

def validate_storyboard_pack(
    pack: Mapping[str, Any],
    *,
    profile: str | None = None,
    config: StoryboardPackConfig | None = None,
    source_name: str = "<in-memory>",
    source_sha256: str | None = None,
    source_bytes: int | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Validate a Storyboard Pack JSON object in memory and return a deterministic finite report."""
    cfg = config if config is not None else StoryboardPackConfig()

    if not isinstance(pack, Mapping):
        raise StoryboardPackError(
            f"Storyboard pack must be a JSON object (got {type(pack).__name__}).",
            findings=[
                StoryboardFinding(
                    "io_and_strict_json",
                    "NON_OBJECT_TOP_LEVEL_JSON",
                    "$",
                    f"Expected JSON object, got {type(pack).__name__}.",
                )
            ],
            exit_code=2,
        )

    _check_depth_nuls_and_finite(pack, source_name, max_depth=cfg.max_depth)

    clean_generated_at: str | None = None
    if generated_at is not None:
        clean_generated_at = _parse_utc_iso_timestamp(generated_at)

    findings: list[StoryboardFinding] = []
    profile_spec, effective_aspect = _resolve_profile_and_aspect(pack, profile, findings)
    canonical_beats, total_runtime_sec, target_runtime_sec, runtime_extras = _validate_beats_and_runtime(
        pack,
        profile_spec,
        effective_aspect,
        findings,
    )
    disclosure_summary = _check_mandatory_ai_disclosure(pack, findings)
    voice_summary = _check_zero_ai_voice_provenance(pack, findings)
    _check_canon_v7_1_pack(pack, findings)

    # Deterministically sort & deduplicate errors and warnings
    seen_sigs: set[tuple[str, str, str, str, str]] = set()
    unique_errors: list[StoryboardFinding] = []
    unique_warnings: list[StoryboardFinding] = []
    for f in sorted(findings, key=lambda x: (x.severity, x.gate, x.location, x.code, x.message)):
        sig = (f.severity, f.gate, f.code, f.location, f.message)
        if sig in seen_sigs:
            continue
        seen_sigs.add(sig)
        if f.severity == "warning":
            unique_warnings.append(f)
        else:
            unique_errors.append(f)

    gates_out: dict[str, Any] = {}
    failed_gates: list[str] = []
    for gname in GATE_NAMES:
        err_cnt = sum(1 for e in unique_errors if e.gate == gname)
        warn_cnt = sum(1 for w in unique_warnings if w.gate == gname)
        g_passed = err_cnt == 0 and (not cfg.strict or warn_cnt == 0)
        if not g_passed:
            failed_gates.append(gname)
        gates_out[gname] = {
            "passed": g_passed,
            "violation_count": err_cnt,
            "warning_count": warn_cnt,
        }

    all_passed = len(unique_errors) == 0 and (not cfg.strict or len(unique_warnings) == 0)
    gates_out["all_passed"] = all_passed
    verdict = "PASS" if all_passed else "FAIL"

    if source_sha256 is None:
        canonical_in = json.dumps(
            pack,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
        eff_sha = hashlib.sha256(canonical_in).hexdigest()
        eff_bytes = len(canonical_in) if source_bytes is None else int(source_bytes)
    else:
        eff_sha = source_sha256
        eff_bytes = int(source_bytes) if source_bytes is not None else 0

    total_tc = format_timecode(total_runtime_sec)
    report: dict[str, Any] = {
        "aspect_ratio": effective_aspect,
        "beat_table": canonical_beats,
        "canon_version": CANON_VERSION,
        "config": cfg.to_dict(),
        "disclosure": disclosure_summary,
        "gates": gates_out,
        "metadata": {
            "director": str(pack["director"]).strip() if isinstance(pack.get("director"), str) else "",
            "pack_id": str(pack["pack_id"]).strip() if isinstance(pack.get("pack_id"), str) else "",
            "synopsis": str(pack["synopsis"]).strip() if isinstance(pack.get("synopsis"), str) else "",
            "title": str(pack["title"]).strip() if isinstance(pack.get("title"), str) else "",
        },
        "passed": all_passed,
        "profile": profile_spec.name if profile_spec is not None else None,
        "profile_spec": profile_spec.to_dict() if profile_spec is not None else None,
        "report_type": REPORT_TYPE,
        "runtime": {
            "avg_shot_length_sec": runtime_extras["avg_shot_length_sec"],
            "beat_count": len(canonical_beats),
            "cuts_per_minute": runtime_extras["cuts_per_minute"],
            "fps": runtime_extras["fps"],
            "max_runtime_sec": profile_spec.max_runtime_sec if profile_spec is not None else None,
            "min_runtime_sec": profile_spec.min_runtime_sec if profile_spec is not None else None,
            "target_runtime_sec": target_runtime_sec,
            "total_runtime_sec": total_runtime_sec,
            "total_runtime_tc": total_tc,
        },
        "schema_version": SCHEMA_VERSION,
        "source": {
            "bytes": eff_bytes,
            "name": Path(source_name).name if source_name != "<in-memory>" else source_name,
            "sha256": eff_sha,
        },
        "strict": cfg.strict,
        "summary": {
            "aspect_ratio": effective_aspect,
            "beat_count": len(canonical_beats),
            "failed_gates": failed_gates,
            "profile": profile_spec.name if profile_spec is not None else None,
            "total_runtime_sec": total_runtime_sec,
            "total_runtime_tc": total_tc,
            "verdict": verdict,
            "violations_count": len(unique_errors),
            "voice_mode": voice_summary["voice_mode"],
            "warnings_count": len(unique_warnings),
        },
        "tool": TOOL_NAME,
        "tool_version": TOOL_VERSION,
        "verdict": verdict,
        "violations": [e.to_dict() for e in unique_errors],
        "voice_provenance": voice_summary,
        "warnings": [w.to_dict() for w in unique_warnings],
    }
    if clean_generated_at is not None:
        report["generated_at"] = clean_generated_at

    report["report_sha256"] = compute_report_sha256(report)
    return report


def run_storyboard_pack(
    pack_path: Path,
    *,
    profile: str | None = None,
    allowed_root: Path | None = None,
    output_root: Path | None = None,
    json_out: Path | None = None,
    md_out: Path | None = None,
    config: StoryboardPackConfig | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Read, validate fail-closed, and atomically export JSON report / Markdown director beat sheet."""
    cfg = config if config is not None else StoryboardPackConfig()

    # Validate output targets BEFORE reading/writing (symlink/FIFO/traversal/out-of-root guard)
    validated_json_out = (
        _validate_output_target(json_out, "--json-out", output_root=output_root)
        if json_out is not None
        else None
    )
    validated_md_out = (
        _validate_output_target(md_out, "--md-out", output_root=output_root)
        if md_out is not None
        else None
    )
    if validated_json_out is not None and validated_md_out is not None:
        if os.path.abspath(os.fspath(validated_json_out)) == os.path.abspath(os.fspath(validated_md_out)):
            raise StoryboardPackError(
                f"Refusing identical --json-out and --md-out paths: {validated_json_out}",
                findings=[
                    StoryboardFinding(
                        "io_and_strict_json",
                        "OUTPUT_COLLISION",
                        "--json-out",
                        "JSON and Markdown outputs cannot point to the same path.",
                    )
                ],
                exit_code=2,
            )

    pack_data, raw_sha, raw_bytes, resolved_in = read_json_pack_safe(
        pack_path,
        label="pack",
        allowed_root=allowed_root,
        max_bytes=cfg.max_bytes,
        max_depth=cfg.max_depth,
    )

    resolved_in_abs = os.path.abspath(os.fspath(resolved_in))
    for out_label, out_p in (("--json-out", validated_json_out), ("--md-out", validated_md_out)):
        if out_p is not None and os.path.realpath(os.fspath(out_p)) == resolved_in_abs:
            raise StoryboardPackError(
                f"Refusing to overwrite input pack via {out_label}: {out_p}",
                findings=[
                    StoryboardFinding(
                        "io_and_strict_json",
                        "INPUT_OUTPUT_COLLISION",
                        out_label,
                        f"Cannot overwrite input file {out_p}.",
                    )
                ],
                exit_code=2,
            )

    report = validate_storyboard_pack(
        pack_data,
        profile=profile,
        config=cfg,
        source_name=resolved_in.name,
        source_sha256=raw_sha,
        source_bytes=raw_bytes,
        generated_at=generated_at,
    )

    if validated_json_out is not None:
        json_text = dump_json_strict(report)
        try:
            preqc._atomic_write_text(validated_json_out, json_text, label="--json-out")
        except (ValueError, OSError) as exc:
            raise StoryboardPackError(
                str(exc),
                findings=[StoryboardFinding("io_and_strict_json", "OUTPUT_WRITE_ERROR", "--json-out", str(exc))],
                exit_code=2,
            ) from exc

    # Fail-closed director beat-sheet deliverable: write --md-out only when verdict == PASS
    if validated_md_out is not None and report["verdict"] == "PASS":
        md_text = render_storyboard_markdown(report)
        try:
            preqc._atomic_write_text(validated_md_out, md_text, label="--md-out")
        except (ValueError, OSError) as exc:
            raise StoryboardPackError(
                str(exc),
                findings=[StoryboardFinding("io_and_strict_json", "OUTPUT_WRITE_ERROR", "--md-out", str(exc))],
                exit_code=2,
            ) from exc

    return report


# ---------------------------------------------------------------------------
# CLI Wiring (`preqc storyboard-pack`)
# ---------------------------------------------------------------------------

def add_storyboard_pack_arguments(parser: argparse.ArgumentParser) -> None:
    """Attach canonical storyboard-pack CLI flags to an argparse parser or subparser."""
    parser.add_argument(
        "pack_pos",
        metavar="pack.json",
        nargs="?",
        type=Path,
        default=None,
        help="Path to the Storyboard Pack JSON (O_NOFOLLOW + O_NONBLOCK enforced).",
    )
    parser.add_argument(
        "--pack",
        "--manifest",
        "--input",
        dest="pack_opt",
        type=Path,
        default=None,
        help="Alternative flag form for the input Storyboard Pack JSON.",
    )
    parser.add_argument(
        "--profile",
        choices=("vertical_reel", "trailer_cut"),
        default=None,
        help="Target profile (vertical_reel [9:16, 15–90s] | trailer_cut [16:9, 30–180s]); inferred from aspect_ratio if omitted.",
    )
    parser.add_argument(
        "--json",
        dest="emit_json",
        action="store_true",
        help="Print deterministic JSON report to stdout (both PASS and FAIL verdicts).",
    )
    parser.add_argument(
        "--json-out",
        "--out-json",
        "--out",
        dest="json_out",
        type=Path,
        default=None,
        help="Optional output path for deterministic JSON report (atomic, O_NOFOLLOW enforced).",
    )
    parser.add_argument(
        "--md-out",
        "--out-md",
        dest="md_out",
        type=Path,
        default=None,
        help="Optional output path for deterministic Markdown director beat sheet (written on PASS; atomic, O_NOFOLLOW enforced).",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail (exit code 1) on advisory pacing warnings in addition to hard gate violations.",
    )
    parser.add_argument(
        "--root",
        "--allowed-root",
        dest="allowed_root",
        type=Path,
        default=None,
        help="Optional allowed root directory; refuses input paths escaping this root.",
    )
    parser.add_argument(
        "--output-root",
        type=Path,
        default=None,
        help="Optional allowed output root directory; refuses --json-out/--md-out paths escaping this root.",
    )
    parser.add_argument(
        "--max-bytes",
        type=int,
        default=DEFAULT_MAX_BYTES,
        help=f"Maximum input JSON pack size in bytes (default: {DEFAULT_MAX_BYTES}, max: {MAX_ALLOWED_BYTES}).",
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
    """Execute storyboard-pack from parsed argparse arguments and return POSIX exit code."""
    try:
        if args.pack_pos is not None and args.pack_opt is not None:
            raise StoryboardPackError(
                "Provide either positional <pack.json> or --pack/--manifest/--input, not both.",
                exit_code=2,
            )
        pack_path = args.pack_pos if args.pack_pos is not None else args.pack_opt
        if pack_path is None:
            raise StoryboardPackError(
                "Missing input storyboard pack JSON path (<pack.json> or --pack).",
                exit_code=2,
            )

        cfg = StoryboardPackConfig(
            max_bytes=args.max_bytes,
            strict=bool(args.strict),
        )
        report = run_storyboard_pack(
            pack_path,
            profile=args.profile,
            allowed_root=args.allowed_root,
            output_root=args.output_root,
            json_out=args.json_out,
            md_out=args.md_out,
            config=cfg,
            generated_at=args.generated_at,
        )
    except StoryboardPackError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return exc.exit_code
    except (FileNotFoundError, ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    if getattr(args, "emit_json", False):
        sys.stdout.write(dump_json_strict(report))
        return 0 if report["verdict"] == "PASS" else 1

    summ = report["summary"]
    summary_line = (
        f"[preqc:storyboard-pack] verdict={summ['verdict']} "
        f"profile={summ['profile'] or 'unknown'} aspect={summ['aspect_ratio'] or 'unknown'} "
        f"beats={summ['beat_count']} runtime={summ['total_runtime_tc']}({summ['total_runtime_sec']}s) "
        f"voice_mode={summ['voice_mode'] or 'invalid'} "
        f"violations={summ['violations_count']} warnings={summ['warnings_count']} "
        f"failed_gates={','.join(summ['failed_gates']) or 'none'} "
        f"sha256={report['report_sha256']}"
    )
    if report["verdict"] == "PASS":
        print(summary_line)
        return 0

    print(summary_line, file=sys.stderr)
    for v in report["violations"]:
        print(
            f"  - [{v['gate']}/{v['code']}] {v['location']}: {v['message']}",
            file=sys.stderr,
        )
    if report["strict"]:
        for w in report["warnings"]:
            print(
                f"  - [WARN:{w['gate']}/{w['code']}] {w['location']}: {w['message']}",
                file=sys.stderr,
            )
    return 1


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="storyboard-pack",
        description=(
            "Deterministic fail-closed Storyboard Beat-Sheet & Aspect-Ratio/Pacing Continuity "
            "Validator (Canon v7.1) for The Neural Wars: Fractured Code."
        ),
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"{TOOL_NAME}-storyboard-pack {TOOL_VERSION}",
    )
    add_storyboard_pack_arguments(parser)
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
