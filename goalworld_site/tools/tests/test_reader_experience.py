"""Comprehensive automated tests for the Fractured Code Reader, Character & World
Dossier, Brand-Separated Press Kit, Canon v7.1 Guards, and JS Syntax.

Run: python3 -m unittest discover -s tools/tests -v
"""
import json
import os
import re
import subprocess
import sys
import unittest
import zipfile
from html.parser import HTMLParser

TOOLS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE_DIR = os.path.dirname(TOOLS_DIR)
REPO_ROOT = os.path.dirname(SITE_DIR)
SRC_DIR = os.path.join(SITE_DIR, "src")
DIST_DIR = os.path.join(SITE_DIR, "dist")
EDITORIAL_DIR = os.path.join(REPO_ROOT, "scripts", "editorial_suite")
ES_GLOSSARY_PATH = os.path.join(REPO_ROOT, "canon", "v7.1", "es_glossary_v7_1.json")

for _p in (TOOLS_DIR, EDITORIAL_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import bilingual_parity as bp
import check_banned_strings as cbs

LITERARY_PAGES = ("book.html", "reader.html", "dossier.html", "press.html")

BRAND_FORBIDDEN_PATTERNS = (
    r"\bGoalChain\b",
    r"\bSolana\b",
    r"\bcrypto\b",
    r"\btokens?\b",
    r"\bblockchain\b",
    r"\bweb3\b",
    r"\bwallet\b",
    r"\bMatchday\b",
    r"\bDevnet\b",
    r"play\.goalworld\.fun",
    r"\bNFTs?\b",
)

STORE_FORBIDDEN_PATTERNS = (
    r"\bAmazon\b",
    r"\bKindle\b",
    r"\bKobo\b",
    r"Apple\s+Books",
    r"\bGumroad\b",
    r"Barnes\s*(?:&|and)\s*Noble",
    r"\bKDP\b",
    r"\bpre-?order\b",
)

EXACT_DATE_FORBIDDEN_PATTERNS = (
    r"\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s*2027)?\b",
    r"\b\d{1,2}\s+(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+2027\b",
    r"\b2027-\d{2}-\d{2}\b",
)


class PageStructureInspector(HTMLParser):
    """Collects semantic HTML attributes, meta/OG tags, forms, tabs, and controls."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids = set()
        self.meta_names = {}
        self.meta_props = {}
        self.canonicals = []
        self.links = []
        self.imgs = []
        self.forms = []
        self.inputs = []
        self.buttons = []
        self.tablists = []
        self.tabs = []
        self.tabpanels = []
        self.progressbars = []
        self.quote_cards = 0
        self.reader_surfaces = []
        self.lore_triggers = []
        self.lore_drawers = []
        self.depth_callouts = []
        self.quote_export_buttons = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.add(a["id"])
        if tag == "meta":
            if a.get("name"):
                self.meta_names[a["name"]] = a.get("content", "")
            if a.get("property"):
                self.meta_props[a["property"]] = a.get("content", "")
        elif tag == "link" and a.get("rel") == "canonical" and a.get("href"):
            self.canonicals.append(a["href"])
        elif tag == "a" and a.get("href"):
            self.links.append(a["href"])
        elif tag == "img" and a.get("src"):
            self.imgs.append(a)
        elif tag == "form":
            self.forms.append(a)
        elif tag == "input":
            self.inputs.append(a)
        elif tag == "button":
            self.buttons.append(a)

        role = a.get("role")
        if role == "tablist":
            self.tablists.append(a)
        elif role == "tab":
            self.tabs.append(a)
        elif role == "tabpanel":
            self.tabpanels.append(a)
        elif role == "progressbar":
            self.progressbars.append(a)

        if "data-quote-card" in a:
            self.quote_cards += 1
        if "data-reader-surface" in a:
            self.reader_surfaces.append(a)
        if tag == "button" and "data-lore-id" in a:
            self.lore_triggers.append(a)
        if tag == "aside" and "data-lore-drawer" in a:
            self.lore_drawers.append(a)
        if "data-depth-callout" in a:
            self.depth_callouts.append(a)
        if tag == "button" and "data-quote-card-export" in a:
            self.quote_export_buttons.append(a)


def extract_jsonld_nodes(html_text):
    blocks = re.findall(r'<script type="application/ld\+json">([\s\S]*?)</script>', html_text)
    nodes = []
    for raw in blocks:
        parsed = json.loads(raw)
        if isinstance(parsed.get("@graph"), list):
            nodes.extend(parsed["@graph"])
        else:
            nodes.append(parsed)
    return nodes


class TestReaderExperienceAndGuards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        res = subprocess.run(
            ["node", os.path.join(SITE_DIR, "build.mjs")],
            cwd=SITE_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            raise AssertionError(f"build.mjs failed:\n{res.stdout}\n{res.stderr}")
        cls.build_stdout = res.stdout

        cls.pages = {}
        cls.texts = {}
        cls.docs = {}
        for fn in LITERARY_PAGES:
            path = os.path.join(DIST_DIR, fn)
            with open(path, encoding="utf-8") as f:
                raw = f.read()
            cls.pages[fn] = raw
            cls.texts[fn] = cbs.visible_text(raw)
            doc = PageStructureInspector()
            doc.feed(raw)
            cls.docs[fn] = doc

        meta_path = os.path.join(DIST_DIR, "assets", "press-metadata.json")
        with open(meta_path, encoding="utf-8") as f:
            cls.press_meta_raw = f.read()
        cls.press_meta = json.loads(cls.press_meta_raw)

    def test_full_site_build_and_mirrors(self):
        self.assertIn("sanity OK", self.build_stdout)
        for slug in ("book", "reader", "dossier", "press"):
            self.assertTrue(os.path.isfile(os.path.join(DIST_DIR, f"{slug}.html")), f"Missing dist/{slug}.html")
            self.assertTrue(
                os.path.isfile(os.path.join(DIST_DIR, slug, "index.html")),
                f"Missing extensionless mirror dist/{slug}/index.html",
            )
        with open(os.path.join(DIST_DIR, "sitemap.xml"), encoding="utf-8") as f:
            sitemap = f.read()
        for slug in ("book", "reader", "dossier", "press"):
            self.assertIn(f"https://goalworld.fun/{slug}.html", sitemap)

    def test_html_structure_canonical_og_and_jsonld(self):
        for fn in LITERARY_PAGES:
            raw = self.pages[fn]
            doc = self.docs[fn]
            self.assertRegex(raw, r"<title>[^<]{10,}</title>", f"{fn}: missing or short <title>")
            self.assertTrue(doc.meta_names.get("description"), f"{fn}: missing meta description")
            self.assertEqual(1, len(doc.canonicals), f"{fn}: expected 1 canonical link")
            self.assertTrue(doc.meta_props.get("og:title"), f"{fn}: missing og:title")
            self.assertTrue(doc.meta_props.get("og:description"), f"{fn}: missing og:description")
            self.assertTrue(doc.meta_props.get("og:image"), f"{fn}: missing og:image")

            nodes = extract_jsonld_nodes(raw)
            types = {n.get("@type") for n in nodes}
            self.assertIn("WebPage", types, f"{fn}: missing WebPage JSON-LD")
            wp = next(n for n in nodes if n.get("@type") == "WebPage")
            self.assertEqual(doc.canonicals[0], wp.get("url"), f"{fn}: WebPage url != canonical")

        # Press JSON-LD must include Book + Person + Organization
        press_nodes = extract_jsonld_nodes(self.pages["press.html"])
        press_types = {n.get("@type") for n in press_nodes}
        for req_type in ("WebPage", "Book", "Person", "Organization"):
            self.assertIn(req_type, press_types, f"press.html missing {req_type} JSON-LD node")
        press_person = next(n for n in press_nodes if n.get("@type") == "Person")
        self.assertEqual("Nico Pez", press_person.get("name"))
        press_book = next(n for n in press_nodes if n.get("@type") == "Book")
        self.assertEqual("Official Edition (v7.1)", press_book.get("bookEdition"))

        # Reader JSON-LD must include Book + Chapter
        reader_types = {n.get("@type") for n in extract_jsonld_nodes(self.pages["reader.html"])}
        self.assertIn("Book", reader_types)
        self.assertIn("Chapter", reader_types)

        # Dossier JSON-LD must include CollectionPage
        dossier_types = {n.get("@type") for n in extract_jsonld_nodes(self.pages["dossier.html"])}
        self.assertIn("CollectionPage", dossier_types)

    def test_local_link_integrity_on_dist(self):
        res = subprocess.run(
            [sys.executable, os.path.join(TOOLS_DIR, "check_links.py"), DIST_DIR],
            cwd=SITE_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, res.returncode, f"check_links.py failed:\n{res.stdout}\n{res.stderr}")
        self.assertIn("OK — all internal links resolve", res.stdout)

    def test_strict_brand_separation_guard(self):
        # 0 mentions of GoalChain, Solana, tokens, crypto, blockchain, web3, etc.
        for fn in LITERARY_PAGES:
            raw = self.pages[fn]
            txt = self.texts[fn]
            for pat in BRAND_FORBIDDEN_PATTERNS:
                rx = re.compile(pat, re.IGNORECASE)
                self.assertNotRegex(raw, rx, f"dist/{fn} raw HTML violated brand separation: {pat}")
                self.assertNotRegex(txt, rx, f"dist/{fn} visible text violated brand separation: {pat}")

        for pat in BRAND_FORBIDDEN_PATTERNS:
            rx = re.compile(pat, re.IGNORECASE)
            self.assertNotRegex(self.press_meta_raw, rx, f"press-metadata.json violated brand separation: {pat}")

        # check_banned_strings.py --strict must pass with 0 blocks across dist and 0 hits on literary pages
        self.assertEqual(0, cbs.main([DIST_DIR, "--strict"]))
        rules = cbs.load_rules(os.path.join(TOOLS_DIR, "banned_strings.json"))
        for fn in LITERARY_PAGES:
            hits = cbs.scan_text(self.texts[fn], rules)
            self.assertEqual([], hits, f"Unexpected banned_strings hits on dist/{fn}: {hits}")

    def test_canon_v71_guards(self):
        kora_sister_rx = re.compile(r"Kora[^.]{0,80}\bsister\b|\bsister\b[^.]{0,80}Kora", re.IGNORECASE)
        neo_veridia_rx = re.compile(r"Neo[- ]Veridia", re.IGNORECASE)

        for fn in LITERARY_PAGES:
            txt = self.texts[fn]
            self.assertNotRegex(txt, kora_sister_rx, f"{fn}: Kora Vega must NEVER be called sister")
            self.assertRegex(txt, re.compile(r"Kora\s+Vega[^.]{0,120}\bpartner\b|\bpartner\b[^.]{0,80}Kora\s+Vega", re.IGNORECASE),
                             f"{fn}: Kora Vega must be identified as partner")
            self.assertNotRegex(txt, neo_veridia_rx, f"{fn}: visible text must say Neo-Citania, not Neo-Veridia")
            self.assertIn("2027", txt, f"{fn}: missing 2027 release year")
            self.assertIn("Made with AI", txt, f"{fn}: missing honest Made with AI disclosure")
            self.assertIn("$0.99", txt, f"{fn}: missing $0.99 launch week pricing")
            self.assertIn("$3.99", txt, f"{fn}: missing $3.99 regular pricing")
            self.assertRegex(txt, re.compile(r"15\s+chapters\s*\+\s*epilogue", re.IGNORECASE),
                             f"{fn}: missing 15 chapters + epilogue structure")

            for pat in STORE_FORBIDDEN_PATTERNS:
                self.assertNotRegex(txt, re.compile(pat, re.IGNORECASE), f"{fn}: forbidden store/preorder term {pat}")
            for pat in EXACT_DATE_FORBIDDEN_PATTERNS:
                self.assertNotRegex(txt, re.compile(pat, re.IGNORECASE), f"{fn}: forbidden exact launch date {pat}")

        # Same canon checks on press-metadata.json
        self.assertNotRegex(self.press_meta_raw, kora_sister_rx)
        self.assertNotRegex(self.press_meta_raw, neo_veridia_rx)
        for pat in STORE_FORBIDDEN_PATTERNS:
            self.assertNotRegex(self.press_meta_raw, re.compile(pat, re.IGNORECASE))
        for pat in EXACT_DATE_FORBIDDEN_PATTERNS:
            self.assertNotRegex(self.press_meta_raw, re.compile(pat, re.IGNORECASE))

    def test_reader_controls_quotes_and_kit_form(self):
        # /reader checks
        rdoc = self.docs["reader.html"]
        self.assertTrue(
            any(pb.get("data-reading-progress") == "#reader-text" for pb in rdoc.progressbars),
            "reader.html missing sticky ARIA progressbar targeting #reader-text",
        )
        self.assertTrue(rdoc.reader_surfaces, "reader.html missing [data-reader-surface]")

        sizes = {b.get("data-reader-size") for b in rdoc.buttons if b.get("data-reader-size")}
        self.assertEqual({"sm", "md", "lg"}, sizes, "reader.html must provide S/M/L font size controls")

        themes = {b.get("data-reader-theme") for b in rdoc.buttons if b.get("data-reader-theme")}
        self.assertEqual({"obsidian", "terminal", "sepia"}, themes, "reader.html must provide Obsidian/Terminal/Sepia themes")

        self.assertTrue(
            any("data-reader-leading" in b for b in rdoc.buttons),
            "reader.html missing line-height comfort toggle",
        )
        self.assertGreaterEqual(rdoc.quote_cards, 3, "reader.html should have at least 3 pull-quote cards")
        self.assertGreaterEqual(
            sum(1 for b in rdoc.buttons if "data-copy-quote" in b),
            3,
            "reader.html missing 1-click copy buttons on pull-quote cards",
        )

        # Kit Free form 10366763 preserved on BOTH /book and /reader
        for fn in ("book.html", "reader.html"):
            doc = self.docs[fn]
            kit_forms = [f for f in doc.forms if f.get("data-sv-form") == "10366763"]
            self.assertEqual(1, len(kit_forms), f"{fn}: expected Kit Free form 10366763")
            self.assertEqual("https://app.kit.com/forms/10366763/subscriptions", kit_forms[0].get("action"))
            self.assertEqual("https://app.kit.com/forms/10366763/subscriptions", kit_forms[0].get("data-kit-endpoint"))

        # /book links prominently to /reader.html and /dossier.html and also has reading controls
        bdoc = self.docs["book.html"]
        self.assertIn("/reader.html", bdoc.links)
        self.assertIn("/dossier.html", bdoc.links)
        self.assertEqual({"sm", "md", "lg"}, {b.get("data-reader-size") for b in bdoc.buttons if b.get("data-reader-size")})
        self.assertEqual({"obsidian", "terminal", "sepia"}, {b.get("data-reader-theme") for b in bdoc.buttons if b.get("data-reader-theme")})
        self.assertGreaterEqual(bdoc.quote_cards, 3)

    def test_dossier_aria_tablist_and_local_assets(self):
        ddoc = self.docs["dossier.html"]
        dtext = self.texts["dossier.html"]

        self.assertEqual(1, len(ddoc.tablists), "dossier.html must have an ARIA tablist")
        self.assertEqual(3, len(ddoc.tabs), "dossier.html must have 3 category tabs (Characters / Locations / Factions & Tech)")
        self.assertEqual(3, len(ddoc.tabpanels), "dossier.html must have 3 matching tabpanels")

        tab_controls = [t.get("aria-controls") for t in ddoc.tabs]
        panel_ids = [p.get("id") for p in ddoc.tabpanels]
        self.assertEqual(tab_controls, panel_ids, "Tab aria-controls must match tabpanel IDs")

        # Canon characters
        for name in ("Mileo Chen", "Kora Vega", "Sierra Catalano", "Darius Thorne", "The Architect"):
            self.assertIn(name, dtext, f"dossier.html missing character {name}")

        # Local .webp portrait & location assets must be referenced and exist in dist
        img_srcs = {img.get("src") for img in ddoc.imgs}
        required_assets = (
            "/assets/img/char-mileo-chen.webp",
            "/assets/img/char-kora-vega.webp",
            "/assets/img/char-sierra-catalano.webp",
            "/assets/img/char-darius-thorne.webp",
            "/assets/img/hero-neo-veridia.webp",
            "/assets/img/loc-pavilion-9.webp",
            "/assets/img/loc-sub-grid.webp",
            "/assets/img/loc-kuiper-monolith.webp",
            "/assets/img/loc-earth-dawn.webp",
        )
        for asset in required_assets:
            self.assertIn(asset, img_srcs, f"dossier.html missing local asset {asset}")
            self.assertTrue(
                os.path.isfile(os.path.join(DIST_DIR, asset.lstrip("/"))),
                f"Referenced dossier asset missing from dist: {asset}",
            )

    def test_press_media_kit_and_metadata_json(self):
        pdoc = self.docs["press.html"]
        self.assertIn("/assets/press-metadata.json", pdoc.links, "press.html must link to /assets/press-metadata.json")
        copy_targets = [b.get("data-copy-target") for b in pdoc.buttons if b.get("data-copy-target")]
        self.assertGreaterEqual(len(copy_targets), 3, "press.html must have copy-to-clipboard boilerplate & factsheet controls")
        for sel in copy_targets:
            self.assertTrue(sel.startswith("#"), f"Unexpected selector {sel}")
            self.assertIn(sel[1:], pdoc.ids, f"Copy target {sel} missing from press.html")

        # Structured press-metadata.json contract
        self.assertEqual("Nico Pez", self.press_meta["author"]["name"])
        self.assertEqual("GoalWorld", self.press_meta["publisher"]["name"])
        self.assertEqual(15, self.press_meta["book"]["chapters"])
        self.assertTrue(self.press_meta["book"]["has_epilogue"])
        self.assertEqual("2027", self.press_meta["book"]["release_year"])
        self.assertEqual("$0.99", self.press_meta["book"]["pricing"]["launch_week"])
        self.assertEqual("$3.99", self.press_meta["book"]["pricing"]["regular"])
        self.assertEqual("Made with AI", self.press_meta["ai_disclosure"]["visual_media_label"])
        kora = next(c for c in self.press_meta["characters"] if c["name"] == "Kora Vega")
        self.assertIn("partner", kora["role"].lower())

    def test_js_syntax_validation_all_files(self):
        js_dir = os.path.join(SRC_DIR, "assets", "js")
        js_files = sorted(f for f in os.listdir(js_dir) if f.endswith(".js"))
        self.assertIn("site.js", js_files)
        self.assertIn("reader-ui.js", js_files)
        self.assertIn("live-feed-render.js", js_files)
        for fn in js_files:
            path = os.path.join(js_dir, fn)
            res = subprocess.run(["node", "--check", path], capture_output=True, text=True, check=False)
            self.assertEqual(0, res.returncode, f"JS syntax error in {fn}:\n{res.stderr}")

        with open(os.path.join(js_dir, "reader-ui.js"), encoding="utf-8") as f:
            reader_js = f.read()
        self.assertIn("localStorage", reader_js)
        self.assertIn("ArrowRight", reader_js)
        self.assertIn("ArrowLeft", reader_js)
        self.assertIn("notfound.js", js_files)

    def test_shared_scripts_manifest_and_head_brand_separation(self):
        # Every script loaded by literary pages must have zero crypto/GoalChain/web3/play.goalworld.fun references
        for fn in LITERARY_PAGES:
            raw = self.pages[fn]
            script_srcs = re.findall(r'<script[^>]+src="([^"]+)"', raw)
            self.assertTrue(script_srcs, f"{fn}: expected external scripts")
            self.assertNotIn("/assets/js/notfound.js", script_srcs, f"{fn} should not load 404 helper script")
            self.assertNotIn("ard.json", raw, f"{fn}: literary head must omit ard.json catalog link")
            self.assertNotIn("ai-catalog.json", raw, f"{fn}: literary head must omit ai-catalog.json link")
            self.assertNotIn("browserconfig.xml", raw, f"{fn}: remove missing browserconfig.xml meta")
            self.assertNotIn("/collect.html", raw, f"{fn}: literary footer must omit /collect.html")
            for src in script_srcs:
                full = os.path.join(DIST_DIR, src.lstrip("/"))
                self.assertTrue(os.path.isfile(full), f"Missing script {src}")
                with open(full, encoding="utf-8") as sf:
                    js_body = sf.read()
                for pat in BRAND_FORBIDDEN_PATTERNS:
                    self.assertNotRegex(
                        js_body,
                        re.compile(pat, re.IGNORECASE),
                        f"Script {src} loaded on {fn} violated brand separation: {pat}",
                    )

        # site.webmanifest must also be free of Solana / World Cup / GoalChain terms
        with open(os.path.join(DIST_DIR, "site.webmanifest"), encoding="utf-8") as mf:
            manifest_raw = mf.read()
        for pat in BRAND_FORBIDDEN_PATTERNS + (r"World\s+Cup",):
            self.assertNotRegex(
                manifest_raw,
                re.compile(pat, re.IGNORECASE),
                f"site.webmanifest violated brand separation: {pat}",
            )

        # 404.html loads notfound.js exclusively
        with open(os.path.join(DIST_DIR, "404.html"), encoding="utf-8") as f404:
            html_404 = f404.read()
        self.assertIn("/assets/js/notfound.js", html_404)

    def test_press_kit_zip_canon_filenames_and_metadata(self):
        zip_path = os.path.join(DIST_DIR, "assets", "img", "press", "press-kit.zip")
        self.assertTrue(os.path.isfile(zip_path), "Missing press-kit.zip")
        with zipfile.ZipFile(zip_path, "r") as zf:
            names = zf.namelist()
            self.assertIn("press-kit/press-hero-neo-citania.jpg", names)
            self.assertIn("press-kit/press-metadata.json", names)
            for name in names:
                self.assertNotRegex(
                    name,
                    re.compile(r"neo[- ]veridia", re.IGNORECASE),
                    f"press-kit.zip must not expose pre-v7 filename: {name}",
                )
            bundled_meta = zf.read("press-kit/press-metadata.json").decode("utf-8")
            for pat in BRAND_FORBIDDEN_PATTERNS:
                self.assertNotRegex(bundled_meta, re.compile(pat, re.IGNORECASE))

        self.assertIn("/assets/img/press/press-hero-neo-citania.jpg", self.docs["press.html"].links)
        self.assertNotIn("/assets/img/press/press-hero-neo-veridia.jpg", self.docs["press.html"].links)
        self.assertIn("Dr. Elena Vásquez", self.press_meta_raw)
        hero_url = self.press_meta["assets"]["hero_neo_citania_jpg"]
        hero_rel = hero_url.replace("https://goalworld.fun/", "")
        self.assertTrue(os.path.isfile(os.path.join(DIST_DIR, hero_rel)))

    def test_book_and_reader_hardening_regressions(self):
        # No stale FAQ copy contradicting live Kit Free form
        self.assertNotRegex(
            self.texts["book.html"],
            re.compile(r"currently\s+being\s+wired", re.IGNORECASE),
            "book.html FAQ still claims waitlist is currently being wired",
        )
        # Book sample uses themed .scene-break dividers (no invisible inline <hr> in Paper Sepia)
        book_raw = self.pages["book.html"]
        self.assertIn('class="scene-break"', book_raw)
        self.assertNotIn('<hr style="border:0;border-top:1px solid var(--line)', book_raw)
        # All character portraits and working cover on /book carry Made with AI alt & badge
        for img in self.docs["book.html"].imgs:
            src = img.get("src", "")
            if any(k in src for k in ("char-", "cover-fractured-code")):
                self.assertIn("Made with AI", img.get("alt", ""), f"book.html image missing Made with AI alt: {src}")
        self.assertGreaterEqual(book_raw.count('class="ai-pill">Made with AI<'), 3)

        # /reader waitlist form carries reader-page source attribution
        reader_forms = [f for f in self.docs["reader.html"].forms if f.get("data-sv-form") == "10366763"]
        self.assertEqual("reader-page", reader_forms[0].get("data-waitlist-source"))

        # Chapter 1 prose is verbatim identical between /book and /reader
        def extract_ch1(raw_html):
            a = raw_html.find("The rain fell against the seventy-fourth-floor")
            b = raw_html.find("in plain, unshielded fury.")
            self.assertGreater(a, 0)
            self.assertGreater(b, a)
            chunk = raw_html[a : b + len("in plain, unshielded fury.")]
            chunk = re.sub(r'<button[^>]*class="expand-btn"[\s\S]*?</button>', " ", chunk)
            chunk = re.sub(r"<[^>]+>", " ", chunk)
            return re.sub(r"\s+", " ", chunk).strip()

        self.assertEqual(extract_ch1(self.pages["book.html"]), extract_ch1(self.pages["reader.html"]))

    def test_a11y_css_and_reader_ui_hardening_regressions(self):
        with open(os.path.join(DIST_DIR, "assets", "css", "site.css"), encoding="utf-8") as f:
            css = f.read()
        with open(os.path.join(DIST_DIR, "assets", "js", "reader-ui.js"), encoding="utf-8") as f:
            rjs = f.read()
        with open(os.path.join(DIST_DIR, "assets", "js", "site.js"), encoding="utf-8") as f:
            sjs = f.read()

        # Paper Sepia contrast & focus ring + color-scheme: light
        self.assertIn("color-scheme: light;", css)
        self.assertIn(".reader-surface a {", css)
        self.assertIn(".reader-surface :focus-visible {", css)
        # Sticky bar clearance for anchor jumps
        self.assertIn("scroll-margin-top: 7.75rem;", css)
        self.assertIn('[role="tabpanel"] [id]', css)
        # Responsive header nav collapse prevents 880px 2-row wrap & preserves header CTA pill contrast/padding
        self.assertIn("@media (max-width: 980px)", css)
        self.assertIn("white-space: nowrap;", css)
        self.assertIn(".nav a.btn {", css)
        self.assertIn(".nav a.btn:hover {", css)
        # Collapsed expand-panel hidden from screen readers
        self.assertIn(".expand-panel > div { overflow: hidden; visibility: hidden;", css)
        self.assertIn(".expand-panel.open > div { visibility: visible;", css)
        # Persistent live-region toast (no display:none toggling) & 44px mobile touch targets
        self.assertIn("pointer-events: none;", css)
        self.assertIn("min-height: 44px;", css)

        # reader-ui.js hardening contracts
        self.assertNotIn("el.hidden = true", rjs, "Live region toast must not toggle display:none via hidden")
        self.assertIn("data-gw-sr-status", rjs)
        self.assertIn("lastActiveTab", rjs)
        self.assertIn("extractCopyPayload", rjs)
        self.assertIn("prefers-reduced-motion: reduce", rjs)
        self.assertIn("preventScroll: true", rjs)
        self.assertIn("gw:reader-layout", rjs)
        self.assertIn("gw:reader-layout", sjs)

    def test_dossier_snippets_json_schema_triggers_and_canon_guards(self):
        src_path = os.path.join(SRC_DIR, "data", "dossier-snippets.json")
        dist_path = os.path.join(DIST_DIR, "data", "dossier-snippets.json")
        self.assertTrue(os.path.isfile(src_path), "Missing src/data/dossier-snippets.json")
        self.assertTrue(os.path.isfile(dist_path), "Missing built dist/data/dossier-snippets.json")

        size_bytes = os.path.getsize(dist_path)
        self.assertLess(size_bytes, 5120, f"dossier-snippets.json must stay < 5 KB (got {size_bytes} bytes)")

        with open(dist_path, encoding="utf-8") as f:
            raw_json = f.read()
        data = json.loads(raw_json)

        self.assertEqual("gw-dossier-snippets-v1", data.get("schema"))
        self.assertEqual("v7.1", data.get("canon_version"))
        self.assertEqual("chapter-1-safe", data.get("spoiler_scope"))
        self.assertEqual("Nico Pez", data["book"]["author"])
        self.assertEqual("2027", data["book"]["release_year"])
        self.assertRegex(data["book"]["structure"], re.compile(r"15\s+chapters\s*\+\s*epilogue", re.IGNORECASE))
        self.assertIn("$0.99", data["book"]["pricing"])
        self.assertIn("$3.99", data["book"]["pricing"])

        entities = data.get("entities")
        self.assertIsInstance(entities, dict)
        required_ids = {
            "mileo-chen",
            "kora-vega",
            "the-link",
            "neo-citania",
            "158th-leaf",
            "serpents-coil",
        }
        self.assertTrue(required_ids.issubset(set(entities.keys())), f"Missing entities: {required_ids - set(entities.keys())}")

        # Kora Vega = partner (never sister), portraits exist & carry Made with AI, dossier links resolve
        ddoc = self.docs["dossier.html"]
        kora = entities["kora-vega"]
        self.assertIn("partner", kora["summary"].lower())
        self.assertNotIn("sister", raw_json.lower())
        self.assertNotRegex(raw_json, re.compile(r"Neo[- ]Veridia", re.IGNORECASE))

        for eid, card in entities.items():
            self.assertEqual(eid, card.get("id"))
            for req_key in ("name", "category", "frequency", "accent", "summary", "facts", "dossier_href"):
                self.assertTrue(card.get(req_key), f"Entity {eid} missing {req_key}")
            self.assertIn(card["accent"], ("slate", "copper", "indigo"))
            self.assertIsInstance(card["facts"], list)
            self.assertGreaterEqual(len(card["facts"]), 2)
            href = card["dossier_href"]
            self.assertTrue(href.startswith("/dossier.html#"), f"Invalid dossier_href for {eid}: {href}")
            self.assertIn(href.split("#", 1)[1], ddoc.ids, f"Broken dossier anchor in {eid}: {href}")
            if card.get("portrait"):
                rel_img = card["portrait"].lstrip("/")
                self.assertTrue(
                    os.path.isfile(os.path.join(DIST_DIR, rel_img)),
                    f"Missing portrait asset for {eid}: {card['portrait']}",
                )
                self.assertEqual("Made with AI", card.get("ai_label"))
                self.assertIn("Made with AI", card.get("portrait_alt", ""))

        # Zero brand/store/exact-date leaks in dossier-snippets.json
        for pat in BRAND_FORBIDDEN_PATTERNS + STORE_FORBIDDEN_PATTERNS + EXACT_DATE_FORBIDDEN_PATTERNS:
            self.assertNotRegex(
                raw_json,
                re.compile(pat, re.IGNORECASE),
                f"dossier-snippets.json violated canon/brand guard: {pat}",
            )

        # Every data-lore-id in reader.html must exist in dossier-snippets.json (6 inline triggers)
        rdoc = self.docs["reader.html"]
        self.assertEqual(6, len(rdoc.lore_triggers), "reader.html must mark 6 inline lore-trigger buttons")
        trigger_ids = []
        for btn in rdoc.lore_triggers:
            self.assertEqual("button", btn.get("type"))
            self.assertIn("lore-trigger", (btn.get("class") or "").split())
            lid = btn.get("data-lore-id")
            self.assertIn(lid, entities, f"reader.html data-lore-id='{lid}' missing from dossier-snippets.json")
            self.assertEqual("lore-drawer", btn.get("aria-controls"))
            trigger_ids.append(lid)
        self.assertEqual(required_ids, set(trigger_ids), "All 6 canonical Chapter 1 entities must be triggered inline")

    def test_diegetic_resonance_lore_drawer_depth_callout_and_quote_studio(self):
        rdoc = self.docs["reader.html"]
        reader_html = self.pages["reader.html"]
        reader_text = self.texts["reader.html"]

        # 1. Accessible slide-over inline dossier drawer (non-modal dialog)
        self.assertEqual(1, len(rdoc.lore_drawers), "reader.html missing <aside data-lore-drawer>")
        drawer = rdoc.lore_drawers[0]
        self.assertEqual("dialog", drawer.get("role"))
        self.assertEqual("false", drawer.get("aria-modal"))
        self.assertEqual("lore-drawer", drawer.get("id"))
        self.assertIn("lore-drawer-title", rdoc.ids)

        # 2. Ambient Shift On/Off toggle in reader controls + zero audio autoplay
        ambient_btns = [b for b in rdoc.buttons if "data-reader-ambient" in b]
        self.assertEqual(1, len(ambient_btns), "reader.html missing Ambient Shift toggle button")
        self.assertIn(ambient_btns[0].get("aria-pressed"), ("true", "false"))
        self.assertEqual("button", ambient_btns[0].get("type"))
        self.assertNotIn("<audio", reader_html.lower(), "Reader must never include audio autoplay elements")

        # 3. >=90% read-depth dismissible diegetic conversion callout pointing cleanly to Kit waitlist
        self.assertEqual(1, len(rdoc.depth_callouts), "reader.html missing [data-depth-callout]")
        self.assertIn("Reserve your 2027 Launch Alert or First-100 ARC Seat", reader_text)
        self.assertIn("#waitlist", rdoc.links)
        self.assertIn("/book.html#waitlist", rdoc.links)

        # 4. Zero-server Canvas Quote-Card Studio buttons on every [data-quote-card]
        self.assertGreaterEqual(rdoc.quote_cards, 3)
        self.assertEqual(
            rdoc.quote_cards,
            len(rdoc.quote_export_buttons),
            "Every [data-quote-card] on reader.html must provide a [data-quote-card-export] button",
        )
        for eb in rdoc.quote_export_buttons:
            self.assertEqual("button", eb.get("type"))

        # 5. CSS & JS hooks + prefers-reduced-motion + safe DOM API (no innerHTML in lore drawer) + node --check
        css_path = os.path.join(DIST_DIR, "assets", "css", "site.css")
        js_path = os.path.join(SRC_DIR, "assets", "js", "reader-ui.js")
        with open(css_path, encoding="utf-8") as cf:
            css = cf.read()
        with open(js_path, encoding="utf-8") as jf:
            rjs = jf.read()

        # CSS resonance properties & reduced motion guards
        self.assertIn("--resonance-phase", css)
        self.assertIn("#708090", css.lower())
        self.assertIn("#b87333", css.lower())
        self.assertIn("#4b0082", css.lower())
        self.assertIn(".lore-drawer", css)
        self.assertIn(".lore-trigger", css)
        self.assertIn(".depth-callout", css)
        self.assertIn("@media (prefers-reduced-motion: reduce)", css)

        # JS resonance shift, lore drawer safe DOM APIs, Esc close, depth >=90, Canvas 1080x1350 exporter
        self.assertIn("--resonance-phase", rjs)
        self.assertIn("prefers-reduced-motion: reduce", rjs)
        self.assertIn("data-reader-ambient", rjs)
        self.assertIn("/data/dossier-snippets.json", rjs)
        self.assertIn('e.key === "Escape"', rjs)
        self.assertIn("pct >= 90", rjs)
        self.assertIn("data-quote-card-export", rjs)
        self.assertIn("var WIDTH = 1080;", rjs)
        self.assertIn("var HEIGHT = 1350;", rjs)
        self.assertIn("canvas.toBlob", rjs)
        self.assertIn("Fractured Code \\u00b7 Nico Pez \\u00b7 2027", rjs)
        self.assertIn("goalworld.fun/reader", rjs)
        # Ensure lore drawer & quote studio sections use zero innerHTML injection
        lore_start = rjs.find("// ---- 5. Accessible Inline Dossier")
        lore_end = rjs.find("// ---- 6. Zero-Server HTML5 Canvas")
        self.assertGreater(lore_start, 0)
        self.assertGreater(lore_end, lore_start)
        self.assertNotIn("innerHTML", rjs[lore_start:lore_end], "Lore drawer must populate via safe DOM APIs (no innerHTML)")
        self.assertNotIn("innerHTML", rjs[lore_end:], "Quote studio must use safe DOM APIs (no innerHTML)")
        # Ensure quote studio has zero external font/CDN URLs
        canvas_chunk = rjs[lore_end:]
        self.assertNotIn("http://", canvas_chunk)
        self.assertNotIn("https://", canvas_chunk)

        # Syntax check on reader-ui.js
        res = subprocess.run(["node", "--check", js_path], capture_output=True, text=True, check=False)
        self.assertEqual(0, res.returncode, f"node --check failed for reader-ui.js:\n{res.stderr}")

    def test_reader_ui_runtime_behavior_in_node(self):
        """Execute reader-ui.js directly in Node with a minimal DOM/Canvas harness
        against dist/data/dossier-snippets.json to verify Rank #4 and Rank #5 behavior."""
        js_path = os.path.join(DIST_DIR, "assets", "js", "reader-ui.js")
        snippets_path = os.path.join(DIST_DIR, "data", "dossier-snippets.json")
        harness = r"""
const fs = require("node:fs");
const assert = require("node:assert/strict");

const jsCode = fs.readFileSync(process.argv[1], "utf8");
const snippetsJson = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));

function runScenario(opts) {
  const storage = new Map();
  const sess = new Map();
  const winListeners = new Map();
  const docListeners = new Map();
  let rafQueue = [];
  let rafSeq = 0;
  let focusedEl = null;
  let surfaceTop = opts.initialTop ?? 110;
  let surfaceHeight = 2000;
  let waitlistTop = 2600;
  const createdDownloads = [];
  const canvasCalls = [];
  const drawnTexts = [];
  const canvasDims = [];

  class FakeClassList {
    constructor(el) { this.el = el; this.set = new Set(); }
    add(c) { this.set.add(c); this.el.className = [...this.set].join(" "); }
    remove(c) { this.set.delete(c); this.el.className = [...this.set].join(" "); }
    contains(c) { return this.set.has(c); }
  }

  class FakeEl {
    constructor(tag, attrs = {}, text = "") {
      this.tagName = tag.toUpperCase();
      this.attrs = { ...attrs };
      this.children = [];
      this.parentNode = null;
      this.listeners = new Map();
      this._text = text;
      this.classList = new FakeClassList(this);
      this.className = attrs.class || "";
      if (this.className) this.className.split(/\s+/).filter(Boolean).forEach((c) => this.classList.add(c));
      const props = new Map();
      this.style = {
        _props: props,
        setProperty(k, v) { props.set(k, String(v)); },
        removeProperty(k) { props.delete(k); },
        getPropertyValue(k) { return props.get(k) || ""; },
      };
      this.width = 0;
      this.height = 0;
    }
    get firstChild() { return this.children[0] || null; }
    get textContent() {
      if (this.children.length) return this.children.map((c) => c.textContent).join("");
      return this._text;
    }
    set textContent(v) { this.children = []; this._text = String(v); }
    get innerHTML() { return this.textContent; }
    set innerHTML(v) { this.textContent = v; }
    get id() { return this.attrs.id || ""; }
    set id(v) { this.attrs.id = v; }
    get offsetHeight() { return this.attrs["data-reader-surface"] !== undefined ? surfaceHeight : 100; }
    setAttribute(k, v) {
      this.attrs[k] = String(v);
      if (k === "class") {
        this.classList = new FakeClassList(this);
        String(v).split(/\s+/).filter(Boolean).forEach((c) => this.classList.add(c));
      }
    }
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; }
    hasAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k); }
    removeAttribute(k) { delete this.attrs[k]; }
    appendChild(child) { child.parentNode = this; this.children.push(child); return child; }
    removeChild(child) {
      const i = this.children.indexOf(child);
      if (i >= 0) this.children.splice(i, 1);
      child.parentNode = null;
      return child;
    }
    replaceChild(next, old) {
      const i = this.children.indexOf(old);
      if (i >= 0) { next.parentNode = this; this.children[i] = next; old.parentNode = null; }
      return old;
    }
    addEventListener(ev, fn) {
      if (!this.listeners.has(ev)) this.listeners.set(ev, []);
      this.listeners.get(ev).push(fn);
    }
    dispatch(ev, payload = {}) {
      const list = this.listeners.get(ev) || [];
      for (const fn of list) fn({ target: this, preventDefault() {}, ...payload });
    }
    click() {
      if (this.tagName === "A" && this.hasAttribute("download")) {
        createdDownloads.push({ download: this.getAttribute("download"), href: this.getAttribute("href") });
      }
      this.dispatch("click");
    }
    focus() { focusedEl = this; }
    contains(other) {
      if (other === this) return true;
      return this.children.some((c) => c.contains(other));
    }
    closest(sel) {
      let cur = this;
      while (cur) {
        if (matches(cur, sel)) return cur;
        cur = cur.parentNode;
      }
      return null;
    }
    getBoundingClientRect() {
      if (this.hasAttribute("data-reader-surface")) {
        return { top: surfaceTop, bottom: surfaceTop + surfaceHeight, height: surfaceHeight };
      }
      if (this.id === "waitlist") {
        return { top: waitlistTop, bottom: waitlistTop + 400, height: 400 };
      }
      return { top: 0, bottom: 100, height: 100 };
    }
    querySelectorAll(sel) {
      const out = [];
      const parts = sel.split(",").map((s) => s.trim());
      const walk = (node) => {
        for (const ch of node.children) {
          if (parts.some((p) => matches(ch, p))) out.push(ch);
          walk(ch);
        }
      };
      walk(this);
      return out;
    }
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
    getContext(kind) {
      if (this.tagName !== "CANVAS" || kind !== "2d") return null;
      canvasDims.push([this.width, this.height]);
      return {
        fillStyle: "",
        strokeStyle: "",
        lineWidth: 1,
        font: "",
        textAlign: "left",
        textBaseline: "alphabetic",
        fillRect(...a) { canvasCalls.push(["fillRect", ...a]); },
        strokeRect(...a) { canvasCalls.push(["strokeRect", ...a]); },
        fillText(t, x, y) { drawnTexts.push(String(t)); canvasCalls.push(["fillText", t, x, y]); },
        measureText(t) { return { width: String(t).length * 24 }; },
        createLinearGradient() { return { addColorStop() {} }; },
        createRadialGradient() { return { addColorStop() {} }; },
      };
    }
    toBlob(cb, mime) {
      cb({ type: mime, size: 4096, width: this.width, height: this.height });
    }
  }

  function matches(el, sel) {
    let s = sel.trim();
    const tagMatch = s.match(/^[a-zA-Z0-9]+/);
    if (tagMatch) {
      if (el.tagName !== tagMatch[0].toUpperCase()) return false;
      s = s.slice(tagMatch[0].length);
    }
    for (const cls of s.matchAll(/\.([a-zA-Z0-9_-]+)/g)) {
      if (!el.classList.contains(cls[1])) return false;
    }
    for (const attr of s.matchAll(/\[([a-zA-Z0-9_-]+)(?:="([^"]*)")?\]/g)) {
      if (!el.hasAttribute(attr[1])) return false;
      if (attr[2] !== undefined && el.getAttribute(attr[1]) !== attr[2]) return false;
    }
    return true;
  }

  const root = new FakeEl("body");
  const progressBar = new FakeEl("div", { class: "reading-progress", "data-ambient-shift": "on" });
  const readout = new FakeEl("span", { "data-resonance-readout": "", "data-resonance-stage": "slate" });
  const resLabel = new FakeEl("span", { "data-resonance-label": "" }, "432 Hz");
  readout.appendChild(resLabel);
  progressBar.appendChild(readout);
  root.appendChild(progressBar);

  const controls = new FakeEl("div", { "data-reader-controls": "" });
  const ambBtn = new FakeEl("button", { type: "button", "data-reader-ambient": "", "aria-pressed": "true" });
  const ambState = new FakeEl("span", { "data-ambient-state": "" }, "On");
  ambBtn.appendChild(ambState);
  controls.appendChild(ambBtn);
  root.appendChild(controls);

  const surface = new FakeEl("article", {
    id: "reader-text",
    "data-reader-surface": "",
    "data-size": "md",
    "data-leading": "standard",
    "data-theme": "obsidian",
    "data-ambient-shift": "on",
  });
  const loreBtns = {};
  for (const id of Object.keys(snippetsJson.entities)) {
    const b = new FakeEl("button", { type: "button", class: "lore-trigger", "data-lore-id": id, "aria-expanded": "false" }, id);
    loreBtns[id] = b;
    surface.appendChild(b);
  }
  root.appendChild(surface);

  const drawer = new FakeEl("aside", { id: "lore-drawer", role: "dialog", "aria-modal": "false", "data-lore-drawer": "", hidden: "" });
  const closeBtn = new FakeEl("button", { type: "button", "data-lore-close": "" }, "Close");
  const freqEl = new FakeEl("span", { "data-lore-freq": "" });
  const catEl = new FakeEl("span", { "data-lore-category": "" });
  const mediaEl = new FakeEl("figure", { "data-lore-media": "", hidden: "" });
  const titleEl = new FakeEl("h3", { id: "lore-drawer-title", "data-lore-title": "" });
  const summaryEl = new FakeEl("p", { "data-lore-summary": "" });
  const factsEl = new FakeEl("dl", { "data-lore-facts": "" });
  const linkEl = new FakeEl("a", { "data-lore-link": "", href: "/dossier.html" });
  [closeBtn, freqEl, catEl, mediaEl, titleEl, summaryEl, factsEl, linkEl].forEach((c) => drawer.appendChild(c));
  root.appendChild(drawer);

  const depthCallout = new FakeEl("aside", { id: "depth-callout", "data-depth-callout": "", hidden: "" });
  const depthCta = new FakeEl("a", { href: "#waitlist", "data-depth-cta": "" }, "Join waitlist");
  const depthDismiss = new FakeEl("button", { type: "button", "data-depth-dismiss": "" }, "x");
  depthCallout.appendChild(depthCta);
  depthCallout.appendChild(depthDismiss);
  root.appendChild(depthCallout);

  const quoteCard = new FakeEl("div", { class: "quote-card", "data-quote-card": "" });
  quoteCard.appendChild(new FakeEl("blockquote", {}, "“Grief wasn’t a system error. Grief was the receipt for love—and a world that deleted the receipt had bankrupted its own soul.”"));
  const qFoot = new FakeEl("div", { class: "quote-card-foot" });
  qFoot.appendChild(new FakeEl("cite", {}, "Mileo Chen · Ch. 1"));
  const exportBtn = new FakeEl("button", { type: "button", "data-quote-card-export": "" });
  exportBtn.appendChild(new FakeEl("span", { "data-export-label": "" }, "Save image card"));
  qFoot.appendChild(exportBtn);
  quoteCard.appendChild(qFoot);
  root.appendChild(quoteCard);

  const waitlist = new FakeEl("section", { id: "waitlist" });
  root.appendChild(waitlist);

  const document = {
    body: root,
    documentElement: { clientHeight: 800 },
    activeElement: null,
    createElement(tag) { return new FakeEl(tag); },
    querySelector(sel) { return root.querySelector(sel); },
    querySelectorAll(sel) { return root.querySelectorAll(sel); },
    getElementById(id) {
      const found = [];
      const walk = (n) => {
        if (n.id === id) found.push(n);
        n.children.forEach(walk);
      };
      walk(root);
      return found[0] || null;
    },
    addEventListener(ev, fn) {
      if (!docListeners.has(ev)) docListeners.set(ev, []);
      docListeners.get(ev).push(fn);
    },
  };

  const window = {
    innerHeight: 800,
    location: { hash: "" },
    localStorage: {
      getItem: (k) => (storage.has(k) ? storage.get(k) : null),
      setItem: (k, v) => storage.set(k, String(v)),
    },
    sessionStorage: {
      getItem: (k) => (sess.has(k) ? sess.get(k) : null),
      setItem: (k, v) => sess.set(k, String(v)),
    },
    matchMedia: (q) => ({ matches: !!(opts.reducedMotion && q.includes("reduce")), addEventListener() {} }),
    requestAnimationFrame: (cb) => {
      const id = ++rafSeq;
      rafQueue.push({ id, cb });
      return id;
    },
    cancelAnimationFrame(id) {
      rafQueue = rafQueue.filter((x) => x.id !== id);
    },
    setTimeout: () => 1,
    clearTimeout() {},
    addEventListener(ev, fn) {
      if (!winListeners.has(ev)) winListeners.set(ev, []);
      winListeners.get(ev).push(fn);
    },
    dispatchEvent() {},
  };

  const fetch = async (url) => {
    assert.equal(url, "/data/dossier-snippets.json");
    return { ok: true, status: 200, async json() { return snippetsJson; } };
  };

  const URL = {
    createObjectURL: () => "blob:mock-png",
    revokeObjectURL() {},
  };

  const fn = new Function("window", "document", "navigator", "fetch", "URL", "Event", jsCode);
  fn(window, document, {}, fetch, URL, class Event { constructor(t) { this.type = t; } });

  return {
    surface, progressBar, readout, resLabel, ambBtn, ambState,
    loreBtns, drawer, closeBtn, titleEl, summaryEl, factsEl, mediaEl, linkEl,
    depthCallout, depthDismiss, exportBtn, storage, createdDownloads, canvasDims, drawnTexts,
    getFocused: () => focusedEl,
    scrollToTop: (top) => {
      surfaceTop = top;
      (winListeners.get("scroll") || []).forEach((h) => h());
      const q = rafQueue.splice(0, rafQueue.length);
      q.forEach((item) => item.cb());
    },
    pressEsc: () => {
      (docListeners.get("keydown") || []).forEach((h) => h({ key: "Escape", preventDefault() {} }));
    },
  };
}

(async () => {
  // 1. Standard motion: resonance phase 0 -> 0.5 -> >=0.9 + depth callout + ambient toggle
  const s = runScenario({ reducedMotion: false, initialTop: 110 });
  assert.equal(s.surface.style.getPropertyValue("--resonance-phase"), "0.000");
  assert.equal(s.surface.style.getPropertyValue("--resonance-accent"), "#708090");
  assert.equal(s.depthCallout.hasAttribute("hidden"), true);

  // Mid-scroll (50%) -> copper-gold #b87333
  s.scrollToTop(110 - 780);
  assert.equal(s.surface.style.getPropertyValue("--resonance-phase"), "0.500");
  assert.equal(s.surface.style.getPropertyValue("--resonance-accent"), "#b87333");
  assert.equal(s.readout.getAttribute("data-resonance-stage"), "copper");

  // Deep scroll (95%+) -> 528 Hz indigo stage + >=90% depth callout revealed
  s.scrollToTop(110 - 1560);
  assert.equal(s.surface.style.getPropertyValue("--resonance-phase"), "1.000");
  assert.equal(s.surface.style.getPropertyValue("--resonance-accent"), "#4b0082");
  assert.equal(s.readout.getAttribute("data-resonance-stage"), "indigo");
  assert.equal(s.depthCallout.hasAttribute("hidden"), false);

  // Dismiss depth callout
  s.depthDismiss.click();
  assert.equal(s.depthCallout.hasAttribute("hidden"), true);

  // Ambient Shift toggle Off persists in localStorage and resets phase to 0
  s.ambBtn.click();
  assert.equal(s.ambBtn.getAttribute("aria-pressed"), "false");
  assert.equal(s.ambState.textContent, "Off");
  assert.equal(s.surface.style.getPropertyValue("--resonance-phase"), "0");
  assert.equal(JSON.parse(s.storage.get("gw_reader_prefs_v1")).ambient, "off");

  // 2. Inline Dossier Lens: click Kora Vega trigger, check safe DOM rendering, Esc focus return
  s.loreBtns["kora-vega"].click();
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(s.drawer.hasAttribute("hidden"), false);
  assert.equal(s.titleEl.textContent, "Kora Vega");
  assert.match(s.summaryEl.textContent, /partner/i);
  assert.equal(s.factsEl.children.length, 2);
  assert.equal(s.mediaEl.hasAttribute("hidden"), false);
  assert.equal(s.getFocused(), s.closeBtn);
  s.pressEsc();
  assert.equal(s.drawer.hasAttribute("hidden"), true);
  assert.equal(s.getFocused(), s.loreBtns["kora-vega"]);

  // 3. Canvas 2D Quote-Card Studio: 1080x1350 PNG export
  s.exportBtn.click();
  assert.deepEqual(s.canvasDims, [[1080, 1350]]);
  assert.equal(s.createdDownloads.length, 1);
  assert.match(s.createdDownloads[0].download, /^fractured-code-.*\.png$/);
  assert.ok(s.drawnTexts.some((t) => t.includes("Fractured Code · Nico Pez · 2027")));
  assert.ok(s.drawnTexts.some((t) => t.includes("goalworld.fun/reader")));
  assert.ok(s.drawnTexts.some((t) => t.includes("Grief")));

  // 4. Reduced-motion preference forces ambient off & locks --resonance-phase to 0
  const rm = runScenario({ reducedMotion: true, initialTop: 110 - 1560 });
  assert.equal(rm.ambBtn.getAttribute("aria-pressed"), "false");
  assert.equal(rm.surface.style.getPropertyValue("--resonance-phase"), "0");
  assert.equal(rm.depthCallout.hasAttribute("hidden"), false);

  console.log("RUNTIME_BEHAVIOR_OK");
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""
        proc = subprocess.run(
            ["node", "-e", harness, js_path, snippets_path],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, proc.returncode, f"Node runtime behavior test failed:\n{proc.stdout}\n{proc.stderr}")
        self.assertIn("RUNTIME_BEHAVIOR_OK", proc.stdout)

    def test_spanish_quote_card_studio_presets_and_en_es_toggle_in_dist(self):
        """Verify built dist/reader.html & dist/assets/js/reader-ui.js include 4 Spanish
        Código Fracturado presets and an accessible EN | ES toggle defaulting to EN."""
        rdoc = self.docs["reader.html"]
        reader_html = self.pages["reader.html"]

        toggle_btns = [b for b in rdoc.buttons if "data-quote-lang-switch" in b]
        self.assertEqual(2, len(toggle_btns), "dist/reader.html must expose EN and ES preset toggle buttons")
        by_lang = {b["data-quote-lang-switch"]: b for b in toggle_btns}
        self.assertEqual({"en", "es"}, set(by_lang.keys()))
        self.assertEqual("true", by_lang["en"].get("aria-pressed"), "EN preset must be active by default")
        self.assertEqual("false", by_lang["es"].get("aria-pressed"), "ES preset must start inactive by default")
        self.assertEqual("quote-panel-en", by_lang["en"].get("aria-controls"))
        self.assertEqual("quote-panel-es", by_lang["es"].get("aria-controls"))
        self.assertIn("quote-panel-en", rdoc.ids)
        self.assertIn("quote-panel-es", rdoc.ids)
        self.assertIn('data-quote-preset-panel="en"', reader_html)
        self.assertIn('data-quote-preset-panel="es" lang="es" hidden', reader_html)
        self.assertEqual(4, reader_html.count('data-quote-card data-quote-preset="es"'))

        with open(os.path.join(DIST_DIR, "assets", "js", "reader-ui.js"), encoding="utf-8") as jf:
            rjs = jf.read()
        self.assertIn("GWQuoteCardPullQuotes", rjs)
        self.assertIn("data-quote-lang-switch", rjs)
        self.assertIn("goalworld.fun/es/book", rjs)
        self.assertIn("es-neo-citania-2148", rjs)
        self.assertIn("es-158-hoja", rjs)
        self.assertIn("es-kora-vega-pareja", rjs)
        self.assertIn("es-432-528-negativa", rjs)

    def test_spanish_quote_card_presets_pass_bilingual_parity_canon_v7_1(self):
        """Verify all 4 Spanish Quote-Card Studio presets pass bilingual_parity.py ES Canon v7.1
        checks (Kora = pareja, 158.ª hoja, Neo-Citania 2148, 432 Hz -> 528 Hz, zero leaks)."""
        js_path = os.path.join(DIST_DIR, "assets", "js", "reader-ui.js")
        dump_script = r"""
const fs = require("node:fs");
const vm = require("node:vm");
const code = fs.readFileSync(process.argv[1], "utf8");
const sandbox = {
  window: { matchMedia: () => ({ matches: false }), addEventListener() {} },
  document: {
    body: { appendChild() {} },
    documentElement: { lang: "en" },
    querySelector: () => null,
    querySelectorAll: () => [],
    getElementById: () => null,
    addEventListener() {},
  },
  navigator: {},
};
sandbox.window.window = sandbox.window;
vm.runInNewContext(code, sandbox);
console.log(JSON.stringify({
  esPreset: sandbox.window.GWQuoteCardPresets.es,
  esQuotes: sandbox.window.GWQuoteCardPullQuotes.es,
}));
"""
        proc = subprocess.run(["node", "-e", dump_script, js_path], capture_output=True, text=True, check=False)
        self.assertEqual(0, proc.returncode, f"Failed to load reader-ui.js presets:\n{proc.stderr}")
        payload = json.loads(proc.stdout)
        es_preset = payload["esPreset"]
        es_quotes = payload["esQuotes"]

        self.assertEqual(4, len(es_quotes), "Expected exactly 4 Canon v7.1 Spanish pull-quote presets")
        self.assertEqual("goalworld.fun/es/book", es_preset["watermark"])
        self.assertEqual("Código Fracturado · Nico Pez · 2027", es_preset["titleLine"])
        for q in es_quotes:
            self.assertEqual("es", q["preset"])
            self.assertEqual("goalworld.fun/es/book", q["watermark"])
            self.assertIn("2027", q["copy"])

        # Combined ES text from JS presets + built dist/reader.html ES panel
        es_panel_match = re.search(
            r'<div[^>]*id="quote-panel-es"[^>]*>([\s\S]*?)</div>\s*<p class="quote-studio-footer',
            self.pages["reader.html"],
        )
        self.assertIsNotNone(es_panel_match, "Could not locate #quote-panel-es in dist/reader.html")
        panel_text = cbs.visible_text(es_panel_match.group(1))
        js_combined = "\n".join(
            [es_preset["kicker"], es_preset["titleLine"], es_preset["metaLine"], es_preset["studioFooter"]]
            + [f"{q['quote']} {q['cite']} {q['copy']}" for q in es_quotes]
        )

        # Verify all 4 required Canon v7.1 motifs exist in both JS presets and built HTML panel
        for text_blob in (js_combined, panel_text):
            self.assertIn("Neo-Citania", text_blob)
            self.assertIn("2148", text_blob)
            self.assertIn("158.ª hoja", text_blob)
            self.assertRegex(text_blob, r"Kora\s+Vega[^.\n]{0,120}\bpareja\s+de\s+Mileo\s+Chen\b")
            self.assertIn("432 Hz", text_blob)
            self.assertIn("528 Hz", text_blob)
            self.assertIn("Protocolo 23-R", text_blob)
            self.assertIn("Espiral de la Serpiente", text_blob)

        # Run bilingual_parity.py ES Canon v7.1 guards (forbidden rules, glossary drifts, neutral register)
        glossary = bp.load_glossary(ES_GLOSSARY_PATH)
        for label, blob in (("reader-ui.js:es-presets", js_combined), ("reader.html:#quote-panel-es", panel_text)):
            self.assertEqual([], [f.to_dict() for f in bp._check_forbidden_es_rules(label, blob, glossary)])
            _, _, g_hits = bp._check_glossary_compliance(label, "", blob, glossary)
            self.assertEqual([], [f.to_dict() for f in g_hits])
            self.assertEqual(
                [],
                [f.to_dict() for f in bp._check_register_consistency(label, blob, glossary, target_register="neutral")],
            )
            for pat in BRAND_FORBIDDEN_PATTERNS + STORE_FORBIDDEN_PATTERNS + EXACT_DATE_FORBIDDEN_PATTERNS:
                self.assertNotRegex(blob, re.compile(pat, re.IGNORECASE), f"{label} leaked forbidden pattern {pat}")

    def test_quote_card_studio_en_es_toggle_and_canvas_export_no_en_regression(self):
        """Verify EN | ES toggle switches preset panels, aria-pressed, and PNG card footer
        cleanly in Node while preserving EN default export behavior with zero regressions."""
        js_path = os.path.join(DIST_DIR, "assets", "js", "reader-ui.js")
        harness = r"""
const fs = require("node:fs");
const assert = require("node:assert/strict");
const code = fs.readFileSync(process.argv[1], "utf8");

const drawnByRun = [];
const downloads = [];
const dims = [];

class FakeEl {
  constructor(tag, attrs = {}, text = "") {
    this.tagName = tag.toUpperCase();
    this.attrs = { ...attrs };
    this.children = [];
    this.parentNode = null;
    this._text = text;
    this.listeners = {};
    this.style = {};
    this.classList = { add() {}, remove() {} };
  }
  get textContent() { return this.children.length ? this.children.map((c) => c.textContent).join("") : this._text; }
  set textContent(v) { this.children = []; this._text = String(v); }
  appendChild(c) { c.parentNode = this; this.children.push(c); return c; }
  removeChild(c) { this.children = this.children.filter((x) => x !== c); return c; }
  getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  removeAttribute(k) { delete this.attrs[k]; }
  hasAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k); }
  addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); }
  closest(sel) {
    let cur = this;
    while (cur) {
      if (sel.startsWith("[") && sel.endsWith("]") && cur.hasAttribute(sel.slice(1, -1))) return cur;
      cur = cur.parentNode;
    }
    return null;
  }
  click() {
    if (this.tagName === "A") downloads.push(this.getAttribute("download"));
    (this.listeners.click || []).forEach((fn) => fn({ preventDefault() {} }));
  }
  getContext() {
    dims.push([this.width, this.height]);
    const texts = [];
    drawnByRun.push(texts);
    return {
      createRadialGradient: () => ({ addColorStop() {} }),
      createLinearGradient: () => ({ addColorStop() {} }),
      fillRect() {}, strokeRect() {},
      measureText: (t) => ({ width: String(t).length * 20 }),
      fillText: (t) => texts.push(String(t)),
    };
  }
  toBlob(cb) { cb({ size: 2048, type: "image/png" }); }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  querySelectorAll(sel) {
    const out = [];
    const parts = sel.split(",").map((s) => s.trim());
    const walk = (n) => {
      if (parts.some((p) => (p.startsWith("[") && p.endsWith("]") ? n.hasAttribute(p.slice(1, -1)) : n.tagName.toLowerCase() === p))) out.push(n);
      n.children.forEach(walk);
    };
    this.children.forEach(walk);
    return out;
  }
}

