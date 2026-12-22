"""Comprehensive unit tests for the Wave-2 Spanish Código Fracturado landing page (/es/book).

Verifies:
  1. dist/es/book.html & dist/es/book/index.html mirror parity, lang="es", canonical/hreflang,
     sitemap.xml inclusion, JSON-LD (WebPage + Book inLanguage="es"), and root-absolute assets.
  2. Canon v7.1 Spanish compliance via scripts/editorial_suite/bilingual_parity.py +
     canon/v7.1/es_glossary_v7_1.json (zero forbidden ES rules, zero forbidden glossary drifts,
     zero register-consistency warnings, Kora Vega = pareja never hermana).
  3. Strict brand separation (zero GoalChain/Solana/crypto/token/wallet/Matchday/Devnet/store/exact-date
     leaks across raw HTML and visible text) + build.mjs LITERARY_SLUGS enforcement.
  4. Kit 10366763 form wiring with data-waitlist-source="es-book-page", data-waitlist-lang="es",
     Spanish double opt-in messaging, and live Node VM verification of site.js fields[lang]
     (strictly sanitized to en|es) + zero-cookie ?ref= attribution.
  5. Clean subtle EN <-> ES language switcher between /book.html and /es/book.html.

Run:
  python3 -m unittest discover -s goalworld_site/tools/tests -p 'test_es_book_surface.py' -v
"""

from __future__ import annotations

import contextlib
import html
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(TESTS_DIR)
SITE_DIR = os.path.dirname(TOOLS_DIR)
DIST_DIR = os.path.join(SITE_DIR, "dist")
REPO_ROOT = os.path.dirname(SITE_DIR)
EDITORIAL_DIR = os.path.join(REPO_ROOT, "scripts", "editorial_suite")
GLOSSARY_PATH = os.path.join(REPO_ROOT, "canon", "v7.1", "es_glossary_v7_1.json")

