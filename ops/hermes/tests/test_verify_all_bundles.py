#!/usr/bin/env python3
"""Unit tests for ops/hermes/verify_all_bundles.py (Python stdlib unittest only)."""

from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[3]
HERMES_DIR = REPO_ROOT / "ops" / "hermes"
if str(HERMES_DIR) not in sys.path:
    sys.path.insert(0, str(HERMES_DIR))

import pr_bundle_manifest  # noqa: E402
import verify_all_bundles  # noqa: E402

CLI_SCRIPT = HERMES_DIR / "verify_all_bundles.py"

EXPECTED_FOUR_BRANCHES = [
    "feat/agy-bundle-goalworld-site-20261222",
    "feat/agy-bundle-film-pipeline-20261222",
    "feat/agy-bundle-goalchain-devnet-20261222",
    "feat/agy-peer-qa-relay-20261222",
]


class TestVerifyAllBundles(unittest.TestCase):
    """Thorough unit tests covering matrix completeness, SHA-256 determinism, strict failures, command guards, --verify-json, symlink safety & offline execution."""

    def test_dry_run_matrix_completeness_all_four_bundles(self) -> None:
        """--dry-run --strict must validate all 4 canonical bundles, merge orders, SHAs, and command specs."""
        result, exit_code = verify_all_bundles.run_verification(dry_run=True, strict=True)

        self.assertEqual(exit_code, 0)
        self.assertEqual(result["schema_version"], verify_all_bundles.SCHEMA_VERSION)
        self.assertEqual(result["mode"], "dry-run")
        self.assertEqual(result["overall_status"], "PASS")
        self.assertEqual(result["summary"]["total_matrix_bundles"], 4)
        self.assertEqual(result["summary"]["selected_bundles"], 4)
        self.assertEqual(result["summary"]["checks_failed"], 0)
        self.assertEqual(result["summary"]["warnings_count"], 0)
        self.assertEqual(result["summary"]["checks_dry_run"], 19)

        bundles = result["bundles"]
        self.assertEqual([b["branch"] for b in bundles], EXPECTED_FOUR_BRANCHES)
        self.assertEqual([b["merge_order"] for b in bundles], [1, 2, 3, 4])

        by_branch = {b["branch"]: b for b in bundles}
        self.assertEqual(by_branch["feat/agy-bundle-goalworld-site-20261222"]["verified_head_sha"], "352d03ea")
        self.assertEqual(by_branch["feat/agy-bundle-film-pipeline-20261222"]["verified_head_sha"], "4308167e")
        self.assertEqual(by_branch["feat/agy-bundle-goalchain-devnet-20261222"]["verified_head_sha"], "fedc3b90")
        self.assertIsNone(by_branch["feat/agy-peer-qa-relay-20261222"]["verified_head_sha"])
        gc_core = next(
            c for c in by_branch["feat/agy-bundle-goalchain-devnet-20261222"]["checks"]
            if c["id"] == "tests-goalchain-core"
        )
        self.assertIn("goalchain-sdk/tests/seasonSnapshot.test.mjs", gc_core["argv"])
        self.assertIn("goalchain-sdk/tests/questDagVerifier.test.mjs", gc_core["argv"])
        self.assertIn("goalchain-sdk/tests/auditChainVerifier.test.mjs", gc_core["argv"])
        gc_extended = next(
            c for c in by_branch["feat/agy-bundle-goalchain-devnet-20261222"]["checks"]
            if c["id"] == "tests-goalchain-extended"
        )
        self.assertIn("tests/test_goalchain_leaderboard_verifier.mjs", gc_extended["argv"])
        self.assertIn("goalchain-sdk/tests/milestoneEscrowVerifier.test.mjs", gc_extended["argv"])

        for bundle in bundles:
            self.assertEqual(bundle["status"], "DRY_RUN_VALID")
            self.assertGreater(len(bundle["checks"]), 0)
            for check in bundle["checks"]:
                self.assertEqual(check["status"], "dry_run")
                self.assertIsNone(check["returncode"])

        # CLI --dry-run --strict must also succeed with exit code 0.
        proc = subprocess.run(
            [sys.executable, str(CLI_SCRIPT), "--dry-run", "--strict"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=f"stderr={proc.stderr}\nstdout={proc.stdout}")
        self.assertIn("PASS", proc.stdout)
        self.assertIn(result["integrity_sha256"], proc.stdout)

    def test_deterministic_integrity_sha256_stability_across_repeated_runs(self) -> None:
        """Repeated runs must yield byte-identical JSON summaries and identical verified SHA-256 digests."""
        with tempfile.TemporaryDirectory() as tmp:
            out_a = Path(tmp) / "summary_a.json"
            out_b = Path(tmp) / "summary_b.json"

            proc_a = subprocess.run(
                [sys.executable, str(CLI_SCRIPT), "--dry-run", "--strict", "--out-json", str(out_a)],
                capture_output=True,
                text=True,
                check=False,
            )
            proc_b = subprocess.run(
                [sys.executable, str(CLI_SCRIPT), "--dry-run", "--strict", "--out-json", str(out_b)],
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertEqual(proc_a.returncode, 0, msg=proc_a.stderr)
            self.assertEqual(proc_b.returncode, 0, msg=proc_b.stderr)

            raw_a = out_a.read_text(encoding="utf-8")
            raw_b = out_b.read_text(encoding="utf-8")
            self.assertEqual(raw_a, raw_b)

            parsed_a = json.loads(raw_a)
            parsed_b = json.loads(raw_b)
            self.assertRegex(parsed_a["integrity_sha256"], r"^[0-9a-f]{64}$")
            self.assertEqual(parsed_a["integrity_sha256"], parsed_b["integrity_sha256"])

            # Independently recompute canonical SHA-256 over the normalized payload without integrity_sha256.
            normalized = {k: v for k, v in parsed_a.items() if k != "integrity_sha256"}
            recomputed = hashlib.sha256(
                json.dumps(normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            ).hexdigest()
            self.assertEqual(parsed_a["integrity_sha256"], recomputed)
            self.assertEqual(parsed_a["integrity_sha256"], verify_all_bundles.compute_integrity_sha256(parsed_a))

    def test_strict_failure_propagation_on_failing_check_and_warning(self) -> None:
        """Any failing check must propagate FAIL (exit 1); warnings escalate to FAIL under --strict."""
        target_branch = "feat/agy-peer-qa-relay-20261222"

        def failing_runner(argv, cwd, timeout_seconds):
            if "ops/hermes/pr_bundle_manifest.py" in argv and "--strict" in argv:
                return 1, "exit_code=1"
            return 0, None

        result, exit_code = verify_all_bundles.run_verification(
            dry_run=False,
            branch=target_branch,
            strict=True,
            checked_out_branch=target_branch,
            command_runner=failing_runner,
        )

        self.assertEqual(exit_code, 1)
        self.assertEqual(result["overall_status"], "FAIL")
        self.assertEqual(result["summary"]["checks_failed"], 1)
        self.assertEqual(result["summary"]["checks_passed"], 3)
        self.assertEqual(result["bundles"][0]["status"], "FAIL")

        checks_by_id = {c["id"]: c for c in result["bundles"][0]["checks"]}
        self.assertEqual(checks_by_id["gate-pr-bundle-manifest"]["status"], "fail")
        self.assertEqual(checks_by_id["gate-pr-bundle-manifest"]["returncode"], 1)
        self.assertEqual(checks_by_id["gate-pr-bundle-manifest"]["reason"], "exit_code=1")
        self.assertEqual(checks_by_id["tests-peer-qa-relay"]["status"], "pass")
        self.assertEqual(checks_by_id["tests-pr-bundle-manifest"]["status"], "pass")

        # Non-strict warning vs strict warning escalation when bundle is not checked out.
        warn_result, warn_rc = verify_all_bundles.run_verification(
            dry_run=False,
            branch=target_branch,
            strict=False,
            checked_out_branch="feat/agy-bundle-goalworld-site-20261222",
            command_runner=failing_runner,
        )
        self.assertEqual(warn_rc, 0)
        self.assertEqual(warn_result["overall_status"], "WARN")
        self.assertEqual(warn_result["summary"]["warnings_count"], 1)

        strict_warn_result, strict_warn_rc = verify_all_bundles.run_verification(
            dry_run=False,
            branch=target_branch,
            strict=True,
            checked_out_branch="feat/agy-bundle-goalworld-site-20261222",
            command_runner=failing_runner,
        )
        self.assertEqual(strict_warn_rc, 1)
        self.assertEqual(strict_warn_result["overall_status"], "FAIL")
        self.assertEqual(strict_warn_result["summary"]["warnings_count"], 1)

    def test_symlink_target_and_dangling_symlink_refusal_on_out_json(self) -> None:
        """O_NOFOLLOW hygiene must refuse live symlink targets, dangling symlinks, and directory targets."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            sentinel = tmp_dir / "sentinel.json"
            sentinel.write_text('{"sentinel": true}\n', encoding="utf-8")

            live_link = tmp_dir / "live_out.json"
            dangling_link = tmp_dir / "dangling_out.json"
            target_dir = tmp_dir / "existing_dir"
            target_dir.mkdir()

            os.symlink(sentinel, live_link)
            os.symlink(tmp_dir / "never_created.json", dangling_link)

            cases = [
                (live_link, "live symlink target", "symlink"),
                (dangling_link, "dangling symlink target", "symlink"),
                (target_dir, "directory target", "directory"),
            ]
            for path_candidate, label, expected_msg in cases:
                with self.subTest(case=label):
                    proc = subprocess.run(
                        [sys.executable, str(CLI_SCRIPT), "--dry-run", "--strict", "--out-json", str(path_candidate)],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(proc.returncode, 2, msg=f"{label}: stderr={proc.stderr}")
                    self.assertIn(expected_msg, proc.stderr.lower())

            # Sentinel must remain completely untouched and dangling target must never be created.
            self.assertEqual(sentinel.read_text(encoding="utf-8"), '{"sentinel": true}\n')
            self.assertFalse((tmp_dir / "never_created.json").exists())

    def test_parent_dir_symlink_escape_refusal_on_out_json(self) -> None:
        """Direct and ancestor parent-dir symlink escapes (existing, nested nonexistent, '..', dangling) must fail closed."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            outside_dir = tmp_dir / "outside_secret"
            outside_dir.mkdir()
            existing_sub = outside_dir / "existing_sub"
            existing_sub.mkdir()

            sandbox = tmp_dir / "sandbox"
            sandbox.mkdir()
            sym_parent = sandbox / "sym_parent"
            os.symlink(outside_dir, sym_parent)

            dangling_parent = sandbox / "dangling_parent"
            os.symlink(tmp_dir / "missing_outside_root", dangling_parent)

            cases = [
                (sym_parent / "out.json", "direct symlink parent dir"),
                (sym_parent / "existing_sub" / "out.json", "ancestor symlink with existing nested dir"),
                (sym_parent / "new_a" / "new_b" / "out.json", "ancestor symlink with nonexistent nested dirs"),
                (sym_parent / ".." / "escaped.json", "dotdot traversal through symlinked ancestor"),
                (dangling_parent / "nested" / "out.json", "dangling ancestor symlink"),
            ]

            for path_candidate, label in cases:
                with self.subTest(case=label):
                    proc = subprocess.run(
                        [sys.executable, str(CLI_SCRIPT), "--dry-run", "--strict", "--out-json", str(path_candidate)],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(proc.returncode, 2, msg=f"{label}: stderr={proc.stderr}")
                    self.assertIn("symlink", proc.stderr.lower())

            # Outside directory must have zero files/subdirectories created.
            self.assertEqual(list(existing_sub.iterdir()), [])
            self.assertFalse((outside_dir / "out.json").exists())
            self.assertFalse((outside_dir / "new_a").exists())
            self.assertFalse((tmp_dir / "escaped.json").exists())
            self.assertFalse((tmp_dir / "missing_outside_root").exists())

    def test_atomic_out_json_write_replaces_cleanly_without_orphan_temps(self) -> None:
        """Atomic temp+replace write must replace existing regular files cleanly and leave zero orphan temp files."""
        with tempfile.TemporaryDirectory() as tmp:
            nested_dir = Path(tmp) / "nested" / "reports"
            out_json = nested_dir / "bundle_report.json"

            # First write creates nested directories safely.
            proc_1 = subprocess.run(
                [sys.executable, str(CLI_SCRIPT), "--dry-run", "--strict", "--out-json", str(out_json)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_1.returncode, 0, msg=proc_1.stderr)
            self.assertTrue(out_json.is_file())
            self.assertFalse(out_json.is_symlink())

            # Overwrite with a different marker first, then replace atomically via CLI.
            out_json.write_text('{"stale": true}\n', encoding="utf-8")
            proc_2 = subprocess.run(
                [
                    sys.executable,
                    str(CLI_SCRIPT),
                    "--dry-run",
                    "--strict",
                    "--branch",
                    "feat/agy-peer-qa-relay-20261222",
                    "--out-json",
                    str(out_json),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_2.returncode, 0, msg=proc_2.stderr)

            payload = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(payload["target_branch"], "feat/agy-peer-qa-relay-20261222")
            self.assertEqual(payload["summary"]["selected_bundles"], 1)
            self.assertEqual(payload["integrity_sha256"], verify_all_bundles.compute_integrity_sha256(payload))

            # Ensure only the final target file exists in nested_dir (no orphan .tmp.* files).
            entries = sorted(p.name for p in nested_dir.iterdir())
            self.assertEqual(entries, ["bundle_report.json"])

    def test_unknown_and_malformed_branch_rejection(self) -> None:
        """Unknown bundle branches and malformed git ref names must fail closed (ValueError / CLI exit 2)."""
        bad_branches = [
            "feat/unknown-bundle-20261222",
            "main",
            "",
            "   ",
            "feat/bad..branch",
            "feat/bad branch",
            "feat/foo.lock",
            "feat/inv\u200bisible",
        ]
        for bad_branch in bad_branches:
            with self.subTest(branch=repr(bad_branch)):
                with self.assertRaises(ValueError):
                    verify_all_bundles.run_verification(dry_run=True, branch=bad_branch)

                proc = subprocess.run(
                    [sys.executable, str(CLI_SCRIPT), "--dry-run", "--strict", "--branch", bad_branch],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(proc.returncode, 2, msg=f"branch={bad_branch!r}: stderr={proc.stderr}")
                self.assertIn("ERROR", proc.stderr)

    def test_command_spec_and_matrix_validation_forbids_network_and_destructive_git(self) -> None:
        """Matrix validator must reject network calls, disallowed binaries, destructive git ops, and incomplete matrices."""
        bad_specs = [
            ("curl_network", ["curl", "https://example.com"]),
            ("python_url", ["python3", "-c", "print('https://example.com')"]),
            ("shell_exec", ["bash", "-c", "echo hi"]),
            ("git_checkout", ["git", "checkout", "main"]),
            ("git_reset", ["git", "reset", "--hard"]),
            ("git_push", ["git", "push", "origin", "main"]),
        ]
        for name, argv in bad_specs:
            with self.subTest(bad_spec=name):
                check = {
                    "id": f"bad-{name.replace('_', '-')}",
                    "label": "Disallowed command",
                    "scope": "strict_gate",
                    "argv": argv,
                    "command": " ".join(argv),
                    "required": True,
                }
                with self.assertRaises(ValueError):
                    verify_all_bundles.validate_command_spec(check, scope_label="test")

        # Incomplete matrix missing one of the 4 canonical bundles must fail when require_canonical_four=True.
        truncated = copy.deepcopy(list(verify_all_bundles.CANONICAL_VERIFICATION_MATRIX[:3]))
        with self.assertRaises(ValueError):
            verify_all_bundles.validate_verification_matrix(truncated, require_canonical_four=True)

    def test_non_checked_out_branch_skips_safely_without_mutating_git(self) -> None:
        """Requesting execute mode on a non-checked-out branch must never mutate git HEAD or worktree."""
        current_branch = verify_all_bundles.detect_checked_out_branch(REPO_ROOT)
        other_branch = next(b for b in EXPECTED_FOUR_BRANCHES if b != current_branch)

        proc_warn = subprocess.run(
            [sys.executable, str(CLI_SCRIPT), "--branch", other_branch],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc_warn.returncode, 0, msg=f"stderr={proc_warn.stderr}\nstdout={proc_warn.stdout}")
        self.assertIn("WARN", proc_warn.stdout)
        self.assertIn("BUNDLE-BRANCH-NOT-CHECKED-OUT", proc_warn.stderr)

        proc_strict = subprocess.run(
            [sys.executable, str(CLI_SCRIPT), "--branch", other_branch, "--strict"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc_strict.returncode, 1, msg=f"stderr={proc_strict.stderr}\nstdout={proc_strict.stdout}")
        self.assertIn("FAIL", proc_strict.stdout)

        # Confirm git HEAD branch did NOT change.
        self.assertEqual(verify_all_bundles.detect_checked_out_branch(REPO_ROOT), current_branch)

    def test_offline_execution_of_peer_qa_relay_check_subset(self) -> None:
        """Offline execution of feat/agy-peer-qa-relay-20261222 check subset must pass 100% with stable SHA-256."""
        target_branch = "feat/agy-peer-qa-relay-20261222"
        current_branch = verify_all_bundles.detect_checked_out_branch(REPO_ROOT)

        with tempfile.TemporaryDirectory() as tmp:
            out_a = Path(tmp) / "peer_qa_run_a.json"
            out_b = Path(tmp) / "peer_qa_run_b.json"

            if current_branch == target_branch:
                proc_a = subprocess.run(
                    [
                        sys.executable,
                        str(CLI_SCRIPT),
                        "--branch",
                        target_branch,
                        "--strict",
                        "--out-json",
                        str(out_a),
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(proc_a.returncode, 0, msg=f"stderr={proc_a.stderr}\nstdout={proc_a.stdout}")

                proc_b = subprocess.run(
                    [
                        sys.executable,
                        str(CLI_SCRIPT),
                        "--branch",
                        target_branch,
                        "--strict",
                        "--out-json",
                        str(out_b),
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(proc_b.returncode, 0, msg=f"stderr={proc_b.stderr}\nstdout={proc_b.stdout}")

                raw_a = out_a.read_text(encoding="utf-8")
                raw_b = out_b.read_text(encoding="utf-8")
                self.assertEqual(raw_a, raw_b)
                result_a = json.loads(raw_a)
                result_b = json.loads(raw_b)
            else:
                result_a, rc_a = verify_all_bundles.run_verification(
                    dry_run=False,
                    branch=target_branch,
                    strict=True,
                    repo_root=REPO_ROOT,
                    checked_out_branch=target_branch,
                )
                result_b, rc_b = verify_all_bundles.run_verification(
                    dry_run=False,
                    branch=target_branch,
                    strict=True,
                    repo_root=REPO_ROOT,
                    checked_out_branch=target_branch,
                )
                self.assertEqual(rc_a, 0)
                self.assertEqual(rc_b, 0)

            self.assertEqual(result_a["overall_status"], "PASS")
            self.assertEqual(result_a["mode"], "execute")
            self.assertEqual(result_a["summary"]["selected_bundles"], 1)
            self.assertEqual(result_a["summary"]["checks_failed"], 0)
            self.assertEqual(result_a["summary"]["checks_skipped"], 0)
            self.assertEqual(result_a["summary"]["checks_passed"], 4)
            self.assertEqual(result_a["integrity_sha256"], result_b["integrity_sha256"])
            self.assertEqual(
                result_a["integrity_sha256"],
                verify_all_bundles.compute_integrity_sha256(result_a),
            )

            bundle = result_a["bundles"][0]
            self.assertEqual(bundle["branch"], target_branch)
            self.assertEqual(bundle["status"], "PASS")
            self.assertEqual(
                [c["id"] for c in bundle["checks"]],
                [
                    "tests-peer-qa-relay",
                    "tests-pr-bundle-manifest",
                    "gate-pr-bundle-manifest",
                    "gate-verify-all-bundles-dry-run",
                ],
            )
            for check in bundle["checks"]:
                self.assertEqual(check["status"], "pass")
                self.assertEqual(check["returncode"], 0)

    def test_validate_command_spec_rejects_network_destructive_and_accepts_canonical_matrix(self) -> None:
        """validate_command_spec(argv) must reject network tools, package installs, URLs, and mutating git while accepting all canonical matrix commands."""
        # 1. Every canonical matrix command must pass both raw-argv and full check-spec validation.
        canonical_count = 0
        for bundle in verify_all_bundles.CANONICAL_VERIFICATION_MATRIX:
            for check in bundle["checks"]:
                canonical_count += 1
                with self.subTest(canonical=f"{bundle['bundle_id']}.{check['id']}"):
                    validated_argv = verify_all_bundles.validate_command_spec(check["argv"])
                    self.assertEqual(validated_argv, list(check["argv"]))
                    validated_check = verify_all_bundles.validate_command_spec(
                        check, scope_label=bundle["bundle_id"]
                    )
                    self.assertEqual(validated_check["argv"], list(check["argv"]))
        self.assertGreaterEqual(canonical_count, 19)

        # 2. Network tools, package installs, external URLs, mutating git ops, and malformed argv must fail closed.
        forbidden_argvs = [
            # Network tools (direct & embedded inside allowed runtimes)
            ("curl", ["curl", "example.com"]),
            ("wget", ["wget", "-q", "example.com/file"]),
            ("ssh", ["ssh", "user@host", "ls"]),
            ("scp", ["scp", "a.txt", "user@host:/tmp/a.txt"]),
            ("rsync", ["rsync", "-av", "src/", "host:/dst/"]),
            ("python_embedded_ssh", ["python3", "-c", "import os; os.system('ssh host')"]),
            ("python_embedded_scp", ["python3", "-c", "import os; os.system('scp a b')"]),
            ("node_embedded_rsync", ["node", "-e", "exec('rsync -a . /tmp')"]),
            # Package installs
            ("npm_install", ["npm", "install", "left-pad"]),
            ("pip_install", ["pip", "install", "requests"]),
            ("python_m_pip_install", ["python3", "-m", "pip", "install", "requests"]),
            ("python_m_pip_flags_install", ["python3", "-m", "pip", "--no-cache-dir", "install", "requests"]),
            ("node_embedded_npm_install", ["node", "-e", "exec('npm install foo')"]),
            # External URLs
            ("http_url", ["python3", "script.py", "--url", "http://example.com/health"]),
            ("https_url", ["node", "script.mjs", "https://api.example.com/v1"]),
            # Mutating git subcommands (direct & embedded inside allowed runtimes)
            ("git_push", ["git", "push", "origin", "main"]),
            ("git_checkout", ["git", "checkout", "main"]),
            ("git_reset", ["git", "reset", "--hard", "HEAD~1"]),
            ("git_clean", ["git", "clean", "-fd"]),
            ("git_commit", ["git", "commit", "-m", "mutate"]),
            ("python_embedded_git_push", ["python3", "-c", "subprocess.run(['git', 'push'])"]),
            ("python_embedded_git_reset", ["python3", "-c", "os.system('git reset --hard')"]),
            # Malformed specs
            ("empty_argv", []),
            ("bare_string", "python3 --version"),
        ]
        for label, bad_argv in forbidden_argvs:
            with self.subTest(forbidden=label):
                with self.assertRaises(ValueError):
                    verify_all_bundles.validate_command_spec(bad_argv)  # type: ignore[arg-type]

    def test_verify_json_passes_on_freshly_generated_summary(self) -> None:
        """--verify-json must exit 0 and report VERIFY_OK on freshly generated summary files."""
        with tempfile.TemporaryDirectory() as tmp:
            out_json = Path(tmp) / "fresh_summary.json"
            gen_proc = subprocess.run(
                [sys.executable, str(CLI_SCRIPT), "--dry-run", "--strict", "--out-json", str(out_json)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(gen_proc.returncode, 0, msg=f"stderr={gen_proc.stderr}\nstdout={gen_proc.stdout}")

            verify_proc = subprocess.run(
                [sys.executable, str(CLI_SCRIPT), "--verify-json", str(out_json)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(
                verify_proc.returncode,
                0,
                msg=f"stderr={verify_proc.stderr}\nstdout={verify_proc.stdout}",
            )
            self.assertIn("VERIFY_OK", verify_proc.stdout)

            payload = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertIn(payload["integrity_sha256"], verify_proc.stdout)

            # Direct Python API check must also pass cleanly.
            report, rc = verify_all_bundles.verify_json_file(out_json)
            self.assertEqual(rc, 0)
            self.assertTrue(report["valid"])
            self.assertEqual(report["errors"], [])
            self.assertEqual(report["integrity_sha256"], payload["integrity_sha256"])

    def test_verify_json_fails_closed_on_tampered_payload_altered_digest_corrupt_and_symlinks(self) -> None:
        """--verify-json must fail closed (exit 1) on tampered payloads/altered digests/corrupt JSON, and exit 2 on symlinks."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            valid_json = tmp_dir / "valid_summary.json"
            gen_proc = subprocess.run(
                [sys.executable, str(CLI_SCRIPT), "--dry-run", "--strict", "--out-json", str(valid_json)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(gen_proc.returncode, 0, msg=gen_proc.stderr)
            original = json.loads(valid_json.read_text(encoding="utf-8"))

            # (a) Tampered top-level payload with original integrity_sha256
            tampered_payload = copy.deepcopy(original)
            tampered_payload["overall_status"] = "FAIL"
            tampered_path = tmp_dir / "tampered_payload.json"
            tampered_path.write_text(json.dumps(tampered_payload, indent=2) + "\n", encoding="utf-8")

            # (b) Tampered nested bundle check count with original integrity_sha256
            tampered_nested = copy.deepcopy(original)
            tampered_nested["summary"]["checks_failed"] = 99
            tampered_nested_path = tmp_dir / "tampered_nested.json"
            tampered_nested_path.write_text(json.dumps(tampered_nested, indent=2) + "\n", encoding="utf-8")

            # (c) Altered integrity_sha256 (flip last hex digit)
            altered_digest = copy.deepcopy(original)
            orig_sha = altered_digest["integrity_sha256"]
            flipped_last = "0" if orig_sha[-1] != "0" else "1"
            altered_digest["integrity_sha256"] = orig_sha[:-1] + flipped_last
            altered_digest_path = tmp_dir / "altered_digest.json"
            altered_digest_path.write_text(json.dumps(altered_digest, indent=2) + "\n", encoding="utf-8")

            # (d) Malformed integrity_sha256 (wrong length / non-hex)
            malformed_digest = copy.deepcopy(original)
            malformed_digest["integrity_sha256"] = "not-a-valid-sha256"
            malformed_digest_path = tmp_dir / "malformed_digest.json"
            malformed_digest_path.write_text(json.dumps(malformed_digest, indent=2) + "\n", encoding="utf-8")

            # (e) Missing required field (even with recomputed digest)
            missing_field = copy.deepcopy(original)
            del missing_field["bundles"]
            missing_field["integrity_sha256"] = verify_all_bundles.compute_integrity_sha256(missing_field)
            missing_field_path = tmp_dir / "missing_field.json"
            missing_field_path.write_text(json.dumps(missing_field, indent=2) + "\n", encoding="utf-8")

            # (f) Corrupt JSON syntax and corrupt UTF-8 bytes
            corrupt_json_path = tmp_dir / "corrupt.json"
            corrupt_json_path.write_text("{corrupt json!!!", encoding="utf-8")
            corrupt_utf8_path = tmp_dir / "corrupt_utf8.json"
            corrupt_utf8_path.write_bytes(b"\xff\xfe\x00invalid-utf8")

            exit_1_cases = [
                ("tampered_payload", tampered_path, "integrity_sha256 mismatch"),
                ("tampered_nested", tampered_nested_path, "integrity_sha256 mismatch"),
                ("altered_digest", altered_digest_path, "integrity_sha256 mismatch"),
                ("malformed_digest", malformed_digest_path, "integrity_sha256"),
                ("missing_required_field", missing_field_path, "missing required"),
                ("corrupt_json", corrupt_json_path, "corrupt json"),
                ("corrupt_utf8", corrupt_utf8_path, "corrupt utf-8"),
            ]
            for label, path_candidate, expected_err in exit_1_cases:
                with self.subTest(case=label):
                    proc = subprocess.run(
                        [sys.executable, str(CLI_SCRIPT), "--verify-json", str(path_candidate)],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(proc.returncode, 1, msg=f"{label}: stderr={proc.stderr}\nstdout={proc.stdout}")
                    self.assertIn("verify_fail", proc.stderr.lower())
                    self.assertIn(expected_err, proc.stderr.lower())

            # (g) Symlinks (live, dangling, parent symlink escape) must fail closed with exit 2
            live_link = tmp_dir / "live_link.json"
            os.symlink(valid_json, live_link)
            dangling_link = tmp_dir / "dangling_link.json"
            os.symlink(tmp_dir / "nonexistent.json", dangling_link)
            sym_parent = tmp_dir / "sym_parent"
            real_sub = tmp_dir / "real_sub"
            real_sub.mkdir()
            sub_valid = real_sub / "valid.json"
            sub_valid.write_text(valid_json.read_text(encoding="utf-8"), encoding="utf-8")
            os.symlink(real_sub, sym_parent)

            for label, sym_candidate in [
                ("live_symlink", live_link),
                ("dangling_symlink", dangling_link),
                ("parent_symlink_escape", sym_parent / "valid.json"),
            ]:
                with self.subTest(symlink_case=label):
                    proc = subprocess.run(
                        [sys.executable, str(CLI_SCRIPT), "--verify-json", str(sym_candidate)],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(proc.returncode, 2, msg=f"{label}: stderr={proc.stderr}")
                    self.assertIn("symlink", proc.stderr.lower())

    def test_cross_consistency_bundle_branches_and_pinned_shas_match_pr_bundle_manifest_one_to_one(self) -> None:
        """Every bundle branch name, order, and pinned head SHA in verify_all_bundles.py must match pr_bundle_manifest.py 1:1."""
        canon_path = REPO_ROOT / "canon" / "v7.1" / "canon_facts.json"
        manifest, _ = pr_bundle_manifest.generate_pr_bundle_manifest(
            canon_path=canon_path,
            strict=True,
        )
        self.assertEqual(manifest["verification"]["status"], "PASS")
        manifest_prs = manifest["payload"]["prs"]

        runner_matrix = verify_all_bundles.validate_verification_matrix(
            verify_all_bundles.CANONICAL_VERIFICATION_MATRIX,
            require_canonical_four=True,
        )
        dry_run_result, exit_code = verify_all_bundles.run_verification(dry_run=True, strict=True)
        self.assertEqual(exit_code, 0)
        dry_run_bundles = dry_run_result["bundles"]

        # Exact 1:1 count and branch order across CANONICAL_BRANCH_ORDER, matrix, dry-run output, and manifest.
        manifest_branches = [pr["branch"] for pr in manifest_prs]
        matrix_branches = [b["branch"] for b in runner_matrix]
        dry_run_branches = [b["branch"] for b in dry_run_bundles]
        self.assertEqual(matrix_branches, manifest_branches)
        self.assertEqual(dry_run_branches, manifest_branches)
        self.assertEqual(list(verify_all_bundles.CANONICAL_BRANCH_ORDER), manifest_branches)
        self.assertEqual(manifest["payload"]["merge_order"], manifest_branches)

        # Exact 1:1 mapping of branch -> (bundle_id, merge_order, domain, pinned head SHA).
        manifest_by_branch = {
            pr["branch"]: (pr["bundle_id"], pr["merge_order"], pr["domain"], pr["head_sha"])
            for pr in manifest_prs
        }
        matrix_by_branch = {
            b["branch"]: (b["bundle_id"], b["merge_order"], b["domain"], b["verified_head_sha"])
            for b in runner_matrix
        }
        dry_run_by_branch = {
            b["branch"]: (b["bundle_id"], b["merge_order"], b["domain"], b["verified_head_sha"])
            for b in dry_run_bundles
        }
        self.assertEqual(matrix_by_branch, manifest_by_branch)
        self.assertEqual(dry_run_by_branch, manifest_by_branch)

        # Explicitly verify every pinned head SHA map 1:1 against _PR_SUPPLEMENTAL_SPECS as well.
        specs_sha_by_id = {
            bid: spec.get("head_sha")
            for bid, spec in pr_bundle_manifest._PR_SUPPLEMENTAL_SPECS.items()
        }
        matrix_sha_by_id = {b["bundle_id"]: b["verified_head_sha"] for b in runner_matrix}
        self.assertEqual(matrix_sha_by_id, specs_sha_by_id)



    def test_peer_review_offline_guard_blocks_evasion_variants(self) -> None:
        """Offline-command guard must reject case/env/URL/subshell/non-string evasions."""
        bad_cmds = [
            ["CURL", "https://example.com"],
            ["env", "HTTP_PROXY=http://127.0.0.1:8080", "python3", "-V"],
            ["bash", "-c", "wget https://example.com"],
            ["python3", "-c", "import urllib.request"],
            ["git", "PUSH", "origin", "main"],
            ["python3", 123],
        ]
        for argv in bad_cmds:
            with self.subTest(argv=argv):
                with self.assertRaises(ValueError):
                    verify_all_bundles._validate_command_argv(argv, "peer-review-probe")

    def test_peer_review_fold_command_text_and_destructive_git_sequence(self) -> None:
        """Command text folding must neutralize Unicode/zero-width evasion on destructive git ops."""
        folded = verify_all_bundles._fold_command_text("g​it  PUSH --force origin main")
        self.assertTrue(verify_all_bundles._has_destructive_git_sequence(folded))
        self.assertFalse(verify_all_bundles._has_destructive_git_sequence(verify_all_bundles._fold_command_text("git status -sb")))

    def test_peer_review_assert_finite_json_rejects_nan_and_infinity(self) -> None:
        """Strict finite JSON validator must reject NaN, Infinity, and -Infinity recursively."""
        verify_all_bundles._assert_finite_json_values({"ok": 1, "nested": [0.5, True, "x"]})
        for bad_val in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(bad_val=bad_val):
                with self.assertRaises(ValueError):
                    verify_all_bundles._assert_finite_json_values({"metrics": {"v": bad_val}})

    def test_peer_review_verify_json_file_rejects_symlink_and_non_finite_json(self) -> None:
        """verify_json_file must fail closed on non-finite RFC 8259 JSON (rc=1) and refuse symlink targets (ValueError)."""
        import tempfile
        with tempfile.TemporaryDirectory(prefix="vab_peer_") as tmp:
            root = Path(tmp)
            nan_file = root / "nan_summary.json"
            nan_file.write_text('{"schema_version":"1.0.0","score":NaN}', encoding="utf-8")
            report_nan, rc_nan = verify_all_bundles.verify_json_file(nan_file)
            self.assertEqual(rc_nan, 1, msg=f"Expected rc=1 for NaN JSON, got {rc_nan}: {report_nan}")
            self.assertTrue(report_nan.get("errors"), msg=f"Expected errors for NaN JSON: {report_nan}")

            real_file = root / "real.json"
            real_file.write_text("{}", encoding="utf-8")
            sym_file = root / "link.json"
            sym_file.symlink_to(real_file)
            with self.assertRaises(ValueError):
                verify_all_bundles.verify_json_file(sym_file)


if __name__ == "__main__":
    unittest.main()
