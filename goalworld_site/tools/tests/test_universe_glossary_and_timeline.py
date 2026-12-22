"""Comprehensive unit, Canon v7.1, accessibility, security & print tests for the
Bilingual EN/ES Canon v7.1 Glossary & Universe Timeline on /universe and /es/universe.

Verifies:
  1. Canonical data source (src/data/universe-glossary.json & dist/data/universe-glossary.json):
     - Schema validity, deterministic slug IDs, strict EN/ES key & order parity across
       categories, glossary entries (10-12), and chronological timeline milestones (6-8).
     - Zero volatile keys, zero prototype-pollution keys, zero hidden control/ZWSP/bidi/homoglyphs.
  2. Canon v7.1 & Literary Brand-Wall guardrails:
     - 15 chapters + epilogue / 15 capítulos + epílogo, Kora Vega as Mileo Chen's partner / pareja
       (NEVER sister / hermana / sibling / Kora Chen), 2027 only (zero exact launch dates),
       $0.99 / $3.99 USD only, zero store names, zero crypto/Solana/devnet/token/NFT/wallet/investment,
       "Made with AI" visual craft disclosure & zero synthetic narration (human Nico voice / captions).
     - Spanish glossary & timeline pass bilingual_parity.py forbidden rules, glossary lock & neutral register.
  3. Built dist/universe.html & dist/es/universe.html (+ extensionless mirrors):
     - Semantic <dl class="glossary-list"> (<dt>/<dd> grouped with data-glossary-category & id="glossary-<id>").
     - Semantic <ol class="universe-timeline"> (<li> with <time>, heading, detail).
     - Accessible category filter bar (<button type="button" data-glossary-filter aria-pressed>),
       aria-live="polite" result counter, no-JS full visibility, WCAG 3.1.2 lang="en" on ES Made with AI,
       unique IDs, valid ARIA references, sequential heading outline, zero inline handlers.
  4. build.mjs fail-closed validation, XSS neutralization & cross-timezone determinism.
  5. Client-side universe-glossary.js XSS hygiene, prototype-pollution safety, keyboard roving tabindex,
     and live-region filtering behavior (EN & ES) executed in Node.js.
  6. Dark-theme site.css & @media print rules in print-dossier.css (hides filter controls, forces
     [hidden] glossary items visible in print, break-inside: avoid on glossary & timeline items).

Run:
  python3 -m unittest discover -s goalworld_site/tools/tests -p 'test_universe_glossary_and_timeline.py' -v
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import unittest
import unicodedata
from html.parser import HTMLParser
from typing import Any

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

SLUG_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")
FORBIDDEN_PROTO_KEYS = frozenset({"__proto__", "constructor", "prototype"})
VOLATILE_KEYS = frozenset({"generatedAt", "timestamp", "buildDate", "updated", "updatedAt"})
ALLOWED_ERAS = frozenset({"pre-severing", "optimization", "fractured-code", "earths-new-song"})
CONTROL_CHAR_RE = re.compile(r"[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F-\u009F]")
INVISIBLE_OR_BIDI_RE = re.compile(r"[\u00AD\u180E\u200B-\u200F\u2028\u2029\u202A-\u202E\u2060-\u206F\uFEFF]")
NON_LATIN_HOMOGLYPH_RE = re.compile(r"[\u0370-\u03FF\u0400-\u04FF\uFF01-\uFF5E]")

FORBIDDEN_POLICY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("store-names", re.compile(r"\b(?:Amazon|Kindle|KDP|Kobo|Apple\s+Books|iBooks|Google\s+Play(?:\s+Books)?|Barnes\s*(?:&|and)\s*Noble|B\s*&\s*N|Audible|IngramSpark|Draft2Digital|Gumroad|Smashwords|Bookshop(?:\.org)?|Nook|Waterstones|Casa\s+del\s+Libro|Buscalibre|Mercado\s+Libre)\b", re.IGNORECASE)),
    ("preorder-claims", re.compile(r"\b(?:pre[-\s]?orders?|pre[-\s]?ventas?|prerreservas?|available\s+(?:now|today)|out\s+now|ya\s+disponible)\b", re.IGNORECASE)),
    ("exact-2027-date", re.compile(r"\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?|spring|summer|fall|autumn|winter)\.?\s+(?:\d{1,2}(?:st|nd|rd|th)?,?\s+)?(?:of\s+)?2027\b|\b(?:\d{1,2}\s+de\s+)?(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|sep?tiembre|octubre|noviembre|diciembre|primavera|verano|oto[ñn]o|invierno)(?:\s+de(?:l)?)?\s+2027\b|\b2027[-/](?:0?[1-9]|1[0-2])\b|\b(?:Q|T)[1-4]\s*(?:of\s+|de\s+)?2027\b", re.IGNORECASE)),
    ("stale-release-year", re.compile(r"\b(?:releas(?:e|es|ing)|launch(?:es|ing)?|lanzamiento|estreno)[^.!?\n]{0,40}\b202[56]\b", re.IGNORECASE)),
    ("kora-sister", re.compile(r"\b(?:sisters?|siblings?|hermanas?|hermanos?|hermanitas?)\b|\bKora\s+Chen\b", re.IGNORECASE)),
    ("legacy-canon", re.compile(r"\bNeo[-\s]?Veridia\b|Voice\s+of\s+the\s+Void|Voz\s+del\s+Vac[ií]o|\bEli\s+Roth\b", re.IGNORECASE)),
    ("wrong-chapters", re.compile(r"\b(?:[2-9]|1[0-4]|1[6-9]|[2-9]\d)\s+(?:chapters?|cap[ií]tulos?)\b", re.IGNORECASE)),
    ("wrong-pricing", re.compile(r"[€£]\s?\d+(?:[.,]\d{1,2})?|\$\s?(?!0\.99\b|3\.99\b)\d+(?:[.,]\d{1,3})?")),
    ("ai-voice", re.compile(r"\bAI\s+voices?\b|\bAI\s+voiceover\b|\bsynthetic\s+voice(?:over)?\b|\bElevenLabs\b|\bvoces?\s+(?:de\s+|con\s+)?IA\b|\bTTS\b|text[-\s]to[-\s]speech|texto\s+a\s+voz", re.IGNORECASE)),
    ("crypto-brand-wall", re.compile(r"\b(?:GoalChain|Solana|crypto(?:currenc(?:y|ies)|s)?|cripto(?:monedas?|activos?|s)?|tokens?|wallets?|blockchain|web\s*3|on[-\s]?chain|smart\s+contracts?|NFTs?|Matchday|Devnet|mainnet|memecoins?)\b|play\.goalworld\.fun", re.IGNORECASE)),
    ("financial-investment", re.compile(r"\b(?:invest(?:ment|ors?|ing)?|inversi[oó]n(?:es)?|inversionistas?|financial\s+returns?|revenue[-\s]?share|profit\s+share|dividend|yield|staking|buybacks?|play[-\s]?to[-\s]?earn|ROI|airdrops?|DeFi|tokenomics)\b", re.IGNORECASE)),
    ("book1-spoilers", re.compile(r"Reconfigured\s+Renaissance\s+Protocol|\bFirst\s+Invitation\b|\bPrimera\s+Invitaci[oó]n\b", re.IGNORECASE)),
)


def _walk_strings(obj: Any) -> list[str]:
    out: list[str] = []
    if isinstance(obj, str):
        out.append(obj)
    elif isinstance(obj, list):
        for item in obj:
            out.extend(_walk_strings(item))
    elif isinstance(obj, dict):
        for val in obj.values():
            out.extend(_walk_strings(val))
    return out


class GlossaryTimelineInspector(HTMLParser):
    """Parses #canon-glossary-timeline semantic HTML, ARIA attributes, headings & lang parts."""

    VOID_TAGS = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.html_lang: str | None = None
        self.script_srcs: list[str] = []
        self.print_stylesheets: list[str] = []
        self.ids: list[str] = []
        self.aria_refs: list[tuple[str, str]] = []
        self.positive_tabindex: list[str] = []
        self.heading_levels: list[int] = []

        self.sections: list[dict[str, str]] = []
        self.filter_buttons: list[dict[str, str]] = []
        self.live_counters: list[dict[str, str]] = []
        self.glossary_lists: list[dict[str, str]] = []
        self.glossary_entries: list[dict[str, Any]] = []
        self.timeline_lists: list[dict[str, str]] = []
        self.timeline_items: list[dict[str, Any]] = []
        self.inline_handlers: list[str] = []
        self.inline_scripts: list[dict[str, str]] = []
        self.made_with_ai_langs: list[tuple[str, str]] = []

        self._in_section = False
        self._section_depth = 0
        self._lang_stack: list[tuple[str, str]] = []
        self._cur_entry: dict[str, Any] | None = None
        self._entry_depth = 0
        self._cur_dt = False
        self._dt_buf: list[str] = []
        self._cur_dd = False
        self._dd_buf: list[str] = []
        self._cur_milestone: dict[str, Any] | None = None
        self._milestone_depth = 0
        self._cur_time = False
        self._time_buf: list[str] = []
        self._cur_h4 = False
        self._h4_buf: list[str] = []
        self._cur_p = False
        self._p_buf: list[str] = []
        self._in_live = False
        self._live_buf: list[str] = []
        self.live_texts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        raw_keys = {k.lower() for k, _ in attrs}
        a = {k.lower(): ("" if v is None else v) for k, v in attrs}
        is_void = tag in self.VOID_TAGS

        inherited = self._lang_stack[-1][1] if self._lang_stack else ""
        eff_lang = a.get("lang", "").strip().lower() or inherited
        if not is_void:
            self._lang_stack.append((tag, eff_lang))

        if tag == "html":
            self.html_lang = a.get("lang", "").strip() or None
        elif tag == "script" and a.get("src"):
            self.script_srcs.append(a["src"])
        elif tag == "link" and "stylesheet" in a.get("rel", "").lower().split() and a.get("media") == "print":
            self.print_stylesheets.append(a.get("href", ""))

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

        if tag == "section" and a.get("id") == "canon-glossary-timeline":
            self.sections.append(a)
            self._in_section = True
            self._section_depth = 1
        elif self._in_section and not is_void:
            self._section_depth += 1

        if not self._in_section:
            return

        for k in raw_keys:
            if k.startswith("on"):
                self.inline_handlers.append(f"{tag}[{k}]")
        if tag == "script":
            self.inline_scripts.append(a)

        if tag == "button" and "data-glossary-filter" in raw_keys:
            self.filter_buttons.append(a)
        if "data-glossary-count" in raw_keys:
            self.live_counters.append(a)
            self._in_live = True
            self._live_buf = []
        if tag == "dl" and "glossary-list" in a.get("class", "").split():
            self.glossary_lists.append(a)
        if tag == "div" and "data-glossary-category" in raw_keys:
            self._cur_entry = {
                "id": a.get("id", ""),
                "glossary_id": a.get("data-glossary-id", ""),
                "category": a.get("data-glossary-category", ""),
                "hidden": "hidden" in raw_keys,
                "dt_count": 0,
                "dd_count": 0,
                "term": "",
                "dds": [],
            }
            self._entry_depth = 1
        elif self._cur_entry is not None and not is_void:
            self._entry_depth += 1
            if tag == "dt":
                self._cur_entry["dt_count"] += 1
                self._cur_dt = True
                self._dt_buf = []
            elif tag == "dd":
                self._cur_entry["dd_count"] += 1
                self._cur_dd = True
                self._dd_buf = []

        if tag == "ol" and "universe-timeline" in a.get("class", "").split():
            self.timeline_lists.append(a)
        if tag == "li" and "data-timeline-id" in raw_keys:
            self._cur_milestone = {
                "id": a.get("id", ""),
                "timeline_id": a.get("data-timeline-id", ""),
                "era": a.get("data-timeline-era", ""),
                "hidden": "hidden" in raw_keys,
                "has_time": False,
                "period": "",
                "title": "",
                "detail": "",
            }
            self._milestone_depth = 1
        elif self._cur_milestone is not None and not is_void:
            self._milestone_depth += 1
            if tag == "time":
                self._cur_milestone["has_time"] = True
                self._cur_time = True
                self._time_buf = []
            elif tag == "h4":
                self._cur_h4 = True
                self._h4_buf = []
            elif tag == "p":
                self._cur_p = True
                self._p_buf = []

    def handle_endtag(self, tag: str) -> None:
        is_void = tag in self.VOID_TAGS
        if not is_void:
            for i in range(len(self._lang_stack) - 1, -1, -1):
                if self._lang_stack[i][0] == tag:
                    del self._lang_stack[i:]
                    break

        if not self._in_section:
            return

        if self._in_live and tag in ("p", "span", "div"):
            self._in_live = False
            self.live_texts.append(re.sub(r"\s+", " ", "".join(self._live_buf)).strip())

        if self._cur_entry is not None and not is_void:
            if tag == "dt" and self._cur_dt:
                self._cur_dt = False
                self._cur_entry["term"] = re.sub(r"\s+", " ", "".join(self._dt_buf)).strip()
            elif tag == "dd" and self._cur_dd:
                self._cur_dd = False
                self._cur_entry["dds"].append(re.sub(r"\s+", " ", "".join(self._dd_buf)).strip())
            self._entry_depth -= 1
            if self._entry_depth <= 0:
                self.glossary_entries.append(self._cur_entry)
                self._cur_entry = None

        if self._cur_milestone is not None and not is_void:
            if tag == "time" and self._cur_time:
                self._cur_time = False
                self._cur_milestone["period"] = re.sub(r"\s+", " ", "".join(self._time_buf)).strip()
            elif tag == "h4" and self._cur_h4:
                self._cur_h4 = False
                self._cur_milestone["title"] = re.sub(r"\s+", " ", "".join(self._h4_buf)).strip()
            elif tag == "p" and self._cur_p:
                self._cur_p = False
                self._cur_milestone["detail"] = re.sub(r"\s+", " ", "".join(self._p_buf)).strip()
            self._milestone_depth -= 1
            if self._milestone_depth <= 0:
                self.timeline_items.append(self._cur_milestone)
                self._cur_milestone = None

        if not is_void:
            self._section_depth -= 1
            if self._section_depth <= 0:
                self._in_section = False

    def handle_data(self, data: str) -> None:
        if self._in_section and "made with ai" in data.lower() and self._lang_stack:
            self.made_with_ai_langs.append((self._lang_stack[-1][0], self._lang_stack[-1][1]))
        if self._in_live:
            self._live_buf.append(data)
        if self._cur_dt:
            self._dt_buf.append(data)
        if self._cur_dd:
            self._dd_buf.append(data)
        if self._cur_time:
            self._time_buf.append(data)
        if self._cur_h4:
            self._h4_buf.append(data)
        if self._cur_p:
            self._p_buf.append(data)


