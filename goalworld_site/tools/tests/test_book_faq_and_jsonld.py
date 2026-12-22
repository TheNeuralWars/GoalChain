"""Comprehensive unit, Canon v7.1, security & determinism tests for the Bilingual
Reader & Press FAQ and FAQPage JSON-LD on /book and /es/book.

Verifies:
  1. Single bilingual JSON data source (src/data/book-faq.json & dist/data/book-faq.json):
     - Schema integrity, 6-8 items, unique slug IDs, EN/ES parity, zero volatile/proto keys,
       zero control/invisible/ZWSP/bidi/homoglyph characters.
  2. Rendered HTML & extensionless mirror parity (dist/book/index.html & dist/es/book/index.html):
     - Semantic <section id="faq" aria-labelledby="faq-heading">, native <details>/<summary>,
       matching EN/ES item counts & ordered IDs, zero inline JS hacks.
  3. Schema.org FAQPage JSON-LD:
     - Valid @context ("https://schema.org"), @type ("FAQPage"), inLanguage ("en" / "es"),
       and mainEntity Question/Answer items matching rendered HTML and book-faq.json 1:1.
  4. Strict Canon v7.1, Brand Separation & Anti-Bypass Guards:
     - Verifies 15 chapters + epilogue, 2027 window, $0.99 / $3.99, Kora Vega as Mileo's partner
       (never sister), "Made with AI" + zero synthetic narration (human_nico / captions_only),
       Kit form 10366763 double opt-in, strict literary brand separation on /book & /es/book,
       and Solana devnet-only clarity on site-wide /faq.html.
     - Spanish FAQ passes bilingual_parity.py forbidden rules, glossary lock & neutral register.
     - Fail-closed mutation probes reject banned store names, exact 2027 dates, AI voice claims,
       mainnet/investment language, literary brand leaks, and ZWSP/homoglyph/control obfuscation.
  5. Security (XSS / </script> breakout prevention) & byte-for-byte determinism across repeated
     `node build.mjs` runs (including TZ=UTC vs TZ=Pacific/Auckland).
  6. Accessibility semantics (aria-labelledby, unique IDs, non-empty <summary>, heading outline)
     and CSS / print-dossier.css expansion rules.

Run:
  python3 -m unittest discover -s goalworld_site/tools/tests -p 'test_book_faq_and_jsonld.py' -v
"""

from __future__ import annotations

import copy
import html as html_lib
import json
import os
import re
import subprocess
import sys
import unittest
import unicodedata
from html.parser import HTMLParser
from typing import Any, Mapping

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(TESTS_DIR)
SITE_DIR = os.path.dirname(TOOLS_DIR)
SRC_DIR = os.path.join(SITE_DIR, "src")
DIST_DIR = os.path.join(SITE_DIR, "dist")
REPO_ROOT = os.path.dirname(SITE_DIR)
EDITORIAL_DIR = os.path.join(REPO_ROOT, "scripts", "editorial_suite")
GLOSSARY_PATH = os.path.join(REPO_ROOT, "canon", "v7.1", "es_glossary_v7_1.json")

for _p in (TOOLS_DIR, EDITORIAL_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bilingual_parity as bp  # noqa: E402
import check_banned_strings as cbs  # noqa: E402

ORIGIN = "https://goalworld.fun"
SLUG_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")
FORBIDDEN_PROTO_KEYS = frozenset({"__proto__", "constructor", "prototype"})
VOLATILE_KEYS = frozenset({"generatedAt", "timestamp", "buildDate", "updated", "updatedAt"})

# Hidden Unicode / control / bidi / Cyrillic & Greek homoglyph detectors
CONTROL_CHAR_RE = re.compile(r"[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]")
INVISIBLE_OR_BIDI_RE = re.compile(r"[\u00AD\u200B-\u200F\u2028\u2029\u202A-\u202E\u2060-\u206F\uFEFF]")
NON_LATIN_HOMOGLYPH_RE = re.compile(r"[\u0370-\u03FF\u0400-\u04FF]")

# Confusable skeleton map (Cyrillic + Greek lookalikes -> Latin) for anti-bypass scanning
HOMOGLYPH_MAP = str.maketrans(
    {
        # Cyrillic uppercase
        "\u0410": "A", "\u0412": "B", "\u0421": "C", "\u0415": "E", "\u041d": "H",
        "\u0406": "I", "\u0408": "J", "\u041a": "K", "\u041c": "M", "\u041e": "O",
        "\u0420": "P", "\u0405": "S", "\u0422": "T", "\u0425": "X", "\u0423": "Y",
        # Cyrillic lowercase
        "\u0430": "a", "\u0441": "c", "\u0435": "e", "\u0456": "i", "\u0458": "j",
        "\u043a": "k", "\u043c": "m", "\u043e": "o", "\u0440": "p", "\u0455": "s",
        "\u0442": "t", "\u0443": "y", "\u0445": "x",
        # Greek uppercase & lowercase
        "\u0391": "A", "\u0392": "B", "\u0395": "E", "\u0396": "Z", "\u0397": "H",
        "\u0399": "I", "\u039a": "K", "\u039c": "M", "\u039d": "N", "\u039f": "O",
        "\u03a1": "P", "\u03a4": "T", "\u03a5": "Y", "\u03a7": "X",
        "\u03b1": "a", "\u03b5": "e", "\u03b9": "i", "\u03ba": "k", "\u03bf": "o",
        "\u03c1": "p", "\u03c5": "u", "\u03c7": "x",
    }
)


def fold_anti_bypass(text: str) -> str:
    """Normalize NFKC, strip zero-width/bidi/soft-hyphens, map Cyrillic/Greek homoglyphs, and strip accents."""
    s = unicodedata.normalize("NFKC", text)
    s = INVISIBLE_OR_BIDI_RE.sub("", s)
    s = CONTROL_CHAR_RE.sub("", s)
    s = s.translate(HOMOGLYPH_MAP)
    s = unicodedata.normalize("NFD", s)
    return "".join(ch for ch in s if unicodedata.category(ch) != "Mn")


FORBIDDEN_FAQ_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    # Banned retail / marketplace stores & unverified launch claims
    ("store-amazon", re.compile(r"\bAmazon\b", re.IGNORECASE), "Banned store name: Amazon"),
    ("store-kindle", re.compile(r"\bKindle\b", re.IGNORECASE), "Banned store name: Kindle"),
    ("store-kdp", re.compile(r"\bKDP\b", re.IGNORECASE), "Banned store/program: KDP"),
    ("store-kobo", re.compile(r"\bKobo\b", re.IGNORECASE), "Banned store name: Kobo"),
    ("store-apple-books", re.compile(r"\bApple\s+Books\b", re.IGNORECASE), "Banned store name: Apple Books"),
    ("store-barnes-noble", re.compile(r"\bBarnes\s*(?:&|and)\s*Noble\b|\bB\s*&\s*N\b", re.IGNORECASE), "Banned store name: Barnes & Noble"),
    ("store-audible", re.compile(r"\bAudible\b", re.IGNORECASE), "Banned store name: Audible"),
    ("store-ingramspark", re.compile(r"\bIngramSpark\b", re.IGNORECASE), "Banned distributor: IngramSpark"),
    ("store-draft2digital", re.compile(r"\bDraft2Digital\b", re.IGNORECASE), "Banned distributor: Draft2Digital"),
    ("store-gumroad", re.compile(r"\bGumroad\b", re.IGNORECASE), "Banned store name: Gumroad"),
    ("store-es-retail", re.compile(r"\b(?:Casa\s+del\s+Libro|Buscalibre|Mercado\s+Libre)\b", re.IGNORECASE), "Banned Spanish store"),
    ("claim-preorder", re.compile(r"\bpre[-\s]?orders?\b|\bpre[-\s]?ventas?\b|\bprerreservas?\b", re.IGNORECASE), "Banned pre-order claim"),
    ("claim-available-now", re.compile(r"\bavailable\s+(?:now|today)\b|\bout\s+now\b|\bya\s+disponible\b|\bdisponible\s+(?:ya|ahora|hoy)\b", re.IGNORECASE), "Banned available-now claim"),
    # Exact launch dates & stale launch years
    (
        "date-exact-2027",
        re.compile(
            r"\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s+(?:\d{1,2}(?:st|nd|rd|th)?,?\s+)?2027\b"
            r"|\b\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?,?\s+2027\b"
            r"|\b(?:\d{1,2}\s+de\s+)?(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|sep?tiembre|octubre|noviembre|diciembre)(?:\s+de(?:l)?)?\s+2027\b"
            r"|\b2027-(?:0[1-9]|1[0-2])(?:-(?:0[1-9]|[12]\d|3[01]))?\b"
            r"|\b(?:Q|T)[1-4]\s*(?:of\s+|de\s+)?2027\b",
            re.IGNORECASE,
        ),
        "Exact 2027 date/month/quarter forbidden (only '2027' window allowed)",
    ),
    (
        "date-stale-year",
        re.compile(
            r"\b(?:releas(?:e|es|ing)|launch(?:es|ing)?|coming|publish(?:ed|ing)?|lanzamiento|estreno)[^.!?\n]{0,45}\b202[56]\b"
            r"|\b202[56]\b[^.!?\n]{0,35}\b(?:release|launch|lanzamiento|estreno)\b",
            re.IGNORECASE,
        ),
        "Stale 2025/2026 release claim forbidden",
    ),
    # Canon v7.1 character / world / structure / pricing guards
    (
        "canon-kora-sister",
        re.compile(
            r"\bKora(?:\s+Vega)?\b[^.!?\n]{0,120}\b(?:sisters?|siblings?|hermanas?|hermanos?|hermanitas?)\b"
            r"|\b(?:sisters?|siblings?|hermanas?|hermanos?|hermanitas?)\b[^.!?\n]{0,120}\bKora\b"
            r"|\bMileo(?:\s+Chen)?['’]s\s+(?:(?:little|younger|older|big|twin)\s+)?(?:sister|sibling)\b"
            r"|\bherman[ao](?:\s+(?:menor|mayor|pequeno|pequena|gemel[oa]))?\s+de\s+Mileo\b"
            r"|\bKora[\s\-_.]*Chen\b",
            re.IGNORECASE,
        ),
        "Kora Vega is Mileo Chen's partner/pareja, NEVER sister/hermana/Kora Chen",
    ),
    ("canon-neo-veridia", re.compile(r"\bNeo[\s\-_.]*Veridia\b", re.IGNORECASE), "Pre-v7 city name Neo-Veridia"),
    ("canon-void-voice", re.compile(r"Voice\s+of\s+the\s+Void|Voz\s+del\s+Vacio", re.IGNORECASE), "Non-canon phrase"),
    ("canon-eli-roth", re.compile(r"\bEli\s+Roth\b", re.IGNORECASE), "Wrong character name Eli Roth"),
    (
        "canon-wrong-chapters",
        re.compile(r"\b(?:[2-9]|1[0-4]|1[6-9]|[2-9]\d)\s+(?:chapters?|capitulos?)\b", re.IGNORECASE),
        "Book 1 must be strictly 15 chapters + epilogue",
    ),
    (
        "canon-wrong-price",
        re.compile(r"[€£]\s?\d+(?:[.,]\d{1,2})?|\$\s?(?!0\.99\b|3\.99\b)\d+(?:[.,]\d{1,3})?"),
        "Only canonical USD prices ($0.99 / $3.99) allowed",
    ),
    # AI voice / TTS prohibition
    (
        "policy-ai-voice",
        re.compile(r"\bAI\s+voices?\b|\bAI\s+voiceover\b|\bsynthetic\s+voice(?:over)?\b|\bvoces?\s+(?:de\s+|con\s+)?IA\b|\bTTS\b|text[-\s]to[-\s]speech|texto\s+a\s+voz", re.IGNORECASE),
        "AI voices / TTS forbidden",
    ),
    # Mainnet, investment & literary brand-separation guards
    ("policy-mainnet", re.compile(r"\bmainnet\b", re.IGNORECASE), "Mainnet language forbidden"),
    (
        "policy-investment",
        re.compile(r"\binvest(?:ment|ors?|ing)?\b|\bfinancial\s+returns?\b|\brevenue[-\s]?share\b|\bprofit\s+share\b|\byield\b|\bstaking\b|\bbuybacks?\b|\bplay[-\s]?to[-\s]?earn\b|\bROI\b", re.IGNORECASE),
        "Investment / financial-return language forbidden",
    ),
    (
        "brand-literary-leak",
        re.compile(r"\bGoal[\s\-_.]?Chain\b|\bSolana\b|\bcrypto(?:currency)?\b|\bcripto(?:monedas?|activos?)?\b|\btokens?\b|\bwallets?\b|\bblockchain\b|\bweb3\b|\bNFTs?\b|\bMatchday\b|\bDevnet\b|play\.goalworld\.fun", re.IGNORECASE),
        "Cross-brand crypto/game term leak on literary /book surface",
    ),
)


