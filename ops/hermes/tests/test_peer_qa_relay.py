#!/usr/bin/env python3
"""Unit and CLI integration tests for ops/hermes/peer_qa_relay.py.

Uses only Python 3 standard library (unittest). Every secret fixture is
synthetically constructed at runtime so no real credentials are ever read or stored.
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

OPS_HERMES_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = OPS_HERMES_DIR.parents[1]
SCRIPT_PATH = OPS_HERMES_DIR / "peer_qa_relay.py"
CANON_PATH = REPO_ROOT / "canon" / "v7.1" / "canon_facts.json"

if str(OPS_HERMES_DIR) not in sys.path:
    sys.path.insert(0, str(OPS_HERMES_DIR))

import peer_qa_relay as relay  # noqa: E402


def _write_md(directory: Path, name: str, content: str) -> Path:
    path = directory / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content.lstrip("\n"), encoding="utf-8")
    return path


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT_PATH), *args],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
        check=False,
    )


class TestPeerRoutingAndSelfReview(unittest.TestCase):
    def test_self_review_rejected_exact_match(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inbox = Path(tmp)
            _write_md(
                inbox,
                "self_review.md",
                """
                ---
                title: Self-Reviewed Draft
                domain: ops
                author: hermes
                reviewer: hermes
                review: pending
                priority: P1
                impact: 8
                ---
                Attempted self-review should be blocked cleanly.
                """,
            )
            proc = _run_cli("--inbox", str(inbox), "--json", "--date", "2026-12-27")
            self.assertEqual(proc.returncode, 1)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "FAIL")
            self.assertEqual(payload["summary"]["decision_packet_count"], 0)
            self.assertEqual(payload["summary"]["blocked_count"], 1)

            item = payload["blocked"][0]
            self.assertEqual(item["routing_status"], "rejected_self_review")
            self.assertFalse(item["approval_allowed"])
            self.assertEqual(item["review_verdict"], "BLOCKED_SELF_REVIEW")
            self.assertEqual(item["recommended_review_state"], "changes_requested")
            rule_ids = [f["rule_id"] for f in item["findings"]]
            self.assertIn("PEER-SELF-REVIEW", rule_ids)

    def test_self_review_rejected_across_case_and_aliases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inbox = Path(tmp)
            _write_md(
                inbox,
                "alias_self_review.md",
                """
                ---
                title: Alias Self-Review Test
                domain: ops
                author: Grok Bot
                reviewer: grok_bot
                REVIEW: pending
                ---
                Normalized alias self-review must also fail.
                """,
            )
            report = relay.run_relay(inbox, canon_path=CANON_PATH, packet_date="2026-12-27")
            self.assertEqual(report["exit_code"], 1)
            self.assertEqual(len(report["blocked"]), 1)
            self.assertEqual(report["blocked"][0]["routing_status"], "rejected_self_review")
            self.assertFalse(report["blocked"][0]["approval_allowed"])

    def test_missing_author_rejected_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inbox = Path(tmp)
            _write_md(
                inbox,
                "no_author.md",
                """
                ---
                title: Anonymous Artifact
                domain: ops
                reviewer: grokbot
                review: pending
                ---
                Cannot prove non-author routing when author is missing.
                """,
            )
            report = relay.run_relay(inbox, canon_path=CANON_PATH, packet_date="2026-12-27")
            self.assertEqual(report["exit_code"], 1)
            self.assertEqual(report["blocked"][0]["routing_status"], "rejected_missing_author")
            self.assertIn(
                "PEER-MISSING-AUTHOR",
                [f["rule_id"] for f in report["blocked"][0]["findings"]],
            )

    def test_unassigned_reviewer_auto_routes_to_non_author_peer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inbox = Path(tmp)
            _write_md(
                inbox,
                "auto_route.md",
                """
                ---
                title: Clean Literary Scene Note
                domain: literary
                author: voz
                REVIEW: pending
                priority: P1
                impact: 9
                option_a: Lock Chapter 1 pacing note
                option_b: Keep current pacing
                ---
                Neo-Citania stays silent at 432 Hz while Kora Vega, Mileo Chen's partner,
                plans the 2027 reader reveal across 15 chapters + epilogue.
                """,
            )
            report = relay.run_relay(inbox, canon_path=CANON_PATH, packet_date="2026-12-27")
            self.assertEqual(report["exit_code"], 0)
            self.assertEqual(len(report["decision_packet"]), 1)
            item = report["decision_packet"][0]
            self.assertEqual(item["routing_status"], "auto_routed")
            self.assertNotEqual(item["assigned_reviewer"], item["author_normalized"])
            self.assertEqual(item["assigned_reviewer"], "muse")
            self.assertTrue(item["approval_allowed"])

    def test_multi_peer_pool_filters_author_and_routes_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inbox = Path(tmp)
            _write_md(
                inbox,
                "pool.md",
                """
                ---
                title: Peer Pool Routing
                domain: ops
                author: grokbot
                reviewer: grokbot | hermes | muse
                review: pending
                ---
                Broadcast reviewer list should pick a non-author peer.
                """,
            )
            report = relay.run_relay(inbox, canon_path=CANON_PATH, packet_date="2026-12-27")
            self.assertEqual(report["exit_code"], 0)
            item = report["decision_packet"][0]
            self.assertEqual(item["assigned_reviewer"], "hermes")
            self.assertTrue(item["approval_allowed"])


class TestFiveItemCapAndOverflowQueue(unittest.TestCase):
    def test_strict_five_item_cap_priority_sorting_and_overflow_queue(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inbox = Path(tmp)
            specs = [
                ("01_low.md", "P3", 2, "2026-12-20", "Low Priority Cleanup"),
                ("02_p1_mid.md", "P1", 6, "2026-12-21", "P1 Mid Impact"),
                ("03_p0_top.md", "P0", 10, "2026-12-22", "P0 Critical Ops Gate"),
                ("04_p1_high.md", "P1", 9, "2026-12-21", "P1 High Impact"),
                ("05_p0_second.md", "P0", 8, "2026-12-21", "P0 Second Gate"),
                ("06_p2_high.md", "P2", 9, "2026-12-20", "P2 High Impact"),
                ("07_p2_low.md", "P2", 4, "2026-12-22", "P2 Low Impact"),
                ("08_p1_tie_older.md", "P1", 9, "2026-12-19", "P1 High Impact Older"),
            ]
            for filename, prio, impact, dt, title in specs:
                _write_md(
                    inbox,
                    filename,
                    f"""
                    ---
                    title: {title}
                    domain: ops
                    author: hermes
                    reviewer: grokbot
                    review: pending
                    priority: {prio}
                    impact: {impact}
                    date: {dt}
                    decision_question: Ship {title}?
                    option_a: Approve {title}
                    option_b: Defer {title}
                    recommended: A
                    ---
                    Deterministic operational artifact for {title}.
                    """,
                )

            # Also add a peer-only item (human_gate: false) and an already-approved item
            _write_md(
                inbox,
                "09_peer_only.md",
                """
                ---
                title: Internal Peer-Only Check
                domain: ops
                author: hermes
                reviewer: muse
                review: pending
                priority: P0
                impact: 10
                human_gate: false
                ---
                Should not consume one of Nico's 5 slots.
                """,
            )
            _write_md(
                inbox,
                "10_already_approved.md",
                """
                ---
                title: Already Approved Note
                domain: ops
                author: hermes
                reviewer: grokbot
                review: approved
                ---
                Should be ignored by pending scanner.
                """,
            )

            out_file = Path(tmp) / "out" / "SUNDAY_PACKET.md"
            proc = _run_cli(
                "--inbox",
                str(inbox),
                "--out",
                str(out_file),
                "--json",
                "--date",
                "2026-12-27",
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            payload = json.loads(proc.stdout)

            self.assertEqual(payload["summary"]["pending_found"], 9)
            self.assertEqual(payload["summary"]["skipped_non_pending"], 1)
            self.assertEqual(payload["summary"]["decision_packet_count"], 5)
            self.assertEqual(payload["summary"]["overflow_queued_count"], 3)
            self.assertEqual(payload["summary"]["peer_only_approved_count"], 1)
            self.assertLessEqual(payload["summary"]["estimated_nico_minutes"], 15)

            selected_titles = [item["title"] for item in payload["decision_packet"]]
            self.assertEqual(
                selected_titles,
                [
                    "P0 Critical Ops Gate",
                    "P0 Second Gate",
                    "P1 High Impact Older",
                    "P1 High Impact",
                    "P1 Mid Impact",
                ],
            )
            overflow_titles = [item["title"] for item in payload["overflow_queue"]]
            self.assertEqual(
                overflow_titles,
                [
                    "P2 High Impact",
                    "P2 Low Impact",
                    "Low Priority Cleanup",
                ],
            )

            self.assertTrue(out_file.is_file())
            packet_md = out_file.read_text(encoding="utf-8")
            self.assertIn("## Binary Decisions (5 / 5 Cap)", packet_md)
            self.assertIn("## Overflow Queue (3 Deferred to Next Packet)", packet_md)
            self.assertIn("QUEUED_NEXT_SUNDAY", packet_md)
            self.assertIn("## Peer-Only Eligible (1 — 0 Nico Minutes)", packet_md)
            self.assertIn("Option A *(Recommended)*", packet_md)
            self.assertIn("Option B:", packet_md)


class TestDeterministicPreflightChecks(unittest.TestCase):
    def test_literary_canon_v71_drifts_block_approval(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inbox = Path(tmp)
            _write_md(
                inbox,
                "bad_literary.md",
                """
                ---
                title: Broken Literary Promo
                domain: literary
                author: hook
                reviewer: voz
                REVIEW: pending
                priority: P0
                impact: 9
                ---
                Set in Neo-Veridia with 12 chapters priced at $9.99 and available now for pre-order!
                Kora Vega is Mileo's sister hearing the Voice of the Void, powered by Solana and GoalChain.
                """,
            )
            report = relay.run_relay(inbox, canon_path=CANON_PATH, packet_date="2026-12-27")
            self.assertEqual(report["exit_code"], 1)
            self.assertEqual(report["summary"]["decision_packet_count"], 0)
            self.assertEqual(report["summary"]["blocked_count"], 1)

            blocked = report["blocked"][0]
            self.assertFalse(blocked["preflight_passed"])
            self.assertFalse(blocked["approval_allowed"])
            self.assertEqual(blocked["review_verdict"], "BLOCKED_PREFLIGHT")
            self.assertEqual(blocked["recommended_review_state"], "changes_requested")

            rule_ids = {f["rule_id"] for f in blocked["findings"]}
            self.assertIn("CANON-CITY-DRIFT", rule_ids)
            self.assertIn("CANON-CHAPTER-COUNT", rule_ids)
            self.assertIn("CANON-PRICING-DRIFT", rule_ids)
            self.assertIn("CANON-CLAIM-PREORDER", rule_ids)
            self.assertIn("CANON-CLAIM-AVAILABLE-NOW", rule_ids)
            self.assertIn("CANON-REL-KORA-MILEO-PARTNER", rule_ids)
            self.assertIn("CANON-VOID-VOICE", rule_ids)
            self.assertIn("CANON-BRAND-SOLANA", rule_ids)
            self.assertIn("CANON-BRAND-GOALCHAIN", rule_ids)

    def test_literary_dynamic_canon_store_and_date_rules_loaded_from_json(self) -> None:
        """Verify forbidden_store_rules & forbidden_exact_date_rules load dynamically."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inbox = root / "inbox"
            inbox.mkdir()
            custom_canon = root / "custom_canon.json"
            custom_canon.write_text(
                json.dumps(
                    {
                        "release": {
                            "forbidden_store_rules": [
                                {
                                    "id": "store-synthetic-mart",
                                    "pattern": r"\bMockBookMart\b",
                                    "reason": "Unverified retailer forbidden",
                                }
                            ],
                            "forbidden_exact_date_rules": [
                                {
                                    "id": "release-synthetic-exact",
                                    "pattern": r"\b2099-13-45\b",
                                    "reason": "Exact release date forbidden",
                                }
                            ],
                        }
                    }
                ),
                encoding="utf-8",
            )
            _write_md(
                inbox,
                "custom_drift.md",
                """
                ---
                title: Synthetic Canon Test
                domain: literary
                author: hook
                reviewer: muse
                review: pending
                ---
                Dropping 2099-13-45 exclusively on MockBookMart!
                """,
            )
            proc = _run_cli(
                "--inbox",
                str(inbox),
                "--canon",
                str(custom_canon),
                "--json",
            )
            self.assertEqual(proc.returncode, 1)
            payload = json.loads(proc.stdout)
            rule_ids = {f["rule_id"] for f in payload["blocked"][0]["findings"]}
            self.assertIn("CANON-STORE-SYNTHETIC-MART", rule_ids)
            self.assertIn("CANON-RELEASE-SYNTHETIC-EXACT", rule_ids)

    def test_literary_clean_canon_v71_artifact_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inbox = Path(tmp)
            _write_md(
                inbox,
                "clean_literary.md",
                """
                ---
                title: Fractured Code Reader Copy v7.1
                domain: literary
                author: hook
                reviewer: voz
                review: pending
                priority: P1
                impact: 9
                option_a: Approve reader welcome copy
                option_b: Revise hook line
                ---
                Welcome to Neo-Citania (2148). Book 1 features 15 chapters + epilogue.
                Kora Vega is Mileo Chen's partner in the resistance. Planned pricing is
                $0.99 launch week and $3.99 regular in 2027. Visual clips carry "Made with AI"
                and use no AI voices.
                """,
            )
            proc = _run_cli("--inbox", str(inbox), "--strict", "--json")
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["summary"]["decision_packet_count"], 1)
            self.assertEqual(payload["summary"]["blocked_count"], 0)
            self.assertTrue(payload["decision_packet"][0]["approval_allowed"])

    def test_goalchain_investment_and_mainnet_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inbox = Path(tmp)
            _write_md(
                inbox,
                "bad_goalchain.md",
                """
                ---
                title: Unsafe GoalChain Promo
                domain: goalchain
                author: hermes
                reviewer: grokbot
                review: pending
                ---
                Join the presale and invest now for 18% APY yield and revenue-share payouts
                via api.mainnet-beta.solana.com using mainnet SOL!
                """,
            )
            report = relay.run_relay(inbox, canon_path=CANON_PATH, packet_date="2026-12-27")
            self.assertEqual(report["exit_code"], 1)
            self.assertEqual(report["summary"]["decision_packet_count"], 0)
            blocked = report["blocked"][0]
            self.assertFalse(blocked["approval_allowed"])
            rule_ids = {f["rule_id"] for f in blocked["findings"]}
            self.assertIn("GOALCHAIN-PLAY-INVESTMENT", rule_ids)
            self.assertIn("GOALCHAIN-PLAY-PRESALE", rule_ids)
            self.assertIn("GOALCHAIN-PLAY-YIELD", rule_ids)
            self.assertIn("GOALCHAIN-PLAY-REVENUE-SHARE", rule_ids)
            self.assertIn("GOALCHAIN-PLAY-MAINNET-SOL", rule_ids)
            self.assertIn("GOALCHAIN-MAINNET-RPC", rule_ids)

    def test_goalchain_clean_devnet_sandbox_passes_and_strict_warns_without_devnet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inbox = Path(tmp)
            _write_md(
                inbox,
                "clean_devnet.md",
                """
                ---
                title: Matchday Deterministic Replay Spec
                domain: goalchain
                author: hermes
                reviewer: grokbot
                review: pending
                priority: P1
                impact: 8
                ---
                GoalChain Play runs strictly as a Solana Devnet gameplay sandbox.
                There is zero investment, no presale, no mainnet SOL, and no revenue-share.
                """,
            )
            proc = _run_cli("--inbox", str(inbox), "--strict", "--json")
            self.assertEqual(proc.returncode, 0, msg=proc.stdout)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["summary"]["decision_packet_count"], 1)
            self.assertEqual(payload["summary"]["warning_findings"], 0)

        # Now test warning escalation under --strict when Solana is mentioned without Devnet/Sandbox
        with tempfile.TemporaryDirectory() as tmp:
            inbox = Path(tmp)
            _write_md(
                inbox,
                "warn_devnet.md",
                """
                ---
                title: Ambiguous Solana Spec
                domain: goalchain
                author: hermes
                reviewer: grokbot
                review: pending
                ---
                Updates the Solana Anchor PDA instruction layout for player stamina.
                """,
            )
            proc_normal = _run_cli("--inbox", str(inbox), "--json")
            self.assertEqual(proc_normal.returncode, 0)
            payload_normal = json.loads(proc_normal.stdout)
            self.assertEqual(payload_normal["summary"]["warning_findings"], 1)

            proc_strict = _run_cli("--inbox", str(inbox), "--strict", "--json")
            self.assertEqual(proc_strict.returncode, 1)
            payload_strict = json.loads(proc_strict.stdout)
            self.assertEqual(payload_strict["status"], "FAIL")
            self.assertEqual(payload_strict["blocked"][0]["review_verdict"], "BLOCKED_STRICT_WARNINGS")

    def test_negation_clause_breakers_block_bypass_attempts(self) -> None:
        """Hardened negation window must not let clause breakers excuse forbidden terms."""
        lit_findings = relay.run_literary_canon_preflight(
            "No shortcuts — AI voices included in trailer.",
            fm={},
            canon_facts=relay.load_canon_facts(CANON_PATH),
        )
        self.assertIn("CANON-NO-AI-VOICES", {f.rule_id for f in lit_findings})

        # Fallback GoalChain negation window (canon_facts=None) must break on —, |, and ()
        gc_bypass = relay.run_goalchain_preflight(
            "Solana Devnet sandbox. No waiting — invest now. Zero friction | presale open. Not boring (revenue-share).",
            canon_facts=None,
        )
        gc_bypass_ids = {f.rule_id for f in gc_bypass}
        self.assertIn("GOALCHAIN-PLAY-INVESTMENT", gc_bypass_ids)
        self.assertIn("GOALCHAIN-PLAY-PRESALE", gc_bypass_ids)
        self.assertIn("GOALCHAIN-PLAY-REVENUE-SHARE", gc_bypass_ids)

        # Genuine inline negation without clause breakers remains permitted
        gc_clean = relay.run_goalchain_preflight(
            "Solana Devnet sandbox with zero investment, no presale, and no revenue-share.",
            canon_facts=None,
        )
        self.assertEqual([f for f in gc_clean if f.severity == "BLOCK"], [])


