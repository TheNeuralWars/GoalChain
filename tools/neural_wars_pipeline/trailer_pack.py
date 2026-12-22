#!/usr/bin/env python3
"""Deterministic Teaser/Trailer Cut Readiness & Shot-Continuity Matrix Compiler (Canon v7.1).

Fail-closed teaser/trailer cut packager for Obra & Director Neural on
The Neural Wars (Book 1: Fractured Code, Canon v7.1). Compiles a trailer cut
manifest JSON into byte-for-byte deterministic JSON (`trailer_cut_readiness.json`)
and Markdown (`trailer_cut_readiness.md`) deliverables with a stable SHA-256
manifest digest.

Enforced Fail-Closed Readiness Gates:
  1. Beat pacing & total runtime bounds:
     - Strictly positive finite shot durations (rejects bool, <=0, NaN, Infinity).
     - Configurable profile presets (`teaser` 15-45s, `trailer` 45-150s,
       `shortform` 15-60s) with per-shot and per-beat duration bounds.
     - Required narrative beat coverage (`hook`, `inciting`, `escalation`,
       `climax`, `end_card`) and arc-order sanity (`end_card` cannot precede
       `climax` or open the cut).
  2. Aspect-ratio & FPS uniformity across shots:
     - Positive finite dimensions and FPS in [23.976, 120.0].
     - Strict canonical uniformity across all shots (rejects mixed aspect ratios
       or mixed FPS beyond tight canonical tolerance, or shot aspect vs
       resolution dimension conflicts).
  3. Shot-continuity matrix:
     - Pairwise adjacent-shot continuity matrix across characters, locations,
       wardrobe state, and Canon v7.1 frequencies (432 Hz cage / 528 Hz
       awakening).
     - Flags abrupt/invalid transitions and Canon v7.1 entity drift
       (WORLD_TOKENS.json alignment, pre-v7 legacy entities, lock contradictions).
  4. Mandatory "Made with AI" end-card & caption track presence:
     - Genuine Latin ASCII "Made with AI" disclosure end-card required
       (defeats homoglyph, ZWSP, BiDi, and negation spoofing).
     - At least one valid, non-empty caption/subtitle track (SRT or WebVTT,
       inline or safely loaded from disk) with valid non-overlapping timing
       and Canon v7.1 compliance.
  5. Zero AI voiceover fail-closed guard:
     - Rejects any audio track or metadata indicating AI voice, TTS, voice
       cloning, synthetic narration, or TTS vendor engines (with full Unicode
       NFKC/NFD, ZWSP/Cf/filler, and Cyrillic/Greek/Latin homoglyph folding).
  6. Canon v7.1 lint & zero secrets / placeholders:
     - Reuses `canon_lint.py` & hardened policy checks across all manifest text,
       captions, credits, end cards, and titles (15 chapters + epilogue;
       Kora Vega = Mileo Chen's partner; $0.99 launch / $3.99 regular;
       no store names; "2027" only; strict brand separation & zero
       investment/financial-return language; zero secrets or placeholders).
  7. Filesystem & strict finite JSON safety:
     - Rejects symlinks (leaf & ancestor chain via dir_fd + O_NOFOLLOW),
       path traversal (`..`, URL-encoded, absolute, URI schemes, control chars),
       and FIFOs/special files without hanging (`O_NONBLOCK` + `S_ISREG`).
     - Strict finite JSON (`parse_constant`, duplicate-key rejection,
       `allow_nan=False`, `sort_keys=True`) and deterministic SHA-256 digest.

Exit codes (when invoked via CLI):
  0 = all readiness gates passed (and zero warnings under --strict)
  1 = fail-closed gate/compliance/readiness failure (or warning under --strict)
  2 = invalid CLI usage, missing files, invalid/non-finite/duplicate-key JSON,
      symlink/traversal/FIFO/non-regular file refusal, or I/O error
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime
import errno
import hashlib
import json
import math
import os
import re
import stat
import sys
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
        shortform_assembler,
    )
    from tools.neural_wars_pipeline import visual_drift_preqc as preqc
else:
    from . import (
        CANON_VERSION,
        canon_continuity_qc,
        canon_lint,
        festival_bundle,
        shortform_assembler,
    )
    from . import visual_drift_preqc as preqc

TOOL_NAME = preqc.TOOL_NAME
TOOL_VERSION = preqc.TOOL_VERSION
SCHEMA_VERSION = "1.0.0"
PACK_TYPE = "trailer_cut_readiness_and_continuity_matrix"

DEFAULT_JSON_FILENAME = "trailer_cut_readiness.json"
DEFAULT_MD_FILENAME = "trailer_cut_readiness.md"
DEFAULT_PROFILE = "teaser"

# Strict numeric & technical bounds
MIN_RESOLUTION_WIDTH = festival_bundle.MIN_RESOLUTION_WIDTH
MAX_RESOLUTION_WIDTH = festival_bundle.MAX_RESOLUTION_WIDTH
MIN_RESOLUTION_HEIGHT = festival_bundle.MIN_RESOLUTION_HEIGHT
MAX_RESOLUTION_HEIGHT = festival_bundle.MAX_RESOLUTION_HEIGHT
MIN_FPS = festival_bundle.MIN_FPS
MAX_FPS = festival_bundle.MAX_FPS
MIN_AUDIO_LUFS = festival_bundle.MIN_AUDIO_LUFS
MAX_AUDIO_LUFS = festival_bundle.MAX_AUDIO_LUFS

MIN_ASPECT_DECIMAL = 0.25
MAX_ASPECT_DECIMAL = 4.0
ASPECT_UNIFORMITY_TOLERANCE = 0.015
ASPECT_DIMENSION_TOLERANCE = 0.025
FPS_UNIFORMITY_TOLERANCE = 0.005

MAX_TEXT_FILE_BYTES = 16 * 1024 * 1024  # 16 MiB cap for JSON / SRT / VTT reads

# Canon v7.1 constants
CANON_CHAPTER_COUNT = festival_bundle.CANON_CHAPTER_COUNT
CANON_LAUNCH_PRICE_USD = festival_bundle.CANON_LAUNCH_PRICE_USD
CANON_REGULAR_PRICE_USD = festival_bundle.CANON_REGULAR_PRICE_USD
CANON_RELEASE_YEAR = festival_bundle.CANON_RELEASE_YEAR

_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_SHA256_CHUNK_SIZE = 65536
_SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_URI_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]{1,}:")
_ASPECT_RATIO_PAIR_RE = re.compile(
    r"^(?P<a>\d+(?:\.\d+)?)\s*[:/]\s*(?P<b>\d+(?:\.\d+)?)$"
)
_ASPECT_DECIMAL_RE = re.compile(r"^(?P<val>\d+(?:\.\d+)?)$")
_VTT_TIME_RE = re.compile(
    r"^(?:(?P<h>\d{2,}):)?(?P<m>[0-5]\d):(?P<s>[0-5]\d)\.(?P<ms>\d{3})$"
)
_FREQ_NUM_RE = re.compile(r"^(?P<hz>\d+(?:\.\d+)?)\s*(?:hz)?$", re.IGNORECASE)
_FREQ_CROSS_RE = re.compile(
    r"^(?P<a_hz>432|528)\s*(?:hz)?\s*(?:->|to|/|—|–|-)\s*(?P<b_hz>432|528)\s*(?:hz)?$",
    re.IGNORECASE,
)

# Canonical aspect ratio display labels
_CANONICAL_ASPECT_LABELS: tuple[tuple[str, float], ...] = (
    ("2.39:1", 2.39),
    ("2.35:1", 2.35),
    ("21:9", 21.0 / 9.0),
    ("1.85:1", 1.85),
    ("16:9", 16.0 / 9.0),
    ("4:3", 4.0 / 3.0),
    ("1:1", 1.0),
    ("4:5", 0.8),
    ("9:16", 9.0 / 16.0),
)

# Narrative beat taxonomy
REQUIRED_NARRATIVE_BEATS: tuple[str, ...] = (
    "hook",
    "inciting",
    "escalation",
    "climax",
    "end_card",
)
OPTIONAL_NARRATIVE_BEATS: frozenset[str] = frozenset({
    "setup",
    "world",
    "breather",
    "reveal",
    "button",
    "stinger",
    "title_card",
})
ALL_ALLOWED_BEATS: frozenset[str] = frozenset(REQUIRED_NARRATIVE_BEATS) | OPTIONAL_NARRATIVE_BEATS
_BEAT_ALIASES: Mapping[str, str] = {
    "hook": "hook",
    "cold_open": "hook",
    "inciting": "inciting",
    "inciting_incident": "inciting",
    "escalation": "escalation",
    "rising": "escalation",
    "rising_action": "escalation",
    "climax": "climax",
    "end_card": "end_card",
    "end-card": "end_card",
    "endcard": "end_card",
    "outro_card": "end_card",
    "disclosure_card": "end_card",
    "setup": "setup",
    "world": "world",
    "breather": "breather",
    "reveal": "reveal",
    "button": "button",
    "stinger": "stinger",
    "title_card": "title_card",
    "title-card": "title_card",
}


@dataclasses.dataclass(frozen=True)
class TrailerProfileSpec:
    """Configurable pacing and runtime envelope for a trailer/teaser cut."""

    name: str
    min_total_sec: float
    max_total_sec: float
    min_shot_sec: float
    max_shot_sec: float
    required_beats: tuple[str, ...]
    beat_duration_bounds: Mapping[str, tuple[float, float]]
    expected_aspect_hint: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "min_total_sec": self.min_total_sec,
            "max_total_sec": self.max_total_sec,
            "min_shot_sec": self.min_shot_sec,
            "max_shot_sec": self.max_shot_sec,
            "required_beats": list(self.required_beats),
            "beat_duration_bounds": {
                k: {"min_sec": v[0], "max_sec": v[1]}
                for k, v in sorted(self.beat_duration_bounds.items())
            },
            "expected_aspect_hint": self.expected_aspect_hint,
        }


TRAILER_PROFILES: Mapping[str, TrailerProfileSpec] = {
    "teaser": TrailerProfileSpec(
        name="teaser",
        min_total_sec=15.0,
        max_total_sec=45.0,
        min_shot_sec=0.5,
        max_shot_sec=12.0,
        required_beats=REQUIRED_NARRATIVE_BEATS,
        beat_duration_bounds={
            "hook": (1.5, 10.0),
            "inciting": (2.0, 12.0),
            "escalation": (3.0, 18.0),
            "climax": (2.0, 12.0),
            "end_card": (2.0, 8.0),
        },
        expected_aspect_hint="2.39:1 or 16:9",
    ),
    "trailer": TrailerProfileSpec(
        name="trailer",
        min_total_sec=45.0,
        max_total_sec=150.0,
        min_shot_sec=0.5,
        max_shot_sec=15.0,
        required_beats=REQUIRED_NARRATIVE_BEATS,
        beat_duration_bounds={
            "hook": (3.0, 25.0),
            "inciting": (5.0, 35.0),
            "escalation": (10.0, 60.0),
            "climax": (6.0, 35.0),
            "end_card": (3.0, 15.0),
        },
        expected_aspect_hint="2.39:1 or 16:9",
    ),
    "shortform": TrailerProfileSpec(
        name="shortform",
        min_total_sec=15.0,
        max_total_sec=60.0,
        min_shot_sec=0.4,
        max_shot_sec=12.0,
        required_beats=REQUIRED_NARRATIVE_BEATS,
        beat_duration_bounds={
            "hook": (1.5, 10.0),
            "inciting": (2.0, 15.0),
            "escalation": (3.0, 24.0),
            "climax": (2.0, 15.0),
            "end_card": (2.0, 10.0),
        },
        expected_aspect_hint="9:16",
    ),
}

# Valid shot-to-shot editorial transitions
VALID_TRANSITION_TYPES: frozenset[str] = frozenset({
    "continuous",
    "match_cut",
    "hard_cut",
    "smash_cut",
    "cross_cut",
    "scene_cut",
    "j_cut",
    "l_cut",
    "fade_in",
    "fade_out",
    "fade_to_black",
    "dip_to_black",
    "dissolve",
    "whip_pan",
    "flash_cut",
    "montage_cut",
    "time_skip",
    "flashback",
    "frequency_shift",
    "end_card_cut",
})
MOTIVATED_LOCATION_CUT_TRANSITIONS: frozenset[str] = VALID_TRANSITION_TYPES - frozenset({"continuous"})
MOTIVATED_FREQUENCY_CUT_TRANSITIONS: frozenset[str] = frozenset({
    "frequency_shift",
    "smash_cut",
    "hard_cut",
    "scene_cut",
    "cross_cut",
    "j_cut",
    "l_cut",
    "fade_to_black",
    "dip_to_black",
    "dissolve",
    "flash_cut",
    "montage_cut",
    "time_skip",
    "flashback",
    "end_card_cut",
})

# Built-in Canon v7.1 entity registries (mirrors WORLD_TOKENS.json + Canon v7.1 entities)
DEFAULT_CANON_CHARACTERS: frozenset[str] = frozenset({
    "mileo_chen",
    "kora_vega",
    "sierra_catalano",
    "okafor",
    "riv",
    "owen_roth",
})
CHARACTER_ID_ALIASES: Mapping[str, str] = {
    "mileo": "mileo_chen",
    "mileo_chen": "mileo_chen",
    "kora": "kora_vega",
    "kora_vega": "kora_vega",
    "sierra": "sierra_catalano",
    "sierra_catalano": "sierra_catalano",
    "okafor": "okafor",
    "marcus_okafor": "okafor",
    "dr_okafor": "okafor",
    "dr_marcus_okafor": "okafor",
    "riv": "riv",
    "owen_roth": "owen_roth",
}

DEFAULT_CANON_LOCATIONS: frozenset[str] = frozenset({
    "sector_17_link",
    "tunnel_six",
    "medical_bay_yggdrasil",
    "vent_shaft",
    "underbelly_alley",
    "neo_citania_glass",
    "forgotten_tunnels",
    "fracturados_redoubt",
    "residential_mauve_district",
    "node_17_sanitation_lock",
    "node_17_server_cathedral",
    "neo_citania",
})
LOCATION_ID_ALIASES: Mapping[str, str] = {
    "sector_17_alley": "underbelly_alley",
    "vent_shaft_sanctuary": "vent_shaft",
    "neo_citania_skyline": "neo_citania_glass",
    "server_cathedral": "node_17_server_cathedral",
    "metro_redoubt": "fracturados_redoubt",
    "yggdrasil_medbay": "medical_bay_yggdrasil",
}
END_CARD_NEUTRAL_LOCATIONS: frozenset[str] = frozenset({
    "",
    "none",
    "black",
    "title_card",
    "end_card",
    "disclosure_card",
})

# Explicit pre-v7 / drifted entity IDs that ALWAYS fail closed
FORBIDDEN_DRIFT_ENTITY_IDS: Mapping[str, str] = {
    "neo_veridia": "Pre-v7 legacy city 'Neo-Veridia' is forbidden (Canon v7.1 is 'neo_citania').",
    "veridia": "Pre-v7 legacy city 'Veridia' is forbidden (Canon v7.1 is 'neo_citania').",
    "eli_roth": "Pre-v7 legacy character 'Eli Roth' is forbidden (Canon v7.1 is 'owen_roth').",
    "kora_chen": "Canon v7.1 drift: Kora's surname is Vega ('kora_vega'), never Chen.",
    "kora_sister": "Canon v7.1 drift: Kora Vega is Mileo Chen's partner, never his sister.",
    "mileo_sister": "Canon v7.1 drift: Kora Vega is Mileo Chen's partner, never his sister.",
    "voice_of_the_void": "Deprecated pre-v7 entity 'Voice of the Void' is forbidden in Canon v7.1.",
}

# Allowed Zero-AI-Voice audio track types & modes
ALLOWED_AUDIO_TRACK_TYPES: frozenset[str] = frozenset({
    "muted",
    "silence",
    "bed",
    "music",
    "score",
    "instrumental",
    "instrumental_bed",
    "sfx",
    "sound_design",
    "foley",
    "ambient",
    "atmosphere",
    "drone",
    "frequency_bed",
    "nico_voice",
    "human_voice",
    "captions_only",
})

# Additional TTS / voice-clone engine identifiers beyond festival_bundle's regexes
_EXTRA_AI_VOICE_ENGINE_RE = re.compile(
    r"(?:^|[\s_\-/:.])("
    r"neural|polly|xtts|rvc|fish[\s_\-]*audio|azure[\s_\-]*neural|"
    r"suno[\s_\-]*vocals?|ai[\s_\-]*dubbing|dubbing[\s_\-]*ai|wavenet|"
    r"deepfake[\s_\-]*voice|voice[\s_\-]*ai|tortoise[\s_\-]*tts|piper[\s_\-]*tts|"
    r"kokoro[\s_\-]*tts|chatterbox[\s_\-]*tts|f5[\s_\-]*tts|openvoice|"
    r"heygen|synthesia|eleven[\s_\-]*labs|play[\s._-]*ht|murf|cartesia|"
    r"coqui|bark[\s_\-]*tts|openai[\s_\-]*tts|wellsaid|resemble[\s._-]*ai|"
    r"lovo[\s._-]*ai|descript[\s_\-]*overdub|google[\s_\-]*tts|amazon[\s_\-]*polly|"
    r"synth(?:etic|esized)?[\s_\-]+vocals?|clon(?:e|ed|ing)[\s_\-]+vocals?"
    r")(?:$|[\s_\-/:.\d])",
    re.IGNORECASE,
)

# Single-word AI/synthetic values forbidden inside explicit voice/narrator metadata fields
_SINGLE_TOKEN_AI_VOICE_RE = re.compile(
    r"(?:^|[\s_\-/:.])(ai|tts|synthetic|synthesized|cloned|clone|generated|machine|robotic|deepfake)(?:$|[\s_\-/:.])",
    re.IGNORECASE,
)

# Audio track identity keys where AI/TTS terms are NEVER permitted (even if negated)
_STRICT_AUDIO_IDENTITY_KEYS: frozenset[str] = frozenset({
    "track_id",
    "id",
    "type",
    "role",
    "kind",
    "mode",
    "audio_mode",
    "source",
    "engine",
    "provider",
    "model",
    "voice_mode",
    "voice_source",
    "voice_type",
    "voice_engine",
    "narrator_type",
    "narration_voice",
    "narration_mode",
    "audio_source",
    "voice",
    "path",
})

_VALID_CAPTION_FORMATS: frozenset[str] = frozenset({"srt", "vtt"})


# ---------------------------------------------------------------------------
# Exceptions & Violation Models
# ---------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class TrailerPackViolation:
    """Single fail-closed compliance, continuity, pacing, or security finding."""

    gate: str
    code: str
    location: str
    message: str
    severity: str = "error"

    def to_dict(self) -> dict[str, str]:
        return {
            "gate": self.gate,
            "code": self.code,
            "location": self.location,
            "message": self.message,
            "severity": self.severity,
        }


class TrailerPackError(ValueError):
    """Fail-closed error raised when trailer-pack gates or security checks fail."""

    def __init__(
        self,
        message: str,
        *,
        violations: Sequence[TrailerPackViolation] = (),
        exit_code: int = 1,
    ) -> None:
        super().__init__(message)
        self.violations: tuple[TrailerPackViolation, ...] = tuple(violations)
        self.exit_code: int = int(exit_code)


# ---------------------------------------------------------------------------
# Strict JSON, Path, Symlink, and O_NONBLOCK FIFO-Safe Helpers
# ---------------------------------------------------------------------------

def _reject_non_finite_json(token: str) -> Any:
    raise ValueError(f"Non-finite JSON number constant {token!r} is forbidden")


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError(f"Duplicate JSON object key {k!r} is forbidden")
        obj[k] = v
    return obj


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_strict_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def parse_json_strict(raw_text: str, label: str) -> Any:
    """Parse JSON strictly, rejecting NaN, Infinity, -Infinity, and duplicate object keys."""
    try:
        return json.loads(
            raw_text,
            parse_constant=_reject_non_finite_json,
            object_pairs_hook=_reject_duplicate_json_keys,
        )
    except (json.JSONDecodeError, ValueError) as exc:
        code = (
            "DUPLICATE_JSON_KEY"
            if "Duplicate JSON object key" in str(exc)
            else "INVALID_OR_NON_FINITE_JSON"
        )
        raise TrailerPackError(
            f"Invalid or non-finite JSON ({label}): {exc}",
            violations=[
                TrailerPackViolation(
                    gate="strict_finite_json",
                    code=code,
                    location=label,
                    message=str(exc),
                )
            ],
            exit_code=2,
        ) from exc


def dump_json_strict(payload: Mapping[str, Any]) -> str:
    """Serialize payload deterministically with sort_keys=True and allow_nan=False."""
    bad_paths = preqc._find_non_finite_paths(payload)
    if bad_paths:
        raise TrailerPackError(
            f"Non-finite floating-point value(s) forbidden in JSON output: {', '.join(bad_paths)}",
            violations=[
                TrailerPackViolation(
                    gate="strict_finite_json",
                    code="NON_FINITE_NUMBER",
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


def compute_pack_sha256(pack: Mapping[str, Any]) -> str:
    """Compute canonical deterministic SHA-256 digest over pack excluding `pack_sha256`."""
    canonical_body = {k: v for k, v in pack.items() if k != "pack_sha256"}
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
        raise TrailerPackError(
            str(exc),
            violations=[
                TrailerPackViolation(
                    gate=v.gate,
                    code=v.code,
                    location=v.location,
                    message=v.message,
                )
                for v in exc.violations
            ],
            exit_code=2,
        ) from exc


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
        raise TrailerPackError(
            f"Refusing empty path for {label}",
            violations=[TrailerPackViolation("path_safety", "EMPTY_PATH", label, "Path cannot be empty.")],
            exit_code=2,
        )
    decoded = _decode_iterative(raw)
    if (
        "\x00" in raw
        or "\x00" in decoded
        or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw)
        or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in decoded)
    ):
        raise TrailerPackError(
            f"Refusing control/NUL characters in {label}: {raw!r}",
            violations=[TrailerPackViolation("path_safety", "CONTROL_CHAR_PATH", label, f"Unsafe characters in {raw!r}")],
            exit_code=2,
        )
    if _URI_SCHEME_RE.match(raw) or _URI_SCHEME_RE.match(decoded):
        raise TrailerPackError(
            f"Refusing URI scheme in {label}: {raw!r}",
            violations=[TrailerPackViolation("path_safety", "URI_SCHEME_PATH", label, f"Forbidden URI scheme in {raw!r}")],
            exit_code=2,
        )
    raw_segs = re.split(r"[/\\]+", raw)
    dec_segs = re.split(r"[/\\]+", decoded)
    p = Path(raw)
    if ".." in p.parts or ".." in raw_segs or ".." in dec_segs:
        raise TrailerPackError(
            f"Refusing path traversal ('..') for {label}: {raw!r}",
            violations=[TrailerPackViolation("path_safety", "PATH_TRAVERSAL", label, f"Forbidden '..' segment in {raw!r}")],
            exit_code=2,
        )
    return p


def _validate_dir_chain_nofollow(path: Path, label: str) -> Path:
    """Verify every component of an existing directory is a real non-symlink directory."""
    safe_path = _reject_unsafe_path_syntax(path, label)
    if safe_path.is_symlink():
        raise TrailerPackError(
            f"Refusing symlink for {label}: {safe_path}",
            violations=[TrailerPackViolation("path_safety", "SYMLINK_REFUSED", label, f"Symlink refused: {safe_path}")],
            exit_code=2,
        )
    try:
        dir_fd = preqc._open_dir_chain_nofollow(safe_path, label, create=False)
    except ValueError as exc:
        raise TrailerPackError(
            str(exc),
            violations=[TrailerPackViolation("path_safety", "SYMLINK_PARENT_REFUSED", label, str(exc))],
            exit_code=2,
        ) from exc
    except OSError as exc:
        raise TrailerPackError(
            f"Cannot open directory for {label} ({safe_path}): {exc}",
            violations=[TrailerPackViolation("path_safety", "DIR_OPEN_ERROR", label, str(exc))],
            exit_code=2,
        ) from exc
    if dir_fd is None:
        raise TrailerPackError(
            f"{label} directory not found: {safe_path}",
            violations=[TrailerPackViolation("path_safety", "DIR_NOT_FOUND", label, f"Directory not found: {safe_path}")],
            exit_code=2,
        )
    try:
        st = os.fstat(dir_fd)
        if not stat.S_ISDIR(st.st_mode):
            raise TrailerPackError(
                f"{label} is not a directory: {safe_path}",
                violations=[TrailerPackViolation("path_safety", "NOT_A_DIRECTORY", label, str(safe_path))],
                exit_code=2,
            )
    finally:
        os.close(dir_fd)
    return safe_path.resolve(strict=True)


def _read_text_nofollow_chain(path: Path, label: str) -> str:
    """Read a UTF-8 regular file via full-chain O_NOFOLLOW + O_NONBLOCK (never hangs on FIFOs)."""
    safe_path = _reject_unsafe_path_syntax(path, label)
    if not safe_path.name or safe_path.name in (".", ".."):
        raise TrailerPackError(
            f"Refusing invalid file path for {label}: {safe_path}",
            violations=[TrailerPackViolation("path_safety", "INVALID_FILE_PATH", label, str(safe_path))],
            exit_code=2,
        )
    if safe_path.is_symlink():
        raise TrailerPackError(
            f"Refusing symlink for {label}: {safe_path}",
            violations=[TrailerPackViolation("path_safety", "SYMLINK_REFUSED", label, f"Symlink refused: {safe_path}")],
            exit_code=2,
        )
    try:
        parent_fd = preqc._open_dir_chain_nofollow(safe_path.parent, label, create=False)
    except ValueError as exc:
        raise TrailerPackError(
            str(exc),
            violations=[TrailerPackViolation("path_safety", "SYMLINK_PARENT_REFUSED", label, str(exc))],
            exit_code=2,
        ) from exc
    if parent_fd is None:
        raise TrailerPackError(
            f"{label} not found: {safe_path}",
            violations=[TrailerPackViolation("path_safety", "FILE_NOT_FOUND", label, f"Not found: {safe_path}")],
            exit_code=2,
        )
    fd: int | None = None
    try:
        try:
            fd = os.open(
                safe_path.name,
                os.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK,
                dir_fd=parent_fd,
            )
        except FileNotFoundError as exc:
            raise TrailerPackError(
                f"{label} not found: {safe_path}",
                violations=[TrailerPackViolation("path_safety", "FILE_NOT_FOUND", label, f"Not found: {safe_path}")],
                exit_code=2,
            ) from exc
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise TrailerPackError(
                    f"Refusing symlink for {label} (O_NOFOLLOW): {safe_path}",
                    violations=[TrailerPackViolation("path_safety", "SYMLINK_REFUSED", label, str(safe_path))],
                    exit_code=2,
                ) from exc
            raise TrailerPackError(
                f"Cannot open {label} ({safe_path}): {exc}",
                violations=[TrailerPackViolation("path_safety", "FILE_OPEN_ERROR", label, str(exc))],
                exit_code=2,
            ) from exc

        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise TrailerPackError(
                f"Refusing non-regular file (FIFO/special/dir) for {label}: {safe_path}",
                violations=[TrailerPackViolation("path_safety", "NON_REGULAR_FILE", label, str(safe_path))],
                exit_code=2,
            )
        if st.st_size > MAX_TEXT_FILE_BYTES:
            raise TrailerPackError(
                f"{label} exceeds maximum safe text size ({MAX_TEXT_FILE_BYTES} bytes): {safe_path}",
                violations=[TrailerPackViolation("path_safety", "FILE_TOO_LARGE", label, str(safe_path))],
                exit_code=2,
            )

        raw_chunks: list[bytes] = []
        total_read = 0
        while True:
            chunk = os.read(fd, _SHA256_CHUNK_SIZE)
            if not chunk:
                break
            total_read += len(chunk)
            if total_read > MAX_TEXT_FILE_BYTES:
                raise TrailerPackError(
                    f"{label} exceeds maximum safe text size ({MAX_TEXT_FILE_BYTES} bytes): {safe_path}",
                    violations=[TrailerPackViolation("path_safety", "FILE_TOO_LARGE", label, str(safe_path))],
                    exit_code=2,
                )
            raw_chunks.append(chunk)
        raw_bytes = b"".join(raw_chunks)
        try:
            return raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise TrailerPackError(
                f"Invalid UTF-8 text in {label} ({safe_path}): {exc}",
                violations=[TrailerPackViolation("strict_finite_json", "INVALID_UTF8", label, str(exc))],
                exit_code=2,
            ) from exc
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        os.close(parent_fd)


def _validate_relative_path_syntax(raw_ref: Any, *, location: str) -> list[str]:
    """Validate that a manifest-relative path is strictly relative, POSIX, and traversal-free."""
    if not isinstance(raw_ref, str) or not raw_ref.strip():
        raise TrailerPackError(
            f"{location}: asset path must be a non-empty relative string (got {raw_ref!r})",
            violations=[TrailerPackViolation("path_safety", "INVALID_ASSET_PATH", location, f"Invalid asset path {raw_ref!r}")],
            exit_code=2,
        )
    raw = raw_ref.strip()
    decoded = _decode_iterative(raw)
    if (
        "\x00" in raw
        or "\x00" in decoded
        or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw)
        or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in decoded)
    ):
        raise TrailerPackError(
            f"{location}: asset path contains control/NUL characters: {raw!r}",
            violations=[TrailerPackViolation("path_safety", "ASSET_PATH_CONTROL_CHAR", location, f"Unsafe characters in {raw!r}")],
            exit_code=2,
        )
    if _URI_SCHEME_RE.match(raw) or _URI_SCHEME_RE.match(decoded):
        raise TrailerPackError(
            f"{location}: asset path uses forbidden URI scheme: {raw!r}",
            violations=[TrailerPackViolation("path_safety", "ASSET_URI_SCHEME", location, f"Forbidden URI scheme: {raw!r}")],
            exit_code=2,
        )
    if (
        raw.startswith(("/", "\\", "~"))
        or decoded.startswith(("/", "\\", "~"))
        or re.match(r"^[A-Za-z]:", raw)
        or re.match(r"^[A-Za-z]:", decoded)
    ):
        raise TrailerPackError(
            f"{location}: asset path must be relative to asset root (got absolute path {raw!r})",
            violations=[TrailerPackViolation("path_safety", "ASSET_ABSOLUTE_PATH", location, f"Forbidden absolute path: {raw!r}")],
            exit_code=2,
        )
    raw_segs = re.split(r"[/\\]+", raw)
    dec_segs = re.split(r"[/\\]+", decoded)
    if ".." in raw_segs or ".." in dec_segs:
        raise TrailerPackError(
            f"{location}: asset path uses forbidden path traversal ('..'): {raw!r}",
            violations=[TrailerPackViolation("path_safety", "ASSET_PATH_TRAVERSAL", location, f"Forbidden '..' in {raw!r}")],
            exit_code=2,
        )
    if "\\" in raw or "\\" in decoded:
        raise TrailerPackError(
            f"{location}: asset path must use POSIX '/' separators (backslash forbidden): {raw!r}",
            violations=[TrailerPackViolation("path_safety", "ASSET_BACKSLASH_PATH", location, f"Backslash forbidden in {raw!r}")],
            exit_code=2,
        )
    rel_parts = [p for p in raw_segs if p and p != "."]
    if not rel_parts:
        raise TrailerPackError(
            f"{location}: asset path resolves to directory root: {raw!r}",
            violations=[TrailerPackViolation("path_safety", "ASSET_ROOT_REF", location, f"Invalid asset path: {raw!r}")],
            exit_code=2,
        )
    return rel_parts


def _inspect_relative_file_in_root(
    asset_root_resolved: Path,
    raw_ref: Any,
    *,
    location: str,
    require_exists: bool,
    read_text: bool = False,
) -> tuple[str, str | None, int | None, Path | None, str | None]:
    """Inspect/hash (and optionally read UTF-8 text from) a relative file strictly inside asset_root.

    Enforces dir_fd + O_NOFOLLOW + O_NONBLOCK + S_ISREG so symlinks, traversal,
    and FIFOs fail closed immediately with exit_code=2 without ever hanging.

    Returns (norm_rel, sha256_or_none, size_bytes_or_none, resolved_path_or_none, text_or_none).
    If the file does not exist:
      - require_exists=True -> raises TrailerPackError(exit_code=1)
      - require_exists=False -> returns (norm_rel, None, None, None, None)
    """
    rel_parts = _validate_relative_path_syntax(raw_ref, location=location)
    norm_rel = "/".join(rel_parts)

    cur_fd = os.open(
        os.fspath(asset_root_resolved),
        os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW | _O_NONBLOCK,
    )
    walked_parts: list[str] = []
    file_fd: int | None = None
    try:
        for part in rel_parts[:-1]:
            walked_parts.append(part)
            try:
                next_fd = os.open(
                    part,
                    os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW | _O_NONBLOCK,
                    dir_fd=cur_fd,
                )
            except FileNotFoundError as exc:
                if require_exists:
                    raise TrailerPackError(
                        f"{location}: referenced file directory not found inside root: {norm_rel}",
                        violations=[
                            TrailerPackViolation(
                                "disclosure_end_card_and_captions" if read_text else "path_safety",
                                "REFERENCED_FILE_MISSING",
                                location,
                                f"Referenced file not found inside root: {norm_rel}",
                            )
                        ],
                        exit_code=1,
                    ) from exc
                return norm_rel, None, None, None, None
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                    try:
                        st_anc = os.lstat(part, dir_fd=cur_fd)
                        if stat.S_ISLNK(st_anc.st_mode):
                            raise TrailerPackError(
                                f"{location}: refusing symlink ancestor directory in asset path: {'/'.join(walked_parts)}",
                                violations=[
                                    TrailerPackViolation(
                                        "path_safety",
                                        "ASSET_SYMLINK_PARENT",
                                        location,
                                        f"Symlink ancestor directory refused: {'/'.join(walked_parts)}",
                                    )
                                ],
                                exit_code=2,
                            ) from exc
                    except OSError:
                        pass
                    raise TrailerPackError(
                        f"{location}: non-directory ancestor in asset path: {'/'.join(walked_parts)}",
                        violations=[
                            TrailerPackViolation(
                                "path_safety",
                                "ASSET_NON_DIR_PARENT",
                                location,
                                f"Non-directory ancestor: {'/'.join(walked_parts)}",
                            )
                        ],
                        exit_code=2,
                    ) from exc
                raise TrailerPackError(
                    f"{location}: cannot traverse asset path {'/'.join(walked_parts)}: {exc}",
                    violations=[TrailerPackViolation("path_safety", "ASSET_OPEN_ERROR", location, str(exc))],
                    exit_code=2,
                ) from exc
            os.close(cur_fd)
            cur_fd = next_fd

        leaf = rel_parts[-1]
        try:
            file_fd = os.open(
                leaf,
                os.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK,
                dir_fd=cur_fd,
            )
        except FileNotFoundError as exc:
            if require_exists:
                raise TrailerPackError(
                    f"{location}: referenced file not found inside root: {norm_rel}",
                    violations=[
                        TrailerPackViolation(
                            "disclosure_end_card_and_captions" if read_text else "path_safety",
                            "REFERENCED_FILE_MISSING",
                            location,
                            f"Referenced file not found inside root: {norm_rel}",
                        )
                    ],
                    exit_code=1,
                ) from exc
            return norm_rel, None, None, None, None
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise TrailerPackError(
                    f"{location}: refusing symlink asset file (O_NOFOLLOW): {norm_rel}",
                    violations=[
                        TrailerPackViolation(
                            "path_safety",
                            "ASSET_SYMLINK_REFUSED",
                            location,
                            f"Symlink asset refused: {norm_rel}",
                        )
                    ],
                    exit_code=2,
                ) from exc
            raise TrailerPackError(
                f"{location}: cannot open asset {norm_rel}: {exc}",
                violations=[TrailerPackViolation("path_safety", "ASSET_OPEN_ERROR", location, str(exc))],
                exit_code=2,
            ) from exc

        st = os.fstat(file_fd)
        if not stat.S_ISREG(st.st_mode):
            raise TrailerPackError(
                f"{location}: refusing non-regular file (FIFO/special/dir): {norm_rel}",
                violations=[
                    TrailerPackViolation(
                        "path_safety",
                        "ASSET_NON_REGULAR",
                        location,
                        f"Asset is not a regular file: {norm_rel}",
                    )
                ],
                exit_code=2,
            )
        if read_text and st.st_size > MAX_TEXT_FILE_BYTES:
            raise TrailerPackError(
                f"{location}: caption/text file exceeds {MAX_TEXT_FILE_BYTES} bytes: {norm_rel}",
                violations=[TrailerPackViolation("path_safety", "FILE_TOO_LARGE", location, norm_rel)],
                exit_code=2,
            )

        target_path = asset_root_resolved.joinpath(*rel_parts)
        resolved = target_path.resolve(strict=True)
        if not resolved.is_relative_to(asset_root_resolved):
            raise TrailerPackError(
                f"{location}: asset escapes allowed root ({asset_root_resolved}): {resolved}",
                violations=[
                    TrailerPackViolation(
                        "path_safety",
                        "ASSET_OUT_OF_ROOT",
                        location,
                        f"Asset escapes allowed root: {norm_rel}",
                    )
                ],
                exit_code=2,
            )
        st_resolved = os.stat(resolved)
        if (st.st_dev, st.st_ino) != (st_resolved.st_dev, st_resolved.st_ino):
            raise TrailerPackError(
                f"{location}: concurrent path modification detected while opening asset: {norm_rel}",
                violations=[
                    TrailerPackViolation(
                        "path_safety",
                        "ASSET_RACE_DETECTED",
                        location,
                        f"Inode mismatch detected for {norm_rel}",
                    )
                ],
                exit_code=2,
            )

        hasher = hashlib.sha256()
        total_bytes = 0
        raw_chunks: list[bytes] = []
        while True:
            chunk = os.read(file_fd, _SHA256_CHUNK_SIZE)
            if not chunk:
                break
            hasher.update(chunk)
            total_bytes += len(chunk)
            if read_text:
                if total_bytes > MAX_TEXT_FILE_BYTES:
                    raise TrailerPackError(
                        f"{location}: text file exceeds {MAX_TEXT_FILE_BYTES} bytes: {norm_rel}",
                        violations=[TrailerPackViolation("path_safety", "FILE_TOO_LARGE", location, norm_rel)],
                        exit_code=2,
                    )
                raw_chunks.append(chunk)

        text_out: str | None = None
        if read_text:
            try:
                text_out = b"".join(raw_chunks).decode("utf-8-sig")
            except UnicodeDecodeError as exc:
                raise TrailerPackError(
                    f"{location}: invalid UTF-8 text in {norm_rel}: {exc}",
                    violations=[TrailerPackViolation("strict_finite_json", "INVALID_UTF8", location, str(exc))],
                    exit_code=2,
                ) from exc

        return norm_rel, hasher.hexdigest(), total_bytes, resolved, text_out
    finally:
        if file_fd is not None:
            try:
                os.close(file_fd)
            except OSError:
                pass
        os.close(cur_fd)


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
        raise TrailerPackError(
            str(exc),
            violations=[TrailerPackViolation("path_safety", "OUTPUT_SYMLINK_OR_INVALID", label, str(exc))],
            exit_code=2,
        ) from exc

    abs_dest = Path(os.path.realpath(os.fspath(safe_dest)))
    if output_root is not None:
        root_resolved = _validate_dir_chain_nofollow(output_root, "--output-root")
        if not abs_dest.is_relative_to(root_resolved):
            raise TrailerPackError(
                f"Refusing out-of-root output path for {label}: {safe_dest} (allowed root: {root_resolved})",
                violations=[
                    TrailerPackViolation(
                        "path_safety",
                        "OUTPUT_OUT_OF_ROOT",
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
        raise TrailerPackError(
            f"Refusing symlink for {label}: {safe_dir}",
            violations=[TrailerPackViolation("path_safety", "SYMLINK_REFUSED", label, str(safe_dir))],
            exit_code=2,
        )
    try:
        dir_fd = preqc._open_dir_chain_nofollow(safe_dir, label, create=False)
    except ValueError as exc:
        raise TrailerPackError(
            str(exc),
            violations=[TrailerPackViolation("path_safety", "SYMLINK_PARENT_REFUSED", label, str(exc))],
            exit_code=2,
        ) from exc
    if dir_fd is not None:
        try:
            st = os.fstat(dir_fd)
            if not stat.S_ISDIR(st.st_mode):
                raise TrailerPackError(
                    f"Refusing non-directory target for {label}: {safe_dir}",
                    violations=[TrailerPackViolation("path_safety", "NOT_A_DIRECTORY", label, str(safe_dir))],
                    exit_code=2,
                )
        finally:
            os.close(dir_fd)

    abs_dir = Path(os.path.realpath(os.fspath(safe_dir)))
    if output_root is not None:
        root_resolved = _validate_dir_chain_nofollow(output_root, "--output-root")
        if not abs_dir.is_relative_to(root_resolved):
            raise TrailerPackError(
                f"Refusing out-of-root output directory for {label}: {safe_dir} (allowed root: {root_resolved})",
                violations=[
                    TrailerPackViolation(
                        "path_safety",
                        "OUTPUT_OUT_OF_ROOT",
                        label,
                        f"Output directory {safe_dir} escapes allowed output root {root_resolved}.",
                    )
                ],
                exit_code=2,
            )
    return safe_dir


# ---------------------------------------------------------------------------
# Recursive Tree Iterators & Domain Parsers
# ---------------------------------------------------------------------------

def _iter_strings(obj: Any, path: str = "$") -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    if isinstance(obj, str):
        out.append((path, obj))
    elif isinstance(obj, Mapping):
        for k in sorted(obj.keys(), key=lambda x: str(x)):
            out.extend(_iter_strings(obj[k], f"{path}.{k}"))
    elif isinstance(obj, Sequence) and not isinstance(obj, (str, bytes, bytearray)):
        for idx, item in enumerate(obj):
            out.extend(_iter_strings(item, f"{path}[{idx}]"))
    return out


def _iter_kv(obj: Any, path: str = "$") -> list[tuple[str, str, Any]]:
    out: list[tuple[str, str, Any]] = []
    if isinstance(obj, Mapping):
        for k in sorted(obj.keys(), key=lambda x: str(x)):
            ks = str(k)
            child_path = f"{path}.{ks}"
            out.append((child_path, ks, obj[k]))
            out.extend(_iter_kv(obj[k], child_path))
    elif isinstance(obj, Sequence) and not isinstance(obj, (str, bytes, bytearray)):
        for idx, item in enumerate(obj):
            out.extend(_iter_kv(item, f"{path}[{idx}]"))
    return out


def _canonical_aspect_label(decimal_val: float) -> str:
    for label, target in _CANONICAL_ASPECT_LABELS:
        if abs(decimal_val - target) <= ASPECT_UNIFORMITY_TOLERANCE:
            return label
    return f"{round(decimal_val, 3)}:1"


def _parse_aspect_ratio(
    raw: Any,
    *,
    location: str,
    violations: list[TrailerPackViolation],
) -> tuple[float | None, str | None]:
    """Parse aspect_ratio into (decimal_ratio, canonical_label) or record a violation."""
    if raw is None:
        violations.append(
            TrailerPackViolation(
                gate="aspect_ratio_and_fps_uniformity",
                code="MISSING_ASPECT_RATIO",
                location=location,
                message="Shot requires a valid positive 'aspect_ratio' (e.g. '16:9', '2.39:1', '9:16').",
            )
        )
        return None, None

    if isinstance(raw, bool):
        violations.append(
            TrailerPackViolation(
                gate="aspect_ratio_and_fps_uniformity",
                code="INVALID_ASPECT_RATIO",
                location=location,
                message=f"aspect_ratio cannot be boolean (got {raw!r}).",
            )
        )
        return None, None

    if isinstance(raw, Mapping):
        w = raw.get("width")
        h = raw.get("height")
        if not (_is_strict_int(w) and _is_strict_int(h)):
            violations.append(
                TrailerPackViolation(
                    gate="aspect_ratio_and_fps_uniformity",
                    code="INVALID_ASPECT_RATIO",
                    location=location,
                    message=f"aspect_ratio object requires strict integer 'width' and 'height' (got {raw!r}).",
                )
            )
            return None, None
        if not (MIN_RESOLUTION_WIDTH <= w <= MAX_RESOLUTION_WIDTH) or not (
            MIN_RESOLUTION_HEIGHT <= h <= MAX_RESOLUTION_HEIGHT
        ):
            violations.append(
                TrailerPackViolation(
                    gate="aspect_ratio_and_fps_uniformity",
                    code="INVALID_DIMENSIONS",
                    location=location,
                    message=f"aspect_ratio dimensions {w}x{h} outside valid bounds.",
                )
            )
            return None, None
        dec = float(w) / float(h)
        return round(dec, 4), _canonical_aspect_label(dec)

    if isinstance(raw, (int, float)):
        if not math.isfinite(float(raw)):
            violations.append(
                TrailerPackViolation(
                    gate="aspect_ratio_and_fps_uniformity",
                    code="INVALID_ASPECT_RATIO",
                    location=location,
                    message=f"aspect_ratio must be finite (got {raw!r}).",
                )
            )
            return None, None
        dec = float(raw)
        if not (MIN_ASPECT_DECIMAL <= dec <= MAX_ASPECT_DECIMAL):
            violations.append(
                TrailerPackViolation(
                    gate="aspect_ratio_and_fps_uniformity",
                    code="INVALID_ASPECT_RATIO",
                    location=location,
                    message=f"aspect_ratio={dec} outside valid range [{MIN_ASPECT_DECIMAL}, {MAX_ASPECT_DECIMAL}].",
                )
            )
            return None, None
        return round(dec, 4), _canonical_aspect_label(dec)

    if isinstance(raw, str):
        cleaned = preqc.fold_canon_confusables(raw).strip()
        m_pair = _ASPECT_RATIO_PAIR_RE.match(cleaned)
        if m_pair:
            a = float(m_pair.group("a"))
            b = float(m_pair.group("b"))
            if a <= 0.0 or b <= 0.0 or not (math.isfinite(a) and math.isfinite(b)):
                violations.append(
                    TrailerPackViolation(
                        gate="aspect_ratio_and_fps_uniformity",
                        code="INVALID_ASPECT_RATIO",
                        location=location,
                        message=f"aspect_ratio components must be strictly positive (got {raw!r}).",
                    )
                )
                return None, None
            dec = a / b
            if not (MIN_ASPECT_DECIMAL <= dec <= MAX_ASPECT_DECIMAL):
                violations.append(
                    TrailerPackViolation(
                        gate="aspect_ratio_and_fps_uniformity",
                        code="INVALID_ASPECT_RATIO",
                        location=location,
                        message=f"aspect_ratio={raw!r} ({dec:.4f}) outside valid range [{MIN_ASPECT_DECIMAL}, {MAX_ASPECT_DECIMAL}].",
                    )
                )
                return None, None
            return round(dec, 4), _canonical_aspect_label(dec)

        m_dec = _ASPECT_DECIMAL_RE.match(cleaned)
        if m_dec:
            dec = float(m_dec.group("val"))
            if not (MIN_ASPECT_DECIMAL <= dec <= MAX_ASPECT_DECIMAL):
                violations.append(
                    TrailerPackViolation(
                        gate="aspect_ratio_and_fps_uniformity",
                        code="INVALID_ASPECT_RATIO",
                        location=location,
                        message=f"aspect_ratio={raw!r} outside valid range [{MIN_ASPECT_DECIMAL}, {MAX_ASPECT_DECIMAL}].",
                    )
                )
                return None, None
            return round(dec, 4), _canonical_aspect_label(dec)

    violations.append(
        TrailerPackViolation(
            gate="aspect_ratio_and_fps_uniformity",
            code="INVALID_ASPECT_RATIO",
            location=location,
            message=f"Unrecognized aspect_ratio {raw!r}; use formats like '16:9', '2.39:1', or '9:16'.",
        )
    )
    return None, None


def _parse_fps(
    raw: Any,
    *,
    location: str,
    violations: list[TrailerPackViolation],
) -> float | None:
    if raw is None:
        violations.append(
            TrailerPackViolation(
                gate="aspect_ratio_and_fps_uniformity",
                code="MISSING_FPS",
                location=location,
                message="Shot requires a valid positive finite numeric 'fps'.",
            )
        )
        return None
    if not _is_strict_finite_number(raw):
        violations.append(
            TrailerPackViolation(
                gate="aspect_ratio_and_fps_uniformity",
                code="INVALID_FPS",
                location=location,
                message=f"fps must be a strict finite positive number (got {raw!r}).",
            )
        )
        return None
    fps_f = float(raw)
    if fps_f <= 0.0 or not (MIN_FPS <= fps_f <= MAX_FPS):
        violations.append(
            TrailerPackViolation(
                gate="aspect_ratio_and_fps_uniformity",
                code="FPS_OUT_OF_RANGE",
                location=location,
                message=f"fps={fps_f} outside valid trailer delivery bounds [{MIN_FPS}, {MAX_FPS}].",
            )
        )
        return None
    return round(fps_f, 3)


def _normalize_entity_token(raw: str) -> str:
    folded = preqc.fold_canon_confusables(raw).strip().lower()
    return re.sub(r"[\s\-]+", "_", folded)


def _parse_canon_frequency(
    raw: Any,
    *,
    location: str,
    violations: list[TrailerPackViolation],
) -> str | None:
    """Normalize shot frequency tag to '432 Hz', '528 Hz', '432->528', '528->432', or 'silence'."""
    if raw is None:
        return None
    if isinstance(raw, bool):
        violations.append(
            TrailerPackViolation(
                gate="shot_continuity_matrix",
                code="INVALID_CANON_FREQUENCY",
                location=location,
                message=f"Frequency cannot be boolean (got {raw!r}).",
            )
        )
        return None
    if isinstance(raw, (int, float)):
        if not math.isfinite(float(raw)):
            violations.append(
                TrailerPackViolation(
                    gate="shot_continuity_matrix",
                    code="INVALID_CANON_FREQUENCY",
                    location=location,
                    message=f"Frequency must be finite (got {raw!r}).",
                )
            )
            return None
        hz = float(raw)
        if abs(hz - 432.0) < 1e-6:
            return "432 Hz"
        if abs(hz - 528.0) < 1e-6:
            return "528 Hz"
        if hz == 0.0:
            return "silence"
        violations.append(
            TrailerPackViolation(
                gate="shot_continuity_matrix",
                code="INVALID_CANON_FREQUENCY",
                location=location,
                message=(
                    f"Non-canon frequency {raw!r} Hz; Fractured Code v7.1 frequencies "
                    "are 432 Hz (cage), 528 Hz (awakening), '432->528' (shift), or 'silence'."
                ),
            )
        )
        return None

    if isinstance(raw, str):
        cleaned = preqc.fold_canon_confusables(raw).strip()
        if not cleaned:
            return None
        low = cleaned.lower()
        if low in ("silence", "silent", "none", "muted", "drop"):
            return "silence"
        if low in ("transition", "shift", "crossover", "fracture", "hybrid"):
            return "432->528"
        if low in ("cage", "compliance"):
            return "432 Hz"
        if low in ("awakening", "resistance", "refusal", "cascade"):
            return "528 Hz"
        m_cross = _FREQ_CROSS_RE.match(cleaned)
        if m_cross:
            a_hz = m_cross.group("a_hz")
            b_hz = m_cross.group("b_hz")
            if a_hz != b_hz:
                return f"{a_hz}->{b_hz}"
            return f"{a_hz} Hz"
        m_num = _FREQ_NUM_RE.match(cleaned)
        if m_num:
            hz = float(m_num.group("hz"))
            if abs(hz - 432.0) < 1e-6:
                return "432 Hz"
            if abs(hz - 528.0) < 1e-6:
                return "528 Hz"
        violations.append(
            TrailerPackViolation(
                gate="shot_continuity_matrix",
                code="INVALID_CANON_FREQUENCY",
                location=location,
                message=(
                    f"Non-canon frequency {raw!r}; Fractured Code v7.1 frequencies "
                    "are '432 Hz', '528 Hz', '432->528', or 'silence'."
                ),
            )
        )
        return None

    violations.append(
        TrailerPackViolation(
            gate="shot_continuity_matrix",
            code="INVALID_CANON_FREQUENCY",
            location=location,
            message=f"Invalid frequency type {type(raw).__name__} (expected number or string).",
        )
    )
    return None


def _parse_vtt_timestamp(raw: str) -> float:
    m = _VTT_TIME_RE.fullmatch(raw.strip())
    if not m:
        raise ValueError(f"Invalid WebVTT timestamp: {raw!r}")
    hours = int(m.group("h")) if m.group("h") is not None else 0
    minutes = int(m.group("m"))
    secs = int(m.group("s"))
    ms = int(m.group("ms"))
    return hours * 3600.0 + minutes * 60.0 + secs + (ms / 1000.0)


def _validate_vtt_content(
    content: str,
    *,
    max_chars_per_line: int = shortform_assembler.DEFAULT_MAX_CHARS_PER_LINE,
    max_lines: int = shortform_assembler.DEFAULT_MAX_LINES,
    max_cps: float = shortform_assembler.DEFAULT_MAX_CPS,
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """Parse and validate WebVTT subtitle content into (cues, errors, warnings)."""
    cleaned = content.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not cleaned:
        return [], ["WebVTT content is empty."], []

    raw_lines = cleaned.split("\n")
    first_line = raw_lines[0].strip()
    if not first_line.startswith("WEBVTT"):
        return [], ["WebVTT content must start with 'WEBVTT' header line."], []

    body = "\n".join(raw_lines[1:]).strip()
    if not body:
        return [], ["WebVTT contains header only and zero subtitle cues."], []

    blocks = re.split(r"\n{2,}", body)
    cues: list[dict[str, Any]] = []
    errors: list[str] = []
    warnings: list[str] = []
    prev_end: float | None = None

    for block_idx, block in enumerate(blocks, start=1):
        lines = [ln.rstrip() for ln in block.split("\n") if ln.rstrip() != ""]
        if not lines:
            continue
        # Skip WebVTT NOTE / STYLE / REGION blocks
        if lines[0].startswith(("NOTE", "STYLE", "REGION")):
            continue

        if "-->" in lines[0]:
            time_line = lines[0].strip()
            text_lines = lines[1:]
        elif len(lines) >= 2 and "-->" in lines[1]:
            time_line = lines[1].strip()
            text_lines = lines[2:]
        else:
            errors.append(f"WebVTT block {block_idx}: missing '-->' cue timing line.")
            continue

        parts = [p.strip() for p in time_line.split("-->", 1)]
        end_token = parts[1].split()[0] if parts[1] else ""
        try:
            start_s = _parse_vtt_timestamp(parts[0])
            end_s = _parse_vtt_timestamp(end_token)
        except ValueError as exc:
            errors.append(f"WebVTT block {block_idx}: {exc}")
            continue

        text = "\n".join(text_lines).strip()
        if not text:
            errors.append(f"WebVTT cue {len(cues) + 1}: empty subtitle cue text.")
        if end_s <= start_s:
            errors.append(
                f"WebVTT cue {len(cues) + 1}: end timestamp ({end_s:.3f}s) must be greater than start ({start_s:.3f}s)."
            )
        if prev_end is not None and start_s < prev_end:
            errors.append(
                f"WebVTT cue {len(cues) + 1}: overlaps previous cue ({start_s:.3f}s < {prev_end:.3f}s)."
            )
        prev_end = max(prev_end, end_s) if prev_end is not None else end_s

        if len(text_lines) > max_lines:
            warnings.append(
                f"WebVTT cue {len(cues) + 1}: {len(text_lines)} lines exceeds recommended max {max_lines}."
            )
        for li, ln in enumerate(text_lines, start=1):
            if len(ln) > max_chars_per_line:
                warnings.append(
                    f"WebVTT cue {len(cues) + 1} line {li}: {len(ln)} chars exceeds {max_chars_per_line}."
                )
        dur = end_s - start_s
        if dur > 0 and text:
            cps = len(text.replace("\n", " ")) / dur
            if cps > max_cps:
                warnings.append(
                    f"WebVTT cue {len(cues) + 1}: reading speed {cps:.1f} chars/sec exceeds {max_cps:.1f}."
                )

        cues.append(
            {
                "index": len(cues) + 1,
                "start_sec": round(start_s, 3),
                "end_sec": round(end_s, 3),
                "text": text,
            }
        )

    if not cues and not errors:
        errors.append("WebVTT contains zero subtitle cues.")
    return cues, errors, warnings


def _load_world_tokens_registries(
    world_tokens_path: Path | None,
) -> tuple[frozenset[str], frozenset[str], Mapping[str, str], Mapping[str, str], bool]:
    """Load character & location registries from WORLD_TOKENS.json (or built-in Canon v7.1 defaults)."""
    if world_tokens_path is None:
        return (
            DEFAULT_CANON_CHARACTERS,
            DEFAULT_CANON_LOCATIONS,
            CHARACTER_ID_ALIASES,
            LOCATION_ID_ALIASES,
            False,
        )
    raw_text = _read_text_nofollow_chain(world_tokens_path, "--world-tokens")
    doc = parse_json_strict(raw_text, str(world_tokens_path))
    if not isinstance(doc, Mapping):
        raise TrailerPackError(
            f"--world-tokens must be a JSON object: {world_tokens_path}",
            violations=[
                TrailerPackViolation(
                    "strict_finite_json",
                    "INVALID_WORLD_TOKENS",
                    str(world_tokens_path),
                    "WORLD_TOKENS must be a JSON object.",
                )
            ],
            exit_code=2,
        )
    chars_obj = doc.get("characters")
    locs_obj = doc.get("locations")
    if not isinstance(chars_obj, Mapping) or not isinstance(locs_obj, Mapping):
        raise TrailerPackError(
            f"--world-tokens must contain 'characters' and 'locations' objects: {world_tokens_path}",
            violations=[
                TrailerPackViolation(
                    "strict_finite_json",
                    "INVALID_WORLD_TOKENS",
                    str(world_tokens_path),
                    "Missing 'characters' or 'locations' mapping.",
                )
            ],
            exit_code=2,
        )

    chars: set[str] = set()
    char_aliases: dict[str, str] = {}
    for cid, cmeta in chars_obj.items():
        norm_cid = _normalize_entity_token(str(cid))
        chars.add(norm_cid)
        char_aliases[norm_cid] = norm_cid
        if isinstance(cmeta, Mapping):
            disp = cmeta.get("display_name")
            if isinstance(disp, str) and disp.strip():
                char_aliases[_normalize_entity_token(disp)] = norm_cid

    locs: set[str] = set()
    loc_aliases: dict[str, str] = {}
    for lid, lmeta in locs_obj.items():
        norm_lid = _normalize_entity_token(str(lid))
        locs.add(norm_lid)
        loc_aliases[norm_lid] = norm_lid
        if isinstance(lmeta, Mapping) and isinstance(lmeta.get("aliases"), Sequence) and not isinstance(lmeta.get("aliases"), (str, bytes)):
            for al in lmeta["aliases"]:
                if isinstance(al, str) and al.strip():
                    loc_aliases[_normalize_entity_token(al)] = norm_lid

    return frozenset(chars), frozenset(locs), char_aliases, loc_aliases, True


# ---------------------------------------------------------------------------
# Gate Validators
# ---------------------------------------------------------------------------

def _check_secrets_and_placeholders(
    manifest: Mapping[str, Any],
    violations: list[TrailerPackViolation],
    *,
    extra_strings: Sequence[tuple[str, str]] = (),
) -> None:
    """Reject secret-like keys/values and unresolved placeholder tokens across all fields."""
    for kv_path, key_name, val in _iter_kv(manifest):
        folded_key = preqc.fold_canon_confusables(key_name).strip().lower()
        is_secret_key = (
            folded_key in festival_bundle._FORBIDDEN_SECRET_KEY_NAMES
            or any(folded_key.endswith(suf) for suf in festival_bundle._FORBIDDEN_SECRET_KEY_SUFFIXES)
        )
        if is_secret_key and val not in (None, "", False):
            violations.append(
                TrailerPackViolation(
                    gate="zero_secrets_and_placeholders",
                    code="SECRET_KEY_FORBIDDEN",
                    location=kv_path,
                    message=f"Secret-like field {key_name!r} is forbidden in trailer cut manifests.",
                )
            )

    all_strings = list(_iter_strings(manifest)) + list(extra_strings)
    for loc, raw_val in all_strings:
        if not raw_val:
            continue
        folded = preqc.fold_canon_confusables(raw_val)

        secret_hit = False
        for desc, pat in festival_bundle._SECRET_PATTERNS:
            if pat.search(raw_val) or pat.search(folded):
                violations.append(
                    TrailerPackViolation(
                        gate="zero_secrets_and_placeholders",
                        code="SECRET_PATTERN_DETECTED",
                        location=loc,
                        message=f"Forbidden secret-like pattern detected ({desc}).",
                    )
                )
                secret_hit = True
                break
        if secret_hit:
            continue

        m_ph = festival_bundle._PLACEHOLDER_CI_RE.search(folded)
        if m_ph:
            violations.append(
                TrailerPackViolation(
                    gate="zero_secrets_and_placeholders",
                    code="PLACEHOLDER_DETECTED",
                    location=loc,
                    message=f"Unresolved placeholder token {m_ph.group(0)!r} is forbidden.",
                )
            )
            continue

        m_todo = festival_bundle._TODO_UPPER_RE.search(folded) or festival_bundle._TODO_MARKED_RE.search(folded)
        if m_todo:
            violations.append(
                TrailerPackViolation(
                    gate="zero_secrets_and_placeholders",
                    code="PLACEHOLDER_DETECTED",
                    location=loc,
                    message=f"Unresolved TODO marker {m_todo.group(0)!r} is forbidden.",
                )
            )
            continue

        m_br = festival_bundle._BRACKET_PLACEHOLDER_RE.search(folded)
        if m_br:
            violations.append(
                TrailerPackViolation(
                    gate="zero_secrets_and_placeholders",
                    code="PLACEHOLDER_DETECTED",
                    location=loc,
                    message=f"Unresolved template placeholder {m_br.group(0)!r} is forbidden.",
                )
            )


def _check_canon_v7_1_compliance(
    manifest: Mapping[str, Any],
    violations: list[TrailerPackViolation],
    *,
    extra_texts: Sequence[tuple[str, str]] = (),
) -> None:
    """Gate 6: Canon v7.1 & public-copy lint across all manifest fields, captions, credits, and titles."""
    # Structured canon_version / book_info / chapters / launch date / pricing
    raw_cv = manifest.get("canon_version")
    if raw_cv is not None:
        if not isinstance(raw_cv, str) or preqc.fold_canon_confusables(raw_cv).strip().lower() != "v7.1":
            violations.append(
                TrailerPackViolation(
                    gate="canon_v7_1",
                    code="CANON_VERSION_MISMATCH",
                    location="$.canon_version",
                    message=f"canon_version must be 'v7.1' (got {raw_cv!r}).",
                )
            )

    for kv_path, key_name, val in _iter_kv(manifest):
        k_low = preqc.fold_canon_confusables(key_name).strip().lower()
        if k_low in festival_bundle._EXPLICIT_CHAPTER_COUNT_KEYS or k_low == "chapters":
            if isinstance(val, Sequence) and not isinstance(val, (str, bytes)):
                if len(val) != CANON_CHAPTER_COUNT:
                    violations.append(
                        TrailerPackViolation(
                            gate="canon_v7_1",
                            code="CANON_CHAPTER_COUNT_DRIFT",
                            location=kv_path,
                            message=f"Canon v7.1 requires exactly {CANON_CHAPTER_COUNT} chapters (got list of {len(val)}).",
                        )
                    )
            elif not _is_strict_int(val) or val != CANON_CHAPTER_COUNT:
                violations.append(
                    TrailerPackViolation(
                        gate="canon_v7_1",
                        code="CANON_CHAPTER_COUNT_DRIFT",
                        location=kv_path,
                        message=f"Canon v7.1 requires exactly {CANON_CHAPTER_COUNT} chapters (got {val!r}).",
                    )
                )
        elif k_low == "epilogue":
            if val is not True:
                violations.append(
                    TrailerPackViolation(
                        gate="canon_v7_1",
                        code="CANON_EPILOGUE_DRIFT",
                        location=kv_path,
                        message=f"Canon v7.1 requires epilogue=true (got {val!r}).",
                    )
                )
        elif k_low in festival_bundle._EXPLICIT_LAUNCH_PRICE_KEYS:
            if not _is_strict_finite_number(val) or abs(float(val) - CANON_LAUNCH_PRICE_USD) > 1e-6:
                violations.append(
                    TrailerPackViolation(
                        gate="canon_v7_1",
                        code="CANON_PRICING_DRIFT",
                        location=kv_path,
                        message=f"Canon v7.1 launch price must be ${CANON_LAUNCH_PRICE_USD:.2f} (got {val!r}).",
                    )
                )
        elif k_low in festival_bundle._EXPLICIT_REGULAR_PRICE_KEYS:
            if not _is_strict_finite_number(val) or abs(float(val) - CANON_REGULAR_PRICE_USD) > 1e-6:
                violations.append(
                    TrailerPackViolation(
                        gate="canon_v7_1",
                        code="CANON_PRICING_DRIFT",
                        location=kv_path,
                        message=f"Canon v7.1 regular price must be ${CANON_REGULAR_PRICE_USD:.2f} (got {val!r}).",
                    )
                )
        elif k_low in festival_bundle._EXPLICIT_LAUNCH_DATE_KEYS:
            if isinstance(val, bool):
                violations.append(
                    TrailerPackViolation(
                        gate="canon_v7_1",
                        code="EXACT_LAUNCH_DATE",
                        location=kv_path,
                        message=f"Launch/release year must be '2027' only (got {val!r}).",
                    )
                )
            elif isinstance(val, int):
                if val != 2027:
                    violations.append(
                        TrailerPackViolation(
                            gate="canon_v7_1",
                            code="EXACT_LAUNCH_DATE",
                            location=kv_path,
                            message=f"Launch/release year must be 2027 only (got {val!r}).",
                        )
                    )
            elif isinstance(val, str):
                folded_yr = preqc.fold_canon_confusables(val).strip()
                if folded_yr != CANON_RELEASE_YEAR:
                    violations.append(
                        TrailerPackViolation(
                            gate="canon_v7_1",
                            code="EXACT_LAUNCH_DATE",
                            location=kv_path,
                            message=f"Public launch date/year must be '2027' only (got {val!r}).",
                        )
                    )
            elif val is not None:
                violations.append(
                    TrailerPackViolation(
                        gate="canon_v7_1",
                        code="EXACT_LAUNCH_DATE",
                        location=kv_path,
                        message=f"Launch/release year must be '2027' only (got {val!r}).",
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

    prompt_leaf_keys = frozenset({
        "image_prompt",
        "video_prompt",
        "description",
        "action",
        "shot_action",
        "wardrobe",
        "wardrobe_ref",
    })

    all_texts = list(_iter_strings(manifest)) + list(extra_texts)
    for loc, raw_val in all_texts:
        if not raw_val.strip():
            continue
        folded = preqc.fold_canon_confusables(raw_val)

        if festival_bundle._PRAGMA_BYPASS_RE.search(folded):
            violations.append(
                TrailerPackViolation(
                    gate="canon_v7_1",
                    code="PRAGMA_BYPASS_FORBIDDEN",
                    location=loc,
                    message="canon-lint ignore pragmas are forbidden inside trailer manifests and captions.",
                )
            )
            continue

        key_leaf = loc.rsplit(".", 1)[-1].split("[", 1)[0].lower()
        if key_leaf in ("sha256", "expected_sha256", "bundle_sha256", "pack_sha256") and _SHA256_HEX_RE.match(raw_val.strip()):
            continue

        seen_field_codes: set[tuple[str, str]] = set()
        # Run canon_lint on both raw and confusable-folded text to defeat ZWSP/Braille/Hangul/homoglyph evasion
        candidate_texts = [raw_val] if folded == raw_val else [raw_val, folded]
        for text_variant in candidate_texts:
            for finding in canon_lint.lint_text(
                text_variant,
                file_label=loc,
                profile="book-public",
                require_ai_disclosure=False,
            ):
                mapped_code = rule_code_map.get(finding.rule_id)
                if mapped_code:
                    sig = (mapped_code, preqc.fold_canon_confusables(finding.match).lower())
                    if sig not in seen_field_codes:
                        seen_field_codes.add(sig)
                        violations.append(
                            TrailerPackViolation(
                                gate="canon_v7_1",
                                code=mapped_code,
                                location=loc,
                                message=finding.message,
                            )
                        )

        # Also check film character-lock drift on shot prompt/description/wardrobe fields
        if key_leaf in prompt_leaf_keys:
            for finding in canon_lint.lint_text(
                folded,
                file_label=loc,
                profile="film-prompt",
                require_ai_disclosure=False,
            ):
                if finding.rule_id in ("FILM-CHAR-LOCK-DRIFT", "FILM-BANNED-DRIFT"):
                    sig = (finding.rule_id, finding.match.lower())
                    if sig not in seen_field_codes:
                        seen_field_codes.add(sig)
                        violations.append(
                            TrailerPackViolation(
                                gate="shot_continuity_matrix",
                                code="CANON_ENTITY_DRIFT",
                                location=loc,
                                message=finding.message,
                            )
                        )

        # Extra Kora Chen & reverse-brother checks on folded text
        for m_kc in canon_continuity_qc.KORA_CHEN_RE.finditer(folded):
            pre_win = folded[max(0, m_kc.start() - 48) : m_kc.start()]
            if not canon_continuity_qc.KORA_NAME_NEGATION_RE.search(pre_win):
                violations.append(
                    TrailerPackViolation(
                        gate="canon_v7_1",
                        code="KORA_SISTER_DRIFT",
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
                        TrailerPackViolation(
                            gate="canon_v7_1",
                            code="KORA_SISTER_DRIFT",
                            location=loc,
                            message="Kora Vega is Mileo Chen's partner, never his sibling.",
                        )
                    )
                break

        # Extra exact/non-2027 launch date checks
        if not any(code == "EXACT_LAUNCH_DATE" for code, _ in seen_field_codes):
            for dpat in canon_continuity_qc.LAUNCH_DATE_PATTERNS:
                m_date = dpat.search(folded)
                if m_date:
                    violations.append(
                        TrailerPackViolation(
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

        # Extra brand-separation & wallet check
        if not any(code == "BRAND_SEPARATION_LEAK" for code, _ in seen_field_codes):
            m_brand = (
                canon_continuity_qc.EXTRA_BRAND_SEPARATION_CI_RE.search(folded)
                or festival_bundle._WALLET_TERM_RE.search(folded)
            )
            if m_brand:
                violations.append(
                    TrailerPackViolation(
                        gate="canon_v7_1",
                        code="BRAND_SEPARATION_LEAK",
                        location=loc,
                        message=(
                            f"Strict brand-separation violation ({m_brand.group(0)!r}): "
                            "trailer/book copy must have zero crypto/web3/wallet/GoalChain/Solana leaks."
                        ),
                    )
                )

        # Investment / financial-return language check
        m_inv = festival_bundle._INVESTMENT_CLAIM_RE.search(folded)
        if m_inv:
            violations.append(
                TrailerPackViolation(
                    gate="canon_v7_1",
                    code="INVESTMENT_LANGUAGE_FORBIDDEN",
                    location=loc,
                    message=(
                        f"Investment / financial-return language ({m_inv.group(0)!r}) "
                        "is strictly forbidden in trailer & book copy."
                    ),
                )
            )

        # Wrong chapter count / Chapter 16+ / Epilogue drift
        if not any(code == "CANON_CHAPTER_COUNT_DRIFT" for code, _ in seen_field_codes):
            m_ch_overflow = canon_continuity_qc.CHAPTER_OVERFLOW_RE.search(folded)
            if m_ch_overflow:
                violations.append(
                    TrailerPackViolation(
                        gate="canon_v7_1",
                        code="CANON_CHAPTER_COUNT_DRIFT",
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
                        TrailerPackViolation(
                            gate="canon_v7_1",
                            code="CANON_CHAPTER_COUNT_DRIFT",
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
                                TrailerPackViolation(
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

    # Cross-field Kora-as-sister check across joined project copy & captions
    def _check_cross_field_kora(joined: str, loc: str) -> None:
        if not joined.strip():
            return
        if any(v.code == "KORA_SISTER_DRIFT" for v in violations):
            return
        folded_joined = preqc.fold_canon_confusables(joined)
        for finding in canon_lint.lint_text(
            folded_joined,
            file_label=loc,
            profile="book-public",
            require_ai_disclosure=False,
        ):
            if finding.rule_id == "CANON-KORA-RELATION":
                violations.append(
                    TrailerPackViolation(
                        gate="canon_v7_1",
                        code="KORA_SISTER_DRIFT",
                        location=loc,
                        message=finding.message,
                    )
                )
                break

    proj_bits = [
        str(manifest.get(k) or "").strip()
        for k in ("title", "logline", "synopsis", "notes")
        if isinstance(manifest.get(k), str) and str(manifest.get(k)).strip()
    ]
    if proj_bits:
        _check_cross_field_kora(" ".join(proj_bits), "$.project_copy")
    if extra_texts:
        _check_cross_field_kora(" ".join(t for _, t in extra_texts), "$.caption_tracks")


def _check_zero_ai_voice_and_audio_tracks(
    manifest: Mapping[str, Any],
    *,
    asset_root_resolved: Path | None,
    violations: list[TrailerPackViolation],
    resolved_inputs: list[Path],
    extra_texts: Sequence[tuple[str, str]] = (),
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Gate 5: Fail closed on any AI voice / TTS / voice-cloning / synthetic narration track or text."""
    # 5a. Forbidden boolean/config flag keys & required-true policy keys anywhere in manifest
    for kv_path, key_name, val in _iter_kv(manifest):
        k_low = preqc.fold_canon_confusables(key_name).strip().lower()
        if k_low in festival_bundle.FORBIDDEN_VOICE_FLAG_KEYS and preqc._is_truthy_forbidden_flag(val):
            violations.append(
                TrailerPackViolation(
                    gate="zero_ai_voice",
                    code="AI_VOICE_FLAG_ENABLED",
                    location=kv_path,
                    message=f"Forbidden AI voice / TTS field enabled: {key_name}={val!r}.",
                )
            )
        elif k_low in festival_bundle.REQUIRED_TRUE_VOICE_POLICY_KEYS and val is not True:
            violations.append(
                TrailerPackViolation(
                    gate="zero_ai_voice",
                    code="VOICE_POLICY_FLAG_FALSE",
                    location=kv_path,
                    message=f"Voice policy field {key_name!r} must be strictly true (got {val!r}).",
                )
            )
        elif k_low in festival_bundle.VOICE_POLICY_META_KEYS and val is not None:
            if not isinstance(val, str):
                violations.append(
                    TrailerPackViolation(
                        gate="zero_ai_voice",
                        code="INVALID_VOICE_METADATA",
                        location=kv_path,
                        message=f"Voice metadata field {key_name!r} must be a string (got {type(val).__name__}).",
                    )
                )
            else:
                folded_v = preqc.fold_canon_confusables(val).strip()
                if folded_v and (
                    festival_bundle._FORBIDDEN_AI_VOICE_PROSE_RE.search(folded_v)
                    or _EXTRA_AI_VOICE_ENGINE_RE.search(folded_v)
                    or _SINGLE_TOKEN_AI_VOICE_RE.search(folded_v)
                    or canon_continuity_qc.SYNTHETIC_VOICE_RE.search(folded_v)
                ):
                    violations.append(
                        TrailerPackViolation(
                            gate="zero_ai_voice",
                            code="AI_VOICE_METADATA_FORBIDDEN",
                            location=kv_path,
                            message=f"Forbidden AI voice / TTS value in {key_name}: {val!r}.",
                        )
                    )

    # 5b. Validate audio_tracks array (top-level + optional per-shot audio_tracks)
    tracks_out: list[dict[str, Any]] = []
    seen_track_ids: set[str] = set()

    def _audit_track_list(raw_list: Any, base_loc: str) -> None:
        if raw_list is None:
            return
        if not isinstance(raw_list, Sequence) or isinstance(raw_list, (str, bytes)):
            violations.append(
                TrailerPackViolation(
                    gate="zero_ai_voice",
                    code="INVALID_AUDIO_TRACKS",
                    location=base_loc,
                    message="audio_tracks must be a JSON array of audio track objects.",
                )
            )
            return
        for idx, track in enumerate(raw_list):
            tloc = f"{base_loc}[{idx}]"
            if not isinstance(track, Mapping):
                violations.append(
                    TrailerPackViolation(
                        gate="zero_ai_voice",
                        code="INVALID_AUDIO_TRACK_ENTRY",
                        location=tloc,
                        message="Each audio track must be a JSON object.",
                    )
                )
                continue

            tid_raw = track.get("track_id") or track.get("id") or f"AUDIO_{len(tracks_out) + 1:02d}"
            if not isinstance(tid_raw, str) or not tid_raw.strip():
                violations.append(
                    TrailerPackViolation(
                        gate="zero_ai_voice",
                        code="INVALID_AUDIO_TRACK_ID",
                        location=f"{tloc}.track_id",
                        message="Audio track track_id must be a non-empty string.",
                    )
                )
                continue
            tid = tid_raw.strip()
            tid_key = preqc._canonical_id_key(tid)
            if tid_key in seen_track_ids:
                violations.append(
                    TrailerPackViolation(
                        gate="zero_ai_voice",
                        code="DUPLICATE_AUDIO_TRACK_ID",
                        location=f"{tloc}.track_id",
                        message=f"Duplicate canonical audio track_id detected: {tid!r}.",
                    )
                )
            seen_track_ids.add(tid_key)

            raw_type = (
                track.get("type")
                or track.get("role")
                or track.get("kind")
                or track.get("mode")
                or track.get("audio_mode")
            )
            norm_type = ""
            if not isinstance(raw_type, str) or not raw_type.strip():
                violations.append(
                    TrailerPackViolation(
                        gate="zero_ai_voice",
                        code="MISSING_AUDIO_TRACK_TYPE",
                        location=f"{tloc}.type",
                        message="Audio track requires a non-empty allowed 'type' (e.g. 'instrumental_bed', 'sfx', 'muted', 'nico_voice').",
                    )
                )
            else:
                folded_type = preqc.fold_canon_confusables(raw_type).strip().lower()
                norm_type = re.sub(r"[\s\-]+", "_", folded_type)
                if (
                    festival_bundle._FORBIDDEN_AI_VOICE_PROSE_RE.search(folded_type)
                    or _EXTRA_AI_VOICE_ENGINE_RE.search(folded_type)
                    or canon_continuity_qc.SYNTHETIC_VOICE_RE.search(folded_type)
                ):
                    violations.append(
                        TrailerPackViolation(
                            gate="zero_ai_voice",
                            code="AI_VOICE_TRACK_FORBIDDEN",
                            location=f"{tloc}.type",
                            message=f"AI voice / TTS / voice-clone audio track is strictly forbidden ({raw_type!r}).",
                        )
                    )
                elif norm_type not in ALLOWED_AUDIO_TRACK_TYPES:
                    violations.append(
                        TrailerPackViolation(
                            gate="zero_ai_voice",
                            code="DISALLOWED_AUDIO_TRACK_TYPE",
                            location=f"{tloc}.type",
                            message=(
                                f"Disallowed audio track type {raw_type!r}; allowed Zero-AI-Voice types: "
                                f"{', '.join(sorted(ALLOWED_AUDIO_TRACK_TYPES))}."
                            ),
                        )
                    )

            # Inspect ALL string fields inside the audio track for AI voice/TTS/cloning indicators
            for tfield, tval in sorted(track.items(), key=lambda kv: str(kv[0])):
                if not isinstance(tval, str) or not tval.strip():
                    continue
                fk = preqc.fold_canon_confusables(str(tfield)).strip().lower()
                fv = preqc.fold_canon_confusables(tval).strip()
                m_eng = _EXTRA_AI_VOICE_ENGINE_RE.search(fv)
                m_prose = festival_bundle._FORBIDDEN_AI_VOICE_PROSE_RE.search(fv)
                m_synth = canon_continuity_qc.SYNTHETIC_VOICE_RE.search(fv)
                if m_eng:
                    violations.append(
                        TrailerPackViolation(
                            gate="zero_ai_voice",
                            code="AI_VOICE_TRACK_FORBIDDEN",
                            location=f"{tloc}.{tfield}",
                            message=f"Forbidden AI voice / TTS engine indicator ({m_eng.group(1)!r}) in audio track.",
                        )
                    )
                elif m_prose or m_synth:
                    matched = m_prose.group(1) if m_prose else m_synth.group(0)
                    # Identity keys NEVER allow negation; only notes/policy/label may say "zero AI voice"
                    allow_neg = fk not in _STRICT_AUDIO_IDENTITY_KEYS and not festival_bundle._AI_VOICE_VENDOR_RE.search(matched)
                    if allow_neg and m_prose is not None:
                        pre_win = fv[max(0, m_prose.start(1) - 36) : m_prose.start(1)]
                        if festival_bundle._AI_VOICE_POLICY_NEGATION_RE.search(pre_win):
                            continue
                    violations.append(
                        TrailerPackViolation(
                            gate="zero_ai_voice",
                            code="AI_VOICE_TRACK_FORBIDDEN",
                            location=f"{tloc}.{tfield}",
                            message=f"Forbidden AI voice / synthetic narration indicator ({matched!r}) in audio track.",
                        )
                    )

            # Optional LUFS check
            lufs_val: float | None = None
            if "lufs" in track and track["lufs"] is not None:
                raw_lufs = track["lufs"]
                if not _is_strict_finite_number(raw_lufs):
                    violations.append(
                        TrailerPackViolation(
                            gate="zero_ai_voice",
                            code="INVALID_AUDIO_LUFS",
                            location=f"{tloc}.lufs",
                            message=f"Audio track lufs must be a finite number (got {raw_lufs!r}).",
                        )
                    )
                else:
                    lf = float(raw_lufs)
                    if not (MIN_AUDIO_LUFS <= lf <= MAX_AUDIO_LUFS):
                        violations.append(
                            TrailerPackViolation(
                                gate="zero_ai_voice",
                                code="AUDIO_LUFS_OUT_OF_RANGE",
                                location=f"{tloc}.lufs",
                                message=f"Audio track lufs={lf} outside [{MIN_AUDIO_LUFS}, {MAX_AUDIO_LUFS}] LUFS.",
                            )
                        )
                    else:
                        lufs_val = round(lf, 2)

            rec: dict[str, Any] = {
                "track_id": tid,
                "type": norm_type or str(raw_type or "").strip(),
                "source": str(track.get("source") or track.get("label") or "").strip(),
                "zero_ai_voice_verified": True,
            }
            if lufs_val is not None:
                rec["lufs"] = lufs_val

            # Optional file path safety check (always rejects traversal/symlink/FIFO with exit_code=2)
            raw_path = track.get("path")
            if raw_path is not None:
                if asset_root_resolved is None:
                    _validate_relative_path_syntax(raw_path, location=f"{tloc}.path")
                    rec["path"] = str(raw_path).strip()
                else:
                    has_expected = "sha256" in track or "expected_sha256" in track
                    try:
                        norm_rel, digest, size_b, res_p, _ = _inspect_relative_file_in_root(
                            asset_root_resolved,
                            raw_path,
                            location=f"{tloc}.path",
                            require_exists=has_expected,
                            read_text=False,
                        )
                    except TrailerPackError as exc:
                        if exc.exit_code == 2:
                            raise
                        violations.extend(exc.violations)
                        norm_rel, digest, size_b, res_p = str(raw_path).strip(), None, None, None
                    rec["path"] = norm_rel
                    if digest is not None and res_p is not None:
                        rec["sha256"] = digest
                        rec["size_bytes"] = size_b
                        resolved_inputs.append(res_p)
                        exp_raw = track.get("sha256") if "sha256" in track else track.get("expected_sha256")
                        if exp_raw is not None:
                            if not isinstance(exp_raw, str) or not _SHA256_HEX_RE.match(exp_raw.strip()):
                                violations.append(
                                    TrailerPackViolation(
                                        gate="path_safety",
                                        code="INVALID_EXPECTED_SHA256",
                                        location=f"{tloc}.sha256",
                                        message=f"Expected sha256 must be 64 hex chars (got {exp_raw!r}).",
                                    )
                                )
                            elif exp_raw.strip().lower() != digest:
                                violations.append(
                                    TrailerPackViolation(
                                        gate="path_safety",
                                        code="ASSET_SHA256_MISMATCH",
                                        location=f"{tloc}.sha256",
                                        message=f"SHA-256 mismatch: expected {exp_raw.strip().lower()}, computed {digest}.",
                                    )
                                )
            tracks_out.append(rec)

    _audit_track_list(manifest.get("audio_tracks"), "$.audio_tracks")
    raw_shots = manifest.get("shots")
    if isinstance(raw_shots, Sequence) and not isinstance(raw_shots, (str, bytes)):
        for s_idx, shot in enumerate(raw_shots):
            if not isinstance(shot, Mapping):
                continue
            if "audio_tracks" in shot:
                _audit_track_list(shot.get("audio_tracks"), f"$.shots[{s_idx}].audio_tracks")
            if "audio_mode" in shot and shot["audio_mode"] is not None:
                sm = shot["audio_mode"]
                if not isinstance(sm, str) or not sm.strip():
                    violations.append(
                        TrailerPackViolation(
                            gate="zero_ai_voice",
                            code="DISALLOWED_AUDIO_TRACK_TYPE",
                            location=f"$.shots[{s_idx}].audio_mode",
                            message=f"Shot audio_mode must be a valid Zero-AI-Voice string (got {sm!r}).",
                        )
                    )
                else:
                    norm_sm = re.sub(r"[\s\-]+", "_", preqc.fold_canon_confusables(sm).strip().lower())
                    if (
                        festival_bundle._FORBIDDEN_AI_VOICE_PROSE_RE.search(preqc.fold_canon_confusables(sm))
                        or _EXTRA_AI_VOICE_ENGINE_RE.search(preqc.fold_canon_confusables(sm))
                        or norm_sm not in ALLOWED_AUDIO_TRACK_TYPES
                    ):
                        violations.append(
                            TrailerPackViolation(
                                gate="zero_ai_voice",
                                code="DISALLOWED_AUDIO_TRACK_TYPE",
                                location=f"$.shots[{s_idx}].audio_mode",
                                message=f"Disallowed shot audio_mode {sm!r}.",
                            )
                        )

    # Top-level audio_mode check if present
    if "audio_mode" in manifest and manifest["audio_mode"] is not None:
        am = manifest["audio_mode"]
        if not isinstance(am, str) or not am.strip():
            violations.append(
                TrailerPackViolation(
                    gate="zero_ai_voice",
                    code="DISALLOWED_AUDIO_TRACK_TYPE",
                    location="$.audio_mode",
                    message=f"Disallowed audio_mode {am!r}.",
                )
            )
        else:
            norm_am = re.sub(r"[\s\-]+", "_", preqc.fold_canon_confusables(am).strip().lower())
            if norm_am not in ALLOWED_AUDIO_TRACK_TYPES:
                violations.append(
                    TrailerPackViolation(
                        gate="zero_ai_voice",
                        code="DISALLOWED_AUDIO_TRACK_TYPE",
                        location="$.audio_mode",
                        message=f"Disallowed audio_mode {am!r}.",
                    )
                )

    # 5c. Full-text scan across ALL strings in manifest + captions (folded for homoglyph/ZWSP resistance)
    policy_prose_leaves = frozenset({
        "ai_disclosure",
        "statement",
        "text",
        "label",
        "notice",
        "disclosure",
        "voice_policy",
        "policy",
        "notes",
        "description",
        "zero_ai_voice_detail",
    })
    for loc, raw_val in list(_iter_strings(manifest)) + list(extra_texts):
        if not raw_val.strip():
            continue
        leaf_key = loc.rsplit(".", 1)[-1].split("[", 1)[0].lower()
        if leaf_key in ("sha256", "expected_sha256", "bundle_sha256", "pack_sha256"):
            continue
        folded = preqc.fold_canon_confusables(raw_val)
        for m in festival_bundle._FORBIDDEN_AI_VOICE_PROSE_RE.finditer(folded):
            matched = m.group(1)
            if not festival_bundle._AI_VOICE_VENDOR_RE.search(matched) and leaf_key in policy_prose_leaves:
                pre_win = folded[max(0, m.start(1) - 36) : m.start(1)]
                if festival_bundle._AI_VOICE_POLICY_NEGATION_RE.search(pre_win):
                    continue
            violations.append(
                TrailerPackViolation(
                    gate="zero_ai_voice",
                    code="AI_VOICE_REFERENCE_DETECTED",
                    location=loc,
                    message=(
                        f"AI voice / TTS / voice-cloning / synthetic narration indicator "
                        f"({matched!r}) is strictly forbidden."
                    ),
                )
            )
            break

    tracks_out.sort(key=lambda t: t["track_id"])
    voice_policy_summary = {
        "ai_voice": False,
        "tracks_verified": len(tracks_out),
        "voice_policy": "Zero AI Voice — muted, instrumental/frequency bed, SFX, captions-first, or Nico Pez human voice only.",
        "zero_ai_voice_verified": not any(v.gate == "zero_ai_voice" for v in violations),
    }
    return voice_policy_summary, tracks_out