for _p in (TOOLS_DIR, EDITORIAL_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bilingual_parity as bp  # noqa: E402
import check_banned_strings as cbs  # noqa: E402
import living_canon_compiler as lcc  # noqa: E402

KIT_ENDPOINT = "https://app.kit.com/forms/10366763/subscriptions"


class SurfaceInspector(HTMLParser):
    """Lightweight HTML inspector for lang, links, forms, inputs, and assets."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.html_lang: str | None = None
        self.canonical: str | None = None
        self.alternates: list[tuple[str, str]] = []
        self.og_locale: str | None = None
        self.forms: list[dict[str, str]] = []
        self.inputs: list[dict[str, str]] = []
        self.a_links: list[dict[str, str]] = []
        self.asset_urls: list[str] = []
        self.h1_count = 0
        self.nav_hrefs: list[str] = []
        self._in_site_nav = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: (v or "") for k, v in attrs}
        if tag == "html":
            self.html_lang = a.get("lang", "").strip() or None
        elif tag == "h1":
            self.h1_count += 1
        elif tag == "nav" and a.get("id") == "site-nav":
            self._in_site_nav = True
        elif tag == "link":
            rels = set(a.get("rel", "").lower().split())
            href = a.get("href", "")
            if "canonical" in rels:
                self.canonical = href
            if "alternate" in rels and a.get("hreflang"):
                self.alternates.append((a["hreflang"], href))
            if any(r in rels for r in ("stylesheet", "icon", "apple-touch-icon", "manifest", "preload")):
                if href:
                    self.asset_urls.append(href)
        elif tag == "meta" and a.get("property") == "og:locale":
            self.og_locale = a.get("content", "")
        elif tag == "form":
            self.forms.append(a)
        elif tag == "input":
            self.inputs.append(a)
        elif tag == "a":
            self.a_links.append(a)
            if self._in_site_nav and a.get("href"):
                self.nav_hrefs.append(a["href"])
        elif tag in ("img", "script", "source") and a.get("src"):
            self.asset_urls.append(a["src"])

    def handle_endtag(self, tag: str) -> None:
        if tag == "nav" and self._in_site_nav:
            self._in_site_nav = False


def _run_node_json(script: str):
    res = subprocess.run(
        ["node", "-e", script],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        raise AssertionError(
            f"Node VM script failed (rc={res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )
    return json.loads(res.stdout)


class TestEsBookSurface(unittest.TestCase):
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

        cls.es_book_path = os.path.join(DIST_DIR, "es", "book.html")
        cls.es_book_mirror_path = os.path.join(DIST_DIR, "es", "book", "index.html")
        cls.en_book_path = os.path.join(DIST_DIR, "book.html")
        cls.site_js_path = os.path.join(DIST_DIR, "assets", "js", "site.js")
        cls.build_mjs_path = os.path.join(SITE_DIR, "build.mjs")
        cls.sitemap_path = os.path.join(DIST_DIR, "sitemap.xml")

        with open(cls.es_book_path, encoding="utf-8") as fh:
            cls.es_html = fh.read()
        with open(cls.es_book_mirror_path, encoding="utf-8") as fh:
            cls.es_mirror_html = fh.read()
        with open(cls.en_book_path, encoding="utf-8") as fh:
            cls.en_html = fh.read()
        with open(cls.site_js_path, encoding="utf-8") as fh:
            cls.site_js = fh.read()
        with open(cls.build_mjs_path, encoding="utf-8") as fh:
            cls.build_mjs = fh.read()
        with open(cls.sitemap_path, encoding="utf-8") as fh:
            cls.sitemap_xml = fh.read()

        cls.es_doc = SurfaceInspector()
        cls.es_doc.feed(cls.es_html)
        cls.es_text = cbs.visible_text(cls.es_html)

        cls.en_doc = SurfaceInspector()
        cls.en_doc.feed(cls.en_html)

        cls.glossary = bp.load_glossary(GLOSSARY_PATH)

    def test_dist_files_metadata_mirror_parity_and_assets(self) -> None:
        self.assertTrue(os.path.isfile(self.es_book_path), "dist/es/book.html missing")
        self.assertTrue(os.path.isfile(self.es_book_mirror_path), "dist/es/book/index.html mirror missing")
        self.assertEqual(self.es_html, self.es_mirror_html, "dist/es/book/index.html drifted from dist/es/book.html")

        self.assertEqual("es", self.es_doc.html_lang)
        self.assertEqual("es_419", self.es_doc.og_locale)
        self.assertEqual("https://goalworld.fun/es/book.html", self.es_doc.canonical)
        self.assertEqual(1, self.es_doc.h1_count)
        self.assertIn("<loc>https://goalworld.fun/es/book.html</loc>", self.sitemap_xml)

        # Every local asset URL on /es/book must be root-absolute so both /es/book.html and /es/book/ resolve cleanly
        self.assertTrue(self.es_doc.asset_urls, "Expected local asset references in dist/es/book.html")
        for url in self.es_doc.asset_urls:
            if url.startswith(("http://", "https://")):
                continue
            self.assertTrue(url.startswith("/"), f"Non-root-absolute asset path on /es/book: {url!r}")

        # JSON-LD WebPage + Book with inLanguage='es'
        ld_blocks = re.findall(r'<script type="application/ld\+json">([\s\S]*?)</script>', self.es_html)
        self.assertTrue(ld_blocks, "Missing JSON-LD on dist/es/book.html")
        graph = []
        for blk in ld_blocks:
            parsed = json.loads(blk)
            graph.extend(parsed["@graph"] if isinstance(parsed.get("@graph"), list) else [parsed])

        wp = next((n for n in graph if n.get("@type") == "WebPage"), None)
        book = next((n for n in graph if n.get("@type") == "Book"), None)
        self.assertIsNotNone(wp, "Missing WebPage JSON-LD node")
        self.assertEqual("es", wp.get("inLanguage"))
        self.assertEqual("https://goalworld.fun/es/book.html", wp.get("url"))
        self.assertIsNotNone(book, "Missing Book JSON-LD node")
        self.assertEqual("es", book.get("inLanguage"))
        self.assertEqual("Las Guerras Neuronales: Código Fracturado", book.get("name"))
        self.assertEqual("Nico Pez", book.get("author", {}).get("name"))

    def test_bilingual_parity_es_canon_v7_1_forbidden_and_register_checks(self) -> None:
        # 1. Zero forbidden_es_rules violations via bilingual_parity.py
        forbidden_hits = bp._check_forbidden_es_rules("es/book.html", self.es_text, self.glossary)
        self.assertEqual(
            [],
            [f.to_dict() for f in forbidden_hits],
            f"bilingual_parity forbidden ES Canon v7.1 violations: {[f.to_dict() for f in forbidden_hits]}",
        )

        # 2. Also run forbidden_es_rules on raw HTML (catches alt/meta/json-ld leaks)
        raw_forbidden = bp._check_forbidden_es_rules("es/book.html(raw)", self.es_html, self.glossary)
        self.assertEqual(
            [],
            [f.to_dict() for f in raw_forbidden],
            f"bilingual_parity forbidden ES hits in raw HTML: {[f.to_dict() for f in raw_forbidden]}",
        )

        # 3. Zero forbidden glossary term drifts from locked_terms[*].forbidden_es
        _, _, gloss_hits = bp._check_glossary_compliance("es/book.html", "", self.es_text, self.glossary)
        self.assertEqual(
            [],
            [f.to_dict() for f in gloss_hits],
            f"Forbidden Spanish glossary terms detected: {[f.to_dict() for f in gloss_hits]}",
        )

        # 4. Clean neutral literary Spanish register (zero voseo/tuteo mix or peninsular vosotros warnings)
        reg_hits = bp._check_register_consistency("es/book.html", self.es_text, self.glossary, target_register="neutral")
        self.assertEqual(
            [],
            [f.to_dict() for f in reg_hits],
            f"Register consistency warnings on dist/es/book.html: {[f.to_dict() for f in reg_hits]}",
        )

    def test_positive_canon_v7_1_facts_and_kora_partner(self) -> None:
        required_literals = (
            "Las Guerras Neuronales",
            "Código Fracturado",
            "15 capítulos + epílogo",
            "Mileo Chen",
            "Kora Vega",
            "Emma Lockhart",
            "Sierra Catalano",
            "Neo-Citania",
            "158.ª hoja",
            "Espiral de la Serpiente",
            "Protocolo 23-R",
            "El Vínculo",
            "Red Yggdrasil",
            "Los Fracturados",
            "El Arquitecto",
            "432 Hz",
            "528 Hz",
            "$0.99",
            "$3.99",
            "2027",
            "Nico Pez",
            "Made with AI",
            "sin narración sintética",
        )
        for term in required_literals:
            self.assertIn(term, self.es_text, f"Missing mandatory Canon v7.1 Spanish term: {term!r}")

        # Kora Vega explicitly identified as Mileo's pareja — NEVER hermana/hermano/sister/Kora Chen
        self.assertRegex(
            self.es_text,
            r"Kora\s+Vega[^.!?\n]{0,160}\bpareja\b|\bpareja\b[^.!?\n]{0,160}Kora\s+Vega",
            "dist/es/book.html must explicitly identify Kora Vega as Mileo's pareja",
        )
        self.assertNotRegex(
            self.es_html,
            re.compile(r"\bhermanas?\b|\bhermanos?\b|\bsisters?\b|\bsiblings?\b|\bKora\s+Chen\b", re.IGNORECASE),
            "dist/es/book.html must never contain hermana/hermano/sister/sibling/Kora Chen",
        )

        # Direct link to EN Chapter 1 Reader (/reader.html) and privacy policy (/privacy.html)
        hrefs = {a.get("href", "") for a in self.es_doc.a_links}
        self.assertIn("/reader.html", hrefs, "Missing link to EN Chapter 1 Reader (/reader.html)")
        self.assertIn("/privacy.html", hrefs, "Missing link to /privacy.html")

    def test_zero_brand_store_exact_date_leaks_and_build_separation(self) -> None:
        # build.mjs must enforce LITERARY_SLUGS brand separation on es/book
        self.assertRegex(
            self.build_mjs,
            r'LITERARY_SLUGS\s*=\s*new\s+Set\(\[[^\]]*"es/book"',
            'build.mjs LITERARY_SLUGS must include "es/book"',
        )

        forbidden_patterns = (
            r"\bGoalChain\b",
            r"\bSolana\b",
            r"\bcrypto(?:currency)?\b",
            r"\bcripto(?:monedas?|activos?)?\b",
            r"\btokens?\b",
            r"\bwallets?\b",
            r"\bbilleteras?\s+digital",
            r"\bblockchain\b",
            r"\bweb3\b",
            r"\bNFTs?\b",
            r"\bMatchday\b",
            r"\bDevnet\b",
            r"play\.goalworld\.fun",
            r"\bAmazon\b",
            r"\bKindle\b",
            r"\bKDP\b",
            r"\bApple\s+Books\b",
            r"\bKobo\b",
            r"\bBarnes\s*(?:&|and)\s*Noble\b",
            r"\bAudible\b",
            r"\bpre[- ]?order\b",
            r"\bpre[- ]?venta\b",
            r"\bprerreserva\b",
            r"\bNeo[- ]Veridia\b",
            r"\bAI\s+voices?\b",
            r"\bvoces?\s+(?:de\s+|con\s+)?IA\b",
            r"\b\d{1,2}\s+de\s+(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre)\s+de\s+2027\b",
            r"\b(?:Feb(?:ruary)?|Jan(?:uary)?|Mar(?:ch)?)\s+\d{1,2},?\s+2027\b",
            r"\b2027-(?:0[1-9]|1[0-2])\b",
        )
        for pat in forbidden_patterns:
            rx = re.compile(pat, re.IGNORECASE)
            self.assertNotRegex(self.es_html, rx, f"Forbidden leak in raw dist/es/book.html: {pat}")
            self.assertNotRegex(self.es_text, rx, f"Forbidden leak in visible dist/es/book.html: {pat}")

        # check_banned_strings strict passes on dist/es/book.html
        self.assertEqual(0, cbs.main([self.es_book_path, "--strict"]))

    def test_language_switcher_en_es_bidirectional_and_nav_intact(self) -> None:
        es_hrefs = {a.get("href", "") for a in self.es_doc.a_links}
        en_hrefs = {a.get("href", "") for a in self.en_doc.a_links}
        self.assertIn("/book.html", es_hrefs, "dist/es/book.html missing language switcher link to /book.html")
        self.assertIn("/es/book.html", en_hrefs, "dist/book.html missing language switcher link to /es/book.html")

        # hreflang alternate links present on both pages
        self.assertIn(("en", "https://goalworld.fun/book.html"), self.es_doc.alternates)
        self.assertIn(("es", "https://goalworld.fun/es/book.html"), self.es_doc.alternates)
        self.assertIn(("en", "https://goalworld.fun/book.html"), self.en_doc.alternates)
        self.assertIn(("es", "https://goalworld.fun/es/book.html"), self.en_doc.alternates)

        # Main header nav layout untouched (identical links on EN and ES book pages)
        self.assertEqual(self.en_doc.nav_hrefs, self.es_doc.nav_hrefs)

    def test_kit_10366763_form_attributes_and_spanish_double_opt_in(self) -> None:
        kit_forms = [f for f in self.es_doc.forms if f.get("data-kit-endpoint") == KIT_ENDPOINT]
        self.assertEqual(1, len(kit_forms), "Expected exactly one Kit 10366763 waitlist form on /es/book")
        kf = kit_forms[0]
        self.assertEqual(KIT_ENDPOINT, kf.get("action"))
        self.assertEqual("post", kf.get("method"))
        self.assertEqual("10366763", kf.get("data-sv-form"))
        self.assertIn("data-waitlist-form", kf)
        self.assertEqual("es-book-page", kf.get("data-waitlist-source"))
        self.assertEqual("es", kf.get("data-waitlist-lang"))

        email_inputs = [i for i in self.es_doc.inputs if i.get("type") == "email" and i.get("name") == "email_address"]
        arc_inputs = [i for i in self.es_doc.inputs if i.get("type") == "checkbox" and i.get("name") == "arc_interest"]
        self.assertEqual(1, len(email_inputs), "Missing email_address input")
        self.assertEqual(1, len(arc_inputs), "Missing optional arc_interest checkbox")

        # Double opt-in confirmation copy in Spanish (visible + noscript)
        unescaped_html = html.unescape(self.es_html)
        self.assertRegex(unescaped_html, re.compile(r"doble\s+opt-in", re.IGNORECASE))
        self.assertRegex(unescaped_html, re.compile(r"enlace\s+de\s+confirmaci[oó]n", re.IGNORECASE))
        self.assertRegex(self.es_text, re.compile(r"doble\s+opt-in", re.IGNORECASE))
        self.assertRegex(self.es_text, re.compile(r"enlace\s+de\s+confirmaci[oó]n", re.IGNORECASE))

    def test_site_js_fields_lang_and_zero_cookie_attribution_node_vm(self) -> None:
        # Static zero-cookie / zero-storage verification
        for forbidden in ("document.cookie", "localStorage", "sessionStorage", "indexedDB"):
            self.assertNotIn(forbidden, self.site_js, f"site.js must never use {forbidden}")

        js_path_json = json.dumps(self.site_js_path)
        node_script = f"""
const fs = require("node:fs");
const vm = require("node:vm");
const code = fs.readFileSync({js_path_json}, "utf8");

function runSubmit(opts) {{
  const calls = [];
  let submitHandler = null;
  let lastStatusText = "";
  class FakeFormData {{
    constructor() {{ this.entries = []; }}
    append(k, v) {{ this.entries.push([k, v]); }}
  }}
  const emailEl = {{
    value: "lector@ejemplo.org",
    addEventListener: () => {{}},
    removeAttribute: () => {{}},
    setAttribute: () => {{}},
    focus: () => {{}},
  }};
  const arcEl = {{ checked: !!opts.arc }};
  const submitBtn = {{ disabled: false, textContent: "Enviar" }};
  const statusEl = {{
    hidden: true,
    className: "",
    textContent: "",
    appendChild: (node) => {{ lastStatusText += typeof node === "string" ? node : (node.textContent || ""); }},
  }};
  const attrs = {{
    "data-kit-endpoint": "https://app.kit.com/forms/10366763/subscriptions",
    "data-waitlist-source": opts.source || null,
    "data-waitlist-lang": opts.lang !== undefined ? opts.lang : null,
    "data-page-slug": opts.pageSlug || null,
  }};
  const formEl = {{
    getAttribute: (k) => (Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null),
    querySelector: (sel) => {{
      if (sel === 'input[type="email"]') return emailEl;
      if (sel === 'input[type="checkbox"]') return arcEl;
      if (sel === 'button[type="submit"]') return submitBtn;
      if (sel === '[data-waitlist-status]') return statusEl;
      return null;
    }},
    addEventListener: (ev, fn) => {{ if (ev === "submit") submitHandler = fn; }},
    reset: () => {{}},
  }};
  const noopDoc = {{
    querySelector: (sel) => (sel === "[data-waitlist-form]" ? formEl : null),
    querySelectorAll: () => [],
    getElementById: () => null,
    addEventListener: () => {{}},
    createTextNode: (t) => t,
    documentElement: {{ clientHeight: 800, lang: opts.docLang || "en" }},
  }};
  const sandbox = {{
    window: {{
      matchMedia: () => ({{ matches: true }}),
      location: {{ search: opts.search || "", pathname: opts.pathname || "/es/book.html", hash: "" }},
      addEventListener: () => {{}},
    }},
    document: noopDoc,
    location: {{ hash: "" }},
    matchMedia: () => ({{ matches: true }}),
    URLSearchParams,
    FormData: FakeFormData,
    fetch: (url, fetchOpts) => {{
      calls.push({{ url, fields: Object.fromEntries(fetchOpts.body.entries) }});
      return Promise.resolve({{ ok: true, json: () => Promise.resolve({{ status: "success" }}) }});
    }},
  }};
  sandbox.window.window = sandbox.window;
  sandbox.self = sandbox.window;
  sandbox.globalThis = sandbox;
  vm.runInNewContext(code, sandbox);
  const A = sandbox.window.GWAttribution;
  submitHandler({{ preventDefault: () => {{}} }});
  return new Promise((resolve) => setImmediate(() => resolve({{
    call: calls[0],
    status: lastStatusText,
    sanitizeMatrix: {{
      es: A.sanitizeLang("es"),
      esUpper: A.sanitizeLang("  ES-AR  "),
      en: A.sanitizeLang("en"),
      frFallback: A.sanitizeLang("fr"),
      xssFallback: A.sanitizeLang("es<script>"),
      emptyFallback: A.sanitizeLang(""),
      esPathSlug: A.resolveSource("?ref=x-es01", "/es/book.html", "es-book-page"),
      esMirrorSlug: A.resolveSource("?utm_source=ig-es02", "/es/book/", "es-book-page"),
    }},
  }})));
}}

Promise.all([
  runSubmit({{ source: "es-book-page", lang: "es", pageSlug: "es-book", pathname: "/es/book.html", search: "", arc: true }}),
  runSubmit({{ source: "es-book-page", lang: "es", pageSlug: "es-book", pathname: "/es/book.html", search: "?ref=x-es01", arc: false }}),
  runSubmit({{ source: "es-book-page", lang: "fr-evil", pageSlug: "es-book", pathname: "/es/book.html", search: "", arc: false }}),
  runSubmit({{ source: "book-page", lang: "en", pathname: "/book.html", search: "?ref=x-h01", arc: false }}),
  runSubmit({{ source: "es-book-page", lang: "", docLang: "es", pathname: "/es/book/", search: "?utm_source=threads-es03", arc: false }}),
]).then((results) => console.log(JSON.stringify(results)));
"""
        results = _run_node_json(node_script)
        es_default, es_ref, evil_lang, en_ref, doc_lang_fallback = results

        # 1. ES default (no ?ref=) -> fields[lang]=es, fields[source]=es-book-page, Spanish double opt-in confirmation
        self.assertEqual(KIT_ENDPOINT, es_default["call"]["url"])
        self.assertEqual("es", es_default["call"]["fields"]["fields[lang]"])
        self.assertEqual("es-book-page", es_default["call"]["fields"]["fields[source]"])
        self.assertEqual("fc-v71-2027", es_default["call"]["fields"]["fields[funnel]"])
        self.assertEqual("yes", es_default["call"]["fields"]["fields[arc_interest]"])
        self.assertIn("doble opt-in", es_default["status"].lower())

        # 2. ES with ?ref=x-es01 -> fields[lang]=es, fields[source]=es-book:x-es01
        self.assertEqual("es", es_ref["call"]["fields"]["fields[lang]"])
        self.assertEqual("es-book:x-es01", es_ref["call"]["fields"]["fields[source]"])
        self.assertEqual("no", es_ref["call"]["fields"]["fields[arc_interest]"])

        # 3. Invalid/untrusted lang value -> strictly sanitized to "en"
        self.assertEqual("en", evil_lang["call"]["fields"]["fields[lang]"])

        # 4. EN with ?ref=x-h01 -> fields[lang]=en, fields[source]=book:x-h01
        self.assertEqual("en", en_ref["call"]["fields"]["fields[lang]"])
        self.assertEqual("book:x-h01", en_ref["call"]["fields"]["fields[source]"])

        # 5. Document lang="es" fallback + ?utm_source= on /es/book/ mirror
        self.assertEqual("es", doc_lang_fallback["call"]["fields"]["fields[lang]"])
        self.assertEqual("es-book:threads-es03", doc_lang_fallback["call"]["fields"]["fields[source]"])

        # 6. Sanitization matrix
        m = es_default["sanitizeMatrix"]
        self.assertEqual("es", m["es"])
        self.assertEqual("es", m["esUpper"])
        self.assertEqual("en", m["en"])
        self.assertEqual("en", m["frFallback"])
        self.assertEqual("en", m["xssFallback"])
        self.assertEqual("en", m["emptyFallback"])
        self.assertEqual("es-book:x-es01", m["esPathSlug"])
        self.assertEqual("es-book:ig-es02", m["esMirrorSlug"])

    def test_living_canon_compiler_scans_es_book_and_blocks_spanish_drifts(self) -> None:
        # 1. Live compiler pass must scan BOTH dist/es/book.html and dist/es/book/index.html
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = lcc.main(["--strict", "--json"])
        self.assertEqual(0, rc, msg=f"stderr={err.getvalue()}\nstdout={out.getvalue()}")
        report = json.loads(out.getvalue())
        art_by_path = {a["path"]: a for a in report["artifacts"]}
        self.assertIn("goalworld_site/dist/es/book.html", art_by_path)
        self.assertIn("goalworld_site/dist/es/book/index.html", art_by_path)
        self.assertEqual("verified", art_by_path["goalworld_site/dist/es/book.html"]["status"])
        self.assertEqual("verified", art_by_path["goalworld_site/dist/es/book/index.html"]["status"])
        dist_target = next(t for t in report["targets"] if t["id"] == "dist_literary_surfaces")
        self.assertTrue(dist_target["metrics"]["es_book_scanned"])

        # 2. Inject Spanish Canon v7.1 drifts + crypto/store/exact-date + mirror drift into temp dist
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_dist = os.path.join(tmpdir, "dist")
            for rel in ("book.html", "universe.html", "es/book.html", "es/book/index.html"):
                dst = os.path.join(tmp_dist, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(os.path.join(DIST_DIR, rel), dst)

            es_copy = os.path.join(tmp_dist, "es", "book.html")
            es_mirror_copy = os.path.join(tmp_dist, "es", "book", "index.html")
            poisoned = self.es_html.replace(
                "</main>",
                "<p>Kora Vega es la hermana de Mileo. Criptomonedas en Amazon el 15 de marzo de 2027.</p></main>",
            )
            with open(es_copy, "w", encoding="utf-8") as fh:
                fh.write(poisoned)
            # Diverge mirror so nested es/book/index.html parity check also triggers
            with open(es_mirror_copy, "w", encoding="utf-8") as fh:
                fh.write(self.es_html.replace("</main>", "<p>Solo Solana en mirror.</p></main>"))

            out2, err2 = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out2), contextlib.redirect_stderr(err2):
                rc2 = lcc.main(["--dist", tmp_dist, "--strict", "--json"])
            self.assertEqual(1, rc2, msg=f"Expected failure on Spanish drifts, got rc={rc2}")
            rep2 = json.loads(out2.getvalue())
            codes = {f["code"] for f in rep2["findings"]}
            for expected in (
                "canon-kora-hermana-drift",
                "brand-crypto",
                "store-amazon",
                "release-exact-month-day-2027",
                "dist-mirror-parity-drift",
                "brand-solana",
            ):
                self.assertIn(expected, codes, f"Missing expected finding {expected!r}; got {sorted(codes)}")

    def test_sanitize_lang_adversarial_edge_cases_node_vm(self) -> None:
        js_path_json = json.dumps(self.site_js_path)
        node_script = f"""
const fs = require("node:fs");
const vm = require("node:vm");
const code = fs.readFileSync({js_path_json}, "utf8");
const calls = [];
let submitHandler = null;
class FakeFormData {{
  constructor() {{ this.entries = []; }}
  append(k, v) {{ this.entries.push([k, v]); }}
}}
const formEl = {{
  getAttribute: (k) => ({{
    "data-kit-endpoint": "https://app.kit.com/forms/10366763/subscriptions",
    "data-waitlist-source": "es-book-page",
    "data-waitlist-lang": "es-evil<script>",
    "data-page-slug": "es-book",
  }}[k] || null),
  querySelector: (sel) => {{
    if (sel === 'input[type="email"]') return {{ value: "lector@ejemplo.org", addEventListener: () => {{}}, removeAttribute: () => {{}}, setAttribute: () => {{}}, focus: () => {{}} }};
    if (sel === 'input[type="checkbox"]') return {{ checked: false }};
    if (sel === 'button[type="submit"]') return {{ disabled: false, textContent: "Enviar" }};
    if (sel === '[data-waitlist-status]') return {{ hidden: true, className: "", textContent: "", appendChild: () => {{}} }};
    return null;
  }},
  addEventListener: (ev, fn) => {{ if (ev === "submit") submitHandler = fn; }},
  reset: () => {{}},
}};
const sandbox = {{
  window: {{ matchMedia: () => ({{ matches: true }}), location: {{ search: "", pathname: "/es/book.html", hash: "" }}, addEventListener: () => {{}} }},
  document: {{
    querySelector: (sel) => (sel === "[data-waitlist-form]" ? formEl : null),
    querySelectorAll: () => [],
    getElementById: () => null,
    addEventListener: () => {{}},
    createTextNode: (t) => t,
    documentElement: {{ clientHeight: 800, lang: "es" }},
  }},
  location: {{ hash: "" }},
  matchMedia: () => ({{ matches: true }}),
  URLSearchParams,
  FormData: FakeFormData,
  fetch: (url, opts) => {{ calls.push(Object.fromEntries(opts.body.entries)); return Promise.resolve({{ ok: true, json: () => Promise.resolve({{ status: "success" }}) }}); }},
}};
sandbox.window.window = sandbox.window;
sandbox.self = sandbox.window;
sandbox.globalThis = sandbox;
vm.runInNewContext(code, sandbox);
const S = sandbox.window.GWAttribution.sanitizeLang;
submitHandler({{ preventDefault: () => {{}} }});
setImmediate(() => {{
  console.log(JSON.stringify({{
    validEs: [S("ES "), S("  es\\t"), S("ES-419"), S("es_MX"), S("es-es")],
    rejectedToEn: [
      S("es-evil<script>"),
      S("es-"),
      S("es_"),
      S("es_../../etc"),
      S("es-1234"),
      S("es-mx-extra"),
      S("EN"),
      S("fr-FR"),
      S(""),
      S("   "),
      S(null),
      S(undefined),
      S(42),
      S(["es"]),
      S({{ toString: () => "es" }}),
      S("es-" + "a".repeat(200)),
    ],
    submittedLang: calls[0]["fields[lang]"],
  }}));
}});
"""
        data = _run_node_json(node_script)
        self.assertEqual(["es", "es", "es", "es", "es"], data["validEs"])
        self.assertTrue(
            all(v == "en" for v in data["rejectedToEn"]),
            f"All malformed/adversarial inputs must fall back strictly to 'en': {data['rejectedToEn']}",
        )
        self.assertEqual("en", data["submittedLang"])

    def test_es_book_wcag_landmarks_a11y_and_lang_attributes(self) -> None:
        class A11yInspector(HTMLParser):
            def __init__(self) -> None:
                super().__init__(convert_charrefs=True)
                self.html_lang = ""
                self.landmarks: dict[str, list[dict[str, str]]] = {
                    "header": [],
                    "nav": [],
                    "main": [],
                    "footer": [],
                }
                self.skip_links: list[dict[str, str]] = []
                self.ids: list[str] = []
                self.label_fors: list[str] = []
                self.aria_refs: list[tuple[str, str]] = []
                self.pos_tabindex: list[str] = []
                self.missing_alt_imgs: list[str] = []
                self.heading_levels: list[int] = []

            def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
                a = {k: (v or "") for k, v in attrs}
                if tag == "html":
                    self.html_lang = a.get("lang", "")
                if tag in self.landmarks:
                    self.landmarks[tag].append(a)
                if tag == "a" and "skip-link" in a.get("class", "").split():
                    self.skip_links.append(a)
                if "id" in a and a["id"]:
                    self.ids.append(a["id"])
                if tag == "label" and a.get("for"):
                    self.label_fors.append(a["for"])
                for attr in ("aria-describedby", "aria-labelledby", "aria-controls"):
                    for ref in a.get(attr, "").split():
                        self.aria_refs.append((attr, ref))
                if a.get("tabindex"):
                    try:
                        if int(a["tabindex"]) > 0:
                            self.pos_tabindex.append(f"{tag}[tabindex={a['tabindex']}]")
                    except ValueError:
                        pass
                if tag == "img" and not a.get("alt", "").strip():
                    self.missing_alt_imgs.append(a.get("src", "<unknown>"))
                if len(tag) == 2 and tag[0] == "h" and tag[1].isdigit():
                    self.heading_levels.append(int(tag[1]))

        p = A11yInspector()
        p.feed(self.es_html)

        self.assertEqual("es", p.html_lang)
        self.assertEqual(1, len(p.landmarks["header"]), "Expected 1 <header> banner landmark")
        self.assertEqual(1, len(p.landmarks["nav"]), "Expected 1 <nav> landmark")
        self.assertEqual(1, len(p.landmarks["main"]), "Expected 1 <main> landmark")
        self.assertEqual(1, len(p.landmarks["footer"]), "Expected 1 <footer> landmark")
        self.assertEqual("main", p.landmarks["main"][0].get("id"))
        self.assertEqual("Main", p.landmarks["nav"][0].get("aria-label"))
        self.assertTrue(any(sl.get("href") == "#main" for sl in p.skip_links), "Missing skip-link to #main")

        # WCAG 3.1.2 Language of Parts: English shared chrome declares lang="en" inside <html lang="es">
        self.assertEqual("en", p.landmarks["header"][0].get("lang"))
        self.assertEqual("en", p.landmarks["footer"][0].get("lang"))
        self.assertEqual("en", p.skip_links[0].get("lang"))

        # Zero duplicate IDs, zero broken label/ARIA references, zero positive tabindex, all imgs have alt
        id_set = set(p.ids)
        self.assertEqual(len(p.ids), len(id_set), f"Duplicate IDs on dist/es/book.html: {[i for i in id_set if p.ids.count(i) > 1]}")
        self.assertEqual([], [f for f in p.label_fors if f not in id_set], "Broken label[for] references")
        self.assertEqual([], [r for r in p.aria_refs if r[1] not in id_set], "Broken ARIA ID references")
        self.assertEqual([], p.pos_tabindex, "Positive tabindex values forbidden")
        self.assertEqual([], p.missing_alt_imgs, "Images missing non-empty alt text")

        # Heading outline: exactly one h1 and never jumps down more than 1 level (e.g. h1 -> h3)
        self.assertEqual(1, p.heading_levels.count(1))
        for prev, curr in zip(p.heading_levels, p.heading_levels[1:]):
            self.assertLessEqual(curr - prev, 1, f"Skipped heading level h{prev} -> h{curr}")

    def test_spanish_quote_card_studio_presets_and_canvas_export_node_vm(self) -> None:
        # dist/es/book.html wires 3 Spanish quote-card studio cards with copy + 1080x1350 PNG export buttons
        self.assertEqual(3, self.es_html.count('data-quote-card data-quote-preset="es"'))
        self.assertEqual(3, self.es_html.count("data-quote-card-export"))
        self.assertEqual(3, self.es_html.count("data-copy-quote="))

        rjs_path = os.path.join(DIST_DIR, "assets", "js", "reader-ui.js")
        rjs_path_json = json.dumps(rjs_path)
        node_script = f"""
const fs = require("node:fs");
const vm = require("node:vm");
const code = fs.readFileSync({rjs_path_json}, "utf8");
const drawnTexts = [];
const downloads = [];
const canvasDims = [];

class FakeEl {{
  constructor(tag, attrs = {{}}, text = "") {{
    this.tagName = tag.toUpperCase();
    this.attrs = {{ ...attrs }};
    this.children = [];
    this.parentNode = null;
    this.textContent = text;
    this.style = {{}};
    this.classList = {{ add() {{}}, remove() {{}} }};
    this.listeners = {{}};
  }}
  appendChild(c) {{ c.parentNode = this; this.children.push(c); return c; }}
  removeChild(c) {{ this.children = this.children.filter((x) => x !== c); return c; }}
  getAttribute(k) {{ return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; }}
  setAttribute(k, v) {{ this.attrs[k] = String(v); }}
  removeAttribute(k) {{ delete this.attrs[k]; }}
  hasAttribute(k) {{ return Object.prototype.hasOwnProperty.call(this.attrs, k); }}
  addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }}
  click() {{
    if (this.tagName === "A") downloads.push({{ download: this.getAttribute("download"), href: this.getAttribute("href") }});
    (this.listeners.click || []).forEach((fn) => fn({{ preventDefault() {{}} }}));
  }}
  getContext() {{
    canvasDims.push([this.width, this.height]);
    return {{
      createRadialGradient: () => ({{ addColorStop() {{}} }}),
      createLinearGradient: () => ({{ addColorStop() {{}} }}),
      fillRect() {{}},
      strokeRect() {{}},
      measureText: (t) => ({{ width: String(t).length * 20 }}),
      fillText: (t) => drawnTexts.push(String(t)),
    }};
  }}
  toBlob(cb) {{ cb({{ size: 2048, type: "image/png" }}); }}
  querySelector(sel) {{ return this.querySelectorAll(sel)[0] || null; }}
  querySelectorAll(sel) {{
    const out = [];
    const parts = sel.split(",").map((s) => s.trim());
    const walk = (n) => {{
      if (parts.some((p) => {{
        if (p.startsWith("[") && p.endsWith("]")) return n.hasAttribute(p.slice(1, -1));
        return n.tagName.toLowerCase() === p;
      }})) out.push(n);
      n.children.forEach(walk);
    }};
    this.children.forEach(walk);
    return out;
  }}
}}

