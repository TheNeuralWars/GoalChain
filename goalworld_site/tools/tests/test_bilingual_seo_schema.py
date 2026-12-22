"""Comprehensive Bilingual EN/ES SEO, hreflang, sitemap.xml & Schema.org JSON-LD Parity Validator.

Verifies built artifacts in goalworld_site/dist/ across all literary EN & ES pages:
  - /book.html <-> /es/book.html
  - /universe.html <-> /es/universe.html
  - /reader.html, /dossier.html, /press.html
  - /sitemap.xml and extensionless mirrors (dist/<slug>/index.html)

8 focused tests covering:
  1. Bidirectional hreflang (en, es, x-default) & canonical parity for /book.html <-> /es/book.html.
  2. Bidirectional hreflang (en, es, x-default) & canonical parity for /universe.html <-> /es/universe.html.
  3. Schema.org JSON-LD structural validity, required types (WebPage, Book, CollectionPage,
     BookSeries, Chapter, Person, Organization), and EN/ES inLanguage parity.
  4. Canon v7.1 metadata (2027 window only, zero exact launch dates, zero store names) and
     strict GoalWorld/GoalChain brand separation across all literary JSON-LD payloads.
  5. dist/sitemap.xml XML validity, complete EN & ES canonical route coverage, valid HTTPS <loc>
     URLs resolving to dist/, and zero duplicate/broken/404 entries.
  6. og:locale (en_US vs es_419), <html lang>, <title>, and <meta name="description"> uniqueness,
     completeness, OG/Twitter parity, and brand cleanliness across every literary page.
  7. Extensionless mirror parity (dist/<slug>/index.html) for every EN & ES literary route.
  8. Fail-closed mutation probes proving the validator catches hreflang, JSON-LD, sitemap,
     locale/title, canon, and brand-leak regressions.

Run:
  python3 -m unittest discover -s goalworld_site/tools/tests -p 'test_bilingual_seo_schema.py' -v
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import unittest
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from urllib.parse import urlparse

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(TESTS_DIR)
SITE_DIR = os.path.dirname(TOOLS_DIR)
DIST_DIR = os.path.join(SITE_DIR, "dist")
REPO_ROOT = os.path.dirname(SITE_DIR)

ORIGIN = "https://goalworld.fun"
SITEMAP_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"

LITERARY_PAGES: dict[str, dict[str, object]] = {
    "book.html": {
        "lang": "en",
        "og_locale": "en_US",
        "canonical": f"{ORIGIN}/book.html",
        "required_types": {"WebPage", "Book"},
    },
    "es/book.html": {
        "lang": "es",
        "og_locale": "es_419",
        "canonical": f"{ORIGIN}/es/book.html",
        "required_types": {"WebPage", "Book"},
    },
    "universe.html": {
        "lang": "en",
        "og_locale": "en_US",
        "canonical": f"{ORIGIN}/universe.html",
        "required_types": {"WebPage", "CollectionPage", "BookSeries"},
    },
    "es/universe.html": {
        "lang": "es",
        "og_locale": "es_419",
        "canonical": f"{ORIGIN}/es/universe.html",
        "required_types": {"WebPage", "CollectionPage"},
    },
    "reader.html": {
        "lang": "en",
        "og_locale": "en_US",
        "canonical": f"{ORIGIN}/reader.html",
        "required_types": {"WebPage", "Book", "Chapter"},
    },
    "dossier.html": {
        "lang": "en",
        "og_locale": "en_US",
        "canonical": f"{ORIGIN}/dossier.html",
        "required_types": {"WebPage", "CollectionPage"},
    },
    "press.html": {
        "lang": "en",
        "og_locale": "en_US",
        "canonical": f"{ORIGIN}/press.html",
        "required_types": {"WebPage", "Book", "Person", "Organization"},
    },
}

BILINGUAL_PAIRS: tuple[tuple[str, str], ...] = (
    ("book.html", "es/book.html"),
    ("universe.html", "es/universe.html"),
)

# Forbidden patterns for Canon v7.1 metadata & brand separation on literary pages
FORBIDDEN_STORES_RE: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Amazon", re.compile(r"\bAmazon\b", re.IGNORECASE)),
    ("Kindle", re.compile(r"\bKindle\b", re.IGNORECASE)),
    ("KDP", re.compile(r"\bKDP\b", re.IGNORECASE)),
    ("Audible", re.compile(r"\bAudible\b", re.IGNORECASE)),
    ("Apple Books", re.compile(r"\bApple\s+Books\b", re.IGNORECASE)),
    ("Kobo", re.compile(r"\bKobo\b", re.IGNORECASE)),
    ("Barnes & Noble", re.compile(r"\bBarnes\s*(?:&|and)\s*Noble\b", re.IGNORECASE)),
    ("IngramSpark", re.compile(r"\bIngramSpark\b", re.IGNORECASE)),
    ("Draft2Digital", re.compile(r"\bDraft2Digital\b", re.IGNORECASE)),
    ("Gumroad", re.compile(r"\bGumroad\b", re.IGNORECASE)),
    ("pre-order", re.compile(r"\bpre-?orders?\b", re.IGNORECASE)),
    ("preventa", re.compile(r"\bpre-?ventas?\b", re.IGNORECASE)),
    ("prerreserva", re.compile(r"\bprerreservas?\b", re.IGNORECASE)),
)

FORBIDDEN_EXACT_DATES_RE: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "EN exact launch date (Month DD, 2027)",
        re.compile(
            r"\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
            r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
            r"\s+\d{1,2}(?:st|nd|rd|th)?,?\s+202[6-9]\b",
            re.IGNORECASE,
        ),
    ),
    (
        "EN exact launch date (DD Month 2027)",
        re.compile(
            r"\b\d{1,2}(?:st|nd|rd|th)?\s+"
            r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
            r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
            r",?\s+202[6-9]\b",
            re.IGNORECASE,
        ),
    ),
    (
        "ES exact launch date (DD de mes de 2027)",
        re.compile(
            r"\b\d{1,2}\s+de\s+"
            r"(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre)"
            r"(?:\s+de\s+202[6-9])?\b",
            re.IGNORECASE,
        ),
    ),
    ("ISO exact 2027 date", re.compile(r"\b2027-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])\b")),
    ("Quarter launch claim", re.compile(r"\bQ[1-4]\s*202[6-9]\b", re.IGNORECASE)),
    ("Stale 2026 release claim", re.compile(r"\b(?:releas(?:ing|e)|launch(?:ing)?|lanzamiento)\s+(?:in\s+|en\s+)?2026\b", re.IGNORECASE)),
)

FORBIDDEN_BRAND_RE: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("GoalChain", re.compile(r"\bGoalChain\b", re.IGNORECASE)),
    ("Solana", re.compile(r"\bSolana\b", re.IGNORECASE)),
    ("crypto", re.compile(r"\bcrypto\b", re.IGNORECASE)),
    ("cripto", re.compile(r"\bcripto(?:monedas?|activos?|divisas?|s)?\b", re.IGNORECASE)),
    ("token", re.compile(r"\btokens?\b", re.IGNORECASE)),
    ("blockchain", re.compile(r"\bblockchain\b", re.IGNORECASE)),
    ("web3", re.compile(r"\bweb3\b", re.IGNORECASE)),
    ("wallet", re.compile(r"\bwallet\b", re.IGNORECASE)),
    ("Matchday", re.compile(r"\bMatchday\b", re.IGNORECASE)),
    ("Devnet", re.compile(r"\bDevnet\b", re.IGNORECASE)),
    ("NFT", re.compile(r"\bNFTs?\b", re.IGNORECASE)),
    ("play.goalworld.fun", re.compile(r"play\.goalworld\.fun", re.IGNORECASE)),
)

FORBIDDEN_CANON_RE: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Neo-Veridia", re.compile(r"Neo[- ]Veridia", re.IGNORECASE)),
    ("Kora Chen", re.compile(r"\bKora\s+Chen\b", re.IGNORECASE)),
    ("Kora sister/hermana", re.compile(r"Kora[^.]{0,80}\b(?:sister|hermana)\b|\b(?:sister|hermana)\b[^.]{0,80}Kora", re.IGNORECASE)),
    ("Voice of the Void", re.compile(r"Voice\s+of\s+the\s+Void", re.IGNORECASE)),
    ("Eli Roth", re.compile(r"\bEli\s+Roth\b", re.IGNORECASE)),
)


class SeoHeadParser(HTMLParser):
    """Extracts SEO head metadata, hreflang alternates, switcher links, and JSON-LD scripts."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.html_lang: str | None = None
        self.titles: list[str] = []
        self.canonicals: list[str] = []
        self.hreflangs: list[tuple[str, str]] = []
        self.meta_by_name: dict[str, list[str]] = {}
        self.meta_by_prop: dict[str, list[str]] = {}
        self.jsonld_raw: list[str] = []
        self.anchors: list[dict[str, str]] = []

        self._in_head = False
        self._in_title = False
        self._title_buf: list[str] = []
        self._in_jsonld = False
        self._jsonld_buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "html":
            self.html_lang = a.get("lang", "").strip() or None
        elif tag == "head":
            self._in_head = True
        elif tag == "title" and self._in_head:
            self._in_title = True
            self._title_buf = []
        elif tag == "link" and self._in_head:
            rels = set(a.get("rel", "").lower().split())
            href = a.get("href", "").strip()
            if "canonical" in rels:
                self.canonicals.append(href)
            if "alternate" in rels and "hreflang" in a:
                self.hreflangs.append((a["hreflang"].strip(), href))
        elif tag == "meta" and self._in_head:
            content = a.get("content", "")
            if a.get("name"):
                self.meta_by_name.setdefault(a["name"].lower(), []).append(content)
            if a.get("property"):
                self.meta_by_prop.setdefault(a["property"].lower(), []).append(content)
        elif tag == "script":
            stype = a.get("type", "").split(";", 1)[0].strip().lower()
            if stype == "application/ld+json":
                self._in_jsonld = True
                self._jsonld_buf = []
        elif tag == "a":
            self.anchors.append(a)

    def handle_endtag(self, tag: str) -> None:
        if tag == "head":
            self._in_head = False
        elif tag == "title" and self._in_title:
            self._in_title = False
            self.titles.append(re.sub(r"\s+", " ", "".join(self._title_buf)).strip())
        elif tag == "script" and self._in_jsonld:
            self._in_jsonld = False
            self.jsonld_raw.append("".join(self._jsonld_buf))

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_buf.append(data)
        elif self._in_jsonld:
            self._jsonld_buf.append(data)

    @property
    def title(self) -> str:
        return self.titles[0] if self.titles else ""

    @property
    def description(self) -> str:
        vals = self.meta_by_name.get("description", [])
        return vals[0].strip() if vals else ""

    @property
    def og_locale(self) -> str:
        vals = self.meta_by_prop.get("og:locale", [])
        return vals[0].strip() if vals else ""

    @property
    def og_url(self) -> str:
        vals = self.meta_by_prop.get("og:url", [])
        return vals[0].strip() if vals else ""