const body = new FakeEl("body");
const studio = new FakeEl("div", { "data-quote-studio": "", "data-active-quote-lang": "en" });
const toggle = new FakeEl("div", { "data-quote-lang-toggle": "" });
const btnEn = new FakeEl("button", { type: "button", "data-quote-lang-switch": "en", "aria-pressed": "true" }, "EN");
const btnEs = new FakeEl("button", { type: "button", "data-quote-lang-switch": "es", "aria-pressed": "false" }, "ES");
toggle.appendChild(btnEn);
toggle.appendChild(btnEs);
studio.appendChild(toggle);

const heading = new FakeEl("h2", { "data-quote-studio-heading": "" }, "Pull-quotes from Chapter 1");
const footer = new FakeEl("p", { "data-quote-studio-footer": "" }, "PNG card footer: Fractured Code · Nico Pez · 2027 · goalworld.fun/reader");
studio.appendChild(heading);

const panelEn = new FakeEl("div", { id: "quote-panel-en", "data-quote-preset-panel": "en" });
const cardEn = new FakeEl("div", { "data-quote-card": "", "data-quote-preset": "en" });
cardEn.appendChild(new FakeEl("blockquote", {}, "“The taste of copper was bright, jagged, and entirely his.”"));
const footEn = new FakeEl("div", { class: "quote-card-foot" });
footEn.appendChild(new FakeEl("cite", {}, "1: Threshold · Ch. 1"));
const exportEn = new FakeEl("button", { type: "button", "data-quote-card-export": "" });
exportEn.appendChild(new FakeEl("span", { "data-export-label": "" }, "Save image card"));
footEn.appendChild(exportEn);
cardEn.appendChild(footEn);
panelEn.appendChild(cardEn);

