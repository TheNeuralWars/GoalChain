#!/usr/bin/env python3
"""GoalWorld Intent-Tap Approval Deck & Zero-Cookie Attribution Ledger CLI.

Zero-dependency Python 3 stdlib tool for *The Neural Wars: Fractured Code*
(Canon v7.1) multi-channel distribution without auto-posting, cookies, or PII.

Subcommands:
  build   Validate every distribution card against ``canon/v7.1/canon_facts.json``
          (reusing ``living_canon_compiler.py``), enforce X 280-char t.co limits,
          strict ``ref`` slug & ``goalworld.fun/(book|reader|dossier|press)``
          URLs, and generate a self-contained static local HTML Approval Deck
          with 1-tap X Web Intent links and 1-click Meta/Threads copy buttons.
  rollup  Parse a Kit subscriber CSV export strictly on ``source`` /
          ``fields[source]`` tags (``<page>:<channel>-<id>``) and emit a
          zero-PII JSON or Markdown attribution summary by channel, page, and
          hook ID. Never reads, stores, or outputs emails or subscriber names.

Exit codes:
  0 = PASS (zero errors; and zero warnings under --strict)
  1 = FAIL (validation error, Canon/brand violation, or warning under --strict)
  2 = Usage / missing file / invalid JSON or CSV input error
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import datetime
import errno
import html
import json
import os
import re
import sys
import urllib.parse
from collections import Counter
from typing import Any, Mapping, Sequence

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
SITE_DIR = os.path.dirname(TOOLS_DIR)
REPO_ROOT = os.path.dirname(SITE_DIR)

if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

import living_canon_compiler as lcc  # noqa: E402

TOOL_VERSION = "1.0.0"

DEFAULT_QUEUE_PATH = os.path.join(SITE_DIR, "src", "data", "intent-queue-2027.json")
DEFAULT_CANON_PATH = os.path.join(REPO_ROOT, "canon", "v7.1", "canon_facts.json")
DEFAULT_BANNED_PATH = os.path.join(TOOLS_DIR, "banned_strings.json")

REF_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
PAGE_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
REEL_ID_RE = re.compile(r"^FC-R(?:0[1-9]|[1-9]\d)$")
SURFACE_PATH_RE = re.compile(r"^/(book|reader|dossier|press|universe|es/book|es/universe)(?:\.html|/)?$")
DEFAULT_PAGE_SOURCE_RE = re.compile(r"^([a-z0-9][a-z0-9_-]{0,26})-page$")
EMAIL_LIKE_RE = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]{2,}")
URL_RE = re.compile(r"https?://[^\s<>\"'\]\)]+")
TRAILING_URL_PUNCT_RE = re.compile(r"[.,;:!?)\]]+$")

ALLOWED_SURFACES = frozenset({"book", "reader", "dossier", "press", "universe", "es-book", "es-universe"})
ALLOWED_CHANNELS = frozenset({"x", "reel", "threads", "meta", "press", "newsletter", "organic"})
X_MAX_WEIGHTED_CHARS = 280
TCO_URL_LENGTH = 23

# Strict allowlist of Kit CSV columns permitted to be inspected (zero PII columns ever read).
SOURCE_COLUMN_CANDIDATES = (
    "fields[source]",
    "source",
    "custom_field_source",
    "fields.source",
    "source_tag",
)
ARC_COLUMN_CANDIDATES = (
    "fields[arc_interest]",
    "arc_interest",
    "fields.arc_interest",
)


class CliInputError(Exception):
    """Raised on missing/unreadable files or malformed CLI inputs (exit 2)."""


@dataclasses.dataclass
class ValidationIssue:
    card_id: str
    severity: str  # "error" | "warning"
    code: str
    field: str
    message: str
    excerpt: str = ""

    def to_dict(self) -> dict[str, str]:
        out = {
            "card_id": self.card_id,
            "severity": self.severity,
            "code": self.code,
            "field": self.field,
            "message": self.message,
        }
        if self.excerpt:
            out["excerpt"] = self.excerpt
        return out


@dataclasses.dataclass
class CompiledCard:
    id: str
    reel_id: str
    reel_title: str
    visual_asset: bool
    craft_note: str
    channel: str
    pillar: str
    surface: str
    target_url: str
    ref: str
    tracked_url: str
    source_tag: str
    x_post_composed: str
    x_weighted_len: int
    x_intent_url: str
    meta_threads_copy: str
    cta_label: str

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


# ---------------------------------------------------------------------------
# X Length (t.co) & Intent URL Helpers
# ---------------------------------------------------------------------------


def extract_urls(text: str) -> list[str]:
    """Return every http(s) URL in text with trailing sentence punctuation trimmed."""
    urls: list[str] = []
    for m in URL_RE.finditer(text or ""):
        raw = TRAILING_URL_PUNCT_RE.sub("", m.group(0))
        if raw:
            urls.append(raw)
    return urls


def count_x_weighted_chars(text: str) -> int:
    """Count X post weighted characters treating every http(s) URL as 23 chars (t.co).

    Per X/twitter-text rules:
      - Every http:// or https:// URL counts as exactly 23 weighted characters.
      - Standard BMP characters count as 1; supplementary-plane characters (emoji) count as 2.
    """
    if not text:
        return 0
    total = 0
    cursor = 0
    for m in URL_RE.finditer(text):
        start, end = m.span()
        raw = m.group(0)
        trimmed = TRAILING_URL_PUNCT_RE.sub("", raw)
        actual_end = start + len(trimmed)
        segment = text[cursor:start]
        total += _weighted_plain_len(segment)
        total += TCO_URL_LENGTH
        cursor = actual_end
    total += _weighted_plain_len(text[cursor:])
    return total


def _weighted_plain_len(chunk: str) -> int:
    return sum(2 if ord(ch) > 0xFFFF else 1 for ch in chunk)


def build_x_intent_url(text: str) -> str:
    """Build a strictly RFC-3986 encoded 1-tap X Web Intent URL (never auto-posts)."""
    encoded = urllib.parse.quote(text, safe="")
    return f"https://x.com/intent/tweet?text={encoded}"


def validate_target_url(raw_url: str, ref: str) -> tuple[str | None, str | None, str | None]:
    """Validate target_url is https://goalworld.fun/(book|reader|dossier|press|universe|es/book|es/universe).

    Returns ``(surface, canonical_tracked_url, error_message)``.
    """
    if not isinstance(raw_url, str) or not raw_url.strip():
        return None, None, "target_url must be a non-empty https://goalworld.fun/(book|reader|dossier|press|universe|es/book|es/universe) URL"
    url = raw_url.strip()
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme.lower() != "https":
        return None, None, f"target_url must use https scheme (got {parsed.scheme!r})"
    if parsed.username or parsed.password or parsed.port is not None:
        return None, None, "target_url must not contain credentials or explicit ports"
    if parsed.hostname is None or parsed.hostname.lower() != "goalworld.fun":
        return None, None, f"target_url host must be 'goalworld.fun' (got {parsed.hostname!r})"

    m = SURFACE_PATH_RE.match(parsed.path)
    if not m:
        return (
            None,
            None,
            f"target_url path {parsed.path!r} must target /book, /reader, /dossier, /press, /universe, /es/book, or /es/universe",
        )
    raw_path = m.group(1)
    surface = raw_path.replace("/", "-")

    if parsed.query:
        q_pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        for k, v in q_pairs:
            if k != "ref" or v != ref:
                return (
                    None,
                    None,
                    f"target_url query param {k}={v!r} conflicts with card ref {ref!r}",
                )

    if parsed.fragment and not re.match(r"^[a-z0-9_-]{1,32}$", parsed.fragment):
        return None, None, f"target_url fragment #{parsed.fragment!r} contains invalid characters"

    tracked = f"https://goalworld.fun/{raw_path}?ref={ref}"
    if parsed.fragment:
        tracked = f"{tracked}#{parsed.fragment}"
    return surface, tracked, None


# ---------------------------------------------------------------------------
# Canon v7.1 + Brand-Boundary Ruleset Loader
# ---------------------------------------------------------------------------


def load_literary_guard_rules(
    canon_path: str,
    banned_path: str | None = DEFAULT_BANNED_PATH,
) -> tuple[list[lcc.CompiledRule], list[lcc.CompiledRule], lcc.CompiledCanonRuleset]:
    """Compile Canon v7.1 + banned_strings.json rules for literary distribution checks.

    Returns ``(block_rules, warn_rules, canon_ruleset)``.
    """
    try:
        canon_obj, _, _ = lcc._require_json_file(canon_path, "canon facts")
    except lcc.InputError as exc:
        raise CliInputError(str(exc)) from exc

    canon_res, rs = lcc.compile_canon_schema(canon_obj, canon_path)
    if rs is None or canon_res.errors > 0:
        detail = "; ".join(f.message for f in canon_res.findings[:3]) or "canon schema compile failed"
        raise CliInputError(f"Canon v7.1 schema invalid ({canon_path}): {detail}")

    block_rules: list[lcc.CompiledRule] = [
        rs.chapter_drift_rule,
        lcc.ES_CHAPTER_DRIFT_RULE,
        rs.pricing_drift_rule,
        *rs.kora_rules,
        lcc.ES_KORA_DRIFT_RULE,
        lcc.ES_KORA_NEGATION_RULE,
        rs.city_drift_rule,
        rs.ai_voice_rule,
        lcc.ES_AI_VOICE_RULE,
        rs.expansion_boast_rule,
        *rs.exact_date_rules,
        *lcc.ES_RELEASE_EXTRA_RULES,
        *rs.store_rules,
        *lcc.ES_STORE_EXTRA_RULES,
        *rs.claim_rules,
        *rs.lore_drift_rules,
        *lcc.ES_LORE_EXTRA_RULES,
        *rs.literary_brand_rules,
        *lcc.ES_BRAND_EXTRA_RULES,
        *rs.universe_spoiler_rules,
        *lcc.ES_SPOILER_EXTRA_RULES,
    ]
    warn_rules: list[lcc.CompiledRule] = []
    seen_ids = {r.id for r in block_rules}

    if banned_path and os.path.isfile(banned_path):
        try:
            banned_obj, _, _ = lcc._require_json_file(banned_path, "banned strings")
        except lcc.InputError as exc:
            raise CliInputError(str(exc)) from exc
        for entry in banned_obj.get("rules", []):
            rid = str(entry.get("id", "")).strip()
            pat = str(entry.get("pattern", ""))
            reason = str(entry.get("reason", "Banned string violation")).strip()
            sev = str(entry.get("severity", "block")).strip().lower()
            if not rid or not pat or rid in seen_ids:
                continue
            allow_rx = None
            if entry.get("allow_if_preceded_by"):
                allow_rx = re.compile(str(entry["allow_if_preceded_by"]), re.IGNORECASE)
            compiled = lcc.CompiledRule(
                id=rid,
                pattern=pat,
                reason=reason,
                regex=re.compile(pat, re.IGNORECASE),
                allow_regex=allow_rx,
            )
            seen_ids.add(rid)
            if sev == "warn":
                warn_rules.append(compiled)
            else:
                block_rules.append(compiled)

    return block_rules, warn_rules, rs


# ---------------------------------------------------------------------------
# Queue Validation & Deck Compilation
# ---------------------------------------------------------------------------


def validate_queue(
    queue_obj: Any,
    *,
    canon_path: str = DEFAULT_CANON_PATH,
    banned_path: str | None = DEFAULT_BANNED_PATH,
) -> tuple[list[CompiledCard], list[ValidationIssue], dict[str, Any]]:
    """Validate an intent-queue JSON object against Canon v7.1 and channel rules."""
    block_rules, warn_rules, _ = load_literary_guard_rules(canon_path, banned_path)
    issues: list[ValidationIssue] = []
    compiled_cards: list[CompiledCard] = []

    if not isinstance(queue_obj, Mapping):
        issues.append(
            ValidationIssue("<queue>", "error", "queue-root-invalid", "root", "Queue JSON root must be an object")
        )
        return compiled_cards, issues, {"total_cards": 0, "valid_cards": 0}

    cards_raw = queue_obj.get("cards")
    if not isinstance(cards_raw, list) or not cards_raw:
        issues.append(
            ValidationIssue("<queue>", "error", "queue-cards-empty", "cards", "Queue must contain a non-empty 'cards' array")
        )
        return compiled_cards, issues, {"total_cards": 0, "valid_cards": 0}

    # Scan queue-level metadata strings (including pricing) for canon/brand leaks (incl. entity/percent-decoded variants)
    for meta_key in ("campaign", "book_title", "author", "release_window", "structure"):
        val = queue_obj.get(meta_key)
        if isinstance(val, str) and val.strip():
            meta_variants = [val, html.unescape(val), urllib.parse.unquote(html.unescape(val))]
            _append_variant_hits(issues, "<queue>", meta_key, meta_variants, block_rules, "error")
            _append_variant_hits(issues, "<queue>", meta_key, meta_variants, warn_rules, "warning")
    pricing_meta = queue_obj.get("pricing")
    if pricing_meta is not None:
        pricing_blob = lcc.json_text_blob(pricing_meta)
        if pricing_blob.strip():
            p_variants = [pricing_blob, html.unescape(pricing_blob), urllib.parse.unquote(html.unescape(pricing_blob))]
            _append_variant_hits(issues, "<queue>", "pricing", p_variants, block_rules, "error")
            _append_variant_hits(issues, "<queue>", "pricing", p_variants, warn_rules, "warning")

    seen_ids: set[str] = set()
    seen_refs: set[str] = set()
    seen_reels: set[str] = set()

    for idx, raw in enumerate(cards_raw):
        fallback_id = f"cards[{idx}]"
        if not isinstance(raw, Mapping):
            issues.append(
                ValidationIssue(fallback_id, "error", "card-not-object", "card", "Card entry must be a JSON object")
            )
            continue

        card_id = str(raw.get("id") or "").strip() or fallback_id
        card_error_before = sum(1 for i in issues if i.severity == "error")

        if not isinstance(raw.get("id"), str) or not raw["id"].strip():
            issues.append(ValidationIssue(card_id, "error", "card-id-missing", "id", "Card must have a non-empty string 'id'"))
        elif card_id in seen_ids:
            issues.append(ValidationIssue(card_id, "error", "card-id-duplicate", "id", f"Duplicate card id {card_id!r}"))
        else:
            seen_ids.add(card_id)

        # Validate ref slug strictly against ^[a-z0-9][a-z0-9_-]{0,47}$
        ref_raw = raw.get("ref")
        ref = ref_raw.strip() if isinstance(ref_raw, str) else ""
        if not ref or not REF_RE.match(ref):
            issues.append(
                ValidationIssue(
                    card_id,
                    "error",
                    "ref-invalid",
                    "ref",
                    f"Invalid ref slug {ref_raw!r}; must match ^[a-z0-9][a-z0-9_-]{{0,47}}$",
                )
            )
        elif EMAIL_LIKE_RE.search(ref):
            issues.append(ValidationIssue(card_id, "error", "ref-pii", "ref", "Ref slug must not contain email/PII"))
        elif ref in seen_refs:
            issues.append(ValidationIssue(card_id, "error", "ref-duplicate", "ref", f"Duplicate ref slug {ref!r}"))
        else:
            seen_refs.add(ref)

        # Validate target_url strictly against https://goalworld.fun/(book|reader|dossier|press)
        surface, tracked_url, url_err = validate_target_url(str(raw.get("target_url") or ""), ref or "invalid")
        if url_err:
            issues.append(ValidationIssue(card_id, "error", "target-url-invalid", "target_url", url_err))

        # Validate reel pairing
        reel_id = str(raw.get("reel_id") or "").strip()
        reel_title = str(raw.get("reel_title") or "").strip()
        visual_asset = bool(raw.get("visual_asset", bool(reel_id)))
        craft_note = str(raw.get("craft_note") or "").strip()
        if reel_id:
            if not REEL_ID_RE.match(reel_id):
                issues.append(
                    ValidationIssue(
                        card_id,
                        "warning",
                        "reel-id-format",
                        "reel_id",
                        f"reel_id {reel_id!r} does not match canonical FC-R01..FC-R99 format",
                    )
                )
            elif reel_id in seen_reels:
                issues.append(
                    ValidationIssue(
                        card_id,
                        "warning",
                        "reel-id-duplicate",
                        "reel_id",
                        f"Duplicate reel pairing {reel_id!r} across multiple cards",
                    )
                )
            else:
                seen_reels.add(reel_id)

        # Explicit "Made with AI" craft disclosure required on visual cards
        if visual_asset and "made with ai" not in lcc.normalize_for_scan(craft_note).lower():
            issues.append(
                ValidationIssue(
                    card_id,
                    "error",
                    "craft-note-missing-made-with-ai",
                    "craft_note",
                    "Visual cards must include an explicit 'Made with AI' disclosure in craft_note",
                )
            )

        # Channel check
        channel = str(raw.get("channel") or "x").strip().lower()
        if channel not in ALLOWED_CHANNELS:
            issues.append(
                ValidationIssue(
                    card_id,
                    "warning",
                    "channel-unknown",
                    "channel",
                    f"Channel {channel!r} not in canonical set {sorted(ALLOWED_CHANNELS)}",
                )
            )

        # Compose & validate X post
        x_post_raw = raw.get("x_post")
        if not isinstance(x_post_raw, str) or not x_post_raw.strip():
            issues.append(ValidationIssue(card_id, "error", "x-post-missing", "x_post", "Card missing non-empty 'x_post'"))
            x_composed = ""
        else:
            x_stripped = x_post_raw.strip()
            embedded_urls = extract_urls(x_stripped)
            if tracked_url:
                if not embedded_urls:
                    x_composed = f"{x_stripped}\n{tracked_url}"
                else:
                    for u in embedded_urls:
                        if u != tracked_url:
                            issues.append(
                                ValidationIssue(
                                    card_id,
                                    "error",
                                    "x-post-url-mismatch",
                                    "x_post",
                                    f"URL {u!r} in x_post must match tracked URL {tracked_url!r}",
                                )
                            )
                    x_composed = x_stripped
            else:
                x_composed = x_stripped

        x_weighted = count_x_weighted_chars(x_composed)
        if x_weighted > X_MAX_WEIGHTED_CHARS:
            issues.append(
                ValidationIssue(
                    card_id,
                    "error",
                    "x-post-too-long",
                    "x_post",
                    f"X post exceeds {X_MAX_WEIGHTED_CHARS} weighted chars (got {x_weighted} with t.co=23 URL counting)",
                )
            )

        # Meta / Threads copy check
        meta_copy = str(raw.get("meta_threads_copy") or "").strip()
        if not meta_copy:
            issues.append(
                ValidationIssue(
                    card_id,
                    "warning",
                    "meta-copy-missing",
                    "meta_threads_copy",
                    "Card missing 'meta_threads_copy' (Meta/Threads clipboard button will fall back to x_post)",
                )
            )
            meta_copy_eff = x_composed
        else:
            meta_copy_eff = meta_copy
            if tracked_url:
                for u in extract_urls(meta_copy_eff):
                    if u != tracked_url:
                        issues.append(
                            ValidationIssue(
                                card_id,
                                "error",
                                "meta-copy-url-mismatch",
                                "meta_threads_copy",
                                f"URL {u!r} in meta_threads_copy must match tracked URL {tracked_url!r}",
                            )
                        )

        # Canon v7.1 + Brand-Boundary + Banned-Strings + Zero-PII scan across every card text field
        fields_to_scan = {
            "reel_title": reel_title,
            "pillar": str(raw.get("pillar") or ""),
            "craft_note": craft_note,
            "x_post": x_composed,
            "meta_threads_copy": meta_copy_eff,
            "cta_label": str(raw.get("cta_label") or ""),
            "notes": str(raw.get("notes") or ""),
            "target_url": str(raw.get("target_url") or ""),
            "ref": ref,
        }
        for fname, fval in fields_to_scan.items():
            if not fval:
                continue
            if EMAIL_LIKE_RE.search(fval):
                issues.append(
                    ValidationIssue(
                        card_id,
                        "error",
                        "card-pii-email",
                        fname,
                        "Distribution card copy must not contain raw email addresses / PII",
                    )
                )
            variants = [fval, html.unescape(fval), urllib.parse.unquote(html.unescape(fval))]
            _append_variant_hits(issues, card_id, fname, variants, block_rules, "error")
            _append_variant_hits(issues, card_id, fname, variants, warn_rules, "warning")

        card_error_after = sum(1 for i in issues if i.severity == "error")
        if card_error_after == card_error_before and surface and tracked_url:
            compiled_cards.append(
                CompiledCard(
                    id=card_id,
                    reel_id=reel_id,
                    reel_title=reel_title or card_id,
                    visual_asset=visual_asset,
                    craft_note=craft_note,
                    channel=channel,
                    pillar=str(raw.get("pillar") or "Campaign"),
                    surface=surface,
                    target_url=str(raw.get("target_url") or "").strip(),
                    ref=ref,
                    tracked_url=tracked_url,
                    source_tag=f"{surface}:{ref}",
                    x_post_composed=x_composed,
                    x_weighted_len=x_weighted,
                    x_intent_url=build_x_intent_url(x_composed),
                    meta_threads_copy=meta_copy_eff,
                    cta_label=str(raw.get("cta_label") or "Open link").strip(),
                )
            )

    errors = sum(1 for i in issues if i.severity == "error")
    warnings = sum(1 for i in issues if i.severity == "warning")
    summary = {
        "total_cards": len(cards_raw),
        "valid_cards": len(compiled_cards),
        "errors": errors,
        "warnings": warnings,
        "reels_paired": sorted(seen_reels),
        "surfaces": sorted({c.surface for c in compiled_cards}),
        "channels": sorted({c.channel for c in compiled_cards}),
    }
    return compiled_cards, issues, summary


def _append_rule_hits(
    issues: list[ValidationIssue],
    card_id: str,
    field: str,
    text: str,
    rules: Sequence[lcc.CompiledRule],
    severity: str,
) -> None:
    for hit in lcc._scan_rules(text, rules, target="intent_deck", rel_path=f"{card_id}.{field}", severity=severity):
        issues.append(
            ValidationIssue(
                card_id=card_id,
                severity=severity,
                code=hit.code,
                field=field,
                message=hit.message,
                excerpt=hit.excerpt,
            )
        )


def _append_variant_hits(
    issues: list[ValidationIssue],
    card_id: str,
    field: str,
    variants: Sequence[str],
    rules: Sequence[lcc.CompiledRule],
    severity: str,
) -> None:
    seen: set[tuple[str, str]] = set()
    for text in variants:
        if not text:
            continue
        for hit in lcc._scan_rules(text, rules, target="intent_deck", rel_path=f"{card_id}.{field}", severity=severity):
            key = (hit.code, hit.message.lower())
            if key in seen:
                continue
            seen.add(key)
            issues.append(
                ValidationIssue(
                    card_id=card_id,
                    severity=severity,
                    code=hit.code,
                    field=field,
                    message=hit.message,
                    excerpt=hit.excerpt,
                )
            )


# ---------------------------------------------------------------------------
# Self-Contained Static Local HTML Approval Deck Renderer
# ---------------------------------------------------------------------------


def _esc(value: str) -> str:
    """Strict HTML text & attribute escaping (&, <, >, quotes, U+2028, U+2029)."""
    return (
        html.escape(str(value), quote=True)
        .replace("\u2028", "&#x2028;")
        .replace("\u2029", "&#x2029;")
    )


def safe_json_for_html(value: Any) -> str:
    """Serialize JSON safe for embedding inside HTML / ``<script>`` contexts.

    Escapes ``&``, ``<``, ``>``, ``\\u2028``, and ``\\u2029`` as JSON unicode
    escapes so ``</script>`` breakout and JS line-separator injection cannot occur.
    """
    return (
        json.dumps(value, ensure_ascii=False)
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _refuse_symlink(path: str, label: str) -> None:
    """Refuse symlink paths (including dangling symlinks and trailing-slash forms)."""
    if not path:
        return
    trimmed = path.rstrip(os.sep)
    if os.altsep:
        trimmed = trimmed.rstrip(os.altsep)
    check_path = trimmed or path
    if os.path.islink(path) or os.path.islink(check_path):
        raise CliInputError(f"Refusing symlink path for {label}: {path}")


def _open_text_nofollow(
    path: str,
    mode: str,
    *,
    label: str,
    encoding: str = "utf-8",
    newline: str | None = None,
):
    """Open a regular file for reading or writing while refusing symlinks (O_NOFOLLOW)."""
    _refuse_symlink(path, label)
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    if mode == "r":
        flags = os.O_RDONLY | nofollow
    elif mode == "w":
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | nofollow
    else:
        raise ValueError(f"Unsupported mode: {mode!r}")
    try:
        fd = os.open(path, flags, 0o666)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise CliInputError(f"Refusing symlink path for {label}: {path}") from exc
        raise
    try:
        return os.fdopen(fd, mode, encoding=encoding, newline=newline)
    except Exception:
        os.close(fd)
        raise


def render_approval_deck_html(
    cards: Sequence[CompiledCard],
    queue_meta: Mapping[str, Any],
    *,
    generated_utc: str | None = None,
) -> str:
    """Render a zero-dependency, zero-cookie, zero-autopost local HTML Approval Deck.

    Security invariants:
      - Every dynamic value passes through ``_esc`` (escaping ``&``, ``<``, ``>``, quotes, ``U+2028``, ``U+2029``).
      - Zero dynamic values are interpolated into ``<script>`` code (and ``safe_json_for_html`` escapes ``<``, ``>``, ``&``, ``\\u2028``, ``\\u2029`` for any embedded JSON).
      - Strict CSP ``default-src 'none'`` blocks all network fetches/beacons.
      - Clipboard copy reads strictly from escaped ``data-copy-text`` attributes.
    """
    stamp = generated_utc or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    book_title = _esc(str(queue_meta.get("book_title") or "The Neural Wars: Fractured Code"))
    campaign = _esc(str(queue_meta.get("campaign") or "fc-v71-2027"))
    kit_form_id = _esc(str(queue_meta.get("kit_form_id") or "10366763"))
    release_window = _esc(str(queue_meta.get("release_window") or "2027"))

    channels = sorted({c.channel for c in cards})
    surfaces = sorted({c.surface for c in cards})
    reels_count = sum(1 for c in cards if c.reel_id)

    channel_btns = "".join(
        f'<button type="button" class="chip" data-filter-channel="{_esc(ch)}" aria-pressed="false">{_esc(ch.upper())}</button>'
        for ch in channels
    )
    surface_btns = "".join(
        f'<button type="button" class="chip" data-filter-surface="{_esc(sf)}" aria-pressed="false">/{_esc(sf.replace("es-", "es/"))}</button>'
        for sf in surfaces
    )

    card_blocks: list[str] = []
    for c in cards:
        pct = min(100, round((c.x_weighted_len / X_MAX_WEIGHTED_CHARS) * 100))
        meter_cls = "meter-warn" if c.x_weighted_len > 250 else "meter-ok"
        reel_badge = (
            f'<span class="badge badge-reel" title="Paired visual reel">{_esc(c.reel_id)}</span>'
            if c.reel_id
            else ""
        )
        ai_badge = (
            '<span class="badge badge-ai">Made with AI</span>'
            if c.visual_asset
            else ""
        )
        craft_html = (
            f'<p class="craft-note"><strong>Visual Craft Disclosure:</strong> {_esc(c.craft_note)}</p>'
            if c.craft_note
            else ""
        )
        safe_intent_url = (
            c.x_intent_url
            if isinstance(c.x_intent_url, str) and c.x_intent_url.startswith("https://x.com/intent/tweet?text=")
            else build_x_intent_url(c.x_post_composed)
        )
        card_blocks.append(
            f"""      <article class="deck-card" data-card-id="{_esc(c.id)}" data-channel="{_esc(c.channel)}" data-surface="{_esc(c.surface)}">
        <header class="card-head">
          <div class="badge-row">
            <span class="badge badge-id">{_esc(c.id)}</span>
            {reel_badge}
            <span class="badge badge-channel">{_esc(c.channel.upper())}</span>
            <span class="badge badge-surface">/{_esc(c.surface.replace("es-", "es/"))}</span>
            {ai_badge}
          </div>
          <label class="approve-toggle">
            <input type="checkbox" data-approve-box />
            <span>Session reviewed</span>
          </label>
        </header>

        <div class="card-title-row">
          <h2>{_esc(c.reel_title)}</h2>
          <span class="pillar">Pillar: {_esc(c.pillar)}</span>
        </div>

        <div class="attr-strip">
          <div class="attr-item">
            <span class="attr-k">Kit fields[source]</span>
            <code>{_esc(c.source_tag)}</code>
          </div>
          <div class="attr-item">
            <span class="attr-k">Tracked URL</span>
            <code class="url-code">{_esc(c.tracked_url)}</code>
          </div>
        </div>

        <div class="copy-grid">
          <section class="copy-box">
            <div class="copy-head">
              <h3>X Post (1-Tap Web Intent)</h3>
              <span class="char-meter {meter_cls}">{c.x_weighted_len} / {X_MAX_WEIGHTED_CHARS} chars (t.co) · {pct}%</span>
            </div>
            <pre class="copy-pre">{_esc(c.x_post_composed)}</pre>
            <div class="actions">
              <a class="btn btn-x" href="{_esc(safe_intent_url)}" target="_blank" rel="noopener noreferrer">Open in X (1-Tap Approve) &#8599;</a>
              <button type="button" class="btn btn-ghost" data-copy-text="{_esc(c.x_post_composed)}">Copy X Text</button>
            </div>
          </section>

          <section class="copy-box">
            <div class="copy-head">
              <h3>Meta / Threads Caption</h3>
              <span class="char-meter meter-neutral">{len(c.meta_threads_copy)} chars</span>
            </div>
            <pre class="copy-pre">{_esc(c.meta_threads_copy)}</pre>
            <div class="actions">
              <button type="button" class="btn btn-meta" data-copy-text="{_esc(c.meta_threads_copy)}">Copy for Meta / Threads</button>
              <button type="button" class="btn btn-ghost" data-copy-text="{_esc(c.tracked_url)}">Copy Tracked Link</button>
            </div>
          </section>
        </div>

        {craft_html}
      </article>"""
        )

    cards_html = "\n".join(card_blocks)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline';" />
  <meta name="referrer" content="no-referrer" />
  <title>Intent-Tap Approval Deck — {book_title}</title>
  <style>
    :root {{
      --bg: #07080d;
      --panel: #10131d;
      --panel-2: #161b29;
      --border: #252c40;
      --text: #f4f6fb;
      --muted: #9aa4b8;
      --indigo: #5b6cff;
      --indigo-glow: #3f00ff;
      --cyan: #38bdf8;
      --amber: #f5b041;
      --copper: #b87333;
      --green: #34d399;
      --font-sans: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      --font-mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: radial-gradient(circle at top right, rgba(63,0,255,0.16), transparent 42%), var(--bg);
      color: var(--text);
      font-family: var(--font-sans);
      line-height: 1.5;
    }}
    .wrap {{ max-width: 1180px; margin: 0 auto; padding: 28px 20px 64px; }}
    .hero {{
      background: linear-gradient(135deg, rgba(22,27,41,0.96), rgba(16,19,29,0.98));
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 24px 26px;
      margin-bottom: 22px;
    }}
    .eyebrow {{
      display: inline-flex;
      gap: 8px;
      align-items: center;
      font-size: 12px;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      color: var(--amber);
      font-weight: 700;
      margin-bottom: 8px;
    }}
    h1 {{ margin: 0 0 8px; font-size: clamp(1.45rem, 2.5vw, 2rem); letter-spacing: -0.02em; }}
    .subtitle {{ margin: 0 0 18px; color: var(--muted); max-width: 78ch; font-size: 0.95rem; }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
      gap: 12px;
    }}
    .kpi {{
      background: rgba(7,8,13,0.65);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 12px 14px;
    }}
    .kpi-label {{ display: block; font-size: 11px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); }}
    .kpi-val {{ display: block; font-size: 1.15rem; font-weight: 700; margin-top: 2px; }}
    .filter-bar {{
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      align-items: center;
      justify-content: space-between;
      margin-bottom: 18px;
      padding: 12px 14px;
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 12px;
    }}
    .chip-group {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }}
    .chip-label {{ font-size: 12px; color: var(--muted); margin-right: 4px; font-weight: 600; }}
    .chip {{
      background: var(--panel-2);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 999px;
      padding: 5px 12px;
      font-size: 12px;
      font-weight: 600;
      cursor: pointer;
    }}
    .chip[aria-pressed="true"] {{
      background: var(--indigo);
      border-color: var(--indigo);
      color: #fff;
    }}
    .count-note {{ font-size: 13px; color: var(--muted); font-family: var(--font-mono); }}
    .deck-list {{ display: grid; gap: 18px; }}
    .deck-card {{
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 20px;
      transition: border-color 0.15s ease;
    }}
    .deck-card.is-reviewed {{ border-color: var(--green); }}
    .card-head {{
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 10px;
    }}
    .badge-row {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }}
    .badge {{
      display: inline-block;
      padding: 3px 9px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 700;
      letter-spacing: 0.04em;
      font-family: var(--font-mono);
    }}
    .badge-id {{ background: #1e263b; color: #dbe4ff; }}
    .badge-reel {{ background: rgba(184,115,51,0.22); color: #ffd180; border: 1px solid rgba(245,176,65,0.4); }}
    .badge-channel {{ background: rgba(91,108,255,0.2); color: #c7d2fe; border: 1px solid rgba(91,108,255,0.45); }}
    .badge-surface {{ background: rgba(56,189,248,0.16); color: #bae6fd; }}
    .badge-ai {{ background: rgba(52,211,153,0.15); color: #6ee7b7; border: 1px solid rgba(52,211,153,0.35); }}
    .approve-toggle {{ display: inline-flex; gap: 6px; align-items: center; font-size: 12px; color: var(--muted); cursor: pointer; }}
    .card-title-row {{ display: flex; flex-wrap: wrap; gap: 10px; align-items: baseline; justify-content: space-between; margin-bottom: 12px; }}
    .card-title-row h2 {{ margin: 0; font-size: 1.15rem; }}
    .pillar {{ font-size: 12px; color: var(--amber); font-weight: 600; }}
    .attr-strip {{
      display: flex;
      flex-wrap: wrap;
      gap: 14px;
      background: rgba(7,8,13,0.65);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 10px 12px;
      margin-bottom: 14px;
      font-size: 12px;
    }}
    .attr-item {{ display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }}
    .attr-k {{ color: var(--muted); text-transform: uppercase; font-size: 11px; letter-spacing: 0.05em; }}
    code {{ font-family: var(--font-mono); color: #e2e8f0; background: rgba(255,255,255,0.06); padding: 2px 6px; border-radius: 5px; word-break: break-all; }}
    .copy-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(310px, 1fr)); gap: 14px; }}
    .copy-box {{
      background: var(--panel-2);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 14px;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
    }}
    .copy-head {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }}
    .copy-head h3 {{ margin: 0; font-size: 0.9rem; color: #dbe4ff; }}
    .char-meter {{ font-size: 11px; font-family: var(--font-mono); padding: 2px 7px; border-radius: 6px; }}
    .meter-ok {{ background: rgba(52,211,153,0.16); color: #6ee7b7; }}
    .meter-warn {{ background: rgba(245,176,65,0.2); color: #fde68a; }}
    .meter-neutral {{ background: rgba(148,163,184,0.16); color: #cbd5e1; }}
    .copy-pre {{
      margin: 0 0 12px;
      white-space: pre-wrap;
      word-break: break-word;
      font-family: var(--font-sans);
      font-size: 0.9rem;
      color: var(--text);
      background: rgba(7,8,13,0.55);
      border: 1px solid rgba(255,255,255,0.06);
      border-radius: 8px;
      padding: 11px;
      flex: 1;
    }}
    .actions {{ display: flex; flex-wrap: wrap; gap: 8px; }}
    .btn {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 6px;
      padding: 8px 13px;
      border-radius: 8px;
      font-size: 13px;
      font-weight: 600;
      text-decoration: none;
      cursor: pointer;
      border: 1px solid transparent;
    }}
    .btn-x {{ background: #f8fafc; color: #090c14; }}
    .btn-x:hover {{ background: #e2e8f0; }}
    .btn-meta {{ background: var(--indigo); color: #fff; }}
    .btn-meta:hover {{ background: #4c5df0; }}
    .btn-ghost {{ background: transparent; color: var(--text); border-color: var(--border); }}
    .btn-ghost:hover {{ border-color: var(--cyan); color: var(--cyan); }}
    .craft-note {{ margin: 12px 0 0; font-size: 12px; color: var(--muted); }}
    .toast {{
      position: fixed;
      right: 18px;
      bottom: 18px;
      background: #111827;
      color: #6ee7b7;
      border: 1px solid var(--green);
      padding: 10px 14px;
      border-radius: 10px;
      font-size: 13px;
      font-weight: 600;
      box-shadow: 0 10px 30px rgba(0,0,0,0.45);
    }}
    .footer-note {{ margin-top: 28px; font-size: 12px; color: var(--muted); text-align: center; }}
  </style>
</head>
<body>
  <div class="wrap">
    <header class="hero">
      <div class="eyebrow">Human-in-the-Loop Approval Deck &middot; Zero Auto-Post &middot; Zero Cookies &middot; Canon v7.1 Verified</div>
      <h1>{book_title} &mdash; Intent-Tap Deck</h1>
      <p class="subtitle">
        Local static operator deck for Nico. Every card below passed Canon v7.1, brand-boundary, and X t.co length validation.
        Nothing posts automatically: tapping an X link opens X&rsquo;s native composer for manual review; Meta/Threads buttons copy vetted captions locally.
      </p>
      <div class="kpi-grid">
        <div class="kpi"><span class="kpi-label">Verified Cards</span><span class="kpi-val">{len(cards)}</span></div>
        <div class="kpi"><span class="kpi-label">Paired Reels</span><span class="kpi-val">{reels_count}</span></div>
        <div class="kpi"><span class="kpi-label">Release Window</span><span class="kpi-val">{release_window}</span></div>
        <div class="kpi"><span class="kpi-label">Kit Waitlist Form</span><span class="kpi-val">#{kit_form_id}</span></div>
        <div class="kpi"><span class="kpi-label">Campaign / Generated</span><span class="kpi-val">{campaign}</span></div>
      </div>
    </header>

    <section class="filter-bar" aria-label="Deck filters">
      <div class="chip-group">
        <span class="chip-label">Channel:</span>
        <button type="button" class="chip" data-filter-channel="" aria-pressed="true">ALL</button>
        {channel_btns}
      </div>
      <div class="chip-group">
        <span class="chip-label">Surface:</span>
        <button type="button" class="chip" data-filter-surface="" aria-pressed="true">ALL</button>
        {surface_btns}
      </div>
      <span class="count-note" id="deck-count">{len(cards)} of {len(cards)} shown &middot; 0 reviewed</span>
    </section>

    <main class="deck-list" id="deck-list">
{cards_html}
    </main>

    <p class="footer-note">
      Generated {_esc(stamp)} by GoalWorld Intent-Tap CLI v{_esc(TOOL_VERSION)} &middot; Zero cookies, zero browser storage, zero network beacons, zero auto-posting.
    </p>
  </div>

  <div class="toast" id="copy-toast" role="status" aria-live="polite" hidden>Copied to clipboard</div>

  <script>
    (function () {{
      var state = {{ channel: "", surface: "" }};
      var cards = Array.prototype.slice.call(document.querySelectorAll(".deck-card"));
      var countEl = document.getElementById("deck-count");
      var toastEl = document.getElementById("copy-toast");
      var toastTimer = 0;

      function showToast(msg) {{
        if (!toastEl) return;
        toastEl.textContent = msg;
        toastEl.hidden = false;
        window.clearTimeout(toastTimer);
        toastTimer = window.setTimeout(function () {{ toastEl.hidden = true; }}, 2200);
      }}

      function updateView() {{
        var shown = 0;
        var reviewed = 0;
        cards.forEach(function (card) {{
          var okCh = !state.channel || card.getAttribute("data-channel") === state.channel;
          var okSf = !state.surface || card.getAttribute("data-surface") === state.surface;
          card.hidden = !(okCh && okSf);
          if (okCh && okSf) shown++;
          var box = card.querySelector("[data-approve-box]");
          var isRev = !!(box && box.checked);
          card.classList.toggle("is-reviewed", isRev);
          if (isRev) reviewed++;
        }});
        if (countEl) {{
          countEl.textContent = shown + " of " + cards.length + " shown \u00b7 " + reviewed + " reviewed";
        }}
      }}

      function bindChips(attr, key) {{
        var btns = Array.prototype.slice.call(document.querySelectorAll("[" + attr + "]"));
        btns.forEach(function (btn) {{
          btn.addEventListener("click", function () {{
            state[key] = btn.getAttribute(attr) || "";
            btns.forEach(function (b) {{ b.setAttribute("aria-pressed", b === btn ? "true" : "false"); }});
            updateView();
          }});
        }});
      }}

      bindChips("data-filter-channel", "channel");
      bindChips("data-filter-surface", "surface");

      cards.forEach(function (card) {{
        var box = card.querySelector("[data-approve-box]");
        if (box) box.addEventListener("change", updateView);
      }});

      function fallbackCopy(text) {{
        var ta = document.createElement("textarea");
        ta.value = text;
        ta.setAttribute("readonly", "");
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        try {{ document.execCommand("copy"); }} catch (_) {{}}
        document.body.removeChild(ta);
      }}

      document.querySelectorAll("[data-copy-text]").forEach(function (btn) {{
        btn.addEventListener("click", function () {{
          var text = btn.getAttribute("data-copy-text") || "";
          if (navigator.clipboard && navigator.clipboard.writeText) {{
            navigator.clipboard.writeText(text).then(function () {{
              showToast("Copied to clipboard (" + text.length + " chars)");
            }}, function () {{
              fallbackCopy(text);
              showToast("Copied to clipboard (" + text.length + " chars)");
            }});
          }} else {{
            fallbackCopy(text);
            showToast("Copied to clipboard (" + text.length + " chars)");
          }}
        }});
      }});
    }})();
  </script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# Zero-PII Kit CSV Attribution Rollup
# ---------------------------------------------------------------------------


FORMULA_INJECTION_CHARS = ("=", "+", "-", "@")


def sanitize_rollup_label(value: Any) -> str:
    """Neutralize CSV/Markdown formula-injection leading chars and cell breakouts.

    Prefixes any label whose first non-whitespace char is ``=``, ``+``, ``-``, or ``@``
    with a leading apostrophe (``'``), collapses control/newline chars, and escapes
    Markdown table/code delimiters. Idempotent on already-neutralized labels.
    """
    text = str(value if value is not None else "")
    text = re.sub(r"[\r\n\t\x00-\x1f\x7f]+", " ", text).strip()
    text = re.sub(r"(?<!\\)\|", r"\\|", text).replace("`", "'")
    if text and text[0] in FORMULA_INJECTION_CHARS:
        text = "'" + text
    return text


def parse_source_tag(raw_value: str | None) -> tuple[str, str, str, str, str]:
    """Parse a Kit ``fields[source]`` value strictly without retaining PII.

    Returns ``(kind, page, channel, hook_id, source_tag)`` where ``kind`` is one of:
      - ``"attributed"``          valid ``<page>:<ref>`` tag (e.g. ``reader:x-h01``)
      - ``"unattributed"``        empty or legacy default ``<page>-page`` (e.g. ``book-page``)
      - ``"invalid_or_redacted"`` malformed or PII-like string (never echoed!)
    """
    if raw_value is None:
        return ("unattributed", "unknown", "organic", "unattributed", "unattributed")
    val = raw_value.strip().lower()
    if not val:
        return ("unattributed", "unknown", "organic", "unattributed", "unattributed")

    # Never echo formula-injection prefixes, email addresses, or illegal characters
    if val[0] in FORMULA_INJECTION_CHARS or "@" in val or EMAIL_LIKE_RE.search(val):
        return ("invalid_or_redacted", "redacted", "redacted", "redacted", "redacted")

    if ":" in val:
        parts = val.split(":")
        if len(parts) != 2:
            return ("invalid_or_redacted", "redacted", "redacted", "redacted", "redacted")
        page, ref = parts[0], parts[1]
        if not PAGE_SLUG_RE.match(page) or not REF_RE.match(ref):
            return ("invalid_or_redacted", "redacted", "redacted", "redacted", "redacted")
        sep_match = re.match(r"^([a-z0-9]+)[-_]([a-z0-9_-]+)$", ref)
        if sep_match:
            channel, hook_id = sep_match.group(1), sep_match.group(2)
        else:
            channel, hook_id = ref, "direct"
        return (
            "attributed",
            sanitize_rollup_label(page),
            sanitize_rollup_label(channel),
            sanitize_rollup_label(hook_id),
            sanitize_rollup_label(f"{page}:{ref}"),
        )

    m_default = DEFAULT_PAGE_SOURCE_RE.match(val)
    if m_default:
        return (
            "unattributed",
            sanitize_rollup_label(m_default.group(1)),
            "organic",
            "default",
            sanitize_rollup_label(val),
        )

    if REF_RE.match(val):
        # Single clean legacy tag without page prefix
        clean_val = sanitize_rollup_label(val)
        return ("unattributed", "unknown", "organic", clean_val, clean_val)

    return ("invalid_or_redacted", "redacted", "redacted", "redacted", "redacted")


def rollup_kit_csv(csv_path: str) -> dict[str, Any]:
    """Compute a zero-PII attribution rollup from a Kit CSV export.

    Strictly inspects only allowlisted source / arc_interest columns and discards
    every other column (emails, names, IPs, IDs) immediately on read. Refuses
    symlink paths.
    """
    _refuse_symlink(csv_path, "--csv")
    if not os.path.isfile(csv_path):
        raise CliInputError(f"Kit CSV file not found: {csv_path}")

    try:
        with _open_text_nofollow(csv_path, "r", label="--csv", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            if not reader.fieldnames:
                raise CliInputError(f"Kit CSV has no header row: {csv_path}")

            header_map = {h.strip().lower(): h for h in reader.fieldnames if isinstance(h, str)}
            source_col = next((header_map[c] for c in SOURCE_COLUMN_CANDIDATES if c in header_map), None)
            if source_col is None:
                raise CliInputError(
                    f"Kit CSV missing required source column (expected one of {', '.join(SOURCE_COLUMN_CANDIDATES)})"
                )
            arc_col = next((header_map[c] for c in ARC_COLUMN_CANDIDATES if c in header_map), None)

            total_rows = 0
            attributed_rows = 0
            unattributed_rows = 0
            invalid_rows = 0
            arc_yes = 0

            by_channel: Counter[str] = Counter()
            by_page: Counter[str] = Counter()
            by_hook: Counter[tuple[str, str, str, str]] = Counter()

            for row in reader:
                total_rows += 1
                # Access ONLY allowlisted non-PII attribution columns; ignore all other columns.
                raw_source = row.get(source_col)
                kind, page, channel, hook_id, source_tag = parse_source_tag(raw_source)
                if kind == "attributed":
                    attributed_rows += 1
                elif kind == "unattributed":
                    unattributed_rows += 1
                else:
                    invalid_rows += 1

                by_channel[channel] += 1
                by_page[page] += 1
                by_hook[(source_tag, page, channel, hook_id)] += 1

                if arc_col is not None:
                    arc_val = (row.get(arc_col) or "").strip().lower()
                    if arc_val in {"yes", "true", "1", "y"}:
                        arc_yes += 1
    except OSError as exc:
        raise CliInputError(f"Unable to read Kit CSV ({csv_path}): {exc}") from exc
    except csv.Error as exc:
        raise CliInputError(f"Malformed CSV ({csv_path}): {exc}") from exc

    def _pct(count: int) -> float:
        return round((count / total_rows) * 100.0, 2) if total_rows else 0.0

    channels_out = [
        {"channel": ch, "count": cnt, "share_pct": _pct(cnt)}
        for ch, cnt in sorted(by_channel.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    pages_out = [
        {"page": pg, "count": cnt, "share_pct": _pct(cnt)}
        for pg, cnt in sorted(by_page.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    hooks_out = [
        {
            "source_tag": src_tag,
            "page": pg,
            "channel": ch,
            "hook_id": hk,
            "count": cnt,
            "share_pct": _pct(cnt),
        }
        for (src_tag, pg, ch, hk), cnt in sorted(by_hook.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    return {
        "schema_version": "1.0.0",
        "pii_excluded": True,
        "source_column_used": sanitize_rollup_label(source_col),
        "total_rows": total_rows,
        "attributed_rows": attributed_rows,
        "unattributed_rows": unattributed_rows,
        "invalid_or_redacted_rows": invalid_rows,
        "arc_interest_yes": arc_yes if arc_col is not None else None,
        "by_channel": channels_out,
        "by_page": pages_out,
        "by_hook": hooks_out,
    }


def format_rollup_markdown(report: Mapping[str, Any]) -> str:
    """Format a zero-PII attribution rollup report as concise GitHub-flavored Markdown."""
    lines = [
        "# Zero-PII Kit Attribution Rollup",
        "",
        f"- **Total rows processed:** {report['total_rows']}",
        f"- **Attributed (`<page>:<channel>-<id>`):** {report['attributed_rows']}",
        f"- **Unattributed / organic default:** {report['unattributed_rows']}",
        f"- **Invalid / redacted (never echoed):** {report['invalid_or_redacted_rows']}",
    ]
    if report.get("arc_interest_yes") is not None:
        lines.append(f"- **ARC interest (`yes` aggregate only):** {report['arc_interest_yes']}")
    lines.append("- **PII policy:** Zero emails, names, IPs, or subscriber IDs read or emitted.")
    lines.append("")

    lines.extend([
        "## By Channel",
        "",
        "| Channel | Signups | Share |",
        "| --- | ---: | ---: |",
    ])
    for item in report["by_channel"]:
        ch = sanitize_rollup_label(item["channel"])
        lines.append(f"| `{ch}` | {item['count']} | {item['share_pct']:.2f}% |")

    lines.extend([
        "",
        "## By Page",
        "",
        "| Page | Signups | Share |",
        "| --- | ---: | ---: |",
    ])
    for item in report["by_page"]:
        pg = sanitize_rollup_label(item["page"])
        lines.append(f"| `{pg}` | {item['count']} | {item['share_pct']:.2f}% |")

    lines.extend([
        "",
        "## By Hook ID",
        "",
        "| Source Tag | Page | Channel | Hook ID | Signups | Share |",
        "| --- | --- | --- | --- | ---: | ---: |",
    ])
    for item in report["by_hook"]:
        src_tag = sanitize_rollup_label(item["source_tag"])
        pg = sanitize_rollup_label(item["page"])
        ch = sanitize_rollup_label(item["channel"])
        hk = sanitize_rollup_label(item["hook_id"])
        lines.append(
            f"| `{src_tag}` | `{pg}` | `{ch}` | `{hk}` | {item['count']} | {item['share_pct']:.2f}% |"
        )
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------


def _cmd_build(args: argparse.Namespace) -> int:
    if args.out_html:
        _refuse_symlink(args.out_html, "--out-html")

    try:
        queue_obj, _, _ = lcc._require_json_file(args.queue, "intent queue")
    except lcc.InputError as exc:
        raise CliInputError(str(exc)) from exc

    cards, issues, summary = validate_queue(
        queue_obj,
        canon_path=args.canon,
        banned_path=None if args.no_banned_strings else args.banned_strings,
    )

    errors = summary["errors"]
    warnings = summary["warnings"]
    passed = errors == 0 and (not args.strict or warnings == 0)

    out_html_written: str | None = None
    if passed and args.out_html:
        html_doc = render_approval_deck_html(cards, queue_obj if isinstance(queue_obj, Mapping) else {})
        out_dir = os.path.dirname(os.path.abspath(args.out_html))
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        try:
            with _open_text_nofollow(args.out_html, "w", label="--out-html", encoding="utf-8") as fh:
                fh.write(html_doc)
        except OSError as exc:
            raise CliInputError(f"Unable to write HTML deck ({args.out_html}): {exc}") from exc
        out_html_written = args.out_html

    payload = {
        "status": "PASS" if passed else "FAIL",
        "strict": bool(args.strict),
        "queue": args.queue,
        "canon": args.canon,
        "out_html": out_html_written,
        "summary": summary,
        "issues": [i.to_dict() for i in issues],
        "cards": [c.to_dict() for c in cards],
    }

    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        status_label = "PASS" if passed else "FAIL"
        print(
            f"[{status_label}] Intent-Tap Deck: {summary['valid_cards']}/{summary['total_cards']} cards valid "
            f"({errors} error(s), {warnings} warning(s))"
        )
        if out_html_written:
            print(f"  HTML Approval Deck written: {out_html_written}")
        for issue in issues:
            loc = f"{issue.card_id}.{issue.field}"
            print(f"  [{issue.severity.upper()}] {issue.code} ({loc}): {issue.message}")

    return 0 if passed else 1


def _cmd_rollup(args: argparse.Namespace) -> int:
    report = rollup_kit_csv(args.csv)
    fmt = "json" if args.json else args.format
    if fmt == "json":
        rendered = json.dumps(report, indent=2, ensure_ascii=False)
    elif fmt == "markdown":
        rendered = format_rollup_markdown(report)
    else:
        rendered = format_rollup_markdown(report) + "\n```json\n" + json.dumps(report, indent=2, ensure_ascii=False) + "\n```\n"

    if args.out:
        _refuse_symlink(args.out, "--out")
        out_dir = os.path.dirname(os.path.abspath(args.out))
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        try:
            with _open_text_nofollow(args.out, "w", label="--out", encoding="utf-8") as fh:
                fh.write(rendered)
        except OSError as exc:
            raise CliInputError(f"Unable to write rollup output ({args.out}): {exc}") from exc
    print(rendered)
    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="intent_deck.py",
        description="GoalWorld Intent-Tap Approval Deck & Zero-Cookie Attribution Ledger CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser("build", help="Validate queue against Canon v7.1 and generate local HTML Approval Deck")
    p_build.add_argument("--queue", default=DEFAULT_QUEUE_PATH, help="Path to intent queue JSON")
    p_build.add_argument("--canon", default=DEFAULT_CANON_PATH, help="Path to canon/v7.1/canon_facts.json")
    p_build.add_argument("--banned-strings", default=DEFAULT_BANNED_PATH, help="Path to banned_strings.json")
    p_build.add_argument("--no-banned-strings", action="store_true", help="Skip banned_strings.json extra warnings")
    p_build.add_argument("--out-html", default="", help="Output path for self-contained static HTML Approval Deck")
    p_build.add_argument("--strict", action="store_true", help="Fail closed on any error or warning")
    p_build.add_argument("--json", action="store_true", help="Emit JSON report")
    p_build.set_defaults(func=_cmd_build)

    p_rollup = sub.add_parser("rollup", help="Generate zero-PII attribution rollup from a Kit CSV export")
    p_rollup.add_argument("--csv", required=True, help="Path to Kit subscriber CSV export")
    p_rollup.add_argument("--format", choices=("json", "markdown", "both"), default="markdown", help="Output format")
    p_rollup.add_argument("--json", action="store_true", help="Shorthand for --format json")
    p_rollup.add_argument("--out", default="", help="Optional output file path")
    p_rollup.set_defaults(func=_cmd_rollup)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except CliInputError as exc:
        print(f"[INPUT ERROR] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
