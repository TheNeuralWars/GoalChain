"""Unit & contract tests for the Bilingual Interactive Canon v7.1 Character & Faction Explorer
+ Reading Guide on /universe (EN) and /es/universe (ES).

Verifies:
  1. EN (/universe) and ES (/es/universe) structural parity:
     - Same faction & role filter keys, same verified Canon v7.1 entities (1:1),
       same Reading Guide acts (Act I–III + Epilogue), progressive no-JS HTML fallback,
       and matching CTAs to /book & /es/book referencing Kit 10366763 waitlist.
     - Preserved hreflang (en, es, x-default), canonical URLs, sitemap.xml, and Schema.org JSON-LD.
  2. Strict Canon v7.1 & public copy compliance:
     - 15 chapters + epilogue (EN) / 15 capítulos + epílogo (ES), zero chapter-count drift.
     - Kora Vega explicitly Mileo's partner / pareja (never sister / hermana / Kora Chen).
     - $0.99 launch week / $3.99 regular, 2027 only (no exact 2027 launch dates), zero store names.
     - Made with AI disclosure (with WCAG 3.1.2 lang="en" on ES), zero AI voices / TTS.
     - Zero GoalChain/Solana/crypto/investment leaks and zero Book 1 ending spoilers.
     - Every explorer card image asset exists in dist/ and every entity aligns with repo Canon v7.1.
  3. Keyboard accessibility & ARIA semantics:
     - role="group", aria-labelledby, aria-pressed defaults, role="status" + aria-live="polite",
       unique IDs, zero positive tabindex, clean heading outline, and real Node.js runtime tests
       of canon-explorer.js covering Arrow/Home/End/Enter/Space keyboard handlers, combined filters,
       empty-state recovery, and bilingual live-region announcements.
  4. Strict XSS safety of canon-explorer.js:
     - Zero occurrences of innerHTML, outerHTML, insertAdjacentHTML, document.write, eval,
       or dynamic Function construction, plus hostile-hash sanitization tests.

Run:
  python3 -m unittest discover -s goalworld_site/tools/tests -p 'test_universe_canon_explorer.py' -v
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import unittest
from html.parser import HTMLParser

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(TESTS_DIR)
SITE_DIR = os.path.dirname(TOOLS_DIR)
SRC_DIR = os.path.join(SITE_DIR, "src")
DIST_DIR = os.path.join(SITE_DIR, "dist")
REPO_ROOT = os.path.dirname(SITE_DIR)
EDITORIAL_DIR = os.path.join(REPO_ROOT, "scripts", "editorial_suite")
GLOSSARY_PATH = os.path.join(REPO_ROOT, "canon", "v7.1", "es_glossary_v7_1.json")

for _path in (TOOLS_DIR, EDITORIAL_DIR):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import bilingual_parity as bp  # noqa: E402
import check_banned_strings as cbs  # noqa: E402

EXPECTED_FACTION_KEYS = ["all", "fractured", "neurosys", "outer-perimeter"]
EXPECTED_ROLE_KEYS = ["all", "character", "antagonist", "faction"]
EXPECTED_ENTITY_MAP = {
    "mileo-chen": ("fractured", "character"),
    "kora-vega": ("fractured", "character"),
    "sierra-catalano": ("fractured", "character"),
    "darius-thorne": ("fractured", "character"),
    "emma-lockhart": ("neurosys", "character"),
    "the-architect": ("neurosys", "antagonist"),
    "owen-roth": ("outer-perimeter", "character"),
    "faction-the-fractured": ("fractured", "faction"),
    "faction-neurosys": ("neurosys", "faction"),
    "faction-perimeter-yggdrasil": ("outer-perimeter", "faction"),
}
EXPECTED_READING_GUIDE_ACTS = ["act-1", "act-2", "act-3", "epilogue"]


class ExplorerSurfaceParser(HTMLParser):
    """Parses Canon Explorer, Reading Guide, ARIA, SEO, and CTA structures from built HTML."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.html_lang: str | None = None
        self.canonical: str | None = None
        self.alternates: list[tuple[str, str]] = []
        self.script_srcs: list[str] = []
        self.jsonld_blocks: list[str] = []
        self._in_jsonld = False
        self._jsonld_buf: list[str] = []

        self.ids: list[str] = []
        self.aria_refs: list[tuple[str, str]] = []
        self.positive_tabindex: list[str] = []
        self.heading_levels: list[int] = []

        self.explorer_sections: list[dict[str, str]] = []
        self.reading_guide_sections: list[dict[str, str]] = []
        self.filter_groups: list[dict[str, str]] = []
        self.filter_buttons: list[dict[str, str]] = []
        self.canon_cards: list[dict[str, str]] = []
        self.status_regions: list[dict[str, str]] = []
        self.empty_states: list[dict[str, str]] = []
        self.reset_buttons: list[dict[str, str]] = []
        self.reading_guide_acts: list[str] = []
        self.kit_waitlist_ctas: list[dict[str, str]] = []
        self.anchor_hrefs: set[str] = set()
        self.explorer_imgs: list[dict[str, str]] = []

        self._in_explorer = False
        self._explorer_depth = 0
        self._in_status = False
        self._status_buf: list[str] = []
        self.status_texts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        raw_keys = {k.lower() for k, _ in attrs}
        a = {k.lower(): ("" if v is None else v) for k, v in attrs}

        if tag == "html":
            self.html_lang = a.get("lang", "").strip() or None
        elif tag == "link":
            rels = set(a.get("rel", "").lower().split())
            if "canonical" in rels:
                self.canonical = a.get("href", "")
            if "alternate" in rels and a.get("hreflang"):
                self.alternates.append((a["hreflang"], a.get("href", "")))
        elif tag == "script":
            if a.get("src"):
                self.script_srcs.append(a["src"])
            if a.get("type", "").split(";", 1)[0].strip().lower() == "application/ld+json":
                self._in_jsonld = True
                self._jsonld_buf = []

        if a.get("id"):
            self.ids.append(a["id"])
        for ref_attr in ("aria-labelledby", "aria-describedby", "aria-controls"):
            for ref_id in a.get(ref_attr, "").split():
                self.aria_refs.append((ref_attr, ref_id))
        if a.get("tabindex"):
            try:
                if int(a["tabindex"]) > 0:
                    self.positive_tabindex.append(f"{tag}[tabindex={a['tabindex']}]")
            except ValueError:
                pass
        if len(tag) == 2 and tag[0] == "h" and tag[1].isdigit():
            self.heading_levels.append(int(tag[1]))

        if "data-canon-explorer" in raw_keys:
            self.explorer_sections.append(a)
            self._in_explorer = True
            self._explorer_depth = 1
        elif self._in_explorer and tag not in ("img", "input", "br", "hr", "source", "link", "meta"):
            self._explorer_depth += 1

        if "data-canon-reading-guide" in raw_keys:
            self.reading_guide_sections.append(a)

        if "data-explorer-filter-group" in raw_keys:
            self.filter_groups.append(a)

        if tag == "button" and "data-filter-group" in raw_keys and "data-filter-key" in raw_keys:
            self.filter_buttons.append(a)

        if "data-canon-card" in raw_keys:
            card_meta = dict(a)
            card_meta["_has_hidden"] = "true" if "hidden" in raw_keys else "false"
            self.canon_cards.append(card_meta)

        if "data-explorer-status" in raw_keys:
            self.status_regions.append(a)
            self._in_status = True
            self._status_buf = []

        if "data-explorer-empty" in raw_keys:
            empty_meta = dict(a)
            empty_meta["_has_hidden"] = "true" if "hidden" in raw_keys else "false"
            self.empty_states.append(empty_meta)

        if "data-explorer-reset" in raw_keys:
            self.reset_buttons.append(a)

        if "data-reading-guide-act" in raw_keys:
            self.reading_guide_acts.append(a["data-reading-guide-act"])

        if tag == "a":
            href = a.get("href", "")
            if href:
                self.anchor_hrefs.add(href)
            if "data-kit-form-id" in raw_keys:
                self.kit_waitlist_ctas.append(a)

        if tag == "img" and self._in_explorer:
            self.explorer_imgs.append(a)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._in_jsonld:
            self._in_jsonld = False
            self.jsonld_blocks.append("".join(self._jsonld_buf))
        if self._in_status and tag in ("p", "div", "span"):
            self._in_status = False
            self.status_texts.append(re.sub(r"\s+", " ", "".join(self._status_buf)).strip())
        if self._in_explorer and tag not in ("img", "input", "br", "hr", "source", "link", "meta"):
            self._explorer_depth -= 1
            if self._explorer_depth <= 0:
                self._in_explorer = False

    def handle_data(self, data: str) -> None:
        if self._in_jsonld:
            self._jsonld_buf.append(data)
        if self._in_status:
            self._status_buf.append(data)


