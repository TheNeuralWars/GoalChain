#!/usr/bin/env python3
"""GoalWorld Living Canon Compiler & Cross-Repo Brand-Boundary CI Gate (Canon v7.1).

Zero-dependency Python 3 standard-library compiler that treats
``canon/v7.1/canon_facts.json`` as the single machine-readable knowledge graph
for *The Neural Wars: Fractured Code* and validates parity + mechanical
brand-boundary separation across every live downstream truth surface:

  1. ``canon_schema``          Self-validation of ``canon/v7.1/canon_facts.json``
  2. ``world_tokens``          Parity vs ``docs/publishing/the_neural_wars_trilogy/FILM/WORLD_TOKENS.json``
  3. ``universe_canon``        Parity vs ``goalworld_site/src/data/universe-canon.json`` (+ WORLD_TOKENS cross-refs)
  4. ``banned_strings``        Parity + functional probe verification vs ``goalworld_site/tools/banned_strings.json``
  5. ``dist_literary_surfaces``Parity + brand-boundary enforcement on ``goalworld_site/dist/`` (``book.html``,
                               ``universe.html``, mirrors, optional ``reader.html``/``dossier.html``/``press-kit.zip``,
                               and any ``--literary-surface`` paths)
  6. ``play_brand_boundary``   GoalChain Play brand-boundary policy & optional ``--play-surface`` audit
                               (zero investment, presale, mainnet-SOL, revenue-share, buyback, yield, P2E)

Usage:
  python3 goalworld_site/tools/living_canon_compiler.py [--strict] [--json]
                                                        [--emit-manifest PATH]
                                                        [--repo-root DIR]
                                                        [--canon FILE]
                                                        [--world-tokens FILE]
                                                        [--universe-canon FILE]
                                                        [--banned-strings FILE]
                                                        [--dist DIR]
                                                        [--literary-surface FILE ...]
                                                        [--play-surface PATH ...]

Exit codes:
  0 = PASS (zero errors, and zero warnings under --strict)
  1 = FAIL (canon drift, parity mismatch, brand-boundary violation, or warning under --strict)
  2 = Usage / missing required file / invalid JSON / unwritable manifest path error
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import html
from html.parser import HTMLParser
import json
import os
import re
import sys
import time
import unicodedata
import urllib.parse
import zipfile
from typing import Any, Callable, Mapping, Sequence

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SITE_DIR = os.path.dirname(TOOLS_DIR)
DEFAULT_REPO_ROOT = os.path.dirname(DEFAULT_SITE_DIR)

COMPILER_VERSION = "1.1.0"
MANIFEST_VERSION = "1.0.0"

SKIP_HTML_TEXT_TAGS = frozenset({"script", "style", "noscript", "template"})
# Raw-text tags whose content never renders (glued scan still covers noscript/template, which ship publicly).
NON_RENDERED_TAGS = frozenset({"script", "style"})
# Inline phrasing tags: browsers render adjacent text runs contiguously ("Goal<span>Chain</span>" => "GoalChain").
INLINE_HTML_TAGS = frozenset(
    {
        "a", "abbr", "b", "bdi", "bdo", "cite", "code", "data", "del", "dfn", "em", "font", "i", "ins",
        "kbd", "mark", "q", "s", "samp", "small", "span", "strong", "sub", "sup", "time", "tt", "u",
        "var", "wbr",
    }
)
GLUED_TEXT_ATTRS = ("alt", "title", "aria-label", "aria-description", "placeholder", "aria-placeholder", "label", "value")
HTML_COMMENT_RE = re.compile(r"<!--[\s\S]*?-->")
# Legacy checked-in static hero image filenames kept for zero-delete asset compatibility.
LEGACY_HERO_ASSET_RE = re.compile(r"/assets/img/hero-neo-veridia(?:-(?:400|800))?\.webp", re.IGNORECASE)
# Invisible / format characters used to split forbidden words without changing rendering
# (soft hyphen, ZW space/joiners, LRM/RLM, bidi embeddings/isolates, word joiner, BOM, variation selectors, tags).
INVISIBLE_CHARS_RE = re.compile(
    "[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f\u202a-\u202e"
    "\u2060-\u2064\u2066-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0\U000e0000-\U000e007f]"
)
UNICODE_DASHES_RE = re.compile("[\u2010-\u2015\u2043\u2212\u2e3a\u2e3b\ufe58\ufe63\uff0d]")
# High-confidence Cyrillic/Greek -> Latin confusables (UTS #39 subset) for mixed-script homoglyph evasion.
CONFUSABLES_TABLE = str.maketrans(
    {
        "\u0430": "a", "\u0435": "e", "\u043e": "o", "\u0440": "p", "\u0441": "c", "\u0443": "y", "\u0445": "x",
        "\u0456": "i", "\u0458": "j", "\u0455": "s", "\u0501": "d", "\u04cf": "l", "\u051b": "q", "\u051d": "w",
        "\u0261": "g", "\u0410": "A", "\u0412": "B", "\u0415": "E", "\u041a": "K", "\u041c": "M", "\u041d": "H",
        "\u041e": "O", "\u0420": "P", "\u0421": "C", "\u0422": "T", "\u0425": "X", "\u0406": "I", "\u0408": "J",
        "\u0405": "S", "\u04c0": "I", "\u0391": "A", "\u0392": "B", "\u0395": "E", "\u0396": "Z", "\u0397": "H",
        "\u0399": "I", "\u039a": "K", "\u039c": "M", "\u039d": "N", "\u039f": "O", "\u03a1": "P", "\u03a4": "T",
        "\u03a5": "Y", "\u03a7": "X", "\u03bf": "o", "\u03b1": "a", "\u03b9": "i", "\u03ba": "k", "\u03c1": "p",
        "\u03bd": "v",
    }
)
PLAY_SCAN_EXTENSIONS = frozenset({".html", ".htm", ".md", ".txt", ".json", ".ts", ".tsx", ".js", ".jsx"})
ZIP_TEXT_EXTENSIONS = frozenset({".txt", ".md", ".json", ".html", ".htm", ".svg", ".xml", ".csv", ".yaml", ".yml"})
MAX_ZIP_TEXT_BYTES = 5 * 1024 * 1024


class InputError(Exception):
    """Raised on missing required files, invalid paths, malformed JSON, or bad CLI args (exit 2)."""


def normalize_for_scan(text: str) -> str:
    """Canonicalize text before forbidden-rule scanning so rendering-equivalent obfuscation cannot false-green.

    Strip invisible format chars BEFORE NFKC (so zero-width chars between a base letter and NFD combining mark
    cannot block composition) -> NFKC (fullwidth/math letters, NBSP, ligatures) -> strip any remaining invisible
    chars -> fold Unicode dashes to '-' -> fold high-confidence Cyrillic/Greek homoglyphs to Latin -> NFC
    (re-compose homoglyph+combining sequences such as Cyrillic о + U+0301 into NFC ó).
    """
    if not text:
        return text
    out = INVISIBLE_CHARS_RE.sub("", text)
    out = unicodedata.normalize("NFKC", out)
    out = INVISIBLE_CHARS_RE.sub("", out)
    out = UNICODE_DASHES_RE.sub("-", out)
    out = out.translate(CONFUSABLES_TABLE)
    return unicodedata.normalize("NFC", out)


def strip_combining_marks(text: str) -> str:
    """Return NFD-decomposed text with nonspacing combining marks (Mn) removed (defeats combining-mark splits)."""
    if not text:
        return text
    return "".join(ch for ch in unicodedata.normalize("NFD", text) if unicodedata.category(ch) != "Mn")


def json_text_blob(obj: Any) -> str:
    """Newline-joined decoded JSON keys + string values (defeats \\uXXXX escapes in raw JSON source)."""
    parts: list[str] = []
    stack: list[Any] = [obj]
    while stack:
        cur = stack.pop()
        if isinstance(cur, str):
            parts.append(cur)
        elif isinstance(cur, Mapping):
            for k, v in cur.items():
                parts.append(str(k))
                stack.append(v)
        elif isinstance(cur, list):
            stack.extend(reversed(cur))
    return "\n".join(parts)


@dataclasses.dataclass
class Finding:
    target: str
    severity: str  # "error" | "warning"
    code: str
    path: str
    message: str
    excerpt: str = ""

    def to_dict(self) -> dict[str, str]:
        data = {
            "target": self.target,
            "severity": self.severity,
            "code": self.code,
            "path": self.path,
            "message": self.message,
        }
        if self.excerpt:
            data["excerpt"] = self.excerpt
        return data


@dataclasses.dataclass
class TargetResult:
    id: str
    name: str
    status: str  # "PASS" | "WARN" | "FAIL"
    duration_ms: int
    summary: str
    errors: int = 0
    warnings: int = 0
    metrics: dict[str, Any] = dataclasses.field(default_factory=dict)
    findings: list[Finding] = dataclasses.field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "status": self.status,
            "duration_ms": self.duration_ms,
            "summary": self.summary,
            "errors": self.errors,
            "warnings": self.warnings,
            "metrics": self.metrics,
            "findings": [f.to_dict() for f in self.findings],
        }


@dataclasses.dataclass
class CompiledRule:
    id: str
    pattern: str
    reason: str
    regex: re.Pattern[str]
    allow_regex: re.Pattern[str] | None = None


@dataclasses.dataclass
class ArtifactDigest:
    role: str
    path: str
    sha256: str
    size_bytes: int
    status: str = "verified"

    def to_dict(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "path": self.path,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
            "status": self.status,
        }


# ---------------------------------------------------------------------------
# HTML Inspection (stdlib HTMLParser)
# ---------------------------------------------------------------------------


class LiteraryHtmlInspector(HTMLParser):
    """Extracts visible reader text, JSON-LD payloads, universe bootstrap JSON, and <form> tags."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.text_parts: list[str] = []
        # Rendering-accurate text: inline runs glued, block boundaries spaced, includes noscript/template
        # and form-ish attributes (placeholder/value/label). Comments are captured separately so a non-empty
        # comment ("Sol<!-- split -->ana") cannot break adjacent rendered text while still being scanned.
        self.glued_parts: list[str] = []
        self.comment_parts: list[str] = []
        self._non_rendered_depth = 0
        self.html_lang: str | None = None
        self.forms: list[dict[str, str]] = []
        self.jsonld_blocks: list[str] = []
        self.universe_bootstrap_raw: str | None = None
        self._skip_depth = 0
        self._capture_script: str | None = None
        self._script_buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        # HTML5 first-attribute-wins semantics
        attr_map: dict[str, str] = {}
        for k, v in attrs:
            kl = k.lower()
            if kl not in attr_map:
                attr_map[kl] = "" if v is None else v

        if tag_l == "html" and self.html_lang is None:
            self.html_lang = attr_map.get("lang", "").strip().lower() or None

        if tag_l == "script":
            stype = attr_map.get("type", "").strip().lower()
            sid = attr_map.get("id", "").strip()
            if stype == "application/ld+json":
                self._capture_script = "jsonld"
                self._script_buf = []
            elif stype == "application/json" and sid == "universe-canon-bootstrap":
                self._capture_script = "universe-bootstrap"
                self._script_buf = []

        if tag_l in SKIP_HTML_TEXT_TAGS:
            self._skip_depth += 1
        if tag_l in NON_RENDERED_TAGS:
            self._non_rendered_depth += 1
        if tag_l not in INLINE_HTML_TAGS:
            self.glued_parts.append(" ")

        if tag_l == "form":
            self.forms.append(attr_map)

        for key in ("alt", "title", "aria-label"):
            val = attr_map.get(key)
            if val:
                self.text_parts.append(val)
        for key in GLUED_TEXT_ATTRS:
            val = attr_map.get(key)
            if val:
                self.glued_parts.append(f" {val} ")

        if tag_l == "meta":
            mname = attr_map.get("name", "").lower()
            mprop = attr_map.get("property", "").lower()
            if mname in ("description", "twitter:description", "twitter:title") or mprop in (
                "og:description",
                "og:title",
                "og:image:alt",
            ):
                content = attr_map.get("content", "")
                if content:
                    self.text_parts.append(content)
            content_any = attr_map.get("content", "")
            if content_any:
                self.glued_parts.append(f" {content_any} ")

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l == "script" and self._capture_script is not None:
            payload = "".join(self._script_buf).strip()
            if self._capture_script == "jsonld":
                self.jsonld_blocks.append(payload)
            elif self._capture_script == "universe-bootstrap":
                self.universe_bootstrap_raw = payload
            self._capture_script = None
            self._script_buf = []
        if tag_l in SKIP_HTML_TEXT_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        if tag_l in NON_RENDERED_TAGS and self._non_rendered_depth > 0:
            self._non_rendered_depth -= 1
        if tag_l not in INLINE_HTML_TAGS:
            self.glued_parts.append(" ")

    def handle_data(self, data: str) -> None:
        if self._capture_script is not None:
            self._script_buf.append(data)
        if self._skip_depth == 0:
            self.text_parts.append(data)
        if self._non_rendered_depth == 0:
            self.glued_parts.append(data)

    def handle_comment(self, data: str) -> None:
        # Comments ship in public page source, but render as zero characters between adjacent text runs;
        # capture them separately so "Sol<!-- split -->ana" still glues to "Solana" while comments are scanned too.
        self.comment_parts.append(data)

    @property
    def visible_text(self) -> str:
        raw = " ".join(self.text_parts)
        return re.sub(r"\s+", " ", html.unescape(raw)).strip()

    @property
    def glued_text(self) -> str:
        return re.sub(r"\s+", " ", html.unescape("".join(self.glued_parts))).strip()

    @property
    def comment_text(self) -> str:
        return re.sub(r"\s+", " ", html.unescape(" ".join(self.comment_parts))).strip()

    @property
    def jsonld_decoded_text(self) -> str:
        out: list[str] = []
        for block in self.jsonld_blocks:
            try:
                out.append(json_text_blob(json.loads(block)))
            except (json.JSONDecodeError, ValueError):
                out.append(block)
        return "\n".join(out)


def inspect_html(markup: str) -> LiteraryHtmlInspector:
    parser = LiteraryHtmlInspector()
    parser.feed(markup)
    parser.close()
    return parser


