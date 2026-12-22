#!/usr/bin/env python3
"""Offline unit tests for Studio Pulse brand partitioning, live-feed-render.js, build.mjs, and studio_pulse_gate.py."""

from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(TESTS_DIR)
SITE_DIR = os.path.dirname(TOOLS_DIR)
REPO_ROOT = os.path.dirname(SITE_DIR)

GATE_CLI = os.path.join(TOOLS_DIR, "studio_pulse_gate.py")
FEED_PATH = os.path.join(SITE_DIR, "src", "data", "live-feed.json")
RENDERER_PATH = os.path.join(SITE_DIR, "src", "assets", "js", "live-feed-render.js")
BUILD_SCRIPT = os.path.join(SITE_DIR, "build.mjs")
CANON_PATH = os.path.join(REPO_ROOT, "canon", "v7.1", "canon_facts.json")
DIST_DIR = os.path.join(SITE_DIR, "dist")

if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

import studio_pulse_gate as spg  # noqa: E402


class StudioPulseGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        proc = subprocess.run(
            ["node", BUILD_SCRIPT],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise AssertionError(f"build.mjs failed:\n{proc.stdout}\n{proc.stderr}")

    def _load_real_feed(self) -> dict:
        with open(FEED_PATH, "r", encoding="utf-8") as fh:
            return json.load(fh)

    def _run_gate_on_dict(self, feed_obj: dict, *, strict: bool = True, dist_dir: str | None = None) -> dict:
        with tempfile.TemporaryDirectory() as td:
            fpath = os.path.join(td, "live-feed.json")
            with open(fpath, "w", encoding="utf-8") as fh:
                json.dump(feed_obj, fh, ensure_ascii=False, indent=2)
            return spg.audit_studio_pulse(
                fpath,
                canon_path=CANON_PATH,
                dist_dir=dist_dir,
                strict=strict,
            )

    def _run_node_renderer(self, opts: dict, feed_obj: dict) -> dict:
        script = (
            "const fs = require('fs');\n"
            "const R = require(process.argv[1]);\n"
            "const opts = JSON.parse(process.argv[2]);\n"
            "const feed = JSON.parse(process.argv[3]);\n"
            "const items = R.itemsFor(feed, opts);\n"
            "const html = R.renderBoardHtml(opts, feed);\n"
            "console.log(JSON.stringify({ ids: items.map(i => i.id), domains: items.map(i => i.domain), html }));\n"
        )
        proc = subprocess.run(
            ["node", "-e", script, RENDERER_PATH, json.dumps(opts), json.dumps(feed_obj)],
            capture_output=True,
            text=True,
            check=True,
        )
        return json.loads(proc.stdout)

    # --- 1. Live repo feed & CLI strict pass ---

    def test_real_live_feed_passes_gate_strict_json_cli(self):
        proc = subprocess.run(
            [sys.executable, GATE_CLI, "--strict", "--require-dist", "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"Gate failed:\n{proc.stdout}\n{proc.stderr}")
        rep = json.loads(proc.stdout)
        self.assertEqual(rep["status"], "PASS")
        self.assertEqual(rep["summary"]["errors"], 0)
        self.assertEqual(rep["summary"]["warnings"], 0)
        self.assertGreaterEqual(rep["summary"]["domains"]["literary"], 1)
        self.assertGreaterEqual(rep["summary"]["domains"]["cinema"], 1)
        self.assertTrue(rep["summary"]["dist"]["dist_checked"])
        self.assertGreaterEqual(rep["summary"]["dist"]["boards_checked"], 2)

    # --- 2. Domain filtering in live-feed-render.js ---

    def test_renderer_default_filters_out_sandbox_entries(self):
        feed = self._load_real_feed()
        res = self._run_node_renderer({}, feed)
        self.assertTrue(res["ids"], "Expected literary/cinema items in default render")
        self.assertNotIn("sandbox", res["domains"])
        self.assertTrue(all(d in ("literary", "cinema") for d in res["domains"]))
        self.assertNotIn("GoalChain", res["html"])
        self.assertNotIn("Solana", res["html"])
        self.assertNotIn('data-domain="sandbox"', res["html"])

    def test_renderer_literary_surface_hard_wall_blocks_sandbox_override(self):
        feed = self._load_real_feed()
        res = self._run_node_renderer(
            {"surface": "literary", "domains": "all", "includeSandbox": True},
            feed,
        )
        self.assertNotIn("sandbox", res["domains"])
        self.assertNotIn("matchday-devnet", res["ids"])
        self.assertNotIn('data-domain="sandbox"', res["html"])

    def test_renderer_explicit_sandbox_domain_works_on_non_literary_surface(self):
        feed = self._load_real_feed()
        res = self._run_node_renderer({"domains": "sandbox"}, feed)
        self.assertTrue(res["ids"], "Expected sandbox items when explicitly requested")
        self.assertTrue(all(d == "sandbox" for d in res["domains"]))
        self.assertIn("matchday-devnet", res["ids"])

    def test_renderer_fail_closed_drops_items_without_domain(self):
        feed = copy.deepcopy(self._load_real_feed())
        feed["items"].insert(
            0,
            {
                "id": "undomained-leak",
                "title": "Undomained Crypto Test",
                "status": "wip",
                "kind": "product",
                "url": None,
                "deadline": None,
                "updated": "2026-12-22",
                "blurb": "Should never appear on literary boards without a valid domain.",
                "provisional": True,
            },
        )
        res = self._run_node_renderer({}, feed)
        self.assertNotIn("undomained-leak", res["ids"])

    # --- 3. Literary surface brand wall & stale clutter rejection ---

    def test_gate_rejects_crypto_and_goalchain_leak_on_literary_entry(self):
        feed = copy.deepcopy(self._load_real_feed())
        feed["items"][0]["blurb"] = (
            "Fractured Code on GoalChain with Solana wallet and NFT token rewards for readers."
        )
        rep = self._run_gate_on_dict(feed)
        self.assertEqual(rep["status"], "FAIL")
        codes = {f["code"] for f in rep["findings"]}
        self.assertIn("brand-goalchain", codes)
        self.assertIn("brand-solana", codes)
        self.assertIn("brand-wallet", codes)
        self.assertIn("brand-nft", codes)
        self.assertIn("brand-tokens", codes)

    def test_gate_rejects_stale_hackathon_and_gate2_clutter_on_literary_entry(self):
        feed = copy.deepcopy(self._load_real_feed())
        feed["items"][0]["blurb"] = (
            "Gate 2 signed off on manuscript; submitted to PixLight hackathon and Vultr Agent Rush."
        )
        rep = self._run_gate_on_dict(feed)
        self.assertEqual(rep["status"], "FAIL")
        codes = {f["code"] for f in rep["findings"]}
        self.assertIn("pulse-internal-gate-jargon", codes)
        self.assertIn("pulse-stale-hackathon", codes)

    def test_gate_rejects_store_names_exact_dates_and_canon_drift(self):
        feed = copy.deepcopy(self._load_real_feed())
        feed["items"][0]["blurb"] = (
            "Fractured Code (12 chapters) launches March 15, 2027 on Amazon Kindle for $4.99. "
            "Kora Vega is Mileo's sister in Neo-Veridia."
        )
        rep = self._run_gate_on_dict(feed)
        self.assertEqual(rep["status"], "FAIL")
        codes = {f["code"] for f in rep["findings"]}
        self.assertIn("canon-chapter-count", codes)
        self.assertIn("release-exact-month-day-2027", codes)
        self.assertIn("store-amazon", codes)
        self.assertIn("store-kindle", codes)
        self.assertIn("canon-price-drift", codes)
        self.assertIn("canon-neo-veridia", codes)
        self.assertIn("canon-kora-mileo-partner-drift", codes)

    def test_gate_rejects_sandbox_investment_and_mainnet_claims(self):
        feed = copy.deepcopy(self._load_real_feed())
        sandbox_item = next(i for i in feed["items"] if i["domain"] == "sandbox")
        sandbox_item["blurb"] = "Join our presale investment for mainnet SOL yield rewards."
        rep = self._run_gate_on_dict(feed)
        self.assertEqual(rep["status"], "FAIL")
        codes = {f["code"] for f in rep["findings"]}
        self.assertIn("play-presale", codes)
        self.assertIn("play-investment", codes)
        self.assertIn("play-mainnet-sol", codes)
        self.assertIn("play-yield", codes)

    def test_gate_rejects_missing_domain_and_kind_mismatch(self):
        feed = copy.deepcopy(self._load_real_feed())
        del feed["items"][0]["domain"]
        feed["items"][1]["kind"] = "hackathon"
        rep = self._run_gate_on_dict(feed)
        self.assertEqual(rep["status"], "FAIL")
        codes = {f["code"] for f in rep["findings"]}
        self.assertIn("schema-domain-invalid", codes)
        self.assertIn("domain-kind-mismatch", codes)

    def test_gate_rejects_out_of_order_chronology(self):
        feed = copy.deepcopy(self._load_real_feed())
        # Swap newest item to the bottom so order breaks
        feed["items"][0], feed["items"][3] = feed["items"][3], feed["items"][0]
        rep = self._run_gate_on_dict(feed)
        self.assertEqual(rep["status"], "FAIL")
        codes = {f["code"] for f in rep["findings"]}
        self.assertIn("chrono-out-of-order", codes)

    def test_gate_warns_cinema_missing_made_with_ai_and_escalates_in_strict(self):
        feed = copy.deepcopy(self._load_real_feed())
        cinema_item = next(i for i in feed["items"] if i["domain"] == "cinema")
        cinema_item["blurb"] = "Official teaser trailer and visual clips adapted from Fractured Code."
        rep_non_strict = self._run_gate_on_dict(feed, strict=False)
        self.assertEqual(rep_non_strict["status"], "WARN")
        self.assertIn("cinema-ai-label-missing", {f["code"] for f in rep_non_strict["findings"]})

        rep_strict = self._run_gate_on_dict(feed, strict=True)
        self.assertEqual(rep_strict["status"], "FAIL")

    # --- 4. build.mjs pre-render verification ---

    def test_build_mjs_prerenders_literary_and_cinema_only_in_dist_boards(self):
        for fname in ("index.html", "live.html"):
            fpath = os.path.join(DIST_DIR, fname)
            self.assertTrue(os.path.isfile(fpath), f"Expected built page {fname}")
            with open(fpath, "r", encoding="utf-8") as fh:
                html_text = fh.read()
            boards = list(spg.LIVE_BOARD_BLOCK_RE.finditer(html_text))
            self.assertEqual(len(boards), 1, f"Expected 1 .live-board in {fname}")
            attrs, inner = boards[0].group(1), boards[0].group(2)
            self.assertIn('data-domains="literary,cinema"', attrs)
            self.assertIn('data-domain="literary"', inner)
            self.assertNotIn('data-domain="sandbox"', inner)
            self.assertNotIn("GoalChain Matchday", inner)
            self.assertNotIn("Solana Devnet", inner)
            self.assertNotIn("Gate 2", inner)
            self.assertNotIn("PixLight", inner)
            self.assertNotIn("Vultr", inner)

    def test_gate_detects_sandbox_injection_in_built_dist(self):
        with tempfile.TemporaryDirectory() as td:
            fake_index = os.path.join(td, "index.html")
            with open(fake_index, "w", encoding="utf-8") as fh:
                fh.write(
                    '<div class="live-board" data-live-feed data-domains="literary,cinema">'
                    '<a class="live-item" data-domain="sandbox"><h3>GoalChain Matchday — Sandbox Demo</h3></a>'
                    "</div>"
                )
            rep = spg.audit_studio_pulse(FEED_PATH, canon_path=CANON_PATH, dist_dir=td, strict=True)
            self.assertEqual(rep["status"], "FAIL")
            codes = {f["code"] for f in rep["findings"]}
            self.assertIn("dist-sandbox-leak", codes)
            self.assertIn("dist-sandbox-title-leak", codes)

    def test_gate_refuses_symlink_feed_and_dist_paths(self):
        with tempfile.TemporaryDirectory() as td:
            feed_link = os.path.join(td, "feed-link.json")
            os.symlink(FEED_PATH, feed_link)
            with self.assertRaises(spg.PulseInputError):
                spg.audit_studio_pulse(feed_link, canon_path=CANON_PATH, dist_dir=None, strict=True)
            proc_feed = subprocess.run(
                [sys.executable, GATE_CLI, "--feed", feed_link, "--no-dist", "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_feed.returncode, 2)
            self.assertIn("symlink", proc_feed.stdout.lower())

            real_dist = os.path.join(td, "real_dist")
            os.makedirs(real_dist)
            dist_link = os.path.join(td, "dist-link")
            os.symlink(real_dist, dist_link)
            for candidate in (dist_link, dist_link + os.sep):
                with self.assertRaises(spg.PulseInputError):
                    spg.audit_studio_pulse(FEED_PATH, canon_path=CANON_PATH, dist_dir=candidate, strict=True)
            proc_dist = subprocess.run(
                [sys.executable, GATE_CLI, "--dist", dist_link, "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_dist.returncode, 2)
            self.assertIn("symlink", proc_dist.stdout.lower())

    def test_gate_rejects_padded_non_canonical_domains_and_invalid_calendar_dates(self):
        for bad_domain in (" Literary ", "SANDBOX", "Cinema"):
            with self.subTest(bad_domain=bad_domain):
                feed = copy.deepcopy(self._load_real_feed())
                feed["items"][0]["domain"] = bad_domain
                rep = self._run_gate_on_dict(feed)
                self.assertEqual(rep["status"], "FAIL")
                self.assertIn("schema-domain-invalid", {f["code"] for f in rep["findings"]})

        for bad_date in ("2027-02-30", "2027-02-29", "2027-13-01", "2027-2-8", "2027-02-08\n"):
            with self.subTest(bad_date=bad_date):
                feed = copy.deepcopy(self._load_real_feed())
                feed["updated"] = bad_date
                feed["items"][0]["updated"] = bad_date
                rep = self._run_gate_on_dict(feed)
                self.assertEqual(rep["status"], "FAIL")
                codes = {f["code"] for f in rep["findings"]}
                self.assertIn("schema-updated-invalid", codes)
                self.assertIn("schema-item-updated-invalid", codes)


if __name__ == "__main__":
    unittest.main()