const root = new FakeEl("body");
const cardEs = new FakeEl("div", {{ "data-quote-card": "", "data-quote-preset": "es" }});
cardEs.appendChild(new FakeEl("blockquote", {{}}, "«El duelo no era un error del sistema. El duelo era el recibo del amor.»"));
const foot = new FakeEl("div", {{ class: "quote-card-foot" }});
foot.appendChild(new FakeEl("cite", {{}}, "Mileo Chen · Capítulo 1"));
const btnEs = new FakeEl("button", {{ type: "button", "data-quote-card-export": "" }});
btnEs.appendChild(new FakeEl("span", {{ "data-export-label": "" }}, "Guardar tarjeta PNG"));
foot.appendChild(btnEs);
cardEs.appendChild(foot);
root.appendChild(cardEs);

const sandbox = {{
  window: {{
    matchMedia: () => ({{ matches: false }}),
    requestAnimationFrame: (cb) => {{ cb(); return 1; }},
    cancelAnimationFrame() {{}},
    setTimeout: () => 1,
    clearTimeout() {{}},
    addEventListener() {{}},
  }},
  document: {{
    body: root,
    documentElement: {{ clientHeight: 800, lang: "es" }},
    createElement: (tag) => new FakeEl(tag),
    querySelector: (sel) => root.querySelector(sel),
    querySelectorAll: (sel) => root.querySelectorAll(sel),
    getElementById: () => null,
    addEventListener() {{}},
  }},
  navigator: {{}},
  URL: {{ createObjectURL: () => "blob:mock-es-png", revokeObjectURL() {{}} }},
}};
sandbox.window.window = sandbox.window;
sandbox.self = sandbox.window;
sandbox.globalThis = sandbox;
vm.runInNewContext(code, sandbox);

