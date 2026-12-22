#!/usr/bin/env python3
"""Peer-Mesh Autonomous QA Relay & Sunday 15-Minute Decision Packet Compiler.

Offline, zero-dependency Python 3 standard-library CLI implementing GoalWorld's
peer-review QA relay:
  1. Scans Markdown artifacts with YAML frontmatter containing ``review: pending``
     (or ``REVIEW: pending``).
  2. Enforces non-author peer routing (``reviewer != author``; rejects self-review
     cleanly and auto-routes unassigned artifacts to an eligible non-author peer).
  3. Runs deterministic preflight checks:
       - Secret/token pattern detection & redaction (all domains)
       - Canon v7.1 forbidden drift & brand-separation checks via
         ``canon/v7.1/canon_facts.json`` when ``domain=literary``
       - Film Pipeline ``Made with AI`` & zero-AI-voice checks when ``domain=film``
       - Solana Devnet / no-investment / no-mainnet checks when ``domain=goalchain``
       - Consolidated PR bundle strict gate catalog validation via
         ``CONSOLIDATED_BUNDLE_GATES`` and optional ``--bundle-status`` JSON
     Blocks ``REVIEW: approved`` whenever preflight, peer-routing, or bundle gates fail.
  4. Compiles a concise 1-page "Sunday 15-Minute Decision Packet" Markdown report
     strictly capped at <= 5 binary A/B items requiring Nico's human gate,
     sorted by priority & impact, with overflow explicitly queued.
  5. Redacts any accidental secret/token patterns before logging or writing outputs.

Exit codes:
  0 — Clean run (including graceful empty inbox) with 0 blocking failures
      (and 0 warnings under ``--strict``).
  1 — Blocking QA/routing/preflight failure detected (or warnings under ``--strict``).
  2 — CLI usage, invalid argument, or unreadable/missing path error.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


# ---------------------------------------------------------------------------
# Constants & Routing Policy
# ---------------------------------------------------------------------------

SCHEMA_VERSION = "1.2.0"
MAX_DECISION_ITEMS_HARD_CAP = 5
TIME_BUDGET_MINUTES = 15
MINUTES_PER_ITEM = 3
MAX_ARTIFACT_BYTES = 2 * 1024 * 1024  # 2 MiB DoS safety cap per Markdown artifact
MAX_FRONTMATTER_PEEK_BYTES = 64 * 1024  # 64 KiB header peek for oversized non-pending skip
MAX_CANON_BYTES = 5 * 1024 * 1024  # 5 MiB safety cap for canon JSON
MAX_BUNDLE_STATUS_BYTES = 1 * 1024 * 1024  # 1 MiB safety cap for --bundle-status JSON
GIT_TIMEOUT_SECONDS = 5
MAX_GIT_OUTPUT_CHARS = 512

PACKET_FILENAME = "SUNDAY_DECISION_PACKET.md"
REPORT_FILENAME = "peer_qa_relay_report.json"

REPO_IGNORED_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "__pycache__",
        "_archive",
        "archive",
        "build",
        "dist",
        "exp",
        "hermes_tests",
        "node_modules",
        "Talks",
        "target",
        "venv",
        "venv_parser",
    }
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CANON_PATH = REPO_ROOT / "canon" / "v7.1" / "canon_facts.json"

# Canonical agent identity aliases for non-author enforcement
AGENT_ALIASES: Dict[str, str] = {
    "grok": "grokbot",
    "grok-bot": "grokbot",
    "grokbot": "grokbot",
    "hermes": "hermes",
    "hermes-principal": "hermes",
    "hermes-vps": "hermes",
    "hermes-racknerd": "hermes-racknerd",
    "hermes-shark": "hermes-shark",
    "muse": "muse",
    "director-neural": "director-neural",
    "director": "director-neural",
    "voz": "voz",
    "hook": "hook",
    "obra": "obra",
    "crecimiento-x": "crecimiento-x",
    "investigacion": "investigacion",
    "estado": "estado",
    "nico": "nico",
}

# Deterministic fallback peer pools by domain (ordered by preference)
DOMAIN_PEER_POOLS: Dict[str, Tuple[str, ...]] = {
    "literary": ("voz", "muse", "grokbot", "hermes"),
    "film": ("director-neural", "voz", "hermes", "grokbot"),
    "goalchain": ("hermes", "grokbot", "muse"),
    "social": ("voz", "grokbot", "muse", "hermes"),
    "ops": ("grokbot", "hermes", "muse"),
    "general": ("grokbot", "hermes", "muse"),
}

DOMAIN_ALIASES: Dict[str, str] = {
    "literary": "literary",
    "book": "literary",
    "novel": "literary",
    "tnw": "literary",
    "fractured-code": "literary",
    "fractured_code": "literary",
    "universe": "literary",
    "reader": "literary",
    "press": "literary",
    "dossier": "literary",
    "goalchain": "goalchain",
    "goalchain_play": "goalchain",
    "goalchain-play": "goalchain",
    "play": "goalchain",
    "matchday": "goalchain",
    "devnet": "goalchain",
    "webapp": "goalchain",
    "film": "film",
    "cinema": "film",
    "video": "film",
    "reels": "film",
    "social": "social",
    "hooks": "social",
    "x": "social",
    "ops": "ops",
    "infra": "ops",
    "mesh": "ops",
    "general": "general",
}

PRIORITY_MAP: Dict[str, Tuple[str, int]] = {
    "p0": ("P0", 0),
    "critical": ("P0", 0),
    "blocker": ("P0", 0),
    "urgent": ("P0", 0),
    "0": ("P0", 0),
    "p1": ("P1", 1),
    "high": ("P1", 1),
    "1": ("P1", 1),
    "p2": ("P2", 2),
    "medium": ("P2", 2),
    "normal": ("P2", 2),
    "2": ("P2", 2),
    "p3": ("P3", 3),
    "low": ("P3", 3),
    "3": ("P3", 3),
}

IMPACT_WORDS: Dict[str, int] = {
    "critical": 10,
    "very-high": 9,
    "very_high": 9,
    "high": 8,
    "medium": 5,
    "moderate": 5,
    "normal": 5,
    "low": 3,
    "minimal": 1,
}

# ---------------------------------------------------------------------------
# Consolidated PR Bundle Strict Gate Registry (2026-12-22 Wave)
# ---------------------------------------------------------------------------

CONSOLIDATED_BUNDLE_ORDER: Tuple[str, ...] = (
    "goalworld-site",
    "film-pipeline",
    "goalchain-devnet",
)

CONSOLIDATED_BUNDLE_GATES: Dict[str, Dict[str, Any]] = {
    "goalworld-site": {
        "bundle_id": "goalworld-site",
        "branch": "feat/agy-bundle-goalworld-site-20261222",
        "label": "GoalWorld Site & Living Canon (EN/ES)",
        "domain": "literary",
        "owner_role": "obra",
        "default_reviewer": "voz",
        "priority": "P0",
        "impact": 10,
        "required_gates": (
            {
                "id": "es/book",
                "command": "goalworld_site/src/pages/es-book.html",
                "description": "Wave-2 Spanish /es/book surface with hreflang, WCAG 3.1.2 & Living Canon scan",
            },
            {
                "id": "es/universe",
                "command": "goalworld_site/src/pages/es-universe.html",
                "description": "Wave-2 Spanish /es/universe Canon v7.1 Atlas with hreflang & WCAG 3.1.2",
            },
            {
                "id": "living_canon_compiler.py --strict",
                "command": "python3 goalworld_site/tools/living_canon_compiler.py --strict",
                "description": "Canon v7.1 strict drift & literary/crypto brand-separation compiler",
            },
            {
                "id": "studio_pulse_gate.py --strict",
                "command": "python3 goalworld_site/tools/studio_pulse_gate.py --strict",
                "description": "Strict Studio Pulse readiness & Canon disclosure gate",
            },
            {
                "id": "site_ci_runner.py --strict",
                "command": "python3 goalworld_site/tools/site_ci_runner.py --strict",
                "description": "Unified GoalWorld site build & strict CI verification suite",
            },
        ),
        "policy_invariants": (
            "Canon v7.1 locked facts (15 chapters + epilogue, $0.99/$3.99, 2027, Neo-Citania)",
            "ES surfaces verified (es/book, es/universe)",
            "Strict literary/crypto brand separation (zero Solana/GoalChain on literary surfaces)",
        ),
        "required_policies": ("canon_v71", "es_surfaces", "brand_separation"),
    },
    "film-pipeline": {
        "bundle_id": "film-pipeline",
        "branch": "feat/agy-bundle-film-pipeline-20261222",
        "label": "The Neural Wars Film Pipeline & Pre-QC",
        "domain": "film",
        "owner_role": "director-neural",
        "default_reviewer": "voz",
        "priority": "P0",
        "impact": 10,
        "required_gates": (
            {
                "id": "preqc review-sheet",
                "command": "python3 tools/neural_wars_pipeline/visual_drift_preqc.py review-sheet",
                "description": "Visual-drift Pre-QC HTML review board with palette swatches, lineage & XSS/symlink guards",
            },
        ),
        "policy_invariants": (
            "preqc review-sheet visual QC board verified",
            "Explicit 'Made with AI' disclosure on all AI video artifacts",
            "Zero synthetic AI voices (Nico's voice or captions-only)",
        ),
        "required_policies": ("preqc_review_sheet", "made_with_ai", "zero_ai_voice"),
    },
    "goalchain-devnet": {
        "bundle_id": "goalchain-devnet",
        "branch": "feat/agy-bundle-goalchain-devnet-20261222",
        "label": "GoalChain Play Devnet Sandbox & Arcade",
        "domain": "goalchain",
        "owner_role": "hermes",
        "default_reviewer": "grokbot",
        "priority": "P0",
        "impact": 10,
        "required_gates": (
            {
                "id": "goalchain_arcade_e2e_smoke.mjs --strict",
                "command": "node scripts/goalchain_arcade_e2e_smoke.mjs --strict",
                "description": "Unified offline Devnet Arcade E2E smoke harness (--strict)",
            },
        ),
        "policy_invariants": (
            "Solana Devnet / Localnet sandbox only (zero mainnet RPC/deploy/SOL)",
            "goalchain_arcade_e2e_smoke.mjs --strict passing",
            "Zero investment, presale, revenue-share, yield, or P2E language",
        ),
        "required_policies": ("devnet_only", "arcade_e2e_smoke", "zero_investment_language"),
    },
}

BUNDLE_BRANCH_TO_ID: Dict[str, str] = {}
for _bid in CONSOLIDATED_BUNDLE_ORDER:
    _bcfg = CONSOLIDATED_BUNDLE_GATES[_bid]
    BUNDLE_BRANCH_TO_ID[_bid] = _bid
    BUNDLE_BRANCH_TO_ID[_bcfg["branch"].lower()] = _bid

_MADE_WITH_AI_RE = re.compile(r"\b(?:Made\s+with\s+AI|Hecho\s+con\s+IA)\b", re.IGNORECASE)
_DEFAULT_AI_VOICE_PATTERN = (
    r"\b(?:AI\s+voices?|AI\s+voiceover|synthetic\s+voices?|voice\s+clon(?:e|ing)|"
    r"ElevenLabs|TTS\s+(?:narration|voice)|AI\s+narration)\b"
)

# ---------------------------------------------------------------------------
# Secret Detection & Redaction Engine
# ---------------------------------------------------------------------------

_PLACEHOLDER_TOKEN_RE = re.compile(
    r"^(?:REDACTED(?::[A-Z0-9_]+)?|YOUR_[A-Z0-9_]+|EXAMPLE[A-Z0-9_-]*|"
    r"CHANGEME|REPLACE_ME|DUMMY|PLACEHOLDER|NONE|NULL|TRUE|FALSE|"
    r"\*+|x{6,}|X{6,}|<[^>]+>|\$\{[^}]+\}|\{\{[^}]+\}\})$",
    re.IGNORECASE,
)

_EXACT_REDACTED_TAG_RE = re.compile(r"^\[REDACTED:[A-Z0-9_]+\]$")
_INVISIBLE_CHARS_RE = re.compile(r"[\u200b-\u200f\u2060\ufeff\u00ad]")
_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[@-Z\\-_]")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_PERCENT_ENC_RE = re.compile(r"%[0-9A-Fa-f]{2}")

# Each rule: (kind, regex, group_to_redact_or_0_for_full_match)
_SECRET_RULES: Tuple[Tuple[str, re.Pattern[str], int], ...] = (
    (
        "PRIVATE_KEY",
        re.compile(
            r"-----BEGIN [A-Z0-9 -]*(?:PRIVATE|SECRET) KEY(?: BLOCK)?-----"
            r"[\s\S]*?"
            r"-----END [A-Z0-9 -]*(?:PRIVATE|SECRET) KEY(?: BLOCK)?-----"
        ),
        0,
    ),
    (
        "PRIVATE_KEY_HEADER",
        re.compile(
            r"-----BEGIN [A-Z0-9 -]*(?:PRIVATE|SECRET) KEY(?: BLOCK)?-----"
            r"(?:(?:\\r?\\n|\r?\n){1,2}[ \t]*(?:(?:Proc-Type|DEK-Info|Version|Comment|Hash|Charset)\s*:[^\r\n]*|[A-Za-z0-9+/=]{16,}))*"
        ),
        0,
    ),
    (
        "AGE_SECRET_KEY",
        re.compile(r"\bAGE-SECRET-KEY-1[0-9A-Z]{40,}\b"),
        0,
    ),
    (
        "GITHUB_TOKEN",
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"),
        0,
    ),
    (
        "OPENAI_OR_API_SK",
        re.compile(r"\bsk-(?:proj-|live-|test-|ant-[A-Za-z0-9]+-)?[A-Za-z0-9_-]{20,}\b"),
        0,
    ),
    (
        "XAI_KEY",
        re.compile(r"\bxai-[A-Za-z0-9_-]{20,}\b"),
        0,
    ),
    (
        "AWS_ACCESS_KEY",
        re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
        0,
    ),
    (
        "GOOGLE_API_KEY",
        re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
        0,
    ),
    (
        "SLACK_TOKEN",
        re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b"),
        0,
    ),
    (
        "DISCORD_TOKEN",
        re.compile(r"\b[MN][A-Za-z0-9]{23,28}\.[A-Za-z0-9_-]{6}\.[A-Za-z0-9_-]{27,}\b"),
        0,
    ),
    (
        "TELEGRAM_BOT_TOKEN",
        re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b"),
        0,
    ),
    (
        "JWT_TOKEN",
        re.compile(
            r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}=*(?![A-Za-z0-9_-])"
        ),
        0,
    ),
    (
        "BEARER_TOKEN",
        re.compile(r"(?i)\bBearer[ \t]+([A-Za-z0-9._~+/=-]{16,})(?=$|[\s\"'`,;}\]])"),
        1,
    ),
    (
        "AUTHORIZATION_HEADER",
        re.compile(
            r"(?i)(?:(?<=^)|(?<=[\s\"'{\[,]))(?:Proxy-)?Authorization[\"']?\s*:\s*[\"']?"
            r"(?:(?:Basic|Bearer|Token|Bot|ApiKey|Api-Key|Digest|OAuth|AWS4-HMAC-SHA256|"
            r"Negotiate|HOBA|Mutual|MAC)[ \t]+([^\r\n\"']{8,})|([A-Za-z0-9._~+/=-]{16,})(?=$|[\s\"'`,;}\]]))"
        ),
        1,
    ),
    (
        "COOKIE_HEADER",
        re.compile(
            r"(?i)(?:(?<=^)|(?<=[\s\"'{\[,]))(?:Set-)?Cookie[\"']?\s*:\s*[\"']?"
            r"([^\r\n\"']*=[^\r\n\"']{4,})[\"']?"
        ),
        1,
    ),
    (
        "X_API_KEY_HEADER",
        re.compile(
            r"(?i)\b(?:x[-_](?:api|auth|access|session|csrf|amz-security|functions|"
            r"goog-api|secret|client|master)[-_](?:key|token|secret))[\"']?\s*[:=]\s*[\"']?"
            r"([A-Za-z0-9._~+/=@!$%^&*?-]{8,})(?=$|[\s\"'`,;}\]])"
        ),
        1,
    ),
    (
        "URL_CREDENTIALS",
        re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]{1,20}://[^/\s:@\"'<>]+:)([^/\s@\"'<>]{4,})(@[^\s\"'<>]+)"),
        2,
    ),
    (
        "CREDENTIAL_ASSIGNMENT",
        re.compile(
            r"(?i)(?<![A-Za-z0-9])(?:api[_-]?key|api[_-]?secret|access[_-]?token|auth[_-]?token|"
            r"secret[_-]?key|private[_-]?key|client[_-]?secret|webhook[_-]?secret|"
            r"password|passwd|db[_-]?pass(?:word)?|jwt[_-]?secret|bot[_-]?token|"
            r"bearer[_-]?token|signing[_-]?secret|github[_-]?token|gh[_-]?token|npm[_-]?token|"
            r"session[_-]?secret|session[_-]?token|refresh[_-]?token|deploy[_-]?token|"
            r"secret[_-]?access[_-]?key|access[_-]?key|master[_-]?key|signing[_-]?key|"
            r"encryption[_-]?key)[\"']?\s*[:=]\s*[\"']?"
            r"([A-Za-z0-9._~+/=@!$%^&*?-]{12,})[\"']?"
        ),
        1,
    ),
    (
        "URL_QUERY_SECRET",
        re.compile(
            r"(?i)[?&](?:api[_-]?key|apikey|x[-_]api[-_]key|access[_-]?token|access[_-]?key|"
            r"auth[_-]?token|auth|token|private[_-]?token|refresh[_-]?token|client[_-]?secret|"
            r"secret|password|passwd|pwd|sig|signature|session[_-]?id|key)=([^&\s#\"'<>]{10,})"
        ),
        1,
    ),
)

# Built-in fallback GoalChain rules (merged with canon_facts.json when available)
_DEFAULT_GOALCHAIN_NEGATION = (
    r"(?:never|not|no|nor|nothing|without|zero)\b[^,;:.!?\n—–|()]{0,45}$"
)
_NON_NEGATING_IDIOM_RE = re.compile(
    r"(?i)\b(?:not\s+(?:only|just|merely|a\s+drill)|never\s+miss|no\s+longer)\b"
)
_CLAUSE_BREAKER_RE = re.compile(
    r"(?i)(?:—|–|--|->|\||\(|\)|\b(?:but|however|yet|still|also|instead)\b)"
)
_DEFAULT_GOALCHAIN_RULES: Tuple[Dict[str, str], ...] = (
    {
        "id": "play-investment",
        "pattern": r"\binvest(?:ment|ors?|ing)?\b",
        "reason": "Investment language forbidden on GoalChain Play surfaces",
    },
    {
        "id": "play-presale",
        "pattern": r"\bpre-?sale\b|\bpreventa\b",
        "reason": "Presale language forbidden on GoalChain Play surfaces",
    },
    {
        "id": "play-mainnet-sol",
        "pattern": r"\bmainnet[- ]?SOL\b|\breal\s+SOL\b|\bSOL\s+mainnet\b",
        "reason": "Mainnet-SOL language forbidden on GoalChain Play surfaces (Devnet only)",
    },
    {
        "id": "play-revenue-share",
        "pattern": r"\brevenue[- ]share\b|\bprofit[- ]share\b|\bUSDC\s+royalties\b",
        "reason": "Revenue-share language forbidden on GoalChain Play surfaces",
    },
    {
        "id": "play-buyback",
        "pattern": r"\bbuybacks?\b|\bburn\s+mechanism\b|\binfinity\s+burn\b",
        "reason": "Buyback/burn-mechanism language forbidden on GoalChain Play surfaces",
    },
    {
        "id": "play-p2e",
        "pattern": r"\bplay[- ]to[- ]earn\b|\bP2E\b",
        "reason": "Play-to-earn language forbidden on GoalChain Play surfaces",
    },
    {
        "id": "play-yield",
        "pattern": r"\byield\b|\bAPY\b|\bAPR\b",
        "reason": "Yield/APY/APR financial language forbidden on GoalChain Play surfaces",
    },
)

_EXTRA_GOALCHAIN_DEVNET_RULES: Tuple[Dict[str, str], ...] = (
    {
        "id": "goalchain-mainnet-rpc",
        "pattern": r"api\.mainnet-beta\.solana\.com|\bmainnet-beta\b|\bcluster\s*[:=]\s*[\"']?mainnet\b",
        "reason": "Mainnet RPC/cluster target forbidden; GoalChain is strictly Solana Devnet/Localnet",
    },
    {
        "id": "goalchain-mainnet-deploy",
        "pattern": r"\b(?:deploy(?:ing|ed)?|launch(?:ing|ed)?|migrat(?:e|ing)|switch(?:ing)?|live)\b[^.!?\n]{0,40}\bmainnet\b|\bmainnet\b[^.!?\n]{0,30}\b(?:deploy|launch|live|production|treasury|funds)\b",
        "reason": "Mainnet deployment/treasury action forbidden; GoalChain is strictly Solana Devnet/Localnet",
    },
    {
        "id": "goalchain-financial-return",
        "pattern": r"\b(?:guaranteed\s+returns?|passive\s+income|financial\s+returns?|real[- ]money\s+(?:prizes?|payouts?|rewards?)|cash[- ]out)\b",
        "reason": "Financial-return / real-money payout language forbidden on GoalChain Devnet sandbox",
    },
)

_SOLANA_MENTION_RE = re.compile(
    r"\b(?:Solana|on-?chain|Anchor|PDA|SPL|wallet|RPC|devnet|localnet|program\s+id)\b",
    re.IGNORECASE,
)
_DEVNET_EXPLICIT_RE = re.compile(r"\b(?:devnet|localnet|sandbox)\b", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------


@dataclass
class Finding:
    rule_id: str
    severity: str  # "BLOCK" | "WARN"
    category: str  # "routing" | "secret" | "canon" | "goalchain" | "packet"
    message: str
    line: Optional[int] = None
    snippet: str = ""


@dataclass
class ArtifactEvaluation:
    artifact_id: str
    path: str
    title: str
    domain: str
    review_status: str
    author: str
    author_normalized: str
    requested_reviewers: List[str]
    assigned_reviewer: Optional[str]
    routing_status: str  # routed | auto_routed | rejected_self_review | rejected_missing_author | bundle_escalation
    preflight_passed: bool
    approval_allowed: bool
    review_verdict: str
    recommended_review_state: str
    priority_label: str
    priority_rank: int
    impact_score: int
    date: str
    human_gate: bool
    decision_question: str
    option_a: str
    option_b: str
    recommended_option: str
    summary: str
    secrets_redacted_count: int = 0
    bundle_id: Optional[str] = None
    bundle_branch: Optional[str] = None
    findings: List[Finding] = field(default_factory=list)

    @property
    def blocking_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "BLOCK")

    @property
    def warning_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "WARN")


# ---------------------------------------------------------------------------
# Secret Redaction Helpers
# ---------------------------------------------------------------------------


def _line_number_at(text: str, offset: int) -> int:
    return text.count("\n", 0, max(0, offset)) + 1


def _snippet_around(text: str, start: int, end: int, max_len: int = 96) -> str:
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    if line_end == -1:
        line_end = len(text)
    line = text[line_start:line_end].strip()
    if len(line) > max_len:
        line = line[: max_len - 3] + "..."
    return line


def redact_secrets(text: str) -> Tuple[str, List[Dict[str, Any]]]:
    """Detect and redact secret/token patterns in ``text``.

    Returns ``(redacted_text, detections)`` where every detection contains ONLY
    safe metadata (kind, line, redacted_snippet) and never the raw secret.
    """
    if not text:
        return text, []

    detections: List[Dict[str, Any]] = []
    recorded_hits: List[Tuple[str, int, str]] = []
    redacted = text

    for kind, pattern, group_idx in _SECRET_RULES:
        replacement_tag = f"[REDACTED:{kind}]"
        # Collect matches in current text, skipping already-redacted placeholders.
        matches = list(pattern.finditer(redacted))
        if not matches:
            continue

        spans_to_replace: List[Tuple[int, int, int]] = []
        for match in matches:
            target_group = group_idx
            if target_group > 0 and match.group(target_group) is None:
                target_group = next(
                    (idx for idx in range(1, len(match.groups()) + 1) if match.group(idx) is not None),
                    0,
                )
            span_start, span_end = match.span(target_group)
            if span_start < 0 or span_end <= span_start:
                continue
            matched_val = redacted[span_start:span_end]
            if not matched_val or _PLACEHOLDER_TOKEN_RE.match(matched_val.strip()):
                continue
            if "[REDACTED:" in matched_val:
                continue
            line_no = _line_number_at(redacted, span_start)
            spans_to_replace.append((span_start, span_end, line_no))

        if not spans_to_replace:
            continue

        # Replace from right to left to keep earlier offsets intact.
        parts: List[str] = []
        cursor = 0
        for span_start, span_end, _ in spans_to_replace:
            parts.append(redacted[cursor:span_start])
            parts.append(replacement_tag)
            cursor = span_end
        parts.append(redacted[cursor:])
        redacted = "".join(parts)

        for _, _, line_no in spans_to_replace:
            recorded_hits.append((kind, line_no, replacement_tag))

    # Build snippets ONLY after all secret rules have redacted the text so a second
    # secret on the same line can never leak or survive partial 100-char truncation.
    final_lines = redacted.splitlines()
    for kind, line_no, replacement_tag in recorded_hits:
        safe_line = (
            final_lines[line_no - 1].strip() if 1 <= line_no <= len(final_lines) else replacement_tag
        )
        if len(safe_line) > 100:
            safe_line = safe_line[:97] + "..."
        detections.append(
            {
                "kind": kind,
                "line": line_no,
                "snippet": safe_line,
            }
        )

    return redacted, detections


def redact_text_only(text: str) -> str:
    """Convenience helper returning only the secret-redacted string."""
    cleaned, _ = redact_secrets(text)
    return cleaned


def redact_structure(obj: Any, _depth: int = 0) -> Any:
    """Recursively redact any secret pattern across dicts, lists, and strings."""
    if _depth > 64:
        return "[REDACTED:MAX_DEPTH]"
    if isinstance(obj, str):
        return redact_text_only(obj)
    if isinstance(obj, list):
        return [redact_structure(item, _depth + 1) for item in obj]
    if isinstance(obj, tuple):
        return [redact_structure(item, _depth + 1) for item in obj]
    if isinstance(obj, dict):
        return {
            redact_text_only(str(k)) if isinstance(k, str) else k: redact_structure(v, _depth + 1)
            for k, v in obj.items()
        }
    return obj


def redact_and_collect_secrets(
    obj: Any, field_path: str = "", _depth: int = 0
) -> Tuple[Any, List[Dict[str, Any]]]:
    """Recursively redact secrets across arbitrary JSON structures while recording safe hit metadata."""
    if _depth > 64:
        return "[REDACTED:MAX_DEPTH]", []
    if isinstance(obj, str):
        cleaned, hits = redact_secrets(obj)
        for hit in hits:
            if field_path:
                hit["field"] = field_path
        return cleaned, hits
    if isinstance(obj, list):
        out_list: List[Any] = []
        all_hits: List[Dict[str, Any]] = []
        for idx, item in enumerate(obj):
            sub_path = f"{field_path}[{idx}]" if field_path else f"[{idx}]"
            cleaned_item, item_hits = redact_and_collect_secrets(item, sub_path, _depth + 1)
            out_list.append(cleaned_item)
            all_hits.extend(item_hits)
        return out_list, all_hits
    if isinstance(obj, tuple):
        out_list_t: List[Any] = []
        all_hits_t: List[Dict[str, Any]] = []
        for idx, item in enumerate(obj):
            sub_path = f"{field_path}[{idx}]" if field_path else f"[{idx}]"
            cleaned_item, item_hits = redact_and_collect_secrets(item, sub_path, _depth + 1)
            out_list_t.append(cleaned_item)
            all_hits_t.extend(item_hits)
        return out_list_t, all_hits_t
    if isinstance(obj, dict):
        out_dict: Dict[Any, Any] = {}
        all_hits_d: List[Dict[str, Any]] = []
        for k, v in obj.items():
            if isinstance(k, str):
                cleaned_k, k_hits = redact_secrets(k)
                for hit in k_hits:
                    hit["field"] = f"{field_path}.<key>" if field_path else "<key>"
                all_hits_d.extend(k_hits)
            else:
                cleaned_k = k
            sub_path = f"{field_path}.{cleaned_k}" if field_path else str(cleaned_k)
            cleaned_v, v_hits = redact_and_collect_secrets(v, sub_path, _depth + 1)
            out_dict[cleaned_k] = cleaned_v
            all_hits_d.extend(v_hits)
        return out_dict, all_hits_d
    return obj, []


# ---------------------------------------------------------------------------
# Minimal Stdlib YAML Frontmatter Parser
# ---------------------------------------------------------------------------


def _strip_yaml_comment(value: str) -> str:
    """Strip trailing inline ``# comment`` when outside quotes."""
    in_single = False
    in_double = False
    for idx, ch in enumerate(value):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if idx == 0 or value[idx - 1].isspace():
                return value[:idx].rstrip()
    return value.strip()


