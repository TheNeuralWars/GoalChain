"""Unit & security contract tests for the /book & /es/book 2027 Launch Milestone Roadmap
and XSS-Safe Shareable Canon v7.1 Quote Deep-Links.

Verifies:
  1. EN (/book.html) and ES (/es/book.html) structural parity:
     - Identical ordered 2027 Launch Roadmap milestone IDs and status indicators.
     - Identical ordered Canon v7.1 quote preset IDs across EN HTML, ES HTML, and book-quotes.js.
     - Verified Canon v7.1 quote provenance (every preset quote exists verbatim in repo pages).
     - Extensionless mirror parity (book/index.html, es/book/index.html) and byte-identical JS dist copy.
  2. Strict Canon v7.1 & public copy compliance:
     - 15 chapters + epilogue / 15 capítulos + epílogo, Official Edition (v7.1).
     - Kora Vega explicitly Mileo's partner / pareja (never sister / hermana / Kora Chen).
     - $0.99 launch week / $3.99 regular, "2027" only (zero exact dates), zero store names.
     - "Made with AI" disclosure preserved, zero AI voices / TTS, zero investment/crypto/brand leaks.
     - Direct Kit 10366763 waitlist CTA consistent with the single Kit 10366763 form on each page.
     - Spanish copy passes bilingual_parity.py glossary, forbidden rules, and neutral register checks.
  3. XSS, parameter-injection & prototype-pollution resistance (static + live Node.js execution):
     - Zero unsafe DOM sinks (innerHTML, outerHTML, insertAdjacentHTML, document.write, eval, Function).
     - Zero cookies or browser storage calls in book-quotes.js.
     - Strict allowlist (Map + ^[a-z0-9-]+$ + dangerous-key blocklist) rejects __proto__, constructor,
       prototype, HTML tags, script payloads, path traversal, and malformed encoding with safe default fallback.
     - Live DOM hydration tests for valid deep-links, hostile deep-links, keyboard navigation,
       history sync, Clipboard API + fallback copy, and EN/ES polite aria-live announcements.
  4. ARIA semantics, focusability & responsive CSS checks.

Run:
  python3 -m unittest discover -s goalworld_site/tools/tests -p 'test_book_roadmap_and_quotes.py' -v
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

KIT_ENDPOINT = "https://app.kit.com/forms/10366763/subscriptions"

EXPECTED_MILESTONES = [
    ("canon-v71-locked", "complete"),
    ("chapter-1-reader-live", "live"),
    ("bilingual-proofing-typography", "in-progress"),
    ("arc-waitlist-dispatch", "open"),
    ("release-window-2027", "upcoming"),
]

EXPECTED_QUOTE_IDS = [
    "grief-receipt",
    "copper-taste",
    "emma-lockhart",
    "158th-leaf",
    "neo-citania-rain",
]


class BookSurfaceParser(HTMLParser):
    """Extracts roadmap, quote deep-link widget, Kit CTA, ARIA, and outline signals."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.html_lang: str | None = None
        self.script_srcs: list[str] = []
        self.ids: list[str] = []
        self.aria_refs: list[tuple[str, str]] = []
        self.positive_tabindex: list[str] = []
        self.heading_levels: list[int] = []

        self.roadmap_sections: list[dict[str, str]] = []
        self.milestones: list[tuple[str, str]] = []
        self.roadmap_lists: list[dict[str, str]] = []
        self.roadmap_kit_ctas: list[dict[str, str]] = []

        self.quote_sections: list[dict[str, str]] = []
        self.quote_groups: list[dict[str, str]] = []
        self.quote_buttons: list[dict[str, str]] = []
        self.copy_link_buttons: list[dict[str, str]] = []
        self.copy_text_buttons: list[dict[str, str]] = []
        self.quote_status_regions: list[dict[str, str]] = []
        self.quote_url_previews: list[str] = []

        self.kit_forms: list[dict[str, str]] = []

        self._in_roadmap = False
        self._roadmap_depth = 0
        self._in_quotes = False
        self._quotes_depth = 0
        self._in_url_preview = False
        self._url_preview_buf: list[str] = []
        self._roadmap_text_parts: list[str] = []
        self._quotes_text_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        raw_keys = {k.lower() for k, _ in attrs}
        a = {k.lower(): ("" if v is None else v) for k, v in attrs}
        is_void = tag in ("img", "input", "br", "hr", "source", "link", "meta")

        if tag == "html":
            self.html_lang = a.get("lang", "").strip() or None
        elif tag == "script" and a.get("src"):
            self.script_srcs.append(a["src"])
        elif tag == "form" and a.get("data-kit-endpoint") == KIT_ENDPOINT:
            self.kit_forms.append(a)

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

        if "data-launch-roadmap" in raw_keys:
            self.roadmap_sections.append(a)
            self._in_roadmap = True
            self._roadmap_depth = 1
        elif self._in_roadmap and not is_void:
            self._roadmap_depth += 1

        if "data-canon-quotes" in raw_keys:
            self.quote_sections.append(a)
            self._in_quotes = True
            self._quotes_depth = 1
        elif self._in_quotes and not is_void:
            self._quotes_depth += 1

        if self._in_roadmap:
            if tag == "ol" and "launch-roadmap-list" in a.get("class", "").split():
                self.roadmap_lists.append(a)
            if "data-milestone-id" in raw_keys:
                self.milestones.append((a["data-milestone-id"], a.get("data-milestone-status", "")))
            if tag == "a" and a.get("data-kit-form-id") == "10366763":
                self.roadmap_kit_ctas.append(a)

        if self._in_quotes:
            if a.get("role") == "group":
                self.quote_groups.append(a)
            if tag == "button" and "data-quote-select" in raw_keys:
                self.quote_buttons.append(a)
            if tag == "button" and "data-quote-copy-link" in raw_keys:
                self.copy_link_buttons.append(a)
            if tag == "button" and "data-quote-copy-text" in raw_keys:
                self.copy_text_buttons.append(a)
            if "data-quote-status" in raw_keys:
                status_meta = dict(a)
                status_meta["_has_hidden"] = "true" if "hidden" in raw_keys else "false"
                self.quote_status_regions.append(status_meta)
            if "data-quote-url-preview" in raw_keys:
                self._in_url_preview = True
                self._url_preview_buf = []

    def handle_endtag(self, tag: str) -> None:
        is_void = tag in ("img", "input", "br", "hr", "source", "link", "meta")
        if self._in_url_preview and tag in ("code", "span", "p"):
            self._in_url_preview = False
            self.quote_url_previews.append(re.sub(r"\s+", " ", "".join(self._url_preview_buf)).strip())
        if self._in_roadmap and not is_void:
            self._roadmap_depth -= 1
            if self._roadmap_depth <= 0:
                self._in_roadmap = False
        if self._in_quotes and not is_void:
            self._quotes_depth -= 1
            if self._quotes_depth <= 0:
                self._in_quotes = False

    def handle_data(self, data: str) -> None:
        if self._in_url_preview:
            self._url_preview_buf.append(data)
        if self._in_roadmap:
            self._roadmap_text_parts.append(data)
        if self._in_quotes:
            self._quotes_text_parts.append(data)

    @property
    def roadmap_text(self) -> str:
        return re.sub(r"\s+", " ", "".join(self._roadmap_text_parts)).strip()

    @property
    def quotes_text(self) -> str:
        return re.sub(r"\s+", " ", "".join(self._quotes_text_parts)).strip()


