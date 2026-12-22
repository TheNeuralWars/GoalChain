"""Unit and integration tests for tools.neural_wars_pipeline.qc_reviewer."""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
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

    def test_security_symlinks_uri_scheme_unicode_and_collision_hardening(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            renders = root / "renders café"
            renders.mkdir()
            (renders / "escena_ñ #1.jpg").write_bytes(b"\xff\xd8\xff\xd9")
            (renders / "javascript:alert(1).png").write_bytes(b"\x89PNG\r\n\x1a\n")
            # Colliding rel_path -> id (a__b.jpg vs a/b.jpg)
            (renders / "a__b.jpg").write_bytes(b"\xff\xd8\xff\xd9")
            sub = renders / "a"
            sub.mkdir()
            (sub / "b.jpg").write_bytes(b"\xff\xd8\xff\xd9")

            # Outside file symlink (traversal attempt) and broken symlink
            outside = root / "secret.png"
            outside.write_bytes(b"\x89PNG\r\n\x1a\n")
            (renders / "escape.png").symlink_to(outside)
            (renders / "broken.jpg").symlink_to(root / "does_not_exist.jpg")

            out_html = root / "qc_ñ.html"
            out_json = root / "qc_ñ.json"
            manifest = qc_reviewer.generate_qc_review(
                input_dir=renders,
                output_html=out_html,
                export_manifest_path=out_json,
            )
            # Only the 4 real in-root media files should be scanned (symlinks excluded)
            self.assertEqual(manifest["summary"]["total"], 4)
            ids = [a["id"] for a in manifest["assets"]]
            self.assertEqual(len(ids), len(set(ids)), "Asset IDs must be unique even on a/b vs a__b collision")

            by_name = {a["filename"]: a for a in manifest["assets"]}
            # ':' MUST be percent-encoded in relative src to prevent URI scheme injection
            self.assertNotIn(":", by_name["javascript:alert(1).png"]["src"])
            self.assertIn("%3A", by_name["javascript:alert(1).png"]["src"])
            # Unicode and '#' safely percent-encoded
            self.assertIn("%23", by_name["escena_ñ #1.jpg"]["src"])
            self.assertNotIn(" ", by_name["escena_ñ #1.jpg"]["src"])

    def test_multi_cycle_archival_restoration_overwrite_and_error_handling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            renders = root / "renders"
            renders.mkdir()
            shot1 = renders / "FC-S01-01.jpg"
            shot2 = renders / "FC-S01-02.jpg"
            shot1.write_bytes(b"\xff\xd8\xff\xd9")
            shot2.write_bytes(b"\xff\xd8\xff\xd9")

            # Cycle 1: manifest with archived review from cycle 0
            m1_path = root / "m1.json"
            m1_path.write_text(
                json.dumps({
                    "schema_version": "1.0.0",
                    "reviewer": "Director Neural",
                    "assets": [
                        {"id": "FC-S01-01.jpg", "filename": "FC-S01-01.jpg", "status": "PASS", "keeper": True, "notes": "Keep"},
                    ],
                    "archived_reviews": [
                        {"id": "FC-S01-02.jpg", "filename": "FC-S01-02.jpg", "status": "PASS_WITH_NOTES", "notes": "Restored!"},
                        {"id": "FC-S01-99.jpg", "filename": "FC-S01-99.jpg", "status": "FAIL", "notes": "Still archived"},
                    ],
                }),
                encoding="utf-8",
            )
            out_html = root / "qc.html"
            out_m2 = root / "m2.json"
            m2 = qc_reviewer.generate_qc_review(
                input_dir=renders,
                output_html=out_html,
                existing_manifest_path=m1_path,
                export_manifest_path=out_m2,
            )
            by_id = {a["id"]: a for a in m2["assets"]}
            # FC-S01-02 reappeared on disk -> restored from archived_reviews!
            self.assertEqual(by_id["FC-S01-02.jpg"]["status"], "PASS_WITH_NOTES")
            self.assertEqual(by_id["FC-S01-02.jpg"]["notes"], "Restored!")
            # FC-S01-99 still absent -> preserved across cycles!
            self.assertEqual([a["id"] for a in m2["archived_reviews"]], ["FC-S01-99.jpg"])

            # Silent overwrite protection without --overwrite -> exit code 2
            err_ow = io.StringIO()
            with redirect_stderr(err_ow):
                rc_ow = qc_reviewer.main(["-i", str(renders), "-o", str(out_html)])
            self.assertEqual(rc_ow, 2)
            self.assertIn("--overwrite", err_ow.getvalue())

            # Succeeds with --overwrite
            out_ok = io.StringIO()
            with redirect_stdout(out_ok):
                rc_ok = qc_reviewer.main(["-i", str(renders), "-o", str(out_html), "--overwrite"])
            self.assertEqual(rc_ok, 0)

            # Malformed manifest JSON -> exit code 2 (no traceback)
            bad_m = root / "bad_manifest.json"
            bad_m.write_text("{not valid json", encoding="utf-8")
            err_bm = io.StringIO()
            with redirect_stderr(err_bm):
                rc_bm = qc_reviewer.main(["-i", str(renders), "-o", str(root / "new.html"), "-m", str(bad_m)])
            self.assertEqual(rc_bm, 2)

            # Missing or malformed --ledger -> exit code 2 (no silent ignore)
            err_ml = io.StringIO()
            with redirect_stderr(err_ml):
                rc_ml = qc_reviewer.main(["-i", str(renders), "-o", str(root / "new2.html"), "--ledger", str(root / "nope.json")])
            self.assertEqual(rc_ml, 2)

            bad_l = root / "bad_ledger.json"
            bad_l.write_text("[1, 2, 3]", encoding="utf-8")
            err_bl = io.StringIO()
            with redirect_stderr(err_bl):
                rc_bl = qc_reviewer.main(["-i", str(renders), "-o", str(root / "new3.html"), "--ledger", str(bad_l)])
            self.assertEqual(rc_bl, 2)

            # Empty directory warns on stderr and succeeds cleanly
            empty_dir = root / "empty"
            empty_dir.mkdir()
            err_e, out_e = io.StringIO(), io.StringIO()
            with redirect_stderr(err_e), redirect_stdout(out_e):
                rc_e = qc_reviewer.main(["-i", str(empty_dir), "-o", str(root / "empty.html")])
            self.assertEqual(rc_e, 0)
            self.assertIn("Warning:", err_e.getvalue())

            # --version exits 0
            v_buf = io.StringIO()
            with redirect_stdout(v_buf):
                rc_v = qc_reviewer.main(["--version"])
            self.assertEqual(rc_v, 0)
            self.assertIn(qc_reviewer.TOOL_NAME, v_buf.getvalue())

            # Verify JS modal close clears data-current-id so reopening same asset renders media
            js_src = qc_reviewer.load_reviewer_js()
            self.assertIn('removeAttribute("data-current-id")', js_src)
            self.assertIn("Object.create(null)", js_src)


if __name__ == "__main__":
    unittest.main()
