#!/usr/bin/env python3
"""Deterministic Festival Dossier & Tech-Spec Pack Compiler (Canon v7.1).

Fail-closed festival submission packager for The Neural Wars (Book 1:
Fractured Code, Canon v7.1). Compiles verified shot/manifest inputs into
byte-for-byte deterministic JSON (`festival_dossier.json`) and Markdown
(`festival_dossier.md`) deliverables.

Enforced Fail-Closed Gates:
  1. Canon v7.1 compliance (Unicode NFC/NFKC/NFD, ZWSP/Cf, Cyrillic/Greek
     homoglyph folding): blocks Kora-as-sister / Kora Chen, store/marketplace
     names, exact launch dates / non-2027 years, investment/financial-return
     language, GoalChain/Solana/crypto/wallet leaks, pre-v7 legacy names,
     wrong pricing ($0.99 launch / $3.99 regular), and wrong chapter counts
     (15 chapters + epilogue).
  2. Explicit genuine Latin ASCII "Made with AI" disclosure required.
  3. Zero-AI-voice enforcement (rejects AI voice, TTS, voice cloning,
     synthetic narration, vendor engines, or `ai_voice: true`).
  4. Deterministic SHA-256 asset checksums inside allowed root (O_NOFOLLOW,
     regular-file verification, optional expected checksum verification).
  5. Strict Tech-Spec schema validation (`resolution.width/height` positive
     bounded ints, `fps` finite in [23.976, 120.0], `audio_lufs` finite in
     [-30.0, -6.0]; rejects booleans, strings, NaN, and Infinity).
  6. Strict finite JSON on both parse (`parse_constant`) and serialization
     (`allow_nan=False`, `sort_keys=True`).
  7. Symlink (target & ancestor parent directories via dir_fd + O_NOFOLLOW)
     and path-traversal (`..`, URL-encoded, absolute/URI, out-of-root)
     refusal on both inputs and outputs.
  8. Zero secrets (`sk-`, `ghp_`, `AKIA`, `BEGIN PRIVATE KEY`, `API_KEY=`,
     JWT/Bearer, etc.) and zero placeholder tokens (`TODO`, `TBD`, `FIXME`,
     `PLACEHOLDER`, `LOREM IPSUM`, `XXX`, `{{...}}`, `${...}`).

Exit codes (when invoked via CLI):
  0 = all gates passed and outputs written cleanly
  1 = fail-closed compliance/schema/checksum/canon/secret/placeholder failure
  2 = invalid CLI usage, missing files, invalid/non-finite JSON, symlink/traversal refusal, or I/O error
"""

from __future__ import annotations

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
import unicodedata
from pathlib import Path
from typing import Any, Mapping, Sequence
from urllib.parse import unquote

if __package__ in (None, ""):
    _pkg_parent = str(Path(__file__).resolve().parents[2])
    if _pkg_parent not in sys.path:
        sys.path.insert(0, _pkg_parent)
    from tools.neural_wars_pipeline import CANON_VERSION, canon_continuity_qc, canon_lint
    from tools.neural_wars_pipeline import visual_drift_preqc as preqc
else:
    from . import CANON_VERSION, canon_continuity_qc, canon_lint
    from . import visual_drift_preqc as preqc

TOOL_NAME = preqc.TOOL_NAME
TOOL_VERSION = preqc.TOOL_VERSION
SCHEMA_VERSION = "1.0.0"
BUNDLE_TYPE = "festival_dossier_tech_spec_pack"

DEFAULT_JSON_FILENAME = "festival_dossier.json"
DEFAULT_MD_FILENAME = "festival_dossier.md"

# Tech-Spec strict numeric bounds
MIN_RESOLUTION_WIDTH = 320
MAX_RESOLUTION_WIDTH = 8192
MIN_RESOLUTION_HEIGHT = 240
MAX_RESOLUTION_HEIGHT = 8192
MIN_FPS = 23.976
MAX_FPS = 120.0
MIN_AUDIO_LUFS = -30.0
MAX_AUDIO_LUFS = -6.0
MAX_RUNTIME_SECONDS = 86400.0
VALID_BIT_DEPTHS = frozenset({8, 10, 12, 16})
VALID_SAMPLE_RATES_HZ = frozenset({44100, 48000, 96000})

# Canon v7.1 structured invariants
CANON_CHAPTER_COUNT = 15
CANON_LAUNCH_PRICE_USD = 0.99
CANON_REGULAR_PRICE_USD = 3.99
CANON_RELEASE_YEAR = "2027"

_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_SHA256_CHUNK_SIZE = 65536
_SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_URI_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]{1,}:")
_UTC_ISO_TIMESTAMP_RE = re.compile(
    r"^(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})T"
    r"(?P<hour>\d{2}):(?P<minute>\d{2}):(?P<second>\d{2})"
    r"(?:\.(?P<frac>\d{1,6}))?"
    r"(?P<tz>Z|[+-]00:00)$"
)
_CHAPTER_ID_NUM_RE = re.compile(
    r"^(?:ch(?:apter)?|cap(?:itulo)?)[._\-\s]*0*(\d+)$",
    re.IGNORECASE,
)

# Allowed Zero-AI-Voice audio modes (muted, instrumental bed, captions-only, or Nico's human voice)
ALLOWED_AUDIO_MODES: frozenset[str] = frozenset({
    "muted",
    "bed",
    "instrumental",
    "instrumental_bed",
    "ambient",
    "nico_voice",
    "captions_only",
})

# Forbidden voice/TTS boolean or configuration keys anywhere in manifest
FORBIDDEN_VOICE_FLAG_KEYS: frozenset[str] = frozenset({
    "ai_voice",
    "ai_narration",
    "ai_voiceover",
    "ai_dubbing",
    "voiceover_ai",
    "tts",
    "tts_voice",
    "tts_engine",
    "tts_model",
    "tts_provider",
    "elevenlabs",
    "elevenlabs_voice",
    "elevenlabs_voice_id",
    "voice_clone",
    "voice_cloning",
    "cloned_voice",
    "cloned_narration",
    "synthetic_voice",
    "synthetic_narration",
    "synthetic_audio",
    "neural_tts",
    "speech_synthesis",
})

# Positive policy flags that MUST be strictly True when present
REQUIRED_TRUE_VOICE_POLICY_KEYS: frozenset[str] = frozenset({
    "zero_ai_voice",
    "no_ai_voice",
    "zero_ai_voice_verified",
    "human_voice_only",
})

VOICE_POLICY_META_KEYS: frozenset[str] = frozenset({
    "voice_mode",
    "voice_source",
    "voice_type",
    "voice_engine",
    "narrator_type",
    "narration_voice",
    "narration_mode",
    "audio_source",
    "voice",
})

# Extra single-token AI/TTS engine identifiers forbidden inside structured voice metadata keys
_AI_VOICE_META_TOKEN_RE = re.compile(
    r"(?:^|[\s_\-/:.])("
    r"neural|polly|xtts|rvc|fish[\s_\-]*audio|azure[\s_\-]*neural|"
    r"suno[\s_\-]*vocals?|ai[\s_\-]*dubbing|dubbing[\s_\-]*ai|wavenet"
    r")(?:$|[\s_\-/:.\d])",
    re.IGNORECASE,
)

# Strict AI voice / TTS / cloning / synthetic narration detection (applied to folded text)
_FORBIDDEN_AI_VOICE_PROSE_RE = re.compile(
    r"(?:^|[^a-z0-9])("
    r"ai[\s_-]+voices?"
    r"|ai[\s_-]+vocals?"
    r"|ai[\s_-]+narrat(?:ion|or)"
    r"|ai[\s_-]+voice[\s_-]*overs?"
    r"|ai[\s_-]+speech"
    r"|ai[\s_-]*generated[\s_-]+(?:voices?|vocals?|speech|narrat(?:ion|or)|voice[\s_-]*overs?|audio[\s_-]+voices?)"
    r"|tts"
    r"|text[\s_-]+to[\s_-]+speech"
    r"|synth(?:etic|esized)?[\s_-]+voices?"
    r"|synth(?:etic|esized)?[\s_-]+narrat(?:ion|or)"
    r"|synth(?:etic|esized)?[\s_-]+speech"
    r"|synth(?:etic|esized)?[\s_-]+voice[\s_-]*overs?"
    r"|neural[\s_-]+voices?"
    r"|neural[\s_-]+narrat(?:ion|or)"
    r"|neural[\s_-]+tts"
    r"|voices?[\s_-]+clon(?:e|ed|ing)"
    r"|clon(?:e|ed)[\s_-]+(?:voices?|narrat(?:ion|or))"
    r"|voices?[\s_-]+synthesis"
    r"|speech[\s_-]+synthesis"
    r"|computer[\s_-]*generated[\s_-]+voices?"
    r"|eleven[\s_-]*labs"
    r"|play[\s._-]*ht"
    r"|murf(?:[\s._-]*ai)?"
    r"|cartesia"
    r"|coqui(?:[\s_-]*tts)?"
    r"|bark[\s_-]*tts"
    r"|openai[\s_-]*tts"
    r"|wellsaid"
    r"|resemble[\s._-]*ai"
    r"|lovo[\s._-]*ai"
    r"|descript[\s_-]+overdub"
    r")(?=$|[^a-z0-9])",
    re.IGNORECASE,
)

# Anchored explicit negation prefix allowed ONLY in disclosure/policy prose (never in engine/mode fields)
_AI_VOICE_POLICY_NEGATION_RE = re.compile(
    r"(?:^|[\s(\[;,:./\-])(?:zero|no|without|never|excludes?|forbids?|prohibits?|free\s+of|non-?)\s+"
    r"(?:any\s+|use\s+of\s+)?$",
    re.IGNORECASE,
)

# Vendor/engine tokens that are ALWAYS forbidden even if negated in a voice/shot field
_AI_VOICE_VENDOR_RE = re.compile(
    r"\b(?:eleven[\s_-]*labs|play[\s._-]*ht|murf|cartesia|coqui|bark[\s_-]*tts|"
    r"openai[\s_-]*tts|wellsaid|resemble[\s._-]*ai|lovo[\s._-]*ai|descript[\s_-]+overdub)\b",
    re.IGNORECASE,
)

# Standalone wallet term (supplements canon_lint brand separation)
_WALLET_TERM_RE = re.compile(r"\bwallets?\b", re.IGNORECASE)

# Investment / financial-return language detector (applied to folded text)
_INVESTMENT_CLAIM_RE = re.compile(
    r"\b(?:"
    r"investment(?:s)?|investor(?:s)?|invest\s+(?:in|now|today|early)|"
    r"return\s+on\s+investment|roi|"
    r"(?:financial|guaranteed|projected|expected|annual|high)\s+(?:returns?|profits?)|"
    r"(?:financial|monetary)\s+upside|"
    r"crowd[\s\-]*invest(?:ing|ment)?|"
    r"pre[\s\-]*sale\s+(?:allocation|round|price|tokens?)|"
    r"profit[\s\-]*(?:share|sharing)|"
    r"revenue[\s\-]*(?:share|sharing)|rev[\s\-]*share|"
    r"royalty[\s\-]*(?:share|sharing|rights\s+sale)|"
    r"dividend(?:s)?|shareholder(?:s)?|"
    r"equity\s+(?:stake|crowdfunding|share|offering|round)|"
    r"passive\s+income|capital\s+gains?|financial\s+yield|annual\s+yield|"
    r"high[\s\-]+yield|yield\s+farming|apy|apr|"
    r"securities\s+offering|buy\s+shares|own\s+a\s+share\s+of\s+(?:the\s+)?profits?|"
    r"backers?\s+earn|earn\s+(?:returns?|profits?|dividends?|yield)|"
    r"token\s+sale|ico|ido|presale\s+token|"
    r"inversion(?:es)?|inversor(?:es|a|as)?|"
    r"(?:rendimiento|retorno)s?\s+financiero(?:s)?|"
    r"reparto\s+de\s+(?:ganancias|ingresos|beneficios)|"
    r"ingresos\s+pasivos"
    r")\b",
    re.IGNORECASE,
)

# Pragma bypass attempt detector (prevent sneaking canon-lint ignore directives into manifest)
_PRAGMA_BYPASS_RE = re.compile(r"canon[\s_-]*lint\s*:\s*ignore", re.IGNORECASE)

# Placeholder detectors
_TODO_UPPER_RE = re.compile(r"\bTODO\b")
_TODO_MARKED_RE = re.compile(
    r"(?:[\[(<]\s*todo\s*[\])>]|(?:^|[\s#/:])todo\s*:)",
    re.IGNORECASE,
)
_PLACEHOLDER_CI_RE = re.compile(
    r"\b(?:"
    r"TBD|TBC|FIXME|PLACEHOLDER|LOREM\s+IPSUM|XXX+|"
    r"YOUR_API_KEY|YOUR_SECRET_KEY|YOUR_SECRET|YOUR_ACCESS_KEY|"
    r"YOUR_TOKEN(?:_HERE)?|YOUR_PASSWORD|YOUR_PRIVATE_KEY|YOUR_KEY_HERE|"
    r"API_KEY_HERE|SECRET_HERE|TOKEN_HERE|"
    r"REPLACE_ME|REPLACE_THIS|CHANGEME|CHANGE_ME|INSERT_HERE|"
    r"(?:DUMMY|EXAMPLE|FAKE|TEST|SAMPLE)_API_KEY"
    r")\b",
    re.IGNORECASE,
)
_BRACKET_PLACEHOLDER_RE = re.compile(
    r"\{\{[^{}\n]*\}\}|\$\{[A-Za-z_][A-Za-z0-9_.-]*\}|"
    r"[<\[]\s*(?:INSERT|REPLACE|FILL\s+IN|TBD|TODO|FIXME|PLACEHOLDER|YOUR_[A-Z0-9_]+)\b[^>\]]*[>\]]",
    re.IGNORECASE,
)

