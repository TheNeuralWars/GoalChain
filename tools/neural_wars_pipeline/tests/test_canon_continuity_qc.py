"""Comprehensive unit and integration tests for canon_continuity_qc."""

from __future__ import annotations

import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any

from tools.neural_wars_pipeline import __main__ as pkg_main
from tools.neural_wars_pipeline import canon_continuity_qc as qc

REPO_ROOT = Path(__file__).resolve().parents[3]
FILM_DIR = REPO_ROOT / "docs" / "publishing" / "the_neural_wars_trilogy" / "FILM"


def _make_valid_storyboard() -> dict[str, Any]:
    """Return a clean, canon-v7.1-compliant multi-shot storyboard fixture."""
    return {
        "scene_id": "FC-S10",
        "title": "Tunnel Six Rendezvous — Fractured Code (2027)",
        "book": "Fractured Code (15 chapters + epilogue)",
        "chapter": "Cap.3",
        "launch_year": "2027",
        "chapter_count": 15,
        "pricing": "$0.99 launch week, then $3.99 regular eBook.",
        "duration_budget_s": 30.0,
        "max_shots": 4,
        "visual_grammar": {
            "aspect": "16:9",
            "feel": "anamorphic 2.39",
            "lighting": "chiaroscuro practical filament key with volumetric haze",
        },
        "wardrobe_doc": "wardrobe.md",
        "shots": [
            {
                "id": "FC-S10-01",
                "order": 1,
                "duration_s": 5.0,
                "aspect_ratio": "16:9",
                "camera": "slow push-in wide establishing",
                "lighting": "flickering orange filament key with deep shadows",
                "character_ids": ["mileo_chen"],
                "characters": ["Mileo Chen"],
                "lock_sheet_id": "LOCK_SHEET_MILEO_CHEN",
                "wardrobe_ref": "Mileo Chen AFTER cut dark practical underlayer",
                "location_id": "tunnel_six",
                "location": "Tunnel Six storm-drain corridor",
                "reference_images": [
                    "locks/refs/mileo_chen/front.png",
                ],
                "image_prompt": (
                    "Wide cinematic single camera of Mileo Chen in Tunnel Six under Neo-Citania. "
                    "East Asian male ~32, vivid green eyes, black regulation hair 3.2 cm, "
                    "dark practical underlayer, deep indigo Serpent Coil on LEFT wrist. "
                    "Orange filament lamps, chiaroscuro volumetric fog. NO readable text, NO logos."
                ),
                "video_prompt": (
                    "Slow push-in down wet concrete tunnel; fog drifts; indigo Coil flickers softly. "
                    "NO readable text, NO title cards."
                ),
                "captions": [
                    {"start_s": 0.2, "end_s": 2.5, "text": "Beneath Neo-Citania, silence falls."},
                    {"start_s": 2.6, "end_s": 4.9, "text": "Mileo checks his left wrist."},
                ],
            },
            {
                "id": "FC-S10-02",
                "order": 2,
                "duration_s": 6.0,
                "aspect_ratio": "16:9",
                "camera": "medium tracking over-shoulder",
                "lighting": "warm amber filament rim + faint copper glow",
                "character_ids": ["kora_vega", "mileo_chen"],
                "characters": ["Kora Vega", "Mileo Chen"],
                "lock_sheet_id": "LOCK_SHEET_KORA_VEGA",
                "lock_sheet_ids": ["LOCK_SHEET_KORA_VEGA", "LOCK_SHEET_MILEO_CHEN"],
                "wardrobe_ref": (
                    "Kora Vega copper-bronze tactical vest; "
                    "Mileo Chen AFTER cut dark practical underlayer + Coil"
                ),
                "location_id": "tunnel_six",
                "location": "Tunnel Six junction arch",
                "reference_images": [
                    "locks/refs/kora_vega/front.png",
                    "locks/refs/mileo_chen/front.png",
                ],
                "image_prompt": (
                    "Medium tracking single camera: Kora Vega (Mileo's partner, never his sister), "
                    "Latina mestiza woman ~24, brown eyes with indigo flecks, fibrous scar ridge "
                    "behind RIGHT ear, bone-conduction ridge under LEFT clavicle, copper-bronze vest "
                    "over dark underlayer, beside Mileo Chen with vivid green eyes. Chiaroscuro haze. "
                    "NO readable text, NO logos, NO multi-panel."
                ),
                "video_prompt": (
                    "Kora signals Mileo forward; filament lamps flicker; fog swirls around boots. "
                    "NO readable text, NO logos."
                ),
                "voiceover": [
                    {
                        "start": "00:00:00,500",
                        "end": "00:00:03,000",
                        "speaker": "Nico",
                        "text": "Kora Vega never left him behind.",
                    },
                    {
                        "start": "00:00:03,200",
                        "end": "00:00:05,700",
                        "speaker": "Nico",
                        "text": "The redoubt hatch lies ahead.",
                    },
                ],
            },
            {
                "id": "FC-S10-03",
                "order": 3,
                "duration_s": 5.0,
                "aspect_ratio": "16:9",
                "camera": "low dolly through copper-mesh doorway",
                "lighting": "warm amber gas lamps with copper glints",
                "location_transition": True,
                "character_ids": ["kora_vega", "sierra_catalano"],
                "characters": ["Kora Vega", "Sierra Catalano"],
                "lock_sheet_id": "LOCK_SHEET_SIERRA_CATALANO",
                "lock_sheet_ids": ["LOCK_SHEET_KORA_VEGA", "LOCK_SHEET_SIERRA_CATALANO"],
                "wardrobe_ref": (
                    "Kora Vega copper-bronze tactical vest; "
                    "Sierra Catalano weathered leather jacket + black combat pants"
                ),
                "location_id": "fracturados_redoubt",
                "location": "Fracturados Redoubt threshold",
                "action": "Kora enters Fracturados Redoubt where Sierra waits by the blast doors.",
                "reference_images": [
                    "locks/refs/sierra_catalano/front.png",
                ],
                "image_prompt": (
                    "Medium wide single camera: Sierra Catalano with hazel eyes and pale scar on LEFT "
                    "cheek wearing weathered leather jacket and black combat pants greets Kora Vega "
                    "inside Fracturados Redoubt. Warm amber gas lighting, copper mesh doors, chiaroscuro. "
                    "NO readable text, NO logos."
                ),
                "video_prompt": (
                    "Camera dollies forward through copper-mesh blast doors; dust motes catch amber light. "
                    "NO readable text, NO logos."
                ),
            },
        ],
        "captions": [
            {"shot_id": "FC-S10-01", "start_s": 0.0, "end_s": 4.5, "text": "Neo-Citania, 2148."},
            {"shot_id": "FC-S10-02", "start_s": 5.5, "end_s": 10.5, "text": "One signal breaks the silence."},
            {"shot_id": "FC-S10-03", "start_s": 11.2, "end_s": 15.8, "text": "Fractured Code arrives 2027."},
        ],
    }