def parse_glossary_page(raw_html: str) -> GlossaryTimelineInspector:
    ins = GlossaryTimelineInspector()
    ins.feed(raw_html)
    ins.close()
    return ins


class TestUniverseGlossaryAndTimeline(unittest.TestCase):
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

        cls.src_json_path = os.path.join(SRC_DIR, "data", "universe-glossary.json")
        cls.dist_json_path = os.path.join(DIST_DIR, "data", "universe-glossary.json")
        cls.src_js_path = os.path.join(SRC_DIR, "assets", "js", "universe-glossary.js")
        cls.dist_js_path = os.path.join(DIST_DIR, "assets", "js", "universe-glossary.js")
        cls.en_path = os.path.join(DIST_DIR, "universe.html")
        cls.en_mirror_path = os.path.join(DIST_DIR, "universe", "index.html")
        cls.es_path = os.path.join(DIST_DIR, "es", "universe.html")
        cls.es_mirror_path = os.path.join(DIST_DIR, "es", "universe", "index.html")

        with open(cls.src_json_path, "rb") as fh:
            cls.src_json_bytes = fh.read()
        with open(cls.dist_json_path, "rb") as fh:
            cls.dist_json_bytes = fh.read()
        cls.data = json.loads(cls.src_json_bytes.decode("utf-8"))

        with open(cls.src_js_path, encoding="utf-8") as fh:
            cls.js_src = fh.read()
        with open(cls.dist_js_path, encoding="utf-8") as fh:
            cls.js_dist = fh.read()

        with open(cls.en_path, "rb") as fh:
            cls.en_bytes = fh.read()
        with open(cls.en_mirror_path, "rb") as fh:
            cls.en_mirror_bytes = fh.read()
        with open(cls.es_path, "rb") as fh:
            cls.es_bytes = fh.read()
        with open(cls.es_mirror_path, "rb") as fh:
            cls.es_mirror_bytes = fh.read()

        cls.en_html = cls.en_bytes.decode("utf-8")
        cls.es_html = cls.es_bytes.decode("utf-8")
        cls.en_doc = parse_glossary_page(cls.en_html)
        cls.es_doc = parse_glossary_page(cls.es_html)
        cls.glossary_canon = bp.load_glossary(GLOSSARY_PATH)

    def test_01_json_schema_deterministic_ids_and_en_es_parity(self) -> None:
        self.assertTrue(os.path.isfile(self.src_json_path))
        self.assertTrue(os.path.isfile(self.dist_json_path))
        self.assertEqual(self.src_json_bytes, self.dist_json_bytes, "dist/data/universe-glossary.json drifted from src")

        raw_text = self.src_json_bytes.decode("utf-8")
        self.assertIsNone(CONTROL_CHAR_RE.search(raw_text))
        self.assertIsNone(INVISIBLE_OR_BIDI_RE.search(raw_text))
        self.assertIsNone(NON_LATIN_HOMOGLYPH_RE.search(raw_text))

        # Exact root keys, schema & canon versions, zero volatile/proto keys
        self.assertEqual(
            {"schemaVersion", "canonVersion", "section", "categories", "glossary", "timeline"},
            set(self.data.keys()),
        )
        self.assertEqual("1.0.0", self.data["schemaVersion"])
        self.assertEqual("7.1", self.data["canonVersion"])

        def check_keys(node: Any) -> None:
            if isinstance(node, dict):
                for k, v in node.items():
                    self.assertNotIn(k, FORBIDDEN_PROTO_KEYS)
                    self.assertNotIn(k, VOLATILE_KEYS)
                    check_keys(v)
            elif isinstance(node, list):
                for el in node:
                    check_keys(el)

        check_keys(self.data)

        # Section EN/ES strict key parity & non-identical translations
        self.assertEqual({"en", "es"}, set(self.data["section"].keys()))
        self.assertEqual(set(self.data["section"]["en"].keys()), set(self.data["section"]["es"].keys()))
        for key in self.data["section"]["en"]:
            en_v = self.data["section"]["en"][key]
            es_v = self.data["section"]["es"][key]
            self.assertTrue(isinstance(en_v, str) and en_v.strip())
            self.assertTrue(isinstance(es_v, str) and es_v.strip())
            self.assertNotEqual(en_v, es_v, f"section.{key} untranslated (EN == ES)")

        # Categories deterministic list: starts with "all", unique slug IDs, EN/ES labels
        cats = self.data["categories"]
        self.assertIsInstance(cats, list)
        self.assertGreaterEqual(len(cats), 5)
        self.assertEqual("all", cats[0]["id"])
        cat_ids: list[str] = []
        for cat in cats:
            self.assertEqual({"id", "en", "es"}, set(cat.keys()))
            self.assertRegex(cat["id"], SLUG_ID_RE)
            self.assertNotEqual(cat["en"], cat["es"])
            cat_ids.append(cat["id"])
        self.assertEqual(len(cat_ids), len(set(cat_ids)), "Duplicate category IDs")
        valid_cat_set = set(cat_ids) - {"all"}

        # Glossary: 10-12 entries, unique IDs, valid categories, strict EN/ES key parity
        glossary = self.data["glossary"]
        self.assertIsInstance(glossary, list)
        self.assertGreaterEqual(len(glossary), 10)
        self.assertLessEqual(len(glossary), 12)
        seen_g_ids: set[str] = set()
        used_cats: set[str] = set()
        for entry in glossary:
            self.assertEqual({"id", "category", "en", "es"}, set(entry.keys()))
            self.assertRegex(entry["id"], SLUG_ID_RE)
            self.assertNotIn(entry["id"], seen_g_ids)
            seen_g_ids.add(entry["id"])
            self.assertIn(entry["category"], valid_cat_set)
            used_cats.add(entry["category"])
            for lang in ("en", "es"):
                self.assertEqual({"term", "summary", "canon_ref"}, set(entry[lang].keys()))
                for f in ("term", "summary", "canon_ref"):
                    self.assertTrue(isinstance(entry[lang][f], str) and entry[lang][f].strip())
            self.assertNotEqual(entry["en"]["summary"], entry["es"]["summary"])
            self.assertNotEqual(entry["en"]["canon_ref"], entry["es"]["canon_ref"])
        self.assertEqual(valid_cat_set, used_cats, "Every non-all category must have >= 1 entry")

        # Timeline: 6-8 milestones, unique IDs, valid eras, strict EN/ES key parity
        timeline = self.data["timeline"]
        self.assertIsInstance(timeline, list)
        self.assertGreaterEqual(len(timeline), 6)
        self.assertLessEqual(len(timeline), 8)
        seen_t_ids: set[str] = set()
        for step in timeline:
            self.assertEqual({"id", "era", "en", "es"}, set(step.keys()))
            self.assertRegex(step["id"], SLUG_ID_RE)
            self.assertNotIn(step["id"], seen_t_ids)
            seen_t_ids.add(step["id"])
            self.assertIn(step["era"], ALLOWED_ERAS)
            for lang in ("en", "es"):
                self.assertEqual({"period", "title", "detail"}, set(step[lang].keys()))
                for f in ("period", "title", "detail"):
                    self.assertTrue(isinstance(step[lang][f], str) and step[lang][f].strip())
            self.assertNotEqual(step["en"]["title"], step["es"]["title"])
            self.assertNotEqual(step["en"]["detail"], step["es"]["detail"])

    def test_02_canon_v7_1_and_literary_brand_wall_guardrails(self) -> None:
        en_strings = (
            list(self.data["section"]["en"].values())
            + [c["en"] for c in self.data["categories"]]
            + [v for g in self.data["glossary"] for v in g["en"].values()]
            + [v for t in self.data["timeline"] for v in t["en"].values()]
        )
        es_strings = (
            list(self.data["section"]["es"].values())
            + [c["es"] for c in self.data["categories"]]
            + [v for g in self.data["glossary"] for v in g["es"].values()]
            + [v for t in self.data["timeline"] for v in t["es"].values()]
        )
        en_blob = "\n".join(en_strings)
        es_blob = "\n".join(es_strings)

        # Positive Canon v7.1 assertions (EN)
        for marker in (
            "15 chapters + epilogue",
            "2027",
            "$0.99",
            "$3.99",
            "Neo-Citania",
            "The Neural Wars",
            "Fractured Code",
            "Mileo Chen",
            "Kora Vega",
            "Sierra Catalano",
            "Darius Thorne",
            "Pavilion 9",
            "Sector 14",
            "Kuiper Monolith",
            "158th",
            "432 Hz",
            "528 Hz",
            "Protocol 23-R",
            "Made with AI",
            "zero synthetic narration",
        ):
            self.assertIn(marker, en_blob, f"EN glossary/timeline missing Canon v7.1 marker: {marker!r}")
        self.assertRegex(en_blob, r"Kora\s+Vega[^.!?\n]{0,140}\bpartner\b|\bpartner\b[^.!?\n]{0,140}Kora\s+Vega")

        # Positive Canon v7.1 assertions (ES)
        for marker in (
            "15 capítulos + epílogo",
            "2027",
            "$0.99",
            "$3.99",
            "Neo-Citania",
            "Las Guerras Neuronales",
            "Código Fracturado",
            "Mileo Chen",
            "Kora Vega",
            "Sierra Catalano",
            "Darius Thorne",
            "Pabellón 9",
            "Sector 14",
            "Monolito de Kuiper",
            "158.ª hoja",
            "432 Hz",
            "528 Hz",
            "Protocolo 23-R",
            "Made with AI",
            "sin narración sintética",
        ):
            self.assertIn(marker, es_blob, f"ES glossary/timeline missing Canon v7.1 marker: {marker!r}")
        self.assertRegex(es_blob, r"Kora\s+Vega[^.!?\n]{0,140}\bpareja\b|\bpareja\b[^.!?\n]{0,140}Kora\s+Vega")

        # Forbidden stores, exact dates, Kora sister, AI voice, crypto, investment, spoilers
        for label, blob in (("EN", en_blob), ("ES", es_blob)):
            folded = "".join(
                ch for ch in unicodedata.normalize("NFD", unicodedata.normalize("NFKC", blob))
                if unicodedata.category(ch) != "Mn"
            )
            for rule_name, rx in FORBIDDEN_POLICY_PATTERNS:
                self.assertNotRegex(blob, rx, f"{label} universe-glossary.json violated {rule_name}")
                self.assertNotRegex(folded, rx, f"{label} universe-glossary.json (folded) violated {rule_name}")

        # Spanish editorial parity check via bilingual_parity.py
        self.assertEqual([], bp._check_forbidden_es_rules("universe-glossary.json(es)", es_blob, self.glossary_canon))
        _, _, gloss_hits = bp._check_glossary_compliance("universe-glossary.json(es)", "", es_blob, self.glossary_canon)
        self.assertEqual([], [h.to_dict() for h in gloss_hits])
        self.assertEqual(
            [],
            bp._check_register_consistency("universe-glossary.json(es)", es_blob, self.glossary_canon, target_register="neutral"),
        )

        # Strict check_banned_strings on built EN & ES pages
        self.assertEqual(0, cbs.main([self.en_path, "--strict"]))
        self.assertEqual(0, cbs.main([self.es_path, "--strict"]))

    def test_03_built_semantic_html_a11y_no_js_fallback_and_mirror_parity(self) -> None:
        self.assertEqual(self.en_bytes, self.en_mirror_bytes, "dist/universe/index.html drifted from dist/universe.html")
        self.assertEqual(self.es_bytes, self.es_mirror_bytes, "dist/es/universe/index.html drifted from dist/es/universe.html")

        expected_cat_ids = [c["id"] for c in self.data["categories"]]
        expected_glossary_ids = [g["id"] for g in self.data["glossary"]]
        expected_glossary_cats = [g["category"] for g in self.data["glossary"]]
        expected_timeline_ids = [t["id"] for t in self.data["timeline"]]
        expected_timeline_eras = [t["era"] for t in self.data["timeline"]]

        for lang, doc in (("en", self.en_doc), ("es", self.es_doc)):
            self.assertEqual(lang, doc.html_lang)
            self.assertIn("/assets/js/universe-glossary.js", doc.script_srcs)
            self.assertIn("/assets/css/print-dossier.css", doc.print_stylesheets)

            self.assertEqual(1, len(doc.sections), f"{lang}: expected 1 #canon-glossary-timeline section")
            self.assertEqual("v7.1", doc.sections[0].get("data-universe-glossary-timeline"))
            self.assertEqual(lang, doc.sections[0].get("data-glossary-lang"))
            self.assertEqual("canon-glossary-timeline-heading", doc.sections[0].get("aria-labelledby"))
            self.assertEqual([], doc.inline_handlers, f"{lang}: inline JS handlers forbidden")
            self.assertEqual([], doc.inline_scripts, f"{lang}: inline <script> forbidden")

            # Filter buttons: type="button", aria-pressed, aria-controls, exact category order
            self.assertEqual(expected_cat_ids, [b.get("data-glossary-filter") for b in doc.filter_buttons])
            for idx, btn in enumerate(doc.filter_buttons):
                self.assertEqual("button", btn.get("type"))
                self.assertEqual("true" if idx == 0 else "false", btn.get("aria-pressed"))
                self.assertEqual("canon-glossary-list", btn.get("aria-controls"))

            # aria-live="polite" result counter
            self.assertEqual(1, len(doc.live_counters))
            self.assertEqual("polite", doc.live_counters[0].get("aria-live"))
            self.assertEqual("status", doc.live_counters[0].get("role"))
            self.assertTrue(doc.live_texts and str(len(expected_glossary_ids)) in doc.live_texts[0])

            # Semantic <dl class="glossary-list"> with no-JS full visibility
            self.assertEqual(1, len(doc.glossary_lists))
            self.assertEqual(expected_glossary_ids, [e["glossary_id"] for e in doc.glossary_entries])
            self.assertEqual([f"glossary-{gid}" for gid in expected_glossary_ids], [e["id"] for e in doc.glossary_entries])
            self.assertEqual(expected_glossary_cats, [e["category"] for e in doc.glossary_entries])
            for entry in doc.glossary_entries:
                self.assertFalse(entry["hidden"], f"{lang}: glossary entry {entry['id']} must be visible without JS")
                self.assertEqual(1, entry["dt_count"], f"{lang}: {entry['id']} must have 1 <dt>")
                self.assertGreaterEqual(entry["dd_count"], 2, f"{lang}: {entry['id']} must have summary & canon_ref <dd>")
                self.assertTrue(entry["term"])
                self.assertTrue(all(entry["dds"]))

            # Semantic <ol class="universe-timeline"> with <time>, <h4>, <p> and no-JS visibility
            self.assertEqual(1, len(doc.timeline_lists))
            self.assertEqual(expected_timeline_ids, [t["timeline_id"] for t in doc.timeline_items])
            self.assertEqual([f"timeline-{tid}" for tid in expected_timeline_ids], [t["id"] for t in doc.timeline_items])
            self.assertEqual(expected_timeline_eras, [t["era"] for t in doc.timeline_items])
            for step in doc.timeline_items:
                self.assertFalse(step["hidden"], f"{lang}: timeline item {step['id']} must be visible without JS")
                self.assertTrue(step["has_time"], f"{lang}: timeline item {step['id']} missing <time>")
                self.assertTrue(step["period"])
                self.assertTrue(step["title"])
                self.assertTrue(step["detail"])

            # Unique IDs, valid ARIA references, zero positive tabindex, valid heading outline
            id_set = set(doc.ids)
            self.assertEqual(len(doc.ids), len(id_set), f"{lang}: duplicate IDs found")
            self.assertEqual([], [r for r in doc.aria_refs if r[1] not in id_set], f"{lang}: broken ARIA refs")
            self.assertEqual([], doc.positive_tabindex, f"{lang}: positive tabindex forbidden")
            self.assertEqual(1, doc.heading_levels.count(1), f"{lang}: expected single <h1>")
            for prev, curr in zip(doc.heading_levels, doc.heading_levels[1:]):
                self.assertLessEqual(curr - prev, 1, f"{lang}: skipped heading level h{prev} -> h{curr}")

        # WCAG 3.1.2 Language of Parts on ES page: "Made with AI" inside section must carry lang="en"
        self.assertTrue(self.es_doc.made_with_ai_langs)
        for tag, eff_lang in self.es_doc.made_with_ai_langs:
            self.assertEqual("en", eff_lang, f"WCAG 3.1.2: ES <{tag}> with 'Made with AI' must declare lang='en'")

    def test_04_build_mjs_fail_closed_validation_xss_and_determinism(self) -> None:
        build_mjs_path = os.path.join(SITE_DIR, "build.mjs")
        src_json_path = self.src_json_path

        node_probe = f"""
        const assert = require("node:assert/strict");
        const fs = require("node:fs");
        const src = fs.readFileSync({build_mjs_path!r}, "utf8");
        const start = src.indexOf("function safeJsonForScript(");
        const end = src.indexOf("// ---- JSON-LD structured data");
        assert.ok(start > 0 && end > start, "missing glossary helper block in build.mjs");
        const helperCode = src.slice(start, end);
        const fillImpl = (tpl, vars) => tpl.replace(/\\{{\\{{([A-Z_]+)\\}}\\}}/g, (all, key) => Object.hasOwn(vars, key) ? vars[key] : all);
        const fn = new Function("existsSync", "readFileSync", "fill", helperCode + `
          return {{
            parseUniverseGlossaryJsonSafe,
            validateUniverseGlossaryData,
            loadAndValidateUniverseGlossary,
            renderUniverseGlossaryTimelineSection,
            prerenderUniverseGlossaryTimeline,
          }};
        `);
        const H = fn(fs.existsSync, fs.readFileSync, fillImpl);

        // 1. Real universe-glossary.json loads into null-prototype objects
        const valid = H.loadAndValidateUniverseGlossary({src_json_path!r});
        assert.equal(Object.getPrototypeOf(valid), null);
        assert.equal(valid.glossary.length, 12);
        assert.equal(valid.timeline.length, 8);

        // 2. Prototype-pollution rejection in JSON parser
        assert.throws(() => H.parseUniverseGlossaryJsonSafe('{{"__proto__":{{"pwn":1}}}}'), /prototype/i);
        assert.throws(() => H.parseUniverseGlossaryJsonSafe('{{"constructor":{{"pwn":1}}}}'), /prototype/i);
        assert.throws(() => H.parseUniverseGlossaryJsonSafe('{{"a":{{"prototype":1}}}}'), /prototype/i);
        assert.equal(({{}}).pwn, undefined);

        const cloneValid = () => JSON.parse(fs.readFileSync({src_json_path!r}, "utf8"));

        // 3. Fail-closed schema, parity, and Canon v7.1 mutation probes
        const mutations = [
          ["stray-root", (d) => {{ d.extra = 1; }}],
          ["volatile-root", (d) => {{ d.generatedAt = "2026-12-22"; }}],
          ["bad-canon-version", (d) => {{ d.canonVersion = "7.0"; }}],
          ["missing-all-first", (d) => {{ d.categories[0].id = "everything"; }}],
          ["dup-category", (d) => {{ d.categories.push({{ id: "places", en: "P2", es: "L2" }}); }}],
          ["unused-category", (d) => {{ d.categories.push({{ id: "unused-cat", en: "Unused", es: "Sin uso" }}); }}],
          ["glossary-too-few", (d) => {{ d.glossary = d.glossary.slice(0, 9); }}],
          ["glossary-too-many", (d) => {{ d.glossary.push({{ ...d.glossary[0], id: "extra-thirteen" }}); }}],
          ["glossary-dup-id", (d) => {{ d.glossary[1].id = d.glossary[0].id; }}],
          ["glossary-bad-cat", (d) => {{ d.glossary[0].category = "all"; }}],
          ["glossary-untranslated", (d) => {{ d.glossary[0].es.summary = d.glossary[0].en.summary; }}],
          ["timeline-too-few", (d) => {{ d.timeline = d.timeline.slice(0, 5); }}],
          ["timeline-too-many", (d) => {{ d.timeline.push({{ ...d.timeline[0], id: "extra-nine" }}); }}],
          ["timeline-bad-era", (d) => {{ d.timeline[0].era = "unknown-era"; }}],
          ["store-amazon", (d) => {{ d.glossary[0].en.summary += " Available on Amazon."; }}],
          ["store-kdp", (d) => {{ d.glossary[0].es.summary += " En KDP."; }}],
          ["exact-date-2027", (d) => {{ d.timeline[7].en.detail += " Launching February 8, 2027."; }}],
          ["kora-sister", (d) => {{ d.glossary[1].en.summary += " Kora Vega is Mileo's sister."; }}],
          ["kora-hermana", (d) => {{ d.glossary[1].es.summary += " Kora Vega es hermana de Mileo."; }}],
          ["wrong-chapters", (d) => {{ d.glossary[6].en.summary += " Includes 14 chapters."; }}],
          ["crypto-solana", (d) => {{ d.glossary[0].en.summary += " Powered by Solana NFT wallet tokens."; }}],
          ["investment", (d) => {{ d.timeline[0].en.detail += " Offers revenue-share investment returns."; }}],
          ["ai-voice", (d) => {{ d.section.en.craftDisclosure += " Uses AI voiceover TTS."; }}],
          ["obf-zwsp", (d) => {{ d.glossary[0].en.summary += " A\\u200bmazon"; }}],
          ["obf-cyrillic", (d) => {{ d.glossary[0].en.summary += " \\u0410mazon"; }}],
        ];
        for (const [label, mutate] of mutations) {{
          const mutated = cloneValid();
          mutate(mutated);
          assert.throws(() => H.validateUniverseGlossaryData(mutated), "Failed to reject mutation: " + label);
        }}

        // 4. XSS escaping proof on renderUniverseGlossaryTimelineSection
        const hostile = '<script>alert("xss")</script><img src=x onerror=alert(1)>&\\'"';
        const fakeData = cloneValid();
        fakeData.glossary[0].en.term = hostile;
        fakeData.glossary[0].en.summary = hostile;
        fakeData.timeline[0].en.title = hostile;
        const rendered = H.renderUniverseGlossaryTimelineSection(fakeData, "en");
        assert.ok(!rendered.includes('<script>alert'));
        assert.ok(!rendered.includes('<img src=x'));
        assert.ok(rendered.includes('&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;'));

        // 5. prerenderUniverseGlossaryTimeline rejects missing/duplicate/wrong-lang placeholders
        assert.throws(() => H.prerenderUniverseGlossaryTimeline("<div>no token</div>", valid, "en", "universe"));
        assert.throws(() => H.prerenderUniverseGlossaryTimeline("{{{{UNIVERSE_GLOSSARY_TIMELINE_ES}}}}", valid, "en", "universe"));
        console.log("GLOSSARY_BUILD_GUARDS_OK");
        """
        proc = subprocess.run(["node", "-e", node_probe], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(0, proc.returncode, f"Node build guard probe failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("GLOSSARY_BUILD_GUARDS_OK", proc.stdout)

        # 6. Byte-for-byte determinism across repeated builds & timezones
        for tz in ("UTC", "Pacific/Auckland"):
            r = subprocess.run(
                ["node", build_mjs_path],
                cwd=REPO_ROOT,
                env=dict(os.environ, TZ=tz),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, r.returncode, f"build.mjs failed under TZ={tz}:\n{r.stderr}")
            with open(self.en_path, "rb") as fh:
                self.assertEqual(self.en_bytes, fh.read(), f"dist/universe.html drifted under TZ={tz}")
            with open(self.es_path, "rb") as fh:
                self.assertEqual(self.es_bytes, fh.read(), f"dist/es/universe.html drifted under TZ={tz}")

    def test_05_client_js_xss_hygiene_and_runtime_filtering(self) -> None:
        self.assertEqual(self.js_src, self.js_dist, "dist/assets/js/universe-glossary.js drifted from src")

        # Valid syntax
        syn = subprocess.run(["node", "--check", self.src_js_path], capture_output=True, text=True, check=False)
        self.assertEqual(0, syn.returncode, f"node --check failed:\n{syn.stderr}")

        # Zero XSS-unsafe sinks or dynamic evaluation
        for pat in (
            r"\binnerHTML\b",
            r"\bouterHTML\b",
            r"\binsertAdjacentHTML\b",
            r"\bdocument\.write(?:ln)?\b",
            r"\beval\s*\(",
            r"\bnew\s+Function\b",
            r"\bFunction\s*\(",
            r"javascript:",
            r"\bset(?:Timeout|Interval)\s*\(\s*['\"`]",
        ):
            self.assertNotRegex(self.js_src, re.compile(pat), f"Unsafe JS pattern matched: {pat}")

        # Safe DOM APIs and prototype-pollution guards present
        for marker in ("textContent", "dataset", "Object.prototype.hasOwnProperty.call", "new Set", "aria-pressed", "hidden"):
            self.assertIn(marker, self.js_src, f"universe-glossary.js missing safe pattern: {marker!r}")

        # Zero crypto / brand-wall words inside JS
        self.assertNotRegex(
            self.js_src,
            re.compile(r"\b(?:GoalChain|Solana|crypto|tokens?|blockchain|web3|wallet|NFTs?|Matchday|Devnet)\b", re.IGNORECASE),
        )

        # Full runtime behavior harness in Node.js (EN + ES + keyboard + prototype pollution)
        runtime_probe = f"""
        const assert = require("node:assert/strict");
        const mod = require({self.src_js_path!r});

        function makeEl(attrs, text) {{
          const map = Object.assign({{}}, attrs || {{}});
          const dataset = {{}};
          for (const [k, v] of Object.entries(map)) {{
            if (k.startsWith("data-")) {{
              const camel = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
              dataset[camel] = v;
            }}
          }}
          const listeners = {{}};
          const classes = new Set();
          return {{
            dataset,
            hidden: map.hidden === "true",
            textContent: text || "",
            focused: false,
            classList: {{
              add: (c) => classes.add(c),
              toggle: (c, on) => (on ? classes.add(c) : classes.delete(c)),
              contains: (c) => classes.has(c)
            }},
            getAttribute: (k) => (Object.prototype.hasOwnProperty.call(map, k) ? map[k] : null),
            setAttribute: (k, v) => {{ map[k] = String(v); }},
            addEventListener: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
            dispatch: (ev, payload) => {{ (listeners[ev] || []).forEach((fn) => fn(payload || {{ preventDefault() {{}} }})); }},
            focus: function () {{ this.focused = true; }}
          }};
        }}

        function buildFixture(lang) {{
          const btns = [
            makeEl({{ "data-glossary-filter": "all", "data-glossary-filter-label": lang === "es" ? "Todos los términos" : "All Terms", "aria-pressed": "true" }}, "All"),
            makeEl({{ "data-glossary-filter": "characters", "data-glossary-filter-label": lang === "es" ? "Personajes" : "Characters", "aria-pressed": "false" }}, "Characters"),
            makeEl({{ "data-glossary-filter": "places", "data-glossary-filter-label": lang === "es" ? "Lugares" : "Places", "aria-pressed": "false" }}, "Places"),
            makeEl({{ "data-glossary-filter": "technology", "data-glossary-filter-label": lang === "es" ? "Tecnología y señales" : "Technology & Signals", "aria-pressed": "false" }}, "Tech")
          ];
          const entries = [
            makeEl({{ "data-glossary-category": "characters" }}, "Mileo Chen"),
            makeEl({{ "data-glossary-category": "characters" }}, "Kora Vega"),
            makeEl({{ "data-glossary-category": "places" }}, "Neo-Citania"),
            makeEl({{ "data-glossary-category": "technology" }}, "The Link")
          ];
          const countEl = makeEl({{ "data-glossary-count": "" }}, "");
          const emptyEl = makeEl({{ "data-glossary-empty": "", hidden: "true" }}, "");
          const sec = makeEl({{ "data-universe-glossary-timeline": "v7.1", "data-glossary-lang": lang }}, "");
          sec.querySelectorAll = (sel) => sel === "[data-glossary-filter]" ? btns : sel === "[data-glossary-category]" ? entries : [];
          sec.querySelector = (sel) => sel === "[data-glossary-count]" ? countEl : sel === "[data-glossary-empty]" ? emptyEl : null;
          return {{ sec, btns, entries, countEl, emptyEl }};
        }}

        // EN filtering + keyboard navigation + prototype-pollution rejection
        const en = buildFixture("en");
        const ctrl = mod.mountGlossary(en.sec);
        assert.equal(ctrl.getActiveCategory(), "all");
        assert.equal(en.entries.filter((e) => !e.hidden).length, 4);
        assert.equal(en.countEl.textContent, "Showing 4 of 4 Canon v7.1 glossary terms.");

        // ArrowRight moves focus to "characters"; Enter activates it
        let prevented = false;
        en.btns[0].dispatch("keydown", {{ key: "ArrowRight", preventDefault() {{ prevented = true; }} }});
        assert.equal(prevented, true);
        assert.equal(en.btns[1].focused, true);
        assert.equal(en.btns[1].getAttribute("tabindex"), "0");
        assert.equal(en.btns[0].getAttribute("tabindex"), "-1");
        en.btns[1].dispatch("keydown", {{ key: "Enter", preventDefault() {{}} }});
        assert.equal(ctrl.getActiveCategory(), "characters");
        assert.equal(en.btns[1].getAttribute("aria-pressed"), "true");
        assert.equal(en.btns[0].getAttribute("aria-pressed"), "false");
        assert.equal(en.entries.filter((e) => !e.hidden).length, 2);
        assert.equal(en.countEl.textContent, "Showing 2 of 4 Canon v7.1 glossary terms (Characters).");

        // Prototype-pollution & XSS inputs safely fall back to "all"
        for (const hostile of ["__proto__", "constructor", "prototype", "toString", "<script>alert(1)</script>"]) {{
          const shown = ctrl.setCategory(hostile);
          assert.equal(ctrl.getActiveCategory(), "all");
          assert.equal(shown, 4);
        }}
        assert.equal(({{}}).polluted, undefined);

        // ES localized live counter + End key
        const es = buildFixture("es");
        mod.mountGlossary(es.sec);
        assert.equal(es.countEl.textContent, "Mostrando 4 de 4 términos del glosario Canon v7.1.");
        es.btns[0].dispatch("keydown", {{ key: "End", preventDefault() {{}} }});
        assert.equal(es.btns[3].focused, true);
        es.btns[3].dispatch("click");
        assert.equal(es.entries.filter((e) => !e.hidden).length, 1);
        assert.equal(es.countEl.textContent, "Mostrando 1 de 4 términos del glosario Canon v7.1 (Tecnología y señales).");

        console.log("GLOSSARY_JS_RUNTIME_OK");
        """
        rt = subprocess.run(["node", "-e", runtime_probe], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(0, rt.returncode, f"JS runtime probe failed:\nSTDOUT:\n{rt.stdout}\nSTDERR:\n{rt.stderr}")
        self.assertIn("GLOSSARY_JS_RUNTIME_OK", rt.stdout)

    def test_06_site_css_and_print_dossier_css_contracts(self) -> None:
        with open(os.path.join(DIST_DIR, "assets", "css", "site.css"), encoding="utf-8") as fh:
            site_css = fh.read()
        with open(os.path.join(DIST_DIR, "assets", "css", "print-dossier.css"), encoding="utf-8") as fh:
            print_css = fh.read()

        # Screen dark-theme styles present
        for marker in (
            ".glossary-filter-bar",
            ".glossary-filter-btn",
            '.glossary-filter-btn[aria-pressed="true"]',
            ".glossary-list",
            ".glossary-entry",
            ".universe-timeline",
            ".timeline-milestone",
            ".timeline-period",
            ".glossary-filter-btn:focus-visible",
        ):
            self.assertIn(marker, site_css, f"site.css missing glossary/timeline rule: {marker!r}")

        # Print stylesheet balanced & enforces full un-filtered print output + break-inside: avoid
        self.assertEqual(print_css.count("{"), print_css.count("}"), "Unbalanced braces in print-dossier.css")
        self.assertIn("@media print", print_css)
        for marker in (
            ".glossary-filter-controls,",
            ".glossary-filter-bar,",
            ".glossary-entry[hidden],",
            "[data-glossary-category][hidden]",
            "display: block !important;",
            ".glossary-entry,",
            ".timeline-milestone,",
            "break-inside: avoid;",
            "page-break-inside: avoid;",
        ):
            self.assertIn(marker, print_css, f"print-dossier.css missing required print rule: {marker!r}")

    def test_07_xss_html_and_embedded_json_script_escaping_hardening(self) -> None:
        """Regression tests for strict HTML, attribute, U+2028/U+2029, and embedded JSON/JSON-LD escaping."""
        build_mjs_path = os.path.join(SITE_DIR, "build.mjs")
        src_json_path = self.src_json_path

        # 1. Verify built dist/universe.html & dist/es/universe.html JSON-LD & bootstrap JSON blocks
        script_json_re = re.compile(
            r'<script\s+type="(application/ld\+json|application/json)"[^>]*>([\s\S]*?)</script>',
            re.IGNORECASE,
        )
        for rel_label, raw_html, min_blocks in (
            ("dist/universe.html", self.en_html, 2),
            ("dist/es/universe.html", self.es_html, 1),
        ):
            blocks = script_json_re.findall(raw_html)
            self.assertGreaterEqual(len(blocks), min_blocks, f"{rel_label}: expected >= {min_blocks} embedded JSON blocks")
            for idx, (stype, payload) in enumerate(blocks):
                self.assertNotRegex(
                    payload,
                    re.compile(r"[<>&'\u2028\u2029]|</script|<!--|-->", re.IGNORECASE),
                    f"{rel_label} {stype} block #{idx} leaked unescaped HTML/script-breaking chars",
                )
                parsed = json.loads(payload)
                self.assertIsInstance(parsed, dict)

        # 2. Verify build.mjs escaping helpers neutralize every XSS/script/comment/line-separator payload
        node_probe = f"""
        const assert = require("node:assert/strict");
        const fs = require("node:fs");
        const src = fs.readFileSync({build_mjs_path!r}, "utf8");
        const start = src.indexOf("function safeJsonForScript(");
        const end = src.indexOf("// ---- JSON-LD structured data");
        assert.ok(start > 0 && end > start);
        const helperCode = src.slice(start, end);
        const fillImpl = (tpl, vars) => tpl.replace(/\\{{\\{{([A-Z_]+)\\}}\\}}/g, (all, key) => Object.hasOwn(vars, key) ? vars[key] : all);
        const H = new Function("existsSync", "readFileSync", "fill", helperCode + `
          return {{
            safeJsonForScript,
            escapeHtml,
            escapeGlossaryHtml,
            validateUniverseGlossaryData,
            renderUniverseGlossaryTimelineSection,
          }};
        `)(fs.existsSync, fs.readFileSync, fillImpl);

        const hostile = '</ScRiPt><!--comment--><script>alert("xss")</script><img src=x onerror=alert(1)>&\\'\\u2028\\u2029';
        const escHtml = H.escapeHtml(hostile);
        for (const ch of ["<", ">", '"', "'", "\\u2028", "\\u2029"]) {{
          assert.ok(!escHtml.includes(ch), "escapeHtml leaked raw char: " + JSON.stringify(ch));
        }}
        assert.ok(escHtml.includes("&lt;/ScRiPt&gt;&lt;!--comment--&gt;"));
        assert.ok(escHtml.includes("&#x2028;&#x2029;"));

        // ES Made with AI wrapping happens strictly AFTER HTML escaping
        const esWrapped = H.escapeGlossaryHtml(hostile + " Made with AI", "es");
        assert.ok(esWrapped.includes('<span lang="en">Made with AI</span>'));
        assert.ok(!esWrapped.includes("<script>alert"));
        assert.ok(!esWrapped.includes("<img src=x"));

        // safeJsonForScript neutralizes <, >, &, ', </script>, <!--, -->, U+2028, U+2029 and round-trips
        const escJson = H.safeJsonForScript({{ payload: hostile }});
        assert.ok(!/[<>&'\\u2028\\u2029]|<\\/script|<!--|-->/i.test(escJson));
        assert.equal(JSON.parse(escJson).payload, hostile);

        // renderUniverseGlossaryTimelineSection strictly escapes hostile strings in EN & ES text + attrs
        const cloneValid = () => JSON.parse(fs.readFileSync({src_json_path!r}, "utf8"));
        const fakeData = cloneValid();
        fakeData.section.en.heading = hostile;
        fakeData.section.en.filterLabel = hostile;
        fakeData.categories[1].en = hostile;
        fakeData.glossary[0].en.term = hostile;
        fakeData.glossary[0].en.summary = hostile;
        fakeData.glossary[0].en.canon_ref = hostile;
        fakeData.timeline[0].en.period = hostile;
        fakeData.timeline[0].en.title = hostile;
        fakeData.timeline[0].en.detail = hostile;
        const renderedEn = H.renderUniverseGlossaryTimelineSection(fakeData, "en");
        assert.ok(!renderedEn.includes("<script>alert"));
        assert.ok(!renderedEn.includes("<img src=x"));
        assert.ok(!renderedEn.includes("<!--comment-->"));
        assert.ok(!renderedEn.includes("\\u2028") && !renderedEn.includes("\\u2029"));

        // validateUniverseGlossaryData fails closed on raw script/HTML/comment/handler tokens in JSON
        for (const bad of ["<script>x</script>", "</script>", "<!-- hi -->", "javascript:alert(1)", "x onerror=alert(1)"]) {{
          const m = cloneValid();
          m.glossary[0].en.summary += " " + bad;
          assert.throws(() => H.validateUniverseGlossaryData(m), "Failed to reject hostile markup: " + bad);
        }}
        console.log("XSS_ESCAPING_HARDENING_OK");
        """
        proc = subprocess.run(["node", "-e", node_probe], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(0, proc.returncode, f"XSS hardening probe failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("XSS_ESCAPING_HARDENING_OK", proc.stdout)

    def test_08_prototype_pollution_and_url_filter_fallback_hardening(self) -> None:
        """Regression tests for Object.prototype key blocking & safe URL/filter fallback in build.mjs & JS."""
        build_mjs_path = os.path.join(SITE_DIR, "build.mjs")
        src_json_path = self.src_json_path

        node_probe = f"""
        const assert = require("node:assert/strict");
        const fs = require("node:fs");
        const mod = require({self.src_js_path!r});
        const src = fs.readFileSync({build_mjs_path!r}, "utf8");
        const start = src.indexOf("function safeJsonForScript(");
        const end = src.indexOf("// ---- JSON-LD structured data");
        const helperCode = src.slice(start, end);
        const fillImpl = (tpl, vars) => tpl.replace(/\\{{\\{{([A-Z_]+)\\}}\\}}/g, (all, key) => Object.hasOwn(vars, key) ? vars[key] : all);
        const H = new Function("existsSync", "readFileSync", "fill", helperCode + `
          return {{
            parseUniverseGlossaryJsonSafe,
            validateUniverseGlossaryData,
            renderUniverseGlossaryTimelineSection,
          }};
        `)(fs.existsSync, fs.readFileSync, fillImpl);

        const dangerousKeys = [
          "__proto__",
          "constructor",
          "prototype",
          "hasOwnProperty",
          "hasownproperty",
          "toString",
          "tostring",
          "toLocaleString",
          "valueOf",
          "valueof",
          "isPrototypeOf",
          "propertyIsEnumerable",
          "__defineGetter__",
          "__defineSetter__",
          "__lookupGetter__",
          "__lookupSetter__",
        ];

        // 1. build.mjs parser, validator & renderer reject every dangerous key
        const cloneValid = () => JSON.parse(fs.readFileSync({src_json_path!r}, "utf8"));
        for (const key of dangerousKeys) {{
          assert.throws(() => H.parseUniverseGlossaryJsonSafe(JSON.stringify({{ [key]: 1 }})), /prototype/i);

          const badCat = cloneValid();
          badCat.categories[1].id = key;
          assert.throws(() => H.validateUniverseGlossaryData(badCat), "validator allowed cat.id=" + key);
          assert.throws(() => H.renderUniverseGlossaryTimelineSection(badCat, "en"), "renderer allowed cat.id=" + key);

          const badEntry = cloneValid();
          badEntry.glossary[0].id = key;
          assert.throws(() => H.validateUniverseGlossaryData(badEntry), "validator allowed glossary.id=" + key);
          assert.throws(() => H.renderUniverseGlossaryTimelineSection(badEntry, "en"), "renderer allowed glossary.id=" + key);

          const badStep = cloneValid();
          badStep.timeline[0].id = key;
          assert.throws(() => H.validateUniverseGlossaryData(badStep), "validator allowed timeline.id=" + key);
          assert.throws(() => H.renderUniverseGlossaryTimelineSection(badStep, "en"), "renderer allowed timeline.id=" + key);
        }}
        assert.equal(({{}}).pwn, undefined);

        // 2. universe-glossary.js key guard rejects every dangerous key, non-string, and oversized input
        for (const key of dangerousKeys) {{
          assert.equal(mod.isSafeCategoryKey(key), false, "isSafeCategoryKey accepted: " + key);
          assert.equal(mod.normalizeCategory(key), "all");
        }}
        for (const bad of [null, undefined, 123, {{}}, [], "", "   ", "a".repeat(200), "bad key", "../etc", "<script>"]) {{
          assert.equal(mod.isSafeCategoryKey(bad), false);
          assert.equal(mod.normalizeCategory(bad), "all");
        }}

        // 3. URL query & hash filter parsing + runtime mount fallback
        const allowed = new Set(["all", "characters", "factions", "places", "technology"]);
        assert.equal(mod.parseUrlFilterCategory("?glossary=characters", "", allowed).category, "characters");
        assert.equal(mod.parseUrlFilterCategory("?glossary-category=places", "", allowed).category, "places");
        assert.equal(mod.parseUrlFilterCategory("?glossary-filter=technology", "", allowed).category, "technology");
        assert.equal(mod.parseUrlFilterCategory("", "#glossary-category=factions", allowed).category, "factions");
        assert.equal(mod.parseUrlFilterCategory("", "#canon-glossary-timeline?glossary=places", allowed).category, "places");

        for (const hostileUrl of [
          ["?glossary=__proto__", ""],
          ["?glossary=constructor", ""],
          ["?glossary=prototype", ""],
          ["?glossary=hasOwnProperty", ""],
          ["?glossary=toString", ""],
          ["?glossary=valueOf", ""],
          ["?glossary=unknown-category", ""],
          ["?glossary=%3Cscript%3Ealert(1)%3C%2Fscript%3E", ""],
          ["?glossary=%E0%A4%A", ""],
          ["", "#glossary-filter=__proto__"],
          ["", "#glossary-category=toString"],
          ["", "#glossary-category=does-not-exist"],
          ["", "#canon-glossary-timeline?glossary=valueOf"],
        ]) {{
          const parsed = mod.parseUrlFilterCategory(hostileUrl[0], hostileUrl[1], allowed);
          assert.equal(parsed.category, "all", "Hostile URL did not fall back to all: " + JSON.stringify(hostileUrl));
          assert.equal(parsed.valid, false);
        }}

        // 4. Special $-pattern safety in formatCountText
        const dollarMsg = mod.formatCountText({{
          lang: "en",
          visible: 2,
          total: 4,
          category: "characters",
          categoryLabel: "$$ $& $' Characters",
        }});
        assert.equal(dollarMsg, "Showing 2 of 4 Canon v7.1 glossary terms ($$ $& $' Characters).");
        // Hostile category in formatCountText falls back to unfiltered count
        const protoCount = mod.formatCountText({{
          lang: "en",
          visible: 4,
          total: 4,
          category: "toString",
          categoryLabel: "EVIL",
        }});
        assert.equal(protoCount, "Showing 4 of 4 Canon v7.1 glossary terms.");

        // 5. Mounted runtime URL hydration, anchor un-hide, Space & Escape keyboard reset
        function makeEl(attrs, text) {{
          const map = Object.assign({{}}, attrs || {{}});
          const dataset = {{}};
          for (const [k, v] of Object.entries(map)) {{
            if (k.startsWith("data-")) {{
              const camel = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
              dataset[camel] = v;
            }}
          }}
          const listeners = {{}};
          const classes = new Set();
          return {{
            dataset,
            hidden: map.hidden === "true",
            textContent: text || "",
            focused: false,
            classList: {{
              add: (c) => classes.add(c),
              toggle: (c, on) => (on ? classes.add(c) : classes.delete(c)),
              contains: (c) => classes.has(c)
            }},
            getAttribute: (k) => (Object.prototype.hasOwnProperty.call(map, k) ? map[k] : null),
            setAttribute: (k, v) => {{ map[k] = String(v); }},
            addEventListener: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
            dispatch: (ev, payload) => {{ (listeners[ev] || []).forEach((fn) => fn(payload || {{ preventDefault() {{}} }})); }},
            focus: function () {{ this.focused = true; }}
          }};
        }}
        function buildDom(lang) {{
          const btns = [
            makeEl({{ "data-glossary-filter": "all", "data-glossary-filter-label": "All Terms", "aria-pressed": "true" }}, "All"),
            makeEl({{ "data-glossary-filter": "characters", "data-glossary-filter-label": "Characters", "aria-pressed": "false" }}, "Characters"),
            makeEl({{ "data-glossary-filter": "places", "data-glossary-filter-label": "Places", "aria-pressed": "false" }}, "Places"),
            makeEl({{ "data-glossary-filter": "toString", "data-glossary-filter-label": "Bad", "aria-pressed": "false" }}, "Bad"),
          ];
          const entries = [
            makeEl({{ "data-glossary-id": "mileo-chen", "data-glossary-category": "characters" }}, "Mileo Chen"),
            makeEl({{ "data-glossary-id": "neo-citania", "data-glossary-category": "places" }}, "Neo-Citania"),
          ];
          const countEl = makeEl({{ "data-glossary-count": "" }}, "");
          const emptyEl = makeEl({{ "data-glossary-empty": "", hidden: "true" }}, "");
          const sec = makeEl({{ "data-universe-glossary-timeline": "v7.1", "data-glossary-lang": lang }}, "");
          sec.querySelectorAll = (sel) => sel === "[data-glossary-filter]" ? btns : sel === "[data-glossary-category]" ? entries : [];
          sec.querySelector = (sel) => sel === "[data-glossary-count]" ? countEl : sel === "[data-glossary-empty]" ? emptyEl : null;
          return {{ sec, btns, entries, countEl, emptyEl }};
        }}

        // Hostile button data-glossary-filter="toString" is excluded from allowedCategories
        const dom1 = buildDom("en");
        const ctrl1 = mod.mountGlossary(dom1.sec, {{ location: {{ search: "?glossary=hasOwnProperty", hash: "" }} }});
        assert.ok(!ctrl1.getAllowedCategories().includes("tostring"));
        assert.equal(ctrl1.getActiveCategory(), "all");
        assert.equal(dom1.entries.filter((e) => !e.hidden).length, 2);

        // Valid URL filter hydrates "places", then #glossary-mileo-chen anchor resets to "all" so entry is visible
        const dom2 = buildDom("en");
        const ctrl2 = mod.mountGlossary(dom2.sec, {{ location: {{ search: "?glossary=places", hash: "" }} }});
        assert.equal(ctrl2.getActiveCategory(), "places");
        assert.equal(dom2.entries[0].hidden, true);
        assert.equal(dom2.entries[1].hidden, false);
        ctrl2.applyUrlFilter("", "#glossary-mileo-chen");
        assert.equal(ctrl2.getActiveCategory(), "all");
        assert.equal(dom2.entries[0].hidden, false);

        // Space activates "characters", Escape resets to "all" and returns focus to "all" button
        dom2.btns[1].dispatch("keydown", {{ key: " ", preventDefault() {{}} }});
        assert.equal(ctrl2.getActiveCategory(), "characters");
        dom2.btns[1].dispatch("keydown", {{ key: "Escape", preventDefault() {{}} }});
        assert.equal(ctrl2.getActiveCategory(), "all");
        assert.equal(dom2.btns[0].focused, true);

        // Unknown category falls back to "all" without throwing or hiding anything
        assert.equal(ctrl2.setCategory("nonexistent-category"), 2);
        assert.equal(ctrl2.getActiveCategory(), "all");
        assert.equal(Object.isFrozen(mod), true);
        console.log("PROTO_AND_URL_FILTER_HARDENING_OK");
        """
        proc = subprocess.run(["node", "-e", node_probe], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(0, proc.returncode, f"Prototype/URL filter probe failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("PROTO_AND_URL_FILTER_HARDENING_OK", proc.stdout)

    def test_09_strict_en_es_parity_order_and_canon_v7_1_drift_hardening(self) -> None:
        """Regression tests for EN/ES key & order parity, chronological eras, and extended Canon v7.1 drift checks."""
        build_mjs_path = os.path.join(SITE_DIR, "build.mjs")
        src_json_path = self.src_json_path
        en_html_path = self.en_path
        es_html_path = self.es_path

        node_probe = f"""
        const assert = require("node:assert/strict");
        const fs = require("node:fs");
        const src = fs.readFileSync({build_mjs_path!r}, "utf8");
        const start = src.indexOf("function safeJsonForScript(");
        const end = src.indexOf("// ---- JSON-LD structured data");
        const helperCode = src.slice(start, end);
        const fillImpl = (tpl, vars) => tpl.replace(/\\{{\\{{([A-Z_]+)\\}}\\}}/g, (all, key) => Object.hasOwn(vars, key) ? vars[key] : all);
        const H = new Function("existsSync", "readFileSync", "fill", helperCode + `
          return {{
            validateUniverseGlossaryData,
            extractUniverseGlossaryTimeline,
          }};
        `)(fs.existsSync, fs.readFileSync, fillImpl);

        const cloneValid = () => JSON.parse(fs.readFileSync({src_json_path!r}, "utf8"));

        // 1. Strict EN/ES key order parity, duplicate localized term/title, era order & coverage
        const parityMutations = [
          ["section-key-order-drift", (d) => {{
            const entries = Object.entries(d.section.es).reverse();
            d.section.es = Object.fromEntries(entries);
          }}],
          ["glossary-field-order-drift", (d) => {{
            d.glossary[0].es = {{ canon_ref: d.glossary[0].es.canon_ref, term: d.glossary[0].es.term, summary: d.glossary[0].es.summary }};
          }}],
          ["timeline-field-order-drift", (d) => {{
            d.timeline[0].es = {{ detail: d.timeline[0].es.detail, period: d.timeline[0].es.period, title: d.timeline[0].es.title }};
          }}],
          ["dup-en-term", (d) => {{ d.glossary[1].en.term = d.glossary[0].en.term; }}],
          ["dup-es-title", (d) => {{ d.timeline[1].es.title = d.timeline[0].es.title; }}],
          ["out-of-order-era", (d) => {{
            const tmp = d.timeline[0];
            d.timeline[0] = d.timeline[7];
            d.timeline[7] = tmp;
          }}],
          ["missing-era-coverage", (d) => {{
            d.timeline[7].era = "fractured-code";
          }}],
        ];
        for (const [label, mutate] of parityMutations) {{
          const m = cloneValid();
          mutate(m);
          assert.throws(() => H.validateUniverseGlossaryData(m), "Failed to reject parity mutation: " + label);
        }}

        // 2. Extended Canon v7.1 & public copy drift checks
        const canonMutations = [
          ["date-year-first", (d) => {{ d.timeline[7].en.detail += " 2027, February 8."; }}],
          ["date-es-month-day", (d) => {{ d.timeline[7].es.detail += " febrero 8, 2027."; }}],
          ["date-es-abbrev", (d) => {{ d.timeline[7].es.detail += " 8 feb 2027."; }}],
          ["date-dotted", (d) => {{ d.timeline[7].en.detail += " 2027.02.08."; }}],
          ["date-mm-yyyy", (d) => {{ d.timeline[7].en.detail += " 02/2027."; }}],
          ["date-quarter-en", (d) => {{ d.timeline[7].en.detail += " first quarter of 2027."; }}],
          ["date-quarter-es", (d) => {{ d.timeline[7].es.detail += " primer trimestre de 2027."; }}],
          ["store-google-play", (d) => {{ d.glossary[0].en.summary += " On Google Play."; }}],
          ["store-mercadolibre", (d) => {{ d.glossary[0].es.summary += " En MercadoLibre."; }}],
          ["store-storytel", (d) => {{ d.glossary[0].en.summary += " On Storytel."; }}],
          ["kora-stepsister", (d) => {{ d.glossary[1].en.summary += " stepsister."; }}],
          ["kora-media-hermana", (d) => {{ d.glossary[1].es.summary += " media hermana."; }}],
          ["missing-epilogue-en", (d) => {{ d.glossary[6].en.summary += " no epilogue."; }}],
          ["missing-epilogue-es", (d) => {{ d.glossary[6].es.summary += " sin epílogo."; }}],
          ["hundred-chapters", (d) => {{ d.glossary[6].en.summary += " 100 chapters."; }}],
          ["positive-synthetic-narration-en", (d) => {{ d.glossary[0].en.summary += " Uses synthetic narration."; }}],
          ["positive-synthetic-narration-es", (d) => {{ d.glossary[0].es.summary += " Usa narración sintética."; }}],
          ["ai-generated-voice", (d) => {{ d.glossary[0].en.summary += " AI-generated voice."; }}],
          ["voz-sintetica", (d) => {{ d.glossary[0].es.summary += " voz sintética."; }}],
          ["investment-passive-income", (d) => {{ d.timeline[0].en.detail += " passive income."; }}],
          ["investment-equity", (d) => {{ d.timeline[0].en.detail += " equity stake."; }}],
          ["crypto-devnet-literary", (d) => {{ d.glossary[0].en.summary += " Solana Devnet."; }}],
          ["crypto-mainnet", (d) => {{ d.glossary[0].en.summary += " mainnet launch."; }}],
          ["missing-human-voice-en", (d) => {{ d.section.en.craftDisclosure = d.section.en.craftDisclosure.replace(/human voice/gi, "voice"); }}],
          ["missing-captions-en", (d) => {{ d.section.en.craftDisclosure = d.section.en.craftDisclosure.replace(/captions-only/gi, "silent"); }}],
          ["missing-voz-humana-es", (d) => {{ d.section.es.craftDisclosure = d.section.es.craftDisclosure.replace(/voz humana/gi, "voz"); }}],
          ["missing-subtitulos-es", (d) => {{ d.section.es.craftDisclosure = d.section.es.craftDisclosure.replace(/subtítulos/gi, "texto"); }}],
        ];
        for (const [label, mutate] of canonMutations) {{
          const m = cloneValid();
          mutate(m);
          assert.throws(() => H.validateUniverseGlossaryData(m), "Failed to reject Canon v7.1 drift: " + label);
        }}

        // 3. Built HTML extractor enforces EN/ES exact parity & fails closed on tampering
        const enHtml = fs.readFileSync({en_html_path!r}, "utf8");
        const esHtml = fs.readFileSync({es_html_path!r}, "utf8");
        const enExt = H.extractUniverseGlossaryTimeline(enHtml);
        const esExt = H.extractUniverseGlossaryTimeline(esHtml);
        assert.deepEqual(enExt.filterButtons, esExt.filterButtons);
        assert.deepEqual(enExt.glossaryEntries, esExt.glossaryEntries);
        assert.deepEqual(enExt.timelineItems, esExt.timelineItems);
        const hiddenMut = enHtml.replace('id="glossary-mileo-chen"', 'id="glossary-mileo-chen" hidden');
        assert.notEqual(hiddenMut, enHtml);
        assert.throws(() => H.extractUniverseGlossaryTimeline(hiddenMut));
        const onclickMut = enHtml.replace('id="canon-glossary-list"', 'id="canon-glossary-list" onclick="alert(1)"');
        assert.notEqual(onclickMut, enHtml);
        assert.throws(() => H.extractUniverseGlossaryTimeline(onclickMut));
        const scriptMut = enHtml.replace('id="canon-glossary-list" data-glossary-list>', 'id="canon-glossary-list" data-glossary-list><script>alert(1)</script>');
        assert.notEqual(scriptMut, enHtml);
        assert.throws(() => H.extractUniverseGlossaryTimeline(scriptMut));
        console.log("PARITY_AND_CANON_DRIFT_HARDENING_OK");
        """
        proc = subprocess.run(["node", "-e", node_probe], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(0, proc.returncode, f"Parity/Canon drift probe failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("PARITY_AND_CANON_DRIFT_HARDENING_OK", proc.stdout)

    def test_10_a11y_landmarks_no_js_and_print_dossier_hardening(self) -> None:
        """Regression tests for ARIA 1.2 named regions, live-region formatting, touch targets, forced-colors & print."""
        for lang, raw_html, doc in (("en", self.en_html, self.en_doc), ("es", self.es_html, self.es_doc)):
            # ARIA 1.2: panels using aria-labelledby declare role="region"
            self.assertIn('class="glossary-panel" role="region" aria-labelledby="canon-glossary-heading"', raw_html)
            self.assertIn('class="timeline-panel" role="region" aria-labelledby="canon-timeline-heading"', raw_html)
            # Live counter has role="status", aria-live="polite", aria-atomic="true", and no double period
            self.assertEqual("true", doc.live_counters[0].get("aria-atomic"))
            self.assertTrue(doc.live_texts and not doc.live_texts[0].endswith(".."), f"{lang}: double period in live text")

        with open(os.path.join(DIST_DIR, "assets", "css", "site.css"), encoding="utf-8") as fh:
            site_css = fh.read()
        with open(os.path.join(DIST_DIR, "assets", "css", "print-dossier.css"), encoding="utf-8") as fh:
            print_css = fh.read()

        for marker in (
            ".glossary-entry[hidden]",
            ".glossary-empty[hidden]",
            "min-height: 44px;",
            ".glossary-entry:target,",
            ".timeline-milestone:target",
            "background: Highlight;",
            "color: HighlightText;",
        ):
            self.assertIn(marker, site_css, f"site.css missing hardened a11y rule: {marker!r}")

        for marker in (
            "[data-glossary-filter-bar],",
            "[data-glossary-count],",
            "[data-glossary-empty],",
            ".timeline-milestone[hidden],",
            "[data-timeline-id][hidden],",
            ".glossary-timeline-layout,",
            ".glossary-craft-note,",
            ".glossary-panel-head,",
            ".timeline-panel-head,",
            "break-after: avoid;",
            "margin-left: 6pt !important;",
        ):
            self.assertIn(marker, print_css, f"print-dossier.css missing hardened print rule: {marker!r}")


if __name__ == "__main__":
    unittest.main()
