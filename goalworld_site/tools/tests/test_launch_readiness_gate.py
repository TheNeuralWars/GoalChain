"""Comprehensive unittest suite for goalworld_site/tools/launch_readiness_gate.py.

Covers:
  - End-to-end positive pass on real built goalworld_site/dist/ (table, --json, --build, --strict)
  - Negative regressions for every launch gate:
      * Gate 1: Unresolved template placeholders
      * Gate 2: Strict vs non-strict warning behavior via site_health_audit.py
      * Gate 3: Broken internal links via check_links.py
      * Gate 4: Blocking banned strings & reader-surface warning escalation
      * Gate 5: Malformed JSON-LD, missing @context/@type, 404 JSON-LD, broken/wrong-origin/
                missing sitemap.xml URLs, missing/empty/blocking robots.txt & llms.txt
      * Gate 6: Missing/corrupted/empty press-kit.zip, missing media contents,
                ZIP path-traversal & symlink attacks, crypto/canon leaks in archive text files
      * Gate 7: Missing/tampered Kit form 10366763, missing double opt-in messaging,
                Canon v7.1 regressions across book.html & universe.html, mirror drift
  - Bad CLI paths and invalid arguments (clean exit code 2)

Run:
  python3 -m unittest discover -s goalworld_site/tools/tests -v
"""

from __future__ import annotations

import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout

TOOLS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE_DIR = os.path.dirname(TOOLS_DIR)
DIST_DIR = os.path.join(SITE_DIR, "dist")
GATE_SCRIPT = os.path.join(TOOLS_DIR, "launch_readiness_gate.py")

sys.path.insert(0, TOOLS_DIR)
import launch_readiness_gate as lrg


def _run_main_captured(argv: list[str]) -> tuple[int, str, str]:
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    with redirect_stdout(out_buf), redirect_stderr(err_buf):
        rc = lrg.main(argv)
    return rc, out_buf.getvalue(), err_buf.getvalue()


def _clone_dist(dst_root: str) -> str:
    target = os.path.join(dst_root, "dist")
    shutil.copytree(DIST_DIR, target)
    return target


def _write_text(path: str, content: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)


