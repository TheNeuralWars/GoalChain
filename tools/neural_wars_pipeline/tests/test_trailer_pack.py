from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.neural_wars_pipeline import trailer_pack as tp


def _valid_manifest(caption_path: str | None = None) -> dict:
    cap_entry: dict = {
        "track_id": "cap_en",
        "language": "en",
        "format": "srt",
        "content": (
            "1\n"
            "00:00:00,000 --> 00:00:04,000\n"
            "2148 Neo-Citania. 432 Hz keeps the city quiet.\n\n"
            "2\n"
            "00:00:22,000 --> 00:00:26,000\n"
            "The Neural Wars: Fractured Code (2027) — Made with AI.\n"
        ),
    }
    if caption_path is not None:
        cap_entry = {
            "track_id": "cap_en",
            "language": "en",
            "format": "srt",
            "path": caption_path,
        }
    return {
        "title": "The Neural Wars: Fractured Code — Official Teaser",
        "project_id": "fractured_code_teaser_v71",
        "cut_id": "teaser_cut_01",
        "profile": "teaser",
        "director": "Nico Pez",
        "editor": "Director Neural / Obra",
        "logline": (
            "In 2148 Neo-Citania, Mileo Chen and his Fractured partner Kora Vega "
            "fight to stop a twenty-day countdown across 15 chapters + epilogue."
        ),
        "target_aspect_ratio": "16:9",
        "target_fps": 24.0,
        "credits": [
            {"role": "Creator", "name": "Nico Pez"},
            {"role": "Disclosure", "name": "Made with AI"},
        ],
        "disclosure": {
            "made_with_ai": True,
            "label": "Made with AI",
            "no_ai_voice": True,
        },
        "shots": [
            {
                "shot_id": "S01_HOOK",
                "beat": "hook",
                "duration_sec": 5.0,
                "aspect_ratio": "16:9",
                "fps": 24.0,
                "characters": ["mileo_chen"],
                "location": "neo_citania_glass",
                "frequency": "432 Hz",
                "transition_in": "fade_in",
                "notes": "Opening view of Neo-Citania glass skyline.",
            },
            {
                "shot_id": "S02_INCITING",
                "beat": "inciting",
                "duration_sec": 5.0,
                "aspect_ratio": "16:9",
                "fps": 24.0,
                "characters": ["mileo_chen"],
                "location": "neo_citania_glass",
                "frequency": "432 Hz",
                "transition_in": "hard_cut",
                "notes": "The impossible 158th leaf appears.",
            },
            {
                "shot_id": "S03_ESCALATION",
                "beat": "escalation",
                "duration_sec": 6.0,
                "aspect_ratio": "16:9",
                "fps": 24.0,
                "characters": ["mileo_chen", "kora_vega"],
                "location": "tunnel_six",
                "frequency": "528 Hz",
                "transition_in": "frequency_shift",
                "notes": "Kora Vega, Mileo's partner, pulls him through Tunnel Six.",
            },
            {
                "shot_id": "S04_CLIMAX",
                "beat": "climax",
                "duration_sec": 6.0,
                "aspect_ratio": "16:9",
                "fps": 24.0,
                "characters": ["mileo_chen", "kora_vega", "sierra_catalano"],
                "location": "vent_shaft",
                "frequency": "528 Hz",
                "transition_in": "hard_cut",
                "notes": "Countdown to harvest eight million minds.",
            },
            {
                "shot_id": "S05_ENDCARD",
                "beat": "end_card",
                "duration_sec": 4.0,
                "aspect_ratio": "16:9",
                "fps": 24.0,
                "characters": [],
                "location": "end_card",
                "frequency": "528 Hz",
                "transition_in": "fade_to_black",
                "notes": "Fractured Code — 2027 — Made with AI.",
            },
        ],
        "audio_tracks": [
            {
                "track_id": "aud_score",
                "type": "score",
                "label": "Original 432 Hz to 528 Hz dark synth score",
                "lufs": -14.0,
            },
            {
                "track_id": "aud_sfx",
                "type": "sfx",
                "label": "Ambient tunnel resonance and rain",
                "lufs": -18.0,
            },
        ],
        "caption_tracks": [cap_entry],
        "end_cards": [
            {
                "card_id": "ec_main",
                "text": "The Neural Wars: Fractured Code — 2027 — $0.99 launch / $3.99 regular — Made with AI",
                "duration_sec": 4.0,
                "made_with_ai_disclosure": True,
            }
        ],
    }