const panelEs = new FakeEl("div", { id: "quote-panel-es", "data-quote-preset-panel": "es", lang: "es", hidden: "" });
const cardEs = new FakeEl("div", { "data-quote-card": "", "data-quote-preset": "es", lang: "es" });
cardEs.appendChild(new FakeEl("blockquote", {}, "«No lo haré. Ante la onda sedante de 432 Hz del Protocolo 23-R, el duelo fue el recibo del amor y la Espiral de la Serpiente despertó a 528 Hz.»"));
const footEs = new FakeEl("div", { class: "quote-card-foot" });
footEs.appendChild(new FakeEl("cite", {}, "432 Hz → 528 Hz · Negativa de Mileo Chen"));
const exportEs = new FakeEl("button", { type: "button", "data-quote-card-export": "" });
exportEs.appendChild(new FakeEl("span", { "data-export-label": "" }, "Guardar tarjeta PNG"));
footEs.appendChild(exportEs);
cardEs.appendChild(footEs);
panelEs.appendChild(cardEs);

studio.appendChild(panelEn);
studio.appendChild(panelEs);
studio.appendChild(footer);
body.appendChild(studio);

const document = {
  body,
  documentElement: { clientHeight: 800, lang: "en" },
  createElement: (t) => new FakeEl(t),
  querySelector: (s) => body.querySelector(s),
  querySelectorAll: (s) => body.querySelectorAll(s),
  getElementById: () => null,
  addEventListener() {},
};
const window = {
  matchMedia: () => ({ matches: false }),
  requestAnimationFrame: (cb) => { cb(); return 1; },
  cancelAnimationFrame() {},
  setTimeout: () => 1,
  clearTimeout() {},
  addEventListener() {},
};
const URL = { createObjectURL: () => "blob:mock", revokeObjectURL() {} };

