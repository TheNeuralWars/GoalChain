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
SRC_DIR = os.path.join(SITE_DIR, "src")
DIST_DIR = os.path.join(SITE_DIR, "dist")

sys.path.insert(0, TOOLS_DIR)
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
            chunk = re.sub(r"<button[\s\S]*?</button>", " ", chunk)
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


if __name__ == "__main__":
    unittest.main()
