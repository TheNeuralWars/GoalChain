#!/usr/bin/env python3
"""Offline unit tests for tools/neural_wars_pipeline/visual_drift_preqc.py.

Covers:
  - Synthetic black-frame & frozen-frame detection (and dark-chiaroscuro non-false-positive)
  - Aspect-ratio classification & drift detection (16:9, 9:16, 2.39, 4:3, 1:1)
  - Muted (`MUTED_OK`) vs audio-present (`AUDIO_DETECTED`) video badges
  - Palette distance against WORLD_TOKENS.json hex buckets
    (Neo-Citania sterile steel vs copper-gold #B87333 vs Cascade indigo #4B0082
    vs neon-green drift)
  - Graceful fallback for missing and corrupt media files
  - Non-destructive preservation of human / Director Neural QC verdicts
    (PASS / PASS_WITH_NOTES / FAIL / keeper / notes / reviewer / updated_at)
  - Chapter-to-Shot Lineage Graph integrity (Canon v7.1: Kora Vega = partner,
    15 chapters + epilogue, zero orphan recipe shots, zero duplicate recipe shots)
    and catching injected orphan, duplicate, Kora-sister, and chapter-count violations
  - CLI `scan` and `lineage` subcommands and package entrypoint
"""

from __future__ import annotations

import copy
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

import numpy as np

from tools.neural_wars_pipeline import __main__ as pipeline_cli
from tools.neural_wars_pipeline import visual_drift_preqc as preqc

REPO_ROOT = Path(__file__).resolve().parents[3]
REAL_FILM_DIR = REPO_ROOT / "docs/publishing/the_neural_wars_trilogy/FILM"
REAL_WORLD_TOKENS = REAL_FILM_DIR / "WORLD_TOKENS.json"


def _make_solid_frame(rgb: tuple[int, int, int], h: int = 90, w: int = 160) -> np.ndarray:
    arr = np.empty((h, w, 3), dtype=np.uint8)
    arr[:, :, 0] = rgb[0]
    arr[:, :, 1] = rgb[1]
    arr[:, :, 2] = rgb[2]
    return arr


def _run_ffmpeg_fixture(args: list[str]) -> None:
    proc = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-nostdin", *args],
        capture_output=True,
        text=True,
        timeout=30.0,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg fixture creation failed: {proc.stderr}")


def _write_synthetic_image(dest: Path, *, color: str, size: str = "320x180") -> None:
    _run_ffmpeg_fixture([
        "-f", "lavfi",
        "-i", f"color=c={color}:s={size}:d=0.1",
        "-frames:v", "1",
        str(dest),
    ])


def _write_synthetic_video(
    dest: Path,
    *,
    video_source: str,
    with_audio: bool = False,
    duration_s: float = 1.5,
) -> None:
    cmd = ["-f", "lavfi", "-i", video_source]
    if with_audio:
        cmd.extend(["-f", "lavfi", "-i", f"sine=frequency=440:duration={duration_s}"])
    cmd.extend([
        "-t", f"{duration_s}",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-preset", "ultrafast",
    ])
    if with_audio:
        cmd.extend(["-c:a", "aac", "-shortest"])
    else:
        cmd.append("-an")
    cmd.append(str(dest))
    _run_ffmpeg_fixture(cmd)