class TestTrailerPack(unittest.TestCase):
    def test_happy_path_byte_deterministic(self) -> None:
        manifest = _valid_manifest()
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            mpath = td_path / "trailer_manifest.json"
            mpath.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
            out1 = td_path / "out1"
            out2 = td_path / "out2"
            p1 = tp.build_trailer_pack(mpath, out_dir=out1)
            p2 = tp.build_trailer_pack(mpath, out_dir=out2)
            self.assertTrue(p1["gates"]["all_passed"])
            self.assertEqual(p1["pack_sha256"], p2["pack_sha256"])
            self.assertEqual(
                (out1 / tp.DEFAULT_JSON_FILENAME).read_bytes(),
                (out2 / tp.DEFAULT_JSON_FILENAME).read_bytes(),
            )
            self.assertEqual(
                (out1 / tp.DEFAULT_MD_FILENAME).read_bytes(),
                (out2 / tp.DEFAULT_MD_FILENAME).read_bytes(),
            )
            md = (out1 / tp.DEFAULT_MD_FILENAME).read_text(encoding="utf-8")
            self.assertIn("Made with AI", md)
            self.assertIn("S01_HOOK", md)

    def test_runtime_out_of_bounds_fails_closed(self) -> None:
        manifest = _valid_manifest()
        for shot in manifest["shots"]:
            shot["duration_sec"] = 1.0  # 5s total < 15s teaser min
        with self.assertRaises(tp.TrailerPackError) as ctx:
            tp.compile_trailer_pack(manifest)
        self.assertEqual(ctx.exception.exit_code, 1)
        gates = {v.gate for v in ctx.exception.violations}
        self.assertIn("beat_pacing_and_runtime", gates)

    def test_missing_required_beat_fails_closed(self) -> None:
        manifest = _valid_manifest()
        manifest["shots"] = [s for s in manifest["shots"] if s["beat"] != "climax"]
        manifest["shots"][0]["duration_sec"] = 8.0
        with self.assertRaises(tp.TrailerPackError) as ctx:
            tp.compile_trailer_pack(manifest)
        codes = {v.code for v in ctx.exception.violations}
        self.assertTrue(any("BEAT" in c for c in codes), codes)

    def test_aspect_ratio_and_fps_mismatch_fail_closed(self) -> None:
        manifest = _valid_manifest()
        manifest["shots"][2]["aspect_ratio"] = "9:16"
        manifest["shots"][3]["fps"] = 30.0
        with self.assertRaises(tp.TrailerPackError) as ctx:
            tp.compile_trailer_pack(manifest)
        gates = {v.gate for v in ctx.exception.violations}
        self.assertIn("aspect_ratio_and_fps_uniformity", gates)

    def test_missing_made_with_ai_end_card_or_captions_fail_closed(self) -> None:
        m1 = _valid_manifest()
        m1["end_cards"] = [{"card_id": "ec_main", "text": "Fractured Code 2027", "duration_sec": 4.0}]
        m1["disclosure"] = {"made_with_ai": False}
        with self.assertRaises(tp.TrailerPackError) as ctx1:
            tp.compile_trailer_pack(m1)
        self.assertEqual(ctx1.exception.exit_code, 1)

        m2 = _valid_manifest()
        m2["caption_tracks"] = []
        with self.assertRaises(tp.TrailerPackError) as ctx2:
            tp.compile_trailer_pack(m2)
        self.assertEqual(ctx2.exception.exit_code, 1)

    def test_ai_voiceover_and_homoglyph_obfuscation_fail_closed(self) -> None:
        # Direct TTS / AI voice
        m1 = _valid_manifest()
        m1["audio_tracks"].append(
            {"track_id": "aud_vo", "type": "voiceover", "label": "ElevenLabs AI voice narration", "lufs": -14.0}
        )
        with self.assertRaises(tp.TrailerPackError) as ctx1:
            tp.compile_trailer_pack(m1)
        self.assertTrue(any(v.gate == "zero_ai_voice" for v in ctx1.exception.violations))

        # Homoglyph + ZWSP obfuscated synthetic voice
        m2 = _valid_manifest()
        m2["audio_tracks"].append(
            {
                "track_id": "aud_obf",
                "type": "narration",
                "label": "E\u200blevenL\u0430bs synthetic\u200b tts clone",
                "lufs": -14.0,
            }
        )
        with self.assertRaises(tp.TrailerPackError) as ctx2:
            tp.compile_trailer_pack(m2)
        self.assertTrue(any(v.gate == "zero_ai_voice" for v in ctx2.exception.violations))

    def test_canon_v7_1_violations_fail_closed(self) -> None:
        # Kora Vega as sister + store name + exact launch date
        m = _valid_manifest()
        m["logline"] = "Mileo Chen and his sister Kora Vega launch on Amazon Kindle on March 15, 2027."
        with self.assertRaises(tp.TrailerPackError) as ctx:
            tp.compile_trailer_pack(m)
        gates = {v.gate for v in ctx.exception.violations}
        self.assertIn("canon_v7_1", gates)

    def test_non_finite_json_and_symlink_and_fifo_safety(self) -> None:
        # NaN rejected in strict JSON
        with self.assertRaises(tp.TrailerPackError) as ctx_nan:
            tp.parse_json_strict('{"duration_sec": NaN}', "test.json")
        self.assertEqual(ctx_nan.exception.exit_code, 2)

        m = _valid_manifest()
        m["shots"][0]["duration_sec"] = float("inf")
        with self.assertRaises(tp.TrailerPackError) as ctx_inf:
            tp.compile_trailer_pack(m)
        self.assertEqual(ctx_inf.exception.exit_code, 2)

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            real = td_path / "real.json"
            real.write_text(json.dumps(_valid_manifest()), encoding="utf-8")
            sym = td_path / "sym.json"
            sym.symlink_to(real)
            with self.assertRaises(tp.TrailerPackError) as ctx_sym:
                tp.build_trailer_pack(sym)
            self.assertEqual(ctx_sym.exception.exit_code, 2)

            # Path traversal in caption track
            m_trav = _valid_manifest(caption_path="../../etc/passwd")
            m_trav_path = td_path / "trav.json"
            m_trav_path.write_text(json.dumps(m_trav), encoding="utf-8")
            with self.assertRaises(tp.TrailerPackError) as ctx_trav:
                tp.build_trailer_pack(m_trav_path, asset_root=td_path)
            self.assertIn(ctx_trav.exception.exit_code, (1, 2))

            # FIFO must not hang (O_NONBLOCK)
            fifo = td_path / "hang.json"
            os.mkfifo(fifo)
            with self.assertRaises(tp.TrailerPackError) as ctx_fifo:
                tp.build_trailer_pack(fifo)
            self.assertEqual(ctx_fifo.exception.exit_code, 2)

    def test_cli_preqc_trailer_pack_invocation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            mpath = td_path / "manifest.json"
            mpath.write_text(json.dumps(_valid_manifest()), encoding="utf-8")
            out_dir = td_path / "out"
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "tools.neural_wars_pipeline",
                    "preqc",
                    "trailer-pack",
                    "--manifest",
                    str(mpath),
                    "--out-dir",
                    str(out_dir),
                    "--json",
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            payload = json.loads(proc.stdout)
            self.assertTrue(payload["gates"]["all_passed"])
            self.assertTrue((out_dir / tp.DEFAULT_JSON_FILENAME).is_file())
            self.assertTrue((out_dir / tp.DEFAULT_MD_FILENAME).is_file())


    def test_peer_review_armenian_cyrillic_homoglyph_and_enclosing_mark_folding(self) -> None:
        from tools.neural_wars_pipeline.visual_drift_preqc import fold_canon_confusables
        folded = fold_canon_confusables("A\u20dd\u043c\u0251z\u0585\u0578 K\u0269\u0578dle")
        self.assertIn("amazon", folded.lower())
        self.assertIn("kindle", folded.lower())

    def test_peer_review_spanish_negation_blocks_fake_ai_disclosure(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            m = _valid_manifest()
            m["disclosure"]["label"] = "Nunca Made with AI"
            m["credits"][1]["name"] = "Sin Made with AI"
            m["caption_tracks"][0]["content"] = (
                "1\n00:00:00,000 --> 00:00:04,000\n2148 Neo-Citania.\n\n"
                "2\n00:00:22,000 --> 00:00:26,000\nNunca Made with AI (2027).\n"
            )
            mpath = Path(td) / "manifest.json"
            mpath.write_text(json.dumps(m), encoding="utf-8")
            with self.assertRaises(tp.TrailerPackError) as ctx:
                tp.build_trailer_pack(mpath)
            self.assertEqual(ctx.exception.exit_code, 1)

if __name__ == "__main__":
    unittest.main()