def _check_end_cards_and_captions(
    manifest: Mapping[str, Any],
    *,
    asset_root_resolved: Path | None,
    total_runtime_sec: float,
    violations: list[TrailerPackViolation],
    warnings: list[TrailerPackViolation],
    resolved_inputs: list[Path],
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]]:
    """Gate 4: Require genuine 'Made with AI' disclosure end-card AND valid non-empty caption track(s)."""
    # 4a. Reject explicit false/non-True made_with_ai / ai_disclosure_badge flags anywhere top-level or disclosure
    for flag_k in ("made_with_ai", "ai_disclosure_badge"):
        if flag_k in manifest and manifest[flag_k] is not True:
            violations.append(
                TrailerPackViolation(
                    gate="disclosure_end_card_and_captions",
                    code="MADE_WITH_AI_DISABLED",
                    location=f"$.{flag_k}",
                    message=f"{flag_k} must be strictly boolean true (got {manifest[flag_k]!r}).",
                )
            )
    disc_meta = manifest.get("disclosure")
    if isinstance(disc_meta, Mapping) and "made_with_ai" in disc_meta and disc_meta["made_with_ai"] is not True:
        violations.append(
            TrailerPackViolation(
                gate="disclosure_end_card_and_captions",
                code="MADE_WITH_AI_DISABLED",
                location="$.disclosure.made_with_ai",
                message=f"disclosure.made_with_ai must be strictly boolean true (got {disc_meta['made_with_ai']!r}).",
            )
        )
    # Catch explicit negated disclosure in top-level disclosure / ai_disclosure strings
    top_disc_texts: list[tuple[str, str]] = []
    if isinstance(disc_meta, str) and disc_meta.strip():
        top_disc_texts.append(("$.disclosure", disc_meta))
    elif isinstance(disc_meta, Mapping):
        for dk in ("statement", "text", "label", "notice"):
            if isinstance(disc_meta.get(dk), str) and disc_meta[dk].strip():
                top_disc_texts.append((f"$.disclosure.{dk}", disc_meta[dk]))
    if isinstance(manifest.get("ai_disclosure"), str) and manifest["ai_disclosure"].strip():
        top_disc_texts.append(("$.ai_disclosure", manifest["ai_disclosure"]))
    for dloc, dval in top_disc_texts:
        folded_d = preqc.fold_canon_confusables(dval)
        for m_ai in preqc._GENUINE_MADE_WITH_AI_RE.finditer(folded_d):
            pre_d = folded_d[max(0, m_ai.start() - 32) : m_ai.start()]
            if preqc._MADE_WITH_AI_NEGATION_RE.search(pre_d):
                violations.append(
                    TrailerPackViolation(
                        gate="disclosure_end_card_and_captions",
                        code="MADE_WITH_AI_DISABLED",
                        location=dloc,
                        message=f"Top-level disclosure negates 'Made with AI' ({dval!r}).",
                    )
                )
                break

    # 4b. Inspect end_cards (accept end_cards list or singular end_card dict)
    raw_cards: list[Any] = []
    if "end_cards" in manifest and manifest["end_cards"] is not None:
        if not isinstance(manifest["end_cards"], Sequence) or isinstance(manifest["end_cards"], (str, bytes)):
            violations.append(
                TrailerPackViolation(
                    gate="disclosure_end_card_and_captions",
                    code="INVALID_END_CARDS",
                    location="$.end_cards",
                    message="end_cards must be a JSON array of end-card objects.",
                )
            )
        else:
            raw_cards = list(manifest["end_cards"])
    elif "end_card" in manifest and manifest["end_card"] is not None:
        if isinstance(manifest["end_card"], Mapping):
            raw_cards = [manifest["end_card"]]
        else:
            violations.append(
                TrailerPackViolation(
                    gate="disclosure_end_card_and_captions",
                    code="INVALID_END_CARDS",
                    location="$.end_card",
                    message="end_card must be a JSON object.",
                )
            )

    end_cards_out: list[dict[str, Any]] = []
    disclosure_card_id: str | None = None
    disclosure_card_statement: str = ""
    seen_card_ids: set[str] = set()

    if not raw_cards:
        violations.append(
            TrailerPackViolation(
                gate="disclosure_end_card_and_captions",
                code="MISSING_MADE_WITH_AI_END_CARD",
                location="$.end_cards",
                message="Mandatory 'Made with AI' disclosure end-card is missing (end_cards is absent or empty).",
            )
        )
    else:
        for idx, card in enumerate(raw_cards):
            cloc = f"$.end_cards[{idx}]"
            if not isinstance(card, Mapping):
                violations.append(
                    TrailerPackViolation(
                        gate="disclosure_end_card_and_captions",
                        code="INVALID_END_CARD_ENTRY",
                        location=cloc,
                        message="Each end_card must be a JSON object.",
                    )
                )
                continue
            cid_raw = card.get("card_id") or card.get("id") or f"END_CARD_{idx + 1:02d}"
            if not isinstance(cid_raw, str) or not cid_raw.strip():
                violations.append(
                    TrailerPackViolation(
                        gate="disclosure_end_card_and_captions",
                        code="INVALID_END_CARD_ID",
                        location=f"{cloc}.card_id",
                        message="end_card card_id must be a non-empty string.",
                    )
                )
                continue
            cid = cid_raw.strip()
            cid_key = preqc._canonical_id_key(cid)
            if cid_key in seen_card_ids:
                violations.append(
                    TrailerPackViolation(
                        gate="disclosure_end_card_and_captions",
                        code="DUPLICATE_END_CARD_ID",
                        location=f"{cloc}.card_id",
                        message=f"Duplicate canonical end_card id: {cid!r}.",
                    )
                )
            seen_card_ids.add(cid_key)

            card_enabled = card.get("enabled", True)
            if card_enabled is not True:
                if card_enabled is not False:
                    violations.append(
                        TrailerPackViolation(
                            gate="disclosure_end_card_and_captions",
                            code="INVALID_END_CARD_ENABLED",
                            location=f"{cloc}.enabled",
                            message=f"end_card.enabled must be boolean (got {card_enabled!r}).",
                        )
                    )
                # Disabled card cannot satisfy disclosure
                continue

            for flag_k in ("made_with_ai", "ai_disclosure_badge"):
                if flag_k in card and card[flag_k] is not True:
                    violations.append(
                        TrailerPackViolation(
                            gate="disclosure_end_card_and_captions",
                            code="MADE_WITH_AI_DISABLED",
                            location=f"{cloc}.{flag_k}",
                            message=f"{cloc}.{flag_k} must be strictly boolean true (got {card[flag_k]!r}).",
                        )
                    )

            card_dur: float | None = None
            raw_dur = card.get("duration_sec") if "duration_sec" in card else card.get("duration_s")
            if raw_dur is not None:
                if not _is_strict_finite_number(raw_dur) or float(raw_dur) <= 0.0:
                    violations.append(
                        TrailerPackViolation(
                            gate="disclosure_end_card_and_captions",
                            code="INVALID_END_CARD_DURATION",
                            location=f"{cloc}.duration_sec",
                            message=f"End-card duration_sec must be a positive finite number (got {raw_dur!r}).",
                        )
                    )
                else:
                    card_dur = round(float(raw_dur), 3)
                    if card_dur < 1.5:
                        warnings.append(
                            TrailerPackViolation(
                                gate="disclosure_end_card_and_captions",
                                code="SHORT_END_CARD_DURATION",
                                location=f"{cloc}.duration_sec",
                                message=f"End-card duration ({card_dur}s) is shorter than recommended 1.5s readability hold.",
                                severity="warning",
                            )
                        )

            text_candidates: list[str] = []
            for tk in ("text", "statement", "disclosure", "ai_disclosure", "label", "headline", "title", "subtitle", "notice"):
                tv = card.get(tk)
                if isinstance(tv, str) and tv.strip():
                    text_candidates.append(tv.strip())
            card_has_disclosure = False
            card_matched_text = ""
            for cand in text_candidates:
                if preqc.has_genuine_made_with_ai_disclosure(cand):
                    card_has_disclosure = True
                    card_matched_text = cand
                    break

            if card_has_disclosure and disclosure_card_id is None:
                disclosure_card_id = cid
                disclosure_card_statement = card_matched_text

            card_rec: dict[str, Any] = {
                "card_id": cid,
                "role": str(card.get("role") or card.get("type") or "end_card").strip(),
                "text": " | ".join(text_candidates),
                "has_made_with_ai_disclosure": card_has_disclosure,
            }
            if card_dur is not None:
                card_rec["duration_sec"] = card_dur
            end_cards_out.append(card_rec)

        if disclosure_card_id is None:
            violations.append(
                TrailerPackViolation(
                    gate="disclosure_end_card_and_captions",
                    code="MISSING_MADE_WITH_AI_END_CARD",
                    location="$.end_cards",
                    message=(
                        "Mandatory genuine Latin ASCII 'Made with AI' disclosure end-card is missing "
                        "(homoglyph/ZWSP/BiDi-spoofed or negated text is rejected)."
                    ),
                )
            )

    # 4c. Inspect caption_tracks (SRT / WebVTT presence, non-empty, valid syntax & timing)
    raw_captions = manifest.get("caption_tracks")
    if raw_captions is None:
        raw_captions = manifest.get("subtitles") if "subtitles" in manifest else manifest.get("captions")

    captions_out: list[dict[str, Any]] = []
    caption_extra_texts: list[tuple[str, str]] = []
    seen_cap_ids: set[str] = set()

    if raw_captions is None:
        violations.append(
            TrailerPackViolation(
                gate="disclosure_end_card_and_captions",
                code="MISSING_CAPTION_TRACK",
                location="$.caption_tracks",
                message="At least one valid, non-empty caption/subtitle track (SRT or VTT) is required.",
            )
        )
    elif not isinstance(raw_captions, Sequence) or isinstance(raw_captions, (str, bytes)):
        violations.append(
            TrailerPackViolation(
                gate="disclosure_end_card_and_captions",
                code="INVALID_CAPTION_TRACKS",
                location="$.caption_tracks",
                message="caption_tracks must be a non-empty JSON array of caption track objects.",
            )
        )
    elif len(raw_captions) == 0:
        violations.append(
            TrailerPackViolation(
                gate="disclosure_end_card_and_captions",
                code="MISSING_CAPTION_TRACK",
                location="$.caption_tracks",
                message="caption_tracks array is empty; at least one valid SRT/VTT caption track is required.",
            )
        )
    else:
        for idx, track in enumerate(raw_captions):
            cloc = f"$.caption_tracks[{idx}]"
            if not isinstance(track, Mapping):
                violations.append(
                    TrailerPackViolation(
                        gate="disclosure_end_card_and_captions",
                        code="INVALID_CAPTION_TRACK_ENTRY",
                        location=cloc,
                        message="Each caption track must be a JSON object.",
                    )
                )
                continue

            tid_raw = track.get("track_id") or track.get("id") or f"CAP_{idx + 1:02d}"
            if not isinstance(tid_raw, str) or not tid_raw.strip():
                violations.append(
                    TrailerPackViolation(
                        gate="disclosure_end_card_and_captions",
                        code="INVALID_CAPTION_TRACK_ID",
                        location=f"{cloc}.track_id",
                        message="Caption track track_id must be a non-empty string.",
                    )
                )
                continue
            tid = tid_raw.strip()
            tid_key = preqc._canonical_id_key(tid)
            if tid_key in seen_cap_ids:
                violations.append(
                    TrailerPackViolation(
                        gate="disclosure_end_card_and_captions",
                        code="DUPLICATE_CAPTION_TRACK_ID",
                        location=f"{cloc}.track_id",
                        message=f"Duplicate canonical caption track_id: {tid!r}.",
                    )
                )
            seen_cap_ids.add(tid_key)

            lang_raw = track.get("language") or track.get("lang")
            if not isinstance(lang_raw, str) or not lang_raw.strip():
                violations.append(
                    TrailerPackViolation(
                        gate="disclosure_end_card_and_captions",
                        code="MISSING_CAPTION_LANGUAGE",
                        location=f"{cloc}.language",
                        message="Caption track requires a non-empty 'language' tag (e.g. 'en', 'es').",
                    )
                )
                lang_clean = ""
            else:
                lang_clean = lang_raw.strip()

            raw_path = track.get("path")
            fmt_raw = track.get("format")
            if fmt_raw is None and isinstance(raw_path, str) and "." in raw_path:
                fmt_raw = raw_path.rsplit(".", 1)[-1]
            fmt_norm = (
                preqc.fold_canon_confusables(fmt_raw).strip().lower().lstrip(".")
                if isinstance(fmt_raw, str)
                else ""
            )
            if fmt_norm not in _VALID_CAPTION_FORMATS:
                violations.append(
                    TrailerPackViolation(
                        gate="disclosure_end_card_and_captions",
                        code="INVALID_CAPTION_FORMAT",
                        location=f"{cloc}.format",
                        message=f"Caption track format must be 'srt' or 'vtt' (got {fmt_raw!r}).",
                    )
                )
                continue

            # Load caption content either from safe relative file path, inline content, or inline cues
            content_text: str | None = None
            file_sha256: str | None = None
            file_size: int | None = None
            norm_rel_path: str | None = None
            parsed_cues: list[dict[str, Any]] = []

            if raw_path is not None:
                if asset_root_resolved is None:
                    raise TrailerPackError(
                        f"{cloc}.path requires an asset_root directory to read external caption file: {raw_path!r}",
                        violations=[
                            TrailerPackViolation(
                                "path_safety",
                                "MISSING_ASSET_ROOT",
                                f"{cloc}.path",
                                "asset_root is required to read caption files from disk.",
                            )
                        ],
                        exit_code=2,
                    )
                try:
                    norm_rel_path, file_sha256, file_size, res_p, content_text = _inspect_relative_file_in_root(
                        asset_root_resolved,
                        raw_path,
                        location=f"{cloc}.path",
                        require_exists=True,
                        read_text=True,
                    )
                except TrailerPackError as exc:
                    if exc.exit_code == 2:
                        raise
                    violations.extend(exc.violations)
                    continue
                if res_p is not None:
                    resolved_inputs.append(res_p)
                exp_sha = track.get("sha256") if "sha256" in track else track.get("expected_sha256")
                if exp_sha is not None and file_sha256 is not None:
                    if not isinstance(exp_sha, str) or not _SHA256_HEX_RE.match(exp_sha.strip()):
                        violations.append(
                            TrailerPackViolation(
                                gate="path_safety",
                                code="INVALID_EXPECTED_SHA256",
                                location=f"{cloc}.sha256",
                                message=f"Expected sha256 must be 64 hex chars (got {exp_sha!r}).",
                            )
                        )
                    elif exp_sha.strip().lower() != file_sha256:
                        violations.append(
                            TrailerPackViolation(
                                gate="path_safety",
                                code="ASSET_SHA256_MISMATCH",
                                location=f"{cloc}.sha256",
                                message=f"Caption file SHA-256 mismatch: expected {exp_sha.strip().lower()}, computed {file_sha256}.",
                            )
                        )
            elif "content" in track and track["content"] is not None:
                if not isinstance(track["content"], str) or not track["content"].strip():
                    violations.append(
                        TrailerPackViolation(
                            gate="disclosure_end_card_and_captions",
                            code="EMPTY_CAPTION_TRACK",
                            location=f"{cloc}.content",
                            message="Caption track inline content cannot be empty.",
                        )
                    )
                    continue
                content_text = track["content"]
            elif "cues" in track and track["cues"] is not None:
                raw_cues = track["cues"]
                if not isinstance(raw_cues, Sequence) or isinstance(raw_cues, (str, bytes)) or len(raw_cues) == 0:
                    violations.append(
                        TrailerPackViolation(
                            gate="disclosure_end_card_and_captions",
                            code="EMPTY_CAPTION_TRACK",
                            location=f"{cloc}.cues",
                            message="Caption track cues must be a non-empty array of cue objects.",
                        )
                    )
                    continue
                prev_end: float | None = None
                for c_idx, cue in enumerate(raw_cues):
                    cue_loc = f"{cloc}.cues[{c_idx}]"
                    if not isinstance(cue, Mapping):
                        violations.append(
                            TrailerPackViolation(
                                gate="disclosure_end_card_and_captions",
                                code="INVALID_CAPTION_CUE",
                                location=cue_loc,
                                message="Caption cue must be a JSON object.",
                            )
                        )
                        continue
                    s_raw = cue.get("start_sec") if "start_sec" in cue else cue.get("start")
                    e_raw = cue.get("end_sec") if "end_sec" in cue else cue.get("end")
                    t_raw = cue.get("text")
                    if not _is_strict_finite_number(s_raw) or float(s_raw) < 0.0:
                        violations.append(
                            TrailerPackViolation(
                                gate="disclosure_end_card_and_captions",
                                code="INVALID_CAPTION_CUE",
                                location=f"{cue_loc}.start",
                                message=f"Caption cue start must be finite >= 0 (got {s_raw!r}).",
                            )
                        )
                        continue
                    if not _is_strict_finite_number(e_raw) or float(e_raw) <= float(s_raw):
                        violations.append(
                            TrailerPackViolation(
                                gate="disclosure_end_card_and_captions",
                                code="INVALID_CAPTION_CUE",
                                location=f"{cue_loc}.end",
                                message=f"Caption cue end must be finite > start (got {e_raw!r}).",
                            )
                        )
                        continue
                    if not isinstance(t_raw, str) or not t_raw.strip():
                        violations.append(
                            TrailerPackViolation(
                                gate="disclosure_end_card_and_captions",
                                code="EMPTY_CAPTION_CUE_TEXT",
                                location=f"{cue_loc}.text",
                                message="Caption cue text must be a non-empty string.",
                            )
                        )
                        continue
                    sf, ef = float(s_raw), float(e_raw)
                    if prev_end is not None and sf < prev_end:
                        violations.append(
                            TrailerPackViolation(
                                gate="disclosure_end_card_and_captions",
                                code="CAPTION_OVERLAP",
                                location=cue_loc,
                                message=f"Caption cue overlaps previous cue ({sf:.3f}s < {prev_end:.3f}s).",
                            )
                        )
                    prev_end = max(prev_end, ef) if prev_end is not None else ef
                    txt = t_raw.strip()
                    cue_lines = [ln for ln in txt.split("\n") if ln.strip()]
                    if len(cue_lines) > shortform_assembler.DEFAULT_MAX_LINES:
                        warnings.append(
                            TrailerPackViolation(
                                gate="disclosure_end_card_and_captions",
                                code="CAPTION_READABILITY_WARNING",
                                location=cue_loc,
                                message=f"Cue has {len(cue_lines)} lines (recommended <= {shortform_assembler.DEFAULT_MAX_LINES}).",
                                severity="warning",
                            )
                        )
                    for ln in cue_lines:
                        if len(ln) > shortform_assembler.DEFAULT_MAX_CHARS_PER_LINE:
                            warnings.append(
                                TrailerPackViolation(
                                    gate="disclosure_end_card_and_captions",
                                    code="CAPTION_READABILITY_WARNING",
                                    location=cue_loc,
                                    message=f"Cue line length {len(ln)} exceeds {shortform_assembler.DEFAULT_MAX_CHARS_PER_LINE} chars.",
                                    severity="warning",
                                )
                            )
                    cps = len(txt.replace("\n", " ")) / (ef - sf)
                    if cps > shortform_assembler.DEFAULT_MAX_CPS:
                        warnings.append(
                            TrailerPackViolation(
                                gate="disclosure_end_card_and_captions",
                                code="CAPTION_READABILITY_WARNING",
                                location=cue_loc,
                                message=f"Cue reading speed {cps:.1f} chars/sec exceeds {shortform_assembler.DEFAULT_MAX_CPS:.1f}.",
                                severity="warning",
                            )
                        )
                    parsed_cues.append(
                        {
                            "index": len(parsed_cues) + 1,
                            "start_sec": round(sf, 3),
                            "end_sec": round(ef, 3),
                            "text": txt,
                        }
                    )
                    caption_extra_texts.append((f"{cue_loc}.text", txt))
            else:
                violations.append(
                    TrailerPackViolation(
                        gate="disclosure_end_card_and_captions",
                        code="EMPTY_CAPTION_TRACK",
                        location=cloc,
                        message="Caption track must supply 'path', inline 'content', or inline 'cues'.",
                    )
                )
                continue

            if content_text is not None:
                if not content_text.strip():
                    violations.append(
                        TrailerPackViolation(
                            gate="disclosure_end_card_and_captions",
                            code="EMPTY_CAPTION_TRACK",
                            location=cloc,
                            message="Caption file/content is empty.",
                        )
                    )
                    continue
                if fmt_norm == "srt":
                    res_srt = shortform_assembler.validate_srt(content_text)
                    for err_msg in res_srt.errors:
                        violations.append(
                            TrailerPackViolation(
                                gate="disclosure_end_card_and_captions",
                                code="INVALID_SRT_SYNTAX",
                                location=cloc,
                                message=err_msg,
                            )
                        )
                    for warn_msg in res_srt.warnings:
                        warnings.append(
                            TrailerPackViolation(
                                gate="disclosure_end_card_and_captions",
                                code="CAPTION_READABILITY_WARNING",
                                location=cloc,
                                message=warn_msg,
                                severity="warning",
                            )
                        )
                    for cue in res_srt.cues:
                        parsed_cues.append(
                            {
                                "index": cue.index,
                                "start_sec": round(cue.start_s, 3),
                                "end_sec": round(cue.end_s, 3),
                                "text": cue.text,
                            }
                        )
                        caption_extra_texts.append((f"{cloc}.cue[{cue.index}]", cue.text))
                else:
                    vtt_cues, vtt_errs, vtt_warns = _validate_vtt_content(content_text)
                    for err_msg in vtt_errs:
                        violations.append(
                            TrailerPackViolation(
                                gate="disclosure_end_card_and_captions",
                                code="INVALID_VTT_SYNTAX",
                                location=cloc,
                                message=err_msg,
                            )
                        )
                    for warn_msg in vtt_warns:
                        warnings.append(
                            TrailerPackViolation(
                                gate="disclosure_end_card_and_captions",
                                code="CAPTION_READABILITY_WARNING",
                                location=cloc,
                                message=warn_msg,
                                severity="warning",
                            )
                        )
                    parsed_cues.extend(vtt_cues)
                    for cue in vtt_cues:
                        caption_extra_texts.append((f"{cloc}.cue[{cue['index']}]", cue["text"]))

            if not parsed_cues and not any(v.location.startswith(cloc) for v in violations):
                violations.append(
                    TrailerPackViolation(
                        gate="disclosure_end_card_and_captions",
                        code="EMPTY_CAPTION_TRACK",
                        location=cloc,
                        message="Caption track resolved to zero valid subtitle cues.",
                    )
                )
                continue

            # Check cue end bounds against total runtime when runtime is valid
            max_cue_end = max((c["end_sec"] for c in parsed_cues), default=0.0)
            if total_runtime_sec > 0.0 and max_cue_end > total_runtime_sec + 1.0:
                violations.append(
                    TrailerPackViolation(
                        gate="disclosure_end_card_and_captions",
                        code="CAPTION_EXCEEDS_RUNTIME",
                        location=cloc,
                        message=(
                            f"Caption track ends at {max_cue_end:.3f}s, exceeding total cut "
                            f"runtime ({total_runtime_sec:.3f}s) by more than 1.0s."
                        ),
                    )
                )

            cap_rec: dict[str, Any] = {
                "track_id": tid,
                "language": lang_clean,
                "format": fmt_norm,
                "cue_count": len(parsed_cues),
                "max_end_sec": round(max_cue_end, 3),
                "source": "file" if norm_rel_path is not None else ("inline_content" if content_text is not None else "inline_cues"),
            }
            if norm_rel_path is not None:
                cap_rec["path"] = norm_rel_path
            if file_sha256 is not None:
                cap_rec["sha256"] = file_sha256
                cap_rec["size_bytes"] = file_size
            captions_out.append(cap_rec)

    end_cards_out.sort(key=lambda c: c["card_id"])
    captions_out.sort(key=lambda c: (c["language"], c["format"], c["track_id"]))

    disclosure_summary = {
        "made_with_ai_end_card_present": disclosure_card_id is not None,
        "disclosure_end_card_id": disclosure_card_id,
        "disclosure_statement": disclosure_card_statement,
        "end_cards_count": len(end_cards_out),
        "caption_tracks_count": len(captions_out),
        "verified": (
            disclosure_card_id is not None
            and len(captions_out) > 0
            and not any(v.gate == "disclosure_end_card_and_captions" for v in violations)
        ),
    }
    return disclosure_summary, end_cards_out, captions_out, caption_extra_texts


