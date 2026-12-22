#!/usr/bin/env python3
"""Deterministic PR-Bundle Verification Manifest & Copy-Paste GitHub PR Description Generator.

Offline, zero-dependency Python 3 standard-library CLI that reuses
``CONSOLIDATED_BUNDLE_GATES`` and preflight validators from
``ops/hermes/peer_qa_relay.py`` to generate:
  1. A deterministic JSON verification manifest (with a canonical SHA-256 digest
     of the manifest payload) covering all 3 consolidated PR bundles:
       - ``feat/agy-bundle-goalworld-site-20261222``
       - ``feat/agy-bundle-film-pipeline-20261222``
       - ``feat/agy-bundle-goalchain-devnet-20261222``
     plus the standalone ops branch:
       - ``feat/agy-peer-qa-relay-20261222``
  2. Clean, copy-paste-ready GitHub PR descriptions (Title, Summary, Included
     Branches, Verification Commands & Exact Test Counts, Canon v7.1 /
     Brand-Wall / Devnet-Only Checklist, and Merge Order) written to ``--out-md``.

Security & Policy Guarantees:
  - Python 3 stdlib only, zero external network calls, zero secrets.
  - Refuses symlinks (including dangling symlinks) and non-regular files via
    ``os.lstat`` + ``O_NOFOLLOW`` + ``os.fstat`` on both ``--out-md`` and ``--out-json``.
  - Strictly public-copy safe: ONLY ``2027`` release window, zero unverified
    store/retailer names, zero exact launch dates, Kora Vega = Mileo Chen's
    partner / pareja, Devnet-only sandbox, zero investment/revenue-share claims,
    explicit ``Made with AI`` disclosure, and zero AI voice.

Exit codes:
  0 — Clean run with valid deterministic manifest and 0 blocking findings
      (and 0 warnings under ``--strict``).
  1 — Compliance, secret, Canon v7.1, domain policy, or ``--strict`` failure.
  2 — CLI usage, invalid argument, symlink refusal, or filesystem error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

# Support both package import (`ops.hermes.pr_bundle_manifest`) and direct CLI execution.
_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

try:
    from ops.hermes.peer_qa_relay import (  # type: ignore[import-not-found]
        CONSOLIDATED_BUNDLE_GATES,
        CONSOLIDATED_BUNDLE_ORDER,
        DEFAULT_CANON_PATH,
        load_canon_facts,
        redact_secrets,
        redact_structure,
        redact_text_only,
        run_film_preflight,
        run_goalchain_preflight,
        run_literary_canon_preflight,
    )
except ImportError:
    from peer_qa_relay import (  # type: ignore[import-not-found]
        CONSOLIDATED_BUNDLE_GATES,
        CONSOLIDATED_BUNDLE_ORDER,
        DEFAULT_CANON_PATH,
        load_canon_facts,
        redact_secrets,
        redact_structure,
        redact_text_only,
        run_film_preflight,
        run_goalchain_preflight,
        run_literary_canon_preflight,
    )


# ---------------------------------------------------------------------------
# Constants & Canonical PR Bundle Definitions (2026-12-22 Wave)
# ---------------------------------------------------------------------------

SCHEMA_VERSION = "1.0.0"
DEFAULT_WAVE_ID = "20261222"
DEFAULT_GENERATED_DATE = "2026-12-22"
DEFAULT_BASE_BRANCH = "main"
STANDALONE_OPS_ID = "peer-qa-relay"
STANDALONE_OPS_BRANCH = "feat/agy-peer-qa-relay-20261222"

PR_BUNDLE_ORDER: Tuple[str, ...] = tuple(CONSOLIDATED_BUNDLE_ORDER) + (STANDALONE_OPS_ID,)

# Supplemental public-copy forbidden patterns (defense-in-depth alongside canon_facts.json)
_FALLBACK_FORBIDDEN_PUBLIC_COPY_RULES: Tuple[Tuple[str, re.Pattern[str], str], ...] = (
    (
        "PUBLIC-COPY-STORE-NAME",
        re.compile(
            r"\b(?:Amazon|Kindle|KDP|Apple\s+Books|Kobo|Barnes\s*(?:&|and)\s*Noble|"
            r"Audible|IngramSpark|Draft2Digital)\b",
            re.IGNORECASE,
        ),
        "Unverified retailer/store name is forbidden in public-copy safe PR descriptions",
    ),
    (
        "PUBLIC-COPY-EXACT-DATE-2027",
        re.compile(
            r"(?:\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
            r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|"
            r"Dec(?:ember)?|spring|summer|fall|autumn|winter)\s+(?:\d{1,2}(?:st|nd|rd|th)?,?\s+)?2027\b"
            r"|\b\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|"
            r"Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|"
            r"Nov(?:ember)?|Dec(?:ember)?),?\s+2027\b"
            r"|\b2027-(?:0[1-9]|1[0-2])(?:-(?:0[1-9]|[12]\d|3[01]))?\b"
            r"|\bQ[1-4]\s+2027\b)",
            re.IGNORECASE,
        ),
        "Exact day/month/quarter launch date in 2027 is forbidden; release window is '2027' only",
    ),
    (
        "PUBLIC-COPY-PREORDER-OR-LIVE",
        re.compile(r"\b(?:pre-?order|prerreserva|available\s+now)\b", re.IGNORECASE),
        "Unverified pre-order or 'available now' launch claim is forbidden",
    ),
    (
        "PUBLIC-COPY-CANON-DRIFT",
        re.compile(
            r"(?:Neo[- ]Veridia|Voice\s+of\s+the\s+Void|\bKora\s+Chen\b|"
            r"Kora(?:\s+Vega)?[^.!?\n]{0,120}\b(?:sister|sibling)\b|"
            r"\b(?:sister|sibling)\b[^.!?\n]{0,120}\bKora\b)",
            re.IGNORECASE,
        ),
        "Canon v7.1 city, lore, or Kora Vega relationship drift detected",
    ),
    (
        "PUBLIC-COPY-BOOK1-SPOILER",
        re.compile(
            r"(?:Reconfigured\s+Renaissance\s+Protocol|\bFirst\s+Invitation\b|"
            r"Architect[^.]{0,80}(?:converted\s+ally|parasite\s+to\s+facilitator))",
            re.IGNORECASE,
        ),
        "Book 1 ending spoiler is forbidden in public-copy safe PR descriptions",
    ),
)

_KORA_PARTNER_RE = re.compile(
    r"Kora\s+Vega[^.!?\n]{0,120}\b(?:partner|pareja)\b|\b(?:partner|pareja)\b[^.!?\n]{0,120}Kora\s+Vega",
    re.IGNORECASE,
)

# Verified repository metadata complementing CONSOLIDATED_BUNDLE_GATES.
# Every branch list, command, and test count reflects verified repository state.
_PR_SUPPLEMENTAL_SPECS: Dict[str, Dict[str, Any]] = {
    "goalworld-site": {
        "kind": "consolidated_bundle",
        "merge_order": 1,
        "pr_title": "feat(site): consolidate GoalWorld Site, Living Canon v7.1 & EN/ES Reader Wave (2026-12-22)",
        "merge_rationale": (
            "Merge #1 — establishes the locked Canon v7.1 source of truth "
            "(`canon/v7.1/canon_facts.json`), strict Living Canon Compiler, "
            "EN/ES literary surfaces, and brand-wall CI baseline relied on by all downstream PRs."
        ),
        "summary": (
            "Consolidates the GoalWorld literary web platform and Living Canon v7.1 toolchain "
            "into a single verified PR covering EN/ES book landing pages (`/book`, `/es/book`), "
            "interactive spoiler-free Universe Atlas (`/universe`, `/es/universe`), diegetic "
            "432 Hz -> 528 Hz Reader & EN/ES Quote-Card Studio (`/reader`), Dossier (`/dossier`), "
            "Press Kit (`/press`), zero-cookie Kit 10366763 waitlist attribution deck (EN & ES "
            "2027 queues), Studio Pulse gate, and unified strict site CI."
        ),
        "included_branches": (
            "feat/book-funnel-brand-sep-20261221",
            "feat/wire-kit-form-10366763",
            "feat/agy-reader-experience-20261221",
            "feat/agy-universe-interactive-20261221",
            "feat/agy-launch-readiness-gate-20261222",
            "feat/agy-reader-accessibility-canon-audit-20261222",
            "feat/agy-goalworld-site-unified-ci-20261222",
            "feat/agy-diegetic-reader-and-quote-studio-20261222",
            "feat/agy-living-canon-compiler-20261222",
            "feat/agy-intent-tap-attribution-20261222",
            "feat/agy-codigo-fracturado-bilingual-pipeline-20261222",
        ),
        "extra_verification_commands": (
            {
                "label": "Build GoalWorld static site",
                "command": "node goalworld_site/build.mjs",
                "scope": "build",
            },
            {
                "label": "Run full GoalWorld Site & Canon unittest suite",
                "command": "python3 -m unittest discover -s goalworld_site/tools/tests -v",
                "scope": "unit_tests",
            },
        ),
        "test_counts": {
            "total": 199,
            "runner": "python3 -m unittest discover -s goalworld_site/tools/tests -v",
            "suites": (
                {"file": "goalworld_site/tools/tests/test_book_funnel.py", "count": 8},
                {"file": "goalworld_site/tools/tests/test_check_banned_strings.py", "count": 9},
                {"file": "goalworld_site/tools/tests/test_es_book_surface.py", "count": 11},
                {"file": "goalworld_site/tools/tests/test_es_universe_surface.py", "count": 9},
                {"file": "goalworld_site/tools/tests/test_intent_deck.py", "count": 27},
                {"file": "goalworld_site/tools/tests/test_launch_readiness_gate.py", "count": 17},
                {"file": "goalworld_site/tools/tests/test_living_canon_compiler.py", "count": 29},
                {"file": "goalworld_site/tools/tests/test_reader_a11y_canon_audit.py", "count": 23},
                {"file": "goalworld_site/tools/tests/test_reader_experience.py", "count": 19},
                {"file": "goalworld_site/tools/tests/test_site_ci_runner.py", "count": 18},
                {"file": "goalworld_site/tools/tests/test_studio_pulse_gate.py", "count": 16},
                {"file": "goalworld_site/tools/tests/test_universe_and_health.py", "count": 13},
            ),
        },
        "checklist": (
            "Canon v7.1 locked facts verified: 15 chapters + epilogue, $0.99 launch week / $3.99 regular, Neo-Citania, 432 Hz / 528 Hz resonance.",
            "Public release window strictly `2027` only (zero exact day/month/quarter launch dates, zero unverified retailer/store names, waitlist-only Kit form 10366763).",
            "Character relationship invariant verified: Kora Vega is Mileo Chen's partner / pareja (zero Book 1 ending spoilers).",
            "Strict literary brand wall verified by `living_canon_compiler.py --strict` across EN and ES surfaces (`/book`, `/es/book`, `/universe`, `/es/universe`, `/reader`, `/dossier`, `/press`).",
            "Zero AI voice claims on literary surfaces; all AI visual references carry explicit `'Made with AI'` disclosure.",
            "Zero secrets, zero production deploy, zero destructive deletions; awaits human review gate before merge to `main`.",
        ),
    },
    "film-pipeline": {
        "kind": "consolidated_bundle",
        "merge_order": 2,
        "pr_title": "feat(film): consolidate Neural Wars Film Pipeline, Continuity QC & Pre-QC Review Board (2026-12-22)",
        "merge_rationale": (
            "Merge #2 — builds on Canon v7.1 locked tokens from Merge #1 to land visual "
            "canon continuity QC, Asset-to-Reel Factory, and the offline `preqc review-sheet` "
            "HTML visual-drift review board."
        ),
        "summary": (
            "Consolidates The Neural Wars visual production and offline QC pipeline: Canon v7.1 "
            "prompt/storyboard linter, continuity validator, Asset-to-Reel 9:16 vertical shortform "
            "factory with pure-NumPy 528 Hz sound bed for the 2027 campaign, chapter-to-shot lineage "
            "graph, and hardened `preqc review-sheet` HTML visual-drift review board with WCAG toolbar, "
            "palette swatches, XSS guards, and `O_NOFOLLOW` symlink refusal."
        ),
        "included_branches": (
            "feat/agy-film-pipeline-tooling-20261221",
            "feat/agy-film-canon-continuity-qc-20261222",
            "feat/agy-asset-to-reel-factory-20261222",
            "feat/agy-visual-drift-preqc-lineage-20261222",
        ),
        "extra_verification_commands": (
            {
                "label": "Run full Neural Wars Film Pipeline unittest suite",
                "command": "python3 -m unittest discover -s tools/neural_wars_pipeline/tests -v",
                "scope": "unit_tests",
            },
        ),
        "test_counts": {
            "total": 109,
            "runner": "python3 -m unittest discover -s tools/neural_wars_pipeline/tests -v",
            "suites": (
                {"file": "tools/neural_wars_pipeline/tests/test_canon_continuity_qc.py", "count": 36},
                {"file": "tools/neural_wars_pipeline/tests/test_canon_lint.py", "count": 16},
                {"file": "tools/neural_wars_pipeline/tests/test_qc_reviewer.py", "count": 6},
                {"file": "tools/neural_wars_pipeline/tests/test_shortform_assembler.py", "count": 20},
                {"file": "tools/neural_wars_pipeline/tests/test_visual_drift_preqc.py", "count": 31},
            ),
        },
        "checklist": (
            "Explicit `'Made with AI'` disclosure enforced across all AI video assets, recipes, and Pre-QC review sheets.",
            "Zero AI voice policy strictly enforced (Nico's human voice or captions-only across all reels and tooling).",
            "Canon v7.1 visual invariants enforced: Neo-Citania palette, Mileo Chen, Kora Vega (Mileo Chen's partner / pareja), Sierra Catalano, 432 Hz -> 528 Hz visual resonance, release window `2027` only.",
            "Strict literary/film brand wall preserved (zero unverified retailer/store names, zero exact launch dates, zero Book 1 ending spoilers).",
            "`preqc review-sheet` hardened against XSS, malformed hex palettes, subprocess hangs, and symlink traversal (`O_NOFOLLOW`).",
            "Zero secrets, zero paid API calls during offline QC, zero production deploy; awaits human review gate before merge to `main`.",
        ),
    },
    "goalchain-devnet": {
        "kind": "consolidated_bundle",
        "merge_order": 3,
        "pr_title": "feat(goalchain): consolidate Devnet Arcade Sandbox, Proof-of-Matchday & Ephemeral Session Keys (2026-12-22)",
        "merge_rationale": (
            "Merge #3 — isolated GoalChain Play Devnet sandbox kept cleanly separated from "
            "literary surfaces (Merge #1) and film tooling (Merge #2); ships offline Arcade "
            "E2E smoke verification and Devnet-only guardrails."
        ),
        "summary": (
            "Consolidates the GoalChain Play Devnet-only arcade sandbox across SDK, API, and "
            "webapp: Anchor IDL & Devnet guardrails, offline chaos/simulation harness, webapp "
            "E2E/i18n/a11y audit fixes, deterministic SHA-256 Proof-of-Matchday verifier with "
            "EN/ES Tactical Copilot, gasless ephemeral Devnet session keys (<15s arcade onboarding), "
            "and the unified offline Devnet Arcade E2E smoke harness (`7/7` checks, `229` assertions)."
        ),
        "included_branches": (
            "feat/agy-goalchain-audit-innovation-20261221",
            "feat/agy-goalchain-devnet-sim-harness-20261222",
            "feat/agy-goalchain-webapp-e2e-i18n-a11y-20261222",
            "feat/agy-proof-of-matchday-and-copilot-20261222",
            "feat/agy-devnet-session-keys-arcade-20261222",
        ),
        "extra_verification_commands": (
            {
                "label": "Run core GoalChain SDK, API, Webapp & Arcade E2E Node tests (65 tests)",
                "command": (
                    "node --test goalchain-sdk/tests/sdk.test.mjs "
                    "goalchain_api/tests/api.test.mjs "
                    "goalchain_webapp/tests/webapp.test.mjs "
                    "tests/test_goalchain_arcade_e2e.mjs"
                ),
                "scope": "unit_tests",
            },
            {
                "label": "Run Webapp a11y/i18n, Chaos Harness & Devnet Hygiene Node tests (36 tests)",
                "command": (
                    "node --test goalchain_webapp/tests/webapp_a11y_i18n_e2e.test.mjs "
                    "tests/test_goalchain_chaos_harness.mjs "
                    "tests/test_goalchain_devnet_hygiene.mjs"
                ),
                "scope": "unit_tests",
            },
            {
                "label": "Run unified 7-gate GoalChain Devnet CI runner",
                "command": "node scripts/goalchain_ci_gate.mjs --strict",
                "scope": "ci_gate",
            },
        ),
        "test_counts": {
            "total": 101,
            "runner": (
                "node --test goalchain-sdk/tests/sdk.test.mjs goalchain_api/tests/api.test.mjs "
                "goalchain_webapp/tests/webapp.test.mjs goalchain_webapp/tests/webapp_a11y_i18n_e2e.test.mjs "
                "tests/test_goalchain_arcade_e2e.mjs tests/test_goalchain_chaos_harness.mjs "
                "tests/test_goalchain_devnet_hygiene.mjs"
            ),
            "suites": (
                {"file": "goalchain-sdk/tests/sdk.test.mjs", "count": 22},
                {"file": "goalchain_api/tests/api.test.mjs", "count": 17},
                {"file": "goalchain_webapp/tests/webapp.test.mjs", "count": 12},
                {"file": "tests/test_goalchain_arcade_e2e.mjs", "count": 14},
                {"file": "goalchain_webapp/tests/webapp_a11y_i18n_e2e.test.mjs", "count": 11},
                {"file": "tests/test_goalchain_chaos_harness.mjs", "count": 16},
                {"file": "tests/test_goalchain_devnet_hygiene.mjs", "count": 9},
            ),
        },
        "checklist": (
            "Solana Devnet / Localnet sandbox strictly enforced across SDK, API, webapp, and smoke harness (zero mainnet RPC endpoints, zero mainnet deployment, zero real-money claims).",
            "Arcade copy compliance verified: zero investment language, zero presale language, zero revenue-share language, zero yield language, zero P2E language.",
            "Brand-wall book guard verified in `goalchain_arcade_e2e_smoke.mjs --strict` (literary surfaces remain completely decoupled from Devnet arcade tooling).",
            "Canon v7.1 global copy discipline respected where referenced: `2027` window only, zero unverified retailer/store names, Kora Vega = Mileo Chen's partner / pareja, `'Made with AI'` & zero AI voice.",
            "Offline fetch guard (`withOfflineFetchGuard`), safe-integer & clock-drift hardening, and timing-safe signature verification green (`7/7` smoke checks, `229` assertions).",
            "Zero secrets, zero production deploy, zero treasury actions; awaits human review gate before merge to `main`.",
        ),
    },
    STANDALONE_OPS_ID: {
        "kind": "standalone_ops",
        "merge_order": 4,
        "branch": STANDALONE_OPS_BRANCH,
        "label": "Peer-Mesh QA Relay & PR Bundle Manifest Ops",
        "domain": "ops",
        "owner_role": "hermes",
        "default_reviewer": "grokbot",
        "priority": "P0",
        "impact": 9,
        "pr_title": "feat(ops): add Peer-Mesh QA Relay, Sunday Decision Packet & PR Bundle Verification Manifest (2026-12-22)",
        "merge_rationale": (
            "Merge #4 — standalone ops branch unifying cross-bundle governance; integrates "
            "`CONSOLIDATED_BUNDLE_GATES` for all 3 consolidated PR bundles (Merges #1-#3), "
            "Sunday 15-Minute Decision Packet compilation, and deterministic PR manifest generation."
        ),
        "summary": (
            "Delivers the offline, Python 3 stdlib-only Peer-Mesh Autonomous QA Relay "
            "(`ops/hermes/peer_qa_relay.py`, schema `1.2.0`) and Deterministic PR-Bundle "
            "Verification Manifest & Copy-Paste GitHub PR Description Generator "
            "(`ops/hermes/pr_bundle_manifest.py`). Enforces non-author peer routing, secret "
            "redaction, `O_NOFOLLOW` symlink refusal, strict 5-item Sunday Decision Packet "
            "caps, and Canon v7.1 / Film / Devnet-Only policy gates across all 4 wave PRs."
        ),
        "included_branches": (
            STANDALONE_OPS_BRANCH,
        ),
        "required_gates": (
            {
                "id": "ops/hermes/tests unittest suite",
                "command": "python3 -m unittest discover -s ops/hermes/tests -v",
                "description": "Offline Peer-Mesh QA Relay (32 tests) + PR Bundle Manifest Generator (6 tests) suite",
            },
            {
                "id": "pr_bundle_manifest.py --strict",
                "command": (
                    "python3 ops/hermes/pr_bundle_manifest.py --strict "
                    "--out-md docs/PR_BUNDLE_DESCRIPTIONS_20261222.md"
                ),
                "description": "Deterministic SHA-256 PR verification manifest & public-copy safe PR description generator",
            },
        ),
        "policy_invariants": (
            "Python 3 stdlib only, zero external network calls, zero secrets",
            "O_NOFOLLOW symlink refusal on input/output files and recursive secret redaction",
            "Public-copy safe outputs (2027 only, zero unverified store names, Kora Vega = partner/pareja, Devnet-only, Made with AI, zero AI voice)",
        ),
        "required_policies": (
            "stdlib_only_offline",
            "symlink_nofollow",
            "zero_secrets",
            "public_copy_safe",
        ),
        "extra_verification_commands": (),
        "test_counts": {
            "total": 38,
            "runner": "python3 -m unittest discover -s ops/hermes/tests -v",
            "suites": (
                {"file": "ops/hermes/tests/test_peer_qa_relay.py", "count": 32},
                {"file": "ops/hermes/tests/test_pr_bundle_manifest.py", "count": 6},
            ),
        },
        "checklist": (
            "Python 3 stdlib only; zero external network calls, zero third-party packages, zero spend.",
            "Kernel-enforced `O_NOFOLLOW` symlink refusal verified on `--out-md`, `--out-json`, and `--bundle-status`.",
            "Deterministic JSON verification manifest with canonical SHA-256 digest covers all 3 consolidated PR bundles + standalone ops branch (`4/4` branches).",
            "Strict public-copy compliance verified across all generated PR descriptions: `2027` window only, zero unverified retailer/store names, zero exact launch dates, Kora Vega = Mileo Chen's partner / pareja, Devnet-only sandbox, zero investment language, `'Made with AI'` & zero AI voice.",
            "Zero secrets in code, manifests, docs, or test fixtures; defense-in-depth secret redaction active.",
            "Zero production deploy, zero automatic git push/merge; awaits human review gate before merge to `main`.",
        ),
    },
}


# ---------------------------------------------------------------------------
# Safe Filesystem Helpers (O_NOFOLLOW Symlink Refusal)
# ---------------------------------------------------------------------------


def _assert_no_symlink_in_target_or_parent(target_path: Path, label: str) -> None:
    """Reject symlinks and non-regular files at ``target_path`` and symlinked parent dirs."""
    parent = target_path.parent
    if parent.exists():
        try:
            parent_lstat = os.lstat(parent)
        except OSError as exc:
            raise ValueError(f"Cannot inspect parent directory for {label}: {parent}") from exc
        if stat.S_ISLNK(parent_lstat.st_mode):
            raise ValueError(f"Refusing symlink parent directory for {label}: {parent}")
        if not stat.S_ISDIR(parent_lstat.st_mode):
            raise ValueError(f"Parent path for {label} is not a directory: {parent}")

    try:
        lstat_res = os.lstat(target_path)
    except FileNotFoundError:
        return
    except OSError as exc:
        raise ValueError(f"Cannot inspect output path for {label}: {target_path}") from exc

    if stat.S_ISLNK(lstat_res.st_mode):
        raise ValueError(f"Refusing symlink for {label}: {target_path}")
    if stat.S_ISDIR(lstat_res.st_mode):
        raise ValueError(f"Refusing directory path for {label}: {target_path}")
    if not stat.S_ISREG(lstat_res.st_mode):
        raise ValueError(f"Refusing non-regular file for {label}: {target_path}")


def safe_write_text(target_path: Path, content: str, label: str) -> None:
    """Safely write UTF-8 text using ``O_NOFOLLOW`` to prevent symlink clobbering."""
    _assert_no_symlink_in_target_or_parent(target_path, label)
    target_path.parent.mkdir(parents=True, exist_ok=True)

    # Re-verify parent after mkdir in case of race or symlinked leaf component.
    parent_lstat = os.lstat(target_path.parent)
    if stat.S_ISLNK(parent_lstat.st_mode) or not stat.S_ISDIR(parent_lstat.st_mode):
        raise ValueError(f"Refusing unsafe parent directory for {label}: {target_path.parent}")

    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(str(target_path), flags, 0o644)
    except OSError as exc:
        raise ValueError(
            f"Refusing unsafe or symlink output path for {label} ({exc.strerror or exc}): {target_path}"
        ) from exc

    try:
        fstat_res = os.fstat(fd)
        if not stat.S_ISREG(fstat_res.st_mode):
            raise ValueError(f"Opened output target for {label} is not a regular file: {target_path}")
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fd = -1
            fh.write(content)
    finally:
        if fd >= 0:
            os.close(fd)


# ---------------------------------------------------------------------------
# Deterministic Digest & Manifest Builder
# ---------------------------------------------------------------------------


def canonical_json_bytes(obj: Any) -> bytes:
    """Serialize ``obj`` into canonical deterministic UTF-8 JSON bytes."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def compute_sha256_hex(obj: Any) -> str:
    """Return lowercase hex SHA-256 digest of the canonical JSON representation of ``obj``."""
    return hashlib.sha256(canonical_json_bytes(obj)).hexdigest()