# ---------------------------------------------------------------------------
# IO, Hashing & Rule Compilation Helpers
# ---------------------------------------------------------------------------


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _rel_display(path: str, base_dir: str) -> str:
    try:
        rel = os.path.relpath(path, base_dir).replace(os.sep, "/")
        if not rel.startswith(".."):
            return rel
    except ValueError:
        pass
    return path.replace(os.sep, "/")


def _require_file_bytes(path: str, label: str) -> bytes:
    if not os.path.exists(path):
        raise InputError(f"required {label} not found: {path}")
    if not os.path.isfile(path):
        raise InputError(f"required {label} is not a regular file: {path}")
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except OSError as exc:
        raise InputError(f"unable to read {label} ({path}): {exc}") from exc


def _require_json_file(path: str, label: str) -> tuple[Any, bytes, str]:
    raw_bytes = _require_file_bytes(path, label)
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise InputError(f"invalid UTF-8 in {label} ({path}): {exc}") from exc
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise InputError(f"malformed JSON in {label} ({path}): {exc}") from exc
    return parsed, raw_bytes, text


def _compile_rule_list(
    raw_rules: Any,
    section: str,
    *,
    default_allow: re.Pattern[str] | None = None,
) -> tuple[list[CompiledRule], list[Finding]]:
    compiled: list[CompiledRule] = []
    findings: list[Finding] = []
    if not isinstance(raw_rules, list) or not raw_rules:
        findings.append(
            Finding(
                target="canon_schema",
                severity="error",
                code="canon-schema-rules-missing",
                path=section,
                message=f"Expected non-empty rule list at {section}",
            )
        )
        return compiled, findings

    seen_ids: set[str] = set()
    for idx, entry in enumerate(raw_rules):
        if not isinstance(entry, Mapping):
            findings.append(
                Finding(
                    target="canon_schema",
                    severity="error",
                    code="canon-schema-rule-invalid",
                    path=f"{section}[{idx}]",
                    message="Rule entry must be a JSON object",
                )
            )
            continue
        rid = entry.get("id")
        pat = entry.get("pattern")
        reason = entry.get("reason")
        if not isinstance(rid, str) or not rid.strip():
            findings.append(
                Finding("canon_schema", "error", "canon-schema-rule-id", f"{section}[{idx}]", "Rule missing valid 'id'")
            )
            continue
        if not isinstance(pat, str) or not pat:
            findings.append(
                Finding("canon_schema", "error", "canon-schema-rule-pattern", f"{section}.{rid}", "Rule missing regex 'pattern'")
            )
            continue
        if not isinstance(reason, str) or not reason.strip():
            findings.append(
                Finding("canon_schema", "error", "canon-schema-rule-reason", f"{section}.{rid}", "Rule missing 'reason'")
            )
            continue
        if rid in seen_ids:
            findings.append(
                Finding("canon_schema", "error", "canon-schema-rule-duplicate-id", f"{section}.{rid}", f"Duplicate rule id {rid!r} (shadowing risk)")
            )
            continue
        seen_ids.add(rid)
        try:
            rx = re.compile(pat, re.IGNORECASE)
        except re.error as exc:
            findings.append(
                Finding("canon_schema", "error", "canon-schema-rule-regex", f"{section}.{rid}", f"Invalid regex: {exc}")
            )
            continue
        degenerate = _degenerate_rule_reason(rx)
        if degenerate:
            findings.append(
                Finding("canon_schema", "error", "canon-schema-rule-degenerate", f"{section}.{rid}", degenerate)
            )
            continue
        allow_rx = default_allow
        if "allow_if_preceded_by" in entry and entry["allow_if_preceded_by"]:
            try:
                allow_rx = re.compile(str(entry["allow_if_preceded_by"]), re.IGNORECASE)
            except re.error as exc:
                findings.append(
                    Finding(
                        "canon_schema",
                        "error",
                        "canon-schema-allow-regex",
                        f"{section}.{rid}",
                        f"Invalid allow_if_preceded_by regex: {exc}",
                    )
                )
                continue
            permissive = _permissive_allow_reason(allow_rx)
            if permissive:
                findings.append(
                    Finding("canon_schema", "error", "canon-schema-allow-permissive", f"{section}.{rid}", permissive)
                )
                continue
        compiled.append(CompiledRule(id=rid, pattern=pat, reason=reason, regex=rx, allow_regex=allow_rx))
    return compiled, findings


# Neutral, non-negated prefixes an allow-list must never accept (otherwise the rule is silently disabled).
ALLOW_LIST_NEUTRAL_PREFIXES = ("", "Buy now: ", "A huge ", "Official ", "No fees, just a huge ", "nothing beats this ")


def _degenerate_rule_reason(rx: re.Pattern[str]) -> str | None:
    if rx.search("") is not None:
        return f"Regex {rx.pattern!r} matches the empty string (malformed alternation/quantifier)"
    return None


def _permissive_allow_reason(rx: re.Pattern[str]) -> str | None:
    for prefix in ALLOW_LIST_NEUTRAL_PREFIXES:
        if rx.search(prefix) is not None:
            return f"allow_if_preceded_by {rx.pattern!r} accepts non-negated prefix {prefix!r} (bypass)"
    return None


def _snippet(text: str, start: int, end: int, radius: int = 48) -> str:
    lo = max(0, start - radius)
    hi = min(len(text), end + radius)
    chunk = re.sub(r"\s+", " ", text[lo:hi]).strip()
    return chunk


def _scan_rules(
    text: str,
    rules: Sequence[CompiledRule],
    *,
    target: str,
    rel_path: str,
    severity: str = "error",
    code_prefix: str = "",
) -> list[Finding]:
    findings: list[Finding] = []
    seen_codes: set[tuple[str, str]] = set()
    norm = normalize_for_scan(text)
    folded = strip_combining_marks(norm)
    scan_forms = [norm] if folded == norm else [norm, folded]
    for candidate in scan_forms:
        for rule in rules:
            for match in rule.regex.finditer(candidate):
                if rule.allow_regex is not None:
                    prefix = candidate[max(0, match.start() - 80) : match.start()]
                    if rule.allow_regex.search(prefix):
                        continue
                matched = match.group(0)
                key = (rule.id, strip_combining_marks(matched).lower())
                if key in seen_codes:
                    continue
                seen_codes.add(key)
                code = f"{code_prefix}{rule.id}" if code_prefix else rule.id
                findings.append(
                    Finding(
                        target=target,
                        severity=severity,
                        code=code,
                        path=rel_path,
                        message=f"{rule.reason} (matched {matched!r})",
                        excerpt=_snippet(candidate, match.start(), match.end()),
                    )
                )
    return findings


def _scan_variants(
    variants: Sequence[str],
    rules: Sequence[CompiledRule],
    *,
    target: str,
    rel_path: str,
    seen: set[tuple[str, str]] | None = None,
) -> list[Finding]:
    """Scan several decoded renderings of one surface; de-duplicate by (code, message)."""
    seen = set() if seen is None else seen
    out: list[Finding] = []
    done: set[str] = set()
    for text in variants:
        if not text or text in done:
            continue
        done.add(text)
        for f in _scan_rules(text, rules, target=target, rel_path=rel_path):
            key = (f.code, f.message.lower())
            if key not in seen:
                seen.add(key)
                out.append(f)
    return out


def _decoded_markup_variants(raw: str) -> list[str]:
    """Raw markup + entity-decoded + percent-decoded renderings (href/src/attr obfuscation)."""
    unescaped = html.unescape(raw)
    return [raw, unescaped, urllib.parse.unquote(unescaped)]


def _affirmative_search(rx: re.Pattern[str], text: str, negation_rx: re.Pattern[str] | None) -> bool:
    """True iff ``rx`` matches somewhere WITHOUT a negation token inside the matched span (Unicode-normalized)."""
    norm = normalize_for_scan(text)
    for m in rx.finditer(norm):
        if negation_rx is None or not negation_rx.search(m.group(0)):
            return True
    return False


def _safe_rel_surface(rel: Any) -> bool:
    if not isinstance(rel, str) or not rel or "\\" in rel or "\x00" in rel:
        return False
    if rel.startswith("/") or os.path.isabs(rel) or re.match(r"^[A-Za-z]:", rel):
        return False
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return False
    return rel.lower().endswith((".html", ".htm"))


def _is_within(path: str, root: str) -> bool:
    real_path = os.path.realpath(path)
    real_root = os.path.realpath(root)
    return real_path == real_root or real_path.startswith(real_root.rstrip(os.sep) + os.sep)


def _finalize_target(
    target_id: str,
    name: str,
    start_ts: float,
    findings: list[Finding],
    metrics: dict[str, Any],
    summary_ok: str,
) -> TargetResult:
    elapsed_ms = int((time.monotonic() - start_ts) * 1000)
    errors = sum(1 for f in findings if f.severity == "error")
    warnings = sum(1 for f in findings if f.severity == "warning")
    if errors > 0:
        status = "FAIL"
        summary = f"{errors} error(s), {warnings} warning(s) — {summary_ok}"
    elif warnings > 0:
        status = "WARN"
        summary = f"0 errors, {warnings} warning(s) — {summary_ok}"
    else:
        status = "PASS"
        summary = summary_ok
    return TargetResult(
        id=target_id,
        name=name,
        status=status,
        duration_ms=elapsed_ms,
        summary=summary,
        errors=errors,
        warnings=warnings,
        metrics=metrics,
        findings=findings,
    )


# ---------------------------------------------------------------------------
# Target 1: Canon Facts Self-Validation & Rule Compilation
# ---------------------------------------------------------------------------


@dataclasses.dataclass
class CompiledCanonRuleset:
    canon: Mapping[str, Any]
    chapter_required_re: re.Pattern[str]
    chapter_drift_rule: CompiledRule
    pricing_drift_rule: CompiledRule
    kora_required_re: re.Pattern[str]
    kora_drift_rule: CompiledRule
    city_drift_rule: CompiledRule
    ai_voice_rule: CompiledRule
    expansion_boast_rule: CompiledRule
    exact_date_rules: list[CompiledRule]
    store_rules: list[CompiledRule]
    claim_rules: list[CompiledRule]
    lore_drift_rules: list[CompiledRule]
    literary_brand_rules: list[CompiledRule]
    play_brand_rules: list[CompiledRule]
    universe_spoiler_rules: list[CompiledRule]
    kora_negation_rule: CompiledRule | None = None
    kora_negation_guard_re: re.Pattern[str] | None = None

    @property
    def kora_rules(self) -> list[CompiledRule]:
        return [self.kora_drift_rule] + ([self.kora_negation_rule] if self.kora_negation_rule else [])

    def kora_partner_affirmed(self, text: str) -> bool:
        return _affirmative_search(self.kora_required_re, text, self.kora_negation_guard_re)


# Built-in canaries: every core compiled rule must fire on its drift sample and stay silent on canonical copy.
# A regex that compiles but is neutered (typo, over-tight anchor) is a silent false-green; this fails it closed.
RuleGetter = Callable[["CompiledCanonRuleset"], Sequence[CompiledRule]]
RULE_CANARIES: tuple[tuple[str, RuleGetter, tuple[str, ...], tuple[str, ...]], ...] = (
    (
        "kora",
        lambda rs: rs.kora_rules,
        (
            "Kora Vega is Mileo's sister.",
            "Kora Chen",
            "Kora Vega leads the raid. She is Mileo's sister.",
            "Kora Vega is not Mileo's partner.",
        ),
        ("Kora Vega, Mileo Chen's partner in the resistance.", "Sierra, the sister beneath the commander."),
    ),
    ("city", lambda rs: [rs.city_drift_rule], ("Neo-Veridia", "Neo Veridia", "NeoVeridia"), ("Neo-Citania",)),
    ("chapters", lambda rs: [rs.chapter_drift_rule], ("12 chapters", "twelve chapters"), ("15 chapters + epilogue",)),
    ("pricing", lambda rs: [rs.pricing_drift_rule], ("$4.99", "$5", "4.99 USD"), ("$0.99 launch week, $3.99 regular",)),
    ("ai-voice", lambda rs: [rs.ai_voice_rule], ("narrated with AI voices",), ("Made with AI",)),
    ("17k-74k", lambda rs: [rs.expansion_boast_rule], ("from 17k to 74k words",), ("~74,000 words",)),
    (
        "exact-date",
        lambda rs: rs.exact_date_rules,
        ("March 15, 2027", "2027-03-15", "Q1 2027", "15/03/2027"),
        ("Releasing in 2027.",),
    ),
    ("claims", lambda rs: rs.claim_rules, ("Pre-order now", "available now"), ("Join the 2027 waitlist",)),
    (
        "literary-brand",
        lambda rs: rs.literary_brand_rules,
        ("GoalChain", "Solana", "crypto", "wallet", "play.goalworld.fun"),
        ("A dystopian biopunk techno-thriller set in Neo-Citania.",),
    ),
    (
        "play-brand",
        lambda rs: rs.play_brand_rules,
        ("a great investment", "presale now open", "send mainnet SOL", "No real money, official presale"),
        ("Never an investment. No presale. No mainnet SOL. No yield.",),
    ),
)
KORA_REQUIRED_CANARIES: tuple[tuple[str, bool], ...] = (
    ("Kora Vega, his partner in the resistance.", True),
    ("Kora Vega is not Mileo's partner.", False),
    ("Kora Vega was never his partner.", False),
)


def _run_rule_canaries(rs: "CompiledCanonRuleset", canon_rel: str) -> tuple[list[Finding], int]:
    findings: list[Finding] = []
    passed = 0
    for name, getter, positives, negatives in RULE_CANARIES:
        rules = list(getter(rs))
        for sample in positives:
            if _scan_rules(sample, rules, target="canon_schema", rel_path=canon_rel):
                passed += 1
            else:
                findings.append(
                    Finding("canon_schema", "error", "canon-rule-canary-missed", canon_rel, f"{name} rules failed to flag drift canary {sample!r}")
                )
        for sample in negatives:
            hits = _scan_rules(sample, rules, target="canon_schema", rel_path=canon_rel)
            if not hits:
                passed += 1
            else:
                findings.append(
                    Finding(
                        "canon_schema",
                        "error",
                        "canon-rule-canary-false-positive",
                        canon_rel,
                        f"{name} rules flagged canonical copy {sample!r} ({', '.join(sorted({h.code for h in hits}))})",
                    )
                )
    for sample, expected in KORA_REQUIRED_CANARIES:
        if rs.kora_partner_affirmed(sample) == expected:
            passed += 1
        else:
            findings.append(
                Finding(
                    "canon_schema",
                    "error",
                    "canon-kora-required-canary",
                    canon_rel,
                    f"Kora partner affirmation check on {sample!r}: expected {expected}, got {not expected}",
                )
            )
    return findings, passed


