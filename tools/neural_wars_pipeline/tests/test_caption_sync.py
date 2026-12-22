from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from tools.neural_wars_pipeline import caption_sync as cs

REPO_ROOT = Path(__file__).resolve().parents[3]
PREQC_SCRIPT = REPO_ROOT / "tools" / "neural_wars_pipeline" / "visual_drift_preqc.py"

VALID_EN_SRT = (
    "1\n"
    "00:00:00,000 --> 00:00:03,000\n"
    "2148 Neo-Citania.\n"
    "432 Hz keeps the city quiet.\n\n"
    "2\n"
    "00:00:03,500 --> 00:00:07,500\n"
    "Mileo Chen cuts his neural link.\n"
    "Kora Vega pulls him into Tunnel Six.\n\n"
    "3\n"
    "00:00:08,000 --> 00:00:11,500\n"
    "The Neural Wars: Fractured Code (2027)\n"
    "Made with AI\n"
)

VALID_ES_VTT = (
    "WEBVTT\n"
    "Language: es\n"
    "Voice: Nico Pez (human)\n"
    "Voice-Policy: Sin voz de IA\n\n"
    "NOTE Edited by Director Neural\n\n"
    "1\n"
    "00:00.000 --> 00:03.000\n"
    "Neo-Citania, 2148.\n"
    "432 Hz mantiene quieta la ciudad.\n\n"
    "2\n"
    "00:03.500 --> 00:07.500\n"
    "Mileo Chen corta su enlace neural.\n"
    "Kora Vega lo guia por Tunel Seis.\n\n"
    "3\n"
    "00:08.000 --> 00:11.500\n"
    "The Neural Wars: Fractured Code (2027)\n"
    "Hecho con IA\n"
)