class TestSecretPatternRedaction(unittest.TestCase):
    def test_accidental_secrets_are_detected_blocked_and_redacted_everywhere(self) -> None:
        # Synthetically constructed dummy secrets (never real credentials)
        fake_gh = "ghp_" + "9xDummyUnitTestToken0123456789abcdef"
        fake_sk = "sk-proj-" + "SyntheticKeyPayload9876543210abcdef"
        fake_aws = "AKIA" + "IOSFODNN7EXAMPLE"
        fake_jwt = (
            "eyJhbGciOiJIUzI1NiJ9."
            "eyJzdWIiOiJ0ZXN0LXVzZXIifQ."
            "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
        )
        fake_pwd = "S3cr3tP@ssw0rdValue99"
        fake_url_pw = "MyDbPass987654"

        with tempfile.TemporaryDirectory() as tmp:
            inbox = Path(tmp)
            out_md = Path(tmp) / "packet.md"
            _write_md(
                inbox,
                "leaky_artifact.md",
                f"""
                ---
                title: Ops Deploy Note {fake_gh}
                domain: ops
                author: hermes
                reviewer: grokbot
                review: pending
                priority: P0
                impact: 10
                ---
                Debug trace accidentally pasted credentials:
                token={fake_sk}
                aws={fake_aws}
                Authorization: Bearer {fake_jwt}
                api_key="{fake_pwd}"
                postgres_url=https://admin:{fake_url_pw}@db.internal.local/app
                """,
            )
            proc = _run_cli("--inbox", str(inbox), "--out", str(out_md), "--json")
            self.assertEqual(proc.returncode, 1)

            json_stdout = proc.stdout
            md_written = out_md.read_text(encoding="utf-8")
            combined_outputs = json_stdout + "\n" + md_written + "\n" + proc.stderr

            # None of the synthetic secrets may ever survive in stdout, stderr, JSON, or Markdown
            for secret_val in (fake_gh, fake_sk, fake_aws, fake_jwt, fake_pwd, fake_url_pw):
                self.assertNotIn(secret_val, combined_outputs)

            payload = json.loads(json_stdout)
            self.assertEqual(payload["summary"]["blocked_count"], 1)
            self.assertEqual(payload["summary"]["decision_packet_count"], 0)
            self.assertEqual(payload["summary"]["secrets_redacted"], 6)
            detected_rules = {f["rule_id"] for f in payload["blocked"][0]["findings"]}
            self.assertIn("PREFLIGHT-SECRET-GITHUB_TOKEN", detected_rules)
            self.assertIn("PREFLIGHT-SECRET-OPENAI_OR_API_SK", detected_rules)
            self.assertIn("PREFLIGHT-SECRET-AWS_ACCESS_KEY", detected_rules)
            self.assertIn("PREFLIGHT-SECRET-JWT_TOKEN", detected_rules)
            self.assertIn("PREFLIGHT-SECRET-CREDENTIAL_ASSIGNMENT", detected_rules)
            self.assertIn("PREFLIGHT-SECRET-URL_CREDENTIALS", detected_rules)
            self.assertIn("[REDACTED:GITHUB_TOKEN]", payload["blocked"][0]["title"])
            self.assertIn("Security Notice", md_written)
            self.assertFalse(payload["blocked"][0]["approval_allowed"])

    def test_pem_private_key_block_and_bearer_redacted(self) -> None:
        pem_block = (
            "-----BEGIN RSA " + "PRIVATE KEY-----\n"
            "MIIEowIBAAKCAQEA0TestSyntheticPemBody1234567890\n"
            "-----END RSA " + "PRIVATE KEY-----"
        )
        bearer = "Bearer " + "SyntheticOpaqueToken_0123456789abcdef"
        redacted, hits = relay.redact_secrets(f"{pem_block}\nAuthorization: {bearer}\n")
        kinds = {h["kind"] for h in hits}
        self.assertIn("PRIVATE_KEY", kinds)
        self.assertIn("BEARER_TOKEN", kinds)
        self.assertNotIn("SyntheticPemBody", redacted)
        self.assertNotIn("SyntheticOpaqueToken", redacted)
        self.assertIn("[REDACTED:PRIVATE_KEY]", redacted)
        self.assertIn("[REDACTED:BEARER_TOKEN]", redacted)

    def test_benign_placeholders_do_not_false_positive(self) -> None:
        sample = "api_key=YOUR_API_KEY\nsecret_key=REDACTED\npassword=<placeholder>\n"
        redacted, hits = relay.redact_secrets(sample)
        self.assertEqual(hits, [])
        self.assertEqual(redacted, sample)

    def test_pgp_truncated_pem_and_age_secret_key_redacted(self) -> None:
        pgp_body = "lQOYBFtestSyntheticPgpBody0123456789ABCDEF"
        pgp_block = (
            "-----BEGIN PGP " + "PRIVATE KEY BLOCK-----\n"
            f"{pgp_body}\n"
            "-----END PGP " + "PRIVATE KEY BLOCK-----"
        )
        trunc_b64 = "MIIEowIBAAKCAQEA0TruncatedSyntheticKeyLine123456"
        trunc_pem = (
            "-----BEGIN RSA " + "PRIVATE KEY-----\n"
            "Proc-Type: 4,ENCRYPTED\n"
            "DEK-Info: AES-128-CBC,0123456789ABCDEF\n"
            f"{trunc_b64}"
        )
        escaped_b64 = "b3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQ=="
        escaped_pem = '"-----BEGIN OPENSSH ' + 'PRIVATE KEY-----\\r\\n' + escaped_b64 + '"'
        age_key = "AGE-SECRET-" + "KEY-1Q2W3E4R5T6Y7U8I9O0P1A2S3D4F5G6H7J8K9L0Z1X2C3V4B5"

        sample = f"{pgp_block}\n\n{trunc_pem}\n\n{escaped_pem}\n\nage={age_key}\n"
        redacted, hits = relay.redact_secrets(sample)
        kinds = {h["kind"] for h in hits}
        self.assertIn("PRIVATE_KEY", kinds)
        self.assertIn("PRIVATE_KEY_HEADER", kinds)
        self.assertIn("AGE_SECRET_KEY", kinds)
        for leaked in (pgp_body, "0123456789ABCDEF", trunc_b64, escaped_b64, age_key):
            self.assertNotIn(leaked, redacted)

    def test_http_auth_cookie_x_api_key_headers_redacted(self) -> None:
        basic_val = "dXNlcjpTeW50aGV0aWNQYXNzOTk="
        proxy_tok = "SyntheticProxyApiKeyVal98765"
        cookie_val = "SyntheticSessionCookie98765"
        set_cookie_val = "SyntheticSetCookieVal54321"
        x_api_val = "SyntheticXApiKeyVal12345"
        x_amz_val = "SyntheticAmzSecToken887766=="

        sample = (
            f"Authorization: Basic {basic_val}\n"
            f"Proxy-Authorization: Api-Key {proxy_tok}\n"
            f"Cookie: session_id={cookie_val}; theme=dark\n"
            f"Set-Cookie: sid={set_cookie_val}; HttpOnly\n"
            f"X-API-Key: {x_api_val}\n"
            f'{{"x-amz-security-token": "{x_amz_val}"}}\n'
        )
        redacted, hits = relay.redact_secrets(sample)
        kinds = {h["kind"] for h in hits}
        self.assertIn("AUTHORIZATION_HEADER", kinds)
        self.assertIn("COOKIE_HEADER", kinds)
        self.assertIn("X_API_KEY_HEADER", kinds)
        for leaked in (basic_val, proxy_tok, cookie_val, set_cookie_val, x_api_val, x_amz_val):
            self.assertNotIn(leaked, redacted)

    def test_padded_jwt_short_bearer_and_url_query_secrets_redacted(self) -> None:
        padded_jwt = (
            "eyJhbGciOiJIUzI1NiJ9."
            "eyJzdWIiOiJ0ZXN0LXVzZXIifQ."
            "SyntheticPaddedSig12=="
        )
        short_bearer = "ShortTok1234567="
        q_token = "QueryTok9876543210"
        q_sig = "QuerySigVal123456"

        sample = (
            f"jwt={padded_jwt}\n"
            f"Bearer {short_bearer}\n"
            f"https://hooks.example.test/cb?token={q_token}&sig={q_sig}\n"
        )
        redacted, hits = relay.redact_secrets(sample)
        kinds = {h["kind"] for h in hits}
        self.assertIn("JWT_TOKEN", kinds)
        self.assertIn("BEARER_TOKEN", kinds)
        self.assertIn("URL_QUERY_SECRET", kinds)
        for leaked in (padded_jwt, short_bearer, q_token, q_sig):
            self.assertNotIn(leaked, redacted)

        # Cross-line "Bearer\n<word>" must not false-positive after horizontal-space tightening
        benign_multiline = "Bearer\nNormalHeadingIdentifier12345678\n"
        _, multiline_hits = relay.redact_secrets(benign_multiline)
        self.assertEqual(multiline_hits, [])

    def test_non_http_url_creds_and_json_quoted_secrets_blocked_in_cli(self) -> None:
        pg_pass = "PgPass99Secret"
        redis_pass = "RdPass88Secret"
        json_key = "JsonApiSecretVal12345"
        query_tok = "UrlQuerySecretTok98765"

        with tempfile.TemporaryDirectory() as tmp:
            inbox = Path(tmp)
            out_md = Path(tmp) / "packet.md"
            _write_md(
                inbox,
                "hardened_leaks.md",
                f"""
                ---
                title: Infra Connection Debug
                domain: ops
                author: hermes
                reviewer: grokbot
                review: pending
                ---
                db_uri=postgres://svc_user:{pg_pass}@db.internal:5432/app
                cache_uri=redis://default:{redis_pass}@cache.internal:6379/0
                config={{"api_key": "{json_key}"}}
                webhook=https://hooks.example.test/notify?token={query_tok}
                """,
            )
            proc = _run_cli("--inbox", str(inbox), "--out", str(out_md), "--json", "--date", "2026-12-27")
            self.assertEqual(proc.returncode, 1)

            md_written = out_md.read_text(encoding="utf-8")
            combined = proc.stdout + "\n" + md_written + "\n" + proc.stderr
            for leaked in (pg_pass, redis_pass, json_key, query_tok):
                self.assertNotIn(leaked, combined)

            payload = json.loads(proc.stdout)
            self.assertEqual(payload["schema_version"], "1.2.0")
            self.assertEqual(payload["summary"]["blocked_count"], 1)
            self.assertFalse(payload["blocked"][0]["approval_allowed"])
            rule_ids = {f["rule_id"] for f in payload["blocked"][0]["findings"]}
            self.assertIn("PREFLIGHT-SECRET-URL_CREDENTIALS", rule_ids)
            self.assertIn("PREFLIGHT-SECRET-CREDENTIAL_ASSIGNMENT", rule_ids)
            self.assertIn("PREFLIGHT-SECRET-URL_QUERY_SECRET", rule_ids)


