"""Comprehensive unittest suite for the Fractured Code Reader Accessibility,
Typography & Canon v7.1 Audit CLI (tools/reader_a11y_canon_audit.py).

Run: python3 -m unittest discover -s goalworld_site/tools/tests -v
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

TOOLS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE_DIR = os.path.dirname(TOOLS_DIR)
DIST_DIR = os.path.join(SITE_DIR, "dist")
CLI_PATH = os.path.join(TOOLS_DIR, "reader_a11y_canon_audit.py")

sys.path.insert(0, TOOLS_DIR)
import reader_a11y_canon_audit as audit


def run_cli_inproc(argv):
    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = audit.main(argv)
    return code, stdout.getvalue(), stderr.getvalue()


class TestWcagContrastMath(unittest.TestCase):
    def test_reference_black_white_and_identical(self):
        self.assertAlmostEqual(21.0, audit.contrast_ratio((255, 255, 255), (0, 0, 0)), places=2)
        self.assertAlmostEqual(1.0, audit.contrast_ratio((128, 128, 128), (128, 128, 128)), places=4)

    def test_wcag_aa_boundary_gray_on_white(self):
        # WCAG canonical boundary: #767676 on #ffffff is 4.54:1 (AA), #777777 is 4.48:1 (FAIL)
        c_pass = audit.parse_css_color("#767676")
        c_fail = audit.parse_css_color("#777777")
        white = audit.parse_css_color("#fff")
        self.assertGreaterEqual(audit.contrast_ratio(c_pass[:3], white[:3]), 4.5)
        self.assertLess(audit.contrast_ratio(c_fail[:3], white[:3]), 4.5)

    def test_css_color_formats_and_alpha_compositing(self):
        self.assertEqual((255, 0, 170, 1.0), audit.parse_css_color("#f0a"))
        c_rgba = audit.parse_css_color("rgba(244, 244, 246, 0.5)")
        self.assertIsNotNone(c_rgba)
        blended = audit.composite_rgba(c_rgba, (0.0, 0.0, 0.0))
        self.assertAlmostEqual(122.0, blended[0], places=1)
        c_css4 = audit.parse_css_color("rgb(243 234 216 / 100%)")
        self.assertEqual((243.0, 234.0, 216.0, 1.0), c_css4)

        # Paper Sepia accent #8a4b08 on #f3ead8 -> 5.69:1 (AA >= 4.5, below AAA 7.0)
        accent = audit.parse_css_color("#8a4b08")[:3]
        sepia_bg = audit.parse_css_color("#f3ead8")[:3]
        ratio = audit.contrast_ratio(accent, sepia_bg)
        self.assertGreater(ratio, 5.6)
        self.assertLess(ratio, 5.8)

    def test_hsl_hsla_important_and_malformed_color_rejection(self):
        # HSL/HSLA in CSS Color 3 (comma) and CSS Color 4 (space / slash) + angle units
        green = audit.parse_css_color("hsl(120, 100%, 50%)")
        self.assertIsNotNone(green)
        self.assertAlmostEqual(0.0, green[0], places=1)
        self.assertAlmostEqual(255.0, green[1], places=1)
        self.assertAlmostEqual(0.0, green[2], places=1)
        self.assertAlmostEqual(1.0, green[3], places=3)

        cyan_half = audit.parse_css_color("hsla(0.5turn 100% 50% / 50%)")
        self.assertIsNotNone(cyan_half)
        self.assertAlmostEqual(0.0, cyan_half[0], places=1)
        self.assertAlmostEqual(255.0, cyan_half[1], places=1)
        self.assertAlmostEqual(255.0, cyan_half[2], places=1)
        self.assertAlmostEqual(0.5, cyan_half[3], places=3)

        # rad & grad hue units + trailing !important stripping
        self.assertIsNotNone(audit.parse_css_color("hsl(200grad 100% 50%) !important"))
        self.assertIsNotNone(audit.parse_css_color("hsl(3.14159rad 100% 50%)"))
        self.assertEqual((255.0, 255.0, 255.0, 1.0), audit.parse_css_color("#ffffff !important"))
        self.assertEqual((255.0, 0.0, 0.0, 0.5), audit.parse_css_color("rgb(255 0 0 / 50%) !important"))

        # Malformed mixed comma/slash syntax, extra slashes, empty tokens, non-finite numbers
        for bad in (
            "rgb(255, 0, 0 / 0.5)",
            "rgb(255 0 0 / 0.5 / 0.5)",
            "rgb(255, , 0)",
            "rgb(nan, 0, 0)",
            "rgba(0, 0, 0, inf)",
            "hsl(badunit, 50%, 50%)",
        ):
            self.assertIsNone(audit.parse_css_color(bad), f"Expected None for malformed color: {bad}")

    def test_css_comments_declarations_nested_vars_and_units(self):
        # Comment stripper preserves /* */ inside quoted strings and drops unclosed EOF comments
        css = 'body { content: "/* keep */"; /* drop */ color: #fff; } /* unclosed eof'
        stripped = audit.strip_css_comments(css)
        self.assertIn('"/* keep */"', stripped)
        self.assertNotIn("drop", stripped)
        self.assertNotIn("unclosed", stripped)

        # Declaration splitter respects semicolons inside quotes and url(...) parens
        decls = audit.parse_declarations(
            'background-image: url("data:image/svg+xml;utf8,<svg/>"); content: "a;b"; --r-ink: #fff !important;'
        )
        self.assertEqual('url("data:image/svg+xml;utf8,<svg/>")', decls["background-image"])
        self.assertEqual('"a;b"', decls["content"])
        self.assertEqual("#fff !important", decls["--r-ink"])

        # Nested var() with functional color fallback, !important stripping, cycle breaking, word boundary
        scopes = [{"--a": "var(--b)", "--b": "var(--a, #123456)", "--ok": "#abcdef !important"}]
        self.assertEqual(
            "rgba(244, 244, 246, 0.94)",
            audit.resolve_css_var("var(--missing, var(--also-missing, rgba(244, 244, 246, 0.94)))", scopes),
        )
        self.assertEqual("#123456", audit.resolve_css_var("var(--a)", scopes))
        self.assertEqual("#abcdef", audit.resolve_css_var("var(--ok) !important", scopes))
        self.assertEqual("foo-var(--ok)", audit.resolve_css_var("foo-var(--ok)", scopes))

        # parse_number_with_unit handles !important and rejects non-finite values
        self.assertAlmostEqual(1.8, audit.parse_number_with_unit("1.8 !important"), places=3)
        self.assertAlmostEqual(66.0, audit.parse_number_with_unit("66ch !important", "ch"), places=3)
        self.assertIsNone(audit.parse_number_with_unit("nan"))


class TestReaderA11yCanonAudit(unittest.TestCase):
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

    def _clone_dist(self) -> tempfile.TemporaryDirectory:
        td = tempfile.TemporaryDirectory()
        dst = os.path.join(td.name, "dist")
        os.makedirs(os.path.join(dst, "assets", "css"), exist_ok=True)
        os.makedirs(os.path.join(dst, "assets", "js"), exist_ok=True)
        for fn in ("book.html", "reader.html", "dossier.html", "press.html", "site.webmanifest"):
            src = os.path.join(DIST_DIR, fn)
            if os.path.isfile(src):
                shutil.copy2(src, os.path.join(dst, fn))
        shutil.copy2(
            os.path.join(DIST_DIR, "assets", "css", "site.css"),
            os.path.join(dst, "assets", "css", "site.css"),
        )
        for fn in ("site.js", "reader-ui.js", "live-feed-render.js"):
            src = os.path.join(DIST_DIR, "assets", "js", fn)
            if os.path.isfile(src):
                shutil.copy2(src, os.path.join(dst, "assets", "js", fn))
        return td

    def _mutate_file(self, dist_root: str, rel_path: str, transform) -> None:
        full = os.path.join(dist_root, rel_path)
        with open(full, encoding="utf-8") as f:
            text = f.read()
        updated = transform(text)
        self.assertNotEqual(text, updated, f"Test mutation did not change {rel_path}")
        with open(full, "w", encoding="utf-8") as f:
            f.write(updated)

    def _finding_ids(self, report: dict) -> set[str]:
        return {f["check_id"] for f in report["findings"]}

    # ---- Positive tests on real built dist/ ----

    def test_real_dist_passes_strict_and_json_cli(self):
        proc = subprocess.run(
            [sys.executable, CLI_PATH, "--strict", "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, proc.returncode, f"CLI failed:\n{proc.stdout}\n{proc.stderr}")
        payload = json.loads(proc.stdout)
        self.assertEqual("PASS", payload["summary"]["status"])
        self.assertEqual(0, payload["summary"]["errors"])
        self.assertEqual(0, payload["summary"]["warnings"])
        self.assertIn("book.html", payload["audited_pages"])
        self.assertIn("reader.html", payload["audited_pages"])
        self.assertGreaterEqual(payload["summary"]["contrast_pairs_checked"], 16)
        self.assertEqual(
            payload["summary"]["contrast_pairs_checked"],
            payload["summary"]["contrast_aa_passed"],
        )
        # All 4 primary body/prose pairs must reach WCAG AAA (>= 7.0:1)
        primary = [c for c in payload["contrast"] if c["is_primary_prose"]]
        self.assertEqual({"root", "obsidian", "terminal", "sepia"}, {c["theme"] for c in primary})
        for item in primary:
            self.assertTrue(item["passes_aaa"], f"Primary prose in {item['theme']} fell below AAA: {item}")

        # Human-readable --strict mode also passes cleanly
        code, out, err = run_cli_inproc(["--strict"])
        self.assertEqual(0, code, err)
        self.assertIn("VERDICT: PASS (strict mode)", out)
        self.assertIn("WCAG 2.1 Contrast Matrix", out)

    # ---- Negative regressions: Contrast ----

    def test_regression_low_contrast_theme_fails_aa(self):
        with self._clone_dist() as td:
            dist = os.path.join(td, "dist")
            # Reintroduce old Paper Sepia gold accent (#e5a93c on #f3ead8 -> 1.74:1 FAIL)
            self._mutate_file(
                dist,
                "assets/css/site.css",
                lambda s: s.replace("--r-accent: #8a4b08;", "--r-accent: #e5a93c;"),
            )
            code, out, _ = run_cli_inproc([dist, "--strict", "--json"])
            self.assertEqual(1, code)
            rep = json.loads(out)
            self.assertIn("contrast-aa-fail-sepia-accent_link", self._finding_ids(rep))

    def test_regression_sub_aaa_primary_prose_warns_and_fails_strict_only(self):
        with self._clone_dist() as td:
            dist = os.path.join(td, "dist")
            # Set Obsidian prose ink to #888a92 (~5.5:1 on #0f1117 — passes AA, below AAA 7.0)
            self._mutate_file(
                dist,
                "assets/css/site.css",
                lambda s: s.replace("--r-ink: rgba(244, 244, 246, 0.94);", "--r-ink: #888a92;"),
            )
            code_std, out_std, _ = run_cli_inproc([dist, "--json"])
            rep_std = json.loads(out_std)
            self.assertEqual(0, code_std, "Standard mode should allow AA-only warning without exit 1")
            self.assertIn("contrast-aaa-prose-warn-obsidian", self._finding_ids(rep_std))

            code_strict, _, _ = run_cli_inproc([dist, "--strict", "--json"])
            self.assertEqual(1, code_strict, "--strict mode must fail on sub-AAA primary body prose")

    def test_regression_missing_light_color_scheme_on_sepia(self):
        with self._clone_dist() as td:
            dist = os.path.join(td, "dist")
            self._mutate_file(
                dist,
                "assets/css/site.css",
                lambda s: s.replace("color-scheme: light;", ""),
            )
            code, out, _ = run_cli_inproc([dist, "--strict", "--json"])
            self.assertEqual(1, code)
            self.assertIn("contrast-light-color-scheme-sepia", self._finding_ids(json.loads(out)))

    # ---- Negative regressions: Reader Controls & A11y ----

    def test_regression_missing_aria_label_and_pressed_on_reader_controls(self):
        with self._clone_dist() as td:
            dist = os.path.join(td, "dist")
            self._mutate_file(
                dist,
                "book.html",
                lambda s: s.replace('aria-label="Small font size"', "").replace(
                    'data-reader-theme="sepia" aria-pressed="false"',
                    'data-reader-theme="sepia"',
                ),
            )
            code, out, _ = run_cli_inproc([dist, "--strict", "--json"])
            self.assertEqual(1, code)
            ids = self._finding_ids(json.loads(out))
            self.assertIn("a11y-size-descriptive-name", ids)
            self.assertIn("a11y-control-aria-pressed", ids)

    def test_regression_non_focusable_control_duplicate_id_and_missing_skip_link(self):
        with self._clone_dist() as td:
            dist = os.path.join(td, "dist")
            self._mutate_file(
                dist,
                "reader.html",
                lambda s: s.replace(
                    'data-reader-size="lg"',
                    'data-reader-size="lg" tabindex="-1"',
                )
                .replace('<a class="skip-link" href="#main">Skip to content</a>', "")
                .replace('<section class="section-tight" id="reader-room">', '<section class="section-tight" id="waitlist">'),
            )
            code, out, _ = run_cli_inproc([dist, "--strict", "--json"])
            self.assertEqual(1, code)
            ids = self._finding_ids(json.loads(out))
            self.assertIn("a11y-control-focusable", ids)
            self.assertIn("a11y-skip-link", ids)
            self.assertIn("a11y-duplicate-ids", ids)

    def test_regression_js_hidden_live_region_anti_pattern(self):
        with self._clone_dist() as td:
            dist = os.path.join(td, "dist")
            self._mutate_file(
                dist,
                "assets/js/reader-ui.js",
                lambda s: s + "\n/* regression */ function bad(el) { el.hidden = true; }\n",
            )
            code, out, _ = run_cli_inproc([dist, "--strict", "--json"])
            self.assertEqual(1, code)
            self.assertIn("a11y-js-toast-hidden", self._finding_ids(json.loads(out)))

    # ---- Negative regressions: Typography & Mobile Resilience ----

    def test_regression_missing_prefers_reduced_motion(self):
        with self._clone_dist() as td:
            dist = os.path.join(td, "dist")
            self._mutate_file(
                dist,
                "assets/css/site.css",
                lambda s: re.sub(r"@media\s*\(prefers-reduced-motion:\s*reduce\)", "@media (min-width: 9999px)", s),
            )
            code, out, _ = run_cli_inproc([dist, "--strict", "--json"])
            self.assertEqual(1, code)
            self.assertIn("a11y-prefers-reduced-motion", self._finding_ids(json.loads(out)))

    def test_regression_broken_focus_visible_mobile_480_and_typography_bounds(self):
        with self._clone_dist() as td:
            dist = os.path.join(td, "dist")
            self._mutate_file(
                dist,
                "assets/css/site.css",
                lambda s: s.replace("@media (max-width: 480px)", "@media (max-width: 600px)")
                .replace("--r-line-height: 1.8;", "--r-line-height: 1.15;")
                .replace("max-width: 66ch;", "max-width: 110ch;")
                + "\n:focus-visible { outline: none; }\n",
            )
            code, out, _ = run_cli_inproc([dist, "--strict", "--json"])
            self.assertEqual(1, code)
            ids = self._finding_ids(json.loads(out))
            self.assertIn("mobile-480-breakpoint", ids)
            self.assertIn("typo-reader-line-height-standard", ids)
            self.assertIn("typo-reader-measure", ids)
            self.assertIn("a11y-focus-visible-global", ids)

    # ---- Negative regressions: Canon v7.1 & Brand Separation ----

    def test_regression_canon_v71_drift_kora_sister_chapters_price_date(self):
        with self._clone_dist() as td:
            dist = os.path.join(td, "dist")
            self._mutate_file(
                dist,
                "book.html",
                lambda s: s.replace("his partner in the resistance", "his sister in the resistance")
                .replace("15 chapters + epilogue", "12 chapters")
                .replace("$0.99", "$1.99")
                .replace("Releasing 2027", "Releasing February 8, 2027"),
            )
            code, out, _ = run_cli_inproc([dist, "--strict", "--json"])
            self.assertEqual(1, code)
            ids = self._finding_ids(json.loads(out))
            self.assertIn("canon-kora-sister", ids)
            self.assertIn("canon-chapters-epilogue", ids)
            self.assertIn("canon-price-launch", ids)
            self.assertIn("canon-exact-date-forbidden", ids)

    def test_regression_crypto_goalchain_leak_on_book_and_js(self):
        with self._clone_dist() as td:
            dist = os.path.join(td, "dist")
            self._mutate_file(
                dist,
                "book.html",
                lambda s: s.replace("</body>", "<p>Powered by GoalChain on Solana.</p></body>"),
            )
            self._mutate_file(
                dist,
                "assets/js/site.js",
                lambda s: s + "\nvar leak = 'connect wallet';\n",
            )
            code, out, _ = run_cli_inproc([dist, "--strict", "--json"])
            self.assertEqual(1, code)
            ids = self._finding_ids(json.loads(out))
            self.assertIn("canon-brand-goalchain", ids)
            self.assertIn("canon-brand-solana", ids)
            self.assertIn("canon-js-brand-wallet", ids)

    # ---- Negative regressions: Kit Form 10366763 ----

    def test_regression_missing_or_corrupted_kit_form_10366763(self):
        with self._clone_dist() as td:
            dist = os.path.join(td, "dist")
            self._mutate_file(
                dist,
                "book.html",
                lambda s: s.replace('data-sv-form="10366763"', 'data-sv-form="00000000"'),
            )
            self._mutate_file(
                dist,
                "reader.html",
                lambda s: s.replace(
                    'action="https://app.kit.com/forms/10366763/subscriptions"',
                    'action="https://example.com/wrong"',
                ),
            )
            code, out, _ = run_cli_inproc([dist, "--strict", "--json"])
            self.assertEqual(1, code)
            ids = self._finding_ids(json.loads(out))
            self.assertIn("kit-form-10366763-missing", ids)
            self.assertIn("kit-form-action", ids)

    # ---- Negative regressions: CLI Usage / Bad Path (Exit Code 2) ----

    def test_bad_cli_path_missing_core_files_and_unknown_flag_exit_2(self):
        # 1. Non-existent dist path
        code, _, err = run_cli_inproc(["/nonexistent/path/to/dist", "--strict"])
        self.assertEqual(2, code)
        self.assertIn("does not exist", err)

        # 2. Directory missing book.html
        with tempfile.TemporaryDirectory() as td:
            code2, _, err2 = run_cli_inproc([td])
            self.assertEqual(2, code2)
            self.assertIn("book.html", err2)

            # 3. Has book.html but missing assets/css/site.css
            with open(os.path.join(td, "book.html"), "w", encoding="utf-8") as f:
                f.write("<html></html>")
            code3, _, err3 = run_cli_inproc([td])
            self.assertEqual(2, code3)
            self.assertIn("site.css", err3)

        # 4. Unknown CLI flag exits 2
        proc = subprocess.run(
            [sys.executable, CLI_PATH, "--unknown-flag-xyz"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(2, proc.returncode)

    # ---- Negative regressions: Hardening (Parser, A11y, CSS HSL/Nested Var, Canon v7.1) ----

    def test_regression_parser_inert_dom_hidden_subtrees_and_accessible_names(self):
        html_doc = """<!doctype html>
        <html lang="en"><head>
          <title>Reader Audit Fixture</title>
          <meta name="viewport" content="width=device-width, initial-scale=1">
          <meta name="twitter:title" content="Twitter Meta Title Token">
          <meta property="og:image:alt" content="OG Image Alt Token">
          <script type="application/ld+json">{"@type":"Book","name":"Fractured Code"}</script>
        </head><body>
          <a class="skip-link" href="#main">Skip</a>
          <header><nav aria-label="Primary"><a href="/">Home</a></nav></header>
          <main id="main">
            <h1>Title</h1>
            <template><div id="main">Inert template Solana leak</div></template>
            <noscript><p id="main">Inert noscript GoalChain leak</p></noscript>
            <button id="icon-only"><span aria-hidden="true">X</span></button>
            <button id="img-btn"><img src="/x.png" alt="Close reader"></button>
            <label><input id="empty-wrap" type="text"></label>
            <label>Email address <input id="good-wrap" type="email"></label>
            <div hidden><button id="hidden-btn">Hidden action</button></div>
            <div aria-hidden="true"><button id="aria-hidden-btn">Aria hidden</button></div>
            <div role="region" id="no-content-name">Inner prose only</div>
            <span id="dup">First label</span><span id="dup">Second label</span>
            <button id="ref-btn" aria-labelledby="dup"></button>
          </main>
          <footer>Unclosed tail"""
        p = audit.PageAuditParser()
        p.feed(html_doc)
        p.close()

        # Inert <template>/<noscript> ignored; twitter:title & og:image:alt included; JSON-LD captured
        self.assertNotIn("Solana", p.visible_text)
        self.assertNotIn("GoalChain", p.visible_text)
        self.assertIn("Twitter Meta Title Token", p.visible_text)
        self.assertIn("OG Image Alt Token", p.visible_text)
        self.assertEqual(1, len(p.jsonld_texts))
        self.assertIn("Fractured Code", p.jsonld_texts[0])
        # Duplicate #main only existed inside <template>/<noscript> -> must NOT appear as duplicate ID
        self.assertEqual(1, p.all_ids.count("main"))

        by_id = {el.attrs.get("id"): el for el in p.elements if el.attrs.get("id")}
        # aria-hidden icon text excluded; non-decorative <img alt> included
        self.assertEqual("", audit.accessible_name(by_id["icon-only"], p))
        self.assertEqual("Close reader", audit.accessible_name(by_id["img-btn"], p))
        # Empty wrapping <label> no longer returns fake "wrapped-label"
        self.assertEqual("", audit.accessible_name(by_id["empty-wrap"], p))
        self.assertEqual("Email address", audit.accessible_name(by_id["good-wrap"], p))
        # allow_content=False suppresses inner text; aria-labelledby resolves first matching ID
        self.assertEqual("", audit.accessible_name(by_id["no-content-name"], p, allow_content=False))
        self.assertEqual("First label", audit.accessible_name(by_id["ref-btn"], p, allow_content=False))
        # hidden / aria-hidden subtrees are not keyboard focusable
        self.assertFalse(audit.is_keyboard_focusable(by_id["hidden-btn"]))
        self.assertFalse(audit.is_keyboard_focusable(by_id["aria-hidden-btn"]))
        # Unclosed <footer> finalized by close()
        footers = [el for el in p.elements if el.tag == "footer"]
        self.assertEqual("Unclosed tail", footers[0].text)

        # End-to-end: hiding reader controls via aria-hidden fails focusability, and empty <label> fails a11y-input-label
        findings = audit.audit_reader_a11y("fixture.html", p, require_reader_controls=False)
        fids = {f.check_id for f in findings}
        self.assertIn("a11y-button-name", fids)
        self.assertIn("a11y-input-label", fids)

    def test_regression_expanded_canon_v71_dates_kora_negation_stores_and_brand_leaks(self):
        # Verify negated Kora partner regex directly
        self.assertIsNone(audit.KORA_PARTNER_RX.search("Kora Vega is not his partner in the resistance."))
        self.assertIsNone(audit.KORA_PARTNER_RX.search("Kora Vega is no longer his partner."))
        self.assertIsNone(audit.KORA_PARTNER_RX.search("Never partner with Kora Vega."))
        self.assertIsNotNone(audit.KORA_PARTNER_RX.search("Kora Vega, his partner in the resistance."))

        with self._clone_dist() as td:
            dist = os.path.join(td, "dist")
            self._mutate_file(
                dist,
                "book.html",
                lambda s: s.replace("partner", "not partner").replace(
                    "</body>",
                    (
                        "<p>Q1 2027 release on 08.02.2027 in Neo\u2013Veridia. "
                        "Available now on Audible, Google Play Books, Bookshop.org; pre-ordering open. "
                        "Powered by on-chain smart contracts, cryptocurrency staking, airdrop, memecoin. "
                        "Kora Vega fled the sector. Later she was called his sister.</p></body>"
                    ),
                ),
            )
            code, out, _ = run_cli_inproc([dist, "--strict", "--json"])
            self.assertEqual(1, code)
            ids = self._finding_ids(json.loads(out))
            for expected in (
                "canon-kora-partner",
                "canon-kora-sister",
                "canon-exact-date-forbidden",
                "canon-neo-veridia-forbidden",
                "canon-store-available-now",
                "canon-store-audible",
                "canon-store-google-play-books",
                "canon-store-bookshop",
                "canon-store-preorder",
                "canon-brand-onchain",
                "canon-brand-smart-contract",
                "canon-brand-crypto",
                "canon-brand-staking",
                "canon-brand-airdrop",
                "canon-brand-memecoin",
            ):
                self.assertIn(expected, ids, f"Missing expected hardened finding: {expected}")

    def test_regression_css_hsl_important_and_nested_var_contrast(self):
        with self._clone_dist() as td:
            dist = os.path.join(td, "dist")
            # Replace Sepia accent with low-contrast HSL via nested var() + !important
            self._mutate_file(
                dist,
                "assets/css/site.css",
                lambda s: s.replace(
                    "--r-accent: #8a4b08;",
                    "--r-accent: var(--unset-accent, var(--unset-2, hsl(40 70% 70%))) !important;",
                ),
            )
            code, out, _ = run_cli_inproc([dist, "--strict", "--json"])
            self.assertEqual(1, code)
            ids = self._finding_ids(json.loads(out))
            self.assertIn("contrast-aa-fail-sepia-accent_link", ids)


if __name__ == "__main__":
    unittest.main()