class TestPositivePasses(unittest.TestCase):
    def test_valid_storyboard_passes_standard_and_strict(self) -> None:
        raw = json.dumps(_make_valid_storyboard(), indent=2)
        rep_std = qc.audit_content(raw, file_label="FC-S10.json", config=qc.QcConfig(strict=False))
        self.assertTrue(rep_std.passed, rep_std.to_dict())
        self.assertEqual(rep_std.error_count, 0)
        self.assertEqual(rep_std.warning_count, 0)
        self.assertEqual(rep_std.shots_audited, 3)
        self.assertEqual(rep_std.cues_audited, 7)

        rep_strict = qc.audit_content(raw, file_label="FC-S10.json", config=qc.QcConfig(strict=True))
        self.assertTrue(rep_strict.passed, rep_strict.to_dict())

    def test_valid_aspect_ratios_9x16_and_239(self) -> None:
        for ratio in ("16:9", "9:16", "2.39:1"):
            with self.subTest(ratio=ratio):
                sb = _make_valid_storyboard()
                sb["visual_grammar"]["aspect"] = ratio
                for sh in sb["shots"]:
                    sh["aspect_ratio"] = ratio
                rep = qc.audit_content(json.dumps(sb), file_label="ratio.json")
                self.assertTrue(rep.passed, rep.to_dict())

    def test_valid_srt_and_bilingual_spanish_todo_no_false_positive(self) -> None:
        srt = (
            "1\n00:00:00,000 --> 00:00:03,000\n"
            "En todo Neo-Citania, el silencio manda.\n\n"
            "2\n00:00:03,200 --> 00:00:06,600\n"
            "Kora Vega y Mileo siguen adelante en 2027.\n"
        )
        rep = qc.audit_content(srt, file_label="reel.srt", suffix=".srt", config=qc.QcConfig(strict=True))
        self.assertTrue(rep.passed, rep.to_dict())
        self.assertEqual(rep.cues_audited, 2)

    def test_motivated_wardrobe_transition_passes(self) -> None:
        sb = _make_valid_storyboard()
        sb["shots"] = [
            copy.deepcopy(sb["shots"][0]),
            copy.deepcopy(sb["shots"][0]),
            copy.deepcopy(sb["shots"][0]),
        ]
        sb["shots"][0]["id"] = "FC-T-01"
        sb["shots"][0]["order"] = 1
        sb["shots"][0]["wardrobe_ref"] = "Mileo Chen ON (pre-cut)"
        sb["shots"][0]["image_prompt"] = (
            "Mileo Chen in gray Level 7 regulation tunic, vivid green eyes, chiaroscuro lighting."
        )
        sb["shots"][1]["id"] = "FC-T-02"
        sb["shots"][1]["order"] = 2
        sb["shots"][1]["wardrobe_ref"] = "transition ON -> AFTER cut"
        sb["shots"][1]["action"] = "Mileo rips off gray tunic into mud."
        sb["shots"][2]["id"] = "FC-T-03"
        sb["shots"][2]["order"] = 3
        sb["shots"][2]["wardrobe_ref"] = "Mileo Chen AFTER cut"
        sb["captions"] = []
        rep = qc.audit_content(json.dumps(sb), file_label="trans.json")
        self.assertTrue(rep.passed, rep.to_dict())


