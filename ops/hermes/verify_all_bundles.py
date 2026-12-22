#!/usr/bin/env python3
"""Offline End-to-End PR-Bundle Verification Runner (2026-12-22 Wave).

Python 3 standard-library-only CLI that defines and validates the canonical
offline verification matrix for all 4 consolidated PR bundles:
  1. ``feat/agy-bundle-goalworld-site-20261222``
  2. ``feat/agy-bundle-film-pipeline-20261222``
  3. ``feat/agy-bundle-goalchain-devnet-20261222``
  4. ``feat/agy-peer-qa-relay-20261222``

Security, Determinism & Safety Guarantees:
  - Python 3 stdlib only; zero external network calls; zero paid APIs.
  - Zero destructive git operations (read-only ``git rev-parse`` only; never
    mutates worktree, index, branches, or commits).
  - Never uses ``shell=True``; executes only allowlisted offline executables
    with validated argument vectors guarded by ``validate_command_spec(argv)``
    (fails closed on network tools, package installs, external URLs, and
    mutating git subcommands).
  - Fail-closed path hygiene on ``--out-json`` and ``--verify-json``: refuses
    symlink targets (including dangling symlinks), ancestor/parent-dir symlink
    escapes via component-by-component ``O_DIRECTORY | O_NOFOLLOW`` traversal,
    and non-regular files; writes atomically via ``O_CREAT | O_EXCL | O_NOFOLLOW``
    temp file + ``os.replace(..., src_dir_fd=..., dst_dir_fd=...)``.
  - Deterministic JSON summary containing ``schema_version``, ``bundles``,
    ``overall_status``, and canonical SHA-256 ``integrity_sha256`` computed
    over the normalized payload (zero volatile timestamps or timing jitter).
  - ``--verify-json <path>`` mode validates required fields and verifies
    ``integrity_sha256`` in constant time via ``hmac.compare_digest``.

Exit codes:
  0 — Clean run (``overall_status == "PASS"``, or ``"WARN"`` without ``--strict``),
      or valid summary in ``--verify-json`` mode.
  1 — Verification failure (any failed check, any warning under ``--strict``,
      or tampered/corrupt/invalid summary in ``--verify-json`` mode).
  2 — CLI usage error, unknown branch, invalid matrix schema, symlink refusal,
      or filesystem error.
"""

from __future__ import annotations

import argparse
import errno
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple, Union, overload
import unicodedata


# ---------------------------------------------------------------------------
# Constants & Canonical Verification Matrix (2026-12-22 Wave)
# ---------------------------------------------------------------------------

SCHEMA_VERSION = "1.0.0"
DEFAULT_CHECK_TIMEOUT_SECONDS = 180
GIT_TIMEOUT_SECONDS = 5
MAX_RECURSION_DEPTH = 2
_RECURSION_ENV_VAR = "VERIFY_ALL_BUNDLES_DEPTH"

REPO_ROOT = Path(__file__).resolve().parents[2]

CANONICAL_BRANCH_ORDER: Tuple[str, ...] = (
    "feat/agy-bundle-goalworld-site-20261222",
    "feat/agy-bundle-film-pipeline-20261222",
    "feat/agy-bundle-goalchain-devnet-20261222",
    "feat/agy-peer-qa-relay-20261222",
)

ALLOWED_EXECUTABLES = frozenset({"python3", "node", "test"})
ALLOWED_SCOPES = frozenset({"build", "unit_tests", "strict_gate", "ci_gate", "dry_run_gate"})

_VALID_BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,254}$")
_VALID_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,80}$")
_VALID_SHA_RE = re.compile(r"^[0-9a-f]{7,40}$")
_VALID_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_INVISIBLE_FILLER_CHARS = frozenset({"\u115f", "\u1160", "\u3164", "\uffa0"})
_CONFUSABLE_CHAR_MAP = str.maketrans(
    {
        # Cyrillic lookalikes
        "\u0430": "a", "\u0410": "A",
        "\u0435": "e", "\u0415": "E",
        "\u043e": "o", "\u041e": "O",
        "\u0440": "p", "\u0420": "P",
        "\u0441": "c", "\u0421": "C",
        "\u0443": "y", "\u0423": "Y",
        "\u0445": "x", "\u0425": "X",
        "\u0456": "i", "\u0406": "I",
        "\u0455": "s", "\u0405": "S",
        "\u04bb": "h", "\u04ba": "H",
        "\u0442": "t", "\u0422": "T",
        "\u043c": "m", "\u041c": "M",
        "\u043d": "h", "\u041d": "H",
        "\u043a": "k", "\u041a": "K",
        # Greek lookalikes
        "\u03b1": "a", "\u0391": "A",
        "\u03bf": "o", "\u039f": "O",
        "\u03c1": "p", "\u03a1": "P",
        "\u03b5": "e", "\u0395": "E",
        "\u03b9": "i", "\u0399": "I",
        "\u03ba": "k", "\u039a": "K",
        "\u03bd": "v", "\u03c4": "t",
        "\u03c7": "x", "\u03a7": "X",
    }
)

MAX_VERIFY_JSON_BYTES = 10 * 1024 * 1024  # 10 MiB hard ceiling

FORBIDDEN_NETWORK_TOOLS = frozenset(
    {
        "curl",
        "wget",
        "ssh",
        "scp",
        "rsync",
        "sftp",
        "ftp",
        "telnet",
        "nc",
        "ncat",
        "netcat",
        "socat",
        "dig",
        "nslookup",
        "ping",
        "whois",
        "gh",
        "aws",
        "gcloud",
        "kubectl",
        "docker",
    }
)
FORBIDDEN_PYTHON_MODULES = frozenset(
    {
        "pip",
        "ensurepip",
        "http",
        "urllib",
        "ftplib",
        "smtplib",
        "telnetlib",
        "poplib",
        "imaplib",
        "xmlrpc",
        "webbrowser",
        "venv",
        "socketserver",
        "pipenv",
        "setuptools",
        "easy_install",
    }
)
FORBIDDEN_NODE_FLAGS = frozenset(
    {
        "-e",
        "--eval",
        "-p",
        "--print",
        "-r",
        "--require",
        "--import",
        "--loader",
        "--experimental-loader",
        "--inspect",
        "--inspect-brk",
        "--inspect-wait",
        "--env-file",
        "--env-file-if-exists",
    }
)
_FORBIDDEN_URL_RE = re.compile(
    r"(?:https?://|wss?://|ssh://|git@|git://|ftps?://|sftp://|scp://|file://|"
    r"gopher://|ldaps?://|telnet://|https?%3a%2f%2f|wss?%3a%2f%2f|ssh%3a%2f%2f|"
    r"ftps?%3a%2f%2f|git%3a%2f%2f|(?:^|[\s'\"(=])//[A-Za-z0-9][A-Za-z0-9.-]+\.[A-Za-z]{2,})",
    re.IGNORECASE,
)
_FORBIDDEN_NETWORK_TOOL_RE = re.compile(
    r"(?:^|[\s'\"`(\[;,|&=/}$])(?:"
    + "|".join(sorted(FORBIDDEN_NETWORK_TOOLS))
    + r")(?:\.exe)?(?=$|[\s'\"`)\];,|&=$])",
    re.IGNORECASE,
)
_FORBIDDEN_SUBSHELL_RE = re.compile(r"(?:\$\(|\$\{|`|;|&&|\|\||\|[ \t\S]|<\(|>\(|[<>\\])")
_FORBIDDEN_ENV_ASSIGN_RE = re.compile(
    r"(?:^|[\s'\"])(?:https?_proxy|all_proxy|ftp_proxy|no_proxy|node_options|"
    r"pythonstartup|ld_preload|ld_library_path|dyld_insert_libraries|bash_env|"
    r"git_ssh(?:_command)?|pip_(?:extra_)?index_url|npm_config_registry)=",
    re.IGNORECASE,
)
_FORBIDDEN_PACKAGE_INSTALL_RE = re.compile(
    r"(?:\bpip3?\b(?:\.[A-Za-z0-9_]+)?(?:[\s'\",\[\]]+--?[A-Za-z0-9._=-]+)*[\s'\",\[\]]+\b(?:install|download|wheel)\b"
    r"|\b(?:pipx|uv)\b(?:[\s'\",\[\]]+--?[A-Za-z0-9._=-]+)*[\s'\",\[\]]+\b(?:install|pip|run|add|sync|upgrade)\b"
    r"|\b(?:npm|pnpm|yarn|bun)\b(?:[\s'\",\[\]]+--?[A-Za-z0-9._=-]+)*[\s'\",\[\]]+\b(?:install|i|ci|add|publish|update|upgrade)\b"
    r"|\b(?:npx|bunx|ensurepip|easy_install)\b)",
    re.IGNORECASE,
)
_DESTRUCTIVE_GIT_SUBCOMMANDS = frozenset(
    {
        "checkout",
        "switch",
        "reset",
        "clean",
        "commit",
        "push",
        "pull",
        "fetch",
        "clone",
        "init",
        "merge",
        "rebase",
        "cherry-pick",
        "stash",
        "apply",
        "am",
        "rm",
        "mv",
        "restore",
        "branch",
        "tag",
        "remote",
        "submodule",
        "config",
        "worktree",
        "update-ref",
        "filter-branch",
        "notes",
        "replace",
    }
)
_FORBIDDEN_GIT_PLUMBING_RE = re.compile(
    r"\bgit[-_](?:push|pull|fetch|clone|reset|clean|checkout|commit|merge|rebase|receive-pack|upload-pack)\b",
    re.IGNORECASE,
)

