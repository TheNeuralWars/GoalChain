"""Unit and integration tests for tools.neural_wars_pipeline.shortform_assembler & package CLI."""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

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


if __name__ == "__main__":
    unittest.main()