class TestCanonAndCharacterLocks(unittest.TestCase):
    def test_kora_sister_and_kora_chen_drifts_caught(self) -> None:
        sb = _make_valid_storyboard()
        sb["shots"][1]["image_prompt"] = (
            "Kora Chen, Mileo's younger sister, enters Tunnel Six with brown eyes, chiaroscuro."
        )
        sb["shots"][1]["character_ids"] = ["kora_chen", "mileo_chen"]
        rep = qc.audit_content(json.dumps(sb), file_label="kora_bad.json")
        rules = {f.rule_id for f in rep.findings}
        self.assertFalse(rep.passed)
        self.assertIn("CANON-KORA-RELATION", rules)
        self.assertIn("CANON-KORA-NAME", rules)

    def test_wrong_chapter_counts_caught(self) -> None:
        sb = _make_valid_storyboard()
        sb["chapter_count"] = 12
        sb["title"] = "Fractured Code — 14 chapters of sci-fi noir (Chapter 16 teaser)"
        rep = qc.audit_content(json.dumps(sb), file_label="ch_bad.json")
        ch_findings = [f for f in rep.findings if f.rule_id == "CANON-CHAPTER-COUNT"]
        self.assertGreaterEqual(len(ch_findings), 3)

    def test_brand_separation_crypto_leaks_caught(self) -> None:
        for leak in (
            "Powered by GoalChain infrastructure.",
            "Mint the Solana NFT pass for Tunnel Six.",
            "Earn $SOL and crypto web3 tokens.",
            "Stake on blockchain devnet.",
        ):
            with self.subTest(leak=leak):
                sb = _make_valid_storyboard()
                sb["shots"][0]["image_prompt"] += f" {leak}"
                rep = qc.audit_content(json.dumps(sb), file_label="brand_bad.json")
                self.assertIn("CANON-BRAND-SEPARATION", {f.rule_id for f in rep.findings})

    def test_stale_2025_2026_and_exact_launch_dates_caught(self) -> None:
        for bad_date in (
            "Launching in 2025",
            "2025 release edition",
            "2026 launch trailer",
            "Coming in 2026",
            "Q4 2025 drop",
            "April 6, 2026",
            "Feb 8, 2027",
            "2025-11-15",
            "2026-04-06",
            "2027-02-08",
        ):
            with self.subTest(bad_date=bad_date):
                sb = _make_valid_storyboard()
                sb["shots"][0]["captions"][0]["text"] = f"Fractured Code {bad_date}."
                rep = qc.audit_content(json.dumps(sb), file_label="date_bad.json")
                self.assertIn("CANON-LAUNCH-DATE", {f.rule_id for f in rep.findings})

        sb2 = _make_valid_storyboard()
        sb2["launch_year"] = "2026"
        rep2 = qc.audit_content(json.dumps(sb2), file_label="launch_year_bad.json")
        self.assertIn("CANON-LAUNCH-DATE", {f.rule_id for f in rep2.findings})

    def test_pricing_legacy_names_and_store_names_caught(self) -> None:
        sb = _make_valid_storyboard()
        sb["pricing"] = "$1.99 launch week, then $4.99 regular price on Amazon Kindle."
        sb["shots"][0]["image_prompt"] += " Set in Neo-Veridia with Eli Roth and Voice of the Void."
        rep = qc.audit_content(json.dumps(sb), file_label="canon_multi_bad.json")
        rules = {f.rule_id for f in rep.findings}
        self.assertIn("CANON-PRICING", rules)
        self.assertIn("CANON-NO-STORE-NAMES", rules)
        self.assertIn("CANON-LEGACY-NAMES", rules)

    def test_forbidden_visual_traits_and_character_locks_caught(self) -> None:
        cases = [
            ("Mileo Chen raises his right wrist showing glowing Serpent Coil.", "CANON-CHAR-LOCK"),
            ("Mileo Chen in Level 7 regulation tunic with glowing Serpent Coil.", "CANON-CHAR-LOCK"),
            ("Mileo Chen stares with warm brown eyes.", "CANON-CHAR-LOCK"),
            ("Kora Vega wears a cybernetic ear implant and green eyes.", "CANON-CHAR-LOCK"),
            ("Kora Vega shows a fibrous extraction scar behind her left ear.", "CANON-CHAR-LOCK"),
            ("Kora Vega has a long cheek scar and right clavicle implant.", "CANON-CHAR-LOCK"),
            ("Sierra Catalano has a pale scar across her right cheek and blue eyes.", "CANON-CHAR-LOCK"),
            ("Male operative Mileo Chen wearing the copper-bronze vest.", "CANON-CHAR-LOCK"),
            ("Diptych upper frame with SIERRA MARK and Resistencia printed label.", "CANON-VISUAL-DRIFT"),
            ("Visible HUD text and glowing watermark across the frame.", "CANON-CHAR-LOCK"),
        ]
        for bad_prompt, expected_rule in cases:
            with self.subTest(bad_prompt=bad_prompt):
                sb = _make_valid_storyboard()
                sb["shots"][0]["image_prompt"] = bad_prompt + " Chiaroscuro lighting."
                rep = qc.audit_content(json.dumps(sb), file_label="lock_bad.json")
                self.assertIn(expected_rule, {f.rule_id for f in rep.findings})

    def test_world_tokens_unknown_ids_and_lock_sheet_mismatch(self) -> None:
        sb = _make_valid_storyboard()
        sb["shots"][0]["character_ids"] = ["unknown_agent"]
        sb["shots"][0]["location_id"] = "mars_colony"
        sb["shots"][1]["lock_sheet_id"] = "LOCK_SHEET_MILEO_CHEN"
        sb["shots"][1]["lock_sheet_ids"] = ["LOCK_SHEET_MILEO_CHEN"]  # missing Kora's lock sheet
        rep = qc.audit_content(json.dumps(sb), file_label="tokens_bad.json")
        rules = {f.rule_id for f in rep.findings}
        self.assertIn("CANON-WORLD-TOKENS", rules)
        self.assertIn("CANON-CHAR-LOCK", rules)

    def test_ai_voice_flag_rejected(self) -> None:
        sb = _make_valid_storyboard()
        sb["shots"][1]["voiceover"][0]["voice_type"] = "ai"
        rep = qc.audit_content(json.dumps(sb), file_label="aivoice.json")
        self.assertIn("CANON-NO-AI-VOICE", {f.rule_id for f in rep.findings})