REQUIRED_SUMMARY_TOP_FIELDS = frozenset(
    {
        "schema_version",
        "digest_algorithm",
        "mode",
        "strict",
        "target_branch",
        "checked_out_branch",
        "overall_status",
        "summary",
        "warnings",
        "bundles",
        "integrity_sha256",
    }
)
REQUIRED_SUMMARY_COUNT_FIELDS = frozenset(
    {
        "total_matrix_bundles",
        "selected_bundles",
        "checks_total",
        "checks_passed",
        "checks_failed",
        "checks_skipped",
        "checks_dry_run",
        "warnings_count",
        "exit_code",
    }
)
REQUIRED_BUNDLE_FIELDS = frozenset(
    {
        "bundle_id",
        "branch",
        "merge_order",
        "domain",
        "verified_head_sha",
        "label",
        "checked_out",
        "status",
        "counts",
        "checks",
    }
)
REQUIRED_BUNDLE_COUNT_FIELDS = frozenset({"total", "passed", "failed", "skipped", "dry_run"})
REQUIRED_CHECK_FIELDS = frozenset(
    {
        "id",
        "label",
        "scope",
        "argv",
        "command",
        "required",
        "status",
        "returncode",
        "reason",
    }
)
REQUIRED_WARNING_FIELDS = frozenset({"code", "branch", "message"})
ALLOWED_OVERALL_STATUSES = frozenset({"PASS", "WARN", "FAIL"})
ALLOWED_BUNDLE_STATUSES = frozenset({"DRY_RUN_VALID", "PASS", "FAIL", "SKIPPED"})
ALLOWED_CHECK_STATUSES = frozenset({"dry_run", "pass", "fail", "skipped"})
ALLOWED_RUN_MODES = frozenset({"dry-run", "execute"})


def _check_spec(
    check_id: str,
    label: str,
    scope: str,
    argv: Sequence[str],
    required: bool = True,
) -> Dict[str, Any]:
    if isinstance(argv, (str, bytes)) or not isinstance(argv, (list, tuple)) or len(argv) == 0:
        raise ValueError(f"{check_id}: 'argv' must be a non-empty sequence of strings")
    argv_list: List[str] = []
    for idx, part in enumerate(argv):
        if not isinstance(part, str):
            raise ValueError(f"{check_id}: argv[{idx}] must be a string (got {type(part).__name__})")
        argv_list.append(part)
    return {
        "id": check_id,
        "label": label,
        "scope": scope,
        "argv": argv_list,
        "command": " ".join(argv_list),
        "required": bool(required),
    }


CANONICAL_VERIFICATION_MATRIX: Tuple[Dict[str, Any], ...] = (
    {
        "bundle_id": "goalworld-site",
        "branch": "feat/agy-bundle-goalworld-site-20261222",
        "merge_order": 1,
        "domain": "literary",
        "verified_head_sha": "3e71bc09",
        "label": "GoalWorld Site, Living Canon v7.1, Hardened Bilingual EN/ES 15-Chapter + Epilogue Companion Index, Hardened Bilingual EN/ES Canon Glossary & Universe Timeline, Hardened Reader & Press FAQ + FAQPage JSON-LD, Hardened Press-Pack EN/ES JSON Exports & Print-Ready Dossier CSS, Hardened 2027 Launch Roadmap & book-quotes.js XSS/Proto-Pollution Guards, Hardened Interactive EN/ES Canon Explorer, Bilingual SEO & Press-Kit/Kit 10366763 Parity",
        "checks": (
            _check_spec(
                "site-build",
                "Build GoalWorld static site (18 pages, 12 literary surfaces)",
                "build",
                ("node", "goalworld_site/build.mjs"),
            ),
            _check_spec(
                "gate-es-book",
                "Verify Spanish /es/book surface source exists",
                "strict_gate",
                ("test", "-f", "goalworld_site/src/pages/es-book.html"),
            ),
            _check_spec(
                "gate-es-universe",
                "Verify Spanish /es/universe surface source exists",
                "strict_gate",
                ("test", "-f", "goalworld_site/src/pages/es-universe.html"),
            ),
            _check_spec(
                "gate-living-canon",
                "Run Living Canon v7.1 strict compiler & literary brand-wall gate",
                "strict_gate",
                ("python3", "goalworld_site/tools/living_canon_compiler.py", "--strict"),
            ),
            _check_spec(
                "gate-studio-pulse",
                "Run Studio Pulse strict readiness gate",
                "strict_gate",
                ("python3", "goalworld_site/tools/studio_pulse_gate.py", "--strict"),
            ),
            _check_spec(
                "gate-site-ci",
                "Run unified GoalWorld site CI gate (4/4 strict CI gates PASS)",
                "ci_gate",
                ("python3", "goalworld_site/tools/site_ci_runner.py", "--strict"),
            ),
            _check_spec(
                "tests-site-unit",
                "Run GoalWorld Site, Hardened Bilingual EN/ES 15-Chapter + Epilogue Companion Index, Hardened Bilingual EN/ES Canon Glossary & Universe Timeline, Hardened Reader & Press FAQ + FAQPage JSON-LD, Hardened Press-Pack JSON & Print-Dossier CSS, Hardened 2027 Roadmap & Quote Deep-Links, Hardened Interactive Canon Explorer, Bilingual SEO/hreflang/JSON-LD & Press-Kit/Kit 10366763 unit tests (272 tests)",
                "unit_tests",
                (
                    "python3",
                    "-m",
                    "unittest",
                    "discover",
                    "-s",
                    "goalworld_site/tools/tests",
                    "-p",
                    "test_*.py",
                    "-v",
                ),
            ),
            _check_spec(
                "tests-editorial-parity",
                "Run Bilingual Editorial Parity unit tests (14 tests)",
                "unit_tests",
                (
                    "python3",
                    "-m",
                    "unittest",
                    "discover",
                    "-s",
                    "scripts/editorial_suite/tests",
                    "-p",
                    "test_*.py",
                    "-v",
                ),
            ),
        ),
    },
    {
        "bundle_id": "film-pipeline",
        "branch": "feat/agy-bundle-film-pipeline-20261222",
        "merge_order": 2,
        "domain": "film",
        "verified_head_sha": "1ee5f7bb",
        "label": "The Neural Wars Film Pipeline, Continuity QC, Hardened Pre-QC Director-Pack, Festival-Bundle (8 Gates), Hardened Trailer-Pack Cut Readiness Matrix (7 Gates), Hardened Caption-Sync Bilingual EN/ES SRT/VTT CLI, Hardened Audio-Spec Loudness/Voice-Authenticity CLI, Hardened Storyboard-Pack Director Beat-Sheet CLI & Color-LUTs Rec.709/HDR Spec Validator CLI",
        "checks": (
            _check_spec(
                "tests-film-pipeline",
                "Run Neural Wars Film Pipeline, Festival-Bundle, Hardened Trailer-Pack, Caption-Sync, Hardened Audio-Spec, Hardened Storyboard-Pack & Color-LUTs Spec unit tests (201 tests)",
                "unit_tests",
                (
                    "python3",
                    "-m",
                    "unittest",
                    "discover",
                    "-s",
                    "tools/neural_wars_pipeline/tests",
                    "-p",
                    "test_*.py",
                    "-v",
                ),
            ),
            _check_spec(
                "gate-preqc-review-sheet",
                "Generate Pre-QC visual-drift HTML review board",
                "strict_gate",
                ("python3", "tools/neural_wars_pipeline/visual_drift_preqc.py", "review-sheet"),
            ),
            _check_spec(
                "gate-preqc-director-pack",
                "Run hardened Pre-QC director-pack strict shot-card manifest",
                "strict_gate",
                (
                    "python3",
                    "-m",
                    "tools.neural_wars_pipeline",
                    "preqc",
                    "director-pack",
                    "--film-dir",
                    "docs/publishing/the_neural_wars_trilogy/FILM",
                    "--limit",
                    "6",
                    "--strict",
                ),
            ),
        ),
    },
    {
        "bundle_id": "goalchain-devnet",
        "branch": "feat/agy-bundle-goalchain-devnet-20261222",
        "merge_order": 3,
        "domain": "goalchain",
        "verified_head_sha": "48c0640b",
        "label": "GoalChain Play Devnet Arcade Sandbox, Hardened Ephemeral Session Keys, Hardened Milestone-Escrow, Hardened Audit-Chain, Hardened Quest-DAG, Season Snapshot & Leaderboard Replay Verifiers",
        "checks": (
            _check_spec(
                "tests-goalchain-core",
                "Run GoalChain SDK, Hardened Season Snapshot & Quest-DAG, Hardened Audit-Chain, API, Webapp & Arcade E2E Node tests (91 tests)",
                "unit_tests",
                (
                    "node",
                    "--test",
                    "goalchain-sdk/tests/sdk.test.mjs",
                    "goalchain-sdk/tests/seasonSnapshot.test.mjs",
                    "goalchain-sdk/tests/questDagVerifier.test.mjs",
                    "goalchain-sdk/tests/auditChainVerifier.test.mjs",
                    "goalchain_api/tests/api.test.mjs",
                    "goalchain_webapp/tests/webapp.test.mjs",
                    "tests/test_goalchain_arcade_e2e.mjs",
                ),
            ),
            _check_spec(
                "tests-goalchain-extended",
                "Run GoalChain Webapp a11y/i18n, Chaos, Devnet Hygiene, Hardened Leaderboard Replay Verifier & Hardened Milestone Escrow Verifier Node tests (60 tests)",
                "unit_tests",
                (
                    "node",
                    "--test",
                    "goalchain_webapp/tests/webapp_a11y_i18n_e2e.test.mjs",
                    "tests/test_goalchain_chaos_harness.mjs",
                    "tests/test_goalchain_devnet_hygiene.mjs",
                    "tests/test_goalchain_leaderboard_verifier.mjs",
                    "goalchain-sdk/tests/milestoneEscrowVerifier.test.mjs",
                ),
            ),
            _check_spec(
                "gate-goalchain-ci",
                "Run unified 7-gate GoalChain Devnet CI runner (--strict)",
                "ci_gate",
                ("node", "scripts/goalchain_ci_gate.mjs", "--strict"),
            ),
            _check_spec(
                "gate-goalchain-arcade-smoke",
                "Run offline Devnet Arcade E2E smoke harness (--strict)",
                "strict_gate",
                ("node", "scripts/goalchain_arcade_e2e_smoke.mjs", "--strict"),
            ),
        ),
    },
    {
        "bundle_id": "peer-qa-relay",
        "branch": "feat/agy-peer-qa-relay-20261222",
        "merge_order": 4,
        "domain": "ops",
        "verified_head_sha": None,
        "label": "Peer-Mesh QA Relay, PR Bundle Manifest & Offline Bundle Verification Runner",
        "checks": (
            _check_spec(
                "tests-peer-qa-relay",
                "Run Peer-Mesh QA Relay unit tests",
                "unit_tests",
                (
                    "python3",
                    "-m",
                    "unittest",
                    "discover",
                    "-s",
                    "ops/hermes/tests",
                    "-p",
                    "test_peer_qa_relay.py",
                    "-v",
                ),
            ),
            _check_spec(
                "tests-pr-bundle-manifest",
                "Run PR Bundle Manifest unit tests",
                "unit_tests",
                (
                    "python3",
                    "-m",
                    "unittest",
                    "discover",
                    "-s",
                    "ops/hermes/tests",
                    "-p",
                    "test_pr_bundle_manifest.py",
                    "-v",
                ),
            ),
            _check_spec(
                "gate-pr-bundle-manifest",
                "Validate deterministic PR Bundle Manifest & Canon v7.1 compliance (--strict --json)",
                "strict_gate",
                ("python3", "ops/hermes/pr_bundle_manifest.py", "--strict", "--json"),
            ),
            _check_spec(
                "gate-verify-all-bundles-dry-run",
                "Validate 4-bundle offline verification matrix schema (--dry-run --strict)",
                "dry_run_gate",
                ("python3", "ops/hermes/verify_all_bundles.py", "--dry-run", "--strict"),
            ),
        ),
    },
)