# Secret detectors (checked on raw AND folded strings)
_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("OpenAI/Anthropic/Stripe-style sk- secret", re.compile(r"(?<![A-Za-z0-9])sk-(?:proj-|live-|test-|ant-)?[A-Za-z0-9_\-]{6,}")),
    ("Stripe live/test/webhook secret", re.compile(r"(?<![A-Za-z0-9])(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{8,}|(?<![A-Za-z0-9])whsec_[A-Za-z0-9]{8,}")),
    ("xAI / Grok API key", re.compile(r"(?<![A-Za-z0-9])xai-[A-Za-z0-9_\-]{8,}")),
    ("Groq / HuggingFace / GitLab API token", re.compile(r"(?<![A-Za-z0-9])(?:gsk_[A-Za-z0-9]{10,}|hf_[A-Za-z0-9]{10,}|glpat-[A-Za-z0-9_\-]{10,})")),
    ("SendGrid API key", re.compile(r"(?<![A-Za-z0-9])SG\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}")),
    ("GitHub personal/OAuth token", re.compile(r"(?<![A-Za-z0-9])(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_]{6,}")),
    ("GitHub fine-grained PAT", re.compile(r"(?<![A-Za-z0-9])github_pat_[A-Za-z0-9_]{8,}")),
    ("AWS Access Key ID", re.compile(r"(?<![A-Za-z0-9])(?:AKIA|ASIA)[0-9A-Z]{8,}")),
    ("Google API key", re.compile(r"(?<![A-Za-z0-9])AIza[0-9A-Za-z\-_]{16,}")),
    ("Slack token", re.compile(r"(?<![A-Za-z0-9])xox[baprs]-[0-9A-Za-z\-]{8,}")),
    ("PEM private key header", re.compile(r"BEGIN\s+(?:[A-Z0-9 ]+\s+)?PRIVATE\s+KEY", re.IGNORECASE)),
    ("Credentialed database/service URI", re.compile(r"\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqp)://[^:\s/@]+:[^@\s/]+@", re.IGNORECASE)),
    (
        "Credential assignment (API_KEY=/SECRET=/TOKEN=/PASSWORD=)",
        re.compile(
            r"\b(?:API_KEY|API_SECRET|SECRET_KEY|ACCESS_KEY|AUTH_TOKEN|ACCESS_TOKEN|"
            r"PRIVATE_KEY|CLIENT_SECRET|BEARER_TOKEN|AWS_SECRET_ACCESS_KEY|"
            r"DATABASE_URL)\s*[:=]\s*[^\s,;\"']*|"
            r"\b(?:PASSWORD|PASSWD)\s*[:=]\s*[^\s,;\"']+",
            re.IGNORECASE,
        ),
    ),
    ("Authorization Bearer credential", re.compile(r"\bAuthorization\s*:\s*Bearer\s+[A-Za-z0-9._\-]{8,}", re.IGNORECASE)),
    ("Raw Bearer token", re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{20,}")),
    ("JWT token", re.compile(r"(?<![A-Za-z0-9])eyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}")),
)

_FORBIDDEN_SECRET_KEY_NAMES: frozenset[str] = frozenset({
    "api_key",
    "apikey",
    "api_secret",
    "secret_key",
    "private_key",
    "access_key",
    "aws_secret_access_key",
    "auth_token",
    "access_token",
    "bearer_token",
    "client_secret",
    "database_url",
    "password",
    "passwd",
    "seed_phrase",
    "mnemonic",
})
_FORBIDDEN_SECRET_KEY_SUFFIXES: tuple[str, ...] = (
    "_api_key",
    "_apikey",
    "_api_secret",
    "_secret_key",
    "_private_key",
    "_access_key",
    "_access_token",
    "_auth_token",
    "_bearer_token",
    "_client_secret",
    "_password",
)

# Explicit structured canon keys
_EXPLICIT_LAUNCH_DATE_KEYS: frozenset[str] = frozenset({
    "launch_date",
    "release_date",
    "launch_year",
    "release_year",
    "publish_date",
    "pub_date",
    "target_launch",
    "target_release",
})
_EXPLICIT_CHAPTER_COUNT_KEYS: frozenset[str] = frozenset({
    "chapter_count",
    "total_chapters",
    "num_chapters",
    "chapters_count",
})
_EXPLICIT_LAUNCH_PRICE_KEYS: frozenset[str] = frozenset({
    "launch_price_usd",
    "launch_price",
})
_EXPLICIT_REGULAR_PRICE_KEYS: frozenset[str] = frozenset({
    "regular_price_usd",
    "regular_price",
})


# ---------------------------------------------------------------------------
# Exceptions & Violation Models
# ---------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class BundleViolation:
    """Single fail-closed compliance or validation violation."""

    gate: str
    code: str
    location: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {
            "gate": self.gate,
            "code": self.code,
            "location": self.location,
            "message": self.message,
        }


class FestivalBundleError(ValueError):
    """Fail-closed error raised when festival-bundle gates or security checks fail."""

    def __init__(
        self,
        message: str,
        *,
        violations: Sequence[BundleViolation] = (),
        exit_code: int = 1,
    ) -> None:
        super().__init__(message)
        self.violations: tuple[BundleViolation, ...] = tuple(violations)
        self.exit_code: int = int(exit_code)


# ---------------------------------------------------------------------------
# Low-level Security, Path & Strict JSON Helpers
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


def _canonical_float(val: float) -> float:
    return 0.0 if val == 0.0 else float(val)


