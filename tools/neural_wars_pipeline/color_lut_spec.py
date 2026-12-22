#!/usr/bin/env python3
"""Deterministic Color-Grading & Visual-Continuity LUT/Palette Spec Validator (Canon v7.1).

Fail-closed validator and color-continuity report exporter for *The Neural Wars*
(Book 1: *Fractured Code*, Canon v7.1) cuts across Rec.709 SDR (`rec709_sdr`),
HDR10 PQ (`hdr10_pq`), and HDR HLG (`hdr_hlg`) delivery profiles.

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
       `report_sha256`, zero volatile timestamps) and injection-safe Markdown export
       written atomically via `O_CREAT | O_EXCL | O_NOFOLLOW`.
  2. Rec.709 / HDR Transfer & Color-Space Bounds:
     - `rec709_sdr`: `color_space="bt709"`, `transfer="bt709"`, `primaries="bt709"`,
       `bit_depth` in `{8, 10, 12}`, `peak_nits` in `[80.0, 120.0]`.
     - `hdr10_pq`: `color_space="bt2020"`, `transfer="pq"`, `primaries="bt2020"`,
       `bit_depth` in `{10, 12}`, `peak_nits` in `[400.0, 4000.0]`.
     - `hdr_hlg`: `color_space="bt2020"`, `transfer="hlg"`, `primaries="bt2020"`,
       `bit_depth` in `{10, 12}`, `peak_nits` in `[400.0, 4000.0]`.
     - Validates `white_point` (`"D65"`), finite numeric `peak_nits`, `min_black_nits`
       (`>= 0.0`, `< peak_nits`), and `lut_intensity` in `(0.0, 1.0]` (strictly rejecting
       bool-as-int/float, `NaN`, `Infinity`).
  3. LUT Cube / Preset Reference Integrity:
     - Non-empty `luts` list with unique canonical `lut_id`, `format` in
       `{"cube_3d", "cube_1d", "cdl_preset"}`, valid `grid_size` (`{17, 33, 65}` for
       `cube_3d`, `>= 2` for `cube_1d`), and safe relative `lut_path` ending in `.cube`
       or `.cdl` (strictly rejecting `..`, absolute paths, Windows drive prefixes,
       backslashes, URI schemes, NUL bytes, and control chars).
     - Rejects any shot `lut_ref` pointing to an undeclared `lut_id`.
  4. Palette Contrast & Luminance Continuity Across Shots:
     - Non-empty `shots` list with strictly sequential `shot_index` (`1..N`) and unique
       canonical `shot_id`.
     - Validates `key_palette` (non-empty list of `#RRGGBB` hex colors), deterministic
       WCAG 2.1 relative luminance & pairwise palette contrast ratio, `avg_luma_ire`
       in `[0.0, 100.0]`, `contrast_ratio` in `[1.5, 10000.0]`, and `scene_mood` /
       `continuity_note`.
     - Flags adjacent shot `avg_luma_ire` jumps exceeding `max_luma_delta_ire`
       (default `35.0`) unless `intentional_flash_cut: true` with a non-empty
       `continuity_note`.
  5. Mandatory `"Made with AI"` Disclosure:
     - Requires explicit `ai_disclosure` containing genuine Latin ASCII `"Made with AI"`
       (blocks homoglyph, ZWSP, combining-mark, BiDi, negation, and flag suppression).
  6. Zero AI Voice Provenance Guard:
     - Requires `voice_mode` in `{"human_nico", "captions_only"}` and rejects any AI
       voice, TTS, synthetic narrator, or voice-clone indicator across all fields
       (NFKC + homoglyph + zero-width + combining-mark normalization).
  7. Canon v7.1 Lint & Hygiene:
     - Enforces 15 chapters + epilogue, Kora Vega = Mileo's partner (never sister/Chen),
       `"2027"` launch year only (no exact dates), zero store/marketplace names, strict
       brand separation / zero mainnet/crypto leaks, zero investment language, zero
       legacy names, and zero secrets/placeholders.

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
        storyboard_pack,
    )
    from tools.neural_wars_pipeline import visual_drift_preqc as preqc
else:
    from . import (
        CANON_VERSION,
        audio_spec,
        canon_continuity_qc,
        canon_lint,
        festival_bundle,
        storyboard_pack,
    )
    from . import visual_drift_preqc as preqc

TOOL_NAME = preqc.TOOL_NAME
TOOL_VERSION = preqc.TOOL_VERSION
SCHEMA_VERSION = "1.0.0"
REPORT_TYPE = "color_lut_spec_validation"

DEFAULT_MAX_BYTES = 2 * 1024 * 1024  # 2 MiB default input JSON cap
MAX_ALLOWED_BYTES = 16 * 1024 * 1024  # 16 MiB hard ceiling
MAX_JSON_NESTING_DEPTH = 20  # Strict nesting depth cap (> 20 rejected)

DEFAULT_MAX_LUMA_DELTA_IRE = 35.0
MIN_LUMA_IRE = 0.0
MAX_LUMA_IRE = 100.0
MIN_CONTRAST_RATIO = 1.5
MAX_CONTRAST_RATIO = 10000.0
MIN_PALETTE_WCAG_CONTRAST = 1.5

MAX_LUTS = 200
MAX_SHOTS = 500
MAX_PALETTE_COLORS_PER_SHOT = 32
MAX_URL_DECODE_PASSES = 16

ALLOWED_WHITE_POINTS: frozenset[str] = frozenset({"D65"})
ALLOWED_LUT_FORMATS: frozenset[str] = frozenset({"cube_3d", "cube_1d", "cdl_preset"})
ALLOWED_CUBE_3D_GRID_SIZES: frozenset[int] = frozenset({17, 33, 65})
MIN_CUBE_1D_GRID_SIZE = 2
MAX_CUBE_1D_GRID_SIZE = 65536
ALLOWED_LUT_EXTENSIONS: frozenset[str] = frozenset({".cube", ".cdl"})
ALLOWED_VOICE_MODES: frozenset[str] = frozenset({"human_nico", "captions_only"})

CANON_CHAPTER_COUNT = festival_bundle.CANON_CHAPTER_COUNT
CANON_LAUNCH_PRICE_USD = festival_bundle.CANON_LAUNCH_PRICE_USD
CANON_REGULAR_PRICE_USD = festival_bundle.CANON_REGULAR_PRICE_USD
CANON_RELEASE_YEAR = festival_bundle.CANON_RELEASE_YEAR

_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_READ_CHUNK_SIZE = 65536
_URI_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]{1,}:")
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_STRICT_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$", re.ASCII)
_SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$", re.ASCII)

GATE_NAMES: tuple[str, ...] = (
    "io_and_strict_json",
    "color_profile_and_transfer",
    "lut_reference_integrity",
    "palette_and_luminance_continuity",
    "mandatory_ai_disclosure",
    "zero_ai_voice_provenance",
    "canon_v7_1",
)

# ---------------------------------------------------------------------------
# Color Profile Specifications, Config, Findings & Errors
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class ColorProfileSpec:
    """Immutable Rec.709 / HDR transfer, color-space, bit-depth, and nit bounds."""

    name: str
    color_space: str
    transfer: str
    primaries: str
    allowed_bit_depths: tuple[int, ...]
    peak_nits_min: float
    peak_nits_max: float
    allowed_white_points: tuple[str, ...]
    description: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed_bit_depths": list(self.allowed_bit_depths),
            "allowed_white_points": list(self.allowed_white_points),
            "color_space": self.color_space,
            "description": self.description,
            "name": self.name,
            "peak_nits_max": self.peak_nits_max,
            "peak_nits_min": self.peak_nits_min,
            "primaries": self.primaries,
            "transfer": self.transfer,
        }


COLOR_PROFILES: Mapping[str, ColorProfileSpec] = {
    "rec709_sdr": ColorProfileSpec(
        name="rec709_sdr",
        color_space="bt709",
        transfer="bt709",
        primaries="bt709",
        allowed_bit_depths=(8, 10, 12),
        peak_nits_min=80.0,
        peak_nits_max=120.0,
        allowed_white_points=("D65",),
        description="Rec.709 SDR master (BT.709/BT.709/BT.709, 8/10/12-bit, 80–120 nits, D65)",
    ),
    "hdr10_pq": ColorProfileSpec(
        name="hdr10_pq",
        color_space="bt2020",
        transfer="pq",
        primaries="bt2020",
        allowed_bit_depths=(10, 12),
        peak_nits_min=400.0,
        peak_nits_max=4000.0,
        allowed_white_points=("D65",),
        description="HDR10 PQ master (BT.2020/ST 2084 PQ/BT.2020, 10/12-bit, 400–4000 nits, D65)",
    ),
    "hdr_hlg": ColorProfileSpec(
        name="hdr_hlg",
        color_space="bt2020",
        transfer="hlg",
        primaries="bt2020",
        allowed_bit_depths=(10, 12),
        peak_nits_min=400.0,
        peak_nits_max=4000.0,
        allowed_white_points=("D65",),
        description="HDR HLG broadcast master (BT.2020/HLG/BT.2020, 10/12-bit, 400–4000 nits, D65)",
    ),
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


def _canon_float(value: float, digits: int = 4) -> float:
    rounded = round(float(value), digits)
    return 0.0 if rounded == 0.0 else rounded


def _fold_text(text: str) -> str:
    return storyboard_pack._fold_storyboard_text(text)


def _has_control_whitespace(text: str) -> bool:
    return storyboard_pack._has_control_whitespace(text)


def _has_obfuscation(text: str, *, allow_whitespace_controls: bool = True) -> bool:
    return storyboard_pack._has_storyboard_obfuscation(
        text, allow_whitespace_controls=allow_whitespace_controls
    )


def _scan_text_for_ai_voice(
    raw_text: str,
    *,
    allow_policy_negation: bool,
    strict_voice_field: bool = False,
) -> str | None:
    return storyboard_pack._scan_storyboard_text_for_ai_voice(
        raw_text,
        allow_policy_negation=allow_policy_negation,
        strict_voice_field=strict_voice_field,
    )


@dataclasses.dataclass(frozen=True)
class ColorLutConfig:
    """Validated configuration for color-luts validation."""

    max_bytes: int = DEFAULT_MAX_BYTES
    max_depth: int = MAX_JSON_NESTING_DEPTH
    max_luma_delta_ire: float = DEFAULT_MAX_LUMA_DELTA_IRE
    strict: bool = False

    def __post_init__(self) -> None:
        if not _is_strict_int(self.max_bytes) or not (1 <= self.max_bytes <= MAX_ALLOWED_BYTES):
            raise ColorLutSpecError(
                f"max_bytes must be an integer in [1, {MAX_ALLOWED_BYTES}] (got {self.max_bytes!r}).",
                exit_code=2,
            )
        if not _is_strict_int(self.max_depth) or not (1 <= self.max_depth <= MAX_JSON_NESTING_DEPTH):
            raise ColorLutSpecError(
                f"max_depth must be an integer in [1, {MAX_JSON_NESTING_DEPTH}] (got {self.max_depth!r}).",
                exit_code=2,
            )
        if not _is_strict_finite_number(self.max_luma_delta_ire) or not (
            0.0 < float(self.max_luma_delta_ire) <= MAX_LUMA_IRE
        ):
            raise ColorLutSpecError(
                f"max_luma_delta_ire must be a finite number in (0.0, {MAX_LUMA_IRE}] "
                f"(got {self.max_luma_delta_ire!r}).",
                exit_code=2,
            )
        if not isinstance(self.strict, bool):
            raise ColorLutSpecError(
                f"strict must be a boolean (got {self.strict!r}).",
                exit_code=2,
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_bytes": int(self.max_bytes),
            "max_depth": int(self.max_depth),
            "max_luma_delta_ire": _canon_float(float(self.max_luma_delta_ire), 3),
            "strict": bool(self.strict),
        }


@dataclasses.dataclass(frozen=True)
class ColorLutFinding:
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


class ColorLutSpecError(ValueError):
    """Fail-closed I/O, security, strict-JSON, or CLI configuration error."""

    def __init__(
        self,
        message: str,
        *,
        findings: Sequence[ColorLutFinding] = (),
        exit_code: int = 2,
    ) -> None:
        super().__init__(message)
        self.findings: tuple[ColorLutFinding, ...] = tuple(findings)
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
    """Iteratively enforce depth <= max_depth, JSON-native types, zero NUL chars, and finite floats."""
    stack: list[tuple[Any, str, int]] = [(obj, "$", 0)]
    nul_paths: list[str] = []
    non_finite_paths: list[str] = []
    invalid_type_paths: list[tuple[str, str]] = []

    while stack:
        cur, cur_path, depth = stack.pop()
        if isinstance(cur, Mapping):
            next_depth = depth + 1
            if next_depth > max_depth:
                raise ColorLutSpecError(
                    f"JSON nesting depth {next_depth} exceeds maximum allowed ({max_depth}) at {cur_path} ({label}).",
                    findings=[
                        ColorLutFinding(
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
                raise ColorLutSpecError(
                    f"JSON nesting depth {next_depth} exceeds maximum allowed ({max_depth}) at {cur_path} ({label}).",
                    findings=[
                        ColorLutFinding(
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
        raise ColorLutSpecError(
            f"Unsupported non-JSON value type(s) in {label}: {desc}",
            findings=[
                ColorLutFinding(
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
        raise ColorLutSpecError(
            f"Refusing embedded NUL character (\\u0000) in JSON ({label}): {', '.join(nul_paths)}",
            findings=[
                ColorLutFinding(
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
        raise ColorLutSpecError(
            f"Non-finite floating-point value(s) forbidden ({label}): {', '.join(non_finite_paths)}",
            findings=[
                ColorLutFinding(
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
        raise ColorLutSpecError(
            f"JSON nesting depth exceeded ({label}): {exc}",
            findings=[ColorLutFinding("io_and_strict_json", "JSON_DEPTH_EXCEEDED", label, str(exc))],
            exit_code=2,
        ) from exc
    except (json.JSONDecodeError, ValueError) as exc:
        code = (
            "DUPLICATE_JSON_KEY"
            if "Duplicate JSON object key" in str(exc)
            else "INVALID_OR_NON_FINITE_JSON"
        )
        raise ColorLutSpecError(
            f"Invalid or non-finite JSON ({label}): {exc}",
            findings=[ColorLutFinding("io_and_strict_json", code, label, str(exc))],
            exit_code=2,
        ) from exc

    if not isinstance(parsed, dict):
        raise ColorLutSpecError(
            f"Color LUT spec ({label}) must be a top-level JSON object (got {type(parsed).__name__}).",
            findings=[
                ColorLutFinding(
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
        raise ColorLutSpecError(
            f"Non-finite floating-point value(s) forbidden in JSON output: {', '.join(bad_paths)}",
            findings=[
                ColorLutFinding("io_and_strict_json", "NON_FINITE_NUMBER", p, "NaN/Infinity forbidden.")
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
        raise ColorLutSpecError(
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
        raise ColorLutSpecError(
            str(exc),
            findings=[
                ColorLutFinding("io_and_strict_json", v.code, v.location, v.message)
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
        raise ColorLutSpecError(
            f"Refusing excessively URL-encoded path for {label}: {raw!r}",
            findings=[
                ColorLutFinding(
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
        raise ColorLutSpecError(
            f"Invalid path type for {label}: {type(path).__name__}",
            findings=[ColorLutFinding("io_and_strict_json", "INVALID_FILE_PATH", label, str(exc))],
            exit_code=2,
        ) from exc
    if not isinstance(raw, str) or not raw.strip():
        raise ColorLutSpecError(
            f"Refusing empty path for {label}",
            findings=[ColorLutFinding("io_and_strict_json", "EMPTY_PATH", label, "Path cannot be empty.")],
            exit_code=2,
        )
    decoded = _decode_iterative(raw, label)
    if (
        "\x00" in raw
        or "\x00" in decoded
        or _has_control_whitespace(raw)
        or _has_control_whitespace(decoded)
    ):
        raise ColorLutSpecError(
            f"Refusing control/NUL characters in {label}: {raw!r}",
            findings=[ColorLutFinding("io_and_strict_json", "CONTROL_CHAR_PATH", label, f"Unsafe chars in {raw!r}")],
            exit_code=2,
        )
    if _URI_SCHEME_RE.match(raw) or _URI_SCHEME_RE.match(decoded):
        raise ColorLutSpecError(
            f"Refusing URI scheme in {label}: {raw!r}",
            findings=[ColorLutFinding("io_and_strict_json", "URI_SCHEME_PATH", label, f"Forbidden URI scheme: {raw!r}")],
            exit_code=2,
        )
    if forbid_trailing_sep and (raw.endswith(("/", "\\")) or decoded.endswith(("/", "\\"))):
        raise ColorLutSpecError(
            f"Refusing directory-like trailing separator for file path {label}: {raw!r}",
            findings=[ColorLutFinding("io_and_strict_json", "INVALID_FILE_PATH", label, f"Trailing separator: {raw!r}")],
            exit_code=2,
        )
    raw_segs = re.split(r"[/\\]+", raw)
    dec_segs = re.split(r"[/\\]+", decoded)
    p = Path(raw)
    if ".." in p.parts or ".." in raw_segs or ".." in dec_segs:
        raise ColorLutSpecError(
            f"Refusing path traversal ('..') for {label}: {raw!r}",
            findings=[ColorLutFinding("io_and_strict_json", "PATH_TRAVERSAL", label, f"Forbidden '..' in {raw!r}")],
            exit_code=2,
        )
    return p


def _validate_dir_chain_nofollow(path: Path, label: str) -> Path:
    """Verify every component of an existing directory is a real non-symlink directory."""
    safe_path = _reject_unsafe_path_syntax(path, label)
    if safe_path.is_symlink():
        raise ColorLutSpecError(
            f"Refusing symlink for {label}: {safe_path}",
            findings=[ColorLutFinding("io_and_strict_json", "SYMLINK_REFUSED", label, f"Symlink refused: {safe_path}")],
            exit_code=2,
        )
    try:
        dir_fd = preqc._open_dir_chain_nofollow(safe_path, label, create=False)
    except ValueError as exc:
        raise ColorLutSpecError(
            str(exc),
            findings=[ColorLutFinding("io_and_strict_json", "SYMLINK_PARENT_REFUSED", label, str(exc))],
            exit_code=2,
        ) from exc
    except OSError as exc:
        raise ColorLutSpecError(
            f"Cannot open directory for {label} ({safe_path}): {exc}",
            findings=[ColorLutFinding("io_and_strict_json", "DIR_OPEN_ERROR", label, str(exc))],
            exit_code=2,
        ) from exc
    if dir_fd is None:
        raise ColorLutSpecError(
            f"{label} directory not found: {safe_path}",
            findings=[ColorLutFinding("io_and_strict_json", "DIR_NOT_FOUND", label, f"Not found: {safe_path}")],
            exit_code=2,
        )
    try:
        st = os.fstat(dir_fd)
        if not stat.S_ISDIR(st.st_mode):
            raise ColorLutSpecError(
                f"{label} is not a directory: {safe_path}",
                findings=[ColorLutFinding("io_and_strict_json", "NOT_A_DIRECTORY", label, str(safe_path))],
                exit_code=2,
            )
    finally:
        os.close(dir_fd)
    return safe_path.resolve(strict=True)


def read_json_spec_safe(
    path: Path,
    *,
    label: str = "spec",
    allowed_root: Path | None = None,
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_depth: int = MAX_JSON_NESTING_DEPTH,
) -> tuple[dict[str, Any], str, int, Path]:
    """Read & strictly parse a Color LUT Spec JSON via full-chain O_NOFOLLOW + O_NONBLOCK."""
    if not _is_strict_int(max_bytes) or not (1 <= max_bytes <= MAX_ALLOWED_BYTES):
        raise ColorLutSpecError(
            f"max_bytes must be an integer in [1, {MAX_ALLOWED_BYTES}] (got {max_bytes!r}).",
            exit_code=2,
        )

    safe_path = _reject_unsafe_path_syntax(path, label, forbid_trailing_sep=True)
    if not safe_path.name or safe_path.name in (".", ".."):
        raise ColorLutSpecError(
            f"Refusing invalid file path for {label}: {safe_path}",
            findings=[ColorLutFinding("io_and_strict_json", "INVALID_FILE_PATH", label, str(safe_path))],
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
            raise ColorLutSpecError(
                f"Refusing out-of-root input path for {label}: {target_path} (allowed root: {root_resolved})",
                findings=[
                    ColorLutFinding(
                        "io_and_strict_json",
                        "PATH_OUT_OF_ROOT",
                        label,
                        f"Input {target_path} escapes allowed root {root_resolved}.",
                    )
                ],
                exit_code=2,
            )

    if target_path.is_symlink():
        raise ColorLutSpecError(
            f"Refusing symlink for {label}: {target_path}",
            findings=[ColorLutFinding("io_and_strict_json", "SYMLINK_REFUSED", label, f"Symlink refused: {target_path}")],
            exit_code=2,
        )

    try:
        parent_fd = preqc._open_dir_chain_nofollow(target_path.parent, label, create=False)
    except ValueError as exc:
        raise ColorLutSpecError(
            str(exc),
            findings=[ColorLutFinding("io_and_strict_json", "SYMLINK_PARENT_REFUSED", label, str(exc))],
            exit_code=2,
        ) from exc
    if parent_fd is None:
        raise ColorLutSpecError(
            f"{label} not found: {target_path}",
            findings=[ColorLutFinding("io_and_strict_json", "FILE_NOT_FOUND", label, f"Not found: {target_path}")],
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
            raise ColorLutSpecError(
                f"{label} not found: {target_path}",
                findings=[ColorLutFinding("io_and_strict_json", "FILE_NOT_FOUND", label, f"Not found: {target_path}")],
                exit_code=2,
            ) from exc
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise ColorLutSpecError(
                    f"Refusing symlink for {label} (O_NOFOLLOW): {target_path}",
                    findings=[ColorLutFinding("io_and_strict_json", "SYMLINK_REFUSED", label, str(target_path))],
                    exit_code=2,
                ) from exc
            raise ColorLutSpecError(
                f"Cannot open {label} ({target_path}): {exc}",
                findings=[ColorLutFinding("io_and_strict_json", "FILE_OPEN_ERROR", label, str(exc))],
                exit_code=2,
            ) from exc

        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ColorLutSpecError(
                f"Refusing non-regular file (FIFO/device/socket/dir) for {label}: {target_path}",
                findings=[
                    ColorLutFinding("io_and_strict_json", "NON_REGULAR_FILE", label, f"Non-regular refused: {target_path}")
                ],
                exit_code=2,
            )
        if st.st_size > max_bytes:
            raise ColorLutSpecError(
                f"{label} exceeds maximum allowed size ({max_bytes} bytes; actual {st.st_size} bytes): {target_path}",
                findings=[
                    ColorLutFinding("io_and_strict_json", "FILE_TOO_LARGE", label, f"Size {st.st_size} exceeds cap {max_bytes}.")
                ],
                exit_code=2,
            )

        resolved = target_path.resolve(strict=True)
        if root_resolved is not None and not resolved.is_relative_to(root_resolved):
            raise ColorLutSpecError(
                f"Refusing out-of-root input path for {label}: {target_path} (allowed root: {root_resolved})",
                findings=[
                    ColorLutFinding(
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
            raise ColorLutSpecError(
                f"Concurrent path modification detected while reading {label}: {target_path}",
                findings=[ColorLutFinding("io_and_strict_json", "FILE_RACE_DETECTED", label, str(target_path))],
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
                raise ColorLutSpecError(
                    f"{label} exceeds maximum allowed size ({max_bytes} bytes) while reading: {target_path}",
                    findings=[ColorLutFinding("io_and_strict_json", "FILE_TOO_LARGE", label, f"Exceeded cap {max_bytes}.")],
                    exit_code=2,
                )
            hasher.update(chunk)
            raw_chunks.append(chunk)

        raw_bytes = b"".join(raw_chunks)
        if b"\x00" in raw_bytes:
            raise ColorLutSpecError(
                f"Refusing NUL byte (\\x00) in {label}: {target_path}",
                findings=[ColorLutFinding("io_and_strict_json", "NULL_BYTE_FORBIDDEN", label, "NUL bytes are forbidden.")],
                exit_code=2,
            )

        decode_payload = raw_bytes[3:] if raw_bytes.startswith(b"\xef\xbb\xbf") else raw_bytes
        try:
            decoded = decode_payload.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise ColorLutSpecError(
                f"Invalid UTF-8 text in {label} ({target_path}): {exc}",
                findings=[ColorLutFinding("io_and_strict_json", "INVALID_UTF8", label, str(exc))],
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
            raise ColorLutSpecError(
                f"Refusing out-of-root output path for {label}: {safe_dest} (allowed root: {root_resolved})",
                findings=[
                    ColorLutFinding(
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
        raise ColorLutSpecError(
            str(exc),
            findings=[ColorLutFinding("io_and_strict_json", "OUTPUT_SYMLINK_OR_INVALID", label, str(exc))],
            exit_code=2,
        ) from exc

    if root_resolved is not None:
        abs_dest = Path(os.path.realpath(os.fspath(safe_dest)))
        if not abs_dest.is_relative_to(root_resolved):
            raise ColorLutSpecError(
                f"Refusing out-of-root output path for {label}: {safe_dest} (allowed root: {root_resolved})",
                findings=[
                    ColorLutFinding(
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
# Color Math: Strict #RRGGBB Parsing, Relative Luminance & WCAG 2.1 Contrast
# ---------------------------------------------------------------------------


def parse_strict_hex_color(raw: Any) -> tuple[str, tuple[int, int, int]] | None:
    """Strictly parse '#RRGGBB' (ASCII, leading '#') into ('#RRGGBB', (R, G, B))."""
    if not isinstance(raw, str):
        return None
    if _has_obfuscation(raw, allow_whitespace_controls=False):
        return None
    if raw != raw.strip():
        return None
    if not _STRICT_HEX_COLOR_RE.match(raw):
        return None
    upper = raw.upper()
    return upper, (int(upper[1:3], 16), int(upper[3:5], 16), int(upper[5:7], 16))


def relative_luminance_srgb(rgb: tuple[int, int, int]) -> float:
    """Compute WCAG 2.1 relative luminance in [0.0, 1.0] for an 8-bit sRGB tuple."""
    lin: list[float] = []
    for channel in rgb:
        c = float(channel) / 255.0
        if c <= 0.04045:
            lin.append(c / 12.92)
        else:
            lin.append(((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def wcag_contrast_ratio(lum_a: float, lum_b: float) -> float:
    """Compute WCAG 2.1 contrast ratio in [1.0, 21.0] between two relative luminances."""
    hi = max(lum_a, lum_b)
    lo = min(lum_a, lum_b)
    return (hi + 0.05) / (lo + 0.05)


def analyze_palette_contrast(parsed_colors: Sequence[tuple[str, tuple[int, int, int]]]) -> dict[str, Any]:
    """Compute deterministic relative luminance and pairwise WCAG contrast metrics."""
    if not parsed_colors:
        return {
            "color_count": 0,
            "colors": [],
            "max_luminance": None,
            "max_wcag_contrast": None,
            "min_luminance": None,
            "min_wcag_contrast": None,
            "strongest_pair": None,
        }

    entries: list[dict[str, Any]] = []
    lums: list[float] = []
    for hex_str, rgb in parsed_colors:
        lum = relative_luminance_srgb(rgb)
        lums.append(lum)
        entries.append({"hex": hex_str, "relative_luminance": _canon_float(lum, 5)})

    if len(parsed_colors) == 1:
        lum0 = _canon_float(lums[0], 5)
        return {
            "color_count": 1,
            "colors": entries,
            "max_luminance": lum0,
            "max_wcag_contrast": 1.0,
            "min_luminance": lum0,
            "min_wcag_contrast": 1.0,
            "strongest_pair": None,
        }

    max_cr = 0.0
    min_cr = float("inf")
    best_pair: tuple[str, str] | None = None
    for i in range(len(parsed_colors)):
        for j in range(i + 1, len(parsed_colors)):
            cr = wcag_contrast_ratio(lums[i], lums[j])
            if cr > max_cr:
                max_cr = cr
                best_pair = (parsed_colors[i][0], parsed_colors[j][0])
            if cr < min_cr:
                min_cr = cr

    return {
        "color_count": len(parsed_colors),
        "colors": entries,
        "max_luminance": _canon_float(max(lums), 5),
        "max_wcag_contrast": _canon_float(max_cr, 3),
        "min_luminance": _canon_float(min(lums), 5),
        "min_wcag_contrast": _canon_float(min_cr, 3),
        "strongest_pair": list(best_pair) if best_pair is not None else None,
    }


# ---------------------------------------------------------------------------
# Gate 2: Rec.709 / HDR Transfer & Color-Space Bounds
# ---------------------------------------------------------------------------


def _read_color_field(
    spec: Mapping[str, Any],
    field: str,
    findings: list[ColorLutFinding],
) -> tuple[bool, Any, str]:
    """Read a color field from top-level (or optional color_settings), flagging conflicting duplicates."""
    hits: list[tuple[str, Any]] = []
    if field in spec:
        hits.append((f"$.{field}", spec[field]))
    for sub_k in ("color_settings", "color_grading", "mastering_display"):
        sub_v = spec.get(sub_k)
        if isinstance(sub_v, Mapping) and field in sub_v:
            hits.append((f"$.{sub_k}.{field}", sub_v[field]))

    if not hits:
        return False, None, f"$.{field}"

    first_loc, first_val = hits[0]
    for other_loc, other_val in hits[1:]:
        if type(other_val) is not type(first_val) or other_val != first_val:
            findings.append(
                ColorLutFinding(
                    gate="color_profile_and_transfer",
                    code="CONFLICTING_COLOR_SETTING",
                    location=other_loc,
                    message=f"Conflicting {field!r} declarations: {first_loc}={first_val!r} vs {other_loc}={other_val!r}.",
                )
            )
    return True, first_val, first_loc


def _validate_color_profile_and_transfer(
    spec: Mapping[str, Any],
    profile_override: str | None,
    cfg: ColorLutConfig,
    max_luma_delta_override: float | None,
    findings: list[ColorLutFinding],
) -> tuple[ColorProfileSpec | None, dict[str, Any], float]:
    """Validate color profile, transfer/primaries/space, bit depth, white point, nit bounds & LUT intensity."""
    override_spec: ColorProfileSpec | None = None
    if profile_override is not None:
        if not isinstance(profile_override, str) or _has_obfuscation(
            profile_override, allow_whitespace_controls=False
        ):
            raise ColorLutSpecError(
                f"Invalid --profile value: {profile_override!r}; expected one of: {', '.join(sorted(COLOR_PROFILES))}.",
                exit_code=2,
            )
        ov_norm = profile_override.strip().lower()
        if ov_norm not in COLOR_PROFILES:
            raise ColorLutSpecError(
                f"Invalid --profile value: {profile_override!r}; expected one of: {', '.join(sorted(COLOR_PROFILES))}.",
                exit_code=2,
            )
        override_spec = COLOR_PROFILES[ov_norm]

    has_prof, raw_prof, prof_loc = _read_color_field(spec, "color_profile", findings)
    spec_profile: ColorProfileSpec | None = None
    if has_prof:
        if not isinstance(raw_prof, str) or not raw_prof.strip():
            findings.append(
                ColorLutFinding(
                    gate="color_profile_and_transfer",
                    code="INVALID_COLOR_PROFILE",
                    location=prof_loc,
                    message=f"color_profile must be one of {sorted(COLOR_PROFILES)} (got {raw_prof!r}).",
                )
            )
        elif _has_obfuscation(raw_prof, allow_whitespace_controls=False):
            findings.append(
                ColorLutFinding(
                    gate="color_profile_and_transfer",
                    code="SPOOFED_COLOR_PROFILE",
                    location=prof_loc,
                    message=f"color_profile contains forbidden obfuscated/control characters: {raw_prof!r}.",
                )
            )
        else:
            p_norm = raw_prof.strip().lower()
            if p_norm not in COLOR_PROFILES:
                findings.append(
                    ColorLutFinding(
                        gate="color_profile_and_transfer",
                        code="INVALID_COLOR_PROFILE",
                        location=prof_loc,
                        message=f"Unsupported color_profile {raw_prof!r}; allowed: {', '.join(sorted(COLOR_PROFILES))}.",
                    )
                )
            else:
                spec_profile = COLOR_PROFILES[p_norm]

    if override_spec is not None and spec_profile is not None and override_spec.name != spec_profile.name:
        findings.append(
            ColorLutFinding(
                gate="color_profile_and_transfer",
                code="COLOR_PROFILE_CONFLICT",
                location=prof_loc,
                message=(
                    f"--profile {override_spec.name!r} conflicts with spec color_profile {spec_profile.name!r}."
                ),
            )
        )

    effective_spec: ColorProfileSpec | None = override_spec or spec_profile
    if effective_spec is None and not has_prof:
        findings.append(
            ColorLutFinding(
                gate="color_profile_and_transfer",
                code="MISSING_COLOR_PROFILE",
                location="$.color_profile",
                message=f"color_profile is required (allowed: {', '.join(sorted(COLOR_PROFILES))}).",
            )
        )

    # color_space, transfer, primaries
    parsed_strings: dict[str, str | None] = {}
    for field_name, missing_code, mismatch_code in (
        ("color_space", "MISSING_COLOR_SPACE", "COLOR_SPACE_MISMATCH"),
        ("transfer", "MISSING_TRANSFER", "TRANSFER_MISMATCH"),
        ("primaries", "MISSING_PRIMARIES", "PRIMARIES_MISMATCH"),
    ):
        present, raw_val, loc = _read_color_field(spec, field_name, findings)
        parsed_strings[field_name] = None
        if not present:
            findings.append(
                ColorLutFinding(
                    gate="color_profile_and_transfer",
                    code=missing_code,
                    location=loc,
                    message=f"Required color setting {field_name!r} is missing.",
                )
            )
            continue
        if not isinstance(raw_val, str) or not raw_val.strip():
            findings.append(
                ColorLutFinding(
                    gate="color_profile_and_transfer",
                    code=mismatch_code,
                    location=loc,
                    message=f"{field_name} must be a non-empty ASCII string (got {raw_val!r}).",
                )
            )
            continue
        if _has_obfuscation(raw_val, allow_whitespace_controls=False):
            findings.append(
                ColorLutFinding(
                    gate="color_profile_and_transfer",
                    code=mismatch_code,
                    location=loc,
                    message=f"{field_name} contains forbidden obfuscated/control characters: {raw_val!r}.",
                )
            )
            continue
        norm_val = raw_val.strip().lower()
        parsed_strings[field_name] = norm_val
        if effective_spec is not None:
            expected = getattr(effective_spec, field_name)
            if norm_val != expected:
                findings.append(
                    ColorLutFinding(
                        gate="color_profile_and_transfer",
                        code=mismatch_code,
                        location=loc,
                        message=(
                            f"{field_name}={raw_val!r} is invalid for profile {effective_spec.name!r} "
                            f"(expected {expected!r})."
                        ),
                    )
                )

    # bit_depth (strict int, reject bool)
    bit_depth_val: int | None = None
    has_bd, raw_bd, bd_loc = _read_color_field(spec, "bit_depth", findings)
    if not has_bd:
        findings.append(
            ColorLutFinding(
                gate="color_profile_and_transfer",
                code="MISSING_BIT_DEPTH",
                location=bd_loc,
                message="Required 'bit_depth' is missing.",
            )
        )
    elif not _is_strict_int(raw_bd):
        findings.append(
            ColorLutFinding(
                gate="color_profile_and_transfer",
                code="INVALID_BIT_DEPTH",
                location=bd_loc,
                message=f"bit_depth must be a strict integer (bool/float/str rejected; got {raw_bd!r}).",
            )
        )
    else:
        bit_depth_val = int(raw_bd)
        if effective_spec is not None and bit_depth_val not in effective_spec.allowed_bit_depths:
            findings.append(
                ColorLutFinding(
                    gate="color_profile_and_transfer",
                    code="BIT_DEPTH_OUT_OF_BOUNDS",
                    location=bd_loc,
                    message=(
                        f"bit_depth={bit_depth_val} is invalid for profile {effective_spec.name!r} "
                        f"(allowed: {list(effective_spec.allowed_bit_depths)})."
                    ),
                )
            )

    # white_point (strict ASCII "D65")
    white_point_val: str | None = None
    has_wp, raw_wp, wp_loc = _read_color_field(spec, "white_point", findings)
    if not has_wp:
        findings.append(
            ColorLutFinding(
                gate="color_profile_and_transfer",
                code="MISSING_WHITE_POINT",
                location=wp_loc,
                message="Required 'white_point' (e.g. 'D65') is missing.",
            )
        )
    elif not isinstance(raw_wp, str) or not raw_wp.strip():
        findings.append(
            ColorLutFinding(
                gate="color_profile_and_transfer",
                code="INVALID_WHITE_POINT",
                location=wp_loc,
                message=f"white_point must be a non-empty string ('D65'; got {raw_wp!r}).",
            )
        )
    elif _has_obfuscation(raw_wp, allow_whitespace_controls=False):
        findings.append(
            ColorLutFinding(
                gate="color_profile_and_transfer",
                code="INVALID_WHITE_POINT",
                location=wp_loc,
                message=f"white_point contains forbidden obfuscated/control characters: {raw_wp!r}.",
            )
        )
    else:
        wp_norm = raw_wp.strip().upper()
        white_point_val = wp_norm
        allowed_wps = (
            effective_spec.allowed_white_points
            if effective_spec is not None
            else tuple(sorted(ALLOWED_WHITE_POINTS))
        )
        if wp_norm not in allowed_wps:
            findings.append(
                ColorLutFinding(
                    gate="color_profile_and_transfer",
                    code="INVALID_WHITE_POINT",
                    location=wp_loc,
                    message=f"Unsupported white_point {raw_wp!r}; allowed: {list(allowed_wps)}.",
                )
            )

    # peak_nits (finite float/int, reject bool)
    peak_nits_val: float | None = None
    has_pn, raw_pn, pn_loc = _read_color_field(spec, "peak_nits", findings)
    if not has_pn:
        findings.append(
            ColorLutFinding(
                gate="color_profile_and_transfer",
                code="MISSING_PEAK_NITS",
                location=pn_loc,
                message="Required 'peak_nits' is missing.",
            )
        )
    elif not _is_strict_finite_number(raw_pn):
        findings.append(
            ColorLutFinding(
                gate="color_profile_and_transfer",
                code="INVALID_PEAK_NITS",
                location=pn_loc,
                message=f"peak_nits must be a finite number (bool/NaN/Inf rejected; got {raw_pn!r}).",
            )
        )
    else:
        peak_nits_val = _canon_float(float(raw_pn), 4)
        if effective_spec is not None and not (
            effective_spec.peak_nits_min <= peak_nits_val <= effective_spec.peak_nits_max
        ):
            findings.append(
                ColorLutFinding(
                    gate="color_profile_and_transfer",
                    code="PEAK_NITS_OUT_OF_BOUNDS",
                    location=pn_loc,
                    message=(
                        f"peak_nits={peak_nits_val} is outside [{effective_spec.peak_nits_min}, "
                        f"{effective_spec.peak_nits_max}] for profile {effective_spec.name!r}."
                    ),
                )
            )
        elif effective_spec is None and peak_nits_val <= 0.0:
            findings.append(
                ColorLutFinding(
                    gate="color_profile_and_transfer",
                    code="PEAK_NITS_OUT_OF_BOUNDS",
                    location=pn_loc,
                    message=f"peak_nits must be strictly positive (got {peak_nits_val}).",
                )
            )

    # min_black_nits (finite float/int, >= 0.0 and < peak_nits)
    min_black_val: float | None = None
    has_mb, raw_mb, mb_loc = _read_color_field(spec, "min_black_nits", findings)
    if not has_mb:
        findings.append(
            ColorLutFinding(
                gate="color_profile_and_transfer",
                code="MISSING_MIN_BLACK_NITS",
                location=mb_loc,
                message="Required 'min_black_nits' is missing.",
            )
        )
    elif not _is_strict_finite_number(raw_mb):
        findings.append(
            ColorLutFinding(
                gate="color_profile_and_transfer",
                code="INVALID_MIN_BLACK_NITS",
                location=mb_loc,
                message=f"min_black_nits must be a finite number (bool/NaN/Inf rejected; got {raw_mb!r}).",
            )
        )
    else:
        min_black_val = _canon_float(float(raw_mb), 6)
        if min_black_val < 0.0:
            findings.append(
                ColorLutFinding(
                    gate="color_profile_and_transfer",
                    code="MIN_BLACK_NITS_OUT_OF_BOUNDS",
                    location=mb_loc,
                    message=f"min_black_nits must be >= 0.0 (got {min_black_val}).",
                )
            )
        elif peak_nits_val is not None and not (min_black_val < peak_nits_val):
            findings.append(
                ColorLutFinding(
                    gate="color_profile_and_transfer",
                    code="MIN_BLACK_NITS_EXCEEDS_PEAK",
                    location=mb_loc,
                    message=f"min_black_nits ({min_black_val}) must be strictly less than peak_nits ({peak_nits_val}).",
                )
            )

    # lut_intensity in (0.0, 1.0]
    lut_intensity_val: float | None = None
    has_li, raw_li, li_loc = _read_color_field(spec, "lut_intensity", findings)
    if not has_li:
        findings.append(
            ColorLutFinding(
                gate="color_profile_and_transfer",
                code="MISSING_LUT_INTENSITY",
                location=li_loc,
                message="Required 'lut_intensity' in (0.0, 1.0] is missing.",
            )
        )
    elif not _is_strict_finite_number(raw_li):
        findings.append(
            ColorLutFinding(
                gate="color_profile_and_transfer",
                code="INVALID_LUT_INTENSITY",
                location=li_loc,
                message=f"lut_intensity must be a finite number in (0.0, 1.0] (got {raw_li!r}).",
            )
        )
    else:
        lut_intensity_val = _canon_float(float(raw_li), 4)
        if not (0.0 < lut_intensity_val <= 1.0):
            findings.append(
                ColorLutFinding(
                    gate="color_profile_and_transfer",
                    code="LUT_INTENSITY_OUT_OF_BOUNDS",
                    location=li_loc,
                    message=f"lut_intensity must be in (0.0, 1.0] (got {lut_intensity_val}).",
                )
            )

    # Optional max_luma_delta_ire (spec setting or CLI override)
    effective_max_delta = float(cfg.max_luma_delta_ire)
    has_md, raw_md, md_loc = _read_color_field(spec, "max_luma_delta_ire", findings)
    if has_md:
        if not _is_strict_finite_number(raw_md) or not (0.0 < float(raw_md) <= MAX_LUMA_IRE):
            findings.append(
                ColorLutFinding(
                    gate="palette_and_luminance_continuity",
                    code="INVALID_MAX_LUMA_DELTA_IRE",
                    location=md_loc,
                    message=(
                        f"max_luma_delta_ire must be a finite number in (0.0, {MAX_LUMA_IRE}] "
                        f"(got {raw_md!r})."
                    ),
                )
            )
        else:
            effective_max_delta = _canon_float(float(raw_md), 3)
    if max_luma_delta_override is not None:
        if not _is_strict_finite_number(max_luma_delta_override) or not (
            0.0 < float(max_luma_delta_override) <= MAX_LUMA_IRE
        ):
            raise ColorLutSpecError(
                f"--max-luma-delta must be a finite number in (0.0, {MAX_LUMA_IRE}] "
                f"(got {max_luma_delta_override!r}).",
                exit_code=2,
            )
        effective_max_delta = _canon_float(float(max_luma_delta_override), 3)

    color_settings = {
        "bit_depth": bit_depth_val,
        "color_profile": effective_spec.name if effective_spec is not None else None,
        "color_space": parsed_strings["color_space"],
        "lut_intensity": lut_intensity_val,
        "min_black_nits": min_black_val,
        "peak_nits": peak_nits_val,
        "primaries": parsed_strings["primaries"],
        "transfer": parsed_strings["transfer"],
        "white_point": white_point_val,
    }
    return effective_spec, color_settings, effective_max_delta


# ---------------------------------------------------------------------------
# Gate 3: LUT Cube / Preset Reference Integrity
# ---------------------------------------------------------------------------


def _validate_lut_relpath(
    raw_path: Any,
    *,
    fmt: str | None,
    location: str,
    findings: list[ColorLutFinding],
) -> str | None:
    """Strictly validate relative `lut_path` ending in `.cube` or `.cdl` (no traversal/abs/drive/backslash/NUL)."""
    if not isinstance(raw_path, str) or not raw_path.strip():
        findings.append(
            ColorLutFinding(
                gate="lut_reference_integrity",
                code="INVALID_LUT_PATH",
                location=location,
                message=f"lut_path must be a non-empty relative string path (got {raw_path!r}).",
            )
        )
        return None

    raw = raw_path
    if raw != raw.strip():
        findings.append(
            ColorLutFinding(
                gate="lut_reference_integrity",
                code="INVALID_LUT_PATH",
                location=location,
                message=f"lut_path must not have leading/trailing whitespace: {raw!r}.",
            )
        )
        return None

    try:
        decoded = _decode_iterative(raw, location)
    except ColorLutSpecError:
        findings.append(
            ColorLutFinding(
                gate="lut_reference_integrity",
                code="LUT_PATH_TRAVERSAL",
                location=location,
                message=f"lut_path has excessive nested URL encoding: {raw!r}.",
            )
        )
        return None

    if (
        "\x00" in raw
        or "\x00" in decoded
        or _has_control_whitespace(raw)
        or _has_control_whitespace(decoded)
        or _has_obfuscation(raw, allow_whitespace_controls=False)
    ):
        findings.append(
            ColorLutFinding(
                gate="lut_reference_integrity",
                code="LUT_PATH_UNSAFE_CHARS",
                location=location,
                message=f"lut_path contains forbidden control, NUL, or obfuscated characters: {raw!r}.",
            )
        )
        return None

    if "\\" in raw or "\\" in decoded:
        findings.append(
            ColorLutFinding(
                gate="lut_reference_integrity",
                code="LUT_PATH_BACKSLASH",
                location=location,
                message=f"lut_path must use forward slashes only (backslashes forbidden): {raw!r}.",
            )
        )
        return None

    if _WINDOWS_DRIVE_RE.match(raw) or _WINDOWS_DRIVE_RE.match(decoded):
        findings.append(
            ColorLutFinding(
                gate="lut_reference_integrity",
                code="LUT_PATH_WINDOWS_DRIVE",
                location=location,
                message=f"lut_path must not use a Windows drive prefix: {raw!r}.",
            )
        )
        return None

    if _URI_SCHEME_RE.match(raw) or _URI_SCHEME_RE.match(decoded):
        findings.append(
            ColorLutFinding(
                gate="lut_reference_integrity",
                code="LUT_PATH_URI_SCHEME",
                location=location,
                message=f"lut_path must not use a URI scheme: {raw!r}.",
            )
        )
        return None

    if raw.startswith(("/", "~")) or decoded.startswith(("/", "~")):
        findings.append(
            ColorLutFinding(
                gate="lut_reference_integrity",
                code="LUT_PATH_ABSOLUTE",
                location=location,
                message=f"lut_path must be a relative path (absolute/'~' paths forbidden): {raw!r}.",
            )
        )
        return None

    raw_segs = raw.split("/")
    dec_segs = decoded.split("/")
    if ".." in raw_segs or ".." in dec_segs:
        findings.append(
            ColorLutFinding(
                gate="lut_reference_integrity",
                code="LUT_PATH_TRAVERSAL",
                location=location,
                message=f"lut_path must not contain '..' traversal segments: {raw!r}.",
            )
        )
        return None

    if raw.endswith("/") or any(seg == "" for seg in raw_segs):
        findings.append(
            ColorLutFinding(
                gate="lut_reference_integrity",
                code="INVALID_LUT_PATH",
                location=location,
                message=f"lut_path contains empty segments or trailing slash: {raw!r}.",
            )
        )
        return None

    leaf = raw_segs[-1]
    if leaf in (".", ".."):
        findings.append(
            ColorLutFinding(
                gate="lut_reference_integrity",
                code="INVALID_LUT_PATH",
                location=location,
                message=f"lut_path must name a LUT file: {raw!r}.",
            )
        )
        return None

    ext = Path(leaf).suffix.lower()
    if ext not in ALLOWED_LUT_EXTENSIONS:
        findings.append(
            ColorLutFinding(
                gate="lut_reference_integrity",
                code="INVALID_LUT_EXTENSION",
                location=location,
                message=f"lut_path must end in '.cube' or '.cdl' (got {raw!r}).",
            )
        )
        return None

    if fmt in ("cube_3d", "cube_1d") and ext != ".cube":
        findings.append(
            ColorLutFinding(
                gate="lut_reference_integrity",
                code="LUT_PATH_FORMAT_MISMATCH",
                location=location,
                message=f"LUT format {fmt!r} requires a '.cube' lut_path (got {raw!r}).",
            )
        )
    elif fmt == "cdl_preset" and ext != ".cdl":
        findings.append(
            ColorLutFinding(
                gate="lut_reference_integrity",
                code="LUT_PATH_FORMAT_MISMATCH",
                location=location,
                message=f"LUT format 'cdl_preset' requires a '.cdl' lut_path (got {raw!r}).",
            )
        )

    return raw


def _validate_luts(
    spec: Mapping[str, Any],
    findings: list[ColorLutFinding],
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Validate `luts` registry and return `(declared_by_id, canonical_lut_table)`."""
    raw_luts = spec.get("luts")
    if not isinstance(raw_luts, list) or len(raw_luts) == 0:
        findings.append(
            ColorLutFinding(
                gate="lut_reference_integrity",
                code="MISSING_OR_EMPTY_LUTS",
                location="$.luts",
                message="Spec must declare a non-empty 'luts' list.",
            )
        )
        return {}, []

    if len(raw_luts) > MAX_LUTS:
        findings.append(
            ColorLutFinding(
                gate="lut_reference_integrity",
                code="TOO_MANY_LUTS",
                location="$.luts",
                message=f"LUT count {len(raw_luts)} exceeds maximum allowed ({MAX_LUTS}).",
            )
        )
        return {}, []

    declared: dict[str, dict[str, Any]] = {}
    seen_canon_ids: dict[str, str] = {}
    lut_table: list[dict[str, Any]] = []

    for idx, entry in enumerate(raw_luts):
        loc = f"$.luts[{idx}]"
        if not isinstance(entry, Mapping):
            findings.append(
                ColorLutFinding(
                    gate="lut_reference_integrity",
                    code="INVALID_LUT_ENTRY",
                    location=loc,
                    message=f"Each LUT entry must be a JSON object (got {type(entry).__name__}).",
                )
            )
            continue

        # lut_id
        raw_id = entry.get("lut_id")
        lut_id: str | None = None
        if not isinstance(raw_id, str) or not raw_id.strip():
            findings.append(
                ColorLutFinding(
                    gate="lut_reference_integrity",
                    code="MISSING_OR_INVALID_LUT_ID",
                    location=f"{loc}.lut_id",
                    message=f"lut_id must be a non-empty string (got {raw_id!r}).",
                )
            )
        elif _has_obfuscation(raw_id, allow_whitespace_controls=False):
            findings.append(
                ColorLutFinding(
                    gate="lut_reference_integrity",
                    code="SPOOFED_LUT_ID",
                    location=f"{loc}.lut_id",
                    message=f"lut_id contains forbidden obfuscated/control characters: {raw_id!r}.",
                )
            )
        else:
            lut_id = raw_id.strip()
            ckey = preqc._canonical_id_key(lut_id)
            if ckey in seen_canon_ids:
                findings.append(
                    ColorLutFinding(
                        gate="lut_reference_integrity",
                        code="DUPLICATE_LUT_ID",
                        location=f"{loc}.lut_id",
                        message=f"Duplicate lut_id {lut_id!r} (conflicts with {seen_canon_ids[ckey]!r}).",
                    )
                )
            else:
                seen_canon_ids[ckey] = lut_id

        # format
        raw_fmt = entry.get("format")
        fmt: str | None = None
        if not isinstance(raw_fmt, str) or not raw_fmt.strip():
            findings.append(
                ColorLutFinding(
                    gate="lut_reference_integrity",
                    code="INVALID_LUT_FORMAT",
                    location=f"{loc}.format",
                    message=f"format must be one of {sorted(ALLOWED_LUT_FORMATS)} (got {raw_fmt!r}).",
                )
            )
        elif _has_obfuscation(raw_fmt, allow_whitespace_controls=False):
            findings.append(
                ColorLutFinding(
                    gate="lut_reference_integrity",
                    code="INVALID_LUT_FORMAT",
                    location=f"{loc}.format",
                    message=f"format contains forbidden obfuscated/control characters: {raw_fmt!r}.",
                )
            )
        else:
            fmt_norm = raw_fmt.strip().lower()
            if fmt_norm not in ALLOWED_LUT_FORMATS:
                findings.append(
                    ColorLutFinding(
                        gate="lut_reference_integrity",
                        code="INVALID_LUT_FORMAT",
                        location=f"{loc}.format",
                        message=f"Unsupported LUT format {raw_fmt!r}; allowed: {sorted(ALLOWED_LUT_FORMATS)}.",
                    )
                )
            else:
                fmt = fmt_norm

        # grid_size
        has_gs = "grid_size" in entry
        raw_gs = entry.get("grid_size")
        grid_size_val: int | None = None
        if fmt == "cube_3d":
            if not has_gs or not _is_strict_int(raw_gs) or raw_gs not in ALLOWED_CUBE_3D_GRID_SIZES:
                findings.append(
                    ColorLutFinding(
                        gate="lut_reference_integrity",
                        code="INVALID_LUT_GRID_SIZE",
                        location=f"{loc}.grid_size",
                        message=(
                            f"cube_3d LUT requires strict integer grid_size in "
                            f"{sorted(ALLOWED_CUBE_3D_GRID_SIZES)} (got {raw_gs!r})."
                        ),
                    )
                )
            else:
                grid_size_val = int(raw_gs)
        elif fmt == "cube_1d":
            if not has_gs or not _is_strict_int(raw_gs) or not (
                MIN_CUBE_1D_GRID_SIZE <= raw_gs <= MAX_CUBE_1D_GRID_SIZE
            ):
                findings.append(
                    ColorLutFinding(
                        gate="lut_reference_integrity",
                        code="INVALID_LUT_GRID_SIZE",
                        location=f"{loc}.grid_size",
                        message=(
                            f"cube_1d LUT requires strict integer grid_size in "
                            f"[{MIN_CUBE_1D_GRID_SIZE}, {MAX_CUBE_1D_GRID_SIZE}] (got {raw_gs!r})."
                        ),
                    )
                )
            else:
                grid_size_val = int(raw_gs)
        elif fmt == "cdl_preset":
            if has_gs and raw_gs is not None:
                findings.append(
                    ColorLutFinding(
                        gate="lut_reference_integrity",
                        code="INVALID_LUT_GRID_SIZE",
                        location=f"{loc}.grid_size",
                        message=f"cdl_preset must omit grid_size or set it to null (got {raw_gs!r}).",
                    )
                )
        elif has_gs and raw_gs is not None and not _is_strict_int(raw_gs):
            findings.append(
                ColorLutFinding(
                    gate="lut_reference_integrity",
                    code="INVALID_LUT_GRID_SIZE",
                    location=f"{loc}.grid_size",
                    message=f"grid_size must be a strict integer (got {raw_gs!r}).",
                )
            )

        # lut_path
        validated_path = _validate_lut_relpath(
            entry.get("lut_path"),
            fmt=fmt,
            location=f"{loc}.lut_path",
            findings=findings,
        )

        # Optional per-LUT intensity override
        entry_intensity: float | None = None
        if "lut_intensity" in entry:
            raw_li = entry["lut_intensity"]
            if not _is_strict_finite_number(raw_li) or not (0.0 < float(raw_li) <= 1.0):
                findings.append(
                    ColorLutFinding(
                        gate="color_profile_and_transfer",
                        code="INVALID_LUT_INTENSITY",
                        location=f"{loc}.lut_intensity",
                        message=f"LUT lut_intensity must be a finite number in (0.0, 1.0] (got {raw_li!r}).",
                    )
                )
            else:
                entry_intensity = _canon_float(float(raw_li), 4)

        row: dict[str, Any] = {
            "format": fmt,
            "grid_size": grid_size_val,
            "label": str(entry["label"]).strip() if isinstance(entry.get("label"), str) else "",
            "lut_id": lut_id,
            "lut_intensity": entry_intensity,
            "lut_path": validated_path,
        }
        lut_table.append(row)
        if lut_id is not None and lut_id not in declared:
            declared[lut_id] = row

    return declared, lut_table