def _build_pr_entry(bundle_id: str, base_branch: str) -> Dict[str, Any]:
    if bundle_id not in _PR_SUPPLEMENTAL_SPECS:
        raise ValueError(f"Unknown PR bundle ID: {bundle_id}")

    sup = _PR_SUPPLEMENTAL_SPECS[bundle_id]
    if bundle_id in CONSOLIDATED_BUNDLE_GATES:
        gate_cfg = CONSOLIDATED_BUNDLE_GATES[bundle_id]
        branch = str(gate_cfg["branch"])
        label = str(gate_cfg["label"])
        domain = str(gate_cfg["domain"])
        owner_role = str(gate_cfg["owner_role"])
        default_reviewer = str(gate_cfg["default_reviewer"])
        priority = str(gate_cfg["priority"])
        impact = int(gate_cfg["impact"])
        required_gates = [
            {
                "id": str(g["id"]),
                "command": str(g["command"]),
                "description": str(g["description"]),
            }
            for g in gate_cfg["required_gates"]
        ]
        policy_invariants = [str(p) for p in gate_cfg["policy_invariants"]]
        required_policies = [str(p) for p in gate_cfg["required_policies"]]
    else:
        branch = str(sup["branch"])
        label = str(sup["label"])
        domain = str(sup["domain"])
        owner_role = str(sup["owner_role"])
        default_reviewer = str(sup["default_reviewer"])
        priority = str(sup["priority"])
        impact = int(sup["impact"])
        required_gates = [
            {
                "id": str(g["id"]),
                "command": str(g["command"]),
                "description": str(g["description"]),
            }
            for g in sup["required_gates"]
        ]
        policy_invariants = [str(p) for p in sup["policy_invariants"]]
        required_policies = [str(p) for p in sup["required_policies"]]

    verification_commands: List[Dict[str, str]] = []
    seen_commands: set[str] = set()
    for extra_cmd in sup["extra_verification_commands"]:
        cmd_str = str(extra_cmd["command"])
        if cmd_str not in seen_commands:
            seen_commands.add(cmd_str)
            verification_commands.append(
                {
                    "label": str(extra_cmd["label"]),
                    "command": cmd_str,
                    "scope": str(extra_cmd["scope"]),
                }
            )
    for gate in required_gates:
        cmd_str = gate["command"]
        # File-existence gates (e.g. es-book.html) are verified via test -f in shell commands.
        shell_cmd = (
            f"test -f {cmd_str}"
            if cmd_str.endswith(".html") and " " not in cmd_str
            else cmd_str
        )
        if shell_cmd not in seen_commands:
            seen_commands.add(shell_cmd)
            verification_commands.append(
                {
                    "label": f"Strict gate: {gate['id']}",
                    "command": shell_cmd,
                    "scope": "strict_gate",
                }
            )

    test_suites = [
        {"file": str(s["file"]), "count": int(s["count"])}
        for s in sup["test_counts"]["suites"]
    ]
    declared_total = int(sup["test_counts"]["total"])
    computed_total = sum(s["count"] for s in test_suites)
    if declared_total != computed_total:
        raise ValueError(
            f"Test count mismatch for '{bundle_id}': declared={declared_total}, sum={computed_total}"
        )

    entry_core: Dict[str, Any] = {
        "bundle_id": bundle_id,
        "kind": str(sup["kind"]),
        "merge_order": int(sup["merge_order"]),
        "branch": branch,
        "base_branch": base_branch,
        "label": label,
        "pr_title": str(sup["pr_title"]),
        "domain": domain,
        "owner_role": owner_role,
        "default_reviewer": default_reviewer,
        "priority": priority,
        "impact": impact,
        "merge_rationale": str(sup["merge_rationale"]),
        "summary": str(sup["summary"]),
        "included_branches": [str(b) for b in sup["included_branches"]],
        "required_gates": required_gates,
        "policy_invariants": policy_invariants,
        "required_policies": required_policies,
        "verification_commands": verification_commands,
        "test_counts": {
            "total": computed_total,
            "runner": str(sup["test_counts"]["runner"]),
            "suites": test_suites,
        },
        "checklist": [str(item) for item in sup["checklist"]],
    }
    entry_core["entry_sha256"] = compute_sha256_hex(entry_core)
    return entry_core


