#!/usr/bin/env python3
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

import pipeline


class FakeHTTPResponse:
    def __init__(self, payload: dict):
        self._data = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class TestResonanceMerchPipeline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.renders = self.root / "renders"
        (self.renders / "keyart_web_book2").mkdir(parents=True)
        (self.renders / "qc_frames").mkdir(parents=True)

        # Create approved 16:9 and 9:16 renders + excluded qc frame
        Image.new("RGB", (640, 360), (30, 60, 140)).save(
            self.renders / "keyart_web_book2" / "KA01_loc_neo_citania_glass_16x9.png"
        )
        Image.new("RGB", (360, 640), (90, 30, 130)).save(
            self.renders / "keyart_web_book2" / "VKA07_kora_portrait_9x16.png"
        )
        Image.new("RGB", (320, 180), (200, 10, 10)).save(
            self.renders / "qc_frames" / "should_be_ignored.png"
        )
        self.manifest = self.root / "candidates.json"
        self.mockups = self.root / "mockups"

    def tearDown(self):
        self.tmp.cleanup()

    def test_scan_creates_candidates_and_excludes_qc(self):
        res = pipeline.scan_renders(self.renders, self.manifest, self.mockups, limit=8)
        self.assertEqual(res["scanned_files"], 2)
        self.assertEqual(res["added"], 4)

        data = json.loads(self.manifest.read_text(encoding="utf-8"))
        cands = list(data["candidates"].values())
        self.assertEqual(len(cands), 4)
        types = {c["product_type"] for c in cands}
        self.assertEqual(types, {"poster_matte", "mug_ceramic", "tee_unisex", "sticker_kiss_cut"})

        # Verify generated WebP mockups exist and stay < 300 KB
        for f in self.mockups.glob("*.webp"):
            self.assertLess(f.stat().st_size, 300_000)
            with Image.open(f) as im:
                self.assertEqual(im.size, (640, 480))

        # Idempotent second scan adds 0
        res2 = pipeline.scan_renders(self.renders, self.manifest, self.mockups, limit=8)
        self.assertEqual(res2["added"], 0)

    def test_sign_off_gate_and_dry_run_publish(self):
        pipeline.scan_renders(self.renders, self.manifest, self.mockups, limit=2)
        data = json.loads(self.manifest.read_text(encoding="utf-8"))
        cid = next(iter(data["candidates"].keys()))

        # Cannot publish before Nico sign-off
        with self.assertRaises(ValueError):
            pipeline.publish_candidate(self.manifest, cid)

        signed = pipeline.sign_candidate(self.manifest, cid, signer="Nico Pez")
        self.assertEqual(signed["status"], "approved_nico")
        self.assertIsNotNone(signed["nico_signed_at"])

        pub = pipeline.publish_candidate(self.manifest, cid, api_key=None, live=False, phase_0=True)
        self.assertEqual(pub["mode"], "dry_run")
        self.assertTrue(pub["phase_0_no_checkout"])
        self.assertEqual(pub["status"], "published_draft_dryrun")
        self.assertTrue(pub["payload"]["sync_product"]["is_ignored"])

    def test_live_printful_publish_mocked(self):
        pipeline.scan_renders(self.renders, self.manifest, self.mockups, limit=1)
        data = json.loads(self.manifest.read_text(encoding="utf-8"))
        cid = next(iter(data["candidates"].keys()))
        pipeline.sign_candidate(self.manifest, cid)

        with mock.patch("urllib.request.urlopen", return_value=FakeHTTPResponse({"code": 200, "result": {"id": 987654}})) as m:
            pub = pipeline.publish_candidate(self.manifest, cid, api_key="pf_test_key", live=True, phase_0=True)
            self.assertEqual(pub["mode"], "printful_live_draft")
            self.assertEqual(pub["status"], "published_draft")
            self.assertTrue(m.called)
            req = m.call_args[0][0]
            self.assertIn("/store/products", req.full_url)
            self.assertEqual(req.get_header("Authorization"), "Bearer pf_test_key")

    def test_export_seed_sql(self):
        pipeline.scan_renders(self.renders, self.manifest, self.mockups, limit=2)
        out_sql = self.root / "seed.sql"
        n = pipeline.export_seed_sql(self.manifest, out_sql)
        self.assertEqual(n, 2)
        sql = out_sql.read_text(encoding="utf-8")
        self.assertIn("INSERT OR IGNORE INTO candidates", sql)


if __name__ == "__main__":
    unittest.main()