# ---------------------------------------------------------------------------
# Fail-Closed Validators (Branch Names, Matrix Schema & Command Specs)
# ---------------------------------------------------------------------------


def validate_branch_name(value: Any, label: str = "branch") -> str:
    """Validate git branch syntax fail-closed."""
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a non-empty string")
    if not value or value != value.strip():
        raise ValueError(f"{label} must not be empty or have surrounding whitespace")
    if any(
        unicodedata.category(ch) in ("Cc", "Cf") or ch in _INVISIBLE_FILLER_CHARS
        for ch in value
    ):
        raise ValueError(f"{label} contains forbidden control or invisible characters")
    if not _VALID_BRANCH_RE.fullmatch(value):
        raise ValueError(f"{label} is not a valid git branch name: {value!r}")
    if ".." in value or "//" in value or "@{" in value or value.endswith(("/", ".", ".lock")):
        raise ValueError(f"{label} violates git ref safety rules: {value!r}")
    if any(not seg or seg.startswith(".") or seg.endswith(".lock") for seg in value.split("/")):
        raise ValueError(f"{label} contains an invalid ref segment: {value!r}")
    return value


def _fold_command_text(text: str) -> str:
    """Fold NFKC, strip NFD combining marks/format chars, and map homoglyphs for guard checks."""
    decomposed = unicodedata.normalize("NFD", unicodedata.normalize("NFKC", text))
    stripped = "".join(
        ch
        for ch in decomposed
        if unicodedata.category(ch) not in ("Cf", "Mn") and ch not in _INVISIBLE_FILLER_CHARS
    )
    return stripped.translate(_CONFUSABLE_CHAR_MAP)


def _has_destructive_git_sequence(folded_text: str) -> bool:
    """Detect ``git`` followed by any destructive/network subcommand regardless of flag count."""
    if _FORBIDDEN_GIT_PLUMBING_RE.search(folded_text):
        return True
    words = [w.lower() for w in re.findall(r"[A-Za-z0-9._-]+", folded_text)]
    for idx, word in enumerate(words):
        if word == "git":
            if any(later in _DESTRUCTIVE_GIT_SUBCOMMANDS for later in words[idx + 1 :]):
                return True
    return False


def _validate_command_argv(argv: Any, scope_label: str) -> List[str]:
    """Validate an argv sequence fail-closed for offline, non-destructive execution."""
    if isinstance(argv, (str, bytes)) or not isinstance(argv, (list, tuple)) or len(argv) == 0:
        raise ValueError(f"{scope_label}: 'argv' must be a non-empty sequence of strings")

    norm_argv: List[str] = []
    folded_tokens: List[str] = []
    for idx, token in enumerate(argv):
        if not isinstance(token, str) or not token or not token.strip():
            raise ValueError(f"{scope_label}: invalid argv[{idx}] token {token!r}")
        if token != token.strip():
            raise ValueError(f"{scope_label}: surrounding whitespace in argv[{idx}] token {token!r}")
        if "\x00" in token or "\n" in token or "\r" in token:
            raise ValueError(f"{scope_label}: control newline/NUL in argv[{idx}] token {token!r}")
        if any(
            unicodedata.category(ch) in ("Cc", "Cf") or ch in _INVISIBLE_FILLER_CHARS
            for ch in token
        ):
            raise ValueError(f"{scope_label}: control/invisible char in argv[{idx}]")
        norm_argv.append(token)
        folded_tokens.append(_fold_command_text(token))

    joined_cmd = " ".join(norm_argv)
    folded_cmd = " ".join(folded_tokens)
    basenames = [Path(tok).name.lower() for tok in folded_tokens]

    # 1. Subshell, command-substitution, pipeline/redirection & inline env-override evasion
    for idx, (raw_tok, fold_tok) in enumerate(zip(norm_argv, folded_tokens)):
        if _FORBIDDEN_SUBSHELL_RE.search(raw_tok) or _FORBIDDEN_SUBSHELL_RE.search(fold_tok):
            raise ValueError(f"{scope_label}: forbidden shell/subshell metacharacter in argv[{idx}]")
        if _FORBIDDEN_ENV_ASSIGN_RE.search(raw_tok) or _FORBIDDEN_ENV_ASSIGN_RE.search(fold_tok):
            raise ValueError(f"{scope_label}: forbidden environment-override token in argv[{idx}]")

    # 2. External URLs (http://, https://, ws://, wss://, ssh://, ftp://, git://, file://, //host, %3A%2F%2F)
    if _FORBIDDEN_URL_RE.search(joined_cmd) or _FORBIDDEN_URL_RE.search(folded_cmd):
        raise ValueError(f"{scope_label}: forbidden external URL or remote scheme in command spec")

    # 3. Network tools (curl, wget, ssh, scp, rsync, nc, etc.)
    for base in basenames:
        base_no_ext = base[:-4] if base.endswith(".exe") else base
        if base_no_ext in FORBIDDEN_NETWORK_TOOLS:
            raise ValueError(f"{scope_label}: forbidden network tool {base!r} in command spec")
    if _FORBIDDEN_NETWORK_TOOL_RE.search(joined_cmd) or _FORBIDDEN_NETWORK_TOOL_RE.search(folded_cmd):
        raise ValueError(f"{scope_label}: forbidden network tool reference in command spec")

    # 4. Package installs (npm install, pip install, uv/pipx, ensurepip, etc.)
    if _FORBIDDEN_PACKAGE_INSTALL_RE.search(joined_cmd) or _FORBIDDEN_PACKAGE_INSTALL_RE.search(folded_cmd):
        raise ValueError(f"{scope_label}: forbidden package install operation in command spec")
    for idx, base in enumerate(basenames):
        if base in ("pip", "pip3") or base.startswith(("pip.", "pip3.")):
            if any(
                tok.lower() in ("install", "download", "wheel")
                for tok in folded_tokens[idx + 1 :]
            ):
                raise ValueError(f"{scope_label}: forbidden pip package install in command spec")
        elif base in ("npm", "pnpm", "yarn", "bun"):
            if any(
                tok.lower() in ("install", "i", "ci", "add", "publish", "update", "upgrade")
                for tok in folded_tokens[idx + 1 :]
            ):
                raise ValueError(f"{scope_label}: forbidden {base} package install in command spec")

    # 5. Mutating / destructive / network git subcommands (arbitrary flag count & plumbing)
    if any(base == "git" for base in basenames):
        for tok in folded_tokens:
            if tok.lower() in _DESTRUCTIVE_GIT_SUBCOMMANDS:
                raise ValueError(f"{scope_label}: forbidden destructive git operation {tok!r}")
    if _has_destructive_git_sequence(joined_cmd) or _has_destructive_git_sequence(folded_cmd):
        raise ValueError(f"{scope_label}: forbidden destructive git operation in command spec")

    # 6. Executable allowlist (strictly offline lowercase python3, node, test)
    executable = norm_argv[0]
    if executable not in ALLOWED_EXECUTABLES:
        raise ValueError(
            f"{scope_label}: disallowed executable {executable!r} "
            f"(allowed: {sorted(ALLOWED_EXECUTABLES)})"
        )

    # 7. Runtime flag & module hardening (block inline eval/code flags & network/installer modules)
    if executable == "python3":
        expect_module = False
        for idx, tok in enumerate(folded_tokens[1:], start=1):
            tok_low = tok.lower()
            if tok == "--":
                break
            if expect_module:
                mod_root = tok_low.split(".", 1)[0]
                if mod_root in FORBIDDEN_PYTHON_MODULES:
                    raise ValueError(
                        f"{scope_label}: forbidden python3 -m module {norm_argv[idx]!r}"
                    )
                expect_module = False
                continue
            if tok == "-":
                raise ValueError(f"{scope_label}: forbidden python3 stdin execution '-'")
            if tok_low == "-m":
                expect_module = True
                continue
            if tok_low.startswith("-m") and len(tok_low) > 2:
                mod_root = tok_low[2:].split(".", 1)[0]
                if mod_root in FORBIDDEN_PYTHON_MODULES:
                    raise ValueError(
                        f"{scope_label}: forbidden attached python3 module flag {norm_argv[idx]!r}"
                    )
                continue
            if tok_low == "-c" or tok_low.startswith("-c"):
                raise ValueError(f"{scope_label}: forbidden inline python3 -c execution")
            if tok.startswith("-") and not tok.startswith("--") and len(tok) > 1:
                short_flags = tok_low[1:]
                if "c" in short_flags:
                    raise ValueError(
                        f"{scope_label}: forbidden combined python3 inline-code flag {norm_argv[idx]!r}"
                    )
                if "m" in short_flags:
                    m_pos = short_flags.index("m")
                    attached_mod = short_flags[m_pos + 1 :]
                    if attached_mod:
                        if attached_mod.split(".", 1)[0] in FORBIDDEN_PYTHON_MODULES:
                            raise ValueError(
                                f"{scope_label}: forbidden python3 module flag {norm_argv[idx]!r}"
                            )
                    else:
                        expect_module = True
            if not tok.startswith("-"):
                break
        if expect_module:
            raise ValueError(f"{scope_label}: python3 -m requires a module name")
    elif executable == "node":
        for idx, tok in enumerate(folded_tokens[1:], start=1):
            tok_low = tok.lower()
            if tok == "--":
                break
            if tok == "-":
                raise ValueError(f"{scope_label}: forbidden node stdin execution '-'")
            flag_head = tok_low.split("=", 1)[0]
            if flag_head in FORBIDDEN_NODE_FLAGS:
                raise ValueError(f"{scope_label}: forbidden node flag {norm_argv[idx]!r}")
            if not tok.startswith("-"):
                break

    return norm_argv


