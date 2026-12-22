"""Comprehensive unit tests for Intent-Tap Approval Deck & Zero-Cookie Attribution.

Covers:
  1. site.js ?ref= / ?utm_source= sanitization, <page_slug>:<ref> formatting,
     default fallback, FormData submission wiring, and zero-cookie/storage compliance
     (static audit + live Node VM execution).
  2. Default queue (intent-queue-2027.json) Canon v7.1 compliance & FC-R01..FC-R12 pairing.
  3. X Web Intent percent-encoding & 280-char t.co (23-char URL) weighted counting.
  4. Canon v7.1, brand-boundary, store-name, exact-date, homoglyph, URL, and ref rejection.
  5. Strict XSS escaping, CSP lock, forged-URL neutralization & zero auto-posting in HTML deck.
  6. Kit CSV attribution rollup with strict zero-PII exclusion (JSON & Markdown CLI + API).

Run:
  python3 -m unittest discover -s goalworld_site/tools/tests -p 'test_intent_deck.py' -v
"""

from __future__ import annotations

import contextlib
import copy
import csv
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import urllib.parse

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(TESTS_DIR)
SITE_DIR = os.path.dirname(TOOLS_DIR)
REPO_ROOT = os.path.dirname(SITE_DIR)

if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

import intent_deck as ideck  # noqa: E402

SITE_JS_PATH = os.path.join(SITE_DIR, "src", "assets", "js", "site.js")
BOOK_PAGE_PATH = os.path.join(SITE_DIR, "src", "pages", "book.html")
DEFAULT_QUEUE_PATH = os.path.join(SITE_DIR, "src", "data", "intent-queue-2027.json")
ES_QUEUE_PATH = os.path.join(SITE_DIR, "src", "data", "intent-queue-es-2027.json")
EDITORIAL_DIR = os.path.join(REPO_ROOT, "scripts", "editorial_suite")
ES_GLOSSARY_PATH = os.path.join(REPO_ROOT, "canon", "v7.1", "es_glossary_v7_1.json")

if EDITORIAL_DIR not in sys.path:
    sys.path.insert(0, EDITORIAL_DIR)

import bilingual_parity as bp  # noqa: E402


def _minimal_valid_card(**overrides):
    card = {
        "id": "CARD-T1",
        "reel_id": "FC-R01",
        "reel_title": "Neo-Citania Threshold",
        "visual_asset": True,
        "craft_note": "Visual reel draft: Made with AI (captions-only).",
        "channel": "x",
        "pillar": "Hook",
        "target_url": "https://goalworld.fun/reader",
        "ref": "x-h01",
        "x_post": "Mileo Chen counts the 158th leaf in Neo-Citania. Read Chapter 1 free (15 chapters + epilogue, 2027). Reel FC-R01: Made with AI.\nhttps://goalworld.fun/reader?ref=x-h01",
        "meta_threads_copy": "Mileo Chen and partner Kora Vega face 20 days in Neo-Citania (2027, $0.99 launch week / $3.99 regular). Visual draft Made with AI.\nhttps://goalworld.fun/reader?ref=x-h01",
        "cta_label": "Read Chapter 1 free",
    }
    card.update(overrides)
    return card


def _minimal_queue(*cards):
    return {
        "schema_version": "1.0.0",
        "canon_version": "7.1",
        "campaign": "fc-v71-2027",
        "book_title": "The Neural Wars: Fractured Code",
        "release_window": "2027",
        "kit_form_id": "10366763",
        "cards": list(cards),
    }