# ---------------------------------------------------------------------------
# Core Compiler: Shots, Pacing, Aspect/FPS Uniformity & Continuity Matrix
# ---------------------------------------------------------------------------

def compile_trailer_pack(
    manifest: Mapping[str, Any],
    *,
    profile: str | None = None,
    asset_root: Path | None = None,
    world_tokens_path: Path | None = None,
    strict: bool = False,
    manifest_name: str = "trailer_manifest.json",
    generated_at: str | None = None,
) -> tuple[dict[str, Any], list[Path]]:
    """Validate all 7 fail-closed readiness gates and compile deterministic Trailer Readiness Pack.

    Returns (pack_dict, resolved_input_file_paths).
    Raises TrailerPackError (exit_code=1 for gate failure, exit_code=2 for IO/JSON/security error).
    """
    if not isinstance(manifest, Mapping):
        raise TrailerPackError(
            "Trailer manifest must be a JSON object.",
            violations=[TrailerPackViolation("strict_finite_json", "INVALID_MANIFEST_TYPE", "$", "Manifest must be a JSON object.")],
            exit_code=2,
        )

    # Validate asset_root if provided
    asset_root_resolved: Path | None = None
    if asset_root is not None:
        asset_root_resolved = _validate_dir_chain_nofollow(asset_root, "--asset-root")

    # Load WORLD_TOKENS registries (strictly if --world-tokens passed, else built-in Canon v7.1)
    resolved_inputs: list[Path] = []
    if world_tokens_path is not None:
        wt_safe = _reject_unsafe_path_syntax(world_tokens_path, "--world-tokens")
        canon_chars, canon_locs, char_aliases, loc_aliases, strict_wt = _load_world_tokens_registries(wt_safe)
        resolved_inputs.append(wt_safe.resolve(strict=True))
    else:
        canon_chars, canon_locs, char_aliases, loc_aliases, strict_wt = _load_world_tokens_registries(None)

    # Resolve profile preset (CLI --profile overrides manifest.profile; fallback DEFAULT_PROFILE)
    raw_profile = profile if profile is not None else manifest.get("profile", DEFAULT_PROFILE)
    if not isinstance(raw_profile, str) or not raw_profile.strip():
        raise TrailerPackError(
            f"Invalid trailer profile {raw_profile!r}; expected one of: {', '.join(sorted(TRAILER_PROFILES))}.",
            violations=[TrailerPackViolation("beat_pacing_and_runtime", "INVALID_PROFILE", "$.profile", f"Invalid profile {raw_profile!r}.")],
            exit_code=2,
        )
    profile_key = preqc.fold_canon_confusables(raw_profile).strip().lower()
    if profile_key not in TRAILER_PROFILES:
        raise TrailerPackError(
            f"Unknown trailer profile {raw_profile!r}; expected one of: {', '.join(sorted(TRAILER_PROFILES))}.",
            violations=[TrailerPackViolation("beat_pacing_and_runtime", "UNKNOWN_PROFILE", "$.profile", f"Unknown profile {raw_profile!r}.")],
            exit_code=2,
        )
    profile_spec = TRAILER_PROFILES[profile_key]

    # Validate optional explicit --generated-at
    clean_generated_at: str | None = None
    extra_hygiene: list[tuple[str, str]] = []
    if generated_at is not None:
        clean_generated_at = _parse_utc_iso_timestamp(generated_at)
        extra_hygiene.append(("--generated-at", clean_generated_at))

    # Gate 7 (in-memory non-finite numbers fail immediately with exit_code=2)
    bad_non_finite = preqc._find_non_finite_paths(manifest)
    if bad_non_finite:
        raise TrailerPackError(
            f"Non-finite floating-point value(s) forbidden in manifest: {', '.join(bad_non_finite)}",
            violations=[
                TrailerPackViolation(
                    gate="strict_finite_json",
                    code="NON_FINITE_NUMBER",
                    location=p,
                    message="NaN/Infinity is forbidden in strict finite JSON.",
                )
                for p in bad_non_finite
            ],
            exit_code=2,
        )

    violations: list[TrailerPackViolation] = []
    warnings: list[TrailerPackViolation] = []

    # Project metadata
    raw_project = manifest.get("project") if isinstance(manifest.get("project"), Mapping) else {}
    title = manifest.get("title") or raw_project.get("title")
    if not isinstance(title, str) or not title.strip():
        violations.append(
            TrailerPackViolation(
                gate="canon_v7_1",
                code="MISSING_PROJECT_TITLE",
                location="$.title",
                message="Trailer manifest requires a non-empty string 'title'.",
            )
        )
        title_clean = ""
    else:
        title_clean = title.strip()

    project_id_raw = manifest.get("project_id") or raw_project.get("project_id")
    if isinstance(project_id_raw, str) and project_id_raw.strip():
        project_id = project_id_raw.strip()
    else:
        slug = re.sub(r"[^a-z0-9]+", "_", preqc.fold_canon_confusables(title_clean).lower()).strip("_")
        project_id = slug or "fractured_code_trailer_cut"

    cut_id = str(manifest.get("cut_id") or manifest.get("cut_version") or f"{project_id}_{profile_spec.name}").strip()
    director = str(manifest.get("director") or raw_project.get("director") or "Nico Pez").strip()
    editor = str(manifest.get("editor") or raw_project.get("editor") or "Director Neural / Obra").strip()
    logline = str(manifest.get("logline") or raw_project.get("logline") or "").strip()
    synopsis = str(manifest.get("synopsis") or raw_project.get("synopsis") or "").strip()

    # Credits validation
    credits_out: list[dict[str, str]] = []
    raw_credits = manifest.get("credits")
    if raw_credits is not None:
        if not isinstance(raw_credits, Sequence) or isinstance(raw_credits, (str, bytes)):
            violations.append(
                TrailerPackViolation(
                    gate="canon_v7_1",
                    code="INVALID_CREDITS",
                    location="$.credits",
                    message="credits must be an array of credit objects.",
                )
            )
        else:
            for c_idx, cred in enumerate(raw_credits):
                if not isinstance(cred, Mapping):
                    violations.append(
                        TrailerPackViolation(
                            gate="canon_v7_1",
                            code="INVALID_CREDIT_ENTRY",
                            location=f"$.credits[{c_idx}]",
                            message="Each credit entry must be an object with 'role' and 'name'.",
                        )
                    )
                    continue
                r_s = str(cred.get("role") or "").strip()
                n_s = str(cred.get("name") or "").strip()
                if not r_s or not n_s:
                    violations.append(
                        TrailerPackViolation(
                            gate="canon_v7_1",
                            code="INVALID_CREDIT_ENTRY",
                            location=f"$.credits[{c_idx}]",
                            message="Credit entry requires non-empty 'role' and 'name'.",
                        )
                    )
                    continue
                credits_out.append({"role": r_s, "name": n_s})

    # Optional top-level target aspect_ratio & fps
    target_aspect_dec: float | None = None
    target_aspect_lbl: str | None = None
    if "target_aspect_ratio" in manifest and manifest["target_aspect_ratio"] is not None:
        target_aspect_dec, target_aspect_lbl = _parse_aspect_ratio(
            manifest["target_aspect_ratio"],
            location="$.target_aspect_ratio",
            violations=violations,
        )
    elif "aspect_ratio" in manifest and manifest["aspect_ratio"] is not None:
        target_aspect_dec, target_aspect_lbl = _parse_aspect_ratio(
            manifest["aspect_ratio"],
            location="$.aspect_ratio",
            violations=violations,
        )

    target_fps: float | None = None
    if "target_fps" in manifest and manifest["target_fps"] is not None:
        target_fps = _parse_fps(manifest["target_fps"], location="$.target_fps", violations=violations)
    elif "fps" in manifest and manifest["fps"] is not None:
        target_fps = _parse_fps(manifest["fps"], location="$.fps", violations=violations)

    # -----------------------------------------------------------------------
    # Gates 1, 2, 3: Shots, Pacing/Runtime, Aspect/FPS Uniformity & Continuity
    # -----------------------------------------------------------------------
    raw_shots = manifest.get("shots")
    shots_out: list[dict[str, Any]] = []
    parsed_shot_states: list[dict[str, Any]] = []
    seen_shot_ids: set[str] = set()

    beat_durations: dict[str, float] = {}
    beat_shot_counts: dict[str, int] = {}
    cumulative_sec = 0.0

    baseline_aspect_dec: float | None = target_aspect_dec
    baseline_aspect_lbl: str | None = target_aspect_lbl
    baseline_aspect_src: str = "manifest target" if target_aspect_dec is not None else ""
    baseline_fps: float | None = target_fps
    baseline_fps_src: str = "manifest target" if target_fps is not None else ""

    if not isinstance(raw_shots, Sequence) or isinstance(raw_shots, (str, bytes)) or len(raw_shots) == 0:
        violations.append(
            TrailerPackViolation(
                gate="beat_pacing_and_runtime",
                code="MISSING_OR_EMPTY_SHOTS",
                location="$.shots",
                message="Trailer manifest must contain a non-empty 'shots' array.",
            )
        )
    else:
        for idx, shot in enumerate(raw_shots):
            sloc = f"$.shots[{idx}]"
            if not isinstance(shot, Mapping):
                violations.append(
                    TrailerPackViolation(
                        gate="beat_pacing_and_runtime",
                        code="INVALID_SHOT_ENTRY",
                        location=sloc,
                        message="Each shot entry must be a JSON object.",
                    )
                )
                continue

            # shot_id
            sid_raw = shot.get("shot_id") if "shot_id" in shot else shot.get("id")
            if not isinstance(sid_raw, str) or not sid_raw.strip():
                violations.append(
                    TrailerPackViolation(
                        gate="beat_pacing_and_runtime",
                        code="MISSING_SHOT_ID",
                        location=f"{sloc}.shot_id",
                        message="Each shot requires a non-empty string 'shot_id'.",
                    )
                )
                sid = f"SHOT_{idx + 1:03d}"
            else:
                sid = sid_raw.strip()
                sid_key = preqc._canonical_id_key(sid)
                if sid_key in seen_shot_ids:
                    violations.append(
                        TrailerPackViolation(
                            gate="beat_pacing_and_runtime",
                            code="DUPLICATE_SHOT_ID",
                            location=f"{sloc}.shot_id",
                            message=f"Duplicate canonical shot_id detected: {sid!r}.",
                        )
                    )
                seen_shot_ids.add(sid_key)

            # beat
            beat_raw = shot.get("beat")
            beat_norm = ""
            if not isinstance(beat_raw, str) or not beat_raw.strip():
                violations.append(
                    TrailerPackViolation(
                        gate="beat_pacing_and_runtime",
                        code="MISSING_BEAT",
                        location=f"{sloc}.beat",
                        message="Each shot requires a non-empty narrative 'beat' (e.g. hook/inciting/escalation/climax/end_card).",
                    )
                )
            else:
                folded_beat = re.sub(r"[\s\-]+", "_", preqc.fold_canon_confusables(beat_raw).strip().lower())
                beat_norm = _BEAT_ALIASES.get(folded_beat, "")
                if beat_norm not in ALL_ALLOWED_BEATS:
                    violations.append(
                        TrailerPackViolation(
                            gate="beat_pacing_and_runtime",
                            code="UNKNOWN_BEAT",
                            location=f"{sloc}.beat",
                            message=(
                                f"Unrecognized narrative beat {beat_raw!r}; allowed beats: "
                                f"{', '.join(sorted(ALL_ALLOWED_BEATS))}."
                            ),
                        )
                    )

            # duration_sec
            raw_dur = shot.get("duration_sec") if "duration_sec" in shot else shot.get("duration_s")
            dur_val: float | None = None
            if not _is_strict_finite_number(raw_dur) or float(raw_dur) <= 0.0:
                violations.append(
                    TrailerPackViolation(
                        gate="beat_pacing_and_runtime",
                        code="INVALID_SHOT_DURATION",
                        location=f"{sloc}.duration_sec",
                        message=f"Shot duration_sec must be a strictly positive finite number (got {raw_dur!r}).",
                    )
                )
            else:
                dur_val = round(float(raw_dur), 3)
                if dur_val < profile_spec.min_shot_sec or dur_val > profile_spec.max_shot_sec:
                    violations.append(
                        TrailerPackViolation(
                            gate="beat_pacing_and_runtime",
                            code="SHOT_DURATION_OUT_OF_BOUNDS",
                            location=f"{sloc}.duration_sec",
                            message=(
                                f"Shot {sid} duration {dur_val}s outside {profile_spec.name} shot bounds "
                                f"[{profile_spec.min_shot_sec}s, {profile_spec.max_shot_sec}s]."
                            ),
                        )
                    )

            # aspect_ratio & optional dimensions
            shot_ar_raw = shot.get("aspect_ratio")
            if shot_ar_raw is None and isinstance(shot.get("resolution"), Mapping):
                shot_ar_raw = shot.get("resolution")
            ar_dec, ar_lbl = _parse_aspect_ratio(
                shot_ar_raw,
                location=f"{sloc}.aspect_ratio",
                violations=violations,
            )

            # Optional explicit width/height or resolution validation & consistency check
            res_obj = shot.get("resolution")
            dim_w: int | None = None
            dim_h: int | None = None
            if res_obj is not None:
                if not isinstance(res_obj, Mapping):
                    violations.append(
                        TrailerPackViolation(
                            gate="aspect_ratio_and_fps_uniformity",
                            code="INVALID_DIMENSIONS",
                            location=f"{sloc}.resolution",
                            message="Shot resolution must be an object with integer 'width' and 'height'.",
                        )
                    )
                else:
                    rw, rh = res_obj.get("width"), res_obj.get("height")
                    if not (_is_strict_int(rw) and _is_strict_int(rh)):
                        violations.append(
                            TrailerPackViolation(
                                gate="aspect_ratio_and_fps_uniformity",
                                code="INVALID_DIMENSIONS",
                                location=f"{sloc}.resolution",
                                message=f"Shot resolution width/height must be strict positive integers (got {rw!r}x{rh!r}).",
                            )
                        )
                    elif not (MIN_RESOLUTION_WIDTH <= rw <= MAX_RESOLUTION_WIDTH) or not (
                        MIN_RESOLUTION_HEIGHT <= rh <= MAX_RESOLUTION_HEIGHT
                    ):
                        violations.append(
                            TrailerPackViolation(
                                gate="aspect_ratio_and_fps_uniformity",
                                code="INVALID_DIMENSIONS",
                                location=f"{sloc}.resolution",
                                message=f"Shot resolution {rw}x{rh} outside valid bounds.",
                            )
                        )
                    else:
                        dim_w, dim_h = int(rw), int(rh)
            elif "width" in shot or "height" in shot:
                rw, rh = shot.get("width"), shot.get("height")
                if not (_is_strict_int(rw) and _is_strict_int(rh)):
                    violations.append(
                        TrailerPackViolation(
                            gate="aspect_ratio_and_fps_uniformity",
                            code="INVALID_DIMENSIONS",
                            location=f"{sloc}.width",
                            message=f"Shot width/height must be strict positive integers (got {rw!r}x{rh!r}).",
                        )
                    )
                elif not (MIN_RESOLUTION_WIDTH <= rw <= MAX_RESOLUTION_WIDTH) or not (
                    MIN_RESOLUTION_HEIGHT <= rh <= MAX_RESOLUTION_HEIGHT
                ):
                    violations.append(
                        TrailerPackViolation(
                            gate="aspect_ratio_and_fps_uniformity",
                            code="INVALID_DIMENSIONS",
                            location=f"{sloc}.width",
                            message=f"Shot dimensions {rw}x{rh} outside valid bounds.",
                        )
                    )
                else:
                    dim_w, dim_h = int(rw), int(rh)

            if dim_w is not None and dim_h is not None and ar_dec is not None:
                dim_ratio = dim_w / dim_h
                if abs(dim_ratio - ar_dec) > ASPECT_DIMENSION_TOLERANCE:
                    violations.append(
                        TrailerPackViolation(
                            gate="aspect_ratio_and_fps_uniformity",
                            code="SHOT_ASPECT_DIMENSION_CONFLICT",
                            location=f"{sloc}.resolution",
                            message=(
                                f"Shot {sid} resolution {dim_w}x{dim_h} ({dim_ratio:.4f}) disagrees "
                                f"with aspect_ratio {ar_lbl} ({ar_dec:.4f})."
                            ),
                        )
                    )

            if ar_dec is not None:
                if baseline_aspect_dec is None:
                    baseline_aspect_dec = ar_dec
                    baseline_aspect_lbl = ar_lbl
                    baseline_aspect_src = sid
                elif abs(ar_dec - baseline_aspect_dec) > ASPECT_UNIFORMITY_TOLERANCE:
                    violations.append(
                        TrailerPackViolation(
                            gate="aspect_ratio_and_fps_uniformity",
                            code="ASPECT_RATIO_MISMATCH",
                            location=f"{sloc}.aspect_ratio",
                            message=(
                                f"Shot {sid} aspect_ratio {ar_lbl} ({ar_dec:.4f}) does not match "
                                f"cut baseline {baseline_aspect_lbl} ({baseline_aspect_dec:.4f}, from {baseline_aspect_src})."
                            ),
                        )
                    )

            # fps uniformity
            fps_val = _parse_fps(shot.get("fps"), location=f"{sloc}.fps", violations=violations)
            if fps_val is not None:
                if baseline_fps is None:
                    baseline_fps = fps_val
                    baseline_fps_src = sid
                elif abs(fps_val - baseline_fps) > FPS_UNIFORMITY_TOLERANCE:
                    violations.append(
                        TrailerPackViolation(
                            gate="aspect_ratio_and_fps_uniformity",
                            code="FPS_MISMATCH",
                            location=f"{sloc}.fps",
                            message=(
                                f"Shot {sid} fps={fps_val} does not match cut baseline "
                                f"fps={baseline_fps} (from {baseline_fps_src})."
                            ),
                        )
                    )

            # Continuity tags / character, location, frequency, transition extraction
            raw_ctags = shot.get("continuity_tags")
            ctags_dict: Mapping[str, Any] = raw_ctags if isinstance(raw_ctags, Mapping) else {}
            ctags_list: list[str] = (
                [str(x).strip() for x in raw_ctags if isinstance(x, str) and str(x).strip()]
                if isinstance(raw_ctags, Sequence) and not isinstance(raw_ctags, (str, bytes))
                else []
            )
            if raw_ctags is not None and (
                not isinstance(raw_ctags, (Mapping, Sequence))
                or isinstance(raw_ctags, (str, bytes))
            ):
                violations.append(
                    TrailerPackViolation(
                        gate="shot_continuity_matrix",
                        code="INVALID_CONTINUITY_TAGS",
                        location=f"{sloc}.continuity_tags",
                        message="continuity_tags must be an object or array of strings.",
                    )
                )

            # Characters
            raw_chars_candidates: list[Any] = []
            for ck in ("character_ids", "characters", "character_refs"):
                if ck in shot and shot[ck] is not None:
                    raw_chars_candidates.append((f"{sloc}.{ck}", shot[ck]))
                if ck in ctags_dict and ctags_dict[ck] is not None:
                    raw_chars_candidates.append((f"{sloc}.continuity_tags.{ck}", ctags_dict[ck]))
            for ck_single in ("character_id", "character"):
                if ck_single in shot and shot[ck_single] is not None:
                    raw_chars_candidates.append((f"{sloc}.{ck_single}", [shot[ck_single]]))
                if ck_single in ctags_dict and ctags_dict[ck_single] is not None:
                    raw_chars_candidates.append((f"{sloc}.continuity_tags.{ck_single}", [ctags_dict[ck_single]]))

            resolved_chars: list[str] = []
            seen_shot_chars: set[str] = set()
            for cloc_c, raw_cval in raw_chars_candidates:
                if isinstance(raw_cval, str):
                    items = [raw_cval]
                elif isinstance(raw_cval, Sequence) and not isinstance(raw_cval, (str, bytes)):
                    items = list(raw_cval)
                else:
                    violations.append(
                        TrailerPackViolation(
                            gate="shot_continuity_matrix",
                            code="INVALID_CHARACTER_REF",
                            location=cloc_c,
                            message="Character references must be strings or arrays of strings.",
                        )
                    )
                    continue
                for item in items:
                    if not isinstance(item, str) or not item.strip():
                        violations.append(
                            TrailerPackViolation(
                                gate="shot_continuity_matrix",
                                code="INVALID_CHARACTER_REF",
                                location=cloc_c,
                                message=f"Character reference must be a non-empty string (got {item!r}).",
                            )
                        )
                        continue
                    tok = _normalize_entity_token(item)
                    if tok in FORBIDDEN_DRIFT_ENTITY_IDS:
                        violations.append(
                            TrailerPackViolation(
                                gate="shot_continuity_matrix",
                                code="CANON_ENTITY_DRIFT",
                                location=cloc_c,
                                message=FORBIDDEN_DRIFT_ENTITY_IDS[tok],
                            )
                        )
                        continue
                    mapped = char_aliases.get(tok, tok)
                    if mapped not in canon_chars:
                        violations.append(
                            TrailerPackViolation(
                                gate="shot_continuity_matrix",
                                code="CANON_ENTITY_DRIFT",
                                location=cloc_c,
                                message=(
                                    f"Unrecognized character entity {item!r} (normalized {tok!r}) "
                                    f"not in Canon v7.1 registry: {', '.join(sorted(canon_chars))}."
                                ),
                            )
                        )
                        continue
                    if mapped not in seen_shot_chars:
                        seen_shot_chars.add(mapped)
                        resolved_chars.append(mapped)

            # Location
            raw_loc = (
                shot.get("location_id")
                if "location_id" in shot
                else (
                    shot.get("location")
                    if "location" in shot
                    else (ctags_dict.get("location_id") if "location_id" in ctags_dict else ctags_dict.get("location"))
                )
            )
            resolved_loc: str = ""
            if raw_loc is not None:
                if not isinstance(raw_loc, str):
                    violations.append(
                        TrailerPackViolation(
                            gate="shot_continuity_matrix",
                            code="INVALID_LOCATION_REF",
                            location=f"{sloc}.location_id",
                            message=f"location_id must be a string (got {type(raw_loc).__name__}).",
                        )
                    )
                else:
                    ltok = _normalize_entity_token(raw_loc)
                    if ltok in FORBIDDEN_DRIFT_ENTITY_IDS:
                        violations.append(
                            TrailerPackViolation(
                                gate="shot_continuity_matrix",
                                code="CANON_ENTITY_DRIFT",
                                location=f"{sloc}.location_id",
                                message=FORBIDDEN_DRIFT_ENTITY_IDS[ltok],
                            )
                        )
                    elif ltok in END_CARD_NEUTRAL_LOCATIONS:
                        if beat_norm == "end_card" or beat_norm == "title_card":
                            resolved_loc = ltok or "end_card"
                        elif ltok != "":
                            violations.append(
                                TrailerPackViolation(
                                    gate="shot_continuity_matrix",
                                    code="CANON_ENTITY_DRIFT",
                                    location=f"{sloc}.location_id",
                                    message=f"Neutral card location {raw_loc!r} is only valid for end_card/title_card beats.",
                                )
                            )
                    else:
                        mapped_loc = loc_aliases.get(ltok, ltok)
                        if mapped_loc not in canon_locs:
                            violations.append(
                                TrailerPackViolation(
                                    gate="shot_continuity_matrix",
                                    code="CANON_ENTITY_DRIFT",
                                    location=f"{sloc}.location_id",
                                    message=(
                                        f"Unrecognized location entity {raw_loc!r} (normalized {ltok!r}) "
                                        f"not in Canon v7.1 registry: {', '.join(sorted(canon_locs))}."
                                    ),
                                )
                            )
                        else:
                            resolved_loc = mapped_loc

            # Frequency tag (432 Hz / 528 Hz / 432->528 / silence)
            raw_freq = (
                shot.get("frequency")
                if "frequency" in shot
                else (
                    shot.get("frequency_hz")
                    if "frequency_hz" in shot
                    else (
                        shot.get("frequency_tag")
                        if "frequency_tag" in shot
                        else (
                            ctags_dict.get("frequency")
                            if "frequency" in ctags_dict
                            else ctags_dict.get("frequency_hz")
                        )
                    )
                )
            )
            # Also check continuity_tags list for "432 Hz" / "528 Hz" if not explicitly set
            if raw_freq is None and ctags_list:
                for tag_item in ctags_list:
                    tf = preqc.fold_canon_confusables(tag_item).strip()
                    if _FREQ_CROSS_RE.match(tf) or re.match(r"^(?:432|528)\s*hz$", tf, re.IGNORECASE):
                        raw_freq = tf
                        break
            resolved_freq = _parse_canon_frequency(
                raw_freq,
                location=f"{sloc}.frequency",
                violations=violations,
            )

            # Transition marker
            raw_trans = (
                shot.get("transition")
                if "transition" in shot
                else (
                    shot.get("transition_in")
                    if "transition_in" in shot
                    else (
                        shot.get("cut_type")
                        if "cut_type" in shot
                        else (
                            ctags_dict.get("transition")
                            if "transition" in ctags_dict
                            else ctags_dict.get("transition_in")
                        )
                    )
                )
            )
            transition_norm: str | None = None
            if raw_trans is not None:
                if not isinstance(raw_trans, str) or not raw_trans.strip():
                    violations.append(
                        TrailerPackViolation(
                            gate="shot_continuity_matrix",
                            code="INVALID_TRANSITION_TYPE",
                            location=f"{sloc}.transition",
                            message=f"Shot transition must be a valid non-empty string (got {raw_trans!r}).",
                        )
                    )
                else:
                    t_cand = _normalize_entity_token(raw_trans)
                    if t_cand not in VALID_TRANSITION_TYPES:
                        violations.append(
                            TrailerPackViolation(
                                gate="shot_continuity_matrix",
                                code="INVALID_TRANSITION_TYPE",
                                location=f"{sloc}.transition",
                                message=(
                                    f"Invalid transition type {raw_trans!r}; allowed transitions: "
                                    f"{', '.join(sorted(VALID_TRANSITION_TYPES))}."
                                ),
                            )
                        )
                    else:
                        transition_norm = t_cand

            # Wardrobe state / scene_id / continuity flags
            wardrobe_raw = (
                shot.get("wardrobe_ref")
                or shot.get("wardrobe")
                or ctags_dict.get("wardrobe_ref")
                or ctags_dict.get("wardrobe")
                or ""
            )
            wardrobe_str = str(wardrobe_raw).strip() if isinstance(wardrobe_raw, str) else ""
            scene_id = str(shot.get("scene_id") or ctags_dict.get("scene_id") or "").strip()
            chapter_id = str(shot.get("chapter_id") or ctags_dict.get("chapter_id") or "").strip()

            explicit_loc_trans = (
                shot.get("location_transition") is True
                or shot.get("scene_cut") is True
                or shot.get("time_skip") is True
                or ctags_dict.get("location_transition") is True
                or ctags_dict.get("scene_cut") is True
                or ctags_dict.get("time_skip") is True
            )
            explicit_loc_forbid = (
                shot.get("location_transition") is False
                or ctags_dict.get("location_transition") is False
            )
            explicit_freq_trans = (
                shot.get("frequency_transition") is True
                or ctags_dict.get("frequency_transition") is True
            )
            explicit_wardrobe_trans = (
                shot.get("wardrobe_transition") is True
                or shot.get("time_skip") is True
                or shot.get("scene_cut") is True
                or ctags_dict.get("wardrobe_transition") is True
                or transition_norm in ("time_skip", "flashback", "scene_cut", "montage_cut")
            )

            # Optional shot asset_path safety check (traversal/symlink/FIFO -> exit_code=2)
            shot_asset_rel: str | None = None
            shot_asset_sha: str | None = None
            raw_sp = shot.get("asset_path") if "asset_path" in shot else shot.get("path")
            if raw_sp is not None:
                if asset_root_resolved is None:
                    _validate_relative_path_syntax(raw_sp, location=f"{sloc}.asset_path")
                    shot_asset_rel = str(raw_sp).strip()
                else:
                    has_exp = "sha256" in shot or "expected_sha256" in shot
                    try:
                        norm_rel, digest, _sz, res_p, _ = _inspect_relative_file_in_root(
                            asset_root_resolved,
                            raw_sp,
                            location=f"{sloc}.asset_path",
                            require_exists=has_exp,
                            read_text=False,
                        )
                    except TrailerPackError as exc:
                        if exc.exit_code == 2:
                            raise
                        violations.extend(exc.violations)
                        norm_rel, digest, res_p = str(raw_sp).strip(), None, None
                    shot_asset_rel = norm_rel
                    if digest is not None and res_p is not None:
                        shot_asset_sha = digest
                        resolved_inputs.append(res_p)
                        exp_raw = shot.get("sha256") if "sha256" in shot else shot.get("expected_sha256")
                        if exp_raw is not None:
                            if not isinstance(exp_raw, str) or not _SHA256_HEX_RE.match(exp_raw.strip()):
                                violations.append(
                                    TrailerPackViolation(
                                        gate="path_safety",
                                        code="INVALID_EXPECTED_SHA256",
                                        location=f"{sloc}.sha256",
                                        message=f"Expected sha256 must be 64 hex chars (got {exp_raw!r}).",
                                    )
                                )
                            elif exp_raw.strip().lower() != digest:
                                violations.append(
                                    TrailerPackViolation(
                                        gate="path_safety",
                                        code="ASSET_SHA256_MISMATCH",
                                        location=f"{sloc}.sha256",
                                        message=f"Shot asset SHA-256 mismatch: expected {exp_raw.strip().lower()}, computed {digest}.",
                                    )
                                )

            # Timeline accumulation
            start_sec = round(cumulative_sec, 3)
            if dur_val is not None:
                cumulative_sec = round(cumulative_sec + dur_val, 3)
                if beat_norm:
                    beat_durations[beat_norm] = round(beat_durations.get(beat_norm, 0.0) + dur_val, 3)
            if beat_norm:
                beat_shot_counts[beat_norm] = beat_shot_counts.get(beat_norm, 0) + 1
            end_sec = round(cumulative_sec, 3)

            shot_record: dict[str, Any] = {
                "index": idx + 1,
                "shot_id": sid,
                "beat": beat_norm or str(beat_raw or "").strip(),
                "start_sec": start_sec,
                "end_sec": end_sec,
                "duration_sec": dur_val,
                "aspect_ratio": ar_lbl,
                "aspect_ratio_decimal": ar_dec,
                "fps": fps_val,
                "character_ids": resolved_chars,
                "location_id": resolved_loc or None,
                "frequency": resolved_freq,
                "transition": transition_norm or ("opening" if idx == 0 else "implicit_cut"),
                "scene_id": scene_id,
                "chapter_id": chapter_id,
                "title": str(shot.get("title") or shot.get("description") or "").strip(),
            }
            if dim_w is not None and dim_h is not None:
                shot_record["resolution"] = {"width": dim_w, "height": dim_h, "label": f"{dim_w}x{dim_h}"}
            if wardrobe_str:
                shot_record["wardrobe"] = wardrobe_str
            if shot_asset_rel is not None:
                shot_record["asset_path"] = shot_asset_rel
            if shot_asset_sha is not None:
                shot_record["asset_sha256"] = shot_asset_sha
            shots_out.append(shot_record)

            parsed_shot_states.append(
                {
                    "loc": sloc,
                    "shot_id": sid,
                    "beat": beat_norm,
                    "characters": resolved_chars,
                    "location": resolved_loc,
                    "frequency": resolved_freq,
                    "transition": transition_norm,
                    "scene_id": scene_id,
                    "wardrobe": wardrobe_str,
                    "explicit_loc_trans": explicit_loc_trans,
                    "explicit_loc_forbid": explicit_loc_forbid,
                    "explicit_freq_trans": explicit_freq_trans,
                    "explicit_wardrobe_trans": explicit_wardrobe_trans,
                }
            )

    # Gate 1 aggregate pacing checks: total runtime, required beat coverage, beat bounds, arc order
    total_runtime_sec = round(cumulative_sec, 3)
    if shots_out:
        if total_runtime_sec < profile_spec.min_total_sec:
            violations.append(
                TrailerPackViolation(
                    gate="beat_pacing_and_runtime",
                    code="TOTAL_RUNTIME_TOO_SHORT",
                    location="$.shots",
                    message=(
                        f"Total runtime {total_runtime_sec:.3f}s is below {profile_spec.name} "
                        f"minimum ({profile_spec.min_total_sec:.1f}s)."
                    ),
                )
            )
        elif total_runtime_sec > profile_spec.max_total_sec:
            violations.append(
                TrailerPackViolation(
                    gate="beat_pacing_and_runtime",
                    code="TOTAL_RUNTIME_TOO_LONG",
                    location="$.shots",
                    message=(
                        f"Total runtime {total_runtime_sec:.3f}s exceeds {profile_spec.name} "
                        f"maximum ({profile_spec.max_total_sec:.1f}s)."
                    ),
                )
            )

        # Required narrative beat coverage
        for req_beat in profile_spec.required_beats:
            if beat_shot_counts.get(req_beat, 0) == 0:
                violations.append(
                    TrailerPackViolation(
                        gate="beat_pacing_and_runtime",
                        code="MISSING_REQUIRED_BEAT",
                        location="$.shots",
                        message=(
                            f"Required narrative beat {req_beat!r} is missing from {profile_spec.name} cut "
                            f"(required beats: {', '.join(profile_spec.required_beats)})."
                        ),
                    )
                )

        # Per-beat duration bounds
        for bname, (bmin, bmax) in sorted(profile_spec.beat_duration_bounds.items()):
            if bname not in beat_durations:
                continue
            bdur = beat_durations[bname]
            if bdur < bmin or bdur > bmax:
                violations.append(
                    TrailerPackViolation(
                        gate="beat_pacing_and_runtime",
                        code="BEAT_DURATION_OUT_OF_BOUNDS",
                        location="$.shots",
                        message=(
                            f"Beat {bname!r} total duration {bdur:.3f}s outside {profile_spec.name} "
                            f"bounds [{bmin:.1f}s, {bmax:.1f}s]."
                        ),
                    )
                )

        # Arc order checks: end_card cannot open the cut or precede climax
        beat_sequence = [st["beat"] for st in parsed_shot_states if st["beat"]]
        if beat_sequence:
            if beat_sequence[0] == "end_card":
                violations.append(
                    TrailerPackViolation(
                        gate="beat_pacing_and_runtime",
                        code="BEAT_ORDER_INVALID",
                        location="$.shots[0].beat",
                        message="Narrative arc error: 'end_card' cannot open the cut.",
                    )
                )
            if "end_card" in beat_sequence and "climax" in beat_sequence:
                first_end_card_idx = beat_sequence.index("end_card")
                last_climax_idx = len(beat_sequence) - 1 - beat_sequence[::-1].index("climax")
                if first_end_card_idx < last_climax_idx:
                    violations.append(
                        TrailerPackViolation(
                            gate="beat_pacing_and_runtime",
                            code="BEAT_ORDER_INVALID",
                            location="$.shots",
                            message="Narrative arc error: 'end_card' appears before 'climax'.",
                        )
                    )
            if "hook" in beat_sequence and "climax" in beat_sequence:
                last_hook_idx = len(beat_sequence) - 1 - beat_sequence[::-1].index("hook")
                first_climax_idx = beat_sequence.index("climax")
                if last_hook_idx > first_climax_idx:
                    warnings.append(
                        TrailerPackViolation(
                            gate="beat_pacing_and_runtime",
                            code="BEAT_ORDER_WARNING",
                            location="$.shots",
                            message="Beat 'hook' reappears after 'climax'; verify intentional callback pacing.",
                            severity="warning",
                        )
                    )

    # Gate 3: Pairwise Shot-Continuity Matrix (adjacent shots i-1 -> i)
    continuity_matrix: list[dict[str, Any]] = []
    mileo_post_cut_seen = False
    char_last_wardrobe: dict[str, tuple[str, str]] = {}

    for idx, cur in enumerate(parsed_shot_states):
        # Track Mileo pre/post-cut and character wardrobe continuity
        cur_w = cur["wardrobe"]
        if cur_w:
            cur_classes = canon_continuity_qc._classify_wardrobe_classes(cur_w)
            for cid in cur["characters"]:
                if cid in char_last_wardrobe:
                    prev_w, prev_sid = char_last_wardrobe[cid]
                    if (
                        not cur["explicit_wardrobe_trans"]
                        and cur["transition"] == "continuous"
                        and not canon_continuity_qc._check_wardrobe_compatible(prev_w, cur_w)
                    ):
                        violations.append(
                            TrailerPackViolation(
                                gate="shot_continuity_matrix",
                                code="CONTINUITY_CHARACTER_STATE_DRIFT",
                                location=f"{cur['loc']}.wardrobe",
                                message=(
                                    f"Unmotivated wardrobe change for '{cid}' on continuous shot "
                                    f"{prev_sid} -> {cur['shot_id']} ({prev_w!r} -> {cur_w!r})."
                                ),
                            )
                        )
                    if (
                        cid == "mileo_chen"
                        and mileo_post_cut_seen
                        and "level_7_tunic" in cur_classes
                        and "after_cut_underlayer" not in cur_classes
                        and cur["transition"] not in ("flashback", "time_skip")
                        and not cur["explicit_wardrobe_trans"]
                    ):
                        violations.append(
                            TrailerPackViolation(
                                gate="shot_continuity_matrix",
                                code="CONTINUITY_CHARACTER_STATE_DRIFT",
                                location=f"{cur['loc']}.wardrobe",
                                message=(
                                    f"Mileo Chen reverted to pre-cut Level-7 tunic in {cur['shot_id']} "
                                    "after post-cut underlayer without flashback/time_skip marker."
                                ),
                            )
                        )
                char_last_wardrobe[cid] = (cur_w, cur["shot_id"])
                if cid == "mileo_chen" and "after_cut_underlayer" in cur_classes:
                    mileo_post_cut_seen = True

        if idx == 0:
            continue

        prev = parsed_shot_states[idx - 1]
        trans = cur["transition"]
        edge_issues: list[str] = []
        edge_status = "OK"

        # 3a. Character continuity
        prev_cset = set(prev["characters"])
        cur_cset = set(cur["characters"])
        shared_c = sorted(prev_cset & cur_cset)
        entered_c = sorted(cur_cset - prev_cset)
        exited_c = sorted(prev_cset - cur_cset)

        if not prev_cset and not cur_cset:
            char_status = "NONE"
        elif prev_cset == cur_cset:
            char_status = "CONTINUOUS"
        elif shared_c:
            char_status = "OVERLAP"
        else:
            if trans == "continuous":
                char_status = "ABRUPT_DISJOINT"
                edge_status = "FAIL"
                msg = (
                    f"Abrupt character jump on continuous transition {prev['shot_id']} -> {cur['shot_id']}: "
                    f"{sorted(prev_cset)} -> {sorted(cur_cset)} with zero shared characters."
                )
                edge_issues.append(msg)
                violations.append(
                    TrailerPackViolation(
                        gate="shot_continuity_matrix",
                        code="ABRUPT_CHARACTER_TRANSITION",
                        location=cur["loc"],
                        message=msg,
                    )
                )
            else:
                char_status = "CUT_SHIFT"

        # 3b. Location continuity
        prev_loc = prev["location"]
        cur_loc = cur["location"]
        is_card_edge = cur["beat"] in ("end_card", "title_card") or prev["beat"] in ("end_card", "title_card")
        loc_changed = bool(prev_loc and cur_loc and prev_loc != cur_loc)
        if not loc_changed:
            loc_status = "CONTINUOUS" if (prev_loc and cur_loc) else "UNSPECIFIED"
        elif is_card_edge:
            loc_status = "END_CARD_CUT"
        else:
            has_motivated_loc_cut = (
                cur["explicit_loc_trans"]
                or (trans in MOTIVATED_LOCATION_CUT_TRANSITIONS)
            )
            same_scene = bool(prev["scene_id"] and cur["scene_id"] and prev["scene_id"] == cur["scene_id"])
            same_beat = bool(prev["beat"] and cur["beat"] and prev["beat"] == cur["beat"])

            if trans == "continuous" or cur["explicit_loc_forbid"]:
                loc_status = "ABRUPT_JUMP"
                edge_status = "FAIL"
                msg = (
                    f"Abrupt location jump {prev_loc!r} ({prev['shot_id']}) -> {cur_loc!r} ({cur['shot_id']}) "
                    "on a shot marked continuous / location_transition=false."
                )
                edge_issues.append(msg)
                violations.append(
                    TrailerPackViolation(
                        gate="shot_continuity_matrix",
                        code="ABRUPT_LOCATION_TRANSITION",
                        location=f"{cur['loc']}.location_id",
                        message=msg,
                    )
                )
            elif not has_motivated_loc_cut and (same_scene or same_beat):
                loc_status = "ABRUPT_JUMP"
                edge_status = "FAIL"
                msg = (
                    f"Unmotivated location jump {prev_loc!r} ({prev['shot_id']}) -> {cur_loc!r} ({cur['shot_id']}) "
                    "within the same scene/beat without an explicit cut or transition marker."
                )
                edge_issues.append(msg)
                violations.append(
                    TrailerPackViolation(
                        gate="shot_continuity_matrix",
                        code="ABRUPT_LOCATION_TRANSITION",
                        location=f"{cur['loc']}.location_id",
                        message=msg,
                    )
                )
            else:
                loc_status = "MOTIVATED_CUT"

        # 3c. Frequency continuity (432 Hz cage <-> 528 Hz awakening)
        prev_freq = prev["frequency"]
        cur_freq = cur["frequency"]
        freq_changed = bool(prev_freq and cur_freq and prev_freq != cur_freq)
        if not freq_changed:
            freq_status = "CONTINUOUS" if (prev_freq and cur_freq) else "UNSPECIFIED"
        else:
            direct_flip = (prev_freq == "432 Hz" and cur_freq == "528 Hz") or (
                prev_freq == "528 Hz" and cur_freq == "432 Hz"
            )
            has_motivated_freq_cut = (
                cur["explicit_freq_trans"]
                or (trans in MOTIVATED_FREQUENCY_CUT_TRANSITIONS)
            )
            if direct_flip and (trans == "continuous" or not has_motivated_freq_cut):
                freq_status = "ABRUPT_FLIP"
                edge_status = "FAIL"
                msg = (
                    f"Abrupt frequency shift {prev_freq} ({prev['shot_id']}) -> {cur_freq} ({cur['shot_id']}) "
                    "without an explicit frequency_shift / cut transition or 432->528 bridge."
                )
                edge_issues.append(msg)
                violations.append(
                    TrailerPackViolation(
                        gate="shot_continuity_matrix",
                        code="ABRUPT_FREQUENCY_TRANSITION",
                        location=f"{cur['loc']}.frequency",
                        message=msg,
                    )
                )
            elif (
                prev_freq == "528 Hz"
                and cur_freq == "432 Hz"
                and cur["beat"] in ("climax", "end_card")
                and trans not in ("flashback", "time_skip", "cross_cut")
                and not cur["explicit_freq_trans"]
            ):
                freq_status = "ARC_REGRESSION"
                edge_status = "FAIL"
                msg = (
                    f"Frequency arc regression from 528 Hz awakening back to 432 Hz cage at "
                    f"{cur['beat']} shot {cur['shot_id']} without flashback/frequency_transition marker."
                )
                edge_issues.append(msg)
                violations.append(
                    TrailerPackViolation(
                        gate="shot_continuity_matrix",
                        code="FREQUENCY_ARC_REGRESSION",
                        location=f"{cur['loc']}.frequency",
                        message=msg,
                    )
                )
            else:
                freq_status = "MOTIVATED_SHIFT"

        continuity_matrix.append(
            {
                "from_shot_id": prev["shot_id"],
                "to_shot_id": cur["shot_id"],
                "from_beat": prev["beat"],
                "to_beat": cur["beat"],
                "transition_type": trans or "implicit_cut",
                "character_continuity": {
                    "status": char_status,
                    "shared": shared_c,
                    "entered": entered_c,
                    "exited": exited_c,
                },
                "location_continuity": {
                    "status": loc_status,
                    "from_location": prev_loc or None,
                    "to_location": cur_loc or None,
                    "changed": loc_changed,
                },
                "frequency_continuity": {
                    "status": freq_status,
                    "from_frequency": prev_freq,
                    "to_frequency": cur_freq,
                    "changed": freq_changed,
                },
                "edge_status": edge_status,
                "issues": edge_issues,
            }
        )

    # -----------------------------------------------------------------------
    # Gate 4: Mandatory "Made with AI" End-Card & Caption Track Presence
    # -----------------------------------------------------------------------
    disclosure_summary, end_cards_out, captions_out, caption_extra_texts = _check_end_cards_and_captions(
        manifest,
        asset_root_resolved=asset_root_resolved,
        total_runtime_sec=total_runtime_sec,
        violations=violations,
        warnings=warnings,
        resolved_inputs=resolved_inputs,
    )

    # -----------------------------------------------------------------------
    # Gate 5: Zero AI Voiceover Fail-Closed Guard
    # -----------------------------------------------------------------------
    audio_policy_summary, audio_tracks_out = _check_zero_ai_voice_and_audio_tracks(
        manifest,
        asset_root_resolved=asset_root_resolved,
        violations=violations,
        resolved_inputs=resolved_inputs,
        extra_texts=caption_extra_texts,
    )

    # -----------------------------------------------------------------------
    # Gate 6 & Hygiene: Canon v7.1 Lint & Zero Secrets/Placeholders
    # -----------------------------------------------------------------------
    _check_secrets_and_placeholders(
        manifest,
        violations,
        extra_strings=list(extra_hygiene) + list(caption_extra_texts),
    )
    _check_canon_v7_1_compliance(
        manifest,
        violations,
        extra_texts=caption_extra_texts,
    )

    # Escalate warnings under --strict
    all_blocking = list(violations) + (list(warnings) if strict else [])
    if all_blocking:
        summary_lines = [
            f"  - [{v.gate}/{v.code}] ({v.severity}) {v.location}: {v.message}"
            for v in all_blocking
        ]
        raise TrailerPackError(
            f"Trailer pack fail-closed gate rejected manifest ({len(all_blocking)} blocking issue(s)):\n"
            + "\n".join(summary_lines),
            violations=all_blocking,
            exit_code=1,
        )

    # Build deterministic pacing metrics
    shot_durs = [float(s["duration_sec"]) for s in shots_out if s["duration_sec"] is not None]
    asl = round(total_runtime_sec / len(shot_durs), 3) if shot_durs else 0.0
    cuts_per_min = round((len(shot_durs) / total_runtime_sec) * 60.0, 2) if total_runtime_sec > 0 else 0.0

    beat_breakdown: dict[str, Any] = {}
    for bname in sorted(beat_shot_counts.keys()):
        bdur = beat_durations.get(bname, 0.0)
        share_pct = round((bdur / total_runtime_sec) * 100.0, 2) if total_runtime_sec > 0 else 0.0
        b_entry: dict[str, Any] = {
            "shot_count": beat_shot_counts[bname],
            "duration_sec": bdur,
            "share_pct": share_pct,
            "required": bname in profile_spec.required_beats,
        }
        if bname in profile_spec.beat_duration_bounds:
            bmin, bmax = profile_spec.beat_duration_bounds[bname]
            b_entry["bounds_sec"] = {"min_sec": bmin, "max_sec": bmax}
            b_entry["within_bounds"] = bmin <= bdur <= bmax
        beat_breakdown[bname] = b_entry

    warnings_out = [w.to_dict() for w in sorted(warnings, key=lambda x: (x.gate, x.code, x.location, x.message))]

    pack: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "pack_type": PACK_TYPE,
        "tool": TOOL_NAME,
        "tool_version": TOOL_VERSION,
        "canon_version": CANON_VERSION,
        "manifest_source": Path(manifest_name).name,
        "profile": profile_spec.to_dict(),
        "strict_mode": bool(strict),
        "world_tokens_strict": strict_wt,
        "project": {
            "project_id": project_id,
            "cut_id": cut_id,
            "title": title_clean,
            "director": director,
            "editor": editor,
            "release_year": CANON_RELEASE_YEAR,
            "logline": logline,
            "synopsis": synopsis,
        },
        "book_canon": {
            "canon_version": CANON_VERSION,
            "chapters": CANON_CHAPTER_COUNT,
            "epilogue": True,
            "kora_vega_relation": "partner",
            "launch_price_usd": CANON_LAUNCH_PRICE_USD,
            "regular_price_usd": CANON_REGULAR_PRICE_USD,
            "release_year": CANON_RELEASE_YEAR,
        },
        "credits": credits_out,
        "uniformity": {
            "aspect_ratio": baseline_aspect_lbl,
            "aspect_ratio_decimal": baseline_aspect_dec,
            "fps": baseline_fps,
            "uniform_aspect_verified": True,
            "uniform_fps_verified": True,
        },
        "pacing": {
            "total_runtime_sec": total_runtime_sec,
            "shot_count": len(shots_out),
            "average_shot_length_sec": asl,
            "min_shot_duration_sec": min(shot_durs) if shot_durs else 0.0,
            "max_shot_duration_sec": max(shot_durs) if shot_durs else 0.0,
            "cuts_per_minute": cuts_per_min,
            "required_beats_covered": list(profile_spec.required_beats),
            "beats": beat_breakdown,
        },
        "shots": shots_out,
        "continuity_matrix": continuity_matrix,
        "audio_policy": audio_policy_summary,
        "audio_tracks": audio_tracks_out,
        "disclosure_and_captions": disclosure_summary,
        "end_cards": end_cards_out,
        "caption_tracks": captions_out,
        "warnings": warnings_out,
        "summary": {
            "status": "PASS",
            "profile": profile_spec.name,
            "shots_total": len(shots_out),
            "continuity_edges": len(continuity_matrix),
            "total_runtime_sec": total_runtime_sec,
            "aspect_ratio": baseline_aspect_lbl,
            "fps": baseline_fps,
            "audio_tracks_verified": len(audio_tracks_out),
            "caption_tracks_verified": len(captions_out),
            "end_cards_verified": len(end_cards_out),
            "warnings_count": len(warnings_out),
        },
        "gates": {
            "all_passed": True,
            "beat_pacing_and_runtime": {"passed": True},
            "aspect_ratio_and_fps_uniformity": {"passed": True},
            "shot_continuity_matrix": {
                "passed": True,
                "edges_checked": len(continuity_matrix),
            },
            "disclosure_end_card_and_captions": {"passed": True},
            "zero_ai_voice": {"passed": True},
            "canon_v7_1": {"passed": True},
            "zero_secrets_and_placeholders": {"passed": True},
            "path_safety_and_strict_json": {"passed": True},
        },
    }
    if clean_generated_at is not None:
        pack["generated_at"] = clean_generated_at

    pack["pack_sha256"] = compute_pack_sha256(pack)
    return pack, resolved_inputs


