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


if __name__ == "__main__":
    unittest.main()