def parse_seo_document(html_text: str) -> SeoHeadParser:
    parser = SeoHeadParser()
    parser.feed(html_text)
    parser.close()
    return parser


def extract_jsonld_nodes(doc: SeoHeadParser) -> tuple[list[dict], list[str]]:
    """Parse all JSON-LD blocks on a page, validating @context and @type.

    Returns (flattened_top_level_nodes, errors).
    """
    nodes: list[dict] = []
    errors: list[str] = []
    if not doc.jsonld_raw:
        errors.append("missing <script type='application/ld+json'> block")
        return nodes, errors

    for idx, raw in enumerate(doc.jsonld_raw):
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            errors.append(f"JSON-LD block[{idx}] invalid JSON: {exc}")
            continue
        if not isinstance(payload, dict):
            errors.append(f"JSON-LD block[{idx}] root must be an object")
            continue
        ctx = payload.get("@context")
        if ctx not in ("https://schema.org", "http://schema.org"):
            errors.append(f"JSON-LD block[{idx}] invalid @context: {ctx!r}")
        if "@graph" in payload:
            graph = payload["@graph"]
            if not isinstance(graph, list) or not graph:
                errors.append(f"JSON-LD block[{idx}] @graph must be a non-empty list")
                continue
            for n_idx, node in enumerate(graph):
                if not isinstance(node, dict) or not node.get("@type"):
                    errors.append(f"JSON-LD block[{idx}].@graph[{n_idx}] missing @type")
                    continue
                nodes.append(node)
        else:
            if not payload.get("@type"):
                errors.append(f"JSON-LD block[{idx}] missing @type")
                continue
            nodes.append(payload)
    return nodes, errors