@overload
def validate_command_spec(spec: Mapping[str, Any], scope_label: str = "command") -> Dict[str, Any]: ...


@overload
def validate_command_spec(spec: Sequence[str], scope_label: str = "command") -> List[str]: ...


def validate_command_spec(
    spec: Union[Mapping[str, Any], Sequence[str]],
    scope_label: str = "command",
) -> Union[Dict[str, Any], List[str]]:
    """Validate an argv vector or check mapping for offline, non-destructive safety.

    Supports both ``validate_command_spec(argv)`` (returns normalized ``List[str]``)
    and ``validate_command_spec(check_mapping, scope_label=...)`` (returns normalized
    check dict). Fails closed on network tools (``curl``, ``wget``, ``ssh``, ``scp``,
    ``rsync``), package installs (``npm install``, ``pip install``), external URLs
    (``http://``, ``https://``), mutating git subcommands (``push``, ``checkout``,
    ``reset``, ``clean``, ``commit``), and disallowed executables.
    """
    if isinstance(spec, (list, tuple)):
        return _validate_command_argv(spec, scope_label=scope_label)

    if not isinstance(spec, Mapping):
        raise ValueError(f"{scope_label}: command spec must be an argv sequence or a check mapping")

    check_id = spec.get("id")
    if not isinstance(check_id, str) or not _VALID_ID_RE.fullmatch(check_id):
        raise ValueError(f"{scope_label}: invalid check id {check_id!r}")

    label = spec.get("label")
    if not isinstance(label, str) or not label.strip():
        raise ValueError(f"{scope_label}.{check_id}: label must be a non-empty string")

    scope = spec.get("scope")
    if not isinstance(scope, str) or scope not in ALLOWED_SCOPES:
        raise ValueError(
            f"{scope_label}.{check_id}: unsupported check scope {scope!r} "
            f"(allowed: {sorted(ALLOWED_SCOPES)})"
        )

    required = spec.get("required", True)
    if not isinstance(required, bool):
        raise ValueError(f"{scope_label}.{check_id}: 'required' must be a boolean")

    norm_argv = _validate_command_argv(spec.get("argv"), scope_label=f"{scope_label}.{check_id}")
    joined_cmd = " ".join(norm_argv)

    declared_cmd = spec.get("command")
    if declared_cmd is not None and declared_cmd != joined_cmd:
        raise ValueError(
            f"{scope_label}.{check_id}: command string does not match normalized argv"
        )

    return {
        "id": check_id,
        "label": label.strip(),
        "scope": scope,
        "argv": norm_argv,
        "command": joined_cmd,
        "required": required,
    }


def validate_verification_matrix(
    matrix: Sequence[Mapping[str, Any]],
    require_canonical_four: bool = True,
) -> List[Dict[str, Any]]:
    """Validate full verification matrix schema and return a normalized list of bundle specs."""
    if not isinstance(matrix, (list, tuple)) or len(matrix) == 0:
        raise ValueError("Verification matrix must be a non-empty sequence")

    seen_ids: set[str] = set()
    seen_branches: set[str] = set()
    seen_orders: set[int] = set()
    normalized_bundles: List[Dict[str, Any]] = []

    for idx, entry in enumerate(matrix):
        if not isinstance(entry, Mapping):
            raise ValueError(f"matrix[{idx}] must be a mapping")

        bundle_id = entry.get("bundle_id")
        if not isinstance(bundle_id, str) or not _VALID_ID_RE.fullmatch(bundle_id):
            raise ValueError(f"matrix[{idx}]: invalid bundle_id {bundle_id!r}")
        if bundle_id in seen_ids:
            raise ValueError(f"matrix[{idx}]: duplicate bundle_id {bundle_id!r}")
        seen_ids.add(bundle_id)

        branch = validate_branch_name(entry.get("branch"), label=f"{bundle_id}.branch")
        if branch in seen_branches:
            raise ValueError(f"matrix[{idx}]: duplicate branch {branch!r}")
        seen_branches.add(branch)

        merge_order = entry.get("merge_order")
        if not isinstance(merge_order, int) or isinstance(merge_order, bool) or merge_order < 1:
            raise ValueError(f"{bundle_id}: merge_order must be a positive integer")
        if merge_order in seen_orders:
            raise ValueError(f"{bundle_id}: duplicate merge_order {merge_order}")
        seen_orders.add(merge_order)

        domain = entry.get("domain")
        if not isinstance(domain, str) or not _VALID_ID_RE.fullmatch(domain):
            raise ValueError(f"{bundle_id}: invalid domain {domain!r}")

        label = entry.get("label")
        if not isinstance(label, str) or not label.strip():
            raise ValueError(f"{bundle_id}: label must be a non-empty string")

        verified_head_sha = entry.get("verified_head_sha")
        if verified_head_sha is not None:
            if not isinstance(verified_head_sha, str) or not _VALID_SHA_RE.fullmatch(verified_head_sha):
                raise ValueError(f"{bundle_id}: invalid verified_head_sha {verified_head_sha!r}")

        raw_checks = entry.get("checks")
        if not isinstance(raw_checks, (list, tuple)) or len(raw_checks) == 0:
            raise ValueError(f"{bundle_id}: checks must be a non-empty sequence")

        seen_check_ids: set[str] = set()
        norm_checks: List[Dict[str, Any]] = []
        for check in raw_checks:
            norm_check = validate_command_spec(check, scope_label=bundle_id)
            if norm_check["id"] in seen_check_ids:
                raise ValueError(f"{bundle_id}: duplicate check id {norm_check['id']!r}")
            seen_check_ids.add(norm_check["id"])
            norm_checks.append(norm_check)

        normalized_bundles.append(
            {
                "bundle_id": bundle_id,
                "branch": branch,
                "merge_order": merge_order,
                "domain": domain,
                "verified_head_sha": verified_head_sha,
                "label": label.strip(),
                "checks": norm_checks,
            }
        )

    if require_canonical_four:
        missing = [b for b in CANONICAL_BRANCH_ORDER if b not in seen_branches]
        if missing:
            raise ValueError(f"Canonical matrix missing required bundle branch(es): {missing}")

    normalized_bundles.sort(key=lambda item: item["merge_order"])
    return normalized_bundles


# ---------------------------------------------------------------------------
# Fail-Closed Path Hygiene (O_DIRECTORY | O_NOFOLLOW + Atomic Temp+Replace)
# ---------------------------------------------------------------------------


def _split_safe_output_components(
    target_path: Union[Path, str],
    label: str,
) -> Tuple[bool, Tuple[str, ...], str, Path]:
    if not isinstance(target_path, (Path, str)):
        raise ValueError(f"Output path for {label} must be a path or string")
    raw = str(target_path)
    if not raw or not raw.strip():
        raise ValueError(f"Output path for {label} must not be empty")
    if "\x00" in raw or "\n" in raw or "\r" in raw:
        raise ValueError(f"Output path for {label} contains forbidden control byte")
    if raw.endswith("/") or (os.sep and raw.endswith(os.sep)):
        raise ValueError(f"Refusing directory path for {label}: {raw}")
    if raw in (".", "..") or raw.endswith(("/.", "/..")):
        raise ValueError(f"Refusing directory/traversal leaf for {label}: {raw}")

    path_obj = Path(raw)
    parts = path_obj.parts
    if not parts:
        raise ValueError(f"Output path for {label} has no path components: {raw}")

    is_abs = path_obj.is_absolute()
    rel_parts = parts[1:] if is_abs else parts
    if not rel_parts:
        raise ValueError(f"Refusing root/empty path for {label}: {raw}")

    target_name = rel_parts[-1]
    if target_name in ("", ".", ".."):
        raise ValueError(f"Refusing directory/traversal leaf for {label}: {raw}")

    return is_abs, rel_parts[:-1], target_name, path_obj


def assert_no_symlink_in_target_or_parent(
    target_path: Union[Path, str],
    label: str = "--out-json",
) -> None:
    """Reject symlinks (live or dangling), ancestor symlink escapes, and non-regular files."""
    is_abs, parent_parts, target_name, path_obj = _split_safe_output_components(target_path, label)
    cur = Path(path_obj.anchor) if is_abs else Path(".")

    missing_ancestor_seen = False
    for idx, part in enumerate(parent_parts):
        if part in ("", "."):
            continue
        if missing_ancestor_seen:
            if part == "..":
                raise ValueError(
                    f"Refusing ambiguous '..' traversal inside non-existent parent path for {label}: {target_path}"
                )
            continue

        cur = cur / part
        try:
            anc_lstat = os.lstat(cur)
        except FileNotFoundError:
            missing_ancestor_seen = True
            if any(p == ".." for p in parent_parts[idx + 1 :]):
                raise ValueError(
                    f"Refusing ambiguous '..' traversal inside non-existent parent path for {label}: {target_path}"
                )
            continue
        except OSError as exc:
            raise ValueError(f"Cannot inspect ancestor directory for {label}: {cur}") from exc

        if stat.S_ISLNK(anc_lstat.st_mode):
            raise ValueError(f"Refusing symlink parent directory for {label}: {cur}")
        if not stat.S_ISDIR(anc_lstat.st_mode):
            raise ValueError(f"Parent path for {label} is not a directory: {cur}")

    if missing_ancestor_seen:
        return

    final_path = cur / target_name
    try:
        lstat_res = os.lstat(final_path)
    except FileNotFoundError:
        return
    except OSError as exc:
        raise ValueError(f"Cannot inspect output path for {label}: {target_path}") from exc

    if stat.S_ISLNK(lstat_res.st_mode):
        raise ValueError(f"Refusing symlink target for {label}: {target_path}")
    if stat.S_ISDIR(lstat_res.st_mode):
        raise ValueError(f"Refusing directory path for {label}: {target_path}")
    if not stat.S_ISREG(lstat_res.st_mode):
        raise ValueError(f"Refusing non-regular file for {label}: {target_path}")


