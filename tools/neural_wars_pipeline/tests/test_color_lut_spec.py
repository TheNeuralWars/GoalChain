#!/usr/bin/env python3
"""Unit tests for tools.neural_wars_pipeline.color_lut_spec (preqc color-luts)."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.neural_wars_pipeline import color_lut_spec as cls
from tools.neural_wars_pipeline import visual_drift_preqc


def _make_valid_rec709_spec(*, voice_mode: str = "captions_only") -> dict:
    spec: dict = {
        "schema_version": "1.0.0",
        "spec_id": "FC-LUT-SDR-01",
        "title": "Fractured Code — Sector 17 Rec.709 SDR Master Grade (2027)",
        "colorist": "Nico Pez",
        "canon_version": "v7.1",
        "color_profile": "rec709_sdr",
        "color_space": "bt709",
        "transfer": "bt709",
        "primaries": "bt709",
        "bit_depth": 10,
        "white_point": "D65",
        "peak_nits": 100.0,
        "min_black_nits": 0.05,
        "lut_intensity": 0.85,
        "max_luma_delta_ire": 35.0,
        "voice_mode": voice_mode,
        "synthetic_voice_used": False,
        "ai_disclosure": "Made with AI — Grok Imagine frames graded deterministically; zero AI voice.",
        "notes": (
            "Book 1: Fractured Code (2027, 15 chapters + epilogue). "
            "Mileo Chen and his partner Kora Vega move from 432 Hz steel-cyan into 528 Hz copper-amber."
        ),
        "luts": [
            {
                "lut_id": "LUT_NEO_CITANIA_432",
                "format": "cube_3d",
                "grid_size": 33,
                "lut_path": "luts/rec709/neo_citania_432hz_v1.cube",
                "label": "Neo-Citania sterile overcast steel-blue",
            },
            {
                "lut_id": "LUT_TUNNEL_SIX_528",
                "format": "cube_1d",
                "grid_size": 1024,
                "lut_path": "luts/rec709/tunnel_six_shaper.cube",
                "label": "Tunnel Six sodium copper shadow roll-off",
            },
            {
                "lut_id": "CDL_SERPENT_COIL",
                "format": "cdl_preset",
                "lut_path": "luts/cdl/serpent_coil_indigo.cdl",
                "label": "Serpent Coil bioluminescent indigo accent",
            },
        ],
        "shots": [
            {
                "shot_index": 1,
                "shot_id": "FC-S01-01",
                "lut_ref": "LUT_NEO_CITANIA_432",
                "key_palette": ["#0B1018", "#4682B4", "#C0C8D0"],
                "avg_luma_ire": 28.5,
                "contrast_ratio": 12.4,
                "scene_mood": "Cold sterile surveillance calm over Neo-Citania glass towers",
                "continuity_note": "Maintain cool D65 neutral highlight roll-off under overcast sky.",
            },
            {
                "shot_index": 2,
                "shot_id": "FC-S01-02",
                "lut_ref": "CDL_SERPENT_COIL",
                "key_palette": ["#090D16", "#4B0082", "#D8E4F0"],
                "avg_luma_ire": 42.0,
                "contrast_ratio": 18.0,
                "scene_mood": "Tense close-up on Mileo Chen's left wrist as the Serpent Coil flares",
                "continuity_note": "Indigo wrist pulse stays bounded; smooth +13.5 IRE lift from shot 1.",
            },
            {
                "shot_index": 3,
                "shot_id": "FC-S01-03",
                "lut_ref": "LUT_TUNNEL_SIX_528",
                "key_palette": ["#120E0A", "#B87333", "#FFD700"],
                "avg_luma_ire": 52.0,
                "contrast_ratio": 15.2,
                "scene_mood": "Warm sodium rain as Kora Vega, Mileo's partner, opens the Tunnel Six hatch",
                "continuity_note": "Warm copper-gold practical shift matching Fracturados sanctuary key.",
            },
        ],
    }
    if voice_mode == "human_nico":
        spec["recorded_by"] = "Nico Pez"
    else:
        spec["dialogue_tracks"] = 0
    return spec


def _make_valid_hdr10_spec(*, voice_mode: str = "human_nico") -> dict:
    spec = _make_valid_rec709_spec(voice_mode=voice_mode)
    spec.update({
        "spec_id": "FC-LUT-HDR10-01",
        "title": "Fractured Code — Festival HDR10 PQ Master Grade (2027)",
        "color_profile": "hdr10_pq",
        "color_space": "bt2020",
        "transfer": "pq",
        "primaries": "bt2020",
        "bit_depth": 10,
        "white_point": "D65",
        "peak_nits": 1000.0,
        "min_black_nits": 0.005,
        "lut_intensity": 1.0,
    })
    spec["luts"][0]["grid_size"] = 65
    spec["luts"][0]["lut_path"] = "luts/hdr10/neo_citania_pq_1000nits.cube"
    return spec


def _make_valid_hlg_spec() -> dict:
    spec = _make_valid_hdr10_spec(voice_mode="captions_only")
    spec.update({
        "spec_id": "FC-LUT-HLG-01",
        "title": "Fractured Code — Broadcast HDR HLG Grade (2027)",
        "color_profile": "hdr_hlg",
        "transfer": "hlg",
        "bit_depth": 12,
        "peak_nits": 1200.0,
        "min_black_nits": 0.01,
        "lut_intensity": 0.75,
    })
    return spec


class TestColorLutSpec(unittest.TestCase):
    def _write_spec(self, root: Path, name: str, payload: dict) -> Path:
        p = root / name
        p.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return p

    # 1. Valid rec709_sdr, hdr10_pq, hdr_hlg + deterministic JSON & Markdown exports
    def test_valid_rec709_hdr10_hlg_and_deterministic_exports(self) -> None:
        cases = [
            ("rec709_captions", _make_valid_rec709_spec(voice_mode="captions_only"), "rec709_sdr"),
            ("rec709_nico", _make_valid_rec709_spec(voice_mode="human_nico"), "rec709_sdr"),
            ("hdr10_nico", _make_valid_hdr10_spec(voice_mode="human_nico"), "hdr10_pq"),
            ("hlg_captions", _make_valid_hlg_spec(), "hdr_hlg"),
        ]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for label, payload, expected_prof in cases:
                with self.subTest(label=label):
                    spec_path = self._write_spec(root, f"{label}.json", payload)
                    json_a = root / f"{label}_a.json"
                    json_b = root / f"{label}_b.json"
                    md_a = root / f"{label}_a.md"
                    md_b = root / f"{label}_b.md"

                    rep_a = cls.run_color_lut_spec(spec_path, json_out=json_a, md_out=md_a)
                    rep_b = cls.run_color_lut_spec(spec_path, json_out=json_b, md_out=md_b)

                    self.assertEqual(rep_a["verdict"], "PASS", rep_a["violations"])
                    self.assertTrue(rep_a["passed"])
                    self.assertEqual(rep_a["color_profile"], expected_prof)
                    self.assertEqual(rep_a["violations"], [])
                    self.assertEqual(rep_a["warnings"], [])
                    self.assertNotIn("generated_at", rep_a)
                    self.assertEqual(rep_a["report_sha256"], rep_b["report_sha256"])

                    # Byte-identical deterministic JSON (sorted keys) & Markdown
                    raw_ja = json_a.read_text(encoding="utf-8")
                    raw_jb = json_b.read_text(encoding="utf-8")
                    self.assertEqual(raw_ja, raw_jb)
                    parsed_ja = json.loads(raw_ja)
                    self.assertEqual(list(parsed_ja.keys()), sorted(parsed_ja.keys()))

                    raw_ma = md_a.read_text(encoding="utf-8")
                    raw_mb = md_b.read_text(encoding="utf-8")
                    self.assertEqual(raw_ma, raw_mb)
                    self.assertIn(rep_a["report_sha256"], raw_ma)
                    self.assertIn("Made with AI", raw_ma)
                    self.assertIn("LUT_NEO_CITANIA_432", raw_ma)

    # 2. Invalid color-space / transfer / primaries / bit-depth / peak-nits / black-nits / lut_intensity
    def test_invalid_color_profile_transfer_bit_depth_and_nit_bounds(self) -> None:
        mutations = [
            ("wrong_color_space", {"color_space": "bt2020"}, "COLOR_SPACE_MISMATCH"),
            ("wrong_transfer", {"transfer": "pq"}, "TRANSFER_MISMATCH"),
            ("wrong_primaries", {"primaries": "bt2020"}, "PRIMARIES_MISMATCH"),
            ("sdr_bad_bit_depth", {"bit_depth": 16}, "BIT_DEPTH_OUT_OF_BOUNDS"),
            ("sdr_peak_too_high", {"peak_nits": 400.0}, "PEAK_NITS_OUT_OF_BOUNDS"),
            ("sdr_peak_too_low", {"peak_nits": 50.0}, "PEAK_NITS_OUT_OF_BOUNDS"),
            ("bad_white_point", {"white_point": "D50"}, "INVALID_WHITE_POINT"),
            ("negative_black", {"min_black_nits": -0.01}, "MIN_BLACK_NITS_OUT_OF_BOUNDS"),
            ("black_ge_peak", {"min_black_nits": 100.0}, "MIN_BLACK_NITS_EXCEEDS_PEAK"),
            ("lut_intensity_zero", {"lut_intensity": 0.0}, "LUT_INTENSITY_OUT_OF_BOUNDS"),
            ("lut_intensity_over_1", {"lut_intensity": 1.2}, "LUT_INTENSITY_OUT_OF_BOUNDS"),
        ]
        for label, patch, expected_code in mutations:
            with self.subTest(label=label):
                spec = _make_valid_rec709_spec()
                spec.update(patch)
                rep = cls.validate_color_lut_spec(spec)
                self.assertEqual(rep["verdict"], "FAIL")
                codes = {v["code"] for v in rep["violations"]}
                self.assertIn(expected_code, codes, rep["violations"])

        # HDR10 8-bit rejected; peak_nits < 400 and > 4000 rejected; profile conflict rejected
        hdr = _make_valid_hdr10_spec()
        hdr["bit_depth"] = 8
        hdr["peak_nits"] = 5000.0
        rep_hdr = cls.validate_color_lut_spec(hdr)
        self.assertEqual(rep_hdr["verdict"], "FAIL")
        hdr_codes = {v["code"] for v in rep_hdr["violations"]}
        self.assertIn("BIT_DEPTH_OUT_OF_BOUNDS", hdr_codes)
        self.assertIn("PEAK_NITS_OUT_OF_BOUNDS", hdr_codes)

        # CLI --profile conflicting with spec color_profile
        rep_conflict = cls.validate_color_lut_spec(_make_valid_rec709_spec(), profile="hdr10_pq")
        self.assertEqual(rep_conflict["verdict"], "FAIL")
        self.assertIn("COLOR_PROFILE_CONFLICT", {v["code"] for v in rep_conflict["violations"]})

    # 3. Adjacent shot luminance jump vs intentional_flash_cut, invalid hex colors, low contrast
    def test_luminance_continuity_flash_cut_palette_hex_and_contrast(self) -> None:
        # Abrupt jump > 35 IRE without intentional_flash_cut -> FAIL
        spec_jump = _make_valid_rec709_spec()
        spec_jump["shots"][1]["avg_luma_ire"] = 80.0  # +51.5 IRE jump from 28.5
        rep_jump = cls.validate_color_lut_spec(spec_jump)
        self.assertEqual(rep_jump["verdict"], "FAIL")
        self.assertIn("ABRUPT_LUMA_JUMP", {v["code"] for v in rep_jump["violations"]})

        # Same jump WITH intentional_flash_cut=True and non-empty continuity_note -> PASS
        spec_flash = copy.deepcopy(spec_jump)
        spec_flash["shots"][1]["intentional_flash_cut"] = True
        spec_flash["shots"][1]["continuity_note"] = "Deliberate EMP discharge flash cut on link breach."
        spec_flash["shots"][2]["avg_luma_ire"] = 60.0  # keep shot 2->3 delta <= 35 IRE
        rep_flash = cls.validate_color_lut_spec(spec_flash)
        self.assertEqual(rep_flash["verdict"], "PASS", rep_flash["violations"])
        self.assertEqual(rep_flash["continuity"]["flash_cut_count"], 1)
        self.assertTrue(rep_flash["shot_table"][1]["flash_cut_approved"])

        # intentional_flash_cut=True with missing continuity_note -> FAIL
        spec_flash_no_note = copy.deepcopy(spec_flash)
        del spec_flash_no_note["shots"][1]["continuity_note"]
        rep_no_note = cls.validate_color_lut_spec(spec_flash_no_note)
        self.assertEqual(rep_no_note["verdict"], "FAIL")
        self.assertIn("FLASH_CUT_MISSING_CONTINUITY_NOTE", {v["code"] for v in rep_no_note["violations"]})

        # Invalid hex colors, low contrast ratio, low WCAG palette contrast, non-sequential shot_index
        spec_bad = _make_valid_rec709_spec()
        spec_bad["shots"][0]["key_palette"] = ["#123", "4682B4", "#ZZZZZZ"]
        spec_bad["shots"][0]["contrast_ratio"] = 1.2
        spec_bad["shots"][1]["key_palette"] = ["#101010", "#141414"]  # muddy WCAG ~1.03:1 < 1.5
        spec_bad["shots"][2]["shot_index"] = 5
        rep_bad = cls.validate_color_lut_spec(spec_bad)
        self.assertEqual(rep_bad["verdict"], "FAIL")
        bad_codes = {v["code"] for v in rep_bad["violations"]}
        self.assertIn("INVALID_HEX_COLOR", bad_codes)
        self.assertIn("CONTRAST_RATIO_OUT_OF_BOUNDS", bad_codes)
        self.assertIn("LOW_PALETTE_CONTRAST", bad_codes)
        self.assertIn("NON_SEQUENTIAL_SHOT_INDEX", bad_codes)

        # Single-color palette emits advisory warning; passes non-strict, fails --strict
        spec_single = _make_valid_rec709_spec()
        spec_single["shots"][0]["key_palette"] = ["#4682B4"]
        rep_non_strict = cls.validate_color_lut_spec(spec_single, config=cls.ColorLutConfig(strict=False))
        self.assertEqual(rep_non_strict["verdict"], "PASS")
        self.assertEqual(len(rep_non_strict["warnings"]), 1)
        rep_strict = cls.validate_color_lut_spec(spec_single, config=cls.ColorLutConfig(strict=True))
        self.assertEqual(rep_strict["verdict"], "FAIL")

    # 4. LUT reference integrity: undeclared lut_ref, traversal, abs path, Windows drive, backslash, NUL, grid_size
    def test_lut_reference_integrity_and_path_hardening(self) -> None:
        # Undeclared lut_ref
        spec_undef = _make_valid_rec709_spec()
        spec_undef["shots"][0]["lut_ref"] = "LUT_DOES_NOT_EXIST"
        rep_undef = cls.validate_color_lut_spec(spec_undef)
        self.assertEqual(rep_undef["verdict"], "FAIL")
        self.assertIn("UNDECLARED_LUT_REF", {v["code"] for v in rep_undef["violations"]})

        # Dangerous lut_path variants
        bad_paths = [
            ("traversal", "../evil.cube", "LUT_PATH_TRAVERSAL"),
            ("url_encoded_traversal", "luts/%2e%2e/evil.cube", "LUT_PATH_TRAVERSAL"),
            ("absolute", "/etc/evil.cube", "LUT_PATH_ABSOLUTE"),
            ("windows_drive", "C:/luts/evil.cube", "LUT_PATH_WINDOWS_DRIVE"),
            ("backslash", "luts\\rec709\\evil.cube", "LUT_PATH_BACKSLASH"),
            ("bad_ext", "luts/rec709/evil.txt", "INVALID_LUT_EXTENSION"),
            ("format_mismatch", "luts/rec709/wrong.cdl", "LUT_PATH_FORMAT_MISMATCH"),
            ("control_char", "luts/rec709/bad\nname.cube", "LUT_PATH_UNSAFE_CHARS"),
        ]
        for label, lut_path, expected_code in bad_paths:
            with self.subTest(label=label):
                spec = _make_valid_rec709_spec()
                spec["luts"][0]["lut_path"] = lut_path
                rep = cls.validate_color_lut_spec(spec)
                self.assertEqual(rep["verdict"], "FAIL")
                self.assertIn(expected_code, {v["code"] for v in rep["violations"]}, rep["violations"])

        # NUL byte in lut_path caught by strict JSON depth/NUL guard (exit code 2)
        spec_nul = _make_valid_rec709_spec()
        spec_nul["luts"][0]["lut_path"] = "luts/evil\x00.cube"
        with self.assertRaises(cls.ColorLutSpecError) as ctx:
            cls.validate_color_lut_spec(spec_nul)
        self.assertEqual(ctx.exception.exit_code, 2)

        # Invalid grid_size for cube_3d (not in {17,33,65}), cube_1d (<2), cdl_preset (non-null)
        spec_grid = _make_valid_rec709_spec()
        spec_grid["luts"][0]["grid_size"] = 25
        spec_grid["luts"][1]["grid_size"] = 1
        spec_grid["luts"][2]["grid_size"] = 17
        rep_grid = cls.validate_color_lut_spec(spec_grid)
        self.assertEqual(rep_grid["verdict"], "FAIL")
        grid_errs = [v for v in rep_grid["violations"] if v["code"] == "INVALID_LUT_GRID_SIZE"]
        self.assertEqual(len(grid_errs), 3)

    # 5. Canon v7.1 violations, missing/spoofed "Made with AI", and AI voice / TTS rejection
    def test_canon_v7_1_ai_disclosure_and_zero_ai_voice_guardrails(self) -> None:
        canon_cases = [
            ("kora_sister", lambda s: s["shots"][2].__setitem__("continuity_note", "Kora Vega is Mileo's sister in Tunnel Six."), "KORA_SISTER_DRIFT"),
            ("kora_chen", lambda s: s["luts"][0].__setitem__("label", "Kora Chen twilight lookup"), "KORA_SISTER_DRIFT"),
            ("exact_date", lambda s: s.__setitem__("notes", "Releasing February 8, 2027 worldwide."), "EXACT_LAUNCH_DATE"),
            ("store_name", lambda s: s.__setitem__("notes", "Color spec for Amazon KDP launch teaser."), "STORE_NAME_LEAK"),
            ("wrong_chapters", lambda s: s.__setitem__("notes", "Covers all 12 chapters of Fractured Code."), "CANON_CHAPTER_COUNT_DRIFT"),
            ("mainnet_brand", lambda s: s.__setitem__("notes", "Linked to Solana mainnet token drop."), "BRAND_SEPARATION_LEAK"),
            ("investment", lambda s: s.__setitem__("notes", "Backed by guaranteed ROI revenue share."), "INVESTMENT_LANGUAGE_FORBIDDEN"),
        ]
        for label, mutator, expected_code in canon_cases:
            with self.subTest(label=label):
                spec = _make_valid_rec709_spec()
                mutator(spec)
                rep = cls.validate_color_lut_spec(spec)
                self.assertEqual(rep["verdict"], "FAIL")
                self.assertIn(expected_code, {v["code"] for v in rep["violations"]}, rep["violations"])

        # Missing & homoglyph-spoofed "Made with AI" disclosure
        spec_no_disc = _make_valid_rec709_spec()
        del spec_no_disc["ai_disclosure"]
        rep_no_disc = cls.validate_color_lut_spec(spec_no_disc)
        self.assertEqual(rep_no_disc["verdict"], "FAIL")
        self.assertIn("MISSING_MADE_WITH_AI_DISCLOSURE", {v["code"] for v in rep_no_disc["violations"]})

        spec_spoof_disc = _make_valid_rec709_spec()
        spec_spoof_disc["ai_disclosure"] = "M\u0430de with \u0410I"  # Cyrillic 'а' and 'А'
        rep_spoof_disc = cls.validate_color_lut_spec(spec_spoof_disc)
        self.assertEqual(rep_spoof_disc["verdict"], "FAIL")
        self.assertIn("MISSING_MADE_WITH_AI_DISCLOSURE", {v["code"] for v in rep_spoof_disc["violations"]})

        # AI voice / TTS / synthetic narrator / voice clone rejection (including NFKC + homoglyph + ZWSP)
        voice_cases = [
            ("bad_voice_mode", lambda s: s.__setitem__("voice_mode", "ai_narrator")),
            ("synthetic_flag_true", lambda s: s.__setitem__("synthetic_voice_used", True)),
            ("elevenlabs_plain", lambda s: s["shots"][0].__setitem__("continuity_note", "Sync grade to ElevenLabs voiceover.")),
            ("tts_homoglyph", lambda s: s.__setitem__("notes", "Uses \u0415levenLabs synt\u04bbetic n\u0430rrator.")),
            ("zwsp_voice_clone", lambda s: s["luts"][0].__setitem__("label", "V\u200boice c\u200blone test pass")),
            ("fullwidth_tts", lambda s: s["shots"][1].__setitem__("scene_mood", "\uff34\uff34\uff33 \uff41\uff55\uff44\uff49\uff4f sync")),
        ]
        for label, mutator in voice_cases:
            with self.subTest(label=label):
                spec = _make_valid_rec709_spec()
                mutator(spec)
                rep = cls.validate_color_lut_spec(spec)
                self.assertEqual(rep["verdict"], "FAIL")
                self.assertFalse(rep["gates"]["zero_ai_voice_provenance"]["passed"])

    # 6. Strict input safety: NaN/Inf, bool-as-int/float, deep JSON nesting, FIFO, symlink & output traversal
    def test_strict_input_safety_and_filesystem_hardening(self) -> None:
        # NaN / Infinity rejected by strict JSON parser
        for bad_num in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(bad_num=bad_num):
                raw = json.dumps(_make_valid_rec709_spec()).replace("100.0", bad_num, 1)
                with self.assertRaises(cls.ColorLutSpecError) as ctx:
                    cls.parse_json_strict(raw, "nan.json")
                self.assertEqual(ctx.exception.exit_code, 2)

        # Bool-as-int / bool-as-float rejected everywhere
        spec_bools = _make_valid_rec709_spec()
        spec_bools["bit_depth"] = True
        spec_bools["peak_nits"] = True
        spec_bools["min_black_nits"] = False
        spec_bools["lut_intensity"] = True
        spec_bools["luts"][0]["grid_size"] = True
        spec_bools["shots"][0]["shot_index"] = True
        spec_bools["shots"][0]["avg_luma_ire"] = True
        spec_bools["shots"][0]["contrast_ratio"] = True
        rep_bools = cls.validate_color_lut_spec(spec_bools)
        self.assertEqual(rep_bools["verdict"], "FAIL")
        bool_codes = {v["code"] for v in rep_bools["violations"]}
        self.assertTrue({
            "INVALID_BIT_DEPTH",
            "INVALID_PEAK_NITS",
            "INVALID_MIN_BLACK_NITS",
            "INVALID_LUT_INTENSITY",
            "INVALID_LUT_GRID_SIZE",
            "INVALID_SHOT_INDEX",
            "INVALID_AVG_LUMA_IRE",
            "INVALID_CONTRAST_RATIO",
        }.issubset(bool_codes), rep_bools["violations"])

        # Deep JSON nesting > 20 rejected
        nested: dict = {"leaf": "ok"}
        for _ in range(25):
            nested = {"wrap": nested}
        spec_deep = _make_valid_rec709_spec()
        spec_deep["extra"] = nested
        with self.assertRaises(cls.ColorLutSpecError) as ctx_deep:
            cls.validate_color_lut_spec(spec_deep)
        self.assertEqual(ctx_deep.exception.exit_code, 2)

        # Symlink input, FIFO input, symlink output, path traversal output, FIFO output
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            valid_path = self._write_spec(root, "valid.json", _make_valid_rec709_spec())

            # Symlink input refused
            sym_in = root / "link_in.json"
            os.symlink(valid_path, sym_in)
            with self.assertRaises(cls.ColorLutSpecError) as ctx_si:
                cls.run_color_lut_spec(sym_in)
            self.assertEqual(ctx_si.exception.exit_code, 2)

            # FIFO input refused immediately without blocking
            fifo_in = root / "pipe_in.json"
            os.mkfifo(fifo_in)
            with self.assertRaises(cls.ColorLutSpecError) as ctx_fi:
                cls.run_color_lut_spec(fifo_in)
            self.assertEqual(ctx_fi.exception.exit_code, 2)

            # Symlink output refused
            real_out = root / "real_out.json"
            real_out.write_text("{}", encoding="utf-8")
            sym_out = root / "link_out.json"
            os.symlink(real_out, sym_out)
            with self.assertRaises(cls.ColorLutSpecError) as ctx_so:
                cls.run_color_lut_spec(valid_path, json_out=sym_out)
            self.assertEqual(ctx_so.exception.exit_code, 2)

            # Path traversal on --md-out refused
            with self.assertRaises(cls.ColorLutSpecError) as ctx_tr:
                cls.run_color_lut_spec(valid_path, md_out=Path(f"{root}/sub/../escape.md"))
            self.assertEqual(ctx_tr.exception.exit_code, 2)

            # FIFO output refused
            fifo_out = root / "pipe_out.json"
            os.mkfifo(fifo_out)
            with self.assertRaises(cls.ColorLutSpecError) as ctx_fo:
                cls.run_color_lut_spec(valid_path, json_out=fifo_out)
            self.assertEqual(ctx_fo.exception.exit_code, 2)

    # 7. End-to-end CLI invocation via `python3 -m tools.neural_wars_pipeline preqc color-luts`
    def test_cli_invocation_via_preqc_color_luts(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            good_path = self._write_spec(root, "hdr10_good.json", _make_valid_hdr10_spec())
            bad_path = self._write_spec(root, "bad_canon.json", {
                **_make_valid_rec709_spec(),
                "notes": "Releasing on Amazon KDP on Feb 8, 2027.",
            })
            json_out = root / "report.json"
            md_out = root / "report.md"

            # Subprocess PASS via `python3 -m tools.neural_wars_pipeline preqc color-luts`
            proc_ok = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "tools.neural_wars_pipeline",
                    "preqc",
                    "color-luts",
                    str(good_path),
                    "--profile",
                    "hdr10_pq",
                    "--json",
                    "--json-out",
                    str(json_out),
                    "--md-out",
                    str(md_out),
                    "--strict",
                ],
                cwd=str(repo_root),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_ok.returncode, 0, proc_ok.stderr)
            stdout_payload = json.loads(proc_ok.stdout)
            self.assertEqual(stdout_payload["verdict"], "PASS")
            self.assertEqual(stdout_payload["color_profile"], "hdr10_pq")
            self.assertTrue(json_out.is_file())
            self.assertTrue(md_out.is_file())
            self.assertEqual(proc_ok.stdout, json_out.read_text(encoding="utf-8"))

            # Direct visual_drift_preqc.main FAIL -> exit code 1
            rc_fail = visual_drift_preqc.main(["color-luts", str(bad_path)])
            self.assertEqual(rc_fail, 1)

            # Direct visual_drift_preqc.main missing file -> exit code 2
            rc_missing = visual_drift_preqc.main(["color-luts", str(root / "does_not_exist.json")])
            self.assertEqual(rc_missing, 2)


if __name__ == "__main__":
    unittest.main()