def _parse_utc_iso_timestamp(raw_ts: Any) -> str:
    """Validate an explicit UTC ISO-8601 timestamp and canonicalize to 'YYYY-MM-DDTHH:MM:SS[.ffffff]Z'."""
    if not isinstance(raw_ts, str) or not raw_ts.strip():
        raise FestivalBundleError(
            "--generated-at must be a non-empty UTC ISO-8601 string (e.g. '2026-12-22T12:00:00Z').",
            violations=[
                BundleViolation(
                    "strict_finite_json",
                    "INVALID_GENERATED_AT",
                    "--generated-at",
                    "Must be a non-empty UTC ISO-8601 string.",
                )
            ],
            exit_code=2,
        )
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw_ts):
        raise FestivalBundleError(
            "--generated-at contains forbidden control characters.",
            violations=[
                BundleViolation(
                    "path_safety",
                    "INVALID_GENERATED_AT",
                    "--generated-at",
                    "Control characters forbidden.",
                )
            ],
            exit_code=2,
        )
    cleaned = raw_ts.strip()
    if not _UTC_ISO_TIMESTAMP_RE.match(cleaned):
        raise FestivalBundleError(
            f"--generated-at must be an explicit UTC ISO-8601 timestamp ending in 'Z' or '+00:00' (got {raw_ts!r}).",
            violations=[
                BundleViolation(
                    "strict_finite_json",
                    "INVALID_GENERATED_AT",
                    "--generated-at",
                    f"Expected UTC ISO-8601 timestamp (YYYY-MM-DDTHH:MM:SSZ), got {raw_ts!r}.",
                )
            ],
            exit_code=2,
        )
    iso_norm = cleaned[:-1] + "+00:00" if cleaned.endswith("Z") else cleaned
    try:
        parsed = datetime.datetime.fromisoformat(iso_norm)
    except ValueError as exc:
        raise FestivalBundleError(
            f"--generated-at is not a valid calendar UTC timestamp ({raw_ts!r}): {exc}",
            violations=[
                BundleViolation(
                    "strict_finite_json",
                    "INVALID_GENERATED_AT",
                    "--generated-at",
                    str(exc),
                )
            ],
            exit_code=2,
        ) from exc
    return parsed.astimezone(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def parse_json_strict(raw_text: str, label: str) -> Any:
    """Parse JSON strictly, rejecting NaN, Infinity, -Infinity, and duplicate object keys."""
    try:
        return json.loads(
            raw_text,
            parse_constant=_reject_non_finite_json,
            object_pairs_hook=_reject_duplicate_json_keys,
        )
    except (json.JSONDecodeError, ValueError) as exc:
        code = "DUPLICATE_JSON_KEY" if "Duplicate JSON object key" in str(exc) else "INVALID_OR_NON_FINITE_JSON"
        raise FestivalBundleError(
            f"Invalid or non-finite JSON ({label}): {exc}",
            violations=[
                BundleViolation(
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
        raise FestivalBundleError(
            f"Non-finite floating-point value(s) forbidden in JSON output: {', '.join(bad_paths)}",
            violations=[
                BundleViolation(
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


def compute_bundle_sha256(dossier: Mapping[str, Any]) -> str:
    """Compute canonical deterministic SHA-256 over dossier excluding `bundle_sha256`."""
    canonical_body = {k: v for k, v in dossier.items() if k != "bundle_sha256"}
    encoded = json.dumps(
        canonical_body,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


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
        raise FestivalBundleError(
            f"Refusing empty path for {label}",
            violations=[BundleViolation("path_safety", "EMPTY_PATH", label, "Path cannot be empty.")],
            exit_code=2,
        )
    decoded = _decode_iterative(raw)
    if (
        "\x00" in raw
        or "\x00" in decoded
        or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw)
        or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in decoded)
    ):
        raise FestivalBundleError(
            f"Refusing control/NUL characters in {label}: {raw!r}",
            violations=[BundleViolation("path_safety", "CONTROL_CHAR_PATH", label, f"Unsafe characters in {raw!r}")],
            exit_code=2,
        )
    if _URI_SCHEME_RE.match(raw) or _URI_SCHEME_RE.match(decoded):
        raise FestivalBundleError(
            f"Refusing URI scheme in {label}: {raw!r}",
            violations=[BundleViolation("path_safety", "URI_SCHEME_PATH", label, f"Forbidden URI scheme in {raw!r}")],
            exit_code=2,
        )
    raw_segs = re.split(r"[/\\]+", raw)
    dec_segs = re.split(r"[/\\]+", decoded)
    p = Path(raw)
    if ".." in p.parts or ".." in raw_segs or ".." in dec_segs:
        raise FestivalBundleError(
            f"Refusing path traversal ('..') for {label}: {raw!r}",
            violations=[BundleViolation("path_safety", "PATH_TRAVERSAL", label, f"Forbidden '..' segment in {raw!r}")],
            exit_code=2,
        )
    return p


def _validate_dir_chain_nofollow(path: Path, label: str) -> Path:
    """Verify every component of an existing directory is a real non-symlink directory."""
    safe_path = _reject_unsafe_path_syntax(path, label)
    if safe_path.is_symlink():
        raise FestivalBundleError(
            f"Refusing symlink for {label}: {safe_path}",
            violations=[BundleViolation("path_safety", "SYMLINK_REFUSED", label, f"Symlink refused: {safe_path}")],
            exit_code=2,
        )
    try:
        dir_fd = preqc._open_dir_chain_nofollow(safe_path, label, create=False)
    except ValueError as exc:
        raise FestivalBundleError(
            str(exc),
            violations=[BundleViolation("path_safety", "SYMLINK_PARENT_REFUSED", label, str(exc))],
            exit_code=2,
        ) from exc
    except OSError as exc:
        raise FestivalBundleError(
            f"Cannot open directory for {label} ({safe_path}): {exc}",
            violations=[BundleViolation("path_safety", "DIR_OPEN_ERROR", label, str(exc))],
            exit_code=2,
        ) from exc
    if dir_fd is None:
        raise FestivalBundleError(
            f"{label} directory not found: {safe_path}",
            violations=[BundleViolation("path_safety", "DIR_NOT_FOUND", label, f"Directory not found: {safe_path}")],
            exit_code=2,
        )
    try:
        st = os.fstat(dir_fd)
        if not stat.S_ISDIR(st.st_mode):
            raise FestivalBundleError(
                f"{label} is not a directory: {safe_path}",
                violations=[BundleViolation("path_safety", "NOT_A_DIRECTORY", label, str(safe_path))],
                exit_code=2,
            )
    finally:
        os.close(dir_fd)
    return safe_path.resolve(strict=True)


def _read_text_nofollow_chain(path: Path, label: str) -> str:
    """Read a UTF-8 regular file after validating EVERY parent component and leaf via O_NOFOLLOW."""
    safe_path = _reject_unsafe_path_syntax(path, label)
    if not safe_path.name or safe_path.name in (".", ".."):
        raise FestivalBundleError(
            f"Refusing invalid file path for {label}: {safe_path}",
            violations=[BundleViolation("path_safety", "INVALID_FILE_PATH", label, str(safe_path))],
            exit_code=2,
        )
    if safe_path.is_symlink():
        raise FestivalBundleError(
            f"Refusing symlink for {label}: {safe_path}",
            violations=[BundleViolation("path_safety", "SYMLINK_REFUSED", label, f"Symlink refused: {safe_path}")],
            exit_code=2,
        )
    try:
        parent_fd = preqc._open_dir_chain_nofollow(safe_path.parent, label, create=False)
    except ValueError as exc:
        raise FestivalBundleError(
            str(exc),
            violations=[BundleViolation("path_safety", "SYMLINK_PARENT_REFUSED", label, str(exc))],
            exit_code=2,
        ) from exc
    if parent_fd is None:
        raise FestivalBundleError(
            f"{label} not found: {safe_path}",
            violations=[BundleViolation("path_safety", "FILE_NOT_FOUND", label, f"Not found: {safe_path}")],
            exit_code=2,
        )
    fd: int | None = None
    try:
        try:
            fd = os.open(safe_path.name, os.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK, dir_fd=parent_fd)
        except FileNotFoundError as exc:
            raise FestivalBundleError(
                f"{label} not found: {safe_path}",
                violations=[BundleViolation("path_safety", "FILE_NOT_FOUND", label, f"Not found: {safe_path}")],
                exit_code=2,
            ) from exc
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise FestivalBundleError(
                    f"Refusing symlink for {label} (O_NOFOLLOW): {safe_path}",
                    violations=[BundleViolation("path_safety", "SYMLINK_REFUSED", label, str(safe_path))],
                    exit_code=2,
                ) from exc
            raise FestivalBundleError(
                f"Cannot open {label} ({safe_path}): {exc}",
                violations=[BundleViolation("path_safety", "FILE_OPEN_ERROR", label, str(exc))],
                exit_code=2,
            ) from exc

        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            os.close(fd)
            fd = None
            raise FestivalBundleError(
                f"Refusing non-regular file for {label}: {safe_path}",
                violations=[BundleViolation("path_safety", "NON_REGULAR_FILE", label, str(safe_path))],
                exit_code=2,
            )
        raw_fd = fd
        fd = None
        try:
            with os.fdopen(raw_fd, "r", encoding="utf-8-sig") as fh:
                return fh.read()
        except UnicodeDecodeError as exc:
            raise FestivalBundleError(
                f"Invalid UTF-8 text in {label} ({safe_path}): {exc}",
                violations=[BundleViolation("strict_finite_json", "INVALID_UTF8", label, str(exc))],
                exit_code=2,
            ) from exc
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
    """Validate an output file path against traversal, symlinks, parent symlinks, and output_root."""
    safe_dest = _reject_unsafe_path_syntax(dest, label)
    try:
        preqc._validate_output_path_nofollow(safe_dest, label)
    except ValueError as exc:
        raise FestivalBundleError(
            str(exc),
            violations=[BundleViolation("path_safety", "OUTPUT_SYMLINK_OR_INVALID", label, str(exc))],
            exit_code=2,
        ) from exc

    # Safe to canonicalize after _validate_output_path_nofollow proved zero symlinks in dest chain
    abs_dest = Path(os.path.realpath(os.fspath(safe_dest)))
    if output_root is not None:
        root_resolved = _validate_dir_chain_nofollow(output_root, "--output-root")
        if not abs_dest.is_relative_to(root_resolved):
            raise FestivalBundleError(
                f"Refusing out-of-root output path for {label}: {safe_dest} (allowed root: {root_resolved})",
                violations=[
                    BundleViolation(
                        gate="path_safety",
                        code="OUTPUT_OUT_OF_ROOT",
                        location=label,
                        message=f"Output {safe_dest} escapes allowed output root {root_resolved}.",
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
    """Validate an output directory path against traversal, symlinks, parent symlinks, and output_root."""
    safe_dir = _reject_unsafe_path_syntax(out_dir, label)
    if safe_dir.is_symlink():
        raise FestivalBundleError(
            f"Refusing symlink for {label}: {safe_dir}",
            violations=[BundleViolation("path_safety", "SYMLINK_REFUSED", label, str(safe_dir))],
            exit_code=2,
        )
    try:
        dir_fd = preqc._open_dir_chain_nofollow(safe_dir, label, create=False)
    except ValueError as exc:
        raise FestivalBundleError(
            str(exc),
            violations=[BundleViolation("path_safety", "SYMLINK_PARENT_REFUSED", label, str(exc))],
            exit_code=2,
        ) from exc
    if dir_fd is not None:
        try:
            st = os.fstat(dir_fd)
            if not stat.S_ISDIR(st.st_mode):
                raise FestivalBundleError(
                    f"Refusing non-directory target for {label}: {safe_dir}",
                    violations=[BundleViolation("path_safety", "NOT_A_DIRECTORY", label, str(safe_dir))],
                    exit_code=2,
                )
        finally:
            os.close(dir_fd)

    # Safe to canonicalize after _open_dir_chain_nofollow proved zero symlinks in out_dir chain
    abs_dir = Path(os.path.realpath(os.fspath(safe_dir)))
    if output_root is not None:
        root_resolved = _validate_dir_chain_nofollow(output_root, "--output-root")
        if not abs_dir.is_relative_to(root_resolved):
            raise FestivalBundleError(
                f"Refusing out-of-root output directory for {label}: {safe_dir} (allowed root: {root_resolved})",
                violations=[
                    BundleViolation(
                        gate="path_safety",
                        code="OUTPUT_OUT_OF_ROOT",
                        location=label,
                        message=f"Output directory {safe_dir} escapes allowed output root {root_resolved}.",
                    )
                ],
                exit_code=2,
            )
    return safe_dir


def _hash_relative_asset_in_root(
    asset_root: Path,
    raw_ref: Any,
    *,
    location: str,
) -> tuple[str, str, int, Path]:
    """Validate relative asset path strictly inside asset_root via dir_fd + O_NOFOLLOW and hash it.

    Returns (normalized_posix_relpath, sha256_hex, size_bytes, resolved_path).
    Raises FestivalBundleError with exit_code=2 for symlink/traversal/out-of-root escapes,
    or exit_code=1 for missing regular files.
    """
    if not isinstance(raw_ref, str) or not raw_ref.strip():
        raise FestivalBundleError(
            f"{location}: asset path must be a non-empty relative string (got {raw_ref!r})",
            violations=[BundleViolation("asset_checksums", "INVALID_ASSET_PATH", location, f"Invalid asset path {raw_ref!r}")],
            exit_code=1,
        )
    raw = raw_ref.strip()
    decoded = _decode_iterative(raw)
    if (
        "\x00" in raw
        or "\x00" in decoded
        or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw)
        or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in decoded)
    ):
        raise FestivalBundleError(
            f"{location}: asset path contains control/NUL characters: {raw!r}",
            violations=[BundleViolation("path_safety", "ASSET_PATH_CONTROL_CHAR", location, f"Unsafe characters in {raw!r}")],
            exit_code=2,
        )
    if _URI_SCHEME_RE.match(raw) or _URI_SCHEME_RE.match(decoded):
        raise FestivalBundleError(
            f"{location}: asset path uses forbidden URI scheme: {raw!r}",
            violations=[BundleViolation("path_safety", "ASSET_URI_SCHEME", location, f"Forbidden URI scheme: {raw!r}")],
            exit_code=2,
        )
    if (
        raw.startswith(("/", "\\", "~"))
        or decoded.startswith(("/", "\\", "~"))
        or re.match(r"^[A-Za-z]:", raw)
        or re.match(r"^[A-Za-z]:", decoded)
    ):
        raise FestivalBundleError(
            f"{location}: asset path must be relative to asset root (got absolute path {raw!r})",
            violations=[BundleViolation("path_safety", "ASSET_ABSOLUTE_PATH", location, f"Forbidden absolute path: {raw!r}")],
            exit_code=2,
        )
    raw_segs = re.split(r"[/\\]+", raw)
    dec_segs = re.split(r"[/\\]+", decoded)
    if ".." in raw_segs or ".." in dec_segs:
        raise FestivalBundleError(
            f"{location}: asset path uses forbidden path traversal ('..'): {raw!r}",
            violations=[BundleViolation("path_safety", "ASSET_PATH_TRAVERSAL", location, f"Forbidden '..' in {raw!r}")],
            exit_code=2,
        )
    if "\\" in raw or "\\" in decoded:
        raise FestivalBundleError(
            f"{location}: asset path must use POSIX '/' separators (backslash forbidden): {raw!r}",
            violations=[BundleViolation("path_safety", "ASSET_BACKSLASH_PATH", location, f"Backslash forbidden in {raw!r}")],
            exit_code=2,
        )
    rel_parts = [p for p in raw_segs if p and p != "."]
    if not rel_parts:
        raise FestivalBundleError(
            f"{location}: asset path resolves to directory root: {raw!r}",
            violations=[BundleViolation("path_safety", "ASSET_ROOT_REF", location, f"Invalid asset path: {raw!r}")],
            exit_code=2,
        )

    root_resolved = _validate_dir_chain_nofollow(asset_root, "--asset-root")
    cur_fd = os.open(os.fspath(root_resolved), os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW)
    walked_parts: list[str] = []
    file_fd: int | None = None
    try:
        for part in rel_parts[:-1]:
            walked_parts.append(part)
            try:
                next_fd = os.open(
                    part,
                    os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW,
                    dir_fd=cur_fd,
                )
            except FileNotFoundError as exc:
                raise FestivalBundleError(
                    f"{location}: referenced asset directory not found: {'/'.join(rel_parts)}",
                    violations=[
                        BundleViolation(
                            "asset_checksums",
                            "ASSET_MISSING",
                            location,
                            f"Referenced asset not found inside root: {'/'.join(rel_parts)}",
                        )
                    ],
                    exit_code=1,
                ) from exc
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                    try:
                        st = os.lstat(part, dir_fd=cur_fd)
                        if stat.S_ISLNK(st.st_mode):
                            raise FestivalBundleError(
                                f"{location}: refusing symlink ancestor directory in asset path: {'/'.join(walked_parts)}",
                                violations=[
                                    BundleViolation(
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
                    raise FestivalBundleError(
                        f"{location}: non-directory ancestor in asset path: {'/'.join(walked_parts)}",
                        violations=[
                            BundleViolation(
                                "path_safety",
                                "ASSET_NON_DIR_PARENT",
                                location,
                                f"Non-directory ancestor: {'/'.join(walked_parts)}",
                            )
                        ],
                        exit_code=2,
                    ) from exc
                raise FestivalBundleError(
                    f"{location}: cannot traverse asset path {'/'.join(walked_parts)}: {exc}",
                    violations=[BundleViolation("path_safety", "ASSET_OPEN_ERROR", location, str(exc))],
                    exit_code=2,
                ) from exc
            os.close(cur_fd)
            cur_fd = next_fd

        leaf = rel_parts[-1]
        try:
            file_fd = os.open(leaf, os.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK, dir_fd=cur_fd)
        except FileNotFoundError as exc:
            raise FestivalBundleError(
                f"{location}: referenced asset file not found: {'/'.join(rel_parts)}",
                violations=[
                    BundleViolation(
                        "asset_checksums",
                        "ASSET_MISSING",
                        location,
                        f"Referenced asset file not found: {'/'.join(rel_parts)}",
                    )
                ],
                exit_code=1,
            ) from exc
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise FestivalBundleError(
                    f"{location}: refusing symlink asset file (O_NOFOLLOW): {'/'.join(rel_parts)}",
                    violations=[
                        BundleViolation(
                            "path_safety",
                            "ASSET_SYMLINK_REFUSED",
                            location,
                            f"Symlink asset refused: {'/'.join(rel_parts)}",
                        )
                    ],
                    exit_code=2,
                ) from exc
            raise FestivalBundleError(
                f"{location}: cannot open asset {'/'.join(rel_parts)}: {exc}",
                violations=[BundleViolation("path_safety", "ASSET_OPEN_ERROR", location, str(exc))],
                exit_code=2,
            ) from exc

        st = os.fstat(file_fd)
        if not stat.S_ISREG(st.st_mode):
            raise FestivalBundleError(
                f"{location}: refusing non-regular asset file: {'/'.join(rel_parts)}",
                violations=[
                    BundleViolation(
                        "path_safety",
                        "ASSET_NON_REGULAR",
                        location,
                        f"Asset is not a regular file: {'/'.join(rel_parts)}",
                    )
                ],
                exit_code=2,
            )

        target_path = root_resolved.joinpath(*rel_parts)
        resolved = target_path.resolve(strict=True)
        if not resolved.is_relative_to(root_resolved):
            raise FestivalBundleError(
                f"{location}: asset escapes allowed root ({root_resolved}): {resolved}",
                violations=[
                    BundleViolation(
                        "path_safety",
                        "ASSET_OUT_OF_ROOT",
                        location,
                        f"Asset escapes allowed root: {'/'.join(rel_parts)}",
                    )
                ],
                exit_code=2,
            )
        st_resolved = os.stat(resolved)
        if (st.st_dev, st.st_ino) != (st_resolved.st_dev, st_resolved.st_ino):
            raise FestivalBundleError(
                f"{location}: concurrent path modification detected while opening asset: {'/'.join(rel_parts)}",
                violations=[
                    BundleViolation(
                        "path_safety",
                        "ASSET_RACE_DETECTED",
                        location,
                        f"Inode mismatch detected for {'/'.join(rel_parts)}",
                    )
                ],
                exit_code=2,
            )

        # Hash directly from the verified O_NOFOLLOW file descriptor
        hasher = hashlib.sha256()
        total_bytes = 0
        while True:
            chunk = os.read(file_fd, _SHA256_CHUNK_SIZE)
            if not chunk:
                break
            hasher.update(chunk)
            total_bytes += len(chunk)

        norm_rel = "/".join(rel_parts)
        return norm_rel, hasher.hexdigest(), total_bytes, resolved
    finally:
        if file_fd is not None:
            try:
                os.close(file_fd)
            except OSError:
                pass
        os.close(cur_fd)


# ---------------------------------------------------------------------------
# Recursive Traversal & Gate Validators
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


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_strict_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _check_strict_finite_json_in_memory(obj: Any, violations: list[BundleViolation]) -> None:
    for bad_path in preqc._find_non_finite_paths(obj):
        violations.append(
            BundleViolation(
                gate="strict_finite_json",
                code="NON_FINITE_NUMBER",
                location=bad_path,
                message="Non-finite float (NaN / Infinity / -Infinity) is forbidden.",
            )
        )


def _check_secrets_and_placeholders(
    manifest: Mapping[str, Any],
    violations: list[BundleViolation],
    *,
    extra_strings: Sequence[tuple[str, str]] = (),
) -> None:
    """Gate 8: Reject placeholder tokens and secret-like keys/values across all fields."""
    # Check JSON key names for explicit secret keys or placeholder keys
    for kv_path, key_name, val in _iter_kv(manifest):
        folded_key = preqc.fold_canon_confusables(key_name).strip().lower()
        if folded_key in _FORBIDDEN_SECRET_KEY_NAMES and val not in (None, "", False):
            violations.append(
                BundleViolation(
                    gate="zero_secrets_and_placeholders",
                    code="SECRET_KEY_FORBIDDEN",
                    location=kv_path,
                    message=f"Secret-like field {key_name!r} is forbidden in festival dossier manifests.",
                )
            )

    all_strings = list(_iter_strings(manifest)) + list(extra_strings)
    for loc, raw_val in all_strings:
        if not raw_val:
            continue
        folded = preqc.fold_canon_confusables(raw_val)

        # Secret patterns (check both raw and folded to defeat homoglyph/ZWSP evasion)
        secret_hit = False
        for desc, pat in _SECRET_PATTERNS:
            if pat.search(raw_val) or pat.search(folded):
                violations.append(
                    BundleViolation(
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

        # Placeholders
        m_ph = _PLACEHOLDER_CI_RE.search(folded)
        if m_ph:
            violations.append(
                BundleViolation(
                    gate="zero_secrets_and_placeholders",
                    code="PLACEHOLDER_DETECTED",
                    location=loc,
                    message=f"Unresolved placeholder token {m_ph.group(0)!r} is forbidden.",
                )
            )
            continue

        m_todo = _TODO_UPPER_RE.search(folded) or _TODO_MARKED_RE.search(folded)
        if m_todo:
            violations.append(
                BundleViolation(
                    gate="zero_secrets_and_placeholders",
                    code="PLACEHOLDER_DETECTED",
                    location=loc,
                    message=f"Unresolved TODO marker {m_todo.group(0)!r} is forbidden.",
                )
            )
            continue

        m_br = _BRACKET_PLACEHOLDER_RE.search(folded)
        if m_br:
            violations.append(
                BundleViolation(
                    gate="zero_secrets_and_placeholders",
                    code="PLACEHOLDER_DETECTED",
                    location=loc,
                    message=f"Unresolved template placeholder {m_br.group(0)!r} is forbidden.",
                )
            )


def _check_canon_v7_1_compliance(
    manifest: Mapping[str, Any],
    violations: list[BundleViolation],
) -> None:
    """Gate 1: Strict Canon v7.1 & public-copy compliance with confusable folding."""
    # 1a. Canon version field if explicitly supplied
    raw_cv = manifest.get("canon_version")
    if raw_cv is not None:
        if not isinstance(raw_cv, str) or preqc.fold_canon_confusables(raw_cv).strip().lower() != "v7.1":
            violations.append(
                BundleViolation(
                    gate="canon_v7_1",
                    code="CANON_VERSION_MISMATCH",
                    location="$.canon_version",
                    message=f"canon_version must be 'v7.1' (got {raw_cv!r}).",
                )
            )

    # 1b. Structured numeric/canon metadata fields
    book_info = manifest.get("book_info")
    if book_info is not None:
        if not isinstance(book_info, Mapping):
            violations.append(
                BundleViolation(
                    gate="canon_v7_1",
                    code="INVALID_BOOK_INFO",
                    location="$.book_info",
                    message="book_info must be a JSON object.",
                )
            )
        else:
            if "chapters" in book_info:
                ch_val = book_info["chapters"]
                if not _is_strict_int(ch_val) or ch_val != CANON_CHAPTER_COUNT:
                    violations.append(
                        BundleViolation(
                            gate="canon_v7_1",
                            code="CANON_CHAPTER_COUNT_DRIFT",
                            location="$.book_info.chapters",
                            message=f"Canon v7.1 requires exactly {CANON_CHAPTER_COUNT} chapters (got {ch_val!r}).",
                        )
                    )
            if "epilogue" in book_info:
                if book_info["epilogue"] is not True:
                    violations.append(
                        BundleViolation(
                            gate="canon_v7_1",
                            code="CANON_EPILOGUE_DRIFT",
                            location="$.book_info.epilogue",
                            message=f"Canon v7.1 requires epilogue=true (got {book_info['epilogue']!r}).",
                        )
                    )
            for lp_key in ("launch_price_usd", "launch_price"):
                if lp_key in book_info:
                    lp = book_info[lp_key]
                    if not _is_strict_finite_number(lp) or abs(float(lp) - CANON_LAUNCH_PRICE_USD) > 1e-6:
                        violations.append(
                            BundleViolation(
                                gate="canon_v7_1",
                                code="CANON_PRICING_DRIFT",
                                location=f"$.book_info.{lp_key}",
                                message=f"Canon v7.1 launch price must be ${CANON_LAUNCH_PRICE_USD:.2f} (got {lp!r}).",
                            )
                        )
            for rp_key in ("regular_price_usd", "regular_price"):
                if rp_key in book_info:
                    rp = book_info[rp_key]
                    if not _is_strict_finite_number(rp) or abs(float(rp) - CANON_REGULAR_PRICE_USD) > 1e-6:
                        violations.append(
                            BundleViolation(
                                gate="canon_v7_1",
                                code="CANON_PRICING_DRIFT",
                                location=f"$.book_info.{rp_key}",
                                message=f"Canon v7.1 regular price must be ${CANON_REGULAR_PRICE_USD:.2f} (got {rp!r}).",
                            )
                        )

    # Check structured chapter count and launch-date keys anywhere in manifest
    for kv_path, key_name, val in _iter_kv(manifest):
        k_low = preqc.fold_canon_confusables(key_name).strip().lower()
        if kv_path == "$.book_info.chapters":
            continue
        if k_low in _EXPLICIT_CHAPTER_COUNT_KEYS or k_low == "chapters":
            if isinstance(val, Sequence) and not isinstance(val, (str, bytes)):
                if len(val) != CANON_CHAPTER_COUNT:
                    violations.append(
                        BundleViolation(
                            gate="canon_v7_1",
                            code="CANON_CHAPTER_COUNT_DRIFT",
                            location=kv_path,
                            message=f"Canon v7.1 requires exactly {CANON_CHAPTER_COUNT} chapters (got list of {len(val)}).",
                        )
                    )
            elif not _is_strict_int(val) or val != CANON_CHAPTER_COUNT:
                violations.append(
                    BundleViolation(
                        gate="canon_v7_1",
                        code="CANON_CHAPTER_COUNT_DRIFT",
                        location=kv_path,
                        message=f"Canon v7.1 requires exactly {CANON_CHAPTER_COUNT} chapters (got {val!r}).",
                    )
                )
        if k_low in _EXPLICIT_LAUNCH_DATE_KEYS:
            if isinstance(val, bool):
                violations.append(
                    BundleViolation(
                        gate="canon_v7_1",
                        code="EXACT_LAUNCH_DATE",
                        location=kv_path,
                        message=f"Launch/release year must be '2027' only (got {val!r}).",
                    )
                )
            elif isinstance(val, int):
                if val != 2027:
                    violations.append(
                        BundleViolation(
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
                        BundleViolation(
                            gate="canon_v7_1",
                            code="EXACT_LAUNCH_DATE",
                            location=kv_path,
                            message=f"Public launch date/year must be '2027' only (got {val!r}).",
                        )
                    )
            elif val is not None:
                violations.append(
                    BundleViolation(
                        gate="canon_v7_1",
                        code="EXACT_LAUNCH_DATE",
                        location=kv_path,
                        message=f"Launch/release year must be '2027' only (got {val!r}).",
                    )
                )

    # 1c. Per-string Canon v7.1 audit (using canon_lint + hardened confusable checks)
    rule_code_map = {
        "CANON-KORA-RELATION": "KORA_SISTER_DRIFT",
        "CANON-NO-EXACT-DATE": "EXACT_LAUNCH_DATE",
        "CANON-NO-STORE-NAMES": "STORE_NAME_LEAK",
        "CANON-BRAND-SEPARATION": "BRAND_SEPARATION_LEAK",
        "CANON-LEGACY-NAMES": "LEGACY_CANON_NAME",
        "CANON-PRICING": "CANON_PRICING_DRIFT",
        "CANON-CHAPTER-COUNT": "CANON_CHAPTER_COUNT_DRIFT",
    }

    for loc, raw_val in _iter_strings(manifest):
        if not raw_val.strip():
            continue
        folded = preqc.fold_canon_confusables(raw_val)

        # Block ignore-pragma injection attempts
        if _PRAGMA_BYPASS_RE.search(folded):
            violations.append(
                BundleViolation(
                    gate="canon_v7_1",
                    code="PRAGMA_BYPASS_FORBIDDEN",
                    location=loc,
                    message="canon-lint ignore pragmas are forbidden inside festival dossier manifests.",
                )
            )
            continue

        # Skip checksum hex strings from date/text heuristics
        key_leaf = loc.rsplit(".", 1)[-1].lower()
        if key_leaf in ("sha256", "expected_sha256", "bundle_sha256", "pack_sha256") and _SHA256_HEX_RE.match(raw_val.strip()):
            continue

        # Run canon_lint book-public rules (handles homoglyphs, ZWSP, NFKC/NFD, Kora, dates, stores, brand, legacy, pricing)
        seen_field_codes: set[tuple[str, str]] = set()
        for finding in canon_lint.lint_text(
            raw_val,
            file_label=loc,
            profile="book-public",
            require_ai_disclosure=False,
        ):
            mapped_code = rule_code_map.get(finding.rule_id)
            if mapped_code:
                sig = (mapped_code, finding.match.lower())
                if sig not in seen_field_codes:
                    seen_field_codes.add(sig)
                    violations.append(
                        BundleViolation(
                            gate="canon_v7_1",
                            code=mapped_code,
                            location=loc,
                            message=finding.message,
                        )
                    )

        # Extra Kora Chen & reverse brother checks on folded text
        for m_kc in canon_continuity_qc.KORA_CHEN_RE.finditer(folded):
            pre_win = folded[max(0, m_kc.start() - 48) : m_kc.start()]
            if not canon_continuity_qc.KORA_NAME_NEGATION_RE.search(pre_win):
                violations.append(
                    BundleViolation(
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
                if ("KORA_SISTER_DRIFT", m_kb.group(0).lower()) not in seen_field_codes:
                    violations.append(
                        BundleViolation(
                            gate="canon_v7_1",
                            code="KORA_SISTER_DRIFT",
                            location=loc,
                            message="Kora Vega is Mileo Chen's partner, never his sibling.",
                        )
                    )
                break

        # Extra launch-date patterns (covers 2025, H1/H2, early/late 2026, etc.)
        if not any(code == "EXACT_LAUNCH_DATE" for code, _ in seen_field_codes):
            for dpat in canon_continuity_qc.LAUNCH_DATE_PATTERNS:
                m_date = dpat.search(folded)
                if m_date:
                    violations.append(
                        BundleViolation(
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

        # Extra brand-separation & standalone wallet check
        if not any(code == "BRAND_SEPARATION_LEAK" for code, _ in seen_field_codes):
            m_brand = canon_continuity_qc.EXTRA_BRAND_SEPARATION_CI_RE.search(folded) or _WALLET_TERM_RE.search(folded)
            if m_brand:
                violations.append(
                    BundleViolation(
                        gate="canon_v7_1",
                        code="BRAND_SEPARATION_LEAK",
                        location=loc,
                        message=(
                            f"Strict brand-separation violation ({m_brand.group(0)!r}): "
                            "film/book festival copy must contain zero crypto/web3/wallet/GoalChain/Solana references."
                        ),
                    )
                )

        # Investment / financial-return language check (fail-closed)
        m_inv = _INVESTMENT_CLAIM_RE.search(folded)
        if m_inv:
            violations.append(
                BundleViolation(
                    gate="canon_v7_1",
                    code="INVESTMENT_LANGUAGE_FORBIDDEN",
                    location=loc,
                    message=(
                        f"Investment / financial-return language ({m_inv.group(0)!r}) "
                        "is strictly forbidden in festival & book copy."
                    ),
                )
            )

        # Wrong chapter count / Chapter 16+ / Epilogue drift (even without 'Fractured Code' in the same field)
        if not any(code == "CANON_CHAPTER_COUNT_DRIFT" for code, _ in seen_field_codes):
            m_ch_overflow = canon_continuity_qc.CHAPTER_OVERFLOW_RE.search(folded)
            if m_ch_overflow:
                violations.append(
                    BundleViolation(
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
                        BundleViolation(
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
                        cnt = int(raw_cnt) if raw_cnt.isdigit() else canon_continuity_qc._WORD_NUM_MAP.get(raw_cnt, -1)
                        if cnt == CANON_CHAPTER_COUNT or cnt < 0:
                            continue
                        pre_ctx = folded[max(0, m_ch.start() - 40) : m_ch.start()]
                        if cnt >= 5 or canon_continuity_qc.CHAPTER_TOTAL_CONTEXT_RE.search(pre_ctx):
                            violations.append(
                                BundleViolation(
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

    # 1d. Cross-field Kora-as-sister check across combined project & per-shot prose
    def _check_cross_field_kora(joined_text: str, loc: str) -> None:
        if not joined_text.strip():
            return
        if any(v.code == "KORA_SISTER_DRIFT" for v in violations):
            return
        for finding in canon_lint.lint_text(
            joined_text,
            file_label=loc,
            profile="book-public",
            require_ai_disclosure=False,
        ):
            if finding.rule_id == "CANON-KORA-RELATION":
                violations.append(
                    BundleViolation(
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

    raw_shots = manifest.get("shots")
    if isinstance(raw_shots, Sequence) and not isinstance(raw_shots, (str, bytes)):
        for idx, shot in enumerate(raw_shots):
            if not isinstance(shot, Mapping):
                continue
            shot_bits = [
                str(shot.get(k) or "").strip()
                for k in ("title", "caption", "notes", "description", "shot_action")
                if isinstance(shot.get(k), str) and str(shot.get(k)).strip()
            ]
            if shot_bits:
                _check_cross_field_kora(" ".join(shot_bits), f"$.shots[{idx}]")


def _check_made_with_ai_disclosure(
    manifest: Mapping[str, Any],
    violations: list[BundleViolation],
) -> dict[str, Any]:
    """Gate 2: Require genuine Latin ASCII 'Made with AI' disclosure (blocks spoofing)."""
    # Fail closed if any top-level or nested made_with_ai / ai_disclosure_badge flag is explicitly non-True
    if "made_with_ai" in manifest and manifest["made_with_ai"] is not True:
        violations.append(
            BundleViolation(
                gate="made_with_ai_disclosure",
                code="MADE_WITH_AI_DISABLED",
                location="$.made_with_ai",
                message=f"made_with_ai must be boolean true (got {manifest['made_with_ai']!r}).",
            )
        )
    if "ai_disclosure_badge" in manifest and manifest["ai_disclosure_badge"] is not True:
        violations.append(
            BundleViolation(
                gate="made_with_ai_disclosure",
                code="MADE_WITH_AI_DISABLED",
                location="$.ai_disclosure_badge",
                message=f"ai_disclosure_badge must be boolean true (got {manifest['ai_disclosure_badge']!r}).",
            )
        )

    candidates: list[tuple[str, Any]] = []
    if "ai_disclosure" in manifest:
        candidates.append(("$.ai_disclosure", manifest["ai_disclosure"]))

    disc = manifest.get("disclosure")
    if isinstance(disc, Mapping):
        if "made_with_ai" in disc and disc["made_with_ai"] is not True:
            violations.append(
                BundleViolation(
                    gate="made_with_ai_disclosure",
                    code="MADE_WITH_AI_DISABLED",
                    location="$.disclosure.made_with_ai",
                    message=f"disclosure.made_with_ai must be boolean true (got {disc['made_with_ai']!r}).",
                )
            )
        for subk in ("statement", "text", "label", "notice", "ai_disclosure"):
            if subk in disc:
                candidates.append((f"$.disclosure.{subk}", disc[subk]))
    elif disc is not None:
        candidates.append(("$.disclosure", disc))

    proj = manifest.get("project")
    if isinstance(proj, Mapping):
        for subk in ("ai_disclosure", "disclosure"):
            if subk in proj:
                val = proj[subk]
                if isinstance(val, Mapping):
                    if "made_with_ai" in val and val["made_with_ai"] is not True:
                        violations.append(
                            BundleViolation(
                                gate="made_with_ai_disclosure",
                                code="MADE_WITH_AI_DISABLED",
                                location=f"$.project.{subk}.made_with_ai",
                                message=f"made_with_ai must be boolean true (got {val['made_with_ai']!r}).",
                            )
                        )
                    for inner_k in ("statement", "text", "label", "notice"):
                        if inner_k in val:
                            candidates.append((f"$.project.{subk}.{inner_k}", val[inner_k]))
                else:
                    candidates.append((f"$.project.{subk}", val))

    # Also fail closed if any shot explicitly disables ai_disclosure_badge / made_with_ai
    shots = manifest.get("shots")
    if isinstance(shots, Sequence) and not isinstance(shots, (str, bytes)):
        for idx, shot in enumerate(shots):
            if not isinstance(shot, Mapping):
                continue
            for flag_k in ("ai_disclosure_badge", "made_with_ai"):
                if flag_k in shot and shot[flag_k] is not True:
                    violations.append(
                        BundleViolation(
                            gate="made_with_ai_disclosure",
                            code="SHOT_MADE_WITH_AI_DISABLED",
                            location=f"$.shots[{idx}].{flag_k}",
                            message=f"Shot {flag_k} must be boolean true when present (got {shot[flag_k]!r}).",
                        )
                    )

    verified_statement = ""
    for _loc, val in candidates:
        if isinstance(val, str) and preqc.has_genuine_made_with_ai_disclosure(val):
            verified_statement = val.strip()
            break

    if not verified_statement:
        violations.append(
            BundleViolation(
                gate="made_with_ai_disclosure",
                code="MISSING_MADE_WITH_AI_DISCLOSURE",
                location="$.disclosure",
                message=(
                    "Explicit genuine Latin ASCII 'Made with AI' disclosure statement is required "
                    "in project/dossier metadata (e.g. disclosure.statement or ai_disclosure)."
                ),
            )
        )

    return {
        "made_with_ai": bool(verified_statement) and not any(v.gate == "made_with_ai_disclosure" for v in violations),
        "statement": verified_statement,
        "verified": bool(verified_statement) and not any(v.gate == "made_with_ai_disclosure" for v in violations),
    }


def _check_zero_ai_voice(
    manifest: Mapping[str, Any],
    violations: list[BundleViolation],
) -> dict[str, Any]:
    """Gate 3: Fail closed if any voice/audio metadata or shot text indicates AI voice/TTS/cloning."""
    # 3a. Forbidden flag keys anywhere in manifest
    for kv_path, key_name, val in _iter_kv(manifest):
        k_low = preqc.fold_canon_confusables(key_name).strip().lower()
        if k_low in FORBIDDEN_VOICE_FLAG_KEYS and preqc._is_truthy_forbidden_flag(val):
            violations.append(
                BundleViolation(
                    gate="zero_ai_voice",
                    code="AI_VOICE_FLAG_ENABLED",
                    location=kv_path,
                    message=f"Forbidden AI voice / TTS field enabled: {key_name}={val!r}.",
                )
            )
        elif k_low in VOICE_POLICY_META_KEYS and val is not None:
            if not isinstance(val, str):
                violations.append(
                    BundleViolation(
                        gate="zero_ai_voice",
                        code="INVALID_VOICE_METADATA",
                        location=kv_path,
                        message=f"Voice metadata field {key_name!r} must be a string (got {type(val).__name__}).",
                    )
                )
            else:
                folded_v = preqc.fold_canon_confusables(val).strip()
                if folded_v:
                    m_v = _FORBIDDEN_AI_VOICE_PROSE_RE.search(folded_v) or canon_continuity_qc.SYNTHETIC_VOICE_RE.search(folded_v)
                    if m_v:
                        # In structured voice_type / voice_source / voice_engine fields, NEVER allow AI/TTS terms
                        # Allow explicit "zero AI voice" only in free-text policy field named voice_policy
                        violations.append(
                            BundleViolation(
                                gate="zero_ai_voice",
                                code="AI_VOICE_METADATA_FORBIDDEN",
                                location=kv_path,
                                message=f"Forbidden AI voice / TTS value in {key_name}: {val!r}.",
                            )
                        )

    # 3b. Validate top-level audio object and mode (if provided)
    audio_obj = manifest.get("audio")
    resolved_audio_mode = "muted"
    voice_policy = "Zero AI Voice — muted, instrumental bed, captions-first, or Nico Pez human voice only."
    if audio_obj is not None:
        if not isinstance(audio_obj, Mapping):
            violations.append(
                BundleViolation(
                    gate="zero_ai_voice",
                    code="INVALID_AUDIO_OBJECT",
                    location="$.audio",
                    message="audio metadata must be a JSON object.",
                )
            )
        else:
            if "mode" in audio_obj or "audio_mode" in audio_obj:
                raw_mode = audio_obj.get("mode", audio_obj.get("audio_mode"))
                if not isinstance(raw_mode, str) or not raw_mode.strip():
                    violations.append(
                        BundleViolation(
                            gate="zero_ai_voice",
                            code="INVALID_AUDIO_MODE",
                            location="$.audio.mode",
                            message=f"audio.mode must be a non-empty allowed Zero-AI-Voice string (got {raw_mode!r}).",
                        )
                    )
                else:
                    norm_mode = preqc.fold_canon_confusables(raw_mode).strip().lower()
                    if _FORBIDDEN_AI_VOICE_PROSE_RE.search(norm_mode) or norm_mode not in ALLOWED_AUDIO_MODES:
                        violations.append(
                            BundleViolation(
                                gate="zero_ai_voice",
                                code="DISALLOWED_AUDIO_MODE",
                                location="$.audio.mode",
                                message=(
                                    f"Disallowed audio.mode {raw_mode!r}; allowed Zero-AI-Voice modes: "
                                    f"{', '.join(sorted(ALLOWED_AUDIO_MODES))}."
                                ),
                            )
                        )
                    else:
                        resolved_audio_mode = norm_mode
            if isinstance(audio_obj.get("voice_policy"), str) and audio_obj["voice_policy"].strip():
                voice_policy = audio_obj["voice_policy"].strip()
    elif "audio_mode" in manifest:
        raw_mode = manifest["audio_mode"]
        if not isinstance(raw_mode, str) or preqc.fold_canon_confusables(raw_mode).strip().lower() not in ALLOWED_AUDIO_MODES:
            violations.append(
                BundleViolation(
                    gate="zero_ai_voice",
                    code="DISALLOWED_AUDIO_MODE",
                    location="$.audio_mode",
                    message=f"Disallowed audio_mode {raw_mode!r}.",
                )
            )
        else:
            resolved_audio_mode = preqc.fold_canon_confusables(raw_mode).strip().lower()

    # 3c. Validate per-shot audio_mode if present
    shots = manifest.get("shots")
    if isinstance(shots, Sequence) and not isinstance(shots, (str, bytes)):
        for idx, shot in enumerate(shots):
            if not isinstance(shot, Mapping):
                continue
            if "audio_mode" in shot:
                smode = shot["audio_mode"]
                if not isinstance(smode, str) or not smode.strip():
                    violations.append(
                        BundleViolation(
                            gate="zero_ai_voice",
                            code="DISALLOWED_AUDIO_MODE",
                            location=f"$.shots[{idx}].audio_mode",
                            message=f"Shot audio_mode must be a valid Zero-AI-Voice string (got {smode!r}).",
                        )
                    )
                else:
                    norm_smode = preqc.fold_canon_confusables(smode).strip().lower()
                    if _FORBIDDEN_AI_VOICE_PROSE_RE.search(norm_smode) or norm_smode not in ALLOWED_AUDIO_MODES:
                        violations.append(
                            BundleViolation(
                                gate="zero_ai_voice",
                                code="DISALLOWED_AUDIO_MODE",
                                location=f"$.shots[{idx}].audio_mode",
                                message=f"Disallowed shot audio_mode {smode!r}.",
                            )
                        )

    # 3d. Full text scan across ALL strings in manifest (folded for homoglyph/ZWSP resistance)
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
    for loc, raw_val in _iter_strings(manifest):
        if not raw_val.strip():
            continue
        leaf_key = loc.rsplit(".", 1)[-1].lower()
        if leaf_key in ("sha256", "expected_sha256", "bundle_sha256", "pack_sha256"):
            continue
        folded = preqc.fold_canon_confusables(raw_val)
        for m in _FORBIDDEN_AI_VOICE_PROSE_RE.finditer(folded):
            matched = m.group(1)
            # Never permit AI voice vendor names anywhere
            if not _AI_VOICE_VENDOR_RE.search(matched) and leaf_key in policy_prose_leaves:
                pre_win = folded[max(0, m.start(1) - 36) : m.start(1)]
                if _AI_VOICE_POLICY_NEGATION_RE.search(pre_win):
                    continue
            violations.append(
                BundleViolation(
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

    return {
        "ai_voice": False,
        "mode": resolved_audio_mode,
        "voice_policy": voice_policy,
        "zero_ai_voice_verified": not any(v.gate == "zero_ai_voice" for v in violations),
    }


def _validate_tech_specs(
    manifest: Mapping[str, Any],
    violations: list[BundleViolation],
) -> dict[str, Any]:
    """Gate 5: Validate strict Tech-Spec schema (resolution, fps, audio_lufs)."""
    raw_ts = manifest.get("tech_specs")
    ts_loc = "$.tech_specs"
    if raw_ts is None and "tech_spec" in manifest:
        raw_ts = manifest.get("tech_spec")
        ts_loc = "$.tech_spec"

    if not isinstance(raw_ts, Mapping):
        violations.append(
            BundleViolation(
                gate="tech_specs",
                code="MISSING_TECH_SPECS",
                location=ts_loc,
                message="Required tech_specs JSON object is missing or invalid.",
            )
        )
        return {}

    # 5a. resolution: {width: int, height: int}
    raw_res = raw_ts.get("resolution")
    width_val: int | None = None
    height_val: int | None = None
    if not isinstance(raw_res, Mapping):
        violations.append(
            BundleViolation(
                gate="tech_specs",
                code="INVALID_RESOLUTION",
                location=f"{ts_loc}.resolution",
                message="tech_specs.resolution must be an object with integer 'width' and 'height'.",
            )
        )
    else:
        w = raw_res.get("width")
        h = raw_res.get("height")
        if not _is_strict_int(w):
            violations.append(
                BundleViolation(
                    gate="tech_specs",
                    code="INVALID_RESOLUTION_WIDTH",
                    location=f"{ts_loc}.resolution.width",
                    message=f"resolution.width must be a strict positive integer (got {w!r}).",
                )
            )
        elif not (MIN_RESOLUTION_WIDTH <= w <= MAX_RESOLUTION_WIDTH):
            violations.append(
                BundleViolation(
                    gate="tech_specs",
                    code="RESOLUTION_WIDTH_OUT_OF_RANGE",
                    location=f"{ts_loc}.resolution.width",
                    message=(
                        f"resolution.width={w} outside festival bounds "
                        f"[{MIN_RESOLUTION_WIDTH}, {MAX_RESOLUTION_WIDTH}]."
                    ),
                )
            )
        else:
            width_val = int(w)

        if not _is_strict_int(h):
            violations.append(
                BundleViolation(
                    gate="tech_specs",
                    code="INVALID_RESOLUTION_HEIGHT",
                    location=f"{ts_loc}.resolution.height",
                    message=f"resolution.height must be a strict positive integer (got {h!r}).",
                )
            )
        elif not (MIN_RESOLUTION_HEIGHT <= h <= MAX_RESOLUTION_HEIGHT):
            violations.append(
                BundleViolation(
                    gate="tech_specs",
                    code="RESOLUTION_HEIGHT_OUT_OF_RANGE",
                    location=f"{ts_loc}.resolution.height",
                    message=(
                        f"resolution.height={h} outside festival bounds "
                        f"[{MIN_RESOLUTION_HEIGHT}, {MAX_RESOLUTION_HEIGHT}]."
                    ),
                )
            )
        else:
            height_val = int(h)

    # 5b. fps: strict finite int/float in [23.976, 120.0]
    raw_fps = raw_ts.get("fps")
    fps_val: float | None = None
    if not _is_strict_finite_number(raw_fps):
        violations.append(
            BundleViolation(
                gate="tech_specs",
                code="INVALID_FPS",
                location=f"{ts_loc}.fps",
                message=f"tech_specs.fps must be a strict finite number (got {raw_fps!r}).",
            )
        )
    else:
        fps_f = float(raw_fps)
        if not (MIN_FPS <= fps_f <= MAX_FPS):
            violations.append(
                BundleViolation(
                    gate="tech_specs",
                    code="FPS_OUT_OF_RANGE",
                    location=f"{ts_loc}.fps",
                    message=f"tech_specs.fps={fps_f} outside festival bounds [{MIN_FPS}, {MAX_FPS}].",
                )
            )
        else:
            fps_val = round(fps_f, 3)

    # 5c. audio_lufs: strict finite int/float in [-30.0, -6.0]
    raw_lufs = raw_ts.get("audio_lufs")
    lufs_val: float | None = None
    if not _is_strict_finite_number(raw_lufs):
        violations.append(
            BundleViolation(
                gate="tech_specs",
                code="INVALID_AUDIO_LUFS",
                location=f"{ts_loc}.audio_lufs",
                message=f"tech_specs.audio_lufs must be a strict finite number (got {raw_lufs!r}).",
            )
        )
    else:
        lufs_f = float(raw_lufs)
        if not (MIN_AUDIO_LUFS <= lufs_f <= MAX_AUDIO_LUFS):
            violations.append(
                BundleViolation(
                    gate="tech_specs",
                    code="AUDIO_LUFS_OUT_OF_RANGE",
                    location=f"{ts_loc}.audio_lufs",
                    message=(
                        f"tech_specs.audio_lufs={lufs_f} outside festival loudness bounds "
                        f"[{MIN_AUDIO_LUFS}, {MAX_AUDIO_LUFS}] LUFS."
                    ),
                )
            )
        else:
            lufs_val = round(lufs_f, 2)

    # Cross-check optional audio.audio_lufs consistency
    audio_obj = manifest.get("audio")
    if isinstance(audio_obj, Mapping) and "audio_lufs" in audio_obj:
        alt_lufs = audio_obj["audio_lufs"]
        if not _is_strict_finite_number(alt_lufs):
            violations.append(
                BundleViolation(
                    gate="tech_specs",
                    code="INVALID_AUDIO_LUFS",
                    location="$.audio.audio_lufs",
                    message=f"audio.audio_lufs must be a strict finite number (got {alt_lufs!r}).",
                )
            )
        else:
            alt_f = float(alt_lufs)
            if not (MIN_AUDIO_LUFS <= alt_f <= MAX_AUDIO_LUFS):
                violations.append(
                    BundleViolation(
                        gate="tech_specs",
                        code="AUDIO_LUFS_OUT_OF_RANGE",
                        location="$.audio.audio_lufs",
                        message=f"audio.audio_lufs={alt_f} outside [{MIN_AUDIO_LUFS}, {MAX_AUDIO_LUFS}] LUFS.",
                    )
                )
            elif lufs_val is not None and abs(alt_f - float(raw_lufs)) > 1e-4:
                violations.append(
                    BundleViolation(
                        gate="tech_specs",
                        code="AUDIO_LUFS_CONFLICT",
                        location="$.audio.audio_lufs",
                        message=f"audio.audio_lufs ({alt_f}) disagrees with tech_specs.audio_lufs ({raw_lufs}).",
                    )
                )

    # 5d. Optional additional tech-spec fields
    out_ts: dict[str, Any] = {}
    if width_val is not None and height_val is not None:
        out_ts["resolution"] = {
            "width": width_val,
            "height": height_val,
            "label": f"{width_val}x{height_val}",
        }
        out_ts["aspect_ratio_decimal"] = round(width_val / height_val, 4)
    if fps_val is not None:
        out_ts["fps"] = fps_val
    if lufs_val is not None:
        out_ts["audio_lufs"] = lufs_val

    if "runtime_seconds" in raw_ts:
        rt = raw_ts["runtime_seconds"]
        if not _is_strict_finite_number(rt) or float(rt) <= 0.0 or float(rt) > MAX_RUNTIME_SECONDS:
            violations.append(
                BundleViolation(
                    gate="tech_specs",
                    code="INVALID_RUNTIME_SECONDS",
                    location=f"{ts_loc}.runtime_seconds",
                    message=f"runtime_seconds must be finite in (0, {MAX_RUNTIME_SECONDS}] (got {rt!r}).",
                )
            )
        else:
            out_ts["runtime_seconds"] = round(float(rt), 3)

    if "bit_depth" in raw_ts:
        bd = raw_ts["bit_depth"]
        if not _is_strict_int(bd) or bd not in VALID_BIT_DEPTHS:
            violations.append(
                BundleViolation(
                    gate="tech_specs",
                    code="INVALID_BIT_DEPTH",
                    location=f"{ts_loc}.bit_depth",
                    message=f"bit_depth must be one of {sorted(VALID_BIT_DEPTHS)} (got {bd!r}).",
                )
            )
        else:
            out_ts["bit_depth"] = int(bd)

    if "sample_rate_hz" in raw_ts:
        sr = raw_ts["sample_rate_hz"]
        if not _is_strict_int(sr) or sr not in VALID_SAMPLE_RATES_HZ:
            violations.append(
                BundleViolation(
                    gate="tech_specs",
                    code="INVALID_SAMPLE_RATE",
                    location=f"{ts_loc}.sample_rate_hz",
                    message=f"sample_rate_hz must be one of {sorted(VALID_SAMPLE_RATES_HZ)} (got {sr!r}).",
                )
            )
        else:
            out_ts["sample_rate_hz"] = int(sr)

    for str_k in ("aspect_ratio", "codec", "container", "color_space", "audio_channels"):
        if str_k in raw_ts and raw_ts[str_k] is not None:
            if not isinstance(raw_ts[str_k], str) or not raw_ts[str_k].strip():
                violations.append(
                    BundleViolation(
                        gate="tech_specs",
                        code="INVALID_TECH_SPEC_FIELD",
                        location=f"{ts_loc}.{str_k}",
                        message=f"tech_specs.{str_k} must be a non-empty string.",
                    )
                )
            else:
                out_ts[str_k] = raw_ts[str_k].strip()

    return out_ts


def _verify_expected_sha256(
    expected_raw: Any,
    computed_sha256: str,
    *,
    location: str,
    violations: list[BundleViolation],
) -> tuple[str | None, bool]:
    """Validate optional expected SHA-256 checksum against computed digest."""
    if expected_raw is None:
        return None, False
    if not isinstance(expected_raw, str) or not _SHA256_HEX_RE.match(expected_raw.strip()):
        violations.append(
            BundleViolation(
                gate="asset_checksums",
                code="INVALID_EXPECTED_SHA256",
                location=location,
                message=f"Expected sha256 must be a 64-character hex string (got {expected_raw!r}).",
            )
        )
        return None, False
    expected_norm = expected_raw.strip().lower()
    if expected_norm != computed_sha256:
        violations.append(
            BundleViolation(
                gate="asset_checksums",
                code="ASSET_SHA256_MISMATCH",
                location=location,
                message=(
                    f"SHA-256 mismatch: expected {expected_norm}, computed {computed_sha256}."
                ),
            )
        )
        return expected_norm, False
    return expected_norm, True


# ---------------------------------------------------------------------------
# Core Compiler & Markdown Renderer
# ---------------------------------------------------------------------------

def compile_festival_dossier(
    manifest: Mapping[str, Any],
    *,
    asset_root: Path,
    manifest_name: str = "manifest.json",
    generated_at: str | None = None,
    extra_shots: Sequence[Mapping[str, Any]] | None = None,
) -> tuple[dict[str, Any], list[Path]]:
    """Validate all 8 fail-closed gates and compile a deterministic Festival Dossier dict.

    Returns (dossier_dict, resolved_input_asset_paths).
    Raises FestivalBundleError (subclass of ValueError) if ANY fail-closed gate fails.
    """
    if not isinstance(manifest, Mapping):
        raise FestivalBundleError(
            "Festival manifest must be a JSON object.",
            violations=[BundleViolation("strict_finite_json", "INVALID_MANIFEST_TYPE", "$", "Manifest must be a JSON object.")],
            exit_code=2,
        )

    asset_root_resolved = _validate_dir_chain_nofollow(asset_root, "--asset-root")

    # Merge optional external verified shots (without mutating caller dict)
    working_manifest: dict[str, Any] = dict(manifest)
    if extra_shots:
        existing_shots = list(working_manifest.get("shots") or []) if isinstance(working_manifest.get("shots"), Sequence) and not isinstance(working_manifest.get("shots"), (str, bytes)) else []
        working_manifest["shots"] = existing_shots + list(extra_shots)

    # Validate explicit --generated-at if provided (no control chars, no secrets/placeholders)
    clean_generated_at: str | None = None
    extra_hygiene_strings: list[tuple[str, str]] = []
    if generated_at is not None:
        if not isinstance(generated_at, str) or not generated_at.strip():
            raise FestivalBundleError(
                "--generated-at must be a non-empty string.",
                violations=[BundleViolation("strict_finite_json", "INVALID_GENERATED_AT", "--generated-at", "Must be non-empty string.")],
                exit_code=2,
            )
        if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in generated_at):
            raise FestivalBundleError(
                "--generated-at contains forbidden control characters.",
                violations=[BundleViolation("path_safety", "INVALID_GENERATED_AT", "--generated-at", "Control characters forbidden.")],
                exit_code=2,
            )
        clean_generated_at = generated_at.strip()
        extra_hygiene_strings.append(("--generated-at", clean_generated_at))

    violations: list[BundleViolation] = []

    # Gate 6 (in-memory non-finite numbers)
    _check_strict_finite_json_in_memory(working_manifest, violations)

    # Gate 8 (zero secrets & placeholders across all fields + --generated-at)
    _check_secrets_and_placeholders(working_manifest, violations, extra_strings=extra_hygiene_strings)

    # Gate 1 (Canon v7.1 & public copy compliance)
    _check_canon_v7_1_compliance(working_manifest, violations)

    # Gate 2 ("Made with AI" disclosure)
    disclosure_out = _check_made_with_ai_disclosure(working_manifest, violations)

    # Gate 3 (Zero AI Voice)
    audio_policy_out = _check_zero_ai_voice(working_manifest, violations)

    # Gate 5 (Tech-Spec metadata schema)
    tech_specs_out = _validate_tech_specs(working_manifest, violations)

    # Project metadata validation
    raw_project = working_manifest.get("project") if isinstance(working_manifest.get("project"), Mapping) else {}
    title = working_manifest.get("title") or raw_project.get("title")
    if not isinstance(title, str) or not title.strip():
        violations.append(
            BundleViolation(
                gate="canon_v7_1",
                code="MISSING_PROJECT_TITLE",
                location="$.title",
                message="Festival manifest requires a non-empty string 'title'.",
            )
        )
        title_clean = ""
    else:
        title_clean = title.strip()

    project_id_raw = working_manifest.get("project_id") or raw_project.get("project_id")
    if isinstance(project_id_raw, str) and project_id_raw.strip():
        project_id = project_id_raw.strip()
    else:
        slug = re.sub(r"[^a-z0-9]+", "_", preqc.fold_canon_confusables(title_clean).lower()).strip("_")
        project_id = slug or "fractured_code_festival_pack"

    director = str(working_manifest.get("director") or raw_project.get("director") or "Nico Pez").strip()
    logline = str(working_manifest.get("logline") or raw_project.get("logline") or "").strip()
    synopsis = str(working_manifest.get("synopsis") or raw_project.get("synopsis") or "").strip()

    credits_out: list[dict[str, str]] = []
    raw_credits = working_manifest.get("credits")
    if raw_credits is not None:
        if not isinstance(raw_credits, Sequence) or isinstance(raw_credits, (str, bytes)):
            violations.append(
                BundleViolation(
                    gate="canon_v7_1",
                    code="INVALID_CREDITS",
                    location="$.credits",
                    message="credits must be a list of credit objects.",
                )
            )
        else:
            for idx, cred in enumerate(raw_credits):
                if not isinstance(cred, Mapping):
                    violations.append(
                        BundleViolation(
                            gate="canon_v7_1",
                            code="INVALID_CREDIT_ENTRY",
                            location=f"$.credits[{idx}]",
                            message="Each credit entry must be an object with 'role' and 'name'.",
                        )
                    )
                    continue
                role_s = str(cred.get("role") or "").strip()
                name_s = str(cred.get("name") or "").strip()
                if not role_s or not name_s:
                    violations.append(
                        BundleViolation(
                            gate="canon_v7_1",
                            code="INVALID_CREDIT_ENTRY",
                            location=f"$.credits[{idx}]",
                            message="Credit entry requires non-empty 'role' and 'name'.",
                        )
                    )
                    continue
                credits_out.append({"role": role_s, "name": name_s})

    # Gate 4 + Gate 7 (Deterministic SHA-256 asset checksums & O_NOFOLLOW root-jailed paths)
    # Fail immediately on security escapes (exit_code=2), collect missing/mismatch into violations.
    hash_cache: dict[str, tuple[str, int, Path]] = {}
    resolved_input_assets: list[Path] = []
    assets_out: list[dict[str, Any]] = []
    seen_asset_ids: set[str] = set()
    seen_asset_paths: set[str] = set()

    def _resolve_and_hash(raw_path: Any, loc: str) -> tuple[str, str, int] | None:
        try:
            norm_rel, digest, size_b, resolved_p = _hash_relative_asset_in_root(
                asset_root_resolved,
                raw_path,
                location=loc,
            )
        except FestivalBundleError as exc:
            if exc.exit_code == 2:
                raise
            violations.extend(exc.violations)
            return None
        if norm_rel not in hash_cache:
            hash_cache[norm_rel] = (digest, size_b, resolved_p)
            resolved_input_assets.append(resolved_p)
        return norm_rel, digest, size_b

    raw_assets = working_manifest.get("assets")
    if raw_assets is not None:
        if not isinstance(raw_assets, Sequence) or isinstance(raw_assets, (str, bytes)):
            violations.append(
                BundleViolation(
                    gate="asset_checksums",
                    code="INVALID_ASSETS_LIST",
                    location="$.assets",
                    message="assets must be a JSON array of asset objects.",
                )
            )
        else:
            for idx, entry in enumerate(raw_assets):
                loc = f"$.assets[{idx}]"
                if not isinstance(entry, Mapping):
                    violations.append(
                        BundleViolation(
                            gate="asset_checksums",
                            code="INVALID_ASSET_ENTRY",
                            location=loc,
                            message="Asset entry must be a JSON object.",
                        )
                    )
                    continue
                raw_p = entry.get("path") if "path" in entry else (entry.get("asset_path") or entry.get("file"))
                hashed = _resolve_and_hash(raw_p, f"{loc}.path")
                if hashed is None:
                    continue
                norm_rel, computed_sha, size_bytes = hashed

                aid_raw = entry.get("asset_id") or entry.get("id") or f"ASSET_{idx + 1:03d}"
                if not isinstance(aid_raw, str) or not aid_raw.strip():
                    violations.append(
                        BundleViolation(
                            gate="asset_checksums",
                            code="INVALID_ASSET_ID",
                            location=f"{loc}.asset_id",
                            message="asset_id must be a non-empty string.",
                        )
                    )
                    continue
                aid = aid_raw.strip()
                aid_key = preqc._canonical_id_key(aid)
                if aid_key in seen_asset_ids:
                    violations.append(
                        BundleViolation(
                            gate="asset_checksums",
                            code="DUPLICATE_ASSET_ID",
                            location=f"{loc}.asset_id",
                            message=f"Duplicate canonical asset_id detected: {aid!r}.",
                        )
                    )
                seen_asset_ids.add(aid_key)

                expected_raw = entry.get("sha256") if "sha256" in entry else entry.get("expected_sha256")
                exp_norm, exp_matched = _verify_expected_sha256(
                    expected_raw,
                    computed_sha,
                    location=f"{loc}.sha256",
                    violations=violations,
                )
                asset_rec: dict[str, Any] = {
                    "asset_id": aid,
                    "path": norm_rel,
                    "role": str(entry.get("role") or "submission_asset").strip(),
                    "sha256": computed_sha,
                    "size_bytes": size_bytes,
                }
                if exp_norm is not None:
                    asset_rec["expected_sha256"] = exp_norm
                    asset_rec["sha256_verified"] = exp_matched
                assets_out.append(asset_rec)
                seen_asset_paths.add(norm_rel)

    # Verified shots processing
    shots_out: list[dict[str, Any]] = []
    seen_shot_ids: set[str] = set()
    raw_shots = working_manifest.get("shots")
    if raw_shots is not None:
        if not isinstance(raw_shots, Sequence) or isinstance(raw_shots, (str, bytes)):
            violations.append(
                BundleViolation(
                    gate="asset_checksums",
                    code="INVALID_SHOTS_LIST",
                    location="$.shots",
                    message="shots must be a JSON array of shot objects.",
                )
            )
        else:
            for idx, shot in enumerate(raw_shots):
                loc = f"$.shots[{idx}]"
                if not isinstance(shot, Mapping):
                    violations.append(
                        BundleViolation(
                            gate="asset_checksums",
                            code="INVALID_SHOT_ENTRY",
                            location=loc,
                            message="Shot entry must be a JSON object.",
                        )
                    )
                    continue
                lineage_sub = shot.get("lineage") if isinstance(shot.get("lineage"), Mapping) else {}
                sid_raw = (
                    shot.get("shot_id")
                    or shot.get("id")
                    or lineage_sub.get("shot_id")
                    or f"SHOT_{idx + 1:03d}"
                )
                if not isinstance(sid_raw, str) or not sid_raw.strip():
                    violations.append(
                        BundleViolation(
                            gate="asset_checksums",
                            code="INVALID_SHOT_ID",
                            location=f"{loc}.shot_id",
                            message="shot_id must be a non-empty string.",
                        )
                    )
                    continue
                sid = sid_raw.strip()
                sid_key = preqc._canonical_id_key(sid)
                if sid_key in seen_shot_ids:
                    violations.append(
                        BundleViolation(
                            gate="asset_checksums",
                            code="DUPLICATE_SHOT_ID",
                            location=f"{loc}.shot_id",
                            message=f"Duplicate canonical shot_id detected: {sid!r}.",
                        )
                    )
                seen_shot_ids.add(sid_key)

                raw_sp = (
                    shot.get("asset_path")
                    if "asset_path" in shot
                    else (
                        shot.get("path")
                        or shot.get("file")
                        or shot.get("target_render")
                        or lineage_sub.get("target_render")
                    )
                )
                shot_rec: dict[str, Any] = {
                    "shot_id": sid,
                    "scene_id": str(shot.get("scene_id") or lineage_sub.get("scene_id") or "").strip(),
                    "chapter_id": str(shot.get("chapter_id") or lineage_sub.get("chapter_id") or "").strip(),
                    "title": str(shot.get("title") or shot.get("recipe_title") or shot.get("hook_title") or "").strip(),
                    "audio_mode": str(shot.get("audio_mode") or audio_policy_out["mode"]).strip().lower(),
                }
                if "duration_s" in shot and shot["duration_s"] is not None:
                    dur = shot["duration_s"]
                    if not _is_strict_finite_number(dur) or float(dur) <= 0.0:
                        violations.append(
                            BundleViolation(
                                gate="tech_specs",
                                code="INVALID_SHOT_DURATION",
                                location=f"{loc}.duration_s",
                                message=f"Shot duration_s must be a positive finite number (got {dur!r}).",
                            )
                        )
                    else:
                        shot_rec["duration_s"] = round(float(dur), 3)

                if raw_sp is not None:
                    hashed = _resolve_and_hash(raw_sp, f"{loc}.asset_path")
                    if hashed is not None:
                        norm_rel, computed_sha, size_bytes = hashed
                        expected_raw = shot.get("sha256") if "sha256" in shot else shot.get("expected_sha256")
                        exp_norm, exp_matched = _verify_expected_sha256(
                            expected_raw,
                            computed_sha,
                            location=f"{loc}.sha256",
                            violations=violations,
                        )
                        shot_rec["asset_path"] = norm_rel
                        shot_rec["asset_sha256"] = computed_sha
                        shot_rec["asset_size_bytes"] = size_bytes
                        if exp_norm is not None:
                            shot_rec["expected_sha256"] = exp_norm
                            shot_rec["sha256_verified"] = exp_matched
                        if norm_rel not in seen_asset_paths:
                            auto_asset: dict[str, Any] = {
                                "asset_id": f"SHOT_ASSET_{sid}",
                                "path": norm_rel,
                                "role": "shot_asset",
                                "sha256": computed_sha,
                                "size_bytes": size_bytes,
                            }
                            if exp_norm is not None:
                                auto_asset["expected_sha256"] = exp_norm
                                auto_asset["sha256_verified"] = exp_matched
                            assets_out.append(auto_asset)
                            seen_asset_paths.add(norm_rel)
                shots_out.append(shot_rec)

    if not assets_out and not any(v.gate == "asset_checksums" for v in violations):
        violations.append(
            BundleViolation(
                gate="asset_checksums",
                code="NO_ASSETS_REFERENCED",
                location="$.assets",
                message="Festival dossier manifest must reference at least one verified asset file.",
            )
        )

    # Fail-closed check: abort with zero files written if ANY violation exists
    if violations:
        summary_lines = [
            f"  - [{v.gate}/{v.code}] {v.location}: {v.message}"
            for v in violations
        ]
        raise FestivalBundleError(
            f"Festival bundle fail-closed gate rejected manifest ({len(violations)} violation(s)):\n"
            + "\n".join(summary_lines),
            violations=violations,
            exit_code=1,
        )

    # Deterministic ordering
    assets_out.sort(key=lambda a: (a["path"], a["asset_id"]))
    shots_out.sort(key=lambda s: (s["shot_id"], s.get("asset_path", "")))
    total_asset_bytes = sum(int(hash_cache[p][1]) for p in sorted(hash_cache.keys()))

    dossier: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "bundle_type": BUNDLE_TYPE,
        "tool": TOOL_NAME,
        "tool_version": TOOL_VERSION,
        "canon_version": CANON_VERSION,
        "manifest_source": Path(manifest_name).name,
        "project": {
            "project_id": project_id,
            "title": title_clean,
            "director": director,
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
        "disclosure": disclosure_out,
        "audio_policy": audio_policy_out,
        "tech_specs": tech_specs_out,
        "assets": assets_out,
        "shots": shots_out,
        "summary": {
            "assets_verified": len(assets_out),
            "unique_files_hashed": len(hash_cache),
            "shots_verified": len(shots_out),
            "total_asset_bytes": total_asset_bytes,
        },
        "gates": {
            "all_passed": True,
            "canon_v7_1": {"passed": True},
            "made_with_ai_disclosure": {"passed": True},
            "zero_ai_voice": {"passed": True},
            "asset_checksums": {
                "passed": True,
                "verified_count": len(assets_out),
                "unique_files_hashed": len(hash_cache),
            },
            "tech_specs": {"passed": True},
            "strict_finite_json": {"passed": True},
            "path_safety": {"passed": True},
            "zero_secrets_and_placeholders": {"passed": True},
        },
    }
    if clean_generated_at is not None:
        dossier["generated_at"] = clean_generated_at

    dossier["bundle_sha256"] = compute_bundle_sha256(dossier)
    return dossier, resolved_input_assets


def render_festival_dossier_markdown(dossier: Mapping[str, Any]) -> str:
    """Render a deterministic, injection-safe Markdown Festival Dossier & Tech-Spec Pack."""
    esc = preqc.escape_markdown_text
    code = preqc._format_markdown_code

    proj = dossier.get("project") or {}
    book = dossier.get("book_canon") or {}
    disc = dossier.get("disclosure") or {}
    audio = dossier.get("audio_policy") or {}
    ts = dossier.get("tech_specs") or {}
    res = ts.get("resolution") or {}
    assets = dossier.get("assets") or []
    shots = dossier.get("shots") or []
    credits = dossier.get("credits") or []
    summary = dossier.get("summary") or {}

    header_lines: list[str] = [
        f"# Festival Dossier & Tech-Spec Pack — {esc(proj.get('title') or 'The Neural Wars: Fractured Code')}",
        "",
        f"- **Bundle SHA-256 (`sha256`):** {code(dossier.get('bundle_sha256'))}",
        f"- **Project ID:** {code(proj.get('project_id'))}",
        f"- **Director:** {esc(proj.get('director'))}",
        f"- **Canon Baseline:** {code(dossier.get('canon_version'))} (*Book 1: Fractured Code* — {int(book.get('chapters', 15))} chapters + epilogue; Kora Vega = partner; launch ${float(book.get('launch_price_usd', 0.99)):.2f} / regular ${float(book.get('regular_price_usd', 3.99)):.2f}; release {esc(book.get('release_year', '2027'))})",
        f"- **AI Disclosure:** {esc(disc.get('statement'))}",
        f"- **Audio / Voice Policy:** {esc(audio.get('voice_policy'))} (mode={code(audio.get('mode'))}, `ai_voice=false`)",
    ]
    if dossier.get("generated_at"):
        header_lines.append(f"- **Generated At:** {code(dossier.get('generated_at'))}")

    lines: list[str] = [
        *header_lines,
        "",
        "## 1. Fail-Closed Compliance Gates",
        "",
        "| Gate | Status | Detail |",
        "|---|---|---|",
        "| **Canon v7.1 & Public Copy** | `PASS` | 15 chapters + epilogue, Kora Vega = partner, 2027 only, zero store names, zero investment claims |",
        f"| **Made with AI Disclosure** | `PASS` | {esc(disc.get('statement'))} |",
        f"| **Zero AI Voice** | `PASS` | mode={code(audio.get('mode'))}, `ai_voice=false`, zero TTS / voice cloning / synthetic narration |",
        f"| **Asset SHA-256 Checksums** | `PASS` | {int(summary.get('assets_verified', 0))} asset record(s) / {int(summary.get('unique_files_hashed', 0))} unique file(s) verified ({int(summary.get('total_asset_bytes', 0))} bytes) |",
        f"| **Tech-Spec Schema** | `PASS` | {code(res.get('label'))} · {code(ts.get('fps'))} fps · {code(ts.get('audio_lufs'))} LUFS |",
        "| **Strict Finite JSON** | `PASS` | `parse_constant` + `allow_nan=False` + `sort_keys=True` |",
        "| **Path & Symlink Safety** | `PASS` | `O_NOFOLLOW` ancestor & leaf verification; zero traversal / out-of-root escapes |",
        "| **Zero Secrets & Placeholders** | `PASS` | Zero credential patterns or unresolved placeholder tokens |",
        "",
        "## 2. Project Overview & Credits",
        "",
    ]
    if proj.get("logline"):
        lines.append(f"- **Logline:** {esc(proj.get('logline'))}")
    if proj.get("synopsis"):
        lines.append(f"- **Synopsis:** {esc(proj.get('synopsis'))}")
    if credits:
        lines.extend([
            "",
            "| Role | Credit |",
            "|---|---|",
        ])
        for c in credits:
            lines.append(f"| {esc(c.get('role'))} | {esc(c.get('name'))} |")

    lines.extend([
        "",
        "## 3. Technical Specifications",
        "",
        "| Parameter | Value |",
        "|---|---|",
        f"| **Resolution** | {code(res.get('label'))} (`width={int(res.get('width', 0))}`, `height={int(res.get('height', 0))}`) |",
        f"| **Aspect Ratio (Computed)** | `{ts.get('aspect_ratio_decimal')}`{(' (' + esc(ts.get('aspect_ratio')) + ')') if ts.get('aspect_ratio') else ''} |",
        f"| **Frame Rate (FPS)** | `{ts.get('fps')}` |",
        f"| **Audio Loudness (LUFS)** | `{ts.get('audio_lufs')}` LUFS |",
    ])
    for opt_label, opt_key in (
        ("Codec", "codec"),
        ("Container", "container"),
        ("Color Space", "color_space"),
        ("Runtime (Seconds)", "runtime_seconds"),
        ("Bit Depth", "bit_depth"),
        ("Audio Sample Rate (Hz)", "sample_rate_hz"),
        ("Audio Channels", "audio_channels"),
    ):
        if opt_key in ts:
            lines.append(f"| **{opt_label}** | {code(ts[opt_key])} |")

    lines.extend([
        "",
        f"## 4. Verified Asset Manifest & SHA-256 Checksums ({len(assets)})",
        "",
        "| Asset ID | Role | Relative Path | Size (Bytes) | SHA-256 | Checksum Match |",
        "|---|---|---|---|---|---|",
    ])
    for a in assets:
        match_lbl = "`VERIFIED`" if a.get("sha256_verified") is True else "`COMPUTED`"
        lines.append(
            f"| {code(a.get('asset_id'))} "
            f"| {esc(a.get('role'))} "
            f"| {code(a.get('path'))} "
            f"| `{int(a.get('size_bytes', 0))}` "
            f"| {code(a.get('sha256'))} "
            f"| {match_lbl} |"
        )

    if shots:
        lines.extend([
            "",
            f"## 5. Verified Shot Inventory ({len(shots)})",
            "",
            "| Shot ID | Scene | Chapter | Title | Audio Mode | Asset Path | Asset SHA-256 |",
            "|---|---|---|---|---|---|---|",
        ])
        for s in shots:
            lines.append(
                f"| {code(s.get('shot_id'))} "
                f"| {code(s.get('scene_id'))} "
                f"| {code(s.get('chapter_id'))} "
                f"| {esc(s.get('title'))} "
                f"| {code(s.get('audio_mode'))} "
                f"| {code(s.get('asset_path'))} "
                f"| {code(s.get('asset_sha256'))} |"
            )

    lines.extend([
        "",
        "## Submission Gate Checklist",
        "",
        f"- [x] Bundle SHA-256 digest verified: {code(dossier.get('bundle_sha256'))}",
        "- [x] Canon v7.1 verified (15 chapters + epilogue; Kora Vega = Mileo's partner; 2027 only; zero store names; zero investment claims).",
        "- [x] Genuine \"Made with AI\" disclosure present and Zero AI Voice gate verified.",
        "- [x] Technical specifications (`resolution`, `fps`, `audio_lufs`) validated within festival delivery bounds.",
        "- [x] All referenced asset files verified inside root with deterministic SHA-256 checksums.",
        "- [ ] Human / October QUALITY_BAR review (`REVIEW: approved`) and Nico Pez explicit sign-off prior to external festival submission.",
        "",
    ])
    return "\n".join(lines)


def build_festival_bundle(
    manifest_path: Path,
    *,
    asset_root: Path | None = None,
    out_dir: Path | None = None,
    json_out: Path | None = None,
    md_out: Path | None = None,
    output_root: Path | None = None,
    shots_manifest_path: Path | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """End-to-end file-backed festival bundle compiler (reads, validates fail-closed, writes atomically)."""
    # 1. Validate & load manifest strictly via full-chain O_NOFOLLOW
    safe_manifest = _reject_unsafe_path_syntax(manifest_path, "--manifest")
    manifest_raw = _read_text_nofollow_chain(safe_manifest, "--manifest")
    manifest_doc = parse_json_strict(manifest_raw, str(safe_manifest))
    if not isinstance(manifest_doc, dict):
        raise FestivalBundleError(
            f"Manifest must be a top-level JSON object: {safe_manifest}",
            violations=[BundleViolation("strict_finite_json", "INVALID_MANIFEST_TYPE", str(safe_manifest), "Expected JSON object.")],
            exit_code=2,
        )

    # 2. Validate asset_root (defaults to manifest parent directory)
    eff_root = asset_root if asset_root is not None else safe_manifest.parent
    eff_root_resolved = _validate_dir_chain_nofollow(eff_root, "--asset-root")

    # 3. Validate & load optional shots manifest
    extra_shots: list[Mapping[str, Any]] | None = None
    extra_input_paths: list[Path] = [safe_manifest.resolve(strict=True)]
    if shots_manifest_path is not None:
        safe_sm = _reject_unsafe_path_syntax(shots_manifest_path, "--shots-manifest")
        sm_raw = _read_text_nofollow_chain(safe_sm, "--shots-manifest")
        sm_doc = parse_json_strict(sm_raw, str(safe_sm))
        extra_input_paths.append(safe_sm.resolve(strict=True))
        if isinstance(sm_doc, dict):
            if isinstance(sm_doc.get("shots"), list):
                extra_shots = [s for s in sm_doc["shots"] if isinstance(s, Mapping)]
            elif isinstance(sm_doc.get("shot_cards"), list):
                extra_shots = [s for s in sm_doc["shot_cards"] if isinstance(s, Mapping)]
            else:
                raise FestivalBundleError(
                    f"--shots-manifest must contain a 'shots' or 'shot_cards' array: {safe_sm}",
                    violations=[BundleViolation("strict_finite_json", "INVALID_SHOTS_MANIFEST", str(safe_sm), "Missing 'shots' or 'shot_cards' array.")],
                    exit_code=2,
                )
        elif isinstance(sm_doc, list):
            extra_shots = [s for s in sm_doc if isinstance(s, Mapping)]
        else:
            raise FestivalBundleError(
                f"--shots-manifest must be a JSON object or array: {safe_sm}",
                violations=[BundleViolation("strict_finite_json", "INVALID_SHOTS_MANIFEST", str(safe_sm), "Expected JSON object or array.")],
                exit_code=2,
            )

    # 4. Resolve & pre-validate all output paths BEFORE running / writing anything
    json_dest: Path | None = None
    md_dest: Path | None = None
    if out_dir is not None:
        safe_out_dir = _validate_out_dir_target(out_dir, "--out-dir", output_root=output_root)
        json_dest = json_out if json_out is not None else (safe_out_dir / DEFAULT_JSON_FILENAME)
        md_dest = md_out if md_out is not None else (safe_out_dir / DEFAULT_MD_FILENAME)
    else:
        json_dest = json_out
        md_dest = md_out

    if json_dest is not None:
        json_dest = _validate_output_target(json_dest, "--json-out", output_root=output_root)
    if md_dest is not None:
        md_dest = _validate_output_target(md_dest, "--md-out", output_root=output_root)

    if json_dest is not None and md_dest is not None:
        if os.path.abspath(os.fspath(json_dest)) == os.path.abspath(os.fspath(md_dest)):
            raise FestivalBundleError(
                f"Refusing identical --json-out and --md-out paths: {json_dest}",
                violations=[BundleViolation("path_safety", "OUTPUT_COLLISION", "--json-out", "JSON and Markdown outputs cannot share the same path.")],
                exit_code=2,
            )

    # 5. Compile & enforce ALL 8 fail-closed gates (raises before any disk write!)
    dossier, resolved_assets = compile_festival_dossier(
        manifest_doc,
        asset_root=eff_root_resolved,
        manifest_name=safe_manifest.name,
        generated_at=generated_at,
        extra_shots=extra_shots,
    )

    # 6. Prevent overwriting any input file
    protected_inputs = {os.path.abspath(os.fspath(p)) for p in (*extra_input_paths, *resolved_assets)}
    for out_label, out_p in (("--json-out", json_dest), ("--md-out", md_dest)):
        if out_p is not None and os.path.abspath(os.fspath(out_p)) in protected_inputs:
            raise FestivalBundleError(
                f"Refusing to overwrite input file via {out_label}: {out_p}",
                violations=[BundleViolation("path_safety", "INPUT_OUTPUT_COLLISION", out_label, f"Cannot overwrite input file {out_p}.")],
                exit_code=2,
            )

    # 7. Serialize strictly & deterministically, then atomically write via O_NOFOLLOW dir_fd
    json_text = dump_json_strict(dossier)
    md_text = render_festival_dossier_markdown(dossier)

    if json_dest is not None:
        try:
            preqc._atomic_write_text(json_dest, json_text, label="--json-out")
        except (ValueError, OSError) as exc:
            raise FestivalBundleError(
                str(exc),
                violations=[BundleViolation("path_safety", "OUTPUT_WRITE_ERROR", "--json-out", str(exc))],
                exit_code=2,
            ) from exc

    if md_dest is not None:
        try:
            preqc._atomic_write_text(md_dest, md_text, label="--md-out")
        except (ValueError, OSError) as exc:
            raise FestivalBundleError(
                str(exc),
                violations=[BundleViolation("path_safety", "OUTPUT_WRITE_ERROR", "--md-out", str(exc))],
                exit_code=2,
            ) from exc

    return dossier