def compile_canon_schema(
    canon: Any,
    canon_rel: str,
) -> tuple[TargetResult, CompiledCanonRuleset | None]:
    t0 = time.monotonic()
    findings: list[Finding] = []
    if not isinstance(canon, Mapping):
        findings.append(
            Finding("canon_schema", "error", "canon-root-not-object", canon_rel, "canon_facts.json root must be a JSON object")
        )
        return _finalize_target("canon_schema", "Canon v7.1 Knowledge Graph Schema", t0, findings, {}, "invalid root"), None

    def req_path(obj: Mapping[str, Any], *keys: str) -> Any:
        cur: Any = obj
        for k in keys:
            if not isinstance(cur, Mapping) or k not in cur:
                return None
            cur = cur[k]
        return cur

    # Core scalar invariants
    if canon.get("canon_version") != "7.1":
        findings.append(
            Finding("canon_schema", "error", "canon-version-mismatch", canon_rel, f"canon_version must be '7.1' (got {canon.get('canon_version')!r})")
        )
    if not isinstance(canon.get("schema_version"), str) or not canon["schema_version"].strip():
        findings.append(
            Finding("canon_schema", "error", "canon-schema-version-missing", canon_rel, "schema_version must be a non-empty string")
        )

    # Structure
    if req_path(canon, "structure", "chapters") != 15 or req_path(canon, "structure", "has_epilogue") is not True:
        findings.append(
            Finding("canon_schema", "error", "canon-structure-invalid", canon_rel, "structure must lock 15 chapters + has_epilogue=true")
        )
    if req_path(canon, "structure", "canonical_label") != "15 chapters + epilogue":
        findings.append(
            Finding("canon_schema", "error", "canon-structure-label", canon_rel, "structure.canonical_label must be '15 chapters + epilogue'")
        )

    # Pricing
    if req_path(canon, "pricing", "launch_week_display") != "$0.99" or req_path(canon, "pricing", "regular_display") != "$3.99":
        findings.append(
            Finding("canon_schema", "error", "canon-pricing-invalid", canon_rel, "pricing must lock $0.99 launch week and $3.99 regular")
        )

    # Release window
    if req_path(canon, "release", "window") != "2027":
        findings.append(
            Finding("canon_schema", "error", "canon-release-window", canon_rel, "release.window must be '2027'")
        )
    if req_path(canon, "release", "exact_date_allowed") is not False:
        findings.append(
            Finding("canon_schema", "error", "canon-exact-date-policy", canon_rel, "release.exact_date_allowed must be false")
        )
    if req_path(canon, "release", "store_names_allowed") is not False:
        findings.append(
            Finding("canon_schema", "error", "canon-store-policy", canon_rel, "release.store_names_allowed must be false")
        )

    # World & Frequencies
    if req_path(canon, "world", "city", "canonical") != "Neo-Citania":
        findings.append(
            Finding("canon_schema", "error", "canon-city-invalid", canon_rel, "world.city.canonical must be 'Neo-Citania'")
        )
    if req_path(canon, "world", "frequencies", "control", "hz") != 432:
        findings.append(
            Finding("canon_schema", "error", "canon-freq-control", canon_rel, "world.frequencies.control.hz must be 432")
        )
    if req_path(canon, "world", "frequencies", "awakening", "hz") != 528:
        findings.append(
            Finding("canon_schema", "error", "canon-freq-awakening", canon_rel, "world.frequencies.awakening.hz must be 528")
        )

    # Disclosures & Waitlist
    if req_path(canon, "disclosures", "ai_visual_label") != "Made with AI":
        findings.append(
            Finding("canon_schema", "error", "canon-disclosure-label", canon_rel, "disclosures.ai_visual_label must be 'Made with AI'")
        )
    if req_path(canon, "disclosures", "ai_voices_allowed") is not False:
        findings.append(
            Finding("canon_schema", "error", "canon-ai-voices-policy", canon_rel, "disclosures.ai_voices_allowed must be false")
        )
    if req_path(canon, "waitlist", "form_id") != "10366763":
        findings.append(
            Finding("canon_schema", "error", "canon-waitlist-form-id", canon_rel, "waitlist.form_id must be '10366763'")
        )

    # Relationship check: Kora Vega = partner (forbids sister & Kora Chen)
    rels = canon.get("relationships")
    kora_rel: Mapping[str, Any] | None = None
    if isinstance(rels, list):
        for r in rels:
            if isinstance(r, Mapping) and r.get("from") == "kora_vega" and r.get("to") == "mileo_chen":
                kora_rel = r
                break
    if kora_rel is None or kora_rel.get("canonical_relation") != "partner":
        findings.append(
            Finding("canon_schema", "error", "canon-kora-relation", canon_rel, "relationships must define kora_vega -> mileo_chen as 'partner'")
        )
    else:
        forb = kora_rel.get("forbidden_drifts") or []
        if "sister" not in forb or "Kora Chen" not in forb:
            findings.append(
                Finding("canon_schema", "error", "canon-kora-forbidden-drifts", canon_rel, "kora_vega relationship must explicitly forbid 'sister' and 'Kora Chen'")
            )

    # Brand-boundary surface policy completeness
    lit_surfaces = set(req_path(canon, "brand_boundaries", "literary", "surfaces") or [])
    required_lit = {"book", "universe", "press", "reader", "dossier"}
    missing_lit = sorted(required_lit - lit_surfaces)
    if missing_lit:
        findings.append(
            Finding(
                "canon_schema",
                "error",
                "canon-literary-surfaces-incomplete",
                canon_rel,
                f"brand_boundaries.literary.surfaces missing required surfaces: {', '.join(missing_lit)}",
            )
        )

    # Dist surface paths: safe relative .html paths only (no traversal/absolute escape), book+universe mandatory
    req_dist = req_path(canon, "brand_boundaries", "literary", "live_dist_required_surfaces")
    opt_dist = req_path(canon, "brand_boundaries", "literary", "live_dist_optional_surfaces")
    if not isinstance(req_dist, list) or not {"book.html", "universe.html"} <= set(x for x in req_dist if isinstance(x, str)):
        findings.append(
            Finding(
                "canon_schema",
                "error",
                "canon-dist-required-surfaces",
                canon_rel,
                "brand_boundaries.literary.live_dist_required_surfaces must include 'book.html' and 'universe.html'",
            )
        )
    if opt_dist is not None and not isinstance(opt_dist, list):
        findings.append(
            Finding("canon_schema", "error", "canon-dist-optional-surfaces", canon_rel, "live_dist_optional_surfaces must be a list")
        )
    for rel in list(req_dist if isinstance(req_dist, list) else []) + list(opt_dist if isinstance(opt_dist, list) else []):
        if not _safe_rel_surface(rel):
            findings.append(
                Finding(
                    "canon_schema",
                    "error",
                    "canon-surface-path-unsafe",
                    canon_rel,
                    f"Unsafe dist surface path {rel!r} (must be relative .html, no '..', no absolute/backslash)",
                )
            )

    # Compile all rule lists
    exact_date_rules, f1 = _compile_rule_list(req_path(canon, "release", "forbidden_exact_date_rules"), "release.forbidden_exact_date_rules")
    store_rules, f2 = _compile_rule_list(req_path(canon, "release", "forbidden_store_rules"), "release.forbidden_store_rules")
    claim_rules, f3 = _compile_rule_list(req_path(canon, "release", "forbidden_claim_rules"), "release.forbidden_claim_rules")
    lore_drift_rules, f4 = _compile_rule_list(req_path(canon, "world", "forbidden_lore_rules"), "world.forbidden_lore_rules")
    literary_brand_rules, f5 = _compile_rule_list(
        req_path(canon, "brand_boundaries", "literary", "forbidden_rules"),
        "brand_boundaries.literary.forbidden_rules",
    )

    play_allow_pat = req_path(canon, "brand_boundaries", "goalchain_play", "allow_if_preceded_by")
    play_allow_rx: re.Pattern[str] | None = None
    if isinstance(play_allow_pat, str) and play_allow_pat:
        try:
            play_allow_rx = re.compile(play_allow_pat, re.IGNORECASE)
        except re.error as exc:
            findings.append(
                Finding("canon_schema", "error", "canon-play-allow-regex", canon_rel, f"Invalid goalchain_play.allow_if_preceded_by: {exc}")
            )
        else:
            permissive = _permissive_allow_reason(play_allow_rx)
            if permissive:
                findings.append(Finding("canon_schema", "error", "canon-play-allow-permissive", canon_rel, permissive))
                play_allow_rx = None

    play_brand_rules, f6 = _compile_rule_list(
        req_path(canon, "brand_boundaries", "goalchain_play", "forbidden_rules"),
        "brand_boundaries.goalchain_play.forbidden_rules",
        default_allow=play_allow_rx,
    )
    universe_spoiler_rules, f7 = _compile_rule_list(
        req_path(canon, "spoiler_guards", "universe_forbidden_rules"),
        "spoiler_guards.universe_forbidden_rules",
    )
    findings.extend(f1 + f2 + f3 + f4 + f5 + f6 + f7)

    # Verify core literary and play boundary rule coverage
    lit_rule_ids = {r.id for r in literary_brand_rules}
    for req_id in ("brand-goalchain", "brand-solana", "brand-crypto", "brand-wallet"):
        if req_id not in lit_rule_ids:
            findings.append(
                Finding("canon_schema", "error", "canon-literary-rule-missing", canon_rel, f"Missing required literary boundary rule {req_id!r}")
            )
    play_rule_ids = {r.id for r in play_brand_rules}
    for req_id in ("play-investment", "play-presale", "play-mainnet-sol"):
        if req_id not in play_rule_ids:
            findings.append(
                Finding("canon_schema", "error", "canon-play-rule-missing", canon_rel, f"Missing required GoalChain Play boundary rule {req_id!r}")
            )

    # Compile single-pattern rules
    def compile_single(pat: Any, code: str, reason: str, field_name: str) -> CompiledRule | None:
        if not isinstance(pat, str) or not pat:
            findings.append(Finding("canon_schema", "error", f"canon-missing-{code}", canon_rel, f"Missing regex at {field_name}"))
            return None
        try:
            rx = re.compile(pat, re.IGNORECASE)
        except re.error as exc:
            findings.append(Finding("canon_schema", "error", f"canon-bad-regex-{code}", canon_rel, f"Invalid regex at {field_name}: {exc}"))
            return None
        degenerate = _degenerate_rule_reason(rx)
        if degenerate:
            findings.append(Finding("canon_schema", "error", f"canon-degenerate-regex-{code}", canon_rel, f"{field_name}: {degenerate}"))
            return None
        return CompiledRule(id=code, pattern=pat, reason=reason, regex=rx)

    def compile_rx(pat: Any, field_name: str) -> re.Pattern[str] | None:
        if not isinstance(pat, str) or not pat:
            findings.append(Finding("canon_schema", "error", "canon-missing-regex", canon_rel, f"Missing regex at {field_name}"))
            return None
        try:
            rx = re.compile(pat, re.IGNORECASE)
        except re.error as exc:
            findings.append(Finding("canon_schema", "error", "canon-invalid-regex", canon_rel, f"Invalid regex at {field_name}: {exc}"))
            return None
        degenerate = _degenerate_rule_reason(rx)
        if degenerate:
            findings.append(Finding("canon_schema", "error", "canon-degenerate-regex", canon_rel, f"{field_name}: {degenerate}"))
            return None
        return rx

    chapter_required_re = compile_rx(req_path(canon, "structure", "required_pattern"), "structure.required_pattern")
    chapter_drift_rule = compile_single(
        req_path(canon, "structure", "forbidden_chapter_count_pattern"),
        "canon-chapter-count-drift",
        "Canon v7.1 violation: chapter count drift (must be 15 chapters + epilogue)",
        "structure.forbidden_chapter_count_pattern",
    )
    pricing_drift_rule = compile_single(
        req_path(canon, "pricing", "forbidden_price_pattern"),
        "canon-pricing-drift",
        "Canon v7.1 violation: non-canon price (must be $0.99 launch week, $3.99 regular)",
        "pricing.forbidden_price_pattern",
    )
    kora_required_re = compile_rx(kora_rel.get("required_pattern") if kora_rel else None, "relationships[kora_vega].required_pattern")
    kora_drift_rule = compile_single(
        kora_rel.get("forbidden_pattern") if kora_rel else None,
        "canon-kora-sister-or-name-drift",
        "Canon v7.1 violation: Kora Vega is Mileo Chen's partner (never sister or 'Kora Chen')",
        "relationships[kora_vega].forbidden_pattern",
    )
    kora_negation_rule = compile_single(
        kora_rel.get("negated_relation_pattern") if kora_rel else None,
        "canon-kora-negated-partner",
        "Canon v7.1 violation: Kora Vega IS Mileo Chen's partner (negated/former-partner drift)",
        "relationships[kora_vega].negated_relation_pattern",
    )
    kora_negation_guard_re = compile_rx(
        kora_rel.get("required_negation_guard_pattern") if kora_rel else None,
        "relationships[kora_vega].required_negation_guard_pattern",
    )
    city_drift_rule = compile_single(
        req_path(canon, "world", "city", "forbidden_pattern"),
        "canon-neo-veridia-drift",
        "Canon v7.1 violation: pre-v7 city name 'Neo-Veridia' (canonical city is 'Neo-Citania')",
        "world.city.forbidden_pattern",
    )
    ai_voice_rule = compile_single(
        req_path(canon, "disclosures", "forbidden_ai_voice_pattern"),
        "policy-ai-voices",
        "Policy violation: AI voices / TTS claims are forbidden",
        "disclosures.forbidden_ai_voice_pattern",
    )
    expansion_boast_rule = compile_single(
        req_path(canon, "disclosures", "forbidden_expansion_boast_pattern"),
        "trust-17k-74k",
        "Trust violation: 17k -> 74k expansion boast is forbidden",
        "disclosures.forbidden_expansion_boast_pattern",
    )

    total_rules = (
        len(exact_date_rules)
        + len(store_rules)
        + len(claim_rules)
        + len(lore_drift_rules)
        + len(literary_brand_rules)
        + len(play_brand_rules)
        + len(universe_spoiler_rules)
        + 7
    )
    metrics = {
        "canon_version": canon.get("canon_version"),
        "schema_version": canon.get("schema_version"),
        "compiled_rules": total_rules,
        "literary_surfaces_declared": len(lit_surfaces),
        "literary_brand_rules": len(literary_brand_rules),
        "play_brand_rules": len(play_brand_rules),
    }

    if (
        chapter_required_re is None
        or chapter_drift_rule is None
        or pricing_drift_rule is None
        or kora_required_re is None
        or kora_drift_rule is None
        or kora_negation_rule is None
        or kora_negation_guard_re is None
        or city_drift_rule is None
        or ai_voice_rule is None
        or expansion_boast_rule is None
    ):
        res = _finalize_target("canon_schema", "Canon v7.1 Knowledge Graph Schema", t0, findings, metrics, "schema incomplete")
        return res, None

    ruleset = CompiledCanonRuleset(
        canon=canon,
        chapter_required_re=chapter_required_re,
        chapter_drift_rule=chapter_drift_rule,
        pricing_drift_rule=pricing_drift_rule,
        kora_required_re=kora_required_re,
        kora_drift_rule=kora_drift_rule,
        city_drift_rule=city_drift_rule,
        ai_voice_rule=ai_voice_rule,
        expansion_boast_rule=expansion_boast_rule,
        exact_date_rules=exact_date_rules,
        store_rules=store_rules,
        claim_rules=claim_rules,
        lore_drift_rules=lore_drift_rules,
        literary_brand_rules=literary_brand_rules,
        play_brand_rules=play_brand_rules,
        universe_spoiler_rules=universe_spoiler_rules,
        kora_negation_rule=kora_negation_rule,
        kora_negation_guard_re=kora_negation_guard_re,
    )
    canary_findings, canaries_passed = _run_rule_canaries(ruleset, canon_rel)
    findings.extend(canary_findings)
    metrics["rule_canaries_passed"] = canaries_passed
    res = _finalize_target(
        "canon_schema",
        "Canon v7.1 Knowledge Graph Schema",
        t0,
        findings,
        metrics,
        f"v{canon.get('canon_version')} valid, {total_rules} rules compiled, {canaries_passed} canaries passed",
    )
    return res, ruleset