new Function("window", "document", "navigator", "URL", code)(window, document, {}, URL);

// 1. EN default preserved with zero regressions
assert.equal(btnEn.getAttribute("aria-pressed"), "true");
assert.equal(btnEs.getAttribute("aria-pressed"), "false");
assert.equal(panelEn.hasAttribute("hidden"), false);
assert.equal(panelEs.hasAttribute("hidden"), true);
assert.match(footer.textContent, /goalworld\.fun\/reader/);

exportEn.click();
assert.deepEqual(dims[0], [1080, 1350]);
assert.match(downloads[0], /^fractured-code-.*\.png$/);
assert.ok(drawnByRun[0].some((t) => t.includes("Fractured Code · Nico Pez · 2027")));
assert.ok(drawnByRun[0].some((t) => t.includes("goalworld.fun/reader")));

// 2. Switch to ES: aria-pressed flips, ES panel shown, footer & PNG export switch to Código Fracturado
btnEs.click();
assert.equal(btnEn.getAttribute("aria-pressed"), "false");
assert.equal(btnEs.getAttribute("aria-pressed"), "true");
assert.equal(panelEn.hasAttribute("hidden"), true);
assert.equal(panelEs.hasAttribute("hidden"), false);
assert.equal(footer.getAttribute("lang"), "es");
assert.match(footer.textContent, /Código Fracturado · Nico Pez · 2027 · goalworld\.fun\/es\/book/);