class TestStoryboardContinuityChecks(unittest.TestCase):
    def test_duplicate_gap_out_of_order_and_prefix_mismatch_shot_ids(self) -> None:
        # Duplicate
        sb_dup = _make_valid_storyboard()
        sb_dup["shots"][1]["id"] = "FC-S10-01"
        sb_dup["captions"] = []
        rep_dup = qc.audit_content(json.dumps(sb_dup), file_label="dup.json")
        self.assertIn("CONTINUITY-SHOT-ID-DUPLICATE", {f.rule_id for f in rep_dup.findings})

        # Gap (01, 02, 04)
        sb_gap = _make_valid_storyboard()
        sb_gap["shots"][2]["id"] = "FC-S10-04"
        sb_gap["captions"] = []
        rep_gap = qc.audit_content(json.dumps(sb_gap), file_label="gap.json")
        self.assertIn("CONTINUITY-SHOT-ID-GAP", {f.rule_id for f in rep_gap.findings})

        # Out of order (01, 03, 02)
        sb_ord = _make_valid_storyboard()
        sb_ord["shots"][1]["id"] = "FC-S10-03"
        sb_ord["shots"][2]["id"] = "FC-S10-02"
        sb_ord["shots"][1]["order"] = 3
        sb_ord["shots"][2]["order"] = 2
        sb_ord["captions"] = []
        rep_ord = qc.audit_content(json.dumps(sb_ord), file_label="order.json")
        rules = {f.rule_id for f in rep_ord.findings}
        self.assertIn("CONTINUITY-SHOT-ID-ORDER", rules)
        self.assertIn("CONTINUITY-SHOT-ORDER", rules)

        # Prefix mismatch
        sb_pref = _make_valid_storyboard()
        sb_pref["shots"][2]["id"] = "FC-S99-03"
        sb_pref["captions"] = []
        rep_pref = qc.audit_content(json.dumps(sb_pref), file_label="pref.json")
        self.assertIn("CONTINUITY-SHOT-ID-PREFIX", {f.rule_id for f in rep_pref.findings})

    def test_durations_bounds_and_scene_budget(self) -> None:
        # Non-positive duration
        sb_zero = _make_valid_storyboard()
        sb_zero["shots"][0]["duration_s"] = 0
        sb_zero["shots"][0]["captions"] = []
        sb_zero["captions"] = []
        rep_zero = qc.audit_content(json.dumps(sb_zero), file_label="zero.json")
        self.assertIn("CONTINUITY-DURATION-INVALID", {f.rule_id for f in rep_zero.findings})

        # Out-of-bounds single shot duration (>15s and <0.5s)
        sb_oob = _make_valid_storyboard()
        sb_oob["shots"][0]["duration_s"] = 0.2
        sb_oob["shots"][0]["captions"] = []
        sb_oob["shots"][2]["duration_s"] = 22.0
        sb_oob["captions"] = []
        rep_oob = qc.audit_content(json.dumps(sb_oob), file_label="oob.json")
        dur_bounds = [f for f in rep_oob.findings if f.rule_id == "CONTINUITY-DURATION-BOUNDS"]
        self.assertEqual(len(dur_bounds), 2)

        # Scene duration budget exceeded
        sb_budget = _make_valid_storyboard()
        sb_budget["duration_budget_s"] = 12.0  # total is 16.0s
        rep_budget = qc.audit_content(json.dumps(sb_budget), file_label="budget.json")
        self.assertIn("CONTINUITY-SCENE-BUDGET", {f.rule_id for f in rep_budget.findings})

    def test_invalid_and_mismatched_aspect_ratios(self) -> None:
        sb_bad = _make_valid_storyboard()
        sb_bad["visual_grammar"]["aspect"] = "4:3"
        sb_bad["shots"][0]["aspect_ratio"] = "1:1"
        rep_bad = qc.audit_content(json.dumps(sb_bad), file_label="aspect_bad.json")
        aspect_errs = [f for f in rep_bad.findings if f.rule_id == "CONTINUITY-ASPECT-RATIO"]
        self.assertGreaterEqual(len(aspect_errs), 2)

        # Mixed valid aspect ratios across shots
        sb_mix = _make_valid_storyboard()
        sb_mix["shots"][0]["aspect_ratio"] = "16:9"
        sb_mix["shots"][1]["aspect_ratio"] = "9:16"
        rep_mix = qc.audit_content(json.dumps(sb_mix), file_label="aspect_mix.json")
        self.assertIn("CONTINUITY-ASPECT-MISMATCH", {f.rule_id for f in rep_mix.findings})

    def test_empty_visual_camera_and_lighting_prompts(self) -> None:
        sb = _make_valid_storyboard()
        del sb["visual_grammar"]["lighting"]
        sb["shots"][0]["image_prompt"] = "   "
        sb["shots"][0]["video_prompt"] = ""
        sb["shots"][1]["camera"] = ""
        sb["shots"][1]["lighting"] = "  "
        del sb["shots"][2]["lighting"]
        sb["shots"][2]["image_prompt"] = "Sierra Catalano stands beside Kora Vega in a room."
        rep = qc.audit_content(json.dumps(sb), file_label="empty_prompts.json")
        rules = {f.rule_id for f in rep.findings}
        self.assertIn("CONTINUITY-PROMPT-EMPTY", rules)
        self.assertIn("CONTINUITY-CAMERA-EMPTY", rules)
        self.assertIn("CONTINUITY-LIGHTING-EMPTY", rules)

    def test_unmotivated_wardrobe_drift_and_location_jump(self) -> None:
        # Wardrobe drift: Mileo switches from AFTER-cut dark underlayer back to pre-cut Level 7 tunic
        sb_w = _make_valid_storyboard()
        sb_w["shots"][1]["wardrobe_ref"] = (
            "Kora Vega copper-bronze tactical vest; Mileo Chen ON (pre-cut)"
        )
        rep_w = qc.audit_content(json.dumps(sb_w), file_label="wardrobe_bad.json")
        self.assertIn("CONTINUITY-WARDROBE-DRIFT", {f.rule_id for f in rep_w.findings})

        # Unrelated garment drift for Kora across consecutive shots
        sb_w2 = _make_valid_storyboard()
        sb_w2["shots"][2]["wardrobe_ref"] = (
            "Kora Vega white silk evening gown; Sierra Catalano weathered leather jacket"
        )
        rep_w2 = qc.audit_content(json.dumps(sb_w2), file_label="wardrobe_gown.json")
        self.assertIn("CONTINUITY-WARDROBE-DRIFT", {f.rule_id for f in rep_w2.findings})

        # Unmotivated location jump: remove location_transition & motion verb
        sb_loc = _make_valid_storyboard()
        del sb_loc["shots"][2]["location_transition"]
        sb_loc["shots"][2]["action"] = "Sierra stands silently holding a tablet."
        sb_loc["shots"][2]["camera"] = "static medium shot"
        sb_loc["shots"][2]["video_prompt"] = "Subtle breathing motion, static camera."
        rep_loc = qc.audit_content(json.dumps(sb_loc), file_label="loc_jump.json")
        self.assertIn("CONTINUITY-LOCATION-JUMP", {f.rule_id for f in rep_loc.findings})