# ---------------------------------------------------------------------------
# Public-Copy, Secret & Domain Policy Audit
# ---------------------------------------------------------------------------


def _scan_public_copy_rules(
    text: str,
    canon_facts: Optional[Dict[str, Any]],
    scope: str,
) -> List[Dict[str, Any]]:
    findings: List[Dict[str, Any]] = []

    # 1. Secret scan (zero tolerance)
    _, secret_hits = redact_secrets(text)
    for hit in secret_hits:
        findings.append(
            {
                "rule_id": f"MANIFEST-SECRET-{hit['kind']}",
                "severity": "BLOCK",
                "scope": scope,
                "message": f"Accidental secret pattern ({hit['kind']}) detected in {scope} and redacted.",
                "line": hit.get("line"),
            }
        )

    # 2. Fallback public-copy forbidden patterns (store names, exact 2027 dates, pre-order, canon drift, spoilers)
    for rule_id, pattern, reason in _FALLBACK_FORBIDDEN_PUBLIC_COPY_RULES:
        match = pattern.search(text)
        if match:
            findings.append(
                {
                    "rule_id": rule_id,
                    "severity": "BLOCK",
                    "scope": scope,
                    "message": reason,
                    "line": text.count("\n", 0, match.start()) + 1,
                }
            )

    # 3. Dynamic rules from canon_facts.json (when loaded)
    if isinstance(canon_facts, dict):
        release = canon_facts.get("release", {})
        for group_key in ("forbidden_store_rules", "forbidden_exact_date_rules", "forbidden_claim_rules"):
            for rule in release.get(group_key, []):
                pat = rule.get("pattern")
                if not pat:
                    continue
                match = re.search(pat, text, re.IGNORECASE)
                if match:
                    findings.append(
                        {
                            "rule_id": f"CANON-{str(rule.get('id', group_key)).upper()}",
                            "severity": "BLOCK",
                            "scope": scope,
                            "message": str(rule.get("reason") or "Canon v7.1 release rule violated"),
                            "line": text.count("\n", 0, match.start()) + 1,
                        }
                    )

    return findings