class TestPaletteAndLumaAnalysis(unittest.TestCase):
    """Pure numpy palette-bucket distance and luminance/motion unit tests."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.world_tokens = preqc.load_world_tokens(REAL_WORLD_TOKENS)
        cls.palette_model = preqc.build_palette_model(cls.world_tokens)

    def test_palette_neo_citania_sterile_steel(self) -> None:
        frame = _make_solid_frame((0x70, 0x80, 0x90))  # #708090
        res = preqc.analyze_frames_palette([frame], self.palette_model)
        self.assertEqual(res["nearest_bucket"], "neo_citania")
        self.assertAlmostEqual(res["mean_min_rgb_distance"], 0.0, places=3)
        self.assertFalse(res["is_palette_drift"])

    def test_palette_copper_gold(self) -> None:
        frame = _make_solid_frame((0xB8, 0x73, 0x33))  # #B87333
        res = preqc.analyze_frames_palette([frame], self.palette_model)
        self.assertEqual(res["nearest_bucket"], "copper_gold_accents")
        self.assertAlmostEqual(res["mean_min_rgb_distance"], 0.0, places=3)
        self.assertFalse(res["is_palette_drift"])

    def test_palette_cascade_indigo(self) -> None:
        frame = _make_solid_frame((0x4B, 0x00, 0x82))  # #4B0082
        res = preqc.analyze_frames_palette([frame], self.palette_model)
        self.assertEqual(res["nearest_bucket"], "cascade")
        self.assertAlmostEqual(res["mean_min_rgb_distance"], 0.0, places=3)
        self.assertFalse(res["is_palette_drift"])

    def test_palette_neon_green_drift(self) -> None:
        for rgb in ((0x00, 0xFF, 0x00), (0x39, 0xFF, 0x14)):
            frame = _make_solid_frame(rgb)
            res = preqc.analyze_frames_palette([frame], self.palette_model)
            self.assertTrue(res["is_palette_drift"], f"Expected PALETTE_DRIFT for RGB {rgb}")
            self.assertGreater(res["mean_min_rgb_distance"], 180.0)

    def test_palette_partial_neon_green_drift_caught_by_p90(self) -> None:
        # 80% dark atmosphere + 20% neon green banner triggers p90 drift
        frame = _make_solid_frame((0x00, 0x00, 0x00))
        frame[:18, :, :] = (0x00, 0xFF, 0x00)
        res = preqc.analyze_frames_palette([frame], self.palette_model)
        self.assertTrue(res["is_palette_drift"])
        self.assertGreater(res["p90_min_rgb_distance"], 180.0)

    def test_black_frame_detection(self) -> None:
        black = _make_solid_frame((0, 0, 0))
        res = preqc.analyze_frames_luma_and_motion([black], is_video=False)
        self.assertTrue(res["is_black_frame"])
        self.assertEqual(res["black_frame_indices"], [0])
        self.assertEqual(res["luma_mean"], 0.0)

    def test_dark_chiaroscuro_not_false_positive_black_frame(self) -> None:
        # Dark atmospheric frame with a copper-gold rim highlight strip
        frame = _make_solid_frame((14, 10, 18))
        frame[20:70, 60:110, :] = (184, 115, 51)
        res = preqc.analyze_frames_luma_and_motion([frame], is_video=False)
        self.assertFalse(res["is_black_frame"])
        self.assertGreater(res["luma_std"], 20.0)

    def test_frozen_vs_moving_video_frames(self) -> None:
        f1 = _make_solid_frame((0x70, 0x80, 0x90))
        frozen = preqc.analyze_frames_luma_and_motion([f1, f1.copy(), f1.copy()], is_video=True)
        self.assertTrue(frozen["is_frozen_frame"])
        self.assertEqual(frozen["frame_diff_mean"], 0.0)

        f2 = f1.copy()
        f2[10:80, 20:140, :] = (0xB8, 0x73, 0x33)
        f3 = f1.copy()
        f3[10:80, 20:140, :] = (0x4B, 0x00, 0x82)
        moving = preqc.analyze_frames_luma_and_motion([f1, f2, f3], is_video=True)
        self.assertFalse(moving["is_frozen_frame"])
        self.assertGreater(moving["frame_diff_mean"], 10.0)

    def test_aspect_ratio_classification(self) -> None:
        self.assertEqual(preqc.classify_aspect_ratio(1280, 720)[0], "ASPECT_16_9")
        self.assertEqual(preqc.classify_aspect_ratio(848, 480)[0], "ASPECT_16_9")
        self.assertEqual(preqc.classify_aspect_ratio(1080, 1920)[0], "ASPECT_9_16")
        self.assertEqual(preqc.classify_aspect_ratio(1912, 800)[0], "ASPECT_2_39")
        self.assertEqual(preqc.classify_aspect_ratio(640, 480)[0], "ASPECT_DRIFT")
        self.assertEqual(preqc.classify_aspect_ratio(512, 512)[0], "ASPECT_DRIFT")


class TestEndToEndMediaScanner(unittest.TestCase):
    """End-to-end ffprobe + ffmpeg + numpy tests using synthetic temp fixtures."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmpdir_obj = tempfile.TemporaryDirectory(prefix="preqc_test_")
        cls.tmpdir = Path(cls.tmpdir_obj.name)
        cls.world_tokens = preqc.load_world_tokens(REAL_WORLD_TOKENS)
        cls.palette_model = preqc.build_palette_model(cls.world_tokens)

        # Synthetic test media (pure lavfi test signals, never AI generation)
        cls.img_steel = cls.tmpdir / "FC-S01-01.png"
        _write_synthetic_image(cls.img_steel, color="0x708090", size="320x180")

        cls.img_copper = cls.tmpdir / "FC-S01-02.png"
        _write_synthetic_image(cls.img_copper, color="0xB87333", size="320x180")

        cls.img_indigo = cls.tmpdir / "FC-S01-03.png"
        _write_synthetic_image(cls.img_indigo, color="0x4B0082", size="180x320")

        cls.img_neon_drift = cls.tmpdir / "FC-S01-04.png"
        _write_synthetic_image(cls.img_neon_drift, color="0x00FF00", size="320x180")

        cls.img_black = cls.tmpdir / "FC-S01-05.png"
        _write_synthetic_image(cls.img_black, color="0x000000", size="320x180")

        cls.img_aspect_4_3 = cls.tmpdir / "FC-S01-06.png"
        _write_synthetic_image(cls.img_aspect_4_3, color="0x708090", size="320x240")

        cls.img_anamorphic = cls.tmpdir / "FC-S01-07.png"
        _write_synthetic_image(cls.img_anamorphic, color="0x4682B4", size="478x200")

        cls.vid_muted_moving = cls.tmpdir / "FC-S02-01.mp4"
        _write_synthetic_video(
            cls.vid_muted_moving,
            video_source="testsrc2=size=320x180:rate=12:duration=1.5",
            with_audio=False,
        )

        cls.vid_audio_frozen = cls.tmpdir / "FC-S02-02.mp4"
        _write_synthetic_video(
            cls.vid_audio_frozen,
            video_source="color=c=0x708090:s=320x180:r=12:d=1.5",
            with_audio=True,
        )

        cls.vid_black_4_3_audio = cls.tmpdir / "FC-S02-03.mp4"
        _write_synthetic_video(
            cls.vid_black_4_3_audio,
            video_source="color=c=0x000000:s=320x240:r=12:d=1.5",
            with_audio=True,
        )

        cls.corrupt_mp4 = cls.tmpdir / "FC-S02-99.mp4"
        cls.corrupt_mp4.write_bytes(b"not a valid mp4 stream")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmpdir_obj.cleanup()

    def test_scan_palette_buckets_and_neon_drift_end_to_end(self) -> None:
        r_steel = preqc.scan_media_asset(self.img_steel, self.palette_model)
        self.assertIn("ASPECT_16_9", r_steel["advisory_badges"])
        self.assertIn("PALETTE_OK", r_steel["advisory_badges"])
        self.assertEqual(r_steel["metrics"]["palette"]["nearest_bucket"], "neo_citania")
        self.assertEqual(r_steel["advisory_score"], 100)

        r_copper = preqc.scan_media_asset(self.img_copper, self.palette_model)
        self.assertIn("PALETTE_OK", r_copper["advisory_badges"])
        self.assertEqual(r_copper["metrics"]["palette"]["nearest_bucket"], "copper_gold_accents")

        r_indigo = preqc.scan_media_asset(self.img_indigo, self.palette_model)
        self.assertIn("ASPECT_9_16", r_indigo["advisory_badges"])
        self.assertIn("PALETTE_OK", r_indigo["advisory_badges"])
        self.assertEqual(r_indigo["metrics"]["palette"]["nearest_bucket"], "cascade")

        r_neon = preqc.scan_media_asset(self.img_neon_drift, self.palette_model)
        self.assertIn("PALETTE_DRIFT", r_neon["advisory_badges"])
        self.assertNotIn("PALETTE_OK", r_neon["advisory_badges"])
        self.assertEqual(r_neon["advisory_status"], "ADVISORY_WARNING")
        self.assertEqual(r_neon["advisory_score"], 75)

    def test_scan_black_frame_and_aspect_drift_end_to_end(self) -> None:
        r_black = preqc.scan_media_asset(self.img_black, self.palette_model)
        self.assertIn("BLACK_FRAME", r_black["advisory_badges"])
        self.assertNotIn("LUMA_OK", r_black["advisory_badges"])
        self.assertEqual(r_black["advisory_score"], 55)

        r_43 = preqc.scan_media_asset(self.img_aspect_4_3, self.palette_model)
        self.assertIn("ASPECT_DRIFT", r_43["advisory_badges"])
        self.assertEqual(r_43["advisory_score"], 75)

        r_239 = preqc.scan_media_asset(self.img_anamorphic, self.palette_model)
        self.assertIn("ASPECT_2_39", r_239["advisory_badges"])
        self.assertEqual(r_239["advisory_score"], 100)

    def test_scan_muted_vs_audio_and_frozen_vs_moving_video(self) -> None:
        r_muted = preqc.scan_media_asset(self.vid_muted_moving, self.palette_model)
        self.assertIn("MUTED_OK", r_muted["advisory_badges"])
        self.assertNotIn("AUDIO_DETECTED", r_muted["advisory_badges"])
        self.assertIn("MOTION_OK", r_muted["advisory_badges"])
        self.assertNotIn("FROZEN_FRAME", r_muted["advisory_badges"])
        self.assertFalse(r_muted["metrics"]["has_audio_stream"])

        r_audio = preqc.scan_media_asset(self.vid_audio_frozen, self.palette_model)
        self.assertIn("AUDIO_DETECTED", r_audio["advisory_badges"])
        self.assertNotIn("MUTED_OK", r_audio["advisory_badges"])
        self.assertIn("FROZEN_FRAME", r_audio["advisory_badges"])
        self.assertTrue(r_audio["metrics"]["has_audio_stream"])
        self.assertEqual(r_audio["advisory_score"], 55)  # 100 - 15 (audio) - 30 (frozen)

        r_multi = preqc.scan_media_asset(self.vid_black_4_3_audio, self.palette_model)
        for expected in ("ASPECT_DRIFT", "AUDIO_DETECTED", "BLACK_FRAME", "FROZEN_FRAME"):
            self.assertIn(expected, r_multi["advisory_badges"])
        self.assertEqual(r_multi["advisory_score"], 0)

    def test_graceful_fallback_missing_and_corrupt_media(self) -> None:
        missing = self.tmpdir / "DOES_NOT_EXIST.mp4"
        r_missing = preqc.scan_media_asset(missing, self.palette_model)
        self.assertFalse(r_missing["exists"])
        self.assertEqual(r_missing["advisory_status"], "MISSING")
        self.assertEqual(r_missing["advisory_badges"], ["MISSING_MEDIA"])
        self.assertEqual(r_missing["advisory_score"], 0)
        self.assertTrue(r_missing["advisory_only"])

        r_corrupt = preqc.scan_media_asset(self.corrupt_mp4, self.palette_model)
        self.assertEqual(r_corrupt["advisory_status"], "ERROR")
        self.assertEqual(r_corrupt["advisory_badges"], ["PROBE_ERROR"])
        self.assertEqual(r_corrupt["advisory_score"], 0)

    def test_non_destructive_preservation_of_human_verdicts(self) -> None:
        """Pre-QC MUST NEVER overwrite PASS / PASS_WITH_NOTES / FAIL or keeper."""
        human_manifest: dict[str, Any] = {
            "schema_version": "1.0.0",
            "manifest_id": "qc_test_001",
            "reviewer": "Director Neural",
            "summary": {
                "total": 3,
                "pass": 1,
                "pass_with_notes": 1,
                "fail": 1,
                "unreviewed": 0,
                "keepers": 2,
            },
            "assets": [
                {
                    "id": "FC-S02-03.mp4",
                    "filename": "FC-S02-03.mp4",
                    "rel_path": "FC-S02-03.mp4",
                    "status": "PASS",
                    "verdict": "PASS",
                    "keeper": True,
                    "notes": "Human approved deliberate fade-to-black beat.",
                    "reviewer": "Director Neural",
                    "updated_at": "2026-12-21T09:00:00Z",
                },
                {
                    "id": "FC-S01-04.png",
                    "filename": "FC-S01-04.png",
                    "rel_path": "FC-S01-04.png",
                    "status": "PASS_WITH_NOTES",
                    "verdict": "PASS_WITH_NOTES",
                    "keeper": True,
                    "notes": "Re-grade neon spill in post.",
                    "reviewer": "Nico",
                    "updated_at": "2026-12-21T09:05:00Z",
                },
                {
                    "id": "FC-S01-01.png",
                    "filename": "FC-S01-01.png",
                    "rel_path": "FC-S01-01.png",
                    "status": "FAIL",
                    "verdict": "FAIL",
                    "keeper": False,
                    "notes": "Scar on wrong cheek (human reject despite clean pixels).",
                    "reviewer": "Director Neural",
                    "updated_at": "2026-12-21T09:10:00Z",
                },
            ],
        }
        snapshot_before = copy.deepcopy(human_manifest)

        scan_report = preqc.scan_film_directory(
            self.tmpdir,
            REAL_WORLD_TOKENS,
            qc_manifest=human_manifest,
        )
        merged = preqc.attach_advisory_to_qc_manifest(human_manifest, scan_report)

        # Original dict was NEVER mutated
        self.assertEqual(human_manifest, snapshot_before)
        # Human summary counts are preserved untouched
        self.assertEqual(merged["summary"], snapshot_before["summary"])

        # Asset 0: severe Pre-QC drift (score 0) MUST NOT overwrite human PASS / keeper=True
        a0 = merged["assets"][0]
        self.assertEqual(a0["status"], "PASS")
        self.assertEqual(a0["verdict"], "PASS")
        self.assertTrue(a0["keeper"])
        self.assertEqual(a0["notes"], "Human approved deliberate fade-to-black beat.")
        self.assertEqual(a0["reviewer"], "Director Neural")
        self.assertEqual(a0["preqc_advisory"]["advisory_score"], 0)
        self.assertTrue(a0["preqc_advisory"]["advisory_only"])
        self.assertIn("BLACK_FRAME", a0["preqc_advisory"]["advisory_badges"])

        # Asset 1: PALETTE_DRIFT MUST NOT overwrite PASS_WITH_NOTES
        a1 = merged["assets"][1]
        self.assertEqual(a1["status"], "PASS_WITH_NOTES")
        self.assertEqual(a1["verdict"], "PASS_WITH_NOTES")
        self.assertIn("PALETTE_DRIFT", a1["preqc_advisory"]["advisory_badges"])

        # Asset 2: Clean Pre-QC (score 100) MUST NOT promote human FAIL to PASS
        a2 = merged["assets"][2]
        self.assertEqual(a2["status"], "FAIL")
        self.assertEqual(a2["verdict"], "FAIL")
        self.assertFalse(a2["keeper"])
        self.assertEqual(a2["preqc_advisory"]["advisory_score"], 100)

    def test_cli_scan_limit_strict_and_json_export(self) -> None:
        out_json = self.tmpdir / "scan_out.json"
        rc = preqc.main([
            "scan",
            "--film-dir", str(self.tmpdir),
            "--world-tokens", str(REAL_WORLD_TOKENS),
            "--limit", "2",
            "--out-json", str(out_json),
            "--strict",
        ])
        # First 2 sorted files are FC-S01-01.png (steel 16:9) and FC-S01-02.png (copper 16:9) -> both clean!
        self.assertEqual(rc, 0)
        payload = json.loads(out_json.read_text(encoding="utf-8"))
        self.assertEqual(payload["summary"]["total_scanned"], 2)
        self.assertEqual(payload["summary"]["ok"], 2)

        # Full directory includes neon drift / black frame / 4:3 / corrupt -> --strict returns 1
        rc_strict = preqc.main([
            "scan",
            "--film-dir", str(self.tmpdir),
            "--world-tokens", str(REAL_WORLD_TOKENS),
            "--strict",
        ])
        self.assertEqual(rc_strict, 1)

    def test_symlink_refusal_and_path_traversal_guard(self) -> None:
        """Enforce O_NOFOLLOW/symlink refusal on CLI paths and guard weird/traversal filenames."""
        with tempfile.TemporaryDirectory(prefix="preqc_sym_") as tmp:
            root = Path(tmp)
            target_file = root / "target_sentinel.txt"
            target_file.write_text("DO_NOT_OVERWRITE", encoding="utf-8")

            sym_out_json = root / "out_link.json"
            sym_out_json.symlink_to(target_file)
            sym_out_md = root / "out_link.md"
            sym_out_md.symlink_to(target_file)
            sym_tokens = root / "WORLD_TOKENS_link.json"
            sym_tokens.symlink_to(REAL_WORLD_TOKENS)
            sym_film = root / "FILM_link"
            sym_film.symlink_to(REAL_FILM_DIR)

            # Symlink inputs/outputs refused with CLI exit code 2
            self.assertEqual(
                preqc.main(["scan", "--film-dir", str(sym_film), "--world-tokens", str(REAL_WORLD_TOKENS)]),
                2,
            )
            self.assertEqual(
                preqc.main(["scan", "--film-dir", str(self.tmpdir), "--world-tokens", str(sym_tokens)]),
                2,
            )
            self.assertEqual(
                preqc.main([
                    "scan", "--film-dir", str(self.tmpdir),
                    "--world-tokens", str(REAL_WORLD_TOKENS),
                    "--limit", "1", "--out-json", str(sym_out_json),
                ]),
                2,
            )
            self.assertEqual(
                preqc.main([
                    "lineage", "--film-dir", str(REAL_FILM_DIR),
                    "--world-tokens", str(REAL_WORLD_TOKENS),
                    "--out-md", str(sym_out_md),
                ]),
                2,
            )
            self.assertEqual(target_file.read_text(encoding="utf-8"), "DO_NOT_OVERWRITE")

            # Weird leading-dash filename works safely via resolved path; '..' traversal is refused
            dash_img = root / "-weird-dash.png"
            _write_synthetic_image(dash_img, color="0x708090", size="320x180")
            r_dash = preqc.scan_media_asset(dash_img, self.palette_model, root_dir=root)
            self.assertEqual(r_dash["advisory_status"], "OK")
            with self.assertRaises(ValueError):
                preqc._validate_and_resolve_media_path(root / ".." / dash_img.name, root_dir=root)

    def test_subprocess_timeout_graceful_probe_error(self) -> None:
        """Subprocess timeout on ffprobe/ffmpeg degrades gracefully to PROBE_ERROR with bounded timeout."""
        seen_timeouts: list[float] = []

        def _fake_timeout_run(*args: Any, **kwargs: Any) -> Any:
            seen_timeouts.append(kwargs.get("timeout"))
            raise subprocess.TimeoutExpired(cmd=args[0], timeout=kwargs.get("timeout", 1.0))

        with mock.patch.object(preqc.subprocess, "run", side_effect=_fake_timeout_run):
            res_probe = preqc.scan_media_asset(self.img_steel, self.palette_model, timeout_s=2.5)
        self.assertEqual(res_probe["advisory_status"], "ERROR")
        self.assertEqual(res_probe["advisory_badges"], ["PROBE_ERROR"])
        self.assertEqual(res_probe["advisory_score"], 0)
        self.assertIn("timed out", res_probe["error"].lower())
        self.assertEqual(seen_timeouts, [2.5])

        # Also verify ffmpeg frame-extraction timeout degrades to PROBE_ERROR
        seen_timeouts.clear()
        fake_probe = {
            "width": 320, "height": 180, "sample_aspect_ratio": "1:1",
            "display_aspect_ratio": "16:9", "video_codec": "png", "pix_fmt": "rgb24",
            "duration_s": None, "has_audio_stream": False, "audio_stream_count": 0,
            "audio_codecs": [],
        }
        with mock.patch.object(preqc, "probe_media", return_value=fake_probe), \
             mock.patch.object(preqc.subprocess, "run", side_effect=_fake_timeout_run):
            res_ffmpeg = preqc.scan_media_asset(self.img_steel, self.palette_model, timeout_s=1.25)
        self.assertEqual(res_ffmpeg["advisory_status"], "ERROR")
        self.assertEqual(res_ffmpeg["advisory_badges"], ["PROBE_ERROR"])
        self.assertEqual(seen_timeouts, [1.25])


