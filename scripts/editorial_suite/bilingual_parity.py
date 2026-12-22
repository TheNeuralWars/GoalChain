#!/usr/bin/env python3
"""
bilingual_parity.py — Glossary-Locked Bilingual Canon Parity Auditor (EN <-> ES).

Zero-dependency Python 3 stdlib CLI that audits *Fractured Code* / *Código Fracturado*
(and general EN <-> ES manuscript pairs) for:
  1. Chapter, heading, paragraph, word-ratio, and dialogue structural parity
  2. Locked Spanish Canon v7.1 glossary compliance (`canon/v7.1/es_glossary_v7_1.json`)
  3. Forbidden ES Canon drift & brand wall (Kora=pareja never hermana, 15 capítulos + epílogo,
     $0.99 / $3.99, 2027-only release window, zero store names, zero crypto/GoalChain/Solana leaks)
  4. Rioplatense / Neutral-ES / Peninsular register consistency warnings

Backwards compatibility:
  - `compare_editions(es_dir, en_dir)` and `--book {1,2}` remain supported.

Usage:
  python3 scripts/editorial_suite/bilingual_parity.py \\
      --en PATH --es PATH [--glossary PATH] [--register neutral|rioplatense] [--strict] [--json]

Exit codes:
  0 = PASS (zero errors, and zero warnings under --strict)
  1 = FAIL (parity/glossary/canon errors, or warnings under --strict)
  2 = Usage / missing input / malformed glossary error
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import re
import sys
import unicodedata
from typing import Any, Mapping, Sequence

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

TOOL_VERSION = "2.0.0"

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(SCRIPT_DIR))
DEFAULT_GLOSSARY_PATH = os.path.join(REPO_ROOT, "canon", "v7.1", "es_glossary_v7_1.json")

INVISIBLE_CHARS_RE = re.compile(
    "[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f\u202a-\u202e"
    "\u2060-\u2064\u2066-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0\U000e0000-\U000e007f]"
)
UNICODE_DASHES_RE = re.compile("[\u2010-\u2015\u2043\u2212\u2e3a\u2e3b\ufe58\ufe63\uff0d]")
HEADING_RE = re.compile(r"^\s*#{1,6}\s+\S", re.MULTILINE)
HR_ONLY_RE = re.compile(r"^\s*(?:[-*_]\s*){3,}$")

# Dialogue detection patterns (EN straight/curly quotes or em-dash; ES raya, angular quotes, or quotes)
EN_DIALOGUE_SPAN_RE = re.compile(r'(?:"[^"\n]{2,}"|“[^”\n]{2,}”)')
ES_DIALOGUE_SPAN_RE = re.compile(r'(?:«[^»\n]{2,}»|"[^"\n]{2,}"|“[^”\n]{2,}”)')
DASH_DIALOGUE_LINE_RE = re.compile(r"^\s*(?:—|–|--)\s*\S")


class ParityInputError(Exception):
    """Raised when required files, directories, or glossary JSON cannot be read (exit 2)."""


@dataclasses.dataclass
class Finding:
    severity: str  # "error" | "warning"
    code: str
    category: str
    chapter: str
    message: str
    excerpt: str = ""

    def to_dict(self) -> dict[str, str]:
        data = {
            "severity": self.severity,
            "code": self.code,
            "category": self.category,
            "chapter": self.chapter,
            "message": self.message,
        }
        if self.excerpt:
            data["excerpt"] = self.excerpt
        return data


@dataclasses.dataclass
class ChapterStats:
    chapter: str
    en_file: str
    es_file: str
    en_words: int
    es_words: int
    word_ratio_en_es: float
    en_paragraphs: int
    es_paragraphs: int
    en_headings: int
    es_headings: int
    en_dialogue_turns: int
    es_dialogue_turns: int
    glossary_checked: int
    glossary_matched: int
    status: str  # "PASS" | "WARN" | "FAIL"

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


def _normalize_unicode_base(text: str) -> str:
    """Strip zero-width/soft-hyphen/invisible chars and NFC-compose while preserving dashes."""
    if not text:
        return text
    out = INVISIBLE_CHARS_RE.sub("", text)
    out = unicodedata.normalize("NFC", out)
    return INVISIBLE_CHARS_RE.sub("", out)


def normalize_for_scan(text: str) -> str:
    """Normalize text for Canon v7.1 & glossary scans (strip zero-width/soft-hyphen chars, NFC-compose, fold dashes)."""
    if not text:
        return text
    out = _normalize_unicode_base(text)
    out = UNICODE_DASHES_RE.sub("-", out)
    return out


def _snippet(text: str, start: int, end: int, radius: int = 44) -> str:
    lo = max(0, start - radius)
    hi = min(len(text), end + radius)
    return re.sub(r"\s+", " ", text[lo:hi]).strip()


def _word_count(text: str) -> int:
    clean = _normalize_unicode_base(text)
    return len(re.findall(r"[^\W_]+(?:['’-][^\W_]+)*", clean, re.UNICODE))


def _extract_paragraphs(text: str) -> list[str]:
    blocks = re.split(r"\r?\n\s*\r?\n", text.strip())
    paragraphs: list[str] = []
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        if len(lines) == 1 and (HEADING_RE.match(lines[0]) or HR_ONLY_RE.match(lines[0])):
            continue
        paragraphs.append(" ".join(lines))
    return paragraphs


def _count_headings(text: str) -> int:
    return len(HEADING_RE.findall(text))


def _count_dialogue_turns(text: str, lang: str) -> int:
    """Count dialogue turns across paragraphs (supports EN quotes and ES rayas/angular/quotes)."""
    turns = 0
    quote_re = EN_DIALOGUE_SPAN_RE if lang == "en" else ES_DIALOGUE_SPAN_RE
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if DASH_DIALOGUE_LINE_RE.match(stripped):
            turns += 1
        else:
            matches = quote_re.findall(stripped)
            if matches:
                turns += len(matches)
    return turns


def _term_pattern(term: str, *, case_sensitive: bool = False) -> re.Pattern[str]:
    """Build a boundary-aware regex for a glossary term (handles $, punctuation, accents)."""
    escaped = re.escape(term)
    # Use Unicode-aware alphanumeric lookarounds so '$0.99' and '158.ª hoja' match cleanly.
    prefix = r"(?<![0-9A-Za-zÁÉÍÓÚÜÑáéíóúüñ])" if re.match(r"^[0-9A-Za-zÁÉÍÓÚÜÑáéíóúüñ]", term) else r"(?<!\S)"
    suffix = r"(?![0-9A-Za-zÁÉÍÓÚÜÑáéíóúüñ])" if re.search(r"[0-9A-Za-zÁÉÍÓÚÜÑáéíóúüñ]$", term) else r"(?=$|[\s,.;:!?)\]\"'”»—–-])"
    flags = 0 if case_sensitive else re.IGNORECASE
    return re.compile(prefix + escaped + suffix, flags)


def load_glossary(glossary_path: str) -> dict[str, Any]:
    """Load and validate the Spanish Canon v7.1 glossary JSON."""
    if not os.path.isfile(glossary_path):
        raise ParityInputError(f"glossary file not found: {glossary_path}")
    try:
        with open(glossary_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ParityInputError(f"failed to load glossary ({glossary_path}): {exc}") from exc

    if not isinstance(data, Mapping):
        raise ParityInputError("glossary root must be a JSON object")
    for required_key in ("canon_version", "locked_terms", "forbidden_es_rules", "register_consistency"):
        if required_key not in data:
            raise ParityInputError(f"glossary missing required top-level key: {required_key!r}")
    if not isinstance(data["locked_terms"], list) or not data["locked_terms"]:
        raise ParityInputError("glossary 'locked_terms' must be a non-empty list")
    if not isinstance(data["forbidden_es_rules"], list) or not data["forbidden_es_rules"]:
        raise ParityInputError("glossary 'forbidden_es_rules' must be a non-empty list")
    return dict(data)


def _list_chapter_files(directory: str) -> list[str]:
    return sorted(
        f
        for f in os.listdir(directory)
        if f.lower().endswith((".md", ".txt"))
        and "README" not in f.upper()
        and "MANUSCRIPT" not in f.upper()
    )


def _resolve_pairs(en_path: str, es_path: str) -> tuple[list[tuple[str, str | None, str | None]], int, int]:
    """Resolve EN and ES paths (either two files or two directories) into aligned chapter tuples."""
    if not os.path.exists(en_path):
        raise ParityInputError(f"EN input not found: {en_path}")
    if not os.path.exists(es_path):
        raise ParityInputError(f"ES input not found: {es_path}")

    en_is_dir = os.path.isdir(en_path)
    es_is_dir = os.path.isdir(es_path)
    if en_is_dir != es_is_dir:
        raise ParityInputError("--en and --es must both be files or both be directories")

    if not en_is_dir:
        label = os.path.basename(es_path)
        return [(label, en_path, es_path)], 1, 1

    en_files = _list_chapter_files(en_path)
    es_files = _list_chapter_files(es_path)
    count = max(len(en_files), len(es_files))
    pairs: list[tuple[str, str | None, str | None]] = []
    for idx in range(count):
        ef = os.path.join(en_path, en_files[idx]) if idx < len(en_files) else None
        sf = os.path.join(es_path, es_files[idx]) if idx < len(es_files) else None
        label = es_files[idx] if idx < len(es_files) else en_files[idx]
        pairs.append((label, ef, sf))
    return pairs, len(en_files), len(es_files)


def _check_structural_parity(
    chapter: str,
    en_text: str,
    es_text: str,
    *,
    min_word_ratio: float,
    max_word_ratio: float,
) -> tuple[dict[str, Any], list[Finding]]:
    findings: list[Finding] = []
    en_words = _word_count(en_text)
    es_words = _word_count(es_text)
    ratio = round(en_words / max(1, es_words), 2) if es_words > 0 else 0.0

    en_paras = _extract_paragraphs(en_text)
    es_paras = _extract_paragraphs(es_text)
    en_p_cnt, es_p_cnt = len(en_paras), len(es_paras)

    en_headings = _count_headings(en_text)
    es_headings = _count_headings(es_text)

    en_dlg = _count_dialogue_turns(en_text, "en")
    es_dlg = _count_dialogue_turns(es_text, "es")

    if en_words == 0 or es_words == 0:
        findings.append(
            Finding(
                severity="error",
                code="parity-empty-chapter",
                category="structure",
                chapter=chapter,
                message=f"Empty side detected (EN={en_words} words, ES={es_words} words).",
            )
        )
    else:
        lo = min_word_ratio if min(en_words, es_words) >= 40 else min(0.50, min_word_ratio)
        hi = max_word_ratio if min(en_words, es_words) >= 40 else max(1.50, max_word_ratio)
        if ratio < lo or ratio > hi:
            sev = "error" if (ratio < 0.45 or ratio > 1.85) else "warning"
            findings.append(
                Finding(
                    severity=sev,
                    code="parity-word-ratio-drift",
                    category="structure",
                    chapter=chapter,
                    message=(
                        f"Word ratio EN/ES={ratio:.2f} outside expected [{lo:.2f}, {hi:.2f}] "
                        f"(EN={en_words}, ES={es_words})."
                    ),
                )
            )

    if en_headings != es_headings:
        findings.append(
            Finding(
                severity="warning",
                code="parity-heading-count-mismatch",
                category="structure",
                chapter=chapter,
                message=f"Heading count mismatch (EN={en_headings}, ES={es_headings}).",
            )
        )

    para_diff = abs(en_p_cnt - es_p_cnt)
    para_base = max(1, en_p_cnt, es_p_cnt)
    para_rel_diff = para_diff / para_base
    if para_diff > 0:
        if (en_p_cnt == 0 or es_p_cnt == 0) or (para_diff >= 3 and para_rel_diff >= 0.40):
            findings.append(
                Finding(
                    severity="error",
                    code="parity-paragraph-drift",
                    category="structure",
                    chapter=chapter,
                    message=f"Severe paragraph structural drift (EN={en_p_cnt}, ES={es_p_cnt}).",
                )
            )
        elif para_diff >= 2 and para_rel_diff >= 0.20:
            findings.append(
                Finding(
                    severity="warning",
                    code="parity-paragraph-mismatch",
                    category="structure",
                    chapter=chapter,
                    message=f"Paragraph count drift (EN={en_p_cnt}, ES={es_p_cnt}).",
                )
            )

    dlg_diff = abs(en_dlg - es_dlg)
    dlg_base = max(1, en_dlg, es_dlg)
    if dlg_diff > 0:
        if (en_dlg >= 3 and es_dlg == 0) or (es_dlg >= 3 and en_dlg == 0):
            findings.append(
                Finding(
                    severity="error",
                    code="parity-dialogue-missing",
                    category="structure",
                    chapter=chapter,
                    message=f"Dialogue turns missing on one side (EN={en_dlg}, ES={es_dlg}).",
                )
            )
        elif dlg_diff >= 2 and (dlg_diff / dlg_base) >= 0.35:
            findings.append(
                Finding(
                    severity="warning",
                    code="parity-dialogue-mismatch",
                    category="structure",
                    chapter=chapter,
                    message=f"Dialogue turn count drift (EN={en_dlg}, ES={es_dlg}).",
                )
            )

    metrics = {
        "en_words": en_words,
        "es_words": es_words,
        "word_ratio_en_es": ratio,
        "en_paragraphs": en_p_cnt,
        "es_paragraphs": es_p_cnt,
        "en_headings": en_headings,
        "es_headings": es_headings,
        "en_dialogue_turns": en_dlg,
        "es_dialogue_turns": es_dlg,
    }
    return metrics, findings


def _check_glossary_compliance(
    chapter: str,
    en_text: str,
    es_text: str,
    glossary: Mapping[str, Any],
) -> tuple[int, int, list[Finding]]:
    findings: list[Finding] = []
    checked = 0
    matched = 0
    en_norm = normalize_for_scan(en_text)
    es_norm = normalize_for_scan(es_text)

    for entry in glossary.get("locked_terms", []):
        tid = str(entry["id"])
        en_term = str(entry["en"])
        es_term = str(entry["es"])
        case_sensitive = bool(entry.get("case_sensitive", False))
        en_aliases = [en_term] + [str(a) for a in entry.get("en_aliases", [])]
        es_aliases = [es_term] + [str(a) for a in entry.get("es_aliases", [])]
        forbidden_es = [str(f) for f in entry.get("forbidden_es", [])]

        # 1. Always reject forbidden Spanish drift terms in ES regardless of EN presence
        for bad in forbidden_es:
            bad_rx = _term_pattern(normalize_for_scan(bad), case_sensitive=False)
            m_bad = bad_rx.search(es_norm)
            if m_bad:
                findings.append(
                    Finding(
                        severity="error",
                        code=f"glossary-forbidden-{tid}",
                        category="glossary",
                        chapter=chapter,
                        message=(
                            f"Forbidden Spanish translation {m_bad.group(0)!r} for {en_term!r}; "
                            f"Canon v7.1 locks {es_term!r}."
                        ),
                        excerpt=_snippet(es_norm, m_bad.start(), m_bad.end()),
                    )
                )

        # 2. Check if EN contains this glossary term (via context pattern if specified, else exact aliases)
        en_present = False
        ctx_pat = entry.get("en_context_pattern")
        if ctx_pat:
            en_present = bool(
                re.search(unicodedata.normalize("NFC", str(ctx_pat)), en_norm, 0 if case_sensitive else re.IGNORECASE)
            )
        else:
            for alias in en_aliases:
                if _term_pattern(normalize_for_scan(alias), case_sensitive=case_sensitive).search(en_norm):
                    en_present = True
                    break

        if not en_present:
            continue

        checked += 1
        es_found = any(
            _term_pattern(normalize_for_scan(alias), case_sensitive=False).search(es_norm) for alias in es_aliases
        )
        if es_found:
            matched += 1
        else:
            findings.append(
                Finding(
                    severity="error",
                    code=f"glossary-missing-{tid}",
                    category="glossary",
                    chapter=chapter,
                    message=(
                        f"EN uses locked term {en_term!r} but ES is missing Canon v7.1 term {es_term!r}."
                    ),
                )
            )

    return checked, matched, findings


def _check_forbidden_es_rules(
    chapter: str,
    es_text: str,
    glossary: Mapping[str, Any],
) -> list[Finding]:
    findings: list[Finding] = []
    es_norm = normalize_for_scan(es_text)
    seen: set[tuple[str, str]] = set()

    for rule in glossary.get("forbidden_es_rules", []):
        rid = str(rule["id"])
        cat = str(rule.get("category", "canon_drift"))
        pat = unicodedata.normalize("NFC", str(rule["pattern"]))
        reason = str(rule["reason"])
        rx = re.compile(pat, re.IGNORECASE)
        for m in rx.finditer(es_norm):
            hit = m.group(0)
            key = (rid, hit.lower())
            if key in seen:
                continue
            seen.add(key)
            findings.append(
                Finding(
                    severity="error",
                    code=rid,
                    category=cat,
                    chapter=chapter,
                    message=f"{reason} (matched {hit!r})",
                    excerpt=_snippet(es_norm, m.start(), m.end()),
                )
            )
    return findings


def _check_register_consistency(
    chapter: str,
    es_text: str,
    glossary: Mapping[str, Any],
    target_register: str = "neutral",
) -> list[Finding]:
    findings: list[Finding] = []
    reg = glossary.get("register_consistency", {})
    es_norm = normalize_for_scan(es_text)

    def collect_hits(patterns: Sequence[str]) -> list[str]:
        hits: list[str] = []
        for pat in patterns:
            for m in re.finditer(pat, es_norm, re.IGNORECASE):
                hits.append(m.group(0))
        return hits

    rio_hits = collect_hits(reg.get("rioplatense_markers", []))
    neu_hits = collect_hits(reg.get("neutral_tuteo_markers", []))
    pen_hits = collect_hits(reg.get("peninsular_vosotros_markers", []))

    if target_register == "neutral":
        if rio_hits:
            sample = ", ".join(sorted(set(h.lower() for h in rio_hits))[:6])
            findings.append(
                Finding(
                    severity="warning",
                    code="register-rioplatense-in-neutral",
                    category="register",
                    chapter=chapter,
                    message=(
                        f"Rioplatense voseo/lexical markers detected in neutral-ES target "
                        f"({len(rio_hits)} hit(s): {sample})."
                    ),
                )
            )
    elif target_register == "rioplatense":
        if neu_hits:
            sample = ", ".join(sorted(set(h.lower() for h in neu_hits))[:6])
            findings.append(
                Finding(
                    severity="warning",
                    code="register-neutral-in-rioplatense",
                    category="register",
                    chapter=chapter,
                    message=(
                        f"Neutral tuteo markers detected in Rioplatense target "
                        f"({len(neu_hits)} hit(s): {sample})."
                    ),
                )
            )

    if rio_hits and neu_hits:
        rio_s = ", ".join(sorted(set(h.lower() for h in rio_hits))[:4])
        neu_s = ", ".join(sorted(set(h.lower() for h in neu_hits))[:4])
        findings.append(
            Finding(
                severity="warning",
                code="register-mixed-voseo-tuteo",
                category="register",
                chapter=chapter,
                message=(
                    f"Mixed Spanish register (voseo [{rio_s}] + tuteo [{neu_s}]) in the same text."
                ),
            )
        )

    if pen_hits:
        sample = ", ".join(sorted(set(h.lower() for h in pen_hits))[:6])
        findings.append(
            Finding(
                severity="warning",
                code="register-peninsular-vosotros",
                category="register",
                chapter=chapter,
                message=(
                    f"Peninsular 'vosotros' forms detected ({len(pen_hits)} hit(s): {sample})."
                ),
            )
        )

    return findings


def audit_bilingual_parity(
    en_path: str,
    es_path: str,
    *,
    glossary_path: str = DEFAULT_GLOSSARY_PATH,
    target_register: str = "neutral",
    strict: bool = False,
    min_word_ratio: float = 0.65,
    max_word_ratio: float = 1.30,
) -> dict[str, Any]:
    """Run deterministic EN <-> ES parity, glossary compliance, canon drift, and register checks."""
    glossary = load_glossary(glossary_path)
    pairs, en_count, es_count = _resolve_pairs(en_path, es_path)

    findings: list[Finding] = []
    chapters: list[ChapterStats] = []

    if en_count != es_count:
        findings.append(
            Finding(
                severity="error",
                code="parity-chapter-count-mismatch",
                category="structure",
                chapter="<editions>",
                message=f"Chapter file count mismatch: EN has {en_count} file(s), ES has {es_count} file(s).",
            )
        )

    total_en_words = 0
    total_es_words = 0
    total_gloss_checked = 0
    total_gloss_matched = 0

    for label, en_file, es_file in pairs:
        ch_findings: list[Finding] = []
        if en_file is None or es_file is None:
            ch_findings.append(
                Finding(
                    severity="error",
                    code="parity-missing-pair",
                    category="structure",
                    chapter=label,
                    message=f"Missing counterpart file (EN={en_file or 'MISSING'}, ES={es_file or 'MISSING'}).",
                )
            )
            findings.extend(ch_findings)
            chapters.append(
                ChapterStats(
                    chapter=label,
                    en_file=os.path.basename(en_file) if en_file else "MISSING",
                    es_file=os.path.basename(es_file) if es_file else "MISSING",
                    en_words=0,
                    es_words=0,
                    word_ratio_en_es=0.0,
                    en_paragraphs=0,
                    es_paragraphs=0,
                    en_headings=0,
                    es_headings=0,
                    en_dialogue_turns=0,
                    es_dialogue_turns=0,
                    glossary_checked=0,
                    glossary_matched=0,
                    status="FAIL",
                )
            )
            continue

        try:
            with open(en_file, "r", encoding="utf-8") as fh:
                en_text = _normalize_unicode_base(fh.read())
            with open(es_file, "r", encoding="utf-8") as fh:
                es_text = _normalize_unicode_base(fh.read())
        except (OSError, UnicodeDecodeError) as exc:
            raise ParityInputError(f"failed to read chapter pair ({en_file}, {es_file}): {exc}") from exc

        s_metrics, s_findings = _check_structural_parity(
            label,
            en_text,
            es_text,
            min_word_ratio=min_word_ratio,
            max_word_ratio=max_word_ratio,
        )
        g_checked, g_matched, g_findings = _check_glossary_compliance(label, en_text, es_text, glossary)
        f_findings = _check_forbidden_es_rules(label, es_text, glossary)
        r_findings = _check_register_consistency(label, es_text, glossary, target_register=target_register)

        ch_findings.extend(s_findings)
        ch_findings.extend(g_findings)
        ch_findings.extend(f_findings)
        ch_findings.extend(r_findings)
        findings.extend(ch_findings)

        total_en_words += s_metrics["en_words"]
        total_es_words += s_metrics["es_words"]
        total_gloss_checked += g_checked
        total_gloss_matched += g_matched

        ch_errors = sum(1 for f in ch_findings if f.severity == "error")
        ch_warns = sum(1 for f in ch_findings if f.severity == "warning")
        ch_status = "FAIL" if ch_errors > 0 else ("WARN" if ch_warns > 0 else "PASS")

        chapters.append(
            ChapterStats(
                chapter=label,
                en_file=os.path.basename(en_file),
                es_file=os.path.basename(es_file),
                en_words=s_metrics["en_words"],
                es_words=s_metrics["es_words"],
                word_ratio_en_es=s_metrics["word_ratio_en_es"],
                en_paragraphs=s_metrics["en_paragraphs"],
                es_paragraphs=s_metrics["es_paragraphs"],
                en_headings=s_metrics["en_headings"],
                es_headings=s_metrics["es_headings"],
                en_dialogue_turns=s_metrics["en_dialogue_turns"],
                es_dialogue_turns=s_metrics["es_dialogue_turns"],
                glossary_checked=g_checked,
                glossary_matched=g_matched,
                status=ch_status,
            )
        )

    errors = sum(1 for f in findings if f.severity == "error")
    warnings = sum(1 for f in findings if f.severity == "warning")
    if errors > 0 or (strict and warnings > 0):
        status = "FAIL"
    elif warnings > 0:
        status = "WARN"
    else:
        status = "PASS"

    total_ratio = round(total_en_words / max(1, total_es_words), 2) if total_es_words > 0 else 0.0

    return {
        "tool": "bilingual_parity",
        "version": TOOL_VERSION,
        "status": status,
        "strict": strict,
        "canon_version": glossary.get("canon_version"),
        "glossary_schema_version": glossary.get("schema_version"),
        "glossary_path": glossary_path,
        "register": target_register,
        "summary": {
            "chapters_en": en_count,
            "chapters_es": es_count,
            "total_en_words": total_en_words,
            "total_es_words": total_es_words,
            "word_ratio_en_es": total_ratio,
            "glossary_terms_checked": total_gloss_checked,
            "glossary_terms_matched": total_gloss_matched,
            "errors": errors,
            "warnings": warnings,
        },
        "chapters": [c.to_dict() for c in chapters],
        "findings": [f.to_dict() for f in findings],
    }


def print_human_report(report: Mapping[str, Any]) -> None:
    s = report["summary"]
    print("\n" + "=" * 84)
    print(f"BILINGUAL CANON PARITY AUDIT (Canon v{report['canon_version']} · register={report['register']})")
    print(f"Status: {report['status']} | Errors: {s['errors']} | Warnings: {s['warnings']} | Strict: {report['strict']}")
    print("=" * 84)
    print(
        f"{'Chapter':<24} | {'EN W':>7} | {'ES W':>7} | {'Ratio':>5} | {'P(EN/ES)':>8} | {'Dlg':>7} | {'Gloss':>7} | {'St'}"
    )
    print("-" * 84)
    for ch in report["chapters"]:
        p_pair = f"{ch['en_paragraphs']}/{ch['es_paragraphs']}"
        d_pair = f"{ch['en_dialogue_turns']}/{ch['es_dialogue_turns']}"
        g_pair = f"{ch['glossary_matched']}/{ch['glossary_checked']}"
        print(
            f"{ch['chapter'][:24]:<24} | {ch['en_words']:7d} | {ch['es_words']:7d} | "
            f"{ch['word_ratio_en_es']:5.2f} | {p_pair:>8} | {d_pair:>7} | {g_pair:>7} | {ch['status']}"
        )
    print("-" * 84)
    print(
        f"{'TOTAL':<24} | {s['total_en_words']:7d} | {s['total_es_words']:7d} | "
        f"{s['word_ratio_en_es']:5.2f} | {'':>8} | {'':>7} | "
        f"{s['glossary_terms_matched']}/{s['glossary_terms_checked']:>3} | {report['status']}"
    )
    if report["findings"]:
        print("\nFINDINGS:")
        for f in report["findings"]:
            tag = "ERROR" if f["severity"] == "error" else "WARN "
            print(f"  [{tag}] ({f['code']}) {f['chapter']}: {f['message']}")
            if f.get("excerpt"):
                print(f"          excerpt: {f['excerpt']}")
    print("=" * 84 + "\n")


def compare_editions(es_dir: str, en_dir: str, glossary_path: str = DEFAULT_GLOSSARY_PATH) -> dict[str, Any]:
    """Backwards-compatible entry point comparing ES and EN edition directories."""
    report = audit_bilingual_parity(en_dir, es_dir, glossary_path=glossary_path)
    print_human_report(report)
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Glossary-Locked Bilingual Parity & Spanish Canon v7.1 Auditor"
    )
    parser.add_argument("--en", dest="en_path", help="English chapter file or edition directory")
    parser.add_argument("--es", dest="es_path", help="Spanish chapter file or edition directory")
    parser.add_argument(
        "--glossary",
        default=DEFAULT_GLOSSARY_PATH,
        help=f"Path to Spanish Canon glossary JSON (default: {DEFAULT_GLOSSARY_PATH})",
    )
    parser.add_argument(
        "--register",
        choices=["neutral", "rioplatense"],
        default="neutral",
        help="Target Spanish register for consistency warnings (default: neutral)",
    )
    parser.add_argument("--strict", action="store_true", help="Fail (exit 1) on warnings as well as errors")
    parser.add_argument("--json", dest="as_json", action="store_true", help="Emit deterministic JSON report")
    parser.add_argument(
        "--book",
        choices=["1", "2"],
        default=None,
        help="Legacy shortcut when --en/--es are omitted (Book 1 or Book 2)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    en_path = args.en_path
    es_path = args.es_path

    if not en_path and not es_path:
        book = args.book or "1"
        base_trilogy = os.path.join(REPO_ROOT, "docs", "publishing", "the_neural_wars_trilogy")
        if book == "1":
            es_path = os.path.join(base_trilogy, "BOOK_01_FRACTURED_CODE", "EDICION_2026")
            en_path = os.path.join(base_trilogy, "BOOK_01_FRACTURED_CODE", "ENGLISH_EDITION_2026")
        else:
            es_path = os.path.join(base_trilogy, "BOOK_02_EARTHS_NEW_SONG", "EDICION_2026")
            en_path = os.path.join(base_trilogy, "BOOK_02_EARTHS_NEW_SONG", "ENGLISH_EDITION_2026")
    elif not en_path or not es_path:
        parser.error("both --en and --es are required when specifying custom paths")

    try:
        report = audit_bilingual_parity(
            en_path,
            es_path,
            glossary_path=args.glossary,
            target_register=args.register,
            strict=args.strict,
        )
    except ParityInputError as exc:
        if args.as_json:
            print(json.dumps({"tool": "bilingual_parity", "status": "INPUT_ERROR", "error": str(exc)}, ensure_ascii=False))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.as_json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print_human_report(report)

    return 0 if report["status"] in ("PASS", "WARN") else 1


if __name__ == "__main__":
    raise SystemExit(main())
