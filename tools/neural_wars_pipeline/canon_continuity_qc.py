#!/usr/bin/env python3
"""Fractured Code (v7.1) Visual Canon & Storyboard Continuity Validator.

Offline, zero-dependency (Python 3 stdlib) pre-spend quality-control gate for
The Neural Wars film pipeline. Audits storyboards, shot-lists, prompts,
captions/SRTs, and audio/timing manifests before any image/video generation
spend occurs.

Validation suites:
  a) Canon v7.1 & Character Lock Check:
     - Kora Vega = Mileo Chen's partner (never sister/sibling, never Kora Chen)
     - 15 chapters + epilogue (detects wrong chapter counts / Chapter 16+)
     - Pricing ($0.99 launch week, $3.99 regular eBook)
     - Public launch date = '2027' only (catches stale 2025/2026 & exact dates)
     - Zero GoalChain/Solana/crypto/token/web3 leaks on narrative surfaces
     - Pre-v7 legacy names (Neo-Veridia, Eli Roth, Voice of the Void)
     - Frozen character locks & WORLD_TOKENS invariants (eyes, scars, Coil wrist,
       vest gender lock, lock_sheet_id alignment, banned multi-panel/text drift)
  b) Storyboard & Shot-List Continuity:
     - Sequential shot IDs and order (no missing IDs, duplicates, or gaps)
     - Positive finite bounded shot durations & total scene duration budget
     - Canonical aspect ratios (16:9, 9:16, 2.39:1) & intra-scene consistency
     - Non-empty visual, camera, and lighting prompt specifications
     - Character wardrobe & location continuity across consecutive shots
  c) Audio / Caption Sync Invariants:
     - Monotonic, non-overlapping voiceover/caption timecodes (JSON & SRT)
     - Timecodes strictly within shot / scene duration bounds
     - Readable WPM ceiling checks & non-empty caption text
     - No synthetic AI voiceover flags (captions-first / Nico's voice policy)
  d) Asset & Manifest Hygiene:
     - Zero path traversal (`..`, URL-encoded traversal, symlink escapes)
     - Zero absolute path escapes (`/`, `~`, drive letters, UNC, `file://`)
     - Zero unresolved template placeholders (`{{...}}`, `${...}`, `TODO`, `TBD`)

Exit codes:
  0 = pass (no errors; warnings allowed unless --strict)
  1 = fail (validation errors found, or warnings found under --strict)
  2 = invalid CLI usage, missing target path, bad config, or no scannable files
"""

from __future__ import annotations

import argparse
import dataclasses
import errno
import json
import math
import os
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Mapping, Sequence
from urllib.parse import unquote

if __package__ in (None, ""):
    # Allow direct execution via `python3 tools/neural_wars_pipeline/canon_continuity_qc.py`
    _pkg_parent = str(Path(__file__).resolve().parents[2])
    if _pkg_parent not in sys.path:
        sys.path.insert(0, _pkg_parent)
    from tools.neural_wars_pipeline import CANON_VERSION, canon_lint, shortform_assembler
else:
    from . import CANON_VERSION, canon_lint, shortform_assembler

TOOL_NAME = "neural-wars-canon-continuity-qc"
TOOL_VERSION = "1.0.0"
SCHEMA_VERSION = "1.0.0"

DEFAULT_EXTENSIONS = (".json", ".srt", ".md", ".txt")
VALID_ASPECT_RATIOS = frozenset({"16:9", "9:16", "2.39:1"})

DEFAULT_MIN_SHOT_DURATION_S = 0.5
DEFAULT_MAX_SHOT_DURATION_S = 15.0
DEFAULT_MAX_SCENE_DURATION_S = 120.0
DEFAULT_WARN_WPM = 160.0
DEFAULT_MAX_WPM = 180.0
TIME_EPSILON_S = 1e-3

CATEGORIES = ("canon", "continuity", "audio_sync", "hygiene", "schema")


# ---------------------------------------------------------------------------
# Data models & configuration
# ---------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class QcConfig:
    strict: bool = False
    min_shot_duration_s: float = DEFAULT_MIN_SHOT_DURATION_S
    max_shot_duration_s: float = DEFAULT_MAX_SHOT_DURATION_S
    max_scene_duration_s: float = DEFAULT_MAX_SCENE_DURATION_S
    warn_wpm: float = DEFAULT_WARN_WPM
    max_wpm: float = DEFAULT_MAX_WPM
    check_assets_exist: bool = False
    base_dir: Path | None = None
    world_tokens: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        for fname in (
            "min_shot_duration_s",
            "max_shot_duration_s",
            "max_scene_duration_s",
            "warn_wpm",
            "max_wpm",
        ):
            val = getattr(self, fname)
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or val <= 0:
                raise ValueError(f"QcConfig.{fname} must be a finite positive number (got {val!r}).")
        if self.min_shot_duration_s > self.max_shot_duration_s:
            raise ValueError(
                f"QcConfig.min_shot_duration_s ({self.min_shot_duration_s}) "
                f"exceeds max_shot_duration_s ({self.max_shot_duration_s})."
            )
        if self.warn_wpm > self.max_wpm:
            raise ValueError(
                f"QcConfig.warn_wpm ({self.warn_wpm}) exceeds max_wpm ({self.max_wpm})."
            )


@dataclasses.dataclass(frozen=True)
class QcFinding:
    file: str
    category: str  # canon | continuity | audio_sync | hygiene | schema
    rule_id: str
    severity: str  # error | warning
    message: str
    shot_id: str = ""
    location: str = ""
    line: int = 0
    match: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "file": self.file,
            "category": self.category,
            "rule_id": self.rule_id,
            "severity": self.severity,
            "shot_id": self.shot_id,
            "location": self.location,
            "line": self.line,
            "message": self.message,
            "match": self.match,
        }


@dataclasses.dataclass
class AuditReport:
    findings: list[QcFinding]
    files_scanned: int
    shots_audited: int
    cues_audited: int
    strict: bool

    @property
    def error_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "error")

    @property
    def warning_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "warning")

    @property
    def passed(self) -> bool:
        if self.error_count > 0:
            return False
        if self.strict and self.warning_count > 0:
            return False
        return True

    def summary_by_category(self) -> dict[str, dict[str, int]]:
        summary = {cat: {"errors": 0, "warnings": 0} for cat in CATEGORIES}
        for f in self.findings:
            bucket = summary.setdefault(f.category, {"errors": 0, "warnings": 0})
            if f.severity == "error":
                bucket["errors"] += 1
            else:
                bucket["warnings"] += 1
        return summary

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "tool": TOOL_NAME,
            "tool_version": TOOL_VERSION,
            "canon_version": CANON_VERSION,
            "strict": self.strict,
            "status": "pass" if self.passed else "fail",
            "files_scanned": self.files_scanned,
            "shots_audited": self.shots_audited,
            "cues_audited": self.cues_audited,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "summary_by_category": self.summary_by_category(),
            "findings": [f.to_dict() for f in self.findings],
        }


# ---------------------------------------------------------------------------
# Regex & canon constants
# ---------------------------------------------------------------------------

# Canon v7.1: Kora's surname is Vega, NEVER Chen
KORA_CHEN_RE = re.compile(r"\bkora(?:[\s\-_]+chen|chen)\b", re.IGNORECASE)
KORA_NAME_NEGATION_RE = re.compile(
    r"\b(?:never|not|no|avoid|forbid(?:s|den)?|instead\s+of|rather\s+than|nunca|"
    r"do\s+not|don't)\s+"
    r"(?:(?:be|use|write|say|called|named|call(?:\s+her)?|refer\s+to(?:\s+her)?\s+as)\s+)?"
    r"(?:[\"'(]\s*)?$",
    re.IGNORECASE,
)

# Anchored negation prefix immediately preceding a sister/sibling/brother match
_KORA_REL_NEGATION_PREFIX_RE = re.compile(
    r"\b(?:never|not|no\s+es|no\s+son|nunca|neither|nor|rather\s+than|instead\s+of|"
    r"do\s+not|don't|avoid|forbid(?:s|den)?|no)\s+"
    r"(?:(?:be|is|are|refer\s+to|describe|call|make|depict|portray)\s+)?"
    r"(?:(?:kora(?:\s+vega)?|mileo(?:\s+chen)?|her|him|them)\s+)?"
    r"(?:(?:as|to\s+be)\s+)?"
    r"(?:(?:a|an|his|her|their|su|la|el|mileo(?:\s+chen)?'s|kora(?:\s+vega)?'s)\s+)?"
    r"(?:(?:biological|estranged|younger|older|little|twin|half-|step-)\s*){0,2}$",
    re.IGNORECASE,
)

# Extended reverse-brother phrasing supplementing canon_lint.KORA_BROTHER_MILEO_RE
KORA_BROTHER_MILEO_EXTRA_RE = re.compile(
    r"\b(?:"
    r"kora(?:[\s\-]+vega)?'s\s+(?:older\s+|younger\s+|little\s+|estranged\s+)?brother\s*(?:,|\bis\b)\s*mileo(?:\s+chen)?|"
    r"mileo(?:\s+chen)?\s*(?:,\s*kora(?:[\s\-]+vega)?'s\s+(?:older\s+|younger\s+|little\s+)?brother\b|"
    r"is\s+kora(?:[\s\-]+vega)?'s\s+(?:older\s+|younger\s+|little\s+|estranged\s+)?brother\b)"
    r")",
    re.IGNORECASE,
)

# Extra brand-separation pattern handling underscore-joined identifiers & case-insensitive $sol
EXTRA_BRAND_SEPARATION_CI_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"goal[\s\-_]*chain|solana|web[\s\-_]?3(?:\.0)?|"
    r"crypto(?:currency|currencies|wallet|wallets|asset|assets)?|"
    r"blockchain(?:s)?|nfts?|devnet|mainnet|testnet|"
    r"on[\s\-_]?chain|off[\s\-_]?chain|"
    r"memecoin(?:s)?|stablecoin(?:s)?|altcoin(?:s)?|airdrop(?:s)?|"
    r"smart[\s\-_]?contract(?:s)?|play[\s\-_]?to[\s\-_]?earn"
    r")(?![A-Za-z0-9])|"
    r"\$sol(?![A-Za-z0-9])",
    re.IGNORECASE,
)

# Stale 2025/2026 (and non-2027) launch/release dates & exact dates
_MONTHS_EN_CI = (
    r"Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|"
    r"Nov(?:ember)?|Dec(?:ember)?"
)
_MONTHS_ES = (
    r"enero|febrero|marzo|abril|mayo|junio|julio|agosto|"
    r"septiembre|setiembre|octubre|noviembre|diciembre"
)
_DAY_NUM = r"(?:3[01]|[12]\d|0?[1-9])(?:st|nd|rd|th)?"
_NON_DATE_UNITS = (
    r"(?!\s*(?:million|thousand|hundred|percent|%|chapters?|days?|years?|"
    r"months?|minutes?|hours?|words?|miles?|meters?|px|hz|times?)\b)"
)

LAUNCH_DATE_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Stale 2025/2026/2028/2029 release/launch/edition claims (EN & ES, incl. past tense & colon/dash)
    re.compile(
        r"\b(?:2025|2026|2028|2029)\s+"
        r"(?:release|launch|edition|waitlist|debut|drop|pub(?:lication|lishing)?|"
        r"premiere|trailer|lanzamiento|estreno|edicion)\b|"
        r"\b(?:releas(?:e|es|ed|ing)|launch(?:es|ed|ing)?|coming|out|drops?|dropped|"
        r"debut(?:s|ed|ing)?|arriving|available|publish(?:es|ing|ed)?|waitlist|edition|"
        r"premiere|lanzamiento|estreno|sale|publicacion)\s*(?:[:\-]\s*|\s+)"
        r"(?:in\s+|en\s+|for\s+|para\s+|on\s+)?(?:2025|2026|2028|2029)\b",
        re.IGNORECASE,
    ),
    # Quarter, half-year, or season + 2025..2029 (either order)
    re.compile(
        r"\b(?:Q[1-4]|H[12]|spring|summer|fall|autumn|winter|"
        r"primavera|verano|otono|invierno)[\s\-]+202[5-9]\b|"
        r"\b202[5-9][\s\-]+(?:Q[1-4]|H[12])\b|"
        r"\b(?:early|mid|late)[\s\-]+(?:2025|2026|2028|2029)\b",
        re.IGNORECASE,
    ),
    # Month + day (+ optional year 2025..2029)
    re.compile(
        rf"\b(?:{_MONTHS_EN_CI})\.?\s+{_DAY_NUM}{_NON_DATE_UNITS}(?:\s*,?\s*202[5-9])?\b",
        re.IGNORECASE,
    ),
    re.compile(
        rf"\bMay\.?\s+{_DAY_NUM}{_NON_DATE_UNITS}(?:\s*,?\s*202[5-9])?\b"
    ),
    re.compile(
        rf"\bmay\.?\s+{_DAY_NUM}\s*,?\s*202[5-9]\b",
        re.IGNORECASE,
    ),
    # Day-first English
    re.compile(
        rf"\b{_DAY_NUM}\s+(?:of\s+)?(?:{_MONTHS_EN_CI}|May)\.?(?:\s*,?\s*202[5-9])?\b",
        re.IGNORECASE,
    ),
    # Month + year 2025..2029
    re.compile(
        rf"\b(?:{_MONTHS_EN_CI}|May)\.?\s*,?\s*202[5-9]\b",
        re.IGNORECASE,
    ),
    # Spanish day + month / month + year
    re.compile(
        rf"\b{_DAY_NUM}\s+de\s+(?:{_MONTHS_ES})(?:\s+(?:de\s+)?202[5-9])?\b",
        re.IGNORECASE,
    ),
    re.compile(
        rf"\b(?:{_MONTHS_ES})\s+(?:de\s+)?202[5-9]\b",
        re.IGNORECASE,
    ),
    # ISO YYYY-MM or YYYY-MM-DD in 2025..2029
    re.compile(r"\b202[5-9][\-/.](?:0[1-9]|1[0-2])(?:[\-/.](?:0[1-9]|[12]\d|3[01]))?\b"),
    # Slash/dash/dot dates ending in 2025..2029
    re.compile(
        r"\b(?:0?[1-9]|[12]\d|3[01])[/\-.](?:0?[1-9]|1[0-2])[/\-.]202[5-9]\b|"
        r"\b(?:0?[1-9]|1[0-2])[/\-.](?:0?[1-9]|[12]\d|3[01])[/\-.]202[5-9]\b"
    ),
)

# Extra visual character-lock drift patterns supplementing canon_lint
EXTRA_VISUAL_LOCK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "Kora Vega has NO cybernetic ear implant or glowing earpiece",
        re.compile(
            r"\bkora(?:\s+vega)?\b(?:(?!\b(?:mileo|sierra|okafor|riv)\b)[^.;\n]){0,90}"
            r"\b(?:cybernetic\s+ear\s+implant|glowing\s+ear(?:piece|\s+hardware)|metal\s+ear\s+implant)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Kora Vega has NO cheek or forehead scar (only fibrous ridge behind RIGHT ear)",
        re.compile(
            r"\bkora(?:\s+vega)?\b(?:(?!\b(?:mileo|sierra|okafor|riv)\b)[^.;\n]){0,80}"
            r"\b(?:cheek|forehead)\s+scar\b|"
            r"\bkora(?:\s+vega)?\b(?:(?!\b(?:mileo|sierra|okafor|riv)\b)[^.;\n]){0,80}"
            r"\bscar\s+(?:on|across)\s+(?:her\s+)?(?:left\s+|right\s+)?(?:cheek|forehead)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Mileo's Serpent Coil must NEVER glow while wearing the pre-cut Level-7 regulation tunic",
        re.compile(
            r"\blevel[\s\-]*7\b[^.;\n]{0,80}\b(?:serpent(?:'s)?\s+coil|bioluminescen\w*\s+coil|glowing\s+coil)\b|"
            r"\b(?:serpent(?:'s)?\s+coil|bioluminescen\w*\s+coil|glowing\s+coil)\b[^.;\n]{0,80}\blevel[\s\-]*7\b[^.;\n]{0,30}\btunic\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Positive request for forbidden visual text/HUD/watermark overlay in frame",
        re.compile(
            r"\b(?:visible|readable|prominent|glowing|large|bold)\s+"
            r"(?:HUD\s+text|watermark|signage|logo|faction\s+label|on-?screen\s+text|subtitles?)\b",
            re.IGNORECASE,
        ),
    ),
)

# Chapter count patterns (canon v7.1 = 15 chapters + epilogue)
CHAPTER_COUNT_TOTAL_RE = re.compile(
    r"\b(?P<count>\d{1,3}|zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|"
    r"twelve|thirteen|fourteen|sixteen|seventeen|eighteen|nineteen|twenty|"
    r"cero|diez|once|doce|trece|catorce|dieciseis|diecisiete|dieciocho|diecinueve|veinte)"
    r"(?:[\s\-]+)(?:chapters?|capitulos?)\b",
    re.IGNORECASE,
)
CHAPTER_KEY_COUNT_RE = re.compile(
    r"\b(?:total\s+)?(?:chapters|capitulos)\s*[:=]\s*(?P<count>\d{1,3})\b",
    re.IGNORECASE,
)
CHAPTER_TOTAL_CONTEXT_RE = re.compile(
    r"\b(?:has|have|contains?|features?|includes?|spans?|total(?:s|ing)?|of|"
    r"a|an|the|book|novel|thriller|trilogy|fractured\s+code|edition|tiene|consta\s+de)\s+$",
    re.IGNORECASE,
)
CHAPTER_OVERFLOW_RE = re.compile(
    r"\b(?:chapter|ch\.?|capitulo|cap\.?)\s*#?\s*"
    r"(?:1[6-9]|[2-9]\d|\d{3,}|sixteen|seventeen|eighteen|nineteen|twenty|"
    r"dieciseis|diecisiete|dieciocho|diecinueve|veinte)\b",
    re.IGNORECASE,
)
EPILOGUE_DRIFT_RE = re.compile(
    r"\b(?:(?:15|fifteen|quince)\s+(?:chapters|capitulos)[^.;\n]{0,24}"
    r"(?:no\s+epilogue|without\s+(?:an?\s+)?epilogue|sin\s+epilogo|"
    r"(?:[2-9]|two|three|dos|tres)\s+epilogues?)|"
    r"(?:[2-9]|two|three|dos|tres)\s+epilogues)\b",
    re.IGNORECASE,
)
_WORD_NUM_MAP: dict[str, int] = {
    "zero": 0, "cero": 0,
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20, "diez": 10, "once": 11, "doce": 12, "trece": 13,
    "catorce": 14, "quince": 15, "dieciseis": 16, "diecisiete": 17, "dieciocho": 18,
    "diecinueve": 19, "veinte": 20,
}

# Aspect ratio extraction
RATIO_TOKEN_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)\b")
ANAMORPHIC_239_RE = re.compile(r"\banamorphic\s+2\.39\b|^2\.39$", re.IGNORECASE)

