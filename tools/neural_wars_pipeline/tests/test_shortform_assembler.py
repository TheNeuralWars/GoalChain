"""Unit and integration tests for tools.neural_wars_pipeline.shortform_assembler & package CLI."""

from __future__ import annotations

import ast
import importlib.util
import io
import json
import shutil
import subprocess
import tempfile
import unittest
import wave
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import numpy as np

from tools.neural_wars_pipeline import __main__ as pkg_main
from tools.neural_wars_pipeline import shortform_assembler as sfa

REPO_ROOT = Path(__file__).resolve().parents[3]
BED_V3_PATH = (
    REPO_ROOT
    / "docs"
    / "publishing"
    / "the_neural_wars_trilogy"
    / "FILM"
    / "audio"
    / "bed_v3_procedural.py"
)
REEL_RECIPES_PATH = (
    REPO_ROOT
    / "docs"
    / "publishing"
    / "the_neural_wars_trilogy"
    / "FILM"
    / "plans"
    / "REEL_RECIPES_Q1_2027.json"
)


class TestSrtValidationAndBeats(unittest.TestCase):
    def test_valid_srt_passes_cleanly(self) -> None:
        srt = (
            "1\n"
            "00:00:00,000 --> 00:00:02,400\n"
            "2148 Neo-Citania.\n"
            "Eight million linked minds.\n\n"
            "2\n"
            "00:00:02,500 --> 00:00:05,000\n"
            "One refusal changes everything.\n"
        )
        res = sfa.validate_srt(srt)
        self.assertTrue(res.valid)
        self.assertEqual(res.cue_count, 2)
        self.assertEqual(res.errors, [])
        self.assertEqual(res.warnings, [])
        self.assertAlmostEqual(res.total_duration_s, 5.0)

    def test_overlapping_and_inverted_timestamps_fail(self) -> None:
        overlapping = (
            "1\n00:00:00,000 --> 00:00:03,000\nFirst beat.\n\n"
            "2\n00:00:02,500 --> 00:00:04,500\nOverlaps first beat!\n"
        )
        res_ov = sfa.validate_srt(overlapping)
        self.assertFalse(res_ov.valid)
        self.assertTrue(any("overlaps" in e for e in res_ov.errors))

        inverted = "1\n00:00:04,000 --> 00:00:02,000\nBackwards timing.\n"
        res_inv = sfa.validate_srt(inverted)
        self.assertFalse(res_inv.valid)
        self.assertTrue(any("must be greater than" in e for e in res_inv.errors))

    def test_line_length_readability_warning(self) -> None:
        long_line = (
            "1\n00:00:00,000 --> 00:00:06,000\n"
            "This single subtitle line is intentionally way longer than forty-two characters.\n"
        )
        res = sfa.validate_srt(long_line, max_chars_per_line=42)
        self.assertTrue(res.valid)
        self.assertTrue(any("readability limit of 42" in w for w in res.warnings))

    def test_beats_json_to_srt_wrapping_and_validation(self) -> None:
        beats = [
            {
                "start": 0.0,
                "end": 2.4,
                "text": "In 2148 Neo-Citania, grief is treated as a system error.",
            },
            {
                "start": 2.4,
                "end": 5.2,
                "text": "Mileo Chen refuses to press the key.",
            },
        ]
        cues = sfa.beats_to_cues(beats, wrap_chars=42)
        self.assertEqual(len(cues), 2)
        srt_text = sfa.cues_to_srt(cues)
        self.assertIn("00:00:00,000 --> 00:00:02,400", srt_text)
        self.assertIn("00:00:02,400 --> 00:00:05,200", srt_text)
        # Wrapped lines must all be <= 42 chars
        for cue in cues:
            for ln in cue.lines:
                self.assertLessEqual(len(ln), 42)

        val = sfa.validate_srt(srt_text)
        self.assertTrue(val.valid)

    def test_beats_overlap_raises(self) -> None:
        bad_beats = [
            {"start": 0.0, "end": 3.0, "text": "Beat one"},
            {"start": 2.0, "end": 4.0, "text": "Beat two overlaps"},
        ]
        with self.assertRaises(ValueError):
            sfa.beats_to_cues(bad_beats)