def _read_text(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


class TestLaunchReadinessGatePositive(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        res = subprocess.run(
            ["node", os.path.join(SITE_DIR, "build.mjs")],
            cwd=SITE_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            raise AssertionError(f"build.mjs failed:\n{res.stdout}\n{res.stderr}")

    def test_real_dist_passes_all_7_gates_strict_table_and_json(self) -> None:
        # Subprocess CLI verification (table mode)
        proc = subprocess.run(
            [sys.executable, GATE_SCRIPT, DIST_DIR, "--strict"],
            cwd=SITE_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, proc.returncode, f"Gate failed:\n{proc.stdout}\n{proc.stderr}")
        self.assertIn("VERDICT: PASS (7/7 gates passed, 0 errors, 0 warnings)", proc.stdout)

        # Subprocess CLI verification (--json mode)
        proc_json = subprocess.run(
            [sys.executable, GATE_SCRIPT, DIST_DIR, "--strict", "--json"],
            cwd=SITE_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, proc_json.returncode, f"JSON mode failed:\n{proc_json.stderr}")
        report = json.loads(proc_json.stdout)
        self.assertTrue(report["passed"])
        self.assertEqual("v7.1", report["canon"])
        self.assertEqual(7, report["summary"]["gates_total"])
        self.assertEqual(7, report["summary"]["gates_passed"])
        self.assertEqual(0, report["summary"]["gates_failed"])
        self.assertEqual(0, report["summary"]["errors"])
        self.assertEqual(0, report["summary"]["warnings"])
        self.assertEqual([], report["findings"])

        gate_ids = [g["id"] for g in report["gates"]]
        self.assertEqual(
            [
                "build",
                "site_health",
                "links",
                "banned_strings",
                "seo_structured_data",
                "press_kit_zip",
                "kit_book_funnel",
            ],
            gate_ids,
        )
        by_id = {g["id"]: g for g in report["gates"]}
        self.assertGreaterEqual(by_id["seo_structured_data"]["metrics"]["jsonld_blocks_valid"], 26)
        self.assertEqual(
            by_id["seo_structured_data"]["metrics"]["sitemap_urls"],
            by_id["seo_structured_data"]["metrics"]["canonical_pages"],
        )
        self.assertGreater(by_id["seo_structured_data"]["metrics"]["robots_txt_bytes"], 0)
        self.assertGreater(by_id["seo_structured_data"]["metrics"]["llms_txt_bytes"], 0)
        self.assertGreaterEqual(by_id["press_kit_zip"]["metrics"]["archives_checked"], 1)
        self.assertTrue(by_id["kit_book_funnel"]["metrics"]["kit_endpoint_verified"])
        self.assertTrue(by_id["kit_book_funnel"]["metrics"]["double_opt_in_verified"])
        self.assertTrue(by_id["kit_book_funnel"]["metrics"]["pricing_verified"])

    def test_build_flag_runs_fresh_build_and_passes_strict(self) -> None:
        rc, stdout, stderr = _run_main_captured([DIST_DIR, "--build", "--strict", "--json"])
        self.assertEqual(0, rc, f"--build --strict failed:\n{stdout}\n{stderr}")
        report = json.loads(stdout)
        self.assertTrue(report["passed"])
        self.assertTrue(report["build_requested"])
        build_gate = report["gates"][0]
        self.assertEqual("build", build_gate["id"])
        self.assertEqual("fresh-build", build_gate["metrics"]["mode"])
        self.assertEqual(0, build_gate["metrics"]["build_exit_code"])
        self.assertEqual(0, report["summary"]["errors"])
        self.assertEqual(0, report["summary"]["warnings"])


class TestLaunchReadinessGateRegressions(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not os.path.isdir(DIST_DIR) or not os.path.isfile(os.path.join(DIST_DIR, "index.html")):
            subprocess.run(["node", os.path.join(SITE_DIR, "build.mjs")], cwd=SITE_DIR, check=True)

    def test_malformed_jsonld_and_missing_context_or_type_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dist = _clone_dist(tmp)

            # 1. Malformed JSON-LD on about.html
            about_p = os.path.join(dist, "about.html")
            about_html = _read_text(about_p).replace(
                "</head>",
                '<script type="application/ld+json">{ "broken": true, </script></head>',
            )
            _write_text(about_p, about_html)

            # 2. JSON-LD missing @context on studio.html
            studio_p = os.path.join(dist, "studio.html")
            studio_html = _read_text(studio_p).replace(
                "</head>",
                '<script type="application/ld+json">{"@type":"WebPage","name":"No Context"}</script></head>',
            )
            _write_text(studio_p, studio_html)

            # 3. JSON-LD missing @type on privacy.html
            privacy_p = os.path.join(dist, "privacy.html")
            privacy_html = _read_text(privacy_p).replace(
                "</head>",
                '<script type="application/ld+json">{"@context":"https://schema.org","name":"No Type"}</script></head>',
            )
            _write_text(privacy_p, privacy_html)

            # 4. 404.html carrying JSON-LD
            p404 = os.path.join(dist, "404.html")
            html_404 = _read_text(p404).replace(
                "</head>",
                '<script type="application/ld+json">{"@context":"https://schema.org","@type":"WebPage"}</script></head>',
            )
            _write_text(p404, html_404)

            gate = lrg.run_gate_seo_structured_data(dist, strict=True)
            self.assertEqual("FAIL", gate.status)
            codes = {f.code for f in gate.findings}
            self.assertIn("seo-jsonld-invalid", codes)
            self.assertIn("seo-jsonld-missing-context", codes)
            self.assertIn("seo-jsonld-missing-type", codes)
            self.assertIn("seo-404-has-jsonld", codes)

            rc, stdout, _ = _run_main_captured([dist, "--strict", "--json"])
            self.assertEqual(1, rc)
            self.assertFalse(json.loads(stdout)["passed"])

    def test_broken_sitemap_url_missing_page_and_crawler_files_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dist = _clone_dist(tmp)

            # Corrupt sitemap.xml: replace about.html with ghost URL, add wrong-origin, duplicate, and 404
            sm_path = os.path.join(dist, "sitemap.xml")
            sm = _read_text(sm_path)
            sm = sm.replace(
                "https://goalworld.fun/about.html",
                "https://goalworld.fun/ghost-page-missing.html",
            )
            sm = sm.replace(
                "</urlset>",
                "  <url><loc>https://evil.example/book.html</loc></url>\n"
                "  <url><loc>https://goalworld.fun/book.html</loc></url>\n"
                "  <url><loc>https://goalworld.fun/404.html</loc></url>\n"
                "</urlset>",
            )
            _write_text(sm_path, sm)

            # Break robots.txt (Disallow: / + no Sitemap) and remove llms.txt
            _write_text(os.path.join(dist, "robots.txt"), "User-agent: *\nDisallow: /\n")
            os.remove(os.path.join(dist, "llms.txt"))

            gate = lrg.run_gate_seo_structured_data(dist, strict=True)
            self.assertEqual("FAIL", gate.status)
            codes = {f.code for f in gate.findings}
            self.assertTrue(
                {
                    "seo-sitemap-broken-url",
                    "seo-sitemap-missing-page",
                    "seo-sitemap-wrong-origin",
                    "seo-sitemap-duplicate-url",
                    "seo-sitemap-includes-404",
                    "seo-robots-blocks-all",
                    "seo-robots-no-sitemap",
                    "seo-llms-missing",
                }.issubset(codes),
                f"Missing expected SEO codes; got {codes}",
            )
            rc, _, _ = _run_main_captured([dist, "--strict"])
            self.assertEqual(1, rc)

    def test_corrupted_missing_and_empty_press_kit_zip_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dist = _clone_dist(tmp)
            built_zip = os.path.join(dist, "assets", "img", "press", "press-kit.zip")

            # Case 1: Missing press-kit.zip completely
            os.remove(built_zip)
            g_missing = lrg.run_gate_press_kit_zip(dist, strict=True)
            self.assertEqual("FAIL", g_missing.status)
            self.assertIn("press-zip-missing", {f.code for f in g_missing.findings})

            # Case 2: Corrupted bytes at dist/press-kit.zip
            root_zip = os.path.join(dist, "press-kit.zip")
            with open(root_zip, "wb") as fh:
                fh.write(b"NOT A VALID ZIP PAYLOAD \x00\x01\x02")
            g_corrupt = lrg.run_gate_press_kit_zip(dist, strict=True)
            self.assertEqual("FAIL", g_corrupt.status)
            self.assertIn("press-zip-corrupt", {f.code for f in g_corrupt.findings})

            # Case 3: Empty 0-byte archive file
            with open(root_zip, "wb") as fh:
                fh.write(b"")
            g_zero = lrg.run_gate_press_kit_zip(dist, strict=True)
            self.assertEqual("FAIL", g_zero.status)
            self.assertIn("press-zip-empty-file", {f.code for f in g_zero.findings})

            # Case 4: Valid ZIP container with 0 member files
            with zipfile.ZipFile(root_zip, "w"):
                pass
            g_empty = lrg.run_gate_press_kit_zip(dist, strict=True)
            self.assertEqual("FAIL", g_empty.status)
            self.assertIn("press-zip-no-entries", {f.code for f in g_empty.findings})

            # Case 5: ZIP with only non-media stray file (missing logo & editorial assets)
            with zipfile.ZipFile(root_zip, "w") as zf:
                zf.writestr("press-kit/notes.bin", b"\x89BINARYDATA")
            g_incomplete = lrg.run_gate_press_kit_zip(dist, strict=True)
            self.assertEqual("FAIL", g_incomplete.status)
            codes = {f.code for f in g_incomplete.findings}
            self.assertIn("press-zip-missing-logo", codes)
            self.assertIn("press-zip-missing-expected-contents", codes)

    def test_press_kit_zip_path_traversal_and_symlink_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dist = _clone_dist(tmp)
            os.remove(os.path.join(dist, "assets", "img", "press", "press-kit.zip"))
            evil_zip = os.path.join(dist, "press-kit.zip")

            with zipfile.ZipFile(evil_zip, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("press-kit/goalworld-logo.svg", "<svg></svg>")
                zf.writestr("press-kit/press-cover-fractured-code.jpg", b"\xff\xd8\xff\xe0JPEG")
                zf.writestr("../escape.txt", "traversal attempt")
                zf.writestr("/etc/passwd", "absolute path attempt")
                sym = zipfile.ZipInfo("press-kit/link-to-secret")
                sym.create_system = 3  # Unix
                sym.external_attr = (stat.S_IFLNK | 0o777) << 16
                zf.writestr(sym, "/etc/hosts")

            gate = lrg.run_gate_press_kit_zip(dist, strict=True)
            self.assertEqual("FAIL", gate.status)
            codes = {f.code for f in gate.findings}
            self.assertIn("press-zip-path-traversal", codes)
            self.assertIn("press-zip-symlink", codes)
            rc, _, _ = _run_main_captured([dist, "--strict"])
            self.assertEqual(1, rc)

    def test_press_kit_zip_crypto_and_canon_leaks_in_text_files_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dist = _clone_dist(tmp)
            os.remove(os.path.join(dist, "assets", "img", "press", "press-kit.zip"))
            leaky_zip = os.path.join(dist, "press-kit.zip")

            with zipfile.ZipFile(leaky_zip, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("press-kit/goalworld-logo.svg", "<svg><title>GoalWorld</title></svg>")
                zf.writestr("press-kit/press-cover-fractured-code.jpg", b"\xff\xd8\xff\xe0FAKEJPEG")
                zf.writestr(
                    "press-kit/fact-sheet.txt",
                    (
                        "Fractured Code Fact Sheet\n"
                        "Set in Neo-Veridia where Kora Vega is Mileo's sister.\n"
                        "Powered by GoalChain on Solana with crypto tokens.\n"
                        "Pre-order on Kindle today for $9.99!\n"
                    ),
                )

            gate = lrg.run_gate_press_kit_zip(dist, strict=True)
            self.assertEqual("FAIL", gate.status)
            codes = {f.code for f in gate.findings}
            self.assertTrue(
                {
                    "press-zip-brand-goalchain",
                    "press-zip-brand-solana",
                    "press-zip-brand-crypto",
                    "press-zip-brand-tokens",
                    "press-zip-canon-neo-veridia",
                    "press-zip-canon-kora-sister",
                    "press-zip-store-kindle",
                    "press-zip-claim-preorder",
                    "press-zip-canon-pricing-drift",
                }.issubset(codes),
                f"Missing expected press-kit leak codes; got {codes}",
            )
            rc, stdout, _ = _run_main_captured([dist, "--strict", "--json"])
            self.assertEqual(1, rc)
            self.assertEqual("FAIL", next(g for g in json.loads(stdout)["gates"] if g["id"] == "press_kit_zip")["status"])

    def test_missing_kit_form_10366763_and_double_optin_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dist = _clone_dist(tmp)

            # Tamper with Kit form ID and strip double opt-in notice in book.html + mirror + site.js
            book_p = os.path.join(dist, "book.html")
            book_html = _read_text(book_p)
            book_html = book_html.replace("10366763", "99999999")
            book_html = book_html.replace("Check your inbox and click the confirmation link", "You are subscribed instantly")
            _write_text(book_p, book_html)
            _write_text(os.path.join(dist, "book", "index.html"), book_html)

            js_p = os.path.join(dist, "assets", "js", "site.js")
            js_src = _read_text(js_p).replace("check your email to confirm", "subscribed right away")
            _write_text(js_p, js_src)

            gate = lrg.run_gate_kit_book_funnel(dist, strict=True)
            self.assertEqual("FAIL", gate.status)
            codes = {f.code for f in gate.findings}
            self.assertIn("funnel-kit-form-10366763-missing", codes)
            self.assertIn("funnel-double-optin-html-missing", codes)
            self.assertIn("funnel-double-optin-js-missing", codes)
            self.assertFalse(gate.metrics["kit_endpoint_verified"])
            self.assertFalse(gate.metrics["double_opt_in_verified"])

            rc, _, _ = _run_main_captured([dist, "--strict"])
            self.assertEqual(1, rc)

    def test_canon_v71_violations_and_crypto_leaks_on_book_and_universe_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dist = _clone_dist(tmp)

            # Inject Canon v7.1 + crypto leaks onto book.html (and cause mirror drift)
            book_p = os.path.join(dist, "book.html")
            book_html = _read_text(book_p).replace(
                "</body>",
                "<p>Kora Vega is Mileo's sister in 14 chapters releasing 2026 on Solana and GoalChain for $4.99.</p></body>",
            )
            _write_text(book_p, book_html)

            # Remove $0.99/$3.99 pricing and waitlist CTA from universe.html
            uni_p = os.path.join(dist, "universe.html")
            uni_html = _read_text(uni_p)
            uni_html = uni_html.replace("$0.99", "free").replace("$3.99", "standard")
            uni_html = uni_html.replace("/book.html#waitlist", "/book.html#top")
            _write_text(uni_p, uni_html)
            _write_text(os.path.join(dist, "universe", "index.html"), uni_html)

            gate = lrg.run_gate_kit_book_funnel(dist, strict=True)
            self.assertEqual("FAIL", gate.status)
            codes = {f.code for f in gate.findings}
            self.assertTrue(
                {
                    "canon-kora-sister",
                    "canon-chapter-count-drift",
                    "canon-stale-launch-year",
                    "canon-pricing-drift",
                    "brand-solana",
                    "brand-goalchain",
                    "funnel-book-mirror-drift",
                    "canon-missing-pricing",
                    "funnel-universe-waitlist-missing",
                }.issubset(codes),
                f"Missing expected Canon v7.1 codes; got {codes}",
            )

    def test_unresolved_placeholder_broken_link_and_banned_string_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dist = _clone_dist(tmp)

            # Inject: unresolved placeholder (Gate 1), broken internal link (Gate 3),
            # blocking banned string (Gate 4), and reader-surface warning on book.html (Gate 4)
            about_p = os.path.join(dist, "about.html")
            about_html = _read_text(about_p).replace(
                "</main>",
                '<p>{{UNRESOLVED_TOKEN}} Voice of the Void <a href="/no-such-launch-page-999.html">broken</a></p></main>',
            )
            _write_text(about_p, about_html)

            book_p = os.path.join(dist, "book.html")
            book_html = _read_text(book_p).replace("</main>", "<p>A hard sci-fi book.</p></main>")
            _write_text(book_p, book_html)
            _write_text(os.path.join(dist, "book", "index.html"), book_html)

            rc, stdout, _ = _run_main_captured([dist, "--strict", "--json"])
            self.assertEqual(1, rc)
            report = json.loads(stdout)
            by_id = {g["id"]: g for g in report["gates"]}

            self.assertEqual("FAIL", by_id["build"]["status"])
            self.assertIn("build-unresolved-placeholder", {f["code"] for f in by_id["build"]["findings"]})

            self.assertEqual("FAIL", by_id["links"]["status"])
            self.assertIn("link-broken", {f["code"] for f in by_id["links"]["findings"]})

            self.assertEqual("FAIL", by_id["banned_strings"]["status"])
            banned_codes = {f["code"] for f in by_id["banned_strings"]["findings"]}
            self.assertIn("banned-canon-void-voice", banned_codes)
            self.assertIn("banned-reader-brand-hard-scifi", banned_codes)

    def test_strict_mode_fails_on_warnings_while_standard_mode_passes_with_warn(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dist = _clone_dist(tmp)

            # Shorten <title> on privacy.html (+ mirror) to < 10 chars -> triggers warning-only seo-short-title
            for rel in ("privacy.html", os.path.join("privacy", "index.html")):
                p = os.path.join(dist, rel)
                raw = _read_text(p)
                raw = raw.replace("<title>Privacy · GoalWorld</title>", "<title>Short</title>")
                _write_text(p, raw)

            rc_std, out_std, _ = _run_main_captured([dist, "--json"])
            report_std = json.loads(out_std)
            self.assertEqual(0, rc_std, f"Standard mode should pass on warning-only dist:\n{out_std}")
            self.assertTrue(report_std["passed"])
            self.assertEqual(0, report_std["summary"]["errors"])
            self.assertGreater(report_std["summary"]["warnings"], 0)

            rc_strict, out_strict, _ = _run_main_captured([dist, "--strict", "--json"])
            report_strict = json.loads(out_strict)
            self.assertEqual(1, rc_strict)
            self.assertFalse(report_strict["passed"])
            self.assertEqual(0, report_strict["summary"]["errors"])
            self.assertGreater(report_strict["summary"]["warnings"], 0)


class TestLaunchReadinessGateCLIUsage(unittest.TestCase):
    def test_bad_cli_paths_and_invalid_arguments_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # 1. Nonexistent dist path
            rc, _, err = _run_main_captured([os.path.join(tmp, "does-not-exist")])
            self.assertEqual(2, rc)
            self.assertIn("not found", err.lower())

            # 2. File instead of directory
            plain = os.path.join(tmp, "file.html")
            _write_text(plain, "<html></html>")
            rc, _, err = _run_main_captured([plain])
            self.assertEqual(2, rc)
            self.assertIn("not a directory", err.lower())

            # 3. Empty directory with no HTML files
            empty_dir = os.path.join(tmp, "empty_dist")
            os.makedirs(empty_dir, exist_ok=True)
            rc, _, err = _run_main_captured([empty_dir])
            self.assertEqual(2, rc)
            self.assertIn("no html files", err.lower())

            # 4. Nonexistent --press-zip override
            rc, _, err = _run_main_captured([DIST_DIR, "--press-zip", os.path.join(tmp, "missing.zip")])
            self.assertEqual(2, rc)
            self.assertIn("--press-zip", err)

            # 5. Unknown CLI option
            rc, _, _ = _run_main_captured([DIST_DIR, "--not-a-real-flag"])
            self.assertEqual(2, rc)


if __name__ == "__main__":
    unittest.main()