# ---------------------------------------------------------------------------
# Target 2: FILM/WORLD_TOKENS.json Parity
# ---------------------------------------------------------------------------


def validate_world_tokens(
    world_tokens: Any,
    raw_text: str,
    rel_path: str,
    ruleset: CompiledCanonRuleset,
) -> TargetResult:
    t0 = time.monotonic()
    findings: list[Finding] = []
    canon = ruleset.canon

    if not isinstance(world_tokens, Mapping):
        findings.append(Finding("world_tokens", "error", "wt-root-invalid", rel_path, "WORLD_TOKENS.json must be a JSON object"))
        return _finalize_target("world_tokens", "Film WORLD_TOKENS.json Parity", t0, findings, {}, "invalid root")

    wt_chars = world_tokens.get("characters")
    wt_locs = world_tokens.get("locations")
    wt_palette = world_tokens.get("palette")
    wt_aspect = world_tokens.get("aspect")

    if not isinstance(wt_chars, Mapping):
        findings.append(Finding("world_tokens", "error", "wt-characters-missing", rel_path, "WORLD_TOKENS.json missing 'characters' object"))
        wt_chars = {}
    if not isinstance(wt_locs, Mapping):
        findings.append(Finding("world_tokens", "error", "wt-locations-missing", rel_path, "WORLD_TOKENS.json missing 'locations' object"))
        wt_locs = {}
    if not isinstance(wt_palette, Mapping):
        findings.append(Finding("world_tokens", "error", "wt-palette-missing", rel_path, "WORLD_TOKENS.json missing 'palette' object"))
        wt_palette = {}

    # Character lock parity
    checked_chars = 0
    for cid, cspec in (canon.get("characters") or {}).items():
        if not isinstance(cspec, Mapping) or not cspec.get("in_world_tokens"):
            continue
        checked_chars += 1
        actual = wt_chars.get(cid)
        if not isinstance(actual, Mapping):
            findings.append(
                Finding("world_tokens", "error", "wt-character-missing", rel_path, f"Missing canonical character token {cid!r}")
            )
            continue
        if actual.get("display_name") != cspec.get("display_name"):
            findings.append(
                Finding(
                    "world_tokens",
                    "error",
                    "wt-character-name-drift",
                    rel_path,
                    f"Character {cid!r} display_name drift: expected {cspec.get('display_name')!r}, got {actual.get('display_name')!r}",
                )
            )
        if cspec.get("eyes") and actual.get("eyes") != cspec.get("eyes"):
            findings.append(
                Finding(
                    "world_tokens",
                    "error",
                    "wt-character-eyes-drift",
                    rel_path,
                    f"Character {cid!r} eyes drift: expected {cspec.get('eyes')!r}, got {actual.get('eyes')!r}",
                )
            )
        if cspec.get("lock_sheet_id") and actual.get("lock_sheet_id") != cspec.get("lock_sheet_id"):
            findings.append(
                Finding(
                    "world_tokens",
                    "error",
                    "wt-lock-sheet-drift",
                    rel_path,
                    f"Character {cid!r} lock_sheet_id drift: expected {cspec.get('lock_sheet_id')!r}, got {actual.get('lock_sheet_id')!r}",
                )
            )
        combined_notes = " ".join(
            [str(x) for x in (actual.get("scars") or [])] + [str(x) for x in (actual.get("invariants") or [])]
        )
        for req_inv in cspec.get("required_invariants") or []:
            if req_inv.lower() not in combined_notes.lower():
                findings.append(
                    Finding(
                        "world_tokens",
                        "error",
                        "wt-character-invariant-missing",
                        rel_path,
                        f"Character {cid!r} missing canonical invariant {req_inv!r}",
                    )
                )

    # Canonical city location lock
    city_loc_id = canon["world"]["city"]["location_id"]
    if city_loc_id not in wt_locs:
        findings.append(
            Finding("world_tokens", "error", "wt-city-location-missing", rel_path, f"Missing canonical city location lock {city_loc_id!r}")
        )

    # Palette parity
    palette_map = {
        "cascade": "cascade",
        "neo_citania": "neo_citania",
        "copper_gold": "copper_gold_accents",
        "atmosphere": "atmosphere",
    }
    for canon_key, wt_key in palette_map.items():
        expected_hex = {h.upper() for h in canon["world"]["palettes"].get(canon_key, [])}
        actual_raw = wt_palette.get(wt_key)
        if not isinstance(actual_raw, list):
            findings.append(
                Finding("world_tokens", "error", "wt-palette-group-missing", rel_path, f"Missing palette group {wt_key!r}")
            )
            continue
        actual_hex = {str(h).upper() for h in actual_raw}
        missing_hex = sorted(expected_hex - actual_hex)
        if missing_hex:
            findings.append(
                Finding(
                    "world_tokens",
                    "error",
                    "wt-palette-hex-drift",
                    rel_path,
                    f"Palette {wt_key!r} missing canonical hex(es): {', '.join(missing_hex)}",
                )
            )

    # Aspect ratio parity
    expected_aspect = canon["world"]["aspect_ratio"]
    if not isinstance(wt_aspect, Mapping) or wt_aspect.get("canon_feel") != expected_aspect["canon_feel"]:
        findings.append(
            Finding(
                "world_tokens",
                "error",
                "wt-aspect-drift",
                rel_path,
                f"aspect.canon_feel drift: expected {expected_aspect['canon_feel']!r}, got {wt_aspect.get('canon_feel') if isinstance(wt_aspect, Mapping) else None!r}",
            )
        )

    # Forbidden drift & literary brand-boundary scan across WORLD_TOKENS.json
    drift_rules = [
        ruleset.city_drift_rule,
        *ruleset.kora_rules,
        *ruleset.lore_drift_rules,
        *ruleset.store_rules,
        *ruleset.literary_brand_rules,
    ]
    findings.extend(
        _scan_variants(
            [raw_text, json_text_blob(world_tokens)], drift_rules, target="world_tokens", rel_path=rel_path
        )
    )

    metrics = {
        "characters_verified": checked_chars,
        "locations_count": len(wt_locs),
        "palettes_verified": len(palette_map),
    }
    return _finalize_target(
        "world_tokens",
        "Film WORLD_TOKENS.json Parity",
        t0,
        findings,
        metrics,
        f"{checked_chars} character locks, {len(wt_locs)} locations, {len(palette_map)} palettes verified",
    )


# ---------------------------------------------------------------------------
# Target 3: goalworld_site/src/data/universe-canon.json Parity
# ---------------------------------------------------------------------------


def validate_universe_canon(
    ucanon: Any,
    raw_text: str,
    rel_path: str,
    world_tokens: Mapping[str, Any] | None,
    ruleset: CompiledCanonRuleset,
) -> TargetResult:
    t0 = time.monotonic()
    findings: list[Finding] = []
    canon = ruleset.canon

    if not isinstance(ucanon, Mapping):
        findings.append(Finding("universe_canon", "error", "uc-root-invalid", rel_path, "universe-canon.json must be a JSON object"))
        return _finalize_target("universe_canon", "Universe Canon JSON Parity", t0, findings, {}, "invalid root")

    # Version & Edition parity
    if str(ucanon.get("version", "")) != str(canon["canon_version"]):
        findings.append(
            Finding(
                "universe_canon",
                "error",
                "uc-version-drift",
                rel_path,
                f"version drift: expected {canon['canon_version']!r}, got {ucanon.get('version')!r}",
            )
        )

    edition = ucanon.get("edition")
    if not isinstance(edition, Mapping):
        findings.append(Finding("universe_canon", "error", "uc-edition-missing", rel_path, "Missing 'edition' object"))
        edition = {}

    if edition.get("book1Title") != canon["meta"]["book_1_title"]:
        findings.append(
            Finding("universe_canon", "error", "uc-book-title-drift", rel_path, f"edition.book1Title drift: got {edition.get('book1Title')!r}")
        )
    if edition.get("seriesTitle") != canon["meta"]["series_title"]:
        findings.append(
            Finding("universe_canon", "error", "uc-series-title-drift", rel_path, f"edition.seriesTitle drift: got {edition.get('seriesTitle')!r}")
        )
    if edition.get("author") != canon["meta"]["author"]:
        findings.append(
            Finding("universe_canon", "error", "uc-author-drift", rel_path, f"edition.author drift: got {edition.get('author')!r}")
        )

    structure_str = str(edition.get("structure", ""))
    if not ruleset.chapter_required_re.search(structure_str):
        findings.append(
            Finding("universe_canon", "error", "uc-structure-drift", rel_path, f"edition.structure missing canonical '15 chapters + epilogue' (got {structure_str!r})")
        )

    if str(edition.get("releaseWindow", "")) != canon["release"]["window"]:
        findings.append(
            Finding(
                "universe_canon",
                "error",
                "uc-release-window-drift",
                rel_path,
                f"edition.releaseWindow drift: expected {canon['release']['window']!r}, got {edition.get('releaseWindow')!r}",
            )
        )

    launch_price = str(edition.get("launchPrice", ""))
    regular_price = str(edition.get("regularPrice", ""))
    if canon["pricing"]["launch_week_display"] not in launch_price:
        findings.append(
            Finding(
                "universe_canon",
                "error",
                "uc-launch-price-drift",
                rel_path,
                f"edition.launchPrice must include {canon['pricing']['launch_week_display']!r} (got {launch_price!r})",
            )
        )
    if canon["pricing"]["regular_display"] not in regular_price:
        findings.append(
            Finding(
                "universe_canon",
                "error",
                "uc-regular-price-drift",
                rel_path,
                f"edition.regularPrice must include {canon['pricing']['regular_display']!r} (got {regular_price!r})",
            )
        )

    # Frequencies parity (432 Hz Link vs 528 Hz Serpent's Coil)
    freqs = ucanon.get("frequencies")
    if not isinstance(freqs, Mapping):
        findings.append(Finding("universe_canon", "error", "uc-frequencies-missing", rel_path, "Missing 'frequencies' object"))
        freqs = {}
    ctrl = freqs.get("control") if isinstance(freqs.get("control"), Mapping) else {}
    awak = freqs.get("awakening") if isinstance(freqs.get("awakening"), Mapping) else {}
    if ctrl.get("hz") != canon["world"]["frequencies"]["control"]["hz"]:
        findings.append(
            Finding("universe_canon", "error", "uc-freq-432-drift", rel_path, f"frequencies.control.hz must be 432 (got {ctrl.get('hz')!r})")
        )
    if awak.get("hz") != canon["world"]["frequencies"]["awakening"]["hz"]:
        findings.append(
            Finding("universe_canon", "error", "uc-freq-528-drift", rel_path, f"frequencies.awakening.hz must be 528 (got {awak.get('hz')!r})")
        )

    # Palettes hex parity
    uc_palettes = {
        p.get("id"): {str(h).upper() for h in (p.get("hex") or [])}
        for p in (ucanon.get("palettes") or [])
        if isinstance(p, Mapping) and isinstance(p.get("id"), str)
    }
    palette_id_map = {
        "cascade": "cascade",
        "neo_citania": "neo-citania",
        "copper_gold": "copper-gold",
        "atmosphere": "atmosphere",
    }
    for canon_k, uc_id in palette_id_map.items():
        if uc_id not in uc_palettes:
            findings.append(Finding("universe_canon", "error", "uc-palette-missing", rel_path, f"Missing palette id {uc_id!r}"))
            continue
        allowed = {h.upper() for h in canon["world"]["palettes"][canon_k]}
        extra = sorted(uc_palettes[uc_id] - allowed)
        if extra:
            findings.append(
                Finding("universe_canon", "error", "uc-palette-hex-drift", rel_path, f"Palette {uc_id!r} contains non-canon hex(es): {', '.join(extra)}")
            )

    # Kora partner invariant & Made with AI disclosure
    uc_blob = json_text_blob(ucanon)
    if not ruleset.kora_partner_affirmed(uc_blob):
        findings.append(
            Finding("universe_canon", "error", "uc-kora-partner-missing", rel_path, "universe-canon.json must explicitly identify Kora Vega as Mileo's partner")
        )
    if canon["disclosures"]["ai_visual_label"] not in raw_text:
        findings.append(
            Finding("universe_canon", "error", "uc-made-with-ai-missing", rel_path, "universe-canon.json missing honest 'Made with AI' disclosure")
        )
    if canon["world"]["city"]["canonical"] not in raw_text:
        findings.append(
            Finding("universe_canon", "error", "uc-city-missing", rel_path, "universe-canon.json missing canonical city 'Neo-Citania'")
        )

    # Cross-file referential integrity against WORLD_TOKENS.json
    wt_known_ids: set[str] = set()
    if isinstance(world_tokens, Mapping):
        for bucket in ("characters", "locations", "props"):
            section = world_tokens.get(bucket)
            if isinstance(section, Mapping):
                wt_known_ids.update(section.keys())

    # Canon IDs that live in WORLD_TOKENS vs universe-level lore-only IDs
    wt_linked_count = 0
    entries = ucanon.get("entries")
    if isinstance(entries, list):
        for entry in entries:
            if not isinstance(entry, Mapping):
                continue
            cid = entry.get("canonId")
            if isinstance(cid, str) and cid in wt_known_ids:
                wt_linked_count += 1
        if wt_known_ids and wt_linked_count < 6:
            findings.append(
                Finding(
                    "universe_canon",
                    "error",
                    "uc-world-tokens-crossref-low",
                    rel_path,
                    f"Too few WORLD_TOKENS.json canonId cross-references in universe-canon.json ({wt_linked_count} < 6)",
                )
            )
    else:
        findings.append(Finding("universe_canon", "error", "uc-entries-missing", rel_path, "universe-canon.json missing 'entries' array"))

    # Map node verification for Kora Vega partner label
    map_obj = ucanon.get("map")
    if isinstance(map_obj, Mapping):
        nodes = {n.get("id"): n for n in (map_obj.get("nodes") or []) if isinstance(n, Mapping)}
        kora_node = nodes.get("kora-vega")
        if not kora_node or "partner" not in str(kora_node.get("sublabel", "")).lower():
            findings.append(
                Finding("universe_canon", "error", "uc-map-kora-partner-missing", rel_path, "map.nodes['kora-vega'].sublabel must identify Kora as Mileo's Partner")
            )

    # Full forbidden drift, spoiler, store, exact-date, pricing, chapter & brand-boundary scan
    scan_rules = [
        ruleset.city_drift_rule,
        *ruleset.kora_rules,
        ruleset.chapter_drift_rule,
        ruleset.pricing_drift_rule,
        ruleset.ai_voice_rule,
        ruleset.expansion_boast_rule,
        *ruleset.lore_drift_rules,
        *ruleset.exact_date_rules,
        *ruleset.store_rules,
        *ruleset.claim_rules,
        *ruleset.universe_spoiler_rules,
        *ruleset.literary_brand_rules,
    ]
    findings.extend(
        _scan_variants(
            [raw_text, uc_blob, html.unescape(uc_blob)], scan_rules, target="universe_canon", rel_path=rel_path
        )
    )

    metrics = {
        "version": ucanon.get("version"),
        "entries_count": len(entries) if isinstance(entries, list) else 0,
        "world_tokens_crossrefs": wt_linked_count,
    }
    return _finalize_target(
        "universe_canon",
        "Universe Canon JSON Parity",
        t0,
        findings,
        metrics,
        f"v{ucanon.get('version')}, {metrics['entries_count']} entries, {wt_linked_count} WORLD_TOKENS cross-refs verified",
    )