exportEs.click();
assert.deepEqual(dims[1], [1080, 1350]);
assert.match(downloads[1], /^codigo-fracturado-.*\.png$/);
assert.ok(drawnByRun[1].some((t) => t.includes("LAS GUERRAS NEURONALES")));
assert.ok(drawnByRun[1].some((t) => t.includes("Código Fracturado · Nico Pez · 2027")));
assert.ok(drawnByRun[1].some((t) => t.includes("goalworld.fun/es/book")));

// 3. Switch back to EN cleanly restores EN panel and footer
btnEn.click();
assert.equal(btnEn.getAttribute("aria-pressed"), "true");
assert.equal(btnEs.getAttribute("aria-pressed"), "false");
assert.equal(panelEn.hasAttribute("hidden"), false);
assert.equal(panelEs.hasAttribute("hidden"), true);
assert.equal(footer.getAttribute("lang"), null);
assert.match(footer.textContent, /goalworld\.fun\/reader/);

console.log("BILINGUAL_TOGGLE_OK");
"""
        proc = subprocess.run(["node", "-e", harness, js_path], capture_output=True, text=True, check=False)
        self.assertEqual(0, proc.returncode, f"Bilingual Quote-Card Studio toggle test failed:\n{proc.stdout}\n{proc.stderr}")
        self.assertIn("BILINGUAL_TOGGLE_OK", proc.stdout)

    def test_quote_studio_toggle_aria_keyboard_and_focus_visible(self):
        """Regression test: .quote-studio-toggle supports role='group', ArrowLeft/ArrowRight/Home/End
        keyboard switching with focus movement, aria-pressed, aria-live='polite' status, and high-contrast :focus-visible."""
        reader_html = self.pages["reader.html"]
        self.assertIn('class="quote-studio-toggle" role="group" aria-label="Quote-Card Studio preset language" data-quote-lang-toggle', reader_html)
        self.assertIn('data-quote-lang-status role="status" aria-live="polite" aria-atomic="true"', reader_html)

        with open(os.path.join(DIST_DIR, "assets", "css", "site.css"), encoding="utf-8") as cf:
            css = cf.read()
        self.assertIn(".quote-studio-toggle .quote-lang-btn:focus-visible", css)
        self.assertIn("outline: 3px solid #fef3c7;", css)

        js_path = os.path.join(DIST_DIR, "assets", "js", "reader-ui.js")
        harness = r"""
