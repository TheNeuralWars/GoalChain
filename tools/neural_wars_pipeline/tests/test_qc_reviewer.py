"""Unit and integration tests for tools.neural_wars_pipeline.qc_reviewer."""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from tools.neural_wars_pipeline import qc_reviewer

REPO_ROOT = Path(__file__).resolve().parents[3]


class TestQcReviewerCore(unittest.TestCase):
    def test_parse_scene_shot_tags(self) -> None:
        self.assertEqual(
            qc_reviewer.parse_scene_shot_tags("FC-S01-01.jpg"),
            ("FC-S01", "FC-S01-01", "still"),
        )
        self.assertEqual(
            qc_reviewer.parse_scene_shot_tags("FC-S06A_cut_v1.mp4"),
            ("FC-S06A", "FC-S06A_cut_v1", "scene_cut"),
        )
        self.assertEqual(
            qc_reviewer.parse_scene_shot_tags("FC-S03_poster.jpg"),
            ("FC-S03", "FC-S03_poster", "poster"),
        )
        self.assertEqual(
            qc_reviewer.parse_scene_shot_tags("teaser_clip.mp4"),
            ("", "teaser_clip", "clip"),
        )

    def test_round_trip_manifest_merge_and_archival(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            renders = root / "renders"
            renders.mkdir()
            (renders / "FC-S01-01.jpg").write_bytes(b"\xff\xd8\xff\xd9")
            (renders / "FC-S01-02.jpg").write_bytes(b"\xff\xd8\xff\xd9")
            (renders / "FC-S01_cut_v1.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42")
            (renders / "FC-S01_poster.jpg").write_bytes(b"\xff\xd8\xff\xd9")

            existing = {
                "schema_version": "1.0.0",
                "reviewer": "Director Neural",
                "assets": [
                    {
                        "id": "FC-S01-01.jpg",
                        "filename": "FC-S01-01.jpg",
                        "status": "PASS",
                        "keeper": True,
                        "notes": "Green eyes & face lock spot on. </script> test",
                        "updated_at": "2026-12-20T12:00:00Z",
                    },
                    {
                        "id": "FC-S01-99.jpg",
                        "filename": "FC-S01-99.jpg",
                        "status": "FAIL",
                        "keeper": False,
                        "notes": "Old regen shot removed from disk",
                    },
                ],
            }

            out_html = root / "review.html"
            manifest_in = root / "prev_manifest.json"
            manifest_out = root / "merged_manifest.json"
            manifest_in.write_text(json.dumps(existing), encoding="utf-8")

            merged = qc_reviewer.generate_qc_review(
                input_dir=renders,
                output_html=out_html,
                existing_manifest_path=manifest_in,
                export_manifest_path=manifest_out,
                title="Test QC Pack",
            )

            self.assertEqual(merged["schema_version"], "1.0.0")
            self.assertEqual(merged["reviewer"], "Director Neural")
            self.assertEqual(merged["summary"]["total"], 4)
            self.assertEqual(merged["summary"]["pass"], 1)
            self.assertEqual(merged["summary"]["unreviewed"], 3)
            self.assertEqual(merged["summary"]["keepers"], 1)
            self.assertIn("Made with AI", merged["ai_disclosure"])

            by_id = {a["id"]: a for a in merged["assets"]}
            self.assertEqual(by_id["FC-S01-01.jpg"]["status"], "PASS")
            self.assertTrue(by_id["FC-S01-01.jpg"]["keeper"])
            self.assertIn("</script>", by_id["FC-S01-01.jpg"]["notes"])
            # Video should automatically pair with scene poster
            self.assertTrue(by_id["FC-S01_cut_v1.mp4"]["poster_src"].endswith("FC-S01_poster.jpg"))

            # Removed reviewed entry preserved under archived_reviews
            self.assertEqual(len(merged["archived_reviews"]), 1)
            self.assertEqual(merged["archived_reviews"][0]["id"], "FC-S01-99.jpg")

            # Verify generated HTML is self-contained & properly escapes </script>
            html_text = out_html.read_text(encoding="utf-8")
            self.assertNotIn("https://cdn", html_text)
            self.assertNotIn("http://cdn", html_text)
            m_json = re.search(
                r'<script id="qc-initial-manifest" type="application/json">(.*?)</script>',
                html_text,
                re.DOTALL,
            )
            self.assertIsNotNone(m_json)
            embedded_manifest = json.loads(m_json.group(1))
            self.assertEqual(embedded_manifest["summary"], merged["summary"])

            # Verify extracted inline JS passes `node --check` if node is available
            if shutil.which("node"):
                scripts = re.findall(r"<script>\n(.*?)\n</script>", html_text, re.DOTALL)
                self.assertEqual(len(scripts), 1)
                extracted_js = root / "extracted_app.js"
                extracted_js.write_text(scripts[0], encoding="utf-8")
                res = subprocess.run(
                    ["node", "--check", str(extracted_js)],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(res.returncode, 0, f"node --check failed: {res.stderr}")

    def test_standalone_js_asset_passes_node_check(self) -> None:
        js_path = Path(qc_reviewer.__file__).resolve().parent / "templates" / "qc_reviewer_app.js"
        self.assertTrue(js_path.is_file())
        if not shutil.which("node"):
            self.skipTest("node binary not available")
        res = subprocess.run(["node", "--check", str(js_path)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, f"node --check failed: {res.stderr}")

    def test_generate_sample_review_against_real_film_draft_assets(self) -> None:
        film_draft_dir = REPO_ROOT / "docs" / "assets" / "img" / "neuralwars" / "film_draft"
        ledger_path = REPO_ROOT / "docs" / "publishing" / "the_neural_wars_trilogy" / "FILM" / "ledger.json"
        self.assertTrue(film_draft_dir.is_dir(), f"Missing real asset dir: {film_draft_dir}")

        with tempfile.TemporaryDirectory() as tmp:
            out_html = Path(tmp) / "film_draft_qc.html"
            out_json = Path(tmp) / "film_draft_qc.json"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = qc_reviewer.main([
                    "--input-dir", str(film_draft_dir),
                    "--ledger", str(ledger_path),
                    "--output", str(out_html),
                    "--export-manifest", str(out_json),
                    "--title", "Fractured Code — Film Draft QC",
                ])
            self.assertEqual(rc, 0)
            self.assertTrue(out_html.is_file())
            self.assertTrue(out_json.is_file())

            manifest = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertGreaterEqual(manifest["summary"]["total"], 20)
            videos = [a for a in manifest["assets"] if a["media_type"] == "video"]
            self.assertGreaterEqual(len(videos), 8)
            s01_cut = next(a for a in videos if a["filename"] == "FC-S01_cut_v1.mp4")
            self.assertEqual(s01_cut["scene"], "FC-S01")
            self.assertEqual(s01_cut["scene_title"], "Sector 17 Link Cut")
            self.assertTrue(s01_cut["poster_src"].endswith("FC-S01_poster.jpg"))


if __name__ == "__main__":
    unittest.main()