# ---------------------------------------------------------------------------
# Target 4: goalworld_site/tools/banned_strings.json Parity + Probe Tests
# ---------------------------------------------------------------------------


def validate_banned_strings(
    banned_data: Any,
    rel_path: str,
    ruleset: CompiledCanonRuleset,
) -> TargetResult:
    t0 = time.monotonic()
    findings: list[Finding] = []
    canon = ruleset.canon

    if not isinstance(banned_data, Mapping) or not isinstance(banned_data.get("rules"), list) or not banned_data["rules"]:
        findings.append(
            Finding("banned_strings", "error", "bs-schema-invalid", rel_path, "banned_strings.json must contain a non-empty 'rules' list")
        )
        return _finalize_target("banned_strings", "Banned Strings Guard Parity", t0, findings, {}, "invalid rules schema")

    compiled_by_id: dict[str, tuple[str, re.Pattern[str], re.Pattern[str] | None]] = {}
    for idx, rule in enumerate(banned_data["rules"]):
        if not isinstance(rule, Mapping):
            findings.append(Finding("banned_strings", "error", "bs-rule-not-object", rel_path, f"Rule at index {idx} is not an object"))
            continue
        rid = rule.get("id")
        sev = rule.get("severity")
        pat = rule.get("pattern")
        if not isinstance(rid, str) or not rid.strip():
            findings.append(Finding("banned_strings", "error", "bs-rule-id-missing", rel_path, f"Rule at index {idx} missing 'id'"))
            continue
        if sev not in ("block", "warn"):
            findings.append(Finding("banned_strings", "error", "bs-rule-severity-invalid", rel_path, f"Rule {rid!r} has invalid severity {sev!r}"))
            continue
        if not isinstance(pat, str) or not pat:
            findings.append(Finding("banned_strings", "error", "bs-rule-pattern-missing", rel_path, f"Rule {rid!r} missing 'pattern'"))
            continue
        try:
            rx = re.compile(pat, re.IGNORECASE)
        except re.error as exc:
            findings.append(Finding("banned_strings", "error", "bs-rule-regex-invalid", rel_path, f"Rule {rid!r} invalid regex: {exc}"))
            continue
        allow_rx: re.Pattern[str] | None = None
        if rule.get("allow_if_preceded_by"):
            try:
                allow_rx = re.compile(str(rule["allow_if_preceded_by"]), re.IGNORECASE)
            except re.error as exc:
                findings.append(
                    Finding("banned_strings", "error", "bs-rule-allow-regex-invalid", rel_path, f"Rule {rid!r} invalid allow_if_preceded_by: {exc}")
                )
                continue
        compiled_by_id[rid] = (sev, rx, allow_rx)

    # Required blocking rules parity against canon_facts.json
    required_ids = canon.get("downstream_targets", {}).get("required_banned_rule_ids", [])
    for req_id in required_ids:
        if req_id not in compiled_by_id:
            findings.append(
                Finding("banned_strings", "error", "bs-required-rule-missing", rel_path, f"Missing required canonical guard rule {req_id!r}")
            )
        elif compiled_by_id[req_id][0] != "block":
            findings.append(
                Finding(
                    "banned_strings",
                    "error",
                    "bs-required-rule-downgraded",
                    rel_path,
                    f"Required canonical guard rule {req_id!r} must have severity='block' (got {compiled_by_id[req_id][0]!r})",
                )
            )

    # Functional smoke probes: ensure the regexes actually catch canonical drifts!
    probes: list[tuple[str, str, bool]] = [
        ("canon-neo-veridia", "Set in Neo-Veridia", True),
        ("canon-kora-sister", "Kora Vega is Mileo's sister", True),
        ("canon-void-voice", "The Voice of the Void speaks", True),
        ("policy-ai-voices", "Narrated with AI voices", True),
        ("trust-17k-74k", "Expanded from 17k to 74k words", True),
        ("legal-invest", "Great investment opportunity", True),
        ("legal-invest", "Collectible edition, never as an investment.", False),
    ]
    probes_passed = 0
    for rule_id, sample_text, should_block in probes:
        entry = compiled_by_id.get(rule_id)
        if entry is None:
            continue
        _, rx, allow_rx = entry
        matched = False
        for m in rx.finditer(sample_text):
            if allow_rx and allow_rx.search(sample_text[max(0, m.start() - 80) : m.start()]):
                continue
            matched = True
            break
        if matched != should_block:
            findings.append(
                Finding(
                    "banned_strings",
                    "error",
                    "bs-probe-failed",
                    rel_path,
                    f"Functional probe failed for rule {rule_id!r} on {sample_text!r}: expected match={should_block}, got {matched}",
                )
            )
        else:
            probes_passed += 1

    metrics = {
        "rules_total": len(compiled_by_id),
        "required_block_rules": len(required_ids),
        "functional_probes_passed": probes_passed,
    }
    return _finalize_target(
        "banned_strings",
        "Banned Strings Guard Parity",
        t0,
        findings,
        metrics,
        f"{len(compiled_by_id)} rules valid, {probes_passed}/{len(probes)} functional probes passed",
    )


# ---------------------------------------------------------------------------
# Target 5: goalworld_site/dist/ Literary Surfaces & Brand Boundary Gate
# ---------------------------------------------------------------------------

DEFAULT_ES_BOOK_SURFACES: tuple[str, ...] = ("es/book.html", "es/book/index.html")
DEFAULT_ES_UNIVERSE_SURFACES: tuple[str, ...] = ("es/universe.html", "es/universe/index.html")
DEFAULT_ES_LITERARY_SURFACES: tuple[str, ...] = (
    *DEFAULT_ES_BOOK_SURFACES,
    *DEFAULT_ES_UNIVERSE_SURFACES,
)

ES_CHAPTER_REQUIRED_RE = re.compile(
    r"\b15\s+cap[ií]tulos\s*\+\s*ep[ií]logo\b|\bquince\s+cap[ií]tulos\s+y\s+un\s+ep[ií]logo\b",
    re.IGNORECASE,
)
ES_KORA_REQUIRED_RE = re.compile(
    r"Kora\s+Vega[^.!?\n]{0,160}\bpareja\b|\bpareja\b[^.!?\n]{0,160}Kora\s+Vega",
    re.IGNORECASE,
)
ES_KORA_NEGATION_GUARD_RE = re.compile(r"\b(?:no|nunca|ya\s+no|antigua|ex)\b", re.IGNORECASE)

