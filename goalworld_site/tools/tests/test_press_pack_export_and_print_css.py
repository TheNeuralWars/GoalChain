"""Unit & contract tests for Bilingual Press-Room Machine-Readable JSON Exports
(dist/press-pack-en.json & dist/press-pack-es.json) and Print-Ready Dossier CSS
(assets/css/print-dossier.css).

Verifies:
  1. Both dist/press-pack-en.json and dist/press-pack-es.json exist, parse as valid UTF-8
     JSON with lexicographically sorted keys, contain zero volatile timestamps, and are
     byte-for-byte deterministic across repeated `node goalworld_site/build.mjs` runs.
  2. Complete schema & recursive EN/ES parity (matching keys, valid lang, canonicalUrl,
     alternateUrls, Kit form 10366763 allowlisted endpoint, verified Canon v7.1 quotes
     sourced verbatim from book-quotes.js, characters sourced from universe-canon.json /
     press-metadata.json / dossier-snippets.json, and all same-origin links resolving in dist/).
  3. Strict Canon v7.1 & policy invariants on both EN and ES JSON exports:
     - 15 chapters + epilogue / 15 capítulos + epílogo
     - $0.99 launch week / $3.99 regular (USD only)
     - "2027" launch window ONLY (zero exact launch dates, zero stale 2025/2026 launch years)
     - Zero store/marketplace names (Amazon, Kindle, KDP, Kobo, Apple Books, Barnes & Noble, etc.)
     - Kora Vega explicitly Mileo Chen's partner / pareja (never sister / hermana / Kora Chen)
     - Honest "Made with AI" disclosure & zero AI voices / TTS
     - Zero investment, financial-return, mainnet, or cross-brand crypto/token/GoalChain leaks
     - Spanish export passes bilingual_parity.py forbidden rules, glossary lock & neutral register
  4. Fail-closed negative mutation probes proving validate_press_pack() rejects drift across
     every Canon v7.1, store, date, Kora-relationship, AI-voice, investment/mainnet, and Kit rule.
  5. Link presence on built press.html, dossier.html, book.html, es/book.html (+ extensionless
     mirrors), language-matched link ordering, accessible labels, valid JSON-LD, intact
     head hreflang parity, and print-only Canon v7.1 + "Made with AI" masthead/colophon notes.
  6. Print stylesheet (print-dossier.css) existence, media="print" link in built HTML,
     balanced CSS syntax, @page margins, @media print black-on-white typography, chrome hiding,
     break-inside: avoid on cards/quotes/fact tables, orphans: 3; widows: 3, and safe URL
     expansion without leaking raw hash/JS/data URLs.
  7. Vercel output assembly compatibility (no root docs/*.json filename collision).

Run:
  python3 -m unittest discover -s goalworld_site/tools/tests -p 'test_press_pack_export_and_print_css.py' -v
"""

from __future__ import annotations

import copy
import hashlib
import html as html_lib
import json
import os
import re
import subprocess
import sys
import unittest
import urllib.parse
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
import living_canon_compiler as lcc  # noqa: E402

ORIGIN = "https://goalworld.fun"
KIT_FORM_ID = "10366763"
KIT_UID = "27c86ced0b"
KIT_ENDPOINT = f"https://app.kit.com/forms/{KIT_FORM_ID}/subscriptions"

REQUIRED_TOP_LEVEL_KEYS = frozenset(
    {
        "schemaVersion",
        "canonVersion",
        "lang",
        "canonicalUrl",
        "alternateUrls",
        "pressSummary",
        "keyFacts",
        "canonCharacters",
        "approvedQuotes",
        "aiDisclosure",
        "waitlist",
        "links",
        "sourceCanonFiles",
    }
)

EXPECTED_CHARACTER_IDS = [
    "mileo-chen",
    "kora-vega",
    "sierra-catalano",
    "darius-thorne",
    "the-architect",
    "owen-roth",
]

EXPECTED_QUOTE_IDS = [
    "grief-receipt",
    "copper-taste",
    "emma-lockhart",
    "158th-leaf",
    "neo-citania-rain",
]

FORBIDDEN_STORE_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("store-amazon", re.compile(r"\bAmazon\b", re.IGNORECASE), "Banned store name: Amazon"),
    ("store-kindle", re.compile(r"\bKindle\b", re.IGNORECASE), "Banned store name: Kindle"),
    ("store-kdp", re.compile(r"\bKDP\b", re.IGNORECASE), "Banned store/program name: KDP"),
    ("store-kobo", re.compile(r"\bKobo\b", re.IGNORECASE), "Banned store name: Kobo"),
    ("store-apple-books", re.compile(r"\bApple\s+Books\b", re.IGNORECASE), "Banned store name: Apple Books"),
    ("store-barnes-noble", re.compile(r"\bBarnes\s*(?:&|and)\s*Noble\b|\bB\s*&\s*N\b", re.IGNORECASE), "Banned store name: Barnes & Noble"),
    ("store-audible", re.compile(r"\bAudible\b", re.IGNORECASE), "Banned store name: Audible"),
    ("store-gumroad", re.compile(r"\bGumroad\b", re.IGNORECASE), "Banned store name: Gumroad"),
    ("store-ingramspark", re.compile(r"\bIngramSpark\b", re.IGNORECASE), "Banned distributor: IngramSpark"),
    ("store-draft2digital", re.compile(r"\bDraft2Digital\b", re.IGNORECASE), "Banned distributor: Draft2Digital"),
    ("store-google-play-books", re.compile(r"\bGoogle\s+Play\s+Books\b", re.IGNORECASE), "Banned store name: Google Play Books"),
    ("store-smashwords", re.compile(r"\bSmashwords\b", re.IGNORECASE), "Banned store name: Smashwords"),
    ("store-es-retail", re.compile(r"\b(?:Casa\s+del\s+Libro|Buscalibre|Mercado\s+Libre)\b", re.IGNORECASE), "Banned Spanish retail store"),
    ("claim-preorder", re.compile(r"\bpre[-\s]?orders?\b|\bpre[-\s]?ventas?\b|\bprerreservas?\b", re.IGNORECASE), "Banned pre-order claim"),
    ("claim-available-now", re.compile(r"\bavailable\s+(?:now|today)\b|\bout\s+now\b|\bya\s+disponible\b|\bdisponible\s+(?:ya|ahora|hoy)\b", re.IGNORECASE), "Banned available-now claim"),
)