class TestEmptyInboxAndBadPaths(unittest.TestCase):
    def test_empty_inbox_exits_zero_gracefully(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inbox = Path(tmp) / "empty_inbox"
            inbox.mkdir()
            out_md = Path(tmp) / "empty_packet.md"

            proc = _run_cli(
                "--inbox",
                str(inbox),
                "--out",
                str(out_md),
                "--strict",
                "--json",
                "--date",
                "2026-12-27",
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "PASS")
            self.assertEqual(payload["summary"]["files_scanned"], 0)
            self.assertEqual(payload["summary"]["pending_found"], 0)
            self.assertEqual(payload["summary"]["decision_packet_count"], 0)
            self.assertEqual(payload["summary"]["estimated_nico_minutes"], 0)
            self.assertTrue(out_md.is_file())
            self.assertIn("0 pending artifacts", out_md.read_text(encoding="utf-8"))

    def test_inbox_with_only_non_pending_or_hidden_files_exits_zero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inbox = Path(tmp)
            _write_md(inbox, "readme.md", "# Plain notes without frontmatter\n")
            _write_md(
                inbox,
                ".hidden/pending.md",
                """
                ---
                title: Hidden Draft
                author: hermes
                reviewer: hermes
                review: pending
                ---
                Hidden directories must be skipped.
                """,
            )
            proc = _run_cli("--inbox", str(inbox), "--strict", "--json")
            self.assertEqual(proc.returncode, 0)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["summary"]["files_scanned"], 1)
            self.assertEqual(payload["summary"]["pending_found"], 0)
            self.assertEqual(payload["summary"]["skipped_non_pending"], 1)

    def test_literary_missing_canon_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inbox = Path(tmp)
            md_path = _write_md(
                inbox,
                "lit_no_canon.md",
                """
                ---
                title: Literary Draft Without Canon
                domain: literary
                author: hook
                reviewer: voz
                review: pending
                ---
                Neo-Citania chapter note for 2027.
                """,
            )
            ev = relay.evaluate_artifact(md_path, inbox, canon_facts=None, strict=False)
            self.assertIsNotNone(ev)
            assert ev is not None
            self.assertFalse(ev.approval_allowed)
            self.assertIn(
                "PREFLIGHT-CANON-UNAVAILABLE",
                [f.rule_id for f in ev.findings],
            )

    def test_symlinks_inside_inbox_are_ignored_safely(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside = _write_md(
                root,
                "outside.md",
                """
                ---
                title: Outside File
                author: hermes
                reviewer: hermes
                review: pending
                ---
                Should never be followed via symlink.
                """,
            )
            inbox = root / "inbox"
            inbox.mkdir()
            (inbox / "escape.md").symlink_to(outside)

            proc = _run_cli("--inbox", str(inbox), "--strict", "--json")
            self.assertEqual(proc.returncode, 0)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["summary"]["files_scanned"], 0)
            self.assertEqual(payload["summary"]["pending_found"], 0)

    def test_markdown_stdout_mode_renders_crisp_packet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inbox = Path(tmp)
            _write_md(
                inbox,
                "ready.md",
                """
                ---
                title: Approve Chapter 1 Welcome Note
                domain: literary
                author: hook
                reviewer: voz
                REVIEW: pending
                priority: P0
                impact: 9
                option_a: Ship Chapter 1 welcome note
                option_b: Hold for second polish pass
                recommended: A
                ---
                Neo-Citania opens on 15 chapters + epilogue for 2027 ($0.99 launch week / $3.99 regular).
                """,
            )
            proc = _run_cli("--inbox", str(inbox), "--date", "2026-12-27")
            self.assertEqual(proc.returncode, 0)
            self.assertIn("# Sunday 15-Minute Decision Packet — 2026-12-27", proc.stdout)
            self.assertIn("Approve Chapter 1 Welcome Note", proc.stdout)
            self.assertIn("Option A *(Recommended)*", proc.stdout)

    def test_bad_paths_and_invalid_cli_args_exit_code_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing_dir = root / "does_not_exist"
            proc_missing = _run_cli("--inbox", str(missing_dir))
            self.assertEqual(proc_missing.returncode, 2)

            # --inbox pointing to a regular file instead of directory
            regular_file = root / "not_a_dir.md"
            regular_file.write_text("# hi\n", encoding="utf-8")
            proc_file = _run_cli("--inbox", str(regular_file))
            self.assertEqual(proc_file.returncode, 2)

            # --canon pointing to missing file
            valid_inbox = root / "inbox"
            valid_inbox.mkdir()
            proc_bad_canon = _run_cli(
                "--inbox", str(valid_inbox), "--canon", str(root / "missing_canon.json")
            )
            self.assertEqual(proc_bad_canon.returncode, 2)

            # --canon pointing to corrupt JSON
            corrupt_canon = root / "corrupt.json"
            corrupt_canon.write_text("{not valid json", encoding="utf-8")
            proc_corrupt = _run_cli("--inbox", str(valid_inbox), "--canon", str(corrupt_canon))
            self.assertEqual(proc_corrupt.returncode, 2)

            # --out pointing to an existing directory
            out_dir = root / "out_dir"
            out_dir.mkdir()
            proc_out_dir = _run_cli("--inbox", str(valid_inbox), "--out", str(out_dir))
            self.assertEqual(proc_out_dir.returncode, 2)

            # --max-items exceeding hard cap of 5
            proc_cap = _run_cli("--inbox", str(valid_inbox), "--max-items", "6")
            self.assertEqual(proc_cap.returncode, 2)

            # --date malformed
            proc_date = _run_cli("--inbox", str(valid_inbox), "--date", "27-12-2026")
            self.assertEqual(proc_date.returncode, 2)