ES_KORA_DRIFT_RULE = CompiledRule(
    id="canon-kora-hermana-drift",
    pattern=(
        r"\bKora(?:\s+Vega)?\b[^.!?\n]{0,120}(?:[.!?]+\s*[^.!?\n]{0,120})?\b(?:hermanas?|hermanos?|hermanastr[oa]s?)\b"
        r"|\b(?:hermanas?|hermanos?|hermanastr[oa]s?)\b[^.!?\n]{0,120}(?:[.!?]+\s*[^.!?\n]{0,120})?\bKora\b"
        r"|\b(?:hermana|hermano|hermanastr[oa])(?:\s+(?:menor|mayor|peque[ñn]a|peque[ñn]o|gemela|gemelo))?\s+de\s+Mileo(?:\s+Chen)?\b"
    ),
    reason="Canon v7.1 violation: Kora Vega is Mileo Chen's pareja (partner), never hermana/hermano/hermanastra",
    regex=re.compile(
        r"\bKora(?:\s+Vega)?\b[^.!?\n]{0,120}(?:[.!?]+\s*[^.!?\n]{0,120})?\b(?:hermanas?|hermanos?|hermanastr[oa]s?)\b"
        r"|\b(?:hermanas?|hermanos?|hermanastr[oa]s?)\b[^.!?\n]{0,120}(?:[.!?]+\s*[^.!?\n]{0,120})?\bKora\b"
        r"|\b(?:hermana|hermano|hermanastr[oa])(?:\s+(?:menor|mayor|peque[ñn]a|peque[ñn]o|gemela|gemelo))?\s+de\s+Mileo(?:\s+Chen)?\b",
        re.IGNORECASE,
    ),
)
ES_KORA_NEGATION_RULE = CompiledRule(
    id="canon-kora-negated-pareja",
    pattern=(
        r"\bKora(?:\s+Vega)?\b,?\s+(?:no\s+(?:es|era|fue|sigue\s+siendo)|ya\s+no\s+(?:es|era)|nunca\s+(?:fue|ha\s+sido)|dej[oó]\s+de\s+ser)"
        r"\s+(?:(?:realmente|la|una|su)\s+){0,3}parejas?\b"
        r"|\bKora(?:\s+Vega)?\b[^.!?\n]{0,60}\b(?:ex-?\s?pareja|antigua\s+pareja)\b"
    ),
    reason="Canon v7.1 violation: Kora Vega IS Mileo Chen's pareja (negated/former-partner drift)",
    regex=re.compile(
        r"\bKora(?:\s+Vega)?\b,?\s+(?:no\s+(?:es|era|fue|sigue\s+siendo)|ya\s+no\s+(?:es|era)|nunca\s+(?:fue|ha\s+sido)|dej[oó]\s+de\s+ser)"
        r"\s+(?:(?:realmente|la|una|su)\s+){0,3}parejas?\b"
        r"|\bKora(?:\s+Vega)?\b[^.!?\n]{0,60}\b(?:ex-?\s?pareja|antigua\s+pareja)\b",
        re.IGNORECASE,
    ),
)
ES_CHAPTER_DRIFT_RULE = CompiledRule(
    id="canon-es-chapter-count-drift",
    pattern=(
        r"\b(?:dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce|trece|catorce|"
        r"diecis[eé]is|diecisiete|dieciocho|diecinueve|veinte)[ \t]+cap[ií]tulos\b"
    ),
    reason="Canon v7.1 violation: Spanish chapter count drift (must be 15 capítulos + epílogo)",
    regex=re.compile(
        r"\b(?:dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce|trece|catorce|"
        r"diecis[eé]is|diecisiete|dieciocho|diecinueve|veinte)[ \t]+cap[ií]tulos\b",
        re.IGNORECASE,
    ),
)
ES_AI_VOICE_RULE = CompiledRule(
    id="policy-es-ai-voices",
    pattern=r"\bvoces?\s+(?:de\s+|con\s+)?IA\b|\bvoz\s+sint[eé]tica\b|\bnarraci[oó]n\s+sint[eé]tica\b|\bvoces?\s+sint[eé]ticas?\b|\btexto\s+a\s+voz\b",
    reason="Policy violation: Spanish AI/synthetic voice claim is forbidden unless explicitly negated",
    regex=re.compile(
        r"\bvoces?\s+(?:de\s+|con\s+)?IA\b|\bvoz\s+sint[eé]tica\b|\bnarraci[oó]n\s+sint[eé]tica\b|\bvoces?\s+sint[eé]ticas?\b|\btexto\s+a\s+voz\b",
        re.IGNORECASE,
    ),
    allow_regex=re.compile(r"\b(?:sin|no|nunca|cero)\s+(?:ninguna\s+|usar\s+|incluir\s+)?$", re.IGNORECASE),
)
ES_BRAND_EXTRA_RULES: tuple[CompiledRule, ...] = (
    CompiledRule(
        id="brand-es-criptoactivo",
        pattern=r"\bcriptoactivos?\b|\bcriptodivisas?\b|\bmonederos?\s+(?:cripto|digital(?:es)?)\b|\bbilleteras?\s+(?:digital(?:es)?|cripto|web\s*3|solana)\b|\bcadena\s+de\s+bloques\b",
        reason="Spanish crypto/wallet/blockchain term leak on literary surface",
        regex=re.compile(
            r"\bcriptoactivos?\b|\bcriptodivisas?\b|\bmonederos?\s+(?:cripto|digital(?:es)?)\b|\bbilleteras?\s+(?:digital(?:es)?|cripto|web\s*3|solana)\b|\bcadena\s+de\s+bloques\b",
            re.IGNORECASE,
        ),
    ),
)
ES_STORE_EXTRA_RULES: tuple[CompiledRule, ...] = (
    CompiledRule(
        id="store-es-retailers",
        pattern=r"\b(?:Google\s+Play\s+(?:Books|Libros)|Casa\s+del\s+Libro|Buscalibre|Mercado\s*Libre)\b",
        reason="Unverified Spanish-market retailer/store name forbidden in Canon v7.1 public copy",
        regex=re.compile(
            r"\b(?:Google\s+Play\s+(?:Books|Libros)|Casa\s+del\s+Libro|Buscalibre|Mercado\s*Libre)\b",
            re.IGNORECASE,
        ),
    ),
)
ES_RELEASE_EXTRA_RULES: tuple[CompiledRule, ...] = (
    CompiledRule(
        id="release-es-stale-year",
        pattern=(
            r"\b(?:lanzamiento|estreno|publicaci[oó]n|edici[oó]n|libro\s*1)[^.!?\n]{0,45}\b202[56]\b"
            r"|\b202[56]\b[^.!?\n]{0,35}\b(?:lanzamiento|estreno|publicaci[oó]n|edici[oó]n)\b"
        ),
        reason="Canon v7.1 release window is '2027' only; stale Spanish 2025/2026 launch claims are forbidden",
        regex=re.compile(
            r"\b(?:lanzamiento|estreno|publicaci[oó]n|edici[oó]n|libro\s*1)[^.!?\n]{0,45}\b202[56]\b"
            r"|\b202[56]\b[^.!?\n]{0,35}\b(?:lanzamiento|estreno|publicaci[oó]n|edici[oó]n)\b",
            re.IGNORECASE,
        ),
    ),
    CompiledRule(
        id="release-es-quarter-semester-2027",
        pattern=(
            r"\b(?:primer|segundo|tercer|cuarto|1\.?er|2\.?[º°o]|3\.?er|4\.?[º°o])\s+(?:trimestre|semestre)\s+(?:de\s+|del\s+)?2027\b"
            r"|\bS[12]\s+(?:de\s+|del\s+)?2027\b"
        ),
        reason="Canon v7.1 release window is '2027' only; Spanish quarter/semester launch commitments are forbidden",
        regex=re.compile(
            r"\b(?:primer|segundo|tercer|cuarto|1\.?er|2\.?[º°o]|3\.?er|4\.?[º°o])\s+(?:trimestre|semestre)\s+(?:de\s+|del\s+)?2027\b"
            r"|\bS[12]\s+(?:de\s+|del\s+)?2027\b",
            re.IGNORECASE,
        ),
    ),
)
ES_LORE_EXTRA_RULES: tuple[CompiledRule, ...] = (
    CompiledRule(
        id="canon-es-void-voice",
        pattern=r"\bVoz\s+del\s+Vac[ií]o\b",
        reason="Non-canon Spanish phrase 'Voz del Vacío' is not in Canon v7.1",
        regex=re.compile(r"\bVoz\s+del\s+Vac[ií]o\b", re.IGNORECASE),
    ),
)
ES_SPOILER_EXTRA_RULES: tuple[CompiledRule, ...] = (
    CompiledRule(
        id="spoiler-es-reconfigured-renaissance",
        pattern=r"Protocolo\s+Renacimiento\s+Reconfigurado",
        reason="Book 1 ending spoiler leak in Spanish on spoiler-free Universe surface",
        regex=re.compile(r"Protocolo\s+Renacimiento\s+Reconfigurado", re.IGNORECASE),
    ),
    CompiledRule(
        id="spoiler-es-first-invitation",
        pattern=r"\bPrimera\s+Invitaci[oó]n\b",
        reason="Book 1 epilogue spoiler leak in Spanish on spoiler-free Universe surface",
        regex=re.compile(r"\bPrimera\s+Invitaci[oó]n\b", re.IGNORECASE),
    ),
)


def _scan_literary_html_surface(
    *,
    raw_html: str,
    rel_path: str,
    surface_kind: str,  # "book" | "es_book" | "universe" | "es_universe" | "extra"
    ruleset: CompiledCanonRuleset,
    ucanon_expected: Mapping[str, Any] | None,
) -> tuple[list[Finding], dict[str, Any]]:
    findings: list[Finding] = []
    canon = ruleset.canon
    inspector = inspect_html(raw_html)
    vis = inspector.visible_text
    glued = inspector.glued_text
    comments = inspector.comment_text
    jsonld_decoded = inspector.jsonld_decoded_text
    # Raw markup INCLUDING comments (they ship in public page source), plus entity- and percent-decoded
    # renderings so href/attr obfuscation (play&#46;goalworld&#46;fun, %2E) cannot leak past the gate.
    raw_variants = _decoded_markup_variants(raw_html)
    # Combine visible text + JSON-LD payloads for canonical text checks
    jsonld_joined = " ".join(inspector.jsonld_blocks)
    combined_text = f"{vis} {jsonld_joined}".strip()
    seen: set[tuple[str, str]] = set()

    # 1. Mechanical brand-boundary separation: ZERO GoalChain/Solana/crypto/wallet terms
    # Visible text, rendering-accurate glued text (inline-tag/comment splits, noscript/template,
    # placeholder/value attrs), HTML comments, decoded JSON-LD, and raw/decoded markup are all scanned.
    findings.extend(
        _scan_variants(
            [vis, glued, comments, jsonld_decoded, *raw_variants],
            [*ruleset.literary_brand_rules, *ES_BRAND_EXTRA_RULES],
            target="dist_literary_surfaces",
            rel_path=rel_path,
            seen=seen,
        )
    )

    # 2. Forbidden canon drifts, store names, exact launch dates, chapter/price drifts
    drift_rules: list[CompiledRule] = [
        ruleset.city_drift_rule,
        *ruleset.kora_rules,
        ES_KORA_DRIFT_RULE,
        ES_KORA_NEGATION_RULE,
        ruleset.chapter_drift_rule,
        ES_CHAPTER_DRIFT_RULE,
        ruleset.pricing_drift_rule,
        ruleset.ai_voice_rule,
        ES_AI_VOICE_RULE,
        ruleset.expansion_boast_rule,
        *ruleset.lore_drift_rules,
        *ES_LORE_EXTRA_RULES,
        *ruleset.exact_date_rules,
        *ES_RELEASE_EXTRA_RULES,
        *ruleset.store_rules,
        *ES_STORE_EXTRA_RULES,
        *ruleset.claim_rules,
    ]
    if surface_kind in ("universe", "es_universe"):
        drift_rules.extend(ruleset.universe_spoiler_rules)
        drift_rules.extend(ES_SPOILER_EXTRA_RULES)

    findings.extend(
        _scan_variants(
            [combined_text, glued, comments, jsonld_decoded],
            drift_rules,
            target="dist_literary_surfaces",
            rel_path=rel_path,
            seen=seen,
        )
    )
    raw_variants_for_city = [
        LEGACY_HERO_ASSET_RE.sub("/assets/img/hero-neo-citania.webp", v) for v in raw_variants
    ]
    findings.extend(
        _scan_variants(
            raw_variants_for_city,
            [ruleset.city_drift_rule],
            target="dist_literary_surfaces",
            rel_path=rel_path,
            seen=seen,
        )
    )
    findings.extend(
        _scan_variants(
            raw_variants,
            [*ruleset.kora_rules, ES_KORA_DRIFT_RULE, ES_KORA_NEGATION_RULE, *ruleset.store_rules, *ES_STORE_EXTRA_RULES],
            target="dist_literary_surfaces",
            rel_path=rel_path,
            seen=seen,
        )
    )

    # 3. Positive Canon v7.1 parity checks on primary literary surfaces (book, es_book, universe & es_universe)
    # Normalize visible text so NFD accents, NBSP, Unicode dashes, and zero-width chars cannot misfire or bypass guards.
    norm_vis = normalize_for_scan(vis)
    info: dict[str, Any] = {
        "has_launch_price": canon["pricing"]["launch_week_display"] in norm_vis,
        "has_regular_price": canon["pricing"]["regular_display"] in norm_vis,
        "kit_form_verified": False,
    }
    if surface_kind in ("book", "es_book", "universe", "es_universe"):
        if surface_kind in ("es_book", "es_universe"):
            if inspector.html_lang != "es":
                lang_code = "es-book-html-lang-missing" if surface_kind == "es_book" else "es-universe-html-lang-missing"
                findings.append(
                    Finding(
                        "dist_literary_surfaces",
                        "error",
                        lang_code,
                        rel_path,
                        f'Spanish literary surface must declare <html lang="es"> (got {inspector.html_lang!r})',
                    )
                )
            if not ES_CHAPTER_REQUIRED_RE.search(norm_vis):
                findings.append(
                    Finding("dist_literary_surfaces", "error", "canon-missing-chapter-structure", rel_path, "Missing canonical Spanish '15 capítulos + epílogo' structure")
                )
            if not _affirmative_search(ES_KORA_REQUIRED_RE, norm_vis, ES_KORA_NEGATION_GUARD_RE):
                findings.append(
                    Finding("dist_literary_surfaces", "error", "canon-missing-kora-partner", rel_path, "Missing canonical Spanish relationship: Kora Vega as Mileo's pareja")
                )
            if not info["has_launch_price"] or not info["has_regular_price"]:
                surface_label = "Spanish book" if surface_kind == "es_book" else "Spanish universe"
                findings.append(
                    Finding(
                        "dist_literary_surfaces",
                        "error",
                        "canon-pricing-missing",
                        rel_path,
                        f"{surface_label} surface missing canonical pricing ({canon['pricing']['launch_week_display']} / {canon['pricing']['regular_display']})",
                    )
                )
        else:
            if not ruleset.chapter_required_re.search(norm_vis):
                findings.append(
                    Finding("dist_literary_surfaces", "error", "canon-missing-chapter-structure", rel_path, "Missing canonical '15 chapters + epilogue' structure")
                )
            if not ruleset.kora_partner_affirmed(norm_vis):
                findings.append(
                    Finding("dist_literary_surfaces", "error", "canon-missing-kora-partner", rel_path, "Missing canonical relationship: Kora Vega as Mileo's partner")
                )
        if canon["world"]["city"]["canonical"] not in norm_vis:
            findings.append(
                Finding("dist_literary_surfaces", "error", "canon-missing-city", rel_path, "Missing canonical setting 'Neo-Citania'")
            )
        if f"{canon['world']['frequencies']['control']['hz']} Hz" not in norm_vis:
            findings.append(
                Finding("dist_literary_surfaces", "error", "canon-missing-432hz", rel_path, "Missing canonical 432 Hz Link frequency")
            )
        if f"{canon['world']['frequencies']['awakening']['hz']} Hz" not in norm_vis:
            findings.append(
                Finding("dist_literary_surfaces", "error", "canon-missing-528hz", rel_path, "Missing canonical 528 Hz Serpent's Coil frequency")
            )
        if canon["release"]["window"] not in norm_vis:
            findings.append(
                Finding("dist_literary_surfaces", "error", "canon-missing-release-window", rel_path, "Missing canonical '2027' release window")
            )
        if canon["disclosures"]["ai_visual_label"] not in norm_vis:
            findings.append(
                Finding("dist_literary_surfaces", "error", "canon-missing-made-with-ai", rel_path, "Missing honest 'Made with AI' disclosure")
            )

    # 4. Book surface specific: Kit waitlist form 10366763 verification
    if surface_kind in ("book", "es_book"):
        expected_id = canon["waitlist"]["form_id"]
        expected_endpoint = canon["waitlist"]["endpoint"]
        expected_method = canon["waitlist"]["method"].lower()
        kit_ok = False
        matched_form: dict[str, str] | None = None
        for form in inspector.forms:
            action = form.get("action", "").strip()
            endpoint_attr = form.get("data-kit-endpoint", "").strip()
            sv_form = form.get("data-sv-form", "").strip()
            method = form.get("method", "").strip().lower()
            if action == expected_endpoint and sv_form == expected_id and method == expected_method:
                if not endpoint_attr or endpoint_attr == expected_endpoint:
                    kit_ok = True
                    matched_form = form
                    break
        info["kit_form_verified"] = kit_ok
        if not kit_ok:
            findings.append(
                Finding(
                    "dist_literary_surfaces",
                    "error",
                    "waitlist-kit-form-10366763-drift",
                    rel_path,
                    f"Missing or mismatched Kit waitlist form (expected action={expected_endpoint!r}, data-sv-form={expected_id!r}, method={expected_method!r})",
                )
            )
        elif surface_kind == "es_book" and matched_form is not None:
            waitlist_lang = matched_form.get("data-waitlist-lang", "").strip().lower()
            if waitlist_lang != "es":
                findings.append(
                    Finding(
                        "dist_literary_surfaces",
                        "error",
                        "waitlist-es-lang-drift",
                        rel_path,
                        f'Spanish book Kit form must declare data-waitlist-lang="es" (got {waitlist_lang!r})',
                    )
                )

    # 5. Universe surface specific: pricing + bootstrap parity with src/data/universe-canon.json
    if surface_kind == "universe":
        if not info["has_launch_price"] or not info["has_regular_price"]:
            findings.append(
                Finding(
                    "dist_literary_surfaces",
                    "error",
                    "canon-pricing-missing",
                    rel_path,
                    f"Universe surface missing canonical pricing ({canon['pricing']['launch_week_display']} / {canon['pricing']['regular_display']})",
                )
            )
        if ucanon_expected is not None:
            if inspector.universe_bootstrap_raw is None:
                findings.append(
                    Finding(
                        "dist_literary_surfaces",
                        "error",
                        "dist-universe-bootstrap-missing",
                        rel_path,
                        "Built universe.html missing #universe-canon-bootstrap JSON payload",
                    )
                )
            else:
                try:
                    boot_parsed = json.loads(inspector.universe_bootstrap_raw)
                except json.JSONDecodeError as exc:
                    findings.append(
                        Finding(
                            "dist_literary_surfaces",
                            "error",
                            "dist-universe-bootstrap-invalid-json",
                            rel_path,
                            f"Built universe.html #universe-canon-bootstrap invalid JSON: {exc}",
                        )
                    )
                else:
                    if boot_parsed != ucanon_expected:
                        findings.append(
                            Finding(
                                "dist_literary_surfaces",
                                "error",
                                "dist-universe-bootstrap-drift",
                                rel_path,
                                "Built universe.html #universe-canon-bootstrap drifted from src/data/universe-canon.json (rebuild required)",
                            )
                        )

    return findings, info