def scan_faq_policy_text(text: str, label: str = "faq") -> list[dict[str, str]]:
    """Fail-closed policy & anti-obfuscation scanner over raw and folded text."""
    violations: list[dict[str, str]] = []
    if CONTROL_CHAR_RE.search(text):
        violations.append({"code": "obfuscation-control-char", "label": label, "reason": "Forbidden ASCII control character"})
    if INVISIBLE_OR_BIDI_RE.search(text):
        violations.append({"code": "obfuscation-invisible-bidi", "label": label, "reason": "Forbidden ZWSP / invisible / bidi / line-separator character"})
    if NON_LATIN_HOMOGLYPH_RE.search(text):
        violations.append({"code": "obfuscation-homoglyph", "label": label, "reason": "Forbidden Cyrillic/Greek homoglyph character"})

    folded = fold_anti_bypass(text)
    seen: set[str] = set()
    for code, rx, reason in FORBIDDEN_FAQ_RULES:
        for candidate in (text, folded):
            m = rx.search(candidate)
            if m and code not in seen:
                seen.add(code)
                violations.append({"code": code, "label": label, "match": m.group(0), "reason": reason})
    return violations


def validate_faq_dataset(data: Mapping[str, Any]) -> list[dict[str, str]]:
    """Validate book-faq.json structure, parity, and anti-bypass Canon v7.1 policy."""
    violations: list[dict[str, str]] = []
    if not isinstance(data, Mapping):
        return [{"code": "root-type", "label": "root", "reason": "Root must be JSON object"}]

    def walk_keys(obj: Any, path: str) -> None:
        if isinstance(obj, Mapping):
            for k, v in obj.items():
                if k in FORBIDDEN_PROTO_KEYS:
                    violations.append({"code": "forbidden-proto-key", "label": f"{path}.{k}", "reason": f"Forbidden prototype key {k!r}"})
                if k in VOLATILE_KEYS:
                    violations.append({"code": "volatile-key", "label": f"{path}.{k}", "reason": f"Volatile timestamp key {k!r}"})
                walk_keys(v, f"{path}.{k}")
        elif isinstance(obj, list):
            for idx, elem in enumerate(obj):
                walk_keys(elem, f"{path}[{idx}]")

    walk_keys(data, "root")

    if data.get("schemaVersion") != "1.0.0":
        violations.append({"code": "schema-version", "label": "schemaVersion", "reason": f"Unexpected schemaVersion: {data.get('schemaVersion')!r}"})
    if not isinstance(data.get("canonVersion"), str) or data.get("canonVersion") != "7.1":
        violations.append({"code": "canon-version", "label": "canonVersion", "reason": f"Unexpected canonVersion: {data.get('canonVersion')!r}"})

    expected_root_keys = {"schemaVersion", "canonVersion", "section", "categories", "items"}
    for extra in sorted(set(data.keys()) - expected_root_keys):
        violations.append({"code": "stray-key", "label": f"root.{extra}", "reason": f"Stray root field: {extra!r}"})

    section = data.get("section")
    if isinstance(section, Mapping):
        for extra in sorted(set(section.keys()) - {"en", "es"}):
            violations.append({"code": "stray-key", "label": f"section.{extra}", "reason": f"Stray section key: {extra!r}"})
        for lang in ("en", "es"):
            sblk = section.get(lang)
            if isinstance(sblk, Mapping):
                for extra in sorted(set(sblk.keys()) - {"kicker", "heading", "lead"}):
                    violations.append({"code": "stray-key", "label": f"section.{lang}.{extra}", "reason": f"Stray section.{lang} key: {extra!r}"})

    items = data.get("items")
    if not isinstance(items, list) or not (6 <= len(items) <= 8):
        violations.append({"code": "item-count", "label": "items", "reason": "Expected 6-8 FAQ items"})
        return violations

    categories = data.get("categories") if isinstance(data.get("categories"), Mapping) else {}
    for cat_key, cat_val in categories.items():
        if isinstance(cat_val, Mapping):
            for extra in sorted(set(cat_val.keys()) - {"en", "es"}):
                violations.append({"code": "stray-key", "label": f"categories.{cat_key}.{extra}", "reason": f"Stray category key: {extra!r}"})

    seen_ids: set[str] = set()
    for idx, item in enumerate(items):
        if not isinstance(item, Mapping):
            violations.append({"code": "item-type", "label": f"items[{idx}]", "reason": "Item must be object"})
            continue
        for extra in sorted(set(item.keys()) - {"id", "category", "en", "es"}):
            violations.append({"code": "stray-key", "label": f"items[{idx}].{extra}", "reason": f"Stray item key: {extra!r}"})
        item_id = item.get("id")
        if not isinstance(item_id, str) or not SLUG_ID_RE.match(item_id):
            violations.append({"code": "item-id", "label": f"items[{idx}].id", "reason": f"Invalid slug id: {item_id!r}"})
        elif item_id in seen_ids:
            violations.append({"code": "duplicate-id", "label": f"items[{idx}].id", "reason": f"Duplicate id: {item_id!r}"})
        else:
            seen_ids.add(item_id)

        cat = item.get("category")
        if not isinstance(cat, str) or cat not in categories:
            violations.append({"code": "invalid-category", "label": f"items[{idx}].category", "reason": f"Unknown category: {cat!r}"})

        for lang in ("en", "es"):
            block = item.get(lang)
            if not isinstance(block, Mapping):
                violations.append({"code": "missing-lang", "label": f"items[{idx}].{lang}", "reason": f"Missing {lang} block"})
                continue
            for extra in sorted(set(block.keys()) - {"question", "answer"}):
                violations.append({"code": "stray-key", "label": f"items[{idx}].{lang}.{extra}", "reason": f"Stray lang key: {extra!r}"})
            for field in ("question", "answer"):
                val = block.get(field)
                if not isinstance(val, str) or not val.strip():
                    violations.append({"code": "empty-field", "label": f"items[{idx}].{lang}.{field}", "reason": "Must be non-empty string"})
                else:
                    violations.extend(scan_faq_policy_text(val, f"items[{idx}].{lang}.{field}"))
    return violations