def check_text_policy(text: str, label: str) -> list[str]:
    """Scan text against Canon v7.1 store, exact-date, brand-separation, and legacy-canon rules."""
    errors: list[str] = []
    for group_name, patterns in (
        ("store/pre-order", FORBIDDEN_STORES_RE),
        ("exact-date", FORBIDDEN_EXACT_DATES_RE),
        ("brand-leak", FORBIDDEN_BRAND_RE),
        ("canon-regression", FORBIDDEN_CANON_RE),
    ):
        for rule_name, rx in patterns:
            m = rx.search(text)
            if m:
                errors.append(f"{label}: forbidden {group_name} '{rule_name}' matched {m.group(0)!r}")
    return errors


def validate_bilingual_pair_hreflang(
    en_doc: SeoHeadParser,
    es_doc: SeoHeadParser,
    en_url: str,
    es_url: str,
) -> list[str]:
    """Verify exact bidirectional hreflang (en, es, x-default) & canonical parity for an EN/ES pair."""
    errors: list[str] = []
    expected_set = {
        ("en", en_url),
        ("es", es_url),
        ("x-default", en_url),
    }

    for side, doc, expected_canon in (("EN", en_doc, en_url), ("ES", es_doc, es_url)):
        if doc.canonicals != [expected_canon]:
            errors.append(f"{side} canonical mismatch: got {doc.canonicals!r}, expected {[expected_canon]!r}")
        if doc.og_url != expected_canon:
            errors.append(f"{side} og:url mismatch: got {doc.og_url!r}, expected {expected_canon!r}")
        if len(doc.hreflangs) != len(set(doc.hreflangs)):
            errors.append(f"{side} duplicate hreflang links: {doc.hreflangs!r}")
        langs_seen = [lang for lang, _ in doc.hreflangs]
        if len(langs_seen) != len(set(langs_seen)):
            errors.append(f"{side} duplicate hreflang language codes: {langs_seen!r}")
        if set(doc.hreflangs) != expected_set:
            errors.append(f"{side} hreflang set mismatch: got {set(doc.hreflangs)!r}, expected {expected_set!r}")

    # Confirm reciprocity directly between parsed maps
    en_map = dict(en_doc.hreflangs)
    es_map = dict(es_doc.hreflangs)
    if en_map.get("es") != es_url or es_map.get("en") != en_url:
        errors.append("Non-reciprocal EN <-> ES hreflang links")
    if en_map.get("x-default") != es_map.get("x-default") or en_map.get("x-default") != en_url:
        errors.append("Inconsistent x-default hreflang target across EN/ES pair")
    return errors