def _parse_yaml_scalar(raw: str) -> Any:
    val = _strip_yaml_comment(raw).strip()
    if not val:
        return ""
    if (val.startswith('"') and val.endswith('"') and len(val) >= 2) or (
        val.startswith("'") and val.endswith("'") and len(val) >= 2
    ):
        return val[1:-1]
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        return [_parse_yaml_scalar(part) for part in inner.split(",")]
    low = val.lower()
    if low in ("true", "yes"):
        return True
    if low in ("false", "no"):
        return False
    if low in ("null", "~"):
        return None
    if re.fullmatch(r"-?\d+", val):
        return int(val)
    return val


def parse_markdown_frontmatter(content: str) -> Tuple[Optional[Dict[str, Any]], str, int]:
    """Parse leading YAML frontmatter from Markdown text.

    Returns ``(frontmatter_dict_or_None, body_text, body_start_line_1indexed)``.
    Keys are normalized to lowercase while preserving original values.
    """
    if content.startswith("\ufeff"):
        content = content[1:]
    lines = content.splitlines()
    if not lines or lines[0].strip() != "---":
        return None, content, 1

    end_idx: Optional[int] = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() in ("---", "..."):
            end_idx = idx
            break

    if end_idx is None:
        return None, content, 1

    fm_lines = lines[1:end_idx]
    body = "\n".join(lines[end_idx + 1 :])
    body_start_line = end_idx + 2

    data: Dict[str, Any] = {}
    current_list_key: Optional[str] = None

    for raw_line in fm_lines:
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        # Block list item belonging to previous empty-value key
        if current_list_key is not None and re.match(r"^\s*-\s+", raw_line):
            item_raw = re.sub(r"^\s*-\s+", "", raw_line, count=1)
            data[current_list_key].append(_parse_yaml_scalar(item_raw))
            continue

        current_list_key = None
        match = re.match(r"^([A-Za-z0-9_.-]+)\s*:\s*(.*)$", stripped)
        if not match:
            continue

        key = match.group(1).strip().lower()
        val_raw = match.group(2).strip()
        if val_raw == "":
            data[key] = []
            current_list_key = key
        else:
            data[key] = _parse_yaml_scalar(val_raw)

    return data, body, body_start_line


