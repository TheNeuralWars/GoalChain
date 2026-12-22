"""Comprehensive unit, Canon v7.1, accessibility, security & print tests for the
Bilingual EN/ES Spoiler-Free 15-Chapter + Epilogue Companion Index on /book and /es/book.

Verifies:
  1. Canonical data source (src/data/chapter-guide.json & dist/data/chapter-guide.json):
     - Schema integrity, Official v7.1 edition, exact 15 chapters + 1 epilogue (16 entries),
       sequential numbering (1..16), deterministic IDs (ch-01..ch-15 + epilogue), and strict
       EN/ES key, focus_tags length, and order parity.
     - Zero prototype-pollution keys, zero volatile timestamp keys, zero control/ZWSP/bidi/homoglyphs.
  2. Canon v7.1, spoiler-free & literary brand-wall guardrails:
     - 15 chapters + epilogue / 15 capítulos + epílogo, Kora Vega as Mileo Chen's partner / pareja
       (NEVER sister / hermana / sibling / Kora Chen), 2027 only (zero exact dates), $0.99 / $3.99 USD,
       zero store names, zero crypto/Solana/devnet/token/NFT/wallet/investment terms,
       "Made with AI" craft disclosure & zero synthetic narration (human Nico voice / captions only).
     - Spanish copy passes scripts/editorial_suite/bilingual_parity.py forbidden rules,
       glossary lock, and neutral register checks.
  3. Built dist/book.html & dist/es/book.html (+ extensionless mirrors):
     - Semantic <section id="chapter-companion">, spoiler-free badge, act filter bar
       (<button type="button" data-chapter-act aria-pressed>), bookmark filter & clear controls,
       aria-live="polite" counter, and <ol class="chapter-companion-list"> with 16 visible <li> cards
       (id="companion-ch-01"..id="companion-epilogue"), focus tags, and bookmark toggle buttons.
     - Graceful no-JS fallback (all 16 entries visible without JS), WCAG 3.1.2 lang="en" on ES
       Made with AI, unique IDs, valid ARIA refs, sequential headings, zero inline JS/handlers.
  4. build.mjs fail-closed validation, XSS neutralization & cross-timezone determinism.
  5. Client-side chapter-guide.js hygiene (zero cookies, zero innerHTML/eval/network calls,
     strict 16-ID allowlist, prototype-pollution guards, localStorage error resilience, keyboard
     roving tabindex, and live EN/ES runtime execution in Node.js).
  6. Dark-theme site.css & @media print rules in print-dossier.css (hides filter/bookmark chrome,
     forces [hidden] chapter cards visible in print, break-inside: avoid on chapter cards).

Run:
  python3 -m unittest discover -s goalworld_site/tools/tests -p 'test_book_chapter_companion.py' -v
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
CONTROL_CHAR_RE = re.compile(r"[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F-\u009F]")
INVISIBLE_OR_BIDI_RE = re.compile(r"[\u00AD\u180E\u200B-\u200F\u2028\u2029\u202A-\u202E\u2060-\u206F\uFEFF]")
NON_LATIN_HOMOGLYPH_RE = re.compile(r"[\u0370-\u03FF\u0400-\u04FF\uFF01-\uFF5E]")

EXPECTED_IDS = [f"ch-{i:02d}" for i in range(1, 16)] + ["epilogue"]

FORBIDDEN_POLICY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "store-names",
        re.compile(
            r"\b(?:Amazon|Kindle|KDP|Kobo|Apple\s+Books|iBooks|Google\s+Play(?:\s+Books)?|"
            r"Barnes\s*(?:&|and)\s*Noble|B\s*&\s*N|Audible|IngramSpark|Draft2Digital|"
            r"Gumroad|Smashwords|Bookshop(?:\.org)?|Nook|Waterstones|Casa\s+del\s+Libro|"
            r"Buscalibre|Mercado\s+Libre)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "preorder-claims",
        re.compile(
            r"\b(?:pre[-\s]?orders?|pre[-\s]?ventas?|prerreservas?|available\s+(?:now|today)|"
            r"out\s+now|ya\s+disponible|disponible\s+(?:ya|ahora|hoy))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "exact-2027-date",
        re.compile(
            r"\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|"
            r"Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?|"
            r"spring|summer|fall|autumn|winter)\.?\s+(?:\d{1,2}(?:st|nd|rd|th)?,?\s+)?(?:of\s+)?2027\b"
            r"|\b(?:\d{1,2}\s+de\s+)?(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|"
            r"sep?tiembre|octubre|noviembre|diciembre|primavera|verano|oto[ñn]o|invierno)"
            r"(?:\s+de(?:l)?)?\s+2027\b"
            r"|\b2027[-/](?:0?[1-9]|1[0-2])\b"
            r"|\b(?:Q|T)[1-4]\s*(?:of\s+|de\s+)?2027\b",
            re.IGNORECASE,
        ),
    ),
    (
        "stale-release-year",
        re.compile(r"\b(?:releas(?:e|es|ing)|launch(?:es|ing)?|lanzamiento|estreno)[^.!?\n]{0,40}\b202[56]\b", re.IGNORECASE),
    ),
    (
        "kora-sister",
        re.compile(r"\b(?:sisters?|siblings?|hermanas?|hermanos?|hermanitas?)\b|\bKora\s+Chen\b", re.IGNORECASE),
    ),
    (
        "legacy-canon",
        re.compile(r"\bNeo[-\s]?Veridia\b|Voice\s+of\s+the\s+Void|Voz\s+del\s+Vac[ií]o|\bEli\s+Roth\b", re.IGNORECASE),
    ),
    (
        "wrong-chapters",
        re.compile(r"\b(?:[2-9]|1[0-4]|1[6-9]|[2-9]\d)[ \t]+(?:chapters?|cap[ií]tulos?)\b", re.IGNORECASE),
    ),
    (
        "wrong-pricing",
        re.compile(r"[€£]\s?\d+(?:[.,]\d{1,2})?|\$\s?(?!0\.99\b|3\.99\b)\d+(?:[.,]\d{1,3})?"),
    ),
    (
        "ai-voice",
        re.compile(
            r"\bAI\s+voices?\b|\bAI\s+voiceover\b|\bsynthetic\s+voice(?:over)?\b|\bElevenLabs\b|"
            r"\bvoces?\s+(?:de\s+|con\s+)?IA\b|\bTTS\b|text[-\s]to[-\s]speech|texto\s+a\s+voz",
            re.IGNORECASE,
        ),
    ),
    (
        "crypto-brand-wall",
        re.compile(
            r"\b(?:GoalChain|Solana|crypto(?:currenc(?:y|ies)|s)?|cripto(?:monedas?|activos?|s)?|"
            r"tokens?|wallets?|blockchain|web\s*3|on[-\s]?chain|smart\s+contracts?|NFTs?|"
            r"Matchday|Devnet|mainnet|memecoins?)\b|play\.goalworld\.fun",
            re.IGNORECASE,
        ),
    ),
    (
        "financial-investment",
        re.compile(
            r"\b(?:invest(?:ment|ors?|ing)?|inversi[oó]n(?:es)?|inversionistas?|"
            r"financial\s+returns?|revenue[-\s]?share|profit\s+share|dividend|yield|staking|"
            r"buybacks?|play[-\s]?to[-\s]?earn|ROI|airdrops?|DeFi|tokenomics)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "book1-spoilers",
        re.compile(
            r"Reconfigured\s+Renaissance\s+Protocol|\bFirst\s+Invitation\b|\bPrimera\s+Invitaci[oó]n\b|"
            r"emitter\s+petals\s+stood\s+wide\s+open|converted\s+ally|parasite\s+to\s+facilitator",
            re.IGNORECASE,
        ),
    ),
)


class ChapterCompanionInspector(HTMLParser):
    """Inspects #chapter-companion semantic markup, ARIA refs, headings, no-JS visibility & lang parts."""

    VOID_TAGS = frozenset(
        {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.html_lang: str | None = None
        self.script_tags: list[dict[str, str]] = []
        self.print_stylesheets: list[str] = []
        self.ids: list[str] = []
        self.aria_refs: list[tuple[str, str]] = []
        self.positive_tabindex: list[str] = []
        self.heading_levels: list[int] = []

        self.sections: list[dict[str, str]] = []
        self.spoiler_badges: list[str] = []
        self.act_buttons: list[dict[str, str]] = []
        self.bookmarked_only_buttons: list[dict[str, str]] = []
        self.clear_buttons: list[dict[str, str]] = []
        self.live_regions: list[dict[str, str]] = []
        self.live_texts: list[str] = []
        self.ordered_lists: list[dict[str, str]] = []
        self.cards: list[dict[str, Any]] = []
        self.bookmark_buttons: list[dict[str, str]] = []
        self.inline_handlers: list[str] = []
        self.inline_scripts: list[dict[str, str]] = []
        self.made_with_ai_langs: list[tuple[str, str]] = []

        self._in_section = False
        self._section_depth = 0
        self._lang_stack: list[tuple[str, str]] = []
        self._in_badge = False
        self._badge_buf: list[str] = []
        self._in_live = False
        self._live_buf: list[str] = []
        self._cur_card: dict[str, Any] | None = None
        self._card_depth = 0
        self._in_h3 = False
        self._h3_buf: list[str] = []
        self._in_hook = False
        self._hook_buf: list[str] = []
        self._in_tag = False
        self._tag_buf: list[str] = []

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
            meta = dict(a)
            meta["_has_defer"] = "true" if "defer" in raw_keys else "false"
            self.script_tags.append(meta)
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

        if tag == "section" and a.get("id") == "chapter-companion":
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

        classes = set(a.get("class", "").split())
        if "chapter-spoiler-badge" in classes:
            self._in_badge = True
            self._badge_buf = []
        if tag == "button" and "data-chapter-act" in raw_keys:
            self.act_buttons.append(a)
        if tag == "button" and "data-chapter-bookmarked-only" in raw_keys:
            self.bookmarked_only_buttons.append(a)
        if tag == "button" and "data-chapter-clear-bookmarks" in raw_keys:
            self.clear_buttons.append(a)
        if "data-chapter-status" in raw_keys:
            self.live_regions.append(a)
            self._in_live = True
            self._live_buf = []
        if tag == "ol" and "chapter-companion-list" in classes:
            self.ordered_lists.append(a)
        if tag == "button" and "data-chapter-bookmark" in raw_keys:
            self.bookmark_buttons.append(a)

        if tag == "li" and "data-chapter-id" in raw_keys:
            self._cur_card = {
                "id": a.get("id", ""),
                "chapter_id": a.get("data-chapter-id", ""),
                "act": a.get("data-chapter-act", ""),
                "kind": a.get("data-chapter-kind", ""),
                "number": a.get("data-chapter-number", ""),
                "hidden": "hidden" in raw_keys,
                "title": "",
                "hook": "",
                "focus_tags": [],
            }
            self._card_depth = 1
        elif self._cur_card is not None and not is_void:
            self._card_depth += 1
            if tag == "h3":
                self._in_h3 = True
                self._h3_buf = []
            elif tag == "p" and "chapter-card-hook" in classes:
                self._in_hook = True
                self._hook_buf = []
            elif tag == "li" and "chapter-focus-tag" in classes:
                self._in_tag = True
                self._tag_buf = []

    def handle_endtag(self, tag: str) -> None:
        is_void = tag in self.VOID_TAGS
        if not is_void:
            for i in range(len(self._lang_stack) - 1, -1, -1):
                if self._lang_stack[i][0] == tag:
                    del self._lang_stack[i:]
                    break

        if not self._in_section:
            return

        if self._in_badge and tag == "span":
            self._in_badge = False
            self.spoiler_badges.append(re.sub(r"\s+", " ", "".join(self._badge_buf)).strip())
        if self._in_live and tag in ("p", "span", "div"):
            self._in_live = False
            self.live_texts.append(re.sub(r"\s+", " ", "".join(self._live_buf)).strip())

        if self._cur_card is not None and not is_void:
            if tag == "h3" and self._in_h3:
                self._in_h3 = False
                self._cur_card["title"] = re.sub(r"\s+", " ", "".join(self._h3_buf)).strip()
            elif tag == "p" and self._in_hook:
                self._in_hook = False
                self._cur_card["hook"] = re.sub(r"\s+", " ", "".join(self._hook_buf)).strip()
            elif tag == "li" and self._in_tag:
                self._in_tag = False
                self._cur_card["focus_tags"].append(re.sub(r"\s+", " ", "".join(self._tag_buf)).strip())
            self._card_depth -= 1
            if self._card_depth <= 0:
                self.cards.append(self._cur_card)
                self._cur_card = None

        if not is_void:
            self._section_depth -= 1
            if self._section_depth <= 0:
                self._in_section = False

    def handle_data(self, data: str) -> None:
        if self._in_section and "made with ai" in data.lower() and self._lang_stack:
            self.made_with_ai_langs.append((self._lang_stack[-1][0], self._lang_stack[-1][1]))
        if self._in_badge:
            self._badge_buf.append(data)
        if self._in_live:
            self._live_buf.append(data)
        if self._in_h3:
            self._h3_buf.append(data)
        if self._in_hook:
            self._hook_buf.append(data)
        if self._in_tag:
            self._tag_buf.append(data)


def parse_companion_page(raw_html: str) -> ChapterCompanionInspector:
    ins = ChapterCompanionInspector()
    ins.feed(raw_html)
    ins.close()
    return ins


class TestBookChapterCompanion(unittest.TestCase):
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

        cls.src_json_path = os.path.join(SRC_DIR, "data", "chapter-guide.json")
        cls.dist_json_path = os.path.join(DIST_DIR, "data", "chapter-guide.json")
        cls.src_js_path = os.path.join(SRC_DIR, "assets", "js", "chapter-guide.js")
        cls.dist_js_path = os.path.join(DIST_DIR, "assets", "js", "chapter-guide.js")
        cls.en_path = os.path.join(DIST_DIR, "book.html")
        cls.en_mirror_path = os.path.join(DIST_DIR, "book", "index.html")
        cls.es_path = os.path.join(DIST_DIR, "es", "book.html")
        cls.es_mirror_path = os.path.join(DIST_DIR, "es", "book", "index.html")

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
        cls.en_doc = parse_companion_page(cls.en_html)
        cls.es_doc = parse_companion_page(cls.es_html)
        cls.glossary_canon = bp.load_glossary(GLOSSARY_PATH)

    def test_01_json_schema_exact_16_entries_and_en_es_parity(self) -> None:
        self.assertTrue(os.path.isfile(self.src_json_path))
        self.assertTrue(os.path.isfile(self.dist_json_path))
        self.assertEqual(self.src_json_bytes, self.dist_json_bytes, "dist/data/chapter-guide.json drifted from src")

        raw_text = self.src_json_bytes.decode("utf-8")
        self.assertIsNone(CONTROL_CHAR_RE.search(raw_text))
        self.assertIsNone(INVISIBLE_OR_BIDI_RE.search(raw_text))
        self.assertIsNone(NON_LATIN_HOMOGLYPH_RE.search(raw_text))

        self.assertEqual(
            {"schemaVersion", "canonVersion", "edition", "structure", "section", "acts", "entries"},
            set(self.data.keys()),
        )
        self.assertEqual("1.0.0", self.data["schemaVersion"])
        self.assertEqual("7.1", self.data["canonVersion"])
        self.assertEqual("Official v7.1", self.data["edition"])
        self.assertEqual({"chapters": 15, "epilogue": True, "total_entries": 16}, self.data["structure"])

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

        # Strict section EN/ES key & order parity
        self.assertEqual(["en", "es"], list(self.data["section"].keys()))
        self.assertEqual(list(self.data["section"]["en"].keys()), list(self.data["section"]["es"].keys()))
        for key in self.data["section"]["en"]:
            self.assertNotEqual(self.data["section"]["en"][key], self.data["section"]["es"][key])

        # Acts deterministic order: starts with "all", ends with "epilogue"
        acts = self.data["acts"]
        self.assertEqual("all", acts[0]["id"])
        self.assertEqual("epilogue", acts[-1]["id"])
        act_ids = [a["id"] for a in acts]
        self.assertEqual(len(act_ids), len(set(act_ids)))
        valid_entry_acts = set(act_ids) - {"all"}

        # Exactly 16 entries in strict canonical order (ch-01..ch-15 + epilogue)
        entries = self.data["entries"]
        self.assertEqual(16, len(entries))
        self.assertEqual(EXPECTED_IDS, [e["id"] for e in entries])

        used_acts: set[str] = set()
        seen_titles_en: set[str] = set()
        seen_titles_es: set[str] = set()
        for idx, entry in enumerate(entries):
            self.assertEqual({"id", "kind", "number", "act", "en", "es"}, set(entry.keys()))
            is_ep = idx == 15
            self.assertEqual("epilogue" if is_ep else "chapter", entry["kind"])
            self.assertEqual(idx + 1, entry["number"])
            self.assertEqual("epilogue" if is_ep else f"ch-{idx + 1:02d}", entry["id"])
            self.assertIn(entry["act"], valid_entry_acts)
            if is_ep:
                self.assertEqual("epilogue", entry["act"])
            else:
                self.assertNotEqual("epilogue", entry["act"])
            used_acts.add(entry["act"])

            # Strict EN/ES key order & focus_tags length parity
            self.assertEqual(list(entry["en"].keys()), list(entry["es"].keys()))
            self.assertEqual(["label", "title", "spoiler_free_hook", "focus_tags"], list(entry["en"].keys()))
            self.assertNotEqual(entry["en"]["label"], entry["es"]["label"])
            self.assertNotEqual(entry["en"]["title"], entry["es"]["title"])
            self.assertNotEqual(entry["en"]["spoiler_free_hook"], entry["es"]["spoiler_free_hook"])
            self.assertEqual(len(entry["en"]["focus_tags"]), len(entry["es"]["focus_tags"]))
            self.assertGreaterEqual(len(entry["en"]["focus_tags"]), 2)
            self.assertLessEqual(len(entry["en"]["focus_tags"]), 4)

            en_t = entry["en"]["title"].lower()
            es_t = entry["es"]["title"].lower()
            self.assertNotIn(en_t, seen_titles_en)
            self.assertNotIn(es_t, seen_titles_es)
            seen_titles_en.add(en_t)
            seen_titles_es.add(es_t)

        self.assertEqual(valid_entry_acts, used_acts, "Every non-all act must contain >= 1 entry")

    def test_02_canon_v7_1_spoiler_free_and_brand_wall_guardrails(self) -> None:
        en_parts = (
            list(self.data["section"]["en"].values())
            + [a["en"] for a in self.data["acts"]]
            + [e["en"][f] for e in self.data["entries"] for f in ("label", "title", "spoiler_free_hook")]
            + [t for e in self.data["entries"] for t in e["en"]["focus_tags"]]
        )
        es_parts = (
            list(self.data["section"]["es"].values())
            + [a["es"] for a in self.data["acts"]]
            + [e["es"][f] for e in self.data["entries"] for f in ("label", "title", "spoiler_free_hook")]
            + [t for e in self.data["entries"] for t in e["es"]["focus_tags"]]
        )
        en_blob = "\n".join(en_parts)
        es_blob = "\n".join(es_parts)

        for marker in (
            "15 chapters + epilogue",
            "2027",
            "$0.99",
            "$3.99",
            "Neo-Citania",
            "Mileo Chen",
            "Kora Vega",
            "Sierra Catalano",
            "Darius Thorne",
            "Owen Roth",
            "Emma Lockhart",
            "Protocol 23-R",
            "432 Hz",
            "528 Hz",
            "Made with AI",
            "zero synthetic narration",
        ):
            self.assertIn(marker, en_blob, f"EN chapter-guide.json missing Canon v7.1 marker: {marker!r}")
        self.assertRegex(en_blob, r"Kora\s+Vega[^.!?\n]{0,140}\bpartner\b|\bpartner\b[^.!?\n]{0,140}Kora\s+Vega")

        for marker in (
            "15 capítulos + epílogo",
            "2027",
            "$0.99",
            "$3.99",
            "Neo-Citania",
            "Mileo Chen",
            "Kora Vega",
            "Sierra Catalano",
            "Darius Thorne",
            "Owen Roth",
            "Emma Lockhart",
            "Protocolo 23-R",
            "432 Hz",
            "528 Hz",
            "Made with AI",
            "sin narración sintética",
        ):
            self.assertIn(marker, es_blob, f"ES chapter-guide.json missing Canon v7.1 marker: {marker!r}")
        self.assertRegex(es_blob, r"Kora\s+Vega[^.!?\n]{0,140}\bpareja\b|\bpareja\b[^.!?\n]{0,140}Kora\s+Vega")

        for label, blob in (("EN", en_blob), ("ES", es_blob)):
            folded = "".join(
                ch for ch in unicodedata.normalize("NFD", unicodedata.normalize("NFKC", blob))
                if unicodedata.category(ch) != "Mn"
            )
            for rule_name, rx in FORBIDDEN_POLICY_PATTERNS:
                self.assertNotRegex(blob, rx, f"{label} chapter-guide.json violated {rule_name}")
                self.assertNotRegex(folded, rx, f"{label} chapter-guide.json (folded) violated {rule_name}")

        # Spanish editorial parity check via scripts/editorial_suite/bilingual_parity.py
        es_parity_blob = "\n---\n".join(es_parts)
        self.assertEqual([], bp._check_forbidden_es_rules("chapter-guide.json(es)", es_parity_blob, self.glossary_canon))
        _, _, gloss_hits = bp._check_glossary_compliance("chapter-guide.json(es)", "", es_parity_blob, self.glossary_canon)
        self.assertEqual([], [h.to_dict() for h in gloss_hits])
        self.assertEqual(
            [],
            bp._check_register_consistency("chapter-guide.json(es)", es_parity_blob, self.glossary_canon, target_register="neutral"),
        )

        # Built EN & ES book pages pass check_banned_strings --strict
        self.assertEqual(0, cbs.main([self.en_path, "--strict"]))
        self.assertEqual(0, cbs.main([self.es_path, "--strict"]))

    def test_03_built_semantic_html_a11y_no_js_fallback_and_mirror_parity(self) -> None:
        self.assertEqual(self.en_bytes, self.en_mirror_bytes, "dist/book/index.html drifted from dist/book.html")
        self.assertEqual(self.es_bytes, self.es_mirror_bytes, "dist/es/book/index.html drifted from dist/es/book.html")

        expected_act_ids = [a["id"] for a in self.data["acts"]]
        expected_entry_acts = [e["act"] for e in self.data["entries"]]
        expected_entry_kinds = [e["kind"] for e in self.data["entries"]]
        expected_entry_nums = [str(e["number"]) for e in self.data["entries"]]

        for lang, doc in (("en", self.en_doc), ("es", self.es_doc)):
            self.assertEqual(lang, doc.html_lang)
            cg_scripts = [s for s in doc.script_tags if s.get("src") == "/assets/js/chapter-guide.js"]
            self.assertEqual(1, len(cg_scripts), f"{lang}: missing /assets/js/chapter-guide.js script tag")
            self.assertEqual("true", cg_scripts[0]["_has_defer"], f"{lang}: chapter-guide.js must load with defer")
            self.assertIn("/assets/css/print-dossier.css", doc.print_stylesheets)

            self.assertEqual(1, len(doc.sections), f"{lang}: expected 1 #chapter-companion section")
            self.assertEqual("v7.1", doc.sections[0].get("data-chapter-companion"))
            self.assertEqual(lang, doc.sections[0].get("data-chapter-lang"))
            self.assertEqual("chapter-companion-heading", doc.sections[0].get("aria-labelledby"))
            self.assertEqual(1, len(doc.spoiler_badges))
            self.assertTrue(doc.spoiler_badges[0])
            self.assertEqual([], doc.inline_handlers, f"{lang}: inline event handlers forbidden")
            self.assertEqual([], doc.inline_scripts, f"{lang}: inline <script> forbidden")

            # Act filter buttons
            self.assertEqual(expected_act_ids, [b.get("data-chapter-act") for b in doc.act_buttons])
            for idx, btn in enumerate(doc.act_buttons):
                self.assertEqual("button", btn.get("type"))
                self.assertEqual("true" if idx == 0 else "false", btn.get("aria-pressed"))
                self.assertEqual("chapter-companion-list", btn.get("aria-controls"))

            # Bookmarked-only toggle & Clear bookmarks controls
            self.assertEqual(1, len(doc.bookmarked_only_buttons))
            self.assertEqual("button", doc.bookmarked_only_buttons[0].get("type"))
            self.assertEqual("false", doc.bookmarked_only_buttons[0].get("aria-pressed"))
            self.assertEqual("chapter-companion-list", doc.bookmarked_only_buttons[0].get("aria-controls"))
            self.assertEqual(1, len(doc.clear_buttons))
            self.assertEqual("button", doc.clear_buttons[0].get("type"))

            # aria-live="polite" counter
            self.assertEqual(1, len(doc.live_regions))
            self.assertEqual("polite", doc.live_regions[0].get("aria-live"))
            self.assertEqual("status", doc.live_regions[0].get("role"))
            self.assertEqual("true", doc.live_regions[0].get("aria-atomic"))
            self.assertTrue(doc.live_texts and "16" in doc.live_texts[0])

            # Ordered list <ol class="chapter-companion-list"> with 16 visible <li> cards
            self.assertEqual(1, len(doc.ordered_lists))
            self.assertEqual(16, len(doc.cards))
            self.assertEqual(EXPECTED_IDS, [c["chapter_id"] for c in doc.cards])
            self.assertEqual([f"companion-{cid}" for cid in EXPECTED_IDS], [c["id"] for c in doc.cards])
            self.assertEqual(expected_entry_acts, [c["act"] for c in doc.cards])
            self.assertEqual(expected_entry_kinds, [c["kind"] for c in doc.cards])
            self.assertEqual(expected_entry_nums, [c["number"] for c in doc.cards])
            for idx, card in enumerate(doc.cards):
                self.assertFalse(card["hidden"], f"{lang}: card {card['id']} must be visible without JS")
                self.assertEqual(self.data["entries"][idx][lang]["title"], card["title"])
                self.assertEqual(self.data["entries"][idx][lang]["spoiler_free_hook"], card["hook"])
                self.assertEqual(self.data["entries"][idx][lang]["focus_tags"], card["focus_tags"])

            # 16 bookmark buttons
            self.assertEqual(EXPECTED_IDS, [b.get("data-chapter-bookmark") for b in doc.bookmark_buttons])
            for btn in doc.bookmark_buttons:
                self.assertEqual("button", btn.get("type"))
                self.assertEqual("false", btn.get("aria-pressed"))
                self.assertTrue(btn.get("aria-label", "").strip())

            # Global page a11y integrity (unique IDs, valid ARIA refs, zero positive tabindex, heading outline)
            id_set = set(doc.ids)
            self.assertEqual(len(doc.ids), len(id_set), f"{lang}: duplicate IDs found")
            self.assertEqual([], [r for r in doc.aria_refs if r[1] not in id_set], f"{lang}: broken ARIA refs")
            self.assertEqual([], doc.positive_tabindex, f"{lang}: positive tabindex forbidden")
            self.assertEqual(1, doc.heading_levels.count(1), f"{lang}: expected single <h1>")
            for prev, curr in zip(doc.heading_levels, doc.heading_levels[1:]):
                self.assertLessEqual(curr - prev, 1, f"{lang}: skipped heading level h{prev} -> h{curr}")

        # WCAG 3.1.2 Language of Parts on ES page: "Made with AI" inside #chapter-companion carries lang="en"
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
        const end = src.indexOf("function build()");
        assert.ok(start > 0 && end > start, "missing chapter companion helper block in build.mjs");
        const helperCode = src.slice(start, end);
        const fillImpl = (tpl, vars) => tpl.replace(/\\{{\\{{([A-Z_]+)\\}}\\}}/g, (all, key) => Object.hasOwn(vars, key) ? vars[key] : all);
        const H = new Function("existsSync", "readFileSync", "fill", "ORIGIN", helperCode + `
          return {{
            parseChapterGuideJsonSafe,
            validateChapterGuideData,
            loadAndValidateChapterGuide,
            renderBookChapterCompanionSection,
            prerenderBookChapterCompanion,
            extractBookChapterCompanion,
          }};
        `)(fs.existsSync, fs.readFileSync, fillImpl, "https://goalworld.fun");

        // 1. Real chapter-guide.json loads into null-prototype objects
        const valid = H.loadAndValidateChapterGuide({src_json_path!r});
        assert.equal(Object.getPrototypeOf(valid), null);
        assert.equal(Object.getPrototypeOf(valid.entries[0]), null);
        assert.equal(valid.entries.length, 16);

        // 2. Prototype-pollution rejection in parser
        for (const badKey of ["__proto__", "constructor", "prototype", "hasOwnProperty", "toString", "valueOf"]) {{
          assert.throws(() => H.parseChapterGuideJsonSafe(JSON.stringify({{ [badKey]: {{ pwn: 1 }} }})), /prototype/i);
        }}
        assert.equal(({{}}).pwn, undefined);

        const cloneValid = () => JSON.parse(fs.readFileSync({src_json_path!r}, "utf8"));

        // 3. Fail-closed schema, 15+epilogue ordering, parity, Canon v7.1 & spoiler mutations
        const mutations = [
          ["stray-root", (d) => {{ d.extra = 1; }}],
          ["volatile-root", (d) => {{ d.generatedAt = "2026-12-22"; }}],
          ["bad-edition", (d) => {{ d.edition = "Draft v7.0"; }}],
          ["bad-chapters-count", (d) => {{ d.structure.chapters = 14; }}],
          ["missing-epilogue-flag", (d) => {{ d.structure.epilogue = false; }}],
          ["bad-total-entries", (d) => {{ d.structure.total_entries = 15; }}],
          ["too-few-entries", (d) => {{ d.entries = d.entries.slice(0, 15); }}],
          ["too-many-entries", (d) => {{ d.entries.push({{ ...d.entries[14], id: "ch-16", number: 16 }}); }}],
          ["wrong-id-format", (d) => {{ d.entries[0].id = "ch-1"; }}],
          ["out-of-order-num", (d) => {{ d.entries[1].number = 3; }}],
          ["epilogue-as-chapter", (d) => {{ d.entries[15].kind = "chapter"; }}],
          ["chapter-as-epilogue", (d) => {{ d.entries[14].kind = "epilogue"; }}],
          ["act-out-of-order", (d) => {{ d.entries[1].act = "act-2"; }}],
          ["unused-act", (d) => {{ d.acts.splice(1, 0, {{ id: "act-0", en: "Act 0", es: "Acto 0" }}); }}],
          ["section-key-order-drift", (d) => {{ d.section.es = Object.fromEntries(Object.entries(d.section.es).reverse()); }}],
          ["entry-key-order-drift", (d) => {{
            const e = d.entries[0].es;
            d.entries[0].es = {{ focus_tags: e.focus_tags, label: e.label, title: e.title, spoiler_free_hook: e.spoiler_free_hook }};
          }}],
          ["focus-tags-len-mismatch", (d) => {{ d.entries[0].es.focus_tags.pop(); }}],
          ["untranslated-hook", (d) => {{ d.entries[0].es.spoiler_free_hook = d.entries[0].en.spoiler_free_hook; }}],
          ["dup-title-en", (d) => {{ d.entries[1].en.title = d.entries[0].en.title; }}],
          ["store-amazon", (d) => {{ d.entries[0].en.spoiler_free_hook += " Available on Amazon."; }}],
          ["store-kdp", (d) => {{ d.entries[0].es.spoiler_free_hook += " En KDP."; }}],
          ["exact-date-2027", (d) => {{ d.entries[15].en.spoiler_free_hook += " Launching February 8, 2027."; }}],
          ["kora-sister", (d) => {{ d.entries[1].en.spoiler_free_hook += " Kora Vega is Mileo's sister."; }}],
          ["kora-hermana", (d) => {{ d.entries[1].es.spoiler_free_hook += " Kora Vega es hermana de Mileo."; }}],
          ["wrong-chapters", (d) => {{ d.entries[0].en.spoiler_free_hook += " Contains 14 chapters."; }}],
          ["crypto-solana", (d) => {{ d.entries[0].en.spoiler_free_hook += " Powered by Solana NFT tokens."; }}],
          ["investment", (d) => {{ d.entries[0].en.spoiler_free_hook += " Offers revenue-share investment."; }}],
          ["ai-voice", (d) => {{ d.section.en.craftDisclosure += " Uses AI voiceover TTS."; }}],
          ["spoiler-first-invitation", (d) => {{ d.entries[15].en.spoiler_free_hook += " First Invitation arrives."; }}],
          ["spoiler-architect-ally", (d) => {{ d.entries[15].en.spoiler_free_hook += " The Architect becomes a quiet bridge."; }}],
          ["obf-zwsp", (d) => {{ d.entries[0].en.spoiler_free_hook += " A\\u200bmazon"; }}],
          ["obf-cyrillic", (d) => {{ d.entries[0].en.spoiler_free_hook += " \\u0410mazon"; }}],
          ["raw-script", (d) => {{ d.entries[0].en.spoiler_free_hook += " <script>alert(1)</script>"; }}],
        ];
        for (const [label, mutate] of mutations) {{
          const m = cloneValid();
          mutate(m);
          assert.throws(() => H.validateChapterGuideData(m), "Failed to reject mutation: " + label);
        }}

        // 4. XSS escaping proof on renderBookChapterCompanionSection
        const hostile = '</script><script>alert("xss")</script><img src=x onerror=alert(1)>&\\'\\u2028\\u2029';
        const fakeData = cloneValid();
        fakeData.section.en.heading = hostile;
        fakeData.entries[0].en.title = hostile;
        fakeData.entries[0].en.spoiler_free_hook = hostile;
        fakeData.entries[0].en.focus_tags[0] = hostile;
        const rendered = H.renderBookChapterCompanionSection(fakeData, "en");
        assert.ok(!rendered.includes("<script>alert"));
        assert.ok(!rendered.includes("<img src=x"));
        assert.ok(!rendered.includes("\\u2028") && !rendered.includes("\\u2029"));
        assert.ok(rendered.includes("&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;"));

        // 5. prerenderBookChapterCompanion & extractBookChapterCompanion fail closed
        assert.throws(() => H.prerenderBookChapterCompanion("<div>missing</div>", valid, "en", "book"));
        assert.throws(() => H.prerenderBookChapterCompanion("{{{{BOOK_CHAPTER_COMPANION_ES}}}}", valid, "en", "book"));
        const cleanHtml = H.renderBookChapterCompanionSection(valid, "en");
        const hiddenMut = cleanHtml.replace('id="companion-ch-01"', 'id="companion-ch-01" hidden');
        assert.throws(() => H.extractBookChapterCompanion(hiddenMut));
        const onclickMut = cleanHtml.replace('id="chapter-companion-list"', 'id="chapter-companion-list" onclick="alert(1)"');
        assert.throws(() => H.extractBookChapterCompanion(onclickMut));
        console.log("CHAPTER_COMPANION_BUILD_GUARDS_OK");
        """
        proc = subprocess.run(["node", "-e", node_probe], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(0, proc.returncode, f"Build guard probe failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("CHAPTER_COMPANION_BUILD_GUARDS_OK", proc.stdout)

        # Cross-timezone determinism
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
                self.assertEqual(self.en_bytes, fh.read(), f"dist/book.html drifted under TZ={tz}")
            with open(self.es_path, "rb") as fh:
                self.assertEqual(self.es_bytes, fh.read(), f"dist/es/book.html drifted under TZ={tz}")

    def test_05_client_js_hygiene_cookie_free_and_runtime_bookmarking_filtering(self) -> None:
        self.assertEqual(self.js_src, self.js_dist, "dist/assets/js/chapter-guide.js drifted from src")

        syn = subprocess.run(["node", "--check", self.src_js_path], capture_output=True, text=True, check=False)
        self.assertEqual(0, syn.returncode, f"node --check failed:\n{syn.stderr}")

        # Strictly cookie-free, zero XSS sinks, zero network calls, zero dynamic code execution
        for pat in (
            r"\bdocument\.cookie\b",
            r"\binnerHTML\b",
            r"\bouterHTML\b",
            r"\binsertAdjacentHTML\b",
            r"\bdocument\.write(?:ln)?\b",
            r"\beval\s*\(",
            r"\bnew\s+Function\b",
            r"\bFunction\s*\(",
            r"javascript:",
            r"\bset(?:Timeout|Interval)\s*\(\s*['\"`]",
            r"\bfetch\s*\(",
            r"\bXMLHttpRequest\b",
            r"\bsendBeacon\b",
            r"\bWebSocket\b",
        ):
            self.assertNotRegex(self.js_src, re.compile(pat), f"Unsafe JS pattern matched: {pat}")

        # Zero literary brand-wall leaks in JS
        self.assertNotRegex(
            self.js_src,
            re.compile(r"\b(?:GoalChain|Solana|crypto|tokens?|blockchain|web3|wallet|NFTs?|Matchday|Devnet)\b", re.IGNORECASE),
        )

        # Required safe primitives present
        for marker in (
            "localStorage",
            "try {",
            "catch",
            "Object.prototype.hasOwnProperty.call",
            "new Set",
            "textContent",
            "dataset",
            "aria-pressed",
            "hidden",
        ):
            self.assertIn(marker, self.js_src, f"chapter-guide.js missing defensive primitive: {marker!r}")

        # End-to-end runtime test in Node.js (EN & ES, bookmarks, act filters, storage resilience, proto guards)
        runtime_probe = f"""
        const assert = require("node:assert/strict");
        const mod = require({self.src_js_path!r});

        assert.equal(Object.isFrozen(mod), true);
        assert.equal(mod.CANONICAL_CHAPTER_IDS.length, 16);

        // 1. Allowlist + prototype-pollution rejection
        for (const validId of ["ch-01", "ch-09", "ch-15", "epilogue"]) {{
          assert.equal(mod.isCanonicalChapterId(validId), true);
        }}
        for (const badId of [
          "__proto__", "constructor", "prototype", "hasOwnProperty", "toString", "valueOf",
          "ch-00", "ch-16", "ch-1", "<script>alert(1)</script>", "../etc", "", null, undefined, 42, {{}}
        ]) {{
          assert.equal(mod.isCanonicalChapterId(badId), false, "Accepted invalid ID: " + String(badId));
        }}

        // 2. parseStoredBookmarks filters hostile/polluted/duplicate payloads safely
        const parsed = mod.parseStoredBookmarks(
          JSON.stringify(["epilogue", "__proto__", "constructor", "ch-03", "<script>", "ch-01", "ch-99", "ch-03"])
        );
        assert.deepEqual(Array.from(parsed), ["ch-01", "ch-03", "epilogue"]);
        assert.equal(mod.parseStoredBookmarks('{{"__proto__":{{"pwn":1}}}}').size, 0);
        assert.equal(mod.parseStoredBookmarks("not-json").size, 0);
        assert.equal(mod.parseStoredBookmarks("x".repeat(5000)).size, 0);
        assert.equal(({{}}).pwn, undefined);

        // 3. Minimal DOM + localStorage harness
        function makeEl(attrs, text, tagName) {{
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
          const children = [];
          return {{
            tagName: tagName || "DIV",
            dataset,
            hidden: map.hidden === "true",
            disabled: map.disabled === "true",
            textContent: text || "",
            focused: false,
            children,
            classList: {{
              add: (c) => classes.add(c),
              toggle: (c, on) => (on ? classes.add(c) : classes.delete(c)),
              contains: (c) => classes.has(c)
            }},
            getAttribute: (k) => (Object.prototype.hasOwnProperty.call(map, k) ? map[k] : null),
            setAttribute: (k, v) => {{ map[k] = String(v); }},
            removeAttribute: (k) => {{ delete map[k]; }},
            addEventListener: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
            dispatch: (ev, payload) => {{ (listeners[ev] || []).forEach((fn) => fn(payload || {{ preventDefault() {{}} }})); }},
            focus: function () {{ this.focused = true; }},
            querySelector: (sel) => children.find((c) => c._match === sel) || null
          }};
        }}

        function makeStorage(initial) {{
          const store = new Map(Object.entries(initial || {{}}));
          return {{
            getItem: (k) => (store.has(k) ? store.get(k) : null),
            setItem: (k, v) => {{ store.set(k, String(v)); }},
            removeItem: (k) => {{ store.delete(k); }},
            _store: store
          }};
        }}

        function buildDom(lang) {{
          const actBtns = [
            makeEl({{ "data-chapter-act": "all", "data-chapter-act-label": lang === "es" ? "Los 16" : "All 16", "aria-pressed": "true" }}, "All", "BUTTON"),
            makeEl({{ "data-chapter-act": "act-1", "data-chapter-act-label": lang === "es" ? "Acto I" : "Act I", "aria-pressed": "false" }}, "Act I", "BUTTON"),
            makeEl({{ "data-chapter-act": "epilogue", "data-chapter-act-label": lang === "es" ? "Epílogo" : "Epilogue", "aria-pressed": "false" }}, "Epilogue", "BUTTON"),
            makeEl({{ "data-chapter-act": "constructor", "data-chapter-act-label": "Bad", "aria-pressed": "false" }}, "Bad", "BUTTON")
          ];
          const cards = [
            makeEl({{ "data-chapter-id": "ch-01", "data-chapter-act": "act-1" }}, "Ch 1", "LI"),
            makeEl({{ "data-chapter-id": "ch-02", "data-chapter-act": "act-1" }}, "Ch 2", "LI"),
            makeEl({{ "data-chapter-id": "epilogue", "data-chapter-act": "epilogue" }}, "Ep", "LI")
          ];
          const bkBtns = ["ch-01", "ch-02", "epilogue"].map((cid) => {{
            const b = makeEl({{
              "data-chapter-bookmark": cid,
              "data-chapter-label": cid,
              "data-chapter-title": "Title " + cid,
              "aria-pressed": "false"
            }}, "", "BUTTON");
            const icon = makeEl({{}}, "\\u2606", "SPAN");
            icon._match = ".chapter-bookmark-icon";
            const lbl = makeEl({{}}, lang === "es" ? "Guardar" : "Bookmark", "SPAN");
            lbl._match = "[data-bookmark-btn-label]";
            b.children.push(icon, lbl);
            return b;
          }});
          const bkOnlyBtn = makeEl({{ "data-chapter-bookmarked-only": "", "aria-pressed": "false" }}, "Bookmarked only", "BUTTON");
          const bkCount = makeEl({{ "data-chapter-bookmark-count": "" }}, "0", "SPAN");
          const clearBtn = makeEl({{ "data-chapter-clear-bookmarks": "", disabled: "true" }}, "Clear", "BUTTON");
          const statusEl = makeEl({{ "data-chapter-status": "" }}, "", "P");
          const emptyEl = makeEl({{ "data-chapter-empty": "", hidden: "true" }}, "", "P");
          const sec = makeEl({{ "data-chapter-companion": "v7.1", "data-chapter-lang": lang }}, "", "SECTION");
          sec.querySelectorAll = (sel) => {{
            if (sel === "[data-chapter-act]") return actBtns.concat(cards);
            if (sel === "[data-chapter-id]") return cards;
            if (sel === "[data-chapter-bookmark]") return bkBtns;
            return [];
          }};
          sec.querySelector = (sel) => ({{
            "[data-chapter-bookmarked-only]": bkOnlyBtn,
            "[data-chapter-bookmark-count]": bkCount,
            "[data-chapter-clear-bookmarks]": clearBtn,
            "[data-chapter-status]": statusEl,
            "[data-chapter-empty]": emptyEl
          }}[sel] || null);
          return {{ sec, actBtns, cards, bkBtns, bkOnlyBtn, bkCount, clearBtn, statusEl, emptyEl }};
        }}

        // 4. EN hydration with pre-existing polluted localStorage + interactive flows
        const storage = makeStorage({{
          [mod.STORAGE_KEY]: JSON.stringify(["epilogue", "__proto__", "invalid-id", "ch-01"])
        }});
        const enDom = buildDom("en");
        const enCtrl = mod.mountChapterGuide(enDom.sec, {{ storage }});
        assert.ok(!enCtrl.getAllowedActs().includes("constructor"));
        assert.deepEqual(enCtrl.getBookmarks(), ["ch-01", "epilogue"]);
        assert.equal(enDom.bkBtns[0].getAttribute("aria-pressed"), "true");
        assert.equal(enDom.bkBtns[1].getAttribute("aria-pressed"), "false");
        assert.equal(enDom.bkBtns[2].getAttribute("aria-pressed"), "true");
        assert.equal(enDom.cards[0].classList.contains("is-bookmarked"), true);
        assert.equal(enDom.bkCount.textContent, "2");
        assert.equal(enDom.clearBtn.disabled, false);

        // Act filter -> act-1 hides epilogue
        enDom.actBtns[1].dispatch("click");
        assert.equal(enCtrl.getActiveAct(), "act-1");
        assert.equal(enDom.cards[0].hidden, false);
        assert.equal(enDom.cards[1].hidden, false);
        assert.equal(enDom.cards[2].hidden, true);

        // Bookmarked-only toggle inside act-1 -> only ch-01 visible
        enDom.bkOnlyBtn.dispatch("click");
        assert.equal(enCtrl.isBookmarkedOnly(), true);
        assert.equal(enDom.bkOnlyBtn.getAttribute("aria-pressed"), "true");
        assert.equal(enDom.cards[0].hidden, false);
        assert.equal(enDom.cards[1].hidden, true);
        assert.equal(enDom.cards[2].hidden, true);

        // Unbookmark ch-01 -> empty state becomes visible
        enDom.bkBtns[0].dispatch("click");
        assert.deepEqual(enCtrl.getBookmarks(), ["epilogue"]);
        assert.equal(enDom.emptyEl.hidden, false);
        assert.equal(storage.getItem(mod.STORAGE_KEY), JSON.stringify(["epilogue"]));

        // Keyboard Escape on act button resets both act filter & bookmarkedOnly
        enDom.actBtns[1].dispatch("keydown", {{ key: "Escape", preventDefault() {{}} }});
        assert.equal(enCtrl.getActiveAct(), "all");
        assert.equal(enCtrl.isBookmarkedOnly(), false);
        assert.equal(enDom.actBtns[0].focused, true);

        // Clear bookmarks empties localStorage and disables clear button
        enDom.clearBtn.dispatch("click");
        assert.deepEqual(enCtrl.getBookmarks(), []);
        assert.equal(storage.getItem(mod.STORAGE_KEY), null);
        assert.equal(enDom.clearBtn.disabled, true);
        assert.ok(enDom.statusEl.textContent.includes("Cleared all local reading bookmarks"));

        // 5. ES flow with throwing localStorage (private browsing SecurityError) never throws
        const throwingStorage = {{
          getItem: () => {{ throw new Error("SecurityError"); }},
          setItem: () => {{ throw new Error("QuotaExceededError"); }},
          removeItem: () => {{ throw new Error("SecurityError"); }}
        }};
        const esDom = buildDom("es");
        const esCtrl = mod.mountChapterGuide(esDom.sec, {{ storage: throwingStorage }});
        assert.deepEqual(esCtrl.getBookmarks(), []);
        esDom.bkBtns[1].dispatch("click");
        assert.deepEqual(esCtrl.getBookmarks(), ["ch-02"]);
        assert.equal(esDom.bkBtns[1].getAttribute("aria-pressed"), "true");
        assert.ok(esDom.statusEl.textContent.includes("Mostrando 3 de 3"));
        console.log("CHAPTER_GUIDE_RUNTIME_OK");
        """
        proc = subprocess.run(["node", "-e", runtime_probe], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(0, proc.returncode, f"JS runtime probe failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("CHAPTER_GUIDE_RUNTIME_OK", proc.stdout)

    def test_06_dark_theme_css_and_print_dossier_rules(self) -> None:
        with open(os.path.join(DIST_DIR, "assets", "css", "site.css"), encoding="utf-8") as fh:
            site_css = fh.read()
        with open(os.path.join(DIST_DIR, "assets", "css", "print-dossier.css"), encoding="utf-8") as fh:
            print_css = fh.read()

        self.assertEqual(site_css.count("{"), site_css.count("}"), "Unbalanced braces in site.css")
        self.assertEqual(print_css.count("{"), print_css.count("}"), "Unbalanced braces in print-dossier.css")

        for marker in (
            ".chapter-companion-section",
            ".chapter-spoiler-badge",
            ".chapter-act-btn",
            ".chapter-bookmark-btn",
            ".chapter-companion-list",
            ".chapter-card",
            ".chapter-card[hidden]",
            ".chapter-card.is-bookmarked",
            ".chapter-focus-tags",
            "min-height: 44px;",
        ):
            self.assertIn(marker, site_css, f"site.css missing chapter companion rule: {marker!r}")

        for print_marker in (
            ".chapter-companion-controls,",
            ".chapter-filter-row,",
            ".chapter-act-group-wrap,",
            ".chapter-act-filter-bar,",
            "[data-chapter-act-bar],",
            ".chapter-bookmark-controls,",
            ".chapter-bookmark-filter-btn,",
            "[data-chapter-bookmarked-only],",
            ".chapter-clear-bookmarks-btn,",
            "[data-chapter-clear-bookmarks],",
            ".chapter-bookmark-btn,",
            "[data-chapter-bookmark],",
            ".chapter-companion-status,",
            "[data-chapter-status],",
            ".chapter-companion-empty,",
            "[data-chapter-empty],",
            ".chapter-card[hidden],",
            "[data-chapter-id][hidden],",
            ".chapter-companion-list,",
            ".chapter-card,",
            ".chapter-card.is-bookmarked {",
            "break-inside: avoid;",
        ):
            self.assertIn(print_marker, print_css, f"print-dossier.css missing print rule: {print_marker!r}")

    def test_07_xss_html_and_script_closing_escaping_hardening(self) -> None:
        # 1. Every embedded JSON-LD block in dist/book.html and dist/es/book.html must contain zero
        #    unescaped HTML/script-closing characters (<, >, &, ', U+2028, U+2029, </script, <!--, -->)
        ld_re = re.compile(r'<script\s+type="application/ld\+json">([\s\S]*?)</script>', re.IGNORECASE)
        unsafe_json_re = re.compile(r"[<>&'\u2028\u2029]|</script|<!--|-->", re.IGNORECASE)
        for rel_label, html_text, min_blocks in (
            ("dist/book.html", self.en_html, 3),
            ("dist/es/book.html", self.es_html, 2),
        ):
            blocks = ld_re.findall(html_text)
            self.assertGreaterEqual(len(blocks), min_blocks, f"{rel_label}: expected >= {min_blocks} JSON-LD blocks")
            for idx, payload in enumerate(blocks):
                self.assertNotRegex(
                    payload,
                    unsafe_json_re,
                    f"{rel_label} JSON-LD block #{idx} leaked unescaped HTML/script-closing syntax",
                )
                parsed = json.loads(payload)
                self.assertIsInstance(parsed, dict)

        # 2. Probe build.mjs escapeHtml, escapeGlossaryHtml, safeJsonForScript, validator, renderer & extractor
        build_mjs_path = os.path.join(SITE_DIR, "build.mjs")
        src_json_path = self.src_json_path
        xss_probe = f"""
        const assert = require("node:assert/strict");
        const fs = require("node:fs");
        const src = fs.readFileSync({build_mjs_path!r}, "utf8");
        const start = src.indexOf("function safeJsonForScript(");
        const end = src.indexOf("function build()");
        assert.ok(start > 0 && end > start);
        const helperCode = src.slice(start, end);
        const fillImpl = (tpl, vars) => tpl.replace(/\\{{\\{{([A-Z_]+)\\}}\\}}/g, (all, key) => Object.hasOwn(vars, key) ? vars[key] : all);
        const H = new Function("existsSync", "readFileSync", "fill", "ORIGIN", helperCode + `
          return {{
            escapeHtml,
            escapeGlossaryHtml,
            safeJsonForScript,
            validateChapterGuideData,
            renderBookChapterCompanionSection,
            extractBookChapterCompanion,
          }};
        `)(fs.existsSync, fs.readFileSync, fillImpl, "https://goalworld.fun");

        const hostile = '</ScRiPt><!--comment--><img src=x onerror=alert(1)>&"\\'\\u2028\\u2029Made with AI';
        const escHtml = H.escapeHtml(hostile);
        for (const ch of ["<", ">", '"', "'", "\\u2028", "\\u2029"]) {{
          assert.ok(!escHtml.includes(ch), "escapeHtml leaked raw char: " + JSON.stringify(ch));
        }}
        assert.ok(escHtml.includes("&lt;/ScRiPt&gt;&lt;!--comment--&gt;"));
        assert.ok(escHtml.includes("&#x2028;&#x2029;"));

        const esWrapped = H.escapeGlossaryHtml(hostile, "es");
        assert.ok(esWrapped.includes('<span lang="en">Made with AI</span>'));
        assert.ok(!esWrapped.includes("<img src=x"));
        assert.ok(!esWrapped.includes("</ScRiPt>"));

        const escJson = H.safeJsonForScript({{ payload: hostile }});
        assert.ok(!/[<>&'\\u2028\\u2029]|<\\/script|<!--|-->/i.test(escJson));
        assert.equal(JSON.parse(escJson).payload, hostile);

        const cloneValid = () => JSON.parse(fs.readFileSync({src_json_path!r}, "utf8"));

        // Direct renderer defense-in-depth escapes hostile strings across titles, arcs, hooks, tags & attributes
        for (const lang of ["en", "es"]) {{
          const fakeData = cloneValid();
          fakeData.section[lang].kicker = hostile;
          fakeData.section[lang].badge = hostile;
          fakeData.section[lang].heading = hostile;
          fakeData.section[lang].lead = hostile;
          fakeData.section[lang].bookmarksOnlyLabel = hostile;
          fakeData.acts[1][lang] = hostile;
          fakeData.entries[0][lang].title = hostile;
          fakeData.entries[0][lang].spoiler_free_hook = hostile;
          fakeData.entries[0][lang].focus_tags[0] = hostile;
          const html = H.renderBookChapterCompanionSection(fakeData, lang);
          assert.ok(!html.includes("</ScRiPt>"), lang + ": leaked </ScRiPt>");
          assert.ok(!html.includes("<!--comment-->"), lang + ": leaked HTML comment");
          assert.ok(!html.includes("<img src=x"), lang + ": leaked raw <img>");
          assert.ok(!html.includes("\\u2028") && !html.includes("\\u2029"), lang + ": leaked LS/PS");
          assert.ok(html.includes("&lt;/ScRiPt&gt;&lt;!--comment--&gt;"));
          if (lang === "es") {{
            assert.ok(html.includes('<span lang="en">Made with AI</span>'));
          }}
        }}

        // Direct renderer fails closed on malformed/missing localized fields
        const badMissingTitle = cloneValid();
        badMissingTitle.entries[0].en.title = "";
        assert.throws(() => H.renderBookChapterCompanionSection(badMissingTitle, "en"), /missing\\/empty/i);
        const badMissingTags = cloneValid();
        badMissingTags.entries[0].es.focus_tags = "not-an-array";
        assert.throws(() => H.renderBookChapterCompanionSection(badMissingTags, "es"), /focus_tags/i);
        const badTagElement = cloneValid();
        badTagElement.entries[0].en.focus_tags[1] = 12345;
        assert.throws(() => H.renderBookChapterCompanionSection(badTagElement, "en"), /focus_tags/i);

        // Validator rejects raw angle brackets, script-closing, comments, javascript:/vbscript:/data:text/html & handlers
        const hostilePayloads = [
          "<script>alert(1)</script>",
          "</script><script>alert(1)</script>",
          "<!-- hidden comment -->",
          "<img src=x>",
          "<svg onload=alert(1)>",
          "javascript:alert(1)",
          "vbscript:msgbox(1)",
          "data:text/html,<b>hi</b>",
          "click onclick=alert(1)",
          "line\\u2028break",
          "para\\u2029break",
        ];
        for (const bad of hostilePayloads) {{
          const m = cloneValid();
          m.entries[0].en.spoiler_free_hook = "Clean intro " + bad;
          assert.throws(() => H.validateChapterGuideData(m), "Validator failed to reject: " + bad);
        }}

        // Extractor fails closed on injected comment, javascript:, or missing aria-live
        const cleanHtml = H.renderBookChapterCompanionSection(cloneValid(), "en");
        assert.throws(() => H.extractBookChapterCompanion(cleanHtml.replace("</ol>", "<!-- x --></ol>")), /comment/i);
        assert.throws(() => H.extractBookChapterCompanion(cleanHtml.replace("</ol>", "javascript:void(0)</ol>")), /URI/i);
        assert.throws(() => H.extractBookChapterCompanion(cleanHtml.replace('aria-live="polite"', '')), /status region/i);
        console.log("CHAPTER_XSS_ESCAPING_HARDENING_OK");
        """
        proc = subprocess.run(["node", "-e", xss_probe], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(0, proc.returncode, f"XSS hardening probe failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("CHAPTER_XSS_ESCAPING_HARDENING_OK", proc.stdout)

    def test_08_prototype_pollution_storage_resilience_and_url_fallback(self) -> None:
        build_mjs_path = os.path.join(SITE_DIR, "build.mjs")
        src_json_path = self.src_json_path
        resilience_probe = f"""
        const assert = require("node:assert/strict");
        const fs = require("node:fs");
        const mod = require({self.src_js_path!r});

        // A. Build-time parser, validator & renderer reject prototype-pollution & unknown keys
        const buildSrc = fs.readFileSync({build_mjs_path!r}, "utf8");
        const start = buildSrc.indexOf("function safeJsonForScript(");
        const end = buildSrc.indexOf("function build()");
        const helperCode = buildSrc.slice(start, end);
        const fillImpl = (tpl, vars) => tpl.replace(/\\{{\\{{([A-Z_]+)\\}}\\}}/g, (all, key) => Object.hasOwn(vars, key) ? vars[key] : all);
        const H = new Function("existsSync", "readFileSync", "fill", "ORIGIN", helperCode + `
          return {{
            parseChapterGuideJsonSafe,
            validateChapterGuideData,
            renderBookChapterCompanionSection,
          }};
        `)(fs.existsSync, fs.readFileSync, fillImpl, "https://goalworld.fun");

        const cloneValid = () => JSON.parse(fs.readFileSync({src_json_path!r}, "utf8"));
        const protoKeys = [
          "__proto__", "__PROTO__", "constructor", "Constructor", "prototype",
          "hasOwnProperty", "toString", "valueOf", "isPrototypeOf"
        ];
        for (const key of protoKeys) {{
          assert.throws(() => H.parseChapterGuideJsonSafe(JSON.stringify({{ [key]: {{ pwn: 1 }} }})), /prototype/i);
          const badAct = cloneValid();
          badAct.acts[1].id = key;
          assert.throws(() => H.validateChapterGuideData(badAct));
          assert.throws(() => H.renderBookChapterCompanionSection(badAct, "en"));
          const badEntry = cloneValid();
          badEntry.entries[0].id = key;
          assert.throws(() => H.validateChapterGuideData(badEntry));
          assert.throws(() => H.renderBookChapterCompanionSection(badEntry, "en"));
        }}
        assert.equal(({{}}).pwn, undefined);

        // B. Client-side key allowlists, corrupted/oversized/wrong-type/polluted storage parsing
        for (const key of protoKeys) {{
          assert.equal(mod.isSafeKey(key), false, "isSafeKey accepted: " + key);
          assert.equal(mod.isCanonicalChapterId(key), false, "isCanonicalChapterId accepted: " + key);
          assert.equal(mod.normalizeAct(key), "all");
        }}
        for (const badPayload of [
          "",
          "   ",
          "not-json",
          "{{bad",
          "null",
          "true",
          "123",
          '"ch-01"',
          '{{"ch-01":true}}',
          '{{"__proto__":{{"polluted":true}}}}',
          '[{{"__proto__":{{"polluted":true}}}}]',
          "[" + '"ch-01",'.repeat(500) + '"ch-02"]',
          "x".repeat(50000),
          null,
          undefined,
          42,
          {{}},
          Object.create(null),
        ]) {{
          const s = mod.parseStoredBookmarks(badPayload);
          assert.equal(s.size, 0, "Corrupted/oversized payload should yield empty Set: " + typeof badPayload);
        }}
        assert.equal(({{}}).polluted, undefined);

        // Mixed valid + case-variant proto keys + unknown IDs -> only canonical IDs in canonical order
        const sanitized = mod.parseStoredBookmarks(
          JSON.stringify(["epilogue", "__PROTO__", "Constructor", "hasOwnProperty", "toString", "valueOf", "ch-99", "ch-00", "ch-05", 123, null, "ch-02", "ch-05"])
        );
        assert.deepEqual(Array.from(sanitized), ["ch-02", "ch-05", "epilogue"]);

        // C. URL query/hash act filter & chapter anchor parsing + hostile fallback to "all"
        const allowed = new Set(["all", "act-1", "act-2", "act-3", "epilogue"]);
        assert.equal(mod.parseUrlActFilter("?act=act-2", "", allowed).act, "act-2");
        assert.equal(mod.parseUrlActFilter("?chapter-act=epilogue", "", allowed).act, "epilogue");
        assert.equal(mod.parseUrlActFilter("?chapter-filter=act-1", "", allowed).act, "act-1");
        assert.equal(mod.parseUrlActFilter("", "#act=act-3", allowed).act, "act-3");
        assert.equal(mod.parseUrlActFilter("", "#chapter-companion?act=act-2", allowed).act, "act-2");
        assert.equal(mod.parseUrlActFilter("", "#companion-ch-09", allowed).chapterAnchorId, "ch-09");
        assert.equal(mod.parseUrlActFilter("", "#companion-epilogue", allowed).chapterAnchorId, "epilogue");
        assert.equal(mod.parseUrlActFilter("", "#companion-__proto__", allowed).chapterAnchorId, "");
        assert.equal(mod.parseUrlActFilter("", "#companion-ch-99", allowed).chapterAnchorId, "");

        const hostileUrls = [
          ["?act=__proto__", ""],
          ["?act=constructor", ""],
          ["?act=prototype", ""],
          ["?act=hasOwnProperty", ""],
          ["?act=toString", ""],
          ["?act=valueOf", ""],
          ["?act=<script>alert(1)</script>", ""],
          ["?act=unknown-act", ""],
          ["?chapter-act=%E0%A4%A", ""],
          ["", "#act=__proto__"],
          ["", "#chapter-companion?chapter-filter=constructor"],
          ["?act=" + "a".repeat(2000), ""],
        ];
        for (const [sStr, hStr] of hostileUrls) {{
          const res = mod.parseUrlActFilter(sStr, hStr, allowed);
          assert.equal(res.act, "all", "Hostile URL did not fall back to all: " + sStr + hStr);
          assert.equal(res.valid, false);
        }}

        // Dollar-sign replacement safety in status and aria templates
        const dollarStatus = mod.formatStatusText({{
          lang: "en",
          visible: 5,
          total: 16,
          bookmarked: 1,
          act: "act-1",
          actLabel: "$$ $& $' Act I",
          bookmarkedOnly: false
        }});
        assert.ok(dollarStatus.includes("($$ $& $' Act I)"));
        const dollarAria = mod.formatBookmarkAria("Bookmark {{label}}: {{title}}", "Chapter 1", "$$ $& $' Title");
        assert.equal(dollarAria, "Bookmark Chapter 1: $$ $& $' Title");

        // D. DOM harness testing disabled storage (SecurityError on getter), QuotaExceededError,
        //    removeItem fallback, storage-event non-wiping, URL hydration & chapter anchor reveal
        function makeEl(attrs, text, tagName) {{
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
          const children = [];
          return {{
            tagName: tagName || "DIV",
            dataset,
            hidden: map.hidden === "true",
            disabled: map.disabled === "true",
            textContent: text || "",
            focused: false,
            children,
            classList: {{
              add: (c) => classes.add(c),
              toggle: (c, on) => (on ? classes.add(c) : classes.delete(c)),
              contains: (c) => classes.has(c)
            }},
            getAttribute: (k) => (Object.prototype.hasOwnProperty.call(map, k) ? map[k] : null),
            setAttribute: (k, v) => {{ map[k] = String(v); }},
            removeAttribute: (k) => {{ delete map[k]; }},
            addEventListener: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
            dispatch: (ev, payload) => {{ (listeners[ev] || []).forEach((fn) => fn(payload || {{ preventDefault() {{}} }})); }},
            focus: function () {{ this.focused = true; }},
            querySelector: (sel) => children.find((c) => c._match === sel) || null
          }};
        }}

        function buildDom(lang) {{
          const actBtns = [
            makeEl({{ "data-chapter-act": "all", "data-chapter-act-label": "All 16", "aria-pressed": "true" }}, "All 16", "BUTTON"),
            makeEl({{ "data-chapter-act": "act-1", "data-chapter-act-label": "Act I", "aria-pressed": "false" }}, "Act I", "BUTTON"),
            makeEl({{ "data-chapter-act": "epilogue", "data-chapter-act-label": "Epilogue", "aria-pressed": "false" }}, "Epilogue", "BUTTON")
          ];
          const cards = [
            makeEl({{ "data-chapter-id": "ch-01", "data-chapter-act": "act-1" }}, "Ch 1", "LI"),
            makeEl({{ "data-chapter-id": "ch-02", "data-chapter-act": "act-1" }}, "Ch 2", "LI"),
            makeEl({{ "data-chapter-id": "epilogue", "data-chapter-act": "epilogue" }}, "Ep", "LI")
          ];
          const bkBtns = ["ch-01", "ch-02", "epilogue"].map((cid) => {{
            const b = makeEl({{
              "data-chapter-bookmark": cid,
              "data-chapter-label": cid,
              "data-chapter-title": "Title " + cid,
              "aria-pressed": "false"
            }}, "", "BUTTON");
            return b;
          }});
          const bkOnlyBtn = makeEl({{ "data-chapter-bookmarked-only": "", "data-bookmarks-only-label": "Bookmarked only", "aria-pressed": "false" }}, "Bookmarked only", "BUTTON");
          const bkCount = makeEl({{ "data-chapter-bookmark-count": "" }}, "0", "SPAN");
          const clearBtn = makeEl({{ "data-chapter-clear-bookmarks": "", disabled: "true" }}, "Clear", "BUTTON");
          const statusEl = makeEl({{ "data-chapter-status": "" }}, "", "P");
          const emptyEl = makeEl({{ "data-chapter-empty": "", hidden: "true" }}, "", "P");
          const sec = makeEl({{ "data-chapter-companion": "v7.1", "data-chapter-lang": lang }}, "", "SECTION");
          sec.querySelectorAll = (sel) => {{
            if (sel === "[data-chapter-act]") return actBtns.concat(cards);
            if (sel === "[data-chapter-id]") return cards;
            if (sel === "[data-chapter-bookmark]") return bkBtns;
            return [];
          }};
          sec.querySelector = (sel) => ({{
            "[data-chapter-bookmarked-only]": bkOnlyBtn,
            "[data-chapter-bookmark-count]": bkCount,
            "[data-chapter-clear-bookmarks]": clearBtn,
            "[data-chapter-status]": statusEl,
            "[data-chapter-empty]": emptyEl
          }}[sel] || null);
          return {{ sec, actBtns, cards, bkBtns, bkOnlyBtn, bkCount, clearBtn, statusEl, emptyEl }};
        }}

        // 1) Restricted Proxy storage throwing SecurityError even on .getItem property access
        const restrictedStorage = Object.defineProperties({{}}, {{
          getItem: {{ get() {{ throw new Error("SecurityError: storage disabled"); }} }},
          setItem: {{ get() {{ throw new Error("SecurityError: storage disabled"); }} }},
          removeItem: {{ get() {{ throw new Error("SecurityError: storage disabled"); }} }}
        }});
        const d1 = buildDom("en");
        const c1 = mod.mountChapterGuide(d1.sec, {{ storage: restrictedStorage, location: {{ search: "?act=__proto__", hash: "" }} }});
        assert.equal(c1.getActiveAct(), "all");
        assert.equal(d1.cards.filter((c) => !c.hidden).length, 3);
        assert.equal(c1.toggleBookmark("ch-01"), true);
        assert.deepEqual(c1.getBookmarks(), ["ch-01"]);

        // 2) QuotaExceededError on setItem + removeItem throwing falls back to setItem("[]") when available
        let storedVal = null;
        const removeFailingStorage = {{
          getItem: () => storedVal,
          setItem: (_k, v) => {{ storedVal = v; }},
          removeItem: () => {{ throw new Error("SecurityError: removeItem blocked"); }}
        }};
        const d2 = buildDom("en");
        const c2 = mod.mountChapterGuide(d2.sec, {{ storage: removeFailingStorage, location: {{ search: "?act=act-1", hash: "" }} }});
        assert.equal(c2.getActiveAct(), "act-1");
        assert.equal(d2.cards[2].hidden, true);
        c2.toggleBookmark("ch-01");
        assert.equal(storedVal, '["ch-01"]');
        c2.clearBookmarks();
        assert.equal(storedVal, "[]");
        assert.deepEqual(c2.getBookmarks(), []);

        // 3) URL anchor #companion-epilogue clears incompatible act filter AND bookmarkedOnly filter
        c2.setAct("act-1");
        c2.toggleBookmark("ch-01");
        c2.setBookmarkedOnly(true);
        assert.equal(d2.cards[2].hidden, true);
        c2.applyUrlFilter("", "#companion-epilogue");
        assert.equal(c2.getActiveAct(), "all");
        assert.equal(c2.isBookmarkedOnly(), false);
        assert.equal(d2.cards[2].hidden, false);

        // 4) QuotaExceededError never breaks UI state
        const quotaStorage = {{
          getItem: () => "CORRUPTED{{{{" ,
          setItem: () => {{ const e = new Error("Quota exceeded"); e.name = "QuotaExceededError"; throw e; }},
          removeItem: () => {{ throw new Error("QuotaExceededError"); }}
        }};
        const d3 = buildDom("es");
        const c3 = mod.mountChapterGuide(d3.sec, {{ storage: quotaStorage, location: {{ search: "?act=invalid", hash: "" }} }});
        assert.equal(c3.getActiveAct(), "all");
        assert.deepEqual(c3.getBookmarks(), []);
        c3.toggleBookmark("epilogue");
        assert.deepEqual(c3.getBookmarks(), ["epilogue"]);
        assert.equal(d3.bkBtns[2].getAttribute("aria-pressed"), "true");
        assert.equal(d3.bkCount.textContent, "1");
        assert.equal(d3.bkOnlyBtn.getAttribute("aria-label"), "Bookmarked only (1)");

        // 5) Real window.localStorage throwing SecurityError on getter (opts.storage omitted)
        const prevWindow = globalThis.window;
        try {{
          const winListeners = {{}};
          const blockedWin = {{
            location: {{ search: "?act=constructor", hash: "" }},
            addEventListener: (ev, fn) => {{ (winListeners[ev] = winListeners[ev] || []).push(fn); }}
          }};
          Object.defineProperty(blockedWin, "localStorage", {{
            get() {{ const e = new Error("Access denied"); e.name = "SecurityError"; throw e; }}
          }});
          globalThis.window = blockedWin;
          const d4 = buildDom("en");
          const c4 = mod.mountChapterGuide(d4.sec);
          assert.equal(c4.getActiveAct(), "all");
          assert.deepEqual(c4.getBookmarks(), []);
          assert.equal(c4.toggleBookmark("ch-01"), true);
          assert.deepEqual(c4.getBookmarks(), ["ch-01"]);
          assert.equal((winListeners["storage"] || []).length, 0, "storage listener must not attach when localStorage is blocked");

          // 6) Cross-tab storage event throwing SecurityError must NOT wipe in-memory bookmarks
          let failLater = false;
          const flakyListeners = {{}};
          const flakyWin = {{
            location: {{ search: "", hash: "" }},
            localStorage: {{
              getItem: () => {{ if (failLater) throw new Error("SecurityError"); return '["ch-01"]'; }},
              setItem: () => {{}},
              removeItem: () => {{}}
            }},
            addEventListener: (ev, fn) => {{ (flakyListeners[ev] = flakyListeners[ev] || []).push(fn); }}
          }};
          globalThis.window = flakyWin;
          const d5 = buildDom("en");
          const c5 = mod.mountChapterGuide(d5.sec);
          assert.deepEqual(c5.getBookmarks(), ["ch-01"]);
          failLater = true;
          (flakyListeners["storage"] || []).forEach((fn) => fn({{ key: mod.STORAGE_KEY }}));
          assert.deepEqual(c5.getBookmarks(), ["ch-01"]);
        }} finally {{
          if (prevWindow === undefined) {{
            delete globalThis.window;
          }} else {{
            globalThis.window = prevWindow;
          }}
        }}

        console.log("CHAPTER_PROTO_STORAGE_URL_HARDENING_OK");
        """
        proc = subprocess.run(["node", "-e", resilience_probe], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(0, proc.returncode, f"Resilience probe failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("CHAPTER_PROTO_STORAGE_URL_HARDENING_OK", proc.stdout)

    def test_09_strict_en_es_parity_and_canon_v7_1_copy_guardrails(self) -> None:
        # 1. Exact 15 chapters + epilogue = 16 entries parity across JSON, dist/book.html, and dist/es/book.html
        self.assertEqual(16, len(self.en_doc.cards))
        self.assertEqual(16, len(self.es_doc.cards))
        self.assertEqual([c["chapter_id"] for c in self.en_doc.cards], [c["chapter_id"] for c in self.es_doc.cards])
        self.assertEqual([c["act"] for c in self.en_doc.cards], [c["act"] for c in self.es_doc.cards])
        self.assertEqual([c["kind"] for c in self.en_doc.cards], [c["kind"] for c in self.es_doc.cards])
        self.assertEqual([c["number"] for c in self.en_doc.cards], [c["number"] for c in self.es_doc.cards])
        self.assertEqual(
            [b.get("data-chapter-act") for b in self.en_doc.act_buttons],
            [b.get("data-chapter-act") for b in self.es_doc.act_buttons],
        )
        for idx, entry in enumerate(self.data["entries"]):
            expected_en_lbl = "Epilogue" if idx == 15 else f"Chapter {idx + 1}"
            expected_es_lbl = "Epílogo" if idx == 15 else f"Capítulo {idx + 1}"
            self.assertEqual(expected_en_lbl, entry["en"]["label"])
            self.assertEqual(expected_es_lbl, entry["es"]["label"])
            self.assertEqual(len(self.en_doc.cards[idx]["focus_tags"]), len(self.es_doc.cards[idx]["focus_tags"]))

        # 2. Verify build.mjs validator rejects mismatched chapter labels, Kora partner negation,
        #    Spanish spoilers, exact dates, stores, crypto/investment & AI voice
        build_mjs_path = os.path.join(SITE_DIR, "build.mjs")
        src_json_path = self.src_json_path
        canon_probe = f"""
        const assert = require("node:assert/strict");
        const fs = require("node:fs");
        const src = fs.readFileSync({build_mjs_path!r}, "utf8");
        const start = src.indexOf("function safeJsonForScript(");
        const end = src.indexOf("function build()");
        const helperCode = src.slice(start, end);
        const fillImpl = (tpl, vars) => tpl.replace(/\\{{\\{{([A-Z_]+)\\}}\\}}/g, (all, key) => Object.hasOwn(vars, key) ? vars[key] : all);
        const H = new Function("existsSync", "readFileSync", "fill", "ORIGIN", helperCode + `
          return {{ validateChapterGuideData }};
        `)(fs.existsSync, fs.readFileSync, fillImpl, "https://goalworld.fun");

        const cloneValid = () => JSON.parse(fs.readFileSync({src_json_path!r}, "utf8"));
        const canonMutations = [
          ["wrong-en-chapter-label", (d) => {{ d.entries[0].en.label = "Chapter 2"; }}],
          ["wrong-es-chapter-label", (d) => {{ d.entries[14].es.label = "Capítulo 14"; }}],
          ["wrong-epilogue-label", (d) => {{ d.entries[15].en.label = "Chapter 16"; }}],
          ["act-key-order-drift", (d) => {{ d.acts[1] = {{ en: d.acts[1].en, id: d.acts[1].id, es: d.acts[1].es }}; }}],
          ["kora-not-partner-en", (d) => {{ d.entries[4].en.spoiler_free_hook += " Kora Vega is not Mileo's partner."; }}],
          ["kora-not-partner-es", (d) => {{ d.entries[4].es.spoiler_free_hook += " Kora Vega no es pareja de Mileo."; }}],
          ["kora-chen", (d) => {{ d.entries[1].en.spoiler_free_hook += " Kora Chen arrives."; }}],
          ["es-spoiler-architect", (d) => {{ d.entries[15].es.spoiler_free_hook += " El Arquitecto actúa como puente silencioso."; }}],
          ["es-exact-date", (d) => {{ d.entries[15].es.spoiler_free_hook += " Estreno el 8 de febrero de 2027."; }}],
          ["q1-2027", (d) => {{ d.section.en.lead += " Coming Q1 2027."; }}],
          ["store-mercadolibre", (d) => {{ d.section.es.lead += " Disponible en Mercado Libre."; }}],
          ["mainnet-leak", (d) => {{ d.section.en.craftDisclosure += " Minted on mainnet."; }}],
          ["devnet-leak-literary", (d) => {{ d.section.en.craftDisclosure += " Runs on Solana Devnet."; }}],
          ["ai-voice-es", (d) => {{ d.section.es.craftDisclosure += " Incluye voz generada por IA."; }}],
          ["missing-made-with-ai-en", (d) => {{ d.section.en.craftDisclosure = d.section.en.craftDisclosure.replace(/Made with AI/g, "studio visuals"); }}],
          ["missing-made-with-ai-es", (d) => {{ d.section.es.craftDisclosure = d.section.es.craftDisclosure.replace(/Made with AI/g, "visuales de estudio"); }}],
        ];
        for (const [label, mutate] of canonMutations) {{
          const m = cloneValid();
          mutate(m);
          assert.throws(() => H.validateChapterGuideData(m), "Failed to reject canon violation: " + label);
        }}
        console.log("CHAPTER_CANON_PARITY_HARDENING_OK");
        """
        proc = subprocess.run(["node", "-e", canon_probe], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(0, proc.returncode, f"Canon/parity probe failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("CHAPTER_CANON_PARITY_HARDENING_OK", proc.stdout)

    def test_10_keyboard_screen_reader_a11y_no_js_and_print_hardening(self) -> None:
        # 1. No-JS static HTML: no hardcoded negative tabindex on act filter buttons, all 16 cards visible,
        #    and dynamic aria-label initialized on bookmarked-only button
        for lang, doc in (("en", self.en_doc), ("es", self.es_doc)):
            for btn in doc.act_buttons:
                self.assertNotIn("tabindex", btn, f"{lang}: act button must not hardcode static tabindex before JS mounts")
            self.assertIn("(0)", doc.bookmarked_only_buttons[0].get("aria-label", ""))
            self.assertTrue(all(not c["hidden"] for c in doc.cards), f"{lang}: all 16 cards must be visible without JS")

        # 2. Full keyboard & focus management verification in chapter-guide.js
        a11y_probe = f"""
        const assert = require("node:assert/strict");
        const mod = require({self.src_js_path!r});

        function makeEl(attrs, text, tagName) {{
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
            tagName: tagName || "DIV",
            dataset,
            hidden: map.hidden === "true",
            disabled: map.disabled === "true",
            textContent: text || "",
            focused: false,
            classList: {{
              add: (c) => classes.add(c),
              toggle: (c, on) => (on ? classes.add(c) : classes.delete(c)),
              contains: (c) => classes.has(c)
            }},
            getAttribute: (k) => (Object.prototype.hasOwnProperty.call(map, k) ? map[k] : null),
            setAttribute: (k, v) => {{ map[k] = String(v); }},
            removeAttribute: (k) => {{ delete map[k]; }},
            addEventListener: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
            dispatch: (ev, payload) => {{ (listeners[ev] || []).forEach((fn) => fn(payload || {{ preventDefault() {{}} }})); }},
            focus: function () {{ this.focused = true; }},
            querySelector: () => null
          }};
        }}

        const actBtns = [
          makeEl({{ "data-chapter-act": "all", "data-chapter-act-label": "All 16", "aria-pressed": "true" }}, "All 16", "BUTTON"),
          makeEl({{ "data-chapter-act": "act-1", "data-chapter-act-label": "Act I", "aria-pressed": "false" }}, "Act I", "BUTTON"),
          makeEl({{ "data-chapter-act": "act-2", "data-chapter-act-label": "Act II", "aria-pressed": "false" }}, "Act II", "BUTTON"),
          makeEl({{ "data-chapter-act": "epilogue", "data-chapter-act-label": "Epilogue", "aria-pressed": "false" }}, "Epilogue", "BUTTON")
        ];
        const cards = [
          makeEl({{ "data-chapter-id": "ch-01", "data-chapter-act": "act-1" }}, "Ch 1", "LI"),
          makeEl({{ "data-chapter-id": "ch-06", "data-chapter-act": "act-2" }}, "Ch 6", "LI"),
          makeEl({{ "data-chapter-id": "epilogue", "data-chapter-act": "epilogue" }}, "Ep", "LI")
        ];
        const bkBtns = ["ch-01", "ch-06", "epilogue"].map((cid) =>
          makeEl({{ "data-chapter-bookmark": cid, "data-chapter-label": cid, "data-chapter-title": cid, "aria-pressed": "false" }}, "", "BUTTON")
        );
        const bkOnlyBtn = makeEl({{ "data-chapter-bookmarked-only": "", "data-bookmarks-only-label": "Bookmarked only", "aria-pressed": "false" }}, "Bookmarked only", "BUTTON");
        const bkCount = makeEl({{ "data-chapter-bookmark-count": "" }}, "0", "SPAN");
        const clearBtn = makeEl({{ "data-chapter-clear-bookmarks": "", disabled: "true" }}, "Clear", "BUTTON");
        const statusEl = makeEl({{ "data-chapter-status": "" }}, "", "P");
        const emptyEl = makeEl({{ "data-chapter-empty": "", hidden: "true" }}, "", "P");
        const sec = makeEl({{ "data-chapter-companion": "v7.1", "data-chapter-lang": "en" }}, "", "SECTION");
        sec.querySelectorAll = (sel) => {{
          if (sel === "[data-chapter-act]") return actBtns.concat(cards);
          if (sel === "[data-chapter-id]") return cards;
          if (sel === "[data-chapter-bookmark]") return bkBtns;
          return [];
        }};
        sec.querySelector = (sel) => ({{
          "[data-chapter-bookmarked-only]": bkOnlyBtn,
          "[data-chapter-bookmark-count]": bkCount,
          "[data-chapter-clear-bookmarks]": clearBtn,
          "[data-chapter-status]": statusEl,
          "[data-chapter-empty]": emptyEl
        }}[sel] || null);

        const ctrl = mod.mountChapterGuide(sec, {{ storage: null, location: {{ search: "", hash: "" }} }});

        // Progressive roving tabindex initialized on mount
        assert.deepEqual(actBtns.map((b) => b.getAttribute("tabindex")), ["0", "-1", "-1", "-1"]);

        // ArrowRight moves roving tabindex & focus without prematurely activating
        actBtns[0].dispatch("keydown", {{ key: "ArrowRight", preventDefault() {{}} }});
        assert.deepEqual(actBtns.map((b) => b.getAttribute("tabindex")), ["-1", "0", "-1", "-1"]);
        assert.equal(actBtns[1].focused, true);
        assert.equal(ctrl.getActiveAct(), "all");

        // Enter activates focused button
        actBtns[1].dispatch("keydown", {{ key: "Enter", preventDefault() {{}} }});
        assert.equal(ctrl.getActiveAct(), "act-1");
        assert.equal(actBtns[1].getAttribute("aria-pressed"), "true");
        assert.equal(cards[0].hidden, false);
        assert.equal(cards[1].hidden, true);

        // End jumps to final act button; Space activates it
        actBtns[1].dispatch("keydown", {{ key: "End", preventDefault() {{}} }});
        assert.deepEqual(actBtns.map((b) => b.getAttribute("tabindex")), ["-1", "-1", "-1", "0"]);
        assert.equal(actBtns[3].focused, true);
        actBtns[3].dispatch("keydown", {{ key: " ", preventDefault() {{}} }});
        assert.equal(ctrl.getActiveAct(), "epilogue");
        assert.equal(cards[2].hidden, false);
        assert.equal(cards[0].hidden, true);

        // Home jumps back to All 16; ArrowLeft wraps to Epilogue
        actBtns[3].dispatch("keydown", {{ key: "Home", preventDefault() {{}} }});
        assert.equal(actBtns[0].getAttribute("tabindex"), "0");
        actBtns[0].dispatch("keydown", {{ key: "ArrowLeft", preventDefault() {{}} }});
        assert.equal(actBtns[3].getAttribute("tabindex"), "0");

        // Escape on bookmarkedOnlyBtn resets active act + bookmarkedOnly and focuses All 16
        actBtns[0].focused = false;
        ctrl.setBookmarkedOnly(true);
        bkOnlyBtn.dispatch("keydown", {{ key: "Escape", preventDefault() {{}} }});
        assert.equal(ctrl.getActiveAct(), "all");
        assert.equal(ctrl.isBookmarkedOnly(), false);
        assert.equal(actBtns[0].focused, true);

        // Clearing bookmarks moves focus away from newly disabled Clear button to Bookmarked only button
        bkOnlyBtn.focused = false;
        bkBtns[0].dispatch("click");
        assert.equal(clearBtn.disabled, false);
        assert.equal(bkOnlyBtn.getAttribute("aria-label"), "Bookmarked only (1)");
        clearBtn.dispatch("click");
        assert.equal(clearBtn.disabled, true);
        assert.equal(bkOnlyBtn.focused, true);
        assert.equal(bkOnlyBtn.getAttribute("aria-label"), "Bookmarked only (0)");

        console.log("CHAPTER_A11Y_KEYBOARD_HARDENING_OK");
        """
        proc = subprocess.run(["node", "-e", a11y_probe], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(0, proc.returncode, f"A11y/keyboard probe failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("CHAPTER_A11Y_KEYBOARD_HARDENING_OK", proc.stdout)

        # 3. Verify @media print block explicitly forces hidden chapter cards visible and hides all interactive controls
        with open(os.path.join(DIST_DIR, "assets", "css", "print-dossier.css"), encoding="utf-8") as fh:
            print_css = fh.read()
        self.assertRegex(
            print_css,
            r"\.chapter-card\[hidden\],\s*\[data-chapter-id\]\[hidden\][\s\S]*?display:\s*block\s*!important;[\s\S]*?visibility:\s*visible\s*!important;",
        )
        self.assertRegex(
            print_css,
            r"\.chapter-companion-controls,[\s\S]*?\.chapter-bookmark-btn,[\s\S]*?\[data-chapter-bookmark\],[\s\S]*?\.chapter-companion-empty,[\s\S]*?\[data-chapter-empty\][\s\S]*?display:\s*none\s*!important;",
        )


if __name__ == "__main__":
    unittest.main()