const fs = require("node:fs");
const assert = require("node:assert/strict");
const code = fs.readFileSync(process.argv[1], "utf8");
let focused = null;

class El {
  constructor(tag, attrs = {}, text = "") {
    this.tagName = tag.toUpperCase(); this.attrs = { ...attrs }; this.children = [];
    this.parentNode = null; this._text = text; this.listeners = {}; this.style = {};
    this.classList = { add() {}, remove() {} };
  }
  get textContent() { return this.children.length ? this.children.map((c) => c.textContent).join("") : this._text; }
  set textContent(v) { this.children = []; this._text = String(v); }
  appendChild(c) { c.parentNode = this; this.children.push(c); return c; }
  getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  removeAttribute(k) { delete this.attrs[k]; }
  hasAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k); }
  addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); }
  focus() { focused = this; }
  keydown(key) {
    let prevented = false;
    (this.listeners.keydown || []).forEach((fn) => fn({ key, preventDefault() { prevented = true; } }));
    return prevented;
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  querySelectorAll(sel) {
    const out = [];
    const parts = sel.split(",").map((s) => s.trim());
    const walk = (n) => {
      if (parts.some((p) => (p.startsWith("[") && p.endsWith("]") ? n.hasAttribute(p.slice(1, -1)) : n.tagName.toLowerCase() === p))) out.push(n);
      n.children.forEach(walk);
    };
    this.children.forEach(walk);
    return out;
  }
}