class TestConsolidatedBundleGates(unittest.TestCase):
    @staticmethod
    def _passing_bundle_status_payload() -> dict:
        return {
            "bundles": {
                "feat/agy-bundle-goalworld-site-20261222": {
                    "author": "obra",
                    "reviewer": "voz",
                    "status": "PASS",
                    "summary": (
                        "GoalWorld Site Canon v7.1 locked (Neo-Citania, 15 chapters + epilogue, "
                        "$0.99 launch week / $3.99 regular, 2027) with Spanish es/book & es/universe "
                        "surfaces and strict literary brand separation."
                    ),
                    "gates": {
                        "es/book": {"status": "PASS", "details": "182/182 tests passing"},
                        "es/universe": {"status": "PASS", "details": "189/189 tests passing"},
                        "living_canon_compiler.py --strict": "PASS",
                        "studio_pulse_gate.py --strict": "PASS",
                        "site_ci_runner.py --strict": "PASS",
                    },
                    "checks": {
                        "canon_v71": True,
                        "es_surfaces": True,
                        "brand_separation": True,
                    },
                },
                "feat/agy-bundle-film-pipeline-20261222": {
                    "author": "director-neural",
                    "reviewer": "voz",
                    "status": "PASS",
                    "summary": (
                        "Visual-drift Pre-QC HTML board green; all clips labelled Made with AI "
                        "with zero AI voices (captions-only / Nico voice)."
                    ),
                    "gates": {
                        "preqc review-sheet": {"status": "PASS", "details": "109/109 tests passing"},
                    },
                    "checks": {
                        "preqc_review_sheet": True,
                        "made_with_ai": True,
                        "zero_ai_voice": True,
                    },
                },
                "feat/agy-bundle-goalchain-devnet-20261222": {
                    "author": "hermes",
                    "reviewer": "grokbot",
                    "status": "PASS",
                    "summary": (
                        "GoalChain Play Solana Devnet sandbox arcade verified offline with "
                        "zero investment, no presale, and no mainnet SOL."
                    ),
                    "gates": {
                        "goalchain_arcade_e2e_smoke.mjs --strict": {
                            "status": "PASS",
                            "details": "229 assertions, 65/65 tests",
                        },
                    },
                    "checks": {
                        "devnet_only": True,
                        "arcade_e2e_smoke": True,
                        "zero_investment_language": True,
                    },
                },
            }
        }

    def test_bundle_gate_registry_integrity(self) -> None:
        """Verify all 3 consolidated PR bundles and all 7 strict gates are wired deterministically."""
        self.assertEqual(relay.SCHEMA_VERSION, "1.2.0")
        self.assertEqual(
            relay.CONSOLIDATED_BUNDLE_ORDER,
            ("goalworld-site", "film-pipeline", "goalchain-devnet"),
        )
        self.assertEqual(set(relay.CONSOLIDATED_BUNDLE_GATES.keys()), set(relay.CONSOLIDATED_BUNDLE_ORDER))

        expected_branches = {
            "goalworld-site": "feat/agy-bundle-goalworld-site-20261222",
            "film-pipeline": "feat/agy-bundle-film-pipeline-20261222",
            "goalchain-devnet": "feat/agy-bundle-goalchain-devnet-20261222",
        }
        expected_gates = {
            "goalworld-site": [
                "es/book",
                "es/universe",
                "living_canon_compiler.py --strict",
                "studio_pulse_gate.py --strict",
                "site_ci_runner.py --strict",
            ],
            "film-pipeline": ["preqc review-sheet"],
            "goalchain-devnet": ["goalchain_arcade_e2e_smoke.mjs --strict"],
        }

        for bid, branch in expected_branches.items():
            cfg = relay.CONSOLIDATED_BUNDLE_GATES[bid]
            self.assertEqual(cfg["branch"], branch)
            self.assertEqual(relay.resolve_bundle_id(bid), bid)
            self.assertEqual(relay.resolve_bundle_id(branch), bid)
            self.assertEqual([g["id"] for g in cfg["required_gates"]], expected_gates[bid])
            self.assertTrue(cfg["policy_invariants"])

        self.assertIsNone(relay.resolve_bundle_id("feat/nonexistent-bundle"))

    def test_sunday_decision_packet_renders_all_three_bundles_gate_statuses(self) -> None:
        """Verify JSON & Markdown Sunday Packet renders all 3 green bundles and rejects symlinks."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inbox = root / "inbox"
            inbox.mkdir()
            _write_md(
                inbox,
                "site_release_note.md",
                """
                ---
                title: Approve GoalWorld Site Wave-2 ES Surface
                domain: literary
                bundle: feat/agy-bundle-goalworld-site-20261222
                author: obra
                reviewer: voz
                review: pending
                priority: P1
                impact: 9
                gates_passed: [es/book, es/universe, living_canon_compiler.py --strict, studio_pulse_gate.py --strict, site_ci_runner.py --strict]
                option_a: Approve Wave-2 ES preview pack
                option_b: Hold for extra copy polish
                ---
                Neo-Citania opens across 15 chapters + epilogue for 2027 ($0.99 launch week / $3.99 regular).
                """,
            )
            bundle_file = root / "bundle_status.json"
            bundle_file.write_text(
                json.dumps(self._passing_bundle_status_payload(), indent=2),
                encoding="utf-8",
            )
            out_md = root / "SUNDAY_PACKET.md"

            proc = _run_cli(
                "--inbox",
                str(inbox),
                "--bundle-status",
                str(bundle_file),
                "--out",
                str(out_md),
                "--date",
                "2026-12-27",
                "--strict",
                "--json",
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["schema_version"], "1.2.0")
            self.assertEqual(payload["status"], "PASS")
            self.assertEqual(payload["summary"]["bundles_evaluated"], 3)
            self.assertEqual(payload["summary"]["bundles_ready"], 3)
            self.assertEqual(payload["summary"]["bundles_blocked"], 0)
            self.assertEqual(payload["summary"]["bundle_escalations"], 0)
            self.assertEqual(payload["bundle_readiness"]["status"], "READY")
            self.assertEqual(payload["bundle_readiness"]["missing_bundles"], [])

            packet_md = out_md.read_text(encoding="utf-8")
            self.assertIn("## Consolidated PR Bundle Readiness (3 / 3 Ready)", packet_md)
            self.assertIn("feat/agy-bundle-goalworld-site-20261222", packet_md)
            self.assertIn("feat/agy-bundle-film-pipeline-20261222", packet_md)
            self.assertIn("feat/agy-bundle-goalchain-devnet-20261222", packet_md)
            self.assertIn("5/5 PASS", packet_md)
            self.assertIn("1/1 PASS", packet_md)

            # Symlink safety: --bundle-status symlink must fail closed with exit code 2
            sym_bundle = root / "symlink_bundle.json"
            sym_bundle.symlink_to(bundle_file)
            proc_sym = _run_cli("--inbox", str(inbox), "--bundle-status", str(sym_bundle))
            self.assertEqual(proc_sym.returncode, 2)
            self.assertIn("symlink", proc_sym.stderr.lower())

    def test_failing_bundle_gate_blocks_and_escalates_to_nico_decision_queue(self) -> None:
        """Failing strict gates or domain breaches must block approval and escalate P0 to Nico."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inbox = root / "inbox"
            inbox.mkdir()
            bundle_data = self._passing_bundle_status_payload()

            # Break 1: GoalChain strict smoke gate fails + investment language violation
            gc = bundle_data["bundles"]["feat/agy-bundle-goalchain-devnet-20261222"]
            gc["gates"]["goalchain_arcade_e2e_smoke.mjs --strict"] = {
                "status": "FAIL",
                "details": "Assertion 142 failed; presale yield banner leaked",
            }
            # Break 2: Film omits Made with AI & introduces AI voiceover
            film = bundle_data["bundles"]["feat/agy-bundle-film-pipeline-20261222"]
            film["summary"] = "Trailer cut with AI voiceover narration."
            film["checks"]["made_with_ai"] = False

            bundle_file = root / "failing_bundles.json"
            bundle_file.write_text(json.dumps(bundle_data, indent=2), encoding="utf-8")
            out_md = root / "ESCALATED_PACKET.md"

            proc = _run_cli(
                "--inbox",
                str(inbox),
                "--bundle-status",
                str(bundle_file),
                "--out",
                str(out_md),
                "--date",
                "2026-12-27",
                "--json",
            )
            self.assertEqual(proc.returncode, 1)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "FAIL")
            self.assertEqual(payload["summary"]["bundles_ready"], 1)
            self.assertEqual(payload["summary"]["bundles_blocked"], 2)
            self.assertEqual(payload["summary"]["bundle_escalations"], 2)
            self.assertEqual(payload["summary"]["decision_packet_count"], 2)
            self.assertLessEqual(payload["summary"]["estimated_nico_minutes"], 15)

            # Both failing bundles escalated to Nico's decision queue as P0 non-approvable blockers
            escalated_ids = {item["bundle_id"] for item in payload["decision_packet"]}
            self.assertEqual(escalated_ids, {"film-pipeline", "goalchain-devnet"})
            for item in payload["decision_packet"]:
                self.assertEqual(item["priority_label"], "P0")
                self.assertFalse(item["approval_allowed"])
                self.assertEqual(item["review_verdict"], "ESCALATED_BUNDLE_BLOCKER")
                self.assertEqual(item["recommended_review_state"], "changes_requested")

            bundles_by_id = {b["bundle_id"]: b for b in payload["bundle_readiness"]["bundles"]}
            self.assertEqual(bundles_by_id["goalworld-site"]["status"], "READY")
            self.assertEqual(bundles_by_id["film-pipeline"]["status"], "BLOCKED")
            self.assertEqual(bundles_by_id["goalchain-devnet"]["status"], "BLOCKED")

            gc_rules = {f["rule_id"] for f in bundles_by_id["goalchain-devnet"]["findings"]}
            self.assertIn("BUNDLE-GATE-FAILED", gc_rules)
            self.assertIn("GOALCHAIN-PLAY-PRESALE", gc_rules)
            self.assertIn("GOALCHAIN-PLAY-YIELD", gc_rules)

            film_rules = {f["rule_id"] for f in bundles_by_id["film-pipeline"]["findings"]}
            self.assertIn("FILM-NO-AI-VOICES", film_rules)
            self.assertIn("FILM-MISSING-MADE-WITH-AI", film_rules)
            self.assertIn("BUNDLE-POLICY-MADE_WITH_AI", film_rules)

            md_text = out_md.read_text(encoding="utf-8")
            self.assertIn("## Consolidated PR Bundle Readiness (1 / 3 Ready)", md_text)
            self.assertIn("### Bundle Gate Blockers", md_text)
            self.assertIn("[BUNDLE BLOCKER]", md_text)
            self.assertIn("BLOCKED (ESCALATED_BUNDLE_BLOCKER)", md_text)

    def test_bundle_metadata_secret_redaction_preserved(self) -> None:
        """Secrets in --bundle-status metadata must block, escalate, and never leak anywhere."""
        fake_gh = "ghp_" + "BundleMetaSyntheticToken0123456789abcd"
        fake_sk = "sk-proj-" + "BundleGateSecretKey9876543210abcdef"
        fake_pg_pw = "BundleDbPass998877"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inbox = root / "inbox"
            inbox.mkdir()
            bundle_data = self._passing_bundle_status_payload()
            site = bundle_data["bundles"]["feat/agy-bundle-goalworld-site-20261222"]
            site["notes"] = f"CI trace leaked {fake_gh} and postgres://ci:{fake_pg_pw}@db.local/app"
            site["gates"]["site_ci_runner.py --strict"] = {
                "status": "PASS",
                "details": f"runner env token={fake_sk}",
            }

            bundle_file = root / "leaky_bundle_status.json"
            bundle_file.write_text(json.dumps(bundle_data, indent=2), encoding="utf-8")
            out_md = root / "REDACTED_PACKET.md"

            proc = _run_cli(
                "--inbox",
                str(inbox),
                "--bundle-status",
                str(bundle_file),
                "--out",
                str(out_md),
                "--date",
                "2026-12-27",
                "--json",
            )
            self.assertEqual(proc.returncode, 1)

            md_written = out_md.read_text(encoding="utf-8")
            combined = proc.stdout + "\n" + md_written + "\n" + proc.stderr
            for secret_val in (fake_gh, fake_sk, fake_pg_pw):
                self.assertNotIn(secret_val, combined)

            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "FAIL")
            self.assertEqual(payload["summary"]["secrets_redacted"], 3)
            self.assertEqual(payload["summary"]["bundles_blocked"], 1)
            self.assertEqual(payload["summary"]["bundle_escalations"], 1)

            site_eval = next(
                b for b in payload["bundle_readiness"]["bundles"] if b["bundle_id"] == "goalworld-site"
            )
            self.assertEqual(site_eval["status"], "BLOCKED")
            self.assertFalse(site_eval["approval_allowed"])
            rule_ids = {f["rule_id"] for f in site_eval["findings"]}
            self.assertIn("PREFLIGHT-SECRET-GITHUB_TOKEN", rule_ids)
            self.assertIn("PREFLIGHT-SECRET-OPENAI_OR_API_SK", rule_ids)
            self.assertIn("PREFLIGHT-SECRET-URL_CREDENTIALS", rule_ids)
            self.assertIn("[REDACTED:GITHUB_TOKEN]", site_eval["notes"])
            self.assertIn("Security Notice", md_written)

    def test_malformed_bundle_status_reports_fail_closed(self) -> None:
        """Corrupt/wrong-type bundle files exit 2; malformed entries block fail-closed (exit 1)."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inbox = root / "inbox"
            inbox.mkdir()

            # 1. Corrupt JSON, non-object root, and wrong-type 'bundles' container -> exit 2
            for name, raw_text in (
                ("corrupt.json", "{not valid json"),
                ("list_root.json", json.dumps(["not-an-object"])),
                ("bad_container.json", json.dumps({"bundles": "invalid-scalar"})),
            ):
                bad_file = root / name
                bad_file.write_text(raw_text, encoding="utf-8")
                proc_bad = _run_cli("--inbox", str(inbox), "--bundle-status", str(bad_file))
                self.assertEqual(proc_bad.returncode, 2, msg=f"{name}: {proc_bad.stderr}")

            # 2. Malformed bundle entries inside valid JSON under --strict -> fail-closed exit 1
            malformed_payload = {
                "bundles": {
                    "feat/agy-bundle-goalworld-site-20261222": "not-a-dict-entry",
                    "feat/unregistered-rogue-bundle": {"status": "PASS"},
                    "film-pipeline": {
                        "branch": "feat/wrong-film-branch",
                        "author": "voz",
                        "reviewer": "Voz",
                        "summary": "Made with AI preview cut.",
                        "gates": {"preqc review-sheet": "PASS"},
                    },
                }
            }
            malformed_file = root / "malformed_entries.json"
            malformed_file.write_text(json.dumps(malformed_payload), encoding="utf-8")

            proc = _run_cli(
                "--inbox",
                str(inbox),
                "--bundle-status",
                str(malformed_file),
                "--strict",
                "--json",
                "--date",
                "2026-12-27",
            )
            self.assertEqual(proc.returncode, 1)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "FAIL")
            self.assertEqual(payload["summary"]["bundles_ready"], 0)
            self.assertEqual(payload["summary"]["bundles_blocked"], 3)

            by_id = {b["bundle_id"]: b for b in payload["bundle_readiness"]["bundles"]}
            self.assertFalse(by_id["goalworld-site"]["approval_allowed"])
            self.assertIn(
                "BUNDLE-INVALID-ENTRY",
                {f["rule_id"] for f in by_id["goalworld-site"]["findings"]},
            )
            self.assertIn(
                "BUNDLE-UNKNOWN-ID",
                {f["rule_id"] for f in by_id["feat/unregistered-rogue-bundle"]["findings"]},
            )
            film_rules = {f["rule_id"] for f in by_id["film-pipeline"]["findings"]}
            self.assertIn("BUNDLE-BRANCH-MISMATCH", film_rules)
            self.assertIn("PEER-SELF-REVIEW", film_rules)
            global_rules = {f["rule_id"] for f in payload["bundle_readiness"]["global_findings"]}
            self.assertIn("BUNDLE-NOT-REPORTED", global_rules)

    def test_bundle_status_symlink_and_unsafe_file_refusal(self) -> None:
        """--bundle-status must refuse direct/dangling symlinks, directories, and >1 MiB files."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inbox = root / "inbox"
            inbox.mkdir()

            secret_canary = "ghp_" + "SymlinkTargetCanary0123456789abcdef"
            target_file = root / "target_bundle.json"
            target_file.write_text(
                json.dumps({"notes": secret_canary, "bundles": {}}), encoding="utf-8"
            )

            direct_sym = root / "direct_symlink.json"
            direct_sym.symlink_to(target_file)
            proc_sym = _run_cli("--inbox", str(inbox), "--bundle-status", str(direct_sym))
            self.assertEqual(proc_sym.returncode, 2)
            self.assertIn("symlink", proc_sym.stderr.lower())
            self.assertNotIn(secret_canary, proc_sym.stdout + proc_sym.stderr)

            with self.assertRaisesRegex(ValueError, "symlink"):
                relay.load_bundle_status_file(direct_sym)

            dangling_sym = root / "dangling_symlink.json"
            dangling_sym.symlink_to(root / "nonexistent_target.json")
            proc_dangling = _run_cli("--inbox", str(inbox), "--bundle-status", str(dangling_sym))
            self.assertEqual(proc_dangling.returncode, 2)
            self.assertIn("symlink", proc_dangling.stderr.lower())

            dir_target = root / "bundle_dir"
            dir_target.mkdir()
            proc_dir = _run_cli("--inbox", str(inbox), "--bundle-status", str(dir_target))
            self.assertEqual(proc_dir.returncode, 2)
            self.assertIn("regular file", proc_dir.stderr.lower())

            oversized = root / "oversized_bundle.json"
            oversized.write_bytes(b"{" + (b" " * (relay.MAX_BUNDLE_STATUS_BYTES + 32)) + b"}")
            proc_big = _run_cli("--inbox", str(inbox), "--bundle-status", str(oversized))
            self.assertEqual(proc_big.returncode, 2)
            self.assertIn("safety cap", proc_big.stderr.lower())

    def test_nested_bundle_secret_redaction_depth_guard_and_markdown_safety(self) -> None:
        """Verify nested bundle redaction, same-line snippet safety, >64 depth guard & MD escaping."""
        s_gh = "ghp_" + "SameLineFirstSecret0123456789abcdef"
        s_deploy = "SyntheticDeploySecret99887766"
        s_auth = "QueryAuthVal9876543210"
        s_pwd = "QueryPwdSecret12345678"
        s_raw_auth = "SyntheticRawAuthToken99887766"

        # Build a 70-level deeply nested payload (> 64 recursion cap)
        deep_nested: object = {"leaf": "ok"}
        for _ in range(70):
            deep_nested = {"nested": deep_nested}

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inbox = root / "inbox"
            inbox.mkdir()
            bundle_data = self._passing_bundle_status_payload()
            bundle_data["metadata"] = {
                "hooks": [
                    f"https://hooks.example.test/cb?pwd={s_pwd}&auth={s_auth}",
                    f"Authorization: {s_raw_auth}",
                ],
                "deep_payload": deep_nested,
            }
            site = bundle_data["bundles"]["feat/agy-bundle-goalworld-site-20261222"]
            # Two different secret types on the SAME line + nested dict + pipe in failing gate name
            site["evidence"] = {
                "ci_trace": [f"{s_gh} ci_deploy_token={s_deploy}"],
            }
            site["gates"]["gate|pipe_check"] = {
                "status": "FAIL",
                "details": "failed check",
            }
            bundle_data["bundles"]["feat/rogue|bundle"] = {
                "branch": "feat/pipe|break\ninjected",
                "status": "FAIL",
            }

            bundle_file = root / "nested_bundle_status.json"
            bundle_file.write_text(json.dumps(bundle_data), encoding="utf-8")
            out_md = root / "NESTED_SAFE_PACKET.md"

            proc = _run_cli(
                "--inbox",
                str(inbox),
                "--bundle-status",
                str(bundle_file),
                "--out",
                str(out_md),
                "--date",
                "2026-12-27",
                "--json",
            )
            self.assertEqual(proc.returncode, 1)

            md_written = out_md.read_text(encoding="utf-8")
            combined = proc.stdout + "\n" + md_written + "\n" + proc.stderr
            for secret_val in (s_gh, s_deploy, s_auth, s_pwd, s_raw_auth):
                self.assertNotIn(secret_val, combined)

            payload = json.loads(proc.stdout)
            site_eval = next(
                b for b in payload["bundle_readiness"]["bundles"] if b["bundle_id"] == "goalworld-site"
            )
            site_rules = {f["rule_id"] for f in site_eval["findings"]}
            self.assertIn("PREFLIGHT-SECRET-GITHUB_TOKEN", site_rules)
            self.assertIn("PREFLIGHT-SECRET-CREDENTIAL_ASSIGNMENT", site_rules)
            # Same-line snippet safety: neither finding snippet may leak the sibling secret
            for finding in site_eval["findings"]:
                self.assertNotIn(s_gh, finding.get("snippet", ""))
                self.assertNotIn(s_deploy, finding.get("snippet", ""))

            global_rules = {f["rule_id"] for f in payload["bundle_readiness"]["global_findings"]}
            self.assertIn("PREFLIGHT-SECRET-URL_QUERY_SECRET", global_rules)
            self.assertIn("PREFLIGHT-SECRET-AUTHORIZATION_HEADER", global_rules)

            # Recursion depth guard (>64) caps cleanly without RecursionError
            capped_struct = relay.redact_structure(deep_nested)
            self.assertIn("[REDACTED:MAX_DEPTH]", json.dumps(capped_struct))

            # Markdown table safety: pipes escaped and newlines collapsed in bundle readiness table
            self.assertIn(r"`gate\|pipe_check`", md_written)
            rogue_rows = [
                line for line in md_written.splitlines() if "feat/pipe\\|break injected" in line
            ]
            self.assertEqual(len(rogue_rows), 1)
            self.assertEqual(rogue_rows[0].replace("\\|", "").count("|"), 7)


if __name__ == "__main__":
    unittest.main()