def validate_sitemap_xml(
    sitemap_xml: str,
    dist_dir: str,
    expected_canonical_urls: set[str],
) -> list[str]:
    """Validate sitemap.xml syntax, HTTPS <loc> URLs, dist/ file resolution, and uniqueness."""
    errors: list[str] = []
    try:
        root = ET.fromstring(sitemap_xml)
    except ET.ParseError as exc:
        return [f"sitemap.xml malformed XML: {exc}"]

    expected_root = f"{{{SITEMAP_NS}}}urlset"
    if root.tag != expected_root:
        errors.append(f"sitemap.xml unexpected root tag: {root.tag!r}")

    locs: list[str] = []
    seen: set[str] = set()
    date_re = re.compile(r"^\d{4}-\d{2}-\d{2}$")

    for idx, url_el in enumerate(root.findall(f"{{{SITEMAP_NS}}}url")):
        loc_els = url_el.findall(f"{{{SITEMAP_NS}}}loc")
        if len(loc_els) != 1 or not (loc_els[0].text or "").strip():
            errors.append(f"sitemap.xml <url>[{idx}] missing single non-empty <loc>")
            continue
        loc = loc_els[0].text.strip()
        if loc in seen:
            errors.append(f"sitemap.xml duplicate <loc>: {loc}")
        seen.add(loc)
        locs.append(loc)

        parsed = urlparse(loc)
        if parsed.scheme != "https" or f"{parsed.scheme}://{parsed.netloc}" != ORIGIN:
            errors.append(f"sitemap.xml invalid scheme/origin: {loc}")
        if parsed.query or parsed.fragment or ".." in parsed.path:
            errors.append(f"sitemap.xml URL contains query/fragment/dot-segment: {loc}")
        if loc.endswith("/404.html"):
            errors.append(f"sitemap.xml must not include 404.html: {loc}")

        # Resolve <loc> to dist/ file
        rel_path = "index.html" if parsed.path in ("", "/") else parsed.path.lstrip("/")
        if not os.path.isfile(os.path.join(dist_dir, rel_path)):
            errors.append(f"sitemap.xml broken <loc> (missing dist/{rel_path}): {loc}")

        lastmod_el = url_el.find(f"{{{SITEMAP_NS}}}lastmod")
        if lastmod_el is None or not date_re.match((lastmod_el.text or "").strip()):
            errors.append(f"sitemap.xml invalid <lastmod> for {loc}")

        prio_el = url_el.find(f"{{{SITEMAP_NS}}}priority")
        if prio_el is None:
            errors.append(f"sitemap.xml missing <priority> for {loc}")
        else:
            try:
                p_val = float((prio_el.text or "").strip())
                if not (0.0 <= p_val <= 1.0):
                    errors.append(f"sitemap.xml out-of-range <priority> {p_val} for {loc}")
            except ValueError:
                errors.append(f"sitemap.xml non-numeric <priority> for {loc}")

    missing = sorted(expected_canonical_urls - seen)
    extra = sorted(seen - expected_canonical_urls)
    if missing:
        errors.append(f"sitemap.xml missing canonical URLs: {missing}")
    if extra:
        errors.append(f"sitemap.xml unexpected non-canonical URLs: {extra}")
    return errors