def _assert_dir_fd_target_safe(parent_fd: int, target_name: str, target_path: Path, label: str) -> None:
    """Inspect target leaf relative to verified ``parent_fd`` via ``os.lstat``."""
    try:
        st = os.lstat(target_name, dir_fd=parent_fd)
    except FileNotFoundError:
        return
    except OSError as exc:
        raise ValueError(f"Cannot inspect target leaf for {label}: {target_path}") from exc

    if stat.S_ISLNK(st.st_mode):
        raise ValueError(f"Refusing symlink target for {label}: {target_path}")
    if stat.S_ISDIR(st.st_mode):
        raise ValueError(f"Refusing directory path for {label}: {target_path}")
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f"Refusing non-regular file for {label}: {target_path}")


def safe_atomic_write_text(
    target_path: Union[Path, str],
    content: str,
    label: str = "--out-json",
) -> None:
    """Atomically write UTF-8 text via ``O_DIRECTORY | O_NOFOLLOW`` traversal + temp + ``os.replace``.

    Guarantees:
      - Every existing or newly created parent directory component is opened with
        ``O_DIRECTORY | O_NOFOLLOW`` and verified via ``os.fstat``.
      - Target file is checked with ``os.lstat(..., dir_fd=parent_fd)`` before
        temp creation and immediately before ``os.replace`` to refuse live and
        dangling symlinks or non-regular files.
      - Temp file is created exclusively inside ``parent_fd`` using
        ``O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW``, fsynced, chmodded to 0o644,
        and atomically moved into place with ``os.replace(..., src_dir_fd=..., dst_dir_fd=...)``.
      - Any error cleans up the temp file so no partial/orphan file remains.
    """
    assert_no_symlink_in_target_or_parent(target_path, label)
    is_abs, parent_parts, target_name, path_obj = _split_safe_output_components(target_path, label)

    base_dir = path_obj.anchor if is_abs else "."
    open_dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    nofollow_dir_flags = open_dir_flags | getattr(os, "O_NOFOLLOW", 0)

    cur_fd = -1
    tmp_fd = -1
    tmp_name: Optional[str] = None
    replaced = False

    try:
        cur_fd = os.open(base_dir, open_dir_flags)
        for part in parent_parts:
            if part in ("", "."):
                continue
            try:
                next_fd = os.open(part, nofollow_dir_flags, dir_fd=cur_fd)
            except FileNotFoundError:
                if part == "..":
                    raise ValueError(f"Refusing invalid parent traversal for {label}: {target_path}")
                try:
                    os.mkdir(part, 0o755, dir_fd=cur_fd)
                except FileExistsError:
                    pass
                except OSError as exc:
                    raise ValueError(
                        f"Cannot create parent directory component {part!r} for {label}: {exc.strerror or exc}"
                    ) from exc
                try:
                    next_fd = os.open(part, nofollow_dir_flags, dir_fd=cur_fd)
                except OSError as exc:
                    raise ValueError(
                        f"Refusing symlink or unsafe parent directory for {label} ({exc.strerror or exc}): {target_path}"
                    ) from exc
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise ValueError(
                        f"Refusing symlink parent directory for {label}: {target_path}"
                    ) from exc
                raise ValueError(
                    f"Refusing unsafe parent directory for {label} ({exc.strerror or exc}): {target_path}"
                ) from exc

            try:
                if not stat.S_ISDIR(os.fstat(next_fd).st_mode):
                    raise ValueError(f"Parent path for {label} is not a directory: {target_path}")
            except Exception:
                os.close(next_fd)
                raise

            os.close(cur_fd)
            cur_fd = next_fd

        _assert_dir_fd_target_safe(cur_fd, target_name, path_obj, label)

        tmp_flags = (
            os.O_WRONLY
            | os.O_CREAT
            | os.O_EXCL
            | getattr(os, "O_NOFOLLOW", 0)
        )
        tmp_prefix = target_name[:120]
        for _ in range(16):
            candidate = f".{tmp_prefix}.tmp.{secrets.token_hex(8)}"
            try:
                tmp_fd = os.open(candidate, tmp_flags, 0o600, dir_fd=cur_fd)
                tmp_name = candidate
                break
            except FileExistsError:
                continue
            except OSError as exc:
                raise ValueError(
                    f"Cannot create atomic temp file for {label} ({exc.strerror or exc}): {target_path}"
                ) from exc

        if tmp_fd < 0 or tmp_name is None:
            raise ValueError(f"Failed to allocate unique atomic temp file for {label}: {target_path}")

        if not stat.S_ISREG(os.fstat(tmp_fd).st_mode):
            raise ValueError(f"Atomic temp file for {label} is not a regular file: {target_path}")

        data = content.encode("utf-8")
        with os.fdopen(tmp_fd, "wb") as fh:
            tmp_fd = -1
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
            os.fchmod(fh.fileno(), 0o644)

        _assert_dir_fd_target_safe(cur_fd, target_name, path_obj, label)
        os.replace(tmp_name, target_name, src_dir_fd=cur_fd, dst_dir_fd=cur_fd)
        replaced = True
        try:
            os.fsync(cur_fd)
        except OSError:
            pass
    finally:
        if tmp_fd >= 0:
            os.close(tmp_fd)
        if not replaced and tmp_name is not None and cur_fd >= 0:
            try:
                os.unlink(tmp_name, dir_fd=cur_fd)
            except OSError:
                pass
        if cur_fd >= 0:
            os.close(cur_fd)


def safe_read_bytes_no_symlink(
    target_path: Union[Path, str],
    label: str = "--verify-json",
    max_bytes: int = MAX_VERIFY_JSON_BYTES,
) -> bytes:
    """Read a regular file strictly refusing symlinks, parent symlink escapes, directories, and oversized files."""
    assert_no_symlink_in_target_or_parent(target_path, label)
    is_abs, parent_parts, target_name, path_obj = _split_safe_output_components(target_path, label)

    base_dir = path_obj.anchor if is_abs else "."
    open_dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    nofollow_dir_flags = open_dir_flags | getattr(os, "O_NOFOLLOW", 0)
    nofollow_file_flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
    )

    cur_fd = -1
    file_fd = -1
    try:
        cur_fd = os.open(base_dir, open_dir_flags)
        for part in parent_parts:
            if part in ("", "."):
                continue
            try:
                next_fd = os.open(part, nofollow_dir_flags, dir_fd=cur_fd)
            except FileNotFoundError as exc:
                raise ValueError(f"Parent directory not found for {label}: {target_path}") from exc
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise ValueError(
                        f"Refusing symlink parent directory for {label}: {target_path}"
                    ) from exc
                raise ValueError(
                    f"Refusing unsafe parent directory for {label} ({exc.strerror or exc}): {target_path}"
                ) from exc

            try:
                if not stat.S_ISDIR(os.fstat(next_fd).st_mode):
                    raise ValueError(f"Parent path for {label} is not a directory: {target_path}")
            except Exception:
                os.close(next_fd)
                raise

            os.close(cur_fd)
            cur_fd = next_fd

        _assert_dir_fd_target_safe(cur_fd, target_name, path_obj, label)

        try:
            file_fd = os.open(target_name, nofollow_file_flags, dir_fd=cur_fd)
        except FileNotFoundError as exc:
            raise ValueError(f"File not found for {label}: {target_path}") from exc
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise ValueError(f"Refusing symlink target for {label}: {target_path}") from exc
            raise ValueError(
                f"Cannot open file for {label} ({exc.strerror or exc}): {target_path}"
            ) from exc

        st = os.fstat(file_fd)
        if stat.S_ISDIR(st.st_mode):
            raise ValueError(f"Refusing directory path for {label}: {target_path}")
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"Refusing non-regular file for {label}: {target_path}")
        if st.st_size > max_bytes:
            raise ValueError(
                f"Refusing oversized file for {label}: {st.st_size} bytes (max {max_bytes})"
            )

        chunks: List[bytes] = []
        total = 0
        with os.fdopen(file_fd, "rb") as fh:
            file_fd = -1
            while True:
                chunk = fh.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError(
                        f"Refusing oversized file for {label}: exceeded {max_bytes} bytes while reading"
                    )
                chunks.append(chunk)
        return b"".join(chunks)
    finally:
        if file_fd >= 0:
            os.close(file_fd)
        if cur_fd >= 0:
            os.close(cur_fd)


# ---------------------------------------------------------------------------
# Deterministic Serialization, Integrity SHA-256 & --verify-json Verification
# ---------------------------------------------------------------------------


def _assert_finite_json_values(obj: Any, path: str = "$") -> None:
    """Recursively reject non-finite floats (NaN, Infinity, -Infinity)."""
    if isinstance(obj, float):
        if not math.isfinite(obj):
            raise ValueError(f"Non-finite float value {obj!r} at {path} is forbidden")
        return
    if isinstance(obj, Mapping):
        for key, val in obj.items():
            _assert_finite_json_values(val, f"{path}.{key}")
        return
    if isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            _assert_finite_json_values(item, f"{path}[{idx}]")


def canonical_json_bytes(obj: Any) -> bytes:
    """Serialize ``obj`` into canonical deterministic RFC 8259 UTF-8 JSON bytes (forbids NaN/Infinity)."""
    _assert_finite_json_values(obj)
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def compute_integrity_sha256(payload: Mapping[str, Any]) -> str:
    """Compute canonical SHA-256 over ``payload`` excluding any ``integrity_sha256`` field."""
    normalized = {k: v for k, v in payload.items() if k != "integrity_sha256"}
    return hashlib.sha256(canonical_json_bytes(normalized)).hexdigest()