FORBIDDEN_EXACT_DATE_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "date-month-day-2027",
        re.compile(
            r"\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+2027\b"
            r"|\b\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?,?\s+2027\b"
            r"|\b\d{1,2}\s+de\s+(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|sep?tiembre|octubre|noviembre|diciembre)(?:\s+de(?:l)?)?\s+2027\b",
            re.IGNORECASE,
        ),
        "Exact 2027 launch date forbidden (must be '2027' only)",
    ),
    (
        "date-iso-2027",
        re.compile(r"\b2027-(?:0[1-9]|1[0-2])(?:-(?:0[1-9]|[12]\d|3[01]))?\b"),
        "Exact ISO 2027 launch date forbidden",
    ),
    (
        "date-quarter-month-2027",
        re.compile(
            r"\b(?:Q|T)[1-4]\s*(?:of\s+|de\s+)?2027\b"
            r"|\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?|spring|summer|fall|autumn|winter)\.?\s+(?:of\s+)?2027\b"
            r"|\b(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|sep?tiembre|octubre|noviembre|diciembre|primavera|verano|oto[ñn]o|invierno)\s+(?:de\s+|del\s+)?2027\b",
            re.IGNORECASE,
        ),
        "Month/quarter/season 2027 narrowing forbidden",
    ),
    (
        "date-stale-launch-year",
        re.compile(
            r"\b(?:releas(?:e|es|ing)|launch(?:es|ing)?|coming|publish(?:ed|ing)?|waitlist|lanzamiento|estreno)[^.!?\n]{0,45}\b202[56]\b"
            r"|\b202[56]\b[^.!?\n]{0,35}\b(?:release|launch|waitlist|lanzamiento|estreno)\b",
            re.IGNORECASE,
        ),
        "Stale 2025/2026 launch claim forbidden",
    ),
)

FORBIDDEN_INVESTMENT_AND_BRAND_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("policy-mainnet", re.compile(r"\bmainnet\b", re.IGNORECASE), "Mainnet claim forbidden"),
    ("policy-investment", re.compile(r"\binvest(?:ment|ors?|ing)?\b|\bfinancial\s+returns?\b|\bguaranteed\s+returns?\b|\brevenue[-\s]?share\b|\bROI\b|\bprofit\s+share\b|\bdividend\b", re.IGNORECASE), "Investment or financial-return language forbidden"),
    ("policy-defi-tokenomics", re.compile(r"\byield\b|\bstaking\b|\bbuyback\b|\bplay[-\s]?to[-\s]?earn\b|\bairdrops?\b|\bDeFi\b|\btokenomics\b|\bUSDC\s+royalties\b|\bzero\s+value\s+loss\b|\binfinity\s+burn\b", re.IGNORECASE), "Financial/DeFi/tokenomics claim forbidden"),
    ("brand-goalchain", re.compile(r"\bGoal[\s\-_.]?Chain\b", re.IGNORECASE), "GoalChain brand leak on literary press export"),
    ("brand-solana", re.compile(r"\bSolana\b", re.IGNORECASE), "Solana brand leak on literary press export"),
    ("brand-crypto", re.compile(r"\bcrypto(?:currenc(?:y|ies)|s)?\b|\bcripto(?:monedas?|activos?|divisas?|s)?\b|\bblockchain\b|\bweb\s*3\b|\bon-?chain\b|\bNFTs?\b|\btokens?\b|\bwallets?\b|\bMatchday\b|\bDevnet\b|play\.goalworld\.fun", re.IGNORECASE), "Cross-brand crypto/game leak on literary press export"),
)

FORBIDDEN_CANON_AND_VOICE_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("canon-neo-veridia", re.compile(r"\bNeo[\s\-_.]*Veridia\b", re.IGNORECASE), "Pre-v7 city name Neo-Veridia"),
    ("canon-void-voice", re.compile(r"Voice\s+of\s+the\s+Void|Voz\s+del\s+Vac[ií]o", re.IGNORECASE), "Non-canon phrase Voice of the Void"),
    ("canon-eli-roth", re.compile(r"\bEli\s+Roth\b", re.IGNORECASE), "Wrong character name Eli Roth (canon is Owen Roth)"),
    (
        "canon-kora-sister",
        re.compile(
            r"\bKora(?:\s+Vega)?\b[^.!?\n]{0,120}\b(?:sisters?|siblings?|hermanas?|hermanos?|hermanitas?)\b"
            r"|\b(?:sisters?|siblings?|hermanas?|hermanos?|hermanitas?)\b[^.!?\n]{0,120}\bKora\b"
            r"|\bMileo(?:\s+Chen)?['’]s\s+(?:(?:little|younger|older|big|twin)\s+)?(?:sister|sibling)\b"
            r"|\bherman[ao](?:\s+(?:menor|mayor|peque[ñn][ao]|gemel[ao]))?\s+de\s+Mileo\b"
            r"|\bKora[\s\-_.]*Chen\b",
            re.IGNORECASE,
        ),
        "Kora Vega is Mileo Chen's partner/pareja, NEVER sister/hermana/Kora Chen",
    ),
    (
        "policy-ai-voices",
        re.compile(r"\bAI\s+voices?\b|\bAI\s+voiceover\b|\bsynthetic\s+voice(?:over)?\b|\bvoces?\s+(?:de\s+|con\s+)?IA\b|\bTTS\b|text[-\s]to[-\s]speech", re.IGNORECASE),
        "AI voice / TTS forbidden",
    ),
    (
        "canon-wrong-chapter-count",
        re.compile(
            r"\b(?:(?:[2-9]|1[0-4]|1[6-9]|[2-9]\d)[ \t]+chapters\b"
            r"|(?:two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|sixteen|seventeen|eighteen|nineteen|twenty)[ \t]+chapters\b"
            r"|(?:[2-9]|1[0-4]|1[6-9]|[2-9]\d)[ \t]+cap[ií]tulos\b)",
            re.IGNORECASE,
        ),
        "Book 1 structure must be strictly 15 chapters + epilogue",
    ),
    (
        "canon-wrong-price",
        re.compile(
            r"[€£][ \t]?\d+(?:[.,]\d{1,2})?"
            r"|\$[ \t]?(?!0\.99\b|3\.99\b)\d+(?:[.,]\d{1,3})?"
            r"|\b(?:US\$|USD)[ \t]*(?!0\.99\b|3\.99\b)\d+(?:[.,]\d{1,3})?"
            r"|(?<![\d.,])(?!0\.99\b|3\.99\b)\d+(?:[.,]\d{1,2})?[ \t]?(?:USD|EUR|GBP|dollars?|d[oó]lares?|euros?)\b",
            re.IGNORECASE,
        ),
        "Only canonical USD pricing ($0.99 launch week / $3.99 regular) is allowed",
    ),
)


