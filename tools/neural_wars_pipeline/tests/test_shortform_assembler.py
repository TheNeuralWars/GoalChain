"""Unit and integration tests for tools.neural_wars_pipeline.shortform_assembler & package CLI."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from tools.neural_wars_pipeline import __main__ as pkg_main
from tools.neural_wars_pipeline import shortform_assembler as sfa

REPO_ROOT = Path(__file__).resolve().parents[3]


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


if __name__ == "__main__":
    unittest.main()