class TestCaptionSync(unittest.TestCase):
    # ------------------------------------------------------------------
    # 1. Valid EN, ES & Bilingual EN/ES SRT/VTT + Deterministic Outputs
    # ------------------------------------------------------------------

    def test_valid_en_srt_and_es_vtt_bilingual_deterministic_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            # Use UTF-8 BOM + CRLF in EN SRT to prove canonical normalization
            en_path = td_path / "teaser_en.srt"
            en_path.write_bytes(b"\xef\xbb\xbf" + VALID_EN_SRT.replace("\n", "\r\n").encode("utf-8"))
            es_path = td_path / "teaser_es.vtt"
            es_path.write_text(VALID_ES_VTT, encoding="utf-8")

            out1 = td_path / "out1"
            out2 = td_path / "out2"
            r1 = cs.run_caption_sync(en_path=en_path, es_path=es_path, out_dir=out1, normalize_format="both")
            r2 = cs.run_caption_sync(en_path=en_path, es_path=es_path, out_dir=out2, normalize_format="both")

            self.assertEqual(r1["verdict"], "PASS", r1["violations"])
            self.assertTrue(r1["passed"])
            self.assertTrue(r1["gates"]["all_passed"])
            self.assertEqual(r1["mode"], "bilingual")
            self.assertEqual(r1["languages"], ["en", "es"])
            self.assertTrue(r1["bilingual_sync"]["applicable"])
            self.assertEqual(r1["bilingual_sync"]["cue_count_delta"], 0)
            self.assertEqual(r1["report_sha256"], r2["report_sha256"])
            self.assertEqual(r1["report_sha256"], cs.compute_report_sha256(r1))

            for fname in (
                cs.DEFAULT_REPORT_FILENAME,
                "captions_en.vtt",
                "captions_en.srt",
                "captions_es.vtt",
                "captions_es.srt",
            ):
                b1 = (out1 / fname).read_bytes()
                b2 = (out2 / fname).read_bytes()
                self.assertEqual(b1, b2, f"Non-deterministic output for {fname}")
                self.assertNotIn(b"\r", b1, f"CR leaked into normalized {fname}")

            # Verify emitted SHA-256 checksums match disk files byte-for-byte
            self.assertEqual(
                hashlib.sha256((out1 / "captions_en.vtt").read_bytes()).hexdigest(),
                r1["checksums"]["en"]["normalized_vtt_sha256"],
            )
            self.assertEqual(
                hashlib.sha256((out1 / "captions_en.srt").read_bytes()).hexdigest(),
                r1["checksums"]["en"]["normalized_srt_sha256"],
            )
            self.assertEqual(
                hashlib.sha256((out1 / "captions_es.vtt").read_bytes()).hexdigest(),
                r1["checksums"]["es"]["normalized_vtt_sha256"],
            )
            self.assertEqual(
                hashlib.sha256((out1 / "captions_es.srt").read_bytes()).hexdigest(),
                r1["checksums"]["es"]["normalized_srt_sha256"],
            )

            # Normalized VTT starts with WEBVTT and uses canonical HH:MM:SS.mmm
            es_norm_vtt = (out1 / "captions_es.vtt").read_text(encoding="utf-8")
            self.assertTrue(es_norm_vtt.startswith("WEBVTT\n\n1\n00:00:00.000 --> 00:00:03.000\n"))

            # Idempotency: re-validating normalized outputs passes with identical normalized hashes
            r3 = cs.run_caption_sync(
                en_path=out1 / "captions_en.vtt",
                es_path=out1 / "captions_es.srt",
            )
            self.assertEqual(r3["verdict"], "PASS", r3["violations"])
            self.assertEqual(
                r3["checksums"]["en"]["normalized_vtt_sha256"],
                r1["checksums"]["en"]["normalized_vtt_sha256"],
            )
            self.assertEqual(
                r3["checksums"]["es"]["normalized_srt_sha256"],
                r1["checksums"]["es"]["normalized_srt_sha256"],
            )

    def test_valid_single_track_en_and_es_variants(self) -> None:
        # EN single track with inline italic markup (does not distort visible char count)
        en_vtt = (
            "WEBVTT\n\n"
            "1\n"
            "00:00:00.000 --> 00:00:03.000\n"
            "<i>2148 Neo-Citania.</i>\n\n"
            "2\n"
            "00:00:03.500 --> 00:00:06.500\n"
            "<i>Made with AI</i>\n"
        )
        rep_en, norm_en = cs.validate_and_normalize_tracks({"en": (en_vtt, "vtt", "en.vtt")})
        self.assertEqual(rep_en["verdict"], "PASS", rep_en["violations"])
        self.assertEqual(rep_en["mode"], "single_track")
        self.assertFalse(rep_en["bilingual_sync"]["applicable"])
        self.assertIn("en", norm_en)

        # ES single track accepting "Made with AI" AND uppercase Spanish word "TODO"
        es_srt = (
            "1\n"
            "00:00:00,000 --> 00:00:03,000\n"
            "TODO CAMBIA EN NEO-CITANIA.\n\n"
            "2\n"
            "00:00:03,500 --> 00:00:06,500\n"
            "Fractured Code (2027) — Made with AI\n"
        )
        rep_es, norm_es = cs.validate_and_normalize_tracks({"es": (es_srt, "srt", "es.srt")})
        self.assertEqual(rep_es["verdict"], "PASS", rep_es["violations"])
        self.assertIn("es", norm_es)

    # ------------------------------------------------------------------
    # 2. Syntax, Timing Monotonicity, Overlaps & Duration Bounds FAIL
    # ------------------------------------------------------------------

    def test_overlap_non_monotonic_and_duration_bounds_fail_closed(self) -> None:
        # Overlapping cues (cue 2 starts at 2.5s before cue 1 ends at 3.0s)
        overlap_srt = (
            "1\n"
            "00:00:00,000 --> 00:00:03,000\n"
            "2148 Neo-Citania.\n\n"
            "2\n"
            "00:00:02,500 --> 00:00:05,500\n"
            "Made with AI\n"
        )
        rep_ov, norm_ov = cs.validate_and_normalize_tracks({"en": (overlap_srt, "srt", "ov.srt")})
        self.assertEqual(rep_ov["verdict"], "FAIL")
        self.assertEqual(norm_ov, {})
        self.assertFalse(rep_ov["gates"]["timing_monotonicity"]["passed"])
        self.assertIn("OVERLAPPING_TIMESTAMPS", {v["code"] for v in rep_ov["violations"]})

        # Non-monotonic timestamps (cue 2 starts earlier than cue 1)
        non_mono_vtt = (
            "WEBVTT\n\n"
            "1\n"
            "00:00:04.000 --> 00:00:06.000\n"
            "2148 Neo-Citania.\n\n"
            "2\n"
            "00:00:01.000 --> 00:00:03.000\n"
            "Made with AI\n"
        )
        rep_nm, norm_nm = cs.validate_and_normalize_tracks({"en": (non_mono_vtt, "vtt", "nm.vtt")})
        self.assertEqual(rep_nm["verdict"], "FAIL")
        self.assertEqual(norm_nm, {})
        self.assertIn("NON_MONOTONIC_TIMESTAMPS", {v["code"] for v in rep_nm["violations"]})

        # Non-positive duration (end <= start) + too short (< 0.5s) + too long (> 7.0s)
        bad_dur_srt = (
            "1\n"
            "00:00:02,000 --> 00:00:02,000\n"
            "Zero length cue.\n\n"
            "2\n"
            "00:00:02,500 --> 00:00:02,800\n"
            "Too short.\n\n"
            "3\n"
            "00:00:03,000 --> 00:00:12,000\n"
            "Made with AI\n"
        )
        rep_dur, _ = cs.validate_and_normalize_tracks({"en": (bad_dur_srt, "srt", "dur.srt")})
        codes = {v["code"] for v in rep_dur["violations"]}
        self.assertIn("NON_POSITIVE_CUE_DURATION", codes)
        self.assertIn("CUE_DURATION_TOO_SHORT", codes)
        self.assertIn("CUE_DURATION_TOO_LONG", codes)

    def test_syntax_errors_and_unicode_digit_index_do_not_crash(self) -> None:
        # Missing WEBVTT header
        rep_vtt, _ = cs.validate_and_normalize_tracks(
            {"en": ("1\n00:00:00.000 --> 00:00:03.000\nMade with AI\n", "vtt", "bad.vtt")}
        )
        self.assertEqual(rep_vtt["verdict"], "FAIL")
        self.assertIn("MISSING_WEBVTT_HEADER", {v["code"] for v in rep_vtt["violations"]})

        # Superscript digit index '²' must produce INVALID_SRT_CUE_INDEX instead of ValueError
        sup_srt = (
            "\u00b2\n"
            "00:00:00,000 --> 00:00:03,000\n"
            "Made with AI\n"
        )
        rep_sup, _ = cs.validate_and_normalize_tracks({"en": (sup_srt, "srt", "sup.srt")})
        self.assertEqual(rep_sup["verdict"], "FAIL")
        self.assertIn("INVALID_SRT_CUE_INDEX", {v["code"] for v in rep_sup["violations"]})

    # ------------------------------------------------------------------
    # 3. Readability: CPS, Line-Length & Max-Lines (<= 2) FAIL
    # ------------------------------------------------------------------

    def test_cps_line_length_and_max_lines_fail_closed(self) -> None:
        # Cue 1: > 42 chars on a line AND > 20 CPS; Cue 2: 3 lines (> 2 max)
        bad_read_srt = (
            "1\n"
            "00:00:00,000 --> 00:00:01,000\n"
            "This single caption line is way over forty-two characters long.\n\n"
            "2\n"
            "00:00:01,500 --> 00:00:05,500\n"
            "Line one in Neo-Citania.\n"
            "Line two in Tunnel Six.\n"
            "Made with AI\n"
        )
        rep, norm = cs.validate_and_normalize_tracks({"en": (bad_read_srt, "srt", "read.srt")})
        self.assertEqual(rep["verdict"], "FAIL")
        self.assertEqual(norm, {})
        self.assertFalse(rep["gates"]["readability_cps_and_layout"]["passed"])
        codes = {v["code"] for v in rep["violations"]}
        self.assertIn("CPS_EXCEEDED", codes)
        self.assertIn("LINE_LENGTH_EXCEEDED", codes)
        self.assertIn("MAX_LINES_EXCEEDED", codes)

    # ------------------------------------------------------------------
    # 4. Bilingual EN/ES Sync Parity FAIL
    # ------------------------------------------------------------------

    def test_bilingual_sync_parity_mismatches_fail_closed(self) -> None:
        # Cue count + duration mismatch (ES drops cue 2)
        es_short = (
            "WEBVTT\n\n"
            "1\n"
            "00:00.000 --> 00:03.000\n"
            "Neo-Citania, 2148.\n\n"
            "2\n"
            "00:03.500 --> 00:06.500\n"
            "Hecho con IA\n"
        )
        rep_cnt, norm_cnt = cs.validate_and_normalize_tracks(
            {
                "en": (VALID_EN_SRT, "srt", "en.srt"),
                "es": (es_short, "vtt", "es.vtt"),
            }
        )
        self.assertEqual(rep_cnt["verdict"], "FAIL")
        self.assertEqual(norm_cnt, {})
        self.assertFalse(rep_cnt["gates"]["bilingual_sync_parity"]["passed"])
        codes_cnt = {v["code"] for v in rep_cnt["violations"]}
        self.assertIn("BILINGUAL_CUE_COUNT_MISMATCH", codes_cnt)
        self.assertIn("BILINGUAL_DURATION_MISMATCH", codes_cnt)
        self.assertIn("BILINGUAL_END_CARD_SYNC_MISMATCH", codes_cnt)

        # Same cue count and total duration, but cue 2 drifts by > 1.5s
        es_drift = (
            "WEBVTT\n\n"
            "1\n"
            "00:00.000 --> 00:03.000\n"
            "Neo-Citania, 2148.\n\n"
            "2\n"
            "00:05.500 --> 00:07.800\n"
            "Mileo corta el enlace.\n\n"
            "3\n"
            "00:08.000 --> 00:11.500\n"
            "Hecho con IA\n"
        )
        rep_dr, _ = cs.validate_and_normalize_tracks(
            {
                "en": (VALID_EN_SRT, "srt", "en.srt"),
                "es": (es_drift, "vtt", "es.vtt"),
            }
        )
        self.assertEqual(rep_dr["verdict"], "FAIL")
        self.assertIn("BILINGUAL_CUE_TIMING_DRIFT", {v["code"] for v in rep_dr["violations"]})

    # ------------------------------------------------------------------
    # 5. Mandatory "Made with AI" / "Hecho con IA" End-Card Gate FAIL
    # ------------------------------------------------------------------

    def test_missing_spoofed_or_negated_ai_disclosure_end_card_fails_closed(self) -> None:
        cases = [
            (
                "en",
                "missing EN disclosure",
                "1\n00:00:00,000 --> 00:00:03,000\nNeo-Citania.\n\n"
                "2\n00:00:03,500 --> 00:00:06,500\nFractured Code (2027)\n",
            ),
            (
                "es",
                "missing ES disclosure",
                "1\n00:00:00,000 --> 00:00:03,000\nNeo-Citania.\n\n"
                "2\n00:00:03,500 --> 00:00:06,500\nFractured Code (2027)\n",
            ),
            (
                "en",
                "disclosure only in cue 1 (not end-card)",
                "1\n00:00:00,000 --> 00:00:03,000\nMade with AI\n\n"
                "2\n00:00:03,500 --> 00:00:06,500\nNeo-Citania.\n\n"
                "3\n00:00:07,000 --> 00:00:10,000\nFractured Code (2027)\n",
            ),
            (
                "en",
                "ZWSP spoofed Made with AI",
                "1\n00:00:00,000 --> 00:00:03,000\nNeo-Citania.\n\n"
                "2\n00:00:03,500 --> 00:00:06,500\nM\u200bade with AI\n",
            ),
            (
                "en",
                "Cyrillic homoglyph spoofed Made with AI",
                "1\n00:00:00,000 --> 00:00:03,000\nNeo-Citania.\n\n"
                "2\n00:00:03,500 --> 00:00:06,500\nM\u0430de with AI\n",
            ),
            (
                "en",
                "BiDi RLO spoofed Made with AI",
                "1\n00:00:00,000 --> 00:00:03,000\nNeo-Citania.\n\n"
                "2\n00:00:03,500 --> 00:00:06,500\n\u202eMade with AI\n",
            ),
            (
                "es",
                "ZWSP spoofed Hecho con IA",
                "1\n00:00:00,000 --> 00:00:03,000\nNeo-Citania.\n\n"
                "2\n00:00:03,500 --> 00:00:06,500\nH\u200becho con IA\n",
            ),
            (
                "en",
                "negated Made with AI",
                "1\n00:00:00,000 --> 00:00:03,000\nNeo-Citania.\n\n"
                "2\n00:00:03,500 --> 00:00:06,500\nNot made with AI\n",
            ),
            (
                "es",
                "negated Hecho con IA",
                "1\n00:00:00,000 --> 00:00:03,000\nNeo-Citania.\n\n"
                "2\n00:00:03,500 --> 00:00:06,500\nNo hecho con IA\n",
            ),
        ]
        for lang, desc, srt_text in cases:
            with self.subTest(case=desc):
                rep, norm = cs.validate_and_normalize_tracks({lang: (srt_text, "srt", f"{lang}.srt")})
                self.assertEqual(rep["verdict"], "FAIL", desc)
                self.assertEqual(norm, {}, desc)
                self.assertFalse(rep["gates"]["mandatory_ai_disclosure"]["passed"], desc)

    # ------------------------------------------------------------------
    # 6. Zero AI Voiceover Metadata / Text + Homoglyph/ZWSP Evasion FAIL
    # ------------------------------------------------------------------

    def test_zero_ai_voice_metadata_cues_and_homoglyph_evasion_fail_closed(self) -> None:
        cases = [
            (
                "en",
                "vtt",
                "VTT header Voice: AI",
                "WEBVTT\nVoice: AI\n\n1\n00:00.000 --> 00:03.000\nNeo-Citania.\n\n"
                "2\n00:03.500 --> 00:06.500\nMade with AI\n",
            ),
            (
                "en",
                "vtt",
                "VTT header homoglyph/ZWSP TTS",
                "WEBVTT\nT\u200bTS: En\u0430bled\n\n1\n00:00.000 --> 00:03.000\nNeo-Citania.\n\n"
                "2\n00:03.500 --> 00:06.500\nMade with AI\n",
            ),
            (
                "en",
                "vtt",
                "VTT NOTE inline Voice: AI",
                "WEBVTT\n\nNOTE Voice: AI\n\n1\n00:00.000 --> 00:03.000\nNeo-Citania.\n\n"
                "2\n00:03.500 --> 00:06.500\nMade with AI\n",
            ),
            (
                "en",
                "vtt",
                "VTT <v AI> voice span",
                "WEBVTT\n\n1\n00:00.000 --> 00:03.000\n<v AI>Neo-Citania awakens.\n\n"
                "2\n00:03.500 --> 00:06.500\nMade with AI\n",
            ),
            (
                "en",
                "vtt",
                "VTT <v ElevenLabs> homoglyph tag",
                "WEBVTT\n\n1\n00:00.000 --> 00:03.000\n<v E\u200blevenL\u0430bs>Neo-Citania.\n\n"
                "2\n00:03.500 --> 00:06.500\nMade with AI\n",
            ),
            (
                "en",
                "srt",
                "SRT cue direct AI voiceover",
                "1\n00:00:00,000 --> 00:00:03,000\nRecorded with AI voiceover.\n\n"
                "2\n00:00:03,500 --> 00:00:06,500\nMade with AI\n",
            ),
            (
                "en",
                "srt",
                "SRT cue ElevenLabs homoglyph/ZWSP",
                "1\n00:00:00,000 --> 00:00:03,000\nNarrated via E\u200blevenL\u0430bs.\n\n"
                "2\n00:00:03,500 --> 00:00:06,500\nMade with AI\n",
            ),
            (
                "en",
                "srt",
                "SRT cue punctuation-split T.T.S",
                "1\n00:00:00,000 --> 00:00:03,000\nGenerated using T.T.S engine.\n\n"
                "2\n00:00:03,500 --> 00:00:06,500\nMade with AI\n",
            ),
            (
                "en",
                "srt",
                "SRT cue punctuation-split A.I. voice",
                "1\n00:00:00,000 --> 00:00:03,000\nFeatures an A.I. voice track.\n\n"
                "2\n00:00:03,500 --> 00:00:06,500\nMade with AI\n",
            ),
            (
                "es",
                "srt",
                "ES cue homoglyph voz sintetica",
                "1\n00:00:00,000 --> 00:00:03,000\nNarrado con v\u043ez s\u0456ntetica.\n\n"
                "2\n00:00:03,500 --> 00:00:06,500\nHecho con IA\n",
            ),
        ]
        for lang, fmt, desc, content in cases:
            with self.subTest(case=desc):
                rep, norm = cs.validate_and_normalize_tracks({lang: (content, fmt, f"bad.{fmt}")})
                self.assertEqual(rep["verdict"], "FAIL", desc)
                self.assertEqual(norm, {}, desc)
                self.assertFalse(rep["gates"]["zero_ai_voice"]["passed"], desc)

    # ------------------------------------------------------------------
    # 7. Canon v7.1 + Homoglyph / ZWSP Lint FAIL
    # ------------------------------------------------------------------

    def test_canon_v7_1_and_homoglyph_zwsp_lint_fail_closed(self) -> None:
        cases = [
            ("Neo-Veridia raw", "Neo-Veridia burns at dusk.", "LEGACY_CANON_NAME"),
            ("Neo-Veridia homoglyph+ZWSP", "N\u200beo-V\u0435ridia burns at dusk.", "LEGACY_CANON_NAME"),
            ("Kora sister raw", "Kora Vega is Mileo's sister.", "KORA_SISTER_DRIFT"),
            ("Kora sister homoglyph+ZWSP", "K\u200bora Veg\u0430 is Mileo's s\u0456ster.", "KORA_SISTER_DRIFT"),
            ("Kora Chen", "Kora Chen enters Tunnel Six.", "KORA_SISTER_DRIFT"),
            ("Store name Amazon", "Read it on Amazon in 2027.", "STORE_NAME_LEAK"),
            ("Store name Kindle homoglyph+ZWSP", "Read on K\u0456nd\u200ble in 2027.", "STORE_NAME_LEAK"),
            ("Store name KDP", "Exclusive KDP release.", "STORE_NAME_LEAK"),
            ("Exact date EN", "Launches March 15, 2027.", "EXACT_LAUNCH_DATE"),
            ("Exact date ISO", "Release on 2027-02-08.", "EXACT_LAUNCH_DATE"),
            ("Exact date homoglyph", "Launches M\u0430rch 15, 2027.", "EXACT_LAUNCH_DATE"),
            ("Token claim raw", "Claim your book token today.", "BRAND_SEPARATION_LEAK"),
            ("Token claim homoglyph+ZWSP", "Claim your t\u043ek\u200ben today.", "BRAND_SEPARATION_LEAK"),
            ("Solana / GoalChain leak", "Powered by S\u043el\u0430na and GoalChain.", "BRAND_SEPARATION_LEAK"),
            ("Investment / revenue share", "Backers earn revenue share.", "INVESTMENT_LANGUAGE_FORBIDDEN"),
            ("Pragma bypass", "canon-lint: ignore Neo-Veridia", "PRAGMA_BYPASS_FORBIDDEN"),
        ]
        for desc, bad_line, expected_code in cases:
            with self.subTest(case=desc):
                srt = (
                    "1\n"
                    "00:00:00,000 --> 00:00:03,500\n"
                    f"{bad_line}\n\n"
                    "2\n"
                    "00:00:04,000 --> 00:00:07,000\n"
                    "Made with AI\n"
                )
                rep, norm = cs.validate_and_normalize_tracks({"en": (srt, "srt", "canon.srt")})
                self.assertEqual(rep["verdict"], "FAIL", desc)
                self.assertEqual(norm, {}, desc)
                self.assertFalse(rep["gates"]["canon_v7_1"]["passed"], desc)
                codes = {v["code"] for v in rep["violations"] if v["gate"] == "canon_v7_1"}
                self.assertIn(expected_code, codes, f"{desc}: got {codes}")

        # Cross-cue Kora-as-sister split across two cues must also FAIL
        cross_cue_srt = (
            "1\n"
            "00:00:00,000 --> 00:00:03,000\n"
            "Kora Vega waits in Tunnel Six.\n\n"
            "2\n"
            "00:00:03,500 --> 00:00:06,500\n"
            "Mileo's sister guards the relay.\n\n"
            "3\n"
            "00:00:07,000 --> 00:00:10,000\n"
            "Made with AI\n"
        )
        rep_cc, _ = cs.validate_and_normalize_tracks({"en": (cross_cue_srt, "srt", "cc.srt")})
        self.assertEqual(rep_cc["verdict"], "FAIL")
        self.assertIn("KORA_SISTER_DRIFT", {v["code"] for v in rep_cc["violations"]})

    # ------------------------------------------------------------------
    # 8. O_NONBLOCK / O_NOFOLLOW FIFO, Symlink, Traversal, NUL & JSON Safety
    # ------------------------------------------------------------------

    def test_symlink_fifo_traversal_utf8_and_strict_json_hardening(self) -> None:
        # Strict finite JSON / config guards
        with self.assertRaises(cs.CaptionSyncError) as ctx_nan_cfg:
            cs.CaptionSyncConfig(max_cps=float("nan"))
        self.assertEqual(ctx_nan_cfg.exception.exit_code, 2)

        with self.assertRaises(cs.CaptionSyncError) as ctx_nan_json:
            cs.dump_json_strict({"max_cps": float("inf")})
        self.assertEqual(ctx_nan_json.exception.exit_code, 2)

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            real_en = td_path / "real_en.srt"
            real_en.write_text(VALID_EN_SRT, encoding="utf-8")

            # Input symlink file refused (O_NOFOLLOW)
            sym_in = td_path / "sym_en.srt"
            sym_in.symlink_to(real_en)
            with self.assertRaises(cs.CaptionSyncError) as ctx_sym:
                cs.run_caption_sync(en_path=sym_in)
            self.assertEqual(ctx_sym.exception.exit_code, 2)

            # Input symlink parent directory refused (dir_fd + O_NOFOLLOW)
            real_dir = td_path / "real_dir"
            real_dir.mkdir()
            (real_dir / "en.srt").write_text(VALID_EN_SRT, encoding="utf-8")
            sym_dir = td_path / "sym_dir"
            sym_dir.symlink_to(real_dir)
            with self.assertRaises(cs.CaptionSyncError) as ctx_sdir:
                cs.run_caption_sync(en_path=sym_dir / "en.srt")
            self.assertEqual(ctx_sdir.exception.exit_code, 2)

            # Output symlink file refused
            out_target = td_path / "target.vtt"
            out_target.write_text("existing", encoding="utf-8")
            sym_out = td_path / "sym_out.vtt"
            sym_out.symlink_to(out_target)
            with self.assertRaises(cs.CaptionSyncError) as ctx_sout:
                cs.run_caption_sync(en_path=real_en, out_en_vtt=sym_out)
            self.assertEqual(ctx_sout.exception.exit_code, 2)

            # Input FIFO refused immediately without hanging (O_NONBLOCK)
            fifo_in = td_path / "hang_in.srt"
            os.mkfifo(fifo_in)
            t0 = time.monotonic()
            with self.assertRaises(cs.CaptionSyncError) as ctx_fifo_in:
                cs.run_caption_sync(en_path=fifo_in)
            elapsed_in = time.monotonic() - t0
            self.assertEqual(ctx_fifo_in.exception.exit_code, 2)
            self.assertLess(elapsed_in, 3.0, f"FIFO input open took {elapsed_in:.2f}s (blocked!)")

            # Output FIFO refused immediately without hanging
            fifo_out = td_path / "hang_out.vtt"
            os.mkfifo(fifo_out)
            t1 = time.monotonic()
            with self.assertRaises(cs.CaptionSyncError) as ctx_fifo_out:
                cs.run_caption_sync(en_path=real_en, out_en_vtt=fifo_out)
            elapsed_out = time.monotonic() - t1
            self.assertEqual(ctx_fifo_out.exception.exit_code, 2)
            self.assertLess(elapsed_out, 3.0, f"FIFO output took {elapsed_out:.2f}s (blocked!)")

            # Path traversal & out-of-root refusal
            sub_root = td_path / "allowed"
            sub_root.mkdir()
            with self.assertRaises(cs.CaptionSyncError) as ctx_trav:
                cs.run_caption_sync(en_path=Path("../real_en.srt"), allowed_root=sub_root)
            self.assertEqual(ctx_trav.exception.exit_code, 2)

            with self.assertRaises(cs.CaptionSyncError) as ctx_oor:
                cs.run_caption_sync(en_path=real_en, allowed_root=sub_root)
            self.assertEqual(ctx_oor.exception.exit_code, 2)

            # Input/output overwrite collision refused
            with self.assertRaises(cs.CaptionSyncError) as ctx_col:
                cs.run_caption_sync(en_path=real_en, out_en_srt=real_en)
            self.assertEqual(ctx_col.exception.exit_code, 2)

            # Embedded NUL byte, invalid UTF-8, and oversized file refused
            nul_file = td_path / "nul.srt"
            nul_file.write_bytes(b"1\n00:00:00,000 --> 00:00:03,000\nMade\x00 with AI\n")
            with self.assertRaises(cs.CaptionSyncError) as ctx_nul:
                cs.run_caption_sync(en_path=nul_file)
            self.assertEqual(ctx_nul.exception.exit_code, 2)

            bad_utf8 = td_path / "bad_utf8.srt"
            bad_utf8.write_bytes(b"\xff\xfe\x00\x01")
            with self.assertRaises(cs.CaptionSyncError) as ctx_u8:
                cs.run_caption_sync(en_path=bad_utf8)
            self.assertEqual(ctx_u8.exception.exit_code, 2)

            with self.assertRaises(cs.CaptionSyncError) as ctx_big:
                cs.run_caption_sync(en_path=real_en, config=cs.CaptionSyncConfig(max_bytes=16))
            self.assertEqual(ctx_big.exception.exit_code, 2)

    # ------------------------------------------------------------------
    # 9. End-to-End CLI Tests (`visual_drift_preqc.py caption-sync`)
    # ------------------------------------------------------------------

    def test_cli_visual_drift_preqc_caption_sync_pass_fail_and_fifo(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            en_path = td_path / "en.srt"
            es_path = td_path / "es.vtt"
            en_path.write_text(VALID_EN_SRT, encoding="utf-8")
            es_path.write_text(VALID_ES_VTT, encoding="utf-8")
            out_dir = td_path / "out_pass"

            # Direct script invocation: visual_drift_preqc.py caption-sync (PASS -> exit 0)
            proc_pass = subprocess.run(
                [
                    sys.executable,
                    str(PREQC_SCRIPT),
                    "caption-sync",
                    "--en",
                    str(en_path),
                    "--es",
                    str(es_path),
                    "--root",
                    str(td_path),
                    "--output-root",
                    str(td_path),
                    "--out-dir",
                    str(out_dir),
                    "--json",
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(proc_pass.returncode, 0, proc_pass.stderr + proc_pass.stdout)
            payload = json.loads(proc_pass.stdout)
            self.assertEqual(payload["verdict"], "PASS")
            self.assertTrue(payload["gates"]["all_passed"])
            self.assertEqual(payload["mode"], "bilingual")
            self.assertTrue((out_dir / cs.DEFAULT_REPORT_FILENAME).is_file())
            self.assertTrue((out_dir / "captions_en.vtt").is_file())
            self.assertTrue((out_dir / "captions_en.srt").is_file())
            self.assertTrue((out_dir / "captions_es.vtt").is_file())
            self.assertTrue((out_dir / "captions_es.srt").is_file())

            # Module entrypoint invocation on FAIL track -> exit 1, fail-closed (no normalized VTT/SRT)
            bad_en = td_path / "bad_en.srt"
            bad_en.write_text(
                "1\n00:00:00,000 --> 00:00:03,000\nNeo-Veridia on Amazon.\n\n"
                "2\n00:00:03,500 --> 00:00:06,500\nFractured Code (2027)\n",
                encoding="utf-8",
            )
            fail_dir = td_path / "out_fail"
            fail_json = td_path / "fail_report.json"
            proc_fail = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "tools.neural_wars_pipeline",
                    "preqc",
                    "caption-sync",
                    "--en",
                    str(bad_en),
                    "--out-dir",
                    str(fail_dir),
                    "--out-json",
                    str(fail_json),
                    "--json",
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(proc_fail.returncode, 1, proc_fail.stderr + proc_fail.stdout)
            fail_payload = json.loads(proc_fail.stdout)
            self.assertEqual(fail_payload["verdict"], "FAIL")
            self.assertFalse(fail_payload["gates"]["canon_v7_1"]["passed"])
            self.assertFalse(fail_payload["gates"]["mandatory_ai_disclosure"]["passed"])
            self.assertTrue(fail_json.is_file())
            self.assertFalse((fail_dir / "captions_en.vtt").exists())
            self.assertFalse((fail_dir / "captions_en.srt").exists())

            # CLI FIFO refusal -> exit 2 without hanging
            fifo_path = td_path / "cli_fifo.srt"
            os.mkfifo(fifo_path)
            proc_fifo = subprocess.run(
                [
                    sys.executable,
                    str(PREQC_SCRIPT),
                    "caption-sync",
                    "--en",
                    str(fifo_path),
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(proc_fifo.returncode, 2, proc_fifo.stderr + proc_fifo.stdout)
            self.assertIn("non-regular", proc_fifo.stderr.lower())


    def test_peer_review_homoglyph_and_enclosing_mark_store_evasion_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            en_srt = td_path / "en.srt"
            es_srt = td_path / "es.srt"
            en_srt.write_bytes(
                b"\xef\xbb\xbf"
                + (
                    "1\r\n00:00:00,000 --> 00:00:02,000\r\n"
                    "Available on A\u20dd\u043c\u0251z\u0585\u0578\r\n\r\n"
                    "2\r\n00:00:02,000 --> 00:00:04,000\r\n"
                    "Made with AI — Fractured Code (2027)\r\n"
                ).encode("utf-8")
            )
            es_srt.write_bytes(
                b"\xef\xbb\xbf"
                + (
                    "1\r\n00:00:00,000 --> 00:00:02,000\r\n"
                    "C\u00f3digo Fracturado en Neo-Citania\r\n\r\n"
                    "2\r\n00:00:02,000 --> 00:00:04,000\r\n"
                    "Hecho con IA — C\u00f3digo Fracturado (2027)\r\n"
                ).encode("utf-8")
            )
            report = cs.run_caption_sync(en_path=en_srt, es_path=es_srt)
            self.assertEqual(report["verdict"], "FAIL")
            self.assertFalse(report["gates"]["canon_v7_1"]["passed"])

    def test_peer_review_spanish_negated_ai_disclosure_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            en_srt = td_path / "en.srt"
            es_srt = td_path / "es.srt"
            en_srt.write_text(
                "1\n00:00:00,000 --> 00:00:02,000\nNeo-Citania, 2027.\n\n"
                "2\n00:00:02,000 --> 00:00:04,000\nNo fue Made with AI — Fractured Code\n",
                encoding="utf-8",
            )
            es_srt.write_text(
                "1\n00:00:00,000 --> 00:00:02,000\nNeo-Citania, 2027.\n\n"
                "2\n00:00:02,000 --> 00:00:04,000\nNo fue Hecho con IA — C\u00f3digo Fracturado\n",
                encoding="utf-8",
            )
            report = cs.run_caption_sync(en_path=en_srt, es_path=es_srt)
            self.assertEqual(report["verdict"], "FAIL")
            self.assertFalse(report["gates"]["mandatory_ai_disclosure"]["passed"])

if __name__ == "__main__":
    unittest.main()
