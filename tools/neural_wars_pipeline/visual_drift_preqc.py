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
  lineage       Build and validate the Chapter-to-Shot Lineage Graph linking
                Canon v7.1 chapters (15 chapters + epilogue), scenes (FC-S01..FC-S08),
                rendered shots, REEL_RECIPES_Q1_2027.json, and WORLD_TOKENS.json
                character/location locks (enforcing Kora Vega = partner, zero orphan
                recipe shots, zero duplicate recipe shots). Exports JSON + Mermaid MD.
  review-sheet  Generate a self-contained dark-theme HTML Visual-QC Review Board
                combining Pre-QC scan badges, Chapter-to-Shot lineage, 12 verified
                reel recipes, and WORLD_TOKENS.json palette swatches (advisory only).
  director-pack   Export a deterministic JSON + Markdown shot-card production pack
                  (with SHA-256 digest) for Director Neural & Obra combining all 12
                  verified reel recipes (FC-R01..FC-R12), Chapter->Scene->Shot->Lock
                  lineage, WORLD_TOKENS.json swatches, advisory Pre-QC scores/badges,
                  'Made with AI' & 'Zero AI Voice' craft gates, and a ready-to-paste
                  Director Neural / Obra production checklist.
  festival-bundle Compile a deterministic, fail-closed Festival Dossier & Tech-Spec
                  Pack (JSON + Markdown) enforcing Canon v7.1, explicit 'Made with AI'
                  disclosure, Zero AI Voice, verified SHA-256 asset checksums inside
                  allowed root, strict tech-spec schema (resolution/fps/audio_lufs),
                  strict finite JSON, O_NOFOLLOW symlink/traversal refusal, and zero
                  secrets or placeholder tokens.
  trailer-pack    Compile a deterministic, fail-closed Teaser/Trailer Cut Readiness
                  & Shot-Continuity Matrix (JSON + Markdown) for Obra & Director
                  Neural enforcing beat pacing/runtime profile bounds, aspect-ratio
                  & FPS uniformity, adjacent-shot character/location/frequency
                  continuity, mandatory 'Made with AI' disclosure end-card & SRT/VTT
                  caption track presence, Zero AI Voice, Canon v7.1 lint, strict
                  finite JSON, and O_NOFOLLOW + O_NONBLOCK symlink/traversal/FIFO
                  safety.
  caption-sync    Validate and normalize single-track or bilingual EN/ES SRT/VTT
                  subtitle & caption tracks for Fractured Code teasers/trailers,
                  enforcing O_NOFOLLOW + O_NONBLOCK regular-file I/O safety,
                  strict UTF-8 without NUL bytes, monotonic non-overlapping
                  timestamps, CPS/line-length/duration bounds, bilingual EN/ES
                  sync parity, mandatory 'Made with AI'/'Hecho con IA' end-card
                  disclosure, Zero AI Voice metadata/cue guards, and Canon v7.1
                  homoglyph/ZWSP lint; emits deterministic JSON + normalized VTT/SRT.
  audio-spec      Validate Audio Mix & Voice-Authenticity Metadata Packs across
                  X, YouTube, and Festival delivery profiles, enforcing loudness
                  (LUFS), true-peak (dBTP), sample-rate & channel bounds, strict
                  fail-closed Zero AI Voice provenance ('human_nico' or
                  'captions_only' ONLY, rejecting TTS/voice-clone/homoglyph/ZWSP/
                  Mn/Me/NFKC/negation evasions), mandatory 'Made with AI'
                  visual/metadata disclosure, Canon v7.1 lint, strict finite
                  JSON, and O_NOFOLLOW + O_NONBLOCK filesystem hardening.
  storyboard-pack Validate Storyboard Beat-Sheets & Aspect-Ratio/Pacing Continuity
                  for Fractured Code 9:16 vertical reels and 16:9 trailer cuts,
                  enforcing strictly sequential beat ordering, runtime budgets,
                  aspect-ratio & pixel-dimension consistency, allowlisted
                  transitions & continuity cues, Canon v7.1, mandatory 'Made with AI'
                  disclosure, Zero AI Voice, and strict O_NOFOLLOW + O_NONBLOCK I/O;
                  exports deterministic JSON + Markdown director beat sheets.
  color-luts      Validate Color-Grading & Visual-Continuity LUT/Palette Specs for
                  Fractured Code cuts across Rec.709 SDR, HDR10 PQ, and HDR HLG
                  profiles, enforcing color-space/transfer/primaries/bit-depth/nit
                  bounds, LUT cube/CDL path & reference integrity, palette WCAG
                  contrast & shot-to-shot luminance continuity, Canon v7.1,
                  mandatory 'Made with AI' disclosure, Zero AI Voice, and strict
                  O_NOFOLLOW + O_NONBLOCK I/O; exports deterministic JSON + MD.