btnEs.click();
console.log(JSON.stringify({{
  presets: Object.keys(sandbox.window.GWQuoteCardPresets || {{}}),
  esPreset: sandbox.window.GWQuoteCardPresets.es,
  esUniversePreset: sandbox.window.GWQuoteCardPresets["es-universe"],
  canvasDims,
  downloads,
  drawnTexts,
  btnLabelAfter: btnEs.querySelector("[data-export-label]").textContent,
}}));
"""
        res = _run_node_json(node_script)
        self.assertIn("es", res["presets"])
        self.assertIn("es-universe", res["presets"])
        self.assertEqual("goalworld.fun/es/book", res["esPreset"]["watermark"])
        self.assertEqual("goalworld.fun/es/universe", res["esUniversePreset"]["watermark"])
        self.assertEqual([[1080, 1350]], res["canvasDims"])
        self.assertEqual("codigo-fracturado-mileo-chen-capitulo-1.png", res["downloads"][0]["download"])
        self.assertEqual("Tarjeta guardada", res["btnLabelAfter"])
        self.assertTrue(any("LAS GUERRAS NEURONALES" in t for t in res["drawnTexts"]))
        self.assertTrue(any("Código Fracturado · Nico Pez · 2027" in t for t in res["drawnTexts"]))
        self.assertTrue(any("15 capítulos + epílogo  ·  Neo-Citania, 2148" in t for t in res["drawnTexts"]))
        self.assertTrue(any("goalworld.fun/es/book" in t for t in res["drawnTexts"]))


if __name__ == "__main__":
    unittest.main()