def _run_node_json(script: str):
    res = subprocess.run(
        ["node", "-e", script],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        raise AssertionError(f"Node script failed (rc={res.returncode}):\nSTDOUT: {res.stdout}\nSTDERR: {res.stderr}")
    return json.loads(res.stdout)


class TestSiteJsZeroCookieAttribution(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(SITE_JS_PATH, "r", encoding="utf-8") as fh:
            cls.site_js = fh.read()
        with open(BOOK_PAGE_PATH, "r", encoding="utf-8") as fh:
            cls.book_src = fh.read()

    def test_static_zero_cookie_zero_storage_and_kit_10366763_intact(self):
        for forbidden in ("document.cookie", "localStorage", "sessionStorage", "indexedDB"):
            self.assertNotIn(forbidden, self.site_js, f"site.js must never reference {forbidden}")
        # Kit form 10366763 untouched in book.html
        self.assertIn('data-kit-endpoint="https://app.kit.com/forms/10366763/subscriptions"', self.book_src)
        self.assertIn('action="https://app.kit.com/forms/10366763/subscriptions"', self.book_src)
        self.assertIn('data-sv-form="10366763"', self.book_src)
        # Preserve legacy default source contract in site.js
        self.assertIn('"fields[source]", "book-page"', self.site_js)

    def test_node_sanitize_ref_and_resolve_source_matrix(self):
        js_path_json = json.dumps(SITE_JS_PATH)
        node_script = f"""
const fs = require("node:fs");
const vm = require("node:vm");
const code = fs.readFileSync({js_path_json}, "utf8");
const noopDoc = {{
  querySelector: () => null,
  querySelectorAll: () => [],
  getElementById: () => null,
  addEventListener: () => {{}},
  documentElement: {{ clientHeight: 800 }},
}};
const sandbox = {{
  window: {{ matchMedia: () => ({{ matches: true }}), location: {{ search: "", pathname: "/book.html", hash: "" }}, addEventListener: () => {{}} }},
  document: noopDoc,
  location: {{ hash: "" }},
  matchMedia: () => ({{ matches: true }}),
  URLSearchParams,
  fetch: () => Promise.resolve({{ ok: true, json: () => Promise.resolve({{}}) }}),
}};
sandbox.window.window = sandbox.window;
sandbox.self = sandbox.window;
sandbox.globalThis = sandbox;
vm.runInNewContext(code, sandbox);
const A = sandbox.window.GWAttribution;
const long64 = "A".repeat(64);
const out = {{
  hasApi: !!A,
  readerRef: A.resolveSource("?ref=x-h01", "/reader", "book-page"),
  bookHtmlRef: A.resolveSource("?ref=reel-r01", "/book.html", "book-page"),
  dossierSlashRef: A.resolveSource("?ref=threads-r04", "/dossier/", "book-page"),
  pressIndexRef: A.resolveSource("?ref=x-h11", "/press/index.html", "book-page"),
  uppercaseAndSymbols: A.sanitizeRef("  ---X_H01!!<script>  "),
  maxLen48: A.sanitizeRef(long64),
  onlyPunct: A.sanitizeRef("!!!---___"),
  emailRejected: A.sanitizeRef("reader@example.com"),
  utmFallback: A.resolveSource("?utm_source=meta-r06", "/book.html", "book-page"),
  refBeatsUtm: A.resolveSource("?ref=x-h01&utm_source=meta-r06", "/reader", "book-page"),
  invalidRefDoesNotUseUtm: A.resolveSource("?ref=!!!&utm_source=meta-r06", "/book.html", "book-page"),
  emptyFallback: A.resolveSource("", "/book.html", "book-page"),
  emailRefFallback: A.resolveSource("?ref=alice@example.com", "/book.html", "book-page"),
  explicitSlug: A.resolveSource("?ref=x-h01", "/custom-path", "book-page", "reader"),
}};
console.log(JSON.stringify(out));
"""
        res = _run_node_json(node_script)
        self.assertTrue(res["hasApi"])
        self.assertEqual("reader:x-h01", res["readerRef"])
        self.assertEqual("book:reel-r01", res["bookHtmlRef"])
        self.assertEqual("dossier:threads-r04", res["dossierSlashRef"])
        self.assertEqual("press:x-h11", res["pressIndexRef"])
        self.assertEqual("x_h01script", res["uppercaseAndSymbols"])
        self.assertRegex(res["uppercaseAndSymbols"], r"^[a-z0-9][a-z0-9_-]{0,47}$")
        self.assertEqual(48, len(res["maxLen48"]))
        self.assertEqual("a" * 48, res["maxLen48"])
        self.assertEqual("", res["onlyPunct"])
        self.assertEqual("", res["emailRejected"])
        self.assertEqual("book:meta-r06", res["utmFallback"])
        self.assertEqual("reader:x-h01", res["refBeatsUtm"])
        self.assertEqual("book-page", res["invalidRefDoesNotUseUtm"])
        self.assertEqual("book-page", res["emptyFallback"])
        self.assertEqual("book-page", res["emailRefFallback"])
        self.assertEqual("reader:x-h01", res["explicitSlug"])

    def test_node_waitlist_form_submit_populates_attributed_and_fallback_formdata(self):
        js_path_json = json.dumps(SITE_JS_PATH)
        node_script = f"""
const fs = require("node:fs");
const vm = require("node:vm");
const code = fs.readFileSync({js_path_json}, "utf8");

function runSubmit(search, pathname) {{
  const calls = [];
  let submitHandler = null;
  class FakeFormData {{
    constructor() {{ this.entries = []; }}
    append(k, v) {{ this.entries.push([k, v]); }}
  }}
  const emailEl = {{
    value: "reader@example.org",
    addEventListener: () => {{}},
    removeAttribute: () => {{}},
    setAttribute: () => {{}},
    focus: () => {{}},
  }};
  const arcEl = {{ checked: true }};
  const submitBtn = {{ disabled: false, textContent: "Join" }};
  const statusEl = {{ hidden: true, className: "", textContent: "", appendChild: () => {{}} }};
  const formEl = {{
    getAttribute: (k) => k === "data-kit-endpoint" ? "https://app.kit.com/forms/10366763/subscriptions" : null,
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
    querySelector: (sel) => sel === "[data-waitlist-form]" ? formEl : null,
    querySelectorAll: () => [],
    getElementById: () => null,
    addEventListener: () => {{}},
    createTextNode: (t) => t,
    documentElement: {{ clientHeight: 800 }},
  }};
  const sandbox = {{
    window: {{
      matchMedia: () => ({{ matches: true }}),
      location: {{ search, pathname, hash: "" }},
      addEventListener: () => {{}},
    }},
    document: noopDoc,
    location: {{ hash: "" }},
    matchMedia: () => ({{ matches: true }}),
    URLSearchParams,
    FormData: FakeFormData,
    fetch: (url, opts) => {{
      calls.push({{ url, fields: Object.fromEntries(opts.body.entries) }});
      return Promise.resolve({{ ok: true, json: () => Promise.resolve({{ status: "success" }}) }});
    }},
  }};
  sandbox.window.window = sandbox.window;
  sandbox.self = sandbox.window;
  sandbox.globalThis = sandbox;
  vm.runInNewContext(code, sandbox);
  submitHandler({{ preventDefault: () => {{}} }});
  return calls[0];
}}

const out = {{
  attributed: runSubmit("?ref=X-H01", "/reader"),
  utmFallback: runSubmit("?utm_source=reel-r02", "/book.html"),
  defaultFallback: runSubmit("", "/book.html"),
}};
console.log(JSON.stringify(out));
"""
        res = _run_node_json(node_script)
        self.assertEqual("https://app.kit.com/forms/10366763/subscriptions", res["attributed"]["url"])
        self.assertEqual("reader:x-h01", res["attributed"]["fields"]["fields[source]"])
        self.assertEqual("fc-v71-2027", res["attributed"]["fields"]["fields[funnel]"])
        self.assertEqual("yes", res["attributed"]["fields"]["fields[arc_interest]"])
        self.assertEqual("book:reel-r02", res["utmFallback"]["fields"]["fields[source]"])
        self.assertEqual("book-page", res["defaultFallback"]["fields"]["fields[source]"])


class TestXIntentAndTcoCounting(unittest.TestCase):
    def test_tco_url_counts_as_exactly_23_chars(self):
        long_url = "https://goalworld.fun/reader?ref=reel-r01-very-long-campaign-slug-1234567890"
        self.assertGreater(len(long_url), 60)
        self.assertEqual(23, ideck.count_x_weighted_chars(long_url))
        # Exact boundary: 256 plain chars + 1 space + 23 t.co = 280
        at_280 = ("a" * 256) + " " + long_url
        at_281 = ("a" * 257) + " " + long_url
        self.assertEqual(280, ideck.count_x_weighted_chars(at_280))
        self.assertEqual(281, ideck.count_x_weighted_chars(at_281))

    def test_trailing_punctuation_counted_outside_tco_url(self):
        text = "Read https://goalworld.fun/book?ref=x-h01."
        # "Read " (5) + URL (23) + "." (1) = 29
        self.assertEqual(29, ideck.count_x_weighted_chars(text))

    def test_x_web_intent_encoding_roundtrip(self):
        sample = 'Line 1: "Grief & memory" — 528 Hz #FracturedCode\nhttps://goalworld.fun/reader?ref=x-h01'
        intent = ideck.build_x_intent_url(sample)
        self.assertTrue(intent.startswith("https://x.com/intent/tweet?text="))
        parsed = urllib.parse.urlsplit(intent)
        qs = urllib.parse.parse_qs(parsed.query, strict_parsing=True)
        self.assertEqual([sample], qs["text"])

    def test_card_exceeding_280_weighted_chars_rejected(self):
        url = "https://goalworld.fun/reader?ref=x-h01"
        ok_post = ("a" * 256) + "\n" + url  # 256 + 1 + 23 = 280
        bad_post = ("a" * 257) + "\n" + url  # 257 + 1 + 23 = 281

        _, issues_ok, _ = ideck.validate_queue(_minimal_queue(_minimal_valid_card(x_post=ok_post)))
        self.assertEqual([], [i for i in issues_ok if i.code == "x-post-too-long"])

        _, issues_bad, _ = ideck.validate_queue(_minimal_queue(_minimal_valid_card(x_post=bad_post)))
        self.assertIn("x-post-too-long", {i.code for i in issues_bad})


class TestDefaultQueueAndCanonRejection(unittest.TestCase):
    def test_default_queue_has_12_cards_fc_r01_to_r12_and_passes_strict(self):
        with open(DEFAULT_QUEUE_PATH, "r", encoding="utf-8") as fh:
            q = json.load(fh)
        cards, issues, summary = ideck.validate_queue(q)
        self.assertEqual(12, summary["total_cards"])
        self.assertEqual(12, summary["valid_cards"])
        self.assertEqual(0, summary["errors"], f"Unexpected errors: {issues}")
        self.assertEqual(0, summary["warnings"], f"Unexpected warnings: {issues}")
        expected_reels = [f"FC-R{i:02d}" for i in range(1, 13)]
        self.assertEqual(expected_reels, summary["reels_paired"])
        for c in cards:
            self.assertLessEqual(c.x_weighted_len, 280)
            self.assertIn("made with ai", c.craft_note.lower())
            self.assertRegex(c.ref, ideck.REF_RE)
            self.assertIn(c.surface, ideck.ALLOWED_SURFACES)
            self.assertTrue(c.x_intent_url.startswith("https://x.com/intent/tweet?text="))

    def test_canon_v71_and_brand_leak_rejections(self):
        cases = [
            ("kora-sister", "Kora Vega is Mileo's sister in Neo-Citania. Made with AI."),
            ("kora-chen", "Kora Chen joins the fight in Neo-Citania. Made with AI."),
            ("brand-solana", "Read Fractured Code on Solana in 2027. Made with AI."),
            ("brand-goalchain", "Powered by GoalChain for book readers in 2027. Made with AI."),
            ("brand-crypto-wallet", "No crypto wallet needed? Still forbidden token word. Made with AI."),
            ("store-amazon", "Coming to Amazon Kindle and KDP in 2027. Made with AI."),
            ("exact-date-month-day", "Launching March 15, 2027 worldwide. Made with AI."),
            ("exact-date-iso", "Official release date 2027-03-15 locked. Made with AI."),
            ("exact-date-quarter", "Arriving Q1 2027 for early readers. Made with AI."),
            ("claim-preorder", "Pre-order Fractured Code today! Made with AI."),
            ("city-drift", "Escape the towers of Neo-Veridia in 2027. Made with AI."),
            ("chapter-drift", "12 chapters of dystopian suspense in 2027. Made with AI."),
            ("price-drift", "Launch price $4.99 in 2027. Made with AI."),
            ("ai-voice-drift", "Narrated with AI voices in 2027. Made with AI."),
            ("spoiler-leak", "The Reconfigured Renaissance Protocol changes everything. Made with AI."),
            ("homoglyph-solana", "Built on S\u043el\u0430n\u0430 for 2027 readers. Made with AI."),
        ]
        for label, bad_text in cases:
            with self.subTest(case=label):
                card = _minimal_valid_card(
                    x_post=f"{bad_text}\nhttps://goalworld.fun/reader?ref=x-h01"
                )
                _, issues, summary = ideck.validate_queue(_minimal_queue(card))
                self.assertGreater(
                    summary["errors"],
                    0,
                    f"Expected canon/brand violation for {label!r}, got 0 errors",
                )

    def test_missing_made_with_ai_craft_note_rejected(self):
        card = _minimal_valid_card(visual_asset=True, craft_note="Reel draft captions only.")
        _, issues, _ = ideck.validate_queue(_minimal_queue(card))
        self.assertIn("craft-note-missing-made-with-ai", {i.code for i in issues})

    def test_invalid_ref_and_target_url_rejected(self):
        bad_refs = ["UPPER", "-leading", "has space", "a" * 49, "a@b.com", ""]
        for bad_ref in bad_refs:
            with self.subTest(bad_ref=bad_ref):
                card = _minimal_valid_card(ref=bad_ref)
                _, issues, _ = ideck.validate_queue(_minimal_queue(card))
                self.assertIn("ref-invalid", {i.code for i in issues})

        bad_urls = [
            "http://goalworld.fun/book",
            "https://play.goalworld.fun/book",
            "https://goalworld.fun/collect",
            "https://evil.example/reader",
            "https://goalworld.fun/book?ref=wrong-ref",
        ]
        for bad_url in bad_urls:
            with self.subTest(bad_url=bad_url):
                card = _minimal_valid_card(target_url=bad_url)
                _, issues, _ = ideck.validate_queue(_minimal_queue(card))
                self.assertIn("target-url-invalid", {i.code for i in issues})

    def test_duplicate_ref_and_url_mismatch_rejected(self):
        c1 = _minimal_valid_card(id="CARD-1", reel_id="FC-R01", ref="x-h01")
        c2 = _minimal_valid_card(id="CARD-2", reel_id="FC-R02", ref="x-h01")
        _, issues_dup, _ = ideck.validate_queue(_minimal_queue(c1, c2))
        self.assertIn("ref-duplicate", {i.code for i in issues_dup})

        bad_url_post = _minimal_valid_card(
            x_post="Read Chapter 1 free (2027). Made with AI.\nhttps://goalworld.fun/book?ref=wrong"
        )
        _, issues_mismatch, _ = ideck.validate_queue(_minimal_queue(bad_url_post))
        self.assertIn("x-post-url-mismatch", {i.code for i in issues_mismatch})

    def test_x_post_without_embedded_url_auto_appends_tracked_url(self):
        card = _minimal_valid_card(
            x_post="Mileo Chen counts the 158th leaf in Neo-Citania (2027). Reel FC-R01: Made with AI."
        )
        cards, issues, summary = ideck.validate_queue(_minimal_queue(card))
        self.assertEqual(0, summary["errors"], f"Unexpected errors: {issues}")
        self.assertEqual(1, len(cards))
        self.assertTrue(cards[0].x_post_composed.endswith("https://goalworld.fun/reader?ref=x-h01"))
        self.assertLessEqual(cards[0].x_weighted_len, 280)

    def test_queue_level_pricing_drift_rejected(self):
        q = _minimal_queue(_minimal_valid_card())
        q["pricing"] = {"launch_week": "$4.99", "regular": "$9.99"}
        _, issues, summary = ideck.validate_queue(q)
        self.assertGreater(summary["errors"], 0)
        self.assertIn("canon-pricing-drift", {i.code for i in issues})

    def test_strict_cli_blocks_html_output_on_violation(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad_queue_path = os.path.join(tmp, "bad_queue.json")
            out_html = os.path.join(tmp, "should_not_exist.html")
            bad_card = _minimal_valid_card(
                x_post="Launching on Amazon March 15, 2027!\nhttps://goalworld.fun/reader?ref=x-h01"
            )
            with open(bad_queue_path, "w", encoding="utf-8") as fh:
                json.dump(_minimal_queue(bad_card), fh)

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = ideck.main(["build", "--strict", "--queue", bad_queue_path, "--out-html", out_html])
            self.assertEqual(1, rc)
            self.assertIn("[FAIL]", buf.getvalue())
            self.assertFalse(os.path.exists(out_html), "--strict build must fail closed and not write HTML")


class TestHtmlDeckXssAndSecurity(unittest.TestCase):
    def test_xss_escaping_and_forged_intent_neutralization(self):
        xss_title = '</pre><script>alert("xss1")</script>'
        xss_copy = 'Copy " onmouseover="alert(2)" \'><img src=x onerror=alert(3)>'
        xss_craft = 'Made with AI & <svg onload="alert(4)">'
        forged_card = ideck.CompiledCard(
            id='CARD-"XSS"',
            reel_id="FC-R01",
            reel_title=xss_title,
            visual_asset=True,
            craft_note=xss_craft,
            channel="x",
            pillar='<script>alert("pillar")</script>',
            surface="reader",
            target_url="https://goalworld.fun/reader",
            ref="x-h01",
            tracked_url="https://goalworld.fun/reader?ref=x-h01",
            source_tag="reader:x-h01",
            x_post_composed=xss_copy,
            x_weighted_len=len(xss_copy),
            x_intent_url="javascript:alert(5)",
            meta_threads_copy=xss_copy,
            cta_label="Read",
        )
        html_out = ideck.render_approval_deck_html(
            [forged_card],
            {"book_title": '<img src=x onerror="alert(6)">', "campaign": "fc-v71-2027"},
        )
        # Raw dangerous tags/handlers must never appear unescaped
        for raw_bad in (
            '<script>alert("xss1")</script>',
            '<script>alert("pillar")</script>',
            '<img src=x onerror=alert(3)>',
            '<svg onload="alert(4)">',
            'href="javascript:alert(5)"',
            '<img src=x onerror="alert(6)">',
        ):
            self.assertNotIn(raw_bad, html_out, f"Unescaped XSS payload found: {raw_bad}")

        # Escaped versions are safely present
        self.assertIn("&lt;script&gt;alert(&quot;xss1&quot;)&lt;/script&gt;", html_out)
        self.assertIn("https://x.com/intent/tweet?text=", html_out)
        # Strict CSP & zero auto-posting / zero storage invariants
        self.assertIn("default-src 'none'", html_out)
        for forbidden in ("fetch(", "XMLHttpRequest", "document.cookie", "localStorage", "sessionStorage"):
            self.assertNotIn(forbidden, html_out)

    def test_cli_build_strict_generates_complete_html_deck(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_html = os.path.join(tmp, "deck.html")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = ideck.main(["build", "--strict", "--out-html", out_html])
            self.assertEqual(0, rc)
            self.assertIn("[PASS]", buf.getvalue())
            with open(out_html, "r", encoding="utf-8") as fh:
                doc = fh.read()
            for i in range(1, 13):
                self.assertIn(f"FC-R{i:02d}", doc)
            self.assertEqual(12, doc.count("https://x.com/intent/tweet?text="))
            self.assertGreaterEqual(doc.count("data-copy-text="), 24)
            self.assertIn("Made with AI", doc)
            self.assertIn("10366763", doc)

            # Generated HTML deck must also pass Living Canon Compiler literary-surface scan
            canon_check = subprocess.run(
                [
                    sys.executable,
                    os.path.join(TOOLS_DIR, "living_canon_compiler.py"),
                    "--strict",
                    "--literary-surface",
                    out_html,
                ],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(
                0,
                canon_check.returncode,
                f"Generated HTML deck failed living_canon_compiler:\n{canon_check.stdout}\n{canon_check.stderr}",
            )

    def test_html_and_json_escape_script_breakout_and_line_separators(self):
        payload = "</script><script>alert(1)</script>&\u2028\u2029"
        card = ideck.CompiledCard(
            id="CARD-ESC",
            reel_id="FC-R01",
            reel_title=payload,
            visual_asset=True,
            craft_note=f"Made with AI {payload}",
            channel="x",
            pillar="Hook",
            surface="reader",
            target_url="https://goalworld.fun/reader",
            ref="x-h01",
            tracked_url="https://goalworld.fun/reader?ref=x-h01",
            source_tag="reader:x-h01",
            x_post_composed=payload,
            x_weighted_len=len(payload),
            x_intent_url=f"https://x.com/intent/tweet?text={payload}",
            meta_threads_copy=payload,
            cta_label="Read",
        )
        html_out = ideck.render_approval_deck_html(
            [card],
            {"book_title": payload, "campaign": "fc-v71-2027"},
        )
        self.assertEqual(1, html_out.lower().count("</script>"))
        self.assertNotIn("\u2028", html_out)
        self.assertNotIn("\u2029", html_out)
        self.assertIn("&lt;/script&gt;", html_out)
        self.assertIn("&#x2028;", html_out)
        self.assertIn("&#x2029;", html_out)

        safe_json = ideck.safe_json_for_html({"v": payload})
        for forbidden in ("<", ">", "&", "\u2028", "\u2029", "</script>"):
            self.assertNotIn(forbidden, safe_json)
        self.assertEqual({"v": payload}, json.loads(safe_json))

    def test_refuses_symlink_paths_for_out_html_and_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            target_html = os.path.join(tmp, "target.html")
            with open(target_html, "w", encoding="utf-8") as fh:
                fh.write("DO_NOT_OVERWRITE")
            link_html = os.path.join(tmp, "deck_link.html")
            os.symlink(target_html, link_html)
            dangling_html = os.path.join(tmp, "dangling_deck.html")
            os.symlink(os.path.join(tmp, "nonexistent.html"), dangling_html)

            err_buf = io.StringIO()
            with contextlib.redirect_stderr(err_buf):
                rc_live = ideck.main(["build", "--strict", "--out-html", link_html])
                rc_dangling = ideck.main(["build", "--strict", "--out-html", dangling_html])
            self.assertEqual(2, rc_live)
            self.assertEqual(2, rc_dangling)
            self.assertIn("symlink", err_buf.getvalue().lower())
            with open(target_html, "r", encoding="utf-8") as fh:
                self.assertEqual("DO_NOT_OVERWRITE", fh.read())

            real_csv = os.path.join(tmp, "real.csv")
            with open(real_csv, "w", encoding="utf-8", newline="") as fh:
                fh.write("fields[source]\nreader:x-h01\n")
            link_csv = os.path.join(tmp, "link.csv")
            os.symlink(real_csv, link_csv)
            dangling_csv = os.path.join(tmp, "dangling.csv")
            os.symlink(os.path.join(tmp, "missing.csv"), dangling_csv)

            err_csv = io.StringIO()
            with contextlib.redirect_stderr(err_csv):
                rc_csv_live = ideck.main(["rollup", "--csv", link_csv])
                rc_csv_dangling = ideck.main(["rollup", "--csv", dangling_csv])
            self.assertEqual(2, rc_csv_live)
            self.assertEqual(2, rc_csv_dangling)
            self.assertIn("symlink", err_csv.getvalue().lower())


class TestKitCsvAttributionRollupZeroPii(unittest.TestCase):
    def _write_sample_csv(self, path: str) -> None:
        rows = [
            {
                "subscriber_id": "sub_99001",
                "email_address": "alice.secret@private.example",
                "first_name": "AliceSecret",
                "last_name": "Wonderland",
                "ip_address": "198.51.100.42",
                "fields[source]": "reader:x-h01",
                "fields[arc_interest]": "yes",
            },
            {
                "subscriber_id": "sub_99002",
                "email_address": "bob.private@domain.test",
                "first_name": "BobPrivate",
                "last_name": "Builder",
                "ip_address": "198.51.100.43",
                "fields[source]": "reader:x-h01",
                "fields[arc_interest]": "no",
            },
            {
                "subscriber_id": "sub_99003",
                "email_address": "carol.hidden@mail.test",
                "first_name": "CarolHidden",
                "last_name": "Danvers",
                "ip_address": "198.51.100.44",
                "fields[source]": "book:reel-r01",
                "fields[arc_interest]": "yes",
            },
            {
                "subscriber_id": "sub_99004",
                "email_address": "dave.masked@mail.test",
                "first_name": "DaveMasked",
                "last_name": "Grohl",
                "ip_address": "198.51.100.45",
                "fields[source]": "dossier:threads-r04",
                "fields[arc_interest]": "no",
            },
            {
                "subscriber_id": "sub_99005",
                "email_address": "erin.default@mail.test",
                "first_name": "ErinDefault",
                "last_name": "Smith",
                "ip_address": "198.51.100.46",
                "fields[source]": "book-page",
                "fields[arc_interest]": "yes",
            },
            {
                "subscriber_id": "sub_99006",
                "email_address": "frank.blank@mail.test",
                "first_name": "FrankBlank",
                "last_name": "Ocean",
                "ip_address": "198.51.100.47",
                "fields[source]": "",
                "fields[arc_interest]": "",
            },
            {
                # Poisoned source column attempting to smuggle an email/PII
                "subscriber_id": "sub_99007",
                "email_address": "grace.poison@mail.test",
                "first_name": "GracePoison",
                "last_name": "Hopper",
                "ip_address": "198.51.100.48",
                "fields[source]": "leak.victim@secret.test",
                "fields[arc_interest]": "no",
            },
            {
                # Poisoned source column with human name + HTML injection
                "subscriber_id": "sub_99008",
                "email_address": "heidi.xss@mail.test",
                "first_name": "HeidiXss",
                "last_name": "Klum",
                "ip_address": "198.51.100.49",
                "fields[source]": "Jane Doe <script>alert(1)</script>",
                "fields[arc_interest]": "no",
            },
        ]
        with open(path, "w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)

    def test_rollup_aggregates_accurately_and_excludes_all_pii(self):
        pii_secrets = [
            "alice.secret@private.example",
            "AliceSecret",
            "Wonderland",
            "bob.private@domain.test",
            "BobPrivate",
            "carol.hidden@mail.test",
            "CarolHidden",
            "dave.masked@mail.test",
            "erin.default@mail.test",
            "frank.blank@mail.test",
            "grace.poison@mail.test",
            "heidi.xss@mail.test",
            "leak.victim@secret.test",
            "Jane Doe",
            "198.51.100.",
            "sub_9900",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = os.path.join(tmp, "kit_export.csv")
            self._write_sample_csv(csv_path)

            report = ideck.rollup_kit_csv(csv_path)
            self.assertTrue(report["pii_excluded"])
            self.assertEqual(8, report["total_rows"])
            self.assertEqual(4, report["attributed_rows"])
            self.assertEqual(2, report["unattributed_rows"])
            self.assertEqual(2, report["invalid_or_redacted_rows"])
            self.assertEqual(3, report["arc_interest_yes"])

            ch_map = {x["channel"]: x["count"] for x in report["by_channel"]}
            self.assertEqual({"x": 2, "organic": 2, "redacted": 2, "reel": 1, "threads": 1}, ch_map)

            pg_map = {x["page"]: x["count"] for x in report["by_page"]}
            self.assertEqual({"book": 2, "reader": 2, "redacted": 2, "dossier": 1, "unknown": 1}, pg_map)

            hook_map = {(x["source_tag"], x["channel"], x["hook_id"]): x["count"] for x in report["by_hook"]}
            self.assertEqual(2, hook_map[("reader:x-h01", "x", "h01")])
            self.assertEqual(1, hook_map[("book:reel-r01", "reel", "r01")])
            self.assertEqual(1, hook_map[("dossier:threads-r04", "threads", "r04")])
            self.assertEqual(1, hook_map[("book-page", "organic", "default")])
            self.assertEqual(2, hook_map[("redacted", "redacted", "redacted")])

            json_text = json.dumps(report, indent=2)
            md_text = ideck.format_rollup_markdown(report)
            for secret in pii_secrets:
                self.assertNotIn(secret, json_text, f"PII leaked in JSON rollup: {secret}")
                self.assertNotIn(secret, md_text, f"PII leaked in Markdown rollup: {secret}")

            # Verify CLI rollup subcommand in both JSON and Markdown modes
            out_md = os.path.join(tmp, "rollup.md")
            out_json = os.path.join(tmp, "rollup.json")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(0, ideck.main(["rollup", "--csv", csv_path, "--format", "markdown", "--out", out_md]))
                self.assertEqual(0, ideck.main(["rollup", "--csv", csv_path, "--json", "--out", out_json]))
            with open(out_md, "r", encoding="utf-8") as fh:
                md_cli = fh.read()
            with open(out_json, "r", encoding="utf-8") as fh:
                json_cli = fh.read()
            for secret in pii_secrets:
                self.assertNotIn(secret, md_cli)
                self.assertNotIn(secret, json_cli)

    def test_rollup_supports_source_column_alias_and_underscore_ref(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = os.path.join(tmp, "alias.csv")
            with open(csv_path, "w", encoding="utf-8", newline="") as fh:
                fh.write("Email,Source\nsecret@x.test,press:meta_r11\n")
            report = ideck.rollup_kit_csv(csv_path)
            self.assertEqual(1, report["attributed_rows"])
            self.assertEqual("press:meta_r11", report["by_hook"][0]["source_tag"])
            self.assertEqual("press", report["by_hook"][0]["page"])
            self.assertEqual("meta", report["by_hook"][0]["channel"])
            self.assertEqual("r11", report["by_hook"][0]["hook_id"])
            self.assertNotIn("secret@x.test", json.dumps(report))

    def test_rollup_missing_file_or_source_column_returns_exit_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = os.path.join(tmp, "nope.csv")
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(2, ideck.main(["rollup", "--csv", missing]))

            no_source_csv = os.path.join(tmp, "no_source.csv")
            with open(no_source_csv, "w", encoding="utf-8", newline="") as fh:
                fh.write("email_address,first_name\nalice@example.com,Alice\n")
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(2, ideck.main(["rollup", "--csv", no_source_csv]))

    def test_rollup_neutralizes_formula_injection_source_labels(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = os.path.join(tmp, "formula.csv")
            with open(csv_path, "w", encoding="utf-8", newline="") as fh:
                writer = csv.writer(fh)
                writer.writerow(["fields[source]"])
                writer.writerow(["=CMD|' /C calc'!A0"])
                writer.writerow(["+1+1"])
                writer.writerow(["-2+3"])
                writer.writerow(["@SUM(A1:A2)"])
                writer.writerow(["reader:x--cmd"])
            report = ideck.rollup_kit_csv(csv_path)
            self.assertEqual(4, report["invalid_or_redacted_rows"])
            self.assertEqual(1, report["attributed_rows"])
            hooks = {h["source_tag"]: h["hook_id"] for h in report["by_hook"]}
            self.assertEqual("'-cmd", hooks["reader:x--cmd"])

            md_direct = ideck.format_rollup_markdown(
                {
                    "total_rows": 4,
                    "attributed_rows": 4,
                    "unattributed_rows": 0,
                    "invalid_or_redacted_rows": 0,
                    "arc_interest_yes": None,
                    "by_channel": [
                        {"channel": "=SUM(1,2)", "count": 2, "share_pct": 50.0},
                        {"channel": "\t+1+1", "count": 2, "share_pct": 50.0},
                    ],
                    "by_page": [{"page": "-2+3", "count": 4, "share_pct": 100.0}],
                    "by_hook": [
                        {
                            "source_tag": "@IMPORT(x)",
                            "page": "-2+3",
                            "channel": "=SUM(1,2)",
                            "hook_id": "+evil|cell",
                            "count": 4,
                            "share_pct": 100.0,
                        }
                    ],
                }
            )
            self.assertIn("| `'=SUM(1,2)` |", md_direct)
            self.assertIn("| `'+1+1` |", md_direct)
            self.assertIn("| `'-2+3` |", md_direct)
            self.assertIn("| `'@IMPORT(x)` | `'-2+3` | `'=SUM(1,2)` | `'+evil\\|cell` |", md_direct)


class TestSpanishIntentQueueAndAttribution(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        with open(ES_QUEUE_PATH, "r", encoding="utf-8") as fh:
            cls.es_queue = json.load(fh)
        cls.glossary = bp.load_glossary(ES_GLOSSARY_PATH)

    def test_es_queue_12_cards_strict_deck_build_and_reel_pairing(self):
        cards, issues, summary = ideck.validate_queue(self.es_queue)
        self.assertEqual(12, summary["total_cards"])
        self.assertEqual(12, summary["valid_cards"])
        self.assertEqual(0, summary["errors"], f"Unexpected ES queue errors: {issues}")
        self.assertEqual(0, summary["warnings"], f"Unexpected ES queue warnings: {issues}")
        self.assertEqual([f"FC-R{i:02d}" for i in range(1, 13)], summary["reels_paired"])
        for c in cards:
            self.assertLessEqual(c.x_weighted_len, ideck.X_MAX_WEIGHTED_CHARS)
            self.assertIn("made with ai", c.craft_note.lower())
            self.assertTrue(c.x_intent_url.startswith("https://x.com/intent/tweet?text="))

        with tempfile.TemporaryDirectory() as tmp:
            out_html = os.path.join(tmp, "intent_deck_es.html")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = ideck.main(["build", "--queue", ES_QUEUE_PATH, "--strict", "--out-html", out_html])
            self.assertEqual(0, rc, f"Strict ES deck build failed:\n{buf.getvalue()}")
            self.assertIn("[PASS]", buf.getvalue())
            self.assertTrue(os.path.isfile(out_html))
            with open(out_html, "r", encoding="utf-8") as fh:
                doc = fh.read()
            self.assertEqual(12, doc.count("https://x.com/intent/tweet?text="))
            self.assertIn("Código Fracturado", doc)
            self.assertIn("Made with AI", doc)

    def test_es_queue_zero_canon_brand_store_exact_date_drift(self):
        chunks = [
            str(self.es_queue.get(k, ""))
            for k in ("book_title", "author", "release_window", "structure")
        ]
        for raw_card in self.es_queue["cards"]:
            for field in ("reel_title", "craft_note", "pillar", "x_post", "meta_threads_copy", "cta_label"):
                chunks.append(str(raw_card.get(field, "")))
        es_blob = "\n\n".join(chunks)

        # Zero forbidden ES rules, zero forbidden glossary translations, zero register warnings
        self.assertEqual([], [f.to_dict() for f in bp._check_forbidden_es_rules("intent-queue-es-2027.json", es_blob, self.glossary)])
        _, _, gloss_hits = bp._check_glossary_compliance("intent-queue-es-2027.json", "", es_blob, self.glossary)
        self.assertEqual([], [f.to_dict() for f in gloss_hits])
        self.assertEqual([], [f.to_dict() for f in bp._check_register_consistency("intent-queue-es-2027.json", es_blob, self.glossary, target_register="neutral")])

        # Positive Canon v7.1 Spanish invariants present across the deck
        for term in ("15 capítulos + epílogo", "$0.99", "$3.99", "2027", "Neo-Citania", "158.ª hoja", "Protocolo 23-R", "Espiral de la Serpiente", "432 Hz", "528 Hz", "Made with AI"):
            self.assertIn(term, es_blob)
        self.assertRegex(es_blob, r"Kora\s+Vega[^.!?\n]{0,160}\bpareja\b|\bpareja\b[^.!?\n]{0,160}Kora\s+Vega")

        # Negative canary: Spanish Canon/brand/store/exact-date drifts must fail closed in validate_queue
        for label, bad_copy in (
            ("es-kora-hermana", "Kora Vega es la hermana de Mileo Chen en Neo-Citania (2027). Made with AI."),
            ("es-chapter-drift", "Código Fracturado tiene doce capítulos en 2027. Made with AI."),
            ("es-brand-cripto", "Compra Código Fracturado con criptoactivos en Solana (2027). Made with AI."),
            ("es-store-exact-date", "Disponible en Amazon el 15 de marzo de 2027. Made with AI."),
        ):
            with self.subTest(case=label):
                card = _minimal_valid_card(
                    target_url="https://goalworld.fun/es/book",
                    ref="es-h01",
                    x_post=f"{bad_copy}\nhttps://goalworld.fun/es/book?ref=es-h01",
                )
                _, _, summary = ideck.validate_queue(_minimal_queue(card))
                self.assertGreater(summary["errors"], 0, f"Expected error for {label}")

    def test_es_queue_ref_es_url_attribution_and_surface_contract(self):
        cards, issues, summary = ideck.validate_queue(self.es_queue)
        self.assertEqual(0, summary["errors"], f"Unexpected errors: {issues}")
        self.assertEqual({"es-book", "es-universe"}, set(summary["surfaces"]))

        seen_refs = []
        for c in cards:
            self.assertRegex(c.ref, r"^es-h(?:0[1-9]|1[0-2])$")
            seen_refs.append(c.ref)
            self.assertRegex(c.tracked_url, r"^https://goalworld\.fun/es/(?:book|universe)\?ref=es-h(?:0[1-9]|1[0-2])$")
            self.assertIn(c.tracked_url, c.x_post_composed)
            self.assertIn(c.tracked_url, c.meta_threads_copy)
            self.assertEqual(f"{c.surface}:{c.ref}", c.source_tag)
            kind, page, channel, hook_id, src_tag = ideck.parse_source_tag(c.source_tag)
            self.assertEqual("attributed", kind)
            self.assertEqual(c.surface, page)
            self.assertEqual("es", channel)
            self.assertEqual(c.ref.split("-", 1)[1], hook_id)
            self.assertEqual(c.source_tag, src_tag)
        self.assertEqual([f"es-h{i:02d}" for i in range(1, 13)], seen_refs)

        # Verify site.js zero-cookie attribution resolves /es/book?ref=es-h01 and /es/universe?ref=es-h02 identically
        js_path_json = json.dumps(SITE_JS_PATH)
        res = _run_node_json(f"""
const fs = require("node:fs");
const vm = require("node:vm");
const code = fs.readFileSync({js_path_json}, "utf8");
const sandbox = {{
  window: {{ matchMedia: () => ({{ matches: true }}), location: {{ search: "", pathname: "/es/book.html", hash: "" }}, addEventListener: () => {{}} }},
  document: {{ querySelector: () => null, querySelectorAll: () => [], getElementById: () => null, addEventListener: () => {{}}, documentElement: {{ clientHeight: 800, lang: "es" }} }},
  location: {{ hash: "" }},
  matchMedia: () => ({{ matches: true }}),
  URLSearchParams,
  fetch: () => Promise.resolve({{ ok: true, json: () => Promise.resolve({{}}) }}),
}};
sandbox.window.window = sandbox.window;
sandbox.self = sandbox.window;
sandbox.globalThis = sandbox;
vm.runInNewContext(code, sandbox);
const A = sandbox.window.GWAttribution;
console.log(JSON.stringify({{
  esBook: A.resolveSource("?ref=es-h01", "/es/book", "es-book-page"),
  esUniverse: A.resolveSource("?ref=es-h02", "/es/universe", "es-universe-page"),
}}));
""")
        self.assertEqual("es-book:es-h01", res["esBook"])
        self.assertEqual("es-universe:es-h02", res["esUniverse"])

    def test_es_queue_blocks_nfd_zero_width_and_spanish_canon_forbidden_terms(self):
        # Every Spanish Canon v7.1 forbidden category + NFD/zero-width/combining-mark bypass must fail closed
        cases = [
            ("zw-hermana", "Kora Vega es la h\u200bermana de Mileo en Neo-Citania (2027). Made with AI."),
            ("combining-hermana", "Kora Vega es la h\u0301ermana de Mileo en Neo-Citania (2027). Made with AI."),
            ("hermanastra", "Kora Vega es la hermanastra de Mileo en Neo-Citania (2027). Made with AI."),
            ("zw-cripto", "Accede con cr\u200bipto en 2027. Made with AI."),
            ("billetera-digital", "Sin billetera digital para leer en 2027. Made with AI."),
            ("zw-solana", "Edición en Sol\u200bana para 2027. Made with AI."),
            ("combining-solana", "Edición en S\u0301olana para 2027. Made with AI."),
            ("store-casa-del-libro", "Disponible en Casa del Libro en 2027. Made with AI."),
            ("store-buscalibre", "Encuéntralo en Buscalibre en 2027. Made with AI."),
            ("store-mercado-libre", "Encuéntralo en Mercado Libre en 2027. Made with AI."),
            ("store-google-play-books", "Disponible en Google Play Books en 2027. Made with AI."),
            ("nfd-zw-exact-date", "Llega en oton\u200b\u0303o 2027 para lectores. Made with AI."),
            ("es-quarter-date", "Estreno en el primer trimestre de 2027. Made with AI."),
            ("es-stale-year", "Lanzamiento oficial en 2026 de Código Fracturado. Made with AI."),
            ("nfd-zw-chapter-drift", "Código Fracturado tiene doce capi\u200b\u0301tulos en 2027. Made with AI."),
            ("nfd-zw-ai-voice", "Avance con narraci\u043e\u0301n sinte\u200b\u0301tica en 2027. Made with AI."),
        ]
        for label, bad_copy in cases:
            with self.subTest(case=label):
                card = _minimal_valid_card(
                    target_url="https://goalworld.fun/es/universe",
                    ref="es-h01",
                    x_post=f"{bad_copy}\nhttps://goalworld.fun/es/universe?ref=es-h01",
                )
                q = _minimal_queue(card)
                q["language"] = "es"
                _, _, summary = ideck.validate_queue(q)
                self.assertGreater(summary["errors"], 0, f"Expected ES Canon v7.1 error for {label!r}")

        # Confirm strict CLI refuses to write HTML when an ES queue violates Canon v7.1
        with tempfile.TemporaryDirectory() as tmp:
            bad_q_path = os.path.join(tmp, "bad_es_queue.json")
            out_html = os.path.join(tmp, "blocked_es.html")
            bad_card = _minimal_valid_card(
                target_url="https://goalworld.fun/es/universe",
                ref="es-h01",
                x_post="Encuéntralo en Casa del Libro en oton\u200b\u0303o 2027. Made with AI.\nhttps://goalworld.fun/es/universe?ref=es-h01",
            )
            bad_q = _minimal_queue(bad_card)
            bad_q["language"] = "es"
            with open(bad_q_path, "w", encoding="utf-8") as fh:
                json.dump(bad_q, fh)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = ideck.main(["build", "--queue", bad_q_path, "--strict", "--out-html", out_html])
            self.assertEqual(1, rc)
            self.assertFalse(os.path.exists(out_html))


if __name__ == "__main__":
    unittest.main()