class TestUniverseCanonExplorer(unittest.TestCase):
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

        cls.en_path = os.path.join(DIST_DIR, "universe.html")
        cls.en_mirror_path = os.path.join(DIST_DIR, "universe", "index.html")
        cls.es_path = os.path.join(DIST_DIR, "es", "universe.html")
        cls.es_mirror_path = os.path.join(DIST_DIR, "es", "universe", "index.html")
        cls.js_src_path = os.path.join(SRC_DIR, "assets", "js", "canon-explorer.js")
        cls.js_dist_path = os.path.join(DIST_DIR, "assets", "js", "canon-explorer.js")
        cls.sitemap_path = os.path.join(DIST_DIR, "sitemap.xml")

        with open(cls.en_path, encoding="utf-8") as fh:
            cls.en_html = fh.read()
        with open(cls.en_mirror_path, encoding="utf-8") as fh:
            cls.en_mirror_html = fh.read()
        with open(cls.es_path, encoding="utf-8") as fh:
            cls.es_html = fh.read()
        with open(cls.es_mirror_path, encoding="utf-8") as fh:
            cls.es_mirror_html = fh.read()
        with open(cls.js_src_path, encoding="utf-8") as fh:
            cls.js_src = fh.read()
        with open(cls.js_dist_path, encoding="utf-8") as fh:
            cls.js_dist = fh.read()
        with open(cls.sitemap_path, encoding="utf-8") as fh:
            cls.sitemap_xml = fh.read()

        cls.en_doc = ExplorerSurfaceParser()
        cls.en_doc.feed(cls.en_html)
        cls.en_doc.close()
        cls.en_text = cbs.visible_text(cls.en_html)

        cls.es_doc = ExplorerSurfaceParser()
        cls.es_doc.feed(cls.es_html)
        cls.es_doc.close()
        cls.es_text = cbs.visible_text(cls.es_html)

        cls.glossary = bp.load_glossary(GLOSSARY_PATH)

    def test_01_en_es_explorer_and_reading_guide_structural_parity(self) -> None:
        # Both surfaces load canon-explorer.js and match their extensionless mirrors
        self.assertEqual(self.en_html, self.en_mirror_html)
        self.assertEqual(self.es_html, self.es_mirror_html)
        self.assertIn("/assets/js/canon-explorer.js", self.en_doc.script_srcs)
        self.assertIn("/assets/js/canon-explorer.js", self.es_doc.script_srcs)

        # Exactly one explorer section and one reading guide section on both EN & ES
        self.assertEqual(1, len(self.en_doc.explorer_sections))
        self.assertEqual(1, len(self.es_doc.explorer_sections))
        self.assertEqual("v7.1", self.en_doc.explorer_sections[0].get("data-canon-explorer"))
        self.assertEqual("v7.1", self.es_doc.explorer_sections[0].get("data-canon-explorer"))
        self.assertEqual("en", self.en_doc.explorer_sections[0].get("data-explorer-lang"))
        self.assertEqual("es", self.es_doc.explorer_sections[0].get("data-explorer-lang"))

        self.assertEqual(1, len(self.en_doc.reading_guide_sections))
        self.assertEqual(1, len(self.es_doc.reading_guide_sections))
        self.assertEqual(EXPECTED_READING_GUIDE_ACTS, self.en_doc.reading_guide_acts)
        self.assertEqual(EXPECTED_READING_GUIDE_ACTS, self.es_doc.reading_guide_acts)

        # Filter button keys must match 1:1 between EN and ES
        for group_name, expected_keys in (
            ("faction", EXPECTED_FACTION_KEYS),
            ("role", EXPECTED_ROLE_KEYS),
        ):
            en_keys = [b["data-filter-key"] for b in self.en_doc.filter_buttons if b["data-filter-group"] == group_name]
            es_keys = [b["data-filter-key"] for b in self.es_doc.filter_buttons if b["data-filter-group"] == group_name]
            self.assertEqual(expected_keys, en_keys, f"EN {group_name} filter keys drifted")
            self.assertEqual(expected_keys, es_keys, f"ES {group_name} filter keys drifted")

        # Verified Canon v7.1 entity cards must match 1:1 across EN and ES
        en_entities = {
            c["data-canon-entity"]: (c["data-faction"], c["data-role"])
            for c in self.en_doc.canon_cards
        }
        es_entities = {
            c["data-canon-entity"]: (c["data-faction"], c["data-role"])
            for c in self.es_doc.canon_cards
        }
        self.assertEqual(len(EXPECTED_ENTITY_MAP), len(self.en_doc.canon_cards))
        self.assertEqual(len(EXPECTED_ENTITY_MAP), len(self.es_doc.canon_cards))
        self.assertEqual(EXPECTED_ENTITY_MAP, en_entities)
        self.assertEqual(EXPECTED_ENTITY_MAP, es_entities)

        # Progressive enhancement / no-JS fallback: all cards visible in static HTML, empty state hidden
        for side, doc in (("EN", self.en_doc), ("ES", self.es_doc)):
            for card in doc.canon_cards:
                self.assertEqual("false", card["_has_hidden"], f"{side} card {card['data-canon-entity']} hidden in static HTML")
            self.assertEqual(1, len(doc.empty_states), f"{side} missing empty-state fallback")
            self.assertEqual("true", doc.empty_states[0]["_has_hidden"], f"{side} empty-state must start hidden")
            self.assertTrue(doc.status_texts, f"{side} missing static status text")
            self.assertIn("10", doc.status_texts[0], f"{side} static status must report all 10 profiles")
            for img in doc.explorer_imgs:
                src = img.get("src", "")
                self.assertTrue(src.startswith("/assets/"), f"{side} non-root-absolute explorer image: {src!r}")
                self.assertTrue(os.path.isfile(os.path.join(DIST_DIR, src.lstrip("/"))), f"Missing dist asset: {src}")
                self.assertTrue(img.get("alt", "").strip(), f"{side} explorer image missing alt: {src}")

    def test_02_matching_book_ctas_kit_10366763_and_seo_schema_parity(self) -> None:
        # EN CTAs point to /book.html & /book.html#waitlist with Kit 10366763
        self.assertIn("/book.html", self.en_doc.anchor_hrefs)
        self.assertIn("/book.html#waitlist", self.en_doc.anchor_hrefs)
        en_kit_links = [a for a in self.en_doc.kit_waitlist_ctas if a.get("data-kit-form-id") == "10366763"]
        self.assertGreaterEqual(len(en_kit_links), 2, "EN /universe must expose Kit 10366763 CTA in Reading Guide & Waitlist")
        self.assertTrue(all(a.get("href") == "/book.html#waitlist" for a in en_kit_links))
        self.assertIn("10366763", self.en_text)
        self.assertIn("Kit", self.en_text)

        # ES CTAs point to /es/book.html & /es/book.html#waitlist with Kit 10366763
        self.assertIn("/es/book.html", self.es_doc.anchor_hrefs)
        self.assertIn("/es/book.html#waitlist", self.es_doc.anchor_hrefs)
        es_kit_links = [a for a in self.es_doc.kit_waitlist_ctas if a.get("data-kit-form-id") == "10366763"]
        self.assertGreaterEqual(len(es_kit_links), 2, "ES /es/universe must expose Kit 10366763 CTA in Reading Guide & Waitlist")
        self.assertTrue(all(a.get("href") == "/es/book.html#waitlist" for a in es_kit_links))
        self.assertIn("10366763", self.es_text)
        self.assertIn("Kit", self.es_text)

        # hreflang, canonical, sitemap, and Schema.org JSON-LD parity preserved
        expected_alternates = {
            ("en", "https://goalworld.fun/universe.html"),
            ("es", "https://goalworld.fun/es/universe.html"),
            ("x-default", "https://goalworld.fun/universe.html"),
        }
        self.assertEqual("https://goalworld.fun/universe.html", self.en_doc.canonical)
        self.assertEqual("https://goalworld.fun/es/universe.html", self.es_doc.canonical)
        self.assertEqual(expected_alternates, set(self.en_doc.alternates))
        self.assertEqual(expected_alternates, set(self.es_doc.alternates))
        self.assertIn("<loc>https://goalworld.fun/universe.html</loc>", self.sitemap_xml)
        self.assertIn("<loc>https://goalworld.fun/es/universe.html</loc>", self.sitemap_xml)

        for lang_code, doc in (("en", self.en_doc), ("es", self.es_doc)):
            self.assertEqual(lang_code, doc.html_lang)
            graph = []
            for raw in doc.jsonld_blocks:
                parsed = json.loads(raw)
                graph.extend(parsed["@graph"] if isinstance(parsed.get("@graph"), list) else [parsed])
            wp = next((n for n in graph if n.get("@type") == "WebPage"), None)
            coll = next((n for n in graph if n.get("@type") == "CollectionPage"), None)
            self.assertIsNotNone(wp)
            self.assertIsNotNone(coll)
            self.assertEqual(lang_code, wp.get("inLanguage"))
            self.assertEqual(lang_code, coll.get("inLanguage"))

    def test_03_strict_canon_v7_1_compliance_en_and_es(self) -> None:
        # Positive Canon v7.1 markers (EN)
        for marker in (
            "15 chapters + epilogue",
            "$0.99 launch week",
            "$3.99 regular",
            "2027",
            "Neo-Citania",
            "432 Hz",
            "528 Hz",
            "Serpent",
            "Protocol 23-R",
            "158th leaf",
            "Made with AI",
            "Nico Pez",
        ):
            self.assertIn(marker, self.en_text, f"EN /universe missing Canon v7.1 marker: {marker!r}")
        self.assertRegex(
            self.en_text,
            r"Kora\s+Vega[^.!?\n]{0,140}\bpartner\b|\bpartner\b[^.!?\n]{0,140}Kora\s+Vega",
        )

        # Positive Canon v7.1 markers (ES) + bilingual_parity glossary & neutral register check
        for marker in (
            "15 capítulos + epílogo",
            "$0.99",
            "$3.99",
            "2027",
            "Neo-Citania",
            "432 Hz",
            "528 Hz",
            "Espiral de la Serpiente",
            "Protocolo 23-R",
            "158.ª hoja",
            "Made with AI",
            "sin narración sintética",
            "Nico Pez",
        ):
            self.assertIn(marker, self.es_text, f"ES /es/universe missing Canon v7.1 marker: {marker!r}")
        self.assertRegex(
            self.es_text,
            r"Kora\s+Vega[^.!?\n]{0,160}\bpareja\b|\bpareja\b[^.!?\n]{0,160}Kora\s+Vega",
        )
        self.assertEqual([], bp._check_forbidden_es_rules("es/universe.html", self.es_text, self.glossary))
        self.assertEqual([], bp._check_register_consistency("es/universe.html", self.es_text, self.glossary, target_register="neutral"))

        # Strict forbidden terms across both EN & ES (raw + visible)
        forbidden_patterns = (
            r"\bKora\s+Chen\b",
            r"\bKora(?:\s+Vega)?\b[^.!?\n]{0,120}\b(?:sisters?|siblings?|hermanas?|hermanos?)\b",
            r"\b(?:sisters?|siblings?|hermanas?|hermanos?)\b[^.!?\n]{0,120}\bKora(?:\s+Vega)?\b",
            r"\bAmazon\b|\bKindle\b|\bKDP\b|\bApple\s+Books\b|\bKobo\b|\bBarnes\s*(?:&|and)\s*Noble\b|\bAudible\b|\bIngramSpark\b|\bDraft2Digital\b|\bGumroad\b",
            r"\bpre-?orders?\b|\bpre-?ventas?\b|\bprerreservas?\b",
            r"\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{1,2},?\s+2027\b",
            r"\b\d{1,2}\s+de\s+(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre)\s+de\s+2027\b",
            r"\b2027-(?:0[1-9]|1[0-2])(?:-(?:0[1-9]|[12]\d|3[01]))?\b",
            r"\b(?:Q|T)[1-4]\s*(?:of\s+|de\s+)?2027\b",
            r"\bAI\s+voices?\b|\bvoces?\s+(?:de\s+|con\s+)?IA\b|\bTTS\b",
            r"\bGoalChain\b|\bSolana\b|\bcrypto(?:currency)?\b|\bcripto(?:monedas?|activos?)?\b|\btokens?\b|\bblockchain\b|\bweb3\b|\bNFTs?\b|\bMatchday\b|\bDevnet\b",
            r"\binvest(?:ment|ors?|ing)?\b|\brevenue-?share\b|\bbuybacks?\b|\bplay-?to-?earn\b|\byield\b",
            r"Reconfigured\s+Renaissance\s+Protocol|\bFirst\s+Invitation\b|\bPrimera\s+Invitaci[oó]n\b",
            r"\bNeo[- ]Veridia\b",
        )
        for side, raw, vis in (("EN", self.en_html, self.en_text), ("ES", self.es_html, self.es_text)):
            for pat in forbidden_patterns:
                rx = re.compile(pat, re.IGNORECASE)
                self.assertNotRegex(vis, rx, f"{side} visible text matched forbidden pattern: {pat}")
                self.assertNotRegex(raw, rx, f"{side} raw HTML matched forbidden pattern: {pat}")

        # Chapter-count drift guard: no invalid N chapters / N capítulos
        chapter_drift_rx = re.compile(
            r"\b(?:[1-9]|1[0-4]|1[6-9]|[2-9]\d)\s+(?:chapters?|cap[ií]tulos?)\b",
            re.IGNORECASE,
        )
        self.assertNotRegex(self.en_text, chapter_drift_rx)
        self.assertNotRegex(self.es_text, chapter_drift_rx)

        # Strict banned-strings check
        self.assertEqual(0, cbs.main([self.en_path, "--strict"]))
        self.assertEqual(0, cbs.main([self.es_path, "--strict"]))

    def test_04_aria_and_semantic_landmarks_on_en_and_es(self) -> None:
        for side, doc in (("EN", self.en_doc), ("ES", self.es_doc)):
            id_set = set(doc.ids)
            self.assertEqual(
                len(doc.ids),
                len(id_set),
                f"{side} duplicate IDs detected: {[i for i in id_set if doc.ids.count(i) > 1]}",
            )
            self.assertEqual([], doc.positive_tabindex, f"{side} positive tabindex forbidden")
            for attr, ref_id in doc.aria_refs:
                self.assertIn(ref_id, id_set, f"{side} broken {attr}={ref_id!r}")

            # Heading hierarchy: single h1 and no skipped heading levels
            self.assertEqual(1, doc.heading_levels.count(1), f"{side} must have exactly one <h1>")
            for prev, curr in zip(doc.heading_levels, doc.heading_levels[1:]):
                self.assertLessEqual(curr - prev, 1, f"{side} skipped heading level h{prev} -> h{curr}")

            # Filter groups use role="group" with aria-labelledby
            self.assertEqual(2, len(doc.filter_groups), f"{side} expected 2 filter groups (faction + role)")
            for grp in doc.filter_groups:
                self.assertEqual("group", grp.get("role"))
                self.assertTrue(grp.get("aria-labelledby") in id_set)

            # Filter buttons expose aria-pressed with "all" true and others false
            for grp_name in ("faction", "role"):
                grp_btns = [b for b in doc.filter_buttons if b["data-filter-group"] == grp_name]
                pressed = [b["data-filter-key"] for b in grp_btns if b.get("aria-pressed") == "true"]
                unpressed = [b["data-filter-key"] for b in grp_btns if b.get("aria-pressed") == "false"]
                self.assertEqual(["all"], pressed, f"{side} {grp_name} default aria-pressed must be ['all']")
                self.assertEqual(len(grp_btns) - 1, len(unpressed), f"{side} {grp_name} remaining buttons must be aria-pressed='false'")

            # Polite live status readout present
            self.assertEqual(1, len(doc.status_regions), f"{side} expected 1 explorer status region")
            self.assertEqual("polite", doc.status_regions[0].get("aria-live"))
            self.assertEqual("status", doc.status_regions[0].get("role"))

            # Reset controls present (inline + empty state)
            self.assertGreaterEqual(len(doc.reset_buttons), 2, f"{side} expected inline + empty-state reset buttons")

    def test_05_explorer_script_xss_safety_and_brand_cleanliness(self) -> None:
        # dist/ copy matches src/ byte-for-byte
        self.assertEqual(self.js_src, self.js_dist, "dist/assets/js/canon-explorer.js drifted from src/")

        # Node syntax check
        res = subprocess.run(["node", "--check", self.js_src_path], capture_output=True, text=True, check=False)
        self.assertEqual(0, res.returncode, f"node --check failed on canon-explorer.js:\n{res.stderr}")

        # Zero unsafe DOM sinks or dynamic execution primitives anywhere in canon-explorer.js
        unsafe_patterns = (
            r"\binnerHTML\b",
            r"\bouterHTML\b",
            r"\binsertAdjacentHTML\b",
            r"\bdocument\.write(?:ln)?\b",
            r"\beval\s*\(",
            r"\bnew\s+Function\b",
            r"\bFunction\s*\(",
            r"javascript:",
            r"\bset(?:Timeout|Interval)\s*\(\s*['\"`]",
        )
        for pat in unsafe_patterns:
            self.assertNotRegex(
                self.js_src,
                re.compile(pat),
                f"XSS-unsafe primitive matched in canon-explorer.js: {pat}",
            )

        # Must use textContent and aria-pressed + keyboard event handling
        self.assertIn("textContent", self.js_src)
        self.assertIn("aria-pressed", self.js_src)
        self.assertIn("keydown", self.js_src)
        for key_name in ("ArrowRight", "ArrowLeft", "ArrowDown", "ArrowUp", "Home", "End", "Enter"):
            self.assertIn(key_name, self.js_src, f"Missing keyboard handler for {key_name}")

        # Brand separation: zero forbidden crypto/Solana/token terms inside canon-explorer.js
        self.assertNotRegex(
            self.js_src,
            re.compile(r"\b(?:GoalChain|Solana|crypto|tokens?|blockchain|web3|wallet|NFTs?|Matchday|Devnet)\b", re.IGNORECASE),
        )

    def test_06_explorer_js_runtime_filtering_keyboard_and_hostile_hash(self) -> None:
        script = r"""
        const assert = require("node:assert/strict");
        const path = require("node:path");
        const explorer = require(path.resolve("goalworld_site/src/assets/js/canon-explorer.js"));

        // 1. Pure helpers: navigation index wrapping & filter key normalization
        assert.equal(explorer.computeNextIndex(0, "ArrowRight", 4), 1);
        assert.equal(explorer.computeNextIndex(3, "ArrowRight", 4), 0);
        assert.equal(explorer.computeNextIndex(0, "ArrowLeft", 4), 3);
        assert.equal(explorer.computeNextIndex(2, "ArrowUp", 4), 1);
        assert.equal(explorer.computeNextIndex(1, "ArrowDown", 4), 2);
        assert.equal(explorer.computeNextIndex(2, "Home", 4), 0);
        assert.equal(explorer.computeNextIndex(0, "End", 4), 3);
        assert.equal(explorer.computeNextIndex(0, "Tab", 4), -1);

        assert.equal(explorer.normalizeFilterKey("fractured", explorer.FILTER_FACTION_KEYS), "fractured");
        assert.equal(explorer.normalizeFilterKey("<img src=x onerror=alert(1)>", explorer.FILTER_FACTION_KEYS), "all");
        assert.equal(explorer.normalizeFilterKey(null, explorer.FILTER_ROLE_KEYS), "all");

        // 2. Minimal DOM harness to test mountExplorer() end-to-end (EN & ES)
        function makeEl(attrs, text) {
          const map = Object.assign({}, attrs || {});
          const listeners = {};
          const classes = new Set();
          return {
            hidden: map.hidden === "true",
            textContent: text || "",
            focused: false,
            classList: {
              add: (c) => classes.add(c),
              toggle: (c, on) => (on ? classes.add(c) : classes.delete(c)),
              contains: (c) => classes.has(c)
            },
            getAttribute: (k) => (Object.prototype.hasOwnProperty.call(map, k) ? map[k] : null),
            setAttribute: (k, v) => { map[k] = String(v); },
            addEventListener: (ev, fn) => { (listeners[ev] = listeners[ev] || []).push(fn); },
            dispatch: (ev, payload) => {
              (listeners[ev] || []).forEach((fn) => fn(payload || { preventDefault() {} }));
            },
            focus: function () { this.focused = true; }
          };
        }

        function buildFixture(lang) {
          const factionBtns = [
            makeEl({ "data-filter-group": "faction", "data-filter-key": "all", "data-filter-label": lang === "es" ? "Todas las facciones" : "All factions", "aria-pressed": "true" }, "All"),
            makeEl({ "data-filter-group": "faction", "data-filter-key": "fractured", "data-filter-label": lang === "es" ? "Los Fracturados · 528 Hz" : "The Fractured · 528 Hz", "aria-pressed": "false" }, "Fractured"),
            makeEl({ "data-filter-group": "faction", "data-filter-key": "neurosys", "data-filter-label": lang === "es" ? "NeuroSys y El Arquitecto · 432 Hz" : "NeuroSys & The Architect · 432 Hz", "aria-pressed": "false" }, "NeuroSys"),
            makeEl({ "data-filter-group": "faction", "data-filter-key": "outer-perimeter", "data-filter-label": lang === "es" ? "Perímetro Exterior y Red Yggdrasil" : "Outer Perimeter & Yggdrasil", "aria-pressed": "false" }, "Outer")
          ];
          const roleBtns = [
            makeEl({ "data-filter-group": "role", "data-filter-key": "all", "data-filter-label": lang === "es" ? "Todos los roles" : "All roles", "aria-pressed": "true" }, "All Roles"),
            makeEl({ "data-filter-group": "role", "data-filter-key": "character", "data-filter-label": lang === "es" ? "Personajes" : "Characters & Leads", "aria-pressed": "false" }, "Characters"),
            makeEl({ "data-filter-group": "role", "data-filter-key": "antagonist", "data-filter-label": lang === "es" ? "Antagonista del sistema" : "System Antagonist", "aria-pressed": "false" }, "Antagonist"),
            makeEl({ "data-filter-group": "role", "data-filter-key": "faction", "data-filter-label": lang === "es" ? "Facciones y fuerzas" : "Factions & Forces", "aria-pressed": "false" }, "Factions")
          ];
          const cards = [
            makeEl({ "data-canon-card": "", "data-canon-entity": "mileo-chen", "data-faction": "fractured", "data-role": "character" }),
            makeEl({ "data-canon-card": "", "data-canon-entity": "kora-vega", "data-faction": "fractured", "data-role": "character" }),
            makeEl({ "data-canon-card": "", "data-canon-entity": "sierra-catalano", "data-faction": "fractured", "data-role": "character" }),
            makeEl({ "data-canon-card": "", "data-canon-entity": "darius-thorne", "data-faction": "fractured", "data-role": "character" }),
            makeEl({ "data-canon-card": "", "data-canon-entity": "emma-lockhart", "data-faction": "neurosys", "data-role": "character" }),
            makeEl({ "data-canon-card": "", "data-canon-entity": "the-architect", "data-faction": "neurosys", "data-role": "antagonist" }),
            makeEl({ "data-canon-card": "", "data-canon-entity": "owen-roth", "data-faction": "outer-perimeter", "data-role": "character" }),
            makeEl({ "data-canon-card": "", "data-canon-entity": "faction-the-fractured", "data-faction": "fractured", "data-role": "faction" }),
            makeEl({ "data-canon-card": "", "data-canon-entity": "faction-neurosys", "data-faction": "neurosys", "data-role": "faction" }),
            makeEl({ "data-canon-card": "", "data-canon-entity": "faction-perimeter-yggdrasil", "data-faction": "outer-perimeter", "data-role": "faction" })
          ];
          const statusEl = makeEl({ "data-explorer-status": "" }, "");
          const emptyEl = makeEl({ "data-explorer-empty": "", hidden: "true" }, "");
          const inlineReset = makeEl({ "data-explorer-reset": "", "data-reset-inline": "true", hidden: "true" }, "Reset");
          const emptyReset = makeEl({ "data-explorer-reset": "" }, "Show all");

          const root = makeEl({ "data-canon-explorer": "v7.1", "data-explorer-lang": lang }, "");
          root.querySelectorAll = (sel) => {
            if (sel === '[data-filter-group="faction"][data-filter-key]') return factionBtns;
            if (sel === '[data-filter-group="role"][data-filter-key]') return roleBtns;
            if (sel === "[data-canon-card]") return cards;
            if (sel === "[data-explorer-reset]") return [inlineReset, emptyReset];
            return [];
          };
          root.querySelector = (sel) => {
            if (sel === "[data-explorer-status]") return statusEl;
            if (sel === "[data-explorer-empty]") return emptyEl;
            return null;
          };
          return { root, factionBtns, roleBtns, cards, statusEl, emptyEl, inlineReset, emptyReset };
        }

        // Test EN full interaction flow (click + ArrowRight/Home/End + Enter/Space + empty state + reset)
        const en = buildFixture("en");
        explorer.mountExplorer(en.root);
        assert.equal(en.statusEl.textContent, "Showing 10 of 10 verified Canon v7.1 profiles.");
        assert.equal(en.emptyEl.hidden, true);
        assert.equal(en.inlineReset.hidden, true);

        // ArrowRight from "all" focuses "fractured"; Enter activates "fractured" (5 cards)
        let prevented = false;
        en.factionBtns[0].dispatch("keydown", { key: "ArrowRight", preventDefault() { prevented = true; } });
        assert.equal(prevented, true);
        assert.equal(en.factionBtns[1].focused, true);
        en.factionBtns[1].dispatch("keydown", { key: "Enter", preventDefault() {} });
        assert.equal(en.factionBtns[1].getAttribute("aria-pressed"), "true");
        assert.equal(en.factionBtns[0].getAttribute("aria-pressed"), "false");
        assert.equal(en.cards.filter((c) => !c.hidden).length, 5);
        assert.equal(en.inlineReset.hidden, false);
        assert.ok(en.statusEl.textContent.includes("Showing 5 of 10"));

        // Space on "antagonist" combines with "fractured" -> 0 cards -> empty state shown
        en.roleBtns[2].dispatch("keydown", { key: " ", preventDefault() {} });
        assert.equal(en.cards.filter((c) => !c.hidden).length, 0);
        assert.equal(en.emptyEl.hidden, false);
        assert.ok(en.statusEl.textContent.includes("No verified Canon v7.1 profiles match"));

        // Reset restores all 10 cards and returns focus to "all" faction button
        en.factionBtns[0].focused = false;
        en.emptyReset.dispatch("click");
        assert.equal(en.cards.filter((c) => !c.hidden).length, 10);
        assert.equal(en.emptyEl.hidden, true);
        assert.equal(en.factionBtns[0].focused, true);

        // Test ES announcements + End/Home keys
        const es = buildFixture("es");
        explorer.mountExplorer(es.root);
        assert.equal(es.statusEl.textContent, "Mostrando 10 de 10 perfiles verificados del Canon v7.1.");
        es.factionBtns[0].dispatch("keydown", { key: "End", preventDefault() {} });
        assert.equal(es.factionBtns[3].focused, true);
        es.factionBtns[3].dispatch("click");
        assert.equal(es.cards.filter((c) => !c.hidden).length, 2);
        assert.ok(es.statusEl.textContent.includes("Mostrando 2 de 10"));
        assert.ok(es.statusEl.textContent.includes("Facción: Perímetro Exterior y Red Yggdrasil"));

        // Test hostile URL hash falls back cleanly to "all" with zero injection
        global.window = { location: { hash: "#explorer-faction=<script>alert(1)</script>&explorer-role=evil" } };
        const hostile = buildFixture("en");
        const ctrl = explorer.mountExplorer(hostile.root);
        assert.deepEqual(ctrl.getState(), { faction: "all", role: "all" });
        assert.equal(hostile.cards.filter((c) => !c.hidden).length, 10);
        assert.ok(!hostile.statusEl.textContent.includes("<script>"));
        delete global.window;

        console.log("EXPLORER_RUNTIME_OK");
        """
        res = subprocess.run(["node", "-e", script], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(0, res.returncode, f"JS runtime test failed:\n{res.stdout}\n{res.stderr}")
        self.assertIn("EXPLORER_RUNTIME_OK", res.stdout)


    def test_peer_review_hardening_en_es_search_controls_and_aria(self):
        """Peer-review regression: EN/ES search controls, ARIA attributes, and zero unsafe DOM sinks."""
        for label, html_path in (
            ("EN", os.path.join(DIST_DIR, "universe.html")),
            ("ES", os.path.join(DIST_DIR, "es", "universe.html")),
        ):
            with open(html_path, encoding="utf-8") as fh:
                html = fh.read()
            self.assertIn('data-msg-search-prefix="', html, f"{label} missing data-msg-search-prefix")
            self.assertIn("data-explorer-search", html, f"{label} missing data-explorer-search input")
            self.assertIn('aria-live="polite"', html, f"{label} missing aria-live polite status region")

        with open(os.path.join(SRC_DIR, "assets", "js", "canon-explorer.js"), encoding="utf-8") as fh:
            js_text = fh.read()
        for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
            self.assertNotIn(sink, js_text, f"Unsafe DOM/JS sink {sink!r} found in canon-explorer.js")
        self.assertIn("DANGEROUS_KEYS", js_text)
        self.assertIn("foldDiacritics", js_text)

    def test_peer_review_hardening_build_policy_folding_and_parity(self):
        """Peer-review regression: build.mjs NFKC/ZWSP/NFD policy folding, entity parity & expanded guards."""
        with open(os.path.join(SITE_DIR, "build.mjs"), encoding="utf-8") as fh:
            build_js = fh.read()
        for marker in (
            "foldPolicyText",
            "Canon Explorer entity parity drift",
            "assets/js/canon-explorer.js",
            "Bookshop.org",
            r"Casa\s+del\s+Libro",
            "AI voice / TTS",
        ):
            self.assertIn(marker, build_js, f"build.mjs missing peer-review guard: {marker}")

    def test_peer_review_hardening_js_security_and_diacritic_search(self):
        """Peer-review regression: prototype-pollution resistance, URL bounds & NFD diacritic search."""
        js_path = os.path.join(SRC_DIR, "assets", "js", "canon-explorer.js")
        script = f"""
        const assert = require("node:assert/strict");
        const explorer = require({js_path!r});

        // 1. Prototype-pollution & hostile URL state resistance
        const hostileUrl = explorer.parseUrlFilterState(
          "?explorer-faction=__proto__&explorer-role=constructor&explorer-q=" + "a".repeat(300) + "&explorer-entity=../../etc/passwd",
          "#explorer-faction=prototype&explorer-role=toString",
          ["all", "fractured", "neurosys", "outer-perimeter"],
          ["all", "character", "antagonist", "faction"],
          Object.assign(Object.create(null), {{ "mileo-chen": true, "kora-vega": true }})
        );
        assert.equal(hostileUrl.faction, "all");
        assert.equal(hostileUrl.role, "all");
        assert.equal(hostileUrl.entity, "");
        assert.ok(hostileUrl.query.length <= 120, "query must be bounded");
        assert.equal(({{}}).polluted, undefined);

        // 2. Diacritic folding works for Spanish/English search terms
        assert.equal(explorer.foldDiacritics("Búsqueda Míleo Facción"), "busqueda mileo faccion");
        assert.equal(explorer.sanitizeSearchQuery("  <b>Kora\u200B Vega</b>  ").includes("\u200B"), false);

        // 3. Valid entity allowlist passes, unknown slugs rejected
        const validUrl = explorer.parseUrlFilterState(
          "?explorer-faction=fractured&explorer-entity=kora-vega",
          "",
          ["all", "fractured", "neurosys", "outer-perimeter"],
          ["all", "character", "antagonist", "faction"],
          Object.assign(Object.create(null), {{ "mileo-chen": true, "kora-vega": true }})
        );
        assert.equal(validUrl.faction, "fractured");
        assert.equal(validUrl.entity, "kora-vega");
        console.log("PEER_REVIEW_JS_HARDENING_OK");
        """
        res = subprocess.run(["node", "-e", script], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(0, res.returncode, f"Peer-review JS test failed:\n{res.stdout}\n{res.stderr}")
        self.assertIn("PEER_REVIEW_JS_HARDENING_OK", res.stdout)


if __name__ == "__main__":
    unittest.main()