# Lighting cue recognition inside image prompts when shot omits explicit lighting key
LIGHTING_CUE_RE = re.compile(
    r"\b(?:chiaroscuro|lighting|lit|key\s+light|fill\s+light|rim\s+light|backlight|"
    r"practical(?:s|\s+light|\s+key)?|filament|sodium|amber\s+light|neon|"
    r"skylight|daylight|moonlight|sunset|dawn|dusk|spotlight|searchlight|"
    r"bioluminescen\w*|volumetric\s+(?:fog|haze|light|shafts)|shadow(?:s|ed)?|"
    r"lamp(?:s)?|glow(?:ing|s)?|mauve\s+afternoon|overcast|fluorescent|"
    r"lut_[a-z0-9_]+)\b",
    re.IGNORECASE,
)

# Shot ID sequential parsing: prefix + trailing integer
SHOT_ID_SEQ_RE = re.compile(r"^(?P<prefix>.*?)(?P<num>\d+)$")

# Template placeholder & unfinished marker detection
MUSTACHE_PLACEHOLDER_RE = re.compile(r"\{\{[^{}\n]*\}\}")
ENV_PLACEHOLDER_RE = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_.-]*\}")
TODO_UPPER_RE = re.compile(r"\b(?:TODO|FIXME)\b")
TODO_MARKED_RE = re.compile(
    r"(?:[\[(<]\s*(?:todo|fixme)\s*[\])>]|(?:^|[\s#/])(?:todo|fixme)\s*:)",
    re.IGNORECASE,
)
TBD_RE = re.compile(r"\b(?:TBD|TBC)\b", re.IGNORECASE)

# Asset path field names in JSON manifests
SINGLE_PATH_KEYS = frozenset({
    "path",
    "file",
    "file_path",
    "filepath",
    "src",
    "asset",
    "asset_path",
    "image_path",
    "video_path",
    "audio_path",
    "audio_bed",
    "audio_file",
    "voiceover_path",
    "vo_path",
    "caption_path",
    "captions_path",
    "srt_path",
    "subtitle_path",
    "render_path",
    "seed_path",
    "source_path",
    "wardrobe_doc",
    "lock_sheet",
    "lock_sheet_path",
    "reference_image",
    "ref_image",
    "ref_path",
    "subtitle_file",
    "srt_file",
    "storyboard_path",
    "manifest_path",
    "output_path",
    "refs_dir",
    "last_qc",
    "png",
    "mp4",
    "wav",
    "mp3",
    "poster",
    "poster_src",
    "thumbnail",
    "thumb",
    "hook_font",
})
LIST_PATH_KEYS = frozenset({
    "reference_images",
    "ref_images",
    "ref_paths",
    "asset_paths",
    "media_paths",
    "audio_files",
    "files",
})

# Internal metadata timestamp keys that should NOT trigger public launch-date checks
TIMESTAMP_META_KEYS = frozenset({
    "updated_at",
    "created_at",
    "generated_at",
    "last_attempt_at",
    "timestamp",
    "reviewed_at",
    "rendered_at",
    "approved",
    "source",
    "source_path",
    "notes",  # checked separately for canon except internal date stamps? Wait: check notes for Kora/brand/placeholders, allow audit dates inside notes only? Let's be explicit below.
})
EXPLICIT_LAUNCH_DATE_KEYS = frozenset({
    "launch_date",
    "release_date",
    "launch_year",
    "release_year",
    "publish_date",
    "pub_date",
    "target_launch",
    "target_release",
})
EXPLICIT_CHAPTER_COUNT_KEYS = frozenset({
    "chapter_count",
    "total_chapters",
    "num_chapters",
    "chapters_count",
})

# Wardrobe transition & canonical garment classification
WARDROBE_TRANSITION_RE = re.compile(
    r"\b(?:transition|rips?\s+off|tears?\s+off|discards?|casts?\s+off|"
    r"changes?\s+into|puts?\s+on|dons?|removes?|sheds?|disguise(?:s|d)?\s+in|"
    r"strips?\s+off|swaps?\s+into)\b|→|->",
    re.IGNORECASE,
)
LOCATION_TRANSITION_RE = re.compile(
    r"\b(?:exits?\s+into|enters?|descends?\s+into|ascends?\s+into|climbs?\s+(?:out|into|up|down)|"
    r"crosses?\s+into|steps?\s+into|opens?\s+(?:hatch|door|grate)\s+into|"
    r"arrives?\s+at|emerges?\s+(?:into|at|onto)|moves?\s+into|runs?\s+into|"
    r"sprint(?:s|ing)?\s+into|leads?\s+into|breach(?:es|ing)?\s+into|"
    r"through\s+the\s+(?:hatch|threshold|grate|door|portal)|"
    r"cut\s+to|hard\s+cut|scene\s+cut|flashback|time\s+skip|meanwhile|elsewhere)\b",
    re.IGNORECASE,
)

WARDROBE_COSTUME_CLASSES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("level_7_tunic", re.compile(r"\b(?:pre[\s\-]*cut|wardrobe\s+on|\bon\b\s*\(pre-cut\)|level[\s\-]*7|gray\s+regulation\s+(?:utility\s+)?tunic|regulation\s+tunic)\b", re.IGNORECASE)),
    ("sanitation_jumpsuit", re.compile(r"\b(?:sanitation\s+(?:jumpsuit|overlay|workwear|suit|uniform)|environmental\s+sanitation|workwear\s+overlay|jumpsuit)\b", re.IGNORECASE)),
    ("after_cut_underlayer", re.compile(r"\b(?:after[\s\-]*cut|post[\s\-]*cut|dark\s+(?:practical\s+)?underlayer|after\s*\+\s*coil)\b", re.IGNORECASE)),
    ("copper_vest", re.compile(r"\b(?:copper(?:[\s\-]+(?:bronze|gold))?\s+(?:tactical\s+)?vest|street/copper|street/resistance\s+copper|kora\s+copper)\b", re.IGNORECASE)),
    ("sierra_leather", re.compile(r"\b(?:weathered\s+leather\s+jacket|sierra\s+tactical|black\s+combat\s+pants)\b", re.IGNORECASE)),
    ("medic_apron", re.compile(r"\b(?:field[\s\-]*medic\s+apron|stained\s+(?:field[\s\-]*medic\s+)?apron|medical\s+coat)\b", re.IGNORECASE)),
    ("tech_layers", re.compile(r"\b(?:grease[\s\-]*stained\s+tech|tech\s+layers)\b", re.IGNORECASE)),
    ("formal_attire", re.compile(r"\b(?:tuxedo|evening\s+gown|formal\s+(?:suit|dress|gown)|ballgown|ceremonial\s+robe)\b", re.IGNORECASE)),
    ("armor_suit", re.compile(r"\b(?:exo[\s\-]*suit|mech\s+armor|plate\s+armor|hazmat\s+suit)\b", re.IGNORECASE)),
)

# Non-garment stop words ignored when comparing free-prose wardrobe_ref tokens
WARDROBE_STOP_WORDS = frozenset({
    "mileo", "chen", "kora", "vega", "sierra", "catalano", "marcus", "okafor",
    "dr", "riv", "the", "architect", "and", "with", "over", "under", "in", "on",
    "of", "for", "a", "an", "to", "n", "a", "same", "base", "frozen", "marker",
    "coil", "serpent", "bone", "conduction", "shock", "pistol", "scar", "prop",
    "wardrobe", "ref", "street", "resistance", "tactical",
})

# Location stop words for free-prose overlap
LOCATION_STOP_WORDS = frozenset({
    "the", "of", "in", "at", "on", "to", "from", "into", "near", "by", "and",
    "with", "under", "over", "approach", "mouth", "threshold", "interior",
    "exterior", "night", "day", "afternoon", "morning", "pov", "area",
})

# Character name aliases -> canonical WORLD_TOKENS character ID
CHAR_ALIAS_MAP: dict[str, str] = {
    "mileo": "mileo_chen",
    "mileo chen": "mileo_chen",
    "mileo_chen": "mileo_chen",
    "kora": "kora_vega",
    "kora vega": "kora_vega",
    "kora_vega": "kora_vega",
    "kora chen": "kora_vega",
    "kora_chen": "kora_vega",
    "sierra": "sierra_catalano",
    "sierra catalano": "sierra_catalano",
    "sierra_catalano": "sierra_catalano",
    "okafor": "okafor",
    "dr. marcus okafor": "okafor",
    "dr marcus okafor": "okafor",
    "marcus okafor": "okafor",
    "riv": "riv",
    "the architect": "the_architect",
    "architect": "the_architect",
    "the_architect": "the_architect",
}

SYNTHETIC_VOICE_VALUES = frozenset({
    "ai", "ai_voice", "synthetic", "synthesized", "tts", "elevenlabs", "openai_tts",
    "cloned", "voice_clone", "neural_tts", "bot", "playht", "murf", "cartesia", "coqui", "bark",
})
SYNTHETIC_VOICE_RE = re.compile(
    r"(?:^|[\s_\-/:.])(?:ai|ai[\s_\-]+voice|synthetic|synthesized|tts|elevenlabs|"
    r"openai[\s_\-]*tts|cloned|voice[\s_\-]*clone|neural[\s_\-]*tts|"
    r"play[\s_\-.]*ht|murf|cartesia|coqui|bark|bot)(?:$|[\s_\-/:.\d])",
    re.IGNORECASE,
)
VOICE_META_KEYS = (
    "voice_type",
    "voice_source",
    "tts_engine",
    "voice_mode",
    "voice_engine",
    "narrator_type",
    "audio_source",
)
NON_HTTP_URI_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]{1,}:")
NO_LOCATION_TRANSITION_VALUES = frozenset({
    "", "none", "false", "no", "continuous", "same", "same_location", "match",
})

# Markdown local asset link patterns (inline incl. angle-brackets/spaces & reference definitions)
MD_LINK_RE = re.compile(
    r"!?\[[^\]]*\]\(\s*(?:<([^>\n]+)>|([^)\s]+))(?:\s+[\"'][^\"']*[\"'])?\s*\)"
)
MD_REF_LINK_RE = re.compile(
    r"^[ ]{0,3}\[[^\]]+\]:[ \t]*(?:<([^>\n]+)>|([^\s]+))",
    re.MULTILINE,
)

# Unicode confusable / homoglyph, zero-width, dash, and space normalization tables
_ZERO_WIDTH_CHARS = frozenset({
    "\u00ad", "\u200b", "\u200c", "\u200d", "\u2060", "\ufeff",
})
_UNICODE_DASHES = frozenset({
    "\u2010", "\u2011", "\u2012", "\u2013", "\u2014", "\u2015",
    "\u2212", "\ufe58", "\ufe63", "\uff0d",
})
_UNICODE_SPACES = frozenset({
    "\u00a0", "\u1680", "\u2000", "\u2001", "\u2002", "\u2003", "\u2004",
    "\u2005", "\u2006", "\u2007", "\u2008", "\u2009", "\u200a",
    "\u202f", "\u205f", "\u3000",
})
_HOMOGLYPH_MAP: dict[str, str] = {
    # Cyrillic Latin-confusables
    "\u0410": "A", "\u0412": "B", "\u0415": "E", "\u041a": "K", "\u041c": "M",
    "\u041d": "H", "\u041e": "O", "\u0420": "P", "\u0421": "C", "\u0422": "T",
    "\u0425": "X", "\u0406": "I", "\u0405": "S", "\u0408": "J",
    "\u0430": "a", "\u0435": "e", "\u043a": "k", "\u043e": "o", "\u0440": "p",
    "\u0441": "c", "\u0443": "y", "\u0445": "x", "\u0456": "i", "\u0455": "s",
    "\u0458": "j", "\u0501": "d",
    # Greek Latin-confusables
    "\u0391": "A", "\u0392": "B", "\u0395": "E", "\u0396": "Z", "\u0397": "H",
    "\u0399": "I", "\u039a": "K", "\u039c": "M", "\u039d": "N", "\u039f": "O",
    "\u03a1": "P", "\u03a4": "T", "\u03a5": "Y", "\u03a7": "X",
    "\u03b1": "a", "\u03b5": "e", "\u03b9": "i", "\u03ba": "k", "\u03bd": "v",
    "\u03bf": "o", "\u03c1": "p", "\u03c4": "t", "\u03c7": "x",
}


def _fold_canon_text_with_map(text: str) -> tuple[str, list[int]]:
    """Fold accents, Unicode dashes/spaces, zero-width chars, fullwidth, and homoglyphs."""
    folded_chars: list[str] = []
    index_map: list[int] = []
    for orig_idx, ch in enumerate(text):
        if ch in _ZERO_WIDTH_CHARS:
            continue
        if ch in _UNICODE_DASHES:
            folded_chars.append("-")
            index_map.append(orig_idx)
            continue
        if ch in _UNICODE_SPACES:
            folded_chars.append(" ")
            index_map.append(orig_idx)
            continue
        if ch in ("\u2018", "\u2019", "\u02bc"):
            folded_chars.append("'")
            index_map.append(orig_idx)
            continue
        if ch in ("\u201c", "\u201d"):
            folded_chars.append('"')
            index_map.append(orig_idx)
            continue
        mapped = _HOMOGLYPH_MAP.get(ch)
        if mapped is not None:
            folded_chars.append(mapped)
            index_map.append(orig_idx)
            continue
        if ord(ch) < 128:
            folded_chars.append(ch)
            index_map.append(orig_idx)
            continue
        compat = unicodedata.normalize("NFKC", ch)
        for cch in compat:
            if cch in _ZERO_WIDTH_CHARS:
                continue
            if cch in _UNICODE_DASHES:
                folded_chars.append("-")
                index_map.append(orig_idx)
                continue
            if cch in _UNICODE_SPACES:
                folded_chars.append(" ")
                index_map.append(orig_idx)
                continue
            hm = _HOMOGLYPH_MAP.get(cch)
            if hm is not None:
                folded_chars.append(hm)
                index_map.append(orig_idx)
                continue
            decomp = unicodedata.normalize("NFD", cch)
            for dch in decomp:
                if unicodedata.category(dch) != "Mn":
                    folded_chars.append(dch)
                    index_map.append(orig_idx)
    index_map.append(len(text))
    return "".join(folded_chars), index_map

# Timecode parsing: HH:MM:SS[,.]mmm or MM:SS([,.]mmm)?
TIMECODE_HMS_RE = re.compile(
    r"^(?P<h>\d{1,2}):(?P<m>[0-5]\d):(?P<s>[0-5]\d)(?:[,.](?P<ms>\d{1,3}))?$"
)
TIMECODE_MS_RE = re.compile(
    r"^(?P<m>\d{1,3}):(?P<s>[0-5]\d)(?:[,.](?P<ms>\d{1,3}))?$"
)


# ---------------------------------------------------------------------------
# Low-level utility helpers
# ---------------------------------------------------------------------------

def _normalize_char_id(raw: str) -> str:
    cleaned = re.sub(r"\s+", " ", raw.strip()).lower()
    return CHAR_ALIAS_MAP.get(cleaned, re.sub(r"[^a-z0-9]+", "_", cleaned).strip("_"))


def _parse_finite_number(val: Any) -> float | None:
    if isinstance(val, bool) or val is None or isinstance(val, (list, dict)):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def parse_timecode_seconds(raw: Any) -> float | None:
    """Parse numeric seconds or `HH:MM:SS,mmm` / `HH:MM:SS.mmm` / `MM:SS.mmm` string."""
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, (int, float)):
        num = float(raw)
        return num if math.isfinite(num) else None
    if not isinstance(raw, str):
        return None
    s = raw.strip()
    if not s:
        return None
    m_hms = TIMECODE_HMS_RE.fullmatch(s)
    if m_hms:
        ms_raw = m_hms.group("ms") or "0"
        ms = int(ms_raw.ljust(3, "0"))
        return (
            int(m_hms.group("h")) * 3600.0
            + int(m_hms.group("m")) * 60.0
            + int(m_hms.group("s"))
            + ms / 1000.0
        )
    m_ms = TIMECODE_MS_RE.fullmatch(s)
    if m_ms:
        ms_raw = m_ms.group("ms") or "0"
        ms = int(ms_raw.ljust(3, "0"))
        return int(m_ms.group("m")) * 60.0 + int(m_ms.group("s")) + ms / 1000.0
    # Plain numeric string (reject Python numeric underscores like "1_000")
    if "_" in s:
        return None
    try:
        num = float(s)
        return num if math.isfinite(num) else None
    except ValueError:
        return None