# ---------------------------------------------------------------------------
# Identity, Domain & Priority Normalization
# ---------------------------------------------------------------------------


def normalize_agent_id(raw: Any) -> str:
    """Normalize an agent/author/reviewer handle for self-review comparisons."""
    if raw is None:
        return ""
    text = str(raw).strip()
    if not text:
        return ""
    # Strip trailing parenthetical qualifiers like "Hermes (VPS)" or "/ tnw"
    text = re.split(r"[/()]", text, maxsplit=1)[0].strip()
    slug = re.sub(r"[\s_]+", "-", text.lower()).strip("-")
    return AGENT_ALIASES.get(slug, slug)


def parse_reviewer_list(raw: Any) -> List[str]:
    """Parse ``reviewer`` / ``reviewers`` frontmatter into a list of raw names."""
    if raw is None:
        return []
    if isinstance(raw, list):
        items = [str(x).strip() for x in raw if str(x).strip()]
    else:
        text = str(raw).strip()
        if not text:
            return []
        items = [part.strip() for part in re.split(r"[|,]", text) if part.strip()]
    return items


def resolve_domain(fm: Dict[str, Any]) -> Tuple[str, Optional[Finding]]:
    """Resolve canonical domain from frontmatter ``domain`` or ``tags``."""
    raw_domain = fm.get("domain")
    if isinstance(raw_domain, str) and raw_domain.strip():
        key = raw_domain.strip().lower().replace(" ", "-")
        if key in DOMAIN_ALIASES:
            return DOMAIN_ALIASES[key], None
        return (
            "general",
            Finding(
                rule_id="FRONTMATTER-UNKNOWN-DOMAIN",
                severity="WARN",
                category="packet",
                message=f"Unrecognized domain '{raw_domain.strip()}'; defaulted to 'general' checks.",
            ),
        )

    tags_raw = fm.get("tags")
    tags: List[str] = []
    if isinstance(tags_raw, list):
        tags = [str(t).strip().lower() for t in tags_raw]
    elif isinstance(tags_raw, str):
        tags = [t.strip().lower() for t in re.split(r"[,|\s]+", tags_raw) if t.strip()]

    for tag in tags:
        if tag in DOMAIN_ALIASES:
            return DOMAIN_ALIASES[tag], None

    return "general", None


def parse_priority(raw: Any) -> Tuple[str, int]:
    if raw is None or raw == "":
        return "P2", 2
    key = str(raw).strip().lower()
    return PRIORITY_MAP.get(key, ("P2", 2))


def parse_impact(raw: Any) -> int:
    if raw is None or raw == "":
        return 5
    if isinstance(raw, int):
        return max(1, min(10, raw))
    text = str(raw).strip().lower()
    if re.fullmatch(r"\d+", text):
        return max(1, min(10, int(text)))
    return IMPACT_WORDS.get(text, 5)


def parse_bool_default(raw: Any, default: bool) -> bool:
    if raw is None or raw == "":
        return default
    if isinstance(raw, bool):
        return raw
    low = str(raw).strip().lower()
    if low in ("true", "yes", "1", "y", "on"):
        return True
    if low in ("false", "no", "0", "n", "off"):
        return False
    return default


# ---------------------------------------------------------------------------
# Non-Author Peer Routing
# ---------------------------------------------------------------------------


def route_peer_reviewer(
    author_raw: str,
    requested_reviewers: List[str],
    domain: str,
) -> Tuple[Optional[str], str, List[Finding]]:
    """Enforce non-author peer routing.

    Returns ``(assigned_reviewer, routing_status, findings)``.
    """
    findings: List[Finding] = []
    author_norm = normalize_agent_id(author_raw)

    if not author_norm:
        findings.append(
            Finding(
                rule_id="PEER-MISSING-AUTHOR",
                severity="BLOCK",
                category="routing",
                message="Missing `author` in frontmatter; cannot verify non-author peer routing.",
            )
        )
        return None, "rejected_missing_author", findings

    pool = DOMAIN_PEER_POOLS.get(domain, DOMAIN_PEER_POOLS["general"])
    fallback_peers = [p for p in pool if p != author_norm]
    if not fallback_peers:
        fallback_peers = [p for p in ("grokbot", "hermes", "muse") if p != author_norm]

    if requested_reviewers:
        normalized_reqs = [(raw, normalize_agent_id(raw)) for raw in requested_reviewers]
        non_author_reqs = [norm for _, norm in normalized_reqs if norm and norm != author_norm]

        # Reject self-review cleanly if reviewer explicitly matches author with no
        # other valid peer (or single-reviewer self-assignment).
        if not non_author_reqs:
            suggested = fallback_peers[0] if fallback_peers else "grokbot"
            findings.append(
                Finding(
                    rule_id="PEER-SELF-REVIEW",
                    severity="BLOCK",
                    category="routing",
                    message=(
                        f"Self-review rejected: author '{author_norm}' cannot review own artifact "
                        f"(requested reviewer matches author). Route to non-author peer '{suggested}'."
                    ),
                )
            )
            return None, "rejected_self_review", findings

        # Multi-candidate list contained author alongside valid peers: filter out author safely.
        return non_author_reqs[0], "routed", findings

    # No explicit reviewer -> deterministic non-author routing by domain.
    assigned = fallback_peers[0] if fallback_peers else None
    if assigned is None:
        findings.append(
            Finding(
                rule_id="PEER-NO-ELIGIBLE-REVIEWER",
                severity="BLOCK",
                category="routing",
                message=f"No eligible non-author peer available for author '{author_norm}'.",
            )
        )
        return None, "rejected_self_review", findings

    return assigned, "auto_routed", findings


# ---------------------------------------------------------------------------
# Deterministic Preflight Checks (Canon v7.1 & GoalChain Devnet)
# ---------------------------------------------------------------------------


def load_canon_facts(canon_path: Path) -> Dict[str, Any]:
    with canon_path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"Canon facts file must be a JSON object: {canon_path}")
    return data


def _is_negated_before(text: str, match_start: int, negation_re: Optional[re.Pattern[str]]) -> bool:
    if negation_re is None:
        return False
    window_start = max(0, match_start - 64)
    prefix = text[window_start:match_start]
    return bool(negation_re.search(prefix))


def _scan_regex_rules(
    text: str,
    rules: Iterable[Dict[str, str]],
    category: str,
    prefix_rule_id: str = "",
    negation_re: Optional[re.Pattern[str]] = None,
    flags: int = re.IGNORECASE,
    line_offset: int = 0,
) -> List[Finding]:
    findings: List[Finding] = []
    for rule in rules:
        pattern_str = rule.get("pattern", "")
        if not pattern_str:
            continue
        rule_id = rule.get("id", "RULE")
        if prefix_rule_id and not rule_id.upper().startswith(prefix_rule_id.upper()):
            full_id = f"{prefix_rule_id}-{rule_id}".upper()
        else:
            full_id = rule_id.upper()
        reason = rule.get("reason", "Policy violation detected")
        compiled = re.compile(pattern_str, flags)

        for match in compiled.finditer(text):
            if _is_negated_before(text, match.start(), negation_re):
                continue
            line_no = _line_number_at(text, match.start()) + line_offset
            snippet = redact_text_only(_snippet_around(text, match.start(), match.end()))
            findings.append(
                Finding(
                    rule_id=full_id,
                    severity="BLOCK",
                    category=category,
                    message=reason,
                    line=line_no,
                    snippet=snippet,
                )
            )
            # Report first hit per rule per artifact to keep reports crisp & actionable
            break
    return findings


