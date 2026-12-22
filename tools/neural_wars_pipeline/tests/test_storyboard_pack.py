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


if __name__ == "__main__":
    unittest.main()