def validate_page_locale_and_meta(
    rel_path: str,
    doc: SeoHeadParser,
    expected_lang: str,
    expected_og_locale: str,
) -> list[str]:
    """Validate <html lang>, og:locale, <title>, <meta name='description'>, and brand cleanliness."""
    errors: list[str] = []
    if doc.html_lang != expected_lang:
        errors.append(f"{rel_path}: <html lang>={doc.html_lang!r}, expected {expected_lang!r}")
    if doc.og_locale != expected_og_locale:
        errors.append(f"{rel_path}: og:locale={doc.og_locale!r}, expected {expected_og_locale!r}")
    if len(doc.titles) != 1 or len(doc.title) < 15:
        errors.append(f"{rel_path}: invalid/short <title>: {doc.titles!r}")
    if len(doc.meta_by_name.get("description", [])) != 1 or len(doc.description) < 80:
        errors.append(f"{rel_path}: invalid/short <meta name='description'>: {doc.description!r}")

    og_title = (doc.meta_by_prop.get("og:title") or [""])[0].strip()
    tw_title = (doc.meta_by_name.get("twitter:title") or [""])[0].strip()
    og_desc = (doc.meta_by_prop.get("og:description") or [""])[0].strip()
    tw_desc = (doc.meta_by_name.get("twitter:description") or [""])[0].strip()
    og_alt = (doc.meta_by_prop.get("og:image:alt") or [""])[0].strip()

    if og_title != doc.title or tw_title != doc.title:
        errors.append(f"{rel_path}: og:title/twitter:title diverge from <title>")
    if og_desc != doc.description or tw_desc != doc.description:
        errors.append(f"{rel_path}: og:description/twitter:description diverge from <meta name='description'>")
    if not og_alt:
        errors.append(f"{rel_path}: empty og:image:alt")

    for field_name, value in (
        ("title", doc.title),
        ("meta description", doc.description),
        ("og:image:alt", og_alt),
    ):
        if re.search(r"\{\{[A-Z_]+\}\}", value):
            errors.append(f"{rel_path}: unresolved template placeholder in {field_name}: {value!r}")
        errors.extend(check_text_policy(value, f"{rel_path} {field_name}"))
    return errors


