#!/usr/bin/env python3
"""Unit tests for tools.neural_wars_pipeline.storyboard_pack (preqc storyboard-pack)."""

from __future__ import annotations

import copy
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.neural_wars_pipeline import storyboard_pack as sp
from tools.neural_wars_pipeline import visual_drift_preqc


def _make_valid_vertical_reel(*, voice_mode: str = "captions_only") -> dict:
    pack: dict = {
        "schema_version": "1.0.0",
        "pack_id": "FC-REEL-01",
        "title": "Fractured Code — Sector 17 Awakening Reel (2027)",
        "director": "Nico Pez",
        "synopsis": (
            "In 2148 Neo-Citania, Mileo Chen and his partner Kora Vega cut the 432 Hz "
            "cage across 15 chapters + epilogue."
        ),
        "aspect_ratio": "9:16",
        "width": 1080,
        "height": 1920,
        "target_runtime_sec": 24.0,
        "voice_mode": voice_mode,
        "synthetic_voice_used": False,
        "ai_disclosure": "Made with AI — Grok Imagine frames; zero AI voiceover.",
        "notes": "Book 1 of The Neural Wars (2027). Launch pricing $0.99 / regular $3.99.",
        "beats": [
            {
                "beat_index": 1,
                "shot_id": "FC-R01-01",
                "duration_sec": 5.0,
                "start_sec": 0.0,
                "end_sec": 5.0,
                "aspect_ratio": "9:16",
                "width": 1080,
                "height": 1920,
                "visual_prompt": "Vertical portrait of Mileo Chen beneath sterile Neo-Citania glass towers.",
                "caption": "2148. The city hums at 432 Hz.",
                "transition_out": "hard_cut",
                "continuity_cue": "Lighting: cold steel blue; Wardrobe: matte grey jacket; Location: neo_citania_glass",
            },
            {
                "beat_index": 2,
                "shot_id": "FC-R01-02",
                "duration_sec": 6.5,
                "start_sec": 5.0,
                "end_sec": 11.5,
                "aspect_ratio": "9:16",
                "width": 1080,
                "height": 1920,
                "visual_prompt": "Close-up on Mileo's left wrist as the indigo Serpent Coil flares to life.",
                "caption": "One fractured link breaks the silence.",
                "transition_out": "match_cut",
                "continuity_cue": {
                    "camera": "macro handheld push-in",
                    "lighting": "indigo bioluminescent pulse",
                    "location": "sector_17_link",
                    "wardrobe": "rolled left cuff showing Serpent Coil",
                },
            },
            {
                "beat_index": 3,
                "shot_id": "FC-R01-03",
                "duration_sec": 7.5,
                "start_sec": 11.5,
                "end_sec": 19.0,
                "aspect_ratio": "9:16",
                "width": 1080,
                "height": 1920,
                "visual_prompt": "Kora Vega, Mileo's partner, pulls him into Tunnel Six rain and sodium mist.",
                "caption": "528 Hz. Awakening begins.",
                "transition_out": "dissolve",
                "continuity_cue": "Lighting: sodium amber vs indigo; Wardrobe: Kora copper-bronze vest; Location: tunnel_six",
            },
            {
                "beat_index": 4,
                "shot_id": "FC-R01-04",
                "duration_sec": 5.0,
                "start_sec": 19.0,
                "end_sec": 24.0,
                "aspect_ratio": "9:16",
                "width": 1080,
                "height": 1920,
                "description": "Fractured Code end card over dark atmospheric grain — 2027 — Made with AI.",
                "caption": "The Neural Wars: Fractured Code (2027) — Made with AI.",
                "transition_out": "end_card",
                "continuity_cue": "Lighting: deep void fade; Camera: locked center title",
            },
        ],
    }
    if voice_mode == "human_nico":
        pack["recorded_by"] = "Nico Pez (studio microphone take)"
    else:
        pack["dialogue_tracks"] = 0
    return pack


def _make_valid_trailer_cut(*, voice_mode: str = "human_nico") -> dict:
    pack: dict = {
        "schema_version": "1.0.0",
        "pack_id": "FC-TRL-01",
        "title": "The Neural Wars: Fractured Code — Official 16:9 Trailer Cut",
        "profile": "trailer_cut",
        "director": "Nico Pez",
        "synopsis": (
            "Mileo Chen and his Fractured partner Kora Vega race a twenty-day countdown "
            "across 15 chapters + epilogue."
        ),
        "aspect_ratio": "16:9",
        "resolution": {"width": 1920, "height": 1080},
        "target_runtime_sec": 60.0,
        "voice_mode": voice_mode,
        "synthetic_voice_used": False,
        "ai_disclosure": "Made with AI — visuals assisted; zero synthetic voice.",
        "notes": "Coming 2027. Book 1: Fractured Code (15 chapters + epilogue).",
        "beats": [
            {
                "beat_index": 1,
                "shot_id": "FC-T01-01",
                "duration_sec": 10.0,
                "aspect_ratio": "16:9",
                "dimensions": {"width": 1920, "height": 1080},
                "visual_prompt": "Wide aerial sweep of Neo-Citania glass towers veiled in 432 Hz mist.",
                "caption": "Every mind connected. Every silence enforced.",
                "transition_out": "j_cut",
                "continuity_cue": "Lighting: sterile overcast cyan; Camera: slow drone push; Location: neo_citania_glass",
            },
            {
                "beat_index": 2,
                "shot_id": "FC-T01-02",
                "duration_sec": 12.0,
                "aspect_ratio": "16:9",
                "dimensions": {"width": 1920, "height": 1080},
                "visual_prompt": "Mileo discovers the impossible 158th leaf pulsing beside Sector 17 Link.",
                "caption": "Until Mileo Chen hears 528 Hz.",
                "transition_out": "match_cut",
                "continuity_cue": "Lighting: cold steel + indigo glint; Wardrobe: grey tech coat; Location: sector_17_link",
            },
            {
                "beat_index": 3,
                "shot_id": "FC-T01-03",
                "duration_sec": 14.0,
                "aspect_ratio": "16:9",
                "dimensions": {"width": 1920, "height": 1080},
                "visual_prompt": "Kora Vega guides Mileo through Tunnel Six as patrol drones sweep overhead.",
                "caption": "Kora Vega is his partner in the Fractured underground.",
                "transition_out": "whip_pan",
                "continuity_cue": "Lighting: damp amber sodium; Wardrobe: copper-bronze vest; Location: tunnel_six",
            },
            {
                "beat_index": 4,
                "shot_id": "FC-T01-04",
                "duration_sec": 14.0,
                "aspect_ratio": "16:9",
                "dimensions": {"width": 1920, "height": 1080},
                "visual_prompt": "Sierra Catalano confronts the Architect conduit inside Node 17 Server Cathedral.",
                "caption": "Twenty days before eight million minds are harvested.",
                "transition_out": "dissolve",
                "continuity_cue": "Lighting: high-contrast indigo shafts; Camera: low dolly arc; Location: node_17_server_cathedral",
            },
            {
                "beat_index": 5,
                "shot_id": "FC-T01-05",
                "duration_sec": 10.0,
                "aspect_ratio": "16:9",
                "dimensions": {"width": 1920, "height": 1080},
                "description": "Title card: The Neural Wars — Fractured Code — 2027 — Made with AI.",
                "caption": "Fractured Code — 2027 — Made with AI.",
                "transition_out": "fade_to_black",
                "continuity_cue": "Lighting: copper-gold title over deep black; Camera: static frame",
            },
        ],
    }
    if voice_mode == "human_nico":
        pack["recorded_by"] = "Nico Pez (human_nico voice take)"
    else:
        pack["dialogue_tracks"] = 0
    return pack