class TestAudioAndCaptionSyncInvariants(unittest.TestCase):
    def test_non_monotonic_overlap_and_out_of_bounds_timecodes(self) -> None:
        sb = _make_valid_storyboard()
        # Non-monotonic in shot 1
        sb["shots"][0]["captions"] = [
            {"start_s": 2.5, "end_s": 4.0, "text": "Second beat placed first."},
            {"start_s": 1.0, "end_s": 2.0, "text": "Earlier timecode comes later."},
        ]
        # Overlap + out-of-bounds (> 6.0s) in shot 2
        sb["shots"][1]["voiceover"] = [
            {"start_s": 0.5, "end_s": 3.5, "text": "First voiceover line."},
            {"start_s": 3.0, "end_s": 7.2, "text": "Overlapping and past shot end."},
        ]
        # Unknown shot_id in scene-level captions
        sb["captions"] = [
            {"shot_id": "FC-S10-99", "start_s": 0.0, "end_s": 2.0, "text": "Ghost shot ref."},
        ]
        rep = qc.audit_content(json.dumps(sb), file_label="audio_bad.json")
        rules = {f.rule_id for f in rep.findings}
        self.assertIn("AUDIO-TIMECODE-NON-MONOTONIC", rules)
        self.assertIn("AUDIO-TIMECODE-OVERLAP", rules)
        self.assertIn("AUDIO-TIMECODE-OUT-OF-BOUNDS", rules)
        self.assertIn("AUDIO-UNKNOWN-SHOT-REF", rules)

    def test_wpm_exceeded_error_and_high_wpm_warning_in_strict_mode(self) -> None:
        # 12 words in 2.0 seconds = 360 WPM (> 180 max) -> error
        fast_beats = [
            {
                "start": 0.0,
                "end": 2.0,
                "text": "One two three four five six seven eight nine ten eleven twelve",
            }
        ]
        rep_fast = qc.audit_content(json.dumps(fast_beats), file_label="fast_beats.json")
        self.assertFalse(rep_fast.passed)
        self.assertIn("AUDIO-WPM-EXCEEDED", {f.rule_id for f in rep_fast.findings})

        # 6 words in 2.1 seconds = ~171.4 WPM (between 160 warn and 180 max) -> warning only
        brisk_beats = [
            {
                "start": 0.0,
                "end": 2.1,
                "text": "Mileo races down dark wet tunnels",
            }
        ]
        rep_std = qc.audit_content(json.dumps(brisk_beats), file_label="brisk.json", config=qc.QcConfig(strict=False))
        self.assertTrue(rep_std.passed)
        self.assertEqual([f.rule_id for f in rep_std.findings], ["AUDIO-WPM-HIGH"])

        rep_strict = qc.audit_content(json.dumps(brisk_beats), file_label="brisk.json", config=qc.QcConfig(strict=True))
        self.assertFalse(rep_strict.passed)

    def test_srt_overlap_inverted_and_canon_drift(self) -> None:
        bad_srt = (
            "1\n00:00:02,000 --> 00:00:01,000\nInverted timestamp.\n\n"
            "2\n00:00:02,500 --> 00:00:05,000\nKora Chen launches in 2025.\n\n"
            "3\n00:00:04,000 --> 00:00:06,000\nOverlapping cue with {{placeholder}}.\n"
        )
        rep = qc.audit_content(bad_srt, file_label="bad.srt", suffix=".srt")
        rules = {f.rule_id for f in rep.findings}
        self.assertIn("AUDIO-TIMECODE-INVALID", rules)
        self.assertIn("AUDIO-TIMECODE-OVERLAP", rules)
        self.assertIn("CANON-KORA-NAME", rules)
        self.assertIn("CANON-LAUNCH-DATE", rules)
        self.assertIn("HYGIENE-PLACEHOLDER", rules)

    def test_standalone_audio_manifest_ms_mmss_and_empty_text(self) -> None:
        manifest = {
            "duration_s": 8.0,
            "voiceover": [
                {"start_ms": 0, "end_ms": 3000, "text": "Silence in Sector Seventeen."},
                {"start": "00:03.200", "end": "00:06.500", "text": "The Coil awakens."},
            ],
            "captions": [
                {"start_s": 0.0, "end_s": 2.0, "text": "   "},
                {"start_s": 2.5, "end_s": 9.5, "text": "Past audio manifest end."},
            ],
        }
        rep = qc.audit_content(json.dumps(manifest), file_label="audio_manifest.json")
        self.assertEqual(rep.cues_audited, 4)
        rules = {f.rule_id for f in rep.findings}
        self.assertIn("AUDIO-EMPTY-TEXT", rules)
        self.assertIn("AUDIO-TIMECODE-OUT-OF-BOUNDS", rules)

    def test_multi_scene_empty_shots_max_shots_and_structured_wardrobe_dict(self) -> None:
        sb1 = _make_valid_storyboard()
        sb1["shots"][0]["wardrobe"] = {"mileo_chen": "after-cut dark underlayer"}
        sb1["shots"][1]["wardrobe"] = {"mileo_chen": "level 7 gray regulation tunic", "kora_vega": "copper-bronze vest"}
        sb1["max_shots"] = 2  # has 3 shots

        sb2 = {"scene_id": "FC-EMPTY", "visual_grammar": {"aspect": "16:9"}, "shots": []}
        multi = {"scenes": [sb1, sb2]}
        rep = qc.audit_content(json.dumps(multi), file_label="master.json")
        rules = {f.rule_id for f in rep.findings}
        self.assertIn("CONTINUITY-WARDROBE-DRIFT", rules)
        self.assertIn("CONTINUITY-MAX-SHOTS-EXCEEDED", rules)
        self.assertIn("CONTINUITY-EMPTY-SHOTS", rules)

    def test_kora_name_and_relation_negations_allowed(self) -> None:
        sb = _make_valid_storyboard()
        sb["shots"][1]["image_prompt"] += " Canon note: Kora Vega (never Kora Chen, never Mileo's sister)."
        rep = qc.audit_content(json.dumps(sb), file_label="negations.json")
        self.assertTrue(rep.passed, rep.to_dict())


class TestAssetAndManifestHygiene(unittest.TestCase):
    def test_path_traversal_and_absolute_escapes_caught(self) -> None:
        sb = _make_valid_storyboard()
        sb["wardrobe_doc"] = "../wardrobe.md"
        sb["shots"][0]["reference_images"] = [
            "/etc/passwd",
            "locks/../../secrets.txt",
            "%2e%2e/escape.png",
            "~/home_leak.png",
            "C:\\Windows\\system32\\evil.png",
            "file:///tmp/render.png",
        ]
        sb["shots"][1]["image_path"] = "renders/shot\x00.png"
        rep = qc.audit_content(json.dumps(sb), file_label="hygiene_paths.json")
        rules = [f.rule_id for f in rep.findings]
        self.assertIn("HYGIENE-PATH-TRAVERSAL", rules)
        self.assertIn("HYGIENE-ABSOLUTE-PATH", rules)
        self.assertIn("HYGIENE-UNSAFE-PATH", rules)
        self.assertGreaterEqual(rules.count("HYGIENE-PATH-TRAVERSAL"), 3)
        self.assertGreaterEqual(rules.count("HYGIENE-ABSOLUTE-PATH"), 4)

    def test_unresolved_placeholders_and_todo_tbd_caught(self) -> None:
        sb = _make_valid_storyboard()
        sb["shots"][0]["image_prompt"] += " Featuring {{HERO_NAME}} in ${LOCATION_ID}."
        sb["shots"][1]["video_prompt"] += " TODO: refine camera move."
        sb["shots"][2]["lighting"] = "TBD"
        rep = qc.audit_content(json.dumps(sb), file_label="placeholders.json")
        rules = {f.rule_id for f in rep.findings}
        self.assertIn("HYGIENE-PLACEHOLDER", rules)
        self.assertIn("HYGIENE-UNFINISHED-MARKER", rules)

    def test_symlink_escape_and_asset_existence_checks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = root / "project"
            proj.mkdir()
            outside = root / "outside.png"
            outside.write_bytes(b"png")
            (proj / "ok.png").write_bytes(b"png")
            (proj / "escape.png").symlink_to(outside)

            sb = _make_valid_storyboard()
            sb["wardrobe_doc"] = "ok.png"
            sb["shots"][0]["reference_images"] = ["escape.png"]
            sb["shots"][1]["reference_images"] = ["missing_file.png"]
            sb["shots"][2]["reference_images"] = ["ok.png"]
            sb_path = proj / "scene.json"
            sb_path.write_text(json.dumps(sb), encoding="utf-8")

            rep = qc.audit_file(
                sb_path,
                config=qc.QcConfig(base_dir=proj, check_assets_exist=True),
            )
            rules = {f.rule_id for f in rep.findings}
            self.assertIn("HYGIENE-PATH-TRAVERSAL", rules)
            self.assertIn("HYGIENE-ASSET-MISSING", rules)

    def test_markdown_link_traversal_and_malformed_json(self) -> None:
        md = "Check reference ![lock](../outside/ref.png) and fix [todo] before render.\n"
        rep_md = qc.audit_content(md, file_label="notes.md", suffix=".md")
        rules_md = {f.rule_id for f in rep_md.findings}
        self.assertIn("HYGIENE-PATH-TRAVERSAL", rules_md)
        self.assertIn("HYGIENE-UNFINISHED-MARKER", rules_md)

        rep_bad_json = qc.audit_content('{"shots": [', file_label="broken.json", suffix=".json")
        self.assertEqual([f.rule_id for f in rep_bad_json.findings], ["SCHEMA-JSON-INVALID"])