# ---------------------------------------------------------------------------
# Gate 4: Palette Contrast & Luminance Continuity Across Shots
# ---------------------------------------------------------------------------


def _validate_shots_and_continuity(
    spec: Mapping[str, Any],
    declared_luts: Mapping[str, dict[str, Any]],
    max_luma_delta_ire: float,
    findings: list[ColorLutFinding],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Validate sequential shots, hex palettes, WCAG contrast, LUT references & luminance jumps."""
    raw_shots = spec.get("shots")
    if not isinstance(raw_shots, list) or len(raw_shots) == 0:
        findings.append(
            ColorLutFinding(
                gate="palette_and_luminance_continuity",
                code="MISSING_OR_EMPTY_SHOTS",
                location="$.shots",
                message="Spec must declare a non-empty 'shots' list.",
            )
        )
        return [], {
            "flash_cut_count": 0,
            "max_luma_delta_ire_limit": _canon_float(max_luma_delta_ire, 3),
            "max_non_flash_luma_delta_ire": 0.0,
            "max_observed_luma_delta_ire": 0.0,
            "shot_count": 0,
        }

    if len(raw_shots) > MAX_SHOTS:
        findings.append(
            ColorLutFinding(
                gate="palette_and_luminance_continuity",
                code="TOO_MANY_SHOTS",
                location="$.shots",
                message=f"Shot count {len(raw_shots)} exceeds maximum allowed ({MAX_SHOTS}).",
            )
        )
        return [], {
            "flash_cut_count": 0,
            "max_luma_delta_ire_limit": _canon_float(max_luma_delta_ire, 3),
            "max_non_flash_luma_delta_ire": 0.0,
            "max_observed_luma_delta_ire": 0.0,
            "shot_count": len(raw_shots),
        }

    shot_table: list[dict[str, Any]] = []
    seen_shot_ids: dict[str, str] = {}
    prev_luma: float | None = None
    max_observed_delta = 0.0
    max_non_flash_delta = 0.0
    flash_cut_count = 0

    for idx, shot in enumerate(raw_shots):
        loc = f"$.shots[{idx}]"
        expected_idx = idx + 1
        if not isinstance(shot, Mapping):
            findings.append(
                ColorLutFinding(
                    gate="palette_and_luminance_continuity",
                    code="INVALID_SHOT_ENTRY",
                    location=loc,
                    message=f"Each shot must be a JSON object (got {type(shot).__name__}).",
                )
            )
            prev_luma = None
            continue

        # shot_index: strictly sequential 1..N
        raw_sidx = shot.get("shot_index")
        sidx_val: int | None = None
        if not _is_strict_int(raw_sidx):
            findings.append(
                ColorLutFinding(
                    gate="palette_and_luminance_continuity",
                    code="INVALID_SHOT_INDEX",
                    location=f"{loc}.shot_index",
                    message=f"shot_index must be strict integer {expected_idx} (got {raw_sidx!r}).",
                )
            )
        elif raw_sidx != expected_idx:
            findings.append(
                ColorLutFinding(
                    gate="palette_and_luminance_continuity",
                    code="NON_SEQUENTIAL_SHOT_INDEX",
                    location=f"{loc}.shot_index",
                    message=f"shot_index must be strictly sequential 1..N (expected {expected_idx}, got {raw_sidx}).",
                )
            )
            sidx_val = int(raw_sidx)
        else:
            sidx_val = int(raw_sidx)

        # shot_id: non-empty unique canonical string
        raw_sid = shot.get("shot_id")
        shot_id: str | None = None
        if not isinstance(raw_sid, str) or not raw_sid.strip():
            findings.append(
                ColorLutFinding(
                    gate="palette_and_luminance_continuity",
                    code="MISSING_OR_INVALID_SHOT_ID",
                    location=f"{loc}.shot_id",
                    message=f"shot_id must be a non-empty string (got {raw_sid!r}).",
                )
            )
        elif _has_obfuscation(raw_sid, allow_whitespace_controls=False):
            findings.append(
                ColorLutFinding(
                    gate="palette_and_luminance_continuity",
                    code="SPOOFED_SHOT_ID",
                    location=f"{loc}.shot_id",
                    message=f"shot_id contains forbidden obfuscated/control characters: {raw_sid!r}.",
                )
            )
        else:
            shot_id = raw_sid.strip()
            ckey = preqc._canonical_id_key(shot_id)
            if ckey in seen_shot_ids:
                findings.append(
                    ColorLutFinding(
                        gate="palette_and_luminance_continuity",
                        code="DUPLICATE_SHOT_ID",
                        location=f"{loc}.shot_id",
                        message=f"Duplicate shot_id {shot_id!r} (conflicts with {seen_shot_ids[ckey]!r}).",
                    )
                )
            else:
                seen_shot_ids[ckey] = shot_id

        # lut_ref: references declared LUT entry (checked under lut_reference_integrity)
        raw_lref = shot.get("lut_ref")
        lut_ref: str | None = None
        if not isinstance(raw_lref, str) or not raw_lref.strip():
            findings.append(
                ColorLutFinding(
                    gate="lut_reference_integrity",
                    code="MISSING_LUT_REF",
                    location=f"{loc}.lut_ref",
                    message=f"Shot requires a non-empty 'lut_ref' string (got {raw_lref!r}).",
                )
            )
        elif _has_obfuscation(raw_lref, allow_whitespace_controls=False):
            findings.append(
                ColorLutFinding(
                    gate="lut_reference_integrity",
                    code="SPOOFED_LUT_REF",
                    location=f"{loc}.lut_ref",
                    message=f"lut_ref contains forbidden obfuscated/control characters: {raw_lref!r}.",
                )
            )
        else:
            lut_ref = raw_lref.strip()
            if lut_ref not in declared_luts:
                findings.append(
                    ColorLutFinding(
                        gate="lut_reference_integrity",
                        code="UNDECLARED_LUT_REF",
                        location=f"{loc}.lut_ref",
                        message=f"Shot references undeclared lut_ref {lut_ref!r} (not found in $.luts).",
                    )
                )

        # Optional per-shot lut_intensity override
        if "lut_intensity" in shot:
            raw_sli = shot["lut_intensity"]
            if not _is_strict_finite_number(raw_sli) or not (0.0 < float(raw_sli) <= 1.0):
                findings.append(
                    ColorLutFinding(
                        gate="color_profile_and_transfer",
                        code="INVALID_LUT_INTENSITY",
                        location=f"{loc}.lut_intensity",
                        message=f"Shot lut_intensity must be a finite number in (0.0, 1.0] (got {raw_sli!r}).",
                    )
                )

        # key_palette: non-empty list of valid #RRGGBB hex colors + WCAG contrast
        raw_pal = shot.get("key_palette")
        parsed_colors: list[tuple[str, tuple[int, int, int]]] = []
        invalid_hex_count = 0
        if not isinstance(raw_pal, list) or len(raw_pal) == 0:
            findings.append(
                ColorLutFinding(
                    gate="palette_and_luminance_continuity",
                    code="MISSING_OR_EMPTY_KEY_PALETTE",
                    location=f"{loc}.key_palette",
                    message="Shot must declare a non-empty 'key_palette' list of '#RRGGBB' hex colors.",
                )
            )
        elif len(raw_pal) > MAX_PALETTE_COLORS_PER_SHOT:
            findings.append(
                ColorLutFinding(
                    gate="palette_and_luminance_continuity",
                    code="KEY_PALETTE_TOO_LARGE",
                    location=f"{loc}.key_palette",
                    message=f"key_palette length {len(raw_pal)} exceeds cap ({MAX_PALETTE_COLORS_PER_SHOT}).",
                )
            )
        else:
            for c_idx, raw_hex in enumerate(raw_pal):
                parsed_c = parse_strict_hex_color(raw_hex)
                if parsed_c is None:
                    invalid_hex_count += 1
                    findings.append(
                        ColorLutFinding(
                            gate="palette_and_luminance_continuity",
                            code="INVALID_HEX_COLOR",
                            location=f"{loc}.key_palette[{c_idx}]",
                            message=f"Invalid 6-digit hex color {raw_hex!r}; expected strict '#RRGGBB'.",
                        )
                    )
                else:
                    parsed_colors.append(parsed_c)

        palette_metrics = analyze_palette_contrast(parsed_colors)
        if len(parsed_colors) >= 2:
            max_wcag = palette_metrics["max_wcag_contrast"]
            if max_wcag is not None and max_wcag < MIN_PALETTE_WCAG_CONTRAST:
                findings.append(
                    ColorLutFinding(
                        gate="palette_and_luminance_continuity",
                        code="LOW_PALETTE_CONTRAST",
                        location=f"{loc}.key_palette",
                        message=(
                            f"Maximum pairwise WCAG palette contrast {max_wcag:.3f}:1 is below "
                            f"minimum {MIN_PALETTE_WCAG_CONTRAST:.1f}:1."
                        ),
                    )
                )
        elif len(parsed_colors) == 1 and invalid_hex_count == 0:
            findings.append(
                ColorLutFinding(
                    gate="palette_and_luminance_continuity",
                    code="SINGLE_COLOR_PALETTE",
                    location=f"{loc}.key_palette",
                    message="Single-color key_palette cannot establish pairwise WCAG contrast; add >= 2 swatches.",
                    severity="warning",
                )
            )

        # avg_luma_ire in [0.0, 100.0]
        raw_luma = shot.get("avg_luma_ire")
        luma_val: float | None = None
        if "avg_luma_ire" not in shot:
            findings.append(
                ColorLutFinding(
                    gate="palette_and_luminance_continuity",
                    code="MISSING_AVG_LUMA_IRE",
                    location=f"{loc}.avg_luma_ire",
                    message="Shot requires finite 'avg_luma_ire' in [0.0, 100.0].",
                )
            )
        elif not _is_strict_finite_number(raw_luma):
            findings.append(
                ColorLutFinding(
                    gate="palette_and_luminance_continuity",
                    code="INVALID_AVG_LUMA_IRE",
                    location=f"{loc}.avg_luma_ire",
                    message=f"avg_luma_ire must be a finite number in [0.0, 100.0] (got {raw_luma!r}).",
                )
            )
        else:
            cand_luma = _canon_float(float(raw_luma), 3)
            if not (MIN_LUMA_IRE <= cand_luma <= MAX_LUMA_IRE):
                findings.append(
                    ColorLutFinding(
                        gate="palette_and_luminance_continuity",
                        code="AVG_LUMA_IRE_OUT_OF_BOUNDS",
                        location=f"{loc}.avg_luma_ire",
                        message=f"avg_luma_ire={cand_luma} is outside [{MIN_LUMA_IRE}, {MAX_LUMA_IRE}].",
                    )
                )
            else:
                luma_val = cand_luma

        # contrast_ratio in [1.5, 10000.0]
        raw_cr = shot.get("contrast_ratio")
        cr_val: float | None = None
        if "contrast_ratio" not in shot:
            findings.append(
                ColorLutFinding(
                    gate="palette_and_luminance_continuity",
                    code="MISSING_CONTRAST_RATIO",
                    location=f"{loc}.contrast_ratio",
                    message=f"Shot requires finite 'contrast_ratio' in [{MIN_CONTRAST_RATIO}, {MAX_CONTRAST_RATIO}].",
                )
            )
        elif not _is_strict_finite_number(raw_cr):
            findings.append(
                ColorLutFinding(
                    gate="palette_and_luminance_continuity",
                    code="INVALID_CONTRAST_RATIO",
                    location=f"{loc}.contrast_ratio",
                    message=(
                        f"contrast_ratio must be a finite number in "
                        f"[{MIN_CONTRAST_RATIO}, {MAX_CONTRAST_RATIO}] (got {raw_cr!r})."
                    ),
                )
            )
        else:
            cand_cr = _canon_float(float(raw_cr), 3)
            if not (MIN_CONTRAST_RATIO <= cand_cr <= MAX_CONTRAST_RATIO):
                findings.append(
                    ColorLutFinding(
                        gate="palette_and_luminance_continuity",
                        code="CONTRAST_RATIO_OUT_OF_BOUNDS",
                        location=f"{loc}.contrast_ratio",
                        message=(
                            f"contrast_ratio={cand_cr} is outside [{MIN_CONTRAST_RATIO}, {MAX_CONTRAST_RATIO}]."
                        ),
                    )
                )
            else:
                cr_val = cand_cr

        # scene_mood & continuity_note
        raw_mood = shot.get("scene_mood")
        scene_mood = ""
        if not isinstance(raw_mood, str) or not raw_mood.strip():
            findings.append(
                ColorLutFinding(
                    gate="palette_and_luminance_continuity",
                    code="MISSING_SCENE_MOOD",
                    location=f"{loc}.scene_mood",
                    message="Shot requires a non-empty 'scene_mood' string.",
                )
            )
        elif _has_control_whitespace(raw_mood):
            findings.append(
                ColorLutFinding(
                    gate="palette_and_luminance_continuity",
                    code="INVALID_SCENE_MOOD",
                    location=f"{loc}.scene_mood",
                    message=f"scene_mood contains forbidden control characters: {raw_mood!r}.",
                )
            )
        else:
            scene_mood = raw_mood.strip()

        continuity_note = ""
        has_cn = "continuity_note" in shot
        if has_cn:
            raw_cn = shot["continuity_note"]
            if not isinstance(raw_cn, str) or not raw_cn.strip():
                findings.append(
                    ColorLutFinding(
                        gate="palette_and_luminance_continuity",
                        code="INVALID_CONTINUITY_NOTE",
                        location=f"{loc}.continuity_note",
                        message="continuity_note must be a non-empty string when provided.",
                    )
                )
            elif _has_control_whitespace(raw_cn):
                findings.append(
                    ColorLutFinding(
                        gate="palette_and_luminance_continuity",
                        code="INVALID_CONTINUITY_NOTE",
                        location=f"{loc}.continuity_note",
                        message=f"continuity_note contains forbidden control characters: {raw_cn!r}.",
                    )
                )
            else:
                continuity_note = raw_cn.strip()

        # intentional_flash_cut (optional strict bool)
        flash_cut = False
        if "intentional_flash_cut" in shot:
            raw_fc = shot["intentional_flash_cut"]
            if not isinstance(raw_fc, bool):
                findings.append(
                    ColorLutFinding(
                        gate="palette_and_luminance_continuity",
                        code="INVALID_INTENTIONAL_FLASH_CUT",
                        location=f"{loc}.intentional_flash_cut",
                        message=f"intentional_flash_cut must be strictly boolean (got {raw_fc!r}).",
                    )
                )
            else:
                flash_cut = raw_fc

        # Adjacent shot luminance continuity check
        delta_from_prev: float | None = None
        flash_cut_approved = False
        if prev_luma is not None and luma_val is not None:
            delta_from_prev = _canon_float(abs(luma_val - prev_luma), 3)
            if delta_from_prev > max_observed_delta:
                max_observed_delta = delta_from_prev
            if delta_from_prev > max_luma_delta_ire:
                if flash_cut:
                    if continuity_note:
                        flash_cut_approved = True
                        flash_cut_count += 1
                    else:
                        findings.append(
                            ColorLutFinding(
                                gate="palette_and_luminance_continuity",
                                code="FLASH_CUT_MISSING_CONTINUITY_NOTE",
                                location=f"{loc}.continuity_note",
                                message=(
                                    f"intentional_flash_cut=true on luminance jump of {delta_from_prev:.1f} IRE "
                                    "requires a non-empty 'continuity_note'."
                                ),
                            )
                        )
                else:
                    findings.append(
                        ColorLutFinding(
                            gate="palette_and_luminance_continuity",
                            code="ABRUPT_LUMA_JUMP",
                            location=f"{loc}.avg_luma_ire",
                            message=(
                                f"Adjacent luminance jump of {delta_from_prev:.1f} IRE "
                                f"({prev_luma:.1f} -> {luma_val:.1f} IRE) exceeds max_luma_delta_ire "
                                f"({max_luma_delta_ire:.1f} IRE); set intentional_flash_cut=true with a "
                                "non-empty continuity_note if deliberate."
                            ),
                        )
                    )
            else:
                if delta_from_prev > max_non_flash_delta:
                    max_non_flash_delta = delta_from_prev
        if luma_val is not None:
            prev_luma = luma_val

        shot_table.append({
            "avg_luma_ire": luma_val,
            "continuity_note": continuity_note,
            "contrast_ratio": cr_val,
            "flash_cut_approved": flash_cut_approved,
            "intentional_flash_cut": flash_cut,
            "key_palette": [c[0] for c in parsed_colors],
            "luma_delta_ire": delta_from_prev,
            "lut_ref": lut_ref,
            "palette_metrics": palette_metrics,
            "scene_mood": scene_mood,
            "shot_id": shot_id,
            "shot_index": sidx_val,
        })

    continuity_summary = {
        "flash_cut_count": flash_cut_count,
        "max_luma_delta_ire_limit": _canon_float(max_luma_delta_ire, 3),
        "max_non_flash_luma_delta_ire": _canon_float(max_non_flash_delta, 3),
        "max_observed_luma_delta_ire": _canon_float(max_observed_delta, 3),
        "shot_count": len(shot_table),
    }
    return shot_table, continuity_summary


# ---------------------------------------------------------------------------
# Gate 5: Mandatory "Made with AI" Disclosure
# ---------------------------------------------------------------------------


def _check_mandatory_ai_disclosure(
    spec: Mapping[str, Any],
    findings: list[ColorLutFinding],
) -> dict[str, Any]:
    """Require explicit genuine Latin ASCII 'Made with AI' disclosure label."""
    for kv_path, raw_key, val in _iter_kv(spec):
        k_low = re.sub(r"[\s\-]+", "_", _fold_text(raw_key).strip().lower())
        if k_low in audio_spec._REQUIRED_TRUE_DISCLOSURE_FLAGS and val is not True:
            findings.append(
                ColorLutFinding(
                    gate="mandatory_ai_disclosure",
                    code="MADE_WITH_AI_DISABLED",
                    location=kv_path,
                    message=f"{raw_key} must be strictly boolean true when present (got {val!r}).",
                )
            )
        elif k_low in audio_spec._FORBIDDEN_TRUE_DISCLOSURE_FLAGS and audio_spec._is_truthy_forbidden_flag(val):
            findings.append(
                ColorLutFinding(
                    gate="mandatory_ai_disclosure",
                    code="MADE_WITH_AI_DISABLED",
                    location=kv_path,
                    message=f"Forbidden disclosure-suppression flag enabled: {raw_key}={val!r}.",
                )
            )

    for loc, raw_val in _iter_strings(spec):
        if raw_val.strip() and (
            audio_spec._has_negated_ai_disclosure(raw_val)
            or audio_spec._has_negated_ai_disclosure(_fold_text(raw_val))
        ):
            findings.append(
                ColorLutFinding(
                    gate="mandatory_ai_disclosure",
                    code="DISCLOSURE_NEGATED",
                    location=loc,
                    message="Spec text negates the mandatory 'Made with AI' disclosure.",
                )
            )

    candidates: list[tuple[str, Any]] = []
    for top_k in ("ai_disclosure", "visual_disclosure", "disclosure"):
        if top_k in spec:
            val = spec[top_k]
            if isinstance(val, Mapping):
                for inner_k in ("statement", "text", "label", "notice", "ai_disclosure", "visual_disclosure"):
                    if inner_k in val:
                        candidates.append((f"$.{top_k}.{inner_k}", val[inner_k]))
            else:
                candidates.append((f"$.{top_k}", val))
    meta = spec.get("metadata")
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
            and not _has_obfuscation(cand_val)
            and audio_spec.has_genuine_made_with_ai_disclosure(cand_val)
        ):
            verified_statement = cand_val.strip()
            verified_location = cand_loc
            break

    if not verified_statement:
        findings.append(
            ColorLutFinding(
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
    spec: Mapping[str, Any],
    findings: list[ColorLutFinding],
) -> dict[str, Any]:
    """Require voice_mode in {'human_nico', 'captions_only'} and reject any AI voice/TTS/clone string."""
    voice_containers: list[tuple[str, Mapping[str, Any]]] = [("$", spec)]
    for sub_k in ("voice_provenance", "voice", "audio", "metadata"):
        sub_v = spec.get(sub_k)
        if isinstance(sub_v, Mapping):
            voice_containers.append((f"$.{sub_k}", sub_v))

    mode_hits: list[tuple[str, Any]] = []
    if "voice_mode" in spec:
        mode_hits.append(("$.voice_mode", spec["voice_mode"]))
    for c_loc, c_map in voice_containers[1:]:
        for mk in ("voice_mode", "mode"):
            if mk in c_map and not isinstance(c_map[mk], Mapping):
                if c_loc == "$.metadata" and mk == "mode":
                    continue
                mode_hits.append((f"{c_loc}.{mk}", c_map[mk]))

    valid_modes: list[str] = []
    if not mode_hits:
        findings.append(
            ColorLutFinding(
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
                    ColorLutFinding(
                        gate="zero_ai_voice_provenance",
                        code="DISALLOWED_VOICE_MODE",
                        location=m_loc,
                        message=f"voice_mode must be 'human_nico' or 'captions_only' (got {raw_mode!r}).",
                    )
                )
                continue
            if _has_obfuscation(raw_mode, allow_whitespace_controls=False):
                findings.append(
                    ColorLutFinding(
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
                    ColorLutFinding(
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
                ColorLutFinding(
                    gate="zero_ai_voice_provenance",
                    code="CONFLICTING_VOICE_MODE",
                    location="$.voice_mode",
                    message=f"Conflicting voice_mode declarations in spec: {sorted(set(valid_modes))}.",
                )
            )

    effective_voice_mode: str | None = valid_modes[0] if len(set(valid_modes)) == 1 else None
    synthetic_flag_seen = False
    synthetic_flag_false = True

    for kv_path, raw_key, val in _iter_kv(spec):
        k_low = re.sub(r"[\s\-]+", "_", _fold_text(raw_key).strip().lower())
        if k_low in audio_spec._FORBIDDEN_VOICE_FLAG_KEYS:
            if k_low == "synthetic_voice_used":
                synthetic_flag_seen = True
                if val is not False:
                    synthetic_flag_false = False
                    findings.append(
                        ColorLutFinding(
                            gate="zero_ai_voice_provenance",
                            code="SYNTHETIC_VOICE_FLAG_VIOLATION",
                            location=kv_path,
                            message=f"synthetic_voice_used must be strictly boolean false (got {val!r}).",
                        )
                    )
                continue
            if audio_spec._is_truthy_forbidden_flag(val):
                findings.append(
                    ColorLutFinding(
                        gate="zero_ai_voice_provenance",
                        code="FORBIDDEN_AI_VOICE_FLAG",
                        location=kv_path,
                        message=f"Forbidden AI voice / TTS / voice-clone field enabled: {raw_key}={val!r}.",
                    )
                )
            continue

        if k_low in storyboard_pack._ALWAYS_FORBIDDEN_ENGINE_KEYS:
            if isinstance(val, str) and val.strip():
                hit = _scan_text_for_ai_voice(val, allow_policy_negation=False, strict_voice_field=True)
                if hit:
                    findings.append(
                        ColorLutFinding(
                            gate="zero_ai_voice_provenance",
                            code="AI_VOICE_METADATA_FORBIDDEN",
                            location=kv_path,
                            message=f"Forbidden AI voice / TTS engine indicator ({hit!r}) in {raw_key!r}: {val!r}.",
                        )
                    )
                    continue
            if audio_spec._is_truthy_forbidden_flag(val):
                findings.append(
                    ColorLutFinding(
                        gate="zero_ai_voice_provenance",
                        code="FORBIDDEN_AI_VOICE_ENGINE",
                        location=kv_path,
                        message=f"Forbidden TTS/voice synthesis engine field populated: {raw_key}={val!r}.",
                    )
                )
            continue

        if k_low in audio_spec._REQUIRED_TRUE_VOICE_POLICY_KEYS and val is not True:
            findings.append(
                ColorLutFinding(
                    gate="zero_ai_voice_provenance",
                    code="ZERO_AI_VOICE_POLICY_DISABLED",
                    location=kv_path,
                    message=f"Policy field {raw_key!r} must be strictly boolean true when present (got {val!r}).",
                )
            )
            continue

        if k_low in storyboard_pack._VOICE_PROVIDER_SOURCE_KEYS:
            if isinstance(val, str) and val.strip():
                hit = _scan_text_for_ai_voice(val, allow_policy_negation=False, strict_voice_field=True)
                if hit:
                    findings.append(
                        ColorLutFinding(
                            gate="zero_ai_voice_provenance",
                            code="AI_VOICE_METADATA_FORBIDDEN",
                            location=kv_path,
                            message=f"Forbidden AI voice / TTS / narrator indicator ({hit!r}) in {raw_key!r}: {val!r}.",
                        )
                    )
                elif effective_voice_mode == "captions_only":
                    if (
                        _has_obfuscation(val)
                        or _fold_text(val).strip().lower() not in storyboard_pack._CAPTIONS_ONLY_ALLOWED_PROVIDER_VALS
                    ):
                        findings.append(
                            ColorLutFinding(
                                gate="zero_ai_voice_provenance",
                                code="CAPTIONS_ONLY_DIALOGUE_FORBIDDEN",
                                location=kv_path,
                                message=f"voice_mode='captions_only' forbids active voice source {raw_key}={val!r}.",
                            )
                        )
                elif _has_obfuscation(val):
                    findings.append(
                        ColorLutFinding(
                            gate="zero_ai_voice_provenance",
                            code="AI_VOICE_METADATA_FORBIDDEN",
                            location=kv_path,
                            message=f"Obfuscated characters forbidden in {raw_key!r}: {val!r}.",
                        )
                    )
            elif val is not None and audio_spec._is_truthy_forbidden_flag(val):
                findings.append(
                    ColorLutFinding(
                        gate="zero_ai_voice_provenance",
                        code="AI_VOICE_METADATA_FORBIDDEN",
                        location=kv_path,
                        message=f"Invalid non-string value for voice source field {raw_key!r}: {val!r}.",
                    )
                )
            continue

        if k_low in audio_spec._STRICT_VOICE_IDENTITY_KEYS and isinstance(val, str) and val.strip():
            hit = _scan_text_for_ai_voice(val, allow_policy_negation=False, strict_voice_field=True)
            if hit:
                findings.append(
                    ColorLutFinding(
                        gate="zero_ai_voice_provenance",
                        code="AI_VOICE_METADATA_FORBIDDEN",
                        location=kv_path,
                        message=f"Forbidden AI voice / TTS / synthetic narrator indicator ({hit!r}) in {raw_key!r}: {val!r}.",
                    )
                )

    validated_recorded_by: str | None = None
    if effective_voice_mode == "human_nico":
        for c_loc, c_map in voice_containers:
            for rk in sorted(c_map.keys(), key=lambda x: str(x)):
                rk_low = re.sub(r"[\s\-]+", "_", _fold_text(str(rk)).strip().lower())
                if rk_low not in storyboard_pack._HUMAN_PROVENANCE_KEYS:
                    continue
                r_val = c_map[rk]
                r_loc = f"{c_loc}.{rk}"
                if isinstance(r_val, str) and r_val.strip():
                    ai_hit = _scan_text_for_ai_voice(r_val, allow_policy_negation=False, strict_voice_field=True)
                    if ai_hit:
                        findings.append(
                            ColorLutFinding(
                                gate="zero_ai_voice_provenance",
                                code="AI_VOICE_METADATA_FORBIDDEN",
                                location=r_loc,
                                message=f"Forbidden AI voice / TTS indicator ({ai_hit!r}) in {rk!r}: {r_val!r}.",
                            )
                        )
                        continue
                ok_nico, nico_err = audio_spec._has_genuine_nico_provenance(r_val)
                if not ok_nico or (isinstance(r_val, str) and _has_obfuscation(r_val)):
                    findings.append(
                        ColorLutFinding(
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
                        ColorLutFinding(
                            gate="zero_ai_voice_provenance",
                            code="CAPTIONS_ONLY_DIALOGUE_FORBIDDEN",
                            location=f"{c_loc}.dialogue_tracks",
                            message=f"voice_mode='captions_only' requires dialogue_tracks == 0 (got {dt_val!r}).",
                        )
                    )
            for ck in sorted(c_map.keys(), key=lambda x: str(x)):
                ck_low = re.sub(r"[\s\-]+", "_", _fold_text(str(ck)).strip().lower())
                cv = c_map[ck]
                if ck_low in ("has_speech", "spoken", "has_dialogue", "voice_present"):
                    if audio_spec._is_truthy_forbidden_flag(cv):
                        findings.append(
                            ColorLutFinding(
                                gate="zero_ai_voice_provenance",
                                code="CAPTIONS_ONLY_DIALOGUE_FORBIDDEN",
                                location=f"{c_loc}.{ck}",
                                message=f"voice_mode='captions_only' forbids {ck}={cv!r}.",
                            )
                        )
                elif ck_low in storyboard_pack._HUMAN_PROVENANCE_KEYS and cv is not None:
                    if isinstance(cv, str):
                        if (
                            _has_obfuscation(cv)
                            or _fold_text(cv).strip().lower()
                            not in storyboard_pack._CAPTIONS_ONLY_ALLOWED_PROVIDER_VALS
                        ):
                            findings.append(
                                ColorLutFinding(
                                    gate="zero_ai_voice_provenance",
                                    code="CAPTIONS_ONLY_DIALOGUE_FORBIDDEN",
                                    location=f"{c_loc}.{ck}",
                                    message=f"voice_mode='captions_only' forbids spoken narrator/recorder {ck}={cv!r}.",
                                )
                            )
                    elif audio_spec._is_truthy_forbidden_flag(cv):
                        findings.append(
                            ColorLutFinding(
                                gate="zero_ai_voice_provenance",
                                code="CAPTIONS_ONLY_DIALOGUE_FORBIDDEN",
                                location=f"{c_loc}.{ck}",
                                message=f"voice_mode='captions_only' forbids spoken narrator/recorder {ck}={cv!r}.",
                            )
                        )

    # Global string audit with NFKC + homoglyph + ZWSP + combining-mark normalization
    for loc, raw_val in _iter_strings(spec):
        if not raw_val.strip():
            continue
        leaf_key = loc.rsplit(".", 1)[-1]
        leaf_key_norm = re.sub(r"\[\d+\]$", "", leaf_key)
        leaf_key_low = re.sub(r"[\s\-]+", "_", _fold_text(leaf_key_norm).strip().lower())
        if leaf_key_low in ("sha256", "expected_sha256", "report_sha256", "source_sha256") and _SHA256_HEX_RE.match(
            raw_val.strip()
        ):
            continue
        in_shot_or_lut = (".shots[" in loc) or (".luts[" in loc)
        allow_neg = (not in_shot_or_lut) and (leaf_key_low in audio_spec._POLICY_NEGATION_ELIGIBLE_KEYS)
        hit = _scan_text_for_ai_voice(raw_val, allow_policy_negation=allow_neg, strict_voice_field=False)
        if hit:
            findings.append(
                ColorLutFinding(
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


def _check_canon_v7_1_spec(
    spec: Mapping[str, Any],
    findings: list[ColorLutFinding],
) -> None:
    """Enforce Canon v7.1 across title, notes, LUT labels, shot moods & continuity notes."""
    if "canon_version" in spec:
        raw_cv = spec["canon_version"]
        if (
            not isinstance(raw_cv, str)
            or _has_obfuscation(raw_cv, allow_whitespace_controls=False)
            or _fold_text(raw_cv).strip().lower() != "v7.1"
        ):
            findings.append(
                ColorLutFinding(
                    gate="canon_v7_1",
                    code="CANON_VERSION_MISMATCH",
                    location="$.canon_version",
                    message=f"canon_version must be 'v7.1' (got {raw_cv!r}).",
                )
            )

    for kv_path, raw_key, val in _iter_kv(spec):
        k_folded = _fold_text(raw_key).strip()
        k_low = re.sub(r"[\s\-]+", "_", k_folded.lower())
        k_snake = re.sub(r"[\s\-]+", "_", re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", k_folded).lower())
        padded_k = f"_{k_snake}_"

        if k_low in festival_bundle._FORBIDDEN_SECRET_KEY_NAMES or any(
            k_low.endswith(suf) for suf in festival_bundle._FORBIDDEN_SECRET_KEY_SUFFIXES
        ):
            findings.append(
                ColorLutFinding(
                    gate="canon_v7_1",
                    code="SECRET_KEY_FORBIDDEN",
                    location=kv_path,
                    message=f"Forbidden secret-bearing key name {raw_key!r} is not allowed in color LUT spec.",
                )
            )
            continue

        if any(f"_{tok}_" in padded_k for tok in audio_spec._FORBIDDEN_STORE_KEY_TOKENS):
            findings.append(
                ColorLutFinding(
                    gate="canon_v7_1",
                    code="STORE_NAME_LEAK",
                    location=kv_path,
                    message=f"Forbidden store/marketplace key name {raw_key!r} is not allowed.",
                )
            )
        if any(f"_{tok}_" in padded_k for tok in audio_spec._FORBIDDEN_BRAND_KEY_TOKENS):
            findings.append(
                ColorLutFinding(
                    gate="canon_v7_1",
                    code="BRAND_SEPARATION_LEAK",
                    location=kv_path,
                    message=f"Forbidden GoalChain/Solana/mainnet/crypto key name {raw_key!r} is not allowed.",
                )
            )
        if any(f"_{tok}_" in padded_k for tok in audio_spec._FORBIDDEN_INVESTMENT_KEY_TOKENS):
            findings.append(
                ColorLutFinding(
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
                        ColorLutFinding(
                            gate="canon_v7_1",
                            code="CANON_CHAPTER_COUNT_DRIFT",
                            location=kv_path,
                            message=f"Canon v7.1 requires exactly {CANON_CHAPTER_COUNT} chapters (got {len(val)}).",
                        )
                    )
            elif not _is_strict_int(val) or val != CANON_CHAPTER_COUNT:
                findings.append(
                    ColorLutFinding(
                        gate="canon_v7_1",
                        code="CANON_CHAPTER_COUNT_DRIFT",
                        location=kv_path,
                        message=f"Canon v7.1 requires exactly {CANON_CHAPTER_COUNT} chapters (got {val!r}).",
                    )
                )

        if k_low in storyboard_pack._EXTRA_EPILOGUE_BOOL_KEYS and val is not True:
            findings.append(
                ColorLutFinding(
                    gate="canon_v7_1",
                    code="CANON_CHAPTER_COUNT_DRIFT",
                    location=kv_path,
                    message=f"Canon v7.1 requires 15 chapters + epilogue; {raw_key!r} must be true (got {val!r}).",
                )
            )

        if k_low in storyboard_pack._EXTRA_EPILOGUE_COUNT_KEYS and (not _is_strict_int(val) or val != 1):
            findings.append(
                ColorLutFinding(
                    gate="canon_v7_1",
                    code="CANON_CHAPTER_COUNT_DRIFT",
                    location=kv_path,
                    message=f"Canon v7.1 requires exactly 1 epilogue; {raw_key!r} must be 1 (got {val!r}).",
                )
            )

        if k_low in festival_bundle._EXPLICIT_LAUNCH_DATE_KEYS:
            if (
                isinstance(val, bool)
                or (isinstance(val, int) and val != 2027)
                or (
                    isinstance(val, str)
                    and (
                        _has_obfuscation(val, allow_whitespace_controls=False)
                        or _fold_text(val).strip() != CANON_RELEASE_YEAR
                    )
                )
                or (val is not None and not isinstance(val, (int, str)))
            ):
                findings.append(
                    ColorLutFinding(
                        gate="canon_v7_1",
                        code="EXACT_LAUNCH_DATE",
                        location=kv_path,
                        message=f"Public launch year must be '2027' only (got {val!r}).",
                    )
                )

        if k_low in festival_bundle._EXPLICIT_LAUNCH_PRICE_KEYS:
            if not _is_strict_finite_number(val) or abs(float(val) - CANON_LAUNCH_PRICE_USD) > 1e-6:
                findings.append(
                    ColorLutFinding(
                        gate="canon_v7_1",
                        code="CANON_PRICING_DRIFT",
                        location=kv_path,
                        message=f"Canon v7.1 launch price must be ${CANON_LAUNCH_PRICE_USD:.2f} (got {val!r}).",
                    )
                )
        if k_low in festival_bundle._EXPLICIT_REGULAR_PRICE_KEYS:
            if not _is_strict_finite_number(val) or abs(float(val) - CANON_REGULAR_PRICE_USD) > 1e-6:
                findings.append(
                    ColorLutFinding(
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

    for loc, raw_val in _iter_strings(spec):
        if not raw_val.strip():
            continue
        leaf_key = loc.rsplit(".", 1)[-1].lower()
        if leaf_key in ("sha256", "expected_sha256", "report_sha256", "source_sha256") and _SHA256_HEX_RE.match(
            raw_val.strip()
        ):
            continue
        if (
            leaf_key in storyboard_pack._PACK_TIMESTAMP_KEYS
            and loc in (f"$.{leaf_key}", f"$.metadata.{leaf_key}")
            and not _has_obfuscation(raw_val, allow_whitespace_controls=False)
        ):
            try:
                _parse_utc_iso_timestamp(raw_val)
            except ColorLutSpecError:
                pass
            else:
                continue

        folded = _fold_text(raw_val)

        if festival_bundle._PRAGMA_BYPASS_RE.search(folded):
            findings.append(
                ColorLutFinding(
                    gate="canon_v7_1",
                    code="PRAGMA_BYPASS_FORBIDDEN",
                    location=loc,
                    message="canon-lint ignore pragmas are forbidden inside color LUT specs.",
                )
            )
            continue

        for desc, pat in festival_bundle._SECRET_PATTERNS:
            if pat.search(raw_val) or pat.search(folded):
                findings.append(
                    ColorLutFinding(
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
                ColorLutFinding(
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
                    sig = (mapped, _fold_text(finding.match).lower())
                    if sig not in seen_field_codes:
                        seen_field_codes.add(sig)
                        findings.append(
                            ColorLutFinding(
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
                    ColorLutFinding(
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
                        ColorLutFinding(
                            gate="canon_v7_1",
                            code="KORA_SISTER_DRIFT",
                            location=loc,
                            message="Kora Vega is Mileo Chen's partner, never his sibling.",
                        )
                    )
                    seen_field_codes.add(("KORA_SISTER_DRIFT", m_kb.group(0).lower()))
                    break

        if not any(code == "KORA_SISTER_DRIFT" for code, _ in seen_field_codes):
            for m_ms in storyboard_pack._EXTRA_KORA_MILEO_SISTER_RE.finditer(folded):
                pre_win = folded[max(0, m_ms.start() - 55) : m_ms.start()]
                if canon_continuity_qc._KORA_REL_NEGATION_PREFIX_RE.search(pre_win):
                    continue
                matched_low = m_ms.group(0).lower()
                if "mileo" in matched_low or "mileo" in folded.lower() or canon_lint.KORA_CONTEXT_RE.search(folded):
                    findings.append(
                        ColorLutFinding(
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
                        ColorLutFinding(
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
            m_store_extra = storyboard_pack._EXTRA_STORE_MARKETPLACE_RE.search(folded)
            if m_store_split or m_store_extra:
                store_match = m_store_split.group(1) if m_store_split else m_store_extra.group(0)
                findings.append(
                    ColorLutFinding(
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
                or storyboard_pack._EXTRA_BRAND_SEPARATION_RE.search(folded)
            )
            if m_brand:
                findings.append(
                    ColorLutFinding(
                        gate="canon_v7_1",
                        code="BRAND_SEPARATION_LEAK",
                        location=loc,
                        message=(
                            f"Strict brand-separation violation ({m_brand.group(0)!r}): "
                            "Fractured Code color LUT specs must contain zero GoalChain/Solana/mainnet/crypto/token/wallet leaks."
                        ),
                    )
                )

        for m_prem in audio_spec._PREMATURE_LAUNCH_CLAIM_RE.finditer(folded):
            pre_win = folded[max(0, m_prem.start() - 48) : m_prem.start()]
            if (
                _has_obfuscation(raw_val)
                or audio_spec._DOUBLE_NEGATION_EVASION_RE.search(pre_win)
                or not audio_spec._PREMATURE_CLAIM_NEGATION_RE.search(pre_win)
            ):
                findings.append(
                    ColorLutFinding(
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
                ColorLutFinding(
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
                    ColorLutFinding(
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
                        ColorLutFinding(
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
                                ColorLutFinding(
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

    # Cross-field Kora-as-sister check across top-level copy, LUT labels, and shots
    if not any(f.code == "KORA_SISTER_DRIFT" for f in findings):
        top_bits: list[str] = []
        for k in ("title", "subtitle", "synopsis", "description", "notes"):
            v = spec.get(k)
            if isinstance(v, str) and v.strip():
                top_bits.append(v.strip())
        shot_texts: list[str] = []
        for s in spec.get("shots") or []:
            if not isinstance(s, Mapping):
                continue
            parts = [
                s[fk].strip()
                for fk in ("scene_mood", "continuity_note", "notes", "label")
                if isinstance(s.get(fk), str) and s[fk].strip()
            ]
            if parts:
                shot_texts.append(" ".join(parts))

        candidates: list[str] = []
        top_has_kora = False
        if top_bits:
            joined_top = " ".join(top_bits)
            candidates.append(joined_top)
            top_has_kora = bool(canon_lint.KORA_CONTEXT_RE.search(_fold_text(joined_top)))
        for idx_st, st_txt in enumerate(shot_texts):
            candidates.append(st_txt)
            if idx_st + 1 < len(shot_texts):
                candidates.append(f"{st_txt} {shot_texts[idx_st + 1]}")
            if top_has_kora and canon_lint.SISTER_TERM_RE.search(_fold_text(st_txt)):
                candidates.append(f"Kora Vega {st_txt}")

        for cand in candidates:
            for finding in canon_lint.lint_text(
                _fold_text(cand),
                file_label="$.color_spec_copy",
                profile="book-public",
                require_ai_disclosure=False,
            ):
                if finding.rule_id == "CANON-KORA-RELATION":
                    findings.append(
                        ColorLutFinding(
                            gate="canon_v7_1",
                            code="KORA_SISTER_DRIFT",
                            location="$.color_spec_copy",
                            message=finding.message,
                        )
                    )
                    return


# ---------------------------------------------------------------------------
# Deterministic Injection-Safe Markdown Color-Continuity Report Renderer
# ---------------------------------------------------------------------------


def render_color_lut_markdown(report: Mapping[str, Any]) -> str:
    """Render a deterministic, injection-safe Markdown color-grading & LUT continuity report."""
    esc = preqc.escape_markdown_text
    code = preqc._format_markdown_code

    meta = report.get("metadata") or {}
    cs = report.get("color_settings") or {}
    cont = report.get("continuity") or {}
    disc = report.get("disclosure") or {}
    vp = report.get("voice_provenance") or {}
    luts = report.get("lut_table") or []
    shots = report.get("shot_table") or []
    gates = report.get("gates") or {}
    violations = report.get("violations") or []
    warnings = report.get("warnings") or []

    title = meta.get("title") or "The Neural Wars: Fractured Code — Color LUT & Continuity Spec"
    lines: list[str] = [
        f"# Color-Grading & LUT Continuity Report — {esc(title)}",
        "",
        f"- **Verdict:** {code(report.get('verdict'))}",
        f"- **Report SHA-256 (`sha256`):** {code(report.get('report_sha256'))}",
        f"- **Color Profile:** {code(report.get('color_profile') or 'unknown')} "
        f"(`{cs.get('color_space')}` / `{cs.get('transfer')}` / `{cs.get('primaries')}` · "
        f"`{cs.get('bit_depth')}-bit` · `{cs.get('white_point')}`)",
        f"- **Mastering Luminance:** peak `{cs.get('peak_nits')} nits` · min black `{cs.get('min_black_nits')} nits` · "
        f"LUT intensity `{cs.get('lut_intensity')}`",
        f"- **Luminance Continuity:** `{cont.get('shot_count', len(shots))}` shots · "
        f"max delta limit `{cont.get('max_luma_delta_ire_limit')} IRE` · "
        f"observed max `{cont.get('max_observed_luma_delta_ire')} IRE` · "
        f"approved flash cuts `{cont.get('flash_cut_count', 0)}`",
        f"- **AI Disclosure:** {esc(disc.get('statement') or 'MISSING')}",
        f"- **Voice Mode:** {code(vp.get('voice_mode') or 'invalid')} · "
        f"`zero_ai_voice={str(bool(vp.get('zero_ai_voice_verified'))).lower()}`",
        f"- **Canon Baseline:** {code(report.get('canon_version'))} "
        "(*Book 1: Fractured Code* — 15 chapters + epilogue; Kora Vega = partner; 2027 only; zero store names)",
    ]
    if meta.get("spec_id"):
        lines.append(f"- **Spec ID:** {code(meta.get('spec_id'))}")
    if meta.get("colorist"):
        lines.append(f"- **Colorist:** {esc(meta.get('colorist'))}")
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
        f"## 2. Declared LUTs & CDL Presets ({len(luts)})",
        "",
        "| LUT ID | Format | Grid Size | Relative Path | Label |",
        "|---|---|---:|---|---|",
    ])
    for lut in luts:
        gs_txt = str(lut["grid_size"]) if lut.get("grid_size") is not None else "—"
        lines.append(
            f"| {code(lut.get('lut_id'))} | {code(lut.get('format'))} | `{gs_txt}` "
            f"| {code(lut.get('lut_path'))} | {esc(lut.get('label') or '—')} |"
        )

    lines.extend([
        "",
        f"## 3. Shot Palette & Luminance Continuity ({len(shots)} Shots)",
        "",
        "| # | Shot ID | LUT Ref | Avg Luma (IRE) | ΔIRE | Contrast | Palette WCAG | Key Palette | Mood / Continuity Note |",
        "|---:|---|---|---:|---:|---:|---:|---|---|",
    ])
    for s in shots:
        pm = s.get("palette_metrics") or {}
        wcag_max = pm.get("max_wcag_contrast")
        wcag_txt = f"{wcag_max}:1" if wcag_max is not None else "—"
        delta_val = s.get("luma_delta_ire")
        delta_txt = "—" if delta_val is None else (
            f"{delta_val} (flash)" if s.get("flash_cut_approved") else str(delta_val)
        )
        pal_txt = ", ".join(s.get("key_palette") or []) or "—"
        mood_parts = [esc(s.get("scene_mood") or "—")]
        if s.get("continuity_note"):
            mood_parts.append(esc(s["continuity_note"]))
        lines.append(
            f"| `{s.get('shot_index')}` | {code(s.get('shot_id'))} | {code(s.get('lut_ref'))} "
            f"| `{s.get('avg_luma_ire')}` | `{delta_txt}` | `{s.get('contrast_ratio')}:1` "
            f"| `{wcag_txt}` | {code(pal_txt)} | {' — '.join(mood_parts)} |"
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
        "## Director Neural & Colorist Checklist",
        "",
        f"- [{'x' if report.get('passed') else ' '}] Report SHA-256 verified: {code(report.get('report_sha256'))}",
        f"- [{'x' if (gates.get('color_profile_and_transfer') or {}).get('passed') else ' '}] Color profile ({report.get('color_profile') or 'invalid'}) transfer/primaries/bit-depth/nits verified.",
        f"- [{'x' if (gates.get('lut_reference_integrity') or {}).get('passed') else ' '}] LUT cube/CDL paths & shot references verified.",
        f"- [{'x' if (gates.get('palette_and_luminance_continuity') or {}).get('passed') else ' '}] Palette WCAG contrast & shot-to-shot luminance continuity verified.",
        f"- [{'x' if (gates.get('mandatory_ai_disclosure') or {}).get('passed') and (gates.get('zero_ai_voice_provenance') or {}).get('passed') else ' '}] Mandatory 'Made with AI' disclosure & Zero AI Voice ({vp.get('voice_mode') or 'invalid'}) verified.",
        f"- [{'x' if (gates.get('canon_v7_1') or {}).get('passed') else ' '}] Canon v7.1 guardrails verified.",
        "- [ ] Human / October QUALITY_BAR review (`REVIEW: approved`) before any external publishing.",
        "",
    ])
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Core In-Memory Validator & File-Backed Runner
# ---------------------------------------------------------------------------


def validate_color_lut_spec(
    spec: Mapping[str, Any],
    *,
    profile: str | None = None,
    max_luma_delta_ire: float | None = None,
    config: ColorLutConfig | None = None,
    source_name: str = "<in-memory>",
    source_sha256: str | None = None,
    source_bytes: int | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Validate a Color LUT & Visual-Continuity Spec JSON object in memory."""
    cfg = config if config is not None else ColorLutConfig()

    if not isinstance(spec, Mapping):
        raise ColorLutSpecError(
            f"Color LUT spec must be a JSON object (got {type(spec).__name__}).",
            findings=[
                ColorLutFinding(
                    "io_and_strict_json",
                    "NON_OBJECT_TOP_LEVEL_JSON",
                    "$",
                    f"Expected JSON object, got {type(spec).__name__}.",
                )
            ],
            exit_code=2,
        )

    _check_depth_nuls_and_finite(spec, source_name, max_depth=cfg.max_depth)

    clean_generated_at: str | None = None
    if generated_at is not None:
        clean_generated_at = _parse_utc_iso_timestamp(generated_at)

    findings: list[ColorLutFinding] = []
    profile_spec, color_settings, eff_max_delta = _validate_color_profile_and_transfer(
        spec, profile, cfg, max_luma_delta_ire, findings
    )
    declared_luts, lut_table = _validate_luts(spec, findings)
    shot_table, continuity_summary = _validate_shots_and_continuity(
        spec, declared_luts, eff_max_delta, findings
    )
    disclosure_summary = _check_mandatory_ai_disclosure(spec, findings)
    voice_summary = _check_zero_ai_voice_provenance(spec, findings)
    _check_canon_v7_1_spec(spec, findings)

    seen_sigs: set[tuple[str, str, str, str, str]] = set()
    unique_errors: list[ColorLutFinding] = []
    unique_warnings: list[ColorLutFinding] = []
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
            spec,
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

    report: dict[str, Any] = {
        "canon_version": CANON_VERSION,
        "color_profile": profile_spec.name if profile_spec is not None else None,
        "color_settings": color_settings,
        "config": cfg.to_dict(),
        "continuity": continuity_summary,
        "disclosure": disclosure_summary,
        "gates": gates_out,
        "lut_table": lut_table,
        "metadata": {
            "colorist": str(spec["colorist"]).strip() if isinstance(spec.get("colorist"), str) else "",
            "notes": str(spec["notes"]).strip() if isinstance(spec.get("notes"), str) else "",
            "spec_id": str(spec["spec_id"]).strip() if isinstance(spec.get("spec_id"), str) else "",
            "title": str(spec["title"]).strip() if isinstance(spec.get("title"), str) else "",
        },
        "passed": all_passed,
        "profile_spec": profile_spec.to_dict() if profile_spec is not None else None,
        "report_type": REPORT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "shot_table": shot_table,
        "source": {
            "bytes": eff_bytes,
            "name": Path(source_name).name if source_name != "<in-memory>" else source_name,
            "sha256": eff_sha,
        },
        "strict": cfg.strict,
        "summary": {
            "color_profile": profile_spec.name if profile_spec is not None else None,
            "failed_gates": failed_gates,
            "flash_cut_count": continuity_summary["flash_cut_count"],
            "lut_count": len(lut_table),
            "max_observed_luma_delta_ire": continuity_summary["max_observed_luma_delta_ire"],
            "shot_count": len(shot_table),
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


def run_color_lut_spec(
    spec_path: Path,
    *,
    profile: str | None = None,
    max_luma_delta_ire: float | None = None,
    allowed_root: Path | None = None,
    output_root: Path | None = None,
    json_out: Path | None = None,
    md_out: Path | None = None,
    config: ColorLutConfig | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Read, validate fail-closed, and atomically export deterministic JSON + Markdown reports."""
    cfg = config if config is not None else ColorLutConfig()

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
            raise ColorLutSpecError(
                f"Refusing identical --json-out and --md-out paths: {validated_json_out}",
                findings=[
                    ColorLutFinding(
                        "io_and_strict_json",
                        "OUTPUT_COLLISION",
                        "--json-out",
                        "JSON and Markdown outputs cannot point to the same path.",
                    )
                ],
                exit_code=2,
            )

    spec_data, raw_sha, raw_bytes, resolved_in = read_json_spec_safe(
        spec_path,
        label="spec",
        allowed_root=allowed_root,
        max_bytes=cfg.max_bytes,
        max_depth=cfg.max_depth,
    )

    resolved_in_abs = os.path.abspath(os.fspath(resolved_in))
    for out_label, out_p in (("--json-out", validated_json_out), ("--md-out", validated_md_out)):
        if out_p is not None and os.path.realpath(os.fspath(out_p)) == resolved_in_abs:
            raise ColorLutSpecError(
                f"Refusing to overwrite input spec via {out_label}: {out_p}",
                findings=[
                    ColorLutFinding(
                        "io_and_strict_json",
                        "INPUT_OUTPUT_COLLISION",
                        out_label,
                        f"Cannot overwrite input file {out_p}.",
                    )
                ],
                exit_code=2,
            )

    report = validate_color_lut_spec(
        spec_data,
        profile=profile,
        max_luma_delta_ire=max_luma_delta_ire,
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
            raise ColorLutSpecError(
                str(exc),
                findings=[ColorLutFinding("io_and_strict_json", "OUTPUT_WRITE_ERROR", "--json-out", str(exc))],
                exit_code=2,
            ) from exc

    if validated_md_out is not None and report["verdict"] == "PASS":
        md_text = render_color_lut_markdown(report)
        try:
            preqc._atomic_write_text(validated_md_out, md_text, label="--md-out")
        except (ValueError, OSError) as exc:
            raise ColorLutSpecError(
                str(exc),
                findings=[ColorLutFinding("io_and_strict_json", "OUTPUT_WRITE_ERROR", "--md-out", str(exc))],
                exit_code=2,
            ) from exc

    return report


# ---------------------------------------------------------------------------
# CLI Wiring (`preqc color-luts`)
# ---------------------------------------------------------------------------


def add_color_lut_arguments(parser: argparse.ArgumentParser) -> None:
    """Attach canonical color-luts CLI flags to an argparse parser or subparser."""
    parser.add_argument(
        "spec_pos",
        metavar="spec.json",
        nargs="?",
        type=Path,
        default=None,
        help="Path to the Color LUT & Visual-Continuity Spec JSON (O_NOFOLLOW + O_NONBLOCK enforced).",
    )
    parser.add_argument(
        "--spec",
        "--pack",
        "--manifest",
        "--input",
        dest="spec_opt",
        type=Path,
        default=None,
        help="Alternative flag form for the input Color LUT Spec JSON.",
    )
    parser.add_argument(
        "--profile",
        choices=("rec709_sdr", "hdr10_pq", "hdr_hlg"),
        default=None,
        help="Target color profile (rec709_sdr | hdr10_pq | hdr_hlg); inferred from spec color_profile if omitted.",
    )
    parser.add_argument(
        "--max-luma-delta",
        type=float,
        default=None,
        help=f"Override adjacent shot luminance delta threshold in IRE (default: {DEFAULT_MAX_LUMA_DELTA_IRE}).",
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
        help="Optional output path for deterministic Markdown report (written on PASS; atomic, O_NOFOLLOW enforced).",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail (exit code 1) on advisory warnings in addition to hard gate violations.",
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
        help=f"Maximum input JSON spec size in bytes (default: {DEFAULT_MAX_BYTES}, max: {MAX_ALLOWED_BYTES}).",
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
    """Execute color-luts from parsed argparse arguments and return POSIX exit code."""
    try:
        if args.spec_pos is not None and args.spec_opt is not None:
            raise ColorLutSpecError(
                "Provide either positional <spec.json> or --spec/--pack/--manifest/--input, not both.",
                exit_code=2,
            )
        spec_path = args.spec_pos if args.spec_pos is not None else args.spec_opt
        if spec_path is None:
            raise ColorLutSpecError(
                "Missing input color LUT spec JSON path (<spec.json> or --spec).",
                exit_code=2,
            )

        cfg = ColorLutConfig(
            max_bytes=args.max_bytes,
            strict=bool(args.strict),
        )
        report = run_color_lut_spec(
            spec_path,
            profile=args.profile,
            max_luma_delta_ire=args.max_luma_delta,
            allowed_root=args.allowed_root,
            output_root=args.output_root,
            json_out=args.json_out,
            md_out=args.md_out,
            config=cfg,
            generated_at=args.generated_at,
        )
    except ColorLutSpecError as exc:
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
        f"[preqc:color-luts] verdict={summ['verdict']} "
        f"profile={summ['color_profile'] or 'unknown'} "
        f"luts={summ['lut_count']} shots={summ['shot_count']} "
        f"max_delta_ire={summ['max_observed_luma_delta_ire']} "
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
        prog="color-luts",
        description=(
            "Deterministic fail-closed Color-Grading & Visual-Continuity LUT/Palette Spec "
            "Validator (Canon v7.1) for The Neural Wars: Fractured Code."
        ),
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"{TOOL_NAME}-color-luts {TOOL_VERSION}",
    )
    add_color_lut_arguments(parser)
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