def _schema_signature(obj: Any) -> Any:
    """Return recursive key/type signature across all array items so EN/ES parity cannot drift."""
    if isinstance(obj, dict):
        return {k: _schema_signature(v) for k, v in sorted(obj.items())}
    if isinstance(obj, list):
        return [_schema_signature(item) for item in obj]
    if obj is None:
        return "null"
    return type(obj).__name__


def validate_press_pack(payload: Mapping[str, Any], expected_lang: str) -> list[dict[str, str]]:
    """Fail-closed Canon v7.1, schema, Kit, AI-disclosure, and policy validator for press-pack-*.json."""
    violations: list[dict[str, str]] = []
    if not isinstance(payload, Mapping):
        return [{"code": "root-type", "reason": "Root payload must be a JSON object"}]

    missing_top = sorted(REQUIRED_TOP_LEVEL_KEYS - set(payload.keys()))
    if missing_top:
        violations.append({"code": "missing-top-keys", "reason": f"Missing required keys: {missing_top}"})

    # Flat text scan (decoded JSON strings, Unicode normalized & accent-folded)
    blob = lcc.json_text_blob(payload)
    norm = lcc.normalize_for_scan(html_lib.unescape(blob))
    stripped = lcc.strip_combining_marks(norm)
    variants = [norm] if stripped == norm else [norm, stripped]

    all_rules = (
        FORBIDDEN_STORE_RULES
        + FORBIDDEN_EXACT_DATE_RULES
        + FORBIDDEN_INVESTMENT_AND_BRAND_RULES
        + FORBIDDEN_CANON_AND_VOICE_RULES
    )
    seen: set[tuple[str, str]] = set()
    for variant in variants:
        for code, rx, reason in all_rules:
            for m in rx.finditer(variant):
                key = (code, m.group(0).lower())
                if key not in seen:
                    seen.add(key)
                    violations.append({"code": code, "match": m.group(0), "reason": reason})

    # Language & URLs
    if payload.get("lang") != expected_lang:
        violations.append({"code": "lang-mismatch", "reason": f"Expected lang={expected_lang!r}, got {payload.get('lang')!r}"})
    expected_canonical = f"{ORIGIN}/press-pack-{expected_lang}.json"
    if payload.get("canonicalUrl") != expected_canonical:
        violations.append({"code": "canonical-url", "reason": f"Expected canonicalUrl={expected_canonical!r}, got {payload.get('canonicalUrl')!r}"})
    alt = payload.get("alternateUrls") if isinstance(payload.get("alternateUrls"), Mapping) else {}
    if (
        alt.get("en") != f"{ORIGIN}/press-pack-en.json"
        or alt.get("es") != f"{ORIGIN}/press-pack-es.json"
        or alt.get("x-default") != f"{ORIGIN}/press-pack-en.json"
    ):
        violations.append({"code": "alternate-urls", "reason": f"Invalid alternateUrls: {dict(alt)}"})

    # Key facts (Canon v7.1)
    kf = payload.get("keyFacts") if isinstance(payload.get("keyFacts"), Mapping) else {}
    if isinstance(kf.get("chapters"), bool) or kf.get("chapters") != 15:
        violations.append({"code": "chapters-count", "reason": f"Expected chapters=15, got {kf.get('chapters')!r}"})
    if kf.get("hasEpilogue") is not True:
        violations.append({"code": "epilogue-missing", "reason": "Expected hasEpilogue=true"})
    expected_struct = "15 chapters + epilogue" if expected_lang == "en" else "15 capítulos + epílogo"
    if kf.get("structure") != expected_struct:
        violations.append({"code": "structure-mismatch", "reason": f"Expected structure={expected_struct!r}, got {kf.get('structure')!r}"})
    if str(kf.get("releaseWindow", "")).strip() != "2027":
        violations.append({"code": "release-window", "reason": f"Expected releaseWindow='2027', got {kf.get('releaseWindow')!r}"})
    pricing = kf.get("pricing") if isinstance(kf.get("pricing"), Mapping) else {}
    if (
        pricing.get("currency") != "USD"
        or pricing.get("launchWeek") != "$0.99"
        or pricing.get("regular") != "$3.99"
    ):
        violations.append({"code": "pricing-mismatch", "reason": f"Expected USD $0.99 / $3.99, got {dict(pricing)}"})

    # Kora Vega canonical partner check
    chars = payload.get("canonCharacters") if isinstance(payload.get("canonCharacters"), list) else []
    kora = next((c for c in chars if isinstance(c, Mapping) and c.get("id") == "kora-vega"), None)
    if not kora:
        violations.append({"code": "kora-missing", "reason": "Missing kora-vega in canonCharacters"})
    else:
        kora_text = f"{kora.get('role', '')} {kora.get('relationshipCanon', '')} {kora.get('summary', '')}"
        partner_word = r"\bpartner\b" if expected_lang == "en" else r"\bpareja\b"
        if not re.search(partner_word, kora_text, re.IGNORECASE) or not re.search(r"\bMileo\b", kora_text, re.IGNORECASE):
            violations.append({"code": "kora-partner-missing", "reason": "kora-vega must explicitly be Mileo Chen's partner/pareja"})

    # AI disclosure & voice policy
    ai = payload.get("aiDisclosure") if isinstance(payload.get("aiDisclosure"), Mapping) else {}
    if ai.get("visualMediaLabel") != "Made with AI":
        violations.append({"code": "ai-label", "reason": f"Expected visualMediaLabel='Made with AI', got {ai.get('visualMediaLabel')!r}"})
    if ai.get("syntheticNarrationAllowed") is not False:
        violations.append({"code": "ai-voice-flag", "reason": "Expected syntheticNarrationAllowed=false"})
    if ai.get("voicePolicy") != "nico-voice-or-captions-only":
        violations.append({"code": "ai-voice-policy", "reason": f"Expected voicePolicy='nico-voice-or-captions-only', got {ai.get('voicePolicy')!r}"})

    # Waitlist (Kit 10366763 allowlist)
    wl = payload.get("waitlist") if isinstance(payload.get("waitlist"), Mapping) else {}
    if (
        wl.get("formId") != KIT_FORM_ID
        or wl.get("uid") != KIT_UID
        or wl.get("endpoint") != KIT_ENDPOINT
        or wl.get("doubleOptIn") is not True
        or wl.get("trackingCookies") is not False
        or wl.get("langField") != expected_lang
    ):
        violations.append({"code": "waitlist-contract", "reason": f"Invalid Kit 10366763 waitlist contract: {dict(wl)}"})

    # Volatile timestamp guard
    for forbidden_key in ("generatedAt", "timestamp", "buildDate", "updated", "updatedAt"):
        if forbidden_key in payload:
            violations.append({"code": "volatile-timestamp", "reason": f"Volatile key {forbidden_key!r} breaks deterministic builds"})

    return violations