class TestChapterToShotLineageGraph(unittest.TestCase):
    """Tests for Chapter-to-Shot Lineage Graph & Canon v7.1 enforcement."""

    def _build_minimal_film_fixture(
        self,
        root: Path,
        *,
        recipes_override: dict[str, Any] | None = None,
        shot_note_override: str | None = None,
    ) -> Path:
        film = root / "FILM"
        (film / "plans").mkdir(parents=True)
        (film / "scenes").mkdir(parents=True)
        (film / "renders" / "FC-S01").mkdir(parents=True)
        (film / "locks").mkdir(parents=True)
        (film / "locks" / "locations").mkdir(parents=True)

        # Minimal valid WORLD_TOKENS
        tokens = {
            "version": 1,
            "palette": {
                "neo_citania": ["#708090", "#C0C0C0"],
                "copper_gold_accents": ["#B87333"],
                "cascade": ["#4B0082"],
                "atmosphere": ["#000000"],
            },
            "characters": {
                "mileo_chen": {
                    "id": "mileo_chen",
                    "display_name": "Mileo Chen",
                    "lock_sheet": "locks/LOCK_SHEET_MILEO_CHEN.md",
                    "lock_sheet_id": "LOCK_SHEET_MILEO_CHEN",
                    "reference_images": [],
                },
                "kora_vega": {
                    "id": "kora_vega",
                    "display_name": "Kora Vega",
                    "lock_sheet": "locks/LOCK_SHEET_KORA_VEGA.md",
                    "lock_sheet_id": "LOCK_SHEET_KORA_VEGA",
                    "reference_images": [],
                },
            },
            "locations": {
                "underbelly_alley": {
                    "id": "underbelly_alley",
                    "lock": "locks/locations/UNDERBELLY_ALLEY.md",
                    "palette_hex": ["#708090", "#000000"],
                    "aliases": ["Sector 17 alley"],
                },
            },
        }
        (film / "WORLD_TOKENS.json").write_text(json.dumps(tokens), encoding="utf-8")
        (film / "locks/LOCK_SHEET_MILEO_CHEN.md").write_text("# Mileo\n", encoding="utf-8")
        (film / "locks/LOCK_SHEET_KORA_VEGA.md").write_text("# Kora Vega (partner)\n", encoding="utf-8")
        (film / "locks/locations/UNDERBELLY_ALLEY.md").write_text("# Alley\n", encoding="utf-8")

        scene = {
            "scene_id": "FC-S01",
            "title": "Sector 17 Link Cut",
            "chapter": "Cap.1",
            "shots": [
                {
                    "id": "FC-S01-01",
                    "characters": ["Mileo Chen", "Kora Vega"],
                    "location": "Sector 17 alley night",
                    "action": shot_note_override or "Mileo and his partner Kora Vega cut the Link.",
                },
                {
                    "id": "FC-S01-02",
                    "characters": ["Mileo Chen"],
                    "location": "Sector 17 alley",
                    "action": "Coil wakes on left wrist.",
                },
            ],
        }
        (film / "scenes/FC-S01.json").write_text(json.dumps(scene), encoding="utf-8")
        (film / "renders/FC-S01/FC-S01-01.mp4").write_bytes(b"stub-mp4")
        (film / "renders/FC-S01/FC-S01-02.png").write_bytes(b"stub-png")

        recipes = recipes_override or {
            "schema_version": "1.0.0",
            "canon_version": "v7.1",
            "book_summary": "Fractured Code — 15 chapters + epilogue; 2027.",
            "recipes": [
                {
                    "reel_id": "FC-R01-test",
                    "scene": "FC-S01",
                    "shot": "FC-S01-01",
                    "media_type": "video",
                    "audio_mode": "muted",
                    "beats": [{"start": 0.1, "end": 2.0, "text": "Kora Vega is Mileo's partner."}],
                },
                {
                    "reel_id": "FC-R02-test",
                    "scene": "FC-S01",
                    "shot": "FC-S01-02",
                    "media_type": "image",
                    "audio_mode": "bed",
                    "beats": [{"start": 0.1, "end": 2.0, "text": "15 chapters + epilogue."}],
                },
            ],
        }
        (film / "plans/REEL_RECIPES_Q1_2027.json").write_text(
            json.dumps(recipes), encoding="utf-8"
        )
        return film

    def test_real_film_lineage_integrity_and_exports(self) -> None:
        with tempfile.TemporaryDirectory(prefix="preqc_lin_real_") as tmp:
            out_json = Path(tmp) / "lineage.json"
            out_md = Path(tmp) / "lineage.md"
            rc = preqc.main([
                "lineage",
                "--film-dir", str(REAL_FILM_DIR),
                "--world-tokens", str(REAL_WORLD_TOKENS),
                "--out-json", str(out_json),
                "--out-md", str(out_md),
                "--strict",
            ])
            self.assertEqual(rc, 0)
            graph = json.loads(out_json.read_text(encoding="utf-8"))
            md = out_md.read_text(encoding="utf-8")

            self.assertEqual(graph["summary"]["status"], "PASS")
            self.assertTrue(graph["canon_checks"]["kora_vega_partner"])
            self.assertTrue(graph["canon_checks"]["chapter_count_15_plus_epilogue"])
            self.assertTrue(graph["canon_checks"]["zero_orphan_recipe_shots"])
            self.assertTrue(graph["canon_checks"]["zero_duplicate_recipe_shots"])
            self.assertEqual(graph["summary"]["canon_chapters_total"], 15)
            self.assertTrue(graph["summary"]["canon_has_epilogue"])
            self.assertEqual(graph["summary"]["reels_total"], 12)
            self.assertEqual(graph["summary"]["orphan_recipe_shots"], 0)
            self.assertEqual(graph["summary"]["duplicate_recipe_shots"], 0)
            self.assertIn("```mermaid\nflowchart LR", md)
            self.assertIn("Kora Vega — partner", md)
            self.assertNotIn("| `—` |", md)  # All 12 reel locations resolved

    def test_lineage_catches_orphan_recipe_shot(self) -> None:
        with tempfile.TemporaryDirectory(prefix="preqc_lin_orphan_") as tmp:
            recipes = {
                "schema_version": "1.0.0",
                "canon_version": "v7.1",
                "book_summary": "Fractured Code — 15 chapters + epilogue.",
                "recipes": [
                    {
                        "reel_id": "FC-R99-orphan",
                        "scene": "FC-S01",
                        "shot": "FC-S01-99",
                        "media_type": "video",
                        "audio_mode": "muted",
                        "beats": [],
                    },
                ],
            }
            film = self._build_minimal_film_fixture(Path(tmp), recipes_override=recipes)
            graph = preqc.build_lineage_graph(film)
            self.assertEqual(graph["summary"]["status"], "FAIL")
            self.assertFalse(graph["canon_checks"]["zero_orphan_recipe_shots"])
            self.assertEqual(graph["summary"]["orphan_recipe_shots"], 1)
            codes = [v["code"] for v in graph["violations"]]
            self.assertIn("ORPHAN_RECIPE_SHOT", codes)
            rc = preqc.main(["lineage", "--film-dir", str(film)])
            self.assertEqual(rc, 1)

    def test_lineage_catches_duplicate_recipe_shot(self) -> None:
        with tempfile.TemporaryDirectory(prefix="preqc_lin_dup_") as tmp:
            recipes = {
                "schema_version": "1.0.0",
                "canon_version": "v7.1",
                "book_summary": "Fractured Code — 15 chapters + epilogue.",
                "recipes": [
                    {
                        "reel_id": "FC-R01-first",
                        "scene": "FC-S01",
                        "shot": "FC-S01-01",
                        "media_type": "video",
                        "audio_mode": "muted",
                        "beats": [],
                    },
                    {
                        "reel_id": "FC-R02-duplicate",
                        "scene": "FC-S01",
                        "shot": "FC-S01-01",
                        "media_type": "video",
                        "audio_mode": "muted",
                        "beats": [],
                    },
                ],
            }
            film = self._build_minimal_film_fixture(Path(tmp), recipes_override=recipes)
            graph = preqc.build_lineage_graph(film)
            self.assertEqual(graph["summary"]["status"], "FAIL")
            self.assertFalse(graph["canon_checks"]["zero_duplicate_recipe_shots"])
            self.assertEqual(graph["summary"]["duplicate_recipe_shots"], 1)
            codes = [v["code"] for v in graph["violations"]]
            self.assertIn("DUPLICATE_RECIPE_SHOT", codes)

    def test_lineage_catches_kora_sister_and_chapter_count_drift(self) -> None:
        with tempfile.TemporaryDirectory(prefix="preqc_lin_canon_") as tmp:
            recipes = {
                "schema_version": "1.0.0",
                "canon_version": "v7.1",
                "book_summary": "Fractured Code — 16 chapters.",
                "recipes": [
                    {
                        "reel_id": "FC-R01-drift",
                        "scene": "FC-S01",
                        "shot": "FC-S01-01",
                        "media_type": "video",
                        "audio_mode": "muted",
                        "beats": [{"start": 0.1, "end": 2.0, "text": "Kora Vega is Mileo's sister."}],
                    },
                ],
            }
            film = self._build_minimal_film_fixture(Path(tmp), recipes_override=recipes)
            graph = preqc.build_lineage_graph(film)
            self.assertEqual(graph["summary"]["status"], "FAIL")
            self.assertFalse(graph["canon_checks"]["kora_vega_partner"])
            self.assertFalse(graph["canon_checks"]["chapter_count_15_plus_epilogue"])
            codes = {v["code"] for v in graph["violations"]}
            self.assertIn("CANON_KORA_RELATION_DRIFT", codes)
            self.assertIn("CANON_CHAPTER_COUNT_MISMATCH", codes)

    def test_lineage_catches_unicode_zero_width_and_nfc_canon_drift(self) -> None:
        """Unicode NFC normalization + zero-width stripping catches obfuscated Canon v7.1 drift."""
        self.assertEqual(preqc.normalize_canon_text("Kora\u200b Veg\u0061\u200d e\u0301"), "Kora Vega \u00e9")
        with tempfile.TemporaryDirectory(prefix="preqc_lin_zw_") as tmp:
            recipes = {
                "schema_version": "1.0.0",
                "canon_version": "v7.\u200b1",
                "book_summary": "Fractured Code — 1\u200b6 chap\u200cters.",
                "recipes": [
                    {
                        "reel_id": "FC-R01-zw-drift",
                        "scene": "FC-S01",
                        "shot": "FC-S01-01",
                        "media_type": "video",
                        "audio_mode": "muted",
                        "beats": [
                            {"start": 0.1, "end": 2.0, "text": "Kora\u200b Vega is Mileo\u2019s sis\u200cter."},
                        ],
                    },
                ],
            }
            film = self._build_minimal_film_fixture(
                Path(tmp),
                recipes_override=recipes,
                shot_note_override="Kora\ufeff Vega is not Mileo\u2019s sis\u200bter; she is his partner.",
            )
            graph = preqc.build_lineage_graph(film)
            self.assertEqual(graph["summary"]["status"], "FAIL")
            self.assertFalse(graph["canon_checks"]["kora_vega_partner"])
            self.assertFalse(graph["canon_checks"]["chapter_count_15_plus_epilogue"])
            codes = {v["code"] for v in graph["violations"]}
            self.assertIn("CANON_KORA_RELATION_DRIFT", codes)
            self.assertIn("CANON_CHAPTER_COUNT_MISMATCH", codes)
            self.assertNotIn("CANON_VERSION_MISMATCH", codes)
            # Only the recipe drift triggers Kora violation, NOT the negated storyboard line
            kora_sources = [v["source"] for v in graph["violations"] if v["code"] == "CANON_KORA_RELATION_DRIFT"]
            self.assertEqual(kora_sources, ["REEL_RECIPES_Q1_2027.json:FC-R01-zw-drift"])

    def test_unified_pipeline_entrypoint_preqc(self) -> None:
        rc = pipeline_cli.main(["preqc", "--version"])
        self.assertEqual(rc, 0)