class TestCliAndRealPipelineIntegration(unittest.TestCase):
    def test_cli_json_strict_and_exit_codes_0_1_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. Valid storyboard -> exit 0 + valid JSON
            valid_path = root / "valid.json"
            valid_path.write_text(json.dumps(_make_valid_storyboard(), indent=2), encoding="utf-8")
            out0 = io.StringIO()
            with redirect_stdout(out0):
                rc0 = qc.main([str(valid_path), "--json"])
            self.assertEqual(rc0, 0)
            payload0 = json.loads(out0.getvalue())
            self.assertEqual(payload0["status"], "pass")
            self.assertEqual(payload0["error_count"], 0)
            self.assertEqual(payload0["shots_audited"], 3)

            # 2. Warning-only file: exit 0 without --strict, exit 1 with --strict
            warn_sb = _make_valid_storyboard()
            del warn_sb["visual_grammar"]["aspect"]
            for sh in warn_sb["shots"]:
                sh.pop("aspect_ratio", None)
            warn_path = root / "warn_only.json"
            warn_path.write_text(json.dumps(warn_sb, indent=2), encoding="utf-8")

            out_w0 = io.StringIO()
            with redirect_stdout(out_w0):
                rc_w0 = qc.main([str(warn_path), "--json"])
            self.assertEqual(rc_w0, 0)
            self.assertEqual(json.loads(out_w0.getvalue())["warning_count"], 1)

            out_w1 = io.StringIO()
            with redirect_stdout(out_w1):
                rc_w1 = qc.main([str(warn_path), "--strict", "--json"])
            self.assertEqual(rc_w1, 1)
            self.assertEqual(json.loads(out_w1.getvalue())["status"], "fail")

            # 3. Failing file -> exit 1
            bad_sb = _make_valid_storyboard()
            bad_sb["shots"][0]["image_prompt"] += " Kora Chen on Solana 2025."
            bad_path = root / "bad.json"
            bad_path.write_text(json.dumps(bad_sb, indent=2), encoding="utf-8")
            out1 = io.StringIO()
            with redirect_stdout(out1):
                rc1 = qc.main([str(bad_path), "--json"])
            self.assertEqual(rc1, 1)
            self.assertEqual(json.loads(out1.getvalue())["status"], "fail")

            # 4. Usage / path errors -> exit 2
            for bad_argv in (
                [str(root / "does_not_exist.json")],
                [str(valid_path), "--max-wpm", "-10"],
                [str(valid_path), "--min-shot-duration", "10", "--max-shot-duration", "5"],
                [str(valid_path), "--world-tokens", str(root / "missing_tokens.json")],
                [str(valid_path), "--output", str(valid_path), "--overwrite"],
            ):
                with self.subTest(bad_argv=bad_argv):
                    err = io.StringIO()
                    with redirect_stderr(err):
                        rc2 = qc.main(bad_argv)
                    self.assertEqual(rc2, 2)

            # Empty directory -> exit 2
            empty_dir = root / "empty"
            empty_dir.mkdir()
            err_e = io.StringIO()
            with redirect_stderr(err_e):
                self.assertEqual(qc.main([str(empty_dir)]), 2)

            # Output overwrite guard -> exit 2 without --overwrite, 0 with --overwrite
            out_file = root / "report.json"
            out_file.write_text("keep", encoding="utf-8")
            err_ow = io.StringIO()
            with redirect_stderr(err_ow):
                self.assertEqual(qc.main([str(valid_path), "--json", "-o", str(out_file)]), 2)
            self.assertEqual(qc.main([str(valid_path), "--json", "-o", str(out_file), "--overwrite"]), 0)
            self.assertEqual(json.loads(out_file.read_text(encoding="utf-8"))["status"], "pass")

    def test_umbrella_package_cli_continuity_dispatch(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out):
            rc = pkg_main.main(["continuity", "--version"])
        self.assertEqual(rc, 0)
        self.assertIn(qc.TOOL_NAME, out.getvalue())

    def test_integration_with_real_repo_film_fixtures(self) -> None:
        # 1. shot_schema_v2.example.json passes cleanly against real WORLD_TOKENS.json
        example_shot = FILM_DIR / "schemas" / "shot_schema_v2.example.json"
        world_tokens_path = FILM_DIR / "WORLD_TOKENS.json"
        self.assertTrue(example_shot.is_file(), f"Missing fixture: {example_shot}")
        self.assertTrue(world_tokens_path.is_file(), f"Missing fixture: {world_tokens_path}")

        out_ex = io.StringIO()
        with redirect_stdout(out_ex):
            rc_ex = qc.main([
                str(example_shot),
                "--world-tokens", str(world_tokens_path),
                "--strict",
                "--json",
            ])
        rep_ex = json.loads(out_ex.getvalue())
        self.assertEqual(rc_ex, 0, f"shot_schema_v2.example.json failed: {rep_ex}")
        self.assertEqual(rep_ex["shots_audited"], 1)

        # 2. OPENING.json prompt map passes cleanly
        opening = FILM_DIR / "edit" / "opening" / "OPENING.json"
        self.assertTrue(opening.is_file())
        out_op = io.StringIO()
        with redirect_stdout(out_op):
            rc_op = qc.main([str(opening), "--strict", "--json"])
        self.assertEqual(rc_op, 0, out_op.getvalue())

        # 3. FC-S01.json: 0 canon/continuity errors (including pre-cut -> after-cut transition),
        #    while catching legacy absolute `/data/apps/GoalChain/...` paths as hygiene errors.
        fc_s01 = FILM_DIR / "scenes" / "FC-S01.json"
        self.assertTrue(fc_s01.is_file())
        rep_s01 = qc.audit_file(fc_s01)
        summary_s01 = rep_s01.summary_by_category()
        self.assertEqual(rep_s01.shots_audited, 8)
        self.assertEqual(summary_s01["canon"]["errors"], 0)
        self.assertEqual(summary_s01["continuity"]["errors"], 0)
        self.assertGreater(summary_s01["hygiene"]["errors"], 0)
        self.assertTrue(all(f.rule_id == "HYGIENE-ABSOLUTE-PATH" for f in rep_s01.findings))

        # 4. FC-S06A_ACTION_INSERT.json: detects `../wardrobe.md` traversal with 0 canon errors
        fc_s06a = FILM_DIR / "scenes" / "FC-S06A_ACTION_INSERT.json"
        self.assertTrue(fc_s06a.is_file())
        rep_s06a = qc.audit_file(fc_s06a)
        summary_s06a = rep_s06a.summary_by_category()
        self.assertEqual(summary_s06a["canon"]["errors"], 0)
        self.assertIn("HYGIENE-PATH-TRAVERSAL", {f.rule_id for f in rep_s06a.findings})


