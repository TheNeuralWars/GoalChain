#!/usr/bin/env python3
"""Offline, zero-dependency Fractured Code Reader Accessibility, Typography & Canon v7.1 Audit CLI.

Audits the built GoalWorld literary reader surfaces (dist/book.html, dist/reader.html,
companion literary pages, reader CSS tokens, and reader JS) using Python 3 stdlib only.

Audit pillars:
  1. Reader Controls & Accessibility (WCAG 2.1 / ARIA):
     - Font-size (S/M/L), theme (Obsidian/Amber Terminal/Paper Sepia), and line-height controls
       with accessible names, valid ARIA states, native keyboard focusability, and defaults.
     - Reading progress bar (role="progressbar", aria-valuemin/max/now, valid target selector).
     - Skip-link + target, semantic landmarks (<header>, <nav>, single <main>, <footer>),
       distinct <nav> labels, zero duplicate IDs, valid aria-controls/aria-labelledby/label[for],
       zero positive tabindex, image alt attributes, and persistent SR live-region JS checks.
  2. Typography & Mobile Resilience:
     - Safe reader line-height bounds (standard & relaxed), monotonic readable font sizes,
       comfortable reading measure (45ch-80ch), prefers-reduced-motion media query,
       visible :focus-visible outlines (global + reader-surface), mobile <=480px responsive rules,
       44px mobile touch-target rules, horizontal overflow guards, and sticky anchor clearance.
  3. WCAG 2.1 Contrast Math (stdlib RGB relative luminance + Porter-Duff alpha compositing):
     - Parses CSS custom properties from :root, .reader-surface, and all .reader-surface[data-theme=*].
     - Verifies all foreground/background pairs meet WCAG AA (>= 4.5:1) and reports AAA (>= 7.0:1).
     - Enforces AAA (>= 7.0:1) on primary reading body prose (--r-ink on --r-bg) in --strict mode.
  4. Canon v7.1 & Kit Waitlist Form 10366763 Integrity:
     - Verifies Kit form 10366763 action, data-kit-endpoint, POST method, email/ARC inputs, and status region.
     - Verifies 15 chapters + epilogue, Kora Vega = partner (never sister), $0.99 launch week / $3.99 regular,
       2027 only (no exact 2027 launch dates), Neo-Citania (never Neo-Veridia), honest Made with AI label,
       zero marketplace/pre-order claims, and zero GoalChain/Solana/crypto/web3 leaks on book surfaces & JS.

Usage:
  python3 goalworld_site/tools/reader_a11y_canon_audit.py [DIST_DIR] [--strict] [--json]

Exit codes:
  0  Audit passed (all checks pass; in default mode, warnings are reported without failing)
  1  Audit failed (one or more error findings, or any warning in --strict mode)
  2  Usage or target path error (missing dist directory or core reader files)
"""
from __future__ import annotations

import argparse
import collections
import colorsys
import dataclasses
import html
import json
import math
import os
import re
import sys
from html.parser import HTMLParser
from typing import Any, Dict, FrozenSet, Iterable, List, Optional, Sequence, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DIST_DIR = os.path.join(os.path.dirname(HERE), "dist")

SKIP_TEXT_TAGS = frozenset({"script", "style", "noscript", "template"})
VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)

# WCAG 2.1 contrast thresholds (normal text)
WCAG_AA_RATIO = 4.5
WCAG_AAA_RATIO = 7.0

# Safe typography bounds for long-form literary reading (WCAG 1.4.8 / editorial ergonomics)
MIN_BODY_LINE_HEIGHT = 1.5
MIN_READER_STANDARD_LH = 1.5
MAX_READER_STANDARD_LH = 2.2
MIN_READER_RELAXED_LH = 1.8
MAX_READER_RELAXED_LH = 2.5
MIN_FONT_SM_REM = 0.875
MIN_FONT_MD_REM = 1.0
MAX_FONT_LG_REM = 2.0
MIN_MEASURE_CH = 45.0
MAX_MEASURE_CH = 80.0

KIT_FORM_ID = "10366763"
KIT_ENDPOINT = f"https://app.kit.com/forms/{KIT_FORM_ID}/subscriptions"
KIT_WRONG_FORM_RX = re.compile(rf"app\.kit\.com/forms/(?!{KIT_FORM_ID}\b)\d+", re.IGNORECASE)

REQUIRED_READER_THEMES: Tuple[str, ...] = ("obsidian", "terminal", "sepia")

BRAND_FORBIDDEN_PATTERNS: Tuple[Tuple[str, str], ...] = (
    ("brand-goalchain", r"\bGoalChain\b"),
    ("brand-solana", r"\bSolana\b"),
    ("brand-crypto", r"\bcrypto(?:currenc(?:y|ies))?\b"),
    ("brand-token", r"\btokens?\b"),
    ("brand-blockchain", r"\bblockchain\b"),
    ("brand-web3", r"\bweb3\b"),
    ("brand-wallet", r"\bwallet\b"),
    ("brand-matchday", r"\bMatchday\b"),
    ("brand-devnet", r"\bDevnet\b"),
    ("brand-play-domain", r"play\.goalworld\.fun"),
    ("brand-nft", r"\bNFTs?\b"),
    ("brand-onchain", r"\bon[\s\-\u2010-\u2015]?chain\b"),
    ("brand-smart-contract", r"\bsmart\s+contracts?\b"),
    ("brand-airdrop", r"\bairdrops?\b"),
    ("brand-staking", r"\bstaking\b"),
    ("brand-memecoin", r"\bmemecoins?\b"),
)

STORE_FORBIDDEN_PATTERNS: Tuple[Tuple[str, str], ...] = (
    ("store-amazon", r"\bAmazon\b"),
    ("store-kindle", r"\bKindle\b"),
    ("store-kobo", r"\bKobo\b"),
    ("store-apple-books", r"Apple\s+Books"),
    ("store-google-play-books", r"Google\s+Play\s+Books"),
    ("store-gumroad", r"\bGumroad\b"),
    ("store-barnes-noble", r"Barnes\s*(?:&|and)\s*Noble"),
    ("store-kdp", r"\bKDP\b"),
    ("store-audible", r"\bAudible\b"),
    ("store-bookshop", r"\bBookshop(?:\.org)?\b"),
    ("store-ingramspark", r"\bIngramSpark\b"),
    ("store-draft2digital", r"\bDraft2Digital\b"),
    ("store-smashwords", r"\bSmashwords\b"),
    ("store-nook", r"\bNook\b"),
    ("store-preorder", r"\bpre[\s\-\u2010-\u2015]?order(?:s|ing)?\b"),
    ("store-available-now", r"\b(?:available|buy|order|out)\s+now\b"),
)

_MONTH_PAT = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|"
    r"Aug(?:ust)?|Sept(?:ember)?|Sep|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?"
)

EXACT_DATE_2027_PATTERNS: Tuple[str, ...] = (
    rf"\b{_MONTH_PAT}\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s*2027)?\b",
    rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH_PAT}\s+2027\b",
    rf"\b{_MONTH_PAT}\s+2027\b",
    r"\bQ[1-4]\s*2027\b",
    r"\b2027[-/.]\d{1,2}[-/.]\d{1,2}\b",
    r"\b\d{1,2}[-/.]\d{1,2}[-/.]2027\b",
)

AI_VOICE_FORBIDDEN_RX = re.compile(r"\bAI voices?\b|\bTTS\b|text[- ]to[- ]speech", re.IGNORECASE)
KORA_SISTER_RX = re.compile(
    r"Kora\s+Vega[\s\S]{0,120}\bsister\b|\bsister\b[\s\S]{0,120}Kora\s+Vega|"
    r"Kora[^.?!]{0,100}\bsister\b|\bsister\b[^.?!]{0,100}Kora",
    re.IGNORECASE,
)
KORA_PARTNER_RX = re.compile(
    r"Kora\s+Vega(?!(?:[^.?!]{0,80}\b(?:not|never|no\s+longer)\b[^.?!]{0,40}\bpartner\b))[^.?!]{0,140}\bpartner\b|"
    r"(?<!\bnot\s)(?<!\bnever\s)\bpartner\b[^.?!]{0,100}Kora\s+Vega",
    re.IGNORECASE,
)
CHAPTERS_EPILOGUE_RX = re.compile(r"15\s+chapters\s*\+\s*epilogue", re.IGNORECASE)
CONFLICTING_CHAPTERS_RX = re.compile(r"\b(?!15\b)\d{1,2}\s+chapters\b", re.IGNORECASE)
PRICING_DRIFT_RX = re.compile(r"\$(?!0\.99\b|3\.99\b)\d+\.\d{2}\b")
SITE_JS_404_ROUTER_RX = re.compile(
    r"var\s+nf\s*=\s*document\.querySelector\(\s*[\"']\[data-nf-search\][\"']\s*\)\s*;\s*"
    r"if\s*\(\s*nf\s*\)\s*\{\s*var\s+MAP\s*=\s*\[[^\n;]+\]\s*;",
    re.DOTALL,
)
NEO_VERIDIA_RX = re.compile(r"Neo[\s\-\u2010-\u2015]?Veridia", re.IGNORECASE)
VOICE_OF_VOID_RX = re.compile(r"Voice\s+of\s+the\s+Void", re.IGNORECASE)
EXPANSION_BOAST_RX = re.compile(r"17\s?k\b[^.]{0,40}74\s?k|17,000[^.]{0,40}74,000", re.IGNORECASE)
INVEST_FORBIDDEN_RX = re.compile(
    r"play[- ]to[- ]earn|buyback|burn\s+mechanism|\binvest(?:ment|ors?)?\b|revenue[- ]share",
    re.IGNORECASE,
)
INVEST_DISCLAIMER_RX = re.compile(r"(?:never|not|no|nor|nothing|without)\b[^.]{0,60}$", re.IGNORECASE)


@dataclasses.dataclass
class Finding:
    pillar: str
    check_id: str
    severity: str  # "error" | "warn"
    target: str
    message: str

    def to_dict(self) -> Dict[str, str]:
        return {
            "pillar": self.pillar,
            "check_id": self.check_id,
            "severity": self.severity,
            "target": self.target,
            "message": self.message,
        }


@dataclasses.dataclass
class ContrastResult:
    theme: str
    pair: str
    fg_token: str
    bg_token: str
    fg_hex: str
    bg_hex: str
    ratio: float
    passes_aa: bool
    passes_aaa: bool
    wcag_level: str  # "AAA" | "AA" | "FAIL"
    is_primary_prose: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "theme": self.theme,
            "pair": self.pair,
            "fg_token": self.fg_token,
            "bg_token": self.bg_token,
            "fg_hex": self.fg_hex,
            "bg_hex": self.bg_hex,
            "ratio": round(self.ratio, 2),
            "passes_aa": self.passes_aa,
            "passes_aaa": self.passes_aaa,
            "wcag_level": self.wcag_level,
            "is_primary_prose": self.is_primary_prose,
        }


# ---------------------------------------------------------------------------
# Color & WCAG 2.1 Contrast Math (stdlib only)
# ---------------------------------------------------------------------------

RGBA = Tuple[float, float, float, float]
RGB = Tuple[float, float, float]

NAMED_COLORS: Dict[str, RGBA] = {
    "black": (0.0, 0.0, 0.0, 1.0),
    "white": (255.0, 255.0, 255.0, 1.0),
    "transparent": (0.0, 0.0, 0.0, 0.0),
}


_IMPORTANT_RX = re.compile(r"\s*!important\s*$", re.IGNORECASE)


def _strip_important(val: str) -> str:
    return _IMPORTANT_RX.sub("", val.strip()).strip()


def _parse_alpha_token(alpha_tok: str) -> Optional[float]:
    tok = alpha_tok.strip()
    if not tok:
        return None
    try:
        if tok.endswith("%"):
            a = float(tok[:-1]) / 100.0
        else:
            a = float(tok)
    except ValueError:
        return None
    if not math.isfinite(a):
        return None
    return max(0.0, min(1.0, a))