def run_literary_canon_preflight(
    scannable_text: str,
    fm: Dict[str, Any],
    canon_facts: Optional[Dict[str, Any]],
) -> List[Finding]:
    """Run deterministic Canon v7.1 forbidden drift & brand-separation checks."""
    if canon_facts is None:
        return [
            Finding(
                rule_id="PREFLIGHT-CANON-UNAVAILABLE",
                severity="BLOCK",
                category="canon",
                message="Canon v7.1 facts file unavailable; blocking literary approval fail-closed.",
            )
        ]

    findings: List[Finding] = []
    negation_re = re.compile(_DEFAULT_GOALCHAIN_NEGATION, re.IGNORECASE)

    # 1. Structure (forbidden chapter counts)
    structure = canon_facts.get("structure", {})
    if structure.get("forbidden_chapter_count_pattern"):
        findings.extend(
            _scan_regex_rules(
                scannable_text,
                [
                    {
                        "id": "CANON-CHAPTER-COUNT",
                        "pattern": structure["forbidden_chapter_count_pattern"],
                        "reason": (
                            "Canon v7.1 chapter count drift "
                            f"(canonical: {structure.get('canonical_label', '15 chapters + epilogue')})"
                        ),
                    }
                ],
                category="canon",
            )
        )

    # 2. Pricing drift
    pricing = canon_facts.get("pricing", {})
    if pricing.get("forbidden_price_pattern"):
        findings.extend(
            _scan_regex_rules(
                scannable_text,
                [
                    {
                        "id": "CANON-PRICING-DRIFT",
                        "pattern": pricing["forbidden_price_pattern"],
                        "reason": (
                            "Canon v7.1 pricing drift "
                            f"(allowed: {', '.join(pricing.get('allowed_prices_display', ['$0.99', '$3.99']))})"
                        ),
                    }
                ],
                category="canon",
            )
        )

    # 3. Release rules (exact dates, store names, unverified claims)
    release = canon_facts.get("release", {})
    for key in ("forbidden_exact_date_rules", "forbidden_store_rules", "forbidden_claim_rules"):
        rules = release.get(key, [])
        if isinstance(rules, list):
            findings.extend(
                _scan_regex_rules(scannable_text, rules, category="canon", prefix_rule_id="CANON")
            )

    # 4. World city & lore drift
    world = canon_facts.get("world", {})
    city = world.get("city", {})
    if city.get("forbidden_pattern"):
        findings.extend(
            _scan_regex_rules(
                scannable_text,
                [
                    {
                        "id": "CANON-CITY-DRIFT",
                        "pattern": city["forbidden_pattern"],
                        "reason": f"Canon v7.1 city drift (canonical city is {city.get('canonical', 'Neo-Citania')})",
                    }
                ],
                category="canon",
            )
        )
    lore_rules = world.get("forbidden_lore_rules", [])
    if isinstance(lore_rules, list):
        findings.extend(
            _scan_regex_rules(scannable_text, lore_rules, category="canon", prefix_rule_id="CANON")
        )

    # 5. Relationship drift (e.g. Kora Vega = partner, never sister/sibling/Kora Chen)
    for rel in canon_facts.get("relationships", []):
        if isinstance(rel, dict) and rel.get("forbidden_pattern"):
            findings.extend(
                _scan_regex_rules(
                    scannable_text,
                    [
                        {
                            "id": f"CANON-REL-{rel.get('id', 'DRIFT')}",
                            "pattern": rel["forbidden_pattern"],
                            "reason": rel.get("description", "Canon v7.1 relationship drift"),
                        }
                    ],
                    category="canon",
                )
            )

    # 6. Character forbidden names
    characters = canon_facts.get("characters", {})
    if isinstance(characters, dict):
        char_rules: List[Dict[str, str]] = []
        for cid, cdata in characters.items():
            if not isinstance(cdata, dict):
                continue
            for bad_name in cdata.get("forbidden_names", []):
                char_rules.append(
                    {
                        "id": f"CANON-CHAR-{cid}",
                        "pattern": r"\b" + re.escape(str(bad_name)) + r"\b",
                        "reason": (
                            f"Forbidden character name drift '{bad_name}' "
                            f"(canonical: {cdata.get('display_name', cid)})"
                        ),
                    }
                )
        if char_rules:
            findings.extend(_scan_regex_rules(scannable_text, char_rules, category="canon"))

    # 7. Disclosures (AI voice policy with negation support, expansion boast)
    disclosures = canon_facts.get("disclosures", {})
    if disclosures.get("forbidden_ai_voice_pattern"):
        findings.extend(
            _scan_regex_rules(
                scannable_text,
                [
                    {
                        "id": "CANON-NO-AI-VOICES",
                        "pattern": disclosures["forbidden_ai_voice_pattern"],
                        "reason": "Synthetic AI voices / TTS are forbidden (use human voice or captions-only)",
                    }
                ],
                category="canon",
                negation_re=negation_re,
            )
        )
    if disclosures.get("forbidden_expansion_boast_pattern"):
        findings.extend(
            _scan_regex_rules(
                scannable_text,
                [
                    {
                        "id": "CANON-EXPANSION-BOAST",
                        "pattern": disclosures["forbidden_expansion_boast_pattern"],
                        "reason": "Avoid boasting word-count expansion ratio on public literary surfaces",
                    }
                ],
                category="canon",
            )
        )

    # 8. Strict Literary Brand Boundaries (ZERO crypto/Solana/GoalChain mentions)
    brand_lit = canon_facts.get("brand_boundaries", {}).get("literary", {})
    lit_rules = brand_lit.get("forbidden_rules", [])
    if isinstance(lit_rules, list):
        findings.extend(
            _scan_regex_rules(scannable_text, lit_rules, category="canon", prefix_rule_id="CANON")
        )

    # 9. Spoiler guards (unless explicitly flagged spoilers_allowed: true)
    if not parse_bool_default(fm.get("spoilers_allowed"), False):
        spoiler_rules = canon_facts.get("spoiler_guards", {}).get("universe_forbidden_rules", [])
        if isinstance(spoiler_rules, list):
            findings.extend(
                _scan_regex_rules(
                    scannable_text, spoiler_rules, category="canon", prefix_rule_id="CANON"
                )
            )

    return findings


def run_goalchain_preflight(
    scannable_text: str,
    canon_facts: Optional[Dict[str, Any]],
) -> List[Finding]:
    """Run deterministic Solana Devnet / no-investment / no-mainnet checks."""
    gc_cfg = {}
    if isinstance(canon_facts, dict):
        gc_cfg = canon_facts.get("brand_boundaries", {}).get("goalchain_play", {})

    neg_pattern = gc_cfg.get("allow_if_preceded_by") or _DEFAULT_GOALCHAIN_NEGATION
    negation_re = re.compile(neg_pattern, re.IGNORECASE)

    rules: List[Dict[str, str]] = []
    if isinstance(gc_cfg.get("forbidden_rules"), list) and gc_cfg["forbidden_rules"]:
        rules.extend(gc_cfg["forbidden_rules"])
    else:
        rules.extend(_DEFAULT_GOALCHAIN_RULES)
    rules.extend(_EXTRA_GOALCHAIN_DEVNET_RULES)

    findings = _scan_regex_rules(
        scannable_text,
        rules,
        category="goalchain",
        prefix_rule_id="GOALCHAIN",
        negation_re=negation_re,
    )

    # Advisory check: Solana/on-chain GoalChain artifact should explicitly declare Devnet/Localnet/Sandbox
    if _SOLANA_MENTION_RE.search(scannable_text) and not _DEVNET_EXPLICIT_RE.search(scannable_text):
        findings.append(
            Finding(
                rule_id="GOALCHAIN-MISSING-DEVNET-FRAMING",
                severity="WARN",
                category="goalchain",
                message=(
                    "GoalChain artifact references Solana/on-chain concepts without explicit "
                    "'Devnet', 'Localnet', or 'sandbox' framing."
                ),
            )
        )

    return findings


def run_film_preflight(
    scannable_text: str,
    fm: Dict[str, Any],
    canon_facts: Optional[Dict[str, Any]],
    require_made_with_ai: bool = True,
) -> List[Finding]:
    """Run deterministic Film Pipeline checks: 'Made with AI' disclosure & zero AI voice."""
    findings: List[Finding] = []
    negation_re = re.compile(_DEFAULT_GOALCHAIN_NEGATION, re.IGNORECASE)

    ai_voice_pattern = _DEFAULT_AI_VOICE_PATTERN
    if isinstance(canon_facts, dict):
        disclosures = canon_facts.get("disclosures", {})
        if isinstance(disclosures, dict) and disclosures.get("forbidden_ai_voice_pattern"):
            canon_ai_pattern = str(disclosures["forbidden_ai_voice_pattern"])
            ai_voice_pattern = f"(?:{canon_ai_pattern})|(?:{_DEFAULT_AI_VOICE_PATTERN})"

    findings.extend(
        _scan_regex_rules(
            scannable_text,
            [
                {
                    "id": "FILM-NO-AI-VOICES",
                    "pattern": ai_voice_pattern,
                    "reason": (
                        "Synthetic AI voices / TTS are forbidden on Film Pipeline artifacts "
                        "(Nico's voice or captions-only)"
                    ),
                }
            ],
            category="film",
            negation_re=negation_re,
        )
    )

    if require_made_with_ai:
        explicit_flag = fm.get("made_with_ai")
        has_disclosure = (explicit_flag is True) or (
            explicit_flag is not False and bool(_MADE_WITH_AI_RE.search(scannable_text))
        )
        if not has_disclosure:
            findings.append(
                Finding(
                    rule_id="FILM-MISSING-MADE-WITH-AI",
                    severity="BLOCK",
                    category="film",
                    message=(
                        "Film Pipeline artifact is missing required 'Made with AI' disclosure "
                        "(all AI video artifacts must be labelled 'Made with AI')."
                    ),
                )
            )

    return findings


# ---------------------------------------------------------------------------
# Consolidated PR Bundle Gate Registry & Readiness Evaluator
# ---------------------------------------------------------------------------