class TestPeerReviewHardeningRegressions(unittest.TestCase):
    def test_double_encoded_traversal_nul_backslash_uri_and_symlink_dir_escape(self) -> None:
        sb = _make_valid_storyboard()
        sb["shots"][0]["reference_images"] = [
            "%252e%252e/secrets.txt",
            "%252fetc/passwd",
            "\\Windows\\system32\\cmd.exe",
            "renders/shot%00.png",
            "javascript:alert(1)",
            "data:image/png;base64,AA==",
        ]
        rep = qc.audit_content(json.dumps(sb), file_label="hardened_paths.json")
        rules = [f.rule_id for f in rep.findings]
        self.assertIn("HYGIENE-PATH-TRAVERSAL", rules)
        self.assertGreaterEqual(rules.count("HYGIENE-ABSOLUTE-PATH"), 2)
        self.assertGreaterEqual(rules.count("HYGIENE-UNSAFE-PATH"), 3)

        # Intermediate symlinked directory escaping base_dir even when leaf file does not exist
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = root / "project"
            outside = root / "outside"
            proj.mkdir()
            outside.mkdir()
            (proj / "escape_dir").symlink_to(outside, target_is_directory=True)

            sb2 = _make_valid_storyboard()
            sb2["wardrobe_doc"] = "wardrobe.md"
            sb2["shots"][0]["reference_images"] = ["escape_dir/future_render.png"]
            sb2["shots"][1]["reference_images"] = []
            sb2["shots"][2]["reference_images"] = []
            sb_path = proj / "scene.json"
            sb_path.write_text(json.dumps(sb2), encoding="utf-8")

            rep2 = qc.audit_file(
                sb_path,
                config=qc.QcConfig(base_dir=proj, check_assets_exist=False),
            )
            self.assertIn("HYGIENE-PATH-TRAVERSAL", {f.rule_id for f in rep2.findings})

    def test_ai_voice_caught_across_all_scopes_and_engine_variants(self) -> None:
        sb = _make_valid_storyboard()
        sb["voice_type"] = "ElevenLabs v2"
        sb["audio_manifest"] = {"tts_engine": "OpenAI TTS", "voiceover": []}
        sb["shots"][0]["ai_voice"] = True
        rep = qc.audit_content(json.dumps(sb), file_label="ai_scopes.json")
        ai_findings = [f for f in rep.findings if f.rule_id == "CANON-NO-AI-VOICE"]
        self.assertGreaterEqual(len(ai_findings), 3)

        audio_manifest = {
            "duration_s": 6.0,
            "narrator_type": "neural-tts",
            "tracks": [
                {
                    "voice_source": "play.ht",
                    "cues": [{"start_s": 0.0, "end_s": 2.0, "text": "Tunnel Six holds."}],
                }
            ],
        }
        rep_audio = qc.audit_content(json.dumps(audio_manifest), file_label="audio_ai.json")
        self.assertEqual(
            len([f for f in rep_audio.findings if f.rule_id == "CANON-NO-AI-VOICE"]),
            2,
        )

        # Clean human Nico metadata produces zero AI voice findings
        sb_ok = _make_valid_storyboard()
        sb_ok["voice_type"] = "human"
        sb_ok["audio_manifest"] = {"voice_source": "Nico", "captions": []}
        rep_ok = qc.audit_content(json.dumps(sb_ok), file_label="human_ok.json")
        self.assertTrue(rep_ok.passed, rep_ok.to_dict())

    def test_manifest_metadata_structured_wardrobe_and_scoped_lock_negation(self) -> None:
        # Multi-scene top-level metadata & structured wardrobe canon leaks
        sb = _make_valid_storyboard()
        sb["shots"][0]["wardrobe"] = {"mileo_chen": "GoalChain dark underlayer"}
        multi = {
            "title": "Fractured Code — 12 chapters on Solana",
            "launch_year": "2026",
            "scenes": [sb],
        }
        rep_multi = qc.audit_content(json.dumps(multi), file_label="multi_canon.json")
        multi_rules = {f.rule_id for f in rep_multi.findings}
        self.assertIn("CANON-CHAPTER-COUNT", multi_rules)
        self.assertIn("CANON-BRAND-SEPARATION", multi_rules)
        self.assertIn("CANON-LAUNCH-DATE", multi_rules)

        # Standalone audio manifest top-level metadata leak
        audio_bad = {
            "title": "Kora Chen 2025 teaser",
            "launch_year": "2025",
            "duration_s": 5.0,
            "captions": [{"start_s": 0.0, "end_s": 2.0, "text": "Neo-Citania sleeps."}],
        }
        rep_aud = qc.audit_content(json.dumps(audio_bad), file_label="aud_meta.json")
        aud_rules = {f.rule_id for f in rep_aud.findings}
        self.assertIn("CANON-KORA-NAME", aud_rules)
        self.assertIn("CANON-LAUNCH-DATE", aud_rules)

        # Earlier unrelated negation cannot mask a real lock violation
        sb_neg = _make_valid_storyboard()
        sb_neg["shots"][1]["image_prompt"] = (
            "Kora Vega has a scar behind her right ear, not her left, "
            "and wears a cybernetic ear implant. Chiaroscuro lighting."
        )
        rep_neg = qc.audit_content(json.dumps(sb_neg), file_label="neg_bypass.json")
        self.assertIn("CANON-CHAR-LOCK", {f.rule_id for f in rep_neg.findings})

        # Possessive parenthetical "(Mileo's partner)" does not attribute Kora's eyes to Mileo
        sb_paren = _make_valid_storyboard()
        sb_paren["shots"][1]["image_prompt"] = (
            "Kora Vega (Mileo's partner), Latina mestiza woman ~24, brown eyes with indigo flecks, "
            "copper-bronze vest, chiaroscuro lighting."
        )
        rep_paren = qc.audit_content(json.dumps(sb_paren), file_label="paren_ok.json")
        self.assertTrue(rep_paren.passed, rep_paren.to_dict())

    def test_malformed_storyboard_bounds_scene_shot_aspect_and_none_transition(self) -> None:
        sb = _make_valid_storyboard()
        sb["start_shot_index"] = "abc"
        sb["max_shots"] = 0
        sb["min_shot_duration_s"] = 12.0
        sb["max_shot_duration_s"] = 4.0
        sb["min_duration_s"] = 50.0  # > duration_budget_s (30.0)
        sb["visual_grammar"]["aspect"] = "16:9"
        for sh in sb["shots"]:
            sh["aspect_ratio"] = "9:16"
        # "none" transition must NOT suppress location jump
        del sb["shots"][2]["location_transition"]
        sb["shots"][2]["transition"] = "none"
        sb["shots"][2]["action"] = "Sierra waits silently."
        sb["shots"][2]["camera"] = "static medium shot"
        sb["shots"][2]["video_prompt"] = "Static camera, subtle dust."

        rep = qc.audit_content(json.dumps(sb), file_label="bounds_bad.json")
        rules = {f.rule_id for f in rep.findings}
        self.assertIn("CONTINUITY-SHOT-ORDER", rules)
        self.assertIn("CONTINUITY-MAX-SHOTS-INVALID", rules)
        self.assertIn("CONTINUITY-DURATION-INVALID", rules)
        self.assertIn("CONTINUITY-SCENE-BUDGET", rules)
        self.assertIn("CONTINUITY-ASPECT-MISMATCH", rules)
        self.assertIn("CONTINUITY-LOCATION-JUMP", rules)

        # Singular/plural location tokens ("Tunnel" vs "tunnels") avoid false warning
        sb_pl = _make_valid_storyboard()
        for sh in sb_pl["shots"]:
            sh.pop("location_id", None)
            sh.pop("location_transition", None)
            sh["action"] = "Quiet observation."
            sh["camera"] = "static medium shot"
            sh["video_prompt"] = "Fog drifts slowly."
        sb_pl["shots"][0]["location"] = "Tunnel floor near vent"
        sb_pl["shots"][1]["location"] = "Forgotten labyrinth of tunnels"
        sb_pl["shots"][2]["location"] = "Tunnel corridor deep section"
        rep_pl = qc.audit_content(json.dumps(sb_pl), file_label="plural_loc.json")
        self.assertNotIn("CONTINUITY-LOCATION-JUMP", {f.rule_id for f in rep_pl.findings})

    def test_nested_cue_overlap_max_end_and_srt_line_numbers(self) -> None:
        # Cue 1 [1, 2] is nested inside Cue 0 [0, 5]; Cue 2 [3, 4] STILL overlaps Cue 0!
        beats = [
            {"start_s": 0.0, "end_s": 5.0, "text": "Long opening voiceover line."},
            {"start_s": 1.0, "end_s": 2.0, "text": "Nested short beat."},
            {"start_s": 3.0, "end_s": 4.0, "text": "Still overlaps first beat."},
        ]
        rep = qc.audit_content(json.dumps(beats), file_label="nested_overlap.json")
        overlaps = [f for f in rep.findings if f.rule_id == "AUDIO-TIMECODE-OVERLAP"]
        self.assertEqual(len(overlaps), 2)

        # SRT canon finding reports actual line number (> 1), not always line 1
        srt = (
            "1\n00:00:00,000 --> 00:00:02,500\n"
            "Neo-Citania sleeps under fog.\n\n"
            "2\n00:00:03,000 --> 00:00:05,500\n"
            "Kora Chen waits in 2025.\n"
        )
        rep_srt = qc.audit_content(srt, file_label="lines.srt", suffix=".srt")
        kora_findings = [f for f in rep_srt.findings if f.rule_id == "CANON-KORA-NAME"]
        self.assertEqual(len(kora_findings), 1)
        self.assertGreater(kora_findings[0].line, 1)

    def test_utf8_bom_and_dangling_symlink_output_guard(self) -> None:
        raw_bom = "\ufeff" + json.dumps(_make_valid_storyboard(), indent=2)
        rep_mem = qc.audit_content(raw_bom, file_label="bom.json")
        self.assertTrue(rep_mem.passed, rep_mem.to_dict())

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bom_path = root / "bom_disk.json"
            bom_path.write_bytes(raw_bom.encode("utf-8"))
            rep_disk = qc.audit_file(bom_path)
            self.assertTrue(rep_disk.passed, rep_disk.to_dict())

            # Dangling symlink at --output must be refused without --overwrite
            dangling = root / "dangling_report.json"
            dangling.symlink_to(root / "nonexistent_target.json")
            err = io.StringIO()
            with redirect_stderr(err):
                rc_refuse = qc.main([str(bom_path), "--json", "-o", str(dangling)])
            self.assertEqual(rc_refuse, 2)

            rc_ok = qc.main([str(bom_path), "--json", "-o", str(dangling), "--overwrite"])
            self.assertEqual(rc_ok, 0)
            self.assertEqual(json.loads(dangling.read_text(encoding="utf-8"))["status"], "pass")


if __name__ == "__main__":
    unittest.main()