# ---------------------------------------------------------------------------
# Deterministic Injection-Safe Markdown Renderer (for Obra & Director Neural)
# ---------------------------------------------------------------------------

def render_trailer_pack_markdown(pack: Mapping[str, Any]) -> str:
    """Render a deterministic, injection-safe Markdown Trailer Cut Readiness & Shot-Continuity Matrix."""
    esc = preqc.escape_markdown_text
    code = preqc._format_markdown_code

    proj = pack.get("project") or {}
    book = pack.get("book_canon") or {}
    prof = pack.get("profile") or {}
    unif = pack.get("uniformity") or {}
    pacing = pack.get("pacing") or {}
    beats = pacing.get("beats") or {}
    shots = pack.get("shots") or []
    matrix = pack.get("continuity_matrix") or []
    audio_pol = pack.get("audio_policy") or {}
    audio_tracks = pack.get("audio_tracks") or []
    disc = pack.get("disclosure_and_captions") or {}
    end_cards = pack.get("end_cards") or []
    captions = pack.get("caption_tracks") or []
    credits = pack.get("credits") or []
    warnings = pack.get("warnings") or []

    header_lines: list[str] = [
        f"# Teaser/Trailer Cut Readiness & Shot-Continuity Matrix — {esc(proj.get('title') or 'The Neural Wars: Fractured Code')}",
        "",
        f"- **Pack SHA-256 (`sha256`):** {code(pack.get('pack_sha256'))}",
        f"- **Cut ID / Profile:** {code(proj.get('cut_id'))} · profile={code(prof.get('name'))} (runtime window `{prof.get('min_total_sec')}s–{prof.get('max_total_sec')}s`)",
        f"- **Director / Editor:** {esc(proj.get('director'))} / {esc(proj.get('editor'))}",
        f"- **Canon Baseline:** {code(pack.get('canon_version'))} (*Book 1: Fractured Code* — {int(book.get('chapters', 15))} chapters + epilogue; Kora Vega = partner; launch ${float(book.get('launch_price_usd', 0.99)):.2f} / regular ${float(book.get('regular_price_usd', 3.99)):.2f}; release {esc(book.get('release_year', '2027'))})",
        f"- **Master Technical Lock:** {code(unif.get('aspect_ratio'))} (`{unif.get('aspect_ratio_decimal')}`) · `{unif.get('fps')}` fps · total `{pacing.get('total_runtime_sec')}s` ({int(pacing.get('shot_count', 0))} shots, ASL `{pacing.get('average_shot_length_sec')}s`, `{pacing.get('cuts_per_minute')}` cuts/min)",
        f"- **Disclosure End-Card:** {code(disc.get('disclosure_end_card_id'))} — {esc(disc.get('disclosure_statement'))}",
        f"- **Audio / Voice Policy:** {esc(audio_pol.get('voice_policy'))} (`ai_voice=false`)",
    ]
    if pack.get("generated_at"):
        header_lines.append(f"- **Generated At:** {code(pack.get('generated_at'))}")

    lines: list[str] = [
        *header_lines,
        "",
        "## 1. Fail-Closed Readiness Gates",
        "",
        "| Gate | Status | Detail |",
        "|---|---|---|",
        f"| **Beat Pacing & Runtime Bounds** | `PASS` | `{pacing.get('total_runtime_sec')}s` within `{prof.get('name')}` [`{prof.get('min_total_sec')}s`, `{prof.get('max_total_sec')}s`]; all 5 required beats covered |",
        f"| **Aspect-Ratio & FPS Uniformity** | `PASS` | Uniform {code(unif.get('aspect_ratio'))} @ `{unif.get('fps')}` fps across all {len(shots)} shot(s) |",
        f"| **Shot-Continuity Matrix** | `PASS` | {len(matrix)} adjacent shot transition(s) verified across characters, locations, wardrobe & 432/528 Hz frequency arc |",
        f"| **Made with AI End-Card & Captions** | `PASS` | End-card {code(disc.get('disclosure_end_card_id'))} verified + {len(captions)} caption track(s) validated |",
        f"| **Zero AI Voiceover Guard** | `PASS` | {len(audio_tracks)} audio track(s) verified; zero TTS / voice-cloning / synthetic narration |",
        "| **Canon v7.1 & Policy Lint** | `PASS` | 15 chapters + epilogue, Kora Vega = partner, 2027 only, zero store names, zero investment claims |",
        "| **Filesystem & Strict JSON Safety** | `PASS` | `O_NOFOLLOW` + `O_NONBLOCK` FIFO/symlink guard; strict finite JSON (`allow_nan=False`, `sort_keys=True`) |",
        "",
        "## 2. Beat Pacing & Runtime Breakdown",
        "",
        "| Beat | Required | Shots | Duration (s) | Share (%) | Profile Bounds (s) | Status |",
        "|---|---|---:|---:|---:|---|---|",
    ]
    for bname, binfo in beats.items():
        bounds = binfo.get("bounds_sec")
        b_lbl = f"`{bounds['min_sec']}–{bounds['max_sec']}`" if bounds else "`—`"
        req_lbl = "`YES`" if binfo.get("required") else "`OPTIONAL`"
        lines.append(
            f"| {code(bname)} | {req_lbl} | `{binfo.get('shot_count')}` | `{binfo.get('duration_sec')}` "
            f"| `{binfo.get('share_pct')}%` | {b_lbl} | `PASS` |"
        )

    lines.extend([
        "",
        f"## 3. Cut Timeline & Shot Inventory ({len(shots)})",
        "",
        "| # | Shot ID | Beat | Window (s) | Dur (s) | Aspect / FPS | Characters | Location | Frequency | Transition |",
        "|---:|---|---|---|---:|---|---|---|---|---|",
    ])
    for s in shots:
        chars_lbl = ", ".join(s.get("character_ids") or []) or "—"
        loc_lbl = s.get("location_id") or "—"
        freq_lbl = s.get("frequency") or "—"
        lines.append(
            f"| `{s.get('index')}` | {code(s.get('shot_id'))} | {code(s.get('beat'))} "
            f"| `{s.get('start_sec')}–{s.get('end_sec')}` | `{s.get('duration_sec')}` "
            f"| {code(s.get('aspect_ratio'))} @ `{s.get('fps')}` "
            f"| {esc(chars_lbl)} | {code(loc_lbl)} | {code(freq_lbl)} | {code(s.get('transition'))} |"
        )

    lines.extend([
        "",
        f"## 4. Shot-Continuity Matrix ({len(matrix)} Adjacent Edges)",
        "",
        "| From → To | Beats | Transition | Character Continuity | Location Continuity | Frequency Continuity | Status |",
        "|---|---|---|---|---|---|---|",
    ])
    for edge in matrix:
        cc = edge.get("character_continuity") or {}
        lc = edge.get("location_continuity") or {}
        fc = edge.get("frequency_continuity") or {}
        char_cell = f"`{cc.get('status')}`"
        if cc.get("shared"):
            char_cell += f" (shared: {esc(', '.join(cc['shared']))})"
        loc_cell = f"`{lc.get('status')}` ({code(lc.get('from_location') or '—')} → {code(lc.get('to_location') or '—')})"
        freq_cell = f"`{fc.get('status')}` ({code(fc.get('from_frequency') or '—')} → {code(fc.get('to_frequency') or '—')})"
        lines.append(
            f"| {code(edge.get('from_shot_id'))} → {code(edge.get('to_shot_id'))} "
            f"| {code(edge.get('from_beat'))} → {code(edge.get('to_beat'))} "
            f"| {code(edge.get('transition_type'))} "
            f"| {char_cell} | {loc_cell} | {freq_cell} | `{edge.get('edge_status')}` |"
        )

    lines.extend([
        "",
        "## 5. Audio Tracks, Caption Tracks & Disclosure End-Cards",
        "",
        f"### Audio Tracks ({len(audio_tracks)} — Zero AI Voice Verified)",
        "",
    ])
    if audio_tracks:
        lines.extend([
            "| Track ID | Type | Source / Label | LUFS | Path |",
            "|---|---|---|---:|---|",
        ])
        for tr in audio_tracks:
            lufs_s = f"`{tr['lufs']}`" if "lufs" in tr else "—"
            path_s = code(tr.get("path")) if tr.get("path") else "—"
            lines.append(
                f"| {code(tr.get('track_id'))} | {code(tr.get('type'))} | {esc(tr.get('source') or '—')} | {lufs_s} | {path_s} |"
            )
    else:
        lines.append("- Muted-first / zero external audio tracks declared (`ai_voice=false`).")

    lines.extend([
        "",
        f"### Caption Tracks ({len(captions)})",
        "",
        "| Track ID | Language | Format | Source | Cues | Max End (s) | SHA-256 |",
        "|---|---|---|---|---:|---:|---|",
    ])
    for cap in captions:
        sha_s = code(cap.get("sha256")) if cap.get("sha256") else "—"
        lines.append(
            f"| {code(cap.get('track_id'))} | {code(cap.get('language'))} | {code(cap.get('format'))} "
            f"| {code(cap.get('source'))} | `{cap.get('cue_count')}` | `{cap.get('max_end_sec')}` | {sha_s} |"
        )

    lines.extend([
        "",
        f"### End-Cards ({len(end_cards)})",
        "",
        "| Card ID | Role | Duration (s) | Made with AI | Text |",
        "|---|---|---:|---|---|",
    ])
    for card in end_cards:
        dur_s = f"`{card['duration_sec']}`" if "duration_sec" in card else "—"
        mwai = "`YES`" if card.get("has_made_with_ai_disclosure") else "`NO`"
        lines.append(
            f"| {code(card.get('card_id'))} | {esc(card.get('role'))} | {dur_s} | {mwai} | {esc(card.get('text'))} |"
        )

    if credits:
        lines.extend([
            "",
            "## 6. Credits",
            "",
            "| Role | Credit |",
            "|---|---|",
        ])
        for c in credits:
            lines.append(f"| {esc(c.get('role'))} | {esc(c.get('name'))} |")

    if warnings:
        lines.extend([
            "",
            f"## Advisory Warnings ({len(warnings)})",
            "",
        ])
        for w in warnings:
            lines.append(
                f"- `[{w.get('gate')}/{w.get('code')}]` {code(w.get('location'))}: {esc(w.get('message'))}"
            )

    lines.extend([
        "",
        "## Obra & Director Neural Sign-Off Checklist",
        "",
        f"- [x] Pack SHA-256 digest verified: {code(pack.get('pack_sha256'))}",
        f"- [x] Beat pacing & total runtime verified against `{prof.get('name')}` profile ({pacing.get('total_runtime_sec')}s).",
        f"- [x] Aspect-ratio ({unif.get('aspect_ratio')}) & FPS ({unif.get('fps')}) uniformity verified across all shots.",
        "- [x] Shot-continuity matrix verified across characters, locations, wardrobe state, and 432/528 Hz frequency arc.",
        "- [x] Genuine \"Made with AI\" disclosure end-card & caption track(s) verified; Zero AI Voice gate passed.",
        "- [x] Canon v7.1 compliance verified (15 chapters + epilogue; Kora Vega = partner; $0.99/$3.99; 2027 only; zero store names).",
        "- [ ] Human / October QUALITY_BAR review (`REVIEW: approved`) and Nico Pez explicit sign-off prior to external release.",
        "",
    ])
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# End-to-End File-Backed Builder & Standalone CLI
# ---------------------------------------------------------------------------

