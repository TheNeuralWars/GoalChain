"""Comprehensive unit tests for the Wave-2 Spanish Universo: Las Guerras Neuronales Atlas (/es/universe).

Verifies:
  1. dist/es/universe.html & dist/es/universe/index.html mirror parity, lang="es", og:locale="es_419",
     canonical, sitemap.xml inclusion, CollectionPage JSON-LD (inLanguage="es"), and root-absolute assets.
  2. Canon v7.1 Spanish compliance via scripts/editorial_suite/bilingual_parity.py +
     canon/v7.1/es_glossary_v7_1.json (zero forbidden ES rules, zero forbidden glossary drifts,
     zero register-consistency warnings, Kora Vega = pareja never hermana).
  3. Strict brand separation (zero GoalChain/Solana/crypto/token/wallet/Matchday/Devnet/store/exact-date
     or Book 1 ending spoiler leaks) + build.mjs LITERARY_SLUGS enforcement.
  4. Bidirectional hreflang pairing (en/es/x-default) and EN <-> ES language switcher with /universe.html,
     plus CTA to /es/book.html (Kit 10366763 fields[lang]=es).
  5. WCAG 3.1.2 Language of Parts, landmarks, headings, IDs, alt attributes, and <html lang="es">.
  6. living_canon_compiler.py --strict scanning of dist/es/universe.html & dist/es/universe/index.html,
     including fail-closed detection of Spanish canon/brand/spoiler/mirror/lang drifts.

Run:
  python3 -m unittest discover -s goalworld_site/tools/tests -p 'test_es_universe_surface.py' -v
"""

from __future__ import annotations

