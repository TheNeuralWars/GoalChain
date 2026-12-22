#!/usr/bin/env python3
"""Unit tests for tools.neural_wars_pipeline.audio_spec (preqc audio-spec)."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.neural_wars_pipeline import audio_spec, visual_drift_preqc


def _make_valid_pack(
    *,
    profile: str = "youtube",
    voice_mode: str = "human_nico",
    integrated_lufs: float = -14.0,
    true_peak_dbtp: float = -1.2,
    sample_rate_hz: int = 48000,
    channels: int = 2,
) -> dict:
    pack = {
        "schema_version": "1.0.0",
        "title": "Fractured Code — Teaser Cut 01 (2027)",
        "profile": profile,
        "integrated_lufs": integrated_lufs,
        "true_peak_dbtp": true_peak_dbtp,
        "sample_rate_hz": sample_rate_hz,
        "channels": channels,
        "voice_mode": voice_mode,
        "synthetic_voice_used": False,
        "ai_disclosure": "Made with AI — visual frames assisted; zero AI voiceover.",
        "notes": "Book 1 of The Neural Wars trilogy (15 chapters + epilogue). Kora Vega is Mileo's partner. Launch 2027 ($0.99 launch / $3.99 regular).",
        "credits": "Written & directed by Nico Pez. Visuals: Made with AI.",
    }
    if voice_mode == "human_nico":
        pack["recorded_by"] = "Nico Pez (human_nico studio take)"
        pack["dialogue_tracks"] = 1
    else:
        pack["dialogue_tracks"] = 0
        pack["stems"] = [
            {"name": "music_bed", "kind": "music"},
            {"name": "sfx_ambient", "kind": "sfx"},
        ]
    return pack


class TestAudioSpec(unittest.TestCase):
    def _write_pack(self, tmp: Path, name: str, payload: dict) -> Path:
        p = tmp / name
        p.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return p

    def test_valid_all_profiles_and_voice_modes(self) -> None:
        cases = [
            ("x", "human_nico", -14.0, -1.1, 48000, 2),
            ("x", "captions_only", -15.5, -1.5, 44100, 1),
            ("youtube", "human_nico", -14.0, -1.2, 48000, 2),
            ("youtube", "captions_only", -14.5, -1.0, 48000, 2),
            ("festival", "human_nico", -23.5, -1.8, 48000, 2),
            ("festival", "captions_only", -24.0, -2.0, 96000, 6),
        ]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for idx, (prof, vmode, lufs, tp, sr, ch) in enumerate(cases):
                pack = _make_valid_pack(
                    profile=prof,
                    voice_mode=vmode,
                    integrated_lufs=lufs,
                    true_peak_dbtp=tp,
                    sample_rate_hz=sr,
                    channels=ch,
                )
                p = self._write_pack(root, f"valid_{idx}.json", pack)
                rep = audio_spec.run_audio_spec(p, allowed_root=root)
                self.assertEqual(
                    "PASS",
                    rep["verdict"],
                    f"Expected PASS for {prof}/{vmode}, got violations={rep['violations']}",
                )
                self.assertEqual(prof, rep["summary"]["profile"])
                self.assertEqual(vmode, rep["summary"]["voice_mode"])

    def test_deterministic_report_sha256(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p = self._write_pack(root, "det.json", _make_valid_pack())
            r1 = audio_spec.run_audio_spec(p, allowed_root=root)
            r2 = audio_spec.run_audio_spec(p, allowed_root=root)
            self.assertEqual(r1["report_sha256"], r2["report_sha256"])
            self.assertEqual(
                audio_spec.dump_json_strict(r1),
                audio_spec.dump_json_strict(r2),
            )

    def test_loudness_true_peak_sr_channel_and_bool_rejections(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bad_cases = [
                ("lufs_too_loud", {"profile": "youtube", "integrated_lufs": -10.0}),
                ("lufs_too_quiet", {"profile": "festival", "integrated_lufs": -28.0}),
                ("tp_too_hot", {"profile": "youtube", "true_peak_dbtp": -0.3}),
                ("festival_tp_hot", {"profile": "festival", "integrated_lufs": -23.0, "true_peak_dbtp": -1.1}),
                ("sr_bad_youtube", {"profile": "youtube", "sample_rate_hz": 44100}),
                ("ch_bad_youtube", {"profile": "youtube", "channels": 1}),
                ("bool_as_lufs", {"profile": "youtube", "integrated_lufs": True}),
                ("bool_as_sr", {"profile": "youtube", "sample_rate_hz": True}),
            ]
            for label, overrides in bad_cases:
                pack = _make_valid_pack()
                pack.update(overrides)
                p = self._write_pack(root, f"{label}.json", pack)
                rep = audio_spec.run_audio_spec(p, allowed_root=root)
                self.assertEqual("FAIL", rep["verdict"], f"Expected FAIL for {label}")

    def test_x_44100_advisory_warning_fails_under_strict(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pack = _make_valid_pack(profile="x", sample_rate_hz=44100, channels=2)
            p = self._write_pack(root, "x44.json", pack)
            rep_non_strict = audio_spec.run_audio_spec(
                p, allowed_root=root, config=audio_spec.AudioSpecConfig(strict=False)
            )
            self.assertEqual("PASS", rep_non_strict["verdict"])
            self.assertGreaterEqual(rep_non_strict["summary"]["warnings_count"], 1)

            rep_strict = audio_spec.run_audio_spec(
                p, allowed_root=root, config=audio_spec.AudioSpecConfig(strict=True)
            )
            self.assertEqual("FAIL", rep_strict["verdict"])

    def test_zero_ai_voice_provenance_fail_closed_and_obfuscation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            attacks = [
                ("unknown_mode", {"voice_mode": "ai_narrator"}),
                ("synth_flag_true", {"synthetic_voice_used": True}),
                ("elevenlabs_note", {"notes": "Generated with ElevenLabs voice clone for teaser."}),
                ("homoglyph_tts", {"notes": "Uses АI vоiceover narrаtion for trailer."}),
                ("zwsp_tts", {"notes": "Includes T​T​S voice track."}),
                ("me_mark_ai_voice", {"notes": "A⃝I v⃝oiceover synthetic narrator."}),
                ("captions_with_dialogue", {"voice_mode": "captions_only", "dialogue_tracks": 1}),
                ("human_missing_recorder", {"voice_mode": "human_nico", "recorded_by": ""}),
            ]
            for label, overrides in attacks:
                pack = _make_valid_pack()
                pack.update(overrides)
                p = self._write_pack(root, f"voice_{label}.json", pack)
                rep = audio_spec.run_audio_spec(p, allowed_root=root)
                self.assertEqual("FAIL", rep["verdict"], f"Expected FAIL for voice attack {label}")

    def test_missing_made_with_ai_and_canon_v71_violations(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bad = [
                ("no_disclosure", {"ai_disclosure": "Standard audio mix."}),
                ("homoglyph_disclosure", {"ai_disclosure": "Mаde with АI"}),
                ("negated_disclosure", {"ai_disclosure": "Not Made with AI"}),
                ("store_name", {"notes": "Available on Amazon Kindle in 2027."}),
                ("kora_sister", {"notes": "Kora Vega is Mileo's sister."}),
                ("crypto_leak", {"notes": "Mint GoalChain mainnet investment token."}),
                ("exact_date", {"notes": "Launches March 15, 2027."}),
            ]
            for label, overrides in bad:
                pack = _make_valid_pack()
                pack.update(overrides)
                p = self._write_pack(root, f"canon_{label}.json", pack)
                rep = audio_spec.run_audio_spec(p, allowed_root=root)
                self.assertEqual("FAIL", rep["verdict"], f"Expected FAIL for canon attack {label}")

    def test_strict_json_rejects_nan_infinity_duplicate_keys_and_non_object(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bad_raw = [
                ("nan", '{"integrated_lufs": NaN}'),
                ("inf", '{"integrated_lufs": Infinity}'),
                ("dup_key", '{"profile": "youtube", "profile": "x"}'),
                ("array_root", "[1, 2, 3]"),
            ]
            for label, raw in bad_raw:
                p = root / f"{label}.json"
                p.write_text(raw, encoding="utf-8")
                with self.assertRaises(audio_spec.AudioSpecError, msg=f"Should reject {label}"):
                    audio_spec.run_audio_spec(p, allowed_root=root)

    def test_symlink_and_fifo_o_nonblock_safety(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            real = self._write_pack(root, "real.json", _make_valid_pack())
            sym = root / "link.json"
            sym.symlink_to(real)
            with self.assertRaises(audio_spec.AudioSpecError):
                audio_spec.run_audio_spec(sym, allowed_root=root)

            fifo = root / "pipe.json"
            os.mkfifo(fifo)
            self.assertTrue(stat.S_ISFIFO(os.lstat(fifo).st_mode))
            with self.assertRaises(audio_spec.AudioSpecError):
                audio_spec.run_audio_spec(fifo, allowed_root=root)

    def test_cli_wiring_via_visual_drift_preqc_and_module(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            good = self._write_pack(root, "good.json", _make_valid_pack(profile="youtube"))
            out_json = root / "report.json"

            rc_direct = visual_drift_preqc.main(
                ["audio-spec", str(good), "--profile", "youtube", "--out", str(out_json)]
            )
            self.assertEqual(0, rc_direct)
            self.assertTrue(out_json.is_file())
            parsed = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual("PASS", parsed["verdict"])

            bad_pack = _make_valid_pack(profile="youtube")
            bad_pack["synthetic_voice_used"] = True
            bad = self._write_pack(root, "bad.json", bad_pack)
            proc = subprocess.run(
                [sys.executable, "-m", "tools.neural_wars_pipeline", "preqc", "audio-spec", str(bad), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(1, proc.returncode, f"stderr={proc.stderr}")
            bad_rep = json.loads(proc.stdout)
            self.assertEqual("FAIL", bad_rep["verdict"])

    def test_regression_malformed_loudness_lra_sr_channels_bit_depth_fail_closed(self) -> None:
        """Fail closed on bool/NaN/Inf/string/overflow/physically-invalid mix metrics."""
        # Valid optional fields pass cleanly
        ok_pack = _make_valid_pack(profile="youtube")
        ok_pack.update({"loudness_range_lu": 6.5, "bit_depth": 24, "duration_sec": 75.0})
        ok_rep = audio_spec.validate_audio_spec_pack(ok_pack)
        self.assertEqual("PASS", ok_rep["verdict"], ok_rep["violations"])

        # In-memory NaN / +Inf / -Inf rejected with exit_code=2
        for field_name in ("integrated_lufs", "true_peak_dbtp", "loudness_range_lu", "duration_sec"):
            for bad_float in (float("nan"), float("inf"), float("-inf")):
                pack = _make_valid_pack()
                pack[field_name] = bad_float
                with self.assertRaises(audio_spec.AudioSpecError) as ctx:
                    audio_spec.validate_audio_spec_pack(pack)
                self.assertEqual(2, ctx.exception.exit_code)

        # Malformed / bool / string / float-as-int / overflow / physically invalid mix fields -> FAIL
        bad_cases = [
            ("lufs_false_bool", {"integrated_lufs": False}),
            ("lufs_str", {"integrated_lufs": "-14.0"}),
            ("lufs_none", {"integrated_lufs": None}),
            ("lufs_overflow_int", {"integrated_lufs": 10**400}),
            ("lufs_physical_low", {"integrated_lufs": -80.0}),
            ("lufs_physical_high", {"integrated_lufs": 1.5}),
            ("tp_bool", {"true_peak_dbtp": False}),
            ("tp_str", {"true_peak_dbtp": "-1.2"}),
            ("tp_physical_low", {"true_peak_dbtp": -99.0}),
            ("tp_lufs_impossible_ratio", {"integrated_lufs": -14.0, "true_peak_dbtp": -25.0}),
            ("lra_bool", {"loudness_range_lu": True}),
            ("lra_str", {"loudness_range_lu": "7.5"}),
            ("lra_negative", {"loudness_range_lu": -0.5}),
            ("lra_too_high", {"loudness_range_lu": 35.0}),
            ("sr_float", {"sample_rate_hz": 48000.0}),
            ("sr_str", {"sample_rate_hz": "48000"}),
            ("sr_zero", {"sample_rate_hz": 0}),
            ("sr_nonstandard_x", {"profile": "x", "sample_rate_hz": 48001, "channels": 2}),
            ("ch_bool", {"channels": True}),
            ("ch_float", {"channels": 2.0}),
            ("ch_str", {"channels": "2"}),
            ("ch_zero", {"channels": 0}),
            ("ch_over_max", {"channels": 32}),
            ("bit_depth_bool", {"bit_depth": True}),
            ("bit_depth_float", {"bit_depth": 24.0}),
            ("bit_depth_str", {"bit_depth": "24"}),
            ("bit_depth_unsupported", {"bit_depth": 12}),
            ("duration_bool", {"duration_sec": True}),
            ("duration_zero", {"duration_sec": 0.0}),
            ("duration_negative", {"duration_sec": -10.0}),
        ]
        for label, overrides in bad_cases:
            pack = _make_valid_pack()
            pack.update(overrides)
            rep = audio_spec.validate_audio_spec_pack(pack)
            self.assertEqual("FAIL", rep["verdict"], f"Expected FAIL for {label}")
            self.assertFalse(rep["gates"]["delivery_profile_loudness"]["passed"], label)

    def test_regression_ai_voice_spoofing_vendor_aliases_and_hybrid_evasion(self) -> None:
        """Reject homoglyph/ZWSP/small-caps spoofing, vendor aliases, hybrid voice, and negation tricks."""
        # Clean legitimate policy statement still PASSES
        clean = _make_valid_pack()
        clean["notes"] = "Zero AI voiceover; only human Nico takes. Launch 2027."
        self.assertEqual("PASS", audio_spec.validate_audio_spec_pack(clean)["verdict"])

        evasions = [
            # Voice mode spoofing
            ("voice_mode_homoglyph", {"voice_mode": "hum\u0430n_nico"}),
            ("voice_mode_zwsp", {"voice_mode": "human_\u200bnico"}),
            # Expanded vendor aliases & punctuation-split / small-caps evasion
            ("vendor_11ai", {"notes": "Voice synthesized with 11ai for teaser."}),
            ("vendor_eleven_turbo", {"notes": "Rendered with eleven_turbo model."}),
            ("vendor_suno_bark", {"notes": "Uses Suno Bark audio track."}),
            ("vendor_edge_tts", {"notes": "Narrated using edge-tts."}),
            ("vendor_respeecher", {"notes": "Voice pass via Respeecher."}),
            ("vendor_dotted_rvc", {"notes": "Processed through R.V.C v2."}),
            ("vendor_dotted_xtts", {"notes": "Generated via X.T.T.S."}),
            ("vendor_compact_playht", {"notes": "Exported from P.l.a.y.H.T."}),
            ("vendor_small_caps", {"notes": "Uses \u1d07\u029f\u1d07\u1d20\u1d07\u0274\u029f\u1d00\u0299\ua731 voice."}),
            # Hybrid / AI-assisted / V2V / S2S prose & proxy recorded_by
            ("hybrid_voice_prose", {"notes": "Hybrid human/AI voice blend for teaser."}),
            ("ai_assisted_voice_prose", {"notes": "AI-assisted voice restoration pass."}),
            ("v2v_prose", {"notes": "Voice-to-voice conversion applied on trailer."}),
            ("es_voz_hibrida", {"notes": "Mezcla con voz hibrida en 2027."}),
            ("nico_proxy_trained", {"recorded_by": "Trained on Nico studio takes"}),
            ("nico_proxy_hybrid", {"recorded_by": "Nico (AI-assisted voice enhancement)"}),
            ("nico_proxy_twin", {"recorded_by": "Nico digital twin take"}),
            ("nico_homoglyph", {"recorded_by": "Nic\u043e Pez studio take"}),
            # Expanded forbidden voice flag keys
            ("flag_voice_conversion", {"voice_conversion": True}),
            ("flag_hybrid_voice", {"hybrid_voice": True}),
            ("flag_rvc_model", {"rvc_model": "nico_v2"}),
            ("flag_ai_dubbing_used", {"ai_dubbing_used": True}),
            # Double-negation & reversal-suffix policy evasion
            ("double_neg_failed", {"notes": "Failed to use zero AI voiceover."}),
            ("reversal_false", {"notes": "Zero AI voiceover: false."}),
            ("reversal_except", {"notes": "Zero AI voiceover, except for trailer intro."}),
            # Spoken stem & credit aliases forbidden in captions_only
            (
                "captions_only_vox_stem",
                {
                    "voice_mode": "captions_only",
                    "dialogue_tracks": 0,
                    "stems": [{"name": "lead_vox", "kind": "audio"}],
                },
            ),
            (
                "captions_only_vo_credit",
                {
                    "voice_mode": "captions_only",
                    "dialogue_tracks": 0,
                    "stems": [{"name": "music_bed", "kind": "music"}],
                    "credits": [{"role": "V.O.", "name": "Nico Pez"}],
                },
            ),
        ]
        for label, overrides in evasions:
            pack = _make_valid_pack()
            pack.update(overrides)
            rep = audio_spec.validate_audio_spec_pack(pack)
            self.assertEqual("FAIL", rep["verdict"], f"Expected FAIL for voice evasion {label}")
            self.assertFalse(rep["gates"]["zero_ai_voice_provenance"]["passed"], label)

    def test_regression_disclosure_evasion_and_suppression_flags(self) -> None:
        """Reject missing, obfuscated, prefix/suffix-negated, or flag-suppressed AI disclosure."""
        missing = _make_valid_pack()
        del missing["ai_disclosure"]
        rep_missing = audio_spec.validate_audio_spec_pack(missing)
        self.assertEqual("FAIL", rep_missing["verdict"])
        self.assertFalse(rep_missing["gates"]["mandatory_ai_disclosure"]["passed"])

        bad_cases = [
            ("suffix_false", {"ai_disclosure": "Made with AI: false"}),
            ("suffix_off", {"ai_disclosure": "Made with AI = off"}),
            ("suffix_removed", {"ai_disclosure": "Made with AI (removed)"}),
            ("suffix_question_no", {"ai_disclosure": "Made with AI? no"}),
            ("suffix_es_falso", {"ai_disclosure": "Made with AI es falso"}),
            ("prefix_omit", {"ai_disclosure": "Omit Made with AI badge"}),
            ("prefix_does_not_include", {"ai_disclosure": "Does not include Made with AI"}),
            ("prefix_es_no_incluye", {"ai_disclosure": "No incluye Made with AI"}),
            ("zwsp_disclosure", {"ai_disclosure": "Made\u200b with AI"}),
            ("combining_disclosure", {"ai_disclosure": "Made with A\u0301I"}),
            ("bidi_disclosure", {"ai_disclosure": "Made with \u202eAI"}),
            ("flag_hide_true", {"hide_ai_disclosure": True}),
            ("flag_omit_true", {"omit_ai_disclosure": True}),
            ("flag_disable_true", {"disable_ai_disclosure": True}),
            ("flag_made_with_ai_false", {"made_with_ai": False}),
            ("flag_include_false", {"include_ai_disclosure": False}),
            ("flag_has_false", {"has_ai_disclosure": False}),
        ]
        for label, overrides in bad_cases:
            pack = _make_valid_pack()
            pack.update(overrides)
            rep = audio_spec.validate_audio_spec_pack(pack)
            self.assertEqual("FAIL", rep["verdict"], f"Expected FAIL for disclosure case {label}")
            self.assertFalse(rep["gates"]["mandatory_ai_disclosure"]["passed"], label)

    def test_regression_canon_v71_drift_obfuscation_stores_dates_investment(self) -> None:
        """Reject homoglyph/ZWSP/punctuation-split Canon v7.1 drift, Kora sister, stores, dates & investment."""
        # Clean negated pre-order note remains allowed
        clean_neg = _make_valid_pack()
        clean_neg["notes"] = "Book 1 (15 chapters + epilogue). Kora Vega is Mileo's partner. No pre-order yet; launch 2027."
        self.assertEqual("PASS", audio_spec.validate_audio_spec_pack(clean_neg)["verdict"])

        canon_attacks = [
            # Kora sister / Kora Chen with homoglyph, ZWSP, and cross-field split
            ("kora_homoglyph_sister", {"notes": "K\u043er\u0430 Veg\u0430 is Mile\u043e's s\u0456ster."}),
            ("kora_zwsp_sister", {"notes": "Kora Vega is Mileo's s\u200bister."}),
            ("kora_chen_surname", {"notes": "Featuring Kora Chen in teaser cut."}),
            ("kora_cross_field", {"title": "Fractured Code — Kora Vega", "notes": "is Mileo's sister in 2027."}),
            # Store names: small-caps, Cherokee, punctuation-split, key name
            ("store_small_caps", {"notes": "Launching on \u1d00\u1d0d\u1d00\u1d22\u1d0f\u0274 in 2027."}),
            ("store_cherokee", {"notes": "Launching on \u13aaM\u13aa\u13c3ON in 2027."}),
            ("store_punct_split", {"notes": "Coming on A.m.a.z.o.n K.D.P in 2027."}),
            ("store_key_name", {"amazon_url": "https://example.com"}),
            # Brand separation: punctuation-split & key name
            ("brand_punct_split", {"notes": "Powered by S.o.l.a.n.a m.a.i.n.n.e.t in 2027."}),
            ("brand_key_name", {"solana_wallet": "demo_ref"}),
            # Exact dates (homoglyph, ZWSP, structured key) & premature launch claims
            ("date_homoglyph", {"notes": "Launches M\u0430rch 15, 2027."}),
            ("date_zwsp", {"notes": "Launches Feb\u200bruary 8, 2027."}),
            ("date_structured_key", {"release_date": "2027-02-08"}),
            ("premature_available_now", {"notes": "Fractured Code is available now."}),
            ("premature_preorder", {"notes": "Pre-order now for 2027 delivery."}),
            ("premature_es", {"notes": "Fractured Code disponible ahora."}),
            # Investment / revenue-share claims (EN, ES, homoglyph, ZWSP, key name)
            ("invest_homoglyph", {"notes": "Offers r\u0435venue sh\u0430re in 2027."}),
            ("invest_zwsp", {"notes": "Offers revenue\u200b share in 2027."}),
            ("invest_es_ganancias", {"notes": "Promete ganancias garantizadas en 2027."}),
            ("invest_es_dividendos", {"notes": "Paga dividendos en 2027."}),
            ("invest_key_name", {"revenue_share": 0.1}),
        ]
        for label, overrides in canon_attacks:
            pack = _make_valid_pack()
            pack.update(overrides)
            rep = audio_spec.validate_audio_spec_pack(pack)
            self.assertEqual("FAIL", rep["verdict"], f"Expected FAIL for Canon attack {label}")
            self.assertFalse(rep["gates"]["canon_v7_1"]["passed"], label)

    def test_regression_strict_json_overflow_nul_depth_and_path_hardening(self) -> None:
        """Reject overflow floats, escaped NULs, excessive depth, traversal, trailing sep, and root escapes."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "allowed"
            outside = Path(td) / "outside"
            root.mkdir()
            outside.mkdir()

            bad_json_payloads = [
                ("neg_inf", '{"integrated_lufs": -Infinity}'),
                ("overflow_float_pos", '{"integrated_lufs": 1e309}'),
                ("overflow_float_neg", '{"integrated_lufs": -1e309}'),
                ("escaped_nul_val", '{"notes": "hello\\u0000world"}'),
                ("escaped_nul_key", '{"bad\\u0000key": 1}'),
                ("deep_nesting", '{"a":' * 1500 + "1" + "}" * 1500),
                ("scalar_root", '"just a string"'),
            ]
            for label, raw in bad_json_payloads:
                p = root / f"{label}.json"
                p.write_text(raw, encoding="utf-8")
                with self.assertRaises(audio_spec.AudioSpecError, msg=f"Should reject {label}") as ctx:
                    audio_spec.run_audio_spec(p, allowed_root=root)
                self.assertEqual(2, ctx.exception.exit_code, label)

            # Raw NUL byte in file
            raw_nul = root / "raw_nul.json"
            raw_nul.write_bytes(b'{"notes": "a\x00b"}')
            with self.assertRaises(audio_spec.AudioSpecError) as ctx_nul:
                audio_spec.run_audio_spec(raw_nul, allowed_root=root)
            self.assertEqual(2, ctx_nul.exception.exit_code)

            # Out-of-root input, multi-layer URL-encoded traversal, trailing slash, out-of-root output, collision
            valid_in = self._write_pack(root, "valid.json", _make_valid_pack())
            outside_in = self._write_pack(outside, "escape.json", _make_valid_pack())
            with self.assertRaises(audio_spec.AudioSpecError) as ctx_in_esc:
                audio_spec.run_audio_spec(outside_in, allowed_root=root)
            self.assertEqual(2, ctx_in_esc.exception.exit_code)

            with self.assertRaises(audio_spec.AudioSpecError) as ctx_trav:
                audio_spec.run_audio_spec(Path("%2525252e%2525252e/escape.json"), allowed_root=root)
            self.assertEqual(2, ctx_trav.exception.exit_code)

            with self.assertRaises(audio_spec.AudioSpecError) as ctx_slash:
                audio_spec.run_audio_spec(f"{valid_in}/", allowed_root=root)
            self.assertEqual(2, ctx_slash.exception.exit_code)

            with self.assertRaises(audio_spec.AudioSpecError) as ctx_out_esc:
                audio_spec.run_audio_spec(
                    valid_in,
                    allowed_root=root,
                    output_root=root,
                    out_json=outside / "out.json",
                )
            self.assertEqual(2, ctx_out_esc.exception.exit_code)

            with self.assertRaises(audio_spec.AudioSpecError) as ctx_coll:
                audio_spec.run_audio_spec(valid_in, allowed_root=root, out_json=valid_in)
            self.assertEqual(2, ctx_coll.exception.exit_code)

    def test_regression_deterministic_json_stability_and_cli_exit_codes(self) -> None:
        """Verify deterministic JSON/SHA-256 output and fail-closed CLI exit codes (0, 1, 2)."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pack_dict = _make_valid_pack(profile="youtube")
            p1 = self._write_pack(root, "det_a.json", pack_dict)
            # Reordered keys in-memory produce identical canonical report_sha256
            reversed_pack = dict(reversed(list(pack_dict.items())))
            rep_a = audio_spec.validate_audio_spec_pack(pack_dict)
            rep_b = audio_spec.validate_audio_spec_pack(reversed_pack)
            self.assertEqual(rep_a["report_sha256"], rep_b["report_sha256"])
            self.assertEqual(
                audio_spec.compute_report_sha256(rep_a),
                rep_a["report_sha256"],
            )
            self.assertEqual(
                audio_spec.dump_json_strict(rep_a),
                audio_spec.dump_json_strict(rep_b),
            )
            self.assertNotIn("generated_at", rep_a)

            # CLI --out byte-identical across repeated runs -> exit 0
            out1 = root / "out1.json"
            out2 = root / "out2.json"
            rc1 = audio_spec.main([str(p1), "--root", str(root), "--output-root", str(root), "--out", str(out1)])
            rc2 = audio_spec.main([str(p1), "--root", str(root), "--output-root", str(root), "--out", str(out2)])
            self.assertEqual(0, rc1)
            self.assertEqual(0, rc2)
            self.assertEqual(out1.read_bytes(), out2.read_bytes())

            # Exit 1 on --strict advisory warning (x @ 44.1 kHz)
            x44 = self._write_pack(root, "x44.json", _make_valid_pack(profile="x", sample_rate_hz=44100))
            self.assertEqual(0, audio_spec.main([str(x44), "--root", str(root)]))
            self.assertEqual(1, audio_spec.main([str(x44), "--root", str(root), "--strict"]))

            # Exit 2 on non-finite JSON (NaN / 1e309), missing file, or invalid CLI usage
            nan_file = root / "nan.json"
            nan_file.write_text('{"integrated_lufs": NaN}', encoding="utf-8")
            self.assertEqual(2, audio_spec.main([str(nan_file), "--root", str(root)]))
            self.assertEqual(2, audio_spec.main([str(root / "does_not_exist.json"), "--root", str(root)]))
            self.assertEqual(2, audio_spec.main([]))
            self.assertEqual(2, audio_spec.main([str(p1), "--pack", str(p1)]))


if __name__ == "__main__":
    unittest.main()