def resolve_bundle_id(raw: Any) -> Optional[str]:
    """Resolve a consolidated bundle ID or branch name to its canonical registry ID."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    return BUNDLE_BRANCH_TO_ID.get(text.lower())


def _normalize_gate_id(raw: Any) -> str:
    return " ".join(str(raw or "").strip().split())


def _normalize_gate_status(raw: Any) -> Tuple[str, str]:
    """Normalize a gate entry into ``(status_token, safe_details)``."""
    if isinstance(raw, bool):
        return ("PASS" if raw else "FAIL"), ""
    if isinstance(raw, dict):
        details = str(raw.get("details") or raw.get("message") or raw.get("evidence") or "").strip()
        if "status" in raw:
            status_val, _ = _normalize_gate_status(raw["status"])
            return status_val, details
        if "result" in raw:
            status_val, _ = _normalize_gate_status(raw["result"])
            return status_val, details
        if "passed" in raw and isinstance(raw["passed"], bool):
            return ("PASS" if raw["passed"] else "FAIL"), details
        return "UNKNOWN", details
    if isinstance(raw, str):
        low = raw.strip().lower()
        if low in ("pass", "passed", "ok", "green", "ready", "true"):
            return "PASS", ""
        if low in ("fail", "failed", "error", "blocked", "red", "false"):
            return "FAIL", ""
        if low in ("pending", "running", "queued", "in_progress"):
            return "PENDING", ""
        if low in ("skip", "skipped"):
            return "SKIP", ""
        return "UNKNOWN", ""
    return "UNKNOWN", ""


def load_bundle_status_file(bundle_status_path: Path) -> Dict[str, Any]:
    """Safely load a ``--bundle-status`` JSON file (rejects symlinks, non-files & >1 MiB)."""
    try:
        lstat_res = os.lstat(bundle_status_path)
    except OSError as exc:
        raise ValueError(f"--bundle-status file does not exist or is unreadable: {bundle_status_path}") from exc

    if stat.S_ISLNK(lstat_res.st_mode):
        raise ValueError(f"Refusing symlink for --bundle-status: {bundle_status_path}")
    if not stat.S_ISREG(lstat_res.st_mode):
        raise ValueError(f"--bundle-status path must be a regular file: {bundle_status_path}")
    if lstat_res.st_size > MAX_BUNDLE_STATUS_BYTES:
        raise ValueError(
            f"--bundle-status file exceeds {MAX_BUNDLE_STATUS_BYTES}-byte safety cap: {bundle_status_path}"
        )

    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(str(bundle_status_path), flags)
    except OSError as exc:
        raise ValueError(f"Failed to open --bundle-status safely: {bundle_status_path}") from exc

    try:
        fstat_res = os.fstat(fd)
        if not stat.S_ISREG(fstat_res.st_mode):
            raise ValueError(f"--bundle-status path is not a regular file: {bundle_status_path}")
        if fstat_res.st_size > MAX_BUNDLE_STATUS_BYTES:
            raise ValueError(
                f"--bundle-status file exceeds {MAX_BUNDLE_STATUS_BYTES}-byte safety cap: {bundle_status_path}"
            )
        with os.fdopen(fd, "r", encoding="utf-8") as fh:
            fd = -1
            data = json.load(fh)
    finally:
        if fd >= 0:
            os.close(fd)

    if not isinstance(data, dict):
        raise ValueError(f"--bundle-status file must be a JSON object: {bundle_status_path}")
    return data


def _extract_bundle_text_fields(entry: Dict[str, Any], gate_details: List[str]) -> str:
    parts: List[str] = []
    for key in ("summary", "notes", "evidence", "description", "title"):
        val = entry.get(key)
        if isinstance(val, str) and val.strip():
            parts.append(val.strip())
        elif isinstance(val, list):
            parts.extend(str(item).strip() for item in val if str(item).strip())
    parts.extend(d for d in gate_details if d)
    return "\n".join(parts)


def _build_bundle_escalation_item(
    bundle_id: str,
    branch: str,
    label: str,
    domain: str,
    owner_role: str,
    reviewer: str,
    failed_gates: List[str],
    missing_gates: List[str],
    findings: List[Finding],
    packet_date: str,
    secrets_redacted_count: int,
) -> ArtifactEvaluation:
    """Create a P0 binary A/B escalation item for Nico's decision queue when a bundle fails."""
    gate_issues = [f"`{g}` (FAIL)" for g in failed_gates] + [f"`{g}` (MISSING)" for g in missing_gates]
    if gate_issues:
        issue_summary = ", ".join(gate_issues)
    else:
        rule_codes = [f"`{f.rule_id}`" for f in findings if f.severity == "BLOCK"][:4]
        issue_summary = ", ".join(rule_codes) if rule_codes else "strict domain policy breach"

    decision_question = (
        f"Consolidated PR bundle `{branch}` failed strict gate(s) ({issue_summary}). "
        "Hold merge and return to owner or defer from Sunday wave?"
    )
    option_a = (
        f"Hold merge (`REVIEW: approved` blocked) and return `{branch}` to `{owner_role}` "
        f"to remediate {issue_summary}"
    )
    option_b = f"Defer `{branch}` out of this Sunday release wave"

    return ArtifactEvaluation(
        artifact_id=f"bundle-blocker-{bundle_id}",
        path=f"bundle:{branch}",
        title=f"[BUNDLE BLOCKER] {label} ({branch})",
        domain=domain,
        review_status="pending",
        author=owner_role,
        author_normalized=normalize_agent_id(owner_role) or "hermes",
        requested_reviewers=[reviewer],
        assigned_reviewer=normalize_agent_id(reviewer) or "grokbot",
        routing_status="bundle_escalation",
        preflight_passed=False,
        approval_allowed=False,
        review_verdict="ESCALATED_BUNDLE_BLOCKER",
        recommended_review_state="changes_requested",
        priority_label="P0",
        priority_rank=0,
        impact_score=10,
        date=packet_date,
        human_gate=True,
        decision_question=redact_text_only(decision_question),
        option_a=redact_text_only(option_a),
        option_b=redact_text_only(option_b),
        recommended_option="A",
        summary=redact_text_only(
            f"Strict gate failure on consolidated PR bundle {branch}: {issue_summary}."
        ),
        secrets_redacted_count=secrets_redacted_count,
        bundle_id=bundle_id,
        bundle_branch=branch,
        findings=list(findings),
    )


def evaluate_bundle_statuses(
    bundle_status_data: Dict[str, Any],
    canon_facts: Optional[Dict[str, Any]],
    strict: bool = False,
    packet_date: str = "9999-99-99",
    source_path: Optional[Path] = None,
) -> Tuple[Dict[str, Any], List[ArtifactEvaluation]]:
    """Validate reported consolidated PR bundle statuses against ``CONSOLIDATED_BUNDLE_GATES``."""
    raw_entries: List[Tuple[str, Any]] = []
    top_level_secret_findings: List[Finding] = []
    top_level_secrets_count = 0

    meta_keys = {"schema_version", "generated_at", "generated_date", "date", "notes", "metadata"}
    if "bundles" in bundle_status_data:
        for mk, mv in bundle_status_data.items():
            if mk == "bundles":
                continue
            _, mk_hits = redact_and_collect_secrets(mv, field_path=str(mk))
            for hit in mk_hits:
                top_level_secrets_count += 1
                top_level_secret_findings.append(
                    Finding(
                        rule_id=f"PREFLIGHT-SECRET-{hit['kind']}",
                        severity="BLOCK",
                        category="secret",
                        message=(
                            f"Accidental secret/token pattern ({hit['kind']}) detected in bundle status "
                            "metadata and redacted."
                        ),
                        snippet=hit["snippet"],
                    )
                )
        bundles_container = bundle_status_data["bundles"]
        if isinstance(bundles_container, dict):
            raw_entries = list(bundles_container.items())
        elif isinstance(bundles_container, list):
            for idx, item in enumerate(bundles_container):
                key_hint = (
                    str(item.get("bundle_id") or item.get("branch") or f"entry-{idx}")
                    if isinstance(item, dict)
                    else f"entry-{idx}"
                )
                raw_entries.append((key_hint, item))
        else:
            raise ValueError("--bundle-status 'bundles' field must be an object or list")
    else:
        for k, v in bundle_status_data.items():
            if k in meta_keys:
                _, mk_hits = redact_and_collect_secrets(v, field_path=str(k))
                for hit in mk_hits:
                    top_level_secrets_count += 1
                    top_level_secret_findings.append(
                        Finding(
                            rule_id=f"PREFLIGHT-SECRET-{hit['kind']}",
                            severity="BLOCK",
                            category="secret",
                            message=(
                                f"Accidental secret/token pattern ({hit['kind']}) detected in bundle status "
                                "metadata and redacted."
                            ),
                            snippet=hit["snippet"],
                        )
                    )
            else:
                raw_entries.append((k, v))

    evaluated_by_id: Dict[str, Dict[str, Any]] = {}
    unknown_evaluated: List[Dict[str, Any]] = []
    escalated_items: List[ArtifactEvaluation] = []
    total_secrets_redacted = top_level_secrets_count
    total_blocking_findings = len(top_level_secret_findings)
    total_warning_findings = 0

    for raw_key, raw_entry in raw_entries:
        redacted_entry, secret_hits = redact_and_collect_secrets(raw_entry, field_path=str(raw_key))
        clean_key, key_hits = redact_secrets(str(raw_key))
        all_entry_secret_hits = key_hits + secret_hits
        entry_secrets_count = len(all_entry_secret_hits)
        total_secrets_redacted += entry_secrets_count

        bundle_findings: List[Finding] = []
        for hit in all_entry_secret_hits:
            bundle_findings.append(
                Finding(
                    rule_id=f"PREFLIGHT-SECRET-{hit['kind']}",
                    severity="BLOCK",
                    category="secret",
                    message=(
                        f"Accidental secret/token pattern ({hit['kind']}) detected in bundle metadata "
                        "and redacted; remove credential before approval."
                    ),
                    snippet=hit["snippet"],
                )
            )

        if not isinstance(redacted_entry, dict):
            bundle_findings.append(
                Finding(
                    rule_id="BUNDLE-INVALID-ENTRY",
                    severity="BLOCK",
                    category="bundle",
                    message=f"Bundle status entry '{clean_key}' must be a JSON object.",
                )
            )
            redacted_entry = {}

        candidate_id = (
            resolve_bundle_id(redacted_entry.get("bundle_id"))
            or resolve_bundle_id(redacted_entry.get("branch"))
            or resolve_bundle_id(clean_key)
        )

        if candidate_id is None:
            bundle_findings.append(
                Finding(
                    rule_id="BUNDLE-UNKNOWN-ID",
                    severity="BLOCK",
                    category="bundle",
                    message=(
                        f"Unregistered consolidated bundle '{clean_key}'. Expected one of: "
                        + ", ".join(
                            CONSOLIDATED_BUNDLE_GATES[b]["branch"] for b in CONSOLIDATED_BUNDLE_ORDER
                        )
                    ),
                )
            )
            total_blocking_findings += sum(1 for f in bundle_findings if f.severity == "BLOCK")
            unknown_record = {
                "bundle_id": clean_key,
                "branch": redact_text_only(str(redacted_entry.get("branch") or clean_key)),
                "label": f"Unregistered Bundle ({clean_key})",
                "domain": "general",
                "status": "BLOCKED",
                "approval_allowed": False,
                "merge_ready": False,
                "escalated": True,
                "required_gates_total": 0,
                "gates_passed_count": 0,
                "gates": {},
                "failed_gates": [],
                "missing_gates": [],
                "policy_status": "FAIL",
                "secrets_redacted_count": entry_secrets_count,
                "findings": [asdict(f) for f in bundle_findings],
            }
            unknown_evaluated.append(unknown_record)
            escalated_items.append(
                _build_bundle_escalation_item(
                    bundle_id=clean_key,
                    branch=unknown_record["branch"],
                    label=unknown_record["label"],
                    domain="ops",
                    owner_role="hermes",
                    reviewer="grokbot",
                    failed_gates=[],
                    missing_gates=[],
                    findings=bundle_findings,
                    packet_date=packet_date,
                    secrets_redacted_count=entry_secrets_count,
                )
            )
            continue

        cfg = CONSOLIDATED_BUNDLE_GATES[candidate_id]
        branch_name = cfg["branch"]
        domain = cfg["domain"]
        owner_role = redact_text_only(str(redacted_entry.get("author") or cfg["owner_role"]).strip())
        reviewer_raw = str(redacted_entry.get("reviewer") or cfg["default_reviewer"]).strip()

        # Check explicit branch mismatch if both bundle_id and branch were supplied
        supplied_branch = str(redacted_entry.get("branch") or "").strip()
        if supplied_branch and supplied_branch.lower() != branch_name.lower():
            bundle_findings.append(
                Finding(
                    rule_id="BUNDLE-BRANCH-MISMATCH",
                    severity="BLOCK",
                    category="bundle",
                    message=(
                        f"Bundle '{candidate_id}' reported branch '{supplied_branch}', "
                        f"expected canonical consolidated branch '{branch_name}'."
                    ),
                )
            )

        # Enforce non-author peer review when both author & reviewer are specified
        if redacted_entry.get("author") and redacted_entry.get("reviewer"):
            if normalize_agent_id(owner_role) == normalize_agent_id(reviewer_raw):
                bundle_findings.append(
                    Finding(
                        rule_id="PEER-SELF-REVIEW",
                        severity="BLOCK",
                        category="routing",
                        message=(
                            f"Self-review rejected on bundle '{branch_name}': author "
                            f"'{normalize_agent_id(owner_role)}' cannot review own bundle."
                        ),
                    )
                )

        # Check explicit top-level bundle status
        reported_status_raw = redacted_entry.get("status")
        if reported_status_raw is not None:
            norm_top, _ = _normalize_gate_status(reported_status_raw)
            if norm_top == "FAIL":
                bundle_findings.append(
                    Finding(
                        rule_id="BUNDLE-REPORTED-FAIL",
                        severity="BLOCK",
                        category="bundle",
                        message=f"Bundle '{branch_name}' explicitly reported status FAIL/BLOCKED.",
                    )
                )

        # Normalize reported gates dictionary
        raw_gates = redacted_entry.get("gates")
        reported_gates: Dict[str, Tuple[str, str]] = {}
        gate_details_list: List[str] = []
        if isinstance(raw_gates, dict):
            for gk, gv in raw_gates.items():
                norm_gid = _normalize_gate_id(gk)
                g_status, g_details = _normalize_gate_status(gv)
                reported_gates[norm_gid] = (g_status, g_details)
                if g_details:
                    gate_details_list.append(g_details)
        elif isinstance(raw_gates, list):
            for item in raw_gates:
                if isinstance(item, dict) and item.get("id"):
                    norm_gid = _normalize_gate_id(item["id"])
                    g_status, g_details = _normalize_gate_status(item)
                    reported_gates[norm_gid] = (g_status, g_details)
                    if g_details:
                        gate_details_list.append(g_details)
                elif isinstance(item, str) and item.strip():
                    reported_gates[_normalize_gate_id(item)] = ("PASS", "")

        gate_results: Dict[str, Dict[str, Any]] = {}
        passed_gates: List[str] = []
        failed_gates: List[str] = []
        missing_gates: List[str] = []
        required_gate_ids = [g["id"] for g in cfg["required_gates"]]

        for gate_spec in cfg["required_gates"]:
            gid = gate_spec["id"]
            g_status, g_details = reported_gates.get(gid, ("MISSING", ""))
            gate_results[gid] = {
                "status": g_status,
                "command": gate_spec["command"],
                "details": redact_text_only(g_details),
            }
            if g_status == "PASS":
                passed_gates.append(gid)
            elif g_status == "FAIL":
                failed_gates.append(gid)
                bundle_findings.append(
                    Finding(
                        rule_id="BUNDLE-GATE-FAILED",
                        severity="BLOCK",
                        category="bundle",
                        message=f"Required strict gate '{gid}' FAILED on bundle '{branch_name}'.",
                        snippet=redact_text_only(g_details),
                    )
                )
            else:
                missing_gates.append(gid)
                bundle_findings.append(
                    Finding(
                        rule_id="BUNDLE-GATE-MISSING",
                        severity="BLOCK",
                        category="bundle",
                        message=(
                            f"Required strict gate '{gid}' not passed (status: {g_status}) "
                            f"on bundle '{branch_name}'."
                        ),
                    )
                )

        # Any additional gate explicitly reported as FAIL also blocks
        for extra_gid, (extra_status, extra_details) in sorted(reported_gates.items()):
            if extra_gid not in gate_results and extra_status == "FAIL":
                failed_gates.append(extra_gid)
                gate_results[extra_gid] = {
                    "status": extra_status,
                    "command": extra_gid,
                    "details": redact_text_only(extra_details),
                }
                bundle_findings.append(
                    Finding(
                        rule_id="BUNDLE-GATE-FAILED",
                        severity="BLOCK",
                        category="bundle",
                        message=f"Reported gate '{extra_gid}' FAILED on bundle '{branch_name}'.",
                        snippet=redact_text_only(extra_details),
                    )
                )

        # Validate explicit policy check booleans if supplied
        raw_checks = redacted_entry.get("checks")
        checks_map: Dict[str, Any] = raw_checks if isinstance(raw_checks, dict) else {}
        for policy_key in cfg["required_policies"]:
            if policy_key in checks_map and checks_map[policy_key] is False:
                bundle_findings.append(
                    Finding(
                        rule_id=f"BUNDLE-POLICY-{policy_key.upper()}",
                        severity="BLOCK",
                        category="bundle",
                        message=(
                            f"Domain policy check '{policy_key}' reported FALSE on bundle '{branch_name}'."
                        ),
                    )
                )

        # Domain-specific deterministic content preflight on bundle metadata
        bundle_text = _extract_bundle_text_fields(redacted_entry, gate_details_list)
        if domain == "literary":
            bundle_findings.extend(
                run_literary_canon_preflight(bundle_text, fm={}, canon_facts=canon_facts)
            )
        elif domain == "film":
            made_with_ai_flag = checks_map.get("made_with_ai")
            bundle_findings.extend(
                run_film_preflight(
                    bundle_text,
                    fm={"made_with_ai": made_with_ai_flag},
                    canon_facts=canon_facts,
                    require_made_with_ai=True,
                )
            )
        elif domain == "goalchain":
            gc_findings = run_goalchain_preflight(bundle_text, canon_facts=canon_facts)
            devnet_attested = (checks_map.get("devnet_only") is True) or bool(
                _DEVNET_EXPLICIT_RE.search(bundle_text)
            )
            has_devnet_finding = False
            for gf in gc_findings:
                if gf.rule_id == "GOALCHAIN-MISSING-DEVNET-FRAMING":
                    has_devnet_finding = True
                    if not devnet_attested:
                        gf.severity = "BLOCK"
                        bundle_findings.append(gf)
                else:
                    bundle_findings.append(gf)
            if not devnet_attested and not has_devnet_finding:
                bundle_findings.append(
                    Finding(
                        rule_id="GOALCHAIN-MISSING-DEVNET-FRAMING",
                        severity="BLOCK",
                        category="goalchain",
                        message=(
                            f"GoalChain bundle '{branch_name}' must explicitly attest Solana "
                            "Devnet / Localnet sandbox scope (no mainnet)."
                        ),
                    )
                )

        blocking_cnt = sum(1 for f in bundle_findings if f.severity == "BLOCK")
        warning_cnt = sum(1 for f in bundle_findings if f.severity == "WARN")
        total_blocking_findings += blocking_cnt
        total_warning_findings += warning_cnt

        policy_findings = [
            f
            for f in bundle_findings
            if f.severity == "BLOCK"
            and f.rule_id not in ("BUNDLE-GATE-FAILED", "BUNDLE-GATE-MISSING")
        ]
        is_blocked = blocking_cnt > 0 or (strict and warning_cnt > 0)
        bundle_status = "BLOCKED" if is_blocked else "READY"

        record: Dict[str, Any] = {
            "bundle_id": candidate_id,
            "branch": branch_name,
            "label": cfg["label"],
            "domain": domain,
            "owner_role": owner_role,
            "reviewer": normalize_agent_id(reviewer_raw) or cfg["default_reviewer"],
            "status": bundle_status,
            "approval_allowed": not is_blocked,
            "merge_ready": not is_blocked,
            "escalated": is_blocked,
            "required_gates_total": len(required_gate_ids),
            "gates_passed_count": len(passed_gates),
            "gates": gate_results,
            "failed_gates": failed_gates,
            "missing_gates": missing_gates,
            "policy_invariants": list(cfg["policy_invariants"]),
            "policy_status": "FAIL" if policy_findings else "PASS",
            "summary": redact_text_only(str(redacted_entry.get("summary") or "").strip()),
            "notes": redact_text_only(str(redacted_entry.get("notes") or "").strip()),
            "secrets_redacted_count": entry_secrets_count,
            "findings": [asdict(f) for f in bundle_findings],
        }
        evaluated_by_id[candidate_id] = record

        if is_blocked:
            escalated_items.append(
                _build_bundle_escalation_item(
                    bundle_id=candidate_id,
                    branch=branch_name,
                    label=cfg["label"],
                    domain=domain,
                    owner_role=owner_role,
                    reviewer=record["reviewer"],
                    failed_gates=failed_gates,
                    missing_gates=missing_gates,
                    findings=bundle_findings,
                    packet_date=packet_date,
                    secrets_redacted_count=entry_secrets_count,
                )
            )

    # Order deterministically by CONSOLIDATED_BUNDLE_ORDER, then any unknown entries
    ordered_bundles: List[Dict[str, Any]] = [
        evaluated_by_id[bid] for bid in CONSOLIDATED_BUNDLE_ORDER if bid in evaluated_by_id
    ] + unknown_evaluated

    missing_bundles = [bid for bid in CONSOLIDATED_BUNDLE_ORDER if bid not in evaluated_by_id]
    missing_bundle_findings: List[Finding] = []
    for missing_bid in missing_bundles:
        missing_branch = CONSOLIDATED_BUNDLE_GATES[missing_bid]["branch"]
        sev = "BLOCK" if strict else "WARN"
        missing_bundle_findings.append(
            Finding(
                rule_id="BUNDLE-NOT-REPORTED",
                severity=sev,
                category="bundle",
                message=(
                    f"Consolidated bundle '{missing_branch}' was not reported in --bundle-status."
                ),
            )
        )
        if sev == "BLOCK":
            total_blocking_findings += 1
        else:
            total_warning_findings += 1

    ready_count = sum(1 for b in ordered_bundles if b["status"] == "READY")
    blocked_count = sum(1 for b in ordered_bundles if b["status"] == "BLOCKED")
    overall_bundle_status = (
        "BLOCKED"
        if blocked_count > 0 or total_blocking_findings > 0 or (strict and total_warning_findings > 0)
        else "READY"
    )

    bundle_readiness: Dict[str, Any] = {
        "provided": True,
        "source_path": str(source_path) if source_path else None,
        "registered_bundles": list(CONSOLIDATED_BUNDLE_ORDER),
        "status": overall_bundle_status,
        "evaluated_count": len(ordered_bundles),
        "ready_count": ready_count,
        "blocked_count": blocked_count,
        "escalated_count": len(escalated_items),
        "missing_bundles": missing_bundles,
        "blocking_findings_count": total_blocking_findings,
        "warning_findings_count": total_warning_findings,
        "secrets_redacted_count": total_secrets_redacted,
        "global_findings": [asdict(f) for f in (top_level_secret_findings + missing_bundle_findings)],
        "bundles": ordered_bundles,
    }
    return bundle_readiness, escalated_items