class TestReviewSheetBoard(unittest.TestCase):
    """Offline tests for the `review-sheet` dark-theme HTML Visual-QC Review Board."""

    def _build_review_fixture(
        self,
        root: Path,
        *,
        shot1_notes: str = "Clean establishing beat.",
        shot1_action: str = "Mileo and his partner Kora Vega cut the Link.",
        with_drift_video: bool = False,
    ) -> Path:
        film = root / "FILM"
        (film / "plans").mkdir(parents=True)
        (film / "scenes").mkdir(parents=True)
        (film / "renders" / "FC-S01").mkdir(parents=True)
        (film / "locks" / "locations").mkdir(parents=True)

        tokens = {
            "version": 1,
            "palette": {
                "neo_citania": ["#708090", "#C0C0C0"],
                "copper_gold_accents": ["#B87333", "#FFD700"],
                "cascade": ["#4B0082", "#0080FF"],
                "atmosphere": ["#000000"],
            },
            "characters": {
                "mileo_chen": {
                    "id": "mileo_chen",
                    "display_name": "Mileo Chen",
                    "lock_sheet": "locks/LOCK_SHEET_MILEO_CHEN.md",
                    "lock_sheet_id": "LOCK_SHEET_MILEO_CHEN",
                    "reference_images": [],
                },
                "kora_vega": {
                    "id": "kora_vega",
                    "display_name": "Kora Vega",
                    "lock_sheet": "locks/LOCK_SHEET_KORA_VEGA.md",
                    "lock_sheet_id": "LOCK_SHEET_KORA_VEGA",
                    "reference_images": [],
                },
            },
            "locations": {
                "underbelly_alley": {
                    "id": "underbelly_alley",
                    "lock": "locks/locations/UNDERBELLY_ALLEY.md",
                    "palette_hex": ["#708090", "#B87333"],
                    "aliases": ["Sector 17 alley"],
                },
            },
        }
        (film / "WORLD_TOKENS.json").write_text(json.dumps(tokens), encoding="utf-8")
        (film / "locks/LOCK_SHEET_MILEO_CHEN.md").write_text("# Mileo\n", encoding="utf-8")
        (film / "locks/LOCK_SHEET_KORA_VEGA.md").write_text("# Kora Vega (partner)\n", encoding="utf-8")
        (film / "locks/locations/UNDERBELLY_ALLEY.md").write_text("# Alley\n", encoding="utf-8")

        scene = {
            "scene_id": "FC-S01",
            "title": "Sector 17 Link Cut",
            "chapter": "Cap.1",
            "shots": [
                {
                    "id": "FC-S01-01",
                    "characters": ["Mileo Chen", "Kora Vega"],
                    "location": "Sector 17 alley",
                    "action": shot1_action,
                    "notes": shot1_notes,
                },
                {
                    "id": "FC-S01-02",
                    "characters": ["Mileo Chen"],
                    "location": "Sector 17 alley",
                    "action": "Copper-gold pulse wakes on left wrist.",
                },
            ],
        }
        (film / "scenes/FC-S01.json").write_text(json.dumps(scene), encoding="utf-8")

        _write_synthetic_image(
            film / "renders/FC-S01/FC-S01-01.png", color="0x708090", size="320x180"
        )
        if with_drift_video:
            _write_synthetic_video(
                film / "renders/FC-S01/FC-S01-02.mp4",
                video_source="color=c=0x000000:s=320x240:r=12:d=1.2",
                with_audio=True,
                duration_s=1.2,
            )
            r2_media_type = "video"
        else:
            _write_synthetic_image(
                film / "renders/FC-S01/FC-S01-02.png", color="0xB87333", size="320x180"
            )
            r2_media_type = "image"

        recipes = {
            "schema_version": "1.0.0",
            "canon_version": "v7.1",
            "book_summary": "Fractured Code — 15 chapters + epilogue; 2027.",
            "recipes": [
                {
                    "reel_id": "FC-R01-sector17-test",
                    "scene": "FC-S01",
                    "shot": "FC-S01-01",
                    "media_type": "image",
                    "audio_mode": "muted",
                    "beats": [{"start": 0.1, "end": 2.0, "text": "Kora Vega is Mileo's partner."}],
                },
                {
                    "reel_id": "FC-R02-copper-test",
                    "scene": "FC-S01",
                    "shot": "FC-S01-02",
                    "media_type": r2_media_type,
                    "audio_mode": "muted",
                    "beats": [{"start": 0.1, "end": 2.0, "text": "15 chapters + epilogue."}],
                },
            ],
        }
        (film / "plans/REEL_RECIPES_Q1_2027.json").write_text(
            json.dumps(recipes), encoding="utf-8"
        )
        return film

    def test_review_sheet_html_generation_and_kpi_rendering(self) -> None:
        board_data = preqc.build_review_sheet_data(
            REAL_FILM_DIR,
            world_tokens_path=REAL_WORLD_TOKENS,
            limit=6,
        )
        html_doc = preqc.render_review_sheet_html(board_data)

        self.assertIn("<!DOCTYPE html>", html_doc)
        self.assertIn("Made with AI", html_doc)
        self.assertIn("Advisory Only — Human QC Verdict Preserved", html_doc)
        # Summary KPI values
        self.assertEqual(board_data["scan_summary"]["total_scanned"], 6)
        self.assertIn('<div class="kpi-label">Assets Scanned</div>', html_doc)
        self.assertIn(f'<div class="kpi-value">{board_data["scan_summary"]["mean_advisory_score"]}</div>', html_doc)
        self.assertIn('<div class="kpi-label">Verified Reel Recipes</div>', html_doc)
        # WORLD_TOKENS hex palette swatches (Neo-Citania steel, copper-gold, Cascade indigo)
        for swatch in ("#708090", "#B87333", "#4B0082", "Neo-Citania Steel", "Copper-Gold Accents", "Cascade Indigo"):
            self.assertIn(swatch, html_doc)
        # Core filterable badge chips
        for chip in ("ALL", "PALETTE_OK", "AUDIO_DETECTED", "BLACK_FRAME", "ASPECT_DRIFT"):
            self.assertIn(f'data-filter-badge="{chip}"', html_doc)
        # All 12 verified reel recipes FC-R01..FC-R12 paired with lineage & badges
        self.assertEqual(len(board_data["reel_cards"]), 12)
        for idx in range(1, 13):
            self.assertIn(f"FC-R{idx:02d}-", html_doc)
        self.assertTrue(board_data["reel_cards"][0]["scanned"])
        self.assertIn("AUDIO_DETECTED", board_data["reel_cards"][0]["advisory_badges"])
        self.assertIn("PALETTE_OK", board_data["reel_cards"][0]["advisory_badges"])

    def test_review_sheet_xss_and_script_escaping_on_untrusted_shot_notes(self) -> None:
        payload = '</script><script>alert(1)</script><img src=x onerror="pwn(\'x\')"> & "q"\u2028\'s\'\u2029end'
        # Direct helper verification
        esc_html = preqc.escape_html_text(payload)
        self.assertNotIn("<", esc_html)
        self.assertNotIn(">", esc_html)
        self.assertNotIn("\u2028", esc_html)
        self.assertNotIn("\u2029", esc_html)
        self.assertIn("&lt;/script&gt;", esc_html)
        self.assertIn("&amp;", esc_html)
        self.assertIn("&quot;", esc_html)
        self.assertIn("&#x27;", esc_html)
        self.assertIn("&#x2028;", esc_html)
        self.assertIn("&#x2029;", esc_html)

        esc_json = preqc.escape_json_for_script({"note": payload})
        self.assertNotIn("</script>", esc_json)
        self.assertNotIn("<", esc_json)
        self.assertNotIn(">", esc_json)
        self.assertNotIn("&", esc_json)
        self.assertNotIn("'", esc_json)
        self.assertNotIn("\u2028", esc_json)
        self.assertNotIn("\u2029", esc_json)
        self.assertIn("\\u2028", esc_json)
        self.assertIn("\\u2029", esc_json)
        self.assertEqual(json.loads(esc_json)["note"], payload)

        with tempfile.TemporaryDirectory(prefix="preqc_xss_") as tmp:
            film = self._build_review_fixture(Path(tmp), shot1_notes=payload)
            board_data = preqc.build_review_sheet_data(film)
            html_doc = preqc.render_review_sheet_html(board_data)

        self.assertNotIn("<script>alert(1)</script>", html_doc)
        self.assertNotIn("<img src=x", html_doc)
        self.assertNotIn("\u2028", html_doc)
        self.assertNotIn("\u2029", html_doc)
        # Only the 2 static <script> tags should close in the document
        self.assertEqual(html_doc.count("</script>"), 2)
        self.assertIn("&lt;/script&gt;&lt;script&gt;alert(1)&lt;/script&gt;", html_doc)
        self.assertIn("&#x2028;", html_doc)
        self.assertIn("&#x2029;", html_doc)
        m = re.search(
            r'<script id="preqc-review-data" type="application/json">(.*?)</script>',
            html_doc,
            re.DOTALL,
        )
        self.assertIsNotNone(m)
        self.assertIn("\\u2028", m.group(1))
        self.assertIn("\\u2029", m.group(1))
        parsed = json.loads(m.group(1))
        self.assertIn(payload, parsed["reel_cards"][0]["shot_notes"])

    def test_review_sheet_symlink_refusal_on_out_html(self) -> None:
        with tempfile.TemporaryDirectory(prefix="preqc_html_sym_") as tmp:
            root = Path(tmp)
            sentinel = root / "sentinel.html"
            sentinel.write_text("DO_NOT_OVERWRITE", encoding="utf-8")

            sym_out_html = root / "board_link.html"
            sym_out_html.symlink_to(sentinel)

            real_sub = root / "real_sub"
            real_sub.mkdir()
            sym_dir = root / "sym_dir"
            sym_dir.symlink_to(real_sub)

            rc_file_link = preqc.main([
                "review-sheet",
                "--film-dir", str(REAL_FILM_DIR),
                "--world-tokens", str(REAL_WORLD_TOKENS),
                "--limit", "1",
                "--out-html", str(sym_out_html),
            ])
            self.assertEqual(rc_file_link, 2)
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "DO_NOT_OVERWRITE")

            rc_dir_link = preqc.main([
                "review-sheet",
                "--film-dir", str(REAL_FILM_DIR),
                "--world-tokens", str(REAL_WORLD_TOKENS),
                "--limit", "1",
                "--out-html", str(sym_dir / "board.html"),
            ])
            self.assertEqual(rc_dir_link, 2)
            self.assertFalse((real_sub / "board.html").exists())

    def test_review_sheet_preserves_human_qc_verdicts(self) -> None:
        with tempfile.TemporaryDirectory(prefix="preqc_hq_board_") as tmp:
            root = Path(tmp)
            film = self._build_review_fixture(root, with_drift_video=True)
            human_manifest: dict[str, Any] = {
                "schema_version": "1.0.0",
                "manifest_id": "qc_board_001",
                "reviewer": "Director Neural",
                "summary": {
                    "total": 2,
                    "pass": 1,
                    "pass_with_notes": 0,
                    "fail": 1,
                    "unreviewed": 0,
                    "keepers": 1,
                },
                "assets": [
                    {
                        "id": "FC-S01__FC-S01-01.png",
                        "filename": "FC-S01-01.png",
                        "rel_path": "FC-S01/FC-S01-01.png",
                        "status": "FAIL",
                        "verdict": "FAIL",
                        "keeper": False,
                        "notes": "Human reject: scar on wrong cheek.",
                        "reviewer": "Nico",
                        "updated_at": "2026-12-22T08:00:00Z",
                    },
                    {
                        "id": "FC-S01__FC-S01-02.mp4",
                        "filename": "FC-S01-02.mp4",
                        "rel_path": "FC-S01/FC-S01-02.mp4",
                        "status": "PASS",
                        "verdict": "PASS",
                        "keeper": True,
                        "notes": "Human approved deliberate fade-to-black beat.",
                        "reviewer": "Director Neural",
                        "updated_at": "2026-12-22T08:05:00Z",
                    },
                ],
            }
            manifest_snapshot = copy.deepcopy(human_manifest)
            manifest_path = root / "qc_manifest.json"
            manifest_raw = json.dumps(human_manifest, indent=2)
            manifest_path.write_text(manifest_raw, encoding="utf-8")

            board_data = preqc.build_review_sheet_data(film, qc_manifest=human_manifest)
            self.assertEqual(human_manifest, manifest_snapshot)
            self.assertFalse(board_data["human_qc_summary"]["human_verdicts_mutated"])
            self.assertEqual(board_data["human_qc_summary"]["preserved_verdicts_count"], 2)

            out_html = root / "review_board.html"
            rc = preqc.main([
                "review-sheet",
                "--film-dir", str(film),
                "--qc-manifest", str(manifest_path),
                "--out-html", str(out_html),
            ])
            self.assertEqual(rc, 0)
            # On-disk human QC manifest was never touched
            self.assertEqual(manifest_path.read_text(encoding="utf-8"), manifest_raw)

            html_doc = out_html.read_text(encoding="utf-8")
            # Score-0 drift video retains PASS + KEEPER; score-100 steel image retains FAIL
            self.assertIn("Human approved deliberate fade-to-black beat.", html_doc)
            self.assertIn("Human reject: scar on wrong cheek.", html_doc)
            self.assertIn("BLACK_FRAME", html_doc)
            self.assertIn("ASPECT_DRIFT", html_doc)
            self.assertIn("AUDIO_DETECTED", html_doc)
            self.assertIn("★ KEEPER", html_doc)
            by_name = {a["filename"]: a for a in board_data["asset_cards"]}
            self.assertEqual(by_name["FC-S01-02.mp4"]["advisory_score"], 0)
            self.assertEqual(by_name["FC-S01-02.mp4"]["human_qc"]["verdict"], "PASS")
            self.assertTrue(by_name["FC-S01-02.mp4"]["human_qc"]["keeper"])
            self.assertEqual(by_name["FC-S01-01.png"]["advisory_score"], 100)
            self.assertEqual(by_name["FC-S01-01.png"]["human_qc"]["verdict"], "FAIL")

    def test_review_sheet_cli_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory(prefix="preqc_rev_cli_") as tmp:
            root = Path(tmp)
            out_real = root / "real_board.html"
            rc_real = pipeline_cli.main([
                "preqc",
                "review-sheet",
                "--film-dir", str(REAL_FILM_DIR),
                "--world-tokens", str(REAL_WORLD_TOKENS),
                "--limit", "4",
                "--out-html", str(out_real),
            ])
            self.assertEqual(rc_real, 0)
            self.assertTrue(out_real.is_file())
            html_real = out_real.read_text(encoding="utf-8")
            self.assertIn("Made with AI", html_real)
            self.assertIn("Advisory Only — Human QC Verdict Preserved", html_real)
            self.assertIn("FC-R01-sector17-link-cut", html_real)
            self.assertIn("FC-R12-", html_real)

            # Strict mode fails on real FILM renders (raw MP4s carry AUDIO_DETECTED)
            rc_strict_warn = pipeline_cli.main([
                "preqc",
                "review-sheet",
                "--film-dir", str(REAL_FILM_DIR),
                "--world-tokens", str(REAL_WORLD_TOKENS),
                "--limit", "4",
                "--strict",
            ])
            self.assertEqual(rc_strict_warn, 1)

            # Strict mode passes on a clean synthetic fixture (clean 16:9 palette + PASS lineage)
            clean_film = self._build_review_fixture(root, with_drift_video=False)
            out_clean = root / "clean_board.html"
            rc_strict_ok = pipeline_cli.main([
                "preqc",
                "review-sheet",
                "--film-dir", str(clean_film),
                "--out-html", str(out_clean),
                "--strict",
            ])
            self.assertEqual(rc_strict_ok, 0)
            self.assertTrue(out_clean.is_file())

    def test_review_sheet_wcag_aria_toolbar_and_landmarks(self) -> None:
        board_data = preqc.build_review_sheet_data(
            REAL_FILM_DIR,
            world_tokens_path=REAL_WORLD_TOKENS,
            limit=2,
        )
        html_doc = preqc.render_review_sheet_html(board_data)

        # Semantic landmarks
        self.assertIn('<header class="topbar">', html_doc)
        self.assertIn('<main class="container">', html_doc)
        self.assertIn('<section class="panel" aria-label="Badge Filters">', html_doc)
        self.assertIn("<footer>", html_doc)

        # Filter chip toolbar ARIA & roving tabindex
        self.assertIn(
            '<div class="chip-bar" id="badge-chip-bar" role="toolbar" aria-label="Filter by advisory badge">',
            html_doc,
        )
        self.assertIn('data-filter-badge="ALL" tabindex="0" aria-pressed="true"', html_doc)
        self.assertIn('data-filter-badge="PALETTE_OK" tabindex="-1" aria-pressed="false"', html_doc)

        # Live-region polite count status
        self.assertIn('id="filter-status" role="status" aria-live="polite" aria-atomic="true"', html_doc)
        self.assertIn('id="reels-visible-count" aria-live="polite" aria-atomic="true"', html_doc)
        self.assertIn('id="assets-visible-count" aria-live="polite" aria-atomic="true"', html_doc)

        # Visible focus-visible outlines & keyboard toolbar navigation
        self.assertIn(".filter-chip:focus-visible", html_doc)
        self.assertIn(".search-input:focus-visible", html_doc)
        self.assertIn("outline: 2px solid var(--gold);", html_doc)
        self.assertNotIn(".search-input:focus { outline: none;", html_doc)
        for key_name in ('"ArrowRight"', '"ArrowLeft"', '"Home"', '"End"'):
            self.assertIn(key_name, html_doc)
        self.assertIn('addEventListener("keydown"', html_doc)

    def test_review_sheet_resilience_empty_renders_missing_shot_and_bad_hex(self) -> None:
        with tempfile.TemporaryDirectory(prefix="preqc_resil_") as tmp:
            root = Path(tmp)
            film = root / "FILM"
            (film / "plans").mkdir(parents=True)
            (film / "scenes").mkdir(parents=True)
            (film / "renders").mkdir(parents=True)  # intentionally empty
            (film / "locks" / "locations").mkdir(parents=True)

            bad_tokens = {
                "version": 1,
                "palette": {
                    "neo_citania": ["#ZZZZZZ", "not-a-hex", 'red;background:url(x)" onclick="alert(1)'],
                    "cascade": ["#12345", None],
                },
                "characters": {
                    "mileo_chen": {
                        "id": "mileo_chen",
                        "display_name": "Mileo Chen",
                        "hex_accents": ["#GGGGGG"],
                        "reference_images": [],
                    },
                    "kora_vega": {
                        "id": "kora_vega",
                        "display_name": "Kora Vega",
                        "reference_images": [],
                    },
                },
                "locations": {
                    "underbelly_alley": {
                        "id": "underbelly_alley",
                        "palette_hex": ["bad-color", "#708090"],
                        "aliases": ["Sector 17 alley"],
                    },
                },
            }
            (film / "WORLD_TOKENS.json").write_text(json.dumps(bad_tokens), encoding="utf-8")
            recipes = {
                "schema_version": "1.0.0",
                "canon_version": "v7.1",
                "book_summary": "Fractured Code — 15 chapters + epilogue.",
                "recipes": [
                    {
                        "reel_id": "FC-R99-missing-shot",
                        "title": "Missing Shot Fallback Reel",
                        "scene": "FC-S99",
                        "shot": "FC-S99-99",
                        "media_type": "video",
                        "audio_mode": "muted",
                        "beats": [],
                    },
                ],
            }
            (film / "plans/REEL_RECIPES_Q1_2027.json").write_text(
                json.dumps(recipes), encoding="utf-8"
            )

            out_html = root / "resilient_board.html"
            rc = preqc.main(["review-sheet", "--film-dir", str(film), "--out-html", str(out_html)])
            self.assertEqual(rc, 0)
            self.assertTrue(out_html.is_file())

            board_data = preqc.build_review_sheet_data(film)
            self.assertEqual(board_data["scan_summary"]["total_scanned"], 0)
            self.assertTrue(board_data["palette_fallbacks"]["used_fallback_palette"])
            self.assertGreaterEqual(board_data["palette_fallbacks"]["invalid_hex_count"], 5)
            for fb in ("EMPTY_RENDERS", "MISSING_SHOT", "MISSING_MEDIA", "PALETTE_TOKEN_FALLBACK"):
                self.assertIn(fb, board_data["fallback_badges"])
            self.assertEqual(board_data["reel_cards"][0]["advisory_badges"], ["MISSING_SHOT", "MISSING_MEDIA"])

            html_doc = out_html.read_text(encoding="utf-8")
            for badge in ("EMPTY_RENDERS", "MISSING_SHOT", "MISSING_MEDIA", "PALETTE_TOKEN_FALLBACK"):
                self.assertIn(badge, html_doc)
            self.assertNotIn("style=\"background:red", html_doc)
            self.assertNotIn('onclick="alert(1)', html_doc)

            # Direct render_review_sheet_html resilience when swatch payload itself carries bad hex
            injected = copy.deepcopy(board_data)
            injected["palette_swatches"].append({
                "bucket": "bad_bucket",
                "label": "Broken Bucket",
                "swatches": [{"hex": 'not-hex"><script>alert(1)</script>', "note": "bad"}],
            })
            html_direct = preqc.render_review_sheet_html(injected)
            self.assertIn("INVALID_HEX_FALLBACK", html_direct)
            self.assertEqual(html_direct.count("</script>"), 2)

    def test_review_sheet_xss_escaping_recipe_titles_scene_ids_and_characters(self) -> None:
        title_xss = '</script><script>alert("title")</script> & \'T\'\u2028line\u2029para'
        scene_xss = 'FC-S01<img src=x onerror="scene()">&\'S\'\u2028\u2029'
        char_xss = 'Kora <svg/onload="char()"> & "Vega" \'P\'\u2028\u2029'

        with tempfile.TemporaryDirectory(prefix="preqc_xss_fields_") as tmp:
            root = Path(tmp)
            film = self._build_review_fixture(root)

            # Inject XSS payloads into WORLD_TOKENS character display_name
            wt_path = film / "WORLD_TOKENS.json"
            wt = json.loads(wt_path.read_text(encoding="utf-8"))
            wt["characters"]["kora_vega"]["display_name"] = char_xss
            wt_path.write_text(json.dumps(wt), encoding="utf-8")

            # Inject XSS payloads into storyboard scene_id & title (using explicit character_ids)
            sc_path = film / "scenes/FC-S01.json"
            sc = json.loads(sc_path.read_text(encoding="utf-8"))
            sc["scene_id"] = scene_xss
            sc["title"] = f"Title {scene_xss}"
            sc["shots"][0]["character_ids"] = ["mileo_chen", "kora_vega"]
            sc_path.write_text(json.dumps(sc), encoding="utf-8")

            # Inject XSS payloads into recipe title, hook_title, and scene
            rec_path = film / "plans/REEL_RECIPES_Q1_2027.json"
            rec = json.loads(rec_path.read_text(encoding="utf-8"))
            rec["recipes"][0]["title"] = title_xss
            rec["recipes"][0]["hook_title"] = title_xss
            rec["recipes"][0]["scene"] = scene_xss
            rec_path.write_text(json.dumps(rec), encoding="utf-8")

            board_data = preqc.build_review_sheet_data(film)
            html_doc = preqc.render_review_sheet_html(board_data)

        # Never breaks out of HTML or <script>, zero raw U+2028/U+2029
        self.assertEqual(html_doc.count("</script>"), 2)
        self.assertNotIn('<script>alert("title")</script>', html_doc)
        self.assertNotIn('<img src=x onerror="scene()">', html_doc)
        self.assertNotIn('<svg/onload="char()">', html_doc)
        self.assertNotIn("\u2028", html_doc)
        self.assertNotIn("\u2029", html_doc)

        # Strict HTML entity escaping present for recipe title, scene ID, and character name
        self.assertIn(preqc.escape_html_text(title_xss), html_doc)
        self.assertIn(preqc.escape_html_text(scene_xss.upper()), html_doc)
        self.assertIn(preqc.escape_html_text(char_xss), html_doc)

        # Strict JSON <script> escaping + lossless round-trip
        m = re.search(
            r'<script id="preqc-review-data" type="application/json">(.*?)</script>',
            html_doc,
            re.DOTALL,
        )
        self.assertIsNotNone(m)
        raw_json = m.group(1)
        for forbidden in ("<", ">", "&", "'", "\u2028", "\u2029"):
            self.assertNotIn(forbidden, raw_json)
        self.assertIn("\\u003c", raw_json)
        self.assertIn("\\u2028", raw_json)
        self.assertIn("\\u2029", raw_json)
        parsed = json.loads(raw_json)
        self.assertEqual(parsed["reel_cards"][0]["recipe_title"], title_xss)
        self.assertEqual(parsed["reel_cards"][0]["scene_id"], scene_xss.upper())
        kora_locks = [
            c["display_name"]
            for c in parsed["reel_cards"][0]["character_locks"]
            if c["id"] == "kora_vega"
        ]
        self.assertEqual(kora_locks, [char_xss])


