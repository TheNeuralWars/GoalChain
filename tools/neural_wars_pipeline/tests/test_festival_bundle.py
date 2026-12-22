#!/usr/bin/env python3
"""Unit tests for preqc festival-bundle (Festival Dossier & Tech-Spec Pack, Canon v7.1)."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from tools.neural_wars_pipeline import festival_bundle as fb
from tools.neural_wars_pipeline import visual_drift_preqc as preqc


def _make_valid_workspace(root: Path) -> tuple[Path, Path, str]:
    """Create a valid asset file + Canon v7.1 compliant festival manifest."""
    media_dir = root / "masters"
    media_dir.mkdir(parents=True, exist_ok=True)
    master = media_dir / "fc_teaser_master.mp4"
    payload = b"FRACTURED_CODE_CANON_V71_MASTER_BYTES_2027"
    master.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()

    manifest_data = {
        "title": "Fractured Code — Festival Teaser",
        "project_id": "fc_festival_2027",
        "director": "Nico Pez",
        "release_year": "2027",
        "chapters": 15,
        "epilogue": True,
        "launch_price_usd": 0.99,
        "regular_price_usd": 3.99,
        "disclosure": "Made with AI — visual scenes generated with AI tools; zero AI voice used.",
        "audio_mode": "instrumental_bed",
        "logline": "Mileo and his partner Kora Vega confront the machine empire across 15 chapters plus epilogue.",
        "synopsis": "Book 1 of The Neural Wars (2027). Made with AI visual craft and instrumental soundscape.",
        "credits": [
            {"role": "Director", "name": "Nico Pez"},
            {"role": "Music", "name": "Instrumental Bed"},
        ],
        "tech_specs": {
            "resolution": {"width": 1920, "height": 1080},
            "fps": 24,
            "audio_lufs": -14.0,
            "sample_rate_hz": 48000,
            "bit_depth": 10,
            "runtime_seconds": 95.5,
        },
        "assets": [
            {
                "asset_id": "MASTER_01",
                "path": "masters/fc_teaser_master.mp4",
                "role": "master_picture",
                "sha256": digest,
            }
        ],
        "shots": [
            {
                "shot_id": "SH_001",
                "chapter": 1,
                "description": "Mileo and Kora Vega inspect the resonance lattice.",
                "asset_path": "masters/fc_teaser_master.mp4",
                "audio_mode": "instrumental_bed",
            }
        ],
    }
    manifest_path = root / "festival_manifest.json"
    manifest_path.write_text(json.dumps(manifest_data, indent=2), encoding="utf-8")
    return manifest_path, master, digest


class TestFestivalBundle(unittest.TestCase):
    def test_cli_happy_path_and_byte_determinism(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest_path, _, digest = _make_valid_workspace(root)
            out1 = root / "out1"
            out2 = root / "out2"

            rc1 = preqc.main([
                "festival-bundle",
                "--manifest", str(manifest_path),
                "--asset-root", str(root),
                "--out-dir", str(out1),
            ])
            rc2 = preqc.main([
                "festival-bundle",
                "--manifest", str(manifest_path),
                "--asset-root", str(root),
                "--out-dir", str(out2),
            ])
            self.assertEqual(rc1, 0)
            self.assertEqual(rc2, 0)

            j1 = (out1 / fb.DEFAULT_JSON_FILENAME).read_bytes()
            j2 = (out2 / fb.DEFAULT_JSON_FILENAME).read_bytes()
            m1 = (out1 / fb.DEFAULT_MD_FILENAME).read_bytes()
            m2 = (out2 / fb.DEFAULT_MD_FILENAME).read_bytes()

            self.assertEqual(j1, j2, "JSON output must be byte-for-byte deterministic")
            self.assertEqual(m1, m2, "Markdown output must be byte-for-byte deterministic")

            parsed = json.loads(j1.decode("utf-8"))
            self.assertEqual(parsed["summary"]["assets_verified"], 1)
            self.assertEqual(parsed["assets"][0]["sha256"], digest)
            self.assertEqual(parsed["tech_specs"]["resolution"]["width"], 1920)
            self.assertEqual(parsed["tech_specs"]["fps"], 24.0)
            self.assertEqual(parsed["tech_specs"]["audio_lufs"], -14.0)
            self.assertIn("Made with AI", m1.decode("utf-8"))

    def test_rejects_canon_v71_violations_and_homoglyph_evasion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest_path, _, _ = _make_valid_workspace(root)
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            # Kora-as-sister with ZWSP + Cyrillic homoglyph 'а' (а)
            data["logline"] = "Mileo rescues his sis​ter Korа Vega."
            manifest_path.write_text(json.dumps(data), encoding="utf-8")

            with self.assertRaises(fb.FestivalBundleError) as ctx:
                fb.build_festival_bundle(manifest_path, asset_root=root)
            self.assertEqual(ctx.exception.exit_code, 1)

    def test_rejects_missing_made_with_ai_disclosure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest_path, _, _ = _make_valid_workspace(root)
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            data["disclosure"] = "Visual scenes crafted digitally; zero synthetic narration."
            data["synopsis"] = "Book 1 of The Neural Wars (2027)."
            manifest_path.write_text(json.dumps(data), encoding="utf-8")

            with self.assertRaises(fb.FestivalBundleError) as ctx:
                fb.build_festival_bundle(manifest_path, asset_root=root)
            self.assertEqual(ctx.exception.exit_code, 1)

    def test_rejects_ai_voice_flag_and_tts_vendor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest_path, _, _ = _make_valid_workspace(root)
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            data["ai_voice"] = True
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(fb.FestivalBundleError) as ctx:
                fb.build_festival_bundle(manifest_path, asset_root=root)
            self.assertEqual(ctx.exception.exit_code, 1)

            data.pop("ai_voice")
            data["shots"][0]["description"] = "Narrated with ElevenLabs voice cloning."
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(fb.FestivalBundleError) as ctx2:
                fb.build_festival_bundle(manifest_path, asset_root=root)
            self.assertEqual(ctx2.exception.exit_code, 1)

    def test_rejects_sha256_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest_path, _, _ = _make_valid_workspace(root)
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            data["assets"][0]["sha256"] = "0" * 64
            manifest_path.write_text(json.dumps(data), encoding="utf-8")

            with self.assertRaises(fb.FestivalBundleError) as ctx:
                fb.build_festival_bundle(manifest_path, asset_root=root)
            self.assertEqual(ctx.exception.exit_code, 1)

    def test_rejects_invalid_tech_specs_and_bool_as_int(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest_path, _, _ = _make_valid_workspace(root)
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            data["tech_specs"]["resolution"]["width"] = True  # bool is subclass of int in Python
            data["tech_specs"]["audio_lufs"] = -2.0  # above -6.0 max
            data["tech_specs"]["fps"] = 5.0  # below 23.976 min
            manifest_path.write_text(json.dumps(data), encoding="utf-8")

            with self.assertRaises(fb.FestivalBundleError) as ctx:
                fb.build_festival_bundle(manifest_path, asset_root=root)
            self.assertEqual(ctx.exception.exit_code, 1)

    def test_rejects_non_finite_json_nan_infinity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest_path, _, _ = _make_valid_workspace(root)
            raw = manifest_path.read_text(encoding="utf-8").replace("-14.0", "NaN")
            manifest_path.write_text(raw, encoding="utf-8")

            rc = preqc.main([
                "festival-bundle",
                "--manifest", str(manifest_path),
                "--asset-root", str(root),
            ])
            self.assertEqual(rc, 2)

    def test_rejects_symlink_and_path_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest_path, master, digest = _make_valid_workspace(root)
            link_path = root / "masters" / "evil_link.mp4"
            os.symlink(master, link_path)

            # Symlink asset
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            data["assets"][0]["path"] = "masters/evil_link.mp4"
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(fb.FestivalBundleError) as ctx:
                fb.build_festival_bundle(manifest_path, asset_root=root)
            self.assertEqual(ctx.exception.exit_code, 2)

            # Path traversal asset
            data["assets"][0]["path"] = "../escape.mp4"
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(fb.FestivalBundleError) as ctx2:
                fb.build_festival_bundle(manifest_path, asset_root=root)
            self.assertEqual(ctx2.exception.exit_code, 2)

            # Restore valid asset, test symlink output dir
            data["assets"][0]["path"] = "masters/fc_teaser_master.mp4"
            data["assets"][0]["sha256"] = digest
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            real_out = root / "real_out"
            real_out.mkdir()
            sym_out = root / "sym_out"
            os.symlink(real_out, sym_out)
            with self.assertRaises(fb.FestivalBundleError) as ctx3:
                fb.build_festival_bundle(manifest_path, asset_root=root, out_dir=sym_out)
            self.assertEqual(ctx3.exception.exit_code, 2)

    def test_rejects_placeholders_and_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest_path, _, _ = _make_valid_workspace(root)
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            data["synopsis"] = "Book 1 of The Neural Wars (2027). TODO finalize festival blurb."
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(fb.FestivalBundleError) as ctx:
                fb.build_festival_bundle(manifest_path, asset_root=root)
            self.assertEqual(ctx.exception.exit_code, 1)

            data["synopsis"] = "Book 1 of The Neural Wars (2027). Key ghp_1234567890abcdef1234567890abcdef1234."
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(fb.FestivalBundleError) as ctx2:
                fb.build_festival_bundle(manifest_path, asset_root=root)
            self.assertEqual(ctx2.exception.exit_code, 1)


    def test_peer_review_rejects_homoglyph_and_zwsp_canon_evasion(self) -> None:
        """Peer-review regression: Cyrillic/Greek/Latin confusables + ZWSP/Hangul fillers cannot evade Canon/policy checks."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest_path, _, _ = _make_valid_workspace(root)
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            # Obfuscated "Kora is Mileo's sister" using Cyrillic/ZWSP/Latin confusables
            data["synopsis"] = "Book 1 (2027). K\u043era Vega is Mile\u043e's s\u0131\u200Bster."
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(fb.FestivalBundleError) as ctx:
                fb.build_festival_bundle(manifest_path, asset_root=root)
            self.assertEqual(ctx.exception.exit_code, 1)

            # Obfuscated AI voice claim with Braille/Hangul filler
            data["synopsis"] = "Book 1 (2027). Featuring A\u2800I v\u043e\u0131ce narration."
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(fb.FestivalBundleError) as ctx2:
                fb.build_festival_bundle(manifest_path, asset_root=root)
            self.assertEqual(ctx2.exception.exit_code, 1)

    def test_peer_review_rejects_bool_as_int_and_infinity_json(self) -> None:
        """Peer-review regression: JSON Infinity/-Infinity and Python bool-as-int values fail closed."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest_path, _, _ = _make_valid_workspace(root)
            raw = manifest_path.read_text(encoding="utf-8").replace("-14.0", "Infinity")
            manifest_path.write_text(raw, encoding="utf-8")
            rc = preqc.main([
                "festival-bundle",
                "--manifest", str(manifest_path),
                "--asset-root", str(root),
            ])
            self.assertEqual(rc, 2)

            # Restore and inject bool where integer resolution/size is expected
            manifest_path2, _, _ = _make_valid_workspace(root / "sub")
            data = json.loads(manifest_path2.read_text(encoding="utf-8"))
            data["tech_specs"]["resolution"]["width"] = True
            manifest_path2.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(fb.FestivalBundleError) as ctx:
                fb.build_festival_bundle(manifest_path2, asset_root=root / "sub")
            self.assertIn(ctx.exception.exit_code, (1, 2))

    def test_peer_review_rejects_secret_key_names_and_private_key_blocks(self) -> None:
        """Peer-review regression: forbidden secret key names and PEM private-key blocks are rejected."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest_path, _, _ = _make_valid_workspace(root)
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            data["api_key"] = "not-allowed-even-if-short"
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(fb.FestivalBundleError) as ctx:
                fb.build_festival_bundle(manifest_path, asset_root=root)
            self.assertEqual(ctx.exception.exit_code, 1)

            del data["api_key"]
            data["synopsis"] = "Book 1 (2027). -----BEGIN PRIVATE KEY-----"
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(fb.FestivalBundleError) as ctx2:
                fb.build_festival_bundle(manifest_path, asset_root=root)
            self.assertEqual(ctx2.exception.exit_code, 1)

    def test_peer_review_rejects_fifo_non_regular_asset_without_blocking(self) -> None:
        """Peer-review regression: FIFO special file in asset_root fails closed without hanging (O_NONBLOCK)."""
        if not hasattr(os, "mkfifo"):
            self.skipTest("mkfifo unavailable on platform")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest_path, _, _ = _make_valid_workspace(root)
            fifo_path = root / "masters" / "trap.mp4"
            os.mkfifo(fifo_path)
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            data["assets"][0]["path"] = "masters/trap.mp4"
            manifest_path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(fb.FestivalBundleError) as ctx:
                fb.build_festival_bundle(manifest_path, asset_root=root)
            self.assertEqual(ctx.exception.exit_code, 2)


if __name__ == "__main__":
    unittest.main()
