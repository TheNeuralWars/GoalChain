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
       - Solana Devnet / no-investment / no-mainnet checks when ``domain=goalchain``
     Blocks ``REVIEW: approved`` whenever preflight or peer-routing fails.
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

SCHEMA_VERSION = "1.1.0"
MAX_DECISION_ITEMS_HARD_CAP = 5
TIME_BUDGET_MINUTES = 15
MINUTES_PER_ITEM = 3
MAX_ARTIFACT_BYTES = 2 * 1024 * 1024  # 2 MiB DoS safety cap per Markdown artifact
MAX_FRONTMATTER_PEEK_BYTES = 64 * 1024  # 64 KiB header peek for oversized non-pending skip
MAX_CANON_BYTES = 5 * 1024 * 1024  # 5 MiB safety cap for canon JSON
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
            r"(?i)\b(?:api[_-]?key|api[_-]?secret|access[_-]?token|auth[_-]?token|"
            r"secret[_-]?key|private[_-]?key|client[_-]?secret|webhook[_-]?secret|"
            r"password|passwd|db[_-]?pass(?:word)?|jwt[_-]?secret|bot[_-]?token|"
            r"bearer[_-]?token|signing[_-]?secret)[\"']?\s*[:=]\s*[\"']?"
            r"([A-Za-z0-9._~+/=@!$%^&*?-]{12,})[\"']?"
        ),
        1,
    ),
    (
        "URL_QUERY_SECRET",
        re.compile(
            r"(?i)[?&](?:api[_-]?key|access[_-]?token|auth[_-]?token|token|"
            r"secret|password|sig|signature|session[_-]?id|key)=([^&\s#\"'<>]{10,})"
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
    routing_status: str  # routed | auto_routed | rejected_self_review | rejected_missing_author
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
    redacted = text

    for kind, pattern, group_idx in _SECRET_RULES:
        replacement_tag = f"[REDACTED:{kind}]"
        # Collect matches in current text, skipping already-redacted placeholders.
        matches = list(pattern.finditer(redacted))
        if not matches:
            continue

        spans_to_replace: List[Tuple[int, int, int]] = []
        for match in matches:
            span_start, span_end = match.span(group_idx)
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
            lines = redacted.splitlines()
            safe_line = lines[line_no - 1].strip() if 1 <= line_no <= len(lines) else replacement_tag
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


def redact_structure(obj: Any) -> Any:
    """Recursively redact any secret pattern across dicts, lists, and strings."""
    if isinstance(obj, str):
        return redact_text_only(obj)
    if isinstance(obj, list):
        return [redact_structure(item) for item in obj]
    if isinstance(obj, tuple):
        return [redact_structure(item) for item in obj]
    if isinstance(obj, dict):
        return {k: redact_structure(v) for k, v in obj.items()}
    return obj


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


# ---------------------------------------------------------------------------
# Artifact Evaluation Pipeline
# ---------------------------------------------------------------------------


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
    if domain == "literary":
        findings.extend(run_literary_canon_preflight(scannable_text, fm, canon_facts))
    elif domain == "goalchain":
        findings.extend(run_goalchain_preflight(scannable_text, canon_facts))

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
) -> Dict[str, Any]:
    """Scan ``inbox_dir``, enforce peer QA + preflight, and compile packet."""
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

    human_eligible = sorted(
        [ev for ev in evaluations if ev.approval_allowed and ev.human_gate],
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

    date_stamp = packet_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    est_minutes = min(TIME_BUDGET_MINUTES, len(decision_items) * MINUTES_PER_ITEM)

    total_blocking = sum(ev.blocking_count for ev in evaluations)
    total_warnings = sum(ev.warning_count for ev in evaluations)
    total_secrets_redacted = sum(ev.secrets_redacted_count for ev in evaluations)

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
            "estimated_nico_minutes": est_minutes,
            "time_budget_minutes": TIME_BUDGET_MINUTES,
        },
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
    lines: List[str] = [
        f"# Sunday 15-Minute Decision Packet — {date_stamp}",
        "",
        (
            f"> **Status:** `{report['status']}` · **Human Gate Items:** `{s['decision_packet_count']}/{cap}` "
            f"· **Overflow Queued:** `{s['overflow_queued_count']}` · **Blocked (Returned to Peers):** "
            f"`{s['blocked_count']}` · **Est. Nico Time:** `<= {s['estimated_nico_minutes']} min` "
            f"(budget `{s['time_budget_minutes']} min`)"
        ),
        "",
    ]

    decision_items: List[Dict[str, Any]] = report["decision_packet"]
    overflow_items: List[Dict[str, Any]] = report["overflow_queue"]
    peer_only: List[Dict[str, Any]] = report["peer_only_approved"]
    blocked: List[Dict[str, Any]] = report["blocked"]

    if s["pending_found"] == 0:
        lines.extend(
            [
                "## Binary Decisions (0 / 5)",
                "",
                "Inbox clear — **0 pending artifacts** require Nico's human gate this Sunday (0 minutes required).",
                "",
            ]
        )
        return redact_text_only("\n".join(lines).rstrip() + "\n")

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
            lines.extend(
                [
                    (
                        f"### {idx}. [{item['priority_label']} · Impact {item['impact_score']}/10 · "
                        f"`{item['domain']}`] {item['title']}"
                    ),
                    (
                        f"- **Route:** `{item['author_normalized']}` -> peer `{item['assigned_reviewer']}` "
                        f"(`{item['routing_status']}`) · **Preflight:** `PASS` · **Artifact:** `{item['path']}`"
                    ),
                    f"- **Decision:** {item['decision_question']}",
                    f"- **[ ] Option A{rec_a}:** {item['option_a']}",
                    f"- **[ ] Option B{rec_b}:** {item['option_b']}",
                    "",
                ]
            )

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
