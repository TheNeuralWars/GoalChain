"""Unit and integration tests for tools.neural_wars_pipeline.canon_lint."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from tools.neural_wars_pipeline import canon_lint

REPO_ROOT = Path(__file__).resolve().parents[3]


class TestKoraRelationRule(unittest.TestCase):
    def test_true_positives(self) -> None:
        samples = [
            "Kora Vega, Mileo's sister, rescues him in Tunnel Six.",
            "Mileo Chen fights beside his younger sister Kora Vega.",
            "Kora is Mileo's sibling from Sector 17.",
            "En los túneles, Kora Vega es la hermana de Mileo.",
        ]
        for text in samples:
            with self.subTest(text=text):
                findings = canon_lint.lint_text(text, profile="book-public")
                rule_ids = [f.rule_id for f in findings]
                self.assertIn("CANON-KORA-RELATION", rule_ids)

    def test_true_negatives(self) -> None:
        samples = [
            "Kora Vega is Mileo Chen's partner in the Fractured resistance.",
            "Emma Lockhart spoke quietly to her sister across the courtyard.",
            "Neo-Citania built a sister facility outside the eastern perimeter.",
            "Canon rule: Kora Vega is Mileo's partner, never his sister.",
        ]
        for text in samples:
            with self.subTest(text=text):
                findings = canon_lint.lint_text(text, profile="book-public")
                rule_ids = [f.rule_id for f in findings]
                self.assertNotIn("CANON-KORA-RELATION", rule_ids)


class TestPublicBookRules(unittest.TestCase):
    def test_exact_dates_detected_and_2027_allowed(self) -> None:
        bad_samples = [
            "Fractured Code launches April 6, 2027!",
            "Mark your calendar for Feb 8, 2027.",
            "Pre-order drops on 8 February 2027.",
            "Lanzamiento oficial el 6 de abril de 2027.",
            "Target date: 2027-02-08.",
            "Release: 04/06/2027.",
        ]
        for text in bad_samples:
            with self.subTest(bad=text):
                findings = canon_lint.lint_text(text, profile="book-public")
                self.assertIn("CANON-NO-EXACT-DATE", [f.rule_id for f in findings])

        clean_samples = [
            "Fractured Code (v7.1, 15 chapters + epilogue) is releasing in 2027.",
            "Set in 2148 Neo-Citania over Days 1-20 and Epilogue Day 23.",
            "For five years, three months, and fourteen days he worked the grid.",
            "Readers may 100 percent enjoy Chapter 1 free.",
        ]
        for text in clean_samples:
            with self.subTest(clean=text):
                findings = canon_lint.lint_text(text, profile="book-public")
                self.assertNotIn("CANON-NO-EXACT-DATE", [f.rule_id for f in findings])

    def test_store_names_detected(self) -> None:
        stores = [
            "Available on Amazon soon.",
            "Read on Kindle Unlimited.",
            "Published via KDP and Kobo.",
            "Find us on Apple Books and Barnes & Noble.",
            "Download the EPUB on Gumroad or Smashwords.",
        ]
        for text in stores:
            with self.subTest(text=text):
                findings = canon_lint.lint_text(text, profile="book-public")
                self.assertIn("CANON-NO-STORE-NAMES", [f.rule_id for f in findings])

    def test_brand_separation_true_positives_and_negatives(self) -> None:
        leaks = [
            "Powered by GoalChain infrastructure.",
            "Built on Solana devnet.",
            "Earn 10 SOL for reading Chapter 1.",
            "Claim your $SOL reward.",
            "Collect a limited edition NFT token.",
            "Our crypto and blockchain web3 community.",
        ]
        for text in leaks:
            with self.subTest(leak=text):
                findings = canon_lint.lint_text(text, profile="book-public")
                self.assertIn("CANON-BRAND-SEPARATION", [f.rule_id for f in findings])

        clean = (
            "Published by GoalWorld — an independent story and cinema studio. "
            "A solid solution on the quantum console beneath el sol de Neo-Citania."
        )
        findings = canon_lint.lint_text(clean, profile="book-public")
        self.assertEqual(findings, [])

    def test_require_ai_disclosure(self) -> None:
        clean_without = "Fractured Code is releasing in 2027."
        f_off = canon_lint.lint_text(clean_without, profile="book-public", require_ai_disclosure=False)
        self.assertEqual(f_off, [])

        f_on = canon_lint.lint_text(clean_without, profile="book-public", require_ai_disclosure=True)
        self.assertEqual([f.rule_id for f in f_on], ["CANON-AI-DISCLOSURE"])

        with_disclosure = "Fractured Code companion visuals — Made with AI. Releasing 2027."
        f_ok = canon_lint.lint_text(with_disclosure, profile="book-public", require_ai_disclosure=True)
        self.assertEqual(f_ok, [])

    def test_chapter_count_warning(self) -> None:
        bad = "Fractured Code has 12 chapters and an epilogue."
        findings = canon_lint.lint_text(bad, profile="book-public")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].rule_id, "CANON-CHAPTER-COUNT")
        self.assertEqual(findings[0].severity, "warning")

        good = "Fractured Code has 15 chapters + epilogue."
        self.assertEqual(canon_lint.lint_text(good, profile="book-public"), [])


class TestFilmPromptRules(unittest.TestCase):
    def test_banned_drift_vs_negations(self) -> None:
        bad_prompt = (
            "Upper frame shows Mileo kneeling; lower frame insert panel with SIERRA MARK "
            "and Resistencia printed label on the vest. Cut to dark tunnel."
        )
        findings = canon_lint.lint_text(bad_prompt, profile="film-prompt")
        drift_matches = [f for f in findings if f.rule_id == "FILM-BANNED-DRIFT"]
        self.assertGreaterEqual(len(drift_matches), 4)

        clean_prompt = (
            "Single cinematic camera on Mileo Chen in Sector 17 alley. "
            "NO readable text, NO logos, NO multi-panel, NO upper frame, NO Mark, NO title cards."
        )
        findings_clean = canon_lint.lint_text(clean_prompt, profile="film-prompt")
        self.assertEqual(findings_clean, [])

    def test_character_lock_drift_and_multi_char_precision(self) -> None:
        bad_cases = [
            "Mileo Chen lifts his right wrist showing glowing Serpent Coil bioluminescence.",
            "Sierra Catalano with a pale scar across her right cheek.",
            "Kora Vega shows a fibrous extraction scar behind her left ear.",
            "Kora Vega has vivid green eyes in the tunnel haze.",
            "Mileo Chen with warm brown eyes inspects the console.",
            "Male operative wearing the copper-bronze vest in Tunnel Six.",
        ]
        for text in bad_cases:
            with self.subTest(text=text):
                findings = canon_lint.lint_text(text, profile="film-prompt")
                self.assertIn("FILM-CHAR-LOCK-DRIFT", [f.rule_id for f in findings])

        clean_multi = (
            "Sierra lead pale LEFT cheek scar, Mileo vivid green eyes Coil on LEFT wrist, "
            "Kora brown eyes with indigo flecks and RIGHT ear scar, copper-bronze vest on female Kora."
        )
        self.assertEqual(canon_lint.lint_text(clean_multi, profile="film-prompt"), [])

    def test_storyboard_json_schema_and_editorial_separation(self) -> None:
        storyboard = {
            "scene_id": "FC-TEST",
            "shots": [
                {
                    "id": "FC-TEST-01",
                    "order": 1,
                    "character_ids": ["mileo_chen"],
                    "lock_sheet_id": "LOCK_SHEET_MILEO_CHEN",
                    "location_id": "tunnel_six",
                    "action": "Cue: Mark — cut to hand signal (editorial field allowed)",
                    "image_prompt": "Mileo Chen in Tunnel Six, vivid green eyes, NO Mark, NO readable text.",
                    "video_prompt": "Slow push-in, fog drifts, NO title cards.",
                },
                {
                    "id": "FC-TEST-02",
                    "order": 2,
                    "character_ids": ["unknown_hero"],
                    "location_id": "unknown_vault",
                    "image_prompt": "Diptych showing two angles.",
                    "video_prompt": "Steady shot.",
                },
            ],
        }
        raw = json.dumps(storyboard, indent=2)
        findings = canon_lint.lint_text(
            raw,
            file_label="FC-TEST.json",
            path=Path("FC-TEST.json"),
            profile="film-prompt",
        )
        rules = [f.rule_id for f in findings]
        # Shot 1's action field must NOT trigger FILM-BANNED-DRIFT
        self.assertEqual(rules.count("FILM-BANNED-DRIFT"), 1)
        self.assertEqual(rules.count("FILM-SCHEMA-TOKENS"), 2)


class TestIgnorePragmasAndCLI(unittest.TestCase):
    def test_ignore_pragmas(self) -> None:
        text = "\n".join([
            "Internal note: Amazon launch placeholder <!-- canon-lint: ignore-line -->",
            "Internal note: Kindle test # canon-lint: ignore-line CANON-NO-STORE-NAMES",
            "<!-- canon-lint: ignore-next-line CANON-NO-EXACT-DATE -->",
            "Internal target: Feb 8, 2027",
            "Real leak: GoalChain token",
        ])
        findings = canon_lint.lint_text(text, profile="book-public")
        self.assertEqual(len(findings), 2)
        self.assertTrue(all(f.line == 5 for f in findings))
        self.assertTrue(all(f.rule_id == "CANON-BRAND-SEPARATION" for f in findings))

        ignored_file = "# canon-lint: ignore-file\nAmazon GoalChain Solana Feb 8, 2027"
        self.assertEqual(canon_lint.lint_text(ignored_file, profile="book-public"), [])

    def test_json_and_sarif_output_and_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dirty = tmp_path / "promo.md"
            dirty.write_text("Buy Fractured Code on Amazon on April 6, 2027 with SOL!\n", encoding="utf-8")

            # JSON format -> exit code 1
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = canon_lint.main([str(dirty), "--profile", "book-public", "--format", "json"])
            self.assertEqual(rc, 1)
            report = json.loads(buf.getvalue())
            self.assertEqual(report["status"], "fail")
            self.assertEqual(report["files_scanned"], 1)
            self.assertGreaterEqual(report["error_count"], 3)

            # SARIF 2.1.0 format -> exit code 1
            buf_sarif = io.StringIO()
            with redirect_stdout(buf_sarif):
                rc_sarif = canon_lint.main([str(dirty), "--profile", "book-public", "--format", "sarif"])
            self.assertEqual(rc_sarif, 1)
            sarif = json.loads(buf_sarif.getvalue())
            self.assertEqual(sarif["version"], "2.1.0")
            self.assertEqual(len(sarif["runs"]), 1)
            run = sarif["runs"][0]
            self.assertEqual(run["tool"]["driver"]["name"], canon_lint.TOOL_NAME)
            self.assertGreaterEqual(len(run["results"]), 3)
            loc = run["results"][0]["locations"][0]["physicalLocation"]
            self.assertIn("artifactLocation", loc)
            self.assertIn("region", loc)

            # Missing path -> exit code 2
            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                rc_missing = canon_lint.main([str(tmp_path / "does_not_exist.md")])
            self.assertEqual(rc_missing, 2)

            # Empty directory -> exit code 2
            empty_dir = tmp_path / "empty"
            empty_dir.mkdir()
            err_buf2 = io.StringIO()
            with redirect_stderr(err_buf2):
                rc_empty = canon_lint.main([str(empty_dir)])
            self.assertEqual(rc_empty, 2)

    def test_real_repo_book_html_passes_strict_public_lint(self) -> None:
        book_html = REPO_ROOT / "goalworld_site" / "src" / "pages" / "book.html"
        self.assertTrue(book_html.is_file(), f"Expected real repo file at {book_html}")

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = canon_lint.main([
                str(book_html),
                "--profile", "book-public",
                "--require-ai-disclosure",
                "--format", "json",
            ])
        report = json.loads(buf.getvalue())
        self.assertEqual(rc, 0, f"book.html failed lint: {report}")
        self.assertEqual(report["error_count"], 0)
        self.assertEqual(report["warning_count"], 0)


class TestPeerReviewHardeningRegressions(unittest.TestCase):
    def test_legacy_pre_v7_names_variants_and_negations(self) -> None:
        bad_variants = [
            "Welcome to Neo-Veridia in 2148.",
            "Set in Neo Veridia under the dome.",
            "En Neo–Verídia, ocho millones de mentes.",
            "Decomposed Neo-Veri\u0301dia skyline.",
            "Neo—Veridia sectors.",
            "Engineer Eli Roth stands by the perimeter.",
            "The ancient Voice of the Void awakens.",
        ]
        for text in bad_variants:
            with self.subTest(bad=text):
                for profile in ("book-public", "film-prompt", "all"):
                    findings = canon_lint.lint_text(text, profile=profile)
                    self.assertIn("CANON-LEGACY-NAMES", [f.rule_id for f in findings])

        clean_variants = [
            "Set in 2148 Neo-Citania with Owen Roth outside the perimeter.",
            "Canon rule: Neo-Citania (never Neo-Veridia) and Owen Roth (renamed from Eli Roth).",
            "Do not use Voice of the Void in v7.1 copy.",
        ]
        for text in clean_variants:
            with self.subTest(clean=text):
                findings = canon_lint.lint_text(text, profile="book-public")
                self.assertNotIn("CANON-LEGACY-NAMES", [f.rule_id for f in findings])

    def test_subtle_kora_and_date_and_crypto_and_pricing_regressions(self) -> None:
        # Subtle Kora sister/sibling variants
        for bad_kora in (
            "Kora's sister bond with Mileo.",
            "Kora\u2019s sister rescues him.",
            "Kora-Vega es la hermanita de Mileo.",
            "Kora's brother Mileo descends into Tunnel Six.",
        ):
            with self.subTest(bad_kora=bad_kora):
                findings = canon_lint.lint_text(bad_kora, profile="book-public")
                self.assertIn("CANON-KORA-RELATION", [f.rule_id for f in findings])

        # Kora true negatives including multi-sentence distinct subject & canon brother Martin
        for clean_kora in (
            "Kora Vega is never Mileo Chen's sister.",
            "Kora Vega scanned the tunnel. Down the hall, Emma comforted her sister.",
            "Mileo manages brother Martin's consciousness recovery in Neo-Citania.",
        ):
            with self.subTest(clean_kora=clean_kora):
                findings = canon_lint.lint_text(clean_kora, profile="book-public")
                self.assertNotIn("CANON-KORA-RELATION", [f.rule_id for f in findings])

        # Subtle date / 2026 release regressions (case-insensitive, month-year, quarter, Spanish)
        for bad_date in (
            "Fractured Code launches april 6, 2027.",
            "feb 8, 2027 release date.",
            "Coming February 2027.",
            "Lanzamiento en febrero de 2027.",
            "Arriving Q1 2027.",
            "Spring 2027 launch.",
            "2026 release of Fractured Code.",
            "Fractured Code releasing in 2026!",
            "Lanzamiento en 2026.",
            "Target window: 2027-02.",
            "Drop date: 08.02.2027.",
        ):
            with self.subTest(bad_date=bad_date):
                findings = canon_lint.lint_text(bad_date, profile="book-public")
                self.assertIn("CANON-NO-EXACT-DATE", [f.rule_id for f in findings])

        # Valid 2027 & non-date prose
        for clean_date in (
            "Fractured Code (v7.1) releasing in 2027.",
            "Readers may 5 times re-read Chapter 1 free.",
            "© 2026 Nico Pez. Releasing 2027.",
        ):
            with self.subTest(clean_date=clean_date):
                findings = canon_lint.lint_text(clean_date, profile="book-public")
                self.assertNotIn("CANON-NO-EXACT-DATE", [f.rule_id for f in findings])

        # Brand separation on BOTH book-public and film-prompt (including storyboard prompts)
        for leak in (
            "Goal-Chain powered lore.",
            "Connect your crypto-wallet to read.",
            "Web-3 staking and DAO rewards.",
            "Token-gated bonus chapter on-chain.",
        ):
            with self.subTest(leak=leak):
                self.assertIn(
                    "CANON-BRAND-SEPARATION",
                    [f.rule_id for f in canon_lint.lint_text(leak, profile="book-public")],
                )
                self.assertIn(
                    "CANON-BRAND-SEPARATION",
                    [f.rule_id for f in canon_lint.lint_text(leak, profile="film-prompt")],
                )

        # Storyboard JSON internal path metadata must NOT false-positive, while prompt leak MUST fail
        sb = {
            "scene_id": "FC-BRAND",
            "shots": [
                {
                    "id": "FC-BRAND-01",
                    "character_ids": ["mileo_chen"],
                    "lock_sheet_id": "LOCK_SHEET_MILEO_CHEN",
                    "location_id": "tunnel_six",
                    "image_path": "/data/apps/GoalChain/renders/FC-BRAND-01.png",
                    "image_prompt": "Mileo Chen in Tunnel Six, Neo-Citania, vivid green eyes.",
                    "video_prompt": "Slow dolly push in.",
                },
                {
                    "id": "FC-BRAND-02",
                    "character_ids": ["mileo_chen"],
                    "lock_sheet_id": "LOCK_SHEET_MILEO_CHEN",
                    "location_id": "tunnel_six",
                    "image_prompt": "Mileo Chen holds a Solana crypto token in Neo-Veridia.",
                    "video_prompt": "Steady shot.",
                },
            ],
        }
        sb_findings = canon_lint.lint_text(
            json.dumps(sb, indent=2),
            file_label="FC-BRAND.json",
            path=Path("FC-BRAND.json"),
            profile="film-prompt",
        )
        sb_rules = [f.rule_id for f in sb_findings]
        self.assertIn("CANON-BRAND-SEPARATION", sb_rules)
        self.assertIn("CANON-LEGACY-NAMES", sb_rules)
        self.assertTrue(all("FC-BRAND-02" in f.message for f in sb_findings))

        # Canon v7.1 pricing checks ($0.99 launch week / $3.99 regular)
        for bad_price in (
            "Launch week special: $3.99!",
            "$1.99 launch week eBook.",
            "Regular price $0.99.",
            "$4.99 regular price.",
            "Get the eBook for $2.99.",
        ):
            with self.subTest(bad_price=bad_price):
                findings = canon_lint.lint_text(bad_price, profile="book-public")
                self.assertIn("CANON-PRICING", [f.rule_id for f in findings])

        clean_price = (
            "Fractured Code eBook: $0.99 launch week / $3.99 regular. "
            "6x9 trade paperback $14.99. Releasing 2027."
        )
        self.assertEqual(canon_lint.lint_text(clean_price, profile="book-public"), [])

        # Spelled-out / Spanish / out-of-range chapter counts
        for bad_ch in (
            "Fractured Code has twelve chapters plus epilogue.",
            "Fractured Code tiene 12 capítulos.",
            "In Fractured Code, read Chapter 16 next.",
        ):
            with self.subTest(bad_ch=bad_ch):
                findings = canon_lint.lint_text(bad_ch, profile="book-public")
                self.assertIn("CANON-CHAPTER-COUNT", [f.rule_id for f in findings])

    def test_malformed_json_invalid_tokens_unicode_symlinks_overwrite_and_cli_ux(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # 1. Malformed JSON reports LINT-JSON-INVALID (not silently swallowed!)
            bad_json = root / "broken.json"
            bad_json.write_text('{"shots": [ { "id": "FC-01" ', encoding="utf-8")
            findings = canon_lint.lint_file(bad_json, profile="film-prompt")
            self.assertIn("LINT-JSON-INVALID", [f.rule_id for f in findings])

            # 2. Empty markdown passes; empty JSON fails with LINT-JSON-INVALID
            empty_md = root / "empty.md"
            empty_md.write_text("", encoding="utf-8")
            self.assertEqual(canon_lint.lint_file(empty_md, profile="book-public"), [])
            empty_json = root / "empty.json"
            empty_json.write_text("", encoding="utf-8")
            self.assertIn("LINT-JSON-INVALID", [f.rule_id for f in canon_lint.lint_file(empty_json, profile="film-prompt")])

            # 3. Explicit invalid/missing --world-tokens fails loudly with exit code 2
            good_md = root / "clean.md"
            good_md.write_text("Fractured Code releasing 2027 in Neo-Citania.\n", encoding="utf-8")
            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                rc = canon_lint.main([str(good_md), "--world-tokens", str(root / "missing.json")])
            self.assertEqual(rc, 2)
            self.assertIn("not found", err_buf.getvalue())

            bad_wt = root / "bad_tokens.json"
            bad_wt.write_text('{"wrong": true}', encoding="utf-8")
            err_buf2 = io.StringIO()
            with redirect_stderr(err_buf2):
                rc2 = canon_lint.main([str(good_md), "--world-tokens", str(bad_wt)])
            self.assertEqual(rc2, 2)

            # 4. Unicode path + SARIF URI encoding
            uni_dir = root / "café ñoño"
            uni_dir.mkdir()
            uni_file = uni_dir / "escena_ñ.md"
            uni_file.write_text("Buy on Amazon in Neo-Veridia.\n", encoding="utf-8")
            out_buf = io.StringIO()
            with redirect_stdout(out_buf):
                rc_uni = canon_lint.main([str(uni_dir), "--format", "sarif"])
            self.assertEqual(rc_uni, 1)
            sarif = json.loads(out_buf.getvalue())
            uri = sarif["runs"][0]["results"][0]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]
            self.assertNotIn(" ", uri)

            # 5. Symlink escaping target directory and broken symlink are safely ignored
            outside = root / "outside_secret.md"
            outside.write_text("GoalChain Solana Amazon\n", encoding="utf-8")
            scan_dir = root / "scan_me"
            scan_dir.mkdir()
            (scan_dir / "ok.md").write_text("Neo-Citania 2027.\n", encoding="utf-8")
            (scan_dir / "escape.md").symlink_to(outside)
            (scan_dir / "broken.md").symlink_to(root / "nonexistent_target.md")
            out_sym = io.StringIO()
            with redirect_stdout(out_sym):
                rc_sym = canon_lint.main([str(scan_dir), "--format", "json"])
            self.assertEqual(rc_sym, 0)
            rep_sym = json.loads(out_sym.getvalue())
            self.assertEqual(rep_sym["files_scanned"], 1)

            # 6. --output silent overwrite protection & input collision check
            out_report = root / "report.json"
            out_report.write_text("existing\n", encoding="utf-8")
            err_ow = io.StringIO()
            with redirect_stderr(err_ow):
                rc_ow = canon_lint.main([str(good_md), "--output", str(out_report)])
            self.assertEqual(rc_ow, 2)
            self.assertIn("--overwrite", err_ow.getvalue())

            rc_ow_ok = canon_lint.main([str(good_md), "--output", str(out_report), "--overwrite", "--format", "json"])
            self.assertEqual(rc_ow_ok, 0)
            self.assertEqual(json.loads(out_report.read_text(encoding="utf-8"))["status"], "pass")

            # Refuses overwriting input file even with --overwrite
            err_col = io.StringIO()
            with redirect_stderr(err_col):
                rc_col = canon_lint.main([str(good_md), "--output", str(good_md), "--overwrite"])
            self.assertEqual(rc_col, 2)

            # 7. --fail-on-warning keeps JSON/text status consistent with exit code 1
            warn_md = root / "warn.md"
            warn_md.write_text("Fractured Code has 12 chapters.\n", encoding="utf-8")
            w_buf = io.StringIO()
            with redirect_stdout(w_buf):
                rc_w = canon_lint.main([str(warn_md), "--fail-on-warning", "--format", "json"])
            self.assertEqual(rc_w, 1)
            self.assertEqual(json.loads(w_buf.getvalue())["status"], "fail")

            # 8. --version / -V exits 0
            v_buf = io.StringIO()
            with redirect_stdout(v_buf):
                rc_v = canon_lint.main(["--version"])
            self.assertEqual(rc_v, 0)
            self.assertIn(canon_lint.TOOL_NAME, v_buf.getvalue())


if __name__ == "__main__":
    unittest.main()