def _split_func_color_args(inner: str) -> Optional[Tuple[List[str], Optional[str]]]:
    """Parse CSS Color 3 (comma) or CSS Color 4 (space / slash) functional color arguments."""
    text = inner.strip()
    if not text:
        return None
    if "/" in text:
        if "," in text:
            return None
        rgb_part, alpha_part = text.split("/", 1)
        if "/" in alpha_part:
            return None
        parts = rgb_part.split()
        alpha_str = alpha_part.strip()
        if not alpha_str or len(alpha_str.split()) != 1:
            return None
        return (parts, alpha_str) if len(parts) == 3 else None

    if "," in text:
        raw_parts = [p.strip() for p in text.split(",")]
        if any(not p for p in raw_parts):
            return None
        if len(raw_parts) == 3:
            return (raw_parts, None)
        if len(raw_parts) == 4:
            return (raw_parts[:3], raw_parts[3])
        return None

    parts = text.split()
    if len(parts) == 3:
        return (parts, None)
    return None


def _parse_hue_degrees(tok: str) -> Optional[float]:
    t = tok.strip().lower()
    m = re.fullmatch(r"([+-]?(?:\d+(?:\.\d+)?|\.\d+))(deg|rad|grad|turn)?", t)
    if not m:
        return None
    val = float(m.group(1))
    if not math.isfinite(val):
        return None
    unit = m.group(2) or "deg"
    if unit == "deg":
        return val
    if unit == "turn":
        return val * 360.0
    if unit == "rad":
        return val * (180.0 / math.pi)
    if unit == "grad":
        return val * 0.9
    return None


def parse_css_color(raw: str) -> Optional[RGBA]:
    """Parse hex (#rgb, #rgba, #rrggbb, #rrggbbaa), rgb()/rgba(), hsl()/hsla(), or basic named colors."""
    val = _strip_important(raw).lower()
    if val in NAMED_COLORS:
        return NAMED_COLORS[val]

    if val.startswith("#"):
        h = val[1:]
        if len(h) == 3 and all(c in "0123456789abcdef" for c in h):
            return (float(int(h[0] * 2, 16)), float(int(h[1] * 2, 16)), float(int(h[2] * 2, 16)), 1.0)
        if len(h) == 4 and all(c in "0123456789abcdef" for c in h):
            return (
                float(int(h[0] * 2, 16)),
                float(int(h[1] * 2, 16)),
                float(int(h[2] * 2, 16)),
                int(h[3] * 2, 16) / 255.0,
            )
        if len(h) == 6 and all(c in "0123456789abcdef" for c in h):
            return (float(int(h[0:2], 16)), float(int(h[2:4], 16)), float(int(h[4:6], 16)), 1.0)
        if len(h) == 8 and all(c in "0123456789abcdef" for c in h):
            return (
                float(int(h[0:2], 16)),
                float(int(h[2:4], 16)),
                float(int(h[4:6], 16)),
                int(h[6:8], 16) / 255.0,
            )
        return None

    m = re.fullmatch(r"rgba?\(\s*([^)]+?)\s*\)", val)
    if m:
        split = _split_func_color_args(m.group(1))
        if split is None:
            return None
        parts, alpha_str = split

        def _chan(tok: str) -> float:
            if tok.endswith("%"):
                num = float(tok[:-1]) * 2.55
            else:
                num = float(tok)
            if not math.isfinite(num):
                raise ValueError("non-finite")
            return max(0.0, min(255.0, num))

        try:
            r, g, b = _chan(parts[0]), _chan(parts[1]), _chan(parts[2])
        except ValueError:
            return None
        if alpha_str is None:
            a = 1.0
        else:
            parsed_a = _parse_alpha_token(alpha_str)
            if parsed_a is None:
                return None
            a = parsed_a
        return (r, g, b, a)

    m_hsl = re.fullmatch(r"hsla?\(\s*([^)]+?)\s*\)", val)
    if m_hsl:
        split = _split_func_color_args(m_hsl.group(1))
        if split is None:
            return None
        parts, alpha_str = split
        hue_deg = _parse_hue_degrees(parts[0])
        if hue_deg is None:
            return None

        def _pct_0_1(tok: str) -> float:
            t = tok.strip()
            num = float(t[:-1]) if t.endswith("%") else float(t)
            if not math.isfinite(num):
                raise ValueError("non-finite")
            return max(0.0, min(1.0, num / 100.0))

        try:
            sat = _pct_0_1(parts[1])
            lig = _pct_0_1(parts[2])
        except ValueError:
            return None
        if alpha_str is None:
            a = 1.0
        else:
            parsed_a = _parse_alpha_token(alpha_str)
            if parsed_a is None:
                return None
            a = parsed_a
        r_f, g_f, b_f = colorsys.hls_to_rgb((hue_deg % 360.0) / 360.0, lig, sat)
        return (r_f * 255.0, g_f * 255.0, b_f * 255.0, a)

    return None


def composite_rgba(fg: RGBA, backdrop: RGB) -> RGB:
    """Alpha-composite foreground RGBA over opaque backdrop RGB (Porter-Duff source-over)."""
    a = fg[3]
    return (
        fg[0] * a + backdrop[0] * (1.0 - a),
        fg[1] * a + backdrop[1] * (1.0 - a),
        fg[2] * a + backdrop[2] * (1.0 - a),
    )


def rgb_to_hex(rgb: RGB) -> str:
    r, g, b = (max(0, min(255, int(round(c)))) for c in rgb)
    return f"#{r:02x}{g:02x}{b:02x}"


def srgb_channel_to_linear(channel_255: float) -> float:
    """Convert 8-bit sRGB channel (0..255) to linear intensity per WCAG 2.1 / IEC 61966-2-1."""
    c = max(0.0, min(1.0, channel_255 / 255.0))
    if c <= 0.04045:
        return c / 12.92
    return ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(rgb: RGB) -> float:
    """WCAG 2.1 relative luminance L in [0.0, 1.0]."""
    return (
        0.2126 * srgb_channel_to_linear(rgb[0])
        + 0.7152 * srgb_channel_to_linear(rgb[1])
        + 0.0722 * srgb_channel_to_linear(rgb[2])
    )


def contrast_ratio(fg: RGB, bg: RGB) -> float:
    """WCAG 2.1 contrast ratio in [1.0, 21.0]."""
    l1 = relative_luminance(fg)
    l2 = relative_luminance(bg)
    lighter, darker = (l1, l2) if l1 >= l2 else (l2, l1)
    return (lighter + 0.05) / (darker + 0.05)


# ---------------------------------------------------------------------------
# Lightweight CSS Parser (stdlib only, handles nested @media blocks)
# ---------------------------------------------------------------------------


def strip_css_comments(css: str) -> str:
    """Strip CSS /* ... */ comments (including unclosed EOF comments) without corrupting quoted strings."""
    out: List[str] = []
    i = 0
    n = len(css)
    in_quote: Optional[str] = None
    while i < n:
        ch = css[i]
        if in_quote:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(css[i + 1])
                i += 2
                continue
            if ch == in_quote:
                in_quote = None
            i += 1
        else:
            if ch in ("'", '"'):
                in_quote = ch
                out.append(ch)
                i += 1
            elif ch == "/" and i + 1 < n and css[i + 1] == "*":
                end = css.find("*/", i + 2)
                out.append(" ")
                if end == -1:
                    break
                i = end + 2
            else:
                out.append(ch)
                i += 1
    return "".join(out)


def _split_css_statements(body: str) -> List[str]:
    """Split CSS declarations on top-level semicolons (ignoring ';' inside quotes or parens)."""
    stmts: List[str] = []
    buf: List[str] = []
    paren_depth = 0
    in_quote: Optional[str] = None
    i = 0
    n = len(body)
    while i < n:
        ch = body[i]
        if in_quote:
            buf.append(ch)
            if ch == "\\" and i + 1 < n:
                buf.append(body[i + 1])
                i += 2
                continue
            if ch == in_quote:
                in_quote = None
        else:
            if ch in ("'", '"'):
                in_quote = ch
                buf.append(ch)
            elif ch == "(":
                paren_depth += 1
                buf.append(ch)
            elif ch == ")":
                paren_depth = max(0, paren_depth - 1)
                buf.append(ch)
            elif ch == ";" and paren_depth == 0:
                stmts.append("".join(buf))
                buf = []
            else:
                buf.append(ch)
        i += 1
    if buf:
        stmts.append("".join(buf))
    return stmts


def parse_declarations(body: str) -> Dict[str, str]:
    decls: Dict[str, str] = {}
    for stmt in _split_css_statements(body):
        stmt = stmt.strip()
        if not stmt or ":" not in stmt:
            continue
        prop, val = stmt.split(":", 1)
        prop = prop.strip()
        val = val.strip()
        if prop and val:
            decls[prop] = val
    return decls


def iter_css_blocks(css: str) -> List[Tuple[str, str, Optional[str]]]:
    """Return list of (selector, body, media_condition_or_None) for CSS rules."""
    cleaned = strip_css_comments(css)
    results: List[Tuple[str, str, Optional[str]]] = []

    def _walk(src: str, media_cond: Optional[str]) -> None:
        i = 0
        n = len(src)
        while i < n:
            brace = src.find("{", i)
            if brace == -1:
                break
            header = src[i:brace].strip()
            # Handle trailing semicolons from @import/@charset before selector
            if ";" in header and not header.startswith("@"):
                header = header.rsplit(";", 1)[-1].strip()
            depth = 1
            j = brace + 1
            in_quote: Optional[str] = None
            while j < n and depth > 0:
                ch = src[j]
                if in_quote:
                    if ch == "\\" and j + 1 < n:
                        j += 2
                        continue
                    if ch == in_quote:
                        in_quote = None
                else:
                    if ch in ("'", '"'):
                        in_quote = ch
                    elif ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                j += 1
            body = src[brace + 1 : j - 1]
            i = j
            if not header:
                continue
            lower = header.lower()
            if lower.startswith("@media"):
                cond = header[6:].strip()
                combined = f"{media_cond} and {cond}" if media_cond else cond
                _walk(body, combined)
            elif lower.startswith("@supports") or lower.startswith("@layer"):
                _walk(body, media_cond)
            elif lower.startswith("@"):
                # @font-face, @keyframes, etc. — record if needed, skip nested keyframe steps
                results.append((header, body, media_cond))
            else:
                results.append((header, body, media_cond))

    _walk(cleaned, None)
    return results


def resolve_css_var(
    raw_value: str,
    scopes: Sequence[Dict[str, str]],
    depth: int = 0,
    visited: FrozenSet[str] = frozenset(),
) -> str:
    """Resolve nested var(--token, fallback) references across ordered declaration scopes."""
    cleaned = _strip_important(raw_value)
    if depth > 16 or "var(" not in cleaned.lower():
        return cleaned

    out: List[str] = []
    i = 0
    n = len(cleaned)
    lower = cleaned.lower()
    while i < n:
        pos = lower.find("var(", i)
        if pos == -1:
            out.append(cleaned[i:])
            break
        if pos > 0 and (cleaned[pos - 1].isalnum() or cleaned[pos - 1] in ("_", "-")):
            out.append(cleaned[i : pos + 4])
            i = pos + 4
            continue
        out.append(cleaned[i:pos])
        j = pos + 4
        paren_depth = 1
        in_quote: Optional[str] = None
        comma_idx: Optional[int] = None
        while j < n and paren_depth > 0:
            ch = cleaned[j]
            if in_quote:
                if ch == "\\" and j + 1 < n:
                    j += 2
                    continue
                if ch == in_quote:
                    in_quote = None
            else:
                if ch in ("'", '"'):
                    in_quote = ch
                elif ch == "(":
                    paren_depth += 1
                elif ch == ")":
                    paren_depth -= 1
                    if paren_depth == 0:
                        break
                elif ch == "," and paren_depth == 1 and comma_idx is None:
                    comma_idx = j
            j += 1

        if paren_depth != 0:
            out.append(cleaned[pos:])
            break

        if comma_idx is not None:
            name = cleaned[pos + 4 : comma_idx].strip()
            fallback: Optional[str] = cleaned[comma_idx + 1 : j].strip()
        else:
            name = cleaned[pos + 4 : j].strip()
            fallback = None

        if not re.fullmatch(r"--[a-zA-Z0-9_-]+", name):
            out.append(cleaned[pos : j + 1])
            i = j + 1
            continue

        resolved: Optional[str] = None
        if name not in visited:
            for scope in scopes:
                if name in scope:
                    resolved = resolve_css_var(scope[name], scopes, depth + 1, visited | {name})
                    break
        if resolved is None and fallback:
            resolved = resolve_css_var(fallback, scopes, depth + 1, visited | {name})

        out.append(resolved if resolved is not None else cleaned[pos : j + 1])
        i = j + 1

    return "".join(out).strip()