class TestBookRoadmapAndQuotes(unittest.TestCase):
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

        cls.en_path = os.path.join(DIST_DIR, "book.html")
        cls.en_mirror_path = os.path.join(DIST_DIR, "book", "index.html")
        cls.es_path = os.path.join(DIST_DIR, "es", "book.html")
        cls.es_mirror_path = os.path.join(DIST_DIR, "es", "book", "index.html")
        cls.js_src_path = os.path.join(SRC_DIR, "assets", "js", "book-quotes.js")
        cls.js_dist_path = os.path.join(DIST_DIR, "assets", "js", "book-quotes.js")
        cls.css_dist_path = os.path.join(DIST_DIR, "assets", "css", "site.css")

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
        with open(cls.css_dist_path, encoding="utf-8") as fh:
            cls.css_text = fh.read()

        cls.en_doc = BookSurfaceParser()
        cls.en_doc.feed(cls.en_html)
        cls.en_doc.close()
        cls.en_text = cbs.visible_text(cls.en_html)

        cls.es_doc = BookSurfaceParser()
        cls.es_doc.feed(cls.es_html)
        cls.es_doc.close()
        cls.es_text = cbs.visible_text(cls.es_html)

        cls.glossary = bp.load_glossary(GLOSSARY_PATH)

    def test_01_en_es_roadmap_and_quote_preset_parity(self) -> None:
        # Built mirrors and dist JS match source byte-for-byte
        self.assertEqual(self.en_html, self.en_mirror_html)
        self.assertEqual(self.es_html, self.es_mirror_html)
        self.assertEqual(self.js_src, self.js_dist, "dist/assets/js/book-quotes.js drifted from src/")

        # Both /book.html and /es/book.html wire /assets/js/book-quotes.js
        self.assertIn("/assets/js/book-quotes.js", self.en_doc.script_srcs)
        self.assertIn("/assets/js/book-quotes.js", self.es_doc.script_srcs)

        # Exactly one Launch Roadmap section and one Canon Quotes section on each page
        self.assertEqual(1, len(self.en_doc.roadmap_sections))
        self.assertEqual(1, len(self.es_doc.roadmap_sections))
        self.assertEqual("launch-roadmap", self.en_doc.roadmap_sections[0].get("id"))
        self.assertEqual("launch-roadmap", self.es_doc.roadmap_sections[0].get("id"))
        self.assertEqual("en", self.en_doc.roadmap_sections[0].get("data-roadmap-lang"))
        self.assertEqual("es", self.es_doc.roadmap_sections[0].get("data-roadmap-lang"))

        self.assertEqual(1, len(self.en_doc.quote_sections))
        self.assertEqual(1, len(self.es_doc.quote_sections))
        self.assertEqual("canon-quotes", self.en_doc.quote_sections[0].get("id"))
        self.assertEqual("canon-quotes", self.es_doc.quote_sections[0].get("id"))
        self.assertEqual("en", self.en_doc.quote_sections[0].get("data-quotes-lang"))
        self.assertEqual("es", self.es_doc.quote_sections[0].get("data-quotes-lang"))

        # 1:1 EN/ES milestone roadmap ID & status parity
        self.assertEqual(EXPECTED_MILESTONES, self.en_doc.milestones)
        self.assertEqual(EXPECTED_MILESTONES, self.es_doc.milestones)

        # 1:1 EN/ES quote preset selector ID parity (HTML + JS module)
        en_quote_ids = [b["data-quote-select"] for b in self.en_doc.quote_buttons]
        es_quote_ids = [b["data-quote-select"] for b in self.es_doc.quote_buttons]
        self.assertEqual(EXPECTED_QUOTE_IDS, en_quote_ids)
        self.assertEqual(EXPECTED_QUOTE_IDS, es_quote_ids)

        # Default static canonical deep-link URL previews
        self.assertEqual(
            ["https://goalworld.fun/book.html?quote=grief-receipt#canon-quotes"],
            self.en_doc.quote_url_previews,
        )
        self.assertEqual(
            ["https://goalworld.fun/es/book.html?quote=grief-receipt#canon-quotes"],
            self.es_doc.quote_url_previews,
        )

        # Verify book-quotes.js exposes exact same EN/ES preset IDs and grounded Canon v7.1 prose
        node_check = f"""
        const mod = require({self.js_src_path!r});
        console.log(JSON.stringify({{
          presetIds: mod.PRESET_IDS,
          en: mod.getPresets("en"),
          es: mod.getPresets("es"),
        }}));
        """
        proc = subprocess.run(["node", "-e", node_check], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(0, proc.returncode, f"Node preset dump failed:\n{proc.stderr}")
        payload = json.loads(proc.stdout)
        self.assertEqual(EXPECTED_QUOTE_IDS, payload["presetIds"])
        self.assertEqual(EXPECTED_QUOTE_IDS, [p["id"] for p in payload["en"]])
        self.assertEqual(EXPECTED_QUOTE_IDS, [p["id"] for p in payload["es"]])

        # Grounded prose guard: every EN & ES preset quote must already exist in verified repo pages
        with open(os.path.join(DIST_DIR, "reader.html"), encoding="utf-8") as fh:
            reader_text = cbs.visible_text(fh.read())
        en_corpus = self.en_text + "\n" + reader_text
        es_corpus = self.es_text + "\n" + reader_text
        for item in payload["en"]:
            stripped = item["quote"].strip("“”\" ")
            self.assertIn(stripped, en_corpus, f"EN preset {item['id']!r} not grounded in verified repo prose")
        for item in payload["es"]:
            stripped = item["quote"].strip("«»\" ")
            self.assertIn(stripped, es_corpus, f"ES preset {item['id']!r} not grounded in verified repo prose")

    def test_02_canon_v7_1_copy_guards_and_kit_10366763_cta(self) -> None:
        # Single Kit 10366763 form preserved on both EN & ES; roadmap exposes direct Kit 10366763 CTAs to #waitlist
        self.assertEqual(1, len(self.en_doc.kit_forms))
        self.assertEqual(1, len(self.es_doc.kit_forms))
        self.assertGreaterEqual(len(self.en_doc.roadmap_kit_ctas), 2)
        self.assertGreaterEqual(len(self.es_doc.roadmap_kit_ctas), 2)
        self.assertTrue(all(a.get("href") == "#waitlist" for a in self.en_doc.roadmap_kit_ctas))
        self.assertTrue(all(a.get("href") == "#waitlist" for a in self.es_doc.roadmap_kit_ctas))

        # Positive Canon v7.1 markers inside the EN roadmap
        for marker in (
            "15 chapters + epilogue",
            "Official Edition (v7.1)",
            "Kora Vega",
            "partner",
            "$0.99 launch week",
            "$3.99 regular",
            "2027",
            "10366763",
            "Made with AI",
            "Neo-Citania",
        ):
            self.assertIn(marker, self.en_doc.roadmap_text, f"EN roadmap missing Canon v7.1 marker: {marker!r}")

        # Positive Canon v7.1 markers inside the ES roadmap
        for marker in (
            "15 capítulos + epílogo",
            "Edición Oficial (v7.1)",
            "Kora Vega",
            "pareja",
            "$0.99",
            "$3.99",
            "2027",
            "10366763",
            "Made with AI",
            "Neo-Citania",
        ):
            self.assertIn(marker, self.es_doc.roadmap_text, f"ES roadmap missing Canon v7.1 marker: {marker!r}")

        # Kora Vega relationship check in both roadmaps
        self.assertRegex(
            self.en_doc.roadmap_text,
            r"partner\s+Kora\s+Vega|Kora\s+Vega[^.!?\n]{0,120}\bpartner\b",
        )
        self.assertRegex(
            self.es_doc.roadmap_text,
            r"pareja\s+Kora\s+Vega|Kora\s+Vega[^.!?\n]{0,120}\bpareja\b",
        )

        # Forbidden copy / store / exact-date / brand / AI-voice / financial rules across EN, ES, and book-quotes.js
        forbidden_patterns = (
            r"\bKora\s+Chen\b",
            r"\bKora(?:\s+Vega)?\b[^.!?\n]{0,120}\b(?:sisters?|siblings?|hermanas?|hermanos?)\b",
            r"\b(?:sisters?|siblings?|hermanas?|hermanos?)\b[^.!?\n]{0,120}\bKora(?:\s+Vega)?\b",
            r"\bAmazon\b|\bKindle\b|\bKDP\b|\bApple\s+Books\b|\bKobo\b|\bBarnes\s*(?:&|and)\s*Noble\b|\bAudible\b|\bIngramSpark\b|\bDraft2Digital\b|\bGumroad\b|\bBookshop(?:\.org)?\b|\bNook\b|\bSmashwords\b|\bGoogle\s+Play\s+Books\b",
            r"\bCasa\s+del\s+Libro\b|\bBuscalibre\b|\bMercado\s+Libre\b",
            r"\bpre[- ]?orders?\b|\bpre[- ]?ventas?\b|\bprerreservas?\b|\breserva\s+ya\b",
            r"\bavailable\s+(?:now|today)\b|\bout\s+now\b|\bya\s+disponible\b|\bdisponible\s+(?:ya|ahora|hoy)\b",
            r"\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s+(?:\d{1,2}(?:st|nd|rd|th)?,?\s+)?2027\b",
            r"\b(?:\d{1,2}\s+de\s+)?(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|sep?tiembre|octubre|noviembre|diciembre)(?:\s+de|\s+del)?\s+2027\b",
            r"\b2027-(?:0[1-9]|1[0-2])(?:-(?:0[1-9]|[12]\d|3[01]))?\b|\b(?:Q|T)[1-4]\s*(?:of\s+|de\s+)?2027\b",
            r"\b(?:early|mid|late|principios\s+de|mediados\s+de|finales\s+de)[-\s]+2027\b",
            r"\bAI\s+voices?\b|\bvoces?\s+(?:de\s+|con\s+)?IA\b|\bTTS\b|text[- ]to[- ]speech",
            r"\bGoalChain\b|\bSolana\b|\bcrypto(?:currency)?\b|\bcripto(?:monedas?|activos?)?\b|\btokens?\b|\bwallets?\b|\bblockchain\b|\bweb3\b|\bNFTs?\b|\bMatchday\b|\bDevnet\b|play\.goalworld\.fun",
            r"\binvest(?:ment|ors?|ing)?\b|\brevenue[- ]?share\b|\bbuybacks?\b|\bplay[- ]?to[- ]?earn\b|\byield\b|\bstaking\b",
            r"\bNeo[- ]Veridia\b|\bVoice\s+of\s+the\s+Void\b",
        )
        for label, blob in (
            ("dist/book.html(raw)", self.en_html),
            ("dist/book.html(vis)", self.en_text),
            ("dist/es/book.html(raw)", self.es_html),
            ("dist/es/book.html(vis)", self.es_text),
            ("src/assets/js/book-quotes.js", self.js_src),
        ):
            for pat in forbidden_patterns:
                self.assertNotRegex(blob, re.compile(pat, re.IGNORECASE), f"{label} matched forbidden rule: {pat}")

        # Chapter-count drift & pricing drift guards
        chapter_drift_rx = re.compile(r"\b(?:[1-9]|1[0-4]|1[6-9]|[2-9]\d)\s+(?:chapters?|cap[ií]tulos?)\b", re.IGNORECASE)
        pricing_drift_rx = re.compile(r"\$(?!0\.99\b|3\.99\b)\d+\.\d{2}\b")
        for label, vis in (("EN", self.en_text), ("ES", self.es_text)):
            self.assertNotRegex(vis, chapter_drift_rx, f"{label} chapter count drift detected")
            self.assertNotRegex(vis, pricing_drift_rx, f"{label} pricing drift detected")

        # Spanish bilingual_parity glossary, forbidden ES rules, and neutral register checks
        self.assertEqual([], bp._check_forbidden_es_rules("es/book.html", self.es_text, self.glossary))
        _, _, gloss_hits = bp._check_glossary_compliance("es/book.html", "", self.es_text, self.glossary)
        self.assertEqual([], gloss_hits, f"Spanish glossary drift: {[h.to_dict() for h in gloss_hits]}")
        self.assertEqual(
            [],
            bp._check_register_consistency("es/book.html", self.es_text, self.glossary, target_register="neutral"),
        )
        self.assertEqual(0, cbs.main([self.en_path, "--strict"]))
        self.assertEqual(0, cbs.main([self.es_path, "--strict"]))

    def test_03_aria_semantics_and_responsive_css(self) -> None:
        for side, doc in (("EN", self.en_doc), ("ES", self.es_doc)):
            id_set = set(doc.ids)
            self.assertEqual(
                len(doc.ids),
                len(id_set),
                f"{side} duplicate IDs found: {[i for i in id_set if doc.ids.count(i) > 1]}",
            )
            self.assertEqual([], doc.positive_tabindex, f"{side} positive tabindex forbidden")
            for attr, ref_id in doc.aria_refs:
                self.assertIn(ref_id, id_set, f"{side} broken {attr}={ref_id!r}")

            # Heading outline: single h1 and no skipped levels
            self.assertEqual(1, doc.heading_levels.count(1), f"{side} must have exactly one <h1>")
            for prev, curr in zip(doc.heading_levels, doc.heading_levels[1:]):
                self.assertLessEqual(curr - prev, 1, f"{side} skipped heading level h{prev} -> h{curr}")

            # Roadmap uses ordered list with accessible label
            self.assertEqual(1, len(doc.roadmap_lists), f"{side} missing ordered roadmap list")
            self.assertTrue(doc.roadmap_lists[0].get("aria-label", "").strip(), f"{side} roadmap <ol> missing aria-label")

            # Quote preset selector uses role="group" + aria-labelledby
            self.assertEqual(1, len(doc.quote_groups), f"{side} expected 1 quote selector role='group'")
            self.assertEqual("canon-quotes-selector-label", doc.quote_groups[0].get("aria-labelledby"))

            # aria-pressed defaults: exactly 1 true (grief-receipt) and 4 false, with roving tabindex
            pressed = [b["data-quote-select"] for b in doc.quote_buttons if b.get("aria-pressed") == "true"]
            unpressed = [b["data-quote-select"] for b in doc.quote_buttons if b.get("aria-pressed") == "false"]
            self.assertEqual(["grief-receipt"], pressed, f"{side} default aria-pressed must be ['grief-receipt']")
            self.assertEqual(4, len(unpressed), f"{side} remaining 4 presets must have aria-pressed='false'")
            tab0 = [b["data-quote-select"] for b in doc.quote_buttons if b.get("tabindex") == "0"]
            tab_neg = [b["data-quote-select"] for b in doc.quote_buttons if b.get("tabindex") == "-1"]
            self.assertEqual(["grief-receipt"], tab0, f"{side} default roving tabindex='0' must be on grief-receipt")
            self.assertEqual(4, len(tab_neg), f"{side} remaining 4 presets must have tabindex='-1'")

            # Copy quote link & copy quote text buttons present
            self.assertEqual(1, len(doc.copy_link_buttons), f"{side} missing Copy quote link button")
            self.assertEqual(1, len(doc.copy_text_buttons), f"{side} missing Copy quote text button")

            # Polite aria-live status region mounted and not hidden
            self.assertEqual(1, len(doc.quote_status_regions), f"{side} missing quote live-status region")
            st = doc.quote_status_regions[0]
            self.assertEqual("status", st.get("role"))
            self.assertEqual("polite", st.get("aria-live"))
            self.assertEqual("true", st.get("aria-atomic"))
            self.assertEqual("false", st.get("_has_hidden"), f"{side} aria-live status region must not start hidden")

        # CSS checks: dark copper styling, focus-visible, 44px mobile touch targets, overflow wrap & reduced motion
        for marker in (
            "#canon-quotes,",
            ".canon-quote-pill:focus-visible",
            ".canon-quote-url-value",
            "overflow-wrap: anywhere",
            ".launch-roadmap-list",
            ".launch-status-badge.status-complete",
            ".launch-status-badge.status-live",
            ".launch-status-badge.status-in-progress",
            ".launch-status-badge.status-open",
            ".launch-status-badge.status-upcoming",
            ".canon-quote-pill,\n  .canon-quote-action-btn {\n    min-height: 44px;",
        ):
            self.assertIn(marker, self.css_text, f"site.css missing expected rule: {marker!r}")

    def test_04_book_quotes_js_static_xss_and_storage_hygiene(self) -> None:
        # Valid JS syntax
        res = subprocess.run(["node", "--check", self.js_src_path], capture_output=True, text=True, check=False)
        self.assertEqual(0, res.returncode, f"node --check failed on book-quotes.js:\n{res.stderr}")

        # Zero unsafe DOM sinks, dynamic execution, or cookie/storage APIs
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
            r"\bdocument\.cookie\b",
            r"\blocalStorage\b",
            r"\bsessionStorage\b",
            r"\bindexedDB\b",
        )
        for pat in unsafe_patterns:
            self.assertNotRegex(self.js_src, re.compile(pat), f"Unsafe sink matched in book-quotes.js: {pat}")

        # Required defensive primitives present
        for req in ("new Map()", "Object.create(null)", "DANGEROUS_KEYS", "QUOTE_ID_RE", "textContent", "aria-pressed"):
            self.assertIn(req, self.js_src, f"book-quotes.js missing defensive primitive: {req!r}")

    def test_05_book_quotes_js_runtime_xss_prototype_pollution_and_clipboard(self) -> None:
        script = f"""
        const assert = require("node:assert/strict");
        const quotes = require({self.js_src_path!r});

        // 1. Strict allowlist + prototype pollution + XSS rejection on pure functions
        const hostilePayloads = [
          "__proto__",
          "constructor",
          "prototype",
          "toString",
          "valueOf",
          "hasOwnProperty",
          "<script>alert(1)</script>",
          "<img src=x onerror=alert(1)>",
          '" onmouseover="alert(1)',
          "grief-receipt<svg/onload=alert(1)>",
          "grief-receipt' OR '1'='1",
          "javascript:alert(1)",
          "../../etc/passwd",
          "unknown-preset-id",
          "",
          "   ",
          "a".repeat(200),
          null,
          undefined,
          42,
          {{}},
          ["grief-receipt"],
        ];

        for (const bad of hostilePayloads) {{
          assert.equal(quotes.validateQuoteId(bad, "en"), null, `EN accepted hostile id: ${{String(bad)}}`);
          assert.equal(quotes.validateQuoteId(bad, "es"), null, `ES accepted hostile id: ${{String(bad)}}`);
          assert.equal(quotes.resolveQuoteId(bad, "en"), "grief-receipt");
          assert.equal(quotes.resolveQuoteId(bad, "es"), "grief-receipt");
          assert.equal(
            quotes.buildCanonicalShareUrl(bad, "en"),
            "https://goalworld.fun/book.html?quote=grief-receipt#canon-quotes"
          );
          assert.equal(
            quotes.buildCanonicalShareUrl(bad, "es"),
            "https://goalworld.fun/es/book.html?quote=grief-receipt#canon-quotes"
          );
        }}

        // Prototype untouched
        assert.equal(({{}}).polluted, undefined);
        assert.equal(Object.prototype.polluted, undefined);

        // Hostile query strings (including malformed percent-encoding & oversized strings)
        const hostileSearches = [
          "?quote=__proto__",
          "?quote=constructor",
          "?quote=prototype",
          "?quote=%3Cscript%3Ealert(1)%3C%2Fscript%3E",
          "?quote=<img src=x onerror=alert(1)>",
          "?quote=%E0%A4%A",
          "?foo=bar&quote=../../etc/passwd&x=1",
          "?quote=" + "x".repeat(1500),
        ];
        for (const s of hostileSearches) {{
          const parsedEn = quotes.parseQuoteParamFromSearch(s, "en");
          assert.equal(parsedEn.hasParam, true);
          assert.equal(parsedEn.valid, false);
          assert.equal(parsedEn.quoteId, "grief-receipt");
        }}

        // Valid deep-link parsing (case-normalized & trimmed)
        const validParsed = quotes.parseQuoteParamFromSearch("?ref=x-h01&quote=158TH-LEAF", "en");
        assert.deepEqual(validParsed, {{ hasParam: true, valid: true, quoteId: "158th-leaf" }});
        assert.equal(
          quotes.buildCanonicalShareUrl("158th-leaf", "en"),
          "https://goalworld.fun/book.html?quote=158th-leaf#canon-quotes"
        );
        assert.equal(
          quotes.buildCanonicalShareUrl("158th-leaf", "es"),
          "https://goalworld.fun/es/book.html?quote=158th-leaf#canon-quotes"
        );

        // 2. Minimal DOM harness to test mountWidget() end-to-end (EN & ES)
        function makeEl(attrs, text) {{
          const map = Object.assign({{}}, attrs || {{}});
          const listeners = {{}};
          const classes = new Set();
          const children = [];
          const el = {{
            textContent: text || "",
            focused: false,
            style: {{}},
            children,
            classList: {{
              add: (c) => classes.add(c),
              toggle: (c, on) => (on ? classes.add(c) : classes.delete(c)),
              contains: (c) => classes.has(c),
            }},
            getAttribute: (k) => (Object.prototype.hasOwnProperty.call(map, k) ? map[k] : null),
            setAttribute: (k, v) => {{ map[k] = String(v); }},
            removeAttribute: (k) => {{ delete map[k]; }},
            addEventListener: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
            dispatch: (ev, payload) => {{
              (listeners[ev] || []).forEach((fn) => fn(payload || {{ preventDefault() {{}} }}));
            }},
            focus: function () {{ this.focused = true; }},
            querySelector: (sel) => {{
              for (const child of children) {{
                if (child._match === sel) return child;
              }}
              return null;
            }},
          }};
          return el;
        }}

        function buildFixture(lang) {{
          const ids = ["grief-receipt", "copper-taste", "emma-lockhart", "158th-leaf", "neo-citania-rain"];
          const buttons = ids.map((id, i) =>
            makeEl({{ "data-quote-select": id, "aria-pressed": i === 0 ? "true" : "false", tabindex: i === 0 ? "0" : "-1" }}, id)
          );
          const textEl = makeEl({{ "data-quote-text": "" }}, "");
          const citeEl = makeEl({{ "data-quote-cite": "" }}, "");
          const contextEl = makeEl({{ "data-quote-context": "" }}, "");
          const urlPreviewEl = makeEl({{ "data-quote-url-preview": "" }}, "");
          const statusEl = makeEl({{ "data-quote-status": "", role: "status", "aria-live": "polite" }}, "");

          const copyLinkLbl = makeEl({{ "data-copy-link-label": "" }}, lang === "es" ? "Copiar enlace de cita" : "Copy quote link");
          copyLinkLbl._match = "[data-copy-link-label]";
          const copyLinkBtn = makeEl({{ "data-quote-copy-link": "" }}, "");
          copyLinkBtn.children.push(copyLinkLbl);

          const copyTextLbl = makeEl({{ "data-copy-text-label": "" }}, lang === "es" ? "Copiar texto de cita" : "Copy quote text");
          copyTextLbl._match = "[data-copy-text-label]";
          const copyTextBtn = makeEl({{ "data-quote-copy-text": "" }}, "");
          copyTextBtn.children.push(copyTextLbl);

          const root = makeEl({{ "data-canon-quotes": "v7.1", "data-quotes-lang": lang }}, "");
          root.querySelectorAll = (sel) => (sel === "[data-quote-select]" ? buttons : []);
          root.querySelector = (sel) => {{
            const lookup = {{
              "[data-quote-text]": textEl,
              "[data-quote-cite]": citeEl,
              "[data-quote-context]": contextEl,
              "[data-quote-url-preview]": urlPreviewEl,
              "[data-quote-copy-link]": copyLinkBtn,
              "[data-quote-copy-text]": copyTextBtn,
              "[data-quote-status]": statusEl,
            }};
            return lookup[sel] || null;
          }};
          return {{ root, buttons, textEl, citeEl, contextEl, urlPreviewEl, copyLinkBtn, copyLinkLbl, copyTextBtn, copyTextLbl, statusEl }};
        }}

        async function runAsyncTests() {{
          // A. EN valid deep-link hydration + keyboard navigation + history sync + clipboard copy
          const en = buildFixture("en");
          const copied = [];
          const replacedUrls = [];
          const enCtrl = quotes.mountWidget(en.root, {{
            syncAnnouncements: true,
            location: {{ protocol: "https:", pathname: "/book.html", search: "?ref=x-h01&quote=emma-lockhart" }},
            history: {{ replaceState: (_s, _t, u) => replacedUrls.push(u) }},
            clipboard: {{ writeText: (t) => {{ copied.push(t); return Promise.resolve(); }} }},
          }});

          assert.equal(enCtrl.getActiveQuoteId(), "emma-lockhart");
          assert.ok(en.textEl.textContent.includes("Who keeps her if I don"));
          assert.equal(en.urlPreviewEl.textContent, "https://goalworld.fun/book.html?quote=emma-lockhart#canon-quotes");
          assert.equal(en.buttons[2].getAttribute("aria-pressed"), "true");
          assert.equal(en.buttons[0].getAttribute("aria-pressed"), "false");
          assert.equal(en.buttons[2].getAttribute("tabindex"), "0");
          assert.equal(en.buttons[0].getAttribute("tabindex"), "-1");
          assert.ok(en.statusEl.textContent.includes("Emma Lockhart"));

          // Keyboard ArrowRight from index 2 -> focuses index 3 (158th-leaf); Enter activates it
          let prevented = false;
          en.buttons[2].dispatch("keydown", {{ key: "ArrowRight", preventDefault() {{ prevented = true; }} }});
          assert.equal(prevented, true);
          assert.equal(en.buttons[3].focused, true);
          assert.equal(en.buttons[3].getAttribute("tabindex"), "0");
          en.buttons[3].dispatch("keydown", {{ key: "Enter", preventDefault() {{}} }});
          assert.equal(enCtrl.getActiveQuoteId(), "158th-leaf");
          assert.equal(en.buttons[3].getAttribute("aria-pressed"), "true");
          assert.equal(replacedUrls[replacedUrls.length - 1], "/book.html?ref=x-h01&quote=158th-leaf#canon-quotes");

          // Alt+ArrowLeft is ignored (modifier guard)
          en.buttons[2].focused = false;
          en.buttons[3].dispatch("keydown", {{ key: "ArrowLeft", altKey: true, preventDefault() {{ throw new Error("should not preventDefault with altKey"); }} }});
          assert.equal(en.buttons[2].focused, false);

          // Copy quote link copies clean canonical URL and announces via aria-live
          en.copyLinkBtn.dispatch("click");
          await new Promise((r) => setImmediate(r));
          assert.equal(copied[0], "https://goalworld.fun/book.html?quote=158th-leaf#canon-quotes");
          assert.equal(en.copyLinkLbl.textContent, "Link copied");
          assert.ok(en.statusEl.textContent.includes("Copied canonical share link"));

          // Copy quote text copies formatted quote + attribution + canonical share URL
          en.copyTextBtn.dispatch("click");
          await new Promise((r) => setImmediate(r));
          assert.ok(copied[1].includes("rogue leaf"));
          assert.ok(copied[1].includes("Nico Pez, Fractured Code"));
          assert.ok(copied[1].includes("https://goalworld.fun/book.html?quote=158th-leaf#canon-quotes"));
          assert.equal(en.copyTextLbl.textContent, "Quote copied");

          // B. ES hostile deep-link hydration -> safe default fallback with zero reflected input
          const es = buildFixture("es");
          const esCopied = [];
          const esCtrl = quotes.mountWidget(es.root, {{
            syncAnnouncements: true,
            location: {{ protocol: "https:", pathname: "/es/book.html", search: "?quote=<script>alert(1)</script>&evil=__proto__" }},
            history: {{ replaceState: () => {{}} }},
            clipboard: {{ writeText: (t) => {{ esCopied.push(t); return Promise.resolve(); }} }},
          }});
          assert.equal(esCtrl.getActiveQuoteId(), "grief-receipt");
          assert.ok(es.textEl.textContent.includes("El duelo era el recibo del amor"));
          assert.equal(es.urlPreviewEl.textContent, "https://goalworld.fun/es/book.html?quote=grief-receipt#canon-quotes");
          assert.equal(es.buttons[0].getAttribute("aria-pressed"), "true");
          assert.ok(!es.textEl.textContent.includes("<script>"));
          assert.ok(!es.urlPreviewEl.textContent.includes("<script>"));
          assert.ok(!es.statusEl.textContent.includes("<script>"));

          // ES click on copper-taste + Copy link
          es.buttons[1].dispatch("click");
          assert.equal(esCtrl.getActiveQuoteId(), "copper-taste");
          assert.ok(es.textEl.textContent.includes("El sabor a cobre"));
          es.copyLinkBtn.dispatch("click");
          await new Promise((r) => setImmediate(r));
          assert.equal(esCopied[0], "https://goalworld.fun/es/book.html?quote=copper-taste#canon-quotes");
          assert.equal(es.copyLinkLbl.textContent, "Enlace copiado");
          assert.ok(es.statusEl.textContent.includes("Enlace canónico de cita copiado"));

          // C. Clipboard rejection fallback cleanly announces manual copy guidance (zero unhandled rejection)
          const failFx = buildFixture("en");
          quotes.mountWidget(failFx.root, {{
            syncAnnouncements: true,
            location: {{ protocol: "https:", pathname: "/book.html", search: "" }},
            clipboard: {{ writeText: () => Promise.reject(new Error("denied")) }},
          }});
          failFx.copyLinkBtn.dispatch("click");
          await new Promise((r) => setImmediate(r));
          assert.ok(failFx.statusEl.textContent.includes("Could not access clipboard"));

          console.log("BOOK_QUOTES_RUNTIME_OK");
        }}

        runAsyncTests().catch((err) => {{
          console.error(err);
          process.exit(1);
        }});
        """
        proc = subprocess.run(["node", "-e", script], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(0, proc.returncode, f"JS runtime test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("BOOK_QUOTES_RUNTIME_OK", proc.stdout)

    def test_06_hardened_hash_deeplinks_pathname_safety_and_aria_contracts(self) -> None:
        # 1. Static ARIA 1.2 hardening checks on built dist/book.html & dist/es/book.html
        for side, raw_html, expected_link_aria, expected_text_aria, status_prefix in (
            (
                "EN",
                self.en_html,
                'aria-label="Copy quote link: Grief &amp; Love"',
                'aria-label="Copy quote text: Grief &amp; Love"',
                '<span class="vh">Status: </span>',
            ),
            (
                "ES",
                self.es_html,
                'aria-label="Copiar enlace de cita: Duelo y amor"',
                'aria-label="Copiar texto de cita: Duelo y amor"',
                '<span class="vh">Estado: </span>',
            ),
        ):
            self.assertIn(
                '<article class="canon-quote-stage" id="canon-quotes-stage" aria-labelledby="canon-quotes-cite">',
                raw_html,
                f"{side}: quote stage article must reference distinct cite id (not duplicate section heading)",
            )
            self.assertIn('id="canon-quotes-cite"', raw_html, f"{side}: missing canon-quotes-cite id")
            self.assertIn(
                'data-quote-url-preview tabindex="0" aria-describedby="canon-quotes-url-label"',
                raw_html,
                f"{side}: URL preview <code> must be keyboard-focusable with aria-describedby (not prohibited aria-labelledby)",
            )
            self.assertNotIn(
                'data-quote-url-preview aria-labelledby=',
                raw_html,
                f"{side}: prohibited aria-labelledby on <code> must not be present",
            )
            self.assertIn(expected_link_aria, raw_html, f"{side}: missing contextual copy-link aria-label")
            self.assertIn(expected_text_aria, raw_html, f"{side}: missing contextual copy-text aria-label")
            self.assertIn(
                'data-milestone-id="bilingual-proofing-typography" data-milestone-status="in-progress" aria-current="step"',
                raw_html,
                f"{side}: active in-progress roadmap milestone must carry aria-current='step'",
            )
            self.assertEqual(
                5,
                raw_html.count(status_prefix),
                f"{side}: all 5 roadmap milestone status badges must include visually-hidden status prefix",
            )

        self.assertIn(".canon-quote-url-value:focus-visible", self.css_text)

        # 2. Live Node.js regression tests for hash deep-links, open-redirect pathname guards,
        #    null-prototype/Symbol/oversized inputs, and ARIA copy-button state reset on switch
        script = f"""
        const assert = require("node:assert/strict");
        const quotes = require({self.js_src_path!r});

        // A. Hash deep-link parsing (#quote-<id> and #quote=<id>) & fail-closed precedence
        assert.deepEqual(
          quotes.parseQuoteParamFromHash("#quote-copper-taste", "en"),
          {{ hasParam: true, valid: true, quoteId: "copper-taste" }}
        );
        assert.deepEqual(
          quotes.parseQuoteParamFromHash("#QUOTE=158TH-LEAF", "es"),
          {{ hasParam: true, valid: true, quoteId: "158th-leaf" }}
        );
        // Non-quote page anchors are ignored cleanly
        for (const anchor of ["", "#", "#canon-quotes", "#waitlist", "#sample"]) {{
          const res = quotes.parseQuoteParamFromHash(anchor, "en");
          assert.equal(res.hasParam, false);
          assert.equal(res.valid, false);
          assert.equal(res.quoteId, "grief-receipt");
        }}
        // Hostile hash payloads fail closed with zero reflection
        for (const badHash of [
          "#quote-__proto__",
          "#quote-constructor",
          "#quote-prototype",
          "#quote-<script>alert(1)</script>",
          "#quote-%E0%A4%A",
          "#quote-" + "a".repeat(2000),
        ]) {{
          const res = quotes.parseQuoteParamFromHash(badHash, "en");
          assert.equal(res.hasParam, true);
          assert.equal(res.valid, false);
          assert.equal(res.quoteId, "grief-receipt");
        }}
        // Query string takes precedence; hostile ?quote= MUST fail closed (never fall through to #quote-)
        assert.deepEqual(
          quotes.parseQuoteFromLocation("?quote=<script>alert(1)</script>", "#quote-copper-taste", "en"),
          {{ hasParam: true, valid: false, quoteId: "grief-receipt" }}
        );
        assert.deepEqual(
          quotes.parseQuoteFromLocation("", "#quote-emma-lockhart", "en"),
          {{ hasParam: true, valid: true, quoteId: "emma-lockhart" }}
        );
        // Trailing #fragment inside searchStr is stripped cleanly
        assert.deepEqual(
          quotes.parseQuoteParamFromSearch("?quote=copper-taste#canon-quotes", "en"),
          {{ hasParam: true, valid: true, quoteId: "copper-taste" }}
        );

        // B. Open-redirect / protocol-relative / traversal pathname sanitization
        for (const badPath of [
          "//evil.com/book.html",
          "https://evil.com/book.html",
          "javascript:alert(1)",
          "/book.html/../admin",
          "/book.html?evil=1",
          "/book.html#evil",
          "/book\\\\evil",
          "",
          "/" + "a".repeat(200),
          null,
        ]) {{
          assert.equal(quotes.sanitizePathname(badPath, "en"), "/book.html", `EN failed to sanitize: ${{String(badPath)}}`);
          assert.equal(quotes.sanitizePathname(badPath, "es"), "/es/book.html", `ES failed to sanitize: ${{String(badPath)}}`);
        }}
        assert.equal(quotes.sanitizePathname("/es/book/", "es"), "/es/book/");
        assert.equal(quotes.sanitizePathname("/book.html", "en"), "/book.html");

        // C. Null-prototype objects, Symbols, huge strings & untrusted Set fallback resilience
        const nullProto = Object.create(null);
        assert.equal(quotes.validateQuoteId(nullProto, "en"), null);
        assert.equal(quotes.validateQuoteId(Symbol("x"), "en"), null);
        assert.equal(quotes.validateQuoteId(" ".repeat(50000) + "grief-receipt", "en"), null);
        assert.equal(quotes.resolveQuoteId("unknown", "en", new Set(["__proto__", "copper-taste"])), "copper-taste");

        // D. Frozen null-prototype lookup invariants + ARIA label / stale copied state reset + hostile pathname/ref in replaceState
        function makeEl(attrs, text) {{
          const map = Object.assign({{}}, attrs || {{}});
          const listeners = {{}};
          const classes = new Set();
          const children = [];
          return {{
            textContent: text || "",
            focused: false,
            style: {{}},
            children,
            classList: {{
              add: (c) => classes.add(c),
              toggle: (c, on) => (on ? classes.add(c) : classes.delete(c)),
              contains: (c) => classes.has(c),
            }},
            getAttribute: (k) => (Object.prototype.hasOwnProperty.call(map, k) ? map[k] : null),
            setAttribute: (k, v) => {{ map[k] = String(v); }},
            removeAttribute: (k) => {{ delete map[k]; }},
            addEventListener: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
            dispatch: (ev, payload) => {{ (listeners[ev] || []).forEach((fn) => fn(payload || {{ preventDefault() {{}} }})); }},
            focus: function () {{ this.focused = true; }},
            querySelector: (sel) => children.find((c) => c._match === sel) || null,
          }};
        }}

        const ids = ["grief-receipt", "copper-taste", "emma-lockhart", "158th-leaf", "neo-citania-rain"];
        const buttons = ids.map((id, i) => makeEl({{ "data-quote-select": id, "aria-pressed": i === 0 ? "true" : "false", tabindex: i === 0 ? "0" : "-1" }}, id));
        const textEl = makeEl({{ "data-quote-text": "" }}, "");
        const citeEl = makeEl({{ "data-quote-cite": "" }}, "");
        const contextEl = makeEl({{ "data-quote-context": "" }}, "");
        const urlPreviewEl = makeEl({{ "data-quote-url-preview": "" }}, "");
        const statusEl = makeEl({{ "data-quote-status": "" }}, "");
        const copyLinkLbl = makeEl({{ "data-copy-link-label": "" }}, "Copy quote link");
        copyLinkLbl._match = "[data-copy-link-label]";
        const copyLinkBtn = makeEl({{ "data-quote-copy-link": "" }}, "");
        copyLinkBtn.children.push(copyLinkLbl);
        const copyTextLbl = makeEl({{ "data-copy-text-label": "" }}, "Copy quote text");
        copyTextLbl._match = "[data-copy-text-label]";
        const copyTextBtn = makeEl({{ "data-quote-copy-text": "" }}, "");
        copyTextBtn.children.push(copyTextLbl);
        const root = makeEl({{ "data-canon-quotes": "v7.1", "data-quotes-lang": "en" }}, "");
        root.querySelectorAll = (sel) => (sel === "[data-quote-select]" ? buttons : []);
        root.querySelector = (sel) => ({{
          "[data-quote-text]": textEl,
          "[data-quote-cite]": citeEl,
          "[data-quote-context]": contextEl,
          "[data-quote-url-preview]": urlPreviewEl,
          "[data-quote-copy-link]": copyLinkBtn,
          "[data-quote-copy-text]": copyTextBtn,
          "[data-quote-status]": statusEl,
        }})[sel] || null;

        async function run() {{
          const replacedUrls = [];
          const ctrl = quotes.mountWidget(root, {{
            syncAnnouncements: true,
            location: {{ protocol: "https:", pathname: "//evil.example/hijack", search: "?ref=constructor", hash: "#quote-emma-lockhart" }},
            history: {{ replaceState: (_s, _t, u) => replacedUrls.push(u) }},
            clipboard: {{ writeText: () => Promise.resolve() }},
          }});

          assert.equal(ctrl.getActiveQuoteId(), "emma-lockhart");
          assert.equal(copyLinkBtn.getAttribute("aria-label"), "Copy quote link: Emma Lockhart");
          assert.equal(copyTextBtn.getAttribute("aria-label"), "Copy quote text: Emma Lockhart");

          // Click copy link -> button enters copied state
          copyLinkBtn.dispatch("click");
          await new Promise((r) => setImmediate(r));
          assert.equal(copyLinkBtn.getAttribute("data-copied"), "true");
          assert.equal(copyLinkLbl.textContent, "Link copied");
          assert.equal(copyLinkBtn.getAttribute("aria-label"), "Link copied: Emma Lockhart");

          // Switching quote immediately clears stale copied feedback & sanitizes hostile pathname/ref in history
          buttons[1].dispatch("click");
          assert.equal(ctrl.getActiveQuoteId(), "copper-taste");
          assert.equal(copyLinkBtn.getAttribute("data-copied"), null);
          assert.equal(copyLinkLbl.textContent, "Copy quote link");
          assert.equal(copyLinkBtn.getAttribute("aria-label"), "Copy quote link: Taste of Copper");
          assert.equal(copyTextBtn.getAttribute("aria-label"), "Copy quote text: Taste of Copper");
          assert.equal(replacedUrls[replacedUrls.length - 1], "/book.html?quote=copper-taste#canon-quotes");

          assert.equal(Object.prototype.polluted, undefined);
          console.log("HARDENING_REGRESSION_OK");
        }}

        run().catch((err) => {{
          console.error(err);
          process.exit(1);
        }});
        """
        proc = subprocess.run(["node", "-e", script], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(0, proc.returncode, f"Hardening JS test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("HARDENING_REGRESSION_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