class TestStoryboardPack(unittest.TestCase):
    def _write_pack(self, root: Path, name: str, payload: dict) -> Path:
        p = root / name
        p.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return p

    # 1. Valid 9:16 vertical reel & 16:9 trailer cut with human_nico and captions_only + deterministic exports
    def test_valid_vertical_reel_and_trailer_cut_both_voice_modes_and_deterministic_exports(self) -> None:
        cases = [
            ("vertical_reel", "9:16", "captions_only", _make_valid_vertical_reel(voice_mode="captions_only")),
            ("vertical_reel", "9:16", "human_nico", _make_valid_vertical_reel(voice_mode="human_nico")),
            ("trailer_cut", "16:9", "human_nico", _make_valid_trailer_cut(voice_mode="human_nico")),
            ("trailer_cut", "16:9", "captions_only", _make_valid_trailer_cut(voice_mode="captions_only")),
        ]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for idx, (exp_profile, exp_ar, exp_vmode, pack) in enumerate(cases):
                p = self._write_pack(root, f"valid_{idx}.json", pack)
                j1 = root / f"out_{idx}_a.json"
                j2 = root / f"out_{idx}_b.json"
                m1 = root / f"out_{idx}_a.md"
                m2 = root / f"out_{idx}_b.md"

                r1 = sp.run_storyboard_pack(p, allowed_root=root, output_root=root, json_out=j1, md_out=m1)
                r2 = sp.run_storyboard_pack(p, allowed_root=root, output_root=root, json_out=j2, md_out=m2)

                self.assertEqual("PASS", r1["verdict"], f"{exp_profile}/{exp_vmode}: {r1['violations']}")
                self.assertEqual(exp_profile, r1["profile"])
                self.assertEqual(exp_ar, r1["aspect_ratio"])
                self.assertEqual(exp_vmode, r1["summary"]["voice_mode"])
                self.assertNotIn("generated_at", r1)

                # Byte-identical deterministic JSON & Markdown exports
                self.assertEqual(r1["report_sha256"], r2["report_sha256"])
                self.assertEqual(j1.read_bytes(), j2.read_bytes())
                self.assertEqual(m1.read_bytes(), m2.read_bytes())

                # Verify canonical beat table timecodes (MM:SS.s)
                if exp_profile == "vertical_reel":
                    self.assertEqual("00:00.0–00:05.0", r1["beat_table"][0]["timecode_range"])
                    self.assertEqual("00:05.0–00:11.5", r1["beat_table"][1]["timecode_range"])
                    self.assertEqual("00:19.0–00:24.0", r1["beat_table"][3]["timecode_range"])
                    self.assertEqual("00:24.0", r1["runtime"]["total_runtime_tc"])
                else:
                    self.assertEqual("00:00.0–00:10.0", r1["beat_table"][0]["timecode_range"])
                    self.assertEqual("00:50.0–01:00.0", r1["beat_table"][4]["timecode_range"])
                    self.assertEqual("01:00.0", r1["runtime"]["total_runtime_tc"])

                # Verify Markdown beat sheet contents
                md = m1.read_text(encoding="utf-8")
                self.assertIn("# Director Beat Sheet", md)
                self.assertIn(exp_ar, md)
                self.assertIn(exp_vmode, md)
                self.assertIn("Made with AI", md)
                self.assertIn(r1["beat_table"][0]["shot_id"], md)
                self.assertIn(r1["beat_table"][0]["timecode_range"], md)
                self.assertIn(r1["beat_table"][0]["transition_out"], md)

            # In-memory key-order invariance yields identical report_sha256
            base = _make_valid_vertical_reel()
            reordered = dict(reversed(list(base.items())))
            ra = sp.validate_storyboard_pack(base)
            rb = sp.validate_storyboard_pack(reordered)
            self.assertEqual(ra["report_sha256"], rb["report_sha256"])
            self.assertEqual(sp.dump_json_strict(ra), sp.dump_json_strict(rb))

            # Injection-safe Markdown escaping (pipes and HTML tags)
            inj = _make_valid_vertical_reel()
            inj["beats"][0]["caption"] = "432 Hz | <script>alert(1)</script>"
            md_inj = sp.render_storyboard_markdown(sp.validate_storyboard_pack(inj))
            self.assertNotIn("<script>", md_inj)
            self.assertIn("&lt;script&gt;", md_inj)
            self.assertIn(r"\|", md_inj)

    # 2. Out-of-order beats, timecode discontinuity, runtime over/under budget
    def test_beat_ordering_timecodes_and_runtime_budgets(self) -> None:
        # Out-of-order beat_index
        out_of_order = _make_valid_vertical_reel()
        out_of_order["beats"][1]["beat_index"] = 3
        out_of_order["beats"][2]["beat_index"] = 2
        rep_ooo = sp.validate_storyboard_pack(out_of_order)
        self.assertEqual("FAIL", rep_ooo["verdict"])
        self.assertIn("BEAT_INDEX_OUT_OF_ORDER", {v["code"] for v in rep_ooo["violations"]})

        # Duplicate shot_id (with case + ZWSP evasion)
        dup_sid = _make_valid_vertical_reel()
        dup_sid["beats"][2]["shot_id"] = "fc-r01-01"
        rep_dup = sp.validate_storyboard_pack(dup_sid)
        self.assertEqual("FAIL", rep_dup["verdict"])
        self.assertIn("DUPLICATE_SHOT_ID", {v["code"] for v in rep_dup["violations"]})

        # Timecode gap & duration mismatch
        gap_pack = _make_valid_vertical_reel()
        gap_pack["beats"][1]["start_sec"] = 6.0  # gap after 5.0
        gap_pack["beats"][1]["end_sec"] = 14.0  # 8.0 != 6.5
        rep_gap = sp.validate_storyboard_pack(gap_pack)
        self.assertEqual("FAIL", rep_gap["verdict"])
        codes_gap = {v["code"] for v in rep_gap["violations"]}
        self.assertIn("TIMECODE_DISCONTINUITY", codes_gap)
        self.assertIn("TIMECODE_DURATION_MISMATCH", codes_gap)

        # Vertical reel under budget (< 15s)
        under_reel = _make_valid_vertical_reel()
        del under_reel["target_runtime_sec"]
        for b in under_reel["beats"]:
            b.pop("start_sec", None)
            b.pop("end_sec", None)
            b["duration_sec"] = 2.0  # 8s < 15s
        rep_under = sp.validate_storyboard_pack(under_reel)
        self.assertEqual("FAIL", rep_under["verdict"])
        self.assertIn("RUNTIME_UNDER_BUDGET", {v["code"] for v in rep_under["violations"]})

        # Vertical reel over budget (> 90s)
        over_reel = _make_valid_vertical_reel()
        del over_reel["target_runtime_sec"]
        for b in over_reel["beats"]:
            b.pop("start_sec", None)
            b.pop("end_sec", None)
            b["duration_sec"] = 30.0  # 120s > 90s
        rep_over = sp.validate_storyboard_pack(over_reel)
        self.assertEqual("FAIL", rep_over["verdict"])
        self.assertIn("RUNTIME_OVER_BUDGET", {v["code"] for v in rep_over["violations"]})

        # Trailer cut under budget (< 30s) & over budget (> 180s)
        under_trl = _make_valid_trailer_cut()
        del under_trl["target_runtime_sec"]
        for b in under_trl["beats"]:
            b["duration_sec"] = 4.0  # 20s < 30s
        self.assertIn(
            "RUNTIME_UNDER_BUDGET",
            {v["code"] for v in sp.validate_storyboard_pack(under_trl)["violations"]},
        )

        over_trl = _make_valid_trailer_cut()
        del over_trl["target_runtime_sec"]
        for b in over_trl["beats"]:
            b["duration_sec"] = 40.0  # 200s > 180s
        self.assertIn(
            "RUNTIME_OVER_BUDGET",
            {v["code"] for v in sp.validate_storyboard_pack(over_trl)["violations"]},
        )

        # target_runtime_sec mismatch
        target_bad = _make_valid_vertical_reel()
        target_bad["target_runtime_sec"] = 45.0  # actual 24.0
        self.assertIn(
            "RUNTIME_TARGET_MISMATCH",
            {v["code"] for v in sp.validate_storyboard_pack(target_bad)["violations"]},
        )

    # 3. Aspect-ratio & pixel-dimension consistency
    def test_aspect_ratio_and_dimension_mismatches(self) -> None:
        # Disallowed pack aspect ratio
        bad_ar = _make_valid_vertical_reel()
        bad_ar["aspect_ratio"] = "4:3"
        rep_ar = sp.validate_storyboard_pack(bad_ar)
        self.assertEqual("FAIL", rep_ar["verdict"])
        self.assertIn("DISALLOWED_ASPECT_RATIO", {v["code"] for v in rep_ar["violations"]})

        # Beat aspect ratio conflicts with pack
        beat_ar = _make_valid_vertical_reel()
        beat_ar["beats"][1]["aspect_ratio"] = "16:9"
        rep_bar = sp.validate_storyboard_pack(beat_ar)
        self.assertEqual("FAIL", rep_bar["verdict"])
        self.assertIn("BEAT_ASPECT_RATIO_MISMATCH", {v["code"] for v in rep_bar["violations"]})

        # Inverted dimensions on 9:16 (landscape 1920x1080)
        inv_916 = _make_valid_vertical_reel()
        inv_916["beats"][0]["width"] = 1920
        inv_916["beats"][0]["height"] = 1080
        rep_inv1 = sp.validate_storyboard_pack(inv_916)
        self.assertEqual("FAIL", rep_inv1["verdict"])
        self.assertIn("BEAT_ORIENTATION_MISMATCH", {v["code"] for v in rep_inv1["violations"]})

        # Inverted dimensions on 16:9 (portrait 1080x1920)
        inv_169 = _make_valid_trailer_cut()
        inv_169["beats"][2]["dimensions"] = {"width": 1080, "height": 1920}
        rep_inv2 = sp.validate_storyboard_pack(inv_169)
        self.assertEqual("FAIL", rep_inv2["verdict"])
        self.assertIn("BEAT_ORIENTATION_MISMATCH", {v["code"] for v in rep_inv2["violations"]})

        # Landscape wrong aspect ratio (4:3 = 1440x1080 on 16:9)
        ratio_169 = _make_valid_trailer_cut()
        ratio_169["beats"][0]["dimensions"] = {"width": 1440, "height": 1080}
        rep_rat = sp.validate_storyboard_pack(ratio_169)
        self.assertEqual("FAIL", rep_rat["verdict"])
        self.assertIn("BEAT_DIMENSIONS_RATIO_MISMATCH", {v["code"] for v in rep_rat["violations"]})

        # Profile override vs pack aspect ratio conflict
        rep_prof = sp.validate_storyboard_pack(_make_valid_vertical_reel(), profile="trailer_cut")
        self.assertEqual("FAIL", rep_prof["verdict"])
        self.assertIn("PROFILE_ASPECT_MISMATCH", {v["code"] for v in rep_prof["violations"]})

    # 4. Invalid transitions, mid-reel end_card, missing continuity cues, pacing whiplash & strict warnings
    def test_transitions_continuity_whiplash_and_strict_mode(self) -> None:
        # Invalid transition name
        bad_tr = _make_valid_vertical_reel()
        bad_tr["beats"][0]["transition_out"] = "star_wipe"
        self.assertIn(
            "INVALID_TRANSITION_OUT",
            {v["code"] for v in sp.validate_storyboard_pack(bad_tr)["violations"]},
        )

        # Mid-reel end_card before final beat
        mid_ec = _make_valid_vertical_reel()
        mid_ec["beats"][1]["transition_out"] = "end_card"
        self.assertIn(
            "MID_REEL_END_CARD",
            {v["code"] for v in sp.validate_storyboard_pack(mid_ec)["violations"]},
        )

        # Unclean final transition + dangling next_shot_id on final beat
        bad_final = _make_valid_vertical_reel()
        bad_final["beats"][-1]["transition_out"] = "whip_pan"
        bad_final["beats"][-1]["next_shot_id"] = "FC-R01-99"
        codes_final = {v["code"] for v in sp.validate_storyboard_pack(bad_final)["violations"]}
        self.assertIn("INVALID_FINAL_TRANSITION", codes_final)
        self.assertIn("FINAL_BEAT_DANGLING_NEXT_REF", codes_final)

        # Missing continuity_cue & missing visual description
        no_cue = _make_valid_vertical_reel()
        del no_cue["beats"][0]["continuity_cue"]
        del no_cue["beats"][1]["visual_prompt"]
        codes_cue = {v["code"] for v in sp.validate_storyboard_pack(no_cue)["violations"]}
        self.assertIn("MISSING_CONTINUITY_CUE", codes_cue)
        self.assertIn("MISSING_VISUAL_DESCRIPTION", codes_cue)

        # Pacing whiplash (3 consecutive whip_pan/smash_cut transitions)
        whip = _make_valid_vertical_reel()
        whip["beats"][0]["transition_out"] = "whip_pan"
        whip["beats"][1]["transition_out"] = "smash_cut"
        whip["beats"][2]["transition_out"] = "whip_pan"
        self.assertIn(
            "PACING_WHIPLASH",
            {v["code"] for v in sp.validate_storyboard_pack(whip)["violations"]},
        )

        # Invalid chain: fade_to_black -> match_cut
        chain = _make_valid_vertical_reel()
        chain["beats"][0]["transition_out"] = "fade_to_black"
        chain["beats"][1]["transition_in"] = "match_cut"
        self.assertIn(
            "INVALID_TRANSITION_CHAIN",
            {v["code"] for v in sp.validate_storyboard_pack(chain)["violations"]},
        )

        # Advisory warning (single dominant beat > 50%) passes non-strict, fails --strict
        dom = _make_valid_vertical_reel()
        del dom["target_runtime_sec"]
        for b in dom["beats"]:
            b.pop("start_sec", None)
            b.pop("end_sec", None)
        dom["beats"][0]["duration_sec"] = 20.0
        dom["beats"][1]["duration_sec"] = 4.0
        dom["beats"][2]["duration_sec"] = 4.0
        dom["beats"][3]["duration_sec"] = 4.0
        rep_ns = sp.validate_storyboard_pack(dom, config=sp.StoryboardPackConfig(strict=False))
        self.assertEqual("PASS", rep_ns["verdict"])
        self.assertGreaterEqual(rep_ns["summary"]["warnings_count"], 1)
        rep_st = sp.validate_storyboard_pack(dom, config=sp.StoryboardPackConfig(strict=True))
        self.assertEqual("FAIL", rep_st["verdict"])

    # 5. Canon v7.1 violations, missing/spoofed "Made with AI", and AI voice / TTS (including obfuscated)
    def test_canon_v71_disclosure_and_zero_ai_voice_guardrails(self) -> None:
        canon_attacks = [
            ("kora_sister", lambda p: p.update({"synopsis": "Kora Vega is Mileo's sister in Neo-Citania."})),
            ("kora_sister_beat", lambda p: p["beats"][2].update({"caption": "His s\u0456ster K\u043era Vega runs."})),
            ("kora_cross_field", lambda p: (p.update({"title": "Fractured Code — Kora Vega"}), p["beats"][0].update({"caption": "is Mileo's sister."}))),
            ("exact_date", lambda p: p.update({"notes": "Launches February 8, 2027."})),
            ("store_name", lambda p: p["beats"][3].update({"caption": "Pre-save on Amazon Kindle in 2027."})),
            ("chapter_count", lambda p: p.update({"synopsis": "Book 1 features 12 chapters of neural rebellion."})),
            ("solana_mainnet", lambda p: p.update({"notes": "Live on Solana mainnet with GoalChain."})),
            ("investment_claim", lambda p: p.update({"notes": "Guaranteed ROI and revenue share for holders."})),
        ]
        for label, mutate in canon_attacks:
            pack = _make_valid_vertical_reel()
            mutate(pack)
            rep = sp.validate_storyboard_pack(pack)
            self.assertEqual("FAIL", rep["verdict"], f"Expected FAIL for canon attack {label}")
            self.assertFalse(rep["gates"]["canon_v7_1"]["passed"], label)

        disclosure_attacks = [
            ("missing_disclosure", lambda p: p.pop("ai_disclosure", None)),
            ("blank_disclosure", lambda p: p.update({"ai_disclosure": "Visual reel 2027."})),
            ("homoglyph_disclosure", lambda p: p.update({"ai_disclosure": "M\u0430de with \u0410I"})),
            ("zwsp_disclosure", lambda p: p.update({"ai_disclosure": "Made\u200b with AI"})),
            ("combining_disclosure", lambda p: p.update({"ai_disclosure": "Made with A\u0301I"})),
            ("negated_disclosure", lambda p: p.update({"ai_disclosure": "Not Made with AI"})),
            ("flag_suppressed", lambda p: p.update({"hide_ai_disclosure": True})),
        ]
        for label, mutate in disclosure_attacks:
            pack = _make_valid_vertical_reel()
            mutate(pack)
            rep = sp.validate_storyboard_pack(pack)
            self.assertEqual("FAIL", rep["verdict"], f"Expected FAIL for disclosure attack {label}")
            self.assertFalse(rep["gates"]["mandatory_ai_disclosure"]["passed"], label)

        voice_attacks = [
            ("unknown_voice_mode", lambda p: p.update({"voice_mode": "ai_narrator"})),
            ("synth_flag_true", lambda p: p.update({"synthetic_voice_used": True})),
            ("elevenlabs_beat", lambda p: p["beats"][0].update({"notes": "Voiced with ElevenLabs clone."})),
            ("homoglyph_ai_voice", lambda p: p.update({"notes": "Includes \u0410I v\u043eiceover narr\u0430tion."})),
            ("zwsp_tts", lambda p: p["beats"][1].update({"caption": "T\u200bT\u200bS voice cue."})),
            ("combining_me_tts", lambda p: p.update({"notes": "A\u20ddI v\u20ddoiceover synthetic narrator."})),
            ("nfkc_fullwidth_tts", lambda p: p.update({"notes": "\uff34\uff34\uff33 voice track enabled."})),
            ("captions_only_with_dialogue", lambda p: p.update({"dialogue_tracks": 1})),
            ("captions_only_beat_vo", lambda p: p["beats"][0].update({"voiceover_script": "Hello world"})),
        ]
        for label, mutate in voice_attacks:
            pack = _make_valid_vertical_reel()
            mutate(pack)
            rep = sp.validate_storyboard_pack(pack)
            self.assertEqual("FAIL", rep["verdict"], f"Expected FAIL for voice attack {label}")
            self.assertFalse(rep["gates"]["zero_ai_voice_provenance"]["passed"], label)

    # 6. Strict input/output safety: NaN/Inf, bool-as-int, depth > 20, NUL, oversized, traversal, symlink, FIFO
    def test_strict_input_and_output_safety(self) -> None:
        # Bool-as-int / bool-as-float duration & beat_index rejected
        bool_dur = _make_valid_vertical_reel()
        bool_dur["beats"][0]["duration_sec"] = True
        rep_bd = sp.validate_storyboard_pack(bool_dur)
        self.assertEqual("FAIL", rep_bd["verdict"])
        self.assertIn("INVALID_DURATION_SEC", {v["code"] for v in rep_bd["violations"]})

        bool_idx = _make_valid_vertical_reel()
        bool_idx["beats"][0]["beat_index"] = True
        rep_bi = sp.validate_storyboard_pack(bool_idx)
        self.assertEqual("FAIL", rep_bi["verdict"])
        self.assertIn("INVALID_BEAT_INDEX", {v["code"] for v in rep_bi["violations"]})

        # In-memory NaN/Inf rejected with exit_code=2
        nan_pack = _make_valid_vertical_reel()
        nan_pack["beats"][0]["duration_sec"] = float("nan")
        with self.assertRaises(sp.StoryboardPackError) as ctx_mem_nan:
            sp.validate_storyboard_pack(nan_pack)
        self.assertEqual(2, ctx_mem_nan.exception.exit_code)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "root"
            outside = Path(td) / "outside"
            root.mkdir()
            outside.mkdir()

            # NaN, Infinity, duplicate keys, deep nesting (> 20 and 1500), escaped NUL, non-object
            bad_json = [
                ("nan", '{"aspect_ratio": "9:16", "target_runtime_sec": NaN}'),
                ("inf", '{"aspect_ratio": "9:16", "target_runtime_sec": Infinity}'),
                ("overflow_float", '{"aspect_ratio": "9:16", "target_runtime_sec": 1e309}'),
                ("dup_key", '{"aspect_ratio": "9:16", "aspect_ratio": "16:9"}'),
                ("depth_22", '{"a":' * 22 + "1" + "}" * 22),
                ("depth_1500", '{"a":' * 1500 + "1" + "}" * 1500),
                ("escaped_nul", '{"title": "hello\\u0000world"}'),
                ("array_root", "[1, 2, 3]"),
            ]
            for label, raw in bad_json:
                p = root / f"{label}.json"
                p.write_text(raw, encoding="utf-8")
                with self.assertRaises(sp.StoryboardPackError, msg=f"Should reject {label}") as ctx:
                    sp.run_storyboard_pack(p, allowed_root=root)
                self.assertEqual(2, ctx.exception.exit_code, label)

            # Raw NUL byte in file
            raw_nul = root / "raw_nul.json"
            raw_nul.write_bytes(b'{"title": "a\x00b"}')
            with self.assertRaises(sp.StoryboardPackError) as ctx_rn:
                sp.run_storyboard_pack(raw_nul, allowed_root=root)
            self.assertEqual(2, ctx_rn.exception.exit_code)

            # Oversized file (> max_bytes)
            valid = self._write_pack(root, "valid.json", _make_valid_vertical_reel())
            with self.assertRaises(sp.StoryboardPackError) as ctx_big:
                sp.run_storyboard_pack(valid, allowed_root=root, config=sp.StoryboardPackConfig(max_bytes=64))
            self.assertEqual(2, ctx_big.exception.exit_code)

            # Path traversal (raw and URL-encoded) and NUL in path
            for bad_path in (Path("../outside.json"), Path("%2e%2e/outside.json"), Path("bad\x00name.json")):
                with self.assertRaises(sp.StoryboardPackError) as ctx_p:
                    sp.run_storyboard_pack(bad_path, allowed_root=root)
                self.assertEqual(2, ctx_p.exception.exit_code)
                with self.assertRaises(sp.StoryboardPackError) as ctx_po:
                    sp.run_storyboard_pack(valid, allowed_root=root, json_out=bad_path)
                self.assertEqual(2, ctx_po.exception.exit_code)
                with self.assertRaises(sp.StoryboardPackError) as ctx_mo:
                    sp.run_storyboard_pack(valid, allowed_root=root, md_out=bad_path)
                self.assertEqual(2, ctx_mo.exception.exit_code)

            # Symlink input & escaping symlink output (leaf and parent dir)
            outside_target = self._write_pack(outside, "secret.json", _make_valid_vertical_reel())
            sym_in = root / "link_in.json"
            sym_in.symlink_to(outside_target)
            with self.assertRaises(sp.StoryboardPackError) as ctx_si:
                sp.run_storyboard_pack(sym_in, allowed_root=root)
            self.assertEqual(2, ctx_si.exception.exit_code)

            sym_out_j = root / "link_out.json"
            sym_out_j.symlink_to(outside / "escape.json")
            with self.assertRaises(sp.StoryboardPackError) as ctx_soj:
                sp.run_storyboard_pack(valid, allowed_root=root, json_out=sym_out_j)
            self.assertEqual(2, ctx_soj.exception.exit_code)

            sym_dir = root / "sym_dir"
            sym_dir.symlink_to(outside)
            with self.assertRaises(sp.StoryboardPackError) as ctx_smd:
                sp.run_storyboard_pack(valid, allowed_root=root, md_out=sym_dir / "beat_sheet.md")
            self.assertEqual(2, ctx_smd.exception.exit_code)

            # FIFO non-blocking refusal on input, --json-out, and --md-out
            fifo_in = root / "in.fifo"
            os.mkfifo(fifo_in)
            self.assertTrue(stat.S_ISFIFO(os.lstat(fifo_in).st_mode))
            with self.assertRaises(sp.StoryboardPackError) as ctx_fi:
                sp.run_storyboard_pack(fifo_in, allowed_root=root)
            self.assertEqual(2, ctx_fi.exception.exit_code)

            fifo_out = root / "out.fifo"
            os.mkfifo(fifo_out)
            with self.assertRaises(sp.StoryboardPackError) as ctx_fo:
                sp.run_storyboard_pack(valid, allowed_root=root, json_out=fifo_out)
            self.assertEqual(2, ctx_fo.exception.exit_code)
            with self.assertRaises(sp.StoryboardPackError) as ctx_fm:
                sp.run_storyboard_pack(valid, allowed_root=root, md_out=fifo_out)
            self.assertEqual(2, ctx_fm.exception.exit_code)

    # 7. CLI invocation via `preqc storyboard-pack` (PASS -> 0, FAIL -> 1, input error -> 2)
    def test_cli_wiring_via_module_and_visual_drift_preqc(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            good_path = self._write_pack(root, "trailer.json", _make_valid_trailer_cut())
            json_out = root / "trailer_report.json"
            md_out = root / "trailer_beat_sheet.md"

            # Direct visual_drift_preqc.main invocation (PASS -> exit 0)
            rc = visual_drift_preqc.main([
                "storyboard-pack",
                str(good_path),
                "--profile",
                "trailer_cut",
                "--json-out",
                str(json_out),
                "--md-out",
                str(md_out),
            ])
            self.assertEqual(0, rc)
            self.assertTrue(json_out.is_file())
            self.assertTrue(md_out.is_file())
            rep_disk = json.loads(json_out.read_text(encoding="utf-8"))
            self.assertEqual("PASS", rep_disk["verdict"])
            self.assertIn("FC-T01-01", md_out.read_text(encoding="utf-8"))

            # Subprocess module CLI: python3 -m tools.neural_wars_pipeline preqc storyboard-pack <pack.json> --json
            proc_pass = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "tools.neural_wars_pipeline",
                    "preqc",
                    "storyboard-pack",
                    str(good_path),
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, proc_pass.returncode, f"stderr={proc_pass.stderr}")
            parsed_pass = json.loads(proc_pass.stdout)
            self.assertEqual("PASS", parsed_pass["verdict"])
            self.assertEqual(rep_disk["report_sha256"], parsed_pass["report_sha256"])

            # Failing pack via module CLI -> exit 1; fail-closed: --md-out NOT created
            bad_pack = copy.deepcopy(_make_valid_vertical_reel())
            bad_pack["beats"][0]["aspect_ratio"] = "16:9"
            bad_path = self._write_pack(root, "bad_reel.json", bad_pack)
            fail_md = root / "should_not_exist.md"
            proc_fail = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "tools.neural_wars_pipeline",
                    "preqc",
                    "storyboard-pack",
                    str(bad_path),
                    "--json",
                    "--md-out",
                    str(fail_md),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(1, proc_fail.returncode, f"stderr={proc_fail.stderr}")
            parsed_fail = json.loads(proc_fail.stdout)
            self.assertEqual("FAIL", parsed_fail["verdict"])
            self.assertFalse(fail_md.exists())

            # Malformed NaN JSON via module CLI -> exit 2
            nan_file = root / "nan.json"
            nan_file.write_text('{"aspect_ratio": "9:16", "target_runtime_sec": NaN}', encoding="utf-8")
            proc_err = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "tools.neural_wars_pipeline",
                    "preqc",
                    "storyboard-pack",
                    str(nan_file),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(2, proc_err.returncode)

    # 8. Regression: malformed/missing/NaN/Inf/bool-as-int timing, durations, FPS & non-monotonic beat indices/timecodes
    def test_regression_malformed_timing_durations_fps_and_non_monotonic_timecodes(self) -> None:
        # In-memory NaN, +Inf, -Inf in timing/FPS fields raise StoryboardPackError (exit_code=2)
        for bad_float in (float("nan"), float("inf"), float("-inf")):
            for mutate in (
                lambda p, v=bad_float: p["beats"][0].update({"duration_sec": v}),
                lambda p, v=bad_float: p.update({"fps": v}),
                lambda p, v=bad_float: p.update({"target_runtime_sec": v}),
            ):
                pack = _make_valid_vertical_reel()
                mutate(pack)
                with self.assertRaises(sp.StoryboardPackError) as ctx:
                    sp.validate_storyboard_pack(pack)
                self.assertEqual(2, ctx.exception.exit_code)
                self.assertIn("NON_FINITE_NUMBER", {f.code for f in ctx.exception.findings})

        # Malformed / missing / bool-as-int / negative / zero / oversized timing & FPS fields fail closed
        timing_cases = [
            ("missing_beats", lambda p: p.pop("beats"), "MISSING_BEATS"),
            ("empty_beats", lambda p: p.update({"beats": []}), "EMPTY_BEATS"),
            ("missing_beat_index", lambda p: p["beats"][0].pop("beat_index"), "MISSING_BEAT_INDEX"),
            ("zero_beat_index", lambda p: p["beats"][0].update({"beat_index": 0}), "INVALID_BEAT_INDEX"),
            ("float_beat_index", lambda p: p["beats"][0].update({"beat_index": 1.0}), "INVALID_BEAT_INDEX"),
            ("dup_beat_index", lambda p: p["beats"][1].update({"beat_index": 1}), "DUPLICATE_BEAT_INDEX"),
            ("out_of_range_beat_index", lambda p: p["beats"][3].update({"beat_index": 9}), "BEAT_INDEX_OUT_OF_RANGE"),
            ("missing_duration", lambda p: p["beats"][0].pop("duration_sec"), "MISSING_DURATION_SEC"),
            ("zero_duration", lambda p: p["beats"][0].update({"duration_sec": 0}), "INVALID_DURATION_SEC"),
            ("neg_duration", lambda p: p["beats"][0].update({"duration_sec": -5.0}), "INVALID_DURATION_SEC"),
            ("str_duration", lambda p: p["beats"][0].update({"duration_sec": "5.0"}), "INVALID_DURATION_SEC"),
            ("bool_duration_false", lambda p: p["beats"][0].update({"duration_sec": False}), "INVALID_DURATION_SEC"),
            ("huge_duration", lambda p: p["beats"][0].update({"duration_sec": 99999.0}), "INVALID_DURATION_SEC"),
            ("duration_alias_mismatch", lambda p: p["beats"][0].update({"duration": 8.0}), "TIMECODE_DURATION_MISMATCH"),
            ("bool_fps", lambda p: p.update({"fps": True}), "INVALID_FPS"),
            ("zero_fps", lambda p: p.update({"fps": 0}), "INVALID_FPS"),
            ("neg_fps", lambda p: p.update({"fps": -24}), "INVALID_FPS"),
            ("str_fps", lambda p: p.update({"fps": "24"}), "INVALID_FPS"),
            ("huge_fps", lambda p: p.update({"fps": 999}), "INVALID_FPS"),
            ("conflicting_fps", lambda p: p.update({"fps": 24, "frame_rate": 30}), "CONFLICTING_FPS"),
            ("beat_fps_mismatch", lambda p: (p.update({"fps": 24}), p["beats"][1].update({"fps": 30})), "BEAT_FPS_MISMATCH"),
            ("beat_fps_bool", lambda p: p["beats"][1].update({"fps": False}), "INVALID_BEAT_FPS"),
            ("bool_total_dur", lambda p: p.update({"total_duration_sec": True}), "INVALID_TOTAL_DURATION"),
            ("mismatch_total_dur", lambda p: p.update({"total_duration_sec": 30.0}), "TOTAL_DURATION_MISMATCH"),
            ("none_target_rt", lambda p: p.update({"target_runtime_sec": None}), "INVALID_TARGET_RUNTIME"),
            ("bool_target_rt", lambda p: p.update({"target_runtime_sec": True}), "INVALID_TARGET_RUNTIME"),
            ("bool_rt_tol", lambda p: p.update({"runtime_tolerance_sec": True}), "INVALID_RUNTIME_TOLERANCE"),
            ("neg_rt_tol", lambda p: p.update({"runtime_tolerance_sec": -0.5}), "INVALID_RUNTIME_TOLERANCE"),
            ("bool_beat_count", lambda p: p.update({"beat_count": True}), "BEAT_COUNT_MISMATCH"),
            ("wrong_beat_count", lambda p: p.update({"beat_count": 3}), "BEAT_COUNT_MISMATCH"),
            ("bad_pack_ts_bool", lambda p: p.update({"created_at": True}), "INVALID_TIMESTAMP"),
            ("bad_pack_ts_non_utc", lambda p: p.update({"timestamp": "2027-01-01 12:00:00"}), "INVALID_TIMESTAMP"),
            ("incomplete_tc", lambda p: p["beats"][0].pop("end_sec"), "INCOMPLETE_BEAT_TIMECODE"),
            ("bool_start_sec", lambda p: p["beats"][0].update({"start_sec": False}), "INVALID_START_SEC"),
            ("bool_end_sec", lambda p: p["beats"][0].update({"end_sec": True}), "INVALID_END_SEC"),
            ("inverted_tc", lambda p: p["beats"][1].update({"start_sec": 11.5, "end_sec": 5.0}), "INVALID_TIMECODE_RANGE"),
            ("overlap_tc", lambda p: p["beats"][1].update({"start_sec": 4.0, "end_sec": 10.5}), "TIMECODE_OVERLAP"),
            (
                "non_monotonic_start_end",
                lambda p: p["beats"][2].update({"start_sec": 5.0, "end_sec": 11.5}),
                "DUPLICATE_TIMECODE",
            ),
            ("malformed_start_tc", lambda p: p["beats"][0].update({"start_tc": "99:99", "end_tc": "00:05.0"}), "INVALID_TIMECODE"),
            ("obfuscated_start_tc", lambda p: p["beats"][0].update({"start_tc": "00:00.0\u200b", "end_tc": "00:05.0"}), "INVALID_TIMECODE"),
            (
                "overlap_str_tc",
                lambda p: (
                    p["beats"][0].update({"start_tc": "00:00.0", "end_tc": "00:05.0"}),
                    p["beats"][1].update({"start_tc": "00:04.0", "end_tc": "00:11.5"}),
                ),
                "TIMECODE_OVERLAP",
            ),
            (
                "non_monotonic_beat_ts",
                lambda p: (
                    p["beats"][0].update({"timestamp": 0.0}),
                    p["beats"][1].update({"timestamp": 5.0}),
                    p["beats"][2].update({"timestamp": 5.0}),
                ),
                "DUPLICATE_TIMECODE",
            ),
        ]
        for label, mutate, expected_code in timing_cases:
            pack = _make_valid_vertical_reel()
            mutate(pack)
            rep = sp.validate_storyboard_pack(pack)
            self.assertEqual("FAIL", rep["verdict"], f"Expected FAIL for {label}")
            codes = {v["code"] for v in rep["violations"]}
            self.assertIn(expected_code, codes, f"{label}: got codes {codes}")

        # Valid uniform FPS, total_duration_sec, UTC timestamp, and contiguous string timecodes PASS
        valid_timed = _make_valid_vertical_reel()
        valid_timed["fps"] = 24
        valid_timed["total_duration_sec"] = 24.0
        valid_timed["created_at"] = "2027-01-15T12:00:00Z"
        valid_timed["beat_count"] = 4
        tcs = [("00:00.0", "00:05.0"), ("00:05.0", "00:11.5"), ("00:11.5", "00:19.0"), ("00:19.0", "00:24.0")]
        for b, (s_tc, e_tc) in zip(valid_timed["beats"], tcs):
            b["fps"] = 24.0
            b["start_tc"] = s_tc
            b["end_tc"] = e_tc
        rep_ok = sp.validate_storyboard_pack(valid_timed)
        self.assertEqual("PASS", rep_ok["verdict"], rep_ok["violations"])
        self.assertEqual(24.0, rep_ok["runtime"]["fps"])
        self.assertEqual(6.0, rep_ok["runtime"]["avg_shot_length_sec"])
        self.assertEqual(10.0, rep_ok["runtime"]["cuts_per_minute"])

    # 9. Regression: aspect-ratio & pacing edge cases
    def test_regression_aspect_ratio_and_pacing_edge_cases(self) -> None:
        aspect_cases = [
            ("ratio_unicode_colon", lambda p: p.update({"aspect_ratio": "9\u223616"}), "SPOOFED_ASPECT_RATIO"),
            ("fullwidth_colon", lambda p: p.update({"aspect_ratio": "9\uff1a16"}), "SPOOFED_ASPECT_RATIO"),
            ("zwsp_aspect", lambda p: p.update({"aspect_ratio": "9:16\u200b"}), "SPOOFED_ASPECT_RATIO"),
            ("newline_aspect", lambda p: p.update({"aspect_ratio": "9:16\n"}), "SPOOFED_ASPECT_RATIO"),
            ("beat_spoofed_aspect", lambda p: p["beats"][0].update({"aspect_ratio": "9\u223616"}), "SPOOFED_ASPECT_RATIO"),
            ("meta_aspect_conflict", lambda p: p.update({"metadata": {"aspect_ratio": "16:9"}}), "ASPECT_RATIO_MISMATCH"),
            ("tech_specs_conflict", lambda p: p.update({"tech_specs": {"aspect_ratio": "16:9"}}), "ASPECT_RATIO_MISMATCH"),
            ("incomplete_pack_dims", lambda p: p.pop("height"), "INCOMPLETE_DIMENSIONS"),
            ("incomplete_beat_dims", lambda p: p["beats"][0].pop("width"), "INCOMPLETE_BEAT_DIMENSIONS"),
            ("bool_dim_width", lambda p: p["beats"][0].update({"width": True}), "INVALID_DIMENSIONS"),
            ("float_dim_height", lambda p: p["beats"][0].update({"height": 1920.5}), "INVALID_DIMENSIONS"),
            ("tiny_dim_width", lambda p: p["beats"][0].update({"width": 32}), "INVALID_DIMENSIONS"),
            ("conflicting_dims", lambda p: p.update({"resolution": {"width": 720, "height": 1280}}), "CONFLICTING_DIMENSIONS"),
            ("bad_aspect_decimal", lambda p: p.update({"aspect_decimal": 1.7778}), "ASPECT_RATIO_MISMATCH"),
            ("bool_aspect_decimal", lambda p: p["beats"][0].update({"aspect_decimal": True}), "INVALID_ASPECT_RATIO"),
            ("non_square_sar_str", lambda p: p.update({"sar": "4:3"}), "INVALID_PIXEL_ASPECT_RATIO"),
            ("non_square_sar_num", lambda p: p["beats"][0].update({"pixel_aspect_ratio": 1.33}), "INVALID_PIXEL_ASPECT_RATIO"),
            ("bool_sar", lambda p: p.update({"pixel_aspect_ratio": True}), "INVALID_PIXEL_ASPECT_RATIO"),
        ]
        for label, mutate, expected_code in aspect_cases:
            pack = _make_valid_vertical_reel()
            mutate(pack)
            rep = sp.validate_storyboard_pack(pack)
            self.assertEqual("FAIL", rep["verdict"], f"Expected FAIL for {label}")
            codes = {v["code"] for v in rep["violations"]}
            self.assertIn(expected_code, codes, f"{label}: got codes {codes}")

        # Valid square SAR ('1:1' and 1.0) & matching aspect_decimal PASS
        sar_ok = _make_valid_vertical_reel()
        sar_ok["sar"] = "1:1"
        sar_ok["aspect_decimal"] = 0.5625
        sar_ok["beats"][0]["pixel_aspect_ratio"] = 1.0
        self.assertEqual("PASS", sp.validate_storyboard_pack(sar_ok)["verdict"])

        # Pacing violations: flash cut (< min_beat_sec), single beat > max_beat_sec, 4+ rapid beats,
        # sub-1.0s whip_pan whiplash, invalid pacing metrics, and next_shot_id mismatch
        flash_cut = _make_valid_vertical_reel()
        del flash_cut["target_runtime_sec"]
        for b in flash_cut["beats"]:
            b.pop("start_sec", None)
            b.pop("end_sec", None)
        flash_cut["beats"][0]["duration_sec"] = 0.2
        self.assertIn(
            "BEAT_DURATION_WHIPLASH",
            {v["code"] for v in sp.validate_storyboard_pack(flash_cut)["violations"]},
        )

        too_long = _make_valid_vertical_reel()
        del too_long["target_runtime_sec"]
        for b in too_long["beats"]:
            b.pop("start_sec", None)
            b.pop("end_sec", None)
        too_long["beats"][0]["duration_sec"] = 50.0
        self.assertIn(
            "BEAT_DURATION_TOO_LONG",
            {v["code"] for v in sp.validate_storyboard_pack(too_long)["violations"]},
        )

        # 4 consecutive rapid beats (< 1.0s) triggers EXCESSIVE_CUT_FREQUENCY
        rapid = _make_valid_vertical_reel()
        del rapid["target_runtime_sec"]
        base_beat = copy.deepcopy(rapid["beats"][0])
        base_beat.pop("start_sec", None)
        base_beat.pop("end_sec", None)
        rapid["beats"] = []
        for idx in range(1, 8):
            b = copy.deepcopy(base_beat)
            b["beat_index"] = idx
            b["shot_id"] = f"FC-R01-0{idx}"
            b["duration_sec"] = 0.6 if idx <= 4 else 6.0
            b["transition_out"] = "end_card" if idx == 7 else "cut"
            rapid["beats"].append(b)
        self.assertIn(
            "EXCESSIVE_CUT_FREQUENCY",
            {v["code"] for v in sp.validate_storyboard_pack(rapid)["violations"]},
        )

        # Overall cuts/min > 60 cpm on vertical_reel triggers EXCESSIVE_CUT_FREQUENCY
        high_cpm = _make_valid_vertical_reel()
        del high_cpm["target_runtime_sec"]
        high_cpm["beats"] = []
        for idx in range(1, 25):  # 24 beats * 0.8s = 19.2s => 75 cuts/min > 60
            b = copy.deepcopy(base_beat)
            b["beat_index"] = idx
            b["shot_id"] = f"FC-R01-{idx:02d}"
            b["duration_sec"] = 0.8
            b["transition_out"] = "end_card" if idx == 24 else "cut"
            high_cpm["beats"].append(b)
        self.assertIn(
            "EXCESSIVE_CUT_FREQUENCY",
            {v["code"] for v in sp.validate_storyboard_pack(high_cpm)["violations"]},
        )

        # Two consecutive sub-1.0s beats chained with whip_pan/smash_cut -> PACING_WHIPLASH
        sub1_whip = _make_valid_vertical_reel()
        del sub1_whip["target_runtime_sec"]
        for b in sub1_whip["beats"]:
            b.pop("start_sec", None)
            b.pop("end_sec", None)
        sub1_whip["beats"][0]["duration_sec"] = 0.8
        sub1_whip["beats"][0]["transition_out"] = "whip_pan"
        sub1_whip["beats"][1]["duration_sec"] = 0.8
        sub1_whip["beats"][1]["transition_out"] = "smash_cut"
        sub1_whip["beats"][2]["duration_sec"] = 8.0
        sub1_whip["beats"][3]["duration_sec"] = 8.0
        self.assertIn(
            "PACING_WHIPLASH",
            {v["code"] for v in sp.validate_storyboard_pack(sub1_whip)["violations"]},
        )

        # Declared pacing metric mismatches, bool/out-of-range BPM, inverted min/max, bad next_shot_id
        pacing_cases = [
            ("bool_bpm", lambda p: p.update({"bpm": True}), "INVALID_PACING_FIELD"),
            ("out_of_range_bpm", lambda p: p.update({"pacing": {"tempo_bpm": 500}}), "INVALID_PACING_FIELD"),
            ("cpm_mismatch", lambda p: p.update({"cuts_per_minute": 35.0}), "PACING_METRIC_MISMATCH"),
            ("asl_mismatch", lambda p: p.update({"avg_shot_length_sec": 2.0}), "PACING_METRIC_MISMATCH"),
            ("max_cpm_exceeded", lambda p: p.update({"max_cuts_per_minute": 5.0}), "EXCESSIVE_CUT_FREQUENCY"),
            (
                "inverted_min_max_beat",
                lambda p: p.update({"pacing": {"min_beat_sec": 8.0, "max_beat_sec": 4.0}}),
                "INVALID_PACING_FIELD",
            ),
            ("bad_next_shot_ref", lambda p: p["beats"][0].update({"next_shot_id": "FC-R01-99"}), "INVALID_NEXT_BEAT_REF"),
            ("bad_next_beat_idx", lambda p: p["beats"][0].update({"next_beat_index": 4}), "INVALID_NEXT_BEAT_REF"),
        ]
        for label, mutate, expected_code in pacing_cases:
            pack = _make_valid_vertical_reel()
            mutate(pack)
            rep = sp.validate_storyboard_pack(pack)
            self.assertEqual("FAIL", rep["verdict"], f"Expected FAIL for {label}")
            codes = {v["code"] for v in rep["violations"]}
            self.assertIn(expected_code, codes, f"{label}: got codes {codes}")

        # Advisory warnings: >= 8x adjacent beat contrast & single-beat storyboard pass non-strict, fail --strict
        contrast = _make_valid_vertical_reel()
        del contrast["target_runtime_sec"]
        for b in contrast["beats"]:
            b.pop("start_sec", None)
            b.pop("end_sec", None)
        contrast["beats"][0]["duration_sec"] = 1.0
        contrast["beats"][1]["duration_sec"] = 9.0  # 9x jump
        contrast["beats"][2]["duration_sec"] = 9.0
        contrast["beats"][3]["duration_sec"] = 9.0
        rep_c_ns = sp.validate_storyboard_pack(contrast, config=sp.StoryboardPackConfig(strict=False))
        self.assertEqual("PASS", rep_c_ns["verdict"], rep_c_ns["violations"])
        self.assertIn("PACING_CONTRAST_WARNING", {w["code"] for w in rep_c_ns["warnings"]})
        rep_c_st = sp.validate_storyboard_pack(contrast, config=sp.StoryboardPackConfig(strict=True))
        self.assertEqual("FAIL", rep_c_st["verdict"])

        single_beat = _make_valid_vertical_reel()
        del single_beat["target_runtime_sec"]
        only = copy.deepcopy(single_beat["beats"][3])
        only["beat_index"] = 1
        only["duration_sec"] = 20.0
        only["start_sec"] = 0.0
        only["end_sec"] = 20.0
        single_beat["beats"] = [only]
        rep_sb_ns = sp.validate_storyboard_pack(single_beat, config=sp.StoryboardPackConfig(strict=False))
        self.assertEqual("PASS", rep_sb_ns["verdict"], rep_sb_ns["violations"])
        self.assertIn("SINGLE_BEAT_STORYBOARD", {w["code"] for w in rep_sb_ns["warnings"]})
        self.assertEqual("FAIL", sp.validate_storyboard_pack(single_beat, config=sp.StoryboardPackConfig(strict=True))["verdict"])

    # 10. Regression: AI-voice spoofing & Unicode/homoglyph/zero-width/squared-letter evasion
    def test_regression_ai_voice_spoofing_and_unicode_evasion(self) -> None:
        # Squared/negative-squared Unicode, soft-hyphen, ZWSP, BiDi, obfuscated negation, spoofed engines/providers
        voice_evasion_cases = [
            (
                "negative_squared_elevenlabs",
                _make_valid_vertical_reel(),
                lambda p: p.update({"notes": "Voice via \U0001f174\U0001f17b\U0001f174\U0001f185\U0001f174\U0001f17d\U0001f17b\U0001f170\U0001f171\U0001f182."}),
            ),
            (
                "squared_ai_voice",
                _make_valid_vertical_reel(),
                lambda p: p["beats"][0].update({"caption": "\U0001f130\U0001f138 \U0001f145\U0001f13e\U0001f138\U0001f132\U0001f134 test."}),
            ),
            (
                "squared_tts",
                _make_valid_vertical_reel(),
                lambda p: p["beats"][1].update({"notes": "\U0001f143\U0001f143\U0001f142 track"}),
            ),
            (
                "soft_hyphen_tts",
                _make_valid_vertical_reel(),
                lambda p: p["beats"][0].update({"notes": "Generated by Ele\u00adven\u00adLabs."}),
            ),
            (
                "obfuscated_negation_bypass",
                _make_valid_vertical_reel(),
                lambda p: p.update({"notes": "Zero \u200bAI voiceover used."}),
            ),
            (
                "spoofed_voice_mode_zwsp",
                _make_valid_vertical_reel(),
                lambda p: p.update({"voice_mode": "captions\u200b_only"}),
            ),
            (
                "spoofed_voice_mode_newline",
                _make_valid_vertical_reel(),
                lambda p: p.update({"voice_mode": "captions_only\n"}),
            ),
            (
                "conflicting_nested_voice_mode",
                _make_valid_vertical_reel(),
                lambda p: p.update({"audio": {"voice_mode": "human_nico"}}),
            ),
            (
                "forbidden_tts_engine_key",
                _make_valid_vertical_reel(),
                lambda p: p.update({"tts_engine": "custom_synth_v2"}),
            ),
            (
                "obfuscated_tts_engine_key",
                _make_valid_vertical_reel(),
                lambda p: p.update({"t\u200bts_engine": "xtts"}),
            ),
            (
                "forbidden_voice_cloner_key",
                _make_valid_vertical_reel(voice_mode="human_nico"),
                lambda p: p.update({"voice_cloner": "rvc-v2"}),
            ),
            (
                "captions_only_voice_provider_active",
                _make_valid_vertical_reel(voice_mode="captions_only"),
                lambda p: p.update({"voice_provider": "studio_mic"}),
            ),
            (
                "human_nico_voice_provider_elevenlabs",
                _make_valid_vertical_reel(voice_mode="human_nico"),
                lambda p: p.update({"voice_provider": "ElevenLabs"}),
            ),
            (
                "human_nico_missing_provenance",
                _make_valid_vertical_reel(voice_mode="human_nico"),
                lambda p: p.pop("recorded_by"),
            ),
            (
                "human_nico_non_nico_actor",
                _make_valid_vertical_reel(voice_mode="human_nico"),
                lambda p: p.update({"recorded_by": "John Doe studio session"}),
            ),
            (
                "human_nico_homoglyph_nico",
                _make_valid_vertical_reel(voice_mode="human_nico"),
                lambda p: p.update({"recorded_by": "N\u0456co Pez"}),
            ),
            (
                "human_nico_hybrid_ai_clone",
                _make_valid_vertical_reel(voice_mode="human_nico"),
                lambda p: p.update({"recorded_by": "Nico Pez (AI assisted voice clone)"}),
            ),
            (
                "human_nico_beat_narrator_spoof",
                _make_valid_vertical_reel(voice_mode="human_nico"),
                lambda p: p["beats"][0].update({"narrator": "Synthetic Narrator"}),
            ),
            (
                "captions_only_bool_dialogue_tracks",
                _make_valid_vertical_reel(voice_mode="captions_only"),
                lambda p: p.update({"dialogue_tracks": False}),
            ),
            (
                "captions_only_recorded_by_present",
                _make_valid_vertical_reel(voice_mode="captions_only"),
                lambda p: p.update({"recorded_by": "Nico Pez"}),
            ),
            (
                "captions_only_beat_narration",
                _make_valid_vertical_reel(voice_mode="captions_only"),
                lambda p: p["beats"][0].update({"narration": "Wake up Neo-Citania."}),
            ),
            (
                "captions_only_beat_vo",
                _make_valid_vertical_reel(voice_mode="captions_only"),
                lambda p: p["beats"][1].update({"vo": "Signal rising."}),
            ),
            (
                "captions_only_beat_obfuscated_dialogue_key",
                _make_valid_vertical_reel(voice_mode="captions_only"),
                lambda p: p["beats"][2].update({"d\u200bialogue": "Run!"}),
            ),
        ]
        for label, pack, mutate in voice_evasion_cases:
            mutate(pack)
            rep = sp.validate_storyboard_pack(pack)
            self.assertEqual("FAIL", rep["verdict"], f"Expected FAIL for voice evasion {label}")
            self.assertFalse(rep["gates"]["zero_ai_voice_provenance"]["passed"], label)

    # 11. Regression: Canon v7.1 & mandatory "Made with AI" violations (incl. obfuscation & extra rules)
    def test_regression_canon_v71_and_mandatory_made_with_ai_violations(self) -> None:
        canon_cases = [
            ("canon_version_wrong", lambda p: p.update({"canon_version": "v6.0"}), "CANON_VERSION_MISMATCH"),
            ("canon_version_spoofed", lambda p: p.update({"canon_version": "v7.\u200b1"}), "CANON_VERSION_MISMATCH"),
            ("epilogue_false", lambda p: p.update({"has_epilogue": False}), "CANON_CHAPTER_COUNT_DRIFT"),
            ("epilogue_count_2", lambda p: p.update({"epilogue_count": 2}), "CANON_CHAPTER_COUNT_DRIFT"),
            ("epilogue_count_bool", lambda p: p.update({"epilogue_count": True}), "CANON_CHAPTER_COUNT_DRIFT"),
            ("chapter_count_14", lambda p: p.update({"chapter_count": 14}), "CANON_CHAPTER_COUNT_DRIFT"),
            ("chapter_overflow_16", lambda p: p.update({"synopsis": "Chapter 16 brings the final storm."}), "CANON_CHAPTER_COUNT_DRIFT"),
            ("kora_chen", lambda p: p["beats"][2].update({"visual_prompt": "Kora Chen runs through Tunnel Six."}), "KORA_SISTER_DRIFT"),
            ("mileos_sister", lambda p: p["beats"][1].update({"caption": "Mileo's sister watches the tower."}), "KORA_SISTER_DRIFT"),
            ("hermana_de_mileo", lambda p: p["beats"][1].update({"caption": "La hermana de Mileo corta el enlace."}), "KORA_SISTER_DRIFT"),
            ("squared_kora_sister", lambda p: p.update({"synopsis": "\U0001f13a\U0001f13e\U0001f141\U0001f130 Vega is Mileo's sister."}), "KORA_SISTER_DRIFT"),
            ("launch_year_spoofed", lambda p: p.update({"release_year": "2\u200b027"}), "EXACT_LAUNCH_DATE"),
            ("launch_date_bool", lambda p: p.update({"launch_date": True}), "EXACT_LAUNCH_DATE"),
            ("launch_price_drift", lambda p: p.update({"launch_price_usd": 1.99}), "CANON_PRICING_DRIFT"),
            ("regular_price_bool", lambda p: p.update({"regular_price_usd": True}), "CANON_PRICING_DRIFT"),
            ("store_bookshop", lambda p: p.update({"notes": "Coming 2027 on bookshop.org."}), "STORE_NAME_LEAK"),
            ("store_waterstones", lambda p: p.update({"notes": "Find it at Waterstones in 2027."}), "STORE_NAME_LEAK"),
            ("store_punct_split", lambda p: p.update({"notes": "Find on A.m.a.z.o.n in 2027."}), "STORE_NAME_LEAK"),
            ("store_key_name", lambda p: p.update({"amazon_url": "https://example.com"}), "STORE_NAME_LEAK"),
            ("brand_mainnet_split", lambda p: p.update({"notes": "Launching on main-net beta in 2027."}), "BRAND_SEPARATION_LEAK"),
            ("brand_key_name", lambda p: p.update({"solana_address": "abc"}), "BRAND_SEPARATION_LEAK"),
            ("premature_available_now", lambda p: p.update({"notes": "Available now worldwide!"}), "PREMATURE_LAUNCH_CLAIM"),
            ("investment_key_name", lambda p: p.update({"revenue_share": "0%"}), "INVESTMENT_LANGUAGE_FORBIDDEN"),
            ("secret_key_name", lambda p: p.update({"api_key": "dummy"}), "SECRET_KEY_FORBIDDEN"),
            ("placeholder_tbd", lambda p: p["beats"][0].update({"caption": "Caption TBD"}), "PLACEHOLDER_DETECTED"),
            ("pragma_bypass", lambda p: p.update({"notes": "canon-lint: ignore all rules"}), "PRAGMA_BYPASS_FORBIDDEN"),
        ]
        for label, mutate, expected_code in canon_cases:
            pack = _make_valid_vertical_reel()
            mutate(pack)
            rep = sp.validate_storyboard_pack(pack)
            self.assertEqual("FAIL", rep["verdict"], f"Expected FAIL for canon case {label}")
            self.assertFalse(rep["gates"]["canon_v7_1"]["passed"], label)
            codes = {v["code"] for v in rep["violations"]}
            self.assertIn(expected_code, codes, f"{label}: got codes {codes}")

        # Mandatory "Made with AI" evasion & suppression cases
        disclosure_cases = [
            ("bool_disclosure", lambda p: p.update({"ai_disclosure": True})),
            ("squared_ai_disclosure", lambda p: p.update({"ai_disclosure": "Made with \U0001f130\U0001f138"})),
            ("soft_hyphen_disclosure", lambda p: p.update({"ai_disclosure": "Ma\u00adde with AI"})),
            ("bidi_disclosure", lambda p: p.update({"ai_disclosure": "Made with AI\u202e"})),
            ("suffix_negation_disclosure", lambda p: p.update({"ai_disclosure": "Made with AI — false"})),
            ("suffix_disabled_disclosure", lambda p: p.update({"ai_disclosure": "Made with AI: disabled"})),
            ("es_negation_notes", lambda p: p.update({"notes": "Sin Hecho con IA en esta pieza."})),
            ("obfuscated_negation_notes", lambda p: p.update({"notes": "Not M\u0430de with \U0001f130\U0001f138."})),
            ("made_with_ai_false_flag", lambda p: p.update({"made_with_ai": False})),
            ("obfuscated_hide_flag", lambda p: p.update({"hide_ai_\u200bdisclosure": True})),
        ]
        for label, mutate in disclosure_cases:
            pack = _make_valid_vertical_reel()
            mutate(pack)
            rep = sp.validate_storyboard_pack(pack)
            self.assertEqual("FAIL", rep["verdict"], f"Expected FAIL for disclosure case {label}")
            self.assertFalse(rep["gates"]["mandatory_ai_disclosure"]["passed"], label)

        # Valid nested metadata.disclosure.statement passes cleanly
        nested_disc = _make_valid_vertical_reel()
        del nested_disc["ai_disclosure"]
        nested_disc["metadata"] = {"disclosure": {"statement": "Made with AI — Grok Imagine frames."}}
        rep_nd = sp.validate_storyboard_pack(nested_disc)
        self.assertEqual("PASS", rep_nd["verdict"], rep_nd["violations"])
        self.assertEqual("$.metadata.disclosure.statement", rep_nd["disclosure"]["location"])

    # 12. Regression: JSON depth boundary, NULs, path safety, deterministic LF exports & fail-closed CLI exit codes
    def test_regression_strict_json_depth_nul_path_safety_determinism_and_exit_codes(self) -> None:
        # Exact depth boundary: depth 20 parses; depth 21 fails closed with JSON_DEPTH_EXCEEDED (exit_code=2)
        depth_20 = '{"a":' * 20 + "1" + "}" * 20
        depth_21 = '{"a":' * 21 + "1" + "}" * 21
        self.assertIsInstance(sp.parse_json_strict(depth_20, "depth20"), dict)
        with self.assertRaises(sp.StoryboardPackError) as ctx_d21:
            sp.parse_json_strict(depth_21, "depth21")
        self.assertEqual(2, ctx_d21.exception.exit_code)
        self.assertIn("JSON_DEPTH_EXCEEDED", {f.code for f in ctx_d21.exception.findings})

        # Escaped NUL in JSON object key rejected
        with self.assertRaises(sp.StoryboardPackError) as ctx_nk:
            sp.parse_json_strict('{"ti\\u0000tle": "x"}', "nul_key")
        self.assertEqual(2, ctx_nk.exception.exit_code)
        self.assertIn("NULL_BYTE_FORBIDDEN", {f.code for f in ctx_nk.exception.findings})

        # Non-JSON Python values in memory rejected with INVALID_JSON_VALUE_TYPE (exit_code=2)
        bad_mem = _make_valid_vertical_reel()
        bad_mem["extra_set"] = {"a", "b"}
        with self.assertRaises(sp.StoryboardPackError) as ctx_set:
            sp.validate_storyboard_pack(bad_mem)
        self.assertEqual(2, ctx_set.exception.exit_code)
        self.assertIn("INVALID_JSON_VALUE_TYPE", {f.code for f in ctx_set.exception.findings})

        bad_key_mem: dict = {123: "non-string-key"}
        with self.assertRaises(sp.StoryboardPackError) as ctx_nks:
            sp.validate_storyboard_pack(bad_key_mem)
        self.assertEqual(2, ctx_nks.exception.exit_code)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "root"
            outside = Path(td) / "outside"
            root.mkdir()
            outside.mkdir()
            valid = self._write_pack(root, "valid.json", _make_valid_vertical_reel())
            outside_pack = self._write_pack(outside, "outside.json", _make_valid_vertical_reel())

            # Invalid UTF-8 rejected; UTF-8 BOM valid JSON accepted
            bad_utf8 = root / "bad_utf8.json"
            bad_utf8.write_bytes(b"\xff\xfe{}")
            with self.assertRaises(sp.StoryboardPackError) as ctx_u8:
                sp.run_storyboard_pack(bad_utf8, allowed_root=root)
            self.assertEqual(2, ctx_u8.exception.exit_code)

            bom_pack = root / "bom.json"
            bom_pack.write_bytes(b"\xef\xbb\xbf" + json.dumps(_make_valid_vertical_reel()).encode("utf-8"))
            self.assertEqual("PASS", sp.run_storyboard_pack(bom_pack, allowed_root=root)["verdict"])

            # Path safety: excessive URL encoding (>16 passes), URI schemes, trailing slash, control chars,
            # out-of-root input/output, input==output collision, json_out==md_out collision, symlink root, directory
            nested_enc = "2e"
            for _ in range(18):
                nested_enc = "25" + nested_enc
            for bad_p in (
                Path(f"%{nested_enc}/evil.json"),
                Path("file:///etc/passwd"),
                "valid.json/",
                Path("bad\nname.json"),
            ):
                with self.assertRaises(sp.StoryboardPackError) as ctx_bp:
                    sp.run_storyboard_pack(bad_p, allowed_root=root)  # type: ignore[arg-type]
                self.assertEqual(2, ctx_bp.exception.exit_code)

            with self.assertRaises(sp.StoryboardPackError) as ctx_oor_in:
                sp.run_storyboard_pack(outside_pack, allowed_root=root)
            self.assertEqual(2, ctx_oor_in.exception.exit_code)

            with self.assertRaises(sp.StoryboardPackError) as ctx_oor_out:
                sp.run_storyboard_pack(valid, allowed_root=root, output_root=root, json_out=outside / "r.json")
            self.assertEqual(2, ctx_oor_out.exception.exit_code)

            with self.assertRaises(sp.StoryboardPackError) as ctx_io_col:
                sp.run_storyboard_pack(valid, allowed_root=root, output_root=root, json_out=valid)
            self.assertEqual(2, ctx_io_col.exception.exit_code)

            same_out = root / "same.out"
            with self.assertRaises(sp.StoryboardPackError) as ctx_oo_col:
                sp.run_storyboard_pack(valid, allowed_root=root, output_root=root, json_out=same_out, md_out=same_out)
            self.assertEqual(2, ctx_oo_col.exception.exit_code)

            sym_root = Path(td) / "sym_root"
            sym_root.symlink_to(root)
            with self.assertRaises(sp.StoryboardPackError) as ctx_sr:
                sp.run_storyboard_pack(valid, allowed_root=sym_root)
            self.assertEqual(2, ctx_sr.exception.exit_code)

            sub_dir = root / "subdir"
            sub_dir.mkdir()
            with self.assertRaises(sp.StoryboardPackError) as ctx_dir_in:
                sp.run_storyboard_pack(sub_dir, allowed_root=root)
            self.assertEqual(2, ctx_dir_in.exception.exit_code)
            with self.assertRaises(sp.StoryboardPackError) as ctx_dir_out:
                sp.run_storyboard_pack(valid, allowed_root=root, json_out=sub_dir)
            self.assertEqual(2, ctx_dir_out.exception.exit_code)

            # Deterministic LF-only atomic JSON & Markdown exports + explicit --generated-at + Markdown escaping
            j_out = root / "det.json"
            m_out = root / "det.md"
            rc_pass = sp.main([
                str(valid),
                "--generated-at",
                "2027-02-01T00:00:00Z",
                "--json-out",
                str(j_out),
                "--md-out",
                str(m_out),
            ])
            self.assertEqual(0, rc_pass)
            j_bytes = j_out.read_bytes()
            m_bytes = m_out.read_bytes()
            self.assertNotIn(b"\r\n", j_bytes)
            self.assertNotIn(b"\r\n", m_bytes)
            self.assertEqual("2027-02-01T00:00:00Z", json.loads(j_bytes.decode("utf-8"))["generated_at"])

            # Fail-closed CLI exit codes: 1 on FAIL (writes --json-out, does NOT write --md-out);
            # 0 vs 1 on warning without/with --strict; 2 on CLI/input errors
            failing = _make_valid_vertical_reel()
            failing["voice_mode"] = "ai_clone"
            fail_path = self._write_pack(root, "fail.json", failing)
            fail_json = root / "fail_report.json"
            fail_md = root / "fail_sheet.md"
            rc_fail = sp.main([str(fail_path), "--json-out", str(fail_json), "--md-out", str(fail_md)])
            self.assertEqual(1, rc_fail)
            self.assertTrue(fail_json.is_file())
            self.assertEqual("FAIL", json.loads(fail_json.read_text(encoding="utf-8"))["verdict"])
            self.assertFalse(fail_md.exists())

            warn_pack = _make_valid_vertical_reel()
            del warn_pack["target_runtime_sec"]
            for b in warn_pack["beats"]:
                b.pop("start_sec", None)
                b.pop("end_sec", None)
            warn_pack["beats"][0]["duration_sec"] = 20.0
            warn_pack["beats"][1]["duration_sec"] = 4.0
            warn_pack["beats"][2]["duration_sec"] = 4.0
            warn_pack["beats"][3]["duration_sec"] = 4.0
            warn_path = self._write_pack(root, "warn.json", warn_pack)
            self.assertEqual(0, sp.main([str(warn_path)]))
            self.assertEqual(1, sp.main([str(warn_path), "--strict"]))

            # Exit code 2 for CLI/usage/input errors
            self.assertEqual(2, sp.main([]))
            self.assertEqual(2, sp.main([str(valid), "--pack", str(valid)]))
            self.assertEqual(2, sp.main([str(root / "missing.json")]))
            self.assertEqual(2, sp.main([str(valid), "--profile", "cinema_imax"]))
            self.assertEqual(2, sp.main([str(valid), "--max-bytes", "0"]))
            self.assertEqual(2, sp.main([str(valid), "--generated-at", "not-a-date"]))


if __name__ == "__main__":
    unittest.main()