const body = new El("body");
const studio = new El("div", { "data-quote-studio": "", "data-active-quote-lang": "en" });
const toggle = new El("div", { role: "group", "data-quote-lang-toggle": "" });
const btnEn = new El("button", { type: "button", "data-quote-lang-switch": "en", "aria-pressed": "true" }, "EN");
const btnEs = new El("button", { type: "button", "data-quote-lang-switch": "es", "aria-pressed": "false", lang: "es" }, "ES");
toggle.appendChild(btnEn); toggle.appendChild(btnEs); studio.appendChild(toggle);
const panelEn = new El("div", { id: "quote-panel-en", "data-quote-preset-panel": "en" });
const panelEs = new El("div", { id: "quote-panel-es", "data-quote-preset-panel": "es", lang: "es", hidden: "" });
const status = new El("p", { "data-quote-lang-status": "", role: "status", "aria-live": "polite", "aria-atomic": "true" });
studio.appendChild(panelEn); studio.appendChild(panelEs); studio.appendChild(status); body.appendChild(studio);

const document = {
  body, documentElement: { clientHeight: 800, lang: "en" },
  createElement: (t) => new El(t), querySelector: (s) => body.querySelector(s),
  querySelectorAll: (s) => body.querySelectorAll(s), getElementById: () => null, addEventListener() {},
};
const window = {
  matchMedia: () => ({ matches: false }), requestAnimationFrame: (cb) => { cb(); return 1; },
  cancelAnimationFrame() {}, setTimeout: () => 1, clearTimeout() {}, addEventListener() {},
};
new Function("window", "document", "navigator", code)(window, document, {});

assert.equal(btnEn.keydown("ArrowRight"), true);
assert.equal(focused, btnEs);
assert.equal(btnEn.getAttribute("aria-pressed"), "false");
assert.equal(btnEs.getAttribute("aria-pressed"), "true");
assert.equal(panelEs.hasAttribute("hidden"), false);
assert.match(status.textContent, /Spanish presets.*goalworld\.fun\/es\/book/);

assert.equal(btnEs.keydown("ArrowLeft"), true);
assert.equal(focused, btnEn);
assert.equal(btnEn.getAttribute("aria-pressed"), "true");
assert.equal(panelEn.hasAttribute("hidden"), false);
assert.match(status.textContent, /English presets.*goalworld\.fun\/reader/);

assert.equal(btnEn.keydown("End"), true);
assert.equal(focused, btnEs);
assert.equal(btnEs.getAttribute("aria-pressed"), "true");
assert.equal(btnEs.keydown("Home"), true);
assert.equal(focused, btnEn);
assert.equal(btnEn.getAttribute("aria-pressed"), "true");
console.log("ARIA_KEYBOARD_TOGGLE_OK");
"""
        proc = subprocess.run(["node", "-e", harness, js_path], capture_output=True, text=True, check=False)
        self.assertEqual(0, proc.returncode, f"ARIA/keyboard toggle test failed:\n{proc.stdout}\n{proc.stderr}")
        self.assertIn("ARIA_KEYBOARD_TOGGLE_OK", proc.stdout)

    def test_quote_studio_canvas_long_spanish_diacritics_no_footer_collision(self):
        """Regression test: long Spanish quotes with diacritics (áéíóúñ¿¡—) and unspaced em-dash
        clauses step down font size & line-clamp cleanly so text/sidebar never collide with goalworld.fun/es/book."""
        js_path = os.path.join(DIST_DIR, "assets", "js", "reader-ui.js")
        harness = r"""
const fs = require("node:fs");
const assert = require("node:assert/strict");
const code = fs.readFileSync(process.argv[1], "utf8");
const runs = [];

class El {
  constructor(tag, attrs = {}, text = "") {
    this.tagName = tag.toUpperCase(); this.attrs = { ...attrs }; this.children = [];
    this.parentNode = null; this._text = text; this.listeners = {}; this.style = {};
    this.classList = { add() {}, remove() {} };
  }
  get textContent() { return this.children.length ? this.children.map((c) => c.textContent).join("") : this._text; }
  set textContent(v) { this.children = []; this._text = String(v); }
  appendChild(c) { c.parentNode = this; this.children.push(c); return c; }
  removeChild(c) { this.children = this.children.filter((x) => x !== c); return c; }
  getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  removeAttribute(k) { delete this.attrs[k]; }
  hasAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k); }
  addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); }
  closest(sel) {
    let cur = this;
    while (cur) {
      if (sel.startsWith("[") && sel.endsWith("]") && cur.hasAttribute(sel.slice(1, -1))) return cur;
      cur = cur.parentNode;
    }
    return null;
  }
  click() { (this.listeners.click || []).forEach((fn) => fn({ preventDefault() {} })); }
  getContext() {
    const rec = { texts: [], rects: [] };
    runs.push(rec);
    const ctx = {
      font: "600 46px serif",
      createRadialGradient: () => ({ addColorStop() {} }),
      createLinearGradient: () => ({ addColorStop() {} }),
      strokeRect() {},
      fillRect(x, y, w, h) { rec.rects.push({ x, y, w, h }); },
      measureText(t) {
        const m = String(this.font).match(/(\d+(?:\.\d+)?)px/);
        const px = m ? parseFloat(m[1]) : 40;
        return { width: Array.from(String(t)).length * px * 0.56 };
      },
      fillText(t, x, y, maxW) {
        const m = String(this.font).match(/(\d+(?:\.\d+)?)px/);
        const px = m ? parseFloat(m[1]) : 40;
        rec.texts.push({ t: String(t), x, y, px, maxW, width: this.measureText(t).width });
      },
    };
    return ctx;
  }
  toBlob(cb) { cb({ size: 2048, type: "image/png" }); }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  querySelectorAll(sel) {
    const out = [];
    const parts = sel.split(",").map((s) => s.trim());
    const walk = (n) => {
      if (parts.some((p) => (p.startsWith("[") && p.endsWith("]") ? n.hasAttribute(p.slice(1, -1)) : n.tagName.toLowerCase() === p))) out.push(n);
      n.children.forEach(walk);
    };
    this.children.forEach(walk);
    return out;
  }
}

function makeEsCard(quote, cite) {
  const card = new El("div", { "data-quote-card": "", "data-quote-preset": "es", lang: "es" });
  card.appendChild(new El("blockquote", {}, quote));
  const foot = new El("div", { class: "quote-card-foot" });
  foot.appendChild(new El("cite", {}, cite));
  const btn = new El("button", { type: "button", "data-quote-card-export": "" });
  btn.appendChild(new El("span", { "data-export-label": "" }, "Guardar tarjeta PNG"));
  foot.appendChild(btn); card.appendChild(foot);
  return { card, btn };
}

const body = new El("body");
// 1) Long Spanish diacritic quote (including NFD o\u0301 / n\u0303 and unspaced em-dash clause)
const longEs = makeEsCard(
  "«¿Quién custodiará el último sueño en Neo-Citania, an\u0303o 2148? ¡Ningún algoritmo! Kora Vega —operativa-sin-vínculo-de-Los-Fracturados—y-pareja-de-Mileo-Chen— rompió la onda sedante de 432 Hz del Protocolo 23-R cuando la 158.ª hoja de cobre encendio\u0301 la Espiral de la Serpiente a 528 Hz.»",
  "432 Hz → 528 Hz · Código Fracturado · Cap. 1: Umbral"
);
// 2) Extreme-length Spanish quote forcing minimum step-down + vertical line-clamp with …»
const extremeEs = makeEsCard(
  "«" + Array(14).fill("¡En Neo-Citania, año 2148, la 158.ª hoja quebró el código del Protocolo 23-R y despertó la Espiral de la Serpiente a 528 Hz con áéíóúñ¿¡—!").join(" ") + "»",
  "Kora Vega y Mileo Chen · Código Fracturado · Edición Oficial v7.1 · Las Guerras Neuronales"
);
body.appendChild(longEs.card);
body.appendChild(extremeEs.card);