class BookFaqPageInspector(HTMLParser):
    """Extracts #faq section structure, <details>/<summary>/answer items, JSON-LD, and a11y metadata."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.html_lang: str | None = None
        self.ids: list[str] = []
        self.label_fors: list[str] = []
        self.aria_refs: list[tuple[str, str]] = []
        self.positive_tabindex: list[str] = []
        self.heading_levels: list[int] = []
        self.heading_by_id: dict[str, tuple[str, str]] = {}

        self.faq_sections: list[dict[str, str]] = []
        self.faq_items: list[dict[str, Any]] = []
        self.faq_inline_handlers: list[str] = []
        self.faq_inline_scripts: list[dict[str, str]] = []
        self.jsonld_raw: list[str] = []

        self._in_faq = False
        self._faq_depth = 0
        self._current_item: dict[str, Any] | None = None
        self._in_summary = False
        self._summary_buf: list[str] = []
        self._in_answer = False
        self._answer_depth = 0
        self._answer_buf: list[str] = []
        self._in_heading_id: str | None = None
        self._in_heading_tag: str | None = None
        self._heading_buf: list[str] = []
        self._in_jsonld = False
        self._jsonld_buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        raw_keys = {k.lower() for k, _ in attrs}
        a = {k.lower(): ("" if v is None else v) for k, v in attrs}
        is_void = tag in ("img", "input", "br", "hr", "source", "link", "meta")

        if tag == "html":
            self.html_lang = a.get("lang", "").strip() or None
        if a.get("id"):
            self.ids.append(a["id"])
        if tag == "label" and a.get("for"):
            self.label_fors.append(a["for"])
        for attr_name in ("aria-labelledby", "aria-describedby", "aria-controls"):
            for ref_id in a.get(attr_name, "").split():
                self.aria_refs.append((attr_name, ref_id))
        if a.get("tabindex"):
            try:
                if int(a["tabindex"]) > 0:
                    self.positive_tabindex.append(f"{tag}[tabindex={a['tabindex']}]")
            except ValueError:
                pass
        if len(tag) == 2 and tag[0] == "h" and tag[1].isdigit():
            self.heading_levels.append(int(tag[1]))
            if a.get("id"):
                self._in_heading_id = a["id"]
                self._in_heading_tag = tag
                self._heading_buf = []

        if tag == "script":
            stype = a.get("type", "").split(";", 1)[0].strip().lower()
            if stype == "application/ld+json":
                self._in_jsonld = True
                self._jsonld_buf = []
            elif self._in_faq:
                self.faq_inline_scripts.append(a)

        if tag == "section" and a.get("id") == "faq":
            self.faq_sections.append(a)
            self._in_faq = True
            self._faq_depth = 1
        elif self._in_faq and not is_void:
            self._faq_depth += 1

        if self._in_faq:
            for k in raw_keys:
                if k.startswith("on"):
                    self.faq_inline_handlers.append(f"{tag}[{k}]")

            if tag == "details" and "faq-item" in a.get("class", "").split():
                self._current_item = {
                    "id": a.get("id", ""),
                    "faq_id": a.get("data-faq-id", ""),
                    "category": a.get("data-faq-category", ""),
                    "open": "open" in raw_keys,
                    "classes": a.get("class", "").split(),
                    "question": "",
                    "answer": "",
                }
            elif self._current_item is not None and tag == "summary":
                self._in_summary = True
                self._summary_buf = []
            elif self._current_item is not None and tag == "div" and "book-faq-answer" in a.get("class", "").split():
                self._in_answer = True
                self._answer_depth = 1
                self._answer_buf = []
            elif self._in_answer and not is_void:
                self._answer_depth += 1

    def handle_endtag(self, tag: str) -> None:
        is_void = tag in ("img", "input", "br", "hr", "source", "link", "meta")
        if self._in_heading_tag == tag and self._in_heading_id is not None:
            txt = re.sub(r"\s+", " ", "".join(self._heading_buf)).strip()
            self.heading_by_id[self._in_heading_id] = (tag, txt)
            self._in_heading_id = None
            self._in_heading_tag = None

        if tag == "script" and self._in_jsonld:
            self._in_jsonld = False
            self.jsonld_raw.append("".join(self._jsonld_buf))

        if self._in_summary and tag == "summary":
            self._in_summary = False
            if self._current_item is not None:
                self._current_item["question"] = re.sub(r"\s+", " ", "".join(self._summary_buf)).strip()

        if self._in_answer and not is_void:
            self._answer_depth -= 1
            if self._answer_depth <= 0:
                self._in_answer = False
                if self._current_item is not None:
                    self._current_item["answer"] = re.sub(r"\s+", " ", "".join(self._answer_buf)).strip()

        if self._current_item is not None and tag == "details":
            self.faq_items.append(self._current_item)
            self._current_item = None

        if self._in_faq and not is_void:
            self._faq_depth -= 1
            if self._faq_depth <= 0:
                self._in_faq = False

    def handle_data(self, data: str) -> None:
        if self._in_heading_id is not None:
            self._heading_buf.append(data)
        if self._in_jsonld:
            self._jsonld_buf.append(data)
        if self._in_summary:
            self._summary_buf.append(data)
        if self._in_answer:
            self._answer_buf.append(data)


def parse_faq_page(raw_html: str) -> BookFaqPageInspector:
    inspector = BookFaqPageInspector()
    inspector.feed(raw_html)
    inspector.close()
    return inspector


def find_faqpage_jsonld(raw_blocks: list[str]) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Parse all JSON-LD blocks and return (standalone_or_graph_FAQPage, all_flattened_nodes)."""
    all_nodes: list[dict[str, Any]] = []
    faq_node: dict[str, Any] | None = None
    for raw in raw_blocks:
        parsed = json.loads(raw)
        if isinstance(parsed, dict) and parsed.get("@type") == "FAQPage":
            faq_node = parsed
            all_nodes.append(parsed)
        elif isinstance(parsed, dict) and isinstance(parsed.get("@graph"), list):
            for node in parsed["@graph"]:
                if isinstance(node, dict):
                    all_nodes.append(node)
                    if node.get("@type") == "FAQPage" and faq_node is None:
                        faq_node = node
        elif isinstance(parsed, dict):
            all_nodes.append(parsed)
    return faq_node, all_nodes


