#!/usr/bin/env python3
"""Unit tests for ops/hermes/pr_bundle_manifest.py (stdlib unittest only)."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[3]
HERMES_DIR = REPO_ROOT / "ops" / "hermes"
if str(HERMES_DIR) not in sys.path:
    sys.path.insert(0, str(HERMES_DIR))

import peer_qa_relay  # noqa: E402
import pr_bundle_manifest  # noqa: E402

CLI_SCRIPT = HERMES_DIR / "pr_bundle_manifest.py"
CANON_PATH = REPO_ROOT / "canon" / "v7.1" / "canon_facts.json"

EXPECTED_FOUR_BRANCHES = [
    "feat/agy-bundle-goalworld-site-20261222",
    "feat/agy-bundle-film-pipeline-20261222",
    "feat/agy-bundle-goalchain-devnet-20261222",
    "feat/agy-peer-qa-relay-20261222",
]


class TestPrBundleManifest(unittest.TestCase):
    """6 focused unit tests covering determinism, branch coverage, symlink safety, compliance & CLI --strict."""

    def test_deterministic_manifest_sha256_and_payload_integrity(self) -> None:
        """Repeated runs must yield byte-identical payloads, Markdown, and verified SHA-256 digests."""
        manifest_a, md_a = pr_bundle_manifest.generate_pr_bundle_manifest(
            canon_path=CANON_PATH,
            strict=True,
        )
        manifest_b, md_b = pr_bundle_manifest.generate_pr_bundle_manifest(
            canon_path=CANON_PATH,
            strict=True,
        )

        self.assertEqual(manifest_a["verification"]["status"], "PASS")
        self.assertEqual(manifest_a["manifest_sha256"], manifest_b["manifest_sha256"])
        self.assertRegex(manifest_a["manifest_sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(
            pr_bundle_manifest.canonical_json_bytes(manifest_a["payload"]),
            pr_bundle_manifest.canonical_json_bytes(manifest_b["payload"]),
        )
        self.assertEqual(md_a, md_b)

        # Independently recompute canonical SHA-256 of payload and every per-PR entry.
        recomputed = hashlib.sha256(
            json.dumps(
                manifest_a["payload"],
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
            ).encode("utf-8")
        ).hexdigest()
        self.assertEqual(manifest_a["manifest_sha256"], recomputed)
        self.assertIn(manifest_a["manifest_sha256"], md_a)

        for pr in manifest_a["payload"]["prs"]:
            entry_without_digest = {k: v for k, v in pr.items() if k != "entry_sha256"}
            self.assertEqual(
                pr["entry_sha256"],
                pr_bundle_manifest.compute_sha256_hex(entry_without_digest),
            )

    def test_all_four_branches_and_consolidated_gates_present(self) -> None:
        """Manifest & Markdown must include all 3 consolidated bundles + standalone ops branch and all gates."""
        manifest, markdown = pr_bundle_manifest.generate_pr_bundle_manifest(
            canon_path=CANON_PATH,
            strict=True,
        )
        payload = manifest["payload"]
        prs = payload["prs"]

        self.assertEqual([pr["branch"] for pr in prs], EXPECTED_FOUR_BRANCHES)
        self.assertEqual(payload["merge_order"], EXPECTED_FOUR_BRANCHES)
        self.assertEqual([pr["merge_order"] for pr in prs], [1, 2, 3, 4])
        self.assertEqual(payload["summary"]["total_prs"], 4)
        self.assertEqual(payload["summary"]["consolidated_bundles"], 3)
        self.assertEqual(payload["summary"]["standalone_ops"], 1)
        self.assertEqual(payload["summary"]["total_automated_tests"], 447)

        # Every gate from peer_qa_relay.CONSOLIDATED_BUNDLE_GATES must be wired into both JSON & Markdown.
        pr_by_id = {pr["bundle_id"]: pr for pr in prs}
        for bid, gate_cfg in peer_qa_relay.CONSOLIDATED_BUNDLE_GATES.items():
            self.assertIn(bid, pr_by_id)
            self.assertEqual(pr_by_id[bid]["branch"], gate_cfg["branch"])
            manifest_gate_ids = [g["id"] for g in pr_by_id[bid]["required_gates"]]
            expected_gate_ids = [g["id"] for g in gate_cfg["required_gates"]]
            self.assertEqual(manifest_gate_ids, expected_gate_ids)
            for gid in expected_gate_ids:
                self.assertIn(gid, markdown)

        for branch in EXPECTED_FOUR_BRANCHES:
            self.assertIn(branch, markdown)

    def test_symlink_refusal_on_out_md_and_out_json(self) -> None:
        """O_NOFOLLOW protection must refuse live symlinks, dangling symlinks, and symlinked parent dirs."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            sentinel = tmp_dir / "sentinel.txt"
            sentinel.write_text("DO_NOT_OVERWRITE\n", encoding="utf-8")

            live_md_link = tmp_dir / "live_out.md"
            live_json_link = tmp_dir / "live_out.json"
            dangling_md_link = tmp_dir / "dangling_out.md"
            dangling_json_link = tmp_dir / "dangling_out.json"
            real_sub = tmp_dir / "real_sub"
            real_sub.mkdir()
            symlink_dir = tmp_dir / "sym_dir"

            os.symlink(sentinel, live_md_link)
            os.symlink(sentinel, live_json_link)
            os.symlink(tmp_dir / "nonexistent_target_md.txt", dangling_md_link)
            os.symlink(tmp_dir / "nonexistent_target_json.txt", dangling_json_link)
            os.symlink(real_sub, symlink_dir)

            cases = [
                (["--out-md", str(live_md_link)], "live --out-md symlink"),
                (["--out-json", str(live_json_link)], "live --out-json symlink"),
                (["--out-md", str(dangling_md_link)], "dangling --out-md symlink"),
                (["--out-json", str(dangling_json_link)], "dangling --out-json symlink"),
                (["--out-md", str(symlink_dir / "out.md")], "symlink parent dir for --out-md"),
                (["--out-json", str(symlink_dir / "out.json")], "symlink parent dir for --out-json"),
            ]

            for extra_args, label in cases:
                with self.subTest(case=label):
                    proc = subprocess.run(
                        [sys.executable, str(CLI_SCRIPT), "--strict", *extra_args],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(proc.returncode, 2, msg=f"{label}: stderr={proc.stderr}")
                    self.assertIn("symlink", proc.stderr.lower())

            # Target file behind symlinks must remain completely untouched.
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "DO_NOT_OVERWRITE\n")
            self.assertFalse((tmp_dir / "nonexistent_target_md.txt").exists())
            self.assertFalse((tmp_dir / "nonexistent_target_json.txt").exists())

    def test_zero_secret_and_forbidden_term_leakage_in_generated_outputs(self) -> None:
        """Generated JSON & Markdown must be strictly public-copy safe with zero secrets or forbidden terms."""
        manifest, markdown = pr_bundle_manifest.generate_pr_bundle_manifest(
            canon_path=CANON_PATH,
            strict=True,
        )
        json_text = json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False)

        self.assertEqual(manifest["verification"]["secrets_detected"], 0)
        self.assertEqual(manifest["verification"]["blocking_findings_count"], 0)
        self.assertEqual(manifest["verification"]["warning_findings_count"], 0)

        for label, blob in (("markdown", markdown), ("json", json_text)):
            _, hits = peer_qa_relay.redact_secrets(blob)
            self.assertEqual(hits, [], msg=f"Unexpected secret hit in {label}: {hits}")

            # Zero store/retailer names
            self.assertIsNone(
                re.search(
                    r"\b(?:Amazon|Kindle|KDP|Apple\s+Books|Kobo|Barnes\s*(?:&|and)\s*Noble|"
                    r"Audible|IngramSpark|Draft2Digital)\b",
                    blob,
                    re.IGNORECASE,
                ),
                msg=f"Store name leaked in {label}",
            )
            # Zero exact 2027 dates (month/day/ISO/quarter)
            self.assertIsNone(
                re.search(
                    r"(?:\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
                    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|"
                    r"Dec(?:ember)?)\s+(?:\d{1,2},?\s+)?2027\b|\b2027-\d{2}|\bQ[1-4]\s+2027\b)",
                    blob,
                    re.IGNORECASE,
                ),
                msg=f"Exact 2027 date leaked in {label}",
            )
            # Zero Canon drifts or unverified launch claims
            self.assertIsNone(
                re.search(
                    r"\b(?:Neo[- ]Veridia|Kora\s+Chen|pre-?order|available\s+now)\b|"
                    r"Kora(?:\s+Vega)?[^.\n]{0,80}\b(?:sister|sibling)\b",
                    blob,
                    re.IGNORECASE,
                ),
                msg=f"Canon drift or forbidden launch claim leaked in {label}",
            )

        # Required positive public-copy assertions
        self.assertIn("2027", markdown)
        self.assertRegex(markdown, r"Kora Vega[^\n]*partner\s*/\s*pareja")
        self.assertIn("Devnet", markdown)
        self.assertIn("Made with AI", markdown)
        self.assertIn("zero ai voice", markdown.lower())
        self.assertIn("zero investment language", markdown.lower())

        # Committed docs artifact must stay byte-identical to deterministic generator output.
        generated_doc = REPO_ROOT / "docs" / "PR_BUNDLE_DESCRIPTIONS_20261222.md"
        if generated_doc.is_file():
            self.assertEqual(generated_doc.read_text(encoding="utf-8"), markdown)

    def test_validator_blocks_injected_secrets_and_forbidden_terms(self) -> None:
        """Self-audit must fail closed when secrets, store names, exact dates, or canon drifts are injected."""
        canon_facts = peer_qa_relay.load_canon_facts(CANON_PATH)
        # Construct a synthetic test token dynamically so no raw credential literal lives in source.
        synthetic_gh_token = "ghp_" + ("Ab12Cd34Ef56Gh78Ij90Kl12Mn34Op56")
        poisoned_samples = [
            ("secret", f"Leaked credential: {synthetic_gh_token}", "MANIFEST-SECRET-"),
            ("store", "Coming to Amazon Kindle in 2027.", "STORE"),
            ("exact_date", "Launching Feb 8, 2027 worldwide.", "DATE"),
            ("canon_drift", "Kora Chen is Mileo's sister in Neo-Veridia.", "CANON-DRIFT"),
        ]

        for name, sample, expected_fragment in poisoned_samples:
            with self.subTest(poison=name):
                findings = pr_bundle_manifest._scan_public_copy_rules(
                    sample, canon_facts, scope=f"test:{name}"
                )
                blocking_ids = [f["rule_id"] for f in findings if f["severity"] == "BLOCK"]
                self.assertTrue(
                    any(expected_fragment in rid for rid in blocking_ids),
                    msg=f"Expected blocking rule matching '{expected_fragment}', got {blocking_ids}",
                )

    def test_cli_strict_execution_writes_md_and_json_cleanly(self) -> None:
        """CLI --strict run must exit 0 and emit matching JSON manifest & copy-paste PR Markdown."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            out_md = tmp_dir / "PR_BUNDLE_DESCRIPTIONS.md"
            out_json = tmp_dir / "pr_bundle_manifest.json"

            proc = subprocess.run(
                [
                    sys.executable,
                    str(CLI_SCRIPT),
                    "--strict",
                    "--canon",
                    str(CANON_PATH),
                    "--out-md",
                    str(out_md),
                    "--out-json",
                    str(out_json),
                ],
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertEqual(proc.returncode, 0, msg=f"stderr={proc.stderr}\nstdout={proc.stdout}")
            self.assertTrue(out_md.is_file())
            self.assertTrue(out_json.is_file())

            manifest = json.loads(out_json.read_text(encoding="utf-8"))
            md_text = out_md.read_text(encoding="utf-8")

            self.assertEqual(manifest["verification"]["status"], "PASS")
            self.assertTrue(manifest["verification"]["strict"])
            self.assertTrue(manifest["verification"]["canon_loaded"])
            self.assertIn(manifest["manifest_sha256"], md_text)
            self.assertIn(manifest["manifest_sha256"], proc.stdout)

            # Verify every required copy-paste GitHub PR section appears in the generated Markdown.
            for heading in (
                "Recommended Merge Order",
                "Copy-Paste GitHub PR Title:",
                "### Summary",
                "### Included Branches",
                "### Verification Commands & Exact Test Counts",
                "### Merge Order",
            ):
                self.assertIn(heading, md_text)


if __name__ == "__main__":
    unittest.main()
