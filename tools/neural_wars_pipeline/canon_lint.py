#!/usr/bin/env python3
"""Canon & Brand-Separation Linter for The Neural Wars (Fractured Code v7.1).

Scans markdown (.md), HTML (.html/.htm), plain text (.txt), and JSON (.json)
files against configurable canon and film-prompt profiles.

Profiles:
  - book-public : Strict brand separation, no store names, no exact launch
                  dates, Kora Vega partner check, optional AI disclosure check.
  - film-prompt : Canon character locks, Kora partner check, banned prompt
                  drift terms, and WORLD_TOKENS JSON shot validation.
  - all         : Runs both `book-public` and `film-prompt` rule suites.

Exit codes:
  0 = clean (no errors; warnings allowed unless --fail-on-warning)
  1 = lint errors found
  2 = invalid CLI usage, missing path, or no scannable files matched
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Iterable, Sequence

TOOL_NAME = "neural-wars-canon-lint"
TOOL_VERSION = "1.0.0"

DEFAULT_EXTENSIONS = (".md", ".html", ".htm", ".txt", ".json")
SKIP_DIRS = frozenset({
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "dist",
    "build",
    ".sanitize_backup_20260914",
})

BUILTIN_WORLD_TOKENS: dict[str, Any] = {
    "characters": {
        "mileo_chen": {"lock_sheet_id": "LOCK_SHEET_MILEO_CHEN"},
        "kora_vega": {"lock_sheet_id": "LOCK_SHEET_KORA_VEGA"},
        "sierra_catalano": {"lock_sheet_id": "LOCK_SHEET_SIERRA_CATALANO"},
        "okafor": {"lock_sheet_id": None},
        "riv": {"lock_sheet_id": None},
    },
    "locations": {
        "sector_17_link": {},
        "tunnel_six": {},
        "medical_bay_yggdrasil": {},
        "vent_shaft": {},
        "underbelly_alley": {},
        "neo_citania_glass": {},
        "forgotten_tunnels": {},
        "fracturados_redoubt": {},
        "residential_mauve_district": {},
        "node_17_sanitation_lock": {},
        "node_17_server_cathedral": {},
    },
}

RULE_METADATA: dict[str, dict[str, str]] = {
    "CANON-KORA-RELATION": {
        "name": "KoraVegaPartnerCheck",
        "shortDescription": "Kora Vega is Mileo Chen's partner, never his sister or sibling.",
        "defaultLevel": "error",
        "profile": "both",
    },
    "CANON-NO-EXACT-DATE": {
        "name": "NoExactLaunchDate",
        "shortDescription": "Public copy must use '2027' only; exact launch dates are forbidden.",
        "defaultLevel": "error",
        "profile": "book-public",
    },
    "CANON-NO-STORE-NAMES": {
        "name": "NoStoreNames",
        "shortDescription": "Public copy must not name retail stores or marketplaces.",
        "defaultLevel": "error",
        "profile": "book-public",
    },
    "CANON-BRAND-SEPARATION": {
        "name": "StrictBrandSeparation",
        "shortDescription": "Book/film public copy must have zero GoalChain/Solana/crypto/web3 mentions.",
        "defaultLevel": "error",
        "profile": "book-public",
    },
    "CANON-AI-DISCLOSURE": {
        "name": "RequireAIDisclosure",
        "shortDescription": "Asset/copy must include an honest 'Made with AI' disclosure.",
        "defaultLevel": "error",
        "profile": "book-public",
    },
    "CANON-CHAPTER-COUNT": {
        "name": "CanonChapterCount",
        "shortDescription": "Fractured Code v7.1 canon structure is 15 chapters + epilogue.",
        "defaultLevel": "warning",
        "profile": "book-public",
    },
    "FILM-BANNED-DRIFT": {
        "name": "FilmBannedPromptDrift",
        "shortDescription": "Prompts must exclude banned panel layouts, cues ('Mark'), and printed faction labels.",
        "defaultLevel": "error",
        "profile": "film-prompt",
    },
    "FILM-CHAR-LOCK-DRIFT": {
        "name": "FilmCharacterLockDrift",
        "shortDescription": "Prompt contradicts frozen character lock invariants (scars, eyes, Coil wrist, vest).",
        "defaultLevel": "error",
        "profile": "film-prompt",
    },
    "FILM-SCHEMA-TOKENS": {
        "name": "FilmWorldTokensSchema",
        "shortDescription": "Storyboard shot JSON references unknown WORLD_TOKENS IDs or omits required lock sheets.",
        "defaultLevel": "error",
        "profile": "film-prompt",
    },
}


@dataclasses.dataclass(frozen=True)
class Finding:
    file: str
    line: int
    column: int
    rule_id: str
    severity: str  # "error" or "warning"
    message: str
    snippet: str = ""
    match: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "file": self.file,
            "line": self.line,
            "column": self.column,
            "rule_id": self.rule_id,
            "severity": self.severity,
            "message": self.message,
            "match": self.match,
            "snippet": self.snippet,
        }


# ---------------------------------------------------------------------------
# Pragma parsing
# ---------------------------------------------------------------------------

PRAGMA_RE = re.compile(
    r"(?:<!--\s*|(?:#|//)\s*)canon-lint:\s*"
    r"(ignore-line|ignore-next-line|ignore-file)"
    r"(?:\s+([A-Za-z0-9_,\-\s]+?))?"
    r"\s*(?:-->|$)",
    re.IGNORECASE,
)


def _parse_pragmas(lines: Sequence[str]) -> tuple[set[str] | None, dict[int, set[str] | None]]:
    """Parse ignore pragmas from file lines.

    Returns:
      file_ignores: None (no file ignore), empty set (ignore all rules), or set of rule IDs.
      line_ignores: map of 1-based line number -> empty set (ignore all) or set of rule IDs.
    """
    file_ignores: set[str] | None = None
    line_ignores: dict[int, set[str] | None] = {}

    def _merge(existing: set[str] | None, new_rules: set[str]) -> set[str]:
        # Empty set means wildcard (ignore all rules)
        if existing is not None and len(existing) == 0:
            return existing
        if len(new_rules) == 0:
            return set()
        return (existing or set()) | new_rules

    for idx, line in enumerate(lines, start=1):
        for m in PRAGMA_RE.finditer(line):
            directive = m.group(1).lower()
            raw_rules = (m.group(2) or "").strip()
            rules: set[str] = set()
            if raw_rules:
                for tok in re.split(r"[\s,]+", raw_rules):
                    tok_clean = tok.strip().upper()
                    if tok_clean:
                        rules.add(tok_clean)

            if directive == "ignore-file":
                file_ignores = _merge(file_ignores, rules)
            elif directive == "ignore-line":
                line_ignores[idx] = _merge(line_ignores.get(idx), rules)
            elif directive == "ignore-next-line":
                line_ignores[idx + 1] = _merge(line_ignores.get(idx + 1), rules)

    return file_ignores, line_ignores


def _is_ignored(
    rule_id: str,
    line_no: int,
    file_ignores: set[str] | None,
    line_ignores: dict[int, set[str] | None],
) -> bool:
    rule_upper = rule_id.upper()
    if file_ignores is not None:
        if len(file_ignores) == 0 or rule_upper in file_ignores:
            return True
    ignored_at_line = line_ignores.get(line_no)
    if ignored_at_line is not None:
        if len(ignored_at_line) == 0 or rule_upper in ignored_at_line:
            return True
    return False


# ---------------------------------------------------------------------------
# Rule patterns
# ---------------------------------------------------------------------------

# 1. Kora Vega sister/sibling check
SISTER_TERM_RE = re.compile(
    r"\b(?:sister|sisters|sibling|siblings|hermana|hermanas|hermanastra)\b",
    re.IGNORECASE,
)
KORA_CONTEXT_RE = re.compile(r"\bkora(?:\s+vega)?\b", re.IGNORECASE)
NEGATED_SISTER_RE = re.compile(
    r"\b(?:never|not|no\s+es|nunca|neither|nor|rather\s+than|instead\s+of)\s+"
    r"(?:a\s+|his\s+|her\s+|their\s+|mileo(?:'s|\u2019s)?\s+|su\s+|la\s+)?"
    r"(?:younger\s+|older\s+|little\s+|twin\s+)?"
    r"(?:sister|sibling|hermana)\b",
    re.IGNORECASE,
)

# 2. Exact launch dates (public copy should say "2027" only)
_MONTHS_EN = (
    r"Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|"
    r"Nov(?:ember)?|Dec(?:ember)?"
)
_MONTHS_ES = (
    r"enero|febrero|marzo|abril|mayo|junio|julio|agosto|"
    r"septiembre|setiembre|octubre|noviembre|diciembre"
)
_DAY_NUM = r"(?:3[01]|[12]\d|0?[1-9])(?:st|nd|rd|th)?"
_NON_DATE_UNITS = r"(?!\s*(?:million|thousand|hundred|percent|%|chapters?|days?|years?|months?|minutes?|hours?|words?|miles?|meters?|px|hz)\b)"

EXACT_DATE_PATTERNS: tuple[re.Pattern[str], ...] = (
    # English: "April 6", "Feb 8, 2027", "Feb. 8th, 2027"
    re.compile(
        rf"\b(?:{_MONTHS_EN})\.?\s+{_DAY_NUM}{_NON_DATE_UNITS}(?:\s*,?\s*202[6-9])?\b"
    ),
    # Day-first English: "6 April 2027", "8 Feb 2027", "8th February"
    re.compile(
        rf"\b{_DAY_NUM}\s+(?:of\s+)?(?:{_MONTHS_EN})\.?(?:\s*,?\s*202[6-9])?\b"
    ),
    # Spanish: "8 de febrero", "6 de abril de 2027"
    re.compile(
        rf"\b{_DAY_NUM}\s+de\s+(?:{_MONTHS_ES})(?:\s+(?:de\s+)?202[6-9])?\b",
        re.IGNORECASE,
    ),
    # ISO date in launch window 2026-2029: "2027-02-08", "2027-04-06"
    re.compile(r"\b202[6-9]-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])\b"),
    # Slash dates in launch window: "02/08/2027", "4/6/2027"
    re.compile(r"\b(?:0?[1-9]|1[0-2])/(?:0?[1-9]|[12]\d|3[01])/202[6-9]\b"),
)

# 3. Store / marketplace names
STORE_NAME_RE = re.compile(
    r"\b(?:"
    r"Amazon(?:\.com)?|Kindle(?:\s+Unlimited|\s+Direct\s+Publishing)?|KDP|"
    r"Kobo|Apple\s+Books|iBooks|Barnes\s*(?:&|and)\s*Noble|Nook|"
    r"Gumroad|Smashwords|Draft2Digital|IngramSpark|Audible|"
    r"Google\s+Play\s+Books"
    r")\b",
    re.IGNORECASE,
)

# 4. Strict brand separation (book/film public copy vs GoalChain/crypto)
BRAND_SEPARATION_CI_RE = re.compile(
    r"\b(?:"
    r"GoalChain|Solana|token(?:s|omics|ized?)?|crypto(?:currency|currencies)?|"
    r"blockchain(?:s)?|web3|NFTs?|devnet|mainnet|on-?chain|DeFi|"
    r"memecoin(?:s)?|airdrop(?:s)?|smart\s+contract(?:s)?"
    r")\b",
    re.IGNORECASE,
)
# Case-sensitive SOL ticker (avoid false positives on Spanish "sol" / "solid" / "console")
BRAND_SEPARATION_SOL_RE = re.compile(r"(?:\$SOL\b|\bSOL\b)")

# 5. AI disclosure check
AI_DISCLOSURE_RE = re.compile(
    r"\b(?:made\s+with\s+ai|ai-generated|generated\s+with\s+ai|created\s+with\s+ai)\b",
    re.IGNORECASE,
)

# 6. Canon chapter count sanity check (v7.1 = 15 chapters + epilogue)
WRONG_CHAPTER_COUNT_RE = re.compile(
    r"\b(?!(?:15|fifteen)\b)(\d{1,2})\s+chapters\b",
    re.IGNORECASE,
)
FRACTURED_CODE_REF_RE = re.compile(r"\bfractured\s+code\b", re.IGNORECASE)

# 7. Film-prompt banned drift & character-lock rules
NEGATION_PREFIX_RE = re.compile(
    r"(?:\bno\b|\bnever\b|\bnot\b|\bwithout\b|\bavoid\b|\bforbid(?:s|den)?\b|\bzero\b)\s+"
    r"(?:on\s+|the\s+|a\s+|an\s+|any\s+|printed\s+|readable\s+|visible\s+){0,3}$",
    re.IGNORECASE,
)

FILM_DRIFT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("panel/layout drift", re.compile(r"\b(?:upper\s+frame|lower\s+frame|quad-?split|diptych|split-?screen|multi-?panel|storyboard\s+tiles?|insert\s+panel)\b", re.IGNORECASE)),
    ("title card drift", re.compile(r"\btitle\s+cards?\b", re.IGNORECASE)),
    ("screenplay cue 'SIERRA MARK'", re.compile(r"\bSIERRA\s+MARK\b")),
    ("screenplay cue 'Mark'", re.compile(r"(?:(?<!\w)Mark\b)")),
    ("editorial cut direction", re.compile(r"\bcut\s+to\b", re.IGNORECASE)),
    (
        "printed faction label on wardrobe/props",
        re.compile(
            r"(?:"
            r"\b(?:Resistencia|Resistance|NeuroSys|Nivel\s*7)\b[^.\n]{0,35}\b(?:label|logo|text|lettering|printed|patch|stenciled|embossed)\b|"
            r"\b(?:printed|labeled|lettering|stenciled|badge\s+text)\b[^.\n]{0,35}\b(?:Resistencia|Resistance|NeuroSys|Nivel\s*7)\b"
            r")",
            re.IGNORECASE,
        ),
    ),
)

_OTHER_CHAR_BREAK = r"(?:(?!\b(?:mileo|kora|sierra|okafor|riv)\b)[^.;\n—–])"

FILM_LOCK_DRIFT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "Mileo's Serpent Coil must be on LEFT wrist (never right wrist)",
        re.compile(
            r"\b(?:coil|bioluminescen\w*|indigo\s+(?:circuit|veins|glow|lines))\b[^.;\n]{0,60}\bright\s+(?:wrist|forearm)\b|"
            r"\bright\s+(?:wrist|forearm)\b[^.;\n]{0,60}\b(?:coil|bioluminescen\w*|indigo\s+(?:circuit|veins|glow|lines))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Sierra Catalano's scar must be on LEFT cheek (never right cheek)",
        re.compile(
            rf"\bsierra(?:\s+catalano)?\b{_OTHER_CHAR_BREAK}{{0,80}}\bscar\b[^.;\n]{{0,35}}\bright\s+cheek\b|"
            rf"\bsierra(?:\s+catalano)?\b{_OTHER_CHAR_BREAK}{{0,80}}\bright\s+cheek\s+scar\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Kora Vega's extraction scar must be behind RIGHT ear (never left ear)",
        re.compile(
            rf"\bkora(?:\s+vega)?\b{_OTHER_CHAR_BREAK}{{0,80}}\b(?:scar|ridge|extraction)\b[^.;\n]{{0,35}}\bleft\s+ear\b|"
            rf"\bkora(?:\s+vega)?\b{_OTHER_CHAR_BREAK}{{0,80}}\bleft\s+ear\s+(?:scar|ridge)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Kora Vega's bone-conduction implant must be on LEFT clavicle (never right clavicle)",
        re.compile(
            rf"\bkora(?:\s+vega)?\b{_OTHER_CHAR_BREAK}{{0,80}}\b(?:bone-?conduction|implant|clavicle)\b[^.;\n]{{0,35}}\bright\s+(?:clavicle|collarbone)\b|"
            r"\bright\s+(?:clavicle|collarbone)\b[^.;\n]{0,50}\b(?:bone-?conduction|implant)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Mileo Chen's canon eye color is vivid green",
        re.compile(
            rf"\bmileo(?:\s+chen)?\b{_OTHER_CHAR_BREAK}{{0,70}}\b(?:brown|blue|amber|hazel|dark)\s+eyes\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Kora Vega's canon eye color is brown with indigo flecks",
        re.compile(
            rf"\bkora(?:\s+vega)?\b{_OTHER_CHAR_BREAK}{{0,70}}\b(?:vivid\s+)?(?:green|blue|hazel)\s+eyes\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Sierra Catalano's canon eye color is hazel",
        re.compile(
            rf"\bsierra(?:\s+catalano)?\b{_OTHER_CHAR_BREAK}{{0,70}}\b(?:vivid\s+)?(?:green|blue|brown)\s+eyes\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Copper-bronze vest belongs to female Kora Vega only (never male/Mileo)",
        re.compile(
            rf"\b(?:male|man|mileo(?:\s+chen)?)\b{_OTHER_CHAR_BREAK}{{0,50}}\bcopper(?:-bronze)?\s+vest\b",
            re.IGNORECASE,
        ),
    ),
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def load_world_tokens(tokens_path: Path | None = None) -> dict[str, Any]:
    """Load WORLD_TOKENS.json if available, else return built-in fallback."""
    candidates: list[Path] = []
    if tokens_path is not None:
        candidates.append(tokens_path)
    else:
        repo_guess = Path(__file__).resolve().parents[2]
        candidates.append(
            repo_guess / "docs/publishing/the_neural_wars_trilogy/FILM/WORLD_TOKENS.json"
        )
        candidates.append(
            Path.cwd() / "docs/publishing/the_neural_wars_trilogy/FILM/WORLD_TOKENS.json"
        )

    for candidate in candidates:
        if candidate.is_file():
            try:
                data = json.loads(candidate.read_text(encoding="utf-8"))
                if isinstance(data, dict) and "characters" in data and "locations" in data:
                    return data
            except (OSError, json.JSONDecodeError):
                pass
    return BUILTIN_WORLD_TOKENS


def _offset_to_line_col(text: str, offset: int) -> tuple[int, int]:
    line = text.count("\n", 0, offset) + 1
    last_nl = text.rfind("\n", 0, offset)
    col = offset + 1 if last_nl == -1 else offset - last_nl
    return line, col


def _line_snippet(lines: Sequence[str], line_no: int, max_len: int = 120) -> str:
    if 1 <= line_no <= len(lines):
        snippet = lines[line_no - 1].strip()
        if len(snippet) > max_len:
            return snippet[: max_len - 1] + "…"
        return snippet
    return ""


def _is_negated(text: str, match_start: int) -> bool:
    """Return True if match_start is immediately preceded by an explicit negative."""
    window = text[max(0, match_start - 48) : match_start]
    # Trim trailing quotes/punctuation right before the token
    window_clean = re.sub(r'["\'`\u201c\u2018(\[]+\s*$', "", window)
    if NEGATION_PREFIX_RE.search(window_clean):
        return True
    # Also check comma-separated negative list like "NO readable text, NO logos, NO upper frame"
    if re.search(r"\b(?:NO|never|without)\b[^.;\n]{0,40}$", window_clean, re.IGNORECASE):
        # Only treat as list negation if no clause-breaking verb/conjunction resets polarity
        tail = re.split(r"\b(?:NO|never|without)\b", window_clean, flags=re.IGNORECASE)[-1]
        if not re.search(r"\b(?:but|however|with|featuring|shows|wearing|has)\b", tail, re.IGNORECASE):
            return True
    return False


def _find_json_key_line(lines: Sequence[str], key: str, value_prefix: str, start_idx: int = 0) -> int:
    """Best-effort locator for a JSON field line number (1-based)."""
    key_pat = f'"{key}"'
    needle = value_prefix[:32]
    for i in range(start_idx, len(lines)):
        if key_pat in lines[i]:
            if not needle or needle in lines[i] or (i + 1 < len(lines) and needle in lines[i + 1]):
                return i + 1
    for i in range(start_idx, len(lines)):
        if key_pat in lines[i]:
            return i + 1
    return 1


# ---------------------------------------------------------------------------
# Rule runners
# ---------------------------------------------------------------------------

def _check_kora_relation(
    file_label: str,
    text: str,
    lines: Sequence[str],
    file_ignores: set[str] | None,
    line_ignores: dict[int, set[str] | None],
) -> list[Finding]:
    findings: list[Finding] = []
    for m in SISTER_TERM_RE.finditer(text):
        start, end = m.span()
        ctx_start = max(0, start - 120)
        ctx_end = min(len(text), end + 120)
        context = text[ctx_start:ctx_end]

        # Restrict context to roughly the same sentence/paragraph (don't cross blank lines)
        rel_start = start - ctx_start
        before = context[:rel_start]
        after = context[rel_start:]
        if "\n\n" in before:
            before = before.split("\n\n")[-1]
        if "\n\n" in after:
            after = after.split("\n\n")[0]
        local_ctx = before + after

        if not KORA_CONTEXT_RE.search(local_ctx):
            continue
        # Avoid false positive on explicit canon negation like "never Mileo's sister"
        neg_window = text[max(0, start - 45) : min(len(text), end + 5)]
        if NEGATED_SISTER_RE.search(neg_window):
            continue

        line_no, col = _offset_to_line_col(text, start)
        if _is_ignored("CANON-KORA-RELATION", line_no, file_ignores, line_ignores):
            continue
        findings.append(
            Finding(
                file=file_label,
                line=line_no,
                column=col,
                rule_id="CANON-KORA-RELATION",
                severity="error",
                message=(
                    f"Kora Vega relationship drift ('{m.group(0)}'): "
                    "Kora Vega is Mileo Chen's PARTNER, never his sister/sibling."
                ),
                snippet=_line_snippet(lines, line_no),
                match=m.group(0),
            )
        )
    return findings


def _check_book_public_rules(
    file_label: str,
    text: str,
    lines: Sequence[str],
    file_ignores: set[str] | None,
    line_ignores: dict[int, set[str] | None],
    require_ai_disclosure: bool,
) -> list[Finding]:
    findings: list[Finding] = []

    # Exact launch dates
    seen_date_spans: set[tuple[int, int]] = set()
    for pat in EXACT_DATE_PATTERNS:
        for m in pat.finditer(text):
            span = m.span()
            if any(s <= span[0] and span[1] <= e for s, e in seen_date_spans):
                continue
            seen_date_spans.add(span)
            line_no, col = _offset_to_line_col(text, span[0])
            if _is_ignored("CANON-NO-EXACT-DATE", line_no, file_ignores, line_ignores):
                continue
            findings.append(
                Finding(
                    file=file_label,
                    line=line_no,
                    column=col,
                    rule_id="CANON-NO-EXACT-DATE",
                    severity="error",
                    message=(
                        f"Exact date '{m.group(0)}' forbidden in public copy; "
                        "use '2027' only."
                    ),
                    snippet=_line_snippet(lines, line_no),
                    match=m.group(0),
                )
            )

    # Store names
    for m in STORE_NAME_RE.finditer(text):
        line_no, col = _offset_to_line_col(text, m.start())
        if _is_ignored("CANON-NO-STORE-NAMES", line_no, file_ignores, line_ignores):
            continue
        findings.append(
            Finding(
                file=file_label,
                line=line_no,
                column=col,
                rule_id="CANON-NO-STORE-NAMES",
                severity="error",
                message=(
                    f"Store/marketplace name '{m.group(0)}' is forbidden in public copy."
                ),
                snippet=_line_snippet(lines, line_no),
                match=m.group(0),
            )
        )

    # Brand separation (case-insensitive terms + case-sensitive SOL)
    for pat in (BRAND_SEPARATION_CI_RE, BRAND_SEPARATION_SOL_RE):
        for m in pat.finditer(text):
            line_no, col = _offset_to_line_col(text, m.start())
            if _is_ignored("CANON-BRAND-SEPARATION", line_no, file_ignores, line_ignores):
                continue
            findings.append(
                Finding(
                    file=file_label,
                    line=line_no,
                    column=col,
                    rule_id="CANON-BRAND-SEPARATION",
                    severity="error",
                    message=(
                        f"Brand-separation leak ('{m.group(0)}'): book/film public pages "
                        "must have ZERO GoalChain/Solana/crypto/token/web3 mentions."
                    ),
                    snippet=_line_snippet(lines, line_no),
                    match=m.group(0),
                )
            )

    # Canon chapter count sanity warning (Fractured Code = 15 chapters + epilogue)
    if FRACTURED_CODE_REF_RE.search(text):
        for m in WRONG_CHAPTER_COUNT_RE.finditer(text):
            count_val = int(m.group(1))
            if count_val < 5 or count_val > 40:
                continue
            line_no, col = _offset_to_line_col(text, m.start())
            if _is_ignored("CANON-CHAPTER-COUNT", line_no, file_ignores, line_ignores):
                continue
            findings.append(
                Finding(
                    file=file_label,
                    line=line_no,
                    column=col,
                    rule_id="CANON-CHAPTER-COUNT",
                    severity="warning",
                    message=(
                        f"Possible chapter count drift ('{m.group(0)}'): "
                        "Fractured Code v7.1 canon is 15 chapters + epilogue."
                    ),
                    snippet=_line_snippet(lines, line_no),
                    match=m.group(0),
                )
            )

    # Optional AI disclosure check
    if require_ai_disclosure and not _is_ignored(
        "CANON-AI-DISCLOSURE", 1, file_ignores, line_ignores
    ):
        if not AI_DISCLOSURE_RE.search(text):
            findings.append(
                Finding(
                    file=file_label,
                    line=1,
                    column=1,
                    rule_id="CANON-AI-DISCLOSURE",
                    severity="error",
                    message=(
                        "Missing honest 'Made with AI' disclosure "
                        "(--require-ai-disclosure enabled)."
                    ),
                    snippet=_line_snippet(lines, 1),
                    match="",
                )
            )

    return findings


def _check_prompt_text_block(
    file_label: str,
    block_text: str,
    base_line: int,
    lines: Sequence[str],
    file_ignores: set[str] | None,
    line_ignores: dict[int, set[str] | None],
    context_prefix: str = "",
) -> list[Finding]:
    findings: list[Finding] = []

    for label, pat in FILM_DRIFT_PATTERNS:
        for m in pat.finditer(block_text):
            if _is_negated(block_text, m.start()):
                continue
            rel_line, col = _offset_to_line_col(block_text, m.start())
            line_no = base_line + rel_line - 1
            if _is_ignored("FILM-BANNED-DRIFT", line_no, file_ignores, line_ignores):
                continue
            prefix = f"[{context_prefix}] " if context_prefix else ""
            findings.append(
                Finding(
                    file=file_label,
                    line=line_no,
                    column=col,
                    rule_id="FILM-BANNED-DRIFT",
                    severity="error",
                    message=f"{prefix}Banned prompt drift ({label}): '{m.group(0)}'.",
                    snippet=_line_snippet(lines, line_no),
                    match=m.group(0),
                )
            )

    for reason, pat in FILM_LOCK_DRIFT_PATTERNS:
        for m in pat.finditer(block_text):
            if _is_negated(block_text, m.start()):
                continue
            # Also check if the anatomical side itself is negated inside the matched span
            if re.search(r"\b(?:never|not|no)\s+(?:on\s+)?(?:right|left)\b", m.group(0), re.IGNORECASE):
                continue
            rel_line, col = _offset_to_line_col(block_text, m.start())
            line_no = base_line + rel_line - 1
            if _is_ignored("FILM-CHAR-LOCK-DRIFT", line_no, file_ignores, line_ignores):
                continue
            prefix = f"[{context_prefix}] " if context_prefix else ""
            findings.append(
                Finding(
                    file=file_label,
                    line=line_no,
                    column=col,
                    rule_id="FILM-CHAR-LOCK-DRIFT",
                    severity="error",
                    message=f"{prefix}Character lock contradiction: {reason}.",
                    snippet=_line_snippet(lines, line_no),
                    match=m.group(0),
                )
            )

    return findings


def _check_film_prompt_rules(
    file_label: str,
    path: Path,
    text: str,
    lines: Sequence[str],
    file_ignores: set[str] | None,
    line_ignores: dict[int, set[str] | None],
    world_tokens: dict[str, Any],
) -> list[Finding]:
    findings: list[Finding] = []
    valid_chars = set(world_tokens.get("characters", {}).keys())
    valid_locs = set(world_tokens.get("locations", {}).keys())
    locked_chars = {
        cid
        for cid, meta in world_tokens.get("characters", {}).items()
        if isinstance(meta, dict) and meta.get("lock_sheet_id")
    }

    if path.suffix.lower() == ".json":
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            # Fall back to scanning raw text
            return _check_prompt_text_block(
                file_label, text, 1, lines, file_ignores, line_ignores
            )

        if isinstance(payload, dict) and payload.get("_canon_lint_ignore") is True:
            return []

        shots = payload.get("shots") if isinstance(payload, dict) else None
        if isinstance(shots, list):
            search_cursor = 0
            for idx, shot in enumerate(shots):
                if not isinstance(shot, dict):
                    continue
                if shot.get("_canon_lint_ignore") is True:
                    continue
                shot_id = str(shot.get("id") or f"shot[{idx}]")
                shot_line = _find_json_key_line(lines, "id", shot_id, search_cursor)
                search_cursor = max(search_cursor, shot_line - 1)

                # Validate WORLD_TOKENS character_ids / character_id
                cids: list[str] = []
                if isinstance(shot.get("character_ids"), list):
                    cids.extend(str(c) for c in shot["character_ids"])
                if isinstance(shot.get("character_id"), str) and shot["character_id"]:
                    cids.append(shot["character_id"])

                for cid in cids:
                    if cid not in valid_chars and not _is_ignored(
                        "FILM-SCHEMA-TOKENS", shot_line, file_ignores, line_ignores
                    ):
                        findings.append(
                            Finding(
                                file=file_label,
                                line=shot_line,
                                column=1,
                                rule_id="FILM-SCHEMA-TOKENS",
                                severity="error",
                                message=(
                                    f"[{shot_id}] Unknown character_id '{cid}' "
                                    f"(not in WORLD_TOKENS.characters: {sorted(valid_chars)})."
                                ),
                                snippet=_line_snippet(lines, shot_line),
                                match=cid,
                            )
                        )

                # Check lock_sheet_id warning when locked principal is listed
                has_locked = [c for c in cids if c in locked_chars]
                if has_locked and not (shot.get("lock_sheet_id") or shot.get("lock_sheet_ids")):
                    if not _is_ignored("FILM-SCHEMA-TOKENS", shot_line, file_ignores, line_ignores):
                        findings.append(
                            Finding(
                                file=file_label,
                                line=shot_line,
                                column=1,
                                rule_id="FILM-SCHEMA-TOKENS",
                                severity="warning",
                                message=(
                                    f"[{shot_id}] Locked principal(s) {has_locked} present "
                                    "without lock_sheet_id / lock_sheet_ids."
                                ),
                                snippet=_line_snippet(lines, shot_line),
                                match=",".join(has_locked),
                            )
                        )

                loc_id = shot.get("location_id")
                if isinstance(loc_id, str) and loc_id and loc_id not in valid_locs:
                    if not _is_ignored("FILM-SCHEMA-TOKENS", shot_line, file_ignores, line_ignores):
                        findings.append(
                            Finding(
                                file=file_label,
                                line=shot_line,
                                column=1,
                                rule_id="FILM-SCHEMA-TOKENS",
                                severity="error",
                                message=(
                                    f"[{shot_id}] Unknown location_id '{loc_id}' "
                                    "not found in WORLD_TOKENS.locations."
                                ),
                                snippet=_line_snippet(lines, shot_line),
                                match=loc_id,
                            )
                        )

                # Inspect prompt fields ONLY (not editorial action/cues fields)
                for field_name in ("image_prompt", "video_prompt"):
                    pval = shot.get(field_name)
                    if isinstance(pval, str) and pval.strip():
                        p_line = _find_json_key_line(lines, field_name, pval, search_cursor)
                        findings.extend(
                            _check_prompt_text_block(
                                file_label,
                                pval,
                                p_line,
                                lines,
                                file_ignores,
                                line_ignores,
                                context_prefix=f"{shot_id}.{field_name}",
                            )
                        )
            return findings

        # Generic JSON file with top-level prompt keys
        if isinstance(payload, dict):
            prompt_keys = [
                k for k in ("image_prompt", "video_prompt", "prompt") if isinstance(payload.get(k), str)
            ]
            if prompt_keys:
                for k in prompt_keys:
                    p_line = _find_json_key_line(lines, k, payload[k], 0)
                    findings.extend(
                        _check_prompt_text_block(
                            file_label,
                            payload[k],
                            p_line,
                            lines,
                            file_ignores,
                            line_ignores,
                            context_prefix=k,
                        )
                    )
                return findings

    findings.extend(
        _check_prompt_text_block(
            file_label, text, 1, lines, file_ignores, line_ignores
        )
    )
    return findings


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def discover_files(
    targets: Sequence[Path],
    extensions: Sequence[str] = DEFAULT_EXTENSIONS,
) -> tuple[list[Path], list[Path]]:
    """Collect matching files recursively from targets.

    Returns (found_files, missing_targets).
    """
    ext_set = {e.lower() if e.startswith(".") else f".{e.lower()}" for e in extensions}
    found: list[Path] = []
    missing: list[Path] = []
    seen: set[Path] = set()

    for target in targets:
        if not target.exists():
            missing.append(target)
            continue
        if target.is_file():
            resolved = target.resolve()
            if resolved not in seen:
                seen.add(resolved)
                found.append(target)
            continue

        for root, dirs, files in os.walk(target):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
            for fname in sorted(files):
                fpath = Path(root) / fname
                if fpath.suffix.lower() in ext_set:
                    resolved = fpath.resolve()
                    if resolved not in seen:
                        seen.add(resolved)
                        found.append(fpath)

    return found, missing


def lint_text(
    text: str,
    *,
    file_label: str = "<memory>",
    path: Path | None = None,
    profile: str = "book-public",
    require_ai_disclosure: bool = False,
    world_tokens: dict[str, Any] | None = None,
) -> list[Finding]:
    """Lint an in-memory text payload and return deterministic sorted findings."""
    if profile not in ("book-public", "film-prompt", "all"):
        raise ValueError(f"Unsupported profile: {profile!r}")

    lines = text.splitlines()
    file_ignores, line_ignores = _parse_pragmas(lines)
    tokens = world_tokens if world_tokens is not None else load_world_tokens()

    findings: list[Finding] = []
    findings.extend(
        _check_kora_relation(file_label, text, lines, file_ignores, line_ignores)
    )

    if profile in ("book-public", "all"):
        findings.extend(
            _check_book_public_rules(
                file_label,
                text,
                lines,
                file_ignores,
                line_ignores,
                require_ai_disclosure=require_ai_disclosure,
            )
        )

    if profile in ("film-prompt", "all"):
        findings.extend(
            _check_film_prompt_rules(
                file_label,
                path or Path(file_label),
                text,
                lines,
                file_ignores,
                line_ignores,
                tokens,
            )
        )

    # Deduplicate identical findings on the same position+rule and sort deterministically
    unique: dict[tuple[str, int, int, str, str], Finding] = {}
    for f in findings:
        key = (f.file, f.line, f.column, f.rule_id, f.match)
        if key not in unique:
            unique[key] = f

    return sorted(
        unique.values(),
        key=lambda f: (f.file, f.line, f.column, f.rule_id),
    )


def lint_file(
    path: Path,
    *,
    profile: str = "book-public",
    require_ai_disclosure: bool = False,
    world_tokens: dict[str, Any] | None = None,
    base_dir: Path | None = None,
) -> list[Finding]:
    """Read and lint a single file on disk."""
    text = path.read_text(encoding="utf-8", errors="replace")
    if base_dir is not None:
        try:
            label = path.resolve().relative_to(base_dir.resolve()).as_posix()
        except ValueError:
            label = path.as_posix()
    else:
        label = path.as_posix()
    return lint_text(
        text,
        file_label=label,
        path=path,
        profile=profile,
        require_ai_disclosure=require_ai_disclosure,
        world_tokens=world_tokens,
    )


# ---------------------------------------------------------------------------
# Output formatters (text, JSON, SARIF 2.1.0)
# ---------------------------------------------------------------------------

def format_text_report(
    findings: Sequence[Finding],
    files_scanned: int,
    profile: str,
    use_color: bool = False,
) -> str:
    red = "\033[31m" if use_color else ""
    yellow = "\033[33m" if use_color else ""
    green = "\033[32m" if use_color else ""
    cyan = "\033[36m" if use_color else ""
    bold = "\033[1m" if use_color else ""
    dim = "\033[2m" if use_color else ""
    reset = "\033[0m" if use_color else ""

    errors = sum(1 for f in findings if f.severity == "error")
    warnings = sum(1 for f in findings if f.severity == "warning")

    out: list[str] = []
    for f in findings:
        sev_color = red if f.severity == "error" else yellow
        out.append(
            f"{bold}{f.file}:{f.line}:{f.column}{reset} "
            f"{sev_color}{f.severity.upper()}{reset} "
            f"{cyan}[{f.rule_id}]{reset} {f.message}"
        )
        if f.snippet:
            out.append(f"  {dim}> {f.snippet}{reset}")

    status_color = green if errors == 0 else red
    status_word = "PASS" if errors == 0 else "FAIL"
    out.append(
        f"{bold}{status_color}{status_word}{reset} "
        f"(profile={profile}, files={files_scanned}, "
        f"errors={errors}, warnings={warnings})"
    )
    return "\n".join(out)


def format_json_report(
    findings: Sequence[Finding],
    files_scanned: int,
    profile: str,
) -> str:
    errors = sum(1 for f in findings if f.severity == "error")
    warnings = sum(1 for f in findings if f.severity == "warning")
    payload = {
        "schema_version": "1.0.0",
        "tool": TOOL_NAME,
        "tool_version": TOOL_VERSION,
        "profile": profile,
        "files_scanned": files_scanned,
        "error_count": errors,
        "warning_count": warnings,
        "status": "pass" if errors == 0 else "fail",
        "findings": [f.to_dict() for f in findings],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False)


def format_sarif_report(
    findings: Sequence[Finding],
    profile: str,
) -> str:
    rules_list = []
    for rule_id, meta in sorted(RULE_METADATA.items()):
        rules_list.append(
            {
                "id": rule_id,
                "name": meta["name"],
                "shortDescription": {"text": meta["shortDescription"]},
                "defaultConfiguration": {"level": meta["defaultLevel"]},
                "properties": {"profile": meta["profile"], "canonVersion": "v7.1"},
            }
        )

    results = []
    for f in findings:
        uri = f.file.replace("\\", "/")
        results.append(
            {
                "ruleId": f.rule_id,
                "level": "error" if f.severity == "error" else "warning",
                "message": {"text": f.message},
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {"uri": uri},
                            "region": {
                                "startLine": max(1, f.line),
                                "startColumn": max(1, f.column),
                                "snippet": {"text": f.snippet},
                            },
                        }
                    }
                ],
            }
        )

    sarif = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": TOOL_NAME,
                        "version": TOOL_VERSION,
                        "informationUri": "https://goalworld.fun/book.html",
                        "rules": rules_list,
                    }
                },
                "properties": {"profile": profile},
                "results": results,
            }
        ],
    }
    return json.dumps(sarif, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------

def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="canon_lint",
        description=(
            "The Neural Wars (Fractured Code v7.1) Canon & Brand-Separation Linter. "
            "Exit codes: 0=clean, 1=errors found, 2=bad usage/no files."
        ),
    )
    parser.add_argument(
        "paths",
        nargs="+",
        help="File(s) or directory(ies) to scan recursively.",
    )
    parser.add_argument(
        "--profile",
        choices=("book-public", "film-prompt", "all"),
        default="book-public",
        help="Rule profile to enforce (default: book-public).",
    )
    parser.add_argument(
        "--require-ai-disclosure",
        action="store_true",
        help="Require an explicit 'Made with AI' / AI disclosure in every scanned file.",
    )
    parser.add_argument(
        "--format",
        choices=("text", "json", "sarif"),
        default="text",
        help="Output format (default: text).",
    )
    parser.add_argument(
        "--color",
        choices=("auto", "always", "never"),
        default="auto",
        help="ANSI color mode for text output (default: auto).",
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
        help="Optional explicit path to WORLD_TOKENS.json for film-prompt validation.",
    )
    parser.add_argument(
        "--fail-on-warning",
        action="store_true",
        help="Exit with code 1 if warnings are reported (not just errors).",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        default=None,
        help="Optional path to write report instead of stdout.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
        return 0 if code == 0 else 2

    extensions = [e.strip() for e in args.ext.split(",") if e.strip()]
    if not extensions:
        print("Error: --ext must specify at least one file extension.", file=sys.stderr)
        return 2

    targets = [Path(p) for p in args.paths]
    files, missing = discover_files(targets, extensions=extensions)
    if missing:
        for m in missing:
            print(f"Error: path not found: {m}", file=sys.stderr)
        return 2
    if not files:
        print("Error: no matching files found to lint.", file=sys.stderr)
        return 2

    world_tokens = load_world_tokens(args.world_tokens)
    all_findings: list[Finding] = []
    for fpath in files:
        all_findings.extend(
            lint_file(
                fpath,
                profile=args.profile,
                require_ai_disclosure=args.require_ai_disclosure,
                world_tokens=world_tokens,
            )
        )

    use_color = (
        args.color == "always"
        or (args.color == "auto" and sys.stdout.isatty() and args.output is None)
    )
    if args.format == "json":
        rendered = format_json_report(all_findings, len(files), args.profile)
    elif args.format == "sarif":
        rendered = format_sarif_report(all_findings, args.profile)
    else:
        rendered = format_text_report(
            all_findings, len(files), args.profile, use_color=use_color
        )

    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)

    error_count = sum(1 for f in all_findings if f.severity == "error")
    warning_count = sum(1 for f in all_findings if f.severity == "warning")
    if error_count > 0 or (args.fail_on_warning and warning_count > 0):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