def _scan_press_zip_if_present(
    dist_dir: str,
    repo_root: str,
    ruleset: CompiledCanonRuleset,
) -> tuple[list[Finding], ArtifactDigest | None]:
    zip_path = os.path.join(dist_dir, "assets", "img", "press", "press-kit.zip")
    if not os.path.isfile(zip_path):
        return [], None
    rel_zip = _rel_display(zip_path, repo_root)
    raw_bytes = _require_file_bytes(zip_path, "press-kit.zip")
    digest = ArtifactDigest(role="press_kit_zip", path=rel_zip, sha256=_sha256_bytes(raw_bytes), size_bytes=len(raw_bytes))
    findings: list[Finding] = []
    scan_rules = [
        ruleset.city_drift_rule,
        *ruleset.kora_rules,
        *ruleset.store_rules,
        *ruleset.claim_rules,
        *ruleset.literary_brand_rules,
    ]
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                _, ext = os.path.splitext(info.filename.lower())
                if ext not in ZIP_TEXT_EXTENSIONS:
                    continue
                if info.file_size > MAX_ZIP_TEXT_BYTES:
                    continue
                with zf.open(info, "r") as zfh:
                    data = zfh.read(MAX_ZIP_TEXT_BYTES + 1)
                if len(data) > MAX_ZIP_TEXT_BYTES:
                    findings.append(
                        Finding(
                            "dist_literary_surfaces",
                            "error",
                            "press-zip-entry-oversize",
                            f"{rel_zip}!{info.filename}",
                            f"Press-kit text member exceeds {MAX_ZIP_TEXT_BYTES} byte safety limit",
                        )
                    )
                    continue
                text = data.decode("utf-8", errors="replace")
                findings.extend(
                    _scan_rules(text, scan_rules, target="dist_literary_surfaces", rel_path=f"{rel_zip}!{info.filename}")
                )
    except (zipfile.BadZipFile, OSError) as exc:
        findings.append(
            Finding("dist_literary_surfaces", "error", "press-zip-corrupt", rel_zip, f"Unable to inspect press-kit.zip: {exc}")
        )
        digest.status = "failed"
    else:
        if findings:
            digest.status = "failed"
    return findings, digest


def validate_dist_literary_surfaces(
    dist_dir: str,
    repo_root: str,
    extra_literary_paths: Sequence[str],
    ucanon_expected: Mapping[str, Any] | None,
    ruleset: CompiledCanonRuleset,
) -> tuple[TargetResult, list[ArtifactDigest]]:
    t0 = time.monotonic()
    findings: list[Finding] = []
    digests: list[ArtifactDigest] = []

    if not os.path.exists(dist_dir) or not os.path.isdir(dist_dir):
        raise InputError(f"required built site dist directory not found: {dist_dir} (run: node goalworld_site/build.mjs)")

    canon = ruleset.canon
    required_pages = canon["brand_boundaries"]["literary"]["live_dist_required_surfaces"]
    optional_pages = list(canon["brand_boundaries"]["literary"].get("live_dist_optional_surfaces", []))
    for es_rel in DEFAULT_ES_LITERARY_SURFACES:
        if es_rel not in required_pages and es_rel not in optional_pages:
            optional_pages.append(es_rel)

    canonical_bytes: dict[str, bytes] = {}
    scanned_count = 0
    es_book_scanned = False
    es_universe_scanned = False
    kit_verified = False
    has_launch_price = False
    has_regular_price = False

    # Required built literary pages (book.html, universe.html)
    for rel_in_dist in required_pages:
        full_path = os.path.join(dist_dir, rel_in_dist)
        if os.path.exists(full_path) and not _is_within(full_path, dist_dir):
            raise InputError(f"built literary surface {rel_in_dist} resolves outside dist (symlink escape): {full_path}")
        raw_bytes = _require_file_bytes(full_path, f"built literary surface {rel_in_dist}")
        canonical_bytes[rel_in_dist] = raw_bytes
        rel_display = _rel_display(full_path, repo_root)
        raw_html = raw_bytes.decode("utf-8", errors="replace")
        kind = "book" if rel_in_dist == "book.html" else "universe" if rel_in_dist == "universe.html" else "extra"
        page_findings, info = _scan_literary_html_surface(
            raw_html=raw_html,
            rel_path=rel_display,
            surface_kind=kind,
            ruleset=ruleset,
            ucanon_expected=ucanon_expected if kind == "universe" else None,
        )
        findings.extend(page_findings)
        scanned_count += 1
        if kind == "book" and info["kit_form_verified"]:
            kit_verified = True
        has_launch_price = has_launch_price or bool(info["has_launch_price"])
        has_regular_price = has_regular_price or bool(info["has_regular_price"])
        digests.append(
            ArtifactDigest(
                role=f"dist_literary_{kind}",
                path=rel_display,
                sha256=_sha256_bytes(raw_bytes),
                size_bytes=len(raw_bytes),
                status="failed" if page_findings else "verified",
            )
        )

    # Optional mirrors & sibling literary surfaces if present in dist/
    for rel_in_dist in optional_pages:
        full_path = os.path.join(dist_dir, rel_in_dist)
        if not os.path.isfile(full_path):
            continue
        if not _is_within(full_path, dist_dir):
            raise InputError(f"optional literary surface {rel_in_dist} resolves outside dist (symlink escape): {full_path}")
        raw_bytes = _require_file_bytes(full_path, f"optional literary surface {rel_in_dist}")
        rel_display = _rel_display(full_path, repo_root)
        page_findings: list[Finding] = []
        is_mirror = rel_in_dist.endswith("/index.html")
        canonical_key = f"{rel_in_dist[: -len('/index.html')]}.html" if is_mirror else ""
        if is_mirror:
            if canonical_key in canonical_bytes and raw_bytes != canonical_bytes[canonical_key]:
                page_findings.append(
                    Finding(
                        "dist_literary_surfaces",
                        "error",
                        "dist-mirror-parity-drift",
                        rel_display,
                        f"Extensionless mirror {rel_in_dist} differs from canonical {canonical_key}",
                    )
                )
        else:
            canonical_bytes[rel_in_dist] = raw_bytes
        raw_html = raw_bytes.decode("utf-8", errors="replace")
        if rel_in_dist in DEFAULT_ES_BOOK_SURFACES:
            kind = "es_book"
            es_book_scanned = True
        elif rel_in_dist in DEFAULT_ES_UNIVERSE_SURFACES:
            kind = "es_universe"
            es_universe_scanned = True
        elif rel_in_dist.startswith("book"):
            kind = "book"
        elif rel_in_dist.startswith("universe"):
            kind = "universe"
        else:
            kind = "extra"
        should_scan = (
            not is_mirror
            or kind == "extra"
            or bool(page_findings)
            or canonical_key not in canonical_bytes
        )
        if should_scan:
            extra_f, _ = _scan_literary_html_surface(
                raw_html=raw_html,
                rel_path=rel_display,
                surface_kind=kind,
                ruleset=ruleset,
                ucanon_expected=ucanon_expected if kind == "universe" else None,
            )
            page_findings.extend(extra_f)
        findings.extend(page_findings)
        scanned_count += 1
        digest_role = (
            "dist_literary_mirror"
            if is_mirror
            else "dist_literary_es_book"
            if kind == "es_book"
            else "dist_literary_es_universe"
            if kind == "es_universe"
            else "dist_literary_optional"
        )
        digests.append(
            ArtifactDigest(
                role=digest_role,
                path=rel_display,
                sha256=_sha256_bytes(raw_bytes),
                size_bytes=len(raw_bytes),
                status="failed" if page_findings else "verified",
            )
        )

    # Explicit extra literary surfaces (--literary-surface e.g. press/reader/dossier)
    for extra_path in extra_literary_paths:
        raw_bytes = _require_file_bytes(extra_path, f"literary surface {extra_path}")
        rel_display = _rel_display(extra_path, repo_root)
        raw_text = raw_bytes.decode("utf-8", errors="replace")
        extra_f, _ = _scan_literary_html_surface(
            raw_html=raw_text,
            rel_path=rel_display,
            surface_kind="extra",
            ruleset=ruleset,
            ucanon_expected=None,
        )
        findings.extend(extra_f)
        scanned_count += 1
        digests.append(
            ArtifactDigest(
                role="extra_literary_surface",
                path=rel_display,
                sha256=_sha256_bytes(raw_bytes),
                size_bytes=len(raw_bytes),
                status="failed" if extra_f else "verified",
            )
        )

    # Press-kit ZIP text scan if present
    zip_findings, zip_digest = _scan_press_zip_if_present(dist_dir, repo_root, ruleset)
    findings.extend(zip_findings)
    if zip_digest is not None:
        digests.append(zip_digest)

    # Combined literary funnel pricing check
    if not (has_launch_price and has_regular_price):
        findings.append(
            Finding(
                "dist_literary_surfaces",
                "error",
                "funnel-pricing-incomplete",
                _rel_display(dist_dir, repo_root),
                f"Literary funnel missing canonical pricing pair ({canon['pricing']['launch_week_display']} / {canon['pricing']['regular_display']})",
            )
        )

    metrics = {
        "surfaces_scanned": scanned_count,
        "es_book_scanned": es_book_scanned,
        "es_universe_scanned": es_universe_scanned,
        "kit_10366763_verified": kit_verified,
        "pricing_pair_verified": has_launch_price and has_regular_price,
        "press_kit_zip_scanned": zip_digest is not None,
    }
    res = _finalize_target(
        "dist_literary_surfaces",
        "Built Literary Surfaces & Brand Boundary",
        t0,
        findings,
        metrics,
        f"{scanned_count} literary surface(s) clean, Kit 10366763={'OK' if kit_verified else 'FAIL'}, pricing=$0.99/$3.99={'OK' if (has_launch_price and has_regular_price) else 'FAIL'}",
    )
    return res, digests


# ---------------------------------------------------------------------------
# Target 6: GoalChain Play Brand-Boundary Gate
# ---------------------------------------------------------------------------


def _iter_play_files(paths: Sequence[str]) -> list[str]:
    found: list[str] = []
    for p in paths:
        if not os.path.exists(p):
            raise InputError(f"play surface path not found: {p}")
        if os.path.isfile(p):
            found.append(p)
        elif os.path.isdir(p):
            for root, dirs, files in os.walk(p):
                dirs[:] = [d for d in sorted(dirs) if d not in ("node_modules", ".git", "dist", "build")]
                for fn in sorted(files):
                    _, ext = os.path.splitext(fn.lower())
                    if ext in PLAY_SCAN_EXTENSIONS:
                        found.append(os.path.join(root, fn))
        else:
            raise InputError(f"play surface path is neither file nor directory: {p}")
    return found


def validate_play_brand_boundary(
    play_paths: Sequence[str],
    repo_root: str,
    ruleset: CompiledCanonRuleset,
) -> tuple[TargetResult, list[ArtifactDigest]]:
    t0 = time.monotonic()
    findings: list[Finding] = []
    digests: list[ArtifactDigest] = []

    files = _iter_play_files(play_paths)
    for fp in files:
        raw_bytes = _require_file_bytes(fp, f"play surface {fp}")
        rel_display = _rel_display(fp, repo_root)
        raw_text = raw_bytes.decode("utf-8", errors="replace")
        if fp.lower().endswith((".html", ".htm")):
            scan_text = inspect_html(raw_text).visible_text
        else:
            scan_text = raw_text
        file_findings = _scan_rules(
            scan_text,
            ruleset.play_brand_rules,
            target="play_brand_boundary",
            rel_path=rel_display,
        )
        findings.extend(file_findings)
        digests.append(
            ArtifactDigest(
                role="play_surface",
                path=rel_display,
                sha256=_sha256_bytes(raw_bytes),
                size_bytes=len(raw_bytes),
                status="failed" if file_findings else "verified",
            )
        )

    metrics = {
        "play_rules_compiled": len(ruleset.play_brand_rules),
        "play_files_scanned": len(files),
    }
    summary_ok = (
        f"{len(ruleset.play_brand_rules)} Play boundary rules active, {len(files)} surface file(s) scanned"
        if files
        else f"{len(ruleset.play_brand_rules)} Play boundary rules verified (policy active; pass --play-surface to scan Play files)"
    )
    res = _finalize_target("play_brand_boundary", "GoalChain Play Brand Boundary", t0, findings, metrics, summary_ok)
    return res, digests