def parse_number_with_unit(val: str, expected_unit: str = "") -> Optional[float]:
    val = _strip_important(val).lower()
    if expected_unit:
        m = re.fullmatch(rf"([+-]?(?:\d+(?:\.\d+)?|\.\d+)){re.escape(expected_unit)}", val)
    else:
        m = re.fullmatch(r"([+-]?(?:\d+(?:\.\d+)?|\.\d+))", val)
    if not m:
        return None
    num = float(m.group(1))
    return num if math.isfinite(num) else None


# ---------------------------------------------------------------------------
# HTML DOM / Accessibility Inspector (stdlib HTMLParser)
# ---------------------------------------------------------------------------


INERT_DOM_TAGS = frozenset({"template", "noscript"})


@dataclasses.dataclass
class ElementRecord:
    tag: str
    attrs: Dict[str, str]
    text: str = ""
    acc_text: str = ""
    parent_tags: Tuple[str, ...] = ()
    in_form_index: Optional[int] = None
    in_controls_index: Optional[int] = None
    is_hidden_tree: bool = False
    is_aria_hidden_tree: bool = False
    wrapping_label: Optional["ElementRecord"] = None


class PageAuditParser(HTMLParser):
    """Extracts semantic structure, ARIA attributes, interactive controls, forms, and visible text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.html_attrs: Dict[str, str] = {}
        self.title_text: str = ""
        self.meta_viewport: Optional[str] = None
        self.all_ids: List[str] = []
        self.elements: List[ElementRecord] = []
        self.forms: List[Dict[str, Any]] = []
        self.controls_regions: List[Dict[str, Any]] = []
        self.labels: List[ElementRecord] = []
        self.script_srcs: List[str] = []
        self.stylesheet_hrefs: List[str] = []
        self.label_for_ids: Dict[str, str] = {}
        self.jsonld_texts: List[str] = []
        self._visible_parts: List[str] = []

        self._skip_depth: int = 0
        self._inert_depth: int = 0
        self._hidden_depth: int = 0
        self._aria_hidden_depth: int = 0
        self._in_title: bool = False
        self._title_buf: List[str] = []
        self._in_jsonld: bool = False
        self._jsonld_buf: List[str] = []
        self._tag_stack: List[str] = []
        # (stack_depth, rec, raw_buf, acc_buf, base_hidden, base_aria_hidden, pushed_hidden, pushed_aria_hidden)
        self._open_records: List[Tuple[int, ElementRecord, List[str], List[str], int, int, bool, bool]] = []
        self._form_stack: List[int] = []
        self._controls_stack: List[int] = []
        self._label_stack: List[ElementRecord] = []

    def _finalize_record(self, rec: ElementRecord, raw_buf: List[str], acc_buf: List[str]) -> None:
        rec.text = re.sub(r"\s+", " ", "".join(raw_buf)).strip()
        rec.acc_text = re.sub(r"\s+", " ", "".join(acc_buf)).strip()
        if rec.tag == "form" and self._form_stack:
            self._form_stack.pop()
        if "data-reader-controls" in rec.attrs and self._controls_stack:
            self._controls_stack.pop()
        if rec.tag == "label" and self._label_stack:
            self._label_stack.pop()
            for_id = rec.attrs.get("for", "").strip()
            ltxt = rec.attrs.get("aria-label", "").strip() or rec.acc_text
            if for_id and ltxt:
                self.label_for_ids[for_id] = ltxt

    def close(self) -> None:
        super().close()
        if self._in_title:
            self._in_title = False
            self.title_text = re.sub(r"\s+", " ", "".join(self._title_buf)).strip()
        if self._in_jsonld:
            self._in_jsonld = False
            txt = "".join(self._jsonld_buf).strip()
            if txt:
                self.jsonld_texts.append(txt)
            self._jsonld_buf = []
        while self._open_records:
            _, rec, raw_buf, acc_buf, _, _, pushed_h, pushed_ah = self._open_records.pop()
            if pushed_h and self._hidden_depth:
                self._hidden_depth -= 1
            if pushed_ah and self._aria_hidden_depth:
                self._aria_hidden_depth -= 1
            self._finalize_record(rec, raw_buf, acc_buf)

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        a: Dict[str, str] = {k.lower(): ("" if v is None else v) for k, v in attrs}

        if t in INERT_DOM_TAGS:
            self._inert_depth += 1
            self._skip_depth += 1
            self._tag_stack.append(t)
            return

        if self._inert_depth > 0:
            if t not in VOID_TAGS:
                self._tag_stack.append(t)
            return

        self._tag_stack.append(t)

        if t in SKIP_TEXT_TAGS:
            self._skip_depth += 1

        if t == "html":
            self.html_attrs = a
        elif t == "title":
            self._in_title = True
        elif t == "script":
            if a.get("src"):
                self.script_srcs.append(a["src"])
            if a.get("type", "").strip().lower() == "application/ld+json":
                self._in_jsonld = True
                self._jsonld_buf = []
        elif t == "meta":
            name = a.get("name", "").lower()
            prop = a.get("property", "").lower()
            if name == "viewport":
                self.meta_viewport = a.get("content", "")
            if name in ("description", "twitter:description", "twitter:title") or prop in (
                "og:description",
                "og:title",
                "og:image:alt",
            ):
                if a.get("content"):
                    self._visible_parts.append(a["content"])
        elif t == "link" and "stylesheet" in a.get("rel", "").lower().split() and a.get("href"):
            self.stylesheet_hrefs.append(a["href"])

        for attr_key in ("alt", "title", "aria-label"):
            if a.get(attr_key):
                self._visible_parts.append(a[attr_key])

        if "id" in a and a["id"]:
            self.all_ids.append(a["id"])

        self_hidden = "hidden" in a or "inert" in a
        self_aria_hidden = a.get("aria-hidden", "").strip().lower() == "true"

        if t == "img" and not self_aria_hidden and not self_hidden:
            img_alt = a.get("alt", "").strip()
            if img_alt and a.get("role", "").strip().lower() not in ("presentation", "none"):
                for _, _, _, acc_buf, base_h, base_ah, _, _ in self._open_records:
                    if self._hidden_depth <= base_h and self._aria_hidden_depth <= base_ah:
                        acc_buf.append(f" {img_alt} ")

        if t == "form":
            form_idx = len(self.forms)
            self.forms.append({"attrs": a, "inputs": [], "buttons": [], "status_regions": [], "record": None})
            self._form_stack.append(form_idx)

        if "data-reader-controls" in a:
            ctrl_idx = len(self.controls_regions)
            self.controls_regions.append({"tag": t, "attrs": a, "groups": [], "buttons": [], "record": None})
            self._controls_stack.append(ctrl_idx)

        cur_form = self._form_stack[-1] if self._form_stack else None
        cur_ctrl = self._controls_stack[-1] if self._controls_stack else None
        wrapping_label = self._label_stack[-1] if (t == "input" and self._label_stack) else None

        rec = ElementRecord(
            tag=t,
            attrs=a,
            parent_tags=tuple(self._tag_stack[:-1]),
            in_form_index=cur_form,
            in_controls_index=cur_ctrl,
            is_hidden_tree=(self._hidden_depth > 0 or self_hidden),
            is_aria_hidden_tree=(self._aria_hidden_depth > 0 or self_aria_hidden),
            wrapping_label=wrapping_label,
        )
        self.elements.append(rec)

        if t == "form" and cur_form is not None:
            self.forms[cur_form]["record"] = rec
        if "data-reader-controls" in a and cur_ctrl is not None:
            self.controls_regions[cur_ctrl]["record"] = rec
        if t == "label":
            self.labels.append(rec)
            self._label_stack.append(rec)

        if cur_form is not None:
            if t == "input":
                self.forms[cur_form]["inputs"].append(rec)
            elif t == "button":
                self.forms[cur_form]["buttons"].append(rec)
            if a.get("role") == "status" or "aria-live" in a:
                self.forms[cur_form]["status_regions"].append(rec)

        if cur_ctrl is not None:
            if a.get("role") == "group":
                self.controls_regions[cur_ctrl]["groups"].append(rec)
            if t == "button" or a.get("role") == "button":
                self.controls_regions[cur_ctrl]["buttons"].append(rec)

        if t not in VOID_TAGS:
            if self_hidden:
                self._hidden_depth += 1
            if self_aria_hidden:
                self._aria_hidden_depth += 1
            self._open_records.append(
                (
                    len(self._tag_stack),
                    rec,
                    [],
                    [],
                    self._hidden_depth,
                    self._aria_hidden_depth,
                    self_hidden,
                    self_aria_hidden,
                )
            )
        else:
            self._tag_stack.pop()
            if t in SKIP_TEXT_TAGS and self._skip_depth:
                self._skip_depth -= 1

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in VOID_TAGS:
            return

        if self._inert_depth > 0:
            if t in INERT_DOM_TAGS:
                self._inert_depth -= 1
                if self._skip_depth:
                    self._skip_depth -= 1
            for idx in range(len(self._tag_stack) - 1, -1, -1):
                if self._tag_stack[idx] == t:
                    del self._tag_stack[idx:]
                    break
            return

        if t == "title":
            self._in_title = False
            self.title_text = re.sub(r"\s+", " ", "".join(self._title_buf)).strip()
        elif t == "script" and self._in_jsonld:
            self._in_jsonld = False
            txt = "".join(self._jsonld_buf).strip()
            if txt:
                self.jsonld_texts.append(txt)
            self._jsonld_buf = []

        if t in SKIP_TEXT_TAGS and self._skip_depth:
            self._skip_depth -= 1

        target_depth: Optional[int] = None
        for idx in range(len(self._tag_stack) - 1, -1, -1):
            if self._tag_stack[idx] == t:
                target_depth = idx + 1
                break
        if target_depth is None:
            return

        while self._open_records and self._open_records[-1][0] >= target_depth:
            _, rec, raw_buf, acc_buf, _, _, pushed_h, pushed_ah = self._open_records.pop()
            if pushed_h and self._hidden_depth:
                self._hidden_depth -= 1
            if pushed_ah and self._aria_hidden_depth:
                self._aria_hidden_depth -= 1
            self._finalize_record(rec, raw_buf, acc_buf)

        del self._tag_stack[target_depth - 1 :]

    def handle_data(self, data: str) -> None:
        if self._inert_depth > 0:
            return
        if self._in_title:
            self._title_buf.append(data)
        if self._in_jsonld:
            self._jsonld_buf.append(data)
        if not self._skip_depth:
            self._visible_parts.append(data)
        for _, _, raw_buf, acc_buf, base_h, base_ah, _, _ in self._open_records:
            raw_buf.append(data)
            if not self._skip_depth and self._hidden_depth <= base_h and self._aria_hidden_depth <= base_ah:
                acc_buf.append(data)

    @property
    def visible_text(self) -> str:
        return re.sub(r"\s+", " ", html.unescape(" ".join(self._visible_parts))).strip()

    @property
    def id_set(self) -> set[str]:
        return set(self.all_ids)


def accessible_name(rec: ElementRecord, doc: PageAuditParser, allow_content: bool = True) -> str:
    """Compute WCAG accessible name; set allow_content=False for ARIA roles without name-from-content."""
    aria_label = rec.attrs.get("aria-label", "").strip()
    if aria_label:
        return aria_label
    labelled_by = rec.attrs.get("aria-labelledby", "").strip()
    if labelled_by:
        id_map: Dict[str, str] = {}
        for el in doc.elements:
            eid = el.attrs.get("id", "")
            if eid and eid not in id_map:
                id_map[eid] = el.attrs.get("aria-label", "").strip() or el.text
        parts = [id_map.get(ref, "").strip() for ref in labelled_by.split()]
        joined = " ".join(p for p in parts if p).strip()
        if joined:
            return joined
    if rec.tag == "input":
        el_id = rec.attrs.get("id", "")
        if el_id and el_id in doc.label_for_ids:
            return doc.label_for_ids[el_id]
        if rec.wrapping_label is not None:
            lbl = rec.wrapping_label.attrs.get("aria-label", "").strip() or rec.wrapping_label.acc_text.strip()
            if lbl:
                return lbl
        if rec.attrs.get("type", "").lower() in ("submit", "button", "reset") and rec.attrs.get("value"):
            return rec.attrs["value"].strip()
    if allow_content and rec.acc_text.strip():
        return rec.acc_text.strip()
    if allow_content and rec.attrs.get("title", "").strip():
        return rec.attrs["title"].strip()
    return ""


def is_keyboard_focusable(rec: ElementRecord) -> bool:
    """Check whether an interactive element is keyboard focusable in the Tab order."""
    if "disabled" in rec.attrs or rec.is_hidden_tree or rec.is_aria_hidden_tree:
        return False
    tabindex_raw = rec.attrs.get("tabindex")
    if tabindex_raw is not None:
        try:
            if int(tabindex_raw) < 0:
                return False
            return True
        except ValueError:
            return False
    if rec.tag in ("button", "input", "select", "textarea", "summary"):
        return True
    if rec.tag == "a" and "href" in rec.attrs:
        return True
    return False


# ---------------------------------------------------------------------------
# Audit Pillars
# ---------------------------------------------------------------------------


def audit_reader_a11y(
    page_name: str,
    doc: PageAuditParser,
    require_reader_controls: bool = True,
    require_reading_progress: Optional[bool] = None,
) -> List[Finding]:
    findings: List[Finding] = []
    pillar = "a11y"
    if require_reading_progress is None:
        require_reading_progress = require_reader_controls

    # 1. Document language, title, viewport zoom
    if not doc.html_attrs.get("lang", "").strip():
        findings.append(Finding(pillar, "a11y-html-lang", "error", page_name, "Missing non-empty lang attribute on <html>."))
    if len(doc.title_text) < 5:
        findings.append(Finding(pillar, "a11y-title", "error", page_name, "Missing or overly short <title> element."))
    if not doc.meta_viewport:
        findings.append(Finding(pillar, "a11y-viewport", "error", page_name, "Missing <meta name=\"viewport\"> tag."))
    else:
        vp = doc.meta_viewport.lower()
        if "user-scalable=no" in vp or "user-scalable=0" in vp or re.search(r"maximum-scale\s*=\s*1(?:\.0+)?(?:\b|,)", vp):
            findings.append(
                Finding(
                    pillar,
                    "a11y-viewport-zoom",
                    "error",
                    page_name,
                    f"Viewport meta blocks pinch-to-zoom (WCAG 1.4.4): {doc.meta_viewport}",
                )
            )

    # 2. Duplicate IDs
    counts = collections.Counter(doc.all_ids)
    dups = sorted(k for k, v in counts.items() if v > 1)
    if dups:
        findings.append(
            Finding(
                pillar,
                "a11y-duplicate-ids",
                "error",
                page_name,
                f"Duplicate HTML IDs detected ({len(dups)}): {', '.join(dups)}",
            )
        )

    # 3. Skip-link & valid target
    skip_links = [
        el
        for el in doc.elements
        if el.tag == "a"
        and (
            "skip-link" in el.attrs.get("class", "").split()
            or el.attrs.get("href") in ("#main", "#content", "#main-content")
        )
    ]
    if not skip_links:
        findings.append(Finding(pillar, "a11y-skip-link", "error", page_name, "Missing skip-to-content link (e.g. a.skip-link[href='#main'])."))
    else:
        sl = skip_links[0]
        if not accessible_name(sl, doc):
            findings.append(Finding(pillar, "a11y-skip-link-name", "error", page_name, "Skip link has no accessible name."))
        href = sl.attrs.get("href", "")
        if not href.startswith("#") or href[1:] not in doc.id_set:
            findings.append(Finding(pillar, "a11y-skip-link-target", "error", page_name, f"Skip link target '{href}' does not resolve to an ID on page."))

    # 4. Semantic landmarks
    headers = [el for el in doc.elements if el.tag == "header" or el.attrs.get("role") == "banner"]
    navs = [el for el in doc.elements if el.tag == "nav" or el.attrs.get("role") == "navigation"]
    mains = [el for el in doc.elements if el.tag == "main" or el.attrs.get("role") == "main"]
    footers = [el for el in doc.elements if el.tag == "footer" or el.attrs.get("role") == "contentinfo"]
    h1s = [el for el in doc.elements if el.tag == "h1"]

    if not headers:
        findings.append(Finding(pillar, "a11y-landmark-header", "error", page_name, "Missing <header> landmark."))
    if not navs:
        findings.append(Finding(pillar, "a11y-landmark-nav", "error", page_name, "Missing <nav> landmark."))
    elif len(navs) > 1:
        nav_labels = [accessible_name(n, doc) for n in navs]
        if any(not lbl for lbl in nav_labels) or len(set(nav_labels)) < len(nav_labels):
            findings.append(
                Finding(
                    pillar,
                    "a11y-landmark-nav-labels",
                    "error",
                    page_name,
                    f"Multiple <nav> landmarks must each have a unique aria-label/aria-labelledby (found: {nav_labels}).",
                )
            )
    if len(mains) != 1:
        findings.append(Finding(pillar, "a11y-landmark-main", "error", page_name, f"Expected exactly 1 <main> landmark, found {len(mains)}."))
    if not footers:
        findings.append(Finding(pillar, "a11y-landmark-footer", "error", page_name, "Missing <footer> landmark."))
    if len(h1s) != 1:
        findings.append(Finding(pillar, "a11y-single-h1", "error", page_name, f"Expected exactly 1 <h1> heading, found {len(h1s)}."))

    # 5. Positive tabindex & broken ARIA ID references
    for el in doc.elements:
        if "tabindex" in el.attrs:
            try:
                if int(el.attrs["tabindex"]) > 0:
                    findings.append(
                        Finding(
                            pillar,
                            "a11y-positive-tabindex",
                            "error",
                            page_name,
                            f"Positive tabindex='{el.attrs['tabindex']}' on <{el.tag}> disrupts keyboard focus order.",
                        )
                    )
            except ValueError:
                findings.append(
                    Finding(pillar, "a11y-invalid-tabindex", "error", page_name, f"Invalid non-integer tabindex on <{el.tag}>.")
                )

        for ref_attr in ("aria-controls", "aria-labelledby", "aria-describedby"):
            if ref_attr in el.attrs and el.attrs[ref_attr].strip():
                for ref_id in el.attrs[ref_attr].split():
                    if ref_id not in doc.id_set:
                        findings.append(
                            Finding(
                                pillar,
                                f"a11y-broken-{ref_attr}",
                                "error",
                                page_name,
                                f"<{el.tag}> {ref_attr} references missing ID '#{ref_id}'.",
                            )
                        )

    # 6. All buttons, inputs, and images accessible names
    for el in doc.elements:
        if el.tag == "button" or el.attrs.get("role") == "button":
            if not accessible_name(el, doc):
                findings.append(
                    Finding(
                        pillar,
                        "a11y-button-name",
                        "error",
                        page_name,
                        f"Button control missing accessible name: attrs={el.attrs}",
                    )
                )
        elif el.tag == "input":
            itype = el.attrs.get("type", "text").lower()
            if itype != "hidden" and not accessible_name(el, doc):
                findings.append(
                    Finding(
                        pillar,
                        "a11y-input-label",
                        "error",
                        page_name,
                        f"Input[type={itype}] missing associated label or aria-label: attrs={el.attrs}",
                    )
                )
        elif el.tag == "img":
            is_decorative = el.attrs.get("aria-hidden") == "true" or el.attrs.get("role") == "presentation"
            if "alt" not in el.attrs:
                findings.append(
                    Finding(pillar, "a11y-img-alt", "error", page_name, f"<img> missing alt attribute: src={el.attrs.get('src', '')}")
                )
            elif not is_decorative and not el.attrs["alt"].strip():
                findings.append(
                    Finding(
                        pillar,
                        "a11y-img-empty-alt",
                        "warn",
                        page_name,
                        f"Non-decorative <img> has empty alt text: src={el.attrs.get('src', '')}",
                    )
                )

    # 7. Reading progress bar, disclosure controls, and reader surface/toolbar controls
    pbars = [el for el in doc.elements if el.attrs.get("role") == "progressbar"]
    if require_reading_progress or pbars:
        if not pbars:
            findings.append(Finding(pillar, "a11y-progressbar-missing", "error", page_name, "Missing role='progressbar' reading progress indicator."))
        else:
            pb = pbars[0]
            if not accessible_name(pb, doc):
                findings.append(Finding(pillar, "a11y-progressbar-name", "error", page_name, "Reading progressbar missing aria-label/aria-labelledby."))
            for req_attr in ("aria-valuemin", "aria-valuemax", "aria-valuenow"):
                if req_attr not in pb.attrs:
                    findings.append(Finding(pillar, "a11y-progressbar-aria", "error", page_name, f"Reading progressbar missing {req_attr}."))
            target_sel = pb.attrs.get("data-reading-progress", "")
            if not target_sel.startswith("#") or target_sel[1:] not in doc.id_set:
                findings.append(
                    Finding(
                        pillar,
                        "a11y-progressbar-target",
                        "error",
                        page_name,
                        f"Reading progressbar data-reading-progress='{target_sel}' does not match an element ID.",
                    )
                )

    surfaces = [el for el in doc.elements if "data-reader-surface" in el.attrs]
    has_reader_widgets = bool(surfaces or doc.controls_regions)
    if require_reader_controls or has_reader_widgets:
        # Reader surface
        if not surfaces:
            findings.append(Finding(pillar, "a11y-reader-surface-missing", "error", page_name, "Missing [data-reader-surface] container."))
        else:
            surf = surfaces[0]
            if surf.attrs.get("data-size") not in ("sm", "md", "lg"):
                findings.append(Finding(pillar, "a11y-reader-surface-size", "error", page_name, "Reader surface missing valid default data-size (sm|md|lg)."))
            if surf.attrs.get("data-leading") not in ("standard", "relaxed"):
                findings.append(Finding(pillar, "a11y-reader-surface-leading", "error", page_name, "Reader surface missing valid default data-leading (standard|relaxed)."))
            if surf.attrs.get("data-theme") not in ("obsidian", "terminal", "sepia"):
                findings.append(Finding(pillar, "a11y-reader-surface-theme", "error", page_name, "Reader surface missing valid default data-theme."))

        # Reader control bar
        if not doc.controls_regions:
            findings.append(Finding(pillar, "a11y-reader-controls-missing", "error", page_name, "Missing [data-reader-controls] toolbar."))
        else:
            ctrl = doc.controls_regions[0]
            ctrl_attrs = ctrl["attrs"]
            if ctrl_attrs.get("role") not in ("region", "toolbar") and ctrl["tag"] not in ("nav", "section"):
                findings.append(Finding(pillar, "a11y-reader-controls-role", "error", page_name, "Reader controls container should declare role='region' or role='toolbar'."))
            if not ctrl_attrs.get("aria-label", "").strip() and not ctrl_attrs.get("aria-labelledby", "").strip():
                findings.append(Finding(pillar, "a11y-reader-controls-label", "error", page_name, "Reader controls container missing aria-label or aria-labelledby."))

            for grp in ctrl["groups"]:
                if not accessible_name(grp, doc):
                    findings.append(Finding(pillar, "a11y-reader-group-label", "error", page_name, "Reader control role='group' missing aria-label."))

            size_btns = [b for b in ctrl["buttons"] if "data-reader-size" in b.attrs]
            theme_btns = [b for b in ctrl["buttons"] if "data-reader-theme" in b.attrs]
            leading_btns = [b for b in ctrl["buttons"] if "data-reader-leading" in b.attrs]

            # Size controls
            found_sizes = {b.attrs["data-reader-size"] for b in size_btns}
            if not {"sm", "md", "lg"}.issubset(found_sizes):
                findings.append(
                    Finding(
                        pillar,
                        "a11y-reader-size-controls",
                        "error",
                        page_name,
                        f"Reader font-size controls must cover sm/md/lg (found: {sorted(found_sizes)}).",
                    )
                )
            pressed_sizes = 0
            for b in size_btns:
                if not is_keyboard_focusable(b):
                    findings.append(Finding(pillar, "a11y-control-focusable", "error", page_name, f"Font-size control '{b.attrs.get('data-reader-size')}' is not keyboard focusable."))
                # Single-letter S/M/L labels must provide descriptive aria-label
                aname = accessible_name(b, doc)
                if len(aname) < 4:
                    findings.append(
                        Finding(
                            pillar,
                            "a11y-size-descriptive-name",
                            "error",
                            page_name,
                            f"Font-size button '{b.attrs.get('data-reader-size')}' needs descriptive aria-label (got '{aname}').",
                        )
                    )
                ap = b.attrs.get("aria-pressed")
                if ap not in ("true", "false"):
                    findings.append(Finding(pillar, "a11y-control-aria-pressed", "error", page_name, f"Font-size button '{b.attrs.get('data-reader-size')}' missing valid aria-pressed."))
                elif ap == "true":
                    pressed_sizes += 1
            if size_btns and pressed_sizes != 1:
                findings.append(Finding(pillar, "a11y-size-default-pressed", "error", page_name, f"Expected exactly 1 default active font-size button, found {pressed_sizes}."))

            # Theme controls
            found_themes = {b.attrs["data-reader-theme"] for b in theme_btns}
            if not {"obsidian", "terminal", "sepia"}.issubset(found_themes):
                findings.append(
                    Finding(
                        pillar,
                        "a11y-reader-theme-controls",
                        "error",
                        page_name,
                        f"Reader theme controls must cover obsidian/terminal/sepia (found: {sorted(found_themes)}).",
                    )
                )
            pressed_themes = 0
            for b in theme_btns:
                if not is_keyboard_focusable(b):
                    findings.append(Finding(pillar, "a11y-control-focusable", "error", page_name, f"Theme control '{b.attrs.get('data-reader-theme')}' is not keyboard focusable."))
                if not accessible_name(b, doc):
                    findings.append(Finding(pillar, "a11y-theme-name", "error", page_name, f"Theme control '{b.attrs.get('data-reader-theme')}' missing accessible name."))
                ap = b.attrs.get("aria-pressed")
                if ap not in ("true", "false"):
                    findings.append(Finding(pillar, "a11y-control-aria-pressed", "error", page_name, f"Theme button '{b.attrs.get('data-reader-theme')}' missing valid aria-pressed."))
                elif ap == "true":
                    pressed_themes += 1
            if theme_btns and pressed_themes != 1:
                findings.append(Finding(pillar, "a11y-theme-default-pressed", "error", page_name, f"Expected exactly 1 default active theme button, found {pressed_themes}."))

            # Line-height / reading comfort toggle
            if not leading_btns:
                findings.append(Finding(pillar, "a11y-reader-leading-control", "error", page_name, "Missing line-height / reading spacing toggle ([data-reader-leading])."))
            for b in leading_btns:
                if not is_keyboard_focusable(b):
                    findings.append(Finding(pillar, "a11y-control-focusable", "error", page_name, "Line-height control is not keyboard focusable."))
                if not accessible_name(b, doc):
                    findings.append(Finding(pillar, "a11y-leading-name", "error", page_name, "Line-height control missing accessible name."))
                if b.attrs.get("aria-pressed") not in ("true", "false"):
                    findings.append(Finding(pillar, "a11y-control-aria-pressed", "error", page_name, "Line-height control missing valid aria-pressed."))

    # Disclosure/expand buttons (validated on any audited page whenever present)
    for el in doc.elements:
        if "data-expand" in el.attrs:
            if el.attrs.get("aria-expanded") not in ("true", "false"):
                findings.append(Finding(pillar, "a11y-expand-aria", "error", page_name, "Expand control missing valid aria-expanded."))
            if not el.attrs.get("aria-controls"):
                findings.append(Finding(pillar, "a11y-expand-controls", "error", page_name, "Expand control missing aria-controls."))

    # 8. Dossier ARIA tablist check (if page has a tablist)
    tabs = [el for el in doc.elements if el.attrs.get("role") == "tab"]
    tabpanels = [el for el in doc.elements if el.attrs.get("role") == "tabpanel"]
    if tabs or tabpanels:
        panel_ids = {p.attrs.get("id") for p in tabpanels if p.attrs.get("id")}
        selected_tabs = [t for t in tabs if t.attrs.get("aria-selected") == "true"]
        if len(selected_tabs) != 1:
            findings.append(Finding(pillar, "a11y-tablist-selected", "error", page_name, f"Expected exactly 1 selected ARIA tab, found {len(selected_tabs)}."))
        for t in tabs:
            ctrl_id = t.attrs.get("aria-controls", "")
            if ctrl_id not in panel_ids:
                findings.append(Finding(pillar, "a11y-tab-controls", "error", page_name, f"Tab aria-controls='{ctrl_id}' does not match any role='tabpanel' ID."))

    return findings


def audit_reader_js_a11y(js_path: str, js_text: str) -> List[Finding]:
    """Audit reader-ui.js for screen-reader live regions, keyboard handling, and reduced motion."""
    findings: List[Finding] = []
    pillar = "a11y"
    target = os.path.basename(js_path)

    if "el.hidden = true" in js_text:
        findings.append(
            Finding(
                pillar,
                "a11y-js-toast-hidden",
                "error",
                target,
                "Live-region toast toggles hidden=true (display:none), breaking WCAG 4.1.3 screen-reader announcements.",
            )
        )
    if 'aria-live' not in js_text or 'role' not in js_text:
        findings.append(Finding(pillar, "a11y-js-live-region", "error", target, "Reader JS missing accessible aria-live / role='status' announcer."))
    if "prefers-reduced-motion: reduce" not in js_text:
        findings.append(Finding(pillar, "a11y-js-reduced-motion", "error", target, "Reader JS missing prefers-reduced-motion check for smooth scrolling."))
    if "ArrowRight" not in js_text or "ArrowLeft" not in js_text:
        findings.append(Finding(pillar, "a11y-js-keyboard-arrows", "error", target, "Reader JS missing ArrowRight/ArrowLeft keyboard navigation support."))
    if "localStorage" in js_text and "try" not in js_text:
        findings.append(Finding(pillar, "a11y-js-storage-guard", "error", target, "Reader JS uses localStorage without try/catch resilience."))
    return findings


def audit_typography_and_mobile(
    css_name: str,
    css_text: str,
    require_reader_surface: bool = True,
) -> Tuple[List[Finding], Dict[str, Any]]:
    """Audit reader typography bounds, reduced-motion, focus-visible, and mobile <=480px rules."""
    findings: List[Finding] = []
    pillar = "typography_mobile"
    blocks = iter_css_blocks(css_text)

    metrics: Dict[str, Any] = {
        "reader_surface_enforced": require_reader_surface,
        "body_line_height": None,
        "reader_line_height_default": None,
        "reader_line_height_standard": None,
        "reader_line_height_relaxed": None,
        "reader_font_sizes_rem": {},
        "reader_prose_measure_ch": None,
        "prose_measure_ch": None,
        "has_prefers_reduced_motion": False,
        "has_global_focus_visible": False,
        "has_reader_focus_visible": False,
        "mobile_breakpoints_px": [],
        "has_mobile_480_rule": False,
        "has_44px_touch_targets": False,
        "has_overflow_x_guard": False,
        "has_scroll_margin_top": False,
        "has_reading_progress_css": False,
    }

    reduced_motion_has_suppression = False
    global_focus_outline_valid = False
    has_reader_surface_rules = False

    for sel, body, media in blocks:
        decls = parse_declarations(body)
        selectors = [s.strip() for s in sel.split(",")]

        # Track media queries
        if media:
            ml = media.lower()
            if "prefers-reduced-motion" in ml and "reduce" in ml:
                metrics["has_prefers_reduced_motion"] = True
                if any(
                    k in body.lower()
                    for k in ("animation-duration", "transition-duration", "animation: none", "scroll-behavior: auto", "transition: none")
                ):
                    reduced_motion_has_suppression = True
            for m in re.finditer(r"max-width\s*:\s*(\d+(?:\.\d+)?)px", ml):
                px = float(m.group(1))
                if px not in metrics["mobile_breakpoints_px"]:
                    metrics["mobile_breakpoints_px"].append(px)
                if px <= 480.0 and len(decls) > 0:
                    metrics["has_mobile_480_rule"] = True

        # Inspect top-level & media declarations
        for s in selectors:
            if s == "body" and "line-height" in decls:
                val = parse_number_with_unit(decls["line-height"])
                if val is not None:
                    metrics["body_line_height"] = val

            if s in ("body", "html, body", "html") and "overflow-x" in decls:
                if decls["overflow-x"].lower() in ("hidden", "clip"):
                    metrics["has_overflow_x_guard"] = True

            if s == ".reader-surface":
                has_reader_surface_rules = True
                if "--r-line-height" in decls:
                    metrics["reader_line_height_default"] = parse_number_with_unit(decls["--r-line-height"])
                if "--r-font-size" in decls:
                    rem = parse_number_with_unit(decls["--r-font-size"], "rem")
                    if rem is not None:
                        metrics["reader_font_sizes_rem"].setdefault("default", rem)

            m_size = re.fullmatch(r'\.reader-surface\[data-size="(sm|md|lg)"\]', s)
            if m_size and "--r-font-size" in decls:
                has_reader_surface_rules = True
                rem = parse_number_with_unit(decls["--r-font-size"], "rem")
                if rem is not None:
                    metrics["reader_font_sizes_rem"][m_size.group(1)] = rem

            m_lead = re.fullmatch(r'\.reader-surface\[data-leading="(standard|relaxed)"\]', s)
            if m_lead and "--r-line-height" in decls:
                has_reader_surface_rules = True
                lh = parse_number_with_unit(decls["--r-line-height"])
                if lh is not None:
                    metrics[f"reader_line_height_{m_lead.group(1)}"] = lh

            if s in (".reader-surface .reader-prose", ".reader-prose") and "max-width" in decls:
                ch = parse_number_with_unit(decls["max-width"], "ch")
                if ch is not None:
                    metrics["reader_prose_measure_ch"] = ch

            if s in (".prose", ".sample-prose") and "max-width" in decls:
                ch = parse_number_with_unit(decls["max-width"], "ch")
                if ch is not None:
                    metrics["prose_measure_ch"] = ch

            if s == ":focus-visible":
                metrics["has_global_focus_visible"] = True
                if "outline" in decls:
                    outline_val = decls["outline"].strip().lower()
                    if outline_val in ("none", "0", "0px"):
                        global_focus_outline_valid = False
                    elif outline_val:
                        global_focus_outline_valid = True

            if ".reader-surface" in s and ":focus-visible" in s:
                has_reader_surface_rules = True
                if "outline" in decls and decls["outline"].strip().lower() in ("none", "0", "0px"):
                    metrics["has_reader_focus_visible"] = False
                elif decls.get("outline-color") or decls.get("outline"):
                    metrics["has_reader_focus_visible"] = True

            if ".reading-progress" in s:
                metrics["has_reading_progress_css"] = True

            if "scroll-margin-top" in decls:
                metrics["has_scroll_margin_top"] = True

            if "min-height" in decls:
                mh = parse_number_with_unit(decls["min-height"], "px")
                if mh is not None and mh >= 44.0 and any(tok in s for tok in (".reader-btn", ".copy-btn", ".nav-toggle", ".dossier-tab", "input")):
                    metrics["has_44px_touch_targets"] = True

    metrics["mobile_breakpoints_px"].sort()
    enforce_reader_surface = require_reader_surface or has_reader_surface_rules
    metrics["reader_surface_enforced"] = enforce_reader_surface

    # Validate bounds
    body_lh = metrics["body_line_height"]
    if body_lh is None or body_lh < MIN_BODY_LINE_HEIGHT:
        findings.append(
            Finding(
                pillar,
                "typo-body-line-height",
                "error",
                css_name,
                f"Body line-height must be >= {MIN_BODY_LINE_HEIGHT} (found: {body_lh}).",
            )
        )

    if enforce_reader_surface:
        std_lh = metrics["reader_line_height_standard"] or metrics["reader_line_height_default"]
        if std_lh is None or not (MIN_READER_STANDARD_LH <= std_lh <= MAX_READER_STANDARD_LH):
            findings.append(
                Finding(
                    pillar,
                    "typo-reader-line-height-standard",
                    "error",
                    css_name,
                    f"Reader standard --r-line-height must be in [{MIN_READER_STANDARD_LH}, {MAX_READER_STANDARD_LH}] (found: {std_lh}).",
                )
            )

        rel_lh = metrics["reader_line_height_relaxed"]
        if rel_lh is None or not (MIN_READER_RELAXED_LH <= rel_lh <= MAX_READER_RELAXED_LH):
            findings.append(
                Finding(
                    pillar,
                    "typo-reader-line-height-relaxed",
                    "error",
                    css_name,
                    f"Reader relaxed --r-line-height must be in [{MIN_READER_RELAXED_LH}, {MAX_READER_RELAXED_LH}] (found: {rel_lh}).",
                )
            )
        elif std_lh is not None and rel_lh <= std_lh:
            findings.append(
                Finding(
                    pillar,
                    "typo-reader-line-height-order",
                    "error",
                    css_name,
                    f"Relaxed line-height ({rel_lh}) must exceed standard line-height ({std_lh}).",
                )
            )

        sizes = metrics["reader_font_sizes_rem"]
        if not all(k in sizes for k in ("sm", "md", "lg")):
            findings.append(
                Finding(
                    pillar,
                    "typo-reader-font-sizes-missing",
                    "error",
                    css_name,
                    f"Reader CSS must define --r-font-size for sm, md, lg (found: {sizes}).",
                )
            )
        else:
            sm, md, lg = sizes["sm"], sizes["md"], sizes["lg"]
            if sm < MIN_FONT_SM_REM or md < MIN_FONT_MD_REM or lg > MAX_FONT_LG_REM or not (sm < md < lg):
                findings.append(
                    Finding(
                        pillar,
                        "typo-reader-font-size-bounds",
                        "error",
                        css_name,
                        f"Reader font sizes out of safe monotonic bounds (sm={sm}rem, md={md}rem, lg={lg}rem).",
                    )
                )

    measure = (
        metrics["reader_prose_measure_ch"]
        if enforce_reader_surface
        else (metrics["reader_prose_measure_ch"] if metrics["reader_prose_measure_ch"] is not None else metrics["prose_measure_ch"])
    )
    if measure is None or not (MIN_MEASURE_CH <= measure <= MAX_MEASURE_CH):
        findings.append(
            Finding(
                pillar,
                "typo-reader-measure",
                "error",
                css_name,
                f"Reader prose max-width measure must be in [{MIN_MEASURE_CH}ch, {MAX_MEASURE_CH}ch] (found: {measure}ch).",
            )
        )

    if not metrics["has_prefers_reduced_motion"] or not reduced_motion_has_suppression:
        findings.append(
            Finding(
                pillar,
                "a11y-prefers-reduced-motion",
                "error",
                css_name,
                "CSS missing @media (prefers-reduced-motion: reduce) rule suppressing animations/transitions.",
            )
        )

    if not metrics["has_global_focus_visible"] or not global_focus_outline_valid:
        findings.append(
            Finding(
                pillar,
                "a11y-focus-visible-global",
                "error",
                css_name,
                "CSS missing visible global :focus-visible outline rule.",
            )
        )

    if enforce_reader_surface and not metrics["has_reader_focus_visible"]:
        findings.append(
            Finding(
                pillar,
                "a11y-focus-visible-reader",
                "error",
                css_name,
                "CSS missing theme-aware .reader-surface :focus-visible outline-color rule.",
            )
        )

    if not metrics["has_mobile_480_rule"]:
        findings.append(
            Finding(
                pillar,
                "mobile-480-breakpoint",
                "error",
                css_name,
                "CSS missing mobile responsive @media (max-width: <=480px) rule block.",
            )
        )

    if not metrics["has_44px_touch_targets"]:
        findings.append(
            Finding(
                pillar,
                "mobile-touch-targets",
                "error",
                css_name,
                "CSS missing >=44px touch-target min-height rules for mobile interactive controls.",
            )
        )

    if not metrics["has_overflow_x_guard"]:
        findings.append(
            Finding(
                pillar,
                "mobile-overflow-x",
                "error",
                css_name,
                "CSS missing horizontal overflow protection (overflow-x: hidden|clip on html/body).",
            )
        )

    if not metrics["has_scroll_margin_top"]:
        findings.append(
            Finding(
                pillar,
                "mobile-scroll-margin-top",
                "error",
                css_name,
                "CSS missing scroll-margin-top anchor clearance beneath sticky header/reading bar.",
            )
        )

    if not metrics["has_reading_progress_css"]:
        findings.append(
            Finding(
                pillar,
                "typo-reading-progress-css",
                "error",
                css_name,
                "CSS missing .reading-progress styling rules.",
            )
        )

    return findings, metrics


def audit_wcag_contrast(
    css_name: str,
    css_text: str,
    require_reader_surface: bool = True,
) -> Tuple[List[Finding], List[ContrastResult]]:
    """Extract :root and reader theme custom properties and evaluate WCAG 2.1 contrast ratios."""
    findings: List[Finding] = []
    results: List[ContrastResult] = []
    pillar = "contrast"
    blocks = iter_css_blocks(css_text)

    root_vars: Dict[str, str] = {}
    base_reader_vars: Dict[str, str] = {}
    theme_overrides: Dict[str, Dict[str, str]] = {}
    theme_color_scheme: Dict[str, str] = {}
    sample_prose_decls: Dict[str, str] = {}
    sample_code_decls: Dict[str, str] = {}

    for sel, body, media in blocks:
        if media is not None:
            continue
        decls = parse_declarations(body)
        for s in (part.strip() for part in sel.split(",")):
            if s == ":root":
                for k, v in decls.items():
                    if k.startswith("--"):
                        root_vars[k] = v
            elif s == ".reader-surface":
                for k, v in decls.items():
                    if k.startswith("--"):
                        base_reader_vars[k] = v
                if "color-scheme" in decls:
                    theme_color_scheme["obsidian"] = decls["color-scheme"].lower()
            elif s == ".sample-prose":
                sample_prose_decls.update(decls)
            elif s == ".sample-prose code":
                sample_code_decls.update(decls)
            else:
                m = re.fullmatch(r'(?:\.reader-surface|:root)?\[data-theme="([a-zA-Z0-9_-]+)"\]', s)
                if m and (".reader-surface" in s or any(k.startswith("--r-") for k in decls)):
                    tname = m.group(1)
                    bucket = theme_overrides.setdefault(tname, {})
                    for k, v in decls.items():
                        if k.startswith("--"):
                            bucket[k] = v
                    if "color-scheme" in decls:
                        theme_color_scheme[tname] = decls["color-scheme"].lower()

    # Resolve :root --bg
    root_bg_rgba = parse_css_color(resolve_css_var(root_vars.get("--bg", ""), [root_vars]))
    if root_bg_rgba is None:
        findings.append(
            Finding(pillar, "contrast-root-bg-missing", "error", css_name, "Cannot parse :root --bg color token.")
        )
        return findings, results

    root_bg_rgb: RGB = (root_bg_rgba[0], root_bg_rgba[1], root_bg_rgba[2])

    def _eval_pair(
        theme: str,
        pair: str,
        fg_token: str,
        bg_token: str,
        fg_raw: str,
        bg_rgb: RGB,
        scopes: Sequence[Dict[str, str]],
        is_primary_prose: bool = False,
        bg_overlay_raw: Optional[str] = None,
    ) -> None:
        effective_bg = bg_rgb
        if bg_overlay_raw is not None:
            ov = parse_css_color(resolve_css_var(bg_overlay_raw, scopes))
            if ov is None:
                findings.append(
                    Finding(
                        pillar,
                        f"contrast-parse-{theme}-{pair}",
                        "error",
                        css_name,
                        f"Theme '{theme}' pair '{pair}': cannot parse overlay background '{bg_overlay_raw}'.",
                    )
                )
                return
            effective_bg = composite_rgba(ov, bg_rgb)

        fg_rgba = parse_css_color(resolve_css_var(fg_raw, scopes))
        if fg_rgba is None:
            findings.append(
                Finding(
                    pillar,
                    f"contrast-parse-{theme}-{pair}",
                    "error",
                    css_name,
                    f"Theme '{theme}' pair '{pair}': cannot parse foreground '{fg_raw}'.",
                )
            )
            return

        effective_fg = composite_rgba(fg_rgba, effective_bg)
        ratio = contrast_ratio(effective_fg, effective_bg)
        passes_aa = ratio >= WCAG_AA_RATIO
        passes_aaa = ratio >= WCAG_AAA_RATIO
        level = "AAA" if passes_aaa else ("AA" if passes_aa else "FAIL")

        res = ContrastResult(
            theme=theme,
            pair=pair,
            fg_token=fg_token,
            bg_token=bg_token,
            fg_hex=rgb_to_hex(effective_fg),
            bg_hex=rgb_to_hex(effective_bg),
            ratio=ratio,
            passes_aa=passes_aa,
            passes_aaa=passes_aaa,
            wcag_level=level,
            is_primary_prose=is_primary_prose,
        )
        results.append(res)

        if not passes_aa:
            findings.append(
                Finding(
                    pillar,
                    f"contrast-aa-fail-{theme}-{pair}",
                    "error",
                    css_name,
                    f"WCAG AA contrast fail in '{theme}' ({pair}: {res.fg_hex} on {res.bg_hex}): {ratio:.2f}:1 < {WCAG_AA_RATIO}:1.",
                )
            )
        elif is_primary_prose and not passes_aaa:
            findings.append(
                Finding(
                    pillar,
                    f"contrast-aaa-prose-warn-{theme}",
                    "warn",
                    css_name,
                    f"Primary reader prose in '{theme}' ({res.fg_hex} on {res.bg_hex}) passes AA ({ratio:.2f}:1) but is below WCAG AAA ({WCAG_AAA_RATIO}:1).",
                )
            )

    # Evaluate :root global tokens
    root_pairs = (
        ("body_ink", "--ink", True),
        ("muted_text", "--muted", False),
        ("faint_text", "--faint", False),
        ("accent_amber", "--green", False),
        ("accent_cyan", "--cyan", False),
        ("accent_purple", "--purple-text", False),
    )
    for pair, tok, is_primary in root_pairs:
        if tok in root_vars:
            _eval_pair("root", pair, tok, "--bg", root_vars[tok], root_bg_rgb, [root_vars], is_primary_prose=is_primary)

    # Evaluate reader themes: base ("obsidian") + every [data-theme="*"]
    if not base_reader_vars:
        if require_reader_surface:
            findings.append(
                Finding(pillar, "contrast-reader-surface-missing", "error", css_name, "CSS missing .reader-surface custom property tokens.")
            )
        else:
            # Book-surface mode (before dedicated /reader theme tokens merge):
            # audit actual Chapter 1 .sample-prose reading ink & inline code contrast against --bg
            if "color" in sample_prose_decls:
                _eval_pair(
                    "sample_prose",
                    "prose_ink",
                    ".sample-prose color",
                    "--bg",
                    sample_prose_decls["color"],
                    root_bg_rgb,
                    [root_vars],
                    is_primary_prose=True,
                )
            if "color" in sample_code_decls and "background" in sample_code_decls:
                _eval_pair(
                    "sample_prose",
                    "inline_code",
                    ".sample-prose code color",
                    ".sample-prose code background",
                    sample_code_decls["color"],
                    root_bg_rgb,
                    [root_vars],
                    bg_overlay_raw=sample_code_decls["background"],
                )
        return findings, results

    themes_to_check: List[Tuple[str, Dict[str, str]]] = [("obsidian", dict(base_reader_vars))]
    for tname, overrides in theme_overrides.items():
        merged = dict(base_reader_vars)
        merged.update(overrides)
        themes_to_check.append((tname, merged))

    defined_themes = {tname for tname, _ in themes_to_check}
    for req_theme in REQUIRED_READER_THEMES:
        if req_theme not in defined_themes:
            findings.append(
                Finding(
                    pillar,
                    f"contrast-theme-missing-{req_theme}",
                    "error",
                    css_name,
                    f"Required reader theme '{req_theme}' is missing from .reader-surface CSS overrides.",
                )
            )

    for tname, tvars in themes_to_check:
        scopes = [tvars, root_vars]
        r_bg_raw = tvars.get("--r-bg", "")
        r_bg_rgba = parse_css_color(resolve_css_var(r_bg_raw, scopes))
        if r_bg_rgba is None:
            findings.append(
                Finding(pillar, f"contrast-theme-bg-{tname}", "error", css_name, f"Theme '{tname}' missing parseable --r-bg token.")
            )
            continue
        effective_theme_bg = composite_rgba(r_bg_rgba, root_bg_rgb)

        # Light reader theme (luminance > 0.5) should declare color-scheme: light
        if relative_luminance(effective_theme_bg) > 0.5 and theme_color_scheme.get(tname) != "light":
            findings.append(
                Finding(
                    pillar,
                    f"contrast-light-color-scheme-{tname}",
                    "error",
                    css_name,
                    f"Light reader theme '{tname}' ({rgb_to_hex(effective_theme_bg)}) must declare 'color-scheme: light;'.",
                )
            )

        if "--r-ink" in tvars:
            _eval_pair(tname, "prose_ink", "--r-ink", "--r-bg", tvars["--r-ink"], effective_theme_bg, scopes, is_primary_prose=True)
        else:
            findings.append(Finding(pillar, f"contrast-missing-ink-{tname}", "error", css_name, f"Theme '{tname}' missing --r-ink."))

        if "--r-muted" in tvars:
            _eval_pair(tname, "muted_text", "--r-muted", "--r-bg", tvars["--r-muted"], effective_theme_bg, scopes)

        if "--r-accent" in tvars:
            _eval_pair(tname, "accent_link", "--r-accent", "--r-bg", tvars["--r-accent"], effective_theme_bg, scopes)

        if "--r-code-ink" in tvars and "--r-code-bg" in tvars:
            _eval_pair(
                tname,
                "inline_code",
                "--r-code-ink",
                "--r-code-bg",
                tvars["--r-code-ink"],
                effective_theme_bg,
                scopes,
                bg_overlay_raw=tvars["--r-code-bg"],
            )

    return findings, results


def audit_canon_and_kit(
    page_name: str,
    raw_html: str,
    doc: PageAuditParser,
    require_kit_form: bool = True,
    require_pricing_on_page: bool = True,
) -> List[Finding]:
    """Audit Canon v7.1 strict compliance, brand separation, and Kit form 10366763 integrity."""
    findings: List[Finding] = []
    pillar = "canon_kit"
    vis = doc.visible_text

    # 1. Kit form 10366763 integrity (book.html & reader.html)
    if require_kit_form:
        kit_forms = [f for f in doc.forms if f["attrs"].get("data-sv-form") == KIT_FORM_ID]
        if len(kit_forms) != 1:
            findings.append(
                Finding(
                    pillar,
                    "kit-form-10366763-missing",
                    "error",
                    page_name,
                    f"Expected exactly 1 Kit waitlist form with data-sv-form='{KIT_FORM_ID}', found {len(kit_forms)}.",
                )
            )
        else:
            kf = kit_forms[0]
            fa = kf["attrs"]
            if fa.get("action") != KIT_ENDPOINT:
                findings.append(
                    Finding(
                        pillar,
                        "kit-form-action",
                        "error",
                        page_name,
                        f"Kit form action mismatch: expected '{KIT_ENDPOINT}', got '{fa.get('action')}'.",
                    )
                )
            if fa.get("data-kit-endpoint") != KIT_ENDPOINT:
                findings.append(
                    Finding(
                        pillar,
                        "kit-form-endpoint",
                        "error",
                        page_name,
                        f"Kit form data-kit-endpoint mismatch: expected '{KIT_ENDPOINT}', got '{fa.get('data-kit-endpoint')}'.",
                    )
                )
            if fa.get("method", "").lower() != "post":
                findings.append(
                    Finding(pillar, "kit-form-method", "error", page_name, f"Kit form method must be POST (got '{fa.get('method')}').")
                )
            has_email = any(
                inp.attrs.get("type", "").lower() == "email" and inp.attrs.get("name") == "email_address"
                for inp in kf["inputs"]
            )
            if not has_email:
                findings.append(Finding(pillar, "kit-form-email-input", "error", page_name, "Kit form missing email_address input[type='email']."))
            has_arc = any(
                inp.attrs.get("type", "").lower() == "checkbox" and inp.attrs.get("name") == "arc_interest"
                for inp in kf["inputs"]
            )
            if not has_arc:
                findings.append(Finding(pillar, "kit-form-arc-checkbox", "error", page_name, "Kit form missing optional arc_interest checkbox."))
            has_submit = any(btn.attrs.get("type", "submit").lower() == "submit" for btn in kf["buttons"])
            if not has_submit:
                findings.append(Finding(pillar, "kit-form-submit", "error", page_name, "Kit form missing submit button."))
            if not kf["status_regions"]:
                findings.append(Finding(pillar, "kit-form-status-region", "error", page_name, "Kit form missing role='status'/aria-live status feedback container."))

    # 2. Canon v7.1 core facts
    if not CHAPTERS_EPILOGUE_RX.search(vis):
        findings.append(Finding(pillar, "canon-chapters-epilogue", "error", page_name, "Missing Canon v7.1 structure '15 chapters + epilogue'."))

    if KORA_SISTER_RX.search(vis):
        findings.append(Finding(pillar, "canon-kora-sister", "error", page_name, "Canon v7.1 violation: Kora Vega must NEVER be described as sister."))
    if not KORA_PARTNER_RX.search(vis):
        findings.append(Finding(pillar, "canon-kora-partner", "error", page_name, "Canon v7.1 drift: Kora Vega must be explicitly identified as partner."))

    if require_pricing_on_page:
        if "$0.99" not in vis:
            findings.append(Finding(pillar, "canon-price-launch", "error", page_name, "Missing Canon v7.1 '$0.99' launch-week pricing."))
        if "$3.99" not in vis:
            findings.append(Finding(pillar, "canon-price-regular", "error", page_name, "Missing Canon v7.1 '$3.99' regular pricing."))
    m_drift = PRICING_DRIFT_RX.search(vis)
    if m_drift:
        findings.append(
            Finding(
                pillar,
                "canon-pricing-drift",
                "error",
                page_name,
                f"Canon v7.1 pricing drift: unexpected price '{m_drift.group(0)}' (only $0.99 launch week and $3.99 regular allowed).",
            )
        )

    if "2027" not in vis:
        findings.append(Finding(pillar, "canon-year-2027", "error", page_name, "Missing '2027' release year."))
    for pat in EXACT_DATE_2027_PATTERNS:
        m = re.search(pat, vis, re.IGNORECASE)
        if m:
            findings.append(
                Finding(
                    pillar,
                    "canon-exact-date-forbidden",
                    "error",
                    page_name,
                    f"Forbidden exact 2027 date found in public text (only '2027' allowed): '{m.group(0)}'.",
                )
            )

    if "Neo-Citania" not in vis:
        findings.append(Finding(pillar, "canon-neo-citania", "error", page_name, "Missing Canon v7.1 city name 'Neo-Citania'."))
    if NEO_VERIDIA_RX.search(vis):
        findings.append(Finding(pillar, "canon-neo-veridia-forbidden", "error", page_name, "Retired pre-v7 city name 'Neo-Veridia' found in visible text."))

    if "Made with AI" not in vis:
        findings.append(Finding(pillar, "canon-made-with-ai", "error", page_name, "Missing honest 'Made with AI' disclosure."))
    if AI_VOICE_FORBIDDEN_RX.search(vis):
        findings.append(Finding(pillar, "canon-no-ai-voices", "error", page_name, "Forbidden AI voice / TTS reference found in visible text."))

    for rule_id, pat in STORE_FORBIDDEN_PATTERNS:
        m = re.search(pat, vis, re.IGNORECASE)
        if m:
            findings.append(
                Finding(
                    pillar,
                    f"canon-{rule_id}",
                    "error",
                    page_name,
                    f"Forbidden marketplace/pre-order term in public copy: '{m.group(0)}'.",
                )
            )

    # 3. Strict brand separation (zero GoalChain / Solana / crypto leaks in raw HTML or visible text)
    for rule_id, pat in BRAND_FORBIDDEN_PATTERNS:
        rx = re.compile(pat, re.IGNORECASE)
        m = rx.search(raw_html) or rx.search(vis)
        if m:
            findings.append(
                Finding(
                    pillar,
                    f"canon-{rule_id}",
                    "error",
                    page_name,
                    f"Brand-separation leak on literary surface: matched '{m.group(0)}' ({pat}).",
                )
            )

    return findings


def audit_script_brand_separation(
    script_name: str,
    js_text: str,
    allow_site_404_router: bool = False,
) -> List[Finding]:
    findings: List[Finding] = []
    scan_text = SITE_JS_404_ROUTER_RX.sub("", js_text, count=1) if allow_site_404_router else js_text
    for rule_id, pat in BRAND_FORBIDDEN_PATTERNS:
        m = re.search(pat, scan_text, re.IGNORECASE)
        if m:
            findings.append(
                Finding(
                    "canon_kit",
                    f"canon-js-{rule_id}",
                    "error",
                    script_name,
                    f"Brand-separation leak in script loaded on literary surface: matched '{m.group(0)}'.",
                )
            )
    return findings


# ---------------------------------------------------------------------------
# Orchestrator & Reporting
# ---------------------------------------------------------------------------


def run_audit(dist_dir: str) -> Tuple[int, Dict[str, Any]]:
    """Run all 4 audit pillars against a built dist directory.

    Gracefully detects whether dedicated reader surfaces (dist/reader.html) exist:
      - dedicated_reader mode (reader.html present): enforces full /reader room controls,
        .reader-surface theme CSS tokens (Obsidian/Terminal/Sepia), reader-ui.js,
        per-page pricing, and companion dossier/press/manifest brand separation.
      - book_surface mode (reader.html not yet merged): runs full WCAG/a11y, reading
        progress bar, typography/mobile, :root + .sample-prose WCAG contrast, Kit form
        10366763, and Canon v7.1 brand-separation checks on book.html (+ universe.html /
        dossier.html when present) without weakening any check when reader.html exists.

    Returns (status_code_hint, report_dict) where status_code_hint is 2 on bad path,
    otherwise 0 (caller decides 0 vs 1 using error/warn counts and --strict).
    """
    if not os.path.isdir(dist_dir):
        return 2, {"error": f"Target dist directory does not exist: {dist_dir}"}

    book_path = os.path.join(dist_dir, "book.html")
    css_path = os.path.join(dist_dir, "assets", "css", "site.css")
    if not os.path.isfile(book_path):
        return 2, {"error": f"Required reader entry file missing: {book_path}"}
    if not os.path.isfile(css_path):
        return 2, {"error": f"Required stylesheet missing: {css_path}"}

    findings: List[Finding] = []
    audited_pages: List[str] = []
    audited_scripts: List[str] = []
    seen_scripts: set[str] = set()
    literary_visible_texts: List[str] = []

    reader_html_path = os.path.join(dist_dir, "reader.html")
    reader_index_path = os.path.join(dist_dir, "reader", "index.html")
    reader_entry_rel: Optional[str] = None
    reader_entry_invalid_reason: Optional[str] = None
    if os.path.isfile(reader_html_path):
        reader_entry_rel = "reader.html"
    elif os.path.isfile(reader_index_path):
        reader_entry_rel = "reader/index.html"
    elif os.path.lexists(reader_html_path):
        reader_entry_invalid_reason = f"Dedicated reader entry exists but is not a readable regular file: {reader_html_path}"
    elif os.path.lexists(reader_index_path):
        reader_entry_invalid_reason = f"Dedicated reader mirror exists but is not a readable regular file: {reader_index_path}"

    has_dedicated_reader = reader_entry_rel is not None or reader_entry_invalid_reason is not None
    audit_mode = "dedicated_reader" if has_dedicated_reader else "book_surface"
    if reader_entry_invalid_reason is not None:
        findings.append(Finding("a11y", "reader-entry-invalid", "error", "reader.html", reader_entry_invalid_reason))

    audited_reader_js = False

    def _audit_local_scripts(srcs: Sequence[str]) -> None:
        nonlocal audited_reader_js
        for src in srcs:
            clean_src = src.split("?", 1)[0].split("#", 1)[0].strip()
            if not clean_src.startswith("/"):
                continue
            rel = clean_src.lstrip("/")
            if rel in seen_scripts:
                continue
            seen_scripts.add(rel)
            spath = os.path.join(dist_dir, rel)
            if os.path.isfile(spath):
                with open(spath, encoding="utf-8", errors="replace") as sf:
                    js_body = sf.read()
                audited_scripts.append(rel)
                allow_404_router = (not has_dedicated_reader) and (rel == "assets/js/site.js")
                findings.extend(
                    audit_script_brand_separation(rel, js_body, allow_site_404_router=allow_404_router)
                )
                if os.path.basename(rel) == "reader-ui.js":
                    audited_reader_js = True
                    findings.extend(audit_reader_js_a11y(rel, js_body))

    # Determine pages present in dist
    reader_surfaces = ["book.html"]
    if reader_entry_rel is not None:
        reader_surfaces.append(reader_entry_rel)
    if has_dedicated_reader:
        companion_literary = [
            fn for fn in ("dossier.html", "press.html", "universe.html") if os.path.isfile(os.path.join(dist_dir, fn))
        ]
    else:
        companion_literary = [
            fn for fn in ("universe.html", "dossier.html") if os.path.isfile(os.path.join(dist_dir, fn))
        ]

    for fn in reader_surfaces:
        fpath = os.path.join(dist_dir, fn)
        with open(fpath, encoding="utf-8", errors="replace") as f:
            raw = f.read()
        parser = PageAuditParser()
        parser.feed(raw)
        parser.close()
        audited_pages.append(fn)
        literary_visible_texts.append(parser.visible_text)

        findings.extend(
            audit_reader_a11y(
                fn,
                parser,
                require_reader_controls=has_dedicated_reader,
                require_reading_progress=True,
            )
        )
        findings.extend(
            audit_canon_and_kit(
                fn,
                raw,
                parser,
                require_kit_form=True,
                require_pricing_on_page=has_dedicated_reader,
            )
        )
        _audit_local_scripts(parser.script_srcs)

    for fn in companion_literary:
        fpath = os.path.join(dist_dir, fn)
        with open(fpath, encoding="utf-8", errors="replace") as f:
            raw = f.read()
        parser = PageAuditParser()
        parser.feed(raw)
        parser.close()
        audited_pages.append(fn)
        literary_visible_texts.append(parser.visible_text)

        findings.extend(
            audit_reader_a11y(
                fn,
                parser,
                require_reader_controls=False,
                require_reading_progress=False,
            )
        )
        findings.extend(
            audit_canon_and_kit(
                fn,
                raw,
                parser,
                require_kit_form=False,
                require_pricing_on_page=(has_dedicated_reader or fn == "universe.html"),
            )
        )
        _audit_local_scripts(parser.script_srcs)

    # In book_surface mode, enforce Canon v7.1 pricing ($0.99 / $3.99) across the literary funnel
    if not has_dedicated_reader:
        combined_literary = "\n".join(literary_visible_texts)
        if "$0.99" not in combined_literary:
            findings.append(
                Finding(
                    "canon_kit",
                    "canon-price-launch",
                    "error",
                    "book.html",
                    "Missing Canon v7.1 '$0.99' launch-week pricing across audited literary surfaces.",
                )
            )
        if "$3.99" not in combined_literary:
            findings.append(
                Finding(
                    "canon_kit",
                    "canon-price-regular",
                    "error",
                    "book.html",
                    "Missing Canon v7.1 '$3.99' regular pricing across audited literary surfaces.",
                )
            )

    # Dedicated-reader mode checks reader-ui.js presence & site.webmanifest brand separation too
    if has_dedicated_reader:
        if not audited_reader_js:
            findings.append(
                Finding(
                    "a11y",
                    "a11y-reader-js-missing",
                    "error",
                    reader_entry_rel or "reader.html",
                    "Dedicated reader mode requires loading a present /assets/js/reader-ui.js script.",
                )
            )
        manifest_path = os.path.join(dist_dir, "site.webmanifest")
        if os.path.isfile(manifest_path):
            with open(manifest_path, encoding="utf-8", errors="replace") as mf:
                manifest_text = mf.read()
            findings.extend(audit_script_brand_separation("site.webmanifest", manifest_text))

    # CSS typography, mobile resilience, and WCAG contrast
    with open(css_path, encoding="utf-8", errors="replace") as cf:
        css_text = cf.read()
    css_rel = "assets/css/site.css"

    typo_findings, typo_metrics = audit_typography_and_mobile(
        css_rel, css_text, require_reader_surface=has_dedicated_reader
    )
    findings.extend(typo_findings)

    contrast_findings, contrast_results = audit_wcag_contrast(
        css_rel, css_text, require_reader_surface=has_dedicated_reader
    )
    findings.extend(contrast_findings)

    errors = sum(1 for f in findings if f.severity == "error")
    warnings = sum(1 for f in findings if f.severity == "warn")
    aaa_count = sum(1 for c in contrast_results if c.passes_aaa)
    aa_count = sum(1 for c in contrast_results if c.passes_aa)

    report: Dict[str, Any] = {
        "dist_dir": os.path.abspath(dist_dir),
        "audit_mode": audit_mode,
        "audited_pages": audited_pages,
        "audited_scripts": audited_scripts,
        "audited_css": css_rel,
        "summary": {
            "errors": errors,
            "warnings": warnings,
            "contrast_pairs_checked": len(contrast_results),
            "contrast_aa_passed": aa_count,
            "contrast_aaa_passed": aaa_count,
            "status": "PASS" if errors == 0 and warnings == 0 else ("WARN" if errors == 0 else "FAIL"),
        },
        "typography_mobile": typo_metrics,
        "contrast": [c.to_dict() for c in contrast_results],
        "findings": [f.to_dict() for f in findings],
    }
    return 0, report


def format_human_report(report: Dict[str, Any], strict: bool) -> str:
    lines: List[str] = []
    s = report["summary"]
    lines.append("Fractured Code Reader Accessibility, Typography & Canon v7.1 Audit")
    lines.append(f"Target:  {report['dist_dir']}")
    lines.append(f"Mode:    {report.get('audit_mode', 'dedicated_reader')}")
    lines.append(f"Pages:   {', '.join(report['audited_pages'])}")
    lines.append(f"Scripts: {', '.join(report['audited_scripts']) or '(none)'}")
    lines.append(f"CSS:     {report['audited_css']}")
    lines.append("")

    # Contrast Table
    lines.append("WCAG 2.1 Contrast Matrix (RGB Relative Luminance):")
    lines.append(f"  {'Theme':<12} {'Pair':<14} {'FG':<9} {'BG':<9} {'Ratio':>7}  {'Level'}")
    lines.append(f"  {'-' * 12} {'-' * 14} {'-' * 9} {'-' * 9} {'-' * 7}  {'-' * 5}")
    for c in report["contrast"]:
        lines.append(
            f"  {c['theme']:<12} {c['pair']:<14} {c['fg_hex']:<9} {c['bg_hex']:<9} {c['ratio']:>6.2f}:1  {c['wcag_level']}"
        )
    lines.append("")

    # Typography & Mobile summary
    tm = report["typography_mobile"]
    sizes = tm.get("reader_font_sizes_rem", {})
    measure = tm["reader_prose_measure_ch"] if tm["reader_prose_measure_ch"] is not None else tm.get("prose_measure_ch")
    lines.append("Typography & Mobile Resilience:")
    if tm.get("reader_surface_enforced", True):
        lines.append(
            f"  Line-height: body={tm['body_line_height']}, reader standard={tm['reader_line_height_standard'] or tm['reader_line_height_default']}, relaxed={tm['reader_line_height_relaxed']}"
        )
        lines.append(
            f"  Font sizes:  sm={sizes.get('sm')}rem, md={sizes.get('md')}rem, lg={sizes.get('lg')}rem | Measure={measure}ch"
        )
    else:
        lines.append(f"  Line-height: body={tm['body_line_height']} | Measure={measure}ch (book-surface mode)")
    lines.append(
        f"  Resilience:  reduced-motion={tm['has_prefers_reduced_motion']}, focus-visible={tm['has_global_focus_visible']}/{tm['has_reader_focus_visible']}, mobile<=480px={tm['has_mobile_480_rule']}, touch>=44px={tm['has_44px_touch_targets']}"
    )
    lines.append("")

    # Findings
    if report["findings"]:
        lines.append(f"Findings ({s['errors']} error, {s['warnings']} warn):")
        for f in report["findings"]:
            lines.append(f"  [{f['severity'].upper():5}] ({f['pillar']}/{f['check_id']}) {f['target']}: {f['message']}")
        lines.append("")

    mode = "strict" if strict else "standard"
    failed = s["errors"] > 0 or (strict and s["warnings"] > 0)
    verdict = "FAIL" if failed else "PASS"
    lines.append(
        f"VERDICT: {verdict} ({mode} mode) — {s['errors']} errors, {s['warnings']} warnings, "
        f"{s['contrast_aa_passed']}/{s['contrast_pairs_checked']} AA, {s['contrast_aaa_passed']}/{s['contrast_pairs_checked']} AAA"
    )
    return "\n".join(lines)


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="reader_a11y_canon_audit.py",
        description="Offline Fractured Code Reader Accessibility, Typography & Canon v7.1 Audit CLI.",
    )
    ap.add_argument(
        "dist_dir",
        nargs="?",
        default=DEFAULT_DIST_DIR,
        help="Path to built goalworld_site/dist directory (default: goalworld_site/dist).",
    )
    ap.add_argument(
        "--strict",
        action="store_true",
        help="Fail (exit 1) on any error or warning (including sub-AAA primary body prose).",
    )
    ap.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Emit machine-readable JSON report to stdout.",
    )
    return ap


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_arg_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
        return 0 if code == 0 else 2

    status, report = run_audit(args.dist_dir)
    if status == 2:
        if args.as_json:
            print(json.dumps(report, indent=2))
        else:
            print(f"ERROR: {report['error']}", file=sys.stderr)
        return 2

    if args.as_json:
        print(json.dumps(report, indent=2))
    else:
        print(format_human_report(report, strict=args.strict))

    s = report["summary"]
    if s["errors"] > 0 or (args.strict and s["warnings"] > 0):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