class TestBilingualSeoSchema(unittest.TestCase):
    """8 focused tests validating bilingual EN/ES SEO, hreflang, sitemap.xml, and Schema.org JSON-LD."""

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

        cls.raw_html: dict[str, str] = {}
        cls.docs: dict[str, SeoHeadParser] = {}
        for rel in LITERARY_PAGES:
            full = os.path.join(DIST_DIR, rel)
            with open(full, encoding="utf-8") as fh:
                html_text = fh.read()
            cls.raw_html[rel] = html_text
            cls.docs[rel] = parse_seo_document(html_text)

        with open(os.path.join(DIST_DIR, "sitemap.xml"), encoding="utf-8") as fh:
            cls.sitemap_xml = fh.read()

    # 1. Bidirectional hreflang & canonical consistency: /book.html <-> /es/book.html
    def test_01_bidirectional_hreflang_and_canonical_parity_book_pair(self) -> None:
        en_doc = self.docs["book.html"]
        es_doc = self.docs["es/book.html"]
        errors = validate_bilingual_pair_hreflang(
            en_doc, es_doc, f"{ORIGIN}/book.html", f"{ORIGIN}/es/book.html"
        )
        self.assertEqual([], errors, "\n".join(errors))

        # Visible language switcher anchors must reciprocate with explicit hreflang
        self.assertTrue(
            any(a.get("href") == "/es/book.html" and a.get("hreflang") == "es" for a in en_doc.anchors),
            "book.html missing visible language switcher link to /es/book.html with hreflang='es'",
        )
        self.assertTrue(
            any(a.get("href") == "/book.html" and a.get("hreflang") == "en" for a in es_doc.anchors),
            "es/book.html missing visible language switcher link to /book.html with hreflang='en'",
        )

    # 2. Bidirectional hreflang & canonical consistency: /universe.html <-> /es/universe.html
    def test_02_bidirectional_hreflang_and_canonical_parity_universe_pair(self) -> None:
        en_doc = self.docs["universe.html"]
        es_doc = self.docs["es/universe.html"]
        errors = validate_bilingual_pair_hreflang(
            en_doc, es_doc, f"{ORIGIN}/universe.html", f"{ORIGIN}/es/universe.html"
        )
        self.assertEqual([], errors, "\n".join(errors))

        # Visible language switcher anchors must reciprocate with explicit hreflang
        self.assertTrue(
            any(a.get("href") == "/es/universe.html" and a.get("hreflang") == "es" for a in en_doc.anchors),
            "universe.html missing visible language switcher link to /es/universe.html with hreflang='es'",
        )
        self.assertTrue(
            any(a.get("href") == "/universe.html" and a.get("hreflang") == "en" for a in es_doc.anchors),
            "es/universe.html missing visible language switcher link to /universe.html with hreflang='en'",
        )

        # Single-language literary routes keep exact self-canonicals and zero dangling hreflang alternates
        for single_rel in ("reader.html", "dossier.html", "press.html"):
            doc = self.docs[single_rel]
            expected_canon = str(LITERARY_PAGES[single_rel]["canonical"])
            self.assertEqual([expected_canon], doc.canonicals, f"{single_rel}: canonical mismatch")
            self.assertEqual(expected_canon, doc.og_url, f"{single_rel}: og:url != canonical")
            self.assertEqual([], doc.hreflangs, f"{single_rel}: unexpected hreflang alternates on EN-only page")

    # 3. Valid Schema.org JSON-LD (Book, CollectionPage, WebPage, ...) & inLanguage parity
    def test_03_jsonld_structural_validity_types_and_inlanguage_parity(self) -> None:
        for rel, spec in LITERARY_PAGES.items():
            doc = self.docs[rel]
            nodes, parse_errors = extract_jsonld_nodes(doc)
            self.assertEqual([], parse_errors, f"{rel}: {parse_errors}")

            types_found = {n.get("@type") for n in nodes}
            required_types: set[str] = spec["required_types"]  # type: ignore[assignment]
            expected_lang = str(spec["lang"])
            expected_canon = str(spec["canonical"])

            self.assertTrue(
                required_types.issubset(types_found),
                f"{rel}: missing required JSON-LD types {required_types - types_found} (got {types_found})",
            )

            # WebPage parity on every literary page
            wp = next(n for n in nodes if n.get("@type") == "WebPage")
            self.assertEqual(expected_canon, wp.get("url"), f"{rel}: WebPage.url != canonical")
            self.assertEqual(doc.title, wp.get("name"), f"{rel}: WebPage.name != <title>")
            self.assertEqual(doc.description, wp.get("description"), f"{rel}: WebPage.description != meta description")
            self.assertEqual(expected_lang, wp.get("inLanguage"), f"{rel}: WebPage.inLanguage mismatch")
            self.assertEqual(f"{ORIGIN}/#website", (wp.get("isPartOf") or {}).get("@id"))

            # Every top-level node carrying inLanguage must match page language
            for node in nodes:
                if "inLanguage" in node:
                    self.assertEqual(
                        expected_lang,
                        node["inLanguage"],
                        f"{rel}: {node.get('@type')}.inLanguage={node['inLanguage']!r} != {expected_lang!r}",
                    )

            # Book node parity checks (book.html, es/book.html, reader.html, press.html)
            if "Book" in required_types:
                book = next(n for n in nodes if n.get("@type") == "Book")
                self.assertEqual(expected_lang, book.get("inLanguage"), f"{rel}: Book.inLanguage mismatch")
                self.assertIn("7.1", str(book.get("bookEdition", "")), f"{rel}: Book.bookEdition missing v7.1")
                author = book.get("author") or {}
                if "@id" in author and "name" not in author:
                    person = next((n for n in nodes if n.get("@id") == author["@id"]), None)
                    self.assertIsNotNone(person, f"{rel}: Book.author @id unresolved")
                    self.assertEqual("Nico Pez", person.get("name"))
                else:
                    self.assertEqual("Nico Pez", author.get("name"), f"{rel}: Book.author must be Nico Pez")
                image_url = str(book.get("image", ""))
                self.assertTrue(image_url.startswith(f"{ORIGIN}/"), f"{rel}: Book.image must be same-origin HTTPS")
                image_rel = urlparse(image_url).path.lstrip("/")
                self.assertTrue(
                    os.path.isfile(os.path.join(DIST_DIR, image_rel)),
                    f"{rel}: Book.image does not exist in dist/{image_rel}",
                )

            # CollectionPage parity checks (universe.html, es/universe.html, dossier.html)
            if "CollectionPage" in required_types:
                coll = next(n for n in nodes if n.get("@type") == "CollectionPage")
                self.assertEqual(expected_canon, coll.get("url"), f"{rel}: CollectionPage.url != canonical")
                self.assertEqual(expected_lang, coll.get("inLanguage"), f"{rel}: CollectionPage.inLanguage mismatch")
                self.assertEqual(f"{ORIGIN}/#website", (coll.get("isPartOf") or {}).get("@id"))
                about = coll.get("about")
                self.assertIsInstance(about, dict, f"{rel}: CollectionPage missing 'about' reference")
                if isinstance(about, dict) and "inLanguage" in about:
                    self.assertEqual(expected_lang, about["inLanguage"], f"{rel}: CollectionPage.about.inLanguage mismatch")

            # Press Organization sameAs must remain free of GoalChain GitHub
            if rel == "press.html":
                org = next(n for n in nodes if n.get("@type") == "Organization")
                self.assertEqual("GoalWorld", org.get("name"))
                self.assertNotIn("GoalChain", json.dumps(org))

    # 4. Canon v7.1 metadata (2027 only, zero store names, zero exact dates, zero GoalChain/Solana/crypto)
    def test_04_jsonld_canon_v7_1_metadata_and_brand_separation(self) -> None:
        for rel in LITERARY_PAGES:
            nodes, parse_errors = extract_jsonld_nodes(self.docs[rel])
            self.assertEqual([], parse_errors, f"{rel}: {parse_errors}")
            serialized = json.dumps(nodes, ensure_ascii=False)
            policy_errors = check_text_policy(serialized, f"{rel} JSON-LD")
            self.assertEqual([], policy_errors, "\n".join(policy_errors))

        # Release window metadata must state 2027 (never an exact date) on book/es-book/press JSON-LD
        for release_rel in ("book.html", "es/book.html", "press.html"):
            nodes, _ = extract_jsonld_nodes(self.docs[release_rel])
            serialized = json.dumps(nodes, ensure_ascii=False)
            self.assertIn("2027", serialized, f"{release_rel}: JSON-LD missing 2027 release window")
            self.assertIn("v7.1", serialized, f"{release_rel}: JSON-LD missing Canon v7.1 edition marker")

    # 5. dist/sitemap.xml covers all canonical EN & ES routes with valid <loc> and zero duplicates/broken entries
    def test_05_sitemap_xml_en_es_routes_validity_and_integrity(self) -> None:
        # Discover all built canonical HTML pages in dist/ (excluding 404.html and extensionless */index.html mirrors)
        expected_canonical_urls: set[str] = set()
        for root_dir, _, files in os.walk(DIST_DIR):
            for fn in files:
                if not fn.endswith(".html"):
                    continue
                rel = os.path.relpath(os.path.join(root_dir, fn), DIST_DIR).replace(os.sep, "/")
                if rel == "404.html":
                    continue
                # Skip extensionless mirrors (<slug>/index.html), keeping only root index.html
                if rel != "index.html" and rel.endswith("/index.html"):
                    continue
                url = f"{ORIGIN}/" if rel == "index.html" else f"{ORIGIN}/{rel}"
                expected_canonical_urls.add(url)

        # Explicitly verify every EN & ES literary route is in the expected set
        for spec in LITERARY_PAGES.values():
            self.assertIn(str(spec["canonical"]), expected_canonical_urls)

        errors = validate_sitemap_xml(self.sitemap_xml, DIST_DIR, expected_canonical_urls)
        self.assertEqual([], errors, "\n".join(errors))

        # Cross-check that every sitemap <loc> matches the actual <link rel="canonical"> inside its target file
        sm_root = ET.fromstring(self.sitemap_xml)
        for loc_el in sm_root.findall(f".//{{{SITEMAP_NS}}}loc"):
            loc = (loc_el.text or "").strip()
            path = urlparse(loc).path
            rel = "index.html" if path in ("", "/") else path.lstrip("/")
            with open(os.path.join(DIST_DIR, rel), encoding="utf-8") as fh:
                page_doc = parse_seo_document(fh.read())
            self.assertEqual([loc], page_doc.canonicals, f"sitemap <loc> {loc} != canonical in dist/{rel}")

    # 6. og:locale (en_US vs es_419), <html lang>, <title>, and <meta name="description"> parity & uniqueness
    def test_06_locale_html_lang_title_and_meta_description_uniqueness_and_brand_cleanliness(self) -> None:
        seen_titles: dict[str, str] = {}
        seen_descriptions: dict[str, str] = {}

        for rel, spec in LITERARY_PAGES.items():
            doc = self.docs[rel]
            errors = validate_page_locale_and_meta(
                rel, doc, str(spec["lang"]), str(spec["og_locale"])
            )
            self.assertEqual([], errors, "\n".join(errors))

            self.assertNotIn(
                doc.title,
                seen_titles,
                f"Duplicate <title> across {seen_titles.get(doc.title)} and {rel}: {doc.title!r}",
            )
            seen_titles[doc.title] = rel

            self.assertNotIn(
                doc.description,
                seen_descriptions,
                f"Duplicate <meta name='description'> across {seen_descriptions.get(doc.description)} and {rel}",
            )
            seen_descriptions[doc.description] = rel

        # Verify EN/ES pairs carry distinct localized titles & descriptions
        for en_rel, es_rel in BILINGUAL_PAIRS:
            self.assertNotEqual(self.docs[en_rel].title, self.docs[es_rel].title)
            self.assertNotEqual(self.docs[en_rel].description, self.docs[es_rel].description)

    # 7. Extensionless mirror parity (dist/<slug>/index.html) for every EN & ES literary route
    def test_07_extensionless_mirror_seo_and_schema_parity(self) -> None:
        for rel in LITERARY_PAGES:
            slug = rel[:-len(".html")]
            mirror_rel = f"{slug}/index.html"
            mirror_full = os.path.join(DIST_DIR, mirror_rel)
            self.assertTrue(os.path.isfile(mirror_full), f"Missing extensionless mirror: dist/{mirror_rel}")
            with open(mirror_full, encoding="utf-8") as fh:
                mirror_html = fh.read()
            self.assertEqual(
                self.raw_html[rel],
                mirror_html,
                f"Extensionless mirror dist/{mirror_rel} drifted from dist/{rel}",
            )

    # 8. Fail-closed mutation probes guaranteeing validator catches SEO, hreflang, schema, sitemap & canon drift
    def test_08_validator_fail_closed_mutation_probes(self) -> None:
        # Probe A: Asymmetric hreflang (ES missing reciprocal EN alternate)
        en_ok = parse_seo_document(self.raw_html["book.html"])
        es_broken_hreflang = parse_seo_document(
            self.raw_html["es/book.html"].replace(
                '<link rel="alternate" hreflang="en" href="https://goalworld.fun/book.html" />',
                "",
            )
        )
        hreflang_errs = validate_bilingual_pair_hreflang(
            en_ok, es_broken_hreflang, f"{ORIGIN}/book.html", f"{ORIGIN}/es/book.html"
        )
        self.assertTrue(hreflang_errs, "Expected validator to reject asymmetric hreflang pair")

        # Probe B: Wrong og:locale (en_US on ES page) & brand/store/exact-date leaks in meta description
        es_wrong_locale = parse_seo_document(
            self.raw_html["es/universe.html"].replace(
                'content="es_419"', 'content="en_US"'
            )
        )
        locale_errs = validate_page_locale_and_meta("es/universe.html", es_wrong_locale, "es", "es_419")
        self.assertTrue(any("og:locale" in e for e in locale_errs), f"Expected og:locale error, got {locale_errs}")

        # Probe C: Canon v7.1 & brand-policy violations in JSON-LD / meta copy
        for bad_sample, expected_tag in (
            ("Pre-order Fractured Code on Amazon Kindle today", "store/pre-order"),
            ("Releasing February 8, 2027 worldwide", "exact-date"),
            ("Lanzamiento el 8 de febrero de 2027", "exact-date"),
            ("Powered by GoalChain on Solana crypto tokens", "brand-leak"),
            ("Mileo returns to Neo-Veridia with his sister Kora Chen", "canon-regression"),
        ):
            errs = check_text_policy(bad_sample, "probe")
            self.assertTrue(
                any(expected_tag in e for e in errs),
                f"Expected '{expected_tag}' error for {bad_sample!r}, got {errs}",
            )

        # Probe D: Invalid JSON-LD syntax / bad @context
        bad_jsonld_doc = parse_seo_document(
            '<html lang="en"><head><script type="application/ld+json">{"@context":"https://evil.example","@type":"Book"}</script></head></html>'
        )
        _, jsonld_errs = extract_jsonld_nodes(bad_jsonld_doc)
        self.assertTrue(any("@context" in e for e in jsonld_errs), f"Expected @context error, got {jsonld_errs}")

        # Probe E: Sitemap duplicate, broken <loc>, and missing ES route
        corrupted_sitemap = self.sitemap_xml.replace(
            f"<loc>{ORIGIN}/es/universe.html</loc>",
            f"<loc>{ORIGIN}/ghost-page.html</loc>",
        ).replace(
            "</urlset>",
            f"  <url><loc>{ORIGIN}/book.html</loc><lastmod>2026-12-22</lastmod><priority>0.7</priority></url>\n</urlset>",
        )
        sm_errs = validate_sitemap_xml(
            corrupted_sitemap,
            DIST_DIR,
            {f"{ORIGIN}/book.html", f"{ORIGIN}/es/universe.html"},
        )
        self.assertTrue(any("duplicate" in e for e in sm_errs), f"Expected duplicate error, got {sm_errs}")
        self.assertTrue(any("broken" in e for e in sm_errs), f"Expected broken URL error, got {sm_errs}")
        self.assertTrue(any("missing canonical" in e for e in sm_errs), f"Expected missing ES route error, got {sm_errs}")


if __name__ == "__main__":
    unittest.main()