def _count_words(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9\u00C0-\u024F]+(?:['\u2019-][A-Za-z0-9\u00C0-\u024F]+)*", text))


def _line_for_offset(text: str, offset: int) -> int:
    return text.count("\n", 0, max(0, offset)) + 1


def _find_json_line(
    lines: Sequence[str],
    needle: str,
    start_idx: int = 0,
    key: str = "",
) -> int:
    if not needle and not key:
        return 1
    candidates: list[str] = []
    if needle:
        first_line = needle.splitlines()[0]
        if first_line:
            candidates.append(first_line)
            if len(first_line) > 64:
                candidates.append(first_line[:64])
    key_token = f'"{key}"' if key else ""

    # Pass 1: exact match (with optional key filter) from start_idx onward, then wrap
    for cand in candidates:
        if key_token:
            for i in range(start_idx, len(lines)):
                if key_token in lines[i] and cand in lines[i]:
                    return i + 1
            for i in range(0, min(start_idx, len(lines))):
                if key_token in lines[i] and cand in lines[i]:
                    return i + 1
        for i in range(start_idx, len(lines)):
            if cand in lines[i]:
                return i + 1
        for i in range(0, min(start_idx, len(lines))):
            if cand in lines[i]:
                return i + 1
    if key_token:
        for i in range(start_idx, len(lines)):
            if key_token in lines[i]:
                return i + 1
    return 1


def _extract_aspect_ratios(raw: str) -> tuple[list[str], list[str]]:
    """Return (valid_normalized_ratios, invalid_ratios) found in raw text."""
    valid: list[str] = []
    invalid: list[str] = []
    for m in RATIO_TOKEN_RE.finditer(raw):
        norm = f"{m.group(1)}:{m.group(2)}"
        if norm in VALID_ASPECT_RATIOS:
            valid.append(norm)
        else:
            invalid.append(norm)
    if ANAMORPHIC_239_RE.search(raw.strip()):
        if "2.39:1" not in valid:
            valid.append("2.39:1")
    return valid, invalid


# ---------------------------------------------------------------------------
# Pillar A: Canon v7.1 & Character Lock checks
# ---------------------------------------------------------------------------

def _is_kora_rel_negated(folded: str, match_start: int) -> bool:
    """Return True only when the clause immediately preceding match_start negates this match."""
    raw_pre = folded[max(0, match_start - 90) : match_start]
    # Split at sentence boundaries and contrast pivots so an earlier negation
    # (e.g. "Mileo has no brother, only his sister Kora" or "Sierra is not a sister. Kora is ...")
    # cannot mask a subsequent affirmative relation violation.
    clause = re.split(
        r"[.!?\n;]+|,\s*(?:only|but|yet|while|whereas|instead|actually|really)\b",
        raw_pre,
        flags=re.IGNORECASE,
    )[-1]
    return bool(_KORA_REL_NEGATION_PREFIX_RE.search(clause))


def _check_kora_relation_hardened(
    file_label: str,
    text: str,
    folded: str,
    index_map: Sequence[int],
    *,
    location: str,
    shot_id: str,
    base_line: int,
) -> list[QcFinding]:
    """Check Kora Vega relationship canon (partner, never sister/sibling) with scoped negation."""
    findings: list[QcFinding] = []
    seen_spans: set[tuple[int, int]] = set()

    def _emit(start: int, end: int, msg_suffix: str) -> None:
        span = (start, end)
        if any(s <= start and end <= e for s, e in seen_spans):
            return
        seen_spans.add(span)
        o_start = index_map[start]
        o_end = index_map[end]
        if o_end <= o_start:
            o_end = min(len(text), o_start + 1)
        orig_match = text[o_start:o_end]
        rel_line = _line_for_offset(text, o_start)
        findings.append(
            QcFinding(
                file=file_label,
                category="canon",
                rule_id="CANON-KORA-RELATION",
                severity="error",
                message=f"Kora Vega relationship drift ('{orig_match}'): {msg_suffix}",
                shot_id=shot_id,
                location=location,
                line=base_line + rel_line - 1,
                match=orig_match,
            )
        )

    for m in canon_lint.SISTER_TERM_RE.finditer(folded):
        start, end = m.span()
        ctx_start = max(0, start - 120)
        ctx_end = min(len(folded), end + 120)
        context = folded[ctx_start:ctx_end]

        rel_start = start - ctx_start
        before = context[:rel_start]
        after = context[rel_start:]
        if "\n\n" in before:
            before = before.split("\n\n")[-1]
        if "\n\n" in after:
            after = after.split("\n\n")[0]
        local_ctx = before + after

        if not canon_lint.KORA_CONTEXT_RE.search(local_ctx):
            continue

        # Reduce cross-sentence false positives when another named character is the subject
        # of the sentence containing 'sister' and Kora is NOT mentioned in that sentence.
        sent_before = re.split(r"[.!?](?:\s+|$)|\n", before)[-1]
        sent_after = re.split(r"[.!?](?:\s+|$)|\n", after)[0]
        same_sentence = sent_before + sent_after
        if not canon_lint.KORA_CONTEXT_RE.search(same_sentence) and canon_lint.OTHER_NAMED_SUBJECT_RE.search(same_sentence):
            continue

        if _is_kora_rel_negated(folded, start):
            continue

        _emit(start, end, "Kora Vega is Mileo Chen's PARTNER, never his sister/sibling.")

    for pat in (canon_lint.KORA_BROTHER_MILEO_RE, KORA_BROTHER_MILEO_EXTRA_RE):
        for m in pat.finditer(folded):
            start, end = m.span()
            if _is_kora_rel_negated(folded, start):
                continue
            _emit(start, end, "Kora Vega is Mileo Chen's PARTNER, never his sibling.")

    return findings


def _check_canon_text(
    file_label: str,
    text: str,
    *,
    location: str = "",
    shot_id: str = "",
    base_line: int = 1,
    check_dates: bool = True,
    check_film_locks: bool = True,
    check_stores: bool = True,
    check_chapter_counts: bool = True,
) -> list[QcFinding]:
    """Run Canon v7.1 text checks on a narrative/prompt/caption text block."""
    if not text or not text.strip():
        return []

    findings: list[QcFinding] = []
    folded, index_map = _fold_canon_text_with_map(text)

    def _add(rule_id: str, severity: str, msg: str, match_start: int, match_end: int) -> None:
        o_start, o_end = index_map[match_start], index_map[match_end]
        if o_end <= o_start:
            o_end = min(len(text), o_start + 1)
        orig_match = text[o_start:o_end]
        rel_line = _line_for_offset(text, o_start)
        findings.append(
            QcFinding(
                file=file_label,
                category="canon",
                rule_id=rule_id,
                severity=severity,
                message=msg,
                shot_id=shot_id,
                location=location,
                line=base_line + rel_line - 1,
                match=orig_match,
            )
        )

    # 1. Kora Vega relationship check (partner, NEVER sister/sibling; scoped negation)
    findings.extend(
        _check_kora_relation_hardened(
            file_label,
            text,
            folded,
            index_map,
            location=location,
            shot_id=shot_id,
            base_line=base_line,
        )
    )

    # 2. Kora Vega surname check (NEVER Kora Chen)
    for m in KORA_CHEN_RE.finditer(folded):
        pre = folded[max(0, m.start() - 56) : m.start()]
        if KORA_NAME_NEGATION_RE.search(pre):
            continue
        _add(
            "CANON-KORA-NAME",
            "error",
            "Canon character name drift: use 'Kora Vega' (Mileo's partner), NEVER 'Kora Chen'.",
            m.start(),
            m.end(),
        )

    # 3. Brand separation (ZERO GoalChain/Solana/crypto/token/web3)
    brand_spans: set[tuple[int, int]] = set()
    for pat in (
        canon_lint.BRAND_SEPARATION_CI_RE,
        canon_lint.BRAND_SEPARATION_CS_RE,
        EXTRA_BRAND_SEPARATION_CI_RE,
    ):
        for m in pat.finditer(folded):
            span = m.span()
            if any(s <= span[0] and span[1] <= e for s, e in brand_spans):
                continue
            brand_spans.add(span)
            o_start, o_end = index_map[span[0]], index_map[span[1]]
            if o_end <= o_start:
                o_end = min(len(text), o_start + 1)
            orig = text[o_start:o_end]
            _add(
                "CANON-BRAND-SEPARATION",
                "error",
                (
                    f"Brand-separation leak ('{orig}'): book/film narrative surfaces must have "
                    "ZERO GoalChain/Solana/crypto/token/web3 mentions."
                ),
                span[0],
                span[1],
            )

    # 4. Pre-v7 legacy names (Neo-Veridia, Eli Roth, Voice of the Void)
    for reason, pat in canon_lint.LEGACY_NAME_PATTERNS:
        for m in pat.finditer(folded):
            pre = folded[max(0, m.start() - 48) : m.start()]
            if canon_lint.LEGACY_NEGATION_RE.search(pre):
                continue
            orig = text[index_map[m.start()] : index_map[m.end()]]
            _add(
                "CANON-LEGACY-NAMES",
                "error",
                f"Deprecated pre-v7 canon term '{orig}': {reason}.",
                m.start(),
                m.end(),
            )

    # 5. Pricing consistency ($0.99 launch week / $3.99 regular)
    price_findings = canon_lint._check_pricing_rules(
        file_label, text, folded, index_map, text.splitlines(), None, {}
    )
    for pf in price_findings:
        findings.append(
            QcFinding(
                file=file_label,
                category="canon",
                rule_id="CANON-PRICING",
                severity="error",
                message=pf.message,
                shot_id=shot_id,
                location=location,
                line=base_line + pf.line - 1,
                match=pf.match,
            )
        )

    # 6. Stale 2025/2026 launch dates & exact dates (only '2027' in public text)
    if check_dates:
        seen_spans: set[tuple[int, int]] = set()
        for pat in LAUNCH_DATE_PATTERNS:
            for m in pat.finditer(folded):
                span = m.span()
                if any(s <= span[0] and span[1] <= e for s, e in seen_spans):
                    continue
                seen_spans.add(span)
                orig = text[index_map[span[0]] : index_map[span[1]]]
                _add(
                    "CANON-LAUNCH-DATE",
                    "error",
                    (
                        f"Forbidden/stale date '{orig}': public text must use '2027' only "
                        "(no stale 2025/2026 dates or exact launch dates)."
                    ),
                    span[0],
                    span[1],
                )

    # 7. Store / marketplace names
    if check_stores:
        for m in canon_lint.STORE_NAME_RE.finditer(folded):
            orig = text[index_map[m.start()] : index_map[m.end()]]
            _add(
                "CANON-NO-STORE-NAMES",
                "error",
                f"Store/marketplace name '{orig}' is forbidden on public book/film surfaces.",
                m.start(),
                m.end(),
            )

    # 8. Chapter count checks (15 chapters + epilogue)
    if check_chapter_counts:
        for m in CHAPTER_COUNT_TOTAL_RE.finditer(folded):
            tok = m.group("count").lower()
            val = int(tok) if tok.isdigit() else _WORD_NUM_MAP.get(tok, -1)
            if val == 15 or val < 0:
                continue
            pre = folded[max(0, m.start() - 40) : m.start()]
            has_total_ctx = bool(CHAPTER_TOTAL_CONTEXT_RE.search(pre))
            # Allow small relative counts ("3 chapters ago") or huge metaphorical counts ("100 chapters")
            # unless explicitly book-total phrased or hyphenated ("14-chapter thriller")
            is_hyphenated = "-" in m.group(0)
            if val < 5 and not (has_total_ctx or is_hyphenated):
                continue
            if val > 40 and not has_total_ctx:
                continue
            orig = text[index_map[m.start()] : index_map[m.end()]]
            _add(
                "CANON-CHAPTER-COUNT",
                "error",
                f"Wrong chapter count '{orig}': Fractured Code v7.1 canon is 15 chapters + epilogue.",
                m.start(),
                m.end(),
            )
        for m in CHAPTER_KEY_COUNT_RE.finditer(folded):
            val = int(m.group("count"))
            if val == 15:
                continue
            orig = text[index_map[m.start()] : index_map[m.end()]]
            _add(
                "CANON-CHAPTER-COUNT",
                "error",
                f"Wrong chapter count '{orig}': Fractured Code v7.1 canon is 15 chapters + epilogue.",
                m.start(),
                m.end(),
            )
        for m in CHAPTER_OVERFLOW_RE.finditer(folded):
            orig = text[index_map[m.start()] : index_map[m.end()]]
            _add(
                "CANON-CHAPTER-COUNT",
                "error",
                f"Out-of-range chapter reference '{orig}': Fractured Code v7.1 canon has 15 chapters + epilogue.",
                m.start(),
                m.end(),
            )
        for m in EPILOGUE_DRIFT_RE.finditer(folded):
            orig = text[index_map[m.start()] : index_map[m.end()]]
            _add(
                "CANON-CHAPTER-COUNT",
                "error",
                f"Epilogue count contradiction '{orig}': Fractured Code v7.1 canon is 15 chapters + epilogue.",
                m.start(),
                m.end(),
            )

    # 9. Visual character locks & banned prompt drift
    if check_film_locks:
        for label, pat in canon_lint.FILM_DRIFT_PATTERNS:
            for m in pat.finditer(folded):
                if canon_lint._is_negated(folded, m.start()):
                    continue
                orig = text[index_map[m.start()] : index_map[m.end()]]
                _add(
                    "CANON-VISUAL-DRIFT",
                    "error",
                    f"Banned visual/prompt drift ({label}): '{orig}'.",
                    m.start(),
                    m.end(),
                )

        for reason, pat in (
            *canon_lint.FILM_LOCK_DRIFT_PATTERNS,
            *EXTRA_VISUAL_LOCK_PATTERNS,
        ):
            for m in pat.finditer(folded):
                if canon_lint._is_negated(folded, m.start()):
                    continue
                matched_text = m.group(0)
                # Guard against attributing an outer character's traits to a character named
                # inside a possessive/parenthetical modifier (e.g. "Kora Vega (Mileo's partner), ... brown eyes").
                if re.match(
                    r"^(?:mileo|kora|sierra)(?:\s+\w+)?['’]s\s+(?:partner|ally|mentor|friend|colleague|contact)\b",
                    matched_text,
                    re.IGNORECASE,
                ) or (")" in matched_text and "(" not in matched_text):
                    continue
                # Only treat inline negation as suppressing the violation if it directly
                # modifies the offending trait (not an earlier unrelated clause like
                # "not behind her left ear, and wears a cybernetic ear implant").
                last_neg = None
                for nm in re.finditer(
                    r"\b(?:never|not|no|without|avoid)\b",
                    matched_text,
                    re.IGNORECASE,
                ):
                    last_neg = nm
                if last_neg is not None:
                    after_neg = matched_text[last_neg.end() :]
                    if not re.search(
                        r"[,;]\s*(?:and|but|with|wears?|shows?|has)\b|"
                        r"\b(?:and|but|with|wears?|shows?|has|featuring)\b",
                        after_neg,
                        re.IGNORECASE,
                    ) and len(after_neg) <= 44:
                        continue
                _add(
                    "CANON-CHAR-LOCK",
                    "error",
                    f"Character/visual lock contradiction: {reason}.",
                    m.start(),
                    m.end(),
                )

    return findings


def _check_ai_voice_fields(
    obj: Mapping[str, Any],
    *,
    file_label: str,
    location: str,
    shot_id: str = "",
    lines: Sequence[str] = (),
) -> list[QcFinding]:
    """Enforce zero synthetic/AI voiceover across scene, audio-manifest, shot, and cue dicts."""
    findings: list[QcFinding] = []
    loc_prefix = f"{location}." if location else ""

    for bkey in ("synthetic_voice", "ai_voice"):
        if obj.get(bkey) is True:
            findings.append(
                QcFinding(
                    file=file_label,
                    category="canon",
                    rule_id="CANON-NO-AI-VOICE",
                    severity="error",
                    message=(
                        f"Synthetic/AI voiceover ({bkey}=true) is forbidden by Fractured Code "
                        "policy (use Nico's voice or captions)."
                    ),
                    shot_id=shot_id,
                    location=f"{loc_prefix}{bkey}",
                    line=_find_json_line(lines, bkey) if lines else 0,
                    match=bkey,
                )
            )

    for vk in VOICE_META_KEYS:
        vval = obj.get(vk)
        if isinstance(vval, str) and vval.strip():
            norm = vval.strip().lower()
            if norm in SYNTHETIC_VOICE_VALUES or SYNTHETIC_VOICE_RE.search(norm):
                findings.append(
                    QcFinding(
                        file=file_label,
                        category="canon",
                        rule_id="CANON-NO-AI-VOICE",
                        severity="error",
                        message=(
                            f"Synthetic/AI voiceover ({vk}={vval!r}) is forbidden "
                            "(use Nico's voice or captions)."
                        ),
                        shot_id=shot_id,
                        location=f"{loc_prefix}{vk}",
                        line=_find_json_line(lines, vval, key=vk) if lines else 0,
                        match=vval,
                    )
                )

    return findings


def _check_manifest_canon_metadata(
    payload: Mapping[str, Any],
    *,
    file_label: str,
    lines: Sequence[str],
    path_prefix: str = "",
) -> list[QcFinding]:
    """Check top-level manifest/scene canon metadata (dates, chapters, copy, AI voice)."""
    findings: list[QcFinding] = []

    def _loc(suffix: str) -> str:
        return f"{path_prefix}.{suffix}" if path_prefix else suffix

    findings.extend(
        _check_ai_voice_fields(
            payload,
            file_label=file_label,
            location=path_prefix,
            lines=lines,
        )
    )

    for key in EXPLICIT_LAUNCH_DATE_KEYS:
        if key in payload and payload[key] is not None:
            raw_val = str(payload[key]).strip()
            if raw_val != "2027":
                findings.append(
                    QcFinding(
                        file=file_label,
                        category="canon",
                        rule_id="CANON-LAUNCH-DATE",
                        severity="error",
                        message=(
                            f"Field '{key}' is {raw_val!r}; canon v7.1 public launch year "
                            "must be '2027' only."
                        ),
                        location=_loc(key),
                        line=_find_json_line(lines, raw_val, key=key),
                        match=raw_val,
                    )
                )

    for key in EXPLICIT_CHAPTER_COUNT_KEYS:
        if key in payload and payload[key] is not None:
            val = _parse_finite_number(payload[key])
            if val is None or int(val) != 15 or val != int(val):
                findings.append(
                    QcFinding(
                        file=file_label,
                        category="canon",
                        rule_id="CANON-CHAPTER-COUNT",
                        severity="error",
                        message=(
                            f"Field '{key}' is {payload[key]!r}; Fractured Code v7.1 canon "
                            "is 15 chapters + epilogue."
                        ),
                        location=_loc(key),
                        line=_find_json_line(lines, key),
                        match=str(payload[key]),
                    )
                )

    if "chapters" in payload and payload["chapters"] is not None and not isinstance(payload["chapters"], (list, dict)):
        ch_val = _parse_finite_number(payload["chapters"])
        if ch_val is None or int(ch_val) != 15 or ch_val != int(ch_val):
            findings.append(
                QcFinding(
                    file=file_label,
                    category="canon",
                    rule_id="CANON-CHAPTER-COUNT",
                    severity="error",
                    message=(
                        f"Field 'chapters' is {payload['chapters']!r}; Fractured Code v7.1 canon "
                        "is 15 chapters + epilogue."
                    ),
                    location=_loc("chapters"),
                    line=_find_json_line(lines, "chapters"),
                    match=str(payload["chapters"]),
                )
            )

    for key in ("title", "book", "chapter", "description", "tagline", "logline", "pricing", "price_copy"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            findings.extend(
                _check_canon_text(
                    file_label,
                    val,
                    location=_loc(key),
                    base_line=_find_json_line(lines, val, key=key),
                    check_dates=True,
                    check_film_locks=False,
                    check_stores=True,
                    check_chapter_counts=True,
                )
            )

    if isinstance(payload.get("notes"), str) and payload["notes"].strip():
        findings.extend(
            _check_canon_text(
                file_label,
                payload["notes"],
                location=_loc("notes"),
                base_line=_find_json_line(lines, payload["notes"], key="notes"),
                check_dates=False,
                check_film_locks=False,
                check_stores=False,
                check_chapter_counts=True,
            )
        )

    return findings


# ---------------------------------------------------------------------------
# Pillar D: Asset & Manifest Hygiene
# ---------------------------------------------------------------------------

def _check_placeholders_in_text(
    file_label: str,
    text: str,
    *,
    location: str = "",
    shot_id: str = "",
    base_line: int = 1,
) -> list[QcFinding]:
    """Detect unresolved template placeholders ({{...}}, ${...}) and TODO/TBD markers."""
    if not text:
        return []
    findings: list[QcFinding] = []
    seen: set[tuple[str, int, str]] = set()

    def _emit(rule_id: str, msg: str, m: re.Match[str]) -> None:
        line_no = base_line + _line_for_offset(text, m.start()) - 1
        key = (rule_id, line_no, m.group(0))
        if key in seen:
            return
        seen.add(key)
        findings.append(
            QcFinding(
                file=file_label,
                category="hygiene",
                rule_id=rule_id,
                severity="error",
                message=msg,
                shot_id=shot_id,
                location=location,
                line=line_no,
                match=m.group(0),
            )
        )

    for m in MUSTACHE_PLACEHOLDER_RE.finditer(text):
        _emit(
            "HYGIENE-PLACEHOLDER",
            f"Unresolved template placeholder '{m.group(0)}' detected.",
            m,
        )
    for m in ENV_PLACEHOLDER_RE.finditer(text):
        _emit(
            "HYGIENE-PLACEHOLDER",
            f"Unresolved variable placeholder '{m.group(0)}' detected.",
            m,
        )
    for m in TODO_UPPER_RE.finditer(text):
        _emit(
            "HYGIENE-UNFINISHED-MARKER",
            f"Unresolved marker '{m.group(0)}' detected before generation spend.",
            m,
        )
    for m in TODO_MARKED_RE.finditer(text):
        _emit(
            "HYGIENE-UNFINISHED-MARKER",
            f"Unresolved marker '{m.group(0).strip()}' detected before generation spend.",
            m,
        )
    for m in TBD_RE.finditer(text):
        _emit(
            "HYGIENE-UNFINISHED-MARKER",
            f"Unresolved placeholder marker '{m.group(0)}' detected before generation spend.",
            m,
        )

    return findings


def validate_local_asset_path(
    raw_path: str,
    *,
    file_label: str,
    location: str,
    shot_id: str = "",
    line: int = 0,
    base_dir: Path | None = None,
    check_exists: bool = False,
) -> list[QcFinding]:
    """Validate that a local asset path has zero path traversal or absolute escapes."""
    findings: list[QcFinding] = []
    if not isinstance(raw_path, str):
        return findings
    s = raw_path.strip()
    if not s:
        return findings

    # Ignore non-file HTTP(S) URLs
    lower = s.lower()
    if lower.startswith(("http://", "https://")):
        return findings

    # Iteratively URL-decode (up to 5 rounds) to catch double/multi-encoded bypasses
    decoded = s
    for _ in range(5):
        nxt = unquote(decoded)
        if nxt == decoded:
            break
        decoded = nxt
    decoded_lower = decoded.lower()

    # 1. NUL bytes or control chars (in raw OR percent-decoded form)
    if (
        "\x00" in s
        or "\x00" in decoded
        or any(ord(ch) < 32 for ch in s)
        or any(ord(ch) < 32 for ch in decoded)
    ):
        findings.append(
            QcFinding(
                file=file_label,
                category="hygiene",
                rule_id="HYGIENE-UNSAFE-PATH",
                severity="error",
                message=f"Asset path contains unsafe control/NUL characters: {s!r}.",
                shot_id=shot_id,
                location=location,
                line=line,
                match=s,
            )
        )
        return findings

    # 2. Non-HTTP(S) URI schemes (javascript:, data:, ftp://, smb://, etc.; file:// handled below)
    has_non_http_scheme = (
        not lower.startswith("file://")
        and not decoded_lower.startswith("file://")
        and (
            bool(NON_HTTP_URI_SCHEME_RE.match(s))
            or bool(NON_HTTP_URI_SCHEME_RE.match(decoded))
        )
    )
    if has_non_http_scheme:
        findings.append(
            QcFinding(
                file=file_label,
                category="hygiene",
                rule_id="HYGIENE-UNSAFE-PATH",
                severity="error",
                message=(
                    f"Unsafe URI scheme in local asset path '{s}'; "
                    "use project-relative local paths only."
                ),
                shot_id=shot_id,
                location=location,
                line=line,
                match=s,
            )
        )
        return findings

    # 3. Absolute path escapes: file://, leading / or \, ~, Windows drive, UNC
    is_abs = (
        lower.startswith("file://")
        or decoded_lower.startswith("file://")
        or s.startswith("/")
        or decoded.startswith("/")
        or s.startswith("\\")
        or decoded.startswith("\\")
        or s.startswith("~")
        or decoded.startswith("~")
        or bool(re.match(r"^[A-Za-z]:", s))
        or bool(re.match(r"^[A-Za-z]:", decoded))
    )
    if is_abs:
        findings.append(
            QcFinding(
                file=file_label,
                category="hygiene",
                rule_id="HYGIENE-ABSOLUTE-PATH",
                severity="error",
                message=(
                    f"Absolute asset path escape '{s}' is forbidden; "
                    "use project-relative local paths only."
                ),
                shot_id=shot_id,
                location=location,
                line=line,
                match=s,
            )
        )

    # 4. Path traversal (`..` in raw or iteratively decoded segments, POSIX or Windows slashes)
    raw_segments = re.split(r"[/\\]+", s)
    dec_segments = re.split(r"[/\\]+", decoded)
    if ".." in raw_segments or ".." in dec_segments:
        findings.append(
            QcFinding(
                file=file_label,
                category="hygiene",
                rule_id="HYGIENE-PATH-TRAVERSAL",
                severity="error",
                message=f"Path traversal ('..') forbidden in local asset path: '{s}'.",
                shot_id=shot_id,
                location=location,
                line=line,
                match=s,
            )
        )

    # 5. Containment & optional existence check against base_dir
    #    Always resolve candidate (strict=False) so intermediate symlinked directories
    #    pointing outside base_dir are caught even when the leaf file does not exist yet.
    if base_dir is not None and not is_abs and ".." not in raw_segments and ".." not in dec_segments:
        root_res = base_dir.resolve()
        candidate = base_dir / s
        if candidate.is_symlink() and not candidate.exists():
            findings.append(
                QcFinding(
                    file=file_label,
                    category="hygiene",
                    rule_id="HYGIENE-PATH-TRAVERSAL",
                    severity="error",
                    message=f"Broken symlink referenced by asset path: '{s}'.",
                    shot_id=shot_id,
                    location=location,
                    line=line,
                    match=s,
                )
            )
        else:
            try:
                resolved = candidate.resolve(strict=False)
            except OSError:
                findings.append(
                    QcFinding(
                        file=file_label,
                        category="hygiene",
                        rule_id="HYGIENE-PATH-TRAVERSAL",
                        severity="error",
                        message=f"Unresolvable symlink/path referenced by asset path: '{s}'.",
                        shot_id=shot_id,
                        location=location,
                        line=line,
                        match=s,
                    )
                )
            else:
                if not resolved.is_relative_to(root_res):
                    findings.append(
                        QcFinding(
                            file=file_label,
                            category="hygiene",
                            rule_id="HYGIENE-PATH-TRAVERSAL",
                            severity="error",
                            message=(
                                f"Asset path '{s}' resolves via symlink outside project root "
                                f"({root_res})."
                            ),
                            shot_id=shot_id,
                            location=location,
                            line=line,
                            match=s,
                        )
                    )
                elif check_exists and not candidate.exists():
                    findings.append(
                        QcFinding(
                            file=file_label,
                            category="hygiene",
                            rule_id="HYGIENE-ASSET-MISSING",
                            severity="error",
                            message=f"Referenced local asset does not exist under {base_dir}: '{s}'.",
                            shot_id=shot_id,
                            location=location,
                            line=line,
                            match=s,
                        )
                    )

    return findings


def _audit_json_hygiene_recursive(
    node: Any,
    *,
    file_label: str,
    path_prefix: str,
    shot_id: str,
    lines: Sequence[str],
    base_dir: Path | None,
    check_exists: bool,
) -> list[QcFinding]:
    """Recursively check JSON tree for asset path traversal/escapes and placeholders."""
    findings: list[QcFinding] = []

    if isinstance(node, dict):
        cur_shot_id = shot_id
        if not cur_shot_id and isinstance(node.get("id"), str) and (
            "image_prompt" in node or "video_prompt" in node or "duration_s" in node
        ):
            cur_shot_id = node["id"]

        for key, val in node.items():
            loc = f"{path_prefix}.{key}" if path_prefix else key
            key_lower = key.lower()

            # Check placeholders on every string value
            if isinstance(val, str):
                line_no = _find_json_line(lines, val, key=key)
                findings.extend(
                    _check_placeholders_in_text(
                        file_label, val, location=loc, shot_id=cur_shot_id, base_line=line_no
                    )
                )
                # Check asset path hygiene on path-typed fields
                if key_lower in SINGLE_PATH_KEYS or (
                    key_lower in ("render", "subtitles") and isinstance(val, str)
                ):
                    findings.extend(
                        validate_local_asset_path(
                            val,
                            file_label=file_label,
                            location=loc,
                            shot_id=cur_shot_id,
                            line=line_no,
                            base_dir=base_dir,
                            check_exists=check_exists,
                        )
                    )
            elif isinstance(val, list):
                if key_lower in LIST_PATH_KEYS:
                    for i, elem in enumerate(val):
                        elem_loc = f"{loc}[{i}]"
                        if isinstance(elem, str):
                            line_no = _find_json_line(lines, elem)
                            findings.extend(
                                _check_placeholders_in_text(
                                    file_label,
                                    elem,
                                    location=elem_loc,
                                    shot_id=cur_shot_id,
                                    base_line=line_no,
                                )
                            )
                            findings.extend(
                                validate_local_asset_path(
                                    elem,
                                    file_label=file_label,
                                    location=elem_loc,
                                    shot_id=cur_shot_id,
                                    line=line_no,
                                    base_dir=base_dir,
                                    check_exists=check_exists,
                                )
                            )
                        else:
                            findings.extend(
                                _audit_json_hygiene_recursive(
                                    elem,
                                    file_label=file_label,
                                    path_prefix=elem_loc,
                                    shot_id=cur_shot_id,
                                    lines=lines,
                                    base_dir=base_dir,
                                    check_exists=check_exists,
                                )
                            )
                else:
                    for i, elem in enumerate(val):
                        findings.extend(
                            _audit_json_hygiene_recursive(
                                elem,
                                file_label=file_label,
                                path_prefix=f"{loc}[{i}]",
                                shot_id=cur_shot_id,
                                lines=lines,
                                base_dir=base_dir,
                                check_exists=check_exists,
                            )
                        )
            elif isinstance(val, dict):
                findings.extend(
                    _audit_json_hygiene_recursive(
                        val,
                        file_label=file_label,
                        path_prefix=loc,
                        shot_id=cur_shot_id,
                        lines=lines,
                        base_dir=base_dir,
                        check_exists=check_exists,
                    )
                )
    elif isinstance(node, list):
        for i, elem in enumerate(node):
            findings.extend(
                _audit_json_hygiene_recursive(
                    elem,
                    file_label=file_label,
                    path_prefix=f"{path_prefix}[{i}]",
                    shot_id=shot_id,
                    lines=lines,
                    base_dir=base_dir,
                    check_exists=check_exists,
                )
            )
    elif isinstance(node, str):
        line_no = _find_json_line(lines, node)
        findings.extend(
            _check_placeholders_in_text(
                file_label, node, location=path_prefix, shot_id=shot_id, base_line=line_no
            )
        )

    return findings


# ---------------------------------------------------------------------------
# Pillar C: Audio / Caption Sync Invariants
# ---------------------------------------------------------------------------

def _extract_cue_timing(cue: Mapping[str, Any]) -> tuple[float | None, float | None, str]:
    """Extract (start_s, end_s, error_detail) from a cue dict."""
    start_s: float | None = None
    end_s: float | None = None

    if "start_ms" in cue or "end_ms" in cue:
        s_ms = _parse_finite_number(cue.get("start_ms"))
        e_ms = _parse_finite_number(cue.get("end_ms"))
        if s_ms is None:
            return None, None, f"invalid start_ms ({cue.get('start_ms')!r})"
        if e_ms is None:
            return None, None, f"invalid end_ms ({cue.get('end_ms')!r})"
        return s_ms / 1000.0, e_ms / 1000.0, ""

    for k in ("start_s", "start", "start_time", "in", "timecode_in"):
        if k in cue:
            start_s = parse_timecode_seconds(cue.get(k))
            if start_s is None:
                return None, None, f"invalid {k} ({cue.get(k)!r})"
            break

    for k in ("end_s", "end", "end_time", "out", "timecode_out"):
        if k in cue:
            end_s = parse_timecode_seconds(cue.get(k))
            if end_s is None:
                return None, None, f"invalid {k} ({cue.get(k)!r})"
            break

    if start_s is not None and end_s is None and "duration_s" in cue:
        dur = _parse_finite_number(cue.get("duration_s"))
        if dur is not None:
            end_s = start_s + dur

    if start_s is None or end_s is None:
        return None, None, "missing start/end timecode fields"

    return start_s, end_s, ""


def _extract_cue_text(cue: Mapping[str, Any]) -> str | None:
    for k in ("text", "caption", "line", "transcript", "dialogue", "vo_text"):
        if k in cue:
            val = cue.get(k)
            return val if isinstance(val, str) else None
    return ""


def _audit_cue_track(
    cues: Sequence[Any],
    *,
    file_label: str,
    track_location: str,
    config: QcConfig,
    bound_min_s: float = 0.0,
    bound_max_s: float | None = None,
    shot_id: str = "",
    shot_windows: Mapping[str, tuple[float, float, float]] | None = None,
    default_timebase: str = "shot",
    lines: Sequence[str] = (),
) -> tuple[list[QcFinding], int]:
    """Validate a sequence of voiceover/caption cue dicts."""
    findings: list[QcFinding] = []
    audited = 0
    prev_start: float | None = None
    max_end: float | None = None

    for idx, raw_cue in enumerate(cues):
        cue_loc = f"{track_location}[{idx}]"
        if not isinstance(raw_cue, Mapping):
            findings.append(
                QcFinding(
                    file=file_label,
                    category="audio_sync",
                    rule_id="AUDIO-CUE-SCHEMA",
                    severity="error",
                    message=f"Cue at {cue_loc} must be an object (got {type(raw_cue).__name__}).",
                    shot_id=shot_id,
                    location=cue_loc,
                )
            )
            continue

        audited += 1
        cue_shot_id = str(raw_cue.get("shot_id") or shot_id)

        # Check AI voice prohibition (captions-first / Nico's voice only)
        findings.extend(
            _check_ai_voice_fields(
                raw_cue,
                file_label=file_label,
                location=cue_loc,
                shot_id=cue_shot_id,
                lines=lines,
            )
        )

        start_s, end_s, err_detail = _extract_cue_timing(raw_cue)
        if start_s is None or end_s is None:
            findings.append(
                QcFinding(
                    file=file_label,
                    category="audio_sync",
                    rule_id="AUDIO-TIMECODE-INVALID",
                    severity="error",
                    message=f"Invalid cue timing at {cue_loc}: {err_detail}.",
                    shot_id=cue_shot_id,
                    location=cue_loc,
                )
            )
        else:
            if start_s < 0 or end_s <= start_s:
                findings.append(
                    QcFinding(
                        file=file_label,
                        category="audio_sync",
                        rule_id="AUDIO-TIMECODE-INVALID",
                        severity="error",
                        message=(
                            f"Invalid cue timecode [{start_s:.3f}s, {end_s:.3f}s]: "
                            "must satisfy 0 <= start < end."
                        ),
                        shot_id=cue_shot_id,
                        location=cue_loc,
                    )
                )
            else:
                # Monotonicity & overlap checks (track max_end so shorter nested cues cannot mask overlaps)
                if prev_start is not None and start_s < prev_start - 1e-6:
                    findings.append(
                        QcFinding(
                            file=file_label,
                            category="audio_sync",
                            rule_id="AUDIO-TIMECODE-NON-MONOTONIC",
                            severity="error",
                            message=(
                                f"Cue start ({start_s:.3f}s) precedes previous cue start "
                                f"({prev_start:.3f}s); timecodes must be monotonic."
                            ),
                            shot_id=cue_shot_id,
                            location=cue_loc,
                        )
                    )
                elif max_end is not None and start_s < max_end - 1e-6:
                    findings.append(
                        QcFinding(
                            file=file_label,
                            category="audio_sync",
                            rule_id="AUDIO-TIMECODE-OVERLAP",
                            severity="error",
                            message=(
                                f"Cue [{start_s:.3f}s, {end_s:.3f}s] overlaps previous cue ending at "
                                f"{max_end:.3f}s."
                            ),
                            shot_id=cue_shot_id,
                            location=cue_loc,
                        )
                    )

                # Shot/scene duration bounds check
                eff_min = bound_min_s
                eff_max = bound_max_s
                tb = str(raw_cue.get("timebase") or default_timebase).strip().lower()
                if shot_windows is not None and isinstance(raw_cue.get("shot_id"), str) and raw_cue["shot_id"]:
                    ref_sid = raw_cue["shot_id"]
                    if ref_sid not in shot_windows:
                        findings.append(
                            QcFinding(
                                file=file_label,
                                category="audio_sync",
                                rule_id="AUDIO-UNKNOWN-SHOT-REF",
                                severity="error",
                                message=f"Cue references unknown shot_id '{ref_sid}'.",
                                shot_id=ref_sid,
                                location=cue_loc,
                                match=ref_sid,
                            )
                        )
                    else:
                        sh_start, sh_end, sh_dur = shot_windows[ref_sid]
                        if tb == "shot":
                            eff_min, eff_max = 0.0, sh_dur
                        else:
                            eff_min, eff_max = sh_start, sh_end

                if start_s < eff_min - TIME_EPSILON_S or (
                    eff_max is not None and end_s > eff_max + TIME_EPSILON_S
                ):
                    bound_desc = (
                        f"[{eff_min:.3f}s, {eff_max:.3f}s]"
                        if eff_max is not None
                        else f">= {eff_min:.3f}s"
                    )
                    findings.append(
                        QcFinding(
                            file=file_label,
                            category="audio_sync",
                            rule_id="AUDIO-TIMECODE-OUT-OF-BOUNDS",
                            severity="error",
                            message=(
                                f"Cue [{start_s:.3f}s, {end_s:.3f}s] exceeds allowed duration "
                                f"bounds {bound_desc}."
                            ),
                            shot_id=cue_shot_id,
                            location=cue_loc,
                        )
                    )

                prev_start = start_s
                max_end = end_s if max_end is None else max(max_end, end_s)

        # Cue text presence, WPM readability, and canon checks
        raw_text = _extract_cue_text(raw_cue)
        if raw_text is None or not raw_text.strip():
            findings.append(
                QcFinding(
                    file=file_label,
                    category="audio_sync",
                    rule_id="AUDIO-EMPTY-TEXT",
                    severity="error",
                    message=f"Voiceover/caption cue at {cue_loc} has empty text.",
                    shot_id=cue_shot_id,
                    location=cue_loc,
                )
            )
        else:
            cue_text = raw_text.strip()
            line_no = _find_json_line(lines, cue_text) if lines else 1
            if start_s is not None and end_s is not None and end_s > start_s:
                duration_s = end_s - start_s
                words = _count_words(cue_text)
                if words > 0:
                    wpm = (words / duration_s) * 60.0
                    if wpm > config.max_wpm:
                        findings.append(
                            QcFinding(
                                file=file_label,
                                category="audio_sync",
                                rule_id="AUDIO-WPM-EXCEEDED",
                                severity="error",
                                message=(
                                    f"Caption/VO pace {wpm:.1f} WPM ({words} words in "
                                    f"{duration_s:.2f}s) exceeds max readable limit "
                                    f"{config.max_wpm:.0f} WPM."
                                ),
                                shot_id=cue_shot_id,
                                location=cue_loc,
                                line=line_no,
                                match=cue_text[:60],
                            )
                        )
                    elif wpm > config.warn_wpm:
                        findings.append(
                            QcFinding(
                                file=file_label,
                                category="audio_sync",
                                rule_id="AUDIO-WPM-HIGH",
                                severity="warning",
                                message=(
                                    f"Caption/VO pace {wpm:.1f} WPM ({words} words in "
                                    f"{duration_s:.2f}s) exceeds comfortable threshold "
                                    f"{config.warn_wpm:.0f} WPM."
                                ),
                                shot_id=cue_shot_id,
                                location=cue_loc,
                                line=line_no,
                                match=cue_text[:60],
                            )
                        )

            # Canon check on public caption/VO surface
            findings.extend(
                _check_canon_text(
                    file_label,
                    cue_text,
                    location=f"{cue_loc}.text",
                    shot_id=cue_shot_id,
                    base_line=line_no,
                    check_dates=True,
                    check_film_locks=False,
                    check_stores=True,
                    check_chapter_counts=True,
                )
            )

    return findings, audited


# ---------------------------------------------------------------------------
# Pillar B: Storyboard & Shot-List Continuity helpers
# ---------------------------------------------------------------------------

def _classify_wardrobe_classes(text: str) -> set[str]:
    classes: set[str] = set()
    for cls_name, pat in WARDROBE_COSTUME_CLASSES:
        if pat.search(text):
            classes.add(cls_name)
    return classes


def _wardrobe_garment_tokens(text: str) -> set[str]:
    folded, _ = canon_lint._fold_accents_with_map(text.lower())
    tokens = re.findall(r"[a-z0-9]{3,}", folded)
    return {t for t in tokens if t not in WARDROBE_STOP_WORDS}


def _extract_shot_characters(shot: Mapping[str, Any]) -> list[str]:
    chars: list[str] = []
    seen: set[str] = set()

    def _add(raw: str) -> None:
        cid = _normalize_char_id(raw)
        if cid and cid not in seen:
            seen.add(cid)
            chars.append(cid)

    if isinstance(shot.get("character_ids"), list):
        for c in shot["character_ids"]:
            if isinstance(c, str) and c.strip():
                _add(c)
    if isinstance(shot.get("character_id"), str) and shot["character_id"].strip():
        _add(shot["character_id"])
    if isinstance(shot.get("characters"), list):
        for c in shot["characters"]:
            if isinstance(c, str) and c.strip():
                _add(c)
    return chars


def _extract_character_wardrobes(
    shot: Mapping[str, Any],
    shot_chars: Sequence[str],
) -> dict[str, str]:
    """Map canonical character_id -> wardrobe description string for this shot."""
    result: dict[str, str] = {}

    # 1. Explicit structured per-character wardrobe dict
    for key in ("character_wardrobe", "wardrobe"):
        w = shot.get(key)
        if isinstance(w, Mapping):
            for k, v in w.items():
                if isinstance(v, str) and v.strip():
                    result[_normalize_char_id(str(k))] = v.strip()
        elif isinstance(w, str) and w.strip():
            low = w.strip().lower()
            if low not in ("n/a", "none", "-"):
                for cid in shot_chars:
                    result.setdefault(cid, w.strip())

    # 2. wardrobe_ref string (may contain multi-character ';' clauses)
    wref = shot.get("wardrobe_ref")
    if isinstance(wref, str) and wref.strip():
        wref_clean = wref.strip()
        if not wref_clean.lower().startswith("n/a") and wref_clean.lower() not in ("none", "-"):
            clauses = [c.strip() for c in re.split(r"[;|]+", wref_clean) if c.strip()]
            if len(clauses) > 1 or len(shot_chars) > 1:
                for clause in clauses:
                    clause_low = clause.lower()
                    matched_any = False
                    for cid in shot_chars:
                        first_tok = cid.split("_")[0]
                        if first_tok in clause_low or cid in clause_low:
                            result.setdefault(cid, clause)
                            matched_any = True
                    if not matched_any and len(shot_chars) == 1:
                        result.setdefault(shot_chars[0], clause)
            elif len(shot_chars) == 1:
                result.setdefault(shot_chars[0], wref_clean)

    return result


def _is_wardrobe_transition_shot(shot: Mapping[str, Any], wardrobe_text: str) -> bool:
    if shot.get("wardrobe_transition") is True:
        return True
    if shot.get("time_skip") is True or shot.get("scene_cut") is True:
        return True
    if str(shot.get("cut_type") or "").strip().lower() in ("time_skip", "scene_cut", "flashback"):
        return True
    if WARDROBE_TRANSITION_RE.search(wardrobe_text):
        return True
    for field in ("action", "image_prompt", "video_prompt"):
        val = shot.get(field)
        if isinstance(val, str) and WARDROBE_TRANSITION_RE.search(val):
            return True
    return False


def _is_location_transition_shot(shot: Mapping[str, Any], prev_shot: Mapping[str, Any]) -> bool:
    if shot.get("location_transition") is True or shot.get("scene_cut") is True or shot.get("time_skip") is True:
        return True
    if shot.get("insert_slot") or prev_shot.get("insert_slot"):
        return True
    trans = shot.get("transition")
    if trans is True:
        return True
    if isinstance(trans, str) and trans.strip().lower() not in NO_LOCATION_TRANSITION_VALUES:
        return True
    cut_type = str(shot.get("cut_type") or "").strip().lower()
    if cut_type in ("hard_cut", "scene_cut", "time_cut", "time_skip", "flashback", "insert", "parallel", "cross_cut"):
        return True
    for src in (prev_shot, shot):
        for field in ("action", "camera", "video_prompt"):
            val = src.get(field)
            if isinstance(val, str) and LOCATION_TRANSITION_RE.search(val):
                return True
    return False


def _location_tokens(loc_text: str) -> set[str]:
    folded, _ = canon_lint._fold_accents_with_map(loc_text.lower())
    # Split on em-dash / en-dash to focus on primary location phrase too
    tokens = re.findall(r"[a-z0-9]{2,}", folded)
    out: set[str] = set()
    for t in tokens:
        if t in LOCATION_STOP_WORDS:
            continue
        if len(t) >= 4 and t.endswith("s") and not t.endswith("ss"):
            t = t[:-1]
        if t not in LOCATION_STOP_WORDS:
            out.add(t)
    return out


def _check_wardrobe_compatible(prev_w: str, cur_w: str) -> bool:
    if prev_w.strip().lower() == cur_w.strip().lower():
        return True

    prev_classes = _classify_wardrobe_classes(prev_w)
    cur_classes = _classify_wardrobe_classes(cur_w)

    # Explicit conflict between recognized distinct costume states
    if prev_classes and cur_classes:
        # Allowed overlay: base outfit + sanitation_jumpsuit only if both present together
        if prev_classes == cur_classes:
            return True
        if prev_classes.issubset(cur_classes) or cur_classes.issubset(prev_classes):
            # Disallow simultaneous pre-cut Level 7 tunic and after-cut underlayer
            if "level_7_tunic" in (prev_classes | cur_classes) and "after_cut_underlayer" in (
                prev_classes | cur_classes
            ):
                return False
            return True
        return False

    # If one has a recognized costume class (e.g., formal_attire or level_7_tunic) and the other has none:
    if prev_classes != cur_classes and (
        ("formal_attire" in (prev_classes | cur_classes))
        or ("armor_suit" in (prev_classes | cur_classes))
        or ("sanitation_jumpsuit" in (prev_classes | cur_classes))
    ):
        return False

    prev_toks = _wardrobe_garment_tokens(prev_w)
    cur_toks = _wardrobe_garment_tokens(cur_w)
    if not prev_toks or not cur_toks:
        return True
    return len(prev_toks & cur_toks) > 0


# ---------------------------------------------------------------------------
# Storyboard / Shot-List / Manifest Auditors
# ---------------------------------------------------------------------------

def _audit_storyboard_object(
    payload: Mapping[str, Any],
    *,
    file_label: str,
    lines: Sequence[str],
    config: QcConfig,
    world_tokens: Mapping[str, Any],
    path_prefix: str = "",
) -> tuple[list[QcFinding], int, int]:
    """Audit a scene storyboard dict containing `shots: [...]`."""
    findings: list[QcFinding] = []
    shots_audited = 0
    cues_audited = 0

    def _loc(suffix: str) -> str:
        return f"{path_prefix}.{suffix}" if path_prefix else suffix

    # 1. Scene-level canon metadata checks (dates, chapters, narrative copy, AI voice)
    findings.extend(
        _check_manifest_canon_metadata(
            payload,
            file_label=file_label,
            lines=lines,
            path_prefix=path_prefix,
        )
    )

    # 2. Scene-level visual_grammar aspect ratio & lighting
    scene_aspect_ratios: list[str] = []
    scene_has_lighting = False
    vg = payload.get("visual_grammar")
    if isinstance(vg, Mapping):
        for akey in ("aspect", "aspect_ratio"):
            aval = vg.get(akey)
            if isinstance(aval, str):
                if not aval.strip():
                    findings.append(
                        QcFinding(
                            file=file_label,
                            category="continuity",
                            rule_id="CONTINUITY-ASPECT-RATIO",
                            severity="error",
                            message=f"Empty visual_grammar.{akey} specification.",
                            location=_loc(f"visual_grammar.{akey}"),
                            line=_find_json_line(lines, akey),
                        )
                    )
                else:
                    valid_r, invalid_r = _extract_aspect_ratios(aval)
                    for inv in invalid_r:
                        findings.append(
                            QcFinding(
                                file=file_label,
                                category="continuity",
                                rule_id="CONTINUITY-ASPECT-RATIO",
                                severity="error",
                                message=(
                                    f"Unsupported aspect ratio '{inv}' in visual_grammar.{akey}; "
                                    f"allowed: {sorted(VALID_ASPECT_RATIOS)}."
                                ),
                                location=_loc(f"visual_grammar.{akey}"),
                                line=_find_json_line(lines, aval),
                                match=inv,
                            )
                        )
                    if not valid_r and not invalid_r:
                        findings.append(
                            QcFinding(
                                file=file_label,
                                category="continuity",
                                rule_id="CONTINUITY-ASPECT-RATIO",
                                severity="error",
                                message=(
                                    f"Unrecognized aspect ratio {aval!r} in visual_grammar.{akey}; "
                                    f"allowed: {sorted(VALID_ASPECT_RATIOS)}."
                                ),
                                location=_loc(f"visual_grammar.{akey}"),
                                line=_find_json_line(lines, aval),
                                match=aval,
                            )
                        )
                    scene_aspect_ratios.extend(valid_r)

        if "lighting" in vg:
            lval = vg.get("lighting")
            if isinstance(lval, str) and lval.strip():
                scene_has_lighting = True
            else:
                findings.append(
                    QcFinding(
                        file=file_label,
                        category="continuity",
                        rule_id="CONTINUITY-LIGHTING-EMPTY",
                        severity="error",
                        message="Scene visual_grammar.lighting must be a non-empty string.",
                        location=_loc("visual_grammar.lighting"),
                        line=_find_json_line(lines, "lighting"),
                    )
                )

    for akey in ("aspect_ratio", "aspect"):
        aval = payload.get(akey)
        if isinstance(aval, str):
            valid_r, invalid_r = _extract_aspect_ratios(aval)
            for inv in invalid_r:
                findings.append(
                    QcFinding(
                        file=file_label,
                        category="continuity",
                        rule_id="CONTINUITY-ASPECT-RATIO",
                        severity="error",
                        message=(
                            f"Unsupported aspect ratio '{inv}' in {akey}; "
                            f"allowed: {sorted(VALID_ASPECT_RATIOS)}."
                        ),
                        location=_loc(akey),
                        line=_find_json_line(lines, aval),
                        match=inv,
                    )
                )
            if not valid_r and not invalid_r:
                findings.append(
                    QcFinding(
                        file=file_label,
                        category="continuity",
                        rule_id="CONTINUITY-ASPECT-RATIO",
                        severity="error",
                        message=(
                            f"Unrecognized aspect ratio {aval!r} in {akey}; "
                            f"allowed: {sorted(VALID_ASPECT_RATIOS)}."
                        ),
                        location=_loc(akey),
                        line=_find_json_line(lines, aval),
                        match=aval,
                    )
                )
            scene_aspect_ratios.extend(valid_r)

    # 3. Shots validation
    shots = payload.get("shots")
    if not isinstance(shots, list) or len(shots) == 0:
        findings.append(
            QcFinding(
                file=file_label,
                category="continuity",
                rule_id="CONTINUITY-EMPTY-SHOTS",
                severity="error",
                message="Storyboard 'shots' must be a non-empty list.",
                location=_loc("shots"),
                line=_find_json_line(lines, "shots"),
            )
        )
        return findings, shots_audited, cues_audited

    # Optional max_shots cap
    if "max_shots" in payload and payload["max_shots"] is not None:
        ms_val = _parse_finite_number(payload["max_shots"])
        if ms_val is None or ms_val < 1 or ms_val != int(ms_val):
            findings.append(
                QcFinding(
                    file=file_label,
                    category="continuity",
                    rule_id="CONTINUITY-MAX-SHOTS-INVALID",
                    severity="error",
                    message=(
                        f"Invalid max_shots={payload['max_shots']!r}; "
                        "expected a positive integer."
                    ),
                    location=_loc("max_shots"),
                    line=_find_json_line(lines, "max_shots"),
                )
            )
        elif len(shots) > int(ms_val):
            findings.append(
                QcFinding(
                    file=file_label,
                    category="continuity",
                    rule_id="CONTINUITY-MAX-SHOTS-EXCEEDED",
                    severity="error",
                    message=f"Shot count ({len(shots)}) exceeds declared max_shots ({int(ms_val)}).",
                    location=_loc("shots"),
                    line=_find_json_line(lines, "max_shots"),
                )
            )

    min_shot_dur = config.min_shot_duration_s
    if "min_shot_duration_s" in payload and payload["min_shot_duration_s"] is not None:
        parsed_min = _parse_finite_number(payload["min_shot_duration_s"])
        if parsed_min is None or parsed_min <= 0:
            findings.append(
                QcFinding(
                    file=file_label,
                    category="continuity",
                    rule_id="CONTINUITY-DURATION-INVALID",
                    severity="error",
                    message=(
                        f"Invalid min_shot_duration_s={payload['min_shot_duration_s']!r}; "
                        "must be a finite positive number."
                    ),
                    location=_loc("min_shot_duration_s"),
                    line=_find_json_line(lines, "min_shot_duration_s"),
                )
            )
        else:
            min_shot_dur = parsed_min

    max_shot_dur = config.max_shot_duration_s
    if "max_shot_duration_s" in payload and payload["max_shot_duration_s"] is not None:
        parsed_max = _parse_finite_number(payload["max_shot_duration_s"])
        if parsed_max is None or parsed_max <= 0:
            findings.append(
                QcFinding(
                    file=file_label,
                    category="continuity",
                    rule_id="CONTINUITY-DURATION-INVALID",
                    severity="error",
                    message=(
                        f"Invalid max_shot_duration_s={payload['max_shot_duration_s']!r}; "
                        "must be a finite positive number."
                    ),
                    location=_loc("max_shot_duration_s"),
                    line=_find_json_line(lines, "max_shot_duration_s"),
                )
            )
        else:
            max_shot_dur = parsed_max

    if min_shot_dur > max_shot_dur:
        findings.append(
            QcFinding(
                file=file_label,
                category="continuity",
                rule_id="CONTINUITY-DURATION-INVALID",
                severity="error",
                message=(
                    f"Inverted shot duration bounds: min_shot_duration_s ({min_shot_dur:.2f}s) "
                    f"> max_shot_duration_s ({max_shot_dur:.2f}s)."
                ),
                location=_loc("min_shot_duration_s"),
                line=_find_json_line(lines, "min_shot_duration_s"),
            )
        )
        min_shot_dur = config.min_shot_duration_s
        max_shot_dur = config.max_shot_duration_s

    valid_chars = set((world_tokens.get("characters") or {}).keys())
    valid_locs = set((world_tokens.get("locations") or {}).keys())
    char_locks: dict[str, str | None] = {
        cid: (meta.get("lock_sheet_id") if isinstance(meta, Mapping) else None)
        for cid, meta in (world_tokens.get("characters") or {}).items()
    }

    seen_shot_ids: set[str] = set()
    seq_prefixes: list[str] = []
    seq_nums: list[tuple[int, str, int]] = []  # (num, shot_id, idx)
    seen_orders: set[int] = set()
    shot_aspect_set: set[str] = set()

    total_duration_s = 0.0
    shot_windows: dict[str, tuple[float, float, float]] = {}  # shot_id -> (start_s, end_s, dur_s)

    # Continuity trackers across consecutive shots
    char_wardrobe_state: dict[str, tuple[str, str]] = {}  # char_id -> (wardrobe_text, prev_shot_id)
    char_post_cut: dict[str, bool] = {}
    prev_shot: Mapping[str, Any] | None = None
    prev_shot_id = ""
    prev_location_id = ""
    prev_location_text = ""

    for idx, shot in enumerate(shots):
        shot_loc = _loc(f"shots[{idx}]")
        if not isinstance(shot, Mapping):
            findings.append(
                QcFinding(
                    file=file_label,
                    category="schema",
                    rule_id="SCHEMA-SHOT-TYPE",
                    severity="error",
                    message=f"Shot entry {shot_loc} must be a JSON object.",
                    location=shot_loc,
                )
            )
            continue

        shots_audited += 1
        raw_id = shot.get("id")
        shot_id = raw_id.strip() if isinstance(raw_id, str) else ""
        shot_line = _find_json_line(lines, shot_id or f'"order": {idx + 1}')

        # --- 3a. Shot ID presence, uniqueness & sequence parsing ---
        if not shot_id:
            findings.append(
                QcFinding(
                    file=file_label,
                    category="continuity",
                    rule_id="CONTINUITY-SHOT-ID-MISSING",
                    severity="error",
                    message=f"Shot at {shot_loc} is missing a non-empty string 'id'.",
                    location=shot_loc,
                    line=shot_line,
                )
            )
            shot_id = f"shot[{idx}]"
        else:
            if shot_id in seen_shot_ids:
                findings.append(
                    QcFinding(
                        file=file_label,
                        category="continuity",
                        rule_id="CONTINUITY-SHOT-ID-DUPLICATE",
                        severity="error",
                        message=f"Duplicate shot ID '{shot_id}' in storyboard.",
                        shot_id=shot_id,
                        location=f"{shot_loc}.id",
                        line=shot_line,
                        match=shot_id,
                    )
                )
            seen_shot_ids.add(shot_id)

            m_seq = SHOT_ID_SEQ_RE.match(shot_id)
            if m_seq:
                seq_prefixes.append(m_seq.group("prefix"))
                seq_nums.append((int(m_seq.group("num")), shot_id, idx))
            else:
                findings.append(
                    QcFinding(
                        file=file_label,
                        category="continuity",
                        rule_id="CONTINUITY-SHOT-ID-FORMAT",
                        severity="warning",
                        message=f"Shot ID '{shot_id}' does not end with a sequential number.",
                        shot_id=shot_id,
                        location=f"{shot_loc}.id",
                        line=shot_line,
                        match=shot_id,
                    )
                )

        # --- 3b. Optional `order` field monotonicity ---
        if "order" in shot and shot["order"] is not None:
            ord_val = shot["order"]
            if isinstance(ord_val, bool) or not isinstance(ord_val, int) or ord_val < 1:
                findings.append(
                    QcFinding(
                        file=file_label,
                        category="continuity",
                        rule_id="CONTINUITY-SHOT-ORDER",
                        severity="error",
                        message=f"Shot '{shot_id}' has invalid 'order' ({ord_val!r}); expected positive integer.",
                        shot_id=shot_id,
                        location=f"{shot_loc}.order",
                        line=shot_line,
                    )
                )
            else:
                expected_order = idx + 1
                if ord_val in seen_orders or ord_val != expected_order:
                    findings.append(
                        QcFinding(
                            file=file_label,
                            category="continuity",
                            rule_id="CONTINUITY-SHOT-ORDER",
                            severity="error",
                            message=(
                                f"Shot '{shot_id}' order={ord_val} breaks sequential order "
                                f"(expected {expected_order})."
                            ),
                            shot_id=shot_id,
                            location=f"{shot_loc}.order",
                            line=shot_line,
                        )
                    )
                seen_orders.add(ord_val)

        # --- 3c. Positive bounded shot duration ---
        dur_key = next((k for k in ("duration_s", "duration", "duration_sec") if k in shot), None)
        shot_dur: float | None = None
        if dur_key is None:
            findings.append(
                QcFinding(
                    file=file_label,
                    category="continuity",
                    rule_id="CONTINUITY-DURATION-INVALID",
                    severity="error",
                    message=f"Shot '{shot_id}' is missing 'duration_s'.",
                    shot_id=shot_id,
                    location=f"{shot_loc}.duration_s",
                    line=shot_line,
                )
            )
        else:
            shot_dur = _parse_finite_number(shot.get(dur_key))
            if shot_dur is None or shot_dur <= 0:
                findings.append(
                    QcFinding(
                        file=file_label,
                        category="continuity",
                        rule_id="CONTINUITY-DURATION-INVALID",
                        severity="error",
                        message=(
                            f"Shot '{shot_id}' {dur_key}={shot.get(dur_key)!r} must be a "
                            "finite positive number."
                        ),
                        shot_id=shot_id,
                        location=f"{shot_loc}.{dur_key}",
                        line=shot_line,
                    )
                )
                shot_dur = None
            else:
                if shot_dur < min_shot_dur or shot_dur > max_shot_dur:
                    findings.append(
                        QcFinding(
                            file=file_label,
                            category="continuity",
                            rule_id="CONTINUITY-DURATION-BOUNDS",
                            severity="error",
                            message=(
                                f"Shot '{shot_id}' duration {shot_dur:.2f}s is outside allowed "
                                f"bounds [{min_shot_dur:.2f}s, {max_shot_dur:.2f}s]."
                            ),
                            shot_id=shot_id,
                            location=f"{shot_loc}.{dur_key}",
                            line=shot_line,
                        )
                    )
                shot_windows[shot_id] = (total_duration_s, total_duration_s + shot_dur, shot_dur)
                total_duration_s += shot_dur

        # --- 3d. Shot-level aspect ratio ---
        for akey in ("aspect_ratio", "aspect"):
            if akey in shot and shot[akey] is not None:
                aval = shot[akey]
                if not isinstance(aval, str) or not aval.strip():
                    findings.append(
                        QcFinding(
                            file=file_label,
                            category="continuity",
                            rule_id="CONTINUITY-ASPECT-RATIO",
                            severity="error",
                            message=f"Shot '{shot_id}' has empty/invalid {akey}.",
                            shot_id=shot_id,
                            location=f"{shot_loc}.{akey}",
                            line=shot_line,
                        )
                    )
                else:
                    valid_r, invalid_r = _extract_aspect_ratios(aval)
                    for inv in invalid_r:
                        findings.append(
                            QcFinding(
                                file=file_label,
                                category="continuity",
                                rule_id="CONTINUITY-ASPECT-RATIO",
                                severity="error",
                                message=(
                                    f"Shot '{shot_id}' uses unsupported aspect ratio '{inv}'; "
                                    f"allowed: {sorted(VALID_ASPECT_RATIOS)}."
                                ),
                                shot_id=shot_id,
                                location=f"{shot_loc}.{akey}",
                                line=shot_line,
                                match=inv,
                            )
                        )
                    if not valid_r and not invalid_r:
                        findings.append(
                            QcFinding(
                                file=file_label,
                                category="continuity",
                                rule_id="CONTINUITY-ASPECT-RATIO",
                                severity="error",
                                message=(
                                    f"Shot '{shot_id}' has unrecognized aspect ratio {aval!r}; "
                                    f"allowed: {sorted(VALID_ASPECT_RATIOS)}."
                                ),
                                shot_id=shot_id,
                                location=f"{shot_loc}.{akey}",
                                line=shot_line,
                                match=aval,
                            )
                        )
                    for vr in valid_r:
                        shot_aspect_set.add(vr)

        # --- 3e. Visual, camera & lighting prompts ---
        visual_prompt = ""
        visual_key = ""
        for pkey in ("image_prompt", "visual_prompt", "prompt"):
            if pkey in shot:
                visual_key = pkey
                pval = shot.get(pkey)
                if isinstance(pval, str):
                    visual_prompt = pval.strip()
                break
        if not visual_prompt:
            findings.append(
                QcFinding(
                    file=file_label,
                    category="continuity",
                    rule_id="CONTINUITY-PROMPT-EMPTY",
                    severity="error",
                    message=f"Shot '{shot_id}' has a missing or empty visual prompt ({visual_key or 'image_prompt'}).",
                    shot_id=shot_id,
                    location=f"{shot_loc}.{visual_key or 'image_prompt'}",
                    line=shot_line,
                )
            )

        if "video_prompt" in shot:
            vval = shot.get("video_prompt")
            if not isinstance(vval, str) or not vval.strip():
                findings.append(
                    QcFinding(
                        file=file_label,
                        category="continuity",
                        rule_id="CONTINUITY-PROMPT-EMPTY",
                        severity="error",
                        message=f"Shot '{shot_id}' has an empty 'video_prompt'.",
                        shot_id=shot_id,
                        location=f"{shot_loc}.video_prompt",
                        line=shot_line,
                    )
                )
        elif config.strict:
            findings.append(
                QcFinding(
                    file=file_label,
                    category="continuity",
                    rule_id="CONTINUITY-PROMPT-MISSING",
                    severity="warning",
                    message=f"Shot '{shot_id}' omits 'video_prompt'.",
                    shot_id=shot_id,
                    location=f"{shot_loc}.video_prompt",
                    line=shot_line,
                )
            )

        camera_val = ""
        for ckey in ("camera", "camera_prompt", "camera_movement", "framing"):
            c_raw = shot.get(ckey)
            if isinstance(c_raw, str) and c_raw.strip():
                camera_val = c_raw.strip()
                break
        if not camera_val:
            findings.append(
                QcFinding(
                    file=file_label,
                    category="continuity",
                    rule_id="CONTINUITY-CAMERA-EMPTY",
                    severity="error",
                    message=f"Shot '{shot_id}' is missing a non-empty camera prompt/direction.",
                    shot_id=shot_id,
                    location=f"{shot_loc}.camera",
                    line=shot_line,
                )
            )

        # Lighting prompt check (explicit shot lighting field -> scene visual_grammar.lighting -> prompt cues)
        explicit_lighting_key = next(
            (k for k in ("lighting", "lighting_prompt", "lighting_id") if k in shot),
            None,
        )
        if explicit_lighting_key is not None:
            lraw = shot.get(explicit_lighting_key)
            if not isinstance(lraw, str) or not lraw.strip():
                findings.append(
                    QcFinding(
                        file=file_label,
                        category="continuity",
                        rule_id="CONTINUITY-LIGHTING-EMPTY",
                        severity="error",
                        message=f"Shot '{shot_id}' has an empty '{explicit_lighting_key}' field.",
                        shot_id=shot_id,
                        location=f"{shot_loc}.{explicit_lighting_key}",
                        line=shot_line,
                    )
                )
        else:
            has_prompt_lighting = bool(visual_prompt and LIGHTING_CUE_RE.search(visual_prompt))
            if not scene_has_lighting and not has_prompt_lighting:
                findings.append(
                    QcFinding(
                        file=file_label,
                        category="continuity",
                        rule_id="CONTINUITY-LIGHTING-EMPTY",
                        severity="error",
                        message=(
                            f"Shot '{shot_id}' has no lighting specification (neither shot "
                            "'lighting', scene 'visual_grammar.lighting', nor lighting cues in prompt)."
                        ),
                        shot_id=shot_id,
                        location=f"{shot_loc}.lighting",
                        line=shot_line,
                    )
                )

        # --- 3f. WORLD_TOKENS character_ids / location_id / lock_sheet_id checks ---
        raw_cids: list[str] = []
        if isinstance(shot.get("character_ids"), list):
            raw_cids.extend(str(c) for c in shot["character_ids"] if isinstance(c, str) and c.strip())
        if isinstance(shot.get("character_id"), str) and shot["character_id"].strip():
            raw_cids.append(shot["character_id"].strip())

        for cid in raw_cids:
            if cid.lower() == "kora_chen":
                findings.append(
                    QcFinding(
                        file=file_label,
                        category="canon",
                        rule_id="CANON-KORA-NAME",
                        severity="error",
                        message=f"Shot '{shot_id}' uses forbidden character_id '{cid}'; canon ID is 'kora_vega'.",
                        shot_id=shot_id,
                        location=f"{shot_loc}.character_ids",
                        line=shot_line,
                        match=cid,
                    )
                )
            elif valid_chars and cid not in valid_chars and cid != "the_architect":
                findings.append(
                    QcFinding(
                        file=file_label,
                        category="canon",
                        rule_id="CANON-WORLD-TOKENS",
                        severity="error",
                        message=(
                            f"Shot '{shot_id}' references unknown character_id '{cid}' "
                            f"(valid WORLD_TOKENS: {sorted(valid_chars)})."
                        ),
                        shot_id=shot_id,
                        location=f"{shot_loc}.character_ids",
                        line=shot_line,
                        match=cid,
                    )
                )

        # Lock sheet checks for locked principals
        locked_in_shot = [c for c in raw_cids if char_locks.get(c)]
        declared_locks: set[str] = set()
        if isinstance(shot.get("lock_sheet_id"), str) and shot["lock_sheet_id"].strip():
            declared_locks.add(shot["lock_sheet_id"].strip())
        if isinstance(shot.get("lock_sheet_ids"), list):
            declared_locks.update(
                str(x).strip() for x in shot["lock_sheet_ids"] if isinstance(x, str) and x.strip()
            )
        if locked_in_shot:
            if not declared_locks:
                findings.append(
                    QcFinding(
                        file=file_label,
                        category="canon",
                        rule_id="CANON-LOCK-SHEET-MISSING",
                        severity="warning",
                        message=(
                            f"Shot '{shot_id}' includes locked principal(s) {locked_in_shot} "
                            "without lock_sheet_id / lock_sheet_ids."
                        ),
                        shot_id=shot_id,
                        location=f"{shot_loc}.lock_sheet_id",
                        line=shot_line,
                    )
                )
            else:
                for cid in locked_in_shot:
                    expected_lock = char_locks.get(cid)
                    if expected_lock and expected_lock not in declared_locks:
                        findings.append(
                            QcFinding(
                                file=file_label,
                                category="canon",
                                rule_id="CANON-CHAR-LOCK",
                                severity="error",
                                message=(
                                    f"Shot '{shot_id}' includes '{cid}' but lock_sheet_id(s) "
                                    f"{sorted(declared_locks)} do not include '{expected_lock}'."
                                ),
                                shot_id=shot_id,
                                location=f"{shot_loc}.lock_sheet_id",
                                line=shot_line,
                                match=cid,
                            )
                        )

        loc_id = shot.get("location_id")
        if isinstance(loc_id, str) and loc_id.strip():
            if valid_locs and loc_id.strip() not in valid_locs:
                findings.append(
                    QcFinding(
                        file=file_label,
                        category="canon",
                        rule_id="CANON-WORLD-TOKENS",
                        severity="error",
                        message=(
                            f"Shot '{shot_id}' references unknown location_id '{loc_id}' "
                            f"(not in WORLD_TOKENS.locations)."
                        ),
                        shot_id=shot_id,
                        location=f"{shot_loc}.location_id",
                        line=shot_line,
                        match=loc_id,
                    )
                )

        # --- 3g. Canon, AI-voice & visual lock checks on shot narrative/prompt fields ---
        findings.extend(
            _check_ai_voice_fields(
                shot,
                file_label=file_label,
                location=shot_loc,
                shot_id=shot_id,
                lines=lines,
            )
        )

        for pfield in ("image_prompt", "visual_prompt", "prompt", "video_prompt", "motion"):
            pval = shot.get(pfield)
            if isinstance(pval, str) and pval.strip():
                findings.extend(
                    _check_canon_text(
                        file_label,
                        pval,
                        location=f"{shot_loc}.{pfield}",
                        shot_id=shot_id,
                        base_line=_find_json_line(lines, pval),
                        check_dates=True,
                        check_film_locks=True,
                        check_stores=True,
                        check_chapter_counts=True,
                    )
                )

        # Editorial fields (`action`, `characters`, `dialogue`, `camera`, `lighting`, `wardrobe_ref`)
        # Checked for Canon v7.1 drifts (Kora sister/Chen, brand separation, legacy names, dates, pricing),
        # WITHOUT false-positiving on editorial screenplay terms like "cut to" or "Mark" in action/cues.
        for efield in ("action", "camera", "lighting", "wardrobe_ref", "location"):
            eval_s = shot.get(efield)
            if isinstance(eval_s, str) and eval_s.strip():
                findings.extend(
                    _check_canon_text(
                        file_label,
                        eval_s,
                        location=f"{shot_loc}.{efield}",
                        shot_id=shot_id,
                        base_line=_find_json_line(lines, eval_s),
                        check_dates=True,
                        check_film_locks=False,
                        check_stores=True,
                        check_chapter_counts=True,
                    )
                )

        # Check structured shot wardrobe dicts/strings for canon drifts
        for wkey in ("wardrobe", "character_wardrobe"):
            wval = shot.get(wkey)
            if isinstance(wval, Mapping):
                for wk, wdesc in wval.items():
                    if isinstance(wdesc, str) and wdesc.strip():
                        findings.extend(
                            _check_canon_text(
                                file_label,
                                wdesc,
                                location=f"{shot_loc}.{wkey}.{wk}",
                                shot_id=shot_id,
                                base_line=_find_json_line(lines, wdesc),
                                check_dates=True,
                                check_film_locks=False,
                                check_stores=True,
                                check_chapter_counts=True,
                            )
                        )
            elif isinstance(wval, str) and wval.strip():
                findings.extend(
                    _check_canon_text(
                        file_label,
                        wval,
                        location=f"{shot_loc}.{wkey}",
                        shot_id=shot_id,
                        base_line=_find_json_line(lines, wval),
                        check_dates=True,
                        check_film_locks=False,
                        check_stores=True,
                        check_chapter_counts=True,
                    )
                )

        if isinstance(shot.get("characters"), list):
            for c_idx, cname in enumerate(shot["characters"]):
                if isinstance(cname, str) and cname.strip():
                    findings.extend(
                        _check_canon_text(
                            file_label,
                            cname,
                            location=f"{shot_loc}.characters[{c_idx}]",
                            shot_id=shot_id,
                            base_line=_find_json_line(lines, cname),
                            check_dates=False,
                            check_film_locks=False,
                            check_stores=False,
                            check_chapter_counts=False,
                        )
                    )

        if isinstance(shot.get("dialogue"), list):
            for d_idx, dline in enumerate(shot["dialogue"]):
                if isinstance(dline, str) and dline.strip():
                    findings.extend(
                        _check_canon_text(
                            file_label,
                            dline,
                            location=f"{shot_loc}.dialogue[{d_idx}]",
                            shot_id=shot_id,
                            base_line=_find_json_line(lines, dline),
                            check_dates=True,
                            check_film_locks=False,
                            check_stores=True,
                            check_chapter_counts=True,
                        )
                    )

        # --- 3h. Character wardrobe continuity across consecutive shots ---
        shot_chars = _extract_shot_characters(shot)
        shot_wardrobes = _extract_character_wardrobes(shot, shot_chars)
        for cid, cur_wardrobe in shot_wardrobes.items():
            is_trans = _is_wardrobe_transition_shot(shot, cur_wardrobe)
            cur_classes = _classify_wardrobe_classes(cur_wardrobe)

            if cid in char_wardrobe_state:
                prev_wardrobe, prev_sid = char_wardrobe_state[cid]
                if not is_trans and not _check_wardrobe_compatible(prev_wardrobe, cur_wardrobe):
                    findings.append(
                        QcFinding(
                            file=file_label,
                            category="continuity",
                            rule_id="CONTINUITY-WARDROBE-DRIFT",
                            severity="error",
                            message=(
                                f"Unmotivated wardrobe change for '{cid}' between {prev_sid} "
                                f"({prev_wardrobe!r}) and {shot_id} ({cur_wardrobe!r}) "
                                "without a transition/scene-cut marker."
                            ),
                            shot_id=shot_id,
                            location=f"{shot_loc}.wardrobe_ref",
                            line=shot_line,
                            match=cur_wardrobe,
                        )
                    )
                elif (
                    cid == "mileo_chen"
                    and char_post_cut.get(cid)
                    and "level_7_tunic" in cur_classes
                    and "after_cut_underlayer" not in cur_classes
                    and not is_trans
                ):
                    findings.append(
                        QcFinding(
                            file=file_label,
                            category="continuity",
                            rule_id="CONTINUITY-WARDROBE-DRIFT",
                            severity="error",
                            message=(
                                f"Mileo Chen reverted to pre-cut Level-7 tunic in {shot_id} "
                                "after discarding it earlier in the scene."
                            ),
                            shot_id=shot_id,
                            location=f"{shot_loc}.wardrobe_ref",
                            line=shot_line,
                            match=cur_wardrobe,
                        )
                    )

            # Update character wardrobe state
            char_wardrobe_state[cid] = (cur_wardrobe, shot_id)
            if "after_cut_underlayer" in cur_classes:
                char_post_cut[cid] = True

        # --- 3i. Location continuity across consecutive shots ---
        cur_loc_id = loc_id.strip() if isinstance(loc_id, str) else ""
        cur_loc_text = str(shot.get("location") or "").strip()

        if prev_shot is not None:
            loc_transition = _is_location_transition_shot(shot, prev_shot)
            if cur_loc_id and prev_location_id and cur_loc_id != prev_location_id:
                if not loc_transition:
                    findings.append(
                        QcFinding(
                            file=file_label,
                            category="continuity",
                            rule_id="CONTINUITY-LOCATION-JUMP",
                            severity="error",
                            message=(
                                f"Unmotivated location jump from '{prev_location_id}' ({prev_shot_id}) "
                                f"to '{cur_loc_id}' ({shot_id}) without a transition or scene-cut marker."
                            ),
                            shot_id=shot_id,
                            location=f"{shot_loc}.location_id",
                            line=shot_line,
                            match=f"{prev_location_id}->{cur_loc_id}",
                        )
                    )
            elif not cur_loc_id and not prev_location_id and cur_loc_text and prev_location_text:
                if not loc_transition:
                    prev_toks = _location_tokens(prev_location_text)
                    cur_toks = _location_tokens(cur_loc_text)
                    if prev_toks and cur_toks and not (prev_toks & cur_toks):
                        findings.append(
                            QcFinding(
                                file=file_label,
                                category="continuity",
                                rule_id="CONTINUITY-LOCATION-JUMP",
                                severity="warning",
                                message=(
                                    f"Possible unmotivated location shift from {prev_location_text!r} "
                                    f"({prev_shot_id}) to {cur_loc_text!r} ({shot_id}) with no shared "
                                    "location cues or transition marker."
                                ),
                                shot_id=shot_id,
                                location=f"{shot_loc}.location",
                                line=shot_line,
                                match=cur_loc_text,
                            )
                        )

        prev_shot = shot
        prev_shot_id = shot_id
        if cur_loc_id:
            prev_location_id = cur_loc_id
        if cur_loc_text:
            prev_location_text = cur_loc_text

        # --- 3j. Per-shot audio / voiceover / caption tracks ---
        for track_key in ("voiceover", "vo", "captions", "subtitles", "audio_cues"):
            track_val = shot.get(track_key)
            if isinstance(track_val, list):
                t_findings, t_count = _audit_cue_track(
                    track_val,
                    file_label=file_label,
                    track_location=f"{shot_loc}.{track_key}",
                    config=config,
                    bound_min_s=0.0,
                    bound_max_s=shot_dur,
                    shot_id=shot_id,
                    default_timebase="shot",
                    lines=lines,
                )
                findings.extend(t_findings)
                cues_audited += t_count
            elif isinstance(track_val, Mapping):
                # Single cue dict or nested {"cues": [...]}
                nested = track_val.get("cues") or track_val.get("lines")
                if isinstance(nested, list):
                    t_findings, t_count = _audit_cue_track(
                        nested,
                        file_label=file_label,
                        track_location=f"{shot_loc}.{track_key}.cues",
                        config=config,
                        bound_min_s=0.0,
                        bound_max_s=shot_dur,
                        shot_id=shot_id,
                        default_timebase="shot",
                        lines=lines,
                    )
                    findings.extend(t_findings)
                    cues_audited += t_count
                elif any(k in track_val for k in ("start", "start_s", "start_ms", "text")):
                    t_findings, t_count = _audit_cue_track(
                        [track_val],
                        file_label=file_label,
                        track_location=f"{shot_loc}.{track_key}",
                        config=config,
                        bound_min_s=0.0,
                        bound_max_s=shot_dur,
                        shot_id=shot_id,
                        default_timebase="shot",
                        lines=lines,
                    )
                    findings.extend(t_findings)
                    cues_audited += t_count

    # 4. Sequential shot ID prefix & gap/order validation across the scene
    if len(seq_nums) > 1:
        unique_prefixes = set(seq_prefixes)
        if len(unique_prefixes) > 1:
            findings.append(
                QcFinding(
                    file=file_label,
                    category="continuity",
                    rule_id="CONTINUITY-SHOT-ID-PREFIX",
                    severity="error",
                    message=(
                        f"Inconsistent shot ID prefixes within storyboard: {sorted(unique_prefixes)}."
                    ),
                    location=_loc("shots"),
                    line=_find_json_line(lines, "shots"),
                )
            )
        else:
            start_expected = 1
            if "start_shot_index" in payload and payload["start_shot_index"] is not None:
                raw_start = _parse_finite_number(payload["start_shot_index"])
                if raw_start is None or raw_start < 1 or raw_start != int(raw_start):
                    findings.append(
                        QcFinding(
                            file=file_label,
                            category="continuity",
                            rule_id="CONTINUITY-SHOT-ORDER",
                            severity="error",
                            message=(
                                f"Invalid start_shot_index={payload['start_shot_index']!r}; "
                                "expected a positive integer."
                            ),
                            location=_loc("start_shot_index"),
                            line=_find_json_line(lines, "start_shot_index"),
                        )
                    )
                else:
                    start_expected = int(raw_start)
            first_num, first_sid, _ = seq_nums[0]
            if first_num != start_expected:
                findings.append(
                    QcFinding(
                        file=file_label,
                        category="continuity",
                        rule_id="CONTINUITY-SHOT-ID-GAP",
                        severity="error",
                        message=(
                            f"Shot sequence starts at {first_sid} (#{first_num}) instead of "
                            f"#{start_expected}."
                        ),
                        shot_id=first_sid,
                        location=_loc("shots[0].id"),
                        line=_find_json_line(lines, first_sid),
                        match=first_sid,
                    )
                )
            for pos in range(1, len(seq_nums)):
                prev_n, prev_sid_s, _ = seq_nums[pos - 1]
                cur_n, cur_sid_s, cur_idx = seq_nums[pos]
                if cur_n < prev_n:
                    findings.append(
                        QcFinding(
                            file=file_label,
                            category="continuity",
                            rule_id="CONTINUITY-SHOT-ID-ORDER",
                            severity="error",
                            message=(
                                f"Out-of-order shot ID '{cur_sid_s}' (#{cur_n}) follows "
                                f"'{prev_sid_s}' (#{prev_n})."
                            ),
                            shot_id=cur_sid_s,
                            location=_loc(f"shots[{cur_idx}].id"),
                            line=_find_json_line(lines, cur_sid_s),
                            match=cur_sid_s,
                        )
                    )
                elif cur_n > prev_n + 1:
                    missing = list(range(prev_n + 1, cur_n))
                    findings.append(
                        QcFinding(
                            file=file_label,
                            category="continuity",
                            rule_id="CONTINUITY-SHOT-ID-GAP",
                            severity="error",
                            message=(
                                f"Gap in sequential shot IDs between '{prev_sid_s}' and "
                                f"'{cur_sid_s}' (missing index(es): {missing})."
                            ),
                            shot_id=cur_sid_s,
                            location=_loc(f"shots[{cur_idx}].id"),
                            line=_find_json_line(lines, cur_sid_s),
                            match=cur_sid_s,
                        )
                    )

    # 5. Cross-shot and scene-vs-shot aspect ratio consistency & missing aspect warning
    if not payload.get("allow_mixed_aspect"):
        if len(shot_aspect_set) > 1:
            findings.append(
                QcFinding(
                    file=file_label,
                    category="continuity",
                    rule_id="CONTINUITY-ASPECT-MISMATCH",
                    severity="error",
                    message=(
                        f"Inconsistent aspect ratios across shots in same storyboard: "
                        f"{sorted(shot_aspect_set)}."
                    ),
                    location=_loc("shots"),
                    line=_find_json_line(lines, "shots"),
                )
            )
        elif scene_aspect_ratios and shot_aspect_set:
            scene_aspect_set = set(scene_aspect_ratios)
            mismatched = sorted(shot_aspect_set - scene_aspect_set)
            if mismatched:
                findings.append(
                    QcFinding(
                        file=file_label,
                        category="continuity",
                        rule_id="CONTINUITY-ASPECT-MISMATCH",
                        severity="error",
                        message=(
                            f"Shot aspect ratio(s) {mismatched} do not match scene declared "
                            f"aspect ratio(s) {sorted(scene_aspect_set)}."
                        ),
                        location=_loc("shots"),
                        line=_find_json_line(lines, "shots"),
                    )
                )
    if not scene_aspect_ratios and not shot_aspect_set:
        findings.append(
            QcFinding(
                file=file_label,
                category="continuity",
                rule_id="CONTINUITY-ASPECT-MISSING",
                severity="warning",
                message=(
                    "No aspect ratio declared on storyboard or shots "
                    f"(expected one of {sorted(VALID_ASPECT_RATIOS)})."
                ),
                location=_loc("visual_grammar"),
                line=1,
            )
        )

    # 6. Total scene duration budget check
    budget_max: float | None = None
    for bkey in (
        "duration_budget_s",
        "scene_duration_budget_s",
        "max_duration_s",
        "budget_duration_s",
        "max_scene_duration_s",
    ):
        if bkey in payload and payload[bkey] is not None:
            budget_max = _parse_finite_number(payload[bkey])
            if budget_max is None or budget_max <= 0:
                findings.append(
                    QcFinding(
                        file=file_label,
                        category="continuity",
                        rule_id="CONTINUITY-SCENE-BUDGET",
                        severity="error",
                        message=f"Invalid scene duration budget {bkey}={payload[bkey]!r}.",
                        location=_loc(bkey),
                        line=_find_json_line(lines, bkey),
                    )
                )
                budget_max = None
            break
    if budget_max is None:
        budget_max = config.max_scene_duration_s

    if total_duration_s > budget_max + TIME_EPSILON_S:
        findings.append(
            QcFinding(
                file=file_label,
                category="continuity",
                rule_id="CONTINUITY-SCENE-BUDGET",
                severity="error",
                message=(
                    f"Total scene duration {total_duration_s:.2f}s exceeds scene duration "
                    f"budget {budget_max:.2f}s."
                ),
                location=_loc("shots"),
                line=_find_json_line(lines, "shots"),
            )
        )

    for min_bkey in ("min_duration_s", "min_duration_budget_s"):
        if min_bkey in payload and payload[min_bkey] is not None:
            budget_min = _parse_finite_number(payload[min_bkey])
            if budget_min is None or budget_min <= 0:
                findings.append(
                    QcFinding(
                        file=file_label,
                        category="continuity",
                        rule_id="CONTINUITY-SCENE-BUDGET",
                        severity="error",
                        message=f"Invalid minimum scene budget {min_bkey}={payload[min_bkey]!r}.",
                        location=_loc(min_bkey),
                        line=_find_json_line(lines, min_bkey),
                    )
                )
            elif budget_min > budget_max + TIME_EPSILON_S:
                findings.append(
                    QcFinding(
                        file=file_label,
                        category="continuity",
                        rule_id="CONTINUITY-SCENE-BUDGET",
                        severity="error",
                        message=(
                            f"Minimum scene budget {min_bkey} ({budget_min:.2f}s) exceeds "
                            f"maximum scene budget ({budget_max:.2f}s)."
                        ),
                        location=_loc(min_bkey),
                        line=_find_json_line(lines, min_bkey),
                    )
                )
            elif total_duration_s < budget_min - TIME_EPSILON_S:
                findings.append(
                    QcFinding(
                        file=file_label,
                        category="continuity",
                        rule_id="CONTINUITY-SCENE-BUDGET",
                        severity="error",
                        message=(
                            f"Total scene duration {total_duration_s:.2f}s is below minimum scene "
                            f"budget {budget_min:.2f}s."
                        ),
                        location=_loc("shots"),
                        line=_find_json_line(lines, "shots"),
                    )
                )
            break

    # 7. Scene-level audio/caption tracks
    scene_bound = total_duration_s if total_duration_s > 0 else None
    for track_key in ("voiceover", "vo", "captions", "subtitles", "beats"):
        tval = payload.get(track_key)
        if isinstance(tval, list):
            t_findings, t_count = _audit_cue_track(
                tval,
                file_label=file_label,
                track_location=_loc(track_key),
                config=config,
                bound_min_s=0.0,
                bound_max_s=scene_bound,
                shot_windows=shot_windows,
                default_timebase="scene",
                lines=lines,
            )
            findings.extend(t_findings)
            cues_audited += t_count

    for audio_box_key in ("audio_manifest", "audio", "timing_manifest"):
        box = payload.get(audio_box_key)
        if isinstance(box, Mapping):
            findings.extend(
                _check_ai_voice_fields(
                    box,
                    file_label=file_label,
                    location=_loc(audio_box_key),
                    lines=lines,
                )
            )
            box_bound = _parse_finite_number(box.get("duration_s") or box.get("total_duration_s"))
            eff_bound = box_bound if box_bound is not None else scene_bound
            for sub_key in ("voiceover", "vo", "captions", "subtitles", "cues", "beats"):
                sval = box.get(sub_key)
                if isinstance(sval, list):
                    t_findings, t_count = _audit_cue_track(
                        sval,
                        file_label=file_label,
                        track_location=_loc(f"{audio_box_key}.{sub_key}"),
                        config=config,
                        bound_min_s=0.0,
                        bound_max_s=eff_bound,
                        shot_windows=shot_windows,
                        default_timebase="scene",
                        lines=lines,
                    )
                    findings.extend(t_findings)
                    cues_audited += t_count

    return findings, shots_audited, cues_audited


def _audit_single_shot_object(
    shot: Mapping[str, Any],
    *,
    file_label: str,
    lines: Sequence[str],
    config: QcConfig,
    world_tokens: Mapping[str, Any],
) -> tuple[list[QcFinding], int, int]:
    """Audit a standalone single-shot JSON file (e.g. shot_schema_v2.example.json)."""
    wrapped: dict[str, Any] = {"shots": [dict(shot)]}
    # Preserve standalone shot's declared order / aspect without triggering multi-shot start-at-1 errors
    if isinstance(shot.get("order"), int) and shot["order"] >= 1:
        # Temporarily normalize order for single-shot wrapper so standalone shot #2 passes cleanly
        shot_copy = dict(shot)
        shot_copy["order"] = 1
        wrapped["shots"] = [shot_copy]
    if "aspect_ratio" not in shot and "aspect" not in shot:
        # Detect aspect ratio declared in image_prompt (e.g., "anamorphic 2.39" / "16:9")
        ip = str(shot.get("image_prompt") or "")
        vr, _ = _extract_aspect_ratios(ip)
        if vr:
            wrapped["visual_grammar"] = {"aspect": vr[0]}
    return _audit_storyboard_object(
        wrapped,
        file_label=file_label,
        lines=lines,
        config=config,
        world_tokens=world_tokens,
    )


def _audit_json_payload(
    text: str,
    *,
    file_label: str,
    config: QcConfig,
    world_tokens: Mapping[str, Any],
    base_dir: Path | None,
) -> tuple[list[QcFinding], int, int]:
    """Audit any supported JSON film artifact (storyboard, single shot, prompt map, audio manifest)."""
    lines = text.splitlines()
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        return (
            [
                QcFinding(
                    file=file_label,
                    category="schema",
                    rule_id="SCHEMA-JSON-INVALID",
                    severity="error",
                    message=f"Malformed JSON file: {exc.msg}.",
                    line=max(1, exc.lineno),
                )
            ],
            0,
            0,
        )

    findings: list[QcFinding] = []
    shots_audited = 0
    cues_audited = 0

    # Pillar D: Hygiene across entire JSON tree
    findings.extend(
        _audit_json_hygiene_recursive(
            payload,
            file_label=file_label,
            path_prefix="",
            shot_id="",
            lines=lines,
            base_dir=base_dir,
            check_exists=config.check_assets_exist,
        )
    )

    # Dispatch by JSON artifact shape
    if isinstance(payload, list):
        # Standalone beats / captions / voiceover array
        t_findings, t_count = _audit_cue_track(
            payload,
            file_label=file_label,
            track_location="$",
            config=config,
            bound_min_s=0.0,
            bound_max_s=None,
            lines=lines,
        )
        findings.extend(t_findings)
        cues_audited += t_count
        return findings, shots_audited, cues_audited

    if not isinstance(payload, Mapping):
        return findings, shots_audited, cues_audited

    # Multi-scene master manifest (`{"scenes": [...]}` or `{"storyboards": [...]}`)
    for multi_key in ("scenes", "storyboards"):
        if isinstance(payload.get(multi_key), list):
            findings.extend(
                _check_manifest_canon_metadata(
                    payload,
                    file_label=file_label,
                    lines=lines,
                )
            )
            for s_idx, sc in enumerate(payload[multi_key]):
                if isinstance(sc, Mapping) and "shots" in sc:
                    sf, sc_shots, sc_cues = _audit_storyboard_object(
                        sc,
                        file_label=file_label,
                        lines=lines,
                        config=config,
                        world_tokens=world_tokens,
                        path_prefix=f"{multi_key}[{s_idx}]",
                    )
                    findings.extend(sf)
                    shots_audited += sc_shots
                    cues_audited += sc_cues
            return findings, shots_audited, cues_audited

    # Standard storyboard (`{"shots": [...]}`)
    if "shots" in payload:
        sf, sc_shots, sc_cues = _audit_storyboard_object(
            payload,
            file_label=file_label,
            lines=lines,
            config=config,
            world_tokens=world_tokens,
        )
        findings.extend(sf)
        shots_audited += sc_shots
        cues_audited += sc_cues
        return findings, shots_audited, cues_audited

    # Standalone single-shot JSON (`shot_schema_v2.example.json`)
    if "id" in payload and any(k in payload for k in ("image_prompt", "video_prompt", "visual_prompt")):
        sf, sc_shots, sc_cues = _audit_single_shot_object(
            payload,
            file_label=file_label,
            lines=lines,
            config=config,
            world_tokens=world_tokens,
        )
        findings.extend(sf)
        shots_audited += sc_shots
        cues_audited += sc_cues
        return findings, shots_audited, cues_audited

    # Standalone audio / caption timing manifest
    audio_track_keys = ("voiceover", "vo", "captions", "subtitles", "beats", "cues", "tracks")
    if any(k in payload for k in audio_track_keys):
        findings.extend(
            _check_manifest_canon_metadata(
                payload,
                file_label=file_label,
                lines=lines,
            )
        )
        bound_max = _parse_finite_number(
            payload.get("duration_s")
            or payload.get("total_duration_s")
            or payload.get("shot_duration_s")
            or payload.get("duration_budget_s")
        )
        for k in ("voiceover", "vo", "captions", "subtitles", "beats", "cues"):
            val = payload.get(k)
            if isinstance(val, list):
                t_findings, t_count = _audit_cue_track(
                    val,
                    file_label=file_label,
                    track_location=k,
                    config=config,
                    bound_min_s=0.0,
                    bound_max_s=bound_max,
                    lines=lines,
                )
                findings.extend(t_findings)
                cues_audited += t_count
        if isinstance(payload.get("tracks"), list):
            for ti, tr in enumerate(payload["tracks"]):
                if isinstance(tr, Mapping):
                    findings.extend(
                        _check_ai_voice_fields(
                            tr,
                            file_label=file_label,
                            location=f"tracks[{ti}]",
                            lines=lines,
                        )
                    )
                    tr_bound = _parse_finite_number(tr.get("duration_s")) or bound_max
                    for ck in ("cues", "captions", "voiceover", "beats"):
                        if isinstance(tr.get(ck), list):
                            t_findings, t_count = _audit_cue_track(
                                tr[ck],
                                file_label=file_label,
                                track_location=f"tracks[{ti}].{ck}",
                                config=config,
                                bound_min_s=0.0,
                                bound_max_s=tr_bound,
                                lines=lines,
                            )
                            findings.extend(t_findings)
                            cues_audited += t_count
        return findings, shots_audited, cues_audited

    # Prompt-map JSON (like OPENING.json / KNOTS.json) or generic JSON document
    for key, val in payload.items():
        if isinstance(val, Mapping):
            for pkey in ("prompt", "image_prompt", "video_prompt", "motion"):
                pval = val.get(pkey)
                if isinstance(pval, str):
                    if not pval.strip():
                        findings.append(
                            QcFinding(
                                file=file_label,
                                category="continuity",
                                rule_id="CONTINUITY-PROMPT-EMPTY",
                                severity="error",
                                message=f"Prompt entry '{key}.{pkey}' is empty.",
                                shot_id=str(key),
                                location=f"{key}.{pkey}",
                                line=_find_json_line(lines, key),
                            )
                        )
                    else:
                        findings.extend(
                            _check_canon_text(
                                file_label,
                                pval,
                                location=f"{key}.{pkey}",
                                shot_id=str(key),
                                base_line=_find_json_line(lines, pval),
                                check_dates=True,
                                check_film_locks=True,
                                check_stores=True,
                                check_chapter_counts=True,
                            )
                        )
            if isinstance(val.get("dialogue"), list):
                for di, dline in enumerate(val["dialogue"]):
                    if isinstance(dline, str) and dline.strip():
                        findings.extend(
                            _check_canon_text(
                                file_label,
                                dline,
                                location=f"{key}.dialogue[{di}]",
                                shot_id=str(key),
                                base_line=_find_json_line(lines, dline),
                                check_dates=True,
                                check_film_locks=False,
                                check_stores=True,
                                check_chapter_counts=True,
                            )
                        )
        elif isinstance(val, str) and key.lower() not in TIMESTAMP_META_KEYS and key.lower() not in SINGLE_PATH_KEYS:
            findings.extend(
                _check_canon_text(
                    file_label,
                    val,
                    location=key,
                    base_line=_find_json_line(lines, val),
                    check_dates=True,
                    check_film_locks=key.lower() in ("prompt", "image_prompt", "video_prompt"),
                    check_stores=True,
                    check_chapter_counts=True,
                )
            )

    return findings, shots_audited, cues_audited


def _audit_srt_payload(
    text: str,
    *,
    file_label: str,
    config: QcConfig,
) -> tuple[list[QcFinding], int]:
    """Audit a standalone SRT subtitle/caption file."""
    findings: list[QcFinding] = []
    cues, parse_errors = shortform_assembler.parse_srt(text)
    for err in parse_errors:
        findings.append(
            QcFinding(
                file=file_label,
                category="audio_sync",
                rule_id="AUDIO-SRT-SYNTAX",
                severity="error",
                message=err,
                location="srt",
            )
        )

    findings.extend(_check_placeholders_in_text(file_label, text, location="srt", base_line=1))

    cue_dicts = [
        {"start_s": c.start_s, "end_s": c.end_s, "text": c.text}
        for c in cues
    ]
    t_findings, t_count = _audit_cue_track(
        cue_dicts,
        file_label=file_label,
        track_location="srt",
        config=config,
        bound_min_s=0.0,
        bound_max_s=None,
        lines=text.splitlines(),
    )
    findings.extend(t_findings)
    return findings, t_count


def _audit_text_payload(
    text: str,
    *,
    file_label: str,
    config: QcConfig,
    base_dir: Path | None,
) -> list[QcFinding]:
    """Audit a markdown or plain-text prompt / storyboard / script file."""
    findings: list[QcFinding] = []
    findings.extend(
        _check_canon_text(
            file_label,
            text,
            location="text",
            base_line=1,
            check_dates=True,
            check_film_locks=True,
            check_stores=True,
            check_chapter_counts=True,
        )
    )
    findings.extend(_check_placeholders_in_text(file_label, text, location="text", base_line=1))

    # Check local asset links in markdown (`![alt](path)` / `[label](path)`)
    for m in MD_LINK_RE.finditer(text):
        raw_target = (m.group(1) or m.group(2) or "").strip()
        if not raw_target or raw_target.startswith("#") or raw_target.lower().startswith(("http://", "https://", "mailto:")):
            continue
        line_no = _line_for_offset(text, m.start())
        findings.extend(
            validate_local_asset_path(
                raw_target,
                file_label=file_label,
                location="markdown_link",
                line=line_no,
                base_dir=base_dir,
                check_exists=config.check_assets_exist,
            )
        )

    return findings


# ---------------------------------------------------------------------------
# Public Library API
# ---------------------------------------------------------------------------

def audit_content(
    text: str,
    *,
    file_label: str = "<memory>.json",
    suffix: str | None = None,
    config: QcConfig | None = None,
) -> AuditReport:
    """Audit an in-memory storyboard, prompt, caption, or SRT payload."""
    cfg = config or QcConfig()
    tokens = cfg.world_tokens if cfg.world_tokens is not None else canon_lint.load_world_tokens()
    ext = (suffix or Path(file_label).suffix or ".json").lower()
    if text.startswith("\ufeff"):
        text = text.lstrip("\ufeff")

    findings: list[QcFinding] = []
    shots_audited = 0
    cues_audited = 0

    if ext == ".json":
        findings, shots_audited, cues_audited = _audit_json_payload(
            text,
            file_label=file_label,
            config=cfg,
            world_tokens=tokens,
            base_dir=cfg.base_dir,
        )
    elif ext == ".srt":
        findings, cues_audited = _audit_srt_payload(text, file_label=file_label, config=cfg)
    else:
        findings = _audit_text_payload(
            text, file_label=file_label, config=cfg, base_dir=cfg.base_dir
        )

    deduped = _dedupe_and_sort(findings)
    return AuditReport(
        findings=deduped,
        files_scanned=1,
        shots_audited=shots_audited,
        cues_audited=cues_audited,
        strict=cfg.strict,
    )


def audit_file(
    path: Path,
    *,
    config: QcConfig | None = None,
    base_dir: Path | None = None,
) -> AuditReport:
    """Read and audit a single file on disk."""
    cfg = config or QcConfig()
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    eff_base = cfg.base_dir or base_dir or path.resolve().parent
    effective_cfg = dataclasses.replace(cfg, base_dir=eff_base)
    if base_dir is not None:
        try:
            label = path.resolve().relative_to(base_dir.resolve()).as_posix()
        except ValueError:
            label = path.as_posix()
    else:
        label = path.as_posix()
    return audit_content(text, file_label=label, suffix=path.suffix, config=effective_cfg)


def audit_paths(
    targets: Sequence[Path],
    *,
    config: QcConfig | None = None,
    extensions: Sequence[str] = DEFAULT_EXTENSIONS,
) -> tuple[AuditReport, list[Path]]:
    """Discover and audit all matching files under target paths.

    Returns (AuditReport, missing_targets).
    """
    cfg = config or QcConfig()
    tokens = cfg.world_tokens if cfg.world_tokens is not None else canon_lint.load_world_tokens()
    eff_cfg = dataclasses.replace(cfg, world_tokens=tokens)

    files, missing = canon_lint.discover_files(targets, extensions=extensions)
    all_findings: list[QcFinding] = []
    total_shots = 0
    total_cues = 0

    for fpath in files:
        rep = audit_file(fpath, config=eff_cfg)
        all_findings.extend(rep.findings)
        total_shots += rep.shots_audited
        total_cues += rep.cues_audited

    return (
        AuditReport(
            findings=_dedupe_and_sort(all_findings),
            files_scanned=len(files),
            shots_audited=total_shots,
            cues_audited=total_cues,
            strict=eff_cfg.strict,
        ),
        missing,
    )


def _dedupe_and_sort(findings: Sequence[QcFinding]) -> list[QcFinding]:
    unique: dict[tuple[str, str, str, str, int, str, str], QcFinding] = {}
    for f in findings:
        key = (f.file, f.category, f.rule_id, f.shot_id, f.line, f.location, f.message)
        if key not in unique:
            unique[key] = f
    return sorted(
        unique.values(),
        key=lambda f: (f.file, f.line, f.shot_id, f.category, f.rule_id, f.location),
    )


# ---------------------------------------------------------------------------
# Report formatters
# ---------------------------------------------------------------------------

def format_text_report(report: AuditReport) -> str:
    lines: list[str] = []
    for f in report.findings:
        loc_bits = [f.file]
        if f.line > 0:
            loc_bits.append(str(f.line))
        prefix = ":".join(loc_bits)
        shot_tag = f" ({f.shot_id})" if f.shot_id else ""
        lines.append(
            f"{prefix} {f.severity.upper()} [{f.category}/{f.rule_id}]{shot_tag} {f.message}"
        )

    status = "PASS" if report.passed else "FAIL"
    mode = "strict" if report.strict else "standard"
    lines.append(
        f"{status} (canon={CANON_VERSION}, mode={mode}, files={report.files_scanned}, "
        f"shots={report.shots_audited}, cues={report.cues_audited}, "
        f"errors={report.error_count}, warnings={report.warning_count})"
    )
    return "\n".join(lines)


def format_json_report(report: AuditReport) -> str:
    return json.dumps(report.to_dict(), indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------

def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="canon_continuity_qc",
        description=(
            "Fractured Code (v7.1) Visual Canon & Storyboard Continuity Validator. "
            "Exit codes: 0=pass, 1=fail, 2=usage/path error."
        ),
    )
    parser.add_argument(
        "--version",
        "-V",
        action="version",
        version=f"{TOOL_NAME} {TOOL_VERSION}",
    )
    parser.add_argument(
        "paths",
        nargs="+",
        help="Target storyboard/manifest/prompt/SRT file(s) or directory(ies) to validate.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail with exit code 1 on warnings as well as errors, and enforce stricter completeness checks.",
    )
    parser.add_argument(
        "--json",
        dest="json_output",
        action="store_true",
        help="Emit machine-readable JSON report to stdout (or --output).",
    )
    parser.add_argument(
        "--ext",
        default=",".join(DEFAULT_EXTENSIONS),
        help="Comma-separated file extensions to include when scanning directories.",
    )
    parser.add_argument(
        "--world-tokens",
        type=Path,
        default=None,
        help="Explicit path to WORLD_TOKENS.json.",
    )
    parser.add_argument(
        "--min-shot-duration",
        type=float,
        default=DEFAULT_MIN_SHOT_DURATION_S,
        help=f"Minimum valid shot duration in seconds (default: {DEFAULT_MIN_SHOT_DURATION_S}).",
    )
    parser.add_argument(
        "--max-shot-duration",
        type=float,
        default=DEFAULT_MAX_SHOT_DURATION_S,
        help=f"Maximum valid shot duration in seconds (default: {DEFAULT_MAX_SHOT_DURATION_S}).",
    )
    parser.add_argument(
        "--max-scene-duration",
        type=float,
        default=DEFAULT_MAX_SCENE_DURATION_S,
        help=f"Default maximum total scene duration budget in seconds (default: {DEFAULT_MAX_SCENE_DURATION_S}).",
    )
    parser.add_argument(
        "--max-wpm",
        type=float,
        default=DEFAULT_MAX_WPM,
        help=f"Maximum readable WPM for voiceover/captions (default: {DEFAULT_MAX_WPM}).",
    )
    parser.add_argument(
        "--warn-wpm",
        type=float,
        default=DEFAULT_WARN_WPM,
        help=f"Warning WPM threshold for voiceover/captions (default: {DEFAULT_WARN_WPM}).",
    )
    parser.add_argument(
        "--base-dir",
        type=Path,
        default=None,
        help="Optional root directory for local asset symlink-containment and existence checks.",
    )
    parser.add_argument(
        "--check-assets-exist",
        action="store_true",
        help="Fail if referenced relative local asset paths do not exist on disk.",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        default=None,
        help="Optional output file path for the report.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Allow overwriting an existing --output file.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
        return 0 if code == 0 else 2

    # Validate numeric CLI parameters
    if (
        not math.isfinite(args.min_shot_duration)
        or not math.isfinite(args.max_shot_duration)
        or not math.isfinite(args.max_scene_duration)
        or not math.isfinite(args.max_wpm)
        or not math.isfinite(args.warn_wpm)
        or args.min_shot_duration <= 0
        or args.max_shot_duration < args.min_shot_duration
        or args.max_scene_duration <= 0
        or args.max_wpm <= 0
        or args.warn_wpm <= 0
        or args.warn_wpm > args.max_wpm
    ):
        print("Error: invalid numeric duration or WPM bounds.", file=sys.stderr)
        return 2

    extensions = [e.strip() for e in args.ext.split(",") if e.strip()]
    if not extensions:
        print("Error: --ext must specify at least one file extension.", file=sys.stderr)
        return 2

    if args.base_dir is not None and not args.base_dir.is_dir():
        print(f"Error: --base-dir not found or not a directory: {args.base_dir}", file=sys.stderr)
        return 2

    try:
        world_tokens = canon_lint.load_world_tokens(args.world_tokens)
    except (FileNotFoundError, ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    targets = [Path(p) for p in args.paths]
    files, missing = canon_lint.discover_files(targets, extensions=extensions)
    if missing:
        for m in missing:
            print(f"Error: path not found: {m}", file=sys.stderr)
        return 2
    if not files:
        print("Error: no matching files found to audit.", file=sys.stderr)
        return 2

    if args.output is not None:
        if args.output.is_dir():
            print(f"Error: --output path is a directory: {args.output}", file=sys.stderr)
            return 2
        out_res = args.output.resolve()
        if any(f.resolve() == out_res for f in files):
            print(f"Error: --output cannot overwrite an input file: {args.output}", file=sys.stderr)
            return 2
        if (args.output.exists() or args.output.is_symlink()) and not args.overwrite:
            print(
                f"Error: output file already exists (pass --overwrite to replace): {args.output}",
                file=sys.stderr,
            )
            return 2

    cfg = QcConfig(
        strict=args.strict,
        min_shot_duration_s=args.min_shot_duration,
        max_shot_duration_s=args.max_shot_duration,
        max_scene_duration_s=args.max_scene_duration,
        warn_wpm=args.warn_wpm,
        max_wpm=args.max_wpm,
        check_assets_exist=args.check_assets_exist,
        base_dir=args.base_dir,
        world_tokens=world_tokens,
    )

    all_findings: list[QcFinding] = []
    total_shots = 0
    total_cues = 0
    for fpath in files:
        try:
            rep = audit_file(fpath, config=cfg)
        except OSError as exc:
            print(f"Error: cannot read file {fpath}: {exc}", file=sys.stderr)
            return 2
        all_findings.extend(rep.findings)
        total_shots += rep.shots_audited
        total_cues += rep.cues_audited

    report = AuditReport(
        findings=_dedupe_and_sort(all_findings),
        files_scanned=len(files),
        shots_audited=total_shots,
        cues_audited=total_cues,
        strict=cfg.strict,
    )

    rendered = format_json_report(report) if args.json_output else format_text_report(report)
    if args.output is not None:
        try:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(rendered + "\n", encoding="utf-8")
        except OSError as exc:
            print(f"Error: cannot write report to {args.output}: {exc}", file=sys.stderr)
            return 2
    else:
        try:
            print(rendered)
        except BrokenPipeError:
            pass

    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