class PageLinkAndHeadInspector(HTMLParser):
    """Inspects head <link> tags, anchors, JSON-LD blocks, h1s, IDs, and print masthead/colophon."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.html_lang: str | None = None
        self.head_stylesheets: list[dict[str, str]] = []
        self.head_hreflangs: list[tuple[str, str]] = []
        self.head_canonicals: list[str] = []
        self.anchors: list[dict[str, str]] = []
        self.jsonld_raw: list[str] = []
        self.ids: list[str] = []
        self.h1_count = 0
        self.print_mastheads: list[str] = []
        self.print_colophons: list[str] = []

        self._in_head = False
        self._in_jsonld = False
        self._jsonld_buf: list[str] = []
        self._capture_kind: str | None = None
        self._capture_depth = 0
        self._capture_buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k.lower(): (v or "") for k, v in attrs}
        raw_keys = {k.lower() for k, _ in attrs}
        is_void = tag in ("img", "input", "br", "hr", "source", "link", "meta")

        if tag == "html":
            self.html_lang = a.get("lang", "").strip() or None
        elif tag == "head":
            self._in_head = True
        elif tag == "h1":
            self.h1_count += 1
        elif tag == "link" and self._in_head:
            rels = set(a.get("rel", "").lower().split())
            if "stylesheet" in rels:
                self.head_stylesheets.append(a)
            if "canonical" in rels and a.get("href"):
                self.head_canonicals.append(a["href"])
            if "alternate" in rels and "hreflang" in raw_keys:
                self.head_hreflangs.append((a["hreflang"].strip(), a.get("href", "").strip()))
        elif tag == "a":
            self.anchors.append(a)
        elif tag == "script":
            stype = a.get("type", "").split(";", 1)[0].strip().lower()
            if stype == "application/ld+json":
                self._in_jsonld = True
                self._jsonld_buf = []

        if a.get("id"):
            self.ids.append(a["id"])

        if self._capture_kind is not None:
            if not is_void:
                self._capture_depth += 1
        elif "data-print-masthead" in raw_keys:
            self._capture_kind = "masthead"
            self._capture_depth = 1
            self._capture_buf = []
        elif "data-print-colophon" in raw_keys:
            self._capture_kind = "colophon"
            self._capture_depth = 1
            self._capture_buf = []

    def handle_endtag(self, tag: str) -> None:
        is_void = tag in ("img", "input", "br", "hr", "source", "link", "meta")
        if tag == "head":
            self._in_head = False
        elif tag == "script" and self._in_jsonld:
            self._in_jsonld = False
            self.jsonld_raw.append("".join(self._jsonld_buf))
        if self._capture_kind is not None and not is_void:
            self._capture_depth -= 1
            if self._capture_depth == 0:
                text = re.sub(r"\s+", " ", "".join(self._capture_buf)).strip()
                if self._capture_kind == "masthead":
                    self.print_mastheads.append(text)
                else:
                    self.print_colophons.append(text)
                self._capture_kind = None
                self._capture_buf = []

    def handle_data(self, data: str) -> None:
        if self._in_jsonld:
            self._jsonld_buf.append(data)
        if self._capture_kind is not None:
            self._capture_buf.append(data)


def _run_build() -> str:
    res = subprocess.run(
        ["node", os.path.join(SITE_DIR, "build.mjs")],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        raise AssertionError(f"node build.mjs failed (rc={res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
    return res.stdout


def _load_book_quotes_presets() -> dict[str, list[dict[str, str]]]:
    script = (
        "const q = require('./goalworld_site/src/assets/js/book-quotes.js');"
        "const build = (lang) => q.getPresets(lang).map(p => ({...p, shareUrl: q.buildCanonicalShareUrl(p.id, lang)}));"
        "process.stdout.write(JSON.stringify({en: build('en'), es: build('es')}));"
    )
    res = subprocess.run(["node", "-e", script], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise AssertionError(f"Failed loading book-quotes.js: {res.stderr}")
    return json.loads(res.stdout)


class TestPressPackExportAndPrintCss(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.build_out_1 = _run_build()
        cls.en_path = os.path.join(DIST_DIR, "press-pack-en.json")
        cls.es_path = os.path.join(DIST_DIR, "press-pack-es.json")
        cls.src_print_css_path = os.path.join(SRC_DIR, "assets", "css", "print-dossier.css")
        cls.dist_print_css_path = os.path.join(DIST_DIR, "assets", "css", "print-dossier.css")

        with open(cls.en_path, "rb") as fh:
            cls.en_bytes_1 = fh.read()
        with open(cls.es_path, "rb") as fh:
            cls.es_bytes_1 = fh.read()

        cls.en_text = cls.en_bytes_1.decode("utf-8")
        cls.es_text = cls.es_bytes_1.decode("utf-8")
        cls.en_pack = json.loads(cls.en_text)
        cls.es_pack = json.loads(cls.es_text)

        with open(os.path.join(SRC_DIR, "assets", "press-metadata.json"), encoding="utf-8") as fh:
            cls.src_press_meta = json.load(fh)
        with open(os.path.join(SRC_DIR, "data", "universe-canon.json"), encoding="utf-8") as fh:
            cls.src_universe_canon = json.load(fh)
        with open(os.path.join(SRC_DIR, "data", "dossier-snippets.json"), encoding="utf-8") as fh:
            cls.src_dossier_snippets = json.load(fh)

        cls.quote_presets = _load_book_quotes_presets()
        cls.es_glossary = bp.load_glossary(GLOSSARY_PATH)

    def test_01_press_packs_exist_valid_utf8_and_byte_deterministic(self) -> None:
        self.assertTrue(os.path.isfile(self.en_path), "dist/press-pack-en.json missing")
        self.assertTrue(os.path.isfile(self.es_path), "dist/press-pack-es.json missing")
        self.assertGreater(len(self.en_bytes_1), 2048)
        self.assertGreater(len(self.es_bytes_1), 2048)
        self.assertTrue(self.en_text.endswith("\n"))
        self.assertTrue(self.es_text.endswith("\n"))

        # Canonical sorted-key serialization check
        self.assertEqual(
            self.en_text,
            json.dumps(self.en_pack, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            "dist/press-pack-en.json must have deterministically sorted keys",
        )
        self.assertEqual(
            self.es_text,
            json.dumps(self.es_pack, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            "dist/press-pack-es.json must have deterministically sorted keys",
        )

        # Zero volatile ISO build/current dates embedded in either export
        iso_today_rx = re.compile(r"\b2026-\d{2}-\d{2}\b")
        self.assertNotRegex(self.en_text, iso_today_rx, "Volatile date detected in press-pack-en.json")
        self.assertNotRegex(self.es_text, iso_today_rx, "Volatile date detected in press-pack-es.json")

        # Repeated node build.mjs run must yield byte-for-byte identical files
        _run_build()
        with open(self.en_path, "rb") as fh:
            en_bytes_2 = fh.read()
        with open(self.es_path, "rb") as fh:
            es_bytes_2 = fh.read()

        self.assertEqual(
            hashlib.sha256(self.en_bytes_1).hexdigest(),
            hashlib.sha256(en_bytes_2).hexdigest(),
            "dist/press-pack-en.json is not byte-for-byte deterministic across rebuilds",
        )
        self.assertEqual(
            hashlib.sha256(self.es_bytes_1).hexdigest(),
            hashlib.sha256(es_bytes_2).hexdigest(),
            "dist/press-pack-es.json is not byte-for-byte deterministic across rebuilds",
        )
        self.assertEqual(self.en_bytes_1, en_bytes_2)
        self.assertEqual(self.es_bytes_1, es_bytes_2)

    def test_02_schema_completeness_en_es_parity_and_source_provenance(self) -> None:
        self.assertTrue(REQUIRED_TOP_LEVEL_KEYS.issubset(self.en_pack.keys()))
        self.assertTrue(REQUIRED_TOP_LEVEL_KEYS.issubset(self.es_pack.keys()))
        self.assertEqual(
            _schema_signature(self.en_pack),
            _schema_signature(self.es_pack),
            "EN and ES press-pack JSON schemas drifted",
        )

        self.assertEqual("en", self.en_pack["lang"])
        self.assertEqual("es", self.es_pack["lang"])
        self.assertEqual(f"{ORIGIN}/press-pack-en.json", self.en_pack["canonicalUrl"])
        self.assertEqual(f"{ORIGIN}/press-pack-es.json", self.es_pack["canonicalUrl"])
        self.assertEqual(self.en_pack["alternateUrls"], self.es_pack["alternateUrls"])

        # Source provenance check: EN facts come directly from press-metadata.json / universe-canon.json / dossier-snippets.json
        self.assertEqual(self.src_press_meta["book"]["synopsis"], self.en_pack["pressSummary"]["synopsis"])
        self.assertEqual(self.src_press_meta["author"]["bio"], self.en_pack["pressSummary"]["author"]["bio"])
        self.assertEqual(self.src_universe_canon["version"], self.en_pack["canonVersion"])
        self.assertEqual(self.src_universe_canon["spoilerPolicy"], self.en_pack["pressSummary"]["spoilerPolicy"])
        self.assertEqual(
            self.src_dossier_snippets["book"]["pricing"],
            self.en_pack["keyFacts"]["pricing"]["summary"],
        )

        # Character provenance & ID parity
        en_char_ids = [c["id"] for c in self.en_pack["canonCharacters"]]
        es_char_ids = [c["id"] for c in self.es_pack["canonCharacters"]]
        self.assertEqual(EXPECTED_CHARACTER_IDS, en_char_ids)
        self.assertEqual(EXPECTED_CHARACTER_IDS, es_char_ids)

        universe_char_ids = {
            e["id"] for e in self.src_universe_canon["entries"] if e.get("category") == "character"
        }
        self.assertTrue(
            universe_char_ids.issubset(set(en_char_ids)),
            f"Missing universe-canon.json characters in press-pack: {universe_char_ids - set(en_char_ids)}",
        )

        # Approved quotes match book-quotes.js verbatim in both EN and ES
        for lang, pack in (("en", self.en_pack), ("es", self.es_pack)):
            self.assertEqual(EXPECTED_QUOTE_IDS, [q["id"] for q in pack["approvedQuotes"]])
            self.assertEqual(
                self.quote_presets[lang],
                pack["approvedQuotes"],
                f"approvedQuotes in press-pack-{lang}.json drifted from src/assets/js/book-quotes.js",
            )

        # Every same-origin goalworld.fun URL in links and character portraits resolves to a real dist/ file
        with open(os.path.join(DIST_DIR, "dossier.html"), encoding="utf-8") as fh:
            dossier_doc = PageLinkAndHeadInspector()
            dossier_doc.feed(fh.read())
        dossier_ids = set(dossier_doc.ids)

        for lang, pack in (("en", self.en_pack), ("es", self.es_pack)):
            urls: list[tuple[str, str]] = []
            for k, v in pack["links"].items():
                if isinstance(v, str):
                    urls.append((f"links.{k}", v))
                elif isinstance(v, dict):
                    for ak, av in v.items():
                        urls.append((f"links.{k}.{ak}", av))
            for ch in pack["canonCharacters"]:
                urls.append((f"canonCharacters[{ch['id']}].dossierUrl", ch["dossierUrl"]))
                urls.append((f"canonCharacters[{ch['id']}].portrait.url", ch["portrait"]["url"]))
                self.assertEqual("Made with AI", ch["portrait"]["aiLabel"])

            for field_name, raw_url in urls:
                parsed = urllib.parse.urlparse(raw_url)
                self.assertEqual("https", parsed.scheme, f"{lang} {field_name} must use https: {raw_url}")
                self.assertEqual("goalworld.fun", parsed.netloc, f"{lang} {field_name} must be same-origin: {raw_url}")
                rel = "index.html" if parsed.path in ("", "/") else parsed.path.lstrip("/")
                full = os.path.join(DIST_DIR, rel)
                self.assertTrue(os.path.isfile(full), f"{lang} {field_name} points to missing dist/{rel}")
                if parsed.path == "/dossier.html" and parsed.fragment:
                    self.assertIn(parsed.fragment, dossier_ids, f"{lang} {field_name} missing anchor #{parsed.fragment} in dossier.html")

    def test_03_strict_canon_v71_policy_and_es_bilingual_parity(self) -> None:
        self.assertEqual([], validate_press_pack(self.en_pack, "en"))
        self.assertEqual([], validate_press_pack(self.es_pack, "es"))

        # Explicit Kora Vega relationship check on both exports
        for lang, pack, kw in (("en", self.en_pack, "partner"), ("es", self.es_pack, "pareja")):
            kora = next(c for c in pack["canonCharacters"] if c["id"] == "kora-vega")
            self.assertEqual(24, kora["age"])
            self.assertIn(kw, kora["role"].lower())
            self.assertIn(kw, kora["relationshipCanon"].lower())
            self.assertIn("mileo", kora["relationshipCanon"].lower())

        # Spanish press-pack must pass bilingual_parity.py forbidden rules, glossary compliance, and neutral register
        es_blob = lcc.json_text_blob(self.es_pack)
        forbidden_hits = bp._check_forbidden_es_rules("press-pack-es.json", es_blob, self.es_glossary)
        self.assertEqual(
            [],
            [f.to_dict() for f in forbidden_hits],
            f"bilingual_parity forbidden ES violations in press-pack-es.json: {[f.to_dict() for f in forbidden_hits]}",
        )
        _, _, glossary_hits = bp._check_glossary_compliance("press-pack-es.json", "", es_blob, self.es_glossary)
        self.assertEqual(
            [],
            [f.to_dict() for f in glossary_hits],
            f"bilingual_parity forbidden glossary drifts in press-pack-es.json: {[f.to_dict() for f in glossary_hits]}",
        )
        reg_hits = bp._check_register_consistency(
            "press-pack-es.json", es_blob, self.es_glossary, target_register="neutral"
        )
        self.assertEqual(
            [],
            [f.to_dict() for f in reg_hits],
            f"bilingual_parity register warnings in press-pack-es.json: {[f.to_dict() for f in reg_hits]}",
        )
        # Ensure ES character frequencies are localized (zero leftover English "Unlinked")
        self.assertNotIn("Unlinked", self.es_text)

    def test_04_fail_closed_negative_mutation_probes(self) -> None:
        probes: list[tuple[str, str, Any, str]] = [
            ("wrong-chapters", "en", lambda p: p["keyFacts"].__setitem__("chapters", 14), "chapters-count"),
            ("wrong-price", "en", lambda p: p["keyFacts"]["pricing"].__setitem__("regular", "$4.99"), "canon-wrong-price"),
            ("exact-date-en", "en", lambda p: p["keyFacts"].__setitem__("releaseWindow", "February 8, 2027"), "date-month-day-2027"),
            ("exact-date-iso", "es", lambda p: p["keyFacts"].__setitem__("releaseWindow", "2027-02-08"), "date-iso-2027"),
            ("store-amazon", "en", lambda p: p["pressSummary"].__setitem__("boilerplate", "Coming to Amazon Kindle in 2027."), "store-amazon"),
            ("store-kobo", "es", lambda p: p["keyFacts"].__setitem__("distributionPolicy", "Disponible en Kobo y Apple Books."), "store-kobo"),
            ("kora-sister", "en", lambda p: p["canonCharacters"][1].__setitem__("role", "Mileo Chen's sister"), "canon-kora-sister"),
            ("kora-hermana", "es", lambda p: p["canonCharacters"][1].__setitem__("role", "Hermana de Mileo Chen"), "canon-kora-sister"),
            ("ai-voice-leak", "en", lambda p: p["aiDisclosure"].__setitem__("audioPolicy", "Includes AI voiceover narration."), "policy-ai-voices"),
            ("mainnet-claim", "en", lambda p: p["keyFacts"].__setitem__("distributionPolicy", "Launching on Solana mainnet."), "policy-mainnet"),
            ("investment-return", "en", lambda p: p["keyFacts"].__setitem__("distributionPolicy", "Early readers earn financial returns and revenue-share."), "policy-investment"),
            ("wrong-kit-id", "en", lambda p: p["waitlist"].__setitem__("formId", "99999999"), "waitlist-contract"),
            ("volatile-timestamp", "en", lambda p: p.__setitem__("generatedAt", "2026-12-22T00:00:00Z"), "volatile-timestamp"),
        ]
        for label, lang, mutator, expected_code in probes:
            base = copy.deepcopy(self.en_pack if lang == "en" else self.es_pack)
            mutator(base)
            violations = validate_press_pack(base, lang)
            codes = {v["code"] for v in violations}
            self.assertIn(
                expected_code,
                codes,
                f"Negative probe {label!r} did not trigger expected code {expected_code!r}; got {violations}",
            )

    def test_05_html_links_jsonld_hreflang_and_print_mastheads(self) -> None:
        targets = [
            ("press.html", "press/index.html", "en", {"WebPage", "Book", "Person", "Organization"}, False),
            ("dossier.html", "dossier/index.html", "en", {"WebPage", "CollectionPage"}, False),
            ("book.html", "book/index.html", "en", {"WebPage", "Book"}, True),
            ("es/book.html", "es/book/index.html", "es", {"WebPage", "Book"}, True),
        ]
        expected_book_hreflangs = {
            ("en", f"{ORIGIN}/book.html"),
            ("es", f"{ORIGIN}/es/book.html"),
            ("x-default", f"{ORIGIN}/book.html"),
        }

        for canonical_rel, mirror_rel, expected_lang, required_ld_types, expect_book_hreflang in targets:
            with open(os.path.join(DIST_DIR, canonical_rel), encoding="utf-8") as fh:
                raw = fh.read()
            with open(os.path.join(DIST_DIR, mirror_rel), encoding="utf-8") as fh:
                mirror_raw = fh.read()
            self.assertEqual(raw, mirror_raw, f"Mirror drift between {canonical_rel} and {mirror_rel}")

            doc = PageLinkAndHeadInspector()
            doc.feed(raw)
            self.assertEqual(expected_lang, doc.html_lang, f"{canonical_rel}: unexpected <html lang>")
            self.assertEqual(1, doc.h1_count, f"{canonical_rel}: must preserve single <h1>")
            self.assertEqual(len(doc.ids), len(set(doc.ids)), f"{canonical_rel}: duplicate element IDs detected")

            # Both press-pack links present with type="application/json", download, accessible label & hreflang
            en_links = [a for a in doc.anchors if a.get("href") == "/press-pack-en.json"]
            es_links = [a for a in doc.anchors if a.get("href") == "/press-pack-es.json"]
            self.assertTrue(en_links, f"{canonical_rel}: missing link to /press-pack-en.json")
            self.assertTrue(es_links, f"{canonical_rel}: missing link to /press-pack-es.json")
            for a in en_links:
                self.assertEqual("application/json", a.get("type"))
                self.assertEqual("en", a.get("hreflang"))
                self.assertTrue(a.get("aria-label"), f"{canonical_rel}: /press-pack-en.json missing aria-label")
            for a in es_links:
                self.assertEqual("application/json", a.get("type"))
                self.assertEqual("es", a.get("hreflang"))
                self.assertTrue(a.get("aria-label"), f"{canonical_rel}: /press-pack-es.json missing aria-label")

            # Language-matched ordering on book.html vs es/book.html
            if canonical_rel == "book.html":
                self.assertLess(
                    raw.index('href="/press-pack-en.json"'),
                    raw.index('href="/press-pack-es.json"'),
                    "book.html should present EN press-pack link before ES press-pack link",
                )
            elif canonical_rel == "es/book.html":
                self.assertLess(
                    raw.index('href="/press-pack-es.json"'),
                    raw.index('href="/press-pack-en.json"'),
                    "es/book.html should present ES press-pack link before EN press-pack link",
                )

            # JSON-LD validity & required types preserved
            self.assertTrue(doc.jsonld_raw, f"{canonical_rel}: missing JSON-LD")
            graph = []
            for blk in doc.jsonld_raw:
                parsed = json.loads(blk)
                graph.extend(parsed["@graph"] if isinstance(parsed.get("@graph"), list) else [parsed])
            found_types = {n.get("@type") for n in graph}
            self.assertTrue(
                required_ld_types.issubset(found_types),
                f"{canonical_rel}: missing JSON-LD types {required_ld_types - found_types}",
            )

            # Head hreflang parity strictly preserved on book.html <-> es/book.html
            if expect_book_hreflang:
                self.assertEqual(
                    expected_book_hreflangs,
                    set(doc.head_hreflangs),
                    f"{canonical_rel}: head hreflang links drifted: {doc.head_hreflangs}",
                )
                self.assertEqual(3, len(doc.head_hreflangs), f"{canonical_rel}: unexpected extra head hreflang tags")

            # Print-only masthead & colophon preserving Canon v7.1 & "Made with AI" attribution
            self.assertEqual(1, len(doc.print_mastheads), f"{canonical_rel}: expected 1 print masthead")
            self.assertEqual(1, len(doc.print_colophons), f"{canonical_rel}: expected 1 print colophon")
            masthead_txt = doc.print_mastheads[0]
            colophon_txt = doc.print_colophons[0]
            self.assertIn("Canon v7.1", masthead_txt)
            self.assertIn("2027", masthead_txt)
            self.assertIn("Canon v7.1", colophon_txt)
            self.assertIn("Made with AI", colophon_txt)
            self.assertIn("Nico Pez", colophon_txt)

    def test_06_print_dossier_css_rules_and_layout_link(self) -> None:
        self.assertTrue(os.path.isfile(self.src_print_css_path), "src/assets/css/print-dossier.css missing")
        self.assertTrue(os.path.isfile(self.dist_print_css_path), "dist/assets/css/print-dossier.css missing")
        with open(self.src_print_css_path, encoding="utf-8") as fh:
            src_css = fh.read()
        with open(self.dist_print_css_path, encoding="utf-8") as fh:
            dist_css = fh.read()
        self.assertEqual(src_css, dist_css, "dist print-dossier.css drifted from src")
        self.assertEqual(src_css.count("{"), src_css.count("}"), "Unbalanced braces in print-dossier.css")

        # Linked with media="print" in layout on every audited page
        for rel in ("press.html", "dossier.html", "book.html", "es/book.html", "reader.html"):
            with open(os.path.join(DIST_DIR, rel), encoding="utf-8") as fh:
                doc = PageLinkAndHeadInspector()
                doc.feed(fh.read())
            print_links = [
                lnk
                for lnk in doc.head_stylesheets
                if lnk.get("href") == "/assets/css/print-dossier.css" and lnk.get("media") == "print"
            ]
            self.assertEqual(1, len(print_links), f"{rel}: missing <link rel='stylesheet' href='/assets/css/print-dossier.css' media='print'>")

        # Required print CSS rules
        self.assertRegex(src_css, r"@page\s*\{[^}]*margin\s*:")
        self.assertRegex(src_css, r"@media\s+print\s*\{")
        self.assertIn("#000000", src_css)
        self.assertIn("#ffffff", src_css)
        self.assertRegex(src_css, r"break-inside\s*:\s*avoid")
        self.assertRegex(src_css, r"orphans\s*:\s*3")
        self.assertRegex(src_css, r"widows\s*:\s*3")

        # Hides non-print chrome cleanly
        for selector in (
            ".site-header",
            ".nav-toggle",
            ".site-footer",
            ".sticky-cta",
            ".waitlist-form",
            ".waitlist-section",
            ".gw-toast",
            ".lore-drawer",
            ".modal",
            "form",
            "input",
            "button",
        ):
            self.assertIn(selector, src_css, f"print-dossier.css missing chrome-hide selector {selector}")

        # Reveals collapsed dossier tabpanels & print-only masthead/colophon
        self.assertIn('[data-dossier-tabs] [role="tabpanel"][hidden]', src_css)
        self.assertIn(".print-masthead", src_css)
        self.assertIn(".print-colophon", src_css)

        # Safe URL expansion without raw hash/script/data leaks
        self.assertIn("attr(href)", src_css)
        self.assertIn('a[href^="#"]::after', src_css)
        self.assertIn('a[href^="javascript:"]::after', src_css)
        self.assertIn('a[href^="data:"]::after', src_css)

        # Screen bundle keeps print-only helper hidden on screen
        with open(os.path.join(DIST_DIR, "assets", "css", "site.css"), encoding="utf-8") as fh:
            site_css = fh.read()
        self.assertRegex(site_css, r"\.print-only\s*\{\s*display\s*:\s*none\s*;\s*\}")

    def test_07_vercel_output_script_preserves_press_packs(self) -> None:
        vercel_script = os.path.join(TOOLS_DIR, "build_vercel_output.mjs")
        with open(vercel_script, encoding="utf-8") as fh:
            script_text = fh.read()
        self.assertIn("cpSync(DIST, OUT, { recursive: true })", script_text)

        docs_dir = os.path.join(REPO_ROOT, "docs")
        if os.path.isdir(docs_dir):
            docs_root_files = set(os.listdir(docs_dir))
            self.assertNotIn(
                "press-pack-en.json",
                docs_root_files,
                "docs/press-pack-en.json would overwrite dist/press-pack-en.json during Vercel assembly",
            )
            self.assertNotIn(
                "press-pack-es.json",
                docs_root_files,
                "docs/press-pack-es.json would overwrite dist/press-pack-es.json during Vercel assembly",
            )

    def test_08_full_array_schema_parity_timezone_determinism_and_canon_character_accuracy(self) -> None:
        # 1. Full array schema parity catches drift in non-zero array items and array lengths
        mutated_es = copy.deepcopy(self.es_pack)
        del mutated_es["canonCharacters"][3]["frequency"]
        self.assertNotEqual(
            _schema_signature(self.en_pack),
            _schema_signature(mutated_es),
            "_schema_signature must detect drift in non-zero array elements",
        )
        mutated_len = copy.deepcopy(self.es_pack)
        mutated_len["approvedQuotes"].pop()
        self.assertNotEqual(
            _schema_signature(self.en_pack),
            _schema_signature(mutated_len),
            "_schema_signature must detect array length drift",
        )

        # 2. Canon v7.1 character frequency accuracy: Sierra Catalano is quantum-deaf (never 528 Hz)
        en_sierra = next(c for c in self.en_pack["canonCharacters"] if c["id"] == "sierra-catalano")
        es_sierra = next(c for c in self.es_pack["canonCharacters"] if c["id"] == "sierra-catalano")
        self.assertIn("Quantum-Deaf", en_sierra["frequency"])
        self.assertNotIn("528 Hz", en_sierra["frequency"])
        self.assertIn("Sorda", es_sierra["frequency"])
        self.assertNotIn("528 Hz", es_sierra["frequency"])

        en_thorne = next(c for c in self.en_pack["canonCharacters"] if c["id"] == "darius-thorne")
        es_thorne = next(c for c in self.es_pack["canonCharacters"] if c["id"] == "darius-thorne")
        self.assertIn("528 Hz", en_thorne["frequency"])
        self.assertIn("528 Hz", es_thorne["frequency"])
        self.assertNotIn("Research", es_thorne["frequency"])

        # 3. Zero filesystem path leaks or unescaped JS line/paragraph separators (U+2028/U+2029)
        path_leak_rx = re.compile(r"/(?:workspace|home|Users)/|\\Users\\|[A-Za-z]:\\")
        for label, txt in (("EN", self.en_text), ("ES", self.es_text)):
            self.assertNotRegex(txt, path_leak_rx, f"Filesystem path leak in press-pack-{label}")
            self.assertNotIn("\u2028", txt, f"Unescaped U+2028 in press-pack-{label}")
            self.assertNotIn("\u2029", txt, f"Unescaped U+2029 in press-pack-{label}")

        # 4. Timezone-independent byte-for-byte determinism across different TZ environments
        for tz in ("UTC", "Pacific/Auckland"):
            env = dict(os.environ, TZ=tz)
            proc = subprocess.run(
                ["node", os.path.join(SITE_DIR, "build.mjs")],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, proc.returncode, f"build.mjs failed under TZ={tz}:\n{proc.stderr}")
            with open(self.en_path, "rb") as fh:
                self.assertEqual(self.en_bytes_1, fh.read(), f"press-pack-en.json drifted under TZ={tz}")
            with open(self.es_path, "rb") as fh:
                self.assertEqual(self.es_bytes_1, fh.read(), f"press-pack-es.json drifted under TZ={tz}")

    def test_09_print_dossier_css_preserves_inline_lore_triggers_and_expanded_prose(self) -> None:
        with open(self.src_print_css_path, encoding="utf-8") as fh:
            src_css = fh.read()

        # Inline prose <button class="lore-trigger"> in /reader.html must NOT be deleted in print
        self.assertIn("button:not(.lore-trigger)", src_css)
        self.assertRegex(
            src_css,
            r"button\.lore-trigger\s*\{[^}]*display\s*:\s*inline\s*!important",
            "print-dossier.css must preserve inline .lore-trigger prose text on /reader.html",
        )

        # Collapsed Chapter 1 continuation (.expand-panel > div) must override site.css visibility:hidden
        self.assertRegex(
            src_css,
            r"\.expand-panel\s*>\s*div[^{]*\{[^}]*visibility\s*:\s*visible\s*!important",
            "print-dossier.css must override visibility:hidden on .expand-panel > div for /book.html printing",
        )

        # Scroll-reveal elements must print visibly even if not scrolled into view yet
        self.assertRegex(
            src_css,
            r"\.reveal\s*\{[^}]*opacity\s*:\s*1\s*!important",
            "print-dossier.css must force .reveal elements to opacity: 1",
        )

        # Floating reader depth-callout & interactive inline hint hidden cleanly in print
        self.assertIn(".depth-callout", src_css)
        self.assertIn(".lore-hint-inline", src_css)

        # Generalized .ai-pill disclosure badge & portrait image height cap
        self.assertRegex(src_css, r"\.ai-pill\s*\{[^}]*position\s*:\s*static\s*!important")
        self.assertRegex(src_css, r"\.card-img\s+img\s*\{[^}]*max-height\s*:")

        # Case-insensitive dangerous scheme suppression & zero external CSS url()/@import leaks
        for marker in (
            'a[href^="javascript:" i]::after',
            'a[href^="data:" i]::after',
            'a[href^="vbscript:" i]::after',
            'a[href^="blob:" i]::after',
            'a[href^="tel:" i]::after',
        ):
            self.assertIn(marker, src_css, f"print-dossier.css missing hardened URL suppression selector: {marker}")

        self.assertNotRegex(src_css, re.compile(r"@import\b", re.IGNORECASE), "print-dossier.css must not use @import")
        self.assertNotRegex(
            src_css,
            re.compile(r"url\(\s*['\"]?https?://", re.IGNORECASE),
            "print-dossier.css must not embed external url() fetches",
        )


if __name__ == "__main__":
    unittest.main()