# ---------------------------------------------------------------------------
# Manifest Emission & Report Rendering
# ---------------------------------------------------------------------------


def build_manifest(
    *,
    canon: Mapping[str, Any],
    canon_sha256: str,
    verdict: str,
    strict: bool,
    targets: Sequence[TargetResult],
    digests: Sequence[ArtifactDigest],
    findings: Sequence[Finding],
) -> dict[str, Any]:
    return {
        "manifest_version": MANIFEST_VERSION,
        "compiler": "living_canon_compiler.py",
        "compiler_version": COMPILER_VERSION,
        "canon_version": canon.get("canon_version"),
        "schema_version": canon.get("schema_version"),
        "verdict": verdict,
        "strict": strict,
        "canon_digest_sha256": canon_sha256,
        "compiled_facts": {
            "book_1_title": canon.get("meta", {}).get("book_1_title"),
            "series_title": canon.get("meta", {}).get("series_title"),
            "author": canon.get("meta", {}).get("author"),
            "structure": canon.get("structure", {}).get("canonical_label"),
            "chapters": canon.get("structure", {}).get("chapters"),
            "has_epilogue": canon.get("structure", {}).get("has_epilogue"),
            "pricing": {
                "launch_week": canon.get("pricing", {}).get("launch_week_label"),
                "regular": canon.get("pricing", {}).get("regular_label"),
            },
            "release_window": canon.get("release", {}).get("window"),
            "city": canon.get("world", {}).get("city", {}).get("canonical"),
            "frequencies_hz": {
                "control_link": canon.get("world", {}).get("frequencies", {}).get("control", {}).get("hz"),
                "awakening_coil": canon.get("world", {}).get("frequencies", {}).get("awakening", {}).get("hz"),
            },
            "kora_vega_relationship": "partner",
            "ai_visual_label": canon.get("disclosures", {}).get("ai_visual_label"),
            "waitlist_kit_form_id": canon.get("waitlist", {}).get("form_id"),
            "brand_boundaries": {
                "literary_surfaces": canon.get("brand_boundaries", {}).get("literary", {}).get("surfaces", []),
                "play_surfaces": canon.get("brand_boundaries", {}).get("goalchain_play", {}).get("surfaces", []),
            },
        },
        "artifacts": [d.to_dict() for d in digests],
        "targets": [
            {
                "id": t.id,
                "name": t.name,
                "status": t.status,
                "errors": t.errors,
                "warnings": t.warnings,
                "summary": t.summary,
            }
            for t in targets
        ],
        "findings": [f.to_dict() for f in findings],
    }


def write_manifest(path: str, manifest: Mapping[str, Any]) -> None:
    abs_path = os.path.abspath(path)
    if os.path.isdir(abs_path):
        raise InputError(f"--emit-manifest path is a directory, not a file: {path}")
    parent = os.path.dirname(abs_path)
    try:
        if parent:
            os.makedirs(parent, exist_ok=True)
        payload = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
        with open(abs_path, "w", encoding="utf-8") as fh:
            fh.write(payload)
    except OSError as exc:
        raise InputError(f"failed to write manifest to {path}: {exc}") from exc


def format_human_report(report: Mapping[str, Any]) -> str:
    lines: list[str] = []
    lines.append(f"GoalWorld Living Canon Compiler (Canon v{report['canon_version']})")
    lines.append("=" * 98)
    lines.append(f"Canon  : {report['paths']['canon']}")
    lines.append(
        f"Mode   : {'strict' if report['strict'] else 'standard'}  |  "
        f"Targets: {report['summary']['targets_passed']}/{report['summary']['targets_total']} PASS  |  "
        f"Errors: {report['summary']['errors']}  |  Warnings: {report['summary']['warnings']}  |  "
        f"Time: {report['summary']['duration_ms']} ms"
    )
    if report.get("manifest_path"):
        lines.append(f"Manifest: {report['manifest_path']}")
    lines.append("-" * 98)
    lines.append(f"{'#':<3} {'TARGET':<24} {'STATUS':<7} {'ERR':>4} {'WRN':>4} {'TIME':>7}  SUMMARY")
    lines.append("-" * 98)
    for idx, t in enumerate(report["targets"], start=1):
        lines.append(
            f"{idx:<3} {t['id']:<24} {t['status']:<7} {t['errors']:>4} {t['warnings']:>4} "
            f"{t['duration_ms']:>5}ms  {t['summary']}"
        )
    lines.append("=" * 98)
    if report["findings"]:
        lines.append("Findings:")
        for f in report["findings"]:
            excerpt = f" | excerpt: {f['excerpt']}" if f.get("excerpt") else ""
            lines.append(f"  [{f['severity'].upper()}] ({f['target']}) {f['code']} @ {f['path']}: {f['message']}{excerpt}")
        lines.append("=" * 98)
    lines.append(
        f"VERDICT: {report['verdict']} ({report['summary']['targets_passed']}/{report['summary']['targets_total']} "
        f"targets passed, {report['summary']['errors']} errors, {report['summary']['warnings']} warnings, "
        f"{report['summary']['duration_ms']} ms)"
    )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Orchestrator & CLI
# ---------------------------------------------------------------------------


def run_compiler(
    *,
    repo_root: str,
    canon_path: str,
    world_tokens_path: str,
    universe_canon_path: str,
    banned_strings_path: str,
    dist_dir: str,
    literary_surfaces: Sequence[str] = (),
    play_surfaces: Sequence[str] = (),
    strict: bool = False,
    emit_manifest_path: str | None = None,
) -> tuple[int, dict[str, Any]]:
    t_all = time.monotonic()
    repo_abs = os.path.abspath(repo_root)
    canon_abs = os.path.abspath(canon_path)
    wt_abs = os.path.abspath(world_tokens_path)
    uc_abs = os.path.abspath(universe_canon_path)
    bs_abs = os.path.abspath(banned_strings_path)
    dist_abs = os.path.abspath(dist_dir)

    # Validate & read all required truth files up front (fail-closed exit 2 on missing/malformed JSON)
    canon_data, canon_bytes, _ = _require_json_file(canon_abs, "canon_facts.json")
    wt_data, wt_bytes, wt_text = _require_json_file(wt_abs, "WORLD_TOKENS.json")
    uc_data, uc_bytes, uc_text = _require_json_file(uc_abs, "universe-canon.json")
    bs_data, bs_bytes, _ = _require_json_file(bs_abs, "banned_strings.json")

    if not os.path.exists(dist_abs) or not os.path.isdir(dist_abs):
        raise InputError(f"required dist directory not found: {dist_abs} (run: node goalworld_site/build.mjs)")

    canon_sha = _sha256_bytes(canon_bytes)
    digests: list[ArtifactDigest] = [
        ArtifactDigest("canon_facts", _rel_display(canon_abs, repo_abs), canon_sha, len(canon_bytes)),
        ArtifactDigest("world_tokens", _rel_display(wt_abs, repo_abs), _sha256_bytes(wt_bytes), len(wt_bytes)),
        ArtifactDigest("universe_canon", _rel_display(uc_abs, repo_abs), _sha256_bytes(uc_bytes), len(uc_bytes)),
        ArtifactDigest("banned_strings", _rel_display(bs_abs, repo_abs), _sha256_bytes(bs_bytes), len(bs_bytes)),
    ]

    targets: list[TargetResult] = []
    schema_res, ruleset = compile_canon_schema(canon_data, _rel_display(canon_abs, repo_abs))
    targets.append(schema_res)
    if schema_res.errors > 0:
        digests[0].status = "failed"

    if ruleset is not None:
        wt_res = validate_world_tokens(wt_data, wt_text, _rel_display(wt_abs, repo_abs), ruleset)
        targets.append(wt_res)
        if wt_res.errors > 0:
            digests[1].status = "failed"

        uc_res = validate_universe_canon(
            uc_data,
            uc_text,
            _rel_display(uc_abs, repo_abs),
            wt_data if isinstance(wt_data, Mapping) else None,
            ruleset,
        )
        targets.append(uc_res)
        if uc_res.errors > 0:
            digests[2].status = "failed"

        bs_res = validate_banned_strings(bs_data, _rel_display(bs_abs, repo_abs), ruleset)
        targets.append(bs_res)
        if bs_res.errors > 0:
            digests[3].status = "failed"

        dist_res, dist_digests = validate_dist_literary_surfaces(
            dist_abs,
            repo_abs,
            literary_surfaces,
            uc_data if isinstance(uc_data, Mapping) else None,
            ruleset,
        )
        targets.append(dist_res)
        digests.extend(dist_digests)

        play_res, play_digests = validate_play_brand_boundary(play_surfaces, repo_abs, ruleset)
        targets.append(play_res)
        digests.extend(play_digests)

    all_findings: list[Finding] = [f for t in targets for f in t.findings]
    total_errors = sum(t.errors for t in targets)
    total_warnings = sum(t.warnings for t in targets)
    targets_passed = sum(1 for t in targets if t.status == "PASS" or (not strict and t.status == "WARN"))
    failed = total_errors > 0 or (strict and total_warnings > 0) or ruleset is None
    verdict = "FAIL" if failed else "PASS"
    exit_code = 1 if failed else 0
    total_ms = int((time.monotonic() - t_all) * 1000)

    manifest_out_path: str | None = None
    if emit_manifest_path is not None:
        manifest = build_manifest(
            canon=canon_data if isinstance(canon_data, Mapping) else {},
            canon_sha256=canon_sha,
            verdict=verdict,
            strict=strict,
            targets=targets,
            digests=digests,
            findings=all_findings,
        )
        write_manifest(emit_manifest_path, manifest)
        manifest_out_path = os.path.abspath(emit_manifest_path)

    report = {
        "compiler": "living_canon_compiler.py",
        "compiler_version": COMPILER_VERSION,
        "canon_version": canon_data.get("canon_version") if isinstance(canon_data, Mapping) else None,
        "strict": strict,
        "verdict": verdict,
        "exit_code": exit_code,
        "canon_digest_sha256": canon_sha,
        "manifest_path": manifest_out_path,
        "paths": {
            "repo_root": repo_abs,
            "canon": canon_abs,
            "world_tokens": wt_abs,
            "universe_canon": uc_abs,
            "banned_strings": bs_abs,
            "dist": dist_abs,
        },
        "summary": {
            "targets_total": len(targets),
            "targets_passed": targets_passed,
            "errors": total_errors,
            "warnings": total_warnings,
            "duration_ms": total_ms,
        },
        "targets": [t.to_dict() for t in targets],
        "artifacts": [d.to_dict() for d in digests],
        "findings": [f.to_dict() for f in all_findings],
    }
    return exit_code, report


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="living_canon_compiler.py",
        description="Unified Living Canon v7.1 Compiler & Cross-Repo Brand-Boundary CI Gate.",
    )
    ap.add_argument("--repo-root", default=DEFAULT_REPO_ROOT, help="Repository root directory")
    ap.add_argument("--canon", default=None, help="Path to canon/v7.1/canon_facts.json")
    ap.add_argument(
        "--world-tokens",
        default=None,
        help="Path to docs/publishing/the_neural_wars_trilogy/FILM/WORLD_TOKENS.json",
    )
    ap.add_argument("--universe-canon", default=None, help="Path to goalworld_site/src/data/universe-canon.json")
    ap.add_argument("--banned-strings", default=None, help="Path to goalworld_site/tools/banned_strings.json")
    ap.add_argument("--dist", default=None, help="Path to goalworld_site/dist directory")
    ap.add_argument(
        "--literary-surface",
        action="append",
        default=[],
        help="Additional literary HTML/text surface (e.g. press, reader, dossier) to validate (repeatable)",
    )
    ap.add_argument(
        "--play-surface",
        action="append",
        default=[],
        help="GoalChain Play file or directory to audit for investment/presale/mainnet-SOL leaks (repeatable)",
    )
    ap.add_argument("--strict", action="store_true", help="Treat warnings as blocking failures")
    ap.add_argument("--json", action="store_true", help="Emit structured JSON report to stdout")
    ap.add_argument("--emit-manifest", default=None, metavar="PATH", help="Write compiled canonical parity manifest JSON to PATH")
    return ap


def main(argv: Sequence[str] | None = None) -> int:
    ap = build_arg_parser()
    try:
        args = ap.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
        return code

    repo_root = os.path.abspath(args.repo_root)
    canon_path = args.canon or os.path.join(repo_root, "canon", "v7.1", "canon_facts.json")
    world_tokens_path = args.world_tokens or os.path.join(
        repo_root, "docs", "publishing", "the_neural_wars_trilogy", "FILM", "WORLD_TOKENS.json"
    )
    universe_canon_path = args.universe_canon or os.path.join(
        repo_root, "goalworld_site", "src", "data", "universe-canon.json"
    )
    banned_strings_path = args.banned_strings or os.path.join(
        repo_root, "goalworld_site", "tools", "banned_strings.json"
    )
    dist_dir = args.dist or os.path.join(repo_root, "goalworld_site", "dist")

    try:
        exit_code, report = run_compiler(
            repo_root=repo_root,
            canon_path=canon_path,
            world_tokens_path=world_tokens_path,
            universe_canon_path=universe_canon_path,
            banned_strings_path=banned_strings_path,
            dist_dir=dist_dir,
            literary_surfaces=args.literary_surface,
            play_surfaces=args.play_surface,
            strict=args.strict,
            emit_manifest_path=args.emit_manifest,
        )
    except InputError as exc:
        if args.json:
            print(
                json.dumps(
                    {
                        "compiler": "living_canon_compiler.py",
                        "verdict": "ERROR",
                        "exit_code": 2,
                        "error": str(exc),
                    },
                    indent=2,
                )
            )
        print(f"living_canon_compiler.py: error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(format_human_report(report))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