class TestDirectorPack(unittest.TestCase):
    """Offline tests for the `director-pack` deterministic JSON + Markdown shot-card pack."""

    def _build_director_pack_fixture(
        self,
        root: Path,
        *,
        shot_notes: str = "Clean establishing beat.",
        audio_mode: str = "muted",
        ai_disclosure_badge: bool = True,
        plan_ai_disclosure: str = "Made with AI — instrumental bed only (zero synthetic voices).",
    ) -> Path:
        film = root / "FILM"
        (film / "plans").mkdir(parents=True)
        (film / "scenes").mkdir(parents=True)
        (film / "renders" / "FC-S01").mkdir(parents=True)
        (film / "locks" / "locations").mkdir(parents=True)

        tokens = {
            "version": 1,
            "palette": {
                "neo_citania": ["#708090", "#C0C0C0"],
                "copper_gold_accents": ["#B87333", "#FFD700"],
                "cascade": ["#4B0082", "#0080FF"],
                "atmosphere": ["#000000"],
            },
            "aspect": {"canon_feel": "2.39", "interim_pipeline": "16:9"},
            "characters": {
                "mileo_chen": {
                    "id": "mileo_chen",
                    "display_name": "Mileo Chen",
                    "lock_sheet": "locks/LOCK_SHEET_MILEO_CHEN.md",
                    "lock_sheet_id": "LOCK_SHEET_MILEO_CHEN",
                    "hex_accents": ["#4B0082"],
                    "reference_images": [],
                },
                "kora_vega": {
                    "id": "kora_vega",
                    "display_name": "Kora Vega",
                    "lock_sheet": "locks/LOCK_SHEET_KORA_VEGA.md",
                    "lock_sheet_id": "LOCK_SHEET_KORA_VEGA",
                    "hex_accents": ["#B87333"],
                    "reference_images": [],
                },
            },
            "locations": {
                "underbelly_alley": {
                    "id": "underbelly_alley",
                    "lock": "locks/locations/UNDERBELLY_ALLEY.md",
                    "palette_hex": ["#708090", "#B87333"],
                    "aliases": ["Sector 17 alley"],
                },
            },
        }
        (film / "WORLD_TOKENS.json").write_text(json.dumps(tokens), encoding="utf-8")
        (film / "locks/LOCK_SHEET_MILEO_CHEN.md").write_text("# Mileo\n", encoding="utf-8")
        (film / "locks/LOCK_SHEET_KORA_VEGA.md").write_text("# Kora Vega (partner)\n", encoding="utf-8")
        (film / "locks/locations/UNDERBELLY_ALLEY.md").write_text("# Alley\n", encoding="utf-8")

        scene = {
            "scene_id": "FC-S01",
            "title": "Sector 17 Link Cut",
            "chapter": "Cap.1",
            "shots": [
                {
                    "id": "FC-S01-01",
                    "characters": ["Mileo Chen", "Kora Vega"],
                    "location": "Sector 17 alley",
                    "action": "Mileo and his partner Kora Vega cut the Link.",
                    "notes": shot_notes,
                },
            ],
        }
        (film / "scenes/FC-S01.json").write_text(json.dumps(scene), encoding="utf-8")
        _write_synthetic_image(
            film / "renders/FC-S01/FC-S01-01.png", color="0x708090", size="320x180"
        )

        recipes = {
            "schema_version": "1.0.0",
            "plan_id": "fc_director_pack_test",
            "canon_version": "v7.1",
            "book_summary": "Fractured Code — 15 chapters + epilogue; 2027.",
            "ai_disclosure": plan_ai_disclosure,
            "recipes": [
                {
                    "reel_id": "FC-R01-director-test",
                    "scene": "FC-S01",
                    "shot": "FC-S01-01",
                    "media_type": "image",
                    "audio_mode": audio_mode,
                    "duration_s": 6.0,
                    "hook_title": "2148 NEO-CITANIA",
                    "hook_subtitle": "528 Hz refusal",
                    "end_card_title": "READ CHAPTER 1 FREE — 2027",
                    "end_card_url": "goalworld.fun/reader",
                    "ai_disclosure_badge": ai_disclosure_badge,
                    "beats": [{"start": 0.1, "end": 2.0, "text": "Kora Vega is Mileo's partner."}],
                },
            ],
        }
        (film / "plans/REEL_RECIPES_Q1_2027.json").write_text(
            json.dumps(recipes), encoding="utf-8"
        )
        return film

    def test_director_pack_deterministic_sha256_digest(self) -> None:
        pack_a = preqc.build_director_pack_data(
            REAL_FILM_DIR,
            world_tokens_path=REAL_WORLD_TOKENS,
            limit=3,
        )
        pack_b = preqc.build_director_pack_data(
            REAL_FILM_DIR,
            world_tokens_path=REAL_WORLD_TOKENS,
            limit=3,
        )
        digest_a = pack_a["pack_sha256"]
        self.assertRegex(digest_a, r"^[0-9a-f]{64}$")
        self.assertEqual(digest_a, pack_b["pack_sha256"])
        self.assertEqual(digest_a, preqc.compute_director_pack_sha256(pack_a))
        self.assertEqual(
            json.dumps(pack_a, sort_keys=True),
            json.dumps(pack_b, sort_keys=True),
        )
        self.assertEqual(
            preqc.render_director_pack_markdown(pack_a),
            preqc.render_director_pack_markdown(pack_b),
        )

        # Mutating any shot card payload changes the SHA-256 digest
        tampered = copy.deepcopy(pack_a)
        tampered["shot_cards"][0]["hook_title"] = "TAMPERED"
        self.assertNotEqual(preqc.compute_director_pack_sha256(tampered), digest_a)

    def test_director_pack_all_12_reel_cards_and_craft_gates(self) -> None:
        human_manifest: dict[str, Any] = {
            "schema_version": "1.0.0",
            "assets": [
                {
                    "id": "FC-S01__FC-S01-01.mp4",
                    "filename": "FC-S01-01.mp4",
                    "rel_path": "FC-S01/FC-S01-01.mp4",
                    "status": "PASS",
                    "verdict": "PASS",
                    "keeper": True,
                    "notes": "Director Neural locked opening shot.",
                    "reviewer": "Director Neural",
                    "updated_at": "2026-12-22T09:00:00Z",
                },
            ],
        }
        snapshot_before = copy.deepcopy(human_manifest)
        pack = preqc.build_director_pack_data(
            REAL_FILM_DIR,
            world_tokens_path=REAL_WORLD_TOKENS,
            qc_manifest=human_manifest,
            limit=6,
        )
        md = preqc.render_director_pack_markdown(pack)

        # Human QC manifest never mutated
        self.assertEqual(human_manifest, snapshot_before)
        self.assertTrue(pack["advisory_only"])
        self.assertFalse(pack["human_verdict_mutated"])
        self.assertEqual(pack["shot_cards"][0]["human_qc"]["verdict"], "PASS")
        self.assertTrue(pack["shot_cards"][0]["human_qc"]["keeper"])

        # All 12 verified reel recipes FC-R01..FC-R12 + lineage + swatches + craft gates + checklist
        self.assertEqual(len(pack["shot_cards"]), 12)
        self.assertEqual(pack["scan_summary"]["total_scanned"], 6)
        for idx in range(1, 13):
            prefix = f"FC-R{idx:02d}-"
            self.assertTrue(
                any(c["reel_id"].startswith(prefix) for c in pack["shot_cards"]),
                f"Missing reel card {prefix}",
            )
            self.assertIn(prefix, md)

        self.assertTrue(pack["craft_gates"]["made_with_ai"]["passed"])
        self.assertTrue(pack["craft_gates"]["zero_ai_voice"]["passed"])
        self.assertTrue(pack["craft_gates"]["canon_v7_1_verified"]["passed"])
        self.assertTrue(pack["craft_gates"]["all_passed"])
        for marker in (
            "Made with AI",
            "Zero AI Voice",
            "#708090",
            "#B87333",
            "#4B0082",
            "Director Neural / Obra Production Checklist",
            "- [ ] ",
            pack["pack_sha256"],
        ):
            self.assertIn(marker, md)

    def test_director_pack_symlink_refusal_out_json_and_out_md(self) -> None:
        with tempfile.TemporaryDirectory(prefix="preqc_dp_sym_") as tmp:
            root = Path(tmp)
            sentinel_j = root / "sentinel.json"
            sentinel_m = root / "sentinel.md"
            sentinel_j.write_text("DO_NOT_OVERWRITE_JSON", encoding="utf-8")
            sentinel_m.write_text("DO_NOT_OVERWRITE_MD", encoding="utf-8")

            sym_json = root / "pack_link.json"
            sym_json.symlink_to(sentinel_j)
            sym_md = root / "pack_link.md"
            sym_md.symlink_to(sentinel_m)

            real_sub = root / "real_sub"
            real_sub.mkdir()
            sym_dir = root / "sym_dir"
            sym_dir.symlink_to(real_sub)

            rc_j = preqc.main([
                "director-pack",
                "--film-dir", str(REAL_FILM_DIR),
                "--world-tokens", str(REAL_WORLD_TOKENS),
                "--limit", "1",
                "--out-json", str(sym_json),
            ])
            rc_m = preqc.main([
                "director-pack",
                "--film-dir", str(REAL_FILM_DIR),
                "--world-tokens", str(REAL_WORLD_TOKENS),
                "--limit", "1",
                "--out-md", str(sym_md),
            ])
            rc_dir = preqc.main([
                "director-pack",
                "--film-dir", str(REAL_FILM_DIR),
                "--world-tokens", str(REAL_WORLD_TOKENS),
                "--limit", "1",
                "--out-json", str(sym_dir / "pack.json"),
                "--out-md", str(sym_dir / "pack.md"),
            ])
            self.assertEqual(rc_j, 2)
            self.assertEqual(rc_m, 2)
            self.assertEqual(rc_dir, 2)
            self.assertEqual(sentinel_j.read_text(encoding="utf-8"), "DO_NOT_OVERWRITE_JSON")
            self.assertEqual(sentinel_m.read_text(encoding="utf-8"), "DO_NOT_OVERWRITE_MD")
            self.assertFalse((real_sub / "pack.json").exists())
            self.assertFalse((real_sub / "pack.md").exists())

    def test_director_pack_markdown_injection_escaping_untrusted_shot_notes(self) -> None:
        payload = (
            'Evil | cell\n# Forged Heading\n- [x] Forged Approval\n'
            '<script>alert(1)</script><img src=x onerror="pwn()"> '
            '[click](javascript:alert(1)) ![px](https://evil.test/x.png) ```sh\u2028\u2029\u202e'
        )
        with tempfile.TemporaryDirectory(prefix="preqc_dp_esc_") as tmp:
            film = self._build_director_pack_fixture(Path(tmp), shot_notes=payload)
            pack = preqc.build_director_pack_data(film)
            md = preqc.render_director_pack_markdown(pack)

        # No raw HTML/script, no newline-injected headings or checkboxes, no BiDi/line separators
        self.assertNotIn("<script>alert(1)</script>", md)
        self.assertNotIn("<img src=x", md)
        self.assertNotIn("\n# Forged Heading", md)
        self.assertNotIn("\n- [x] Forged Approval", md)
        self.assertNotIn("[click](javascript:alert(1))", md)
        self.assertNotIn("![px](https://evil.test/x.png)", md)
        self.assertNotIn("\u2028", md)
        self.assertNotIn("\u2029", md)
        self.assertNotIn("\u202e", md)

        # Escaped equivalents safely present and lossless in JSON
        self.assertIn("&lt;script&gt;alert\\(1\\)&lt;/script&gt;", md)
        self.assertIn("Evil \\| cell", md)
        self.assertIn("\\[click\\]\\(javascript:alert\\(1\\)\\)", md)
        self.assertIn(payload, pack["shot_cards"][0]["lineage"]["shot_notes"])

    def test_director_pack_cli_strict_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory(prefix="preqc_dp_cli_") as tmp:
            root = Path(tmp)
            out_json = root / "director_pack.json"
            out_md = root / "director_pack.md"

            rc_ok = pipeline_cli.main([
                "preqc",
                "director-pack",
                "--film-dir", str(REAL_FILM_DIR),
                "--world-tokens", str(REAL_WORLD_TOKENS),
                "--limit", "6",
                "--out-json", str(out_json),
                "--out-md", str(out_md),
                "--strict",
            ])
            self.assertEqual(rc_ok, 0)
            self.assertTrue(out_json.is_file())
            self.assertTrue(out_md.is_file())

            payload = json.loads(out_json.read_text(encoding="utf-8"))
            md_text = out_md.read_text(encoding="utf-8")
            self.assertEqual(len(payload["shot_cards"]), 12)
            self.assertEqual(payload["scan_summary"]["total_scanned"], 6)
            self.assertTrue(payload["craft_gates"]["all_passed"])
            self.assertEqual(
                payload["pack_sha256"],
                preqc.compute_director_pack_sha256(payload),
            )
            self.assertIn(payload["pack_sha256"], md_text)

            # Craft-gate failure (forbidden AI voice + missing Made with AI) fails --strict with exit 1
            bad_film = self._build_director_pack_fixture(
                root / "bad_craft",
                audio_mode="ai_voice",
                ai_disclosure_badge=False,
                plan_ai_disclosure="",
            )
            rc_fail = pipeline_cli.main([
                "preqc",
                "director-pack",
                "--film-dir", str(bad_film),
                "--strict",
            ])
            self.assertEqual(rc_fail, 1)

    def test_director_pack_refuses_nested_parent_dir_symlink_escapes(self) -> None:
        """Refuse ancestor/nested parent-directory symlink escapes on --out-json and --out-md."""
        with tempfile.TemporaryDirectory(prefix="preqc_dp_anc_sym_") as tmp:
            root = Path(tmp)
            victim = root / "victim"
            existing_nested = victim / "existing_nested"
            existing_nested.mkdir(parents=True)
            sym_parent = root / "sym_parent"
            sym_parent.symlink_to(victim)

            escape_cases = [
                # Existing subdirectory beneath symlink ancestor
                (sym_parent / "existing_nested" / "pack.json", sym_parent / "existing_nested" / "pack.md"),
                # Non-existent subdirectory beneath existing subdirectory beneath symlink ancestor
                (sym_parent / "existing_nested" / "new_sub" / "pack.json", sym_parent / "existing_nested" / "new_sub" / "pack.md"),
                # Traversal through symlink ancestor
                (sym_parent / "existing_nested" / ".." / "escaped.json", sym_parent / "existing_nested" / ".." / "escaped.md"),
            ]
            for out_j, out_m in escape_cases:
                rc_j = preqc.main([
                    "director-pack",
                    "--film-dir", str(REAL_FILM_DIR),
                    "--world-tokens", str(REAL_WORLD_TOKENS),
                    "--limit", "1",
                    "--out-json", str(out_j),
                ])
                rc_m = preqc.main([
                    "director-pack",
                    "--film-dir", str(REAL_FILM_DIR),
                    "--world-tokens", str(REAL_WORLD_TOKENS),
                    "--limit", "1",
                    "--out-md", str(out_m),
                ])
                self.assertEqual(rc_j, 2, f"Expected exit 2 for --out-json {out_j}")
                self.assertEqual(rc_m, 2, f"Expected exit 2 for --out-md {out_m}")

            self.assertEqual(list(existing_nested.iterdir()), [])
            self.assertEqual(sorted(p.name for p in victim.iterdir()), ["existing_nested"])

    def test_director_pack_resilience_empty_renders_and_malformed_world_tokens(self) -> None:
        """Never crash on empty FILM/renders/ or malformed/missing-key WORLD_TOKENS.json."""
        with tempfile.TemporaryDirectory(prefix="preqc_dp_resil_") as tmp:
            root = Path(tmp)
            film = root / "FILM"
            (film / "plans").mkdir(parents=True)
            (film / "scenes").mkdir(parents=True)
            (film / "renders").mkdir(parents=True)  # intentionally empty

            # Malformed hexes + missing aspect/locations + non-dict characters
            malformed_tokens = {
                "version": 1,
                "palette": {
                    "neo_citania": ["#ZZZZZZ", "not-a-hex", None, 12345],
                    "cascade": "broken-not-a-list",
                },
                "characters": "broken-not-a-dict",
            }
            (film / "WORLD_TOKENS.json").write_text(json.dumps(malformed_tokens), encoding="utf-8")
            recipes = {
                "schema_version": "1.0.0",
                "canon_version": "v7.1",
                "book_summary": "Fractured Code — 15 chapters + epilogue.",
                "ai_disclosure": "Made with AI — instrumental bed only.",
                "recipes": [
                    {
                        "reel_id": "FC-R99-empty-renders",
                        "scene": "FC-S99",
                        "shot": "FC-S99-01",
                        "media_type": "video",
                        "audio_mode": "muted",
                        "ai_disclosure_badge": True,
                        "beats": [],
                    },
                ],
            }
            (film / "plans/REEL_RECIPES_Q1_2027.json").write_text(
                json.dumps(recipes), encoding="utf-8"
            )

            out_json = root / "resilient.json"
            out_md = root / "resilient.md"
            rc = preqc.main([
                "director-pack",
                "--film-dir", str(film),
                "--out-json", str(out_json),
                "--out-md", str(out_md),
            ])
            self.assertEqual(rc, 0)
            payload = json.loads(out_json.read_text(encoding="utf-8"))
            md = out_md.read_text(encoding="utf-8")

            self.assertTrue(payload["scan_summary"]["empty_renders"])
            self.assertEqual(payload["scan_summary"]["total_scanned"], 0)
            self.assertTrue(payload["world_tokens_contract"]["used_fallback_palette"])
            self.assertGreaterEqual(payload["world_tokens_contract"]["invalid_palette_hex_count"], 5)
            for missing_k in ("characters", "locations", "aspect"):
                self.assertIn(missing_k, payload["world_tokens_contract"]["missing_keys"])
            for marker in (
                "EMPTY_RENDERS",
                "MISSING_SHOT",
                "MISSING_MEDIA",
                "PALETTE_TOKEN_FALLBACK",
                "WORLD_TOKENS_KEYS_FALLBACK",
            ):
                self.assertIn(marker, payload["fallback_badges"])
                self.assertIn(marker, md)
            self.assertNotIn("`Nones`", md)

            # Also verify missing top-level 'palette' key never crashes
            (film / "WORLD_TOKENS.json").write_text("{}", encoding="utf-8")
            pack_empty_wt = preqc.build_director_pack_data(film)
            self.assertTrue(pack_empty_wt["world_tokens_contract"]["used_fallback_palette"])
            self.assertIn("palette", pack_empty_wt["world_tokens_contract"]["missing_keys"])
            self.assertIn("PALETTE_TOKEN_FALLBACK", pack_empty_wt["fallback_badges"])
            # Strict mode blocks degraded fallback pack
            self.assertEqual(preqc.main(["director-pack", "--film-dir", str(film), "--strict"]), 1)

    def test_director_pack_sha256_zero_timestamp_drift_and_fail_closed_craft_gates(self) -> None:
        """Verify zero wall-clock timestamp drift in SHA-256 and fail-closed craft gates."""
        class _FixedDateTimeA(preqc.dt.datetime):
            @classmethod
            def now(cls, tz: Any = None) -> Any:
                return preqc.dt.datetime(2026, 12, 22, 11, 0, 0, tzinfo=tz or preqc.dt.timezone.utc)

        class _FixedDateTimeB(preqc.dt.datetime):
            @classmethod
            def now(cls, tz: Any = None) -> Any:
                return preqc.dt.datetime(2031, 7, 4, 23, 59, 59, tzinfo=tz or preqc.dt.timezone.utc)

        with mock.patch.object(preqc.dt, "datetime", _FixedDateTimeA):
            pack_a = preqc.build_director_pack_data(
                REAL_FILM_DIR, world_tokens_path=REAL_WORLD_TOKENS, limit=2
            )
            md_a = preqc.render_director_pack_markdown(pack_a)
        with mock.patch.object(preqc.dt, "datetime", _FixedDateTimeB):
            pack_b = preqc.build_director_pack_data(
                REAL_FILM_DIR, world_tokens_path=REAL_WORLD_TOKENS, limit=2
            )
            md_b = preqc.render_director_pack_markdown(pack_b)

        self.assertEqual(pack_a["pack_sha256"], pack_b["pack_sha256"])
        self.assertEqual(json.dumps(pack_a, sort_keys=True), json.dumps(pack_b, sort_keys=True))
        self.assertEqual(md_a, md_b)

        # Recursively verify zero wall-clock timestamp keys anywhere in canonical hashed payload
        volatile_keys = {"generated_at", "timestamp", "created_at"}
        def _assert_no_volatile_keys(obj: Any) -> None:
            if isinstance(obj, dict):
                self.assertFalse(volatile_keys & set(obj.keys()), f"Volatile keys found: {set(obj.keys())}")
                for v in obj.values():
                    _assert_no_volatile_keys(v)
            elif isinstance(obj, list):
                for item in obj:
                    _assert_no_volatile_keys(item)
        _assert_no_volatile_keys(pack_a)

        with tempfile.TemporaryDirectory(prefix="preqc_dp_gates_") as tmp:
            root = Path(tmp)
            # 1. Missing ai_disclosure_badge key MUST fail closed even if plan_ai_disclosure says 'Made with AI'
            film_missing_badge = self._build_director_pack_fixture(root / "missing_badge")
            rec_path = film_missing_badge / "plans/REEL_RECIPES_Q1_2027.json"
            rec_doc = json.loads(rec_path.read_text(encoding="utf-8"))
            del rec_doc["recipes"][0]["ai_disclosure_badge"]
            rec_path.write_text(json.dumps(rec_doc), encoding="utf-8")

            pack_mb = preqc.build_director_pack_data(film_missing_badge)
            self.assertFalse(pack_mb["craft_gates"]["made_with_ai"]["passed"])
            self.assertFalse(pack_mb["craft_gates"]["all_passed"])
            self.assertFalse(pack_mb["shot_cards"][0]["craft_gates"]["made_with_ai"])
            self.assertEqual(
                preqc.main(["director-pack", "--film-dir", str(film_missing_badge), "--strict"]),
                1,
            )

            # 2. audio_mode mentioning AI voice / TTS OR omitted audio_mode MUST fail closed
            for idx, bad_mode in enumerate(("tts", "openai_tts", "custom_ai_voice", "text-to-speech", None)):
                film_voice = self._build_director_pack_fixture(root / f"bad_voice_{idx}")
                vr_path = film_voice / "plans/REEL_RECIPES_Q1_2027.json"
                vr_doc = json.loads(vr_path.read_text(encoding="utf-8"))
                if bad_mode is None:
                    del vr_doc["recipes"][0]["audio_mode"]
                else:
                    vr_doc["recipes"][0]["audio_mode"] = bad_mode
                vr_path.write_text(json.dumps(vr_doc), encoding="utf-8")

                pack_v = preqc.build_director_pack_data(film_voice)
                self.assertFalse(
                    pack_v["craft_gates"]["zero_ai_voice"]["passed"],
                    f"Expected Zero AI Voice gate to block audio_mode={bad_mode!r}",
                )
                self.assertFalse(pack_v["craft_gates"]["all_passed"])
                self.assertEqual(
                    preqc.main(["director-pack", "--film-dir", str(film_voice), "--strict"]),
                    1,
                )


if __name__ == "__main__":
    unittest.main()
