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


if __name__ == "__main__":
    unittest.main()