const document = {
  body, documentElement: { clientHeight: 800, lang: "en" },
  createElement: (t) => new El(t), querySelector: (s) => body.querySelector(s),
  querySelectorAll: (s) => body.querySelectorAll(s), getElementById: () => null, addEventListener() {},
};
const window = {
  matchMedia: () => ({ matches: false }), requestAnimationFrame: (cb) => { cb(); return 1; },
  cancelAnimationFrame() {}, setTimeout: () => 1, clearTimeout() {}, addEventListener() {},
};
const URL = { createObjectURL: () => "blob:mock", revokeObjectURL() {} };
new Function("window", "document", "navigator", "URL", code)(window, document, {}, URL);

longEs.btn.click();
extremeEs.btn.click();
assert.equal(runs.length, 2);

for (const [idx, rec] of runs.entries()) {
  const wm = rec.texts.find((item) => item.t === "goalworld.fun/es/book");
  assert.ok(wm, `run ${idx}: missing goalworld.fun/es/book watermark`);
  assert.equal(wm.y, 1178);
  const bodyLines = rec.texts.filter((item) => item.x === 142);
  assert.ok(bodyLines.length >= 2);
  for (const line of bodyLines) {
    assert.ok(line.width <= 834.5, `run ${idx}: line overflowed maxQuoteW (${line.width} > 834): ${line.t}`);
    assert.ok(line.y + line.px <= 1060, `run ${idx}: text bottom ${line.y + line.px} collided near divider 1120 / watermark 1178`);
  }
  const sideBar = rec.rects.find((r) => r.x === 96 && r.w === 8);
  assert.ok(sideBar && sideBar.y + sideBar.h <= 1044, `run ${idx}: sideBar overflowed quote zone`);
}

// NFC diacritics preserved on run 0
const joined0 = runs[0].texts.filter((x) => x.x === 142).map((x) => x.t).join(" ");
for (const ch of ["á", "é", "í", "ó", "ú", "ñ", "¿", "¡", "—"]) {
  assert.ok(joined0.includes(ch), `Missing NFC Spanish char ${ch}`);
}
// Extreme run 1 clamped cleanly with …» and wrapped cite <= 2 lines
const quoteLines1 = runs[1].texts.filter((x) => x.x === 142 && x.px >= 32);
const citeLines1 = runs[1].texts.filter((x) => x.x === 142 && x.px === 28);
assert.ok(quoteLines1[quoteLines1.length - 1].t.endsWith("…»"), "Extreme ES quote must clamp cleanly with …»");
assert.ok(citeLines1.length >= 1 && citeLines1.length <= 2, "Cite block must wrap safely to <= 2 lines");
console.log("CANVAS_ES_OVERFLOW_GUARD_OK");
"""
        proc = subprocess.run(["node", "-e", harness, js_path], capture_output=True, text=True, check=False)
        self.assertEqual(0, proc.returncode, f"Canvas ES overflow guard test failed:\n{proc.stdout}\n{proc.stderr}")
        self.assertIn("CANVAS_ES_OVERFLOW_GUARD_OK", proc.stdout)

    def test_quote_studio_wcag_312_lang_es_and_spanish_canon_parity(self):
        """Regression test (WCAG 3.1.2): Spanish quote cards, toggle button, studio heading/footer,
        and dynamic Spanish copy/export toasts carry lang='es' inside EN /reader.html with strict Canon v7.1 parity."""
        reader_html = self.pages["reader.html"]
        self.assertRegex(reader_html, r'<html[^>]*\blang="en"')

        # Inspect lang='es' on toggle button, #quote-panel-es, and all 4 Spanish quote cards
        class LangInspector(HTMLParser):
            def __init__(self):
                super().__init__(convert_charrefs=True)
                self.es_toggle_btn = None
                self.es_panel = None
                self.es_cards = []
                self.en_cards = []

            def handle_starttag(self, tag, attrs):
                a = dict(attrs)
                if tag == "button" and a.get("data-quote-lang-switch") == "es":
                    self.es_toggle_btn = a
                elif a.get("id") == "quote-panel-es":
                    self.es_panel = a
                elif "data-quote-card" in a:
                    if a.get("data-quote-preset") == "es":
                        self.es_cards.append(a)
                    elif a.get("data-quote-preset") == "en":
                        self.en_cards.append(a)

        insp = LangInspector()
        insp.feed(reader_html)
        self.assertIsNotNone(insp.es_toggle_btn)
        self.assertEqual("es", insp.es_toggle_btn.get("lang"))
        self.assertIsNotNone(insp.es_panel)
        self.assertEqual("es", insp.es_panel.get("lang"))
        self.assertEqual(4, len(insp.es_cards))
        for card in insp.es_cards:
            self.assertEqual("es", card.get("lang"), f"Spanish quote card missing lang='es': {card}")
        self.assertEqual(3, len(insp.en_cards))
        for card in insp.en_cards:
            self.assertIsNone(card.get("lang"), f"EN quote card should inherit page lang='en': {card}")

        # Verify dynamic WCAG 3.1.2 lang='es' on studio chrome + toast when exporting ES vs EN cards in Node
        js_path = os.path.join(DIST_DIR, "assets", "js", "reader-ui.js")
        harness = r"""
const fs = require("node:fs");
const assert = require("node:assert/strict");
const code = fs.readFileSync(process.argv[1], "utf8");

class El {
  constructor(tag, attrs = {}, text = "") {
    this.tagName = tag.toUpperCase(); this.attrs = { ...attrs }; this.children = [];
    this.parentNode = null; this._text = text; this.listeners = {}; this.style = {};
    this.classList = { add() {}, remove() {} };
  }
  get textContent() { return this.children.length ? this.children.map((c) => c.textContent).join("") : this._text; }
  set textContent(v) { this.children = []; this._text = String(v); }
  appendChild(c) { c.parentNode = this; this.children.push(c); return c; }
  removeChild(c) { this.children = this.children.filter((x) => x !== c); return c; }
  getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  removeAttribute(k) { delete this.attrs[k]; }
  hasAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k); }
  addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); }
  closest(sel) {
    let cur = this;
    while (cur) {
      if (sel.startsWith("[") && sel.endsWith("]") && cur.hasAttribute(sel.slice(1, -1))) return cur;
      cur = cur.parentNode;
    }
    return null;
  }
  click() { (this.listeners.click || []).forEach((fn) => fn({ preventDefault() {} })); }
  getContext() {
    return {
      createRadialGradient: () => ({ addColorStop() {} }),
      createLinearGradient: () => ({ addColorStop() {} }),
      fillRect() {}, strokeRect() {}, fillText() {},
      measureText: (t) => ({ width: String(t).length * 16 }),
    };
  }
  toBlob(cb) { cb({ size: 1024, type: "image/png" }); }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  querySelectorAll(sel) {
    const out = [];
    const parts = sel.split(",").map((s) => s.trim());
    const walk = (n) => {
      if (parts.some((p) => (p.startsWith("[") && p.endsWith("]") ? n.hasAttribute(p.slice(1, -1)) : n.tagName.toLowerCase() === p))) out.push(n);
      n.children.forEach(walk);
    };
    this.children.forEach(walk);
    return out;
  }
}

const body = new El("body");
const studio = new El("div", { "data-quote-studio": "", "data-active-quote-lang": "en" });
const kicker = new El("p", { "data-quote-studio-kicker": "" }, "Shareable lines");
const heading = new El("h2", { "data-quote-studio-heading": "" }, "Pull-quotes");
const sub = new El("p", { "data-quote-studio-sub": "" }, "Sub");
const footer = new El("p", { "data-quote-studio-footer": "" }, "Footer");
const btnEn = new El("button", { type: "button", "data-quote-lang-switch": "en", "aria-pressed": "true" }, "EN");
const btnEs = new El("button", { type: "button", "data-quote-lang-switch": "es", "aria-pressed": "false", lang: "es" }, "ES");
const panelEn = new El("div", { "data-quote-preset-panel": "en" });
const cardEn = new El("div", { "data-quote-card": "", "data-quote-preset": "en" });
cardEn.appendChild(new El("blockquote", {}, "“The taste of copper was bright, jagged, and entirely his.”"));
const footEn = new El("div", { class: "quote-card-foot" });
footEn.appendChild(new El("cite", {}, "1: Threshold · Ch. 1"));
const expEn = new El("button", { type: "button", "data-quote-card-export": "" });
expEn.appendChild(new El("span", { "data-export-label": "" }, "Save image card"));
footEn.appendChild(expEn); cardEn.appendChild(footEn); panelEn.appendChild(cardEn);

const panelEs = new El("div", { "data-quote-preset-panel": "es", lang: "es", hidden: "" });
const cardEs = new El("div", { "data-quote-card": "", "data-quote-preset": "es", lang: "es" });
cardEs.appendChild(new El("blockquote", {}, "«Cada roble de la plaza sostenía exactamente ciento cincuenta y siete hojas, hasta que una imposible 158.ª hoja de cobre quebró el algoritmo.»"));
const footEs = new El("div", { class: "quote-card-foot" });
footEs.appendChild(new El("cite", {}, "La 158.ª hoja · Cap. 1: Umbral"));
const expEs = new El("button", { type: "button", "data-quote-card-export": "" });
expEs.appendChild(new El("span", { "data-export-label": "" }, "Guardar tarjeta PNG"));
footEs.appendChild(expEs); cardEs.appendChild(footEs); panelEs.appendChild(cardEs);

[kicker, heading, sub, btnEn, btnEs, panelEn, panelEs, footer].forEach((n) => studio.appendChild(n));
body.appendChild(studio);

const document = {
  body, documentElement: { clientHeight: 800, lang: "en" },
  createElement: (t) => new El(t), querySelector: (s) => body.querySelector(s),
  querySelectorAll: (s) => body.querySelectorAll(s), getElementById: () => null, addEventListener() {},
};
const window = {
  matchMedia: () => ({ matches: false }), requestAnimationFrame: (cb) => { cb(); return 1; },
  cancelAnimationFrame() {}, setTimeout: () => 1, clearTimeout() {}, addEventListener() {},
};
const URL = { createObjectURL: () => "blob:mock", revokeObjectURL() {} };
new Function("window", "document", "navigator", "URL", code)(window, document, {}, URL);

btnEs.click();
for (const node of [kicker, heading, sub, footer]) {
  assert.equal(node.getAttribute("lang"), "es");
}
expEs.click();
const toast = body.querySelector("[data-gw-toast]");
assert.ok(toast);
assert.equal(toast.getAttribute("lang"), "es");
assert.match(toast.textContent, /Tarjeta de cita 1080×1350 PNG guardada/);

btnEn.click();
for (const node of [kicker, heading, sub, footer]) {
  assert.equal(node.getAttribute("lang"), null);
}
expEn.click();
assert.equal(toast.getAttribute("lang"), null);
assert.match(toast.textContent, /Saved 1080×1350 quote card PNG/);
console.log("WCAG_312_LANG_ES_OK");
"""
        proc = subprocess.run(["node", "-e", harness, js_path], capture_output=True, text=True, check=False)
        self.assertEqual(0, proc.returncode, f"WCAG 3.1.2 lang='es' runtime test failed:\n{proc.stdout}\n{proc.stderr}")
        self.assertIn("WCAG_312_LANG_ES_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