def _extract_first_heading_or_stem(body: str, path: Path) -> str:
    for line in body.splitlines():
        s = line.strip()
        if s.startswith("#"):
            heading = s.lstrip("#").strip()
            if heading:
                return heading
    return path.stem.replace("_", " ").replace("-", " ").title()


def _extract_summary(fm: Dict[str, Any], body: str) -> str:
    for key in ("summary", "context", "tldr", "description"):
        val = fm.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    for line in body.splitlines():
        s = line.strip()
        if s and not s.startswith("#") and not s.startswith(">") and not s.startswith("---"):
            return s[:180] + ("..." if len(s) > 180 else "")
    return "Pending peer-verified artifact awaiting human gate decision."


def evaluate_artifact(
    md_path: Path,
    inbox_root: Path,
    canon_facts: Optional[Dict[str, Any]],
    strict: bool = False,
) -> Optional[ArtifactEvaluation]:
    """Inspect a Markdown file. Returns ``None`` if not ``review: pending``."""
    raw_bytes = md_path.stat().st_size
    if raw_bytes > MAX_ARTIFACT_BYTES:
        rel_path = str(md_path.relative_to(inbox_root))
        return ArtifactEvaluation(
            artifact_id=md_path.stem,
            path=rel_path,
            title=md_path.stem,
            domain="general",
            review_status="pending",
            author="",
            author_normalized="",
            requested_reviewers=[],
            assigned_reviewer=None,
            routing_status="rejected_missing_author",
            preflight_passed=False,
            approval_allowed=False,
            review_verdict="BLOCKED_PREFLIGHT",
            recommended_review_state="changes_requested",
            priority_label="P2",
            priority_rank=2,
            impact_score=5,
            date="9999-99-99",
            human_gate=True,
            decision_question=f"Oversized artifact '{rel_path}' rejected",
            option_a="Split artifact under 2 MiB limit",
            option_b="Archive artifact",
            recommended_option="A",
            summary="Artifact exceeded maximum safe size limit.",
            findings=[
                Finding(
                    rule_id="PREFLIGHT-OVERSIZED",
                    severity="BLOCK",
                    category="packet",
                    message=f"Artifact size ({raw_bytes} bytes) exceeds {MAX_ARTIFACT_BYTES}-byte safety limit.",
                )
            ],
        )

    raw_content = md_path.read_text(encoding="utf-8", errors="replace")
    fm, body, _ = parse_markdown_frontmatter(raw_content)
    if fm is None:
        return None

    review_raw = fm.get("review")
    if not isinstance(review_raw, str) or review_raw.strip().lower() != "pending":
        return None

    try:
        rel_path = str(md_path.relative_to(inbox_root))
    except ValueError:
        rel_path = md_path.name

    findings: List[Finding] = []

    # 1. Secret detection & redaction across entire raw artifact (frontmatter + body)
    _, secret_hits = redact_secrets(raw_content)
    for hit in secret_hits:
        findings.append(
            Finding(
                rule_id=f"PREFLIGHT-SECRET-{hit['kind']}",
                severity="BLOCK",
                category="secret",
                message=(
                    f"Accidental secret/token pattern ({hit['kind']}) detected and redacted; "
                    "remove credential from artifact before approval."
                ),
                line=hit["line"],
                snippet=hit["snippet"],
            )
        )

    # 2. Extract redacted metadata
    domain, domain_warn = resolve_domain(fm)
    if domain_warn is not None:
        findings.append(domain_warn)

    raw_title = str(fm.get("title") or "").strip() or _extract_first_heading_or_stem(body, md_path)
    title = redact_text_only(raw_title)
    artifact_id = redact_text_only(str(fm.get("id") or md_path.stem).strip())
    summary = redact_text_only(_extract_summary(fm, body))

    author_raw = str(fm.get("author") or "").strip()
    author_norm = normalize_agent_id(author_raw)

    requested_reviewers = parse_reviewer_list(fm.get("reviewer") or fm.get("reviewers"))
    assigned_reviewer, routing_status, routing_findings = route_peer_reviewer(
        author_raw=author_raw,
        requested_reviewers=requested_reviewers,
        domain=domain,
    )
    findings.extend(routing_findings)

    # 3. Build scannable copy text (redacted body + decision/title fields, excluding structural tags)
    decision_question = redact_text_only(
        str(fm.get("decision_question") or fm.get("question") or f"Approve '{title}'?").strip()
    )
    raw_opt_a = str(fm.get("option_a") or fm.get("choice_a") or fm.get("a") or "").strip()
    raw_opt_b = str(fm.get("option_b") or fm.get("choice_b") or fm.get("b") or "").strip()

    human_gate = parse_bool_default(fm.get("human_gate"), True)
    if human_gate and (not raw_opt_a or not raw_opt_b):
        option_a = redact_text_only(raw_opt_a or "Approve & proceed as proposed")
        option_b = redact_text_only(raw_opt_b or "Hold / request changes from peer")
    else:
        option_a = redact_text_only(raw_opt_a or "Approve & proceed")
        option_b = redact_text_only(raw_opt_b or "Hold / request changes")

    recommended_raw = str(fm.get("recommended") or "A").strip().upper()
    recommended_option = "B" if recommended_raw == "B" else "A"

    redacted_body = redact_text_only(body)
    scannable_text = "\n".join(
        part
        for part in (title, summary, decision_question, option_a, option_b, redacted_body)
        if part
    )

    # 4. Domain-specific deterministic preflight checks
    bundle_id: Optional[str] = None
    bundle_branch: Optional[str] = None
    raw_bundle_ref = fm.get("bundle")
    raw_branch_ref = fm.get("branch")
    if raw_bundle_ref is not None and str(raw_bundle_ref).strip():
        resolved_bid = resolve_bundle_id(raw_bundle_ref)
        if resolved_bid is None:
            findings.append(
                Finding(
                    rule_id="BUNDLE-UNKNOWN-ID",
                    severity="BLOCK",
                    category="bundle",
                    message=(
                        f"Unknown consolidated bundle '{redact_text_only(str(raw_bundle_ref).strip())}' "
                        "in artifact frontmatter."
                    ),
                )
            )
        else:
            bundle_id = resolved_bid
            bundle_branch = CONSOLIDATED_BUNDLE_GATES[resolved_bid]["branch"]
    elif raw_branch_ref is not None and str(raw_branch_ref).strip():
        resolved_bid = resolve_bundle_id(raw_branch_ref)
        if resolved_bid is not None:
            bundle_id = resolved_bid
            bundle_branch = CONSOLIDATED_BUNDLE_GATES[resolved_bid]["branch"]

    effective_domains = {domain}
    if bundle_id is not None:
        effective_domains.add(CONSOLIDATED_BUNDLE_GATES[bundle_id]["domain"])

    if "literary" in effective_domains:
        findings.extend(run_literary_canon_preflight(scannable_text, fm, canon_facts))
    if "film" in effective_domains:
        findings.extend(
            run_film_preflight(
                scannable_text,
                fm,
                canon_facts,
                require_made_with_ai=True,
            )
        )
    if "goalchain" in effective_domains:
        gc_findings = run_goalchain_preflight(scannable_text, canon_facts)
        if bundle_id == "goalchain-devnet":
            has_devnet_mention = bool(_DEVNET_EXPLICIT_RE.search(scannable_text))
            has_devnet_finding = False
            for gf in gc_findings:
                if gf.rule_id == "GOALCHAIN-MISSING-DEVNET-FRAMING":
                    has_devnet_finding = True
                    gf.severity = "BLOCK"
                findings.append(gf)
            if not has_devnet_mention and not has_devnet_finding:
                findings.append(
                    Finding(
                        rule_id="GOALCHAIN-MISSING-DEVNET-FRAMING",
                        severity="BLOCK",
                        category="goalchain",
                        message=(
                            "GoalChain consolidated bundle artifact must explicitly declare "
                            "'Devnet', 'Localnet', or 'sandbox' scope."
                        ),
                    )
                )
        else:
            findings.extend(gc_findings)

    # 4b. Consolidated bundle strict gate attestation validation on bundle-tagged artifacts
    if bundle_id is not None:
        bcfg = CONSOLIDATED_BUNDLE_GATES[bundle_id]
        raw_passed = fm.get("gates_passed") or fm.get("gates") or []
        raw_failed = fm.get("gates_failed") or []
        if isinstance(raw_passed, str):
            passed_set = {
                _normalize_gate_id(p) for p in re.split(r"[,|]", raw_passed) if p.strip()
            }
        elif isinstance(raw_passed, list):
            passed_set = {_normalize_gate_id(p) for p in raw_passed if str(p).strip()}
        else:
            passed_set = set()

        if isinstance(raw_failed, str):
            failed_set = {
                _normalize_gate_id(p) for p in re.split(r"[,|]", raw_failed) if p.strip()
            }
        elif isinstance(raw_failed, list):
            failed_set = {_normalize_gate_id(p) for p in raw_failed if str(p).strip()}
        else:
            failed_set = set()

        for gate_spec in bcfg["required_gates"]:
            gid = gate_spec["id"]
            if gid in failed_set:
                findings.append(
                    Finding(
                        rule_id="BUNDLE-GATE-FAILED",
                        severity="BLOCK",
                        category="bundle",
                        message=f"Required strict gate '{gid}' failed for bundle '{bcfg['branch']}'.",
                    )
                )
            elif gid not in passed_set:
                findings.append(
                    Finding(
                        rule_id="BUNDLE-GATE-MISSING",
                        severity="BLOCK",
                        category="bundle",
                        message=(
                            f"Required strict gate '{gid}' missing from `gates_passed` "
                            f"for bundle '{bcfg['branch']}'."
                        ),
                    )
                )

        for extra_fail in sorted(failed_set):
            if all(extra_fail != gs["id"] for gs in bcfg["required_gates"]):
                findings.append(
                    Finding(
                        rule_id="BUNDLE-GATE-FAILED",
                        severity="BLOCK",
                        category="bundle",
                        message=f"Reported gate '{extra_fail}' failed for bundle '{bcfg['branch']}'.",
                    )
                )

    # 5. Compute approval gate verdict
    priority_label, priority_rank = parse_priority(fm.get("priority"))
    impact_score = parse_impact(fm.get("impact"))
    date_str = redact_text_only(str(fm.get("date") or "9999-99-99").strip())

    has_blocking = any(f.severity == "BLOCK" for f in findings)
    has_warnings = any(f.severity == "WARN" for f in findings)
    routing_ok = routing_status in ("routed", "auto_routed")
    preflight_passed = not any(
        f.severity == "BLOCK" and f.category != "routing" for f in findings
    )

    if not routing_ok:
        approval_allowed = False
        review_verdict = (
            "BLOCKED_SELF_REVIEW"
            if routing_status == "rejected_self_review"
            else "BLOCKED_ROUTING"
        )
        recommended_review_state = "changes_requested"
    elif has_blocking:
        approval_allowed = False
        review_verdict = "BLOCKED_PREFLIGHT"
        recommended_review_state = "changes_requested"
    elif strict and has_warnings:
        approval_allowed = False
        review_verdict = "BLOCKED_STRICT_WARNINGS"
        recommended_review_state = "changes_requested"
    else:
        approval_allowed = True
        review_verdict = (
            "READY_FOR_HUMAN_GATE" if human_gate else "READY_FOR_PEER_APPROVAL"
        )
        recommended_review_state = (
            "pending_human_gate" if human_gate else "approved_eligible"
        )

    return ArtifactEvaluation(
        artifact_id=artifact_id,
        path=rel_path,
        title=title,
        domain=domain,
        review_status="pending",
        author=redact_text_only(author_raw),
        author_normalized=author_norm,
        requested_reviewers=[redact_text_only(r) for r in requested_reviewers],
        assigned_reviewer=assigned_reviewer,
        routing_status=routing_status,
        preflight_passed=preflight_passed,
        approval_allowed=approval_allowed,
        review_verdict=review_verdict,
        recommended_review_state=recommended_review_state,
        priority_label=priority_label,
        priority_rank=priority_rank,
        impact_score=impact_score,
        date=date_str,
        human_gate=human_gate,
        decision_question=decision_question,
        option_a=option_a,
        option_b=option_b,
        recommended_option=recommended_option,
        summary=summary,
        secrets_redacted_count=len(secret_hits),
        bundle_id=bundle_id,
        bundle_branch=bundle_branch,
        findings=findings,
    )