"""

from __future__ import annotations

import argparse
import copy
import dataclasses
import datetime as dt
import errno
import hashlib
import html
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
from urllib.parse import unquote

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
_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)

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
    r"[\u00ad\u034f\u061c\u115f\u1160\u180b-\u180e\u200b-\u200f\u202a-\u202e"
    r"\u2060-\u206f\u2800\u3164\ufeff\ufe00-\ufe0f\uffa0]"
)
_BIDI_CONTROL_RE = re.compile(r"[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_MADE_WITH_AI_NEGATION_RE = re.compile(
    r"(?:^|[\s(\[;,:./\-])(?:not|never|no|without|zero|non-?|nunca|sin|ni|ningun[oa]?|"
    r"no\s+fue|no\s+esta|no\s+es)\s+"
    r"(?:(?:actually|really|entirely|wholly|totalmente|created\s+or|generated\s+or)\s+)?$",
    re.IGNORECASE,
)
_UNICODE_DASHES_RE = re.compile(r"[\u2010-\u2015\u2212\ufe58\ufe63\uff0d]")
_UNICODE_SPACES_RE = re.compile(
    r"[\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]"
)
_HOMOGLYPH_TRANS = str.maketrans({
    # Cyrillic Latin-confusables
    "\u0410": "A", "\u0412": "B", "\u0415": "E", "\u041a": "K", "\u041c": "M",
    "\u041d": "H", "\u041e": "O", "\u0420": "P", "\u0421": "C", "\u0422": "T",
    "\u0423": "Y", "\u0425": "X", "\u0406": "I", "\u0405": "S", "\u0408": "J",
    "\u04ae": "Y", "\u04ba": "H", "\u04c0": "I", "\u0474": "V", "\u04e8": "O",
    "\u0500": "D", "\u050c": "G", "\u051a": "Q", "\u051c": "W",
    "\u0430": "a", "\u0435": "e", "\u043a": "k", "\u043c": "m", "\u043e": "o",
    "\u0440": "p", "\u0441": "c", "\u0442": "t", "\u0443": "y", "\u0445": "x",
    "\u0456": "i", "\u0455": "s", "\u0458": "j", "\u04af": "y", "\u04bb": "h",
    "\u04cf": "l", "\u0475": "v", "\u04e9": "o", "\u0501": "d", "\u050d": "g",
    "\u051b": "q", "\u051d": "w",
    # Greek Latin-confusables
    "\u0391": "A", "\u0392": "B", "\u0395": "E", "\u0396": "Z", "\u0397": "H",
    "\u0399": "I", "\u039a": "K", "\u039c": "M", "\u039d": "N", "\u039f": "O",
    "\u03a1": "P", "\u03a4": "T", "\u03a5": "Y", "\u03a7": "X", "\u037f": "J",
    "\u03f9": "C",
    "\u03b1": "a", "\u03b2": "b", "\u03b5": "e", "\u03b7": "n", "\u03b9": "i",
    "\u03ba": "k", "\u03bd": "v", "\u03bf": "o", "\u03c1": "p", "\u03c2": "c",
    "\u03c4": "t", "\u03c5": "u", "\u03c7": "x",
    "\u03f0": "k", "\u03f1": "p", "\u03f2": "c", "\u03f3": "j", "\u03f5": "e",
    # Armenian Latin-confusables
    "\u0570": "h", "\u0578": "n", "\u057d": "u", "\u0585": "o",
    # Latin / IPA non-NFD confusables
    "\u0131": "i", "\u0237": "j", "\u0142": "l", "\u0141": "L",
    "\u00f8": "o", "\u00d8": "O", "\u0111": "d", "\u0110": "D", "\u00df": "ss",
    "\u0251": "a", "\u0261": "g", "\u0269": "i", "\u028b": "v",
})
_SISTER_TERM_CANON_RE = re.compile(
    r"\b(?:sisters?|siblings?|stepsister|step-sister|half-sister|"
    r"hermanas?|hermanastra|hermanita)\b",
    re.IGNORECASE,
)
_KORA_CTX_CANON_RE = re.compile(r"\bkora(?:[\s\-]+vega)?(?:'s)?\b", re.IGNORECASE)
_KORA_NEGATION_RE = re.compile(
    r"\b(?:not|never|no\s+es|no\s+son|nunca|neither|nor|rather\s+than|instead\s+of|no)\s+"
    r"(?:a\s+|his\s+|her\s+|their\s+|mileo(?:\s+chen)?'s\s+|kora(?:\s+vega)?'s\s+|su\s+|la\s+)?"
    r"(?:younger\s+|older\s+|little\s+|twin\s+|half-|step-)?"
    r"(?:sisters?|siblings?|hermanas?|hermanastra|hermanita|brother|hermano)\b",
    re.IGNORECASE,
)
_KORA_SISTER_RE = re.compile(
    r"(?:\bkora(?:[\s\-]+vega)?'s\s+(?:older\s+|younger\s+|little\s+)?brother\s+mileo\b"
    r"|\bmileo(?:\s+chen)?\s+is\s+kora(?:[\s\-]+vega)?'s\s+brother\b"
    r"|\bhermano\s+de\s+kora(?:\s+vega)?(?:\s*,?\s*mileo)?\b"
    r"|\bkora(?:[\s\-]+vega)?\s+y\s+su\s+hermano\s+mileo\b"
    r"|\bkora[\s\-_]+chen\b)",
    re.IGNORECASE,
)
_WRONG_CHAPTER_COUNT_RE = re.compile(
    r"\b(?!15\b)(\d{1,2})\s+(?:chapters|capitulos)\b",
    re.IGNORECASE,
)
_OUT_OF_RANGE_CHAPTER_RE = re.compile(
    r"\b(?:Chapter|Capitulo|Cap\.?)\s*(1[6-9]|[2-9]\d)\b(?!\s*[-–—:]?\s*Epilogue)",
    re.IGNORECASE,
)
_CHAPTER_NUM_RE = re.compile(r"(?:Cap\.?|Chapter|FC-)\s*0*(\d{1,2})\b", re.IGNORECASE)
_SHOT_ID_RE = re.compile(r"^(FC-S\d{2}[A-Z]?)-(\d{2}[A-Z]?)$", re.IGNORECASE)
_HEX_RE = re.compile(r"^#?([0-9A-Fa-f]{6})$")
_GENUINE_MADE_WITH_AI_RE = re.compile(r"\bmade\s+with\s+ai\b", re.IGNORECASE | re.ASCII)
_URI_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]{1,}:")


# ---------------------------------------------------------------------------
# Utilities, Security Guardrails & Palette Parsing
# ---------------------------------------------------------------------------

def normalize_canon_text(text: str) -> str:
    """Normalize Canon v7.1 / lineage strings to Unicode NFC and strip zero-width chars."""
    if not text:
        return ""
    return _ZERO_WIDTH_RE.sub("", unicodedata.normalize("NFC", str(text)))


def fold_canon_confusables(text: str) -> str:
    """Fold zero-width/Cf/control/filler chars, NFKC fullwidth, dashes/spaces, smart quotes, accents, and homoglyphs."""
    if not text:
        return ""
    s = _ZERO_WIDTH_RE.sub("", str(text))
    s = "".join(
        ch for ch in s
        if unicodedata.category(ch) != "Cf"
        and not (unicodedata.category(ch) == "Cc" and ch not in ("\n", "\r", "\t"))
    )
    s = unicodedata.normalize("NFKC", s)
    s = _UNICODE_DASHES_RE.sub("-", s)
    s = _UNICODE_SPACES_RE.sub(" ", s)
    s = s.replace("\u2018", "'").replace("\u2019", "'").replace("\u02bc", "'").replace("\u2032", "'")
    s = s.replace("\u201c", '"').replace("\u201d", '"').replace("\u2033", '"')
    s = unicodedata.normalize("NFD", s)
    s = "".join(
        ch for ch in s
        if unicodedata.category(ch) not in ("Mn", "Me", "Cf")
        and not (unicodedata.category(ch) == "Cc" and ch not in ("\n", "\r", "\t"))
    )
    s = s.translate(_HOMOGLYPH_TRANS)
    return s


def has_genuine_made_with_ai_disclosure(text: Any) -> bool:
    """Return True only for genuine Latin ASCII 'Made with AI' text (blocks homoglyph/ZWSP/BiDi spoofing & negation)."""
    if not isinstance(text, str) or not text.strip():
        return False
    # Reject BiDi override/isolate controls that can visually reorder or disguise disclosure text
    if _BIDI_CONTROL_RE.search(text):
        return False
    nfc = unicodedata.normalize("NFC", text)
    # Normalize standard horizontal/Unicode spaces only; preserve zero-width chars & non-Latin scripts
    # so spoofed strings like 'M\u200bade with AI' or Cyrillic 'M\u0430de with \u0410I' FAIL closed.
    spaced = _UNICODE_SPACES_RE.sub(" ", nfc)
    for m in _GENUINE_MADE_WITH_AI_RE.finditer(spaced):
        # Reject combining marks or invisible format/filler chars attached directly to the match
        if m.end() < len(spaced):
            nxt = spaced[m.end()]
            if unicodedata.category(nxt) in ("Mn", "Mc", "Me", "Cf") or _ZERO_WIDTH_RE.match(nxt):
                continue
        if m.start() > 0:
            prv = spaced[m.start() - 1]
            if unicodedata.category(prv) in ("Mn", "Mc", "Me", "Cf") or _ZERO_WIDTH_RE.match(prv):
                continue
        pre_folded = fold_canon_confusables(spaced[max(0, m.start() - 32) : m.start()])
        if _MADE_WITH_AI_NEGATION_RE.search(pre_folded):
            continue
        return True
    return False


def _reject_non_finite_json(token: str) -> Any:
    raise ValueError(f"Non-finite JSON number constant {token!r} is forbidden")


def _parse_json_strict(raw_text: str, label: str) -> Any:
    """Parse JSON strictly, rejecting NaN / Infinity / -Infinity constants."""
    try:
        return json.loads(raw_text, parse_constant=_reject_non_finite_json)
    except (json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f"Invalid JSON ({label}): {exc}") from exc


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _find_non_finite_paths(obj: Any, path: str = "$") -> list[str]:
    """Recursively locate any non-finite float (NaN / Inf / -Inf) in a JSON-like payload."""
    bad: list[str] = []
    if isinstance(obj, float) and not math.isfinite(obj):
        bad.append(path)
    elif isinstance(obj, Mapping):
        for k in sorted(obj.keys(), key=lambda x: str(x)):
            bad.extend(_find_non_finite_paths(obj[k], f"{path}.{k}"))
    elif isinstance(obj, Sequence) and not isinstance(obj, (str, bytes, bytearray)):
        for idx, item in enumerate(obj):
            bad.extend(_find_non_finite_paths(item, f"{path}[{idx}]"))
    return bad


def _canonical_id_key(raw: str) -> str:
    """Canonical uppercase key for duplicate ID checks (defeats case/space/ZWSP/homoglyph evasion)."""
    return fold_canon_confusables(raw).strip().upper()


def _validate_relative_asset_ref(
    film_dir: Path,
    raw_ref: Any,
    *,
    label: str,
) -> tuple[bool, Path | None, str | None]:
    """Validate a manifest relative asset path under film_dir without following symlinks or escapes.

    Returns (exists_safe_regular_file, resolved_path_or_none, unsafe_reason_or_none).
    A benign missing relative path returns (False, None, None).
    Path traversal, absolute paths, URI schemes, control chars, or symlink escapes return
    (False, None, <reason>).
    """
    if not isinstance(raw_ref, str):
        return False, None, f"{label} must be a relative string path (got {type(raw_ref).__name__})"
    raw = raw_ref.strip()
    if not raw:
        return False, None, f"{label} is empty"

    decoded = raw
    for _ in range(5):
        nxt = unquote(decoded)
        if nxt == decoded:
            break
        decoded = nxt

    if (
        "\x00" in raw
        or "\x00" in decoded
        or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw)
        or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in decoded)
    ):
        return False, None, f"{label} contains unsafe control/NUL characters: {raw!r}"

    if _URI_SCHEME_RE.match(raw) or _URI_SCHEME_RE.match(decoded):
        return False, None, f"{label} uses forbidden URI scheme: {raw!r}"

    if (
        raw.startswith(("/", "\\", "~"))
        or decoded.startswith(("/", "\\", "~"))
        or re.match(r"^[A-Za-z]:", raw)
        or re.match(r"^[A-Za-z]:", decoded)
    ):
        return False, None, f"{label} uses forbidden absolute path: {raw!r}"

    raw_segs = re.split(r"[/\\]+", raw)
    dec_segs = re.split(r"[/\\]+", decoded)
    if ".." in raw_segs or ".." in dec_segs:
        return False, None, f"{label} uses forbidden path traversal ('..'): {raw!r}"

    rel_parts = [p for p in raw_segs if p and p != "."]
    if not rel_parts:
        return False, None, f"{label} resolves to directory root: {raw!r}"

    root_resolved = film_dir.resolve()
    cur = film_dir
    for part in rel_parts[:-1]:
        cur = cur / part
        if cur.is_symlink():
            return False, None, f"{label} traverses symlink directory: {raw!r}"
        if not cur.exists():
            return False, None, None
        if not cur.is_dir():
            return False, None, f"{label} has non-directory ancestor: {raw!r}"

    target = cur / rel_parts[-1]
    if target.is_symlink():
        return False, None, f"{label} is a symlink (forbidden): {raw!r}"
    if not target.exists():
        return False, None, None
    try:
        fd = _open_nofollow(target, os.O_RDONLY, label)
    except ValueError as exc:
        return False, None, str(exc)
    except OSError:
        return False, None, None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return False, None, f"{label} is not a regular file: {raw!r}"
    finally:
        os.close(fd)

    try:
        resolved = target.resolve(strict=True)
    except OSError:
        return False, None, None
    if not resolved.is_relative_to(root_resolved):
        return False, None, f"{label} escapes film_dir root: {raw!r}"
    return True, resolved, None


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


def _safe_mapping(value: Any) -> Mapping[str, Any]:
    """Return value if it is a Mapping, else an empty dict (defensive JSON coercion)."""
    return value if isinstance(value, Mapping) else {}


def _safe_seq(value: Any) -> list[Any]:
    """Return list(value) if value is a non-string Sequence, else an empty list."""
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        return list(value)
    return []


def _open_dir_chain_nofollow(
    parent: Path,
    label: str,
    *,
    create: bool,
) -> int | None:
    """Walk every component of `parent` via dir_fd + O_NOFOLLOW, refusing any symlink ancestor.

    When `create=False`, stops and returns `None` once a non-existent component is
    reached (having verified every existing ancestor component is a real directory).
    When `create=True`, creates missing directory components safely relative to the
    verified parent `dir_fd` and returns the final directory `dir_fd`.
    """
    parts = parent.parts
    if parent.is_absolute():
        anchor = parent.anchor or os.sep
        cur_fd = os.open(anchor, os.O_RDONLY | _O_DIRECTORY)
        walked = Path(anchor)
        components = parts[1:]
    else:
        cur_fd = os.open(".", os.O_RDONLY | _O_DIRECTORY)
        walked = Path(".")
        components = parts

    try:
        for part in components:
            if not part or part == ".":
                continue
            walked = walked / part
            if part == "..":
                next_fd = os.open("..", os.O_RDONLY | _O_DIRECTORY, dir_fd=cur_fd)
                os.close(cur_fd)
                cur_fd = next_fd
                continue
            try:
                next_fd = os.open(
                    part,
                    os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW | _O_NONBLOCK,
                    dir_fd=cur_fd,
                )
            except FileNotFoundError:
                if not create:
                    os.close(cur_fd)
                    return None
                try:
                    os.mkdir(part, 0o755, dir_fd=cur_fd)
                except FileExistsError:
                    pass
                try:
                    next_fd = os.open(
                        part,
                        os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW | _O_NONBLOCK,
                        dir_fd=cur_fd,
                    )
                except OSError as exc2:
                    if exc2.errno in (errno.ELOOP, errno.ENOTDIR):
                        try:
                            st2 = os.lstat(part, dir_fd=cur_fd)
                            if stat.S_ISLNK(st2.st_mode):
                                raise ValueError(
                                    f"Refusing symlink parent directory for {label}: {walked}"
                                ) from exc2
                        except OSError:
                            pass
                        raise ValueError(
                            f"Refusing non-directory parent for {label}: {walked}"
                        ) from exc2
                    raise
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                    try:
                        st = os.lstat(part, dir_fd=cur_fd)
                        if stat.S_ISLNK(st.st_mode):
                            raise ValueError(
                                f"Refusing symlink parent directory for {label}: {walked}"
                            ) from exc
                    except OSError:
                        pass
                    raise ValueError(
                        f"Refusing non-directory parent for {label}: {walked}"
                    ) from exc
                raise
            os.close(cur_fd)
            cur_fd = next_fd
        return cur_fd
    except Exception:
        try:
            os.close(cur_fd)
        except OSError:
            pass
        raise


def _validate_output_path_nofollow(dest: Path, label: str) -> None:
    """Refuse symlink output files and ANY symlink parent/ancestor directory before writing."""
    if not dest.name or dest.name in (".", ".."):
        raise ValueError(f"Refusing invalid output target for {label}: {dest}")
    if dest.is_symlink():
        raise ValueError(f"Refusing symlink for {label}: {dest}")
    dir_fd = _open_dir_chain_nofollow(dest.parent, label, create=False)
    if dir_fd is None:
        return
    try:
        try:
            st_dest = os.lstat(dest.name, dir_fd=dir_fd)
        except FileNotFoundError:
            return
        if stat.S_ISLNK(st_dest.st_mode):
            raise ValueError(f"Refusing symlink for {label}: {dest}")
        if not stat.S_ISREG(st_dest.st_mode):
            raise ValueError(f"Refusing non-regular output target for {label}: {dest}")
    finally:
        os.close(dir_fd)


def _atomic_write_text(dest: Path, content: str, *, label: str = "output") -> None:
    """Atomically write UTF-8 text via a temporary sibling file with full-chain O_NOFOLLOW."""
    _validate_output_path_nofollow(dest, label)
    dir_fd = _open_dir_chain_nofollow(dest.parent, label, create=True)
    assert dir_fd is not None
    tmp_name: str | None = None
    try:
        try:
            existing_fd = os.open(dest.name, os.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK, dir_fd=dir_fd)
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

        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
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


def load_world_tokens(
    path: Path,
    *,
    require_palette: bool = False,
) -> dict[str, Any]:
    """Load and lightly validate WORLD_TOKENS.json (refuses symlinks via O_NOFOLLOW).

    When `require_palette=False` (default), missing or malformed top-level keys
    (including `palette`) are tolerated so downstream `build_palette_model` and
    `director-pack`/`review-sheet` can emit clean fallback markers instead of crashing.
    """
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
        data = _parse_json_strict(raw_text, str(path))
    except ValueError as exc:
        raise ValueError(f"Invalid WORLD_TOKENS.json ({path}): {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"WORLD_TOKENS.json must be a JSON object: {path}")
    if require_palette and not isinstance(data.get("palette"), dict):
        raise ValueError(f"WORLD_TOKENS.json missing 'palette' object: {path}")
    return data


DEFAULT_FALLBACK_PALETTE: Mapping[str, tuple[str, ...]] = {
    "neo_citania": ("#708090", "#4682B4", "#C0C0C0"),
    "copper_gold_accents": ("#B87333", "#FFD700"),
    "cascade": ("#4B0082", "#0080FF"),
    "atmosphere": ("#000000", "#301934"),
}


@dataclasses.dataclass(frozen=True)
class PaletteModel:
    """Precomputed vectorized WORLD_TOKENS palette lookup structure."""

    bucket_names: tuple[str, ...]
    bucket_hexes: Mapping[str, tuple[str, ...]]
    bucket_rgbs: Mapping[str, np.ndarray]  # bucket -> shape (K_b, 3) float32
    all_rgbs: np.ndarray  # shape (K_all, 3) float32 (deduplicated in bucket priority order)
    all_buckets: tuple[str, ...]  # length K_all, maps each row of all_rgbs to bucket name
    all_hexes: tuple[str, ...]  # length K_all
    invalid_hex_entries: tuple[tuple[str, str], ...] = ()
    used_fallback_palette: bool = False


def build_palette_model(
    world_tokens: Mapping[str, Any],
    *,
    allow_malformed: bool = True,
) -> PaletteModel:
    """Compile WORLD_TOKENS.json palette hex buckets into numpy arrays.

    When `allow_malformed=True` (default), malformed hex strings are recorded in
    `invalid_hex_entries` and skipped without crashing; if zero valid hexes remain,
    the canonical `DEFAULT_FALLBACK_PALETTE` is used with `used_fallback_palette=True`.
    """
    raw_palette = world_tokens.get("palette")
    if not isinstance(raw_palette, Mapping) or not raw_palette:
        if not allow_malformed:
            raise ValueError("WORLD_TOKENS.json 'palette' must be a non-empty mapping.")
        raw_palette = {}

    bucket_names: list[str] = []
    bucket_hexes: dict[str, tuple[str, ...]] = {}
    bucket_rgbs: dict[str, np.ndarray] = {}
    all_rgb_rows: list[tuple[int, int, int]] = []
    all_buckets: list[str] = []
    all_hexes: list[str] = []
    seen_hexes: set[str] = set()
    invalid_hex_entries: list[tuple[str, str]] = []
    used_fallback_palette = False

    def _ingest_palette(source_palette: Mapping[str, Any], *, record_invalid: bool) -> None:
        for bucket, hex_list in sorted(source_palette.items(), key=lambda kv: str(kv[0])):
            bname = str(bucket)
            if not isinstance(hex_list, Sequence) or isinstance(hex_list, (str, bytes)):
                if record_invalid and hex_list is not None:
                    invalid_hex_entries.append((bname, str(hex_list)))
                continue
            parsed_hexes: list[str] = []
            parsed_rgbs: list[tuple[int, int, int]] = []
            for raw_hex in hex_list:
                if raw_hex is None or isinstance(raw_hex, (bool, dict, list)):
                    if not allow_malformed:
                        raise ValueError(f"Invalid hex color: {raw_hex!r}")
                    if record_invalid:
                        invalid_hex_entries.append((bname, str(raw_hex)))
                    continue
                try:
                    rgb = hex_to_rgb(str(raw_hex))
                except ValueError:
                    if not allow_malformed:
                        raise
                    if record_invalid:
                        invalid_hex_entries.append((bname, str(raw_hex)))
                    continue
                norm_hex = f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"
                parsed_hexes.append(norm_hex)
                parsed_rgbs.append(rgb)
                if norm_hex not in seen_hexes:
                    seen_hexes.add(norm_hex)
                    all_rgb_rows.append(rgb)
                    all_buckets.append(bname)
                    all_hexes.append(norm_hex)
            if parsed_rgbs:
                bucket_names.append(bname)
                bucket_hexes[bname] = tuple(parsed_hexes)
                bucket_rgbs[bname] = np.asarray(parsed_rgbs, dtype=np.float32)

    _ingest_palette(raw_palette, record_invalid=True)

    if not all_rgb_rows:
        if not allow_malformed:
            raise ValueError("WORLD_TOKENS.json 'palette' contains no valid hex colors.")
        used_fallback_palette = True
        _ingest_palette(DEFAULT_FALLBACK_PALETTE, record_invalid=False)

    return PaletteModel(
        bucket_names=tuple(bucket_names),
        bucket_hexes=bucket_hexes,
        bucket_rgbs=bucket_rgbs,
        all_rgbs=np.asarray(all_rgb_rows, dtype=np.float32),
        all_buckets=tuple(all_buckets),
        all_hexes=tuple(all_hexes),
        invalid_hex_entries=tuple(invalid_hex_entries),
        used_fallback_palette=used_fallback_palette,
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
        "used_fallback_palette": palette_model.used_fallback_palette,
        "invalid_palette_hexes": [
            {"bucket": b, "raw_value": v} for b, v in palette_model.invalid_hex_entries
        ],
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
    """Detect forbidden Kora Vega sister/sibling/Kora Chen canon drift (Unicode/homoglyph-hardened)."""
    violations: list[dict[str, Any]] = []
    if not text:
        return violations
    folded = fold_canon_confusables(text)
    seen_lines: set[int] = set()

    for m in _SISTER_TERM_CANON_RE.finditer(folded):
        start, end = m.span()
        ctx_start = max(0, start - 120)
        ctx_end = min(len(folded), end + 120)
        rel_start = start - ctx_start
        before = folded[ctx_start:start]
        after = folded[end:ctx_end]
        if "\n\n" in before:
            before = before.split("\n\n")[-1]
        if "\n\n" in after:
            after = after.split("\n\n")[0]
        local_ctx = before + folded[start:end] + after
        if not _KORA_CTX_CANON_RE.search(local_ctx):
            continue
        neg_window = folded[max(0, start - 55) : min(len(folded), end + 5)]
        if _KORA_NEGATION_RE.search(neg_window):
            continue
        line_no = folded.count("\n", 0, start) + 1
        if line_no in seen_lines:
            continue
        seen_lines.add(line_no)
        line_text = folded.splitlines()[line_no - 1] if folded.splitlines() else folded
        violations.append({
            "code": "CANON_KORA_RELATION_DRIFT",
            "severity": "error",
            "source": source_label,
            "line": line_no,
            "message": (
                "Kora Vega canon violation: must be Mileo Chen's partner "
                "(never sister/sibling/hermana or Kora Chen)."
            ),
            "excerpt": line_text.strip()[:140],
        })

    for m in _KORA_SISTER_RE.finditer(folded):
        start, end = m.span()
        neg_window = folded[max(0, start - 45) : min(len(folded), end + 5)]
        if _KORA_NEGATION_RE.search(neg_window):
            continue
        line_no = folded.count("\n", 0, start) + 1
        if line_no in seen_lines:
            continue
        seen_lines.add(line_no)
        line_text = folded.splitlines()[line_no - 1] if folded.splitlines() else folded
        violations.append({
            "code": "CANON_KORA_RELATION_DRIFT",
            "severity": "error",
            "source": source_label,
            "line": line_no,
            "message": (
                "Kora Vega canon violation: must be Mileo Chen's partner "
                "(never sister/sibling/hermana or Kora Chen)."
            ),
            "excerpt": line_text.strip()[:140],
        })
    return violations


def _check_chapter_count_in_text(text: str, source_label: str) -> list[dict[str, Any]]:
    """Detect wrong Book 1 chapter counts (Canon v7.1: 15 chapters + epilogue; confusable-hardened)."""
    violations: list[dict[str, Any]] = []
    if not text:
        return violations
    normalized = fold_canon_confusables(text)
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
    if book_dir is None or book_dir.is_symlink() or not book_dir.is_dir():
        return info

    book_root_resolved = book_dir.resolve()
    for sub in ("EDICION_2026", "MANUSCRIPT", "ENGLISH_EDITION_2026"):
        cand = book_dir / sub
        if cand.is_symlink() or not cand.is_dir():
            continue
        try:
            if not cand.resolve(strict=True).is_relative_to(book_root_resolved):
                continue
        except OSError:
            continue
        ch_nums: set[int] = set()
        has_epilogue = False
        has_prologue = False
        for p in sorted(cand.iterdir()):
            if p.is_symlink() or not p.is_file() or p.suffix.lower() != ".md":
                continue
            try:
                if not p.resolve(strict=True).is_relative_to(book_root_resolved):
                    continue
            except OSError:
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
    """Load FILM/scenes/FC-S*.json storyboards keyed by uppercase scene_id (refuses symlinks)."""
    scenes_dir = film_dir / "scenes"
    loaded: dict[str, dict[str, Any]] = {}
    if scenes_dir.is_symlink():
        raise ValueError(f"Refusing symlink for scenes directory: {scenes_dir}")
    if not scenes_dir.is_dir():
        return loaded

    film_root_resolved = film_dir.resolve()
    for sf in sorted(scenes_dir.glob("FC-S*.json")):
        if sf.is_symlink():
            continue
        try:
            if not sf.resolve(strict=True).is_relative_to(film_root_resolved):
                continue
            raw_txt = _read_text_nofollow(sf, f"scene storyboard {sf.name}")
            data = _parse_json_strict(raw_txt, sf.name)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        sid = str(data.get("scene_id") or "").strip(" \t\r\n").upper()
        if not sid:
            continue
        data["_source_file"] = sf.name
        loaded[sid] = data
    return loaded


def _index_rendered_shots(film_dir: Path) -> dict[str, dict[str, dict[str, Any]]]:
    """Index FILM/renders/FC-S*/ shot media files by scene_id -> shot_id (refuses symlinks)."""
    renders_dir = film_dir / "renders"
    index: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    if renders_dir.is_symlink():
        raise ValueError(f"Refusing symlink for renders directory: {renders_dir}")
    if not renders_dir.is_dir():
        return index

    film_root_resolved = film_dir.resolve()
    for scene_dir in sorted(renders_dir.iterdir()):
        if (
            scene_dir.is_symlink()
            or not scene_dir.is_dir()
            or scene_dir.name.startswith(BACKUP_DIR_PREFIXES)
        ):
            continue
        try:
            if not scene_dir.resolve(strict=True).is_relative_to(film_root_resolved):
                continue
        except OSError:
            continue
        scene_id = scene_dir.name.upper()
        if not re.match(r"^FC-S\d{2}[A-Z]?$", scene_id):
            continue
        for fpath in sorted(scene_dir.iterdir()):
            if fpath.is_symlink() or not fpath.is_file():
                continue
            try:
                if not fpath.resolve(strict=True).is_relative_to(film_root_resolved):
                    continue
            except OSError:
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
        recipes_doc = _parse_json_strict(rec_raw, str(rec_path))
    except ValueError as exc:
        raise ValueError(f"Invalid reel recipes JSON ({rec_path}): {exc}") from exc
    if not isinstance(recipes_doc, dict) or not isinstance(recipes_doc.get("recipes"), list):
        raise ValueError(f"Reel recipes JSON must contain a 'recipes' list: {rec_path}")

    effective_book_dir = book_dir
    if effective_book_dir is None:
        sibling = film_dir.parent / "BOOK_01_FRACTURED_CODE"
        if sibling.is_dir() and not sibling.is_symlink():
            effective_book_dir = sibling

    ledger_path = film_dir / "ledger.json"
    ledger_scenes: dict[str, Any] = {}
    if ledger_path.is_file() and not ledger_path.is_symlink():
        try:
            ledger_doc = _parse_json_strict(_read_text_nofollow(ledger_path, "ledger.json"), "ledger.json")
            if isinstance(ledger_doc, dict) and isinstance(ledger_doc.get("scenes"), dict):
                ledger_scenes = ledger_doc["scenes"]
        except (OSError, ValueError):
            ledger_scenes = {}

    storyboards = _load_scene_storyboards(film_dir)
    rendered_index = _index_rendered_shots(film_dir)
    book_check = _inspect_book_chapters(effective_book_dir)

    characters_raw: dict[str, dict[str, Any]] = {
        str(k): dict(v)
        for k, v in sorted(_safe_mapping(world_tokens.get("characters")).items(), key=lambda kv: str(kv[0]))
        if isinstance(v, Mapping)
    }
    locations_raw: dict[str, dict[str, Any]] = {
        str(k): dict(v)
        for k, v in sorted(_safe_mapping(world_tokens.get("locations")).items(), key=lambda kv: str(kv[0]))
        if isinstance(v, Mapping)
    }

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

    # 3. Build Character & Location lock nodes from WORLD_TOKENS.json (deterministic order + path-safe)
    character_nodes: list[dict[str, Any]] = []
    for cid, cmeta in characters_raw.items():
        raw_lock = cmeta.get("lock_sheet")
        lock_sheet = raw_lock if isinstance(raw_lock, str) else None
        lock_exists = False
        if raw_lock is not None:
            lock_exists, _, unsafe_reason = _validate_relative_asset_ref(
                film_dir, raw_lock, label=f"characters.{cid}.lock_sheet"
            )
            if unsafe_reason is not None:
                violations.append({
                    "code": "UNSAFE_ASSET_PATH",
                    "severity": "error",
                    "source": wt_path.name,
                    "message": f"Unsafe character lock_sheet path: {unsafe_reason}",
                })
        refs = [str(r) for r in _safe_seq(cmeta.get("reference_images")) if r is not None]
        refs_present: list[str] = []
        for r_idx, raw_ref in enumerate(_safe_seq(cmeta.get("reference_images"))):
            if raw_ref is None:
                continue
            ref_ok, _, ref_unsafe = _validate_relative_asset_ref(
                film_dir, raw_ref, label=f"characters.{cid}.reference_images[{r_idx}]"
            )
            if ref_unsafe is not None:
                violations.append({
                    "code": "UNSAFE_ASSET_PATH",
                    "severity": "error",
                    "source": wt_path.name,
                    "message": f"Unsafe character reference_image path: {ref_unsafe}",
                })
            elif ref_ok:
                refs_present.append(str(raw_ref))
        node: dict[str, Any] = {
            "id": cid,
            "display_name": cmeta.get("display_name") or cid,
            "lock_sheet_id": cmeta.get("lock_sheet_id"),
            "lock_sheet": lock_sheet,
            "lock_sheet_exists": lock_exists,
            "reference_images": refs,
            "reference_images_present": len(refs_present),
            "qc": cmeta.get("qc"),
            "hex_accents": _safe_seq(cmeta.get("hex_accents")),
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
        raw_loc = lmeta.get("lock")
        lock_path = raw_loc if isinstance(raw_loc, str) else None
        lock_exists = False
        if raw_loc is not None:
            lock_exists, _, unsafe_reason = _validate_relative_asset_ref(
                film_dir, raw_loc, label=f"locations.{lid}.lock"
            )
            if unsafe_reason is not None:
                violations.append({
                    "code": "UNSAFE_ASSET_PATH",
                    "severity": "error",
                    "source": wt_path.name,
                    "message": f"Unsafe location lock path: {unsafe_reason}",
                })
        location_nodes.append({
            "id": lid,
            "lock": lock_path,
            "lock_exists": lock_exists,
            "palette_hex": _safe_seq(lmeta.get("palette_hex")),
            "aliases": [str(a) for a in _safe_seq(lmeta.get("aliases")) if a is not None],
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
                "action": str(sh_meta.get("action") or ""),
                "notes": str(sh_meta.get("notes") or ""),
                "camera": str(sh_meta.get("camera") or ""),
                "location_text": str(sh_meta.get("location") or ""),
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

        raw_reel_id = recipe.get("reel_id")
        if not isinstance(raw_reel_id, str) or not raw_reel_id.strip():
            reel_id = f"REEL_{idx:02d}"
            violations.append({
                "code": "INVALID_REEL_ID",
                "severity": "error",
                "source": f"{rec_path.name}[{idx}]",
                "message": f"Missing or non-string reel_id (got {raw_reel_id!r}).",
            })
        else:
            reel_id = raw_reel_id.strip()

        raw_scene = recipe.get("scene")
        scene_id = raw_scene.strip(" \t\r\n").upper() if isinstance(raw_scene, str) else ""
        raw_shot = recipe.get("shot")
        if not isinstance(raw_shot, str) or not raw_shot.strip():
            shot_id = ""
            violations.append({
                "code": "INVALID_SHOT_ID",
                "severity": "error",
                "source": f"{rec_path.name}:{reel_id}",
                "message": f"Missing or non-string shot ID (got {raw_shot!r}).",
            })
        else:
            shot_id = raw_shot.strip().upper()

        raw_media_type = recipe.get("media_type")
        if raw_media_type is None:
            media_type = "video"
        elif isinstance(raw_media_type, str) and raw_media_type.strip().lower() in ("video", "image"):
            media_type = raw_media_type.strip().lower()
        else:
            media_type = str(raw_media_type).strip().lower()
            violations.append({
                "code": "INVALID_MEDIA_TYPE",
                "severity": "error",
                "source": f"{rec_path.name}:{reel_id}",
                "message": f"Invalid media_type {raw_media_type!r}; expected 'video' or 'image'.",
            })
        audio_mode = (
            recipe.get("audio_mode").strip().lower()
            if isinstance(recipe.get("audio_mode"), str)
            else ""
        )

        # Validate duration_s and beats numeric/timing fields when present
        if "duration_s" in recipe and recipe.get("duration_s") is not None:
            dur_val = recipe.get("duration_s")
            if not _is_finite_number(dur_val) or float(dur_val) <= 0.0:
                violations.append({
                    "code": "INVALID_RECIPE_TIMING",
                    "severity": "error",
                    "source": f"{rec_path.name}:{reel_id}",
                    "message": f"duration_s must be a finite positive number (got {dur_val!r}).",
                })
        raw_beats = recipe.get("beats")
        if raw_beats is not None and (
            not isinstance(raw_beats, list)
        ):
            violations.append({
                "code": "INVALID_RECIPE_TIMING",
                "severity": "error",
                "source": f"{rec_path.name}:{reel_id}",
                "message": f"beats must be a list (got {type(raw_beats).__name__}).",
            })
        elif isinstance(raw_beats, list):
            for b_idx, beat in enumerate(raw_beats):
                if not isinstance(beat, Mapping):
                    violations.append({
                        "code": "INVALID_RECIPE_TIMING",
                        "severity": "error",
                        "source": f"{rec_path.name}:{reel_id}.beats[{b_idx}]",
                        "message": "Each beat must be a JSON object.",
                    })
                    continue
                b_start, b_end = beat.get("start"), beat.get("end")
                if not _is_finite_number(b_start) or not _is_finite_number(b_end):
                    violations.append({
                        "code": "INVALID_RECIPE_TIMING",
                        "severity": "error",
                        "source": f"{rec_path.name}:{reel_id}.beats[{b_idx}]",
                        "message": f"Beat start/end must be finite numbers (got start={b_start!r}, end={b_end!r}).",
                    })
                elif float(b_start) < 0.0 or float(b_end) <= float(b_start):
                    violations.append({
                        "code": "INVALID_RECIPE_TIMING",
                        "severity": "error",
                        "source": f"{rec_path.name}:{reel_id}.beats[{b_idx}]",
                        "message": f"Beat timing invalid (start={b_start!r}, end={b_end!r}).",
                    })

        # Check recipe copy for Canon v7.1 Kora Vega & chapter count invariants
        recipe_text_parts = [
            reel_id,
            str(recipe.get("title") or ""),
            str(recipe.get("hook_title") or ""),
            str(recipe.get("hook_subtitle") or ""),
            str(recipe.get("end_card_title") or ""),
        ]
        for beat in (raw_beats if isinstance(raw_beats, list) else []):
            if isinstance(beat, Mapping) and beat.get("text"):
                recipe_text_parts.append(str(beat["text"]))
        recipe_blob = "\n".join(recipe_text_parts)
        violations.extend(_check_kora_partner_in_text(recipe_blob, f"{rec_path.name}:{reel_id}"))
        violations.extend(_check_chapter_count_in_text(recipe_blob, f"{rec_path.name}:{reel_id}"))

        # Duplicate reel_id check (canonicalized against case/whitespace/ZWSP/homoglyph evasion)
        canon_reel_key = _canonical_id_key(reel_id)
        if canon_reel_key in seen_reel_ids:
            duplicate_reel_ids.append(reel_id)
            violations.append({
                "code": "DUPLICATE_REEL_ID",
                "severity": "error",
                "source": f"{rec_path.name}:{reel_id}",
                "message": f"Duplicate reel_id {reel_id!r} across recipes.",
            })
        seen_reel_ids[canon_reel_key] = idx

        # Duplicate recipe shot check (canonicalized against case/whitespace/ZWSP/homoglyph evasion)
        canon_shot_key = _canonical_id_key(shot_id) if shot_id else ""
        if canon_shot_key:
            seen_recipe_shots[canon_shot_key].append(reel_id)

        # Orphan recipe shot check:
        # Must match scene prefix, exist in known storyboard/rendered shots, AND have matching safe media file on disk
        shot_node = shot_by_id.get(shot_id)
        expected_media_rel: str | None = None
        if shot_node is not None:
            expected_media_rel = (
                shot_node["render_video"] if media_type == "video" else shot_node["render_image"]
            )

        prefix_ok = bool(scene_id and shot_id.startswith(f"{scene_id}-"))
        scene_match_ok = shot_node is not None and shot_node["scene_id"] == scene_id
        media_exists = False
        if expected_media_rel:
            media_exists, _, media_unsafe = _validate_relative_asset_ref(
                film_dir, expected_media_rel, label=f"recipe.{reel_id}.target_render"
            )
            if media_unsafe is not None:
                violations.append({
                    "code": "UNSAFE_ASSET_PATH",
                    "severity": "error",
                    "source": f"{rec_path.name}:{reel_id}",
                    "message": f"Unsafe target render path: {media_unsafe}",
                })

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
            "title": str(recipe.get("title") or ""),
            "hook_title": str(recipe.get("hook_title") or ""),
            "hook_subtitle": str(recipe.get("hook_subtitle") or ""),
            "end_card_title": str(recipe.get("end_card_title") or ""),
            "shot_action": str(shot_node.get("action") or "") if shot_node else "",
            "shot_notes": str(shot_node.get("notes") or "") if shot_node else "",
            "recipe_notes": str(recipe.get("notes") or ""),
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
# Visual-QC Review Board HTML Generator (review-sheet subcommand)
# ---------------------------------------------------------------------------

REVIEW_SHEET_CORE_FILTER_BADGES: tuple[str, ...] = (
    "ALL",
    "PALETTE_OK",
    "AUDIO_DETECTED",
    "BLACK_FRAME",
    "ASPECT_DRIFT",
)

_PALETTE_BUCKET_LABELS: Mapping[str, str] = {
    "neo_citania": "Neo-Citania Steel",
    "copper_gold_accents": "Copper-Gold Accents",
    "cascade": "Cascade Indigo",
    "atmosphere": "Atmosphere",
    "resistance_metal": "Resistance Metal",
}

_HEX_SWATCH_NOTES: Mapping[str, str] = {
    "#708090": "Neo-Citania Steel",
    "#4682B4": "Cold Steel Blue",
    "#C0C0C0": "Sterile Chrome",
    "#B87333": "Copper-Gold",
    "#FFD700": "528 Hz Gold",
    "#FFBF00": "Amber Pulse",
    "#4B0082": "Cascade Indigo",
    "#0080FF": "Neural Cyan",
    "#3F00FF": "Indigo Glow",
    "#000000": "Abyssal Black",
    "#301934": "Deep Chiaroscuro",
}


def escape_html_text(value: Any) -> str:
    """Escape untrusted text for HTML body and attribute contexts.

    Escapes `<`, `>`, `&`, `"`, `'`, and Unicode line/paragraph separators
    (`\\u2028`, `\\u2029`).
    """
    raw = "" if value is None else str(value)
    escaped = html.escape(raw, quote=True)
    return escaped.replace("\u2028", "&#x2028;").replace("\u2029", "&#x2029;")


def escape_json_for_script(data: Any) -> str:
    """Serialize JSON safely for embedding inside an HTML `<script>` element.

    Escapes `&`, `<`, `>`, `'`, `\\u2028`, and `\\u2029` to unicode escapes so
    untrusted strings can never break out of `<script>` (`</script>`, `<!--`)
    or terminate JS lines.
    """
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return (
        raw.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("'", "\\u0027")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _normalize_safe_hex(raw_hex: Any) -> str | None:
    """Return canonical '#RRGGBB' hex color or None if invalid (prevents CSS injection)."""
    try:
        r, g, b = hex_to_rgb(str(raw_hex))
    except ValueError:
        return None
    return f"#{r:02X}{g:02X}{b:02X}"


def _format_palette_bucket_label(bucket_name: str) -> str:
    if bucket_name in _PALETTE_BUCKET_LABELS:
        return _PALETTE_BUCKET_LABELS[bucket_name]
    return bucket_name.replace("_", " ").strip().title() or "Palette"


def _badge_css_class(badge: str) -> str:
    if badge in ("MISSING_MEDIA", "MISSING_SHOT", "PROBE_ERROR", "BLACK_FRAME"):
        return "badge-crit"
    if badge in (
        "ASPECT_DRIFT",
        "PALETTE_DRIFT",
        "FROZEN_FRAME",
        "AUDIO_DETECTED",
        "PALETTE_TOKEN_FALLBACK",
        "INVALID_HEX_FALLBACK",
        "EMPTY_RENDERS",
    ):
        return "badge-warn"
    if badge in ("PALETTE_OK", "MUTED_OK", "LUMA_OK", "MOTION_OK", "ASPECT_16_9", "ASPECT_9_16", "ASPECT_2_39"):
        return "badge-ok"
    return "badge-muted"


def _human_verdict_css_class(status: str) -> str:
    s = str(status or "").upper()
    if s == "PASS":
        return "verdict-pass"
    if s == "PASS_WITH_NOTES":
        return "verdict-notes"
    if s == "FAIL":
        return "verdict-fail"
    return "verdict-unrev"


def _score_css_class(score: int | None) -> str:
    if score is None:
        return "score-pending"
    if score >= 90:
        return "score-good"
    if score >= 65:
        return "score-warn"
    return "score-crit"


def _join_shot_notes(*parts: Any) -> str:
    cleaned: list[str] = []
    for p in parts:
        text = str(p or "").strip()
        if text and text not in cleaned:
            cleaned.append(text)
    return " | ".join(cleaned)


def build_review_sheet_data(
    film_dir: Path,
    *,
    world_tokens_path: Path | None = None,
    recipes_path: Path | None = None,
    book_dir: Path | None = None,
    qc_manifest: Mapping[str, Any] | None = None,
    limit: int | None = None,
    include_backups: bool = False,
    media_type_filter: str = "all",
    sample_frames: int = DEFAULT_SAMPLE_FRAMES,
    palette_drift_threshold: float = DEFAULT_PALETTE_DRIFT_THRESHOLD,
    subprocess_timeout_s: float = DEFAULT_SUBPROCESS_TIMEOUT_S,
) -> dict[str, Any]:
    """Build combined Pre-QC scan + Canon v7.1 lineage + WORLD_TOKENS review-board payload.

    GUARANTEE: Strictly read-only & advisory-only. Never mutates `qc_manifest` or
    overwrites human / Director Neural QC verdicts.
    """
    _validate_dir_nofollow(film_dir, "--film-dir")
    wt_path = _resolve_world_tokens_path(film_dir, world_tokens_path)
    world_tokens = load_world_tokens(wt_path)
    palette_model = build_palette_model(world_tokens)

    qc_snapshot_before = copy.deepcopy(dict(qc_manifest)) if isinstance(qc_manifest, Mapping) else None

    scan_report = scan_film_directory(
        film_dir,
        wt_path,
        recipes_path=recipes_path,
        qc_manifest=qc_manifest,
        limit=limit,
        include_backups=include_backups,
        media_type_filter=media_type_filter,
        sample_frames=sample_frames,
        palette_drift_threshold=palette_drift_threshold,
        subprocess_timeout_s=subprocess_timeout_s,
    )

    merged_qc_manifest: dict[str, Any] | None = None
    if isinstance(qc_manifest, Mapping):
        merged_qc_manifest = attach_advisory_to_qc_manifest(qc_manifest, scan_report)
        # Double-check input manifest was never mutated
        if dict(qc_manifest) != qc_snapshot_before:
            raise AssertionError("Input human QC manifest was unexpectedly mutated!")

    # Load lineage graph (fail if explicit --recipes missing; graceful fallback only if default absent)
    lineage_graph: dict[str, Any] | None = None
    lineage_error: str | None = None
    try:
        lineage_graph = build_lineage_graph(
            film_dir,
            world_tokens_path=wt_path,
            recipes_path=recipes_path,
            book_dir=book_dir,
        )
    except FileNotFoundError as exc:
        if recipes_path is not None:
            raise
        lineage_error = str(exc)

    # Index scanned assets for pairing with reel recipes
    scan_by_rel: dict[str, dict[str, Any]] = {}
    scan_by_name: dict[str, dict[str, Any]] = {}
    scan_by_shot_type: dict[tuple[str, str], dict[str, Any]] = {}
    for asset in scan_report.get("assets", []) or []:
        rel = str(asset.get("rel_path") or "")
        if rel:
            scan_by_rel[rel] = asset
            if not rel.startswith("renders/"):
                scan_by_rel[f"renders/{rel}"] = asset
        fname = str(asset.get("filename") or "")
        if fname:
            scan_by_name[fname] = asset
        shot_key = str(asset.get("shot") or "").upper()
        mtype = str(asset.get("media_type") or "").lower()
        if shot_key and mtype:
            scan_by_shot_type.setdefault((shot_key, mtype), asset)

    # Index lineage layers
    scenes_by_id: dict[str, dict[str, Any]] = {}
    shots_by_id: dict[str, dict[str, Any]] = {}
    chars_by_id: dict[str, dict[str, Any]] = {}
    locs_by_id: dict[str, dict[str, Any]] = {}
    chapters_by_id: dict[str, dict[str, Any]] = {}
    if lineage_graph is not None:
        nodes = lineage_graph.get("nodes", {})
        for ch in nodes.get("chapters", []) or []:
            chapters_by_id[str(ch["id"])] = ch
        for sc in nodes.get("scenes", []) or []:
            scenes_by_id[str(sc["id"]).upper()] = sc
        for sh in nodes.get("shots", []) or []:
            shots_by_id[str(sh["id"]).upper()] = sh
        for ch_tok in nodes.get("characters", []) or []:
            chars_by_id[str(ch_tok["id"])] = ch_tok
        for loc_tok in nodes.get("locations", []) or []:
            locs_by_id[str(loc_tok["id"])] = loc_tok
    else:
        for cid, cmeta in (world_tokens.get("characters") or {}).items():
            if isinstance(cmeta, Mapping):
                chars_by_id[str(cid)] = {
                    "id": str(cid),
                    "display_name": str(cmeta.get("display_name") or cid),
                    "lock_sheet_id": cmeta.get("lock_sheet_id"),
                }
        for lid, lmeta in (world_tokens.get("locations") or {}).items():
            if isinstance(lmeta, Mapping):
                locs_by_id[str(lid)] = {
                    "id": str(lid),
                    "lock": lmeta.get("lock"),
                    "palette_hex": list(lmeta.get("palette_hex") or []),
                }

    # Collect malformed hex color tokens across WORLD_TOKENS (palette, locations, characters)
    invalid_palette_entries: list[dict[str, str]] = [
        {"source": f"palette.{b}", "raw_value": v}
        for b, v in palette_model.invalid_hex_entries
    ]
    for lid, lmeta in (world_tokens.get("locations") or {}).items():
        if not isinstance(lmeta, Mapping):
            continue
        raw_loc_hexes = lmeta.get("palette_hex")
        if isinstance(raw_loc_hexes, Sequence) and not isinstance(raw_loc_hexes, (str, bytes)):
            for raw_h in raw_loc_hexes:
                if raw_h is None or isinstance(raw_h, (bool, dict, list)) or _normalize_safe_hex(raw_h) is None:
                    invalid_palette_entries.append({
                        "source": f"locations.{lid}",
                        "raw_value": str(raw_h),
                    })
    for cid, cmeta in (world_tokens.get("characters") or {}).items():
        if not isinstance(cmeta, Mapping):
            continue
        raw_char_hexes = cmeta.get("hex_accents")
        if isinstance(raw_char_hexes, Sequence) and not isinstance(raw_char_hexes, (str, bytes)):
            for raw_h in raw_char_hexes:
                if raw_h is None or isinstance(raw_h, (bool, dict, list)) or _normalize_safe_hex(raw_h) is None:
                    invalid_palette_entries.append({
                        "source": f"characters.{cid}",
                        "raw_value": str(raw_h),
                    })

    # Build enriched reel cards (all verified recipes FC-R01..FC-R12)
    reel_cards: list[dict[str, Any]] = []
    missing_shot_count = 0
    if lineage_graph is not None:
        for rl in lineage_graph["nodes"].get("reels", []) or []:
            target_render = str(rl.get("target_render") or "")
            shot_id = str(rl.get("shot_id") or "").upper()
            scene_id = str(rl.get("scene_id") or "").upper()
            media_type = str(rl.get("media_type") or "video").lower()
            matched_scan = (
                scan_by_rel.get(target_render)
                or (scan_by_name.get(Path(target_render).name) if target_render else None)
                or scan_by_shot_type.get((shot_id, media_type))
            )
            shot_missing = (not shot_id) or (shot_id not in shots_by_id)
            if shot_missing:
                missing_shot_count += 1
            shot_node = shots_by_id.get(shot_id, {})
            scene_node = scenes_by_id.get(scene_id, {})
            ch_id = str(rl.get("chapter_id") or shot_node.get("chapter_id") or "UNLINKED")
            ch_node = chapters_by_id.get(ch_id, {})

            char_locks = []
            for cid in rl.get("character_ids", []) or []:
                cmeta = chars_by_id.get(cid, {})
                char_locks.append({
                    "id": cid,
                    "display_name": str(cmeta.get("display_name") or cid),
                    "lock_sheet_id": cmeta.get("lock_sheet_id"),
                    "canon_relation": "partner" if cid == "kora_vega" else None,
                })

            loc_id = rl.get("location_id") or shot_node.get("location_id")
            loc_meta = locs_by_id.get(str(loc_id), {}) if loc_id else {}
            raw_loc_palette = loc_meta.get("palette_hex") or []
            loc_palette: list[str] = []
            loc_palette_invalid = 0
            for raw_h in raw_loc_palette:
                safe_h = None if (raw_h is None or isinstance(raw_h, (bool, dict, list))) else _normalize_safe_hex(raw_h)
                if safe_h is not None:
                    loc_palette.append(safe_h)
                else:
                    loc_palette_invalid += 1

            if matched_scan is not None:
                advisory_badges = list(matched_scan["advisory_badges"])
                advisory_score = matched_scan["advisory_score"]
                advisory_status = matched_scan["advisory_status"]
            elif shot_missing:
                advisory_badges = ["MISSING_SHOT", "MISSING_MEDIA"]
                advisory_score = 0
                advisory_status = "MISSING"
            elif not rl.get("target_render_exists"):
                advisory_badges = ["MISSING_MEDIA"]
                advisory_score = 0
                advisory_status = "MISSING"
            else:
                advisory_badges = ["UNSCANNED_LIMIT"]
                advisory_score = None
                advisory_status = "PENDING_LIMIT"

            metrics = matched_scan.get("metrics") if matched_scan is not None else None
            human_qc = copy.deepcopy(matched_scan.get("human_qc")) if matched_scan and matched_scan.get("human_qc") else None

            reel_cards.append({
                "reel_id": str(rl["id"]),
                "recipe_title": str(rl.get("title") or ""),
                "chapter_id": ch_id,
                "chapter_title": str(ch_node.get("title") or ch_id),
                "scene_id": scene_id,
                "scene_title": str(scene_node.get("title") or scene_id),
                "shot_id": shot_id,
                "shot_missing": shot_missing,
                "media_type": media_type,
                "audio_mode": str(rl.get("audio_mode") or "muted"),
                "target_render": target_render,
                "target_render_exists": bool(rl.get("target_render_exists")),
                "orphan": bool(rl.get("orphan")),
                "character_locks": char_locks,
                "location_id": loc_id,
                "location_palette": loc_palette,
                "location_palette_invalid_count": loc_palette_invalid,
                "hook_title": str(rl.get("hook_title") or ""),
                "hook_subtitle": str(rl.get("hook_subtitle") or ""),
                "end_card_title": str(rl.get("end_card_title") or ""),
                "shot_notes": _join_shot_notes(
                    rl.get("shot_notes"),
                    rl.get("shot_action"),
                    rl.get("recipe_notes"),
                ),
                "scanned": matched_scan is not None,
                "advisory_status": advisory_status,
                "advisory_score": advisory_score,
                "advisory_badges": advisory_badges,
                "metrics": metrics,
                "human_qc": human_qc,
            })

    # Enrich scanned assets with lineage context
    asset_cards: list[dict[str, Any]] = []
    human_verdicts_present = 0
    for asset in scan_report.get("assets", []) or []:
        shot_id = str(asset.get("shot") or "").upper()
        shot_node = shots_by_id.get(shot_id, {})
        scene_id = str(shot_node.get("scene_id") or asset.get("scene") or "").upper()
        scene_node = scenes_by_id.get(scene_id, {})
        ch_id = str(shot_node.get("chapter_id") or "UNLINKED")

        char_locks = []
        for cid in shot_node.get("character_ids", []) or []:
            cmeta = chars_by_id.get(cid, {})
            char_locks.append({
                "id": cid,
                "display_name": str(cmeta.get("display_name") or cid),
                "lock_sheet_id": cmeta.get("lock_sheet_id"),
                "canon_relation": "partner" if cid == "kora_vega" else None,
            })

        human_qc = copy.deepcopy(asset.get("human_qc")) if asset.get("human_qc") else None
        if human_qc is not None:
            human_verdicts_present += 1

        asset_cards.append({
            "filename": str(asset.get("filename") or ""),
            "rel_path": str(asset.get("rel_path") or ""),
            "media_type": str(asset.get("media_type") or ""),
            "chapter_id": ch_id,
            "scene_id": scene_id,
            "scene_title": str(scene_node.get("title") or scene_id),
            "shot_id": shot_id,
            "recipe_id": asset.get("recipe_id") or (
                shot_node["recipes"][0] if shot_node.get("recipes") else None
            ),
            "recipes": list(shot_node.get("recipes") or []),
            "character_locks": char_locks,
            "location_id": shot_node.get("location_id"),
            "shot_notes": _join_shot_notes(shot_node.get("notes"), shot_node.get("action")),
            "advisory_status": str(asset.get("advisory_status") or "OK"),
            "advisory_score": asset.get("advisory_score"),
            "advisory_badges": list(asset.get("advisory_badges") or []),
            "warning_badges": list(asset.get("warning_badges") or []),
            "metrics": asset.get("metrics"),
            "error": asset.get("error"),
            "human_qc": human_qc,
            "advisory_only": True,
            "human_verdict_mutated": False,
        })

    # Compile WORLD_TOKENS palette swatches
    palette_swatches: list[dict[str, Any]] = []
    for bname in palette_model.bucket_names:
        swatches = []
        for hex_val in palette_model.bucket_hexes[bname]:
            safe_hex = _normalize_safe_hex(hex_val)
            if safe_hex is not None:
                swatches.append({
                    "hex": safe_hex,
                    "note": _HEX_SWATCH_NOTES.get(safe_hex, ""),
                })
        palette_swatches.append({
            "bucket": bname,
            "label": _format_palette_bucket_label(bname),
            "swatches": swatches,
            "fallback": palette_model.used_fallback_palette,
        })

    # Compile board-level resilience fallback badges
    fallback_badges: list[str] = []
    if not asset_cards:
        fallback_badges.append("EMPTY_RENDERS")
    if missing_shot_count > 0:
        fallback_badges.append("MISSING_SHOT")
    if any("MISSING_MEDIA" in (c.get("advisory_badges") or []) for c in reel_cards) or any(
        "MISSING_MEDIA" in (c.get("advisory_badges") or []) for c in asset_cards
    ):
        fallback_badges.append("MISSING_MEDIA")
    if invalid_palette_entries or palette_model.used_fallback_palette:
        fallback_badges.append("PALETTE_TOKEN_FALLBACK")

    # Build ordered filter badge counts across scanned assets + reel cards (core chips always present)
    badge_counts: Counter[str] = Counter()
    for card in (*asset_cards, *reel_cards):
        for b in dict.fromkeys(str(x) for x in (card.get("advisory_badges") or [])):
            badge_counts[b] += 1
    ordered_filter_badges: list[dict[str, Any]] = [
        {"badge": "ALL", "count": len(asset_cards) + len(reel_cards), "core": True}
    ]
    seen_filters = {"ALL"}
    for b in REVIEW_SHEET_CORE_FILTER_BADGES[1:]:
        ordered_filter_badges.append({
            "badge": b,
            "count": int(badge_counts.get(b, 0)),
            "core": True,
        })
        seen_filters.add(b)
    for b, cnt in sorted(badge_counts.items()):
        if b not in seen_filters:
            ordered_filter_badges.append({"badge": b, "count": int(cnt), "core": False})
            seen_filters.add(b)

    lineage_summary = lineage_graph["summary"] if lineage_graph is not None else {
        "status": "UNAVAILABLE",
        "canon_chapters_total": CANON_BOOK_CHAPTER_COUNT,
        "canon_has_epilogue": CANON_HAS_EPILOGUE,
        "chapters_with_scenes": 0,
        "scenes_total": 0,
        "shots_total": 0,
        "shots_rendered": 0,
        "reels_total": 0,
        "orphan_recipe_shots": 0,
        "duplicate_recipe_shots": 0,
        "violations_count": 0,
        "warnings_count": 0,
    }
    canon_checks = lineage_graph["canon_checks"] if lineage_graph is not None else {}

    return {
        "schema_version": SCHEMA_VERSION,
        "tool": TOOL_NAME,
        "tool_version": TOOL_VERSION,
        "canon_version": CANON_VERSION,
        "advisory_only": True,
        "ai_disclosure": "Made with AI",
        "human_verdict_policy": "Advisory Only — Human QC Verdict Preserved",
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "film_dir": film_dir.as_posix(),
        "world_tokens": wt_path.as_posix(),
        "limit": limit,
        "scan_summary": scan_report["summary"],
        "lineage_summary": lineage_summary,
        "lineage_available": lineage_graph is not None,
        "lineage_error": lineage_error,
        "canon_checks": canon_checks,
        "lineage_violations": list(lineage_graph.get("violations") or []) if lineage_graph else [],
        "lineage_warnings": list(lineage_graph.get("warnings") or []) if lineage_graph else [],
        "fallback_badges": fallback_badges,
        "palette_fallbacks": {
            "used_fallback_palette": palette_model.used_fallback_palette,
            "invalid_hex_count": len(invalid_palette_entries),
            "invalid_hex_entries": invalid_palette_entries,
            "fallback_badge": "PALETTE_TOKEN_FALLBACK" if (invalid_palette_entries or palette_model.used_fallback_palette) else None,
        },
        "palette_swatches": palette_swatches,
        "filter_badges": ordered_filter_badges,
        "reel_cards": reel_cards,
        "asset_cards": asset_cards,
        "human_qc_summary": {
            "manifest_loaded": merged_qc_manifest is not None,
            "preserved_verdicts_count": human_verdicts_present,
            "human_verdicts_mutated": False,
            "manifest_summary": (
                copy.deepcopy(merged_qc_manifest.get("summary"))
                if merged_qc_manifest is not None
                else None
            ),
        },
    }


def _render_badges_html(badges: Sequence[str]) -> str:
    if not badges:
        return '<span class="badge badge-muted">NONE</span>'
    parts = [
        f'<span class="badge {_badge_css_class(str(b))}">{escape_html_text(b)}</span>'
        for b in badges
    ]
    return "".join(parts)


def _render_human_qc_html(human_qc: Mapping[str, Any] | None) -> str:
    if not isinstance(human_qc, Mapping):
        return (
            '<div class="human-qc human-qc-none">'
            '<span class="hq-label">Human QC:</span> '
            '<span class="verdict-pill verdict-unrev">PRESERVED / NO MANIFEST LOADED</span>'
            "</div>"
        )
    verdict = str(human_qc.get("verdict") or human_qc.get("status") or "UNREVIEWED")
    keeper = bool(human_qc.get("keeper"))
    reviewer = str(human_qc.get("reviewer") or "Human / Director Neural")
    notes = str(human_qc.get("notes") or "")
    updated_at = str(human_qc.get("updated_at") or "")
    keeper_html = ' <span class="keeper-pill">★ KEEPER</span>' if keeper else ""
    notes_html = (
        f'<div class="hq-notes"><strong>Human Notes:</strong> {escape_html_text(notes)}</div>'
        if notes
        else ""
    )
    meta_bits = [escape_html_text(reviewer)]
    if updated_at:
        meta_bits.append(escape_html_text(updated_at))
    return (
        '<div class="human-qc">'
        '<div class="hq-row">'
        '<span class="hq-label">Human QC (Read-Only):</span>'
        f'<span class="verdict-pill {_human_verdict_css_class(verdict)}">{escape_html_text(verdict)}</span>'
        f"{keeper_html}"
        f'<span class="hq-meta">{" · ".join(meta_bits)}</span>'
        "</div>"
        f"{notes_html}"
        "</div>"
    )


def _render_metrics_html(metrics: Mapping[str, Any] | None, *, media_type: str = "") -> str:
    if not isinstance(metrics, Mapping):
        return '<div class="metrics-empty">Metrics unavailable (not probed or outside --limit)</div>'
    w = metrics.get("width", 0)
    h = metrics.get("height", 0)
    ar = metrics.get("aspect_ratio", 0.0)
    has_audio = bool(metrics.get("has_audio_stream"))
    audio_str = "Audio Stream Detected" if has_audio else ("Muted (Clean)" if media_type == "video" else "Still Image (No Audio)")
    pal = metrics.get("palette") or {}
    luma = metrics.get("luma") or {}
    mean_dist = pal.get("mean_min_rgb_distance")
    p90_dist = pal.get("p90_min_rgb_distance")
    bucket = pal.get("nearest_bucket") or "—"
    mean_hex = _normalize_safe_hex(pal.get("mean_hex"))
    hex_chip = (
        f'<span class="mini-swatch" style="background:{mean_hex}" title="{mean_hex}" aria-hidden="true"></span>'
        f"<code>{mean_hex}</code>"
        if mean_hex
        else "<code>—</code>"
    )
    luma_mean = luma.get("luma_mean")
    frame_diff = luma.get("frame_diff_mean")
    motion_str = f"Δ {frame_diff}" if frame_diff is not None else "—"
    return (
        '<div class="metrics-grid">'
        f'<div><span class="m-k">Aspect / Res</span><span class="m-v">{escape_html_text(f"{w}×{h} ({ar})")}</span></div>'
        f'<div><span class="m-k">Audio Status</span><span class="m-v">{escape_html_text(audio_str)}</span></div>'
        f'<div><span class="m-k">Palette Dist</span><span class="m-v">{escape_html_text(f"{mean_dist} (p90: {p90_dist}) · {_format_palette_bucket_label(str(bucket))}")}</span></div>'
        f'<div><span class="m-k">Mean Frame / Luma</span><span class="m-v">{hex_chip} · L={escape_html_text(luma_mean)} · {escape_html_text(motion_str)}</span></div>'
        "</div>"
    )


def render_review_sheet_html(board_data: Mapping[str, Any]) -> str:
    """Render a self-contained, zero-dependency dark-theme HTML Visual-QC Review Board."""
    scan_s = board_data.get("scan_summary") or {}
    lin_s = board_data.get("lineage_summary") or {}
    checks = board_data.get("canon_checks") or {}
    hq_s = board_data.get("human_qc_summary") or {}
    reel_cards = board_data.get("reel_cards") or []
    asset_cards = board_data.get("asset_cards") or []
    palette_swatches = board_data.get("palette_swatches") or []
    palette_fallbacks = board_data.get("palette_fallbacks") or {}
    fallback_badges = list(board_data.get("fallback_badges") or [])
    filter_badges = board_data.get("filter_badges") or []

    # 1. Palette Swatches HTML (with strict hex validation + malformed-hex fallback badges)
    swatch_groups_html: list[str] = []
    rendered_invalid_swatches = 0
    for grp in palette_swatches:
        chips = []
        for sw in grp.get("swatches") or []:
            raw_hex_val = sw.get("hex")
            safe_hex = None if (raw_hex_val is None or isinstance(raw_hex_val, (bool, dict, list))) else _normalize_safe_hex(raw_hex_val)
            if not safe_hex:
                rendered_invalid_swatches += 1
                chips.append(
                    '<div class="swatch-chip swatch-chip-fallback">'
                    '<span class="swatch-box swatch-box-fallback" aria-hidden="true">!</span>'
                    f'<span class="sw-meta"><span class="badge badge-warn">INVALID_HEX_FALLBACK</span>'
                    f'<code>{escape_html_text(raw_hex_val)}</code></span>'
                    "</div>"
                )
                continue
            note = str(sw.get("note") or "")
            note_html = f'<span class="sw-note">{escape_html_text(note)}</span>' if note else ""
            chips.append(
                f'<div class="swatch-chip">'
                f'<span class="swatch-box" style="background:{safe_hex}" aria-hidden="true"></span>'
                f'<span class="sw-meta"><code>{safe_hex}</code>{note_html}</span>'
                f"</div>"
            )
        if not chips:
            chips.append('<span class="badge badge-warn">PALETTE_TOKEN_FALLBACK</span>')
        swatch_groups_html.append(
            '<div class="palette-group">'
            f'<div class="palette-group-title">{escape_html_text(grp.get("label") or grp.get("bucket"))}</div>'
            f'<div class="swatch-row">{"".join(chips)}</div>'
            "</div>"
        )

    invalid_hex_entries = list(palette_fallbacks.get("invalid_hex_entries") or [])
    has_palette_fallback = bool(
        palette_fallbacks.get("used_fallback_palette")
        or invalid_hex_entries
        or rendered_invalid_swatches > 0
        or not swatch_groups_html
    )
    palette_fallback_badge_html = (
        ' <span class="badge badge-warn">PALETTE_TOKEN_FALLBACK</span>'
        if has_palette_fallback
        else ""
    )
    palette_fallback_notice_html = ""
    if has_palette_fallback:
        preview_items = ", ".join(
            f"{escape_html_text(item.get('source'))}={escape_html_text(item.get('raw_value'))}"
            for item in invalid_hex_entries[:6]
        )
        suffix_extra = (
            f" (+{len(invalid_hex_entries) - 6} more)"
            if len(invalid_hex_entries) > 6
            else ""
        )
        detail = (
            f"Skipped {len(invalid_hex_entries)} malformed hex token(s): <code>{preview_items}{escape_html_text(suffix_extra)}</code>."
            if invalid_hex_entries
            else "Applied canonical fallback palette swatches."
        )
        if palette_fallbacks.get("used_fallback_palette"):
            detail = "Default Neural Wars fallback palette active. " + detail
        palette_fallback_notice_html = (
            '<div class="fallback-notice" role="status">'
            '<span class="badge badge-warn">PALETTE_TOKEN_FALLBACK</span> '
            f"<span>{detail}</span>"
            "</div>"
        )
    if not swatch_groups_html:
        swatch_groups_html.append(
            '<div class="empty-state"><span class="badge badge-warn">PALETTE_TOKEN_FALLBACK</span> No valid palette swatches provided.</div>'
        )

    # 2. Filter Chips HTML (WCAG toolbar with roving tabindex + aria-pressed)
    filter_chips_html: list[str] = []
    for idx, fb in enumerate(filter_badges):
        badge_name = str(fb["badge"])
        cnt = int(fb.get("count", 0))
        active_cls = " active" if idx == 0 else ""
        core_cls = " chip-core" if fb.get("core") else ""
        filter_chips_html.append(
            f'<button type="button" class="filter-chip{active_cls}{core_cls}" '
            f'data-filter-badge="{escape_html_text(badge_name)}" '
            f'tabindex="{"0" if idx == 0 else "-1"}" '
            f'aria-pressed="{"true" if idx == 0 else "false"}">'
            f'{escape_html_text(badge_name)} <span class="chip-count">{cnt}</span>'
            "</button>"
        )

    # 3. Verified Reel Recipes HTML (FC-R01..FC-R12)
    reel_cards_html: list[str] = []
    for rc in reel_cards:
        badges = list(rc.get("advisory_badges") or [])
        badge_attr = " ".join(str(b) for b in badges)
        char_pills = []
        for ch in rc.get("character_locks") or []:
            label = str(ch.get("display_name") or ch.get("id") or "")
            if ch.get("canon_relation") == "partner":
                label = f"{label} (partner)"
            lock_id = ch.get("lock_sheet_id")
            suffix = f" · {lock_id}" if lock_id else ""
            char_pills.append(f'<span class="lock-pill lock-char">{escape_html_text(label + suffix)}</span>')
        if not char_pills:
            char_pills.append('<span class="lock-pill lock-none">Environment / Ensemble</span>')

        loc_id = rc.get("location_id")
        loc_swatch_parts: list[str] = []
        loc_invalid_count = int(rc.get("location_palette_invalid_count") or 0)
        for raw_h in (rc.get("location_palette") or []):
            safe_h = None if (raw_h is None or isinstance(raw_h, (bool, dict, list))) else _normalize_safe_hex(raw_h)
            if safe_h is not None:
                loc_swatch_parts.append(
                    f'<span class="mini-swatch" style="background:{safe_h}" title="{safe_h}" aria-hidden="true"></span>'
                )
            else:
                loc_invalid_count += 1
        loc_swatches = "".join(loc_swatch_parts)
        loc_fallback_pill = (
            ' <span class="badge badge-warn">PALETTE_TOKEN_FALLBACK</span>'
            if loc_invalid_count > 0
            else ""
        )
        loc_html = (
            f'<span class="lock-pill lock-loc">{loc_swatches}{escape_html_text(loc_id)}</span>{loc_fallback_pill}'
            if loc_id
            else f'<span class="lock-pill lock-none">Unmapped Location</span>{loc_fallback_pill}'
        )

        score = rc.get("advisory_score")
        score_text = f"{score}" if score is not None else "—"
        recipe_title = str(rc.get("recipe_title") or rc.get("title") or "").strip()
        hook_line = _join_shot_notes(rc.get("hook_title"), rc.get("hook_subtitle"))
        shot_notes = str(rc.get("shot_notes") or "")
        search_blob = " ".join([
            str(rc.get("reel_id") or ""),
            recipe_title,
            str(rc.get("chapter_id") or ""),
            str(rc.get("scene_id") or ""),
            str(rc.get("scene_title") or ""),
            str(rc.get("shot_id") or ""),
            str(loc_id or ""),
            " ".join(str(c.get("display_name") or "") for c in (rc.get("character_locks") or [])),
            hook_line,
            str(rc.get("end_card_title") or ""),
            shot_notes,
            badge_attr,
        ]).lower()

        orphan_pill = (
            '<span class="badge badge-crit">ORPHAN_SHOT</span>'
            if rc.get("orphan")
            else '<span class="badge badge-ok">LINEAGE_OK</span>'
        )
        title_block = (
            f'<div class="recipe-title">{escape_html_text(recipe_title)}</div>'
            if recipe_title
            else ""
        )
        notes_block = (
            f'<div class="shot-notes"><span class="m-k">Shot Notes:</span> {escape_html_text(shot_notes)}</div>'
            if shot_notes
            else ""
        )
        hook_block = (
            f'<div class="hook-line">{escape_html_text(hook_line)}</div>'
            if hook_line
            else ""
        )

        reel_cards_html.append(
            f'<article class="card reel-card" data-badges="{escape_html_text(badge_attr)}" '
            f'data-search="{escape_html_text(search_blob)}">'
            '<div class="card-head">'
            '<div class="card-id-wrap">'
            f'<div class="card-id">{escape_html_text(rc.get("reel_id"))}</div>'
            f"{title_block}"
            f'<div class="lineage-crumb">'
            f'<span>{escape_html_text(rc.get("chapter_id"))}</span>'
            f' <span class="sep">→</span> '
            f'<span>{escape_html_text(rc.get("scene_id"))} ({escape_html_text(rc.get("scene_title"))})</span>'
            f' <span class="sep">→</span> '
            f'<code>{escape_html_text(rc.get("shot_id"))}</code>'
            "</div>"
            "</div>"
            f'<div class="score-pill {_score_css_class(score)}" title="Advisory Pre-QC Score (0-100)">'
            f'<span class="score-num">{escape_html_text(score_text)}</span>'
            '<span class="score-cap">ADV</span>'
            "</div>"
            "</div>"
            f"{hook_block}"
            '<div class="meta-pills">'
            f"{orphan_pill}"
            f'<span class="badge badge-muted">{escape_html_text(str(rc.get("media_type") or "").upper())}</span>'
            f'<span class="badge badge-muted">AUDIO:{escape_html_text(str(rc.get("audio_mode") or "").upper())}</span>'
            f'<code class="render-path">{escape_html_text(rc.get("target_render") or "MISSING")}</code>'
            "</div>"
            f'<div class="badge-row">{_render_badges_html(badges)}</div>'
            '<div class="locks-row">'
            f'<div class="locks-group"><span class="m-k">Characters:</span> {"".join(char_pills)}</div>'
            f'<div class="locks-group"><span class="m-k">Location Lock:</span> {loc_html}</div>'
            "</div>"
            f"{_render_metrics_html(rc.get('metrics'), media_type=str(rc.get('media_type') or ''))}"
            f"{notes_block}"
            f"{_render_human_qc_html(rc.get('human_qc'))}"
            "</article>"
        )

    # 4. Scanned Media Assets HTML
    asset_cards_html: list[str] = []
    for ac in asset_cards:
        badges = list(ac.get("advisory_badges") or [])
        badge_attr = " ".join(str(b) for b in badges)
        score = ac.get("advisory_score")
        shot_notes = str(ac.get("shot_notes") or "")
        recipe_tag = (
            f'<span class="lock-pill lock-recipe">{escape_html_text(ac.get("recipe_id"))}</span>'
            if ac.get("recipe_id")
            else '<span class="lock-pill lock-none">No Reel Mapped</span>'
        )
        loc_tag = (
            f'<span class="lock-pill lock-loc">{escape_html_text(ac.get("location_id"))}</span>'
            if ac.get("location_id")
            else ""
        )
        char_tags = "".join(
            f'<span class="lock-pill lock-char">{escape_html_text(c.get("display_name") or c.get("id"))}</span>'
            for c in (ac.get("character_locks") or [])
        )
        err_html = (
            f'<div class="err-line"><strong>Probe Error:</strong> {escape_html_text(ac.get("error"))}</div>'
            if ac.get("error")
            else ""
        )
        notes_html = (
            f'<div class="shot-notes"><span class="m-k">Shot Notes:</span> {escape_html_text(shot_notes)}</div>'
            if shot_notes
            else ""
        )
        search_blob = " ".join([
            str(ac.get("filename") or ""),
            str(ac.get("rel_path") or ""),
            str(ac.get("chapter_id") or ""),
            str(ac.get("scene_id") or ""),
            str(ac.get("scene_title") or ""),
            str(ac.get("shot_id") or ""),
            str(ac.get("recipe_id") or ""),
            str(ac.get("location_id") or ""),
            " ".join(str(c.get("display_name") or c.get("id") or "") for c in (ac.get("character_locks") or [])),
            shot_notes,
            str((ac.get("human_qc") or {}).get("notes") or ""),
            badge_attr,
        ]).lower()

        asset_cards_html.append(
            f'<article class="card asset-card" data-badges="{escape_html_text(badge_attr)}" '
            f'data-search="{escape_html_text(search_blob)}">'
            '<div class="card-head">'
            '<div class="card-id-wrap">'
            f'<div class="card-id">{escape_html_text(ac.get("filename"))}</div>'
            f'<div class="lineage-crumb">'
            f'<code>{escape_html_text(ac.get("rel_path"))}</code>'
            f' <span class="sep">·</span> '
            f'<span>{escape_html_text(ac.get("chapter_id"))} → {escape_html_text(ac.get("scene_id") or "—")} → {escape_html_text(ac.get("shot_id") or "—")}</span>'
            "</div>"
            "</div>"
            f'<div class="score-pill {_score_css_class(score)}">'
            f'<span class="score-num">{escape_html_text(score if score is not None else "—")}</span>'
            '<span class="score-cap">ADV</span>'
            "</div>"
            "</div>"
            '<div class="meta-pills">'
            f"{recipe_tag}{char_tags}{loc_tag}"
            "</div>"
            f'<div class="badge-row">{_render_badges_html(badges)}</div>'
            f"{_render_metrics_html(ac.get('metrics'), media_type=str(ac.get('media_type') or ''))}"
            f"{err_html}"
            f"{notes_html}"
            f"{_render_human_qc_html(ac.get('human_qc'))}"
            "</article>"
        )

    # 5. Canon checks strip
    def _chk_pill(label: str, ok: Any) -> str:
        if ok is True:
            return f'<span class="badge badge-ok">{escape_html_text(label)}: PASS</span>'
        if ok is False:
            return f'<span class="badge badge-crit">{escape_html_text(label)}: FAIL</span>'
        return f'<span class="badge badge-muted">{escape_html_text(label)}: N/A</span>'

    canon_strip_html = "".join([
        _chk_pill("Kora Vega = Partner", checks.get("kora_vega_partner")),
        _chk_pill("15 Chapters + Epilogue", checks.get("chapter_count_15_plus_epilogue")),
        _chk_pill("Zero Orphan Recipe Shots", checks.get("zero_orphan_recipe_shots")),
        _chk_pill("Zero Duplicate Recipe Shots", checks.get("zero_duplicate_recipe_shots")),
    ])

    violations = board_data.get("lineage_violations") or []
    violations_html = ""
    if violations:
        v_items = "".join(
            f'<li><strong>[{escape_html_text(v.get("code"))}]</strong> '
            f'<code>{escape_html_text(v.get("source"))}</code>: '
            f'{escape_html_text(v.get("message"))}</li>'
            for v in violations
        )
        violations_html = f'<div class="violations-box"><h3>Lineage Violations ({len(violations)})</h3><ul>{v_items}</ul></div>'

    limit_note = (
        f'Limit: first {board_data["limit"]} renders scanned'
        if board_data.get("limit") is not None
        else "Full render scan"
    )
    lineage_status = str(lin_s.get("status") or "UNAVAILABLE")
    lineage_kpi_cls = "kpi-ok" if lineage_status == "PASS" else "kpi-warn"
    safe_json_blob = escape_json_for_script(board_data)

    total_scanned_count = int(scan_s.get("total_scanned", 0))
    mean_score_display = (
        escape_html_text(scan_s.get("mean_advisory_score", 100.0))
        if total_scanned_count > 0
        else "—"
    )
    mean_score_sub = "Scale 0–100" if total_scanned_count > 0 else "No renders scanned"
    reels_empty_note = (
        f'<div class="empty-state"><span class="badge badge-warn">NO_REEL_RECIPES</span> '
        f'No reel recipes loaded ({escape_html_text(board_data.get("lineage_error") or "none")}).</div>'
        if not reel_cards_html
        else ""
    )
    assets_empty_note = (
        '<div class="empty-state"><span class="badge badge-warn">EMPTY_RENDERS</span> '
        "No media renders found under <code>FILM/renders/</code> (fallback empty state).</div>"
        if not asset_cards_html
        else ""
    )
    fallback_badges_strip = (
        "".join(
            f'<span class="badge {_badge_css_class(fb)}">{escape_html_text(fb)}</span>'
            for fb in fallback_badges
        )
        if fallback_badges
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>The Neural Wars — Visual-QC Review Board (Advisory Only)</title>
<style>
  :root {{
    --bg: #07080d;
    --bg-elev: #0e111b;
    --bg-card: #121624;
    --border: #252c42;
    --border-hi: #3d486b;
    --text: #eef2fa;
    --muted: #98a3bc;
    --steel: #708090;
    --copper: #B87333;
    --gold: #FFD700;
    --amber: #FFBF00;
    --indigo: #4B0082;
    --cyan: #0080FF;
    --ok: #22c55e;
    --warn: #f59e0b;
    --crit: #ef4444;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    background:
      radial-gradient(circle at 88% 0%, rgba(75,0,130,0.28), transparent 44%),
      radial-gradient(circle at 10% 10%, rgba(184,115,51,0.14), transparent 38%),
      var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
    line-height: 1.45;
  }}
  code {{
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 0.85em;
  }}
  .topbar {{
    position: sticky; top: 0; z-index: 30;
    background: rgba(7,8,13,0.94);
    backdrop-filter: blur(10px);
    border-bottom: 1px solid var(--border);
    padding: 0.95rem 1.4rem;
  }}
  .topbar-inner {{
    max-width: 1480px; margin: 0 auto;
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 0.9rem;
  }}
  .kicker-row {{
    display: flex; flex-wrap: wrap; gap: 0.45rem; align-items: center; margin-bottom: 0.3rem;
  }}
  .pill-ai {{
    font-size: 0.72rem; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase;
    padding: 0.18rem 0.55rem; border-radius: 999px;
    background: rgba(75,0,130,0.45); border: 1px solid #7c3aed; color: #e9d5ff;
  }}
  .pill-advisory {{
    font-size: 0.72rem; font-weight: 700; letter-spacing: 0.06em; text-transform: uppercase;
    padding: 0.18rem 0.6rem; border-radius: 999px;
    background: rgba(184,115,51,0.22); border: 1px solid var(--copper); color: var(--amber);
  }}
  h1 {{ margin: 0; font-size: 1.25rem; letter-spacing: 0.015em; }}
  .subtitle {{ margin: 0.2rem 0 0; font-size: 0.82rem; color: var(--muted); }}
  .header-meta {{ text-align: right; font-size: 0.78rem; color: var(--muted); }}
  .container {{ max-width: 1480px; margin: 0 auto; padding: 1.2rem 1.4rem 3rem; }}
  .kpi-strip {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(155px, 1fr));
    gap: 0.7rem; margin-bottom: 1.15rem;
  }}
  .kpi-card {{
    background: var(--bg-card); border: 1px solid var(--border); border-radius: 10px;
    padding: 0.75rem 0.9rem;
  }}
  .kpi-label {{ font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); }}
  .kpi-value {{ font-size: 1.38rem; font-weight: 700; margin-top: 0.18rem; }}
  .kpi-sub {{ font-size: 0.74rem; color: var(--muted); margin-top: 0.12rem; }}
  .kpi-ok .kpi-value {{ color: var(--ok); }}
  .kpi-warn .kpi-value {{ color: var(--warn); }}
  .kpi-crit .kpi-value {{ color: var(--crit); }}
  .kpi-accent .kpi-value {{ color: var(--amber); }}
  .panel {{
    background: var(--bg-elev); border: 1px solid var(--border); border-radius: 11px;
    padding: 0.95rem 1.1rem; margin-bottom: 1.15rem;
  }}
  .panel-title {{
    font-size: 0.82rem; text-transform: uppercase; letter-spacing: 0.1em; color: var(--amber);
    margin: 0 0 0.65rem; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 0.5rem;
  }}
  .palette-grid {{ display: flex; flex-wrap: wrap; gap: 0.9rem 1.25rem; }}
  .palette-group-title {{ font-size: 0.76rem; color: var(--muted); margin-bottom: 0.35rem; font-weight: 600; }}
  .swatch-row {{ display: flex; flex-wrap: wrap; gap: 0.4rem; }}
  .swatch-chip {{
    display: inline-flex; align-items: center; gap: 0.42rem;
    background: var(--bg-card); border: 1px solid var(--border); border-radius: 7px;
    padding: 0.25rem 0.5rem; font-size: 0.76rem;
  }}
  .swatch-box {{
    width: 16px; height: 16px; border-radius: 4px; border: 1px solid rgba(255,255,255,0.22); flex-shrink: 0;
  }}
  .swatch-box-fallback {{
    display: inline-flex; align-items: center; justify-content: center;
    background: rgba(245,158,11,0.2); border-color: rgba(245,158,11,0.6); color: #fde68a;
    font-size: 0.7rem; font-weight: 800;
  }}
  .fallback-notice {{
    margin-top: 0.65rem; display: flex; flex-wrap: wrap; align-items: center; gap: 0.45rem;
    background: rgba(245,158,11,0.1); border: 1px solid rgba(245,158,11,0.42);
    border-radius: 8px; padding: 0.45rem 0.65rem; font-size: 0.76rem; color: #fde68a;
  }}
  .recipe-title {{ font-size: 0.84rem; font-weight: 600; color: var(--amber); margin-top: 0.12rem; word-break: break-word; }}
  .sr-only {{
    position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
    overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0;
  }}
  .sw-meta {{ display: inline-flex; align-items: center; gap: 0.35rem; }}
  .sw-note {{ font-size: 0.7rem; color: var(--muted); }}
  .canon-strip {{ display: flex; flex-wrap: wrap; gap: 0.45rem; }}
  .filter-bar {{
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 0.75rem;
  }}
  .chip-bar {{ display: flex; flex-wrap: wrap; gap: 0.42rem; }}
  .filter-chip {{
    background: var(--bg-card); border: 1px solid var(--border-hi); color: var(--text);
    padding: 0.36rem 0.7rem; border-radius: 999px; font-size: 0.78rem; font-weight: 600;
    cursor: pointer; transition: border-color 0.15s, background 0.15s;
  }}
  .filter-chip:hover {{ border-color: var(--cyan); background: #192038; }}
  .filter-chip.active {{
    background: linear-gradient(135deg, var(--indigo), #0055b8);
    border-color: var(--cyan); color: #fff;
  }}
  .filter-chip:focus-visible,
  .search-input:focus-visible,
  button:focus-visible,
  a:focus-visible,
  [tabindex]:focus-visible {{
    outline: 2px solid var(--gold);
    outline-offset: 2px;
    box-shadow: 0 0 0 4px rgba(0, 128, 255, 0.35);
  }}
  .chip-count {{
    display: inline-block; margin-left: 0.25rem; padding: 0.04rem 0.36rem;
    border-radius: 999px; background: rgba(0,0,0,0.35); font-size: 0.72rem;
  }}
  .search-wrap {{ display: flex; align-items: center; gap: 0.5rem; flex: 1 1 240px; max-width: 380px; }}
  .search-input {{
    width: 100%; background: var(--bg-card); border: 1px solid var(--border-hi);
    color: var(--text); padding: 0.42rem 0.7rem; border-radius: 8px; font-size: 0.84rem;
  }}
  .search-input:focus {{ border-color: var(--cyan); }}
  .section-head {{
    display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 0.6rem;
    margin: 1.45rem 0 0.75rem;
  }}
  .section-head h2 {{ margin: 0; font-size: 1.05rem; letter-spacing: 0.02em; }}
  .section-count {{ font-size: 0.8rem; color: var(--muted); }}
  .card-grid {{
    display: grid; grid-template-columns: repeat(auto-fill, minmax(410px, 1fr)); gap: 0.85rem;
  }}
  .card {{
    background: var(--bg-card); border: 1px solid var(--border); border-radius: 11px;
    padding: 0.9rem 1rem; display: flex; flex-direction: column; gap: 0.55rem;
  }}
  .card[hidden] {{ display: none !important; }}
  .card-head {{ display: flex; align-items: flex-start; justify-content: space-between; gap: 0.7rem; }}
  .card-id {{ font-weight: 700; font-size: 0.96rem; word-break: break-word; }}
  .lineage-crumb {{ font-size: 0.78rem; color: var(--muted); margin-top: 0.15rem; }}
  .sep {{ color: var(--copper); font-weight: 700; }}
  .score-pill {{
    min-width: 54px; text-align: center; border-radius: 8px; padding: 0.25rem 0.45rem;
    border: 1px solid var(--border-hi); flex-shrink: 0;
  }}
  .score-num {{ display: block; font-size: 1.05rem; font-weight: 800; line-height: 1.1; }}
  .score-cap {{ display: block; font-size: 0.62rem; letter-spacing: 0.1em; opacity: 0.8; }}
  .score-good {{ background: rgba(34,197,94,0.14); border-color: rgba(34,197,94,0.5); color: #86efac; }}
  .score-warn {{ background: rgba(245,158,11,0.15); border-color: rgba(245,158,11,0.55); color: #fcd34d; }}
  .score-crit {{ background: rgba(239,68,68,0.16); border-color: rgba(239,68,68,0.55); color: #fca5a5; }}
  .score-pending {{ background: rgba(112,128,144,0.18); border-color: var(--steel); color: #cbd5e1; }}
  .hook-line {{ font-size: 0.82rem; color: #dbe4ff; font-style: italic; }}
  .meta-pills, .badge-row, .locks-row {{ display: flex; flex-wrap: wrap; gap: 0.35rem; align-items: center; }}
  .locks-row {{ flex-direction: column; align-items: flex-start; gap: 0.3rem; }}
  .locks-group {{ display: flex; flex-wrap: wrap; gap: 0.3rem; align-items: center; font-size: 0.76rem; }}
  .badge {{
    display: inline-block; font-size: 0.7rem; font-weight: 700; letter-spacing: 0.04em;
    padding: 0.16rem 0.48rem; border-radius: 5px; border: 1px solid transparent;
  }}
  .badge-ok {{ background: rgba(34,197,94,0.14); border-color: rgba(34,197,94,0.42); color: #86efac; }}
  .badge-warn {{ background: rgba(245,158,11,0.16); border-color: rgba(245,158,11,0.5); color: #fde68a; }}
  .badge-crit {{ background: rgba(239,68,68,0.18); border-color: rgba(239,68,68,0.55); color: #fecaca; }}
  .badge-muted {{ background: rgba(112,128,144,0.16); border-color: rgba(112,128,144,0.4); color: #cbd5e1; }}
  .lock-pill {{
    display: inline-flex; align-items: center; gap: 0.28rem;
    font-size: 0.72rem; padding: 0.14rem 0.45rem; border-radius: 5px; border: 1px solid var(--border-hi);
  }}
  .lock-char {{ background: rgba(75,0,130,0.25); border-color: rgba(139,92,246,0.45); color: #ddd6fe; }}
  .lock-loc {{ background: rgba(184,115,51,0.18); border-color: rgba(184,115,51,0.55); color: #fed7aa; }}
  .lock-recipe {{ background: rgba(0,128,255,0.16); border-color: rgba(0,128,255,0.5); color: #bae6fd; }}
  .lock-none {{ background: rgba(100,116,139,0.14); color: var(--muted); }}
  .render-path {{ color: var(--muted); font-size: 0.74rem; word-break: break-all; }}
  .metrics-grid {{
    display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0.4rem 0.75rem;
    background: rgba(7,8,13,0.55); border: 1px solid var(--border); border-radius: 8px;
    padding: 0.55rem 0.65rem; font-size: 0.76rem;
  }}
  .m-k {{ display: block; font-size: 0.68rem; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); }}
  .m-v {{ display: inline-flex; align-items: center; gap: 0.3rem; flex-wrap: wrap; color: var(--text); }}
  .metrics-empty {{ font-size: 0.76rem; color: var(--muted); font-style: italic; padding: 0.35rem 0; }}
  .mini-swatch {{
    display: inline-block; width: 11px; height: 11px; border-radius: 3px;
    border: 1px solid rgba(255,255,255,0.28); vertical-align: middle;
  }}
  .shot-notes {{
    font-size: 0.78rem; color: #d5dcef; background: rgba(15,17,26,0.75);
    border-left: 2px solid var(--copper); padding: 0.38rem 0.6rem; border-radius: 0 6px 6px 0;
    word-break: break-word;
  }}
  .err-line {{ font-size: 0.78rem; color: #fca5a5; }}
  .human-qc {{
    border-top: 1px dashed var(--border-hi); padding-top: 0.45rem; font-size: 0.76rem;
  }}
  .hq-row {{ display: flex; flex-wrap: wrap; align-items: center; gap: 0.4rem; }}
  .hq-label {{ color: var(--muted); font-weight: 600; }}
  .hq-meta {{ color: var(--muted); font-size: 0.72rem; }}
  .hq-notes {{ margin-top: 0.25rem; color: #e2e8f0; word-break: break-word; }}
  .verdict-pill {{
    font-size: 0.7rem; font-weight: 700; padding: 0.12rem 0.46rem; border-radius: 5px;
  }}
  .verdict-pass {{ background: rgba(34,197,94,0.22); color: #86efac; border: 1px solid rgba(34,197,94,0.5); }}
  .verdict-notes {{ background: rgba(245,158,11,0.22); color: #fde68a; border: 1px solid rgba(245,158,11,0.5); }}
  .verdict-fail {{ background: rgba(239,68,68,0.22); color: #fecaca; border: 1px solid rgba(239,68,68,0.5); }}
  .verdict-unrev {{ background: rgba(100,116,139,0.2); color: #cbd5e1; border: 1px solid rgba(100,116,139,0.45); }}
  .keeper-pill {{
    font-size: 0.7rem; font-weight: 700; padding: 0.1rem 0.42rem; border-radius: 5px;
    background: rgba(255,215,0,0.16); border: 1px solid var(--gold); color: var(--gold);
  }}
  .violations-box {{
    margin-top: 0.75rem; background: rgba(239,68,68,0.12); border: 1px solid rgba(239,68,68,0.45);
    border-radius: 8px; padding: 0.65rem 0.85rem; font-size: 0.8rem;
  }}
  .violations-box h3 {{ margin: 0 0 0.4rem; font-size: 0.84rem; color: #fecaca; }}
  .violations-box ul {{ margin: 0; padding-left: 1.2rem; }}
  .empty-state {{
    background: var(--bg-card); border: 1px dashed var(--border-hi); border-radius: 10px;
    padding: 1.2rem; color: var(--muted); text-align: center; font-size: 0.86rem;
  }}
  footer {{
    margin-top: 2rem; border-top: 1px solid var(--border); padding-top: 0.9rem;
    font-size: 0.76rem; color: var(--muted);
    display: flex; flex-wrap: wrap; justify-content: space-between; gap: 0.5rem;
  }}
  @media (max-width: 680px) {{
    .card-grid {{ grid-template-columns: 1fr; }}
    .metrics-grid {{ grid-template-columns: 1fr; }}
    .header-meta {{ text-align: left; }}
  }}
</style>
</head>
<body>
<header class="topbar">
  <div class="topbar-inner">
    <div>
      <div class="kicker-row">
        <span class="pill-ai">Made with AI</span>
        <span class="pill-advisory">Advisory Only — Human QC Verdict Preserved</span>
      </div>
      <h1>The Neural Wars — Visual-QC Review Board</h1>
      <p class="subtitle">Book 1: Fractured Code ({escape_html_text(board_data.get("canon_version"))}) · Director Neural &amp; Nico · Zero-Generation Deterministic Pre-QC</p>
    </div>
    <div class="header-meta">
      <div><code>{escape_html_text(board_data.get("film_dir"))}</code></div>
      <div>{escape_html_text(limit_note)} · Generated {escape_html_text(board_data.get("generated_at"))}</div>
    </div>
  </div>
</header>

<main class="container">
  <section class="kpi-strip" aria-label="Summary KPIs">
    <div class="kpi-card">
      <div class="kpi-label">Assets Scanned</div>
      <div class="kpi-value">{int(scan_s.get("total_scanned", 0))}</div>
      <div class="kpi-sub">{escape_html_text(limit_note)}</div>
    </div>
    <div class="kpi-card kpi-ok">
      <div class="kpi-label">Clean (OK)</div>
      <div class="kpi-value">{int(scan_s.get("ok", 0))}</div>
      <div class="kpi-sub">Zero drift warnings</div>
    </div>
    <div class="kpi-card kpi-warn">
      <div class="kpi-label">Advisory Warnings</div>
      <div class="kpi-value">{int(scan_s.get("advisory_warnings", 0))}</div>
      <div class="kpi-sub">Non-blocking flags</div>
    </div>
    <div class="kpi-card kpi-crit">
      <div class="kpi-label">Missing / Errors</div>
      <div class="kpi-value">{int(scan_s.get("missing", 0)) + int(scan_s.get("errors", 0))}</div>
      <div class="kpi-sub">{int(scan_s.get("missing", 0))} missing · {int(scan_s.get("errors", 0))} probe errors</div>
    </div>
    <div class="kpi-card kpi-accent">
      <div class="kpi-label">Mean Advisory Score</div>
      <div class="kpi-value">{mean_score_display}</div>
      <div class="kpi-sub">{escape_html_text(mean_score_sub)}</div>
    </div>
    <div class="kpi-card {lineage_kpi_cls}">
      <div class="kpi-label">Verified Reel Recipes</div>
      <div class="kpi-value">{len(reel_cards)}</div>
      <div class="kpi-sub">Lineage: {escape_html_text(lineage_status)} · {int(lin_s.get("orphan_recipe_shots", 0))} orphans</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">Human Verdicts</div>
      <div class="kpi-value">{int(hq_s.get("preserved_verdicts_count", 0))}</div>
      <div class="kpi-sub">100% Read-Only Preserved</div>
    </div>
  </section>

  <section class="panel" aria-label="WORLD_TOKENS Palette Swatches">
    <div class="panel-title">
      <span>WORLD_TOKENS.json Hex Palette Swatches{palette_fallback_badge_html}</span>
      <code>{escape_html_text(board_data.get("world_tokens"))}</code>
    </div>
    <div class="palette-grid">{"".join(swatch_groups_html)}</div>
    {palette_fallback_notice_html}
  </section>

  <section class="panel" aria-label="Canon v7.1 Lineage Integrity">
    <div class="panel-title">
      <span>Canon v7.1 Lineage &amp; Lock Integrity</span>
      <span>{int(lin_s.get("shots_rendered", 0))}/{int(lin_s.get("shots_total", 0))} shots rendered · {int(lin_s.get("scenes_total", 0))} scenes</span>
    </div>
    <div class="canon-strip">{canon_strip_html}{fallback_badges_strip}</div>
    {violations_html}
  </section>

  <section class="panel" aria-label="Badge Filters">
    <div class="panel-title"><span>Filter by Advisory Badge</span><span id="filter-status" role="status" aria-live="polite" aria-atomic="true">Showing all items</span></div>
    <div class="filter-bar">
      <div class="chip-bar" id="badge-chip-bar" role="toolbar" aria-label="Filter by advisory badge">{"".join(filter_chips_html)}</div>
      <div class="search-wrap">
        <label for="board-search" class="sr-only">Search review board</label>
        <input id="board-search" class="search-input" type="search" placeholder="Filter by reel, shot, scene, character, note..." aria-label="Search review board" />
      </div>
    </div>
  </section>

  <section aria-label="Verified Reel Recipes Board">
    <div class="section-head">
      <h2>Verified Reel Recipes (FC-R01..FC-R12) — Lineage &amp; Pre-QC Badges</h2>
      <span class="section-count" id="reels-visible-count" aria-live="polite" aria-atomic="true">{len(reel_cards)} / {len(reel_cards)} shown</span>
    </div>
    {reels_empty_note}
    <div class="card-grid" id="reels-grid">{"".join(reel_cards_html)}</div>
  </section>

  <section aria-label="Scanned Media Assets Board">
    <div class="section-head">
      <h2>Scanned Media Renders — Deterministic Visual-Drift Pre-QC</h2>
      <span class="section-count" id="assets-visible-count" aria-live="polite" aria-atomic="true">{len(asset_cards)} / {len(asset_cards)} shown</span>
    </div>
    {assets_empty_note}
    <div class="card-grid" id="assets-grid">{"".join(asset_cards_html)}</div>
  </section>

  <footer>
    <span>Made with AI · Advisory Only — Human QC Verdict Preserved · Tool: {escape_html_text(TOOL_NAME)} v{escape_html_text(TOOL_VERSION)}</span>
    <span>Zero external assets · Pure local deterministic Pre-QC</span>
  </footer>
</main>

<script id="preqc-review-data" type="application/json">{safe_json_blob}</script>
<script>
(function () {{
  "use strict";
  var activeBadge = "ALL";
  var chipBar = document.getElementById("badge-chip-bar");
  var searchInput = document.getElementById("board-search");
  var statusEl = document.getElementById("filter-status");
  var reelsCountEl = document.getElementById("reels-visible-count");
  var assetsCountEl = document.getElementById("assets-visible-count");
  var reelCards = Array.prototype.slice.call(document.querySelectorAll("#reels-grid .card"));
  var assetCards = Array.prototype.slice.call(document.querySelectorAll("#assets-grid .card"));

  function cardMatches(card, badge, query) {{
    if (badge !== "ALL") {{
      var badges = (card.getAttribute("data-badges") || "").split(/\\s+/);
      if (badges.indexOf(badge) === -1) return false;
    }}
    if (query) {{
      var hay = card.getAttribute("data-search") || "";
      if (hay.indexOf(query) === -1) return false;
    }}
    return true;
  }}

  function applyFilters() {{
    var query = (searchInput ? searchInput.value : "").trim().toLowerCase();
    var rShown = 0;
    reelCards.forEach(function (c) {{
      var ok = cardMatches(c, activeBadge, query);
      c.hidden = !ok;
      if (ok) rShown += 1;
    }});
    var aShown = 0;
    assetCards.forEach(function (c) {{
      var ok = cardMatches(c, activeBadge, query);
      c.hidden = !ok;
      if (ok) aShown += 1;
    }});
    if (reelsCountEl) reelsCountEl.textContent = rShown + " / " + reelCards.length + " shown";
    if (assetsCountEl) assetsCountEl.textContent = aShown + " / " + assetCards.length + " shown";
    if (statusEl) {{
      var label = activeBadge === "ALL" ? "ALL badges" : activeBadge;
      if (query) label += ' · query "' + query + '"';
      statusEl.textContent = "Filter: " + label + " (" + rShown + " reels, " + aShown + " assets)";
    }}
  }}

  if (chipBar) {{
    var chips = Array.prototype.slice.call(chipBar.querySelectorAll(".filter-chip"));
    function setRovingFocus(targetBtn) {{
      chips.forEach(function (c) {{
        c.setAttribute("tabindex", c === targetBtn ? "0" : "-1");
      }});
      if (targetBtn && targetBtn.focus) targetBtn.focus();
    }}
    function activateChip(btn) {{
      activeBadge = btn.getAttribute("data-filter-badge") || "ALL";
      chips.forEach(function (c) {{
        var isAct = c === btn;
        c.classList.toggle("active", isAct);
        c.setAttribute("aria-pressed", isAct ? "true" : "false");
        c.setAttribute("tabindex", isAct ? "0" : "-1");
      }});
      applyFilters();
    }}
    chipBar.addEventListener("click", function (ev) {{
      var btn = ev.target.closest ? ev.target.closest(".filter-chip") : null;
      if (!btn) return;
      activateChip(btn);
    }});
    chipBar.addEventListener("keydown", function (ev) {{
      var btn = ev.target.closest ? ev.target.closest(".filter-chip") : null;
      if (!btn || !chips.length) return;
      var idx = chips.indexOf(btn);
      if (idx === -1) return;
      var nextIdx = -1;
      if (ev.key === "ArrowRight") {{
        nextIdx = (idx + 1) % chips.length;
      }} else if (ev.key === "ArrowLeft") {{
        nextIdx = (idx - 1 + chips.length) % chips.length;
      }} else if (ev.key === "Home") {{
        nextIdx = 0;
      }} else if (ev.key === "End") {{
        nextIdx = chips.length - 1;
      }} else {{
        return;
      }}
      ev.preventDefault();
      setRovingFocus(chips[nextIdx]);
    }});
  }}
  if (searchInput) {{
    searchInput.addEventListener("input", applyFilters);
  }}
}})();
</script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# Director Neural / Obra Deterministic Shot-Card Pack (director-pack subcommand)
# ---------------------------------------------------------------------------

ALLOWED_ZERO_AI_VOICE_MODES: frozenset[str] = frozenset({
    "muted",
    "bed",
    "nico_voice",
    "captions_only",
})
WORLD_TOKENS_REQUIRED_KEYS: tuple[str, ...] = (
    "palette",
    "characters",
    "locations",
    "aspect",
)
_FORBIDDEN_AI_VOICE_RE = re.compile(
    r"(?:^|[^a-z0-9])("
    r"ai[\s_-]*voices?"
    r"|tts"
    r"|text[\s_-]*to[\s_-]*speech"
    r"|synth(?:etic|esized)?[\s_-]*voices?"
    r"|neural[\s_-]*voices?"
    r"|voices?[\s_-]*clon(?:e|ed|ing)"
    r"|clon(?:e|ed)[\s_-]*voices?"
    r"|speech[\s_-]*synthesis"
    r"|elevenlabs"
    r"|playht"
    r"|murf"
    r"|coqui"
    r"|bark[\s_-]*tts"
    r"|openai[\s_-]*tts"
    r")(?=$|[^a-z0-9])",
    re.IGNORECASE,
)
DIRECTOR_PACK_CRITICAL_BADGES: frozenset[str] = frozenset({
    "MISSING_MEDIA",
    "MISSING_SHOT",
    "PROBE_ERROR",
    "BLACK_FRAME",
    "FROZEN_FRAME",
    "ASPECT_DRIFT",
    "PALETTE_DRIFT",
})
_MD_CONTROL_STRIP_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u2028\u2029\u202a-\u202e\u2066-\u2069]"
)
_MD_ESCAPE_CHARS_RE = re.compile(r"([\\|`*\[\]()#_~!])")
_SAFE_MD_CODE_RE = re.compile(r"^[A-Za-z0-9._/:@#+-]+$")


def _is_truthy_forbidden_flag(value: Any) -> bool:
    """Return True if a forbidden-voice flag (ai_voice/tts/tts_voice) is enabled or ambiguous."""
    if value is None or value is False:
        return False
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value != 0
    if isinstance(value, str):
        norm = normalize_canon_text(value).strip().lower()
        return norm not in ("", "false", "no", "none", "off", "0")
    return True


def _renders_dir_is_empty(film_dir: Path) -> bool:
    """Return True if FILM/renders/ is absent or contains zero non-symlink media renders."""
    renders_dir = film_dir / "renders"
    if renders_dir.is_symlink():
        raise ValueError(f"Refusing symlink for renders directory: {renders_dir}")
    if not renders_dir.is_dir():
        return True
    for root, dirs, files in os.walk(renders_dir):
        dirs[:] = sorted(
            d
            for d in dirs
            if not d.startswith(BACKUP_DIR_PREFIXES) and not (Path(root) / d).is_symlink()
        )
        for fname in sorted(files):
            fpath = Path(root) / fname
            if fpath.is_symlink():
                continue
            if fpath.suffix.lower() in MEDIA_EXTENSIONS and fpath.is_file():
                return False
    return True


def escape_markdown_text(value: Any) -> str:
    """Escape untrusted text for safe inline/table Markdown output.

    Neutralizes raw HTML tags (`&`, `<`, `>`), Markdown links/images/checkboxes/
    headings/table-cell breakouts/code fences (`\\`, `|`, `` ` ``, `*`, `[`, `]`,
    `(`, `)`, `#`, `_`, `~`, `!`), newlines, and Unicode BiDi/line-separator
    control characters so untrusted shot notes cannot inject Markdown or HTML.
    """
    if value is None:
        return ""
    text = str(value)
    text = _MD_CONTROL_STRIP_RE.sub(" ", text)
    text = text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ").replace("\t", " ")
    text = re.sub(r" {2,}", " ", text).strip()
    # Escape HTML first so raw tags (<script>, <img>, etc.) cannot render
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    # Escape Markdown structural/formatting punctuation
    text = _MD_ESCAPE_CHARS_RE.sub(r"\\\1", text)
    return text


def _format_markdown_code(value: Any) -> str:
    """Render an identifier/path as inline Markdown code when safe, else escaped text."""
    raw = "" if value is None else str(value).strip()
    if not raw:
        return "—"
    if _SAFE_MD_CODE_RE.match(raw):
        return f"`{raw}`"
    return escape_markdown_text(raw)


def compute_director_pack_sha256(pack_data: Mapping[str, Any]) -> str:
    """Compute canonical deterministic SHA-256 digest over a director-pack payload.

    Excludes the top-level `pack_sha256` field itself so the digest can be stored
    inside the pack JSON and independently recomputed/verified.
    """
    canonical_body = {k: v for k, v in pack_data.items() if k != "pack_sha256"}
    encoded = json.dumps(
        canonical_body,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _check_recipe_made_with_ai(
    raw_recipe: Mapping[str, Any],
    plan_ai_disclosure: str,
) -> tuple[bool, str]:
    """Fail-closed 'Made with AI' craft gate for a single reel recipe.

    Every recipe MUST explicitly set boolean `ai_disclosure_badge: true`. Plan-level
    `ai_disclosure` text never excuses a missing or false per-recipe badge, and if
    plan-level `ai_disclosure` is present it must also acknowledge 'Made with AI'.
    """
    if "ai_disclosure_badge" not in raw_recipe:
        return False, "missing required ai_disclosure_badge (fail-closed)"
    badge_flag = raw_recipe.get("ai_disclosure_badge")
    if badge_flag is not True:
        return False, f"ai_disclosure_badge must be boolean true (got {badge_flag!r})"
    norm_plan = normalize_canon_text(str(plan_ai_disclosure or "")).strip().lower()
    if norm_plan and "made with ai" not in norm_plan:
        return False, "plan-level ai_disclosure omits 'Made with AI'"
    return True, "ai_disclosure_badge=true"


def _check_recipe_zero_ai_voice(
    raw_recipe: Mapping[str, Any],
    audio_mode: Any,
) -> tuple[bool, str]:
    """Fail-closed 'Zero AI Voice' craft gate (muted, instrumental bed, or Nico voice only).

    Blocks missing/empty/non-string `audio_mode`, any `audio_mode` or voice field
    mentioning AI voice/TTS/synthetic voice/cloning, and any truthy `ai_voice`/`tts` flag.
    """
    for flag_key in ("ai_voice", "tts", "tts_voice", "tts_engine"):
        if _is_truthy_forbidden_flag(raw_recipe.get(flag_key)):
            return False, f"recipe declares forbidden AI/TTS voice field ({flag_key}={raw_recipe.get(flag_key)!r})"

    for voice_field in ("voice_source", "voice_mode", "narration_voice", "voice"):
        raw_v = raw_recipe.get(voice_field)
        if raw_v is not None:
            norm_v = normalize_canon_text(str(raw_v)).strip()
            if norm_v and _FORBIDDEN_AI_VOICE_RE.search(norm_v):
                return False, f"forbidden AI/TTS voice in {voice_field} ({norm_v})"

    if audio_mode is None or not isinstance(audio_mode, str):
        return False, f"missing or invalid audio_mode ({audio_mode!r}; fail-closed)"
    norm_mode = normalize_canon_text(audio_mode).strip().lower()
    if not norm_mode:
        return False, "empty audio_mode (fail-closed)"
    if _FORBIDDEN_AI_VOICE_RE.search(norm_mode):
        return False, f"forbidden AI/TTS voice mode ({norm_mode})"
    if norm_mode not in ALLOWED_ZERO_AI_VOICE_MODES:
        return False, f"audio_mode={norm_mode!r} not in allowed Zero-AI-Voice modes"
    return True, f"audio_mode={norm_mode} (zero AI voice)"


def build_director_pack_data(
    film_dir: Path,
    *,
    world_tokens_path: Path | None = None,
    recipes_path: Path | None = None,
    book_dir: Path | None = None,
    qc_manifest: Mapping[str, Any] | None = None,
    limit: int | None = None,
    sample_frames: int = DEFAULT_SAMPLE_FRAMES,
    palette_drift_threshold: float = DEFAULT_PALETTE_DRIFT_THRESHOLD,
    subprocess_timeout_s: float = DEFAULT_SUBPROCESS_TIMEOUT_S,
) -> dict[str, Any]:
    """Build deterministic Director Neural & Obra shot-card pack with SHA-256 digest.

    GUARANTEES:
      - Zero image/video generation; pure local stdlib + numpy/ffprobe analysis.
      - Advisory-only Pre-QC; NEVER mutates or overwrites human/Director Neural verdicts.
      - Byte-for-byte deterministic payload and SHA-256 digest across repeated runs.
    """
    _validate_dir_nofollow(film_dir, "--film-dir")
    if limit is not None and limit < 0:
        raise ValueError(f"--limit must be >= 0 (got {limit})")
    bounded_timeout = _bounded_timeout(subprocess_timeout_s)

    wt_path = _resolve_world_tokens_path(film_dir, world_tokens_path)
    world_tokens = load_world_tokens(wt_path)
    palette_model = build_palette_model(world_tokens)

    rec_path = recipes_path or (film_dir / DEFAULT_RECIPES_RELPATH)
    rec_raw = _read_text_nofollow(rec_path, "--recipes")
    try:
        recipes_doc = json.loads(rec_raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid reel recipes JSON ({rec_path}): {exc}") from exc
    if not isinstance(recipes_doc, dict) or not isinstance(recipes_doc.get("recipes"), list):
        raise ValueError(f"Reel recipes JSON must contain a 'recipes' list: {rec_path}")

    qc_snapshot_before = (
        copy.deepcopy(dict(qc_manifest)) if isinstance(qc_manifest, Mapping) else None
    )
    qc_by_id, qc_by_rel, qc_by_name = _index_human_qc(qc_manifest)

    lineage_graph = build_lineage_graph(
        film_dir,
        world_tokens_path=wt_path,
        recipes_path=rec_path,
        book_dir=book_dir,
    )
    nodes = lineage_graph["nodes"]
    chapters_by_id = {str(ch["id"]): ch for ch in nodes.get("chapters", []) or []}
    scenes_by_id = {str(sc["id"]).upper(): sc for sc in nodes.get("scenes", []) or []}
    shots_by_id = {str(sh["id"]).upper(): sh for sh in nodes.get("shots", []) or []}
    chars_by_id = {str(c["id"]): c for c in nodes.get("characters", []) or []}
    locs_by_id = {str(l["id"]): l for l in nodes.get("locations", []) or []}
    chars_raw = _safe_mapping(world_tokens.get("characters"))
    locs_raw = _safe_mapping(world_tokens.get("locations"))
    aspect_raw = _safe_mapping(world_tokens.get("aspect"))
    global_negatives_raw = _safe_seq(world_tokens.get("global_negatives"))

    missing_world_tokens_keys = [
        k
        for k in WORLD_TOKENS_REQUIRED_KEYS
        if not isinstance(world_tokens.get(k), Mapping) or not world_tokens.get(k)
    ]

    invalid_hex_entries: list[dict[str, str]] = [
        {"source": f"palette.{b}", "raw_value": v}
        for b, v in palette_model.invalid_hex_entries
    ]
    for lid, lmeta in locs_raw.items():
        if not isinstance(lmeta, Mapping):
            continue
        raw_loc_hexes = lmeta.get("palette_hex")
        if isinstance(raw_loc_hexes, Sequence) and not isinstance(raw_loc_hexes, (str, bytes)):
            for raw_h in raw_loc_hexes:
                if raw_h is None or isinstance(raw_h, (bool, dict, list)) or _normalize_safe_hex(raw_h) is None:
                    invalid_hex_entries.append({
                        "source": f"locations.{lid}",
                        "raw_value": str(raw_h),
                    })
        elif raw_loc_hexes is not None:
            invalid_hex_entries.append({
                "source": f"locations.{lid}",
                "raw_value": str(raw_loc_hexes),
            })
    for cid, cmeta in chars_raw.items():
        if not isinstance(cmeta, Mapping):
            continue
        raw_char_hexes = cmeta.get("hex_accents")
        if isinstance(raw_char_hexes, Sequence) and not isinstance(raw_char_hexes, (str, bytes)):
            for raw_h in raw_char_hexes:
                if raw_h is None or isinstance(raw_h, (bool, dict, list)) or _normalize_safe_hex(raw_h) is None:
                    invalid_hex_entries.append({
                        "source": f"characters.{cid}",
                        "raw_value": str(raw_h),
                    })
        elif raw_char_hexes is not None:
            invalid_hex_entries.append({
                "source": f"characters.{cid}",
                "raw_value": str(raw_char_hexes),
            })

    empty_renders = _renders_dir_is_empty(film_dir)

    raw_dict_recipes = [r for r in recipes_doc.get("recipes", []) if isinstance(r, dict)]
    raw_recipes_by_id = {
        str(r.get("reel_id") or f"REEL_{i:02d}"): r
        for i, r in enumerate(raw_dict_recipes)
    }
    plan_ai_disclosure = str(recipes_doc.get("ai_disclosure") or "").strip()

    # Compile locked WORLD_TOKENS.json palette swatches
    palette_swatches: list[dict[str, Any]] = []
    for bname in palette_model.bucket_names:
        swatches = []
        for hex_val in palette_model.bucket_hexes[bname]:
            safe_hex = _normalize_safe_hex(hex_val)
            if safe_hex is not None:
                swatches.append({
                    "hex": safe_hex,
                    "note": _HEX_SWATCH_NOTES.get(safe_hex, ""),
                })
        palette_swatches.append({
            "bucket": bname,
            "label": _format_palette_bucket_label(bname),
            "swatches": swatches,
            "fallback": palette_model.used_fallback_palette,
        })

    # Build deterministic shot cards across all verified reel recipes (FC-R01..FC-R12)
    shot_cards: list[dict[str, Any]] = []
    badge_counts: Counter[str] = Counter()
    audio_mode_counts: Counter[str] = Counter()
    scanned_count = 0
    unscanned_by_limit = 0
    ok_count = 0
    advisory_warning_count = 0
    critical_drift_count = 0
    audio_strip_recommended_count = 0
    missing_count = 0
    error_count = 0
    scanned_scores: list[int] = []
    preserved_verdicts_count = 0
    made_with_ai_failures: list[str] = []
    zero_ai_voice_failures: list[str] = []

    film_root_resolved = film_dir.resolve()

    for idx, rl in enumerate(nodes.get("reels", []) or [], start=1):
        reel_id = str(rl["id"])
        raw_recipe: Mapping[str, Any] = (
            raw_dict_recipes[idx - 1]
            if (idx - 1) < len(raw_dict_recipes)
            else raw_recipes_by_id.get(reel_id, {})
        )
        scene_id = str(rl.get("scene_id") or "").upper()
        shot_id = str(rl.get("shot_id") or "").upper()
        media_type = str(rl.get("media_type") or "video").lower()
        raw_audio_mode = raw_recipe.get("audio_mode")
        audio_mode = (
            normalize_canon_text(raw_audio_mode).strip().lower()
            if isinstance(raw_audio_mode, str)
            else ""
        )
        audio_mode_counts[audio_mode or "MISSING"] += 1

        target_render = str(rl.get("target_render") or "")
        target_exists = bool(rl.get("target_render_exists"))
        shot_missing = (not shot_id) or (shot_id not in shots_by_id)
        shot_node = shots_by_id.get(shot_id, {})
        scene_node = scenes_by_id.get(scene_id, {})
        ch_id = str(rl.get("chapter_id") or shot_node.get("chapter_id") or "UNLINKED")
        ch_node = chapters_by_id.get(ch_id, {})

        # Match optional read-only human QC verdict
        rel_under_renders = (
            target_render[len("renders/"):] if target_render.startswith("renders/") else target_render
        )
        asset_id_key = rel_under_renders.replace("/", "__") if rel_under_renders else ""
        fname_key = Path(target_render).name if target_render else ""
        human_snap = (
            qc_by_id.get(asset_id_key)
            or qc_by_rel.get(rel_under_renders)
            or qc_by_rel.get(target_render)
            or qc_by_name.get(fname_key)
        )
        human_qc = copy.deepcopy(human_snap) if human_snap is not None else None
        if human_qc is not None:
            preserved_verdicts_count += 1

        # Probe media deterministically up to --limit
        scan_result: dict[str, Any] | None = None
        if target_exists and target_render and (limit is None or scanned_count < limit):
            media_path = film_dir / target_render
            scan_result = scan_media_asset(
                media_path,
                palette_model,
                rel_path=target_render,
                recipe_meta=raw_recipe,
                human_qc_snapshot=human_qc,
                sample_frames=sample_frames,
                palette_drift_threshold=palette_drift_threshold,
                muted_reel_target=True,
                timeout_s=bounded_timeout,
                root_dir=film_root_resolved,
            )
            scanned_count += 1
            advisory_status = str(scan_result["advisory_status"])
            advisory_score: int | None = int(scan_result["advisory_score"])
            advisory_badges = list(scan_result["advisory_badges"])
            warning_badges = list(scan_result["warning_badges"])
            metrics = scan_result.get("metrics")
            probe_error = scan_result.get("error")
            scanned_scores.append(advisory_score)
            if advisory_status == "OK":
                ok_count += 1
            elif advisory_status == "ADVISORY_WARNING":
                advisory_warning_count += 1
            elif advisory_status == "MISSING":
                missing_count += 1
            elif advisory_status == "ERROR":
                error_count += 1
        elif shot_missing:
            advisory_status = "MISSING"
            advisory_score = 0
            advisory_badges = ["MISSING_SHOT", "MISSING_MEDIA"]
            warning_badges = list(advisory_badges)
            metrics = None
            probe_error = f"Shot {shot_id!r} missing from storyboard/renders."
            missing_count += 1
        elif not target_exists:
            advisory_status = "MISSING"
            advisory_score = 0
            advisory_badges = ["MISSING_MEDIA"]
            warning_badges = list(advisory_badges)
            metrics = None
            probe_error = f"Required {media_type} render missing for shot {shot_id!r}."
            missing_count += 1
        else:
            advisory_status = "PENDING_LIMIT"
            advisory_score = None
            advisory_badges = ["UNSCANNED_LIMIT"]
            warning_badges = []
            metrics = None
            probe_error = None
            unscanned_by_limit += 1

        for b in advisory_badges:
            badge_counts[b] += 1

        has_critical_drift = any(b in DIRECTOR_PACK_CRITICAL_BADGES for b in advisory_badges)
        if has_critical_drift:
            critical_drift_count += 1

        strip_audio_recommended = (
            "AUDIO_DETECTED" in advisory_badges and audio_mode in ("muted", "bed")
        )
        if strip_audio_recommended:
            audio_strip_recommended_count += 1

        # Character & Location lock enrichment from WORLD_TOKENS.json
        char_locks: list[dict[str, Any]] = []
        for cid in rl.get("character_ids", []) or []:
            cmeta = _safe_mapping(chars_by_id.get(cid))
            craw = _safe_mapping(chars_raw.get(cid))
            raw_accents = _safe_seq(craw.get("hex_accents")) or _safe_seq(cmeta.get("hex_accents"))
            safe_accents = [
                h
                for raw_h in raw_accents
                if raw_h is not None
                and not isinstance(raw_h, (bool, dict, list))
                and (h := _normalize_safe_hex(raw_h)) is not None
            ]
            char_locks.append({
                "id": cid,
                "display_name": str(cmeta.get("display_name") or cid),
                "lock_sheet_id": cmeta.get("lock_sheet_id"),
                "lock_sheet": cmeta.get("lock_sheet"),
                "lock_sheet_exists": bool(cmeta.get("lock_sheet_exists")),
                "canon_relation": "partner" if cid == "kora_vega" else None,
                "hex_accents": safe_accents,
                "invariants": [str(x) for x in _safe_seq(craw.get("invariants"))],
                "scars": [str(x) for x in _safe_seq(craw.get("scars"))],
            })

        loc_id = rl.get("location_id") or shot_node.get("location_id")
        loc_meta = _safe_mapping(locs_by_id.get(str(loc_id))) if loc_id else {}
        loc_raw = _safe_mapping(locs_raw.get(str(loc_id))) if loc_id else {}
        loc_palette: list[str] = []
        for raw_h in _safe_seq(loc_meta.get("palette_hex")):
            if raw_h is None or isinstance(raw_h, (bool, dict, list)):
                continue
            safe_h = _normalize_safe_hex(raw_h)
            if safe_h is not None:
                loc_palette.append(safe_h)
        location_lock: dict[str, Any] | None = (
            {
                "id": str(loc_id),
                "lock": loc_meta.get("lock"),
                "lock_exists": bool(loc_meta.get("lock_exists")),
                "fog": str(loc_raw.get("fog") or ""),
                "palette_hex": loc_palette,
            }
            if loc_id
            else None
        )

        # Explicit fail-closed craft gates per shot card
        made_ai_ok, made_ai_detail = _check_recipe_made_with_ai(raw_recipe, plan_ai_disclosure)
        zero_voice_ok, zero_voice_detail = _check_recipe_zero_ai_voice(raw_recipe, raw_audio_mode)
        if not made_ai_ok:
            made_with_ai_failures.append(f"{reel_id}: {made_ai_detail}")
        if not zero_voice_ok:
            zero_ai_voice_failures.append(f"{reel_id}: {zero_voice_detail}")

        beats_norm: list[dict[str, Any]] = []
        for b in raw_recipe.get("beats", []) or []:
            if isinstance(b, Mapping):
                beats_norm.append({
                    "start": b.get("start"),
                    "end": b.get("end"),
                    "text": str(b.get("text") or ""),
                })

        lineage_chain = f"{ch_id} -> {scene_id} -> {shot_id}"
        shot_cards.append({
            "card_index": idx,
            "reel_id": reel_id,
            "recipe_title": str(rl.get("title") or ""),
            "hook_title": str(rl.get("hook_title") or ""),
            "hook_subtitle": str(rl.get("hook_subtitle") or ""),
            "end_card_title": str(rl.get("end_card_title") or ""),
            "end_card_url": str(
                raw_recipe.get("end_card_url") or recipes_doc.get("default_end_card_url") or ""
            ),
            "duration_s": raw_recipe.get("duration_s"),
            "media_type": media_type,
            "audio_mode": audio_mode,
            "fit": str(raw_recipe.get("fit") or ""),
            "ken_burns": raw_recipe.get("ken_burns"),
            "ai_disclosure_badge": bool(raw_recipe.get("ai_disclosure_badge", False)),
            "beats": beats_norm,
            "lineage": {
                "chain": lineage_chain,
                "chapter_id": ch_id,
                "chapter_title": str(ch_node.get("title") or ch_id),
                "scene_id": scene_id,
                "scene_title": str(scene_node.get("title") or scene_id),
                "shot_id": shot_id,
                "shot_missing": shot_missing,
                "orphan": bool(rl.get("orphan")),
                "target_render": target_render,
                "target_render_exists": target_exists,
                "character_locks": char_locks,
                "location_lock": location_lock,
                "camera": str(shot_node.get("camera") or ""),
                "location_text": str(shot_node.get("location_text") or ""),
                "shot_action": str(rl.get("shot_action") or ""),
                "shot_notes": _join_shot_notes(
                    rl.get("shot_notes"),
                    rl.get("shot_action"),
                    rl.get("recipe_notes"),
                ),
            },
            "preqc_advisory": {
                "advisory_only": True,
                "human_verdict_mutated": False,
                "scanned": scan_result is not None,
                "advisory_status": advisory_status,
                "advisory_score": advisory_score,
                "advisory_badges": advisory_badges,
                "warning_badges": warning_badges,
                "has_critical_drift": has_critical_drift,
                "strip_audio_recommended": strip_audio_recommended,
                "metrics": metrics,
                "error": probe_error,
            },
            "craft_gates": {
                "made_with_ai": made_ai_ok,
                "made_with_ai_detail": made_ai_detail,
                "zero_ai_voice": zero_voice_ok,
                "zero_ai_voice_detail": zero_voice_detail,
                "lineage_verified": (not bool(rl.get("orphan"))) and target_exists and (not shot_missing),
                "human_qc_preserved": True,
            },
            "human_qc": human_qc,
        })

    # Verify read-only contract: human QC manifest never mutated
    if isinstance(qc_manifest, Mapping) and dict(qc_manifest) != qc_snapshot_before:
        raise AssertionError("Input human QC manifest was unexpectedly mutated!")

    lin_s = lineage_graph["summary"]
    canon_checks = lineage_graph["canon_checks"]
    made_with_ai_all_ok = len(shot_cards) > 0 and len(made_with_ai_failures) == 0
    zero_ai_voice_all_ok = len(shot_cards) > 0 and len(zero_ai_voice_failures) == 0
    canon_all_ok = (
        lin_s["status"] == "PASS"
        and bool(canon_checks.get("kora_vega_partner"))
        and bool(canon_checks.get("chapter_count_15_plus_epilogue"))
        and bool(canon_checks.get("zero_orphan_recipe_shots"))
        and bool(canon_checks.get("zero_duplicate_recipe_shots"))
    )

    craft_gates = {
        "made_with_ai": {
            "label": "Made with AI",
            "passed": made_with_ai_all_ok,
            "status": "PASS" if made_with_ai_all_ok else "FAIL",
            "disclosure_text": plan_ai_disclosure or "Made with AI",
            "verified_recipes": len(shot_cards) - len(made_with_ai_failures),
            "total_recipes": len(shot_cards),
            "failures": made_with_ai_failures,
        },
        "zero_ai_voice": {
            "label": "Zero AI Voice",
            "passed": zero_ai_voice_all_ok,
            "status": "PASS" if zero_ai_voice_all_ok else "FAIL",
            "policy": (
                "Zero AI Voice — muted (-an), procedural instrumental bed, or Nico "
                "human voice + captions only (zero synthetic/TTS voices)."
            ),
            "allowed_audio_modes": sorted(ALLOWED_ZERO_AI_VOICE_MODES),
            "audio_mode_counts": dict(sorted(audio_mode_counts.items())),
            "verified_recipes": len(shot_cards) - len(zero_ai_voice_failures),
            "total_recipes": len(shot_cards),
            "failures": zero_ai_voice_failures,
        },
        "advisory_only_human_qc_preserved": {
            "label": "Advisory Only — Human / Director Neural QC Preserved",
            "passed": True,
            "status": "PASS",
            "human_verdicts_mutated": False,
        },
        "canon_v7_1_verified": {
            "label": "Canon v7.1 Integrity (15 Chapters + Epilogue; Kora Vega = Partner)",
            "passed": canon_all_ok,
            "status": "PASS" if canon_all_ok else "FAIL",
            "kora_vega_partner": bool(canon_checks.get("kora_vega_partner")),
            "chapter_count_15_plus_epilogue": bool(canon_checks.get("chapter_count_15_plus_epilogue")),
            "zero_orphan_recipe_shots": bool(canon_checks.get("zero_orphan_recipe_shots")),
            "zero_duplicate_recipe_shots": bool(canon_checks.get("zero_duplicate_recipe_shots")),
        },
        "all_passed": (made_with_ai_all_ok and zero_ai_voice_all_ok and canon_all_ok),
    }

    mean_score = (
        round(sum(scanned_scores) / len(scanned_scores), 2) if scanned_scores else None
    )

    production_checklist = [
        {
            "section": "Craft & Compliance Gates",
            "owner": "Director Neural & Obra",
            "items": [
                f"Confirm 'Made with AI' disclosure badge & caption on all {len(shot_cards)} reels (FC-R01..FC-R{len(shot_cards):02d}).",
                "Confirm 'Zero AI Voice' rule: muted (-an) or procedural instrumental bed only; voiceovers strictly Nico's human voice or captions.",
                f"Strip embedded raw source audio (-an) in shortform_assembler.py on {audio_strip_recommended_count} reel render(s) flagged AUDIO_DETECTED.",
            ],
        },
        {
            "section": "Canon v7.1 Visual & Narrative Locks",
            "owner": "Director Neural & Obra",
            "items": [
                "Verify Kora Vega is framed and captioned strictly as Mileo Chen's partner (never sister/sibling; LOCK_SHEET_KORA_VEGA).",
                "Verify Mileo Chen Serpent Coil bioluminescence (#4B0082/#3F00FF/#0080FF) appears on LEFT wrist only (post-cut) with zero readable text/logos.",
                "Verify Sierra Catalano pale scar on LEFT cheek and tied/pulled-back hair (LOCK_SHEET_SIERRA_CATALANO, FC-S08 continuity anchor).",
                "Verify WORLD_TOKENS.json palette discipline (#708090 Neo-Citania steel vs #B87333/#FFD700 copper-gold vs #4B0082 Cascade indigo) and Book 1 copy (15 chapters + epilogue).",
            ],
        },
        {
            "section": "Human QC & Release Gate (Advisory Only)",
            "owner": "Director Neural / Obra / October / Nico",
            "items": [
                "Record Director Neural final PASS / PASS_WITH_NOTES / FAIL verdicts in qc_reviewer.py manifest (Pre-QC badges are advisory only).",
                "Complete Obra narrative & subtitle beat sign-off across all 12 verified reel recipes.",
                "Pass October QUALITY_BAR review (REVIEW: approved) and Nico explicit approval before any public post or release.",
            ],
        },
    ]

    fallback_badges: list[str] = []
    if empty_renders:
        fallback_badges.append("EMPTY_RENDERS")
    if any(bool((c.get("lineage") or {}).get("shot_missing")) for c in shot_cards):
        fallback_badges.append("MISSING_SHOT")
    if any("MISSING_MEDIA" in ((c.get("preqc_advisory") or {}).get("advisory_badges") or []) for c in shot_cards):
        fallback_badges.append("MISSING_MEDIA")
    if invalid_hex_entries or palette_model.used_fallback_palette:
        fallback_badges.append("PALETTE_TOKEN_FALLBACK")
    if missing_world_tokens_keys:
        fallback_badges.append("WORLD_TOKENS_KEYS_FALLBACK")

    pack_data: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "pack_type": "director_neural_obra_shot_card_pack",
        "tool": TOOL_NAME,
        "tool_version": TOOL_VERSION,
        "canon_version": CANON_VERSION,
        "digest_algorithm": "sha256",
        "advisory_only": True,
        "human_verdict_mutated": False,
        "human_verdict_policy": "Advisory Only — Human / Director Neural QC Verdict Preserved",
        "film_dir": film_dir.as_posix(),
        "world_tokens": wt_path.as_posix(),
        "recipes_file": rec_path.as_posix(),
        "plan_id": str(recipes_doc.get("plan_id") or ""),
        "limit": limit,
        "fallback_badges": fallback_badges,
        "craft_gates": craft_gates,
        "lineage_summary": copy.deepcopy(lin_s),
        "canon_checks": copy.deepcopy(canon_checks),
        "lineage_violations": copy.deepcopy(lineage_graph.get("violations") or []),
        "lineage_warnings": copy.deepcopy(lineage_graph.get("warnings") or []),
        "scan_summary": {
            "total_reels": len(shot_cards),
            "total_scanned": scanned_count,
            "unscanned_by_limit": unscanned_by_limit,
            "empty_renders": empty_renders,
            "ok": ok_count,
            "advisory_warnings": advisory_warning_count,
            "critical_drift_count": critical_drift_count,
            "audio_strip_recommended_count": audio_strip_recommended_count,
            "missing": missing_count,
            "errors": error_count,
            "mean_advisory_score": mean_score,
            "badge_counts": dict(sorted(badge_counts.items())),
        },
        "world_tokens_contract": {
            "aspect": copy.deepcopy(dict(aspect_raw)),
            "palette_swatches": palette_swatches,
            "used_fallback_palette": palette_model.used_fallback_palette,
            "invalid_palette_hex_count": len(invalid_hex_entries),
            "invalid_hex_entries": invalid_hex_entries,
            "missing_keys": missing_world_tokens_keys,
            "fallback_badge": (
                "PALETTE_TOKEN_FALLBACK"
                if (invalid_hex_entries or palette_model.used_fallback_palette)
                else None
            ),
            "global_negatives_count": len(global_negatives_raw),
            "character_locks_count": len(chars_by_id),
            "location_locks_count": len(locs_by_id),
        },
        "shot_cards": shot_cards,
        "production_checklist": production_checklist,
        "human_qc_summary": {
            "manifest_loaded": isinstance(qc_manifest, Mapping),
            "preserved_verdicts_count": preserved_verdicts_count,
            "human_verdicts_mutated": False,
        },
    }
    pack_data["pack_sha256"] = compute_director_pack_sha256(pack_data)
    return pack_data


def render_director_pack_markdown(pack_data: Mapping[str, Any]) -> str:
    """Render a deterministic, injection-safe Markdown shot-card pack for Director Neural & Obra."""
    gates = pack_data.get("craft_gates") or {}
    scan_s = pack_data.get("scan_summary") or {}
    lin_s = pack_data.get("lineage_summary") or {}
    wt_contract = pack_data.get("world_tokens_contract") or {}
    shot_cards = pack_data.get("shot_cards") or []
    checklist = pack_data.get("production_checklist") or []

    made_ai = gates.get("made_with_ai") or {}
    zero_voice = gates.get("zero_ai_voice") or {}
    adv_gate = gates.get("advisory_only_human_qc_preserved") or {}
    canon_gate = gates.get("canon_v7_1_verified") or {}

    mean_score = scan_s.get("mean_advisory_score")
    mean_score_str = f"{mean_score}" if mean_score is not None else "N/A"
    limit_str = (
        f"first {pack_data['limit']} reel renders probed"
        if pack_data.get("limit") is not None
        else "all reel renders probed"
    )

    fallback_badges = list(pack_data.get("fallback_badges") or [])
    fallback_line = (
        [
            "- **Fallback Markers:** "
            + ", ".join(_format_markdown_code(fb) for fb in fallback_badges)
        ]
        if fallback_badges
        else []
    )

    lines: list[str] = [
        "# The Neural Wars — Director Neural & Obra Shot-Card Production Pack",
        "",
        f"- **Pack SHA-256 (`sha256`):** {_format_markdown_code(pack_data.get('pack_sha256'))}",
        f"- **Canon Baseline:** {_format_markdown_code(pack_data.get('canon_version'))} (*Book 1: Fractured Code* — 15 chapters + epilogue; Kora Vega = partner)",
        f"- **Policy:** **Made with AI** · **Zero AI Voice** · **Advisory Only — Human / Director Neural QC Verdict Preserved**",
        f"- **Film Root:** {_format_markdown_code(pack_data.get('film_dir'))}",
        f"- **Recipes Plan:** {_format_markdown_code(pack_data.get('recipes_file'))} ({len(shot_cards)} verified reels; {limit_str})",
        f"- **Pre-QC Summary (Advisory):** scanned=`{scan_s.get('total_scanned', 0)}/{scan_s.get('total_reels', 0)}` · ok=`{scan_s.get('ok', 0)}` · advisory_warnings=`{scan_s.get('advisory_warnings', 0)}` · critical_drift=`{scan_s.get('critical_drift_count', 0)}` · missing=`{scan_s.get('missing', 0)}` · errors=`{scan_s.get('errors', 0)}` · mean_score=`{mean_score_str}`",
        *fallback_line,
        "",
        "## 1. Craft & Compliance Gates",
        "",
        "| Craft Gate | Status | Detail |",
        "|---|---|---|",
        f"| **Made with AI** | `{escape_markdown_text(made_ai.get('status', 'FAIL'))}` | {int(made_ai.get('verified_recipes', 0))}/{int(made_ai.get('total_recipes', 0))} reels verified · {escape_markdown_text(made_ai.get('disclosure_text', 'Made with AI'))} |",
        f"| **Zero AI Voice** | `{escape_markdown_text(zero_voice.get('status', 'FAIL'))}` | {int(zero_voice.get('verified_recipes', 0))}/{int(zero_voice.get('total_recipes', 0))} reels verified · modes={escape_markdown_text(json.dumps(zero_voice.get('audio_mode_counts') or {}, sort_keys=True))} |",
        f"| **Advisory Only (Human QC Preserved)** | `{escape_markdown_text(adv_gate.get('status', 'PASS'))}` | Human / Director Neural verdicts never overwritten (`human_verdict_mutated=false`) |",
        f"| **Canon v7.1 Lineage** | `{escape_markdown_text(canon_gate.get('status', 'FAIL'))}` | status={_format_markdown_code(lin_s.get('status', 'UNKNOWN'))} · orphans=`{int(lin_s.get('orphan_recipe_shots', 0))}` · duplicates=`{int(lin_s.get('duplicate_recipe_shots', 0))}` · kora_partner=`{bool(canon_gate.get('kora_vega_partner'))}` |",
        "",
        "## 2. WORLD_TOKENS.json Locked Hex Swatches",
        "",
        "| Palette Bucket | Locked Hex Swatches |",
        "|---|---|",
    ]

    for grp in wt_contract.get("palette_swatches") or []:
        label = escape_markdown_text(grp.get("label") or grp.get("bucket"))
        sw_bits = []
        for sw in grp.get("swatches") or []:
            raw_hex_val = sw.get("hex") if isinstance(sw, Mapping) else sw
            hx = (
                None
                if (raw_hex_val is None or isinstance(raw_hex_val, (bool, dict, list)))
                else _normalize_safe_hex(raw_hex_val)
            )
            if hx is None:
                sw_bits.append(f"`INVALID_HEX_FALLBACK` ({escape_markdown_text(raw_hex_val)})")
                continue
            note = escape_markdown_text(sw.get("note") or "") if isinstance(sw, Mapping) else ""
            sw_bits.append(f"`{hx}` ({note})" if note else f"`{hx}`")
        lines.append(f"| **{label}** | {', '.join(sw_bits) if sw_bits else '`PALETTE_TOKEN_FALLBACK`'} |")

    wt_fallback_notes: list[str] = []
    if wt_contract.get("used_fallback_palette") or int(wt_contract.get("invalid_palette_hex_count") or 0) > 0:
        wt_fallback_notes.append(
            f"`PALETTE_TOKEN_FALLBACK` (used_fallback_palette=`{bool(wt_contract.get('used_fallback_palette'))}`, "
            f"invalid_hexes=`{int(wt_contract.get('invalid_palette_hex_count') or 0)}`)"
        )
    if wt_contract.get("missing_keys"):
        mk_str = ", ".join(_format_markdown_code(k) for k in wt_contract["missing_keys"])
        wt_fallback_notes.append(f"`WORLD_TOKENS_KEYS_FALLBACK` (missing keys: {mk_str})")
    if wt_fallback_notes:
        lines.extend(["", "> **WORLD_TOKENS Fallbacks:** " + " · ".join(wt_fallback_notes)])

    lines.extend([
        "",
        f"## 3. Verified Reel Shot-Cards ({len(shot_cards)} Reels)",
        "",
        "| # | Reel ID | Lineage (`Chapter -> Scene -> Shot`) | Character & Location Locks | Media / Audio | Pre-QC Score & Badges (Advisory) | Craft Gates |",
        "|---|---|---|---|---|---|---|",
    ])

    for card in shot_cards:
        lin = card.get("lineage") or {}
        adv = card.get("preqc_advisory") or {}
        cg = card.get("craft_gates") or {}

        char_bits = []
        for ch in lin.get("character_locks") or []:
            nm = escape_markdown_text(ch.get("display_name") or ch.get("id"))
            if ch.get("canon_relation") == "partner":
                nm = f"{nm} (partner)"
            if ch.get("lock_sheet_id"):
                nm = f"{nm} [{_format_markdown_code(ch['lock_sheet_id'])}]"
            char_bits.append(nm)
        loc_lock = lin.get("location_lock")
        loc_part = (
            f"LOC: {_format_markdown_code(loc_lock['id'])}"
            if isinstance(loc_lock, Mapping) and loc_lock.get("id")
            else "LOC: —"
        )
        locks_cell = ("; ".join(char_bits) + f" · {loc_part}") if char_bits else f"Ensemble · {loc_part}"

        score_val = adv.get("advisory_score")
        score_label = f"`{score_val}`" if score_val is not None else "`—`"
        badges_cell = ", ".join(
            _format_markdown_code(b) for b in (adv.get("advisory_badges") or [])
        ) or "—"
        gates_cell = (
            f"Made with AI: `{'PASS' if cg.get('made_with_ai') else 'FAIL'}` · "
            f"Zero AI Voice: `{'PASS' if cg.get('zero_ai_voice') else 'FAIL'}`"
        )
        lineage_cell = (
            f"{escape_markdown_text(lin.get('chapter_id'))} -> "
            f"{escape_markdown_text(lin.get('scene_id'))} -> "
            f"{_format_markdown_code(lin.get('shot_id'))}"
        )
        lines.append(
            f"| {int(card.get('card_index', 0))} "
            f"| {_format_markdown_code(card.get('reel_id'))} "
            f"| {lineage_cell} "
            f"| {locks_cell} "
            f"| `{escape_markdown_text(str(card.get('media_type') or '').upper())}` / `{escape_markdown_text(card.get('audio_mode'))}` "
            f"| {score_label} {badges_cell} "
            f"| {gates_cell} |"
        )

    lines.extend(["", "### Detailed Shot-Cards (Director Neural & Obra)", ""])
    for card in shot_cards:
        lin = card.get("lineage") or {}
        adv = card.get("preqc_advisory") or {}
        cg = card.get("craft_gates") or {}
        loc_lock = lin.get("location_lock") or {}
        metrics = adv.get("metrics") or {}
        pal = metrics.get("palette") if isinstance(metrics, Mapping) else None

        card_num = int(card.get("card_index", 0))
        lines.append(
            f"#### {card_num:02d}. {_format_markdown_code(card.get('reel_id'))} — {escape_markdown_text(card.get('hook_title') or lin.get('scene_title') or card.get('reel_id'))}"
        )
        lines.append("")
        lines.append(
            f"- **Lineage:** {escape_markdown_text(lin.get('chapter_id'))} ({escape_markdown_text(lin.get('chapter_title'))}) -> "
            f"{escape_markdown_text(lin.get('scene_id'))} ({escape_markdown_text(lin.get('scene_title'))}) -> "
            f"{_format_markdown_code(lin.get('shot_id'))}"
        )
        duration_val = card.get("duration_s")
        duration_disp = _format_markdown_code(f"{duration_val}s") if duration_val is not None else "—"
        lines.append(
            f"- **Target Render:** {_format_markdown_code(lin.get('target_render') or 'MISSING')} "
            f"({_format_markdown_code(card.get('media_type'))} · audio={_format_markdown_code(card.get('audio_mode') or 'MISSING')} · duration={duration_disp})"
        )
        char_details = []
        for ch in lin.get("character_locks") or []:
            nm = escape_markdown_text(ch.get("display_name") or ch.get("id"))
            if ch.get("canon_relation") == "partner":
                nm += " (partner)"
            if ch.get("lock_sheet_id"):
                nm += f" ({_format_markdown_code(ch['lock_sheet_id'])})"
            if ch.get("hex_accents"):
                acc = " ".join(f"`{h}`" for h in ch["hex_accents"])
                nm += f" {acc}"
            char_details.append(nm)
        lines.append(
            f"- **Character Locks:** {', '.join(char_details) if char_details else 'Environment / Ensemble'}"
        )
        loc_hexes = " ".join(
            f"`{h}`"
            for raw_h in (loc_lock.get("palette_hex") or [])
            if (h := _normalize_safe_hex(raw_h)) is not None
        )
        lines.append(
            f"- **Location Lock:** {_format_markdown_code(loc_lock.get('id'))} "
            f"{('· ' + loc_hexes) if loc_hexes else ''}".rstrip()
        )
        score_val = adv.get("advisory_score")
        score_disp = f"`{score_val}/100`" if score_val is not None else "`PENDING (--limit)`"
        badges_disp = ", ".join(_format_markdown_code(b) for b in (adv.get("advisory_badges") or []))
        pal_extra = ""
        if isinstance(pal, Mapping):
            pal_extra = (
                f" · palette_dist={_format_markdown_code(pal.get('mean_min_rgb_distance'))} "
                f"(nearest={_format_markdown_code(pal.get('nearest_bucket'))})"
            )
        strip_note = " · **action:** strip raw audio (`-an`)" if adv.get("strip_audio_recommended") else ""
        lines.append(
            f"- **Advisory Pre-QC:** status={_format_markdown_code(adv.get('advisory_status'))} · "
            f"score={score_disp} · badges={badges_disp}{pal_extra}{strip_note}"
        )
        lines.append(
            f"- **Craft Gates:** Made with AI=`{'PASS' if cg.get('made_with_ai') else 'FAIL'}` · "
            f"Zero AI Voice=`{'PASS' if cg.get('zero_ai_voice') else 'FAIL'}` · "
            f"Human QC Preserved=`PASS`"
        )
        if card.get("hook_subtitle") or card.get("end_card_title"):
            lines.append(
                f"- **Hook / End Card:** {escape_markdown_text(card.get('hook_subtitle'))} · "
                f"CTA: {escape_markdown_text(card.get('end_card_title'))} ({_format_markdown_code(card.get('end_card_url'))})"
            )
        if lin.get("shot_notes"):
            lines.append(f"- **Shot Notes:** {escape_markdown_text(lin.get('shot_notes'))}")
        if card.get("beats"):
            beat_strs = [
                f"`{escape_markdown_text(b.get('start'))}–{escape_markdown_text(b.get('end'))}s`: {escape_markdown_text(b.get('text'))}"
                for b in card["beats"]
            ]
            lines.append(f"- **Caption Beats:** {' | '.join(beat_strs)}")
        human_qc = card.get("human_qc")
        if isinstance(human_qc, Mapping):
            verdict = escape_markdown_text(human_qc.get("verdict") or human_qc.get("status") or "UNREVIEWED")
            reviewer = escape_markdown_text(human_qc.get("reviewer") or "Human / Director Neural")
            hnotes = escape_markdown_text(human_qc.get("notes") or "")
            hnotes_part = f" · notes: {hnotes}" if hnotes else ""
            lines.append(
                f"- **Human QC (Read-Only Preserved):** `{verdict}` by {reviewer} (keeper=`{bool(human_qc.get('keeper'))}`){hnotes_part}"
            )
        lines.append("")

    if pack_data.get("lineage_violations"):
        lines.extend(["## 4. Lineage Violations", ""])
        for v in pack_data["lineage_violations"]:
            lines.append(
                f"- **[{escape_markdown_text(v.get('code'))}]** {_format_markdown_code(v.get('source'))}: "
                f"{escape_markdown_text(v.get('message'))}"
            )
        lines.append("")

    lines.extend([
        "## Director Neural / Obra Production Checklist (Ready to Paste)",
        "",
        f"> Pack Digest: {_format_markdown_code(pack_data.get('pack_sha256'))} · Canon `{escape_markdown_text(pack_data.get('canon_version'))}` · **Made with AI** · **Zero AI Voice** · **Advisory Only**",
        "",
    ])
    for group in checklist:
        lines.append(
            f"### {escape_markdown_text(group.get('section'))} ({escape_markdown_text(group.get('owner'))})"
        )
        lines.append("")
        for item in group.get("items") or []:
            lines.append(f"- [ ] {escape_markdown_text(item)}")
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

    # review-sheet subcommand
    p_rev = sub.add_parser(
        "review-sheet",
        help="Generate a self-contained dark-theme HTML Visual-QC Review Board (advisory only).",
    )
    p_rev.add_argument(
        "--film-dir",
        type=Path,
        default=DEFAULT_FILM_DIR,
        help=f"FILM root directory (default: {DEFAULT_FILM_DIR}).",
    )
    p_rev.add_argument(
        "--world-tokens",
        type=Path,
        default=None,
        help="Path to WORLD_TOKENS.json (defaults to <film-dir>/WORLD_TOKENS.json).",
    )
    p_rev.add_argument(
        "--recipes",
        type=Path,
        default=None,
        help="Optional path to REEL_RECIPES_Q1_2027.json (defaults to <film-dir>/plans/REEL_RECIPES_Q1_2027.json).",
    )
    p_rev.add_argument(
        "--book-dir",
        type=Path,
        default=None,
        help="Optional BOOK_01_FRACTURED_CODE directory (auto-detected if sibling of FILM/).",
    )
    p_rev.add_argument(
        "--qc-manifest",
        type=Path,
        default=None,
        help="Optional qc_reviewer manifest JSON (read-only; human verdicts are NEVER overwritten).",
    )
    p_rev.add_argument(
        "--out-html",
        type=Path,
        default=None,
        help="Output path for self-contained dark-theme HTML review board (O_NOFOLLOW enforced).",
    )
    p_rev.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of media assets to scan in deterministic order.",
    )
    p_rev.add_argument(
        "--sample-frames",
        type=int,
        default=DEFAULT_SAMPLE_FRAMES,
        help=f"Number of representative frames per video (default: {DEFAULT_SAMPLE_FRAMES}).",
    )
    p_rev.add_argument(
        "--palette-threshold",
        type=float,
        default=DEFAULT_PALETTE_DRIFT_THRESHOLD,
        help=f"Mean nearest-palette RGB distance threshold (default: {DEFAULT_PALETTE_DRIFT_THRESHOLD}).",
    )
    p_rev.add_argument(
        "--media-type",
        choices=("all", "video", "image"),
        default="all",
        help="Filter scanned assets by media type (default: all).",
    )
    p_rev.add_argument(
        "--include-backups",
        action="store_true",
        help="Also scan _backup*/_pre_regen* directories inside FILM/renders.",
    )
    p_rev.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_SUBPROCESS_TIMEOUT_S,
        help=(
            f"Per-subprocess ffprobe/ffmpeg timeout in seconds "
            f"(default: {DEFAULT_SUBPROCESS_TIMEOUT_S}, max: {MAX_SUBPROCESS_TIMEOUT_S})."
        ),
    )
    p_rev.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero (1) if any scan drift/warning/error or lineage violation/warning occurs.",
    )

    # director-pack subcommand
    p_dp = sub.add_parser(
        "director-pack",
        help=(
            "Export deterministic JSON + Markdown shot-card pack (with SHA-256 digest) "
            "for Director Neural & Obra (advisory only)."
        ),
    )
    p_dp.add_argument(
        "--film-dir",
        type=Path,
        default=DEFAULT_FILM_DIR,
        help=f"FILM root directory (default: {DEFAULT_FILM_DIR}).",
    )
    p_dp.add_argument(
        "--world-tokens",
        type=Path,
        default=None,
        help="Path to WORLD_TOKENS.json (defaults to <film-dir>/WORLD_TOKENS.json).",
    )
    p_dp.add_argument(
        "--recipes",
        type=Path,
        default=None,
        help="Optional path to REEL_RECIPES_Q1_2027.json (defaults to <film-dir>/plans/REEL_RECIPES_Q1_2027.json).",
    )
    p_dp.add_argument(
        "--book-dir",
        type=Path,
        default=None,
        help="Optional BOOK_01_FRACTURED_CODE directory (auto-detected if sibling of FILM/).",
    )
    p_dp.add_argument(
        "--qc-manifest",
        type=Path,
        default=None,
        help="Optional qc_reviewer manifest JSON (read-only; human verdicts are NEVER overwritten).",
    )
    p_dp.add_argument(
        "--out-json",
        type=Path,
        default=None,
        help="Output path for deterministic Director Pack JSON (O_NOFOLLOW enforced).",
    )
    p_dp.add_argument(
        "--out-md",
        type=Path,
        default=None,
        help="Output path for deterministic Director Pack Markdown (O_NOFOLLOW enforced).",
    )
    p_dp.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of reel target renders to probe in deterministic order.",
    )
    p_dp.add_argument(
        "--sample-frames",
        type=int,
        default=DEFAULT_SAMPLE_FRAMES,
        help=f"Number of representative frames per video (default: {DEFAULT_SAMPLE_FRAMES}).",
    )
    p_dp.add_argument(
        "--palette-threshold",
        type=float,
        default=DEFAULT_PALETTE_DRIFT_THRESHOLD,
        help=f"Mean nearest-palette RGB distance threshold (default: {DEFAULT_PALETTE_DRIFT_THRESHOLD}).",
    )
    p_dp.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_SUBPROCESS_TIMEOUT_S,
        help=(
            f"Per-subprocess ffprobe/ffmpeg timeout in seconds "
            f"(default: {DEFAULT_SUBPROCESS_TIMEOUT_S}, max: {MAX_SUBPROCESS_TIMEOUT_S})."
        ),
    )
    p_dp.add_argument(
        "--strict",
        action="store_true",
        help=(
            "Exit non-zero (1) if any craft gate fails ('Made with AI' / 'Zero AI Voice' / "
            "Canon v7.1), lineage has violations/warnings, or any shot card has missing/probe "
            "errors or critical visual drift (BLACK_FRAME / FROZEN_FRAME / ASPECT_DRIFT / PALETTE_DRIFT)."
        ),
    )

    # festival-bundle subcommand
    p_fb = sub.add_parser(
        "festival-bundle",
        help=(
            "Compile a deterministic, fail-closed Festival Dossier & Tech-Spec Pack "
            "(festival_dossier.json + festival_dossier.md) from verified shot/manifest inputs."
        ),
    )
    p_fb.add_argument(
        "--manifest",
        type=Path,
        required=True,
        help="Path to the input festival submission / shot manifest JSON (O_NOFOLLOW enforced).",
    )
    p_fb.add_argument(
        "--asset-root",
        "--root",
        "--film-dir",
        dest="asset_root",
        type=Path,
        default=None,
        help="Allowed root directory for referenced assets (defaults to manifest parent directory).",
    )
    p_fb.add_argument(
        "--shots-manifest",
        type=Path,
        default=None,
        help="Optional verified shots or director-pack JSON manifest to attach and verify.",
    )
    p_fb.add_argument(
        "--out-dir",
        "--output-dir",
        dest="out_dir",
        type=Path,
        default=None,
        help="Output directory where festival_dossier.json and festival_dossier.md are written.",
    )
    p_fb.add_argument(
        "--json-out",
        "--out-json",
        dest="json_out",
        type=Path,
        default=None,
        help="Explicit output path for festival_dossier.json (overrides <out-dir>/festival_dossier.json).",
    )
    p_fb.add_argument(
        "--md-out",
        "--out-md",
        dest="md_out",
        type=Path,
        default=None,
        help="Explicit output path for festival_dossier.md (overrides <out-dir>/festival_dossier.md).",
    )
    p_fb.add_argument(
        "--output-root",
        type=Path,
        default=None,
        help="Optional allowed output root directory; refuses any output path escaping this root.",
    )
    p_fb.add_argument(
        "--generated-at",
        type=str,
        default=None,
        help=(
            "Optional explicit deterministic timestamp string (omitted by default for "
            "byte-identical reproducibility with zero wall-clock drift)."
        ),
    )

    # trailer-pack subcommand
    p_tp = sub.add_parser(
        "trailer-pack",
        help=(
            "Compile a deterministic, fail-closed Teaser/Trailer Cut Readiness & "
            "Shot-Continuity Matrix (JSON + Markdown) for Obra & Director Neural."
        ),
    )
    if __package__ in (None, ""):
        from tools.neural_wars_pipeline import trailer_pack as tp_mod
    else:
        from . import trailer_pack as tp_mod
    tp_mod.add_trailer_pack_arguments(p_tp)

    # caption-sync subcommand
    p_cs = sub.add_parser(
        "caption-sync",
        help=(
            "Validate & normalize single-track or bilingual EN/ES SRT/VTT caption tracks "
            "(Canon v7.1, Made with AI/Hecho con IA end-card, Zero AI Voice, CPS/sync)."
        ),
    )
    if __package__ in (None, ""):
        from tools.neural_wars_pipeline import caption_sync as cs_mod
    else:
        from . import caption_sync as cs_mod
    cs_mod.add_caption_sync_arguments(p_cs)

    # audio-spec subcommand
    p_as = sub.add_parser(
        "audio-spec",
        help=(
            "Validate Audio Mix & Voice-Authenticity Metadata Packs (X/YouTube/Festival "
            "LUFS/dBTP/SR/channels, strict Zero AI Voice provenance, Made with AI, Canon v7.1)."
        ),
    )
    if __package__ in (None, ""):
        from tools.neural_wars_pipeline import audio_spec as as_mod
    else:
        from . import audio_spec as as_mod
    as_mod.add_audio_spec_arguments(p_as)

    # storyboard-pack subcommand
    p_sb = sub.add_parser(
        "storyboard-pack",
        help=(
            "Validate Storyboard Beat-Sheets & Aspect-Ratio/Pacing Continuity (9:16 vertical_reel "
            "& 16:9 trailer_cut, Canon v7.1, Made with AI, Zero AI Voice) and export JSON + MD."
        ),
    )
    if __package__ in (None, ""):
        from tools.neural_wars_pipeline import storyboard_pack as sb_mod
    else:
        from . import storyboard_pack as sb_mod
    sb_mod.add_storyboard_pack_arguments(p_sb)

    # color-luts subcommand
    p_cl = sub.add_parser(
        "color-luts",
        help=(
            "Validate Color-Grading & Visual-Continuity LUT/Palette Specs (Rec.709 SDR, "
            "HDR10 PQ, HDR HLG, WCAG contrast, LUT integrity, Canon v7.1, Made with AI, Zero AI Voice)."
        ),
    )
    if __package__ in (None, ""):
        from tools.neural_wars_pipeline import color_lut_spec as cl_mod
    else:
        from . import color_lut_spec as cl_mod
    cl_mod.add_color_lut_arguments(p_cl)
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

    if args.command == "review-sheet":
        try:
            _validate_dir_nofollow(args.film_dir, "--film-dir")
            if args.out_html is not None:
                _validate_output_path_nofollow(args.out_html, "--out-html")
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

            board_data = build_review_sheet_data(
                args.film_dir,
                world_tokens_path=wt_path,
                recipes_path=args.recipes,
                book_dir=args.book_dir,
                qc_manifest=qc_manifest,
                limit=args.limit,
                include_backups=args.include_backups,
                media_type_filter=args.media_type,
                sample_frames=max(1, args.sample_frames),
                palette_drift_threshold=args.palette_threshold,
                subprocess_timeout_s=args.timeout,
            )
            html_doc = render_review_sheet_html(board_data)

            if args.out_html is not None:
                _atomic_write_text(args.out_html, html_doc, label="--out-html")
        except (FileNotFoundError, ValueError, OSError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2

        s = board_data["scan_summary"]
        ls = board_data["lineage_summary"]
        out_label = args.out_html.as_posix() if args.out_html is not None else "(stdout-skipped)"
        print(
            f"[preqc:review-sheet] scanned={s['total_scanned']} ok={s['ok']} "
            f"advisory_warnings={s['advisory_warnings']} missing={s['missing']} "
            f"errors={s['errors']} mean_score={s['mean_advisory_score']} "
            f"reels={len(board_data['reel_cards'])} lineage={ls['status']} "
            f"out_html={out_label}"
        )
        if args.strict:
            if (
                s["advisory_warnings"] > 0
                or s["missing"] > 0
                or s["errors"] > 0
                or ls.get("violations_count", 0) > 0
                or ls.get("warnings_count", 0) > 0
            ):
                return 1
        return 0

    if args.command == "director-pack":
        try:
            _validate_dir_nofollow(args.film_dir, "--film-dir")
            if args.out_json is not None:
                _validate_output_path_nofollow(args.out_json, "--out-json")
            if args.out_md is not None:
                _validate_output_path_nofollow(args.out_md, "--out-md")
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

            pack_data = build_director_pack_data(
                args.film_dir,
                world_tokens_path=wt_path,
                recipes_path=args.recipes,
                book_dir=args.book_dir,
                qc_manifest=qc_manifest,
                limit=args.limit,
                sample_frames=max(1, args.sample_frames),
                palette_drift_threshold=args.palette_threshold,
                subprocess_timeout_s=args.timeout,
            )
            md_doc = render_director_pack_markdown(pack_data)

            if args.out_json is not None:
                _atomic_write_text(
                    args.out_json,
                    json.dumps(pack_data, indent=2, ensure_ascii=False) + "\n",
                    label="--out-json",
                )
            if args.out_md is not None:
                _atomic_write_text(
                    args.out_md,
                    md_doc,
                    label="--out-md",
                )
        except (FileNotFoundError, ValueError, OSError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2

        s = pack_data["scan_summary"]
        ls = pack_data["lineage_summary"]
        cg = pack_data["craft_gates"]
        out_j = args.out_json.as_posix() if args.out_json is not None else "(stdout-skipped)"
        out_m = args.out_md.as_posix() if args.out_md is not None else "(stdout-skipped)"
        print(
            f"[preqc:director-pack] reels={s['total_reels']} scanned={s['total_scanned']} "
            f"ok={s['ok']} advisory_warnings={s['advisory_warnings']} "
            f"critical_drift={s['critical_drift_count']} missing={s['missing']} "
            f"errors={s['errors']} mean_score={s['mean_advisory_score']} "
            f"lineage={ls['status']} craft_gates={'PASS' if cg['all_passed'] else 'FAIL'} "
            f"sha256={pack_data['pack_sha256']} out_json={out_j} out_md={out_m}"
        )
        if args.strict:
            if (
                s["total_reels"] == 0
                or not cg["all_passed"]
                or bool(pack_data.get("fallback_badges"))
                or s["critical_drift_count"] > 0
                or s["missing"] > 0
                or s["errors"] > 0
                or ls.get("violations_count", 0) > 0
                or ls.get("warnings_count", 0) > 0
            ):
                return 1
        return 0

    if args.command == "festival-bundle":
        if __package__ in (None, ""):
            from tools.neural_wars_pipeline import festival_bundle as fb_mod
        else:
            from . import festival_bundle as fb_mod

        try:
            dossier = fb_mod.build_festival_bundle(
                args.manifest,
                asset_root=args.asset_root,
                out_dir=args.out_dir,
                json_out=args.json_out,
                md_out=args.md_out,
                output_root=args.output_root,
                shots_manifest_path=args.shots_manifest,
                generated_at=args.generated_at,
            )
        except fb_mod.FestivalBundleError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return exc.exit_code
        except (FileNotFoundError, ValueError, OSError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2

        summ = dossier["summary"]
        ts = dossier["tech_specs"]
        res = ts["resolution"]
        resolved_json = (
            args.json_out
            if args.json_out is not None
            else (args.out_dir / fb_mod.DEFAULT_JSON_FILENAME if args.out_dir is not None else None)
        )
        resolved_md = (
            args.md_out
            if args.md_out is not None
            else (args.out_dir / fb_mod.DEFAULT_MD_FILENAME if args.out_dir is not None else None)
        )
        out_j = resolved_json.as_posix() if resolved_json is not None else "(stdout-skipped)"
        out_m = resolved_md.as_posix() if resolved_md is not None else "(stdout-skipped)"
        print(
            f"[preqc:festival-bundle] status=PASS assets={summ['assets_verified']} "
            f"shots={summ['shots_verified']} bytes={summ['total_asset_bytes']} "
            f"spec={res['label']}@{ts['fps']}fps/{ts['audio_lufs']}LUFS "
            f"sha256={dossier['bundle_sha256']} json_out={out_j} md_out={out_m}"
        )
        return 0

    if args.command == "trailer-pack":
        if __package__ in (None, ""):
            from tools.neural_wars_pipeline import trailer_pack as tp_mod
        else:
            from . import trailer_pack as tp_mod
        return tp_mod.run_cli_args(args)

    if args.command == "caption-sync":
        if __package__ in (None, ""):
            from tools.neural_wars_pipeline import caption_sync as cs_mod
        else:
            from . import caption_sync as cs_mod
        return cs_mod.run_cli_args(args)

    if args.command == "audio-spec":
        if __package__ in (None, ""):
            from tools.neural_wars_pipeline import audio_spec as as_mod
        else:
            from . import audio_spec as as_mod
        return as_mod.run_cli_args(args)

    if args.command == "storyboard-pack":
        if __package__ in (None, ""):
            from tools.neural_wars_pipeline import storyboard_pack as sb_mod
        else:
            from . import storyboard_pack as sb_mod
        return sb_mod.run_cli_args(args)

    if args.command == "color-luts":
        if __package__ in (None, ""):
            from tools.neural_wars_pipeline import color_lut_spec as cl_mod
        else:
            from . import color_lut_spec as cl_mod
        return cl_mod.run_cli_args(args)

    return 2


if __name__ == "__main__":
    sys.exit(main())