def build_trailer_pack(
    manifest_path: Path,
    *,
    profile: str | None = None,
    asset_root: Path | None = None,
    world_tokens_path: Path | None = None,
    out_dir: Path | None = None,
    out_json: Path | None = None,
    out_md: Path | None = None,
    output_root: Path | None = None,
    strict: bool = False,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """End-to-end file-backed trailer cut readiness compiler (reads, validates fail-closed, writes atomically)."""
    # 1. Validate & load manifest strictly via full-chain O_NOFOLLOW + O_NONBLOCK
    safe_manifest = _reject_unsafe_path_syntax(manifest_path, "--manifest")
    manifest_raw = _read_text_nofollow_chain(safe_manifest, "--manifest")
    manifest_doc = parse_json_strict(manifest_raw, str(safe_manifest))
    if not isinstance(manifest_doc, dict):
        raise TrailerPackError(
            f"Manifest must be a top-level JSON object: {safe_manifest}",
            violations=[TrailerPackViolation("strict_finite_json", "INVALID_MANIFEST_TYPE", str(safe_manifest), "Expected JSON object.")],
            exit_code=2,
        )

    # 2. Validate asset_root (defaults to manifest parent directory)
    eff_root = asset_root if asset_root is not None else safe_manifest.parent
    eff_root_resolved = _validate_dir_chain_nofollow(eff_root, "--asset-root")

    # 3. Resolve & pre-validate all output paths BEFORE compiling/writing anything
    json_dest: Path | None = None
    md_dest: Path | None = None
    if out_dir is not None:
        safe_out_dir = _validate_out_dir_target(out_dir, "--out-dir", output_root=output_root)
        json_dest = out_json if out_json is not None else (safe_out_dir / DEFAULT_JSON_FILENAME)
        md_dest = out_md if out_md is not None else (safe_out_dir / DEFAULT_MD_FILENAME)
    else:
        json_dest = out_json
        md_dest = out_md

    if json_dest is not None:
        json_dest = _validate_output_target(json_dest, "--out-json", output_root=output_root)
    if md_dest is not None:
        md_dest = _validate_output_target(md_dest, "--out-md", output_root=output_root)

    if json_dest is not None and md_dest is not None:
        if os.path.abspath(os.fspath(json_dest)) == os.path.abspath(os.fspath(md_dest)):
            raise TrailerPackError(
                f"Refusing identical --out-json and --out-md paths: {json_dest}",
                violations=[TrailerPackViolation("path_safety", "OUTPUT_COLLISION", "--out-json", "JSON and Markdown outputs cannot share the same path.")],
                exit_code=2,
            )

    # 4. Compile & enforce ALL fail-closed readiness gates (raises before any disk write!)
    pack, resolved_inputs = compile_trailer_pack(
        manifest_doc,
        profile=profile,
        asset_root=eff_root_resolved,
        world_tokens_path=world_tokens_path,
        strict=strict,
        manifest_name=safe_manifest.name,
        generated_at=generated_at,
    )

    # 5. Prevent overwriting any input file
    protected_inputs = {
        os.path.abspath(os.fspath(p))
        for p in (safe_manifest.resolve(strict=True), *resolved_inputs)
    }
    for out_label, out_p in (("--out-json", json_dest), ("--out-md", md_dest)):
        if out_p is not None and os.path.abspath(os.fspath(out_p)) in protected_inputs:
            raise TrailerPackError(
                f"Refusing to overwrite input file via {out_label}: {out_p}",
                violations=[TrailerPackViolation("path_safety", "INPUT_OUTPUT_COLLISION", out_label, f"Cannot overwrite input file {out_p}.")],
                exit_code=2,
            )

    # 6. Serialize deterministically and atomically write via O_NOFOLLOW dir_fd
    json_text = dump_json_strict(pack)
    md_text = render_trailer_pack_markdown(pack)

    if json_dest is not None:
        try:
            preqc._atomic_write_text(json_dest, json_text, label="--out-json")
        except (ValueError, OSError) as exc:
            raise TrailerPackError(
                str(exc),
                violations=[TrailerPackViolation("path_safety", "OUTPUT_WRITE_ERROR", "--out-json", str(exc))],
                exit_code=2,
            ) from exc

    if md_dest is not None:
        try:
            preqc._atomic_write_text(md_dest, md_text, label="--out-md")
        except (ValueError, OSError) as exc:
            raise TrailerPackError(
                str(exc),
                violations=[TrailerPackViolation("path_safety", "OUTPUT_WRITE_ERROR", "--out-md", str(exc))],
                exit_code=2,
            ) from exc

    return pack


def add_trailer_pack_arguments(parser: argparse.ArgumentParser) -> None:
    """Attach canonical trailer-pack CLI flags to an argparse parser or subparser."""
    parser.add_argument(
        "--manifest",
        type=Path,
        required=True,
        help="Path to the input trailer cut manifest JSON (O_NOFOLLOW + O_NONBLOCK enforced).",
    )
    parser.add_argument(
        "--profile",
        choices=tuple(sorted(TRAILER_PROFILES.keys())),
        default=None,
        help=(
            "Pacing/runtime profile preset overriding manifest.profile "
            "(teaser: 15-45s, trailer: 45-150s, shortform: 15-60s; default: manifest or teaser)."
        ),
    )
    parser.add_argument(
        "--asset-root",
        "--root",
        "--film-dir",
        dest="asset_root",
        type=Path,
        default=None,
        help="Allowed root directory for referenced captions/assets (defaults to manifest parent directory).",
    )
    parser.add_argument(
        "--world-tokens",
        type=Path,
        default=None,
        help="Optional WORLD_TOKENS.json path for strict character/location entity validation.",
    )
    parser.add_argument(
        "--out-dir",
        "--output-dir",
        dest="out_dir",
        type=Path,
        default=None,
        help="Output directory where trailer_cut_readiness.json and trailer_cut_readiness.md are written.",
    )
    parser.add_argument(
        "--out-json",
        "--json-out",
        dest="out_json",
        type=Path,
        default=None,
        help="Explicit output path for trailer_cut_readiness.json (overrides <out-dir>/trailer_cut_readiness.json).",
    )
    parser.add_argument(
        "--out-md",
        "--md-out",
        dest="out_md",
        type=Path,
        default=None,
        help="Explicit output path for trailer_cut_readiness.md (overrides <out-dir>/trailer_cut_readiness.md).",
    )
    parser.add_argument(
        "--output-root",
        type=Path,
        default=None,
        help="Optional allowed output root directory; refuses any output path escaping this root.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail closed (exit 1) on advisory readability/pacing warnings in addition to hard gate errors.",
    )
    parser.add_argument(
        "--json",
        dest="emit_json",
        action="store_true",
        help="Print deterministic JSON readiness pack to stdout instead of the compact summary line.",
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
    """Execute trailer-pack from parsed argparse arguments and return POSIX exit code."""
    try:
        pack = build_trailer_pack(
            args.manifest,
            profile=args.profile,
            asset_root=args.asset_root,
            world_tokens_path=args.world_tokens,
            out_dir=args.out_dir,
            out_json=args.out_json,
            out_md=args.out_md,
            output_root=args.output_root,
            strict=bool(args.strict),
            generated_at=args.generated_at,
        )
    except TrailerPackError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return exc.exit_code
    except (FileNotFoundError, ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    if getattr(args, "emit_json", False):
        sys.stdout.write(dump_json_strict(pack))
        return 0

    summ = pack["summary"]
    resolved_json = (
        args.out_json
        if args.out_json is not None
        else (args.out_dir / DEFAULT_JSON_FILENAME if args.out_dir is not None else None)
    )
    resolved_md = (
        args.out_md
        if args.out_md is not None
        else (args.out_dir / DEFAULT_MD_FILENAME if args.out_dir is not None else None)
    )
    out_j = resolved_json.as_posix() if resolved_json is not None else "(stdout-skipped)"
    out_m = resolved_md.as_posix() if resolved_md is not None else "(stdout-skipped)"
    print(
        f"[preqc:trailer-pack] status=PASS profile={summ['profile']} "
        f"shots={summ['shots_total']} edges={summ['continuity_edges']} "
        f"runtime={summ['total_runtime_sec']}s spec={summ['aspect_ratio']}@{summ['fps']}fps "
        f"captions={summ['caption_tracks_verified']} end_cards={summ['end_cards_verified']} "
        f"warnings={summ['warnings_count']} sha256={pack['pack_sha256']} "
        f"out_json={out_j} out_md={out_m}"
    )
    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="trailer-pack",
        description=(
            "Compile a deterministic, fail-closed Teaser/Trailer Cut Readiness & "
            "Shot-Continuity Matrix (Canon v7.1) for Obra & Director Neural."
        ),
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"{TOOL_NAME}-trailer-pack {TOOL_VERSION}",
    )
    add_trailer_pack_arguments(parser)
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