# ---------------------------------------------------------------------------
# Relay Runner & Decision Packet Compiler
# ---------------------------------------------------------------------------


def _sort_key(ev: ArtifactEvaluation) -> Tuple[int, int, str, str]:
    # Lower priority_rank (P0=0), higher impact_score (10->-10), older date, path
    return (ev.priority_rank, -ev.impact_score, ev.date, ev.path)


def run_relay(
    inbox_dir: Path,
    canon_path: Optional[Path] = None,
    max_items: int = MAX_DECISION_ITEMS_HARD_CAP,
    strict: bool = False,
    packet_date: Optional[str] = None,
    bundle_status_path: Optional[Path] = None,
    bundle_status_data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Scan ``inbox_dir``, enforce peer QA + preflight + bundle gates, and compile packet."""
    if max_items < 1 or max_items > MAX_DECISION_ITEMS_HARD_CAP:
        raise ValueError(
            f"max_items must be between 1 and {MAX_DECISION_ITEMS_HARD_CAP}, got {max_items}"
        )

    canon_facts: Optional[Dict[str, Any]] = None
    resolved_canon: Optional[Path] = canon_path or (
        DEFAULT_CANON_PATH if DEFAULT_CANON_PATH.is_file() else None
    )
    if resolved_canon is not None and resolved_canon.is_file():
        canon_facts = load_canon_facts(resolved_canon)

    loaded_bundle_data: Optional[Dict[str, Any]] = bundle_status_data
    if loaded_bundle_data is None and bundle_status_path is not None:
        loaded_bundle_data = load_bundle_status_file(bundle_status_path)

    # Discover markdown files deterministically, skipping hidden dirs/files and symlinks
    inbox_resolved = inbox_dir.resolve()
    md_files: List[Path] = []
    for path in sorted(inbox_dir.rglob("*.md")):
        if path.is_symlink():
            continue
        rel_parts = path.relative_to(inbox_dir).parts
        if any(part.startswith(".") for part in rel_parts):
            continue
        try:
            resolved = path.resolve()
            if not resolved.is_relative_to(inbox_resolved):
                continue
        except OSError:
            continue
        if path.is_file():
            md_files.append(path)

    evaluations: List[ArtifactEvaluation] = []
    skipped_non_pending = 0

    for md_path in md_files:
        ev = evaluate_artifact(
            md_path=md_path,
            inbox_root=inbox_dir,
            canon_facts=canon_facts,
            strict=strict,
        )
        if ev is None:
            skipped_non_pending += 1
        else:
            evaluations.append(ev)

    date_stamp = packet_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")

    bundle_escalations: List[ArtifactEvaluation] = []
    if loaded_bundle_data is not None:
        bundle_readiness, bundle_escalations = evaluate_bundle_statuses(
            bundle_status_data=loaded_bundle_data,
            canon_facts=canon_facts,
            strict=strict,
            packet_date=date_stamp,
            source_path=bundle_status_path,
        )
    else:
        bundle_readiness = {
            "provided": False,
            "source_path": None,
            "registered_bundles": list(CONSOLIDATED_BUNDLE_ORDER),
            "status": "NOT_PROVIDED",
            "evaluated_count": 0,
            "ready_count": 0,
            "blocked_count": 0,
            "escalated_count": 0,
            "missing_bundles": [],
            "blocking_findings_count": 0,
            "warning_findings_count": 0,
            "secrets_redacted_count": 0,
            "global_findings": [],
            "bundles": [],
        }

    human_eligible = sorted(
        [ev for ev in evaluations if ev.approval_allowed and ev.human_gate] + bundle_escalations,
        key=_sort_key,
    )
    peer_only = sorted(
        [ev for ev in evaluations if ev.approval_allowed and not ev.human_gate],
        key=_sort_key,
    )
    blocked = sorted(
        [ev for ev in evaluations if not ev.approval_allowed],
        key=_sort_key,
    )

    decision_items = human_eligible[:max_items]
    overflow_items = human_eligible[max_items:]

    est_minutes = min(TIME_BUDGET_MINUTES, len(decision_items) * MINUTES_PER_ITEM)

    total_blocking = (
        sum(ev.blocking_count for ev in evaluations) + bundle_readiness["blocking_findings_count"]
    )
    total_warnings = (
        sum(ev.warning_count for ev in evaluations) + bundle_readiness["warning_findings_count"]
    )
    total_secrets_redacted = (
        sum(ev.secrets_redacted_count for ev in evaluations)
        + bundle_readiness["secrets_redacted_count"]
    )

    if total_blocking > 0 or (strict and total_warnings > 0):
        overall_status = "FAIL"
        exit_code = 1
    else:
        overall_status = "PASS"
        exit_code = 0

    report: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generated_date": date_stamp,
        "inbox": str(inbox_dir),
        "canon_path": str(resolved_canon) if resolved_canon else None,
        "bundle_status_path": str(bundle_status_path) if bundle_status_path else None,
        "strict": strict,
        "max_items": max_items,
        "status": overall_status,
        "exit_code": exit_code,
        "summary": {
            "files_scanned": len(md_files),
            "pending_found": len(evaluations),
            "skipped_non_pending": skipped_non_pending,
            "decision_packet_count": len(decision_items),
            "overflow_queued_count": len(overflow_items),
            "peer_only_approved_count": len(peer_only),
            "blocked_count": len(blocked),
            "blocking_findings": total_blocking,
            "warning_findings": total_warnings,
            "secrets_redacted": total_secrets_redacted,
            "bundles_evaluated": bundle_readiness["evaluated_count"],
            "bundles_ready": bundle_readiness["ready_count"],
            "bundles_blocked": bundle_readiness["blocked_count"],
            "bundle_escalations": bundle_readiness["escalated_count"],
            "estimated_nico_minutes": est_minutes,
            "time_budget_minutes": TIME_BUDGET_MINUTES,
        },
        "bundle_readiness": bundle_readiness,
        "decision_packet": [asdict(ev) for ev in decision_items],
        "overflow_queue": [asdict(ev) for ev in overflow_items],
        "peer_only_approved": [asdict(ev) for ev in peer_only],
        "blocked": [asdict(ev) for ev in blocked],
    }

    markdown = render_decision_packet_markdown(report)
    report["packet_markdown"] = markdown
    # Defense-in-depth redaction across entire report object
    return redact_structure(report)


def _md_escape_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ").strip()


def render_decision_packet_markdown(report: Dict[str, Any]) -> str:
    """Render a crisp 1-page Sunday 15-Minute Decision Packet in Markdown."""
    s = report["summary"]
    date_stamp = report["generated_date"]
    cap = report["max_items"]
    bundle_readiness: Dict[str, Any] = report.get("bundle_readiness") or {}
    has_bundles = bool(bundle_readiness.get("provided"))

    bundle_summary_tag = ""
    if has_bundles:
        total_reg = len(bundle_readiness.get("registered_bundles", CONSOLIDATED_BUNDLE_ORDER))
        bundle_summary_tag = (
            f" · **Bundles Ready:** `{bundle_readiness.get('ready_count', 0)}/{total_reg}`"
        )

    lines: List[str] = [
        f"# Sunday 15-Minute Decision Packet — {date_stamp}",
        "",
        (
            f"> **Status:** `{report['status']}` · **Human Gate Items:** `{s['decision_packet_count']}/{cap}` "
            f"· **Overflow Queued:** `{s['overflow_queued_count']}` · **Blocked (Returned to Peers):** "
            f"`{s['blocked_count']}`{bundle_summary_tag} · **Est. Nico Time:** `<= {s['estimated_nico_minutes']} min` "
            f"(budget `{s['time_budget_minutes']} min`)"
        ),
        "",
    ]

    decision_items: List[Dict[str, Any]] = report["decision_packet"]
    overflow_items: List[Dict[str, Any]] = report["overflow_queue"]
    peer_only: List[Dict[str, Any]] = report["peer_only_approved"]
    blocked: List[Dict[str, Any]] = report["blocked"]

    if s["pending_found"] == 0 and not decision_items:
        lines.extend(
            [
                f"## Binary Decisions (0 / {cap})",
                "",
                "Inbox clear — **0 pending artifacts** require Nico's human gate this Sunday (0 minutes required).",
                "",
            ]
        )
    else:
        lines.append(f"## Binary Decisions ({len(decision_items)} / {cap} Cap)")
        lines.append("")

        if not decision_items:
            lines.append(
                "_No preflight-verified items ready for Nico's human gate (see Blocked / Peer-Only sections below)._"
            )
            lines.append("")
        else:
            for idx, item in enumerate(decision_items, start=1):
                rec = item["recommended_option"]
                rec_a = " *(Recommended)*" if rec == "A" else ""
                rec_b = " *(Recommended)*" if rec == "B" else ""
                preflight_label = (
                    f"BLOCKED ({item['review_verdict']})"
                    if not item.get("preflight_passed", True)
                    else "PASS"
                )
                lines.extend(
                    [
                        (
                            f"### {idx}. [{item['priority_label']} · Impact {item['impact_score']}/10 · "
                            f"`{item['domain']}`] {item['title']}"
                        ),
                        (
                            f"- **Route:** `{item['author_normalized']}` -> peer `{item['assigned_reviewer']}` "
                            f"(`{item['routing_status']}`) · **Preflight:** `{preflight_label}` · **Artifact:** `{item['path']}`"
                        ),
                        f"- **Decision:** {item['decision_question']}",
                        f"- **[ ] Option A{rec_a}:** {item['option_a']}",
                        f"- **[ ] Option B{rec_b}:** {item['option_b']}",
                        "",
                    ]
                )

    if has_bundles:
        total_reg = len(bundle_readiness.get("registered_bundles", CONSOLIDATED_BUNDLE_ORDER))
        lines.extend(
            [
                (
                    f"## Consolidated PR Bundle Readiness "
                    f"({bundle_readiness.get('ready_count', 0)} / {total_reg} Ready)"
                ),
                "",
                "| Bundle | Branch | Domain | Strict Gates | Policy | Status |",
                "|---|---|---|---|---|---|",
            ]
        )
        for b in bundle_readiness.get("bundles", []):
            gate_cell = f"{b['gates_passed_count']}/{b['required_gates_total']} PASS"
            issues = [f"`{g}`" for g in b.get("failed_gates", [])] + [
                f"`{g}` (missing)" for g in b.get("missing_gates", [])
            ]
            if issues:
                gate_cell += f" (failed/missing: {', '.join(issues)})"
            status_cell = (
                "`BLOCKED` (Escalated)" if b.get("escalated") else f"`{b['status']}`"
            )
            lines.append(
                f"| {_md_escape_cell(b['label'])} | `{_md_escape_cell(b['branch'])}` | "
                f"`{b['domain']}` | {_md_escape_cell(gate_cell)} | `{b['policy_status']}` | {status_cell} |"
            )
        for missing_bid in bundle_readiness.get("missing_bundles", []):
            mcfg = CONSOLIDATED_BUNDLE_GATES[missing_bid]
            lines.append(
                f"| {_md_escape_cell(mcfg['label'])} | `{_md_escape_cell(mcfg['branch'])}` | "
                f"`{mcfg['domain']}` | 0/{len(mcfg['required_gates'])} (not reported) | `PENDING` | `NOT_REPORTED` |"
            )
        lines.append("")

        blocked_bundles = [b for b in bundle_readiness.get("bundles", []) if b["status"] == "BLOCKED"]
        if blocked_bundles:
            lines.append("### Bundle Gate Blockers")
            lines.append("")
            for b in blocked_bundles:
                codes = ", ".join(
                    f"`{f['rule_id']}`" for f in b.get("findings", []) if f.get("severity") == "BLOCK"
                )
                lines.append(
                    f"- **`{b['branch']}`** (`REVIEW: approved` blocked): {codes or '`BUNDLE-BLOCKED`'}"
                )
            lines.append("")

    if overflow_items:
        lines.extend(
            [
                f"## Overflow Queue ({len(overflow_items)} Deferred to Next Packet)",
                "",
                "| # | Priority | Impact | Domain | Artifact | Peer Reviewer | Status |",
                "|---:|---|---:|---|---|---|---|",
            ]
        )
        for idx, item in enumerate(overflow_items, start=cap + 1):
            lines.append(
                f"| {idx} | `{item['priority_label']}` | {item['impact_score']}/10 | "
                f"`{item['domain']}` | {_md_escape_cell(item['title'])} (`{_md_escape_cell(item['path'])}`) | "
                f"`{item['assigned_reviewer']}` | `QUEUED_NEXT_SUNDAY` |"
            )
        lines.append("")

    if peer_only:
        lines.extend(
            [
                f"## Peer-Only Eligible ({len(peer_only)} — 0 Nico Minutes)",
                "",
            ]
        )
        for item in peer_only:
            lines.append(
                f"- `{item['priority_label']}` **{item['title']}** (`{item['path']}`) — "
                f"`{item['author_normalized']}` -> `{item['assigned_reviewer']}` · `REVIEW: approved` unblocked"
            )
        lines.append("")

    if blocked:
        lines.extend(
            [
                f"## Blocked / Returned to Peers ({len(blocked)} — Excluded from Human Gate)",
                "",
                "| Artifact | Domain | Author | Verdict | Blocking Findings |",
                "|---|---|---|---|---|",
            ]
        )
        for item in blocked:
            finding_codes = ", ".join(
                f"`{f['rule_id']}`" for f in item["findings"] if f["severity"] == "BLOCK"
            )
            if not finding_codes:
                finding_codes = ", ".join(f"`{f['rule_id']}`" for f in item["findings"])
            lines.append(
                f"| {_md_escape_cell(item['title'])} (`{_md_escape_cell(item['path'])}`) | "
                f"`{item['domain']}` | `{item['author_normalized'] or 'missing'}` | "
                f"`{item['review_verdict']}` (`REVIEW: approved` blocked) | {finding_codes} |"
            )
        lines.append("")

    if s["secrets_redacted"] > 0:
        lines.append(
            f"> **Security Notice:** `{s['secrets_redacted']}` accidental secret/token pattern(s) "
            "were detected and redacted before report generation."
        )
        lines.append("")

    return redact_text_only("\n".join(lines).rstrip() + "\n")


# ---------------------------------------------------------------------------
# CLI Entry Point
# ---------------------------------------------------------------------------


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="peer_qa_relay.py",
        description=(
            "Offline Peer-Mesh QA Relay & Sunday 15-Minute Decision Packet compiler "
            "(Python 3 stdlib, zero dependencies)."
        ),
    )
    parser.add_argument(
        "--inbox",
        required=True,
        help="Directory containing Markdown artifacts to scan for `review: pending`.",
    )
    parser.add_argument(
        "--out",
        default=None,
        help="Optional output file path for the compiled Markdown Sunday Decision Packet.",
    )
    parser.add_argument(
        "--canon",
        default=None,
        help="Optional path to Canon v7.1 canon_facts.json (auto-discovered by default).",
    )
    parser.add_argument(
        "--bundle-status",
        default=None,
        help=(
            "Optional path to consolidated PR bundle gate status JSON "
            "(validates GoalWorld Site, Film Pipeline & GoalChain Devnet strict gates)."
        ),
    )
    parser.add_argument(
        "--max-items",
        type=int,
        default=MAX_DECISION_ITEMS_HARD_CAP,
        help=f"Maximum binary A/B items in packet (1..{MAX_DECISION_ITEMS_HARD_CAP}, default {MAX_DECISION_ITEMS_HARD_CAP}).",
    )
    parser.add_argument(
        "--date",
        default=None,
        help="Optional YYYY-MM-DD date label for deterministic packet output.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="emit_json",
        help="Emit redacted machine-readable JSON report to stdout.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Escalate preflight warnings to blocking failures (exit code 1).",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_arg_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    inbox_path = Path(args.inbox)
    if not inbox_path.exists() or not inbox_path.is_dir():
        sys.stderr.write(
            redact_text_only(
                f"[peer_qa_relay] ERROR: --inbox directory does not exist or is not a directory: {inbox_path}\n"
            )
        )
        return 2

    if args.max_items < 1 or args.max_items > MAX_DECISION_ITEMS_HARD_CAP:
        sys.stderr.write(
            f"[peer_qa_relay] ERROR: --max-items must be between 1 and {MAX_DECISION_ITEMS_HARD_CAP}\n"
        )
        return 2

    if args.date is not None and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", args.date):
        sys.stderr.write(
            "[peer_qa_relay] ERROR: --date must use YYYY-MM-DD format\n"
        )
        return 2

    canon_path: Optional[Path] = None
    if args.canon is not None:
        canon_path = Path(args.canon)
        if not canon_path.exists() or not canon_path.is_file():
            sys.stderr.write(
                redact_text_only(
                    f"[peer_qa_relay] ERROR: --canon file does not exist: {canon_path}\n"
                )
            )
            return 2

    bundle_status_path: Optional[Path] = None
    loaded_bundle_data: Optional[Dict[str, Any]] = None
    if args.bundle_status is not None:
        bundle_status_path = Path(args.bundle_status)
        try:
            # Fail-closed validation (symlink/non-file/size/JSON check) before running relay
            loaded_bundle_data = load_bundle_status_file(bundle_status_path)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            sys.stderr.write(redact_text_only(f"[peer_qa_relay] ERROR: {exc}\n"))
            return 2

    out_path: Optional[Path] = Path(args.out) if args.out else None
    if out_path is not None and out_path.exists() and out_path.is_dir():
        sys.stderr.write(
            redact_text_only(
                f"[peer_qa_relay] ERROR: --out points to an existing directory: {out_path}\n"
            )
        )
        return 2

    try:
        report = run_relay(
            inbox_dir=inbox_path,
            canon_path=canon_path,
            max_items=args.max_items,
            strict=args.strict,
            packet_date=args.date,
            bundle_status_path=bundle_status_path,
            bundle_status_data=loaded_bundle_data,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        sys.stderr.write(redact_text_only(f"[peer_qa_relay] ERROR: {exc}\n"))
        return 2

    if out_path is not None:
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(report["packet_markdown"], encoding="utf-8")
        except OSError as exc:
            sys.stderr.write(
                redact_text_only(f"[peer_qa_relay] ERROR: failed to write --out file: {exc}\n")
            )
            return 2

    if args.emit_json:
        output_payload = dict(report)
        if out_path is not None:
            output_payload["out_path"] = str(out_path)
        sys.stdout.write(json.dumps(redact_structure(output_payload), indent=2, ensure_ascii=False) + "\n")
    else:
        if out_path is None:
            sys.stdout.write(report["packet_markdown"])
        else:
            s = report["summary"]
            sys.stdout.write(
                redact_text_only(
                    f"[peer_qa_relay] {report['status']} — scanned={s['files_scanned']} "
                    f"pending={s['pending_found']} packet={s['decision_packet_count']}/{args.max_items} "
                    f"overflow={s['overflow_queued_count']} blocked={s['blocked_count']} "
                    f"wrote={out_path}\n"
                )
            )

    return int(report["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