class TestFfmpegCommandBuilderAndDryRun(unittest.TestCase):
    def test_muted_9x16_default_command(self) -> None:
        spec = sfa.AssemblySpec(
            input_video=Path("/tmp/in.mp4"),
            output_video=Path("/tmp/out.mp4"),
        )
        cmd = sfa.build_ffmpeg_command(spec)
        self.assertEqual(cmd[0], "ffmpeg")
        self.assertIn("-an", cmd)
        self.assertIn("libx264", cmd)
        self.assertIn("yuv420p", cmd)
        self.assertIn("+faststart", cmd)
        vf = cmd[cmd.index("-vf") + 1]
        self.assertIn("scale=1080:1920:force_original_aspect_ratio=increase", vf)
        self.assertIn("crop=1080:1920", vf)

    def test_contain_audio_bed_subtitles_and_hook_card(self) -> None:
        spec = sfa.AssemblySpec(
            input_video=Path("/tmp/in.mp4"),
            output_video=Path("/tmp/out.mp4"),
            fit="contain",
            duration_s=15.0,
            subtitles_path=Path("/tmp/captions.srt"),
            audio_bed=Path("/tmp/bed.wav"),
            audio_volume=0.75,
            audio_fade_in_s=0.5,
            audio_fade_out_s=1.5,
            hook_title="FRACTURED CODE: 2148",
            hook_subtitle="Chapter 1 free — 2027",
            hook_duration_s=2.5,
            ai_disclosure_badge=True,
        )
        cmd = sfa.build_ffmpeg_command(spec)
        self.assertNotIn("-an", cmd)
        self.assertIn("-stream_loop", cmd)
        self.assertIn("-shortest", cmd)
        self.assertIn("aac", cmd)

        vf = cmd[cmd.index("-vf") + 1]
        self.assertIn("pad=1080:1920", vf)
        self.assertIn(r"FRACTURED CODE\: 2148", vf)
        self.assertIn("between(t,0,2.50)", vf)
        self.assertIn("Made with AI", vf)
        self.assertIn("subtitles='/tmp/captions.srt':force_style=", vf)
        # Verify two-level apostrophe escaping for drawtext (prevents ffmpeg option-parser swallow)
        self.assertEqual(sfa.escape_drawtext("Mileo's"), "Mileo'\\\\\\''s")

        af = cmd[cmd.index("-af") + 1]
        self.assertIn("volume=0.750", af)
        self.assertIn("afade=t=in:st=0:d=0.500", af)
        self.assertIn("afade=t=out:st=13.500:d=1.500", af)

    def test_conflicting_audio_options_rejected(self) -> None:
        spec = sfa.AssemblySpec(
            input_video=Path("/tmp/in.mp4"),
            output_video=Path("/tmp/out.mp4"),
            audio_bed=Path("/tmp/bed.wav"),
            keep_source_audio=True,
        )
        with self.assertRaises(ValueError):
            sfa.build_ffmpeg_command(spec)

    def test_dry_run_cli_on_real_film_draft_video_and_exit_codes(self) -> None:
        real_mp4 = REPO_ROOT / "docs" / "assets" / "img" / "neuralwars" / "film_draft" / "FC-S01_cut_v1.mp4"
        self.assertTrue(real_mp4.is_file(), f"Missing real sample clip: {real_mp4}")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            beats_file = tmp_path / "beats.json"
            beats_file.write_text(
                json.dumps([
                    {"start": 0.0, "end": 2.5, "text": "2148 Neo-Citania. 432 Hz silence."},
                    {"start": 2.5, "end": 5.5, "text": "One specialist cuts his own Link."},
                ]),
                encoding="utf-8",
            )
            srt_out = tmp_path / "generated.srt"
            out_mp4 = tmp_path / "reel_9x16.mp4"

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = sfa.main([
                    "assemble",
                    "--input", str(real_mp4),
                    "--output", str(out_mp4),
                    "--beats", str(beats_file),
                    "--srt-out", str(srt_out),
                    "--hook-title", "FRACTURED CODE",
                    "--ai-disclosure-badge",
                    "--dry-run",
                    "--command-format", "json",
                ])
            self.assertEqual(rc, 0)
            self.assertTrue(srt_out.is_file())
            self.assertFalse(out_mp4.exists())  # dry-run must not write video

            data = json.loads(buf.getvalue())
            self.assertTrue(data["dry_run"])
            self.assertEqual(data["spec"]["resolution"], "1080x1920")
            self.assertTrue(data["spec"]["muted"])
            self.assertTrue(data["spec"]["has_subtitles"])
            self.assertTrue(data["spec"]["has_hook_card"])
            self.assertTrue(data["srt_validation"]["valid"])
            self.assertEqual(data["argv"][0], "ffmpeg")

            # Bad SRT -> exit code 1
            bad_srt = tmp_path / "bad.srt"
            bad_srt.write_text(
                "1\n00:00:00,000 --> 00:00:03,000\nFirst\n\n"
                "2\n00:00:01,000 --> 00:00:04,000\nOverlap\n",
                encoding="utf-8",
            )
            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                rc_bad = sfa.main([
                    "assemble",
                    "--input", str(real_mp4),
                    "--output", str(out_mp4),
                    "--srt", str(bad_srt),
                    "--dry-run",
                ])
            self.assertEqual(rc_bad, 1)

            # Missing input video -> exit code 2
            err_buf2 = io.StringIO()
            with redirect_stderr(err_buf2):
                rc_missing = sfa.main([
                    "assemble",
                    "--input", str(tmp_path / "nonexistent.mp4"),
                    "--output", str(out_mp4),
                    "--dry-run",
                ])
            self.assertEqual(rc_missing, 2)

    def test_umbrella_package_cli_dispatch(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = pkg_main.main(["--version"])
        self.assertEqual(rc, 0)
        self.assertIn("neural-wars-pipeline", buf.getvalue())

        err_buf = io.StringIO()
        with redirect_stderr(err_buf):
            rc_bad = pkg_main.main(["unknown-cmd"])
        self.assertEqual(rc_bad, 2)

        v_buf = io.StringIO()
        with redirect_stdout(v_buf):
            rc_sfa_v = sfa.main(["--version"])
        self.assertEqual(rc_sfa_v, 0)
        self.assertIn(sfa.TOOL_NAME, v_buf.getvalue())


class TestShortformHardeningAndSubprocessErrors(unittest.TestCase):
    def test_malformed_beats_types_and_bounds(self) -> None:
        bad_payloads = [
            [{"start": None, "end": 2.0, "text": "Null start"}],
            [{"start": 0.0, "end": None, "text": "Null end"}],
            [{"start": 0.0, "end": 2.0, "text": None}],
            [{"start": True, "end": 2.0, "text": "Bool start"}],
            [{"start": float("nan"), "end": 2.0, "text": "NaN start"}],
            [{"start": 0.0, "end": float("inf"), "text": "Inf end"}],
        ]
        for payload in bad_payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError):
                    sfa.beats_to_cues(payload)

        # CLI handles null start/text cleanly with exit code 1 (no TypeError traceback)
        with tempfile.TemporaryDirectory() as tmp:
            bad_beats = Path(tmp) / "bad_beats.json"
            bad_beats.write_text('[{"start": null, "end": 2.0, "text": "hi"}]', encoding="utf-8")
            err = io.StringIO()
            with redirect_stderr(err):
                rc = sfa.main(["beats-to-srt", str(bad_beats)])
            self.assertEqual(rc, 1)
            self.assertIn("invalid beats JSON", err.getvalue())

    def test_spec_validation_overwrite_flags_and_collision_guards(self) -> None:
        # Default command uses -n (no silent overwrite); overwrite=True uses -y
        cmd_safe = sfa.build_ffmpeg_command(
            sfa.AssemblySpec(input_video=Path("/tmp/in.mp4"), output_video=Path("/tmp/out.mp4"))
        )
        self.assertIn("-n", cmd_safe)
        self.assertNotIn("-y", cmd_safe)

        cmd_ow = sfa.build_ffmpeg_command(
            sfa.AssemblySpec(
                input_video=Path("/tmp/in.mp4"),
                output_video=Path("/tmp/out.mp4"),
                overwrite=True,
            )
        )
        self.assertIn("-y", cmd_ow)

        # Odd dimensions, invalid CRF, invalid preset, input==output, hook_subtitle without title
        invalid_specs = [
            sfa.AssemblySpec(input_video=Path("/tmp/a.mp4"), output_video=Path("/tmp/a.mp4")),
            sfa.AssemblySpec(input_video=Path("/tmp/in.mp4"), output_video=Path("/tmp/out.mp4"), width=1081),
            sfa.AssemblySpec(input_video=Path("/tmp/in.mp4"), output_video=Path("/tmp/out.mp4"), crf=55),
            sfa.AssemblySpec(input_video=Path("/tmp/in.mp4"), output_video=Path("/tmp/out.mp4"), preset="bogus"),
            sfa.AssemblySpec(input_video=Path("/tmp/in.mp4"), output_video=Path("/tmp/out.mp4"), hook_subtitle="Only sub"),
            sfa.AssemblySpec(input_video=Path("/tmp/in.mp4"), output_video=Path("/tmp/out.mp4"), audio_volume=-0.5),
        ]
        for spec in invalid_specs:
            with self.subTest(spec=spec):
                with self.assertRaises(ValueError):
                    sfa.build_ffmpeg_command(spec)

    def test_empty_files_overwrite_protection_and_subprocess_failures(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            empty_mp4 = root / "empty.mp4"
            empty_mp4.write_bytes(b"")
            dummy_mp4 = root / "dummy.mp4"
            dummy_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")
            out_mp4 = root / "out.mp4"

            # Empty 0-byte input video rejected (exit 1)
            err1 = io.StringIO()
            with redirect_stderr(err1):
                rc1 = sfa.main(["assemble", "-i", str(empty_mp4), "-o", str(out_mp4), "--dry-run"])
            self.assertEqual(rc1, 1)
            self.assertIn("empty", err1.getvalue())

            # Unsupported subtitle extension rejected (exit 2)
            bad_ext = root / "subs.txt"
            bad_ext.write_text("hello\n", encoding="utf-8")
            err2 = io.StringIO()
            with redirect_stderr(err2):
                rc2 = sfa.main(["assemble", "-i", str(dummy_mp4), "-o", str(out_mp4), "--srt", str(bad_ext), "--dry-run"])
            self.assertEqual(rc2, 2)

            # Silent overwrite protection on beats-to-srt -o
            beats_f = root / "beats.json"
            beats_f.write_text('[{"start": 0, "end": 2, "text": "Neo-Citania"}]', encoding="utf-8")
            srt_existing = root / "existing.srt"
            srt_existing.write_text("keep\n", encoding="utf-8")
            err3 = io.StringIO()
            with redirect_stderr(err3):
                rc3 = sfa.main(["beats-to-srt", str(beats_f), "-o", str(srt_existing)])
            self.assertEqual(rc3, 2)
            self.assertEqual(srt_existing.read_text(encoding="utf-8"), "keep\n")

            # Existing output MP4 rejected without --overwrite on live assemble
            out_mp4.write_bytes(b"existing")
            err4 = io.StringIO()
            with redirect_stderr(err4):
                rc4 = sfa.main(["assemble", "-i", str(dummy_mp4), "-o", str(out_mp4)])
            self.assertEqual(rc4, 2)
            self.assertIn("--overwrite", err4.getvalue())

            # Missing ffmpeg / missing ffprobe / ffmpeg timeout / non-zero exit handled cleanly
            out_new = root / "new.mp4"
            with mock.patch("tools.neural_wars_pipeline.shortform_assembler.shutil.which", return_value=None):
                err5 = io.StringIO()
                with redirect_stderr(err5):
                    rc5 = sfa.main(["assemble", "-i", str(dummy_mp4), "-o", str(out_new)])
                self.assertEqual(rc5, 1)
                self.assertIn("not found on PATH", err5.getvalue())

                with self.assertRaises(sfa.MediaProbeError):
                    sfa.probe_media(dummy_mp4)

            # TimeoutExpired on ffmpeg returns clean exit code 1
            def _fake_which(name: str) -> str | None:
                return "/usr/bin/ffmpeg" if name == "ffmpeg" else None

            with (
                mock.patch("tools.neural_wars_pipeline.shortform_assembler.shutil.which", side_effect=_fake_which),
                mock.patch(
                    "tools.neural_wars_pipeline.shortform_assembler.subprocess.run",
                    side_effect=subprocess.TimeoutExpired(cmd=["ffmpeg"], timeout=5),
                ),
            ):
                err6 = io.StringIO()
                with redirect_stderr(err6):
                    rc6 = sfa.main(["assemble", "-i", str(dummy_mp4), "-o", str(out_new), "--timeout", "5"])
                self.assertEqual(rc6, 1)
                self.assertIn("timed out", err6.getvalue())

    def test_real_ffmpeg_unicode_and_special_char_encode_with_probe(self) -> None:
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            self.skipTest("ffmpeg/ffprobe not available")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "café_ñoño"
            root.mkdir()
            src_mp4 = root / "src_ñ.mp4"
            # Generate tiny 1-second 320x180 test clip via lavfi
            gen = subprocess.run(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "color=c=0x101820:s=320x180:d=1:r=15",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(src_mp4),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(gen.returncode, 0, gen.stderr)

            # Subtitle path with apostrophe, comma, semicolon, colon, brackets & Unicode
            srt_file = root / "kora's,sub;1:2[v2].srt"
            srt_file.write_text(
                "1\n00:00:00,000 --> 00:00:00,900\n2148 Neo-Citania\n",
                encoding="utf-8",
            )
            out_mp4 = root / "reel_9x16_ñ.mp4"

            out_buf = io.StringIO()
            with redirect_stdout(out_buf):
                rc = sfa.main([
                    "assemble",
                    "--input", str(src_mp4),
                    "--output", str(out_mp4),
                    "--width", "360",
                    "--height", "640",
                    "--fps", "15",
                    "--preset", "ultrafast",
                    "--srt", str(srt_file),
                    "--hook-title", "Kora's 100%: 2148, Neo-Citania; [528 Hz]",
                    "--hook-subtitle", "432 Hz cage — 528 Hz awakening",
                    "--ai-disclosure-badge",
                    "--probe",
                ])
            self.assertEqual(rc, 0)
            self.assertTrue(out_mp4.is_file())

            info = sfa.probe_media(out_mp4)
            self.assertTrue(info["has_video"])
            self.assertFalse(info["has_audio"])  # muted-first policy verified!
            self.assertEqual(info["width"], 360)
            self.assertEqual(info["height"], 640)


class TestAssetToReelFactoryAndGuards(unittest.TestCase):
    @staticmethod
    def _sample_manifest(root: Path) -> dict[str, object]:
        return {
            "assets": [
                {
                    "id": "FC-S01__FC-S01-01.mp4",
                    "scene": "FC-S01",
                    "shot": "FC-S01-01",
                    "filename": "FC-S01-01.mp4",
                    "rel_path": "FC-S01/FC-S01-01.mp4",
                    "media_type": "video",
                    "status": "PASS",
                    "keeper": False,
                },
                {
                    "id": "FC-S01__FC-S01-04.png",
                    "scene": "FC-S01",
                    "shot": "FC-S01-04",
                    "filename": "FC-S01-04.png",
                    "rel_path": "FC-S01/FC-S01-04.png",
                    "media_type": "image",
                    "status": "PASS",
                    "keeper": True,
                },
                {
                    "id": "FC-S02__FC-S02-01.mp4",
                    "scene": "FC-S02",
                    "shot": "FC-S02-01",
                    "filename": "FC-S02-01.mp4",
                    "rel_path": "FC-S02/FC-S02-01.mp4",
                    "media_type": "video",
                    "status": "FAIL",
                    "keeper": True,
                },
                {
                    "id": "FC-S03__FC-S03-01.mp4",
                    "scene": "FC-S03",
                    "shot": "FC-S03-01",
                    "filename": "FC-S03-01.mp4",
                    "rel_path": "FC-S03/FC-S03-01.mp4",
                    "media_type": "video",
                    "status": "UNREVIEWED",
                    "keeper": False,
                },
                {
                    "id": "FC-S04__FC-S04-01.mp4",
                    "scene": "FC-S04",
                    "shot": "FC-S04-01",
                    "filename": "FC-S04-01.mp4",
                    "rel_path": "FC-S04/FC-S04-01.mp4",
                    "media_type": "video",
                    "status": "PASS_WITH_NOTES",
                    "keeper": False,
                },
            ],
            "root": str(root),
        }

    def test_batch_from_manifest_pass_only_filtering_and_rejects_fail(self) -> None:
        # Verdict parser defaults to PASS, accepts PASS_WITH_NOTES, strictly rejects FAIL
        self.assertEqual(sfa.parse_only_verdicts(None), ("PASS",))
        self.assertEqual(
            sfa.parse_only_verdicts(["PASS,PASS_WITH_NOTES"]),
            ("PASS", "PASS_WITH_NOTES"),
        )
        for bad in (["FAIL"], ["PASS,FAIL"], ["UNREVIEWED"]):
            with self.subTest(bad_verdict=bad):
                with self.assertRaises(ValueError):
                    sfa.parse_only_verdicts(bad)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            assets_root = root / "renders"
            out_dir = root / "out"
            manifest = self._sample_manifest(assets_root)
            for asset in manifest["assets"]:
                p = assets_root / str(asset["rel_path"])
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"stub-media-bytes")

            recipes = {
                "recipes": [
                    {
                        "reel_id": "FC-R01-pass-nonkeeper",
                        "scene": "FC-S01",
                        "shot": "FC-S01-01",
                        "media_type": "video",
                        "audio_mode": "muted",
                        "duration_s": 6.0,
                        "beats": [{"start": 0.1, "end": 2.5, "text": "2148 Neo-Citania."}],
                    },
                    {
                        "reel_id": "FC-R02-pass-keeper-still",
                        "scene": "FC-S01",
                        "shot": "FC-S01-04",
                        "media_type": "image",
                        "ken_burns": "zoom-in",
                        "audio_mode": "muted",
                        "duration_s": 8.0,
                        "beats": [{"start": 0.2, "end": 3.0, "text": "528 Hz refusal."}],
                    },
                    {
                        "reel_id": "FC-R04-fail-asset",
                        "scene": "FC-S02",
                        "shot": "FC-S02-01",
                        "media_type": "video",
                        "audio_mode": "muted",
                    },
                    {
                        "reel_id": "FC-R06-unreviewed-asset",
                        "scene": "FC-S03",
                        "shot": "FC-S03-01",
                        "media_type": "video",
                        "audio_mode": "muted",
                    },
                    {
                        "reel_id": "FC-R07-pass-with-notes",
                        "scene": "FC-S04",
                        "shot": "FC-S04-01",
                        "media_type": "video",
                        "audio_mode": "muted",
                    },
                ]
            }

            plan = sfa.plan_batch_from_manifest(
                manifest,
                recipes,
                output_dir=out_dir,
                assets_root=assets_root,
                keepers_first=True,
            )
            self.assertEqual(plan.errors, [])
            # Only the 2 PASS assets are planned; keeper=True sorts first
            self.assertEqual(
                [it.reel_id for it in plan.items],
                ["FC-R02-pass-keeper-still", "FC-R01-pass-nonkeeper"],
            )
            self.assertEqual(len(plan.rejected_assets), 3)
            rejected_statuses = {r["id"]: r["status"] for r in plan.rejected_assets}
            self.assertEqual(rejected_statuses["FC-S02__FC-S02-01.mp4"], "FAIL")
            self.assertEqual(rejected_statuses["FC-S03__FC-S03-01.mp4"], "UNREVIEWED")
            self.assertEqual(rejected_statuses["FC-S04__FC-S04-01.mp4"], "PASS_WITH_NOTES")

            skipped_by_id = {s["reel_id"]: s for s in plan.skipped_recipes}
            self.assertEqual(
                skipped_by_id["FC-R04-fail-asset"]["reason"],
                "matched_asset_rejected_by_qc_verdict",
            )
            self.assertEqual(
                skipped_by_id["FC-R04-fail-asset"]["rejected_matches"][0]["status"],
                "FAIL",
            )

            # --keepers-only restricts strictly to keeper=True PASS assets
            plan_keepers = sfa.plan_batch_from_manifest(
                manifest,
                recipes,
                output_dir=out_dir,
                assets_root=assets_root,
                keepers_only=True,
            )
            self.assertEqual([it.reel_id for it in plan_keepers.items], ["FC-R02-pass-keeper-still"])

            # CLI rejects --only-verdict FAIL with exit code 2; dry-run JSON succeeds against real recipes
            manifest_path = root / "manifest.json"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            self.assertTrue(REEL_RECIPES_PATH.is_file(), f"Missing recipes file: {REEL_RECIPES_PATH}")

            err_fail = io.StringIO()
            with redirect_stderr(err_fail):
                rc_fail = sfa.main([
                    "batch-from-manifest",
                    "--manifest", str(manifest_path),
                    "--recipes", str(REEL_RECIPES_PATH),
                    "--output-dir", str(out_dir),
                    "--assets-root", str(assets_root),
                    "--only-verdict", "FAIL",
                    "--dry-run",
                ])
            self.assertEqual(rc_fail, 2)
            self.assertIn("FAIL", err_fail.getvalue())

            out_json = io.StringIO()
            with redirect_stdout(out_json):
                rc_ok = sfa.main([
                    "batch-from-manifest",
                    "--manifest", str(manifest_path),
                    "--recipes", str(REEL_RECIPES_PATH),
                    "--output-dir", str(out_dir),
                    "--assets-root", str(assets_root),
                    "--keepers-first",
                    "--dry-run",
                    "--command-format", "json",
                ])
            self.assertEqual(rc_ok, 0)
            payload = json.loads(out_json.getvalue())
            self.assertTrue(payload["dry_run"])
            self.assertEqual(payload["planned_count"], 2)
            self.assertFalse(out_dir.exists())  # dry-run must not mutate output-dir

            # Traversal under --assets-root is caught as a batch error
            traversal_manifest = {
                "assets": [
                    {
                        "id": "escape__shot.mp4",
                        "scene": "FC-S01",
                        "shot": "FC-S01-01",
                        "filename": "FC-S01-01.mp4",
                        "rel_path": "../../etc/passwd",
                        "media_type": "video",
                        "status": "PASS",
                        "keeper": True,
                    }
                ]
            }
            bad_plan = sfa.plan_batch_from_manifest(
                traversal_manifest,
                [recipes["recipes"][0]],
                output_dir=out_dir,
                assets_root=assets_root,
                check_files_exist=False,
            )
            self.assertEqual(bad_plan.items, [])
            self.assertTrue(any("escapes --assets-root" in e for e in bad_plan.errors))

    def test_still_image_zoompan_argv_construction_and_end_card(self) -> None:
        motions = ("zoom-in", "zoom-out", "pan-left", "pan-right")
        for motion in motions:
            with self.subTest(motion=motion):
                spec = sfa.AssemblySpec(
                    input_video=Path("/tmp/FC-S01-01.png"),
                    output_video=Path("/tmp/out_still.mp4"),
                    fit="cover" if motion != "pan-left" else "contain",
                    duration_s=8.0,
                    ken_burns_motion=motion,
                    ken_burns_zoom=0.12,
                    audio_bed=Path("/tmp/bed_528hz_sample.wav"),
                    end_card=True,
                    ai_disclosure_badge=True,
                )
                cmd = sfa.build_ffmpeg_command(spec)
                vf = cmd[cmd.index("-vf") + 1]
                # 1.5x working canvas (1620x2880) + zoompan 240 frames (8s * 30fps) + format=yuv420p
                self.assertIn("scale=1620:2880", vf)
                if spec.fit == "cover":
                    self.assertIn("crop=1620:2880", vf)
                else:
                    self.assertIn("pad=1620:2880", vf)
                self.assertIn("zoompan=z=", vf)
                self.assertIn(":d=240:s=1080x1920:fps=30", vf)
                self.assertIn("setsar=1", vf)
                self.assertIn("format=yuv420p", vf)
                # End-card + copper-gold bar + URL + mandatory badge
                self.assertIn("0xB87333@0.95", vf)
                self.assertIn("goalworld.fun/reader", vf)
                self.assertIn("gte(t,5.50)", vf)
                self.assertIn("Made with AI", vf)
                # Explicit duration + looped instrumental bed with fade-out at 6.800s
                self.assertEqual(cmd[cmd.index("-t") + 1], "8.000")
                self.assertIn("-stream_loop", cmd)
                self.assertIn("-shortest", cmd)
                af = cmd[cmd.index("-af") + 1]
                self.assertIn("afade=t=out:st=6.800:d=1.200", af)

        # Invalid Ken Burns params and keep_source_audio on still image rejected
        bad_still_specs = [
            sfa.AssemblySpec(
                input_video=Path("/tmp/still.png"),
                output_video=Path("/tmp/out.mp4"),
                ken_burns_motion="spin",
            ),
            sfa.AssemblySpec(
                input_video=Path("/tmp/still.png"),
                output_video=Path("/tmp/out.mp4"),
                ken_burns_zoom=0.75,
            ),
            sfa.AssemblySpec(
                input_video=Path("/tmp/still.png"),
                output_video=Path("/tmp/out.mp4"),
                keep_source_audio=True,
            ),
        ]
        for spec in bad_still_specs:
            with self.subTest(bad_spec=spec):
                with self.assertRaises(ValueError):
                    sfa.build_ffmpeg_command(spec)

    def test_mandatory_made_with_ai_enforcement(self) -> None:
        manifest = {
            "assets": [
                {
                    "id": "FC-S01__FC-S01-01.mp4",
                    "scene": "FC-S01",
                    "shot": "FC-S01-01",
                    "filename": "FC-S01-01.mp4",
                    "rel_path": "FC-S01/FC-S01-01.mp4",
                    "media_type": "video",
                    "status": "PASS",
                    "keeper": True,
                }
            ]
        }

        # Omitting ai_disclosure_badge still forces badge ON in batch plan & ffmpeg vf
        omitted_recipe = [
            {
                "reel_id": "FC-R01-implicit-badge",
                "scene": "FC-S01",
                "shot": "FC-S01-01",
                "media_type": "video",
                "audio_mode": "muted",
            }
        ]
        plan_ok = sfa.plan_batch_from_manifest(
            manifest,
            omitted_recipe,
            output_dir=Path("/tmp/out_ai"),
            check_files_exist=False,
        )
        self.assertEqual(plan_ok.errors, [])
        self.assertEqual(len(plan_ok.items), 1)
        self.assertTrue(plan_ok.items[0].spec.ai_disclosure_badge)
        vf = plan_ok.items[0].argv[plan_ok.items[0].argv.index("-vf") + 1]
        self.assertIn("text='Made with AI'", vf)

        # Explicitly attempting to disable 'Made with AI' is hard-rejected
        disable_attempts = [
            {"ai_disclosure_badge": False},
            {"ai_disclosure_badge": 0},
            {"made_with_ai": "false"},
            {"ai_disclosure": "off"},
        ]
        for attempt in disable_attempts:
            with self.subTest(attempt=attempt):
                bad_recipe = [{
                    "reel_id": "FC-R01-no-badge",
                    "scene": "FC-S01",
                    "shot": "FC-S01-01",
                    "media_type": "video",
                    "audio_mode": "muted",
                    **attempt,
                }]
                plan_bad = sfa.plan_batch_from_manifest(
                    manifest,
                    bad_recipe,
                    output_dir=Path("/tmp/out_ai"),
                    check_files_exist=False,
                )
                self.assertEqual(plan_bad.items, [])
                self.assertTrue(any("Made with AI" in e for e in plan_bad.errors))

        # CLI returns exit code 1 when a recipe disables 'Made with AI'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            m_path = root / "m.json"
            r_path = root / "r.json"
            m_path.write_text(json.dumps(manifest), encoding="utf-8")
            r_path.write_text(
                json.dumps([{
                    "reel_id": "FC-R01-no-badge",
                    "scene": "FC-S01",
                    "shot": "FC-S01-01",
                    "media_type": "video",
                    "audio_mode": "muted",
                    "ai_disclosure_badge": False,
                }]),
                encoding="utf-8",
            )
            err = io.StringIO()
            with redirect_stderr(err):
                rc = sfa.main([
                    "batch-from-manifest",
                    "--manifest", str(m_path),
                    "--recipes", str(r_path),
                    "--output-dir", str(root / "out"),
                    "--no-check-files",
                    "--dry-run",
                ])
            self.assertEqual(rc, 1)
            self.assertIn("Made with AI", err.getvalue())

    def test_no_ai_voice_guard(self) -> None:
        # Forbidden AI-voice/TTS filenames rejected at command builder level
        forbidden_beds = (
            Path("/tmp/ai_voice.wav"),
            Path("/tmp/tts_hook.wav"),
            Path("/tmp/elevenlabs_narrator.wav"),
            Path("/tmp/voiceover_ch1.wav"),
            Path("/tmp/cloned_voice_take.wav"),
        )
        for bad_bed in forbidden_beds:
            with self.subTest(bad_bed=bad_bed):
                spec = sfa.AssemblySpec(
                    input_video=Path("/tmp/in.mp4"),
                    output_video=Path("/tmp/out.mp4"),
                    audio_bed=bad_bed,
                )
                with self.assertRaises(ValueError):
                    sfa.build_ffmpeg_command(spec)

        # Clean procedural instrumental bed passes
        ok_cmd = sfa.build_ffmpeg_command(
            sfa.AssemblySpec(
                input_video=Path("/tmp/in.mp4"),
                output_video=Path("/tmp/out.mp4"),
                audio_bed=Path("/tmp/bed_528hz_sample.wav"),
            )
        )
        self.assertIn("/tmp/bed_528hz_sample.wav", ok_cmd)

        manifest = {
            "assets": [
                {
                    "id": "FC-S01__FC-S01-01.mp4",
                    "scene": "FC-S01",
                    "shot": "FC-S01-01",
                    "filename": "FC-S01-01.mp4",
                    "rel_path": "FC-S01/FC-S01-01.mp4",
                    "media_type": "video",
                    "status": "PASS",
                    "keeper": True,
                }
            ]
        }

        # Forbidden recipe voice keys & non-muted/bed audio modes rejected
        bad_voice_recipes = [
            {"ai_voice": True},
            {"tts_engine": "neural-tts"},
            {"voiceover_path": "/tmp/vo.wav"},
            {"narration_audio": "ch1.wav"},
            {"audio_mode": "voice"},
            {"audio_mode": "source"},
        ]
        for override in bad_voice_recipes:
            with self.subTest(override=override):
                recipe = {
                    "reel_id": "FC-R01-voice-test",
                    "scene": "FC-S01",
                    "shot": "FC-S01-01",
                    "media_type": "video",
                    "audio_mode": "muted",
                    **override,
                }
                plan = sfa.plan_batch_from_manifest(
                    manifest,
                    [recipe],
                    output_dir=Path("/tmp/out_voice"),
                    check_files_exist=False,
                )
                self.assertEqual(plan.items, [])
                self.assertTrue(plan.errors)

        # Default audio bed with forbidden voice filename rejected at batch planning level
        with self.assertRaises(ValueError):
            sfa.plan_batch_from_manifest(
                manifest,
                [{
                    "reel_id": "FC-R01-ok",
                    "scene": "FC-S01",
                    "shot": "FC-S01-01",
                    "media_type": "video",
                    "audio_mode": "bed",
                }],
                output_dir=Path("/tmp/out_voice"),
                default_audio_bed=Path("/tmp/synthetic_voice_bed.wav"),
                check_files_exist=False,
            )

    def test_bed_v3_procedural_pure_numpy_smoke_and_iir_accuracy(self) -> None:
        self.assertTrue(BED_V3_PATH.is_file(), f"Missing procedural bed script: {BED_V3_PATH}")

        # Verify pure-NumPy: AST imports must never reference scipy
        tree = ast.parse(BED_V3_PATH.read_text(encoding="utf-8"))
        imported_roots: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported_roots.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_roots.add(node.module.split(".")[0])
        self.assertIn("numpy", imported_roots)
        self.assertNotIn("scipy", imported_roots)

        # Dynamically load module from disk without mutating sys.path
        mod_spec = importlib.util.spec_from_file_location("bed_v3_procedural_smoke", BED_V3_PATH)
        assert mod_spec is not None and mod_spec.loader is not None
        bed_mod = importlib.util.module_from_spec(mod_spec)
        mod_spec.loader.exec_module(bed_mod)

        # Verify exact causal one-pole IIR lowpass equivalence across block boundaries
        rng = np.random.default_rng(12345)
        x = rng.standard_normal(517)
        a = 0.96
        y_vec = bed_mod._one_pole_lp(x, a, block_size=64)
        y_ref = np.empty_like(x)
        prev = 0.0
        for i, sample in enumerate(x):
            prev = (1.0 - a) * float(sample) + a * prev
            y_ref[i] = prev
        self.assertTrue(np.allclose(y_vec, y_ref, atol=1e-11, rtol=1e-11))

        # Smoke-test build() + write_wav() with fast sample rate
        sr = 8000
        secs = 1.5
        st = bed_mod.build(seconds=secs, sr=sr, seed=20260915)
        self.assertEqual(st.shape, (int(round(secs * sr)), 2))
        self.assertEqual(st.dtype, np.float64)
        self.assertTrue(np.all(np.isfinite(st)))
        peak = float(np.max(np.abs(st)))
        self.assertAlmostEqual(peak, 0.45, places=5)
        # Confirm stereo decorrelation (L != R)
        self.assertGreater(float(np.max(np.abs(st[:, 0] - st[:, 1]))), 1e-3)

        with tempfile.TemporaryDirectory() as tmp:
            wav_out = Path(tmp) / "smoke_bed.wav"
            bed_mod.write_wav(str(wav_out), st, sr=sr)
            self.assertTrue(wav_out.is_file())
            with wave.open(str(wav_out), "rb") as w:
                self.assertEqual(w.getnchannels(), 2)
                self.assertEqual(w.getsampwidth(), 2)
                self.assertEqual(w.getframerate(), sr)
                self.assertEqual(w.getnframes(), st.shape[0])

        # Input validation guards
        with self.assertRaises(ValueError):
            bed_mod.build(seconds=0.0)
        with self.assertRaises(ValueError):
            bed_mod._one_pole_lp(x, 1.5)

    def test_duplicate_shot_rejection_and_recipe_catalog_uniqueness(self) -> None:
        manifest = {
            "assets": [
                {
                    "id": "FC-S01__FC-S01-01.mp4",
                    "scene": "FC-S01",
                    "shot": "FC-S01-01",
                    "filename": "FC-S01-01.mp4",
                    "rel_path": "FC-S01/FC-S01-01.mp4",
                    "media_type": "video",
                    "status": "PASS",
                    "keeper": True,
                },
                {
                    "id": "FC-S01__FC-S01-01.png",
                    "scene": "FC-S01",
                    "shot": "FC-S01-01",
                    "filename": "FC-S01-01.png",
                    "rel_path": "FC-S01/FC-S01-01.png",
                    "media_type": "image",
                    "status": "PASS",
                    "keeper": True,
                },
            ]
        }

        # 1) Explicit recipe-level duplicate (scene, shot) across video + image rejected by default
        dup_recipes = [
            {
                "reel_id": "FC-R01-video",
                "scene": "FC-S01",
                "shot": "FC-S01-01",
                "media_type": "video",
                "audio_mode": "muted",
            },
            {
                "reel_id": "FC-R02-still-dup",
                "scene": "FC-S01",
                "shot": "FC-S01-01",
                "media_type": "image",
                "audio_mode": "muted",
            },
        ]
        plan_dup = sfa.plan_batch_from_manifest(
            manifest,
            dup_recipes,
            output_dir=Path("/tmp/out_dup"),
            check_files_exist=False,
        )
        self.assertEqual(len(plan_dup.items), 1)
        self.assertTrue(
            any("duplicate (scene, shot)" in e and "--allow-duplicate-shots" in e for e in plan_dup.errors),
            plan_dup.errors,
        )

        # 2) Resolved-asset duplicate (scene, shot) via asset_id without explicit scene/shot rejected
        dup_by_id = [
            {
                "reel_id": "FC-R01-by-id",
                "asset_id": "FC-S01__FC-S01-01.mp4",
                "audio_mode": "muted",
            },
            {
                "reel_id": "FC-R02-by-id",
                "asset_id": "FC-S01__FC-S01-01.png",
                "audio_mode": "muted",
            },
        ]
        plan_dup_id = sfa.plan_batch_from_manifest(
            manifest,
            dup_by_id,
            output_dir=Path("/tmp/out_dup"),
            check_files_exist=False,
        )
        self.assertEqual(len(plan_dup_id.items), 1)
        self.assertTrue(
            any("reuses (scene, shot)" in e and "--allow-duplicate-shots" in e for e in plan_dup_id.errors),
            plan_dup_id.errors,
        )

        # 3) Explicit opt-in allow_duplicate_shots=True permits reuse
        plan_allowed = sfa.plan_batch_from_manifest(
            manifest,
            dup_recipes,
            output_dir=Path("/tmp/out_dup"),
            allow_duplicate_shots=True,
            check_files_exist=False,
        )
        self.assertEqual(plan_allowed.errors, [])
        self.assertEqual(len(plan_allowed.items), 2)

        # 4) CLI batch-from-manifest exits 1 by default and 0 with --allow-duplicate-shots
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            m_path = root / "m.json"
            r_path = root / "r.json"
            m_path.write_text(json.dumps(manifest), encoding="utf-8")
            r_path.write_text(json.dumps(dup_recipes), encoding="utf-8")

            err = io.StringIO()
            with redirect_stderr(err):
                rc_rej = sfa.main([
                    "batch-from-manifest",
                    "--manifest", str(m_path),
                    "--recipes", str(r_path),
                    "--output-dir", str(root / "out"),
                    "--no-check-files",
                    "--dry-run",
                ])
            self.assertEqual(rc_rej, 1)
            self.assertIn("--allow-duplicate-shots", err.getvalue())

            out_ok = io.StringIO()
            with redirect_stdout(out_ok):
                rc_allow = sfa.main([
                    "batch-from-manifest",
                    "--manifest", str(m_path),
                    "--recipes", str(r_path),
                    "--output-dir", str(root / "out"),
                    "--allow-duplicate-shots",
                    "--no-check-files",
                    "--dry-run",
                    "--command-format", "json",
                ])
            self.assertEqual(rc_allow, 0)
            self.assertEqual(json.loads(out_ok.getvalue())["planned_count"], 2)

        # 5) Production REEL_RECIPES_Q1_2027.json has 12 unique (scene, shot) pairs matching real assets
        self.assertTrue(REEL_RECIPES_PATH.is_file(), f"Missing recipes file: {REEL_RECIPES_PATH}")
        catalog = json.loads(REEL_RECIPES_PATH.read_text(encoding="utf-8"))
        recipes_list = catalog["recipes"]
        self.assertEqual(len(recipes_list), 12)

        renders_root = REEL_RECIPES_PATH.parents[1] / "renders"
        seen_pairs: set[tuple[str, str]] = set()
        full_manifest_assets: list[dict[str, object]] = []
        for rec in recipes_list:
            pair = (str(rec["scene"]).strip().upper(), str(rec["shot"]).strip().upper())
            self.assertNotIn(pair, seen_pairs, f"Duplicate (scene, shot) in REEL_RECIPES_Q1_2027.json: {pair}")
            seen_pairs.add(pair)
            ext = ".mp4" if rec["media_type"] == "video" else ".png"
            rel_path = f"{rec['scene']}/{rec['shot']}{ext}"
            asset_file = renders_root / rel_path
            self.assertTrue(asset_file.is_file(), f"Recipe {rec['reel_id']} references missing render: {asset_file}")
            full_manifest_assets.append({
                "id": f"{rec['scene']}__{rec['shot']}{ext}",
                "scene": rec["scene"],
                "shot": rec["shot"],
                "filename": f"{rec['shot']}{ext}",
                "rel_path": rel_path,
                "media_type": rec["media_type"],
                "status": "PASS",
                "keeper": True,
            })

        r10 = next(r for r in recipes_list if r["reel_id"] == "FC-R10-protocol-delta-breach")
        self.assertEqual(r10["hook_subtitle"], "Crimson breach across the lower corridor")

        full_plan = sfa.plan_batch_from_manifest(
            {"assets": full_manifest_assets},
            catalog,
            output_dir=Path("/tmp/out_all12"),
            assets_root=renders_root,
            check_files_exist=True,
        )
        self.assertEqual(full_plan.errors, [])
        self.assertEqual(len(full_plan.items), 12)


if __name__ == "__main__":
    unittest.main()