class TestBookFaqAndJsonLd(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        res = subprocess.run(
            ["node", os.path.join(SITE_DIR, "build.mjs")],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            raise AssertionError(f"build.mjs failed:\n{res.stdout}\n{res.stderr}")

        cls.src_faq_path = os.path.join(SRC_DIR, "data", "book-faq.json")
        cls.dist_faq_path = os.path.join(DIST_DIR, "data", "book-faq.json")
        cls.en_canon_path = os.path.join(DIST_DIR, "book.html")
        cls.en_mirror_path = os.path.join(DIST_DIR, "book", "index.html")
        cls.es_canon_path = os.path.join(DIST_DIR, "es", "book.html")
        cls.es_mirror_path = os.path.join(DIST_DIR, "es", "book", "index.html")
        cls.site_faq_path = os.path.join(DIST_DIR, "faq.html")

        with open(cls.src_faq_path, "rb") as fh:
            cls.src_faq_bytes = fh.read()
        with open(cls.dist_faq_path, "rb") as fh:
            cls.dist_faq_bytes = fh.read()
        cls.faq_data = json.loads(cls.src_faq_bytes.decode("utf-8"))

        with open(cls.en_canon_path, "rb") as fh:
            cls.en_canon_bytes = fh.read()
        with open(cls.en_mirror_path, "rb") as fh:
            cls.en_mirror_bytes = fh.read()
        with open(cls.es_canon_path, "rb") as fh:
            cls.es_canon_bytes = fh.read()
        with open(cls.es_mirror_path, "rb") as fh:
            cls.es_mirror_bytes = fh.read()

        cls.en_html = cls.en_mirror_bytes.decode("utf-8")
        cls.es_html = cls.es_mirror_bytes.decode("utf-8")
        cls.en_doc = parse_faq_page(cls.en_html)
        cls.es_doc = parse_faq_page(cls.es_html)

        with open(cls.site_faq_path, encoding="utf-8") as fh:
            cls.site_faq_html = fh.read()
        cls.site_faq_text = cbs.visible_text(cls.site_faq_html)

        cls.glossary = bp.load_glossary(GLOSSARY_PATH)

    def test_01_faq_data_source_schema_parity_and_hygiene(self) -> None:
        self.assertTrue(os.path.isfile(self.src_faq_path), "Missing src/data/book-faq.json")
        self.assertTrue(os.path.isfile(self.dist_faq_path), "Missing dist/data/book-faq.json")
        self.assertEqual(self.src_faq_bytes, self.dist_faq_bytes, "dist/data/book-faq.json drifted from src")

        violations = validate_faq_dataset(self.faq_data)
        self.assertEqual([], violations, f"book-faq.json failed dataset validation: {violations}")
        self.assertGreaterEqual(len(self.faq_data["items"]), 6)
        self.assertLessEqual(len(self.faq_data["items"]), 8)

        # Ensure raw JSON text itself contains zero hidden control/invisible/homoglyph chars
        raw_text = self.src_faq_bytes.decode("utf-8")
        self.assertIsNone(CONTROL_CHAR_RE.search(raw_text))
        self.assertIsNone(INVISIBLE_OR_BIDI_RE.search(raw_text))
        self.assertIsNone(NON_LATIN_HOMOGLYPH_RE.search(raw_text))

    def test_02_rendered_html_structure_mirror_parity_and_en_es_parity(self) -> None:
        self.assertEqual(self.en_canon_bytes, self.en_mirror_bytes, "dist/book/index.html drifted from dist/book.html")
        self.assertEqual(self.es_canon_bytes, self.es_mirror_bytes, "dist/es/book/index.html drifted from dist/es/book.html")

        expected_ids = [item["id"] for item in self.faq_data["items"]]
        expected_cats = [item["category"] for item in self.faq_data["items"]]

        for lang, doc in (("en", self.en_doc), ("es", self.es_doc)):
            self.assertEqual(1, len(doc.faq_sections), f"{lang}: expected exactly one <section id='faq'>")
            sec = doc.faq_sections[0]
            self.assertEqual("faq-heading", sec.get("aria-labelledby"))
            self.assertEqual("v7.1", sec.get("data-book-faq"))
            self.assertEqual(lang, sec.get("data-faq-lang"))
            self.assertEqual([], doc.faq_inline_handlers, f"{lang}: inline JS event handlers forbidden in #faq")
            self.assertEqual([], doc.faq_inline_scripts, f"{lang}: inline executable <script> forbidden in #faq")

            self.assertEqual(len(expected_ids), len(doc.faq_items), f"{lang}: <details> FAQ count mismatch")
            self.assertEqual(expected_ids, [it["faq_id"] for it in doc.faq_items], f"{lang}: FAQ ID order mismatch")
            self.assertEqual(expected_cats, [it["category"] for it in doc.faq_items], f"{lang}: FAQ category order mismatch")
            self.assertEqual([f"faq-item-{fid}" for fid in expected_ids], [it["id"] for it in doc.faq_items])
            self.assertTrue(doc.faq_items[0]["open"], f"{lang}: first FAQ <details> should start open")
            self.assertTrue(all(not it["open"] for it in doc.faq_items[1:]), f"{lang}: subsequent FAQ <details> should start closed")

        # Direct EN/ES count & ID parity
        self.assertEqual(len(self.en_doc.faq_items), len(self.es_doc.faq_items))
        self.assertEqual(
            [it["faq_id"] for it in self.en_doc.faq_items],
            [it["faq_id"] for it in self.es_doc.faq_items],
        )

    def test_03_faqpage_jsonld_schema_validity_and_1to1_content_parity(self) -> None:
        cases = (
            ("en", f"{ORIGIN}/book.html", self.en_doc),
            ("es", f"{ORIGIN}/es/book.html", self.es_doc),
        )
        for lang, canonical, doc in cases:
            faq_ld, all_nodes = find_faqpage_jsonld(doc.jsonld_raw)
            self.assertIsNotNone(faq_ld, f"{lang}: missing FAQPage JSON-LD block")
            assert faq_ld is not None

            self.assertEqual("https://schema.org", faq_ld.get("@context"))
            self.assertEqual("FAQPage", faq_ld.get("@type"))
            self.assertEqual(f"{canonical}#faqpage", faq_ld.get("@id"))
            self.assertEqual(f"{canonical}#faq", faq_ld.get("url"))
            self.assertEqual(lang, faq_ld.get("inLanguage"))

            main_entity = faq_ld.get("mainEntity")
            self.assertIsInstance(main_entity, list)
            self.assertEqual(len(self.faq_data["items"]), len(main_entity))
            self.assertEqual(len(doc.faq_items), len(main_entity))

            for idx, src_item in enumerate(self.faq_data["items"]):
                ld_q = main_entity[idx]
                vis_item = doc.faq_items[idx]
                expected_q = src_item[lang]["question"]
                expected_a = src_item[lang]["answer"]

                self.assertEqual("Question", ld_q.get("@type"))
                self.assertEqual(f"{canonical}#faq-item-{src_item['id']}", ld_q.get("@id"))
                self.assertEqual(expected_q, ld_q.get("name"), f"{lang}[{idx}]: JSON-LD Question.name != book-faq.json")
                self.assertEqual(expected_q, vis_item["question"], f"{lang}[{idx}]: rendered <summary> != book-faq.json")

                ans = ld_q.get("acceptedAnswer")
                self.assertIsInstance(ans, dict)
                self.assertEqual("Answer", ans.get("@type"))
                self.assertEqual(expected_a, ans.get("text"), f"{lang}[{idx}]: JSON-LD Answer.text != book-faq.json")
                self.assertEqual(expected_a, vis_item["answer"], f"{lang}[{idx}]: rendered answer != book-faq.json")

            # Existing WebPage + Book schema nodes must remain intact alongside FAQPage
            node_types = {n.get("@type") for n in all_nodes}
            self.assertTrue({"WebPage", "Book", "FAQPage"}.issubset(node_types), f"{lang}: missing schema types ({node_types})")

    def test_04_canon_v7_1_positive_coverage_brand_separation_and_devnet_boundary(self) -> None:
        # 1. Verify positive Canon v7.1 requirements across EN FAQ (HTML + JSON-LD)
        en_faq_ld, _ = find_faqpage_jsonld(self.en_doc.jsonld_raw)
        assert en_faq_ld is not None
        en_blob = "\n".join(
            f"{it['question']}\n{it['answer']}" for it in self.en_doc.faq_items
        )
        en_ld_blob = json.dumps(en_faq_ld, ensure_ascii=False)

        for corpus_name, blob in (("EN HTML FAQ", en_blob), ("EN FAQPage JSON-LD", en_ld_blob)):
            for marker in (
                "15 chapters + epilogue",
                "2027",
                "$0.99",
                "$3.99",
                "Kora Vega",
                "partner",
                "Mileo Chen",
                "Made with AI",
                "human_nico",
                "captions_only",
                "zero synthetic narration",
                "10366763",
                "double opt-in",
                "unsubscribe anytime",
                "GoalWorld",
                "/faq.html",
            ):
                self.assertIn(marker, blob, f"{corpus_name} missing required Canon v7.1 fact: {marker!r}")
            self.assertRegex(
                blob,
                r"Kora\s+Vega[^.!?\n]{0,140}\bpartner\b|\bpartner\b[^.!?\n]{0,140}Kora\s+Vega",
                f"{corpus_name} must affirm Kora Vega is Mileo Chen's partner",
            )
            self.assertEqual([], scan_faq_policy_text(blob, corpus_name))

        # 2. Verify positive Canon v7.1 requirements across ES FAQ (HTML + JSON-LD)
        es_faq_ld, _ = find_faqpage_jsonld(self.es_doc.jsonld_raw)
        assert es_faq_ld is not None
        es_blob = "\n".join(
            f"{it['question']}\n{it['answer']}" for it in self.es_doc.faq_items
        )
        es_ld_blob = json.dumps(es_faq_ld, ensure_ascii=False)

        for corpus_name, blob in (("ES HTML FAQ", es_blob), ("ES FAQPage JSON-LD", es_ld_blob)):
            for marker in (
                "15 capítulos + epílogo",
                "2027",
                "$0.99",
                "$3.99",
                "Kora Vega",
                "pareja",
                "Mileo Chen",
                "Made with AI",
                "human_nico",
                "captions_only",
                "sin narración sintética",
                "10366763",
                "doble opt-in",
                "darte de baja en cualquier momento",
                "GoalWorld",
                "/faq.html",
            ):
                self.assertIn(marker, blob, f"{corpus_name} missing required Canon v7.1 fact: {marker!r}")
            self.assertRegex(
                blob,
                r"Kora\s+Vega[^.!?\n]{0,140}\bpareja\b|\bpareja\b[^.!?\n]{0,140}Kora\s+Vega",
                f"{corpus_name} must affirm Kora Vega is Mileo Chen's pareja",
            )
            self.assertEqual([], scan_faq_policy_text(blob, corpus_name))

        # 3. Spanish FAQ passes bilingual_parity.py forbidden rules, glossary lock & neutral register
        self.assertEqual([], bp._check_forbidden_es_rules("book-faq.json(es)", es_blob, self.glossary))
        _, _, gloss_hits = bp._check_glossary_compliance("book-faq.json(es)", "", es_blob, self.glossary)
        self.assertEqual([], gloss_hits, f"Spanish FAQ glossary drift: {[h.to_dict() for h in gloss_hits]}")
        self.assertEqual(
            [],
            bp._check_register_consistency("book-faq.json(es)", es_blob, self.glossary, target_register="neutral"),
        )

        # 4. Strict banned_strings passes on built EN & ES index mirrors
        self.assertEqual(0, cbs.main([self.en_mirror_path, "--strict"]))
        self.assertEqual(0, cbs.main([self.es_mirror_path, "--strict"]))

        # 5. Site-wide /faq.html (non-literary page linked from #faq) enforces Solana Devnet-only & zero mainnet/investment
        self.assertRegex(self.site_faq_text, re.compile(r"Solana\s+Devnet", re.IGNORECASE))
        self.assertRegex(self.site_faq_text, re.compile(r"zero\s+monetary\s+value|never\s+requires\s+real\s+capital", re.IGNORECASE))
        self.assertNotRegex(self.site_faq_text, re.compile(r"\bmainnet\b|\brevenue[-\s]?share\b|\bguaranteed\s+returns?\b", re.IGNORECASE))

    def test_05_anti_bypass_canon_and_obfuscation_fail_closed_probes(self) -> None:
        probes: list[tuple[str, str, str]] = [
            ("store-amazon", "Coming soon on Amazon in 2027.", "store-amazon"),
            ("store-kindle", "Read on Kindle Unlimited.", "store-kindle"),
            ("store-kdp", "Published via KDP Select.", "store-kdp"),
            ("store-kobo", "Available on Kobo eBooks.", "store-kobo"),
            ("store-apple-books", "Reserve on Apple Books.", "store-apple-books"),
            ("store-barnes-noble", "Listed at Barnes & Noble.", "store-barnes-noble"),
            ("store-audible", "Listen on Audible.", "store-audible"),
            ("store-es-retail", "Disponible en Casa del Libro.", "store-es-retail"),
            ("date-exact-en", "Launches February 8, 2027 worldwide.", "date-exact-2027"),
            ("date-exact-es", "Estreno el 8 de febrero de 2027.", "date-exact-2027"),
            ("date-exact-iso", "Target date 2027-02-08.", "date-exact-2027"),
            ("date-quarter", "Coming in Q2 2027.", "date-exact-2027"),
            ("date-stale-year", "Releasing in 2026.", "date-stale-year"),
            ("kora-sister-en", "Kora Vega is Mileo's sister in Sector 14.", "canon-kora-sister"),
            ("kora-hermana-es", "Kora Vega es la hermana de Mileo.", "canon-kora-sister"),
            ("kora-chen", "Kora Chen rescues Mileo.", "canon-kora-sister"),
            ("ai-voice-en", "Includes AI voiceover narration.", "policy-ai-voice"),
            ("ai-voice-es", "Incluye voces de IA para los avances.", "policy-ai-voice"),
            ("ai-tts", "Generated via TTS audio.", "policy-ai-voice"),
            ("mainnet", "Deploying on Solana mainnet soon.", "policy-mainnet"),
            ("investment", "A great investment opportunity with financial returns.", "policy-investment"),
            ("revenue-share", "Readers share revenue-share and staking yield.", "policy-investment"),
            ("brand-leak-literary", "Connect a Solana crypto wallet for GoalChain Devnet.", "brand-literary-leak"),
            ("wrong-chapters-en", "Contains 14 chapters and an epilogue.", "canon-wrong-chapters"),
            ("wrong-chapters-es", "Incluye 16 capítulos completos.", "canon-wrong-chapters"),
            ("wrong-price-usd", "Priced at $4.99 at launch.", "canon-wrong-price"),
            ("wrong-price-eur", "Precio de €3.99 en Europa.", "canon-wrong-price"),
            # Anti-bypass obfuscation probes (ZWSP, soft-hyphen, bidi, homoglyphs, fullwidth, control chars, diacritics)
            ("obf-zwsp-amazon", "Coming to A\u200bmazon soon.", "store-amazon"),
            ("obf-zwsp-marker", "Clean text with\u200bhidden marker.", "obfuscation-invisible-bidi"),
            ("obf-shy-kindle", "Read on Ki\u00adndle devices.", "store-kindle"),
            ("obf-bidi", "Release \u202e2027 window.", "obfuscation-invisible-bidi"),
            ("obf-cyrillic-amazon", "Coming to \u0410mazon.", "store-amazon"),
            ("obf-cyrillic-marker", "Kora \u0421hen appears.", "obfuscation-homoglyph"),
            ("obf-cyrillic-mainnet", "Running on m\u0430innet.", "policy-mainnet"),
            ("obf-greek-kobo", "Listed at \u039aobo.", "store-kobo"),
            ("obf-fullwidth-amazon", "Listed at \uff21\uff4d\uff41\uff5a\uff4f\uff4e.", "store-amazon"),
            ("obf-combining-mark", "Listed at A\u0301mazon.", "store-amazon"),
            ("obf-control-nul", "Hidden null\x00byte.", "obfuscation-control-char"),
        ]

        for label, bad_text, expected_code in probes:
            hits = scan_faq_policy_text(bad_text, label)
            codes = {h["code"] for h in hits}
            self.assertIn(expected_code, codes, f"Probe {label!r} failed to trigger {expected_code!r}; got {hits}")

        # Dataset mutation probes (duplicate id, volatile key, stray key, prototype key)
        dup_data = copy.deepcopy(self.faq_data)
        dup_data["items"][1]["id"] = dup_data["items"][0]["id"]
        self.assertIn("duplicate-id", {v["code"] for v in validate_faq_dataset(dup_data)})

        vol_data = copy.deepcopy(self.faq_data)
        vol_data["generatedAt"] = "2026-12-22T00:00:00Z"
        self.assertIn("volatile-key", {v["code"] for v in validate_faq_dataset(vol_data)})

        stray_data = copy.deepcopy(self.faq_data)
        stray_data["items"][0]["en"]["unexpected"] = "drift"
        self.assertIn("stray-key", {v["code"] for v in validate_faq_dataset(stray_data)})

        proto_data = copy.deepcopy(self.faq_data)
        proto_data["__proto__"] = {"polluted": True}
        self.assertIn("forbidden-proto-key", {v["code"] for v in validate_faq_dataset(proto_data)})

    def test_06_security_xss_script_breakout_and_build_determinism(self) -> None:
        # 1. Verify raw JSON-LD <script> blocks in built dist/book/index.html & dist/es/book/index.html
        #    contain ZERO raw <, >, &, U+2028, U+2029, or </script> breakout strings
        for label, doc in (("EN", self.en_doc), ("ES", self.es_doc)):
            self.assertTrue(doc.jsonld_raw, f"{label}: missing JSON-LD scripts")
            for idx, raw_blk in enumerate(doc.jsonld_raw):
                self.assertNotIn("</script", raw_blk.lower(), f"{label} JSON-LD[{idx}] contains </script")
                for dangerous in ("<", ">", "&", "\u2028", "\u2029"):
                    self.assertNotIn(dangerous, raw_blk, f"{label} JSON-LD[{idx}] contains unescaped {dangerous!r}")

        # 2. Verify build.mjs escaping primitives neutralize hostile XSS / </script> / Unicode separators
        build_mjs_path = os.path.join(SITE_DIR, "build.mjs")
        with open(build_mjs_path, encoding="utf-8") as fh:
            build_src = fh.read()

        # Extract pure helper block safely and test in Node.js without invoking build()
        node_probe = f"""
        const assert = require("node:assert/strict");
        const fs = require("node:fs");
        const src = fs.readFileSync({build_mjs_path!r}, "utf8");
        const start = src.indexOf("function safeJsonForScript(");
        const end = src.indexOf("function prerenderUniverse(");
        assert.ok(start > 0 && end > start, "could not locate FAQ helper block in build.mjs");
        const helperCode = src.slice(start, end);
        const fillImpl = (tpl, vars) => tpl.replace(/\\{{\\{{([A-Z_]+)\\}}\\}}/g, (all, key) => Object.hasOwn(vars, key) ? vars[key] : all);
        const fn = new Function("existsSync", "readFileSync", "fill", helperCode + `
          return {{ safeJsonForScript, escapeHtml, buildBookFaqJsonLd, renderBookFaqSection, assertSafeFaqText }};
        `);
        const helpers = fn(() => false, () => "", fillImpl);

        const hostile = '</ScRiPt><!--comment--><script>alert("xss")</script>&\\'\\u2028\\u2029';
        const esc = helpers.escapeHtml(hostile);
        assert.ok(!esc.includes("<") && !esc.includes(">") && !esc.includes('"') && !esc.includes("'"));
        assert.ok(esc.includes("&lt;/ScRiPt&gt;") && esc.includes("&amp;") && esc.includes("&quot;") && esc.includes("&#39;"));

        const fakeFaq = {{
          section: {{ en: {{ kicker: hostile, heading: hostile, lead: hostile }} }},
          items: [{{ id: "xss-test", category: "edition", en: {{ question: hostile, answer: hostile }} }}],
        }};
        const ldTag = helpers.buildBookFaqJsonLd(fakeFaq, "https://goalworld.fun/book.html", "en");
        const ldInner = ldTag.replace(/^<script type="application\\/ld\\+json">/, "").replace(/<\\/script>$/, "");
        assert.ok(!ldInner.toLowerCase().includes("</script"), "JSON-LD allowed </script breakout");
        assert.ok(!ldInner.includes("<!--") && !ldInner.includes("-->"), "JSON-LD allowed HTML comment sequence");
        for (const ch of ["<", ">", "&", "\\u2028", "\\u2029"]) {{
          assert.ok(!ldInner.includes(ch), "JSON-LD leaked unescaped char: " + JSON.stringify(ch));
        }}
        const roundTrip = JSON.parse(ldInner);
        assert.equal(roundTrip["@type"], "FAQPage");
        assert.equal(roundTrip.mainEntity[0].name, hostile);
        assert.equal(roundTrip.mainEntity[0].acceptedAnswer.text, hostile);

        const htmlSection = helpers.renderBookFaqSection(fakeFaq, "en");
        assert.ok(!htmlSection.includes("<script>alert"), "HTML renderer leaked raw <script>");
        assert.ok(htmlSection.includes("&lt;/ScRiPt&gt;&lt;!--comment--&gt;&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;"));

        // Verify assertSafeFaqText rejects ZWSP, Cyrillic homoglyph, fullwidth, control char, double space, and placeholders
        for (const bad of ["A\\u200bmazon", "\\u0410mazon", "nul\\x00byte", "bidi\\u202etest", "line\\nbreak", "two  spaces", "bad {{{{TOKEN}}}}", "\\uff21mazon"]) {{
          assert.throws(() => helpers.assertSafeFaqText(bad, "probe"));
        }}
        console.log("FAQ_SECURITY_PROBES_OK");
        """
        proc = subprocess.run(["node", "-e", node_probe], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(0, proc.returncode, f"Node XSS/security probe failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("FAQ_SECURITY_PROBES_OK", proc.stdout)

        # 3. Byte-for-byte determinism across repeated build.mjs runs & timezones
        tracked = (
            (self.en_canon_path, self.en_canon_bytes),
            (self.en_mirror_path, self.en_mirror_bytes),
            (self.es_canon_path, self.es_canon_bytes),
            (self.es_mirror_path, self.es_mirror_bytes),
            (self.dist_faq_path, self.dist_faq_bytes),
        )
        for tz in ("UTC", "Pacific/Auckland"):
            env = dict(os.environ, TZ=tz)
            r = subprocess.run(
                ["node", build_mjs_path],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, r.returncode, f"build.mjs failed under TZ={tz}:\n{r.stderr}")
            for fpath, expected_bytes in tracked:
                with open(fpath, "rb") as fh:
                    self.assertEqual(expected_bytes, fh.read(), f"{fpath} drifted across repeated build (TZ={tz})")

    def test_07_accessibility_semantics_unique_ids_and_css_print_contract(self) -> None:
        for lang, doc in (("en", self.en_doc), ("es", self.es_doc)):
            self.assertEqual(lang, doc.html_lang)

            # Unique element IDs across the whole page
            id_set = set(doc.ids)
            dups = sorted({i for i in doc.ids if doc.ids.count(i) > 1})
            self.assertEqual([], dups, f"{lang}: duplicate element IDs detected: {dups}")

            # Every ARIA & label[for] ID reference resolves cleanly
            broken_aria = [r for r in doc.aria_refs if r[1] not in id_set]
            broken_labels = [f for f in doc.label_fors if f not in id_set]
            self.assertEqual([], broken_aria, f"{lang}: broken ARIA ID references: {broken_aria}")
            self.assertEqual([], broken_labels, f"{lang}: broken label[for] references: {broken_labels}")
            self.assertEqual([], doc.positive_tabindex, f"{lang}: positive tabindex forbidden")

            # #faq aria-labelledby resolves to non-empty <h2 id="faq-heading">
            self.assertIn("faq-heading", doc.heading_by_id, f"{lang}: missing heading id='faq-heading'")
            h_tag, h_text = doc.heading_by_id["faq-heading"]
            self.assertEqual("h2", h_tag, f"{lang}: #faq-heading must be <h2>")
            self.assertTrue(len(h_text) >= 10, f"{lang}: #faq-heading text too short: {h_text!r}")

            # Every <summary> label and answer body is non-empty
            for item in doc.faq_items:
                self.assertTrue(item["question"], f"{lang}: empty <summary> on {item['faq_id']}")
                self.assertTrue(item["answer"], f"{lang}: empty answer on {item['faq_id']}")

            # Valid heading outline (single h1, zero skipped heading levels)
            self.assertEqual(1, doc.heading_levels.count(1), f"{lang}: expected exactly 1 <h1>")
            for prev, curr in zip(doc.heading_levels, doc.heading_levels[1:]):
                self.assertLessEqual(curr - prev, 1, f"{lang}: skipped heading level h{prev} -> h{curr}")

        # Verify screen CSS and print-dossier CSS rules for book FAQ
        with open(os.path.join(DIST_DIR, "assets", "css", "site.css"), encoding="utf-8") as fh:
            site_css = fh.read()
        with open(os.path.join(DIST_DIR, "assets", "css", "print-dossier.css"), encoding="utf-8") as fh:
            print_css = fh.read()

        for marker in (
            ".book-faq-item",
            ".book-faq-summary",
            ".book-faq-summary::marker",
            ".book-faq-summary::after",
            "flex-shrink: 0;",
            ".book-faq-summary:focus-visible",
            "outline: 3px solid var(--green);",
            "@media (forced-colors: active)",
            ".book-faq-item[open] > :not(summary)",
            "min-height: 44px;",
            "scroll-margin-top: 7.75rem;",
        ):
            self.assertIn(marker, site_css, f"site.css missing FAQ style rule: {marker!r}")

        self.assertEqual(print_css.count("{"), print_css.count("}"), "Unbalanced braces in print-dossier.css")
        for print_marker in (
            "details.book-faq-item::details-content",
            "details.book-faq-item > :not(summary)",
            "block-size: auto !important;",
            "height: auto !important;",
            ".book-faq-list,",
            ".book-faq-summary::marker",
            "min-height: 0 !important;",
            ".book-faq-item,",
        ):
            self.assertIn(print_marker, print_css, f"print-dossier.css missing print FAQ rule: {print_marker!r}")

        # Verify localized accessible footer link group landmarks on EN & ES built HTML
        self.assertIn('class="btn-row book-faq-footer" role="group" aria-label="Related reading and press links"', self.en_html)
        self.assertIn('class="btn-row book-faq-footer" role="group" aria-label="Enlaces relacionados de lectura y prensa"', self.es_html)

    def test_08_build_mjs_schema_parity_prototype_and_entity_hardening(self) -> None:
        """Regression test exercising build.mjs validators, renderers, entity decoder, and HTML extractor."""
        build_mjs_path = os.path.join(SITE_DIR, "build.mjs")
        faq_json_path = self.src_faq_path
        en_html_path = self.en_canon_path

        node_probe = f"""
        const assert = require("node:assert/strict");
        const fs = require("node:fs");
        const src = fs.readFileSync({build_mjs_path!r}, "utf8");
        const start = src.indexOf("function safeJsonForScript(");
        const end = src.indexOf("function prerenderUniverse(");
        assert.ok(start > 0 && end > start, "missing FAQ helper block in build.mjs");
        const helperCode = src.slice(start, end);
        const fillImpl = (tpl, vars) => tpl.replace(/\\{{\\{{([A-Z_]+)\\}}\\}}/g, (all, key) => Object.hasOwn(vars, key) ? vars[key] : all);
        const fn = new Function("existsSync", "readFileSync", "fill", helperCode + `
          return {{
            safeJsonForScript,
            escapeHtml,
            foldCanonPolicyText,
            assertSafeFaqText,
            parseBookFaqJsonSafe,
            validateBookFaqData,
            assertBookFaqCanonCompliance,
            loadAndValidateBookFaq,
            buildBookFaqJsonLd,
            renderBookFaqSection,
            prerenderBookFaq,
            decodeEntities,
            plainText,
            extractBookFaqs,
          }};
        `);
        const H = fn(fs.existsSync, fs.readFileSync, fillImpl);

        // 1. Real book-faq.json loads into null-prototype canonical objects
        const valid = H.loadAndValidateBookFaq({faq_json_path!r});
        assert.equal(Object.getPrototypeOf(valid), null);
        assert.equal(Object.getPrototypeOf(valid.section), null);
        assert.equal(Object.getPrototypeOf(valid.categories), null);
        assert.equal(Object.getPrototypeOf(valid.items[0]), null);
        assert.equal(Object.getPrototypeOf(valid.items[0].en), null);

        // 2. safeJsonForScript rejects undefined and neutralizes all script/comment breakouts
        assert.throws(() => H.safeJsonForScript(undefined));
        const escaped = H.safeJsonForScript({{ s: "</ScRiPt><!--x-->&\\u2028\\u2029" }});
        assert.ok(!/[<>&\\u2028\\u2029]|<\\/script|<!--|-->/i.test(escaped));

        // 3. Prototype pollution defense in parseBookFaqJsonSafe & validateBookFaqData
        assert.throws(() => H.parseBookFaqJsonSafe('{{"__proto__":{{"polluted":true}}}}'), /prototype/i);
        assert.throws(() => H.parseBookFaqJsonSafe('{{"constructor":{{"polluted":true}}}}'), /prototype/i);
        assert.throws(() => H.parseBookFaqJsonSafe('{{"a":{{"prototype":1}}}}'), /prototype/i);
        assert.equal(({{}}).polluted, undefined);

        const cloneValid = () => JSON.parse(fs.readFileSync({faq_json_path!r}, "utf8"));

        // 4. Stray / unknown fields, volatile keys, non-string canonVersion, duplicate IDs, untranslated drift
        const badSchemaMutations = [
          ["root-stray", (d) => {{ d.extraField = "nope"; }}],
          ["root-volatile", (d) => {{ d.generatedAt = "2026-12-22T00:00:00Z"; }}],
          ["canon-number", (d) => {{ d.canonVersion = 7.1; }}],
          ["section-stray", (d) => {{ d.section.fr = d.section.en; }}],
          ["section-en-stray", (d) => {{ d.section.en.subtitle = "extra"; }}],
          ["section-untranslated", (d) => {{ d.section.es.heading = d.section.en.heading; }}],
          ["category-stray", (d) => {{ d.categories.edition.fr = "Edition"; }}],
          ["category-empty", (d) => {{ d.categories = {{}}; }}],
          ["category-untranslated", (d) => {{ d.categories.pricing.es = d.categories.pricing.en; }}],
          ["item-stray", (d) => {{ d.items[0].priority = 1; }}],
          ["item-en-stray", (d) => {{ d.items[0].en.hint = "extra"; }}],
          ["item-es-missing", (d) => {{ delete d.items[0].es; }}],
          ["item-duplicate-id", (d) => {{ d.items[1].id = d.items[0].id; }}],
          ["item-proto-id", (d) => {{ d.items[0].id = "constructor"; }}],
          ["item-unknown-category", (d) => {{ d.items[0].category = "nonexistent"; }}],
          ["item-too-few", (d) => {{ d.items = d.items.slice(0, 5); }}],
          ["item-too-many", (d) => {{ d.items.push({{ ...d.items[0], id: "ninth-item" }}); }}],
          ["item-untranslated-q", (d) => {{ d.items[0].es.question = d.items[0].en.question; }}],
          ["item-untranslated-a", (d) => {{ d.items[0].es.answer = d.items[0].en.answer; }}],
          ["item-c1-control", (d) => {{ d.items[0].en.answer += "\\u0085"; }}],
          ["item-template-token", (d) => {{ d.items[0].en.answer += " {{{{TITLE}}}}"; }}],
        ];
        for (const [name, mutate] of badSchemaMutations) {{
          const data = cloneValid();
          mutate(data);
          assert.throws(() => H.validateBookFaqData(data), "validateBookFaqData failed to reject " + name);
        }}

        // 5. buildBookFaqJsonLd & renderBookFaqSection lang/canonical/id validation
        for (const badLang of ["fr", "toString", "__proto__", "constructor", ""]) {{
          assert.throws(() => H.buildBookFaqJsonLd(valid, "https://goalworld.fun/book.html", badLang));
          assert.throws(() => H.renderBookFaqSection(valid, badLang));
        }}
        for (const badUrl of ["https://evil.example/book.html", "http://goalworld.fun/book.html", "javascript:alert(1)", "https://goalworld.fun/book.html#x"]) {{
          assert.throws(() => H.buildBookFaqJsonLd(valid, badUrl, "en"));
        }}

        // 6. prerenderBookFaq fails closed on missing or duplicate placeholders
        assert.throws(() => H.prerenderBookFaq("{{{{BOOK_FAQ_SECTION}}}}", valid, "https://goalworld.fun/book.html", "en", "book"));
        assert.throws(() => H.prerenderBookFaq("{{{{BOOK_FAQ_JSONLD}}}}{{{{BOOK_FAQ_SECTION}}}}{{{{BOOK_FAQ_SECTION}}}}", valid, "https://goalworld.fun/book.html", "en", "book"));
        assert.throws(() => H.prerenderBookFaq("{{{{BOOK_FAQ_JSONLD}}}}{{{{BOOK_FAQ_JSONLD}}}}{{{{BOOK_FAQ_SECTION}}}}", valid, "https://goalworld.fun/book.html", "en", "book"));

        // 7. decodeEntities prototype safety, code-point bounds, and no double-decoding
        assert.equal(H.decodeEntities("&toString;&constructor;&hasOwnProperty;"), "&toString;&constructor;&hasOwnProperty;");
        assert.equal(H.decodeEntities("&#999999999;&#x110000;"), "&#999999999;&#x110000;");
        assert.equal(H.decodeEntities("&#38;lt;&amp;quot;"), "&lt;&quot;");
        assert.equal(H.decodeEntities("&lt;a &amp; b&gt; &#39;ok&#39;"), "<a & b> 'ok'");

        // 8. extractBookFaqs validates real built HTML and rejects raw HTML injection / drift
        const builtEn = fs.readFileSync({en_html_path!r}, "utf8");
        const extracted = H.extractBookFaqs(builtEn);
        assert.equal(extracted.length, valid.items.length);
        assert.throws(
          () => H.extractBookFaqs('<section id="faq"><details class="faq-item book-faq-item" id="faq-item-ab" data-faq-id="ab"><summary class="book-faq-summary"><b>raw</b></summary><div class="book-faq-answer"><p>ok</p></div></details></section>'),
          /raw HTML/i
        );
        assert.throws(
          () => H.extractBookFaqs('<section id="faq"><details class="faq-item book-faq-item" id="faq-item-ab" data-faq-id="ab"><summary class="book-faq-summary">ok</summary><div class="book-faq-answer"><p><script>alert(1)</script></p></div></details></section>'),
          /raw HTML/i
        );
        assert.throws(
          () => H.extractBookFaqs('<section id="faq"><details class="faq-item book-faq-item" id="faq-item-wrong" data-faq-id="ab"><summary class="book-faq-summary">ok</summary><div class="book-faq-answer"><p>ok</p></div></details></section>'),
          /id mismatch/i
        );
        assert.throws(
          () => H.extractBookFaqs('<section id="faq"><details class="faq-item book-faq-item" id="faq-item-ab" data-faq-id="ab"><summary class="book-faq-summary">ok</summary><div class="book-faq-answer"><p>ok</p></div></details><details><summary>rogue</summary><p>x</p></details></section>'),
          /matched 1 strict FAQ items out of 2/i
        );
        console.log("BUILD_MJS_HARDENING_OK");
        """
        proc = subprocess.run(["node", "-e", node_probe], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(0, proc.returncode, f"Node build.mjs hardening probe failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("BUILD_MJS_HARDENING_OK", proc.stdout)

    def test_09_build_mjs_canon_v7_1_drift_guards_fail_closed(self) -> None:
        """Verify build.mjs itself rejects every Canon v7.1, store, date, voice, Kit, investment, brand & obfuscation drift."""
        build_mjs_path = os.path.join(SITE_DIR, "build.mjs")
        faq_json_path = self.src_faq_path

        node_probe = f"""
        const assert = require("node:assert/strict");
        const fs = require("node:fs");
        const src = fs.readFileSync({build_mjs_path!r}, "utf8");
        const start = src.indexOf("function safeJsonForScript(");
        const end = src.indexOf("function prerenderUniverse(");
        const helperCode = src.slice(start, end);
        const fillImpl = (tpl, vars) => tpl.replace(/\\{{\\{{([A-Z_]+)\\}}\\}}/g, (all, key) => Object.hasOwn(vars, key) ? vars[key] : all);
        const fn = new Function("existsSync", "readFileSync", "fill", helperCode + `
          return {{ validateBookFaqData, assertBookFaqTextClean, foldCanonPolicyText }};
        `);
        const H = fn(fs.existsSync, fs.readFileSync, fillImpl);
        const cloneValid = () => JSON.parse(fs.readFileSync({faq_json_path!r}, "utf8"));

        // Negative drift mutations appended into EN or ES answers must fail validateBookFaqData
        const driftProbes = [
          ["store-amazon", "en", "Available on Amazon soon."],
          ["store-kindle", "en", "Read on Kindle."],
          ["store-kdp", "en", "Distributed via KDP."],
          ["store-kobo", "en", "Listed on Kobo."],
          ["store-apple-books", "en", "Listed on Apple Books."],
          ["store-ibooks", "en", "Listed on iBooks."],
          ["store-bn", "en", "Listed at B&N."],
          ["store-waterstones", "en", "Listed at Waterstones."],
          ["store-es-retail", "es", "Disponible en Casa del Libro."],
          ["claim-preorder", "en", "Open for pre-order now."],
          ["date-month-day", "en", "Launches February 8, 2027."],
          ["date-es-day", "es", "Estreno el 8 de febrero de 2027."],
          ["date-iso", "en", "Target 2027-02-08."],
          ["date-slash", "en", "Target 02/08/2027."],
          ["date-quarter", "en", "Target Q2 2027."],
          ["date-season", "en", "Target Spring 2027."],
          ["date-early", "en", "Target early 2027."],
          ["date-es-finales", "es", "Estreno a finales de 2027."],
          ["date-stale-2026", "en", "Releasing in 2026."],
          ["kora-sister-en", "en", "Kora Vega is Mileo's sister."],
          ["kora-hermana-es", "es", "Kora Vega es la hermana de Mileo."],
          ["kora-chen", "en", "Kora Chen joins Mileo."],
          ["neo-veridia", "en", "Set in Neo-Veridia."],
          ["eli-roth", "en", "Engineered by Eli Roth."],
          ["wrong-chapters-en", "en", "Contains 14 chapters total."],
          ["wrong-chapters-word", "en", "Contains sixteen chapters."],
          ["wrong-chapters-es", "es", "Incluye 16 capítulos."],
          ["wrong-price-usd", "en", "Special $4.99 offer."],
          ["wrong-price-eur", "es", "Precio de €3.99."],
          ["kit-wrong-form-en", "en", "Join via Kit form 99999999."],
          ["kit-wrong-url", "en", "Submit to https://app.kit.com/forms/99999999/subscriptions."],
          ["kit-wrong-form-es", "es", "Formulario de Kit 99999999."],
          ["ai-voice-en", "en", "Includes AI voiceover narration."],
          ["ai-voice-synth", "en", "Features synthetic voice tracks."],
          ["ai-voice-clone", "en", "Uses voice cloning tools."],
          ["ai-voice-es", "es", "Incluye voces de IA."],
          ["ai-tts-es", "es", "Audio texto a voz."],
          ["mainnet", "en", "Live on mainnet."],
          ["investment-en", "en", "Great investment with financial returns."],
          ["revenue-share", "en", "Includes revenue-share rewards."],
          ["investment-es", "es", "Promete retornos financieros e inversión."],
          ["brand-solana", "en", "Built on Solana Devnet."],
          ["brand-goalchain", "es", "Conectado a GoalChain y criptomonedas."],
          ["obf-zwsp", "en", "Coming to A\\u200bmazon."],
          ["obf-cyrillic", "en", "Coming to \\u0410mazon."],
          ["obf-greek", "en", "Coming to \\u039aobo."],
          ["obf-fullwidth", "en", "Coming to \\uff21\\uff4d\\uff41\\uff5a\\uff4f\\uff4e."],
        ];
        for (const [label, lang, snippet] of driftProbes) {{
          const data = cloneValid();
          data.items[0][lang].answer = data.items[0][lang].answer + " " + snippet;
          assert.throws(() => H.validateBookFaqData(data), "build.mjs validateBookFaqData failed to reject " + label);
        }}

        // Direct NFKC/homoglyph/ZWSP folding tests on assertBookFaqTextClean
        for (const [label, obf] of [
          ["zwsp-amazon", "Listed on A\\u200bmazon"],
          ["cyrillic-amazon", "Listed on \\u0410mazon"],
          ["cyrillic-mainnet", "Running on m\\u0430innet"],
          ["greek-kobo", "Listed on \\u039aobo"],
          ["fullwidth-kindle", "Read on \\uff2b\\uff49\\uff4e\\uff44\\uff4c\\uff45"],
        ]) {{
          assert.throws(() => H.assertBookFaqTextClean(obf, label), "assertBookFaqTextClean failed to reject " + label);
        }}

        // Positive Canon v7.1 anchor removal must fail closed
        const positiveRemovals = [
          ["missing-15-chapters-en", (d) => {{ d.items[0].en.answer = d.items[0].en.answer.replace("15 chapters + epilogue", "a full novel"); }}],
          ["missing-15-chapters-es", (d) => {{ d.items[0].es.answer = d.items[0].es.answer.replace("15 capítulos + epílogo", "una novela completa"); }}],
          ["missing-price-099-en", (d) => {{ d.items[2].en.answer = d.items[2].en.answer.replace("$0.99", "launch discount"); }}],
          ["missing-kora-partner-en", (d) => {{ d.items[3].en.answer = d.items[3].en.answer.replace("partner", "ally"); }}],
          ["missing-kora-pareja-es", (d) => {{ d.items[3].es.answer = d.items[3].es.answer.replace("pareja", "aliada"); }}],
          ["missing-made-with-ai-en", (d) => {{ d.items.forEach((it) => {{ it.en.answer = it.en.answer.replaceAll("Made with AI", "AI-assisted"); }}); }}],
          ["missing-human-nico-es", (d) => {{ d.items[4].es.answer = d.items[4].es.answer.replace("human_nico", "voz"); }}],
          ["missing-kit-10366763-en", (d) => {{ d.items[5].en.answer = d.items[5].en.answer.replace("10366763", "official"); }}],
        ];
        for (const [label, mutate] of positiveRemovals) {{
          const data = cloneValid();
          mutate(data);
          assert.throws(() => H.validateBookFaqData(data), "build.mjs validateBookFaqData failed to catch " + label);
        }}
        console.log("BUILD_MJS_CANON_GUARDS_OK");
        """
        proc = subprocess.run(["node", "-e", node_probe], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(0, proc.returncode, f"Node build.mjs Canon guards probe failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("BUILD_MJS_CANON_GUARDS_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