def _parse_json_strict(raw_text: str) -> Any:
    """Parse JSON rejecting duplicate keys and non-standard NaN/Infinity constants."""

    def _no_dup_pairs(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
        obj: Dict[str, Any] = {}
        for key, val in pairs:
            if key in obj:
                raise ValueError(f"Duplicate JSON object key {key!r}")
            obj[key] = val
        return obj

    def _reject_constant(token: str) -> Any:
        raise ValueError(f"Non-standard JSON constant {token!r} is forbidden")

    return json.loads(
        raw_text,
        object_pairs_hook=_no_dup_pairs,
        parse_constant=_reject_constant,
    )


def verify_json_summary(payload: Any) -> Tuple[Dict[str, Any], int]:
    """Validate required summary fields and verify ``integrity_sha256`` via ``hmac.compare_digest``.

    Returns ``(verification_report, exit_code)`` where ``exit_code == 0`` if
    every required field is valid and the digest matches, or ``1`` if tampered,
    corrupt, non-finite, or missing required fields.
    """
    errors: List[str] = []
    if not isinstance(payload, Mapping):
        return (
            {
                "valid": False,
                "errors": ["JSON root must be an object"],
                "integrity_sha256": None,
                "expected_sha256": None,
                "schema_version": None,
                "mode": None,
                "overall_status": None,
                "selected_bundles": None,
            },
            1,
        )

    try:
        _assert_finite_json_values(payload)
    except ValueError as exc:
        errors.append(str(exc))

    missing_top = sorted(REQUIRED_SUMMARY_TOP_FIELDS - set(payload.keys()))
    if missing_top:
        errors.append(f"missing required top-level field(s): {', '.join(missing_top)}")
    extra_top = sorted(set(payload.keys()) - REQUIRED_SUMMARY_TOP_FIELDS)
    if extra_top:
        errors.append(f"unexpected top-level field(s): {', '.join(extra_top)}")

    schema_version = payload.get("schema_version")
    if "schema_version" in payload:
        if not isinstance(schema_version, str) or schema_version != SCHEMA_VERSION:
            errors.append(
                f"unsupported or invalid schema_version {schema_version!r} (expected {SCHEMA_VERSION!r})"
            )

    digest_algo = payload.get("digest_algorithm")
    if "digest_algorithm" in payload and digest_algo != "sha256":
        errors.append(f"unsupported digest_algorithm {digest_algo!r} (expected 'sha256')")

    mode = payload.get("mode")
    if "mode" in payload and (not isinstance(mode, str) or mode not in ALLOWED_RUN_MODES):
        errors.append(f"invalid mode {mode!r} (allowed: {sorted(ALLOWED_RUN_MODES)})")

    strict_flag = payload.get("strict")
    if "strict" in payload and not isinstance(strict_flag, bool):
        errors.append("field 'strict' must be a boolean")

    target_branch = payload.get("target_branch")
    if "target_branch" in payload and target_branch is not None:
        try:
            validate_branch_name(target_branch, label="target_branch")
        except ValueError as exc:
            errors.append(str(exc))

    checked_out_branch = payload.get("checked_out_branch")
    if "checked_out_branch" in payload and checked_out_branch is not None:
        if not isinstance(checked_out_branch, str) or not checked_out_branch.strip():
            errors.append("field 'checked_out_branch' must be null or a non-empty string")

    overall_status = payload.get("overall_status")
    if "overall_status" in payload and (
        not isinstance(overall_status, str) or overall_status not in ALLOWED_OVERALL_STATUSES
    ):
        errors.append(
            f"invalid overall_status {overall_status!r} (allowed: {sorted(ALLOWED_OVERALL_STATUSES)})"
        )

    warnings = payload.get("warnings")
    if "warnings" in payload:
        if not isinstance(warnings, list):
            errors.append("field 'warnings' must be a list of objects")
        else:
            for w_idx, warning in enumerate(warnings):
                if not isinstance(warning, Mapping):
                    errors.append(f"warnings[{w_idx}] must be an object")
                    continue
                missing_w = sorted(REQUIRED_WARNING_FIELDS - set(warning.keys()))
                if missing_w:
                    errors.append(
                        f"warnings[{w_idx}] missing required field(s): {', '.join(missing_w)}"
                    )
                for w_key in sorted(REQUIRED_WARNING_FIELDS):
                    if w_key in warning and (
                        not isinstance(warning[w_key], str) or not warning[w_key].strip()
                    ):
                        errors.append(f"warnings[{w_idx}].{w_key} must be a non-empty string")

    computed_checks_total = 0
    computed_checks_passed = 0
    computed_checks_failed = 0
    computed_checks_skipped = 0
    computed_checks_dry_run = 0
    bundles_structurally_countable = True

    bundles = payload.get("bundles")
    if "bundles" in payload:
        if not isinstance(bundles, list) or len(bundles) == 0:
            errors.append("field 'bundles' must be a non-empty list")
            bundles_structurally_countable = False
        else:
            seen_bundle_ids: set[str] = set()
            seen_branches: set[str] = set()
            seen_orders: set[int] = set()
            for idx, bundle in enumerate(bundles):
                if not isinstance(bundle, Mapping):
                    errors.append(f"bundles[{idx}] must be an object")
                    bundles_structurally_countable = False
                    continue
                missing_b = sorted(REQUIRED_BUNDLE_FIELDS - set(bundle.keys()))
                if missing_b:
                    errors.append(
                        f"bundles[{idx}] missing required field(s): {', '.join(missing_b)}"
                    )
                b_id = bundle.get("bundle_id")
                if not isinstance(b_id, str) or not _VALID_ID_RE.fullmatch(b_id):
                    errors.append(f"bundles[{idx}].bundle_id is missing or invalid")
                elif b_id in seen_bundle_ids:
                    errors.append(f"bundles[{idx}].bundle_id is duplicated: {b_id!r}")
                else:
                    seen_bundle_ids.add(b_id)

                b_branch = bundle.get("branch")
                try:
                    validate_branch_name(b_branch, label=f"bundles[{idx}].branch")
                    if b_branch in seen_branches:
                        errors.append(f"bundles[{idx}].branch is duplicated: {b_branch!r}")
                    else:
                        seen_branches.add(b_branch)
                except ValueError as exc:
                    errors.append(str(exc))

                m_order = bundle.get("merge_order")
                if not isinstance(m_order, int) or isinstance(m_order, bool) or m_order < 1:
                    errors.append(f"bundles[{idx}].merge_order must be a positive integer")
                elif m_order in seen_orders:
                    errors.append(f"bundles[{idx}].merge_order is duplicated: {m_order}")
                else:
                    seen_orders.add(m_order)

                b_domain = bundle.get("domain")
                if "domain" in bundle and (
                    not isinstance(b_domain, str) or not _VALID_ID_RE.fullmatch(b_domain)
                ):
                    errors.append(f"bundles[{idx}].domain is invalid: {b_domain!r}")

                b_sha = bundle.get("verified_head_sha")
                if "verified_head_sha" in bundle and b_sha is not None:
                    if not isinstance(b_sha, str) or not _VALID_SHA_RE.fullmatch(b_sha):
                        errors.append(f"bundles[{idx}].verified_head_sha is invalid: {b_sha!r}")

                b_label = bundle.get("label")
                if "label" in bundle and (not isinstance(b_label, str) or not b_label.strip()):
                    errors.append(f"bundles[{idx}].label must be a non-empty string")

                b_checked_out = bundle.get("checked_out")
                if "checked_out" in bundle and b_checked_out is not None and not isinstance(b_checked_out, bool):
                    errors.append(f"bundles[{idx}].checked_out must be null or a boolean")

                b_status = bundle.get("status")
                if not isinstance(b_status, str) or b_status not in ALLOWED_BUNDLE_STATUSES:
                    errors.append(f"bundles[{idx}].status is invalid: {b_status!r}")

                b_checks = bundle.get("checks")
                b_passed = 0
                b_failed = 0
                b_skipped = 0
                b_dry_run = 0
                if not isinstance(b_checks, list) or len(b_checks) == 0:
                    errors.append(f"bundles[{idx}].checks must be a non-empty list of objects")
                    bundles_structurally_countable = False
                else:
                    for c_idx, check in enumerate(b_checks):
                        if not isinstance(check, Mapping):
                            errors.append(f"bundles[{idx}].checks[{c_idx}] must be an object")
                            bundles_structurally_countable = False
                            continue
                        missing_c = sorted(REQUIRED_CHECK_FIELDS - set(check.keys()))
                        if missing_c:
                            errors.append(
                                f"bundles[{idx}].checks[{c_idx}] missing required field(s): {', '.join(missing_c)}"
                            )
                        c_id = check.get("id")
                        if "id" in check and (not isinstance(c_id, str) or not _VALID_ID_RE.fullmatch(c_id)):
                            errors.append(f"bundles[{idx}].checks[{c_idx}].id is invalid")
                        c_scope = check.get("scope")
                        if "scope" in check and (
                            not isinstance(c_scope, str) or c_scope not in ALLOWED_SCOPES
                        ):
                            errors.append(f"bundles[{idx}].checks[{c_idx}].scope is invalid")
                        c_required = check.get("required")
                        if "required" in check and not isinstance(c_required, bool):
                            errors.append(f"bundles[{idx}].checks[{c_idx}].required must be a boolean")
                        c_status = check.get("status")
                        if "status" in check:
                            if not isinstance(c_status, str) or c_status not in ALLOWED_CHECK_STATUSES:
                                errors.append(
                                    f"bundles[{idx}].checks[{c_idx}].status is invalid: {c_status!r}"
                                )
                            else:
                                computed_checks_total += 1
                                if c_status == "pass":
                                    b_passed += 1
                                    computed_checks_passed += 1
                                elif c_status == "fail":
                                    b_failed += 1
                                    computed_checks_failed += 1
                                elif c_status == "skipped":
                                    b_skipped += 1
                                    computed_checks_skipped += 1
                                elif c_status == "dry_run":
                                    b_dry_run += 1
                                    computed_checks_dry_run += 1
                        if "argv" in check:
                            try:
                                norm_argv = _validate_command_argv(
                                    check.get("argv"),
                                    scope_label=f"bundles[{idx}].checks[{c_idx}]",
                                )
                                if "command" in check and check.get("command") != " ".join(norm_argv):
                                    errors.append(
                                        f"bundles[{idx}].checks[{c_idx}].command does not match argv"
                                    )
                            except ValueError as exc:
                                errors.append(str(exc))

                b_counts = bundle.get("counts")
                if "counts" in bundle:
                    if not isinstance(b_counts, Mapping):
                        errors.append(f"bundles[{idx}].counts must be an object")
                    else:
                        missing_bc = sorted(REQUIRED_BUNDLE_COUNT_FIELDS - set(b_counts.keys()))
                        if missing_bc:
                            errors.append(
                                f"bundles[{idx}].counts missing required field(s): {', '.join(missing_bc)}"
                            )
                        for cf in sorted(REQUIRED_BUNDLE_COUNT_FIELDS):
                            if cf in b_counts:
                                cv = b_counts[cf]
                                if not isinstance(cv, int) or isinstance(cv, bool) or cv < 0:
                                    errors.append(
                                        f"bundles[{idx}].counts.{cf} must be a non-negative integer"
                                    )
                        if isinstance(b_checks, list) and not missing_bc:
                            if (
                                b_counts["total"] != len(b_checks)
                                or b_counts["passed"] != b_passed
                                or b_counts["failed"] != b_failed
                                or b_counts["skipped"] != b_skipped
                                or b_counts["dry_run"] != b_dry_run
                            ):
                                errors.append(
                                    f"bundles[{idx}].counts does not match actual check statuses"
                                )

    summary = payload.get("summary")
    selected_bundles: Optional[int] = None
    if "summary" in payload:
        if not isinstance(summary, Mapping):
            errors.append("field 'summary' must be an object")
        else:
            missing_counts = sorted(REQUIRED_SUMMARY_COUNT_FIELDS - set(summary.keys()))
            if missing_counts:
                errors.append(f"missing required summary field(s): {', '.join(missing_counts)}")
            extra_counts = sorted(set(summary.keys()) - REQUIRED_SUMMARY_COUNT_FIELDS)
            if extra_counts:
                errors.append(f"unexpected summary field(s): {', '.join(extra_counts)}")
            for count_field in sorted(REQUIRED_SUMMARY_COUNT_FIELDS):
                if count_field in summary:
                    val = summary[count_field]
                    if not isinstance(val, int) or isinstance(val, bool) or val < 0:
                        errors.append(f"summary.{count_field} must be a non-negative integer")
            if isinstance(summary.get("selected_bundles"), int) and not isinstance(
                summary.get("selected_bundles"), bool
            ):
                selected_bundles = summary["selected_bundles"]
                if isinstance(bundles, list) and selected_bundles != len(bundles):
                    errors.append(
                        f"summary.selected_bundles ({selected_bundles}) does not match len(bundles) ({len(bundles)})"
                    )
            if (
                isinstance(summary.get("warnings_count"), int)
                and not isinstance(summary.get("warnings_count"), bool)
                and isinstance(warnings, list)
                and summary["warnings_count"] != len(warnings)
            ):
                errors.append(
                    f"summary.warnings_count ({summary['warnings_count']}) does not match len(warnings) ({len(warnings)})"
                )
            if bundles_structurally_countable and not missing_counts:
                if (
                    summary["checks_total"] != computed_checks_total
                    or summary["checks_passed"] != computed_checks_passed
                    or summary["checks_failed"] != computed_checks_failed
                    or summary["checks_skipped"] != computed_checks_skipped
                    or summary["checks_dry_run"] != computed_checks_dry_run
                ):
                    errors.append("summary check counts do not match aggregate bundle check statuses")
                expected_overall = (
                    "FAIL"
                    if computed_checks_failed > 0
                    else (
                        ("FAIL" if strict_flag else "WARN")
                        if isinstance(warnings, list) and len(warnings) > 0
                        else "PASS"
                    )
                )
                expected_exit = 1 if expected_overall == "FAIL" else 0
                if isinstance(strict_flag, bool) and overall_status in ALLOWED_OVERALL_STATUSES:
                    if overall_status != expected_overall:
                        errors.append(
                            f"overall_status ({overall_status!r}) inconsistent with check/warning counts (expected {expected_overall!r})"
                        )
                    if summary["exit_code"] != expected_exit:
                        errors.append(
                            f"summary.exit_code ({summary['exit_code']}) inconsistent with overall_status ({expected_exit})"
                        )

    expected_sha: Optional[str] = None
    try:
        expected_sha = compute_integrity_sha256(payload)
    except (TypeError, ValueError) as exc:
        errors.append(f"cannot compute canonical integrity_sha256: {exc}")

    claimed_sha = payload.get("integrity_sha256")
    if not isinstance(claimed_sha, str) or not _VALID_SHA256_HEX_RE.fullmatch(claimed_sha):
        if "integrity_sha256" in payload:
            errors.append("field 'integrity_sha256' must be a 64-char lowercase hex SHA-256 digest")
    elif expected_sha is not None and not hmac.compare_digest(claimed_sha, expected_sha):
        errors.append(
            f"integrity_sha256 mismatch (claimed={claimed_sha}, computed={expected_sha})"
        )

    is_valid = len(errors) == 0
    return (
        {
            "valid": is_valid,
            "errors": errors,
            "integrity_sha256": claimed_sha if isinstance(claimed_sha, str) else None,
            "expected_sha256": expected_sha,
            "schema_version": schema_version if isinstance(schema_version, str) else None,
            "mode": mode if isinstance(mode, str) else None,
            "overall_status": overall_status if isinstance(overall_status, str) else None,
            "selected_bundles": selected_bundles,
        },
        0 if is_valid else 1,
    )


def verify_json_file(target_path: Union[Path, str]) -> Tuple[Dict[str, Any], int]:
    """Safely read and verify a previously emitted JSON summary file.

    Raises ``ValueError`` on symlink refusal, parent symlink escapes, missing
    files, directories, non-regular files, or oversized files (CLI exit 2).
    Returns ``(report, 0)`` if valid, or ``(report, 1)`` if tampered or corrupt.
    """
    raw_bytes = safe_read_bytes_no_symlink(target_path, label="--verify-json")
    try:
        raw_text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        return (
            {
                "valid": False,
                "path": str(target_path),
                "errors": [f"corrupt UTF-8 encoding: {exc}"],
                "integrity_sha256": None,
                "expected_sha256": None,
                "schema_version": None,
                "mode": None,
                "overall_status": None,
                "selected_bundles": None,
            },
            1,
        )

    try:
        parsed = _parse_json_strict(raw_text)
    except (json.JSONDecodeError, ValueError) as exc:
        return (
            {
                "valid": False,
                "path": str(target_path),
                "errors": [f"corrupt JSON: {exc}"],
                "integrity_sha256": None,
                "expected_sha256": None,
                "schema_version": None,
                "mode": None,
                "overall_status": None,
                "selected_bundles": None,
            },
            1,
        )

    report, exit_code = verify_json_summary(parsed)
    report["path"] = str(target_path)
    return report, exit_code


# ---------------------------------------------------------------------------
# Read-Only Git Introspection & Offline Subprocess Executor
# ---------------------------------------------------------------------------


def detect_checked_out_branch(repo_root: Path) -> Optional[str]:
    """Read current git branch strictly read-only (never mutates worktree)."""
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    branch = proc.stdout.strip()
    if not branch or branch == "HEAD":
        return None
    return branch


def _resolve_exec_argv(argv: Sequence[str]) -> List[str]:
    resolved = list(argv)
    if resolved and resolved[0] == "python3":
        resolved[0] = sys.executable
    return resolved


def default_command_runner(
    argv: Sequence[str],
    cwd: Path,
    timeout_seconds: int = DEFAULT_CHECK_TIMEOUT_SECONDS,
) -> Tuple[int, Optional[str]]:
    """Run an allowlisted offline command without shell; return (returncode, failure_reason)."""
    norm_argv = _validate_command_argv(argv, scope_label="runtime")
    raw_depth = os.environ.get(_RECURSION_ENV_VAR, "0")
    try:
        depth = int(raw_depth or "0")
    except ValueError:
        return 1, "invalid_recursion_depth"
    if depth < 0 or depth >= MAX_RECURSION_DEPTH:
        return 1, "recursion_depth_exceeded"

    stripped_env_keys = frozenset(
        {
            "no_proxy",
            "node_options",
            "pythonstartup",
            "git_ssh",
            "git_ssh_command",
            "pip_index_url",
            "pip_extra_index_url",
            "npm_config_registry",
        }
    )
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.lower().endswith("_proxy") and k.lower() not in stripped_env_keys
    }
    env[_RECURSION_ENV_VAR] = str(depth + 1)
    env["GOALWORLD_OFFLINE"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["NO_COLOR"] = "1"

    exec_argv = _resolve_exec_argv(norm_argv)
    try:
        proc = subprocess.run(
            exec_argv,
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except FileNotFoundError:
        return 127, f"executable_not_found:{argv[0]}"
    except subprocess.TimeoutExpired:
        return 124, f"timeout_after_{timeout_seconds}s"
    except OSError as exc:
        return 1, f"os_error:{exc.errno or 'unknown'}"

    if proc.returncode == 0:
        return 0, None
    return int(proc.returncode), f"exit_code={proc.returncode}"


# ---------------------------------------------------------------------------
# Runner Core
# ---------------------------------------------------------------------------


CommandRunner = Callable[[Sequence[str], Path, int], Tuple[int, Optional[str]]]


def run_verification(
    *,
    dry_run: bool = False,
    branch: Optional[str] = None,
    strict: bool = False,
    repo_root: Path = REPO_ROOT,
    matrix: Sequence[Mapping[str, Any]] = CANONICAL_VERIFICATION_MATRIX,
    require_canonical_four: bool = True,
    checked_out_branch: Optional[str] = None,
    command_runner: Optional[CommandRunner] = None,
    timeout_seconds: int = DEFAULT_CHECK_TIMEOUT_SECONDS,
) -> Tuple[Dict[str, Any], int]:
    """Validate matrix and optionally execute offline bundle checks.

    Returns ``(result_dict, exit_code)`` where ``result_dict`` is fully
    deterministic and carries ``schema_version``, ``bundles``,
    ``overall_status``, and ``integrity_sha256``.
    """
    normalized_matrix = validate_verification_matrix(
        matrix,
        require_canonical_four=require_canonical_four,
    )
    branch_map = {item["branch"]: item for item in normalized_matrix}

    selected_bundles: List[Dict[str, Any]]
    if branch is not None:
        validate_branch_name(branch, label="--branch")
        if branch not in branch_map:
            known = ", ".join(b["branch"] for b in normalized_matrix)
            raise ValueError(f"Unknown bundle branch {branch!r}. Known branches: {known}")
        selected_bundles = [branch_map[branch]]
    else:
        selected_bundles = list(normalized_matrix)

    active_branch = (
        checked_out_branch
        if checked_out_branch is not None
        else (None if dry_run else detect_checked_out_branch(repo_root))
    )
    runner = command_runner or default_command_runner

    bundle_reports: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    checks_total = 0
    checks_passed = 0
    checks_failed = 0
    checks_skipped = 0
    checks_dry_run = 0

    for bundle in selected_bundles:
        b_branch = bundle["branch"]
        is_checked_out = active_branch == b_branch
        check_reports: List[Dict[str, Any]] = []
        bundle_failed = 0
        bundle_skipped = 0
        bundle_passed = 0
        bundle_dry_run = 0

        if not dry_run and not is_checked_out:
            warnings.append(
                {
                    "code": "BUNDLE-BRANCH-NOT-CHECKED-OUT",
                    "branch": b_branch,
                    "message": (
                        f"Bundle branch '{b_branch}' is not currently checked out "
                        f"(active={active_branch or 'unknown'}); skipped without mutating git worktree."
                    ),
                }
            )

        for check in bundle["checks"]:
            checks_total += 1
            if dry_run:
                checks_dry_run += 1
                bundle_dry_run += 1
                check_reports.append(
                    {
                        "id": check["id"],
                        "label": check["label"],
                        "scope": check["scope"],
                        "argv": list(check["argv"]),
                        "command": check["command"],
                        "required": check["required"],
                        "status": "dry_run",
                        "returncode": None,
                        "reason": None,
                    }
                )
                continue

            if not is_checked_out:
                checks_skipped += 1
                bundle_skipped += 1
                check_reports.append(
                    {
                        "id": check["id"],
                        "label": check["label"],
                        "scope": check["scope"],
                        "argv": list(check["argv"]),
                        "command": check["command"],
                        "required": check["required"],
                        "status": "skipped",
                        "returncode": None,
                        "reason": "branch_not_checked_out",
                    }
                )
                continue

            rc, failure_reason = runner(check["argv"], repo_root, timeout_seconds)
            if rc == 0:
                checks_passed += 1
                bundle_passed += 1
                check_reports.append(
                    {
                        "id": check["id"],
                        "label": check["label"],
                        "scope": check["scope"],
                        "argv": list(check["argv"]),
                        "command": check["command"],
                        "required": check["required"],
                        "status": "pass",
                        "returncode": 0,
                        "reason": None,
                    }
                )
            else:
                checks_failed += 1
                bundle_failed += 1
                check_reports.append(
                    {
                        "id": check["id"],
                        "label": check["label"],
                        "scope": check["scope"],
                        "argv": list(check["argv"]),
                        "command": check["command"],
                        "required": check["required"],
                        "status": "fail",
                        "returncode": int(rc),
                        "reason": failure_reason or f"exit_code={rc}",
                    }
                )

        if dry_run:
            bundle_status = "DRY_RUN_VALID"
        elif bundle_failed > 0:
            bundle_status = "FAIL"
        elif bundle_skipped > 0:
            bundle_status = "SKIPPED"
        else:
            bundle_status = "PASS"

        bundle_reports.append(
            {
                "bundle_id": bundle["bundle_id"],
                "branch": b_branch,
                "merge_order": bundle["merge_order"],
                "domain": bundle["domain"],
                "verified_head_sha": bundle["verified_head_sha"],
                "label": bundle["label"],
                "checked_out": None if dry_run else is_checked_out,
                "status": bundle_status,
                "counts": {
                    "total": len(check_reports),
                    "passed": bundle_passed,
                    "failed": bundle_failed,
                    "skipped": bundle_skipped,
                    "dry_run": bundle_dry_run,
                },
                "checks": check_reports,
            }
        )

    warnings_count = len(warnings)
    if checks_failed > 0:
        overall_status = "FAIL"
        exit_code = 1
    elif warnings_count > 0:
        overall_status = "FAIL" if strict else "WARN"
        exit_code = 1 if strict else 0
    else:
        overall_status = "PASS"
        exit_code = 0

    normalized_payload: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "digest_algorithm": "sha256",
        "mode": "dry-run" if dry_run else "execute",
        "strict": bool(strict),
        "target_branch": branch,
        "checked_out_branch": active_branch,
        "overall_status": overall_status,
        "summary": {
            "total_matrix_bundles": len(normalized_matrix),
            "selected_bundles": len(bundle_reports),
            "checks_total": checks_total,
            "checks_passed": checks_passed,
            "checks_failed": checks_failed,
            "checks_skipped": checks_skipped,
            "checks_dry_run": checks_dry_run,
            "warnings_count": warnings_count,
            "exit_code": exit_code,
        },
        "warnings": warnings,
        "bundles": bundle_reports,
    }

    integrity_sha256 = compute_integrity_sha256(normalized_payload)
    result = dict(normalized_payload)
    result["integrity_sha256"] = integrity_sha256
    return result, exit_code


# ---------------------------------------------------------------------------
# CLI Entry Point
# ---------------------------------------------------------------------------


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="verify_all_bundles.py",
        description=(
            "Offline PR-bundle verification runner for all 4 consolidated PR bundles "
            "(Python 3 stdlib only, zero external network calls, zero destructive git ops, "
            "O_NOFOLLOW + atomic temp+replace --out-json)."
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate verification matrix schema, branch names, and command specs without executing checks or mutating git.",
    )
    parser.add_argument(
        "--branch",
        default=None,
        help="Run (or dry-run) checks only for the specified canonical bundle branch.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Return non-zero exit code (1) on any failed check or warning.",
    )
    parser.add_argument(
        "--out-json",
        default=None,
        help="Write deterministic JSON summary to path (refuses symlinks and parent symlink escapes; atomic write).",
    )
    parser.add_argument(
        "--verify-json",
        default=None,
        help=(
            "Verify a previously emitted verification JSON summary (refuses symlinks, "
            "validates required fields, and checks integrity_sha256 via hmac.compare_digest; "
            "exit 0 if valid, exit 1 if tampered/corrupt)."
        ),
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_CHECK_TIMEOUT_SECONDS,
        help=f"Per-check subprocess timeout in seconds (default: {DEFAULT_CHECK_TIMEOUT_SECONDS}).",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_arg_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    if args.verify_json is not None:
        if not args.verify_json.strip():
            sys.stderr.write("[verify_all_bundles] ERROR: --verify-json path must not be empty\n")
            return 2
        if args.out_json is not None or args.dry_run or args.branch is not None:
            sys.stderr.write(
                "[verify_all_bundles] ERROR: --verify-json cannot be combined with --dry-run, --branch, or --out-json\n"
            )
            return 2

        verify_raw = args.verify_json
        try:
            report, verify_rc = verify_json_file(verify_raw)
        except (OSError, ValueError) as exc:
            sys.stderr.write(f"[verify_all_bundles] ERROR: {exc}\n")
            return 2

        if verify_rc == 0:
            sys.stdout.write(
                f"[verify_all_bundles] VERIFY_OK — path={verify_raw} "
                f"schema_version={report['schema_version']} mode={report['mode']} "
                f"overall_status={report['overall_status']} "
                f"bundles={report['selected_bundles']} "
                f"integrity_sha256={report['integrity_sha256']}\n"
            )
            return 0

        for err in report["errors"]:
            sys.stderr.write(f"[verify_all_bundles] VERIFY_FAIL: {err}\n")
        return 1

    if args.timeout < 1 or args.timeout > 3600:
        sys.stderr.write("[verify_all_bundles] ERROR: --timeout must be between 1 and 3600 seconds\n")
        return 2

    out_json_raw: Optional[str] = None
    if args.out_json is not None:
        if not args.out_json.strip():
            sys.stderr.write("[verify_all_bundles] ERROR: --out-json path must not be empty\n")
            return 2
        out_json_raw = args.out_json
        try:
            assert_no_symlink_in_target_or_parent(out_json_raw, "--out-json")
        except ValueError as exc:
            sys.stderr.write(f"[verify_all_bundles] ERROR: {exc}\n")
            return 2

    try:
        result, exit_code = run_verification(
            dry_run=args.dry_run,
            branch=args.branch,
            strict=args.strict,
            timeout_seconds=args.timeout,
        )
    except ValueError as exc:
        sys.stderr.write(f"[verify_all_bundles] ERROR: {exc}\n")
        return 2

    json_text = (
        json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"
    )
    if out_json_raw is not None:
        try:
            safe_atomic_write_text(out_json_raw, json_text, "--out-json")
        except (OSError, ValueError) as exc:
            sys.stderr.write(f"[verify_all_bundles] ERROR: {exc}\n")
            return 2

    summary = result["summary"]
    sys.stdout.write(
        f"[verify_all_bundles] {result['overall_status']} — mode={result['mode']} "
        f"bundles={summary['selected_bundles']}/{summary['total_matrix_bundles']} "
        f"checks={summary['checks_total']} pass={summary['checks_passed']} "
        f"fail={summary['checks_failed']} skip={summary['checks_skipped']} "
        f"dry_run={summary['checks_dry_run']} warn={summary['warnings_count']} "
        f"integrity_sha256={result['integrity_sha256']}\n"
    )
    if result["warnings"]:
        for warn in result["warnings"]:
            sys.stderr.write(
                f"[verify_all_bundles] WARN [{warn['code']}]: {warn['message']}\n"
            )
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
