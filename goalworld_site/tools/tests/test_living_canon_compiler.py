#!/usr/bin/env python3
"""Comprehensive unit & regression tests for living_canon_compiler.py (Canon v7.1)."""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import io
import json
import os
import pathlib
import re
import shutil
import sys
import tempfile
import unittest

TOOLS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE_DIR = os.path.dirname(TOOLS_DIR)
REPO_ROOT = os.path.dirname(SITE_DIR)
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

import living_canon_compiler as lcc  # noqa: E402

REAL_CANON = os.path.join(REPO_ROOT, "canon", "v7.1", "canon_facts.json")
REAL_WORLD_TOKENS = os.path.join(
    REPO_ROOT, "docs", "publishing", "the_neural_wars_trilogy", "FILM", "WORLD_TOKENS.json"
)
REAL_UNIVERSE_CANON = os.path.join(SITE_DIR, "src", "data", "universe-canon.json")
REAL_BANNED_STRINGS = os.path.join(TOOLS_DIR, "banned_strings.json")
REAL_DIST = os.path.join(SITE_DIR, "dist")


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = lcc.main(argv)
    return rc, out.getvalue(), err.getvalue()


def _read_text(path: str) -> str:
    return pathlib.Path(path).read_text(encoding="utf-8")


def _write_text(path: str, content: str) -> None:
    pathlib.Path(path).write_text(content, encoding="utf-8")


def _read_json(path: str) -> dict:
    return json.loads(_read_text(path))


def _write_json(path: str, data: object) -> None:
    _write_text(path, json.dumps(data, indent=2, ensure_ascii=False))


class WorkspaceFixtureMixin:
    """Copies all live truth files into an isolated temp workspace for mutation tests."""

    def _clone_workspace(self, tmpdir: str) -> dict[str, str]:
        canon_dst = os.path.join(tmpdir, "canon", "v7.1", "canon_facts.json")
        wt_dst = os.path.join(
            tmpdir, "docs", "publishing", "the_neural_wars_trilogy", "FILM", "WORLD_TOKENS.json"
        )
        uc_dst = os.path.join(tmpdir, "goalworld_site", "src", "data", "universe-canon.json")
        bs_dst = os.path.join(tmpdir, "goalworld_site", "tools", "banned_strings.json")
        dist_dst = os.path.join(tmpdir, "goalworld_site", "dist")

        for src, dst in (
            (REAL_CANON, canon_dst),
            (REAL_WORLD_TOKENS, wt_dst),
            (REAL_UNIVERSE_CANON, uc_dst),
            (REAL_BANNED_STRINGS, bs_dst),
        ):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)

        for rel in ("book.html", "universe.html", "book/index.html", "universe/index.html"):
            src = os.path.join(REAL_DIST, rel)
            if os.path.isfile(src):
                dst = os.path.join(dist_dst, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)

        zip_src = os.path.join(REAL_DIST, "assets", "img", "press", "press-kit.zip")
        if os.path.isfile(zip_src):
            zip_dst = os.path.join(dist_dst, "assets", "img", "press", "press-kit.zip")
            os.makedirs(os.path.dirname(zip_dst), exist_ok=True)
            shutil.copy2(zip_src, zip_dst)

        return {
            "repo_root": tmpdir,
            "canon": canon_dst,
            "world_tokens": wt_dst,
            "universe_canon": uc_dst,
            "banned_strings": bs_dst,
            "dist": dist_dst,
        }

    def _run_on_workspace(
        self, paths: dict[str, str], extra_args: list[str] | None = None
    ) -> tuple[int, dict]:
        argv = [
            "--repo-root",
            paths["repo_root"],
            "--canon",
            paths["canon"],
            "--world-tokens",
            paths["world_tokens"],
            "--universe-canon",
            paths["universe_canon"],
            "--banned-strings",
            paths["banned_strings"],
            "--dist",
            paths["dist"],
            "--strict",
            "--json",
        ]
        if extra_args:
            argv.extend(extra_args)
        rc, out, _ = _run_cli(argv)
        return rc, json.loads(out)