import contextlib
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
    """Lightweight HTML inspector for lang, links, headings, forms, and assets."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.html_lang: str | None = None
        self.canonical: str | None = None
        self.alternates: list[tuple[str, str]] = []
        self.og_locale: str | None = None
        self.a_links: list[dict[str, str]] = []
        self.asset_urls: list[str] = []
        self.h1_count = 0
        self.nav_hrefs: list[str] = []
        self.forms: list[dict[str, str]] = []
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
        elif tag == "a":
            self.a_links.append(a)
            if self._in_site_nav and a.get("href"):
                self.nav_hrefs.append(a["href"])
        elif tag in ("img", "script", "source") and a.get("src"):
            self.asset_urls.append(a["src"])

    def handle_endtag(self, tag: str) -> None:
        if tag == "nav" and self._in_site_nav:
            self._in_site_nav = False


class TestEsUniverseSurface(unittest.TestCase):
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

        cls.es_universe_path = os.path.join(DIST_DIR, "es", "universe.html")
        cls.es_universe_mirror_path = os.path.join(DIST_DIR, "es", "universe", "index.html")
        cls.en_universe_path = os.path.join(DIST_DIR, "universe.html")
        cls.es_book_path = os.path.join(DIST_DIR, "es", "book.html")
        cls.build_mjs_path = os.path.join(SITE_DIR, "build.mjs")
        cls.sitemap_path = os.path.join(DIST_DIR, "sitemap.xml")

        with open(cls.es_universe_path, encoding="utf-8") as fh:
            cls.es_html = fh.read()
        with open(cls.es_universe_mirror_path, encoding="utf-8") as fh:
            cls.es_mirror_html = fh.read()
        with open(cls.en_universe_path, encoding="utf-8") as fh:
            cls.en_html = fh.read()
        with open(cls.es_book_path, encoding="utf-8") as fh:
            cls.es_book_html = fh.read()
        with open(cls.build_mjs_path, encoding="utf-8") as fh:
            cls.build_mjs = fh.read()
        with open(cls.sitemap_path, encoding="utf-8") as fh:
            cls.sitemap_xml = fh.read()

        cls.es_doc = SurfaceInspector()
        cls.es_doc.feed(cls.es_html)
        cls.es_text = cbs.visible_text(cls.es_html)

        cls.en_doc = SurfaceInspector()
        cls.en_doc.feed(cls.en_html)

        cls.es_book_doc = SurfaceInspector()
        cls.es_book_doc.feed(cls.es_book_html)

        cls.glossary = bp.load_glossary(GLOSSARY_PATH)

    def test_dist_files_mirror_parity_metadata_jsonld_and_assets(self) -> None:
        self.assertTrue(os.path.isfile(self.es_universe_path), "dist/es/universe.html missing")
        self.assertTrue(os.path.isfile(self.es_universe_mirror_path), "dist/es/universe/index.html mirror missing")
        self.assertEqual(
            self.es_html,
            self.es_mirror_html,
            "dist/es/universe/index.html drifted from dist/es/universe.html",
        )

        self.assertEqual("es", self.es_doc.html_lang)
        self.assertEqual("es_419", self.es_doc.og_locale)
        self.assertEqual("https://goalworld.fun/es/universe.html", self.es_doc.canonical)
        self.assertEqual(1, self.es_doc.h1_count)
        self.assertIn("<loc>https://goalworld.fun/es/universe.html</loc>", self.sitemap_xml)

        # Every local asset URL on /es/universe must be root-absolute so both .html and /index.html resolve cleanly
        self.assertTrue(self.es_doc.asset_urls, "Expected local asset references in dist/es/universe.html")
        for url in self.es_doc.asset_urls:
            if url.startswith(("http://", "https://")):
                continue
            self.assertTrue(url.startswith("/"), f"Non-root-absolute asset path on /es/universe: {url!r}")

        # JSON-LD WebPage + CollectionPage with inLanguage="es"
        ld_blocks = re.findall(r'<script type="application/ld\+json">([\s\S]*?)</script>', self.es_html)
        self.assertTrue(ld_blocks, "Missing JSON-LD on dist/es/universe.html")
        graph = []
        for blk in ld_blocks:
            parsed = json.loads(blk)
            graph.extend(parsed["@graph"] if isinstance(parsed.get("@graph"), list) else [parsed])

        wp = next((n for n in graph if n.get("@type") == "WebPage"), None)
        coll = next((n for n in graph if n.get("@type") == "CollectionPage"), None)
        self.assertIsNotNone(wp, "Missing WebPage JSON-LD node")
        self.assertEqual("es", wp.get("inLanguage"))
        self.assertEqual("https://goalworld.fun/es/universe.html", wp.get("url"))
        self.assertIsNotNone(coll, "Missing CollectionPage JSON-LD node")
        self.assertEqual("es", coll.get("inLanguage"))
        self.assertEqual("https://goalworld.fun/es/universe.html", coll.get("url"))
        self.assertEqual("Las Guerras Neuronales", coll.get("about", {}).get("name"))

    def test_bilingual_parity_es_canon_v7_1_forbidden_glossary_and_register(self) -> None:
        # 1. Zero forbidden_es_rules violations on visible text
        forbidden_hits = bp._check_forbidden_es_rules("es/universe.html", self.es_text, self.glossary)
        self.assertEqual(
            [],
            [f.to_dict() for f in forbidden_hits],
            f"bilingual_parity forbidden ES Canon v7.1 violations: {[f.to_dict() for f in forbidden_hits]}",
        )

        # 2. Zero forbidden_es_rules violations on raw HTML (alt/meta/json-ld)
        raw_forbidden = bp._check_forbidden_es_rules("es/universe.html(raw)", self.es_html, self.glossary)
        self.assertEqual(
            [],
            [f.to_dict() for f in raw_forbidden],
            f"bilingual_parity forbidden ES hits in raw HTML: {[f.to_dict() for f in raw_forbidden]}",
        )

        # 3. Zero forbidden glossary term drifts
        _, _, gloss_hits = bp._check_glossary_compliance("es/universe.html", "", self.es_text, self.glossary)
        self.assertEqual(
            [],
            [f.to_dict() for f in gloss_hits],
            f"Forbidden Spanish glossary terms detected: {[f.to_dict() for f in gloss_hits]}",
        )

        # 4. Clean neutral literary Spanish register (zero voseo/peninsular warnings)
        reg_hits = bp._check_register_consistency("es/universe.html", self.es_text, self.glossary, target_register="neutral")
        self.assertEqual(
            [],
            [f.to_dict() for f in reg_hits],
            f"Register consistency warnings on dist/es/universe.html: {[f.to_dict() for f in reg_hits]}",
        )

    def test_positive_canon_v7_1_atlas_entities_and_kora_partner(self) -> None:
        required_literals = (
            "Las Guerras Neuronales",
            "Código Fracturado",
            "Neo-Citania",
            "2148",
            "El Vínculo",
            "432 Hz",
            "La Fractura",
            "528 Hz",
            "Mileo Chen",
            "Kora Vega",
            "Emma Lockhart",
            "Sierra Catalano",
            "Dr. Darius Thorne",
            "Owen Roth",
            "Los Fracturados",
            "158.ª hoja",
            "Espiral de la Serpiente",
            "Protocolo 23-R",
            "Red Yggdrasil",
            "15 capítulos + epílogo",
            "$0.99",
            "$3.99",
            "2027",
            "Nico Pez",
            "Made with AI",
            "sin narración sintética",
        )
        for term in required_literals:
            self.assertIn(term, self.es_text, f"Missing mandatory Canon v7.1 Spanish atlas term: {term!r}")

        # Kora Vega explicitly identified as Mileo's pareja — NEVER hermana/hermano/sister/Kora Chen
        self.assertRegex(
            self.es_text,
            r"Kora\s+Vega[^.!?\n]{0,160}\bpareja\b|\bpareja\b[^.!?\n]{0,160}Kora\s+Vega",
            "dist/es/universe.html must explicitly identify Kora Vega as Mileo's pareja",
        )
        self.assertNotRegex(
            self.es_html,
            re.compile(r"\bhermanas?\b|\bhermanos?\b|\bsisters?\b|\bsiblings?\b|\bKora\s+Chen\b", re.IGNORECASE),
            "dist/es/universe.html must never contain hermana/hermano/sister/sibling/Kora Chen",
        )

    def test_zero_brand_store_exact_date_or_spoiler_leaks_and_build_separation(self) -> None:
        self.assertRegex(
            self.build_mjs,
            r'LITERARY_SLUGS\s*=\s*new\s+Set\(\[[^\]]*"es/universe"',
            'build.mjs LITERARY_SLUGS must include "es/universe"',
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
            r"Reconfigured\s+Renaissance\s+Protocol",
            r"\bFirst\s+Invitation\b",
        )
        for pat in forbidden_patterns:
            rx = re.compile(pat, re.IGNORECASE)
            self.assertNotRegex(self.es_html, rx, f"Forbidden leak in raw dist/es/universe.html: {pat}")
            self.assertNotRegex(self.es_text, rx, f"Forbidden leak in visible dist/es/universe.html: {pat}")

        # check_banned_strings strict passes on dist/es/universe.html
        self.assertEqual(0, cbs.main([self.es_universe_path, "--strict"]))

    def test_hreflang_en_es_switcher_and_es_book_kit_cta(self) -> None:
        es_hrefs = {a.get("href", "") for a in self.es_doc.a_links}
        en_hrefs = {a.get("href", "") for a in self.en_doc.a_links}

        # Subtle EN <-> ES switcher links
        self.assertIn("/universe.html", es_hrefs, "dist/es/universe.html missing switcher link to /universe.html")
        self.assertIn("/es/universe.html", en_hrefs, "dist/universe.html missing switcher link to /es/universe.html")

        # Bidirectional hreflang alternates (en, es, x-default) on both /universe.html and /es/universe.html
        expected_alternates = [
            ("en", "https://goalworld.fun/universe.html"),
            ("es", "https://goalworld.fun/es/universe.html"),
            ("x-default", "https://goalworld.fun/universe.html"),
        ]
        for alt in expected_alternates:
            self.assertIn(alt, self.es_doc.alternates, f"dist/es/universe.html missing hreflang {alt}")
            self.assertIn(alt, self.en_doc.alternates, f"dist/universe.html missing hreflang {alt}")

        # CTA to /es/book.html and /es/book.html#waitlist (where Kit 10366763 fields[lang]=es lives)
        self.assertIn("/es/book.html#waitlist", es_hrefs, "dist/es/universe.html missing CTA to /es/book.html#waitlist")
        self.assertIn("/es/book.html", es_hrefs, "dist/es/universe.html missing link to /es/book.html")
        kit_forms = [
            f
            for f in self.es_book_doc.forms
            if f.get("data-kit-endpoint") == KIT_ENDPOINT
            and f.get("data-sv-form") == "10366763"
            and f.get("data-waitlist-lang") == "es"
        ]
        self.assertEqual(1, len(kit_forms), "Target /es/book.html must carry Kit 10366763 form with data-waitlist-lang='es'")

        # Shared main header nav intact across EN & ES universe surfaces
        self.assertEqual(self.en_doc.nav_hrefs, self.es_doc.nav_hrefs)

    def test_wcag_3_1_2_landmarks_lang_and_a11y(self) -> None:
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
        self.assertEqual(
            len(p.ids),
            len(id_set),
            f"Duplicate IDs on dist/es/universe.html: {[i for i in id_set if p.ids.count(i) > 1]}",
        )
        self.assertEqual([], [f for f in p.label_fors if f not in id_set], "Broken label[for] references")
        self.assertEqual([], [r for r in p.aria_refs if r[1] not in id_set], "Broken ARIA ID references")
        self.assertEqual([], p.pos_tabindex, "Positive tabindex values forbidden")
        self.assertEqual([], p.missing_alt_imgs, "Images missing non-empty alt text")

        # Heading outline: exactly one h1 and never jumps down more than 1 level
        self.assertEqual(1, p.heading_levels.count(1))
        for prev, curr in zip(p.heading_levels, p.heading_levels[1:]):
            self.assertLessEqual(curr - prev, 1, f"Skipped heading level h{prev} -> h{curr}")

    def test_living_canon_compiler_scans_es_universe_and_blocks_drifts(self) -> None:
        # 1. Live compiler --strict must scan BOTH dist/es/universe.html and dist/es/universe/index.html
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = lcc.main(["--strict", "--json"])
        self.assertEqual(0, rc, msg=f"stderr={err.getvalue()}\nstdout={out.getvalue()}")
        report = json.loads(out.getvalue())
        art_by_path = {a["path"]: a for a in report["artifacts"]}
        self.assertIn("goalworld_site/dist/es/universe.html", art_by_path)
        self.assertIn("goalworld_site/dist/es/universe/index.html", art_by_path)
        self.assertEqual("verified", art_by_path["goalworld_site/dist/es/universe.html"]["status"])
        self.assertEqual("verified", art_by_path["goalworld_site/dist/es/universe/index.html"]["status"])
        dist_target = next(t for t in report["targets"] if t["id"] == "dist_literary_surfaces")
        self.assertTrue(dist_target["metrics"]["es_universe_scanned"])

        # 2. Inject Spanish Canon v7.1 drifts + crypto/store/exact-date/spoiler/lang + mirror drift into temp dist
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_dist = os.path.join(tmpdir, "dist")
            for rel in (
                "book.html",
                "universe.html",
                "es/book.html",
                "es/book/index.html",
                "es/universe.html",
                "es/universe/index.html",
            ):
                dst = os.path.join(tmp_dist, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(os.path.join(DIST_DIR, rel), dst)

            es_uni_copy = os.path.join(tmp_dist, "es", "universe.html")
            es_uni_mirror_copy = os.path.join(tmp_dist, "es", "universe", "index.html")
            poisoned = self.es_html.replace('<html lang="es">', '<html lang="en">', 1).replace(
                "</main>",
                "<p>Kora Vega es la hermana de Mileo. Criptomonedas en Amazon el 15 de marzo de 2027. First Invitation.</p></main>",
            )
            with open(es_uni_copy, "w", encoding="utf-8") as fh:
                fh.write(poisoned)
            with open(es_uni_mirror_copy, "w", encoding="utf-8") as fh:
                fh.write(self.es_html.replace("</main>", "<p>Solo Solana en mirror.</p></main>"))

            out2, err2 = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out2), contextlib.redirect_stderr(err2):
                rc2 = lcc.main(["--dist", tmp_dist, "--strict", "--json"])
            self.assertEqual(1, rc2, msg=f"Expected failure on Spanish universe drifts, got rc={rc2}")
            rep2 = json.loads(out2.getvalue())
            codes = {f["code"] for f in rep2["findings"]}
            for expected in (
                "es-universe-html-lang-missing",
                "canon-kora-hermana-drift",
                "brand-crypto",
                "store-amazon",
                "release-exact-month-day-2027",
                "spoiler-first-invitation",
                "dist-mirror-parity-drift",
                "brand-solana",
            ):
                self.assertIn(expected, codes, f"Missing expected finding {expected!r}; got {sorted(codes)}")

    def test_unicode_nfd_and_zero_width_obfuscation_blocked_on_es_universe_and_es_book(self) -> None:
        # NFD + zero-width / combining-mark / homoglyph bypasses must fail closed on BOTH /es/universe and /es/book
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_dist = os.path.join(tmpdir, "dist")
            for rel in (
                "book.html",
                "universe.html",
                "es/book.html",
                "es/book/index.html",
                "es/universe.html",
                "es/universe/index.html",
            ):
                dst = os.path.join(tmp_dist, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(os.path.join(DIST_DIR, rel), dst)

            # 1. Valid NFD Spanish structure ("15 capi\u0301tulos + epi\u0301logo") must pass positive check cleanly
            nfd_clean_uni = self.es_html.replace("15 cap&iacute;tulos + ep&iacute;logo", "15 capi\u0301tulos + epi\u0301logo")
            for rel in ("es/universe.html", "es/universe/index.html"):
                with open(os.path.join(tmp_dist, rel), "w", encoding="utf-8") as fh:
                    fh.write(nfd_clean_uni)
            out_ok, err_ok = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out_ok), contextlib.redirect_stderr(err_ok):
                rc_ok = lcc.main(["--dist", tmp_dist, "--strict", "--json"])
            self.assertEqual(0, rc_ok, msg=f"Valid NFD Spanish should pass:\n{out_ok.getvalue()}\n{err_ok.getvalue()}")

            # 2. Adversarial NFD + zero-width / combining-mark / Spanish store & wallet payloads on /es/universe & /es/book
            uni_attack = (
                "<p>doce capi\u200b\u0301tulos con narraci\u043e\u0301n sinte\u200b\u0301tica. "
                "Llega en oton\u200b\u0303o 2027 en Casa del Libro con billetera digital y S\u0301olana. "
                "Kora Vega es la h\u0301ermana de Mileo. Primera Invitaci\u200b\u0301on.</p>"
            )
            book_attack = (
                "<p>Lanzamiento en 2026 en Buscalibre. Kora Vega n\u200bo es pareja de Mileo. "
                "Voz del Vaci\u200b\u0301o y cr\u0301ipto en primer trimestre de 2027.</p>"
            )
            poisoned_uni = self.es_html.replace("</main>", uni_attack + "</main>")
            poisoned_book = self.es_book_html.replace("</main>", book_attack + "</main>")
            for rel, content in (
                ("es/universe.html", poisoned_uni),
                ("es/universe/index.html", poisoned_uni),
                ("es/book.html", poisoned_book),
                ("es/book/index.html", poisoned_book),
            ):
                with open(os.path.join(tmp_dist, rel), "w", encoding="utf-8") as fh:
                    fh.write(content)

            out_bad, _ = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out_bad):
                rc_bad = lcc.main(["--dist", tmp_dist, "--strict", "--json"])
            self.assertEqual(1, rc_bad)
            rep_bad = json.loads(out_bad.getvalue())
            by_surface: dict[str, set[str]] = {}
            for f in rep_bad["findings"]:
                by_surface.setdefault(f["path"], set()).add(f["code"])

            uni_codes = set().union(*(v for k, v in by_surface.items() if k.endswith("es/universe.html")))
            for expected in (
                "canon-es-chapter-count-drift",
                "policy-es-ai-voices",
                "release-exact-month-2027",
                "store-es-retailers",
                "brand-es-criptoactivo",
                "brand-solana",
                "canon-kora-hermana-drift",
                "spoiler-es-first-invitation",
            ):
                self.assertIn(expected, uni_codes, f"/es/universe missed {expected!r}; got {sorted(uni_codes)}")

            book_codes = set().union(*(v for k, v in by_surface.items() if k.endswith("es/book.html")))
            for expected in (
                "release-es-stale-year",
                "store-es-retailers",
                "canon-kora-negated-pareja",
                "canon-es-void-voice",
                "brand-crypto",
                "release-es-quarter-semester-2027",
            ):
                self.assertIn(expected, book_codes, f"/es/book missed {expected!r}; got {sorted(book_codes)}")

    def test_wcag_3_1_2_english_phrases_and_bidirectional_hreflang_exact_contract(self) -> None:
        # Every visible "Made with AI" element inside <html lang="es"> on dist/es/universe.html must carry lang="en"
        class LangPartCollector(HTMLParser):
            def __init__(self) -> None:
                super().__init__(convert_charrefs=True)
                self._stack: list[tuple[str, str]] = []
                self.made_with_ai_langs: list[tuple[str, str]] = []

            def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
                a = {k: (v or "") for k, v in attrs}
                inherited = self._stack[-1][1] if self._stack else ""
                eff_lang = a.get("lang", "").strip().lower() or inherited
                self._stack.append((tag, eff_lang))

            def handle_endtag(self, tag: str) -> None:
                for i in range(len(self._stack) - 1, -1, -1):
                    if self._stack[i][0] == tag:
                        del self._stack[i:]
                        break

            def handle_data(self, data: str) -> None:
                if "made with ai" in data.lower() and self._stack:
                    self.made_with_ai_langs.append((self._stack[-1][0], self._stack[-1][1]))

        collector = LangPartCollector()
        collector.feed(self.es_html)
        self.assertGreaterEqual(len(collector.made_with_ai_langs), 10, "Expected >=10 visible 'Made with AI' elements")
        for tag, eff_lang in collector.made_with_ai_langs:
            self.assertEqual("en", eff_lang, f"WCAG 3.1.2: <{tag}> containing 'Made with AI' must declare lang='en'")

        # Exact bidirectional hreflang set (en, es, x-default) on both dist/es/universe.html and dist/universe.html
        expected_set = {
            ("en", "https://goalworld.fun/universe.html"),
            ("es", "https://goalworld.fun/es/universe.html"),
            ("x-default", "https://goalworld.fun/universe.html"),
        }
        self.assertEqual(expected_set, set(self.es_doc.alternates))
        self.assertEqual(expected_set, set(self.en_doc.alternates))


if __name__ == "__main__":
    unittest.main()