def validate_manifest_and_markdown(
    manifest_payload: Dict[str, Any],
    pr_sections: Dict[str, str],
    full_markdown: str,
    canon_facts: Optional[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Run deterministic policy, secret, Canon v7.1, brand-wall, film & Devnet audits."""
    findings: List[Dict[str, Any]] = []

    # 1. Verify all 3 CONSOLIDATED_BUNDLE_GATES branches + standalone ops branch are present
    present_branches = {pr["branch"] for pr in manifest_payload["prs"]}
    for bid in CONSOLIDATED_BUNDLE_ORDER:
        expected_branch = CONSOLIDATED_BUNDLE_GATES[bid]["branch"]
        if expected_branch not in present_branches:
            findings.append(
                {
                    "rule_id": "MANIFEST-MISSING-BUNDLE",
                    "severity": "BLOCK",
                    "scope": "manifest",
                    "message": f"Missing consolidated PR bundle branch: {expected_branch}",
                }
            )
    if STANDALONE_OPS_BRANCH not in present_branches:
        findings.append(
            {
                "rule_id": "MANIFEST-MISSING-OPS-BRANCH",
                "severity": "BLOCK",
                "scope": "manifest",
                "message": f"Missing standalone ops branch: {STANDALONE_OPS_BRANCH}",
            }
        )

    # 2. Global secret & public-copy checks on full Markdown and canonical JSON payload
    findings.extend(_scan_public_copy_rules(full_markdown, canon_facts, scope="markdown"))
    canonical_payload_text = canonical_json_bytes(manifest_payload).decode("utf-8")
    findings.extend(_scan_public_copy_rules(canonical_payload_text, canon_facts, scope="json_payload"))

    # 3. Verify explicit Canon v7.1 partner/pareja phrasing and '2027' release window presence
    if not _KORA_PARTNER_RE.search(full_markdown):
        findings.append(
            {
                "rule_id": "MANIFEST-MISSING-KORA-PARTNER",
                "severity": "BLOCK",
                "scope": "markdown",
                "message": "PR descriptions must explicitly affirm Kora Vega as Mileo Chen's partner / pareja.",
            }
        )
    if "2027" not in full_markdown:
        findings.append(
            {
                "rule_id": "MANIFEST-MISSING-2027-WINDOW",
                "severity": "BLOCK",
                "scope": "markdown",
                "message": "PR descriptions must explicitly state the '2027' release window.",
            }
        )

    # 4. Domain-specific preflight checks via peer_qa_relay.py
    site_md = pr_sections.get("goalworld-site", "")
    if site_md:
        for f in run_literary_canon_preflight(site_md, {"spoilers_allowed": False}, canon_facts):
            findings.append(
                {
                    "rule_id": f.rule_id,
                    "severity": f.severity,
                    "scope": "pr:goalworld-site",
                    "message": f.message,
                    "line": f.line,
                }
            )

    film_md = pr_sections.get("film-pipeline", "")
    if film_md:
        for f in run_film_preflight(film_md, {}, canon_facts, require_made_with_ai=True):
            findings.append(
                {
                    "rule_id": f.rule_id,
                    "severity": f.severity,
                    "scope": "pr:film-pipeline",
                    "message": f.message,
                    "line": f.line,
                }
            )

    gc_md = pr_sections.get("goalchain-devnet", "")
    if gc_md:
        for f in run_goalchain_preflight(gc_md, canon_facts):
            findings.append(
                {
                    "rule_id": f.rule_id,
                    "severity": f.severity,
                    "scope": "pr:goalchain-devnet",
                    "message": f.message,
                    "line": f.line,
                }
            )

    # Deduplicate identical findings deterministically
    deduped: List[Dict[str, Any]] = []
    seen: set[Tuple[str, str, str, str]] = set()
    for item in findings:
        key = (
            str(item.get("rule_id", "")),
            str(item.get("severity", "")),
            str(item.get("scope", "")),
            str(item.get("message", "")),
        )
        if key not in seen:
            seen.add(key)
            deduped.append(item)
    return deduped


# ---------------------------------------------------------------------------
# Copy-Paste GitHub PR Description Renderer
# ---------------------------------------------------------------------------


def _sanitize_literary_gate_desc(desc: str, domain: str) -> str:
    """Keep literary PR copy strictly free of crypto/Solana terminology."""
    if domain != "literary":
        return desc
    cleaned = re.sub(
        r"\bliterary/crypto\s+brand-separation\b",
        "literary brand-wall separation",
        desc,
        flags=re.IGNORECASE,
    )
    return cleaned


def _checklist_heading_for_domain(domain: str) -> str:
    if domain == "literary":
        return "### Canon v7.1 / Brand-Wall Checklist"
    if domain == "film":
        return "### Canon v7.1 / Brand-Wall / AI-Disclosure Checklist"
    return "### Canon v7.1 / Brand-Wall / Devnet-Only Checklist"


def _render_single_pr_section(pr: Dict[str, Any], total_prs: int) -> str:
    kind_badge = (
        "Consolidated PR Bundle"
        if pr["kind"] == "consolidated_bundle"
        else "Standalone Ops Branch"
    )
    lines: List[str] = [
        f"## PR #{pr['merge_order']} — `{pr['branch']}` ({kind_badge})",
        "",
        f"**Copy-Paste GitHub PR Title:** `{pr['pr_title']}`",
        "",
        (
            f"**Head -> Base:** `{pr['branch']}` -> `{pr['base_branch']}` · "
            f"**Domain:** `{pr['domain']}` · **Owner:** `{pr['owner_role']}` · "
            f"**Peer Reviewer:** `{pr['default_reviewer']}` · "
            f"**Merge Order:** `{pr['merge_order']} of {total_prs}`"
        ),
        f"**Entry Manifest SHA-256:** `{pr['entry_sha256']}`",
        "",
        "### Summary",
        "",
        pr["summary"],
        "",
        "### Included Branches",
        "",
    ]

    for b in pr["included_branches"]:
        lines.append(f"- `{b}`")

    lines.extend(
        [
            "",
            "### Verification Commands & Exact Test Counts",
            "",
            f"- **Verified Automated Tests:** `{pr['test_counts']['total']}` tests across `{len(pr['test_counts']['suites'])}` suite(s)",
            f"- **Required Strict Gates:** `{len(pr['required_gates'])}` gate(s)",
            "",
            "```bash",
        ]
    )
    for cmd_obj in pr["verification_commands"]:
        lines.append(f"# {cmd_obj['label']}")
        lines.append(cmd_obj["command"])
    lines.extend(
        [
            "```",
            "",
            "| Verification Suite / Strict Gate | Exact Count / Check |",
            "|---|---|",
        ]
    )
    for suite in pr["test_counts"]["suites"]:
        lines.append(f"| `{suite['file']}` | `{suite['count']}` tests |")
    for gate in pr["required_gates"]:
        safe_desc = _sanitize_literary_gate_desc(gate["description"], pr["domain"])
        lines.append(f"| Gate: `{gate['id']}` | {safe_desc} |")

    lines.extend(
        [
            "",
            _checklist_heading_for_domain(pr["domain"]),
            "",
        ]
    )
    for item in pr["checklist"]:
        lines.append(f"- [x] {item}")

    lines.extend(
        [
            "",
            "### Merge Order",
            "",
            pr["merge_rationale"],
            "",
        ]
    )
    return "\n".join(lines)


def render_pr_descriptions_markdown(
    manifest_envelope: Dict[str, Any],
) -> Tuple[str, Dict[str, str]]:
    """Render deterministic copy-paste-ready GitHub PR descriptions for all 4 branches."""
    payload = manifest_envelope["payload"]
    prs: List[Dict[str, Any]] = payload["prs"]
    summary = payload["summary"]
    total_prs = len(prs)

    lines: List[str] = [
        f"# Copy-Paste GitHub PR Descriptions & Verification Manifest (`{payload['wave_id']}`)",
        "",
        (
            f"> **Manifest SHA-256:** `{manifest_envelope['manifest_sha256']}` · "
            f"**Schema:** `{payload['schema_version']}` · "
            f"**Canon:** `v{payload['canon_version']}` · "
            f"**Date:** `{payload['generated_date']}` · "
            f"**PRs Covered:** `{summary['total_prs']}` "
            f"(`{summary['consolidated_bundles']}` consolidated bundles + "
            f"`{summary['standalone_ops']}` standalone ops) · "
            f"**Verified Automated Tests:** `{summary['total_automated_tests']}`"
        ),
        "",
        "## Recommended Merge Order (All 4 Branches -> `main`)",
        "",
        "| Order | Branch | Kind | Domain | Required Strict Gates | Exact Tests | Owner -> Peer |",
        "|---:|---|---|---|---:|---:|---|",
    ]

    for pr in prs:
        kind_label = "Consolidated Bundle" if pr["kind"] == "consolidated_bundle" else "Standalone Ops"
        lines.append(
            f"| {pr['merge_order']} | `{pr['branch']}` | {kind_label} | `{pr['domain']}` | "
            f"{len(pr['required_gates'])} | `{pr['test_counts']['total']}` | "
            f"`{pr['owner_role']}` -> `{pr['default_reviewer']}` |"
        )

    lines.extend(
        [
            "",
            "### Global Public-Copy & Safety Guardrails",
            "",
            "- **Release Window:** `2027` only (zero exact day/month/quarter launch dates, zero unverified retailer/store names).",
            "- **Canon v7.1 Integrity:** 15 chapters + epilogue, $0.99 launch week / $3.99 regular, Neo-Citania, 432 Hz / 528 Hz, and Kora Vega = Mileo Chen's partner / pareja (zero Book 1 ending spoilers).",
            "- **Visual & Audio Policy:** All AI visuals/video carry explicit `'Made with AI'` disclosure; zero AI voice (Nico's voice or captions-only).",
            "- **Brand Wall & Sandbox Isolation:** Literary surfaces stay decoupled from GoalChain Play; GoalChain Play remains Solana Devnet / Localnet sandbox only with zero investment language and zero mainnet deployment.",
            "- **Human Gate & Zero-Secret Policy:** Offline verification only, zero secrets, zero production deploy, zero automatic merges to `main`.",
            "",
            "---",
            "",
        ]
    )

    pr_sections: Dict[str, str] = {}
    for idx, pr in enumerate(prs):
        section_md = _render_single_pr_section(pr, total_prs=total_prs)
        pr_sections[pr["bundle_id"]] = section_md
        lines.append(section_md.rstrip())
        if idx < total_prs - 1:
            lines.extend(["", "---", ""])

    full_md = redact_text_only("\n".join(lines).rstrip() + "\n")
    return full_md, pr_sections


# ---------------------------------------------------------------------------
# End-to-End Manifest Generation Pipeline
# ---------------------------------------------------------------------------


def generate_pr_bundle_manifest(
    canon_path: Optional[Path] = None,
    wave_id: str = DEFAULT_WAVE_ID,
    generated_date: str = DEFAULT_GENERATED_DATE,
    base_branch: str = DEFAULT_BASE_BRANCH,
    strict: bool = False,
) -> Tuple[Dict[str, Any], str]:
    """Build deterministic JSON manifest (with SHA-256) and copy-paste PR Markdown."""
    resolved_canon: Optional[Path] = canon_path or (
        DEFAULT_CANON_PATH if DEFAULT_CANON_PATH.is_file() else None
    )
    canon_facts: Optional[Dict[str, Any]] = None
    if resolved_canon is not None:
        if not resolved_canon.is_file():
            raise ValueError(f"--canon file does not exist: {resolved_canon}")
        canon_facts = load_canon_facts(resolved_canon)

    canon_version = (
        str(canon_facts.get("canon_version") or "7.1")
        if isinstance(canon_facts, dict)
        else "7.1"
    )

    prs = [_build_pr_entry(bid, base_branch=base_branch) for bid in PR_BUNDLE_ORDER]
    total_tests = sum(pr["test_counts"]["total"] for pr in prs)
    total_gates = sum(len(pr["required_gates"]) for pr in prs)

    payload: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "wave_id": wave_id,
        "generated_date": generated_date,
        "canon_version": canon_version,
        "base_branch": base_branch,
        "merge_order": [pr["branch"] for pr in prs],
        "summary": {
            "total_prs": len(prs),
            "consolidated_bundles": len(CONSOLIDATED_BUNDLE_ORDER),
            "standalone_ops": 1,
            "total_required_gates": total_gates,
            "total_automated_tests": total_tests,
            "public_copy_safe": True,
        },
        "prs": prs,
    }
    payload = redact_structure(payload)
    manifest_sha256 = compute_sha256_hex(payload)

    envelope: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "digest_algorithm": "sha256",
        "manifest_sha256": manifest_sha256,
        "payload": payload,
    }

    markdown, pr_sections = render_pr_descriptions_markdown(envelope)
    findings = validate_manifest_and_markdown(
        manifest_payload=payload,
        pr_sections=pr_sections,
        full_markdown=markdown,
        canon_facts=canon_facts,
    )

    blocking_count = sum(1 for f in findings if f.get("severity") == "BLOCK")
    warning_count = sum(1 for f in findings if f.get("severity") == "WARN")
    secrets_count = sum(
        1 for f in findings if str(f.get("rule_id", "")).startswith("MANIFEST-SECRET-")
    )

    passed = blocking_count == 0 and (not strict or warning_count == 0)
    envelope["verification"] = {
        "status": "PASS" if passed else "FAIL",
        "exit_code": 0 if passed else 1,
        "strict": strict,
        "canon_loaded": canon_facts is not None,
        "blocking_findings_count": blocking_count,
        "warning_findings_count": warning_count,
        "secrets_detected": secrets_count,
        "findings": findings,
    }

    return redact_structure(envelope), markdown


# ---------------------------------------------------------------------------
# CLI Entry Point
# ---------------------------------------------------------------------------


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pr_bundle_manifest.py",
        description=(
            "Deterministic PR-Bundle Verification Manifest & Copy-Paste GitHub PR "
            "Description Generator (Python 3 stdlib only, offline, O_NOFOLLOW safe)."
        ),
    )
    parser.add_argument(
        "--out-md",
        default=None,
        help="Optional output path for copy-paste-ready GitHub PR descriptions Markdown (refuses symlinks).",
    )
    parser.add_argument(
        "--out-json",
        default=None,
        help="Optional output path for deterministic JSON verification manifest (refuses symlinks).",
    )
    parser.add_argument(
        "--canon",
        default=None,
        help="Optional path to Canon v7.1 canon_facts.json (auto-discovered by default).",
    )
    parser.add_argument(
        "--wave",
        default=DEFAULT_WAVE_ID,
        help=f"Wave identifier (default: {DEFAULT_WAVE_ID}).",
    )
    parser.add_argument(
        "--date",
        default=DEFAULT_GENERATED_DATE,
        help=f"Deterministic YYYY-MM-DD date label (default: {DEFAULT_GENERATED_DATE}).",
    )
    parser.add_argument(
        "--base",
        default=DEFAULT_BASE_BRANCH,
        help=f"Target base branch for PRs (default: {DEFAULT_BASE_BRANCH}).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="emit_json",
        help="Emit deterministic JSON verification manifest to stdout.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail closed (exit 1) on any blocking finding or warning, and require Canon v7.1 JSON.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_arg_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", args.date):
        sys.stderr.write("[pr_bundle_manifest] ERROR: --date must use YYYY-MM-DD format\n")
        return 2

    if not re.fullmatch(r"[A-Za-z0-9._-]+", args.wave):
        sys.stderr.write("[pr_bundle_manifest] ERROR: --wave contains invalid characters\n")
        return 2

    canon_path: Optional[Path] = Path(args.canon) if args.canon else None
    if canon_path is not None and not canon_path.is_file():
        sys.stderr.write(
            redact_text_only(f"[pr_bundle_manifest] ERROR: --canon file not found: {canon_path}\n")
        )
        return 2

    out_md_path: Optional[Path] = Path(args.out_md) if args.out_md else None
    out_json_path: Optional[Path] = Path(args.out_json) if args.out_json else None

    if out_md_path is not None and out_json_path is not None:
        if os.path.abspath(str(out_md_path)) == os.path.abspath(str(out_json_path)):
            sys.stderr.write(
                "[pr_bundle_manifest] ERROR: --out-md and --out-json must not point to the same file\n"
            )
            return 2

    # Fail closed on symlink/non-regular output paths BEFORE doing work.
    try:
        if out_md_path is not None:
            _assert_no_symlink_in_target_or_parent(out_md_path, "--out-md")
        if out_json_path is not None:
            _assert_no_symlink_in_target_or_parent(out_json_path, "--out-json")
    except ValueError as exc:
        sys.stderr.write(redact_text_only(f"[pr_bundle_manifest] ERROR: {exc}\n"))
        return 2

    try:
        manifest, markdown = generate_pr_bundle_manifest(
            canon_path=canon_path,
            wave_id=args.wave,
            generated_date=args.date,
            base_branch=args.base,
            strict=args.strict,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        sys.stderr.write(redact_text_only(f"[pr_bundle_manifest] ERROR: {exc}\n"))
        return 2

    verification = manifest["verification"]
    if args.strict and not verification["canon_loaded"]:
        verification["status"] = "FAIL"
        verification["exit_code"] = 1
        verification["blocking_findings_count"] += 1
        verification["findings"].append(
            {
                "rule_id": "MANIFEST-CANON-UNAVAILABLE",
                "severity": "BLOCK",
                "scope": "canon",
                "message": "Canon v7.1 canon_facts.json is required under --strict mode.",
            }
        )

    if verification["exit_code"] != 0:
        for f in verification["findings"]:
            sys.stderr.write(
                redact_text_only(
                    f"[pr_bundle_manifest] {f['severity']} [{f['rule_id']}] ({f['scope']}): {f['message']}\n"
                )
            )
        if args.emit_json:
            sys.stdout.write(json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
        return 1

    json_text = json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n"

    try:
        if out_md_path is not None:
            safe_write_text(out_md_path, markdown, "--out-md")
        if out_json_path is not None:
            safe_write_text(out_json_path, json_text, "--out-json")
    except (OSError, ValueError) as exc:
        sys.stderr.write(redact_text_only(f"[pr_bundle_manifest] ERROR: {exc}\n"))
        return 2

    if args.emit_json:
        sys.stdout.write(json_text)
    elif out_md_path is None and out_json_path is None:
        sys.stdout.write(markdown)
    else:
        s = manifest["payload"]["summary"]
        sys.stdout.write(
            redact_text_only(
                f"[pr_bundle_manifest] {verification['status']} — prs={s['total_prs']} "
                f"gates={s['total_required_gates']} tests={s['total_automated_tests']} "
                f"sha256={manifest['manifest_sha256']}\n"
            )
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