class TestLivingCanonCompilerRealRepo(unittest.TestCase):
    """Positive end-to-end verification against the live repository."""

    def test_real_repo_strict_pass_json(self) -> None:
        rc, out, err = _run_cli(["--strict", "--json"])
        self.assertEqual(rc, 0, msg=f"stderr={err}\nstdout={out}")
        data = json.loads(out)
        self.assertEqual(data["verdict"], "PASS")
        self.assertEqual(data["canon_version"], "7.1")
        self.assertTrue(data["strict"])
        self.assertEqual(data["summary"]["errors"], 0)
        self.assertEqual(data["summary"]["warnings"], 0)
        self.assertEqual(data["summary"]["targets_total"], 6)
        self.assertEqual(data["summary"]["targets_passed"], 6)
        self.assertEqual(len(data["canon_digest_sha256"]), 64)
        by_id = {t["id"]: t for t in data["targets"]}
        self.assertTrue(by_id["dist_literary_surfaces"]["metrics"]["kit_10366763_verified"])
        self.assertTrue(by_id["dist_literary_surfaces"]["metrics"]["pricing_pair_verified"])
        self.assertGreaterEqual(by_id["universe_canon"]["metrics"]["world_tokens_crossrefs"], 6)

    def test_real_repo_strict_pass_human_output(self) -> None:
        rc, out, err = _run_cli(["--strict"])
        self.assertEqual(rc, 0, msg=f"stderr={err}\nstdout={out}")
        self.assertIn("VERDICT: PASS", out)
        for target_id in (
            "canon_schema",
            "world_tokens",
            "universe_canon",
            "banned_strings",
            "dist_literary_surfaces",
            "play_brand_boundary",
        ):
            self.assertIn(target_id, out)

    def test_emit_manifest_verification(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            manifest_path = os.path.join(tmpdir, "nested", "canon_manifest.json")
            rc, out, err = _run_cli(["--strict", "--json", "--emit-manifest", manifest_path])
            self.assertEqual(rc, 0, msg=f"stderr={err}\nstdout={out}")
            self.assertTrue(os.path.isfile(manifest_path))

            manifest = _read_json(manifest_path)
            expected_sha = hashlib.sha256(pathlib.Path(REAL_CANON).read_bytes()).hexdigest()

            self.assertEqual(manifest["manifest_version"], "1.0.0")
            self.assertEqual(manifest["canon_version"], "7.1")
            self.assertEqual(manifest["verdict"], "PASS")
            self.assertTrue(manifest["strict"])
            self.assertEqual(manifest["canon_digest_sha256"], expected_sha)

            facts = manifest["compiled_facts"]
            self.assertEqual(facts["structure"], "15 chapters + epilogue")
            self.assertEqual(facts["chapters"], 15)
            self.assertTrue(facts["has_epilogue"])
            self.assertEqual(facts["pricing"]["launch_week"], "$0.99 launch week")
            self.assertEqual(facts["pricing"]["regular"], "$3.99 regular")
            self.assertEqual(facts["release_window"], "2027")
            self.assertEqual(facts["city"], "Neo-Citania")
            self.assertEqual(facts["frequencies_hz"]["control_link"], 432)
            self.assertEqual(facts["frequencies_hz"]["awakening_coil"], 528)
            self.assertEqual(facts["kora_vega_relationship"], "partner")
            self.assertEqual(facts["ai_visual_label"], "Made with AI")
            self.assertEqual(facts["waitlist_kit_form_id"], "10366763")
            self.assertEqual(
                set(facts["brand_boundaries"]["literary_surfaces"]),
                {"book", "universe", "press", "reader", "dossier"},
            )

            roles = {a["role"] for a in manifest["artifacts"]}
            for req_role in (
                "canon_facts",
                "world_tokens",
                "universe_canon",
                "banned_strings",
                "dist_literary_book",
                "dist_literary_universe",
            ):
                self.assertIn(req_role, roles)
            for art in manifest["artifacts"]:
                self.assertEqual(len(art["sha256"]), 64)
                self.assertGreater(art["size_bytes"], 0)
                self.assertEqual(art["status"], "verified")


class TestLivingCanonCompilerNegativeDrifts(WorkspaceFixtureMixin, unittest.TestCase):
    """Negative regression tests verifying mechanical detection of every Canon v7.1 & boundary drift."""

    def test_cloned_workspace_baseline_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = self._clone_workspace(tmpdir)
            rc, report = self._run_on_workspace(paths)
            self.assertEqual(rc, 0, msg=json.dumps(report["findings"], indent=2))
            self.assertEqual(report["verdict"], "PASS")

    def test_drift_kora_sister_and_kora_chen(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = self._clone_workspace(tmpdir)
            book_p = os.path.join(paths["dist"], "book.html")
            book_mirror = os.path.join(paths["dist"], "book", "index.html")
            txt = _read_text(book_p).replace(
                "his partner in the resistance", "Mileo's sister in the resistance"
            )
            _write_text(book_p, txt)
            _write_text(book_mirror, txt)

            wt = _read_json(paths["world_tokens"])
            wt["characters"]["kora_vega"]["display_name"] = "Kora Chen"
            _write_json(paths["world_tokens"], wt)

            rc, report = self._run_on_workspace(paths)
            self.assertEqual(rc, 1)
            codes = {f["code"] for f in report["findings"]}
            self.assertIn("canon-kora-sister-or-name-drift", codes)
            self.assertIn("wt-character-name-drift", codes)

    def test_drift_chapter_count(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = self._clone_workspace(tmpdir)
            book_p = os.path.join(paths["dist"], "book.html")
            book_mirror = os.path.join(paths["dist"], "book", "index.html")
            txt = _read_text(book_p).replace("15 chapters + epilogue", "12 chapters + epilogue")
            txt = txt.replace("15 Chapters + Epilogue", "12 Chapters + Epilogue")
            txt = txt.replace("15-Chapter + Epilogue", "12-Chapter + Epilogue")
            txt = txt.replace("fifteen chapters and an epilogue", "twelve chapters and an epilogue")
            txt = txt.replace("Fifteen chapters and an epilogue", "Twelve chapters and an epilogue")
            _write_text(book_p, txt)
            _write_text(book_mirror, txt)

            uc = _read_json(paths["universe_canon"])
            uc["edition"]["structure"] = "18 chapters + epilogue"
            _write_json(paths["universe_canon"], uc)

            rc, report = self._run_on_workspace(paths)
            self.assertEqual(rc, 1)
            codes = {f["code"] for f in report["findings"]}
            self.assertIn("canon-chapter-count-drift", codes)
            self.assertIn("canon-missing-chapter-structure", codes)
            self.assertIn("uc-structure-drift", codes)

    def test_drift_pricing(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = self._clone_workspace(tmpdir)
            book_p = os.path.join(paths["dist"], "book.html")
            book_mirror = os.path.join(paths["dist"], "book", "index.html")
            txt = _read_text(book_p).replace("</main>", "<p>Special price $4.99.</p></main>")
            _write_text(book_p, txt)
            _write_text(book_mirror, txt)

            uc = _read_json(paths["universe_canon"])
            uc["edition"]["regularPrice"] = "$5.99 regular"
            _write_json(paths["universe_canon"], uc)

            rc, report = self._run_on_workspace(paths)
            self.assertEqual(rc, 1)
            codes = {f["code"] for f in report["findings"]}
            self.assertIn("canon-pricing-drift", codes)
            self.assertIn("uc-regular-price-drift", codes)

    def test_drift_store_names_and_preorder(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = self._clone_workspace(tmpdir)
            book_p = os.path.join(paths["dist"], "book.html")
            book_mirror = os.path.join(paths["dist"], "book", "index.html")
            leak = "<p>Pre-order now on Amazon Kindle via KDP or Apple Books.</p></main>"
            txt = _read_text(book_p).replace("</main>", leak)
            _write_text(book_p, txt)
            _write_text(book_mirror, txt)

            rc, report = self._run_on_workspace(paths)
            self.assertEqual(rc, 1)
            codes = {f["code"] for f in report["findings"]}
            self.assertIn("store-amazon", codes)
            self.assertIn("store-kindle", codes)
            self.assertIn("store-kdp", codes)
            self.assertIn("store-apple-books", codes)
            self.assertIn("claim-preorder", codes)

    def test_drift_exact_launch_dates_and_stale_year(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = self._clone_workspace(tmpdir)
            book_p = os.path.join(paths["dist"], "book.html")
            book_mirror = os.path.join(paths["dist"], "book", "index.html")
            leak = (
                "<p>Launching March 15, 2027 (ISO 2027-03-15, Q1 2027, February 2027). "
                "Originally releasing 2026.</p></main>"
            )
            txt = _read_text(book_p).replace("</main>", leak)
            _write_text(book_p, txt)
            _write_text(book_mirror, txt)

            rc, report = self._run_on_workspace(paths)
            self.assertEqual(rc, 1)
            codes = {f["code"] for f in report["findings"]}
            self.assertIn("release-exact-month-day-2027", codes)
            self.assertIn("release-exact-iso-2027", codes)
            self.assertIn("release-exact-quarter-2027", codes)
            self.assertIn("release-exact-month-2027", codes)
            self.assertIn("release-stale-year", codes)

    def test_drift_crypto_brand_boundary_leak_on_literary_surfaces(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = self._clone_workspace(tmpdir)
            book_p = os.path.join(paths["dist"], "book.html")
            book_mirror = os.path.join(paths["dist"], "book", "index.html")
            txt = _read_text(book_p).replace(
                "</main>", "<p>Connect your Solana wallet for GoalChain crypto rewards.</p></main>"
            )
            _write_text(book_p, txt)
            _write_text(book_mirror, txt)

            dossier_p = os.path.join(tmpdir, "dossier.html")
            _write_text(
                dossier_p,
                "<html><body><p>Press dossier mentioning Web3 NFT tokens.</p></body></html>",
            )

            rc, report = self._run_on_workspace(paths, ["--literary-surface", dossier_p])
            self.assertEqual(rc, 1)
            codes = {f["code"] for f in report["findings"]}
            self.assertIn("brand-goalchain", codes)
            self.assertIn("brand-solana", codes)
            self.assertIn("brand-crypto", codes)
            self.assertIn("brand-wallet", codes)
            self.assertIn("brand-web3", codes)
            self.assertIn("brand-nft", codes)
            self.assertIn("brand-tokens", codes)

    def test_drift_neo_veridia_frequencies_and_kit_form(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = self._clone_workspace(tmpdir)

            wt_txt = _read_text(paths["world_tokens"]).replace("surface towers", "Neo-Veridia towers")
            _write_text(paths["world_tokens"], wt_txt)

            uc = _read_json(paths["universe_canon"])
            uc["frequencies"]["control"]["hz"] = 440
            uc["frequencies"]["awakening"]["hz"] = 500
            _write_json(paths["universe_canon"], uc)

            book_p = os.path.join(paths["dist"], "book.html")
            book_mirror = os.path.join(paths["dist"], "book", "index.html")
            btxt = _read_text(book_p).replace("10366763", "99999999")
            _write_text(book_p, btxt)
            _write_text(book_mirror, btxt)

            rc, report = self._run_on_workspace(paths)
            self.assertEqual(rc, 1)
            codes = {f["code"] for f in report["findings"]}
            self.assertIn("canon-neo-veridia-drift", codes)
            self.assertIn("uc-freq-432-drift", codes)
            self.assertIn("uc-freq-528-drift", codes)
            self.assertIn("waitlist-kit-form-10366763-drift", codes)
            self.assertIn("dist-universe-bootstrap-drift", codes)

    def test_drift_mirror_parity_and_banned_strings_downgrade(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = self._clone_workspace(tmpdir)
            book_mirror = os.path.join(paths["dist"], "book", "index.html")
            mtxt = _read_text(book_mirror).replace("</main>", "<p>Solana leak only in mirror</p></main>")
            _write_text(book_mirror, mtxt)

            bs = _read_json(paths["banned_strings"])
            for r in bs["rules"]:
                if r["id"] == "canon-kora-sister":
                    r["severity"] = "warn"
            _write_json(paths["banned_strings"], bs)

            rc, report = self._run_on_workspace(paths)
            self.assertEqual(rc, 1)
            codes = {f["code"] for f in report["findings"]}
            self.assertIn("dist-mirror-parity-drift", codes)
            self.assertIn("brand-solana", codes)
            self.assertIn("bs-required-rule-downgraded", codes)

    def test_play_brand_boundary_allows_disclaimers_and_blocks_leaks(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = self._clone_workspace(tmpdir)
            clean_play = os.path.join(tmpdir, "play_clean.html")
            _write_text(
                clean_play,
                "<html><body><p>GoalChain Matchday runs on Solana Devnet. "
                "No real money, never an investment, no presale, no mainnet SOL, no yield.</p></body></html>",
            )
            rc_ok, rep_ok = self._run_on_workspace(paths, ["--play-surface", clean_play])
            self.assertEqual(rc_ok, 0, msg=json.dumps(rep_ok["findings"], indent=2))

            bad_play = os.path.join(tmpdir, "play_bad.html")
            _write_text(
                bad_play,
                "<html><body><p>No real money, official presale now open! "
                "Send mainnet SOL as an investment for buybacks and revenue-share.</p></body></html>",
            )
            rc_bad, rep_bad = self._run_on_workspace(paths, ["--play-surface", bad_play])
            self.assertEqual(rc_bad, 1)
            codes = {f["code"] for f in rep_bad["findings"]}
            self.assertIn("play-presale", codes)
            self.assertIn("play-mainnet-sol", codes)
            self.assertIn("play-investment", codes)
            self.assertIn("play-buyback", codes)
            self.assertIn("play-revenue-share", codes)

    def test_canon_schema_tamper_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = self._clone_workspace(tmpdir)
            canon = _read_json(paths["canon"])
            canon["structure"]["chapters"] = 12
            canon["release"]["window"] = "2026"
            canon["brand_boundaries"]["literary"]["surfaces"] = ["book", "universe"]
            _write_json(paths["canon"], canon)

            rc, report = self._run_on_workspace(paths)
            self.assertEqual(rc, 1)
            codes = {f["code"] for f in report["findings"]}
            self.assertIn("canon-structure-invalid", codes)
            self.assertIn("canon-release-window", codes)
            self.assertIn("canon-literary-surfaces-incomplete", codes)


class TestLivingCanonCompilerExitCode2(WorkspaceFixtureMixin, unittest.TestCase):
    """Missing files, malformed JSON, and invalid CLI arguments must exit 2."""

    def test_missing_canon_facts_exits_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            missing = os.path.join(tmpdir, "does_not_exist.json")
            rc, out, err = _run_cli(["--canon", missing, "--strict", "--json"])
            self.assertEqual(rc, 2)
            self.assertIn("not found", err)
            payload = json.loads(out)
            self.assertEqual(payload["exit_code"], 2)
            self.assertEqual(payload["verdict"], "ERROR")

    def test_missing_world_tokens_exits_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = self._clone_workspace(tmpdir)
            os.remove(paths["world_tokens"])
            rc, payload = self._run_on_workspace(paths)
            self.assertEqual(rc, 2)
            self.assertEqual(payload["exit_code"], 2)

    def test_missing_universe_canon_exits_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = self._clone_workspace(tmpdir)
            os.remove(paths["universe_canon"])
            rc, payload = self._run_on_workspace(paths)
            self.assertEqual(rc, 2)
            self.assertEqual(payload["exit_code"], 2)

    def test_missing_banned_strings_exits_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = self._clone_workspace(tmpdir)
            os.remove(paths["banned_strings"])
            rc, payload = self._run_on_workspace(paths)
            self.assertEqual(rc, 2)
            self.assertEqual(payload["exit_code"], 2)

    def test_missing_dist_or_book_html_exits_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = self._clone_workspace(tmpdir)
            os.remove(os.path.join(paths["dist"], "book.html"))
            rc, payload = self._run_on_workspace(paths)
            self.assertEqual(rc, 2)
            self.assertEqual(payload["exit_code"], 2)

            shutil.rmtree(paths["dist"])
            rc2, payload2 = self._run_on_workspace(paths)
            self.assertEqual(rc2, 2)
            self.assertEqual(payload2["exit_code"], 2)

    def test_malformed_json_and_unwritable_manifest_dir_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = self._clone_workspace(tmpdir)
            rc_dir, _ = self._run_on_workspace(paths, ["--emit-manifest", tmpdir])
            self.assertEqual(rc_dir, 2)

            _write_text(paths["canon"], "{not valid json")
            rc_bad, payload_bad = self._run_on_workspace(paths)
            self.assertEqual(rc_bad, 2)
            self.assertEqual(payload_bad["exit_code"], 2)

    def test_missing_play_surface_and_bad_cli_flag_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = self._clone_workspace(tmpdir)
            rc_missing, _ = self._run_on_workspace(
                paths, ["--play-surface", os.path.join(tmpdir, "nope.html")]
            )
            self.assertEqual(rc_missing, 2)

        rc_flag, _, _ = _run_cli(["--unknown-flag-xyz"])
        self.assertEqual(rc_flag, 2)


class TestLivingCanonCompilerAdversarialHardening(WorkspaceFixtureMixin, unittest.TestCase):
    """Regression locks for the Opus+Neon adversarial hardening (Unicode, entities, negation, symlink, canaries)."""

    @classmethod
    def setUpClass(cls) -> None:
        res, rs = lcc.compile_canon_schema(_read_json(REAL_CANON), "canon/v7.1/canon_facts.json")
        assert rs is not None and res.status == "PASS", res.to_dict()
        cls.rs = rs

    def _hits(self, text: str, rules) -> set[str]:
        return {f.code for f in lcc._scan_rules(text, rules, target="t", rel_path="p")}

    def test_unicode_normalization_defeats_obfuscation(self) -> None:
        self.assertEqual(lcc.normalize_for_scan("Ｎｅｏ\u2014Ｖｅｒｉｄｉａ"), "Neo-Veridia")
        self.assertEqual(lcc.normalize_for_scan("Go\u200balCh\u00adain"), "GoalChain")
        self.assertEqual(lcc.normalize_for_scan("S\u043el\u0430na"), "Solana")  # Cyrillic о/а homoglyphs
        self.assertEqual(lcc.normalize_for_scan("N\u0435\u03bf-Veridia"), "Neo-Veridia")  # Cyrillic е + Greek ο
        self.assertEqual(lcc.normalize_for_scan(""), "")
        for obf in ("Ｎｅｏ-Ｖｅｒｉｄｉａ", "Neo\u2011Veridia", "N\u200beo-Veridia", "N\u0435\u03bf-Veridia"):
            self.assertTrue(self._hits(obf, [self.rs.city_drift_rule]), obf)
        for obf in ("Ｓｏｌａｎａ", "S\u043el\u0430na", "G\u043e\u0430l\u0421hain"):
            self.assertTrue(self._hits(obf, self.rs.literary_brand_rules), obf)
        self.assertFalse(self._hits("Neo-Citania", [self.rs.city_drift_rule]))

    def test_html_entity_and_percent_decoding_variants(self) -> None:
        variants = lcc._decoded_markup_variants("Go&#97;lCh&#x61;in %53olana")
        self.assertIn("GoalChain %53olana", variants)
        self.assertIn("GoalChain Solana", variants)
        hits = lcc._scan_variants(variants, self.rs.literary_brand_rules, target="t", rel_path="p")
        self.assertGreaterEqual(len(hits), 2)
        self.assertEqual(len({(f.code, f.message.lower()) for f in hits}), len(hits))  # de-duplicated
        self.assertIn("GoalChain", lcc.json_text_blob({"k": ["Go\u0061lChain", {"x": 1}]}))

    def test_html_glued_inline_comment_entity_and_jsonld_evasion_blocked(self) -> None:
        evasive_html = (
            "<html><body>"
            "<p>Goal<span>Chain</span></p>"
            "<p>Sol<!-- split -->ana</p>"
            "<!-- hidden devnet note -->"
            "<a href='https://play&#46;goalworld&#46;fun/app'>link</a>"
            "<noscript>Neo&#45;Veridia</noscript>"
            "<input placeholder='w&#97;llet'>"
            "<script type='application/ld+json'>{\"note\": \"\\u0063rypto\"}</script>"
            "</body></html>"
        )
        findings, _ = lcc._scan_literary_html_surface(
            raw_html=evasive_html,
            rel_path="evasion.html",
            surface_kind="extra",
            ruleset=self.rs,
            ucanon_expected=None,
        )
        codes = {f.code for f in findings}
        for expected in (
            "brand-goalchain",
            "brand-solana",
            "brand-devnet",
            "brand-play-url",
            "canon-neo-veridia-drift",
            "brand-wallet",
            "brand-crypto",
        ):
            self.assertIn(expected, codes)

    def test_kora_negation_cannot_satisfy_partner_requirement(self) -> None:
        self.assertTrue(self.rs.kora_partner_affirmed("Kora Vega, his partner in the resistance."))
        self.assertFalse(self.rs.kora_partner_affirmed("Kora Vega is not Mileo's partner."))
        self.assertFalse(self.rs.kora_partner_affirmed("Kora Vega was never his partner."))
        self.assertFalse(self.rs.kora_partner_affirmed("Kora Vega, Mileo's former partner."))
        self.assertIn("canon-kora-negated-partner", self._hits("Kora Vega is not Mileo's partner.", self.rs.kora_rules))
        self.assertIn("canon-kora-negated-partner", self._hits("Kora Vega is his ex-partner.", self.rs.kora_rules))
        self.assertTrue(self._hits("Kora Vega leads the raid. She is Mileo's sister.", self.rs.kora_rules))
        self.assertFalse(self._hits("Kora Vega, Mileo Chen's partner in the resistance.", self.rs.kora_rules))

        findings, _ = lcc._scan_literary_html_surface(
            raw_html="<main><p>15 chapters + epilogue. Kora Vega is not Mileo's partner.</p></main>",
            rel_path="book.html",
            surface_kind="book",
            ruleset=self.rs,
            ucanon_expected=None,
        )
        codes = {f.code for f in findings}
        self.assertIn("canon-kora-negated-partner", codes)
        self.assertIn("canon-missing-kora-partner", codes)

    def test_builtin_canaries_pass_and_neutered_or_noisy_rule_fails_closed(self) -> None:
        findings, passed = lcc._run_rule_canaries(self.rs, "canon.json")
        self.assertEqual(findings, [])
        self.assertGreaterEqual(passed, 43)
        neutered = dataclasses.replace(
            self.rs,
            city_drift_rule=dataclasses.replace(self.rs.city_drift_rule, regex=re.compile(r"(?!x)x")),
        )
        bad, _ = lcc._run_rule_canaries(neutered, "canon.json")
        self.assertIn("canon-rule-canary-missed", {f.code for f in bad})

        noisy = dataclasses.replace(
            self.rs,
            city_drift_rule=dataclasses.replace(self.rs.city_drift_rule, regex=re.compile(r"Neo-Citania|Neo-Veridia")),
        )
        fp, _ = lcc._run_rule_canaries(noisy, "canon.json")
        self.assertIn("canon-rule-canary-false-positive", {f.code for f in fp})

    def test_schema_rejects_degenerate_duplicate_permissive_and_unsafe_paths(self) -> None:
        canon = _read_json(REAL_CANON)
        canon["brand_boundaries"]["literary"]["live_dist_optional_surfaces"].append("../escape.html")
        canon["brand_boundaries"]["literary"]["forbidden_rules"].extend(
            [
                {"id": "brand-solana", "pattern": "\\bduplicate\\b", "reason": "dup"},
                {"id": "brand-empty", "pattern": ".*", "reason": "degenerate"},
            ]
        )
        canon["brand_boundaries"]["goalchain_play"]["allow_if_preceded_by"] = ".*"
        res, _ = lcc.compile_canon_schema(canon, "canon.json")
        codes = {f.code for f in res.findings}
        self.assertEqual(res.status, "FAIL")
        self.assertIn("canon-surface-path-unsafe", codes)
        self.assertIn("canon-schema-rule-duplicate-id", codes)
        self.assertIn("canon-schema-rule-degenerate", codes)
        self.assertIn("canon-play-allow-permissive", codes)

        self.assertIn("play-presale", self._hits("No fees, just a huge presale", self.rs.play_brand_rules))
        self.assertFalse(self._hits("No presale, never an investment.", self.rs.play_brand_rules))

    def test_unsafe_surface_paths_rejected(self) -> None:
        for rel in ("../etc/passwd.html", "/abs.html", "a\\b.html", "C:x.html", "a//b.html", "x.js", None, ""):
            self.assertFalse(lcc._safe_rel_surface(rel), rel)
        self.assertTrue(lcc._safe_rel_surface("book/index.html"))

    @unittest.skipUnless(hasattr(os, "symlink"), "symlinks unsupported")
    def test_symlinked_surface_escaping_dist_exits_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = self._clone_workspace(tmpdir)
            outside = os.path.join(tmpdir, "outside_book.html")
            book_p = os.path.join(paths["dist"], "book.html")
            shutil.move(book_p, outside)
            os.symlink(outside, book_p)
            self.assertFalse(lcc._is_within(book_p, paths["dist"]))
            rc, report = self._run_on_workspace(paths)
            self.assertEqual(rc, 2)
            self.assertEqual(report["exit_code"], 2)

        with tempfile.TemporaryDirectory() as tmpdir:
            paths = self._clone_workspace(tmpdir)
            outside_m = os.path.join(tmpdir, "outside_mirror.html")
            mirror_p = os.path.join(paths["dist"], "book", "index.html")
            shutil.move(mirror_p, outside_m)
            os.symlink(outside_m, mirror_p)
            rc_m, report_m = self._run_on_workspace(paths)
            self.assertEqual(rc_m, 2)
            self.assertEqual(report_m["exit_code"], 2)


if __name__ == "__main__":
    unittest.main()
