#!/usr/bin/env python3
"""
studio_pulse_gate.py — Brand-Partitioned Studio Pulse CI Gate (Canon v7.1).

Zero-dependency Python 3 stdlib gate validating:
  1. `goalworld_site/src/data/live-feed.json` schema & required fields
  2. Explicit `"domain": "literary" | "cinema" | "sandbox"` partitioning & domain-to-kind integrity
  3. Zero Canon v7.1 / brand / crypto / stale hackathon / Gate-2 leaks on `literary` & `cinema` entries
  4. Zero forbidden financial/mainnet claims on `sandbox` entries (per `canon_facts.json` Play policy)
  5. Strict descending chronological ordering of entries by `updated` date
  6. Optional verification of built `dist/` `.live-board` pre-renders (zero `sandbox` entries on literary boards)

Usage:
  python3 goalworld_site/tools/studio_pulse_gate.py [--feed PATH] [--canon PATH] [--dist DIR] [--strict] [--json]

Exit codes:
  0 = PASS (zero errors, and zero warnings under --strict)
  1 = FAIL (schema, domain, brand-wall, canon, or ordering failure; or warnings under --strict)
  2 = Usage / missing required input / malformed JSON error
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime
import errno
import json
import os
import re
import stat
import sys
import unicodedata
from pathlib import Path
from typing import Any, Mapping, Sequence

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

GATE_VERSION = "1.0.0"

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SITE_DIR = os.path.dirname(TOOLS_DIR)
DEFAULT_REPO_ROOT = os.path.dirname(DEFAULT_SITE_DIR)
DEFAULT_FEED_PATH = os.path.join(DEFAULT_SITE_DIR, "src", "data", "live-feed.json")
DEFAULT_CANON_PATH = os.path.join(DEFAULT_REPO_ROOT, "canon", "v7.1", "canon_facts.json")
DEFAULT_DIST_DIR = os.path.join(DEFAULT_SITE_DIR, "dist")

VALID_DOMAINS = frozenset({"literary", "cinema", "sandbox"})
LITERARY_VISIBLE_DOMAINS = frozenset({"literary", "cinema"})
VALID_STATUSES = frozenset({"wip", "submitted", "shipped", "hold"})
VALID_KINDS = frozenset({"book", "film", "product", "ops", "hackathon"})

DOMAIN_ALLOWED_KINDS: dict[str, frozenset[str]] = {
    "literary": frozenset({"book"}),
    "cinema": frozenset({"film"}),
    "sandbox": frozenset({"product", "ops", "hackathon"}),
}

ISO_DATE_RE = re.compile(r"\A([0-9]{4})-([0-9]{2})-([0-9]{2})\Z", re.ASCII)
SLUG_ID_RE = re.compile(r"\A[a-z0-9]+(?:-[a-z0-9]+)*\Z", re.ASCII)
INVISIBLE_CHARS_RE = re.compile(
    "[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f\u202a-\u202e"
    "\u2060-\u2064\u2066-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0\U000e0000-\U000e007f]"
)
UNICODE_DASHES_RE = re.compile("[\u2010-\u2015\u2043\u2212\u2e3a\u2e3b\ufe58\ufe63\uff0d]")

# Stale hackathon & internal editorial gate clutter forbidden on literary/cinema pulse entries
LITERARY_PULSE_CLUTTER_RULES: tuple[tuple[str, str, str], ...] = (
    (
        "pulse-stale-hackathon",
        r"\b(?:hackathons?|PixLight|Vultr|Nebius|Qloo|Paradigm|GPU\s+World|MatchMind|Agent\s+Rush)\b",
        "Stale hackathon clutter forbidden on literary/cinema Studio Pulse entries",
    ),
    (
        "pulse-internal-gate-jargon",
        r"\b(?:Gate\s*[123]|G[123]\s+(?:signed|sign[- ]?off|manuscript)|G2\b)\b",
        "Internal editorial gate jargon (Gate-2/G2) forbidden on public literary/cinema entries",
    ),
    (
        "pulse-internal-ops-jargon",
        r"\b(?:Android\s+Bridge|VPS|daemon|Honcho|containerized\s+agent)\b",
        "Internal ops/infrastructure clutter forbidden on literary/cinema Studio Pulse entries",
    ),
)

LIVE_BOARD_BLOCK_RE = re.compile(
    r'<div\s+class="live-board"([^>]*data-live-feed[^>]*)>([\s\S]*?)</div>',
    re.IGNORECASE,
)


class PulseInputError(Exception):
    """Raised when feed or canon JSON cannot be read/parsed (exit 2)."""


@dataclasses.dataclass
class Finding:
    severity: str  # "error" | "warning"
    code: str
    item_id: str
    message: str
    excerpt: str = ""

    def to_dict(self) -> dict[str, str]:
        out = {
            "severity": self.severity,
            "code": self.code,
            "item_id": self.item_id,
            "message": self.message,
        }
        if self.excerpt:
            out["excerpt"] = self.excerpt
        return out


def normalize_text(text: str) -> str:
    if not text:
        return text
    out = unicodedata.normalize("NFKC", text)
    out = INVISIBLE_CHARS_RE.sub("", out)
    return UNICODE_DASHES_RE.sub("-", out)


def _parse_iso_date(val: Any) -> datetime.date | None:
    if not isinstance(val, str):
        return None
    m = ISO_DATE_RE.match(val)
    if not m:
        return None
    try:
        parsed = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None
    return parsed if parsed.isoformat() == val else None


def _is_canonical_domain(val: Any) -> bool:
    return (
        isinstance(val, str)
        and val.isascii()
        and val == val.strip()
        and val == val.lower()
        and val in VALID_DOMAINS
    )


def _strip_trailing_sep(path: str) -> str:
    stripped = path.rstrip(os.sep)
    if os.altsep:
        stripped = stripped.rstrip(os.altsep)
    return stripped or path


def _reject_symlink(path: str, label: str) -> str:
    clean = _strip_trailing_sep(path)
    if Path(clean).is_symlink() or os.path.islink(clean):
        raise PulseInputError(f"refusing symlink path for {label}: {path}")
    return clean


def _read_text_nofollow(path: str, label: str) -> str:
    clean = _reject_symlink(path, label)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(clean, flags)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise PulseInputError(f"refusing symlink path for {label}: {path}") from exc
        if exc.errno == errno.ENOENT:
            raise PulseInputError(f"required {label} not found: {path}") from exc
        raise PulseInputError(f"failed to open {label} ({path}): {exc}") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise PulseInputError(f"required {label} is not a regular file: {path}")
        with os.fdopen(fd, "r", encoding="utf-8") as fh:
            fd = -1
            return fh.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise PulseInputError(f"failed to read {label} ({path}): {exc}") from exc
    finally:
        if fd >= 0:
            os.close(fd)


def _check_dist_dir_nofollow(dist_dir: str, label: str = "--dist") -> bool:
    clean = _reject_symlink(dist_dir, label)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_DIRECTORY", 0)
    try:
        fd = os.open(clean, flags)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise PulseInputError(f"refusing symlink path for {label}: {dist_dir}") from exc
        if exc.errno == errno.ENOENT:
            return False
        if exc.errno == errno.ENOTDIR:
            raise PulseInputError(f"{label} path is not a directory: {dist_dir}") from exc
        raise PulseInputError(f"failed to open {label} ({dist_dir}): {exc}") from exc
    os.close(fd)
    return True


def _snippet(text: str, start: int, end: int, radius: int = 44) -> str:
    lo = max(0, start - radius)
    hi = min(len(text), end + radius)
    return re.sub(r"\s+", " ", text[lo:hi]).strip()


def _load_json(path: str, label: str) -> Any:
    raw = _read_text_nofollow(path, label)
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise PulseInputError(f"failed to load {label} ({path}): {exc}") from exc


def _collect_literary_rules(canon: Mapping[str, Any]) -> list[tuple[str, re.Pattern[str], str]]:
    rules: list[tuple[str, re.Pattern[str], str]] = []

    def add(rid: str, pattern: str, reason: str) -> None:
        rules.append((rid, re.compile(pattern, re.IGNORECASE), reason))

    # 1. Literary brand boundary (GoalChain, Solana, crypto, wallet, token, NFT, Matchday, Devnet, etc.)
    for r in canon.get("brand_boundaries", {}).get("literary", {}).get("forbidden_rules", []):
        add(str(r["id"]), str(r["pattern"]), str(r["reason"]))

    # 2. Release dates, store names, unverified claims
    rel = canon.get("release", {})
    for group in ("forbidden_exact_date_rules", "forbidden_store_rules", "forbidden_claim_rules"):
        for r in rel.get(group, []):
            add(str(r["id"]), str(r["pattern"]), str(r["reason"]))

    # 3. Structure, pricing, world city, Kora relationship, disclosures, spoilers
    struct_pat = canon.get("structure", {}).get("forbidden_chapter_count_pattern")
    if struct_pat:
        add("canon-chapter-count", str(struct_pat), "Wrong chapter count (Canon v7.1 locks 15 chapters + epilogue)")

    price_pat = canon.get("pricing", {}).get("forbidden_price_pattern")
    if price_pat:
        add("canon-price-drift", str(price_pat), "Non-canonical price (Canon v7.1 locks $0.99 / $3.99)")

    city_pat = canon.get("world", {}).get("city", {}).get("forbidden_pattern")
    if city_pat:
        add("canon-neo-veridia", str(city_pat), "Obsolete city name (must be Neo-Citania)")

    for r in canon.get("world", {}).get("forbidden_lore_rules", []):
        add(str(r["id"]), str(r["pattern"]), str(r["reason"]))

    for rel_item in canon.get("relationships", []):
        if rel_item.get("forbidden_pattern"):
            add(f"canon-{rel_item['id']}-drift", str(rel_item["forbidden_pattern"]), str(rel_item.get("description", "Relationship drift")))
        if rel_item.get("negated_relation_pattern"):
            add(f"canon-{rel_item['id']}-negated", str(rel_item["negated_relation_pattern"]), "Negated canonical relationship")

    disc = canon.get("disclosures", {})
    if disc.get("forbidden_ai_voice_pattern"):
        add("policy-ai-voice", str(disc["forbidden_ai_voice_pattern"]), "AI voices forbidden by GoalWorld policy")
    if disc.get("forbidden_expansion_boast_pattern"):
        add("trust-17k-74k", str(disc["forbidden_expansion_boast_pattern"]), "Forbidden 17k->74k boast")

    for r in canon.get("spoiler_guards", {}).get("universe_forbidden_rules", []):
        add(str(r["id"]), str(r["pattern"]), str(r["reason"]))

    # 4. Studio Pulse literary/cinema clutter rules
    for rid, pat, reason in LITERARY_PULSE_CLUTTER_RULES:
        add(rid, pat, reason)

    return rules


def _collect_sandbox_play_rules(
    canon: Mapping[str, Any],
) -> tuple[list[tuple[str, re.Pattern[str], str]], re.Pattern[str] | None]:
    play_cfg = canon.get("brand_boundaries", {}).get("goalchain_play", {})
    allow_pat = play_cfg.get("allow_if_preceded_by")
    allow_rx = re.compile(str(allow_pat), re.IGNORECASE) if allow_pat else None
    rules: list[tuple[str, re.Pattern[str], str]] = []
    for r in play_cfg.get("forbidden_rules", []):
        rules.append((str(r["id"]), re.compile(str(r["pattern"]), re.IGNORECASE), str(r["reason"])))
    return rules, allow_rx


def _audit_dist_boards(
    dist_dir: str,
    sandbox_ids: set[str],
    sandbox_titles: set[str],
) -> tuple[dict[str, Any], list[Finding]]:
    findings: list[Finding] = []
    checked_pages: list[str] = []
    boards_checked = 0

    if not _check_dist_dir_nofollow(dist_dir, "--dist"):
        return {"dist_checked": False, "pages_checked": [], "boards_checked": 0}, findings

    target_pages = ("index.html", "live.html", "book.html", "universe.html", "cinema.html", "press.html")
    for fname in target_pages:
        fpath = os.path.join(dist_dir, fname)
        _reject_symlink(fpath, f"--dist/{fname}")
        if not os.path.exists(fpath):
            continue
        checked_pages.append(fname)
        html_text = _read_text_nofollow(fpath, f"--dist/{fname}")
        for m in LIVE_BOARD_BLOCK_RE.finditer(html_text):
            boards_checked += 1
            attrs, inner = m.group(1), m.group(2)
            if re.search(r'data-domain\s*=\s*["\']\s*sandbox\s*["\']', inner, re.IGNORECASE):
                findings.append(
                    Finding(
                        severity="error",
                        code="dist-sandbox-leak",
                        item_id=fname,
                        message=f"Built {fname} .live-board contains a sandbox entry (data-domain='sandbox').",
                    )
                )
            for title in sandbox_titles:
                if title and title.lower() in inner.lower():
                    findings.append(
                        Finding(
                            severity="error",
                            code="dist-sandbox-title-leak",
                            item_id=fname,
                            message=f"Built {fname} .live-board leaked sandbox item title {title!r}.",
                        )
                    )
            if fname in ("book.html", "universe.html", "cinema.html", "press.html"):
                if "data-domains=" not in attrs or "sandbox" in attrs.lower():
                    findings.append(
                        Finding(
                            severity="error",
                            code="dist-literary-board-unpartitioned",
                            item_id=fname,
                            message=f"Literary page {fname} .live-board lacks strict literary/cinema domain lock.",
                        )
                    )

    return {
        "dist_checked": True,
        "pages_checked": checked_pages,
        "boards_checked": boards_checked,
        "sandbox_ids_guarded": len(sandbox_ids),
    }, findings


def audit_studio_pulse(
    feed_path: str = DEFAULT_FEED_PATH,
    *,
    canon_path: str = DEFAULT_CANON_PATH,
    dist_dir: str | None = DEFAULT_DIST_DIR,
    require_dist: bool = False,
    strict: bool = False,
) -> dict[str, Any]:
    feed = _load_json(feed_path, "--feed (live-feed.json)")
    canon = _load_json(canon_path, "--canon (canon_facts.json)")
    dist_exists = _check_dist_dir_nofollow(dist_dir, "--dist") if dist_dir else False

    findings: list[Finding] = []
    if not isinstance(feed, Mapping):
        findings.append(Finding("error", "schema-root-object", "<root>", "live-feed.json root must be a JSON object"))
        return {
            "tool": "studio_pulse_gate",
            "version": GATE_VERSION,
            "status": "FAIL",
            "strict": strict,
            "summary": {"total_items": 0, "errors": 1, "warnings": 0, "domains": {}},
            "findings": [f.to_dict() for f in findings],
        }

    feed_updated = _parse_iso_date(feed.get("updated"))
    if feed_updated is None:
        findings.append(
            Finding(
                "error",
                "schema-updated-invalid",
                "<root>",
                f"Top-level 'updated' must be a valid YYYY-MM-DD date (got {feed.get('updated')!r}).",
            )
        )

    top_domains = feed.get("domains")
    if top_domains is not None:
        if not isinstance(top_domains, list) or not all(_is_canonical_domain(d) for d in top_domains):
            findings.append(
                Finding(
                    "error",
                    "schema-domain-invalid",
                    "<root>",
                    f"Top-level 'domains' entries must be canonical lowercase values in {sorted(VALID_DOMAINS)} (got {top_domains!r}).",
                )
            )

    items = feed.get("items")
    if not isinstance(items, list) or not items:
        findings.append(Finding("error", "schema-items-empty", "<root>", "'items' must be a non-empty JSON array."))
        items = []

    literary_rules = _collect_literary_rules(canon)
    play_rules, play_allow_rx = _collect_sandbox_play_rules(canon)

    seen_ids: set[str] = set()
    domain_counts: dict[str, int] = {"literary": 0, "cinema": 0, "sandbox": 0}
    sandbox_ids: set[str] = set()
    sandbox_titles: set[str] = set()
    prev_date: datetime.date | None = None
    prev_id: str = ""

    for idx, raw_item in enumerate(items):
        if not isinstance(raw_item, Mapping):
            findings.append(Finding("error", "schema-item-object", f"items[{idx}]", "Feed item must be a JSON object."))
            continue

        item_id = raw_item.get("id")
        label = str(item_id) if isinstance(item_id, str) and item_id.strip() else f"items[{idx}]"

        # 1. Required fields & types
        if not isinstance(item_id, str) or not SLUG_ID_RE.match(item_id):
            findings.append(
                Finding("error", "schema-id-invalid", label, f"Invalid item id {item_id!r} (expected lowercase slug).")
            )
        elif item_id in seen_ids:
            findings.append(Finding("error", "schema-id-duplicate", label, f"Duplicate item id {item_id!r}."))
        else:
            seen_ids.add(item_id)

        title = raw_item.get("title")
        if not isinstance(title, str) or len(title.strip()) < 3:
            findings.append(Finding("error", "schema-title-invalid", label, "Item 'title' must be a non-empty string."))
            title = ""

        blurb = raw_item.get("blurb")
        if not isinstance(blurb, str) or len(blurb.strip()) < 10:
            findings.append(Finding("error", "schema-blurb-invalid", label, "Item 'blurb' must be a descriptive string."))
            blurb = ""

        domain = raw_item.get("domain")
        if not _is_canonical_domain(domain):
            findings.append(
                Finding(
                    "error",
                    "schema-domain-invalid",
                    label,
                    (
                        f"Item 'domain' must be a canonical lowercase value in {sorted(VALID_DOMAINS)} "
                        f"with no padding/casing drift (got {domain!r})."
                    ),
                )
            )
            domain = ""
        else:
            domain_counts[domain] += 1

        status = raw_item.get("status")
        if not isinstance(status, str) or status not in VALID_STATUSES:
            findings.append(
                Finding(
                    "error",
                    "schema-status-invalid",
                    label,
                    f"Item 'status' must be one of {sorted(VALID_STATUSES)} (got {status!r}).",
                )
            )

        kind = raw_item.get("kind")
        if not isinstance(kind, str) or kind not in VALID_KINDS:
            findings.append(
                Finding(
                    "error",
                    "schema-kind-invalid",
                    label,
                    f"Item 'kind' must be one of {sorted(VALID_KINDS)} (got {kind!r}).",
                )
            )
        elif domain and kind not in DOMAIN_ALLOWED_KINDS[domain]:
            findings.append(
                Finding(
                    "error",
                    "domain-kind-mismatch",
                    label,
                    f"Item in domain {domain!r} has incompatible kind {kind!r} "
                    f"(allowed: {sorted(DOMAIN_ALLOWED_KINDS[domain])}).",
                )
            )

        url = raw_item.get("url")
        if url is not None:
            if not isinstance(url, str) or not (url.startswith("/") or url.startswith("https://")):
                findings.append(
                    Finding(
                        "error",
                        "schema-url-invalid",
                        label,
                        f"Item 'url' must be null, relative '/...', or 'https://...' (got {url!r}).",
                    )
                )

        if "provisional" not in raw_item or not isinstance(raw_item.get("provisional"), bool):
            findings.append(
                Finding("error", "schema-provisional-invalid", label, "Item 'provisional' must be a boolean.")
            )

        deadline = raw_item.get("deadline")
        if deadline is not None:
            if not isinstance(deadline, str) or _parse_iso_date(deadline[:10]) is None:
                findings.append(
                    Finding(
                        "error",
                        "schema-deadline-invalid",
                        label,
                        f"Item 'deadline' must be null or start with a valid ISO-8601 YYYY-MM-DD date (got {deadline!r}).",
                    )
                )

        item_date = _parse_iso_date(raw_item.get("updated"))
        if item_date is None:
            findings.append(
                Finding(
                    "error",
                    "schema-item-updated-invalid",
                    label,
                    f"Item 'updated' must be a valid YYYY-MM-DD date (got {raw_item.get('updated')!r}).",
                )
            )
        else:
            if feed_updated is not None and item_date > feed_updated:
                findings.append(
                    Finding(
                        "error",
                        "chrono-item-newer-than-feed",
                        label,
                        f"Item updated date {item_date.isoformat()} is newer than top-level updated {feed_updated.isoformat()}.",
                    )
                )
            if prev_date is not None and item_date > prev_date:
                findings.append(
                    Finding(
                        "error",
                        "chrono-out-of-order",
                        label,
                        f"Items must be ordered chronologically descending: {label} ({item_date.isoformat()}) "
                        f"appears after older item {prev_id} ({prev_date.isoformat()}).",
                    )
                )
            prev_date = item_date
            prev_id = label

        # 2. Domain-specific Canon & Brand Wall enforcement
        combined = normalize_text(f"{label} | {title} | {blurb} | {url or ''}")
        if domain in LITERARY_VISIBLE_DOMAINS:
            seen_hits: set[tuple[str, str]] = set()
            for rid, rx, reason in literary_rules:
                for m in rx.finditer(combined):
                    hit = m.group(0)
                    key = (rid, hit.lower())
                    if key in seen_hits:
                        continue
                    seen_hits.add(key)
                    findings.append(
                        Finding(
                            severity="error",
                            code=rid,
                            item_id=label,
                            message=f"[{domain}] {reason} (matched {hit!r})",
                            excerpt=_snippet(combined, m.start(), m.end()),
                        )
                    )
            if domain == "cinema" and "made with ai" not in combined.lower():
                findings.append(
                    Finding(
                        severity="warning",
                        code="cinema-ai-label-missing",
                        item_id=label,
                        message="Cinema entry should explicitly include the GoalWorld 'Made with AI' disclosure.",
                    )
                )
        elif domain == "sandbox":
            sandbox_ids.add(label)
            if title:
                sandbox_titles.add(title)
            if isinstance(url, str) and url.startswith(("/book", "/universe")):
                findings.append(
                    Finding(
                        severity="error",
                        code="sandbox-literary-url-crosslink",
                        item_id=label,
                        message=f"Sandbox entry must not link into literary surface {url!r}.",
                    )
                )
            for rid, rx, reason in play_rules:
                for m in rx.finditer(combined):
                    if play_allow_rx is not None:
                        prefix = combined[max(0, m.start() - 80) : m.start()]
                        if play_allow_rx.search(prefix):
                            continue
                    findings.append(
                        Finding(
                            severity="error",
                            code=rid,
                            item_id=label,
                            message=f"[sandbox] {reason} (matched {m.group(0)!r})",
                            excerpt=_snippet(combined, m.start(), m.end()),
                        )
                    )

    if domain_counts["literary"] == 0:
        findings.append(
            Finding("error", "partition-missing-literary", "<feed>", "Feed must contain at least one 'literary' milestone.")
        )
    if domain_counts["cinema"] == 0:
        findings.append(
            Finding("error", "partition-missing-cinema", "<feed>", "Feed must contain at least one 'cinema' milestone.")
        )

    dist_metrics: dict[str, Any] = {"dist_checked": False, "pages_checked": [], "boards_checked": 0}
    if dist_dir:
        if dist_exists:
            dist_metrics, dist_findings = _audit_dist_boards(dist_dir, sandbox_ids, sandbox_titles)
            findings.extend(dist_findings)
        elif require_dist:
            findings.append(
                Finding("error", "dist-missing", "<dist>", f"Required dist directory not found: {dist_dir}")
            )

    errors = sum(1 for f in findings if f.severity == "error")
    warnings = sum(1 for f in findings if f.severity == "warning")
    if errors > 0 or (strict and warnings > 0):
        gate_status = "FAIL"
    elif warnings > 0:
        gate_status = "WARN"
    else:
        gate_status = "PASS"

    return {
        "tool": "studio_pulse_gate",
        "version": GATE_VERSION,
        "status": gate_status,
        "strict": strict,
        "feed_path": feed_path,
        "canon_version": canon.get("canon_version"),
        "summary": {
            "total_items": len(items),
            "domains": domain_counts,
            "literary_visible_items": domain_counts["literary"] + domain_counts["cinema"],
            "sandbox_partitioned_items": domain_counts["sandbox"],
            "errors": errors,
            "warnings": warnings,
            "dist": dist_metrics,
        },
        "findings": [f.to_dict() for f in findings],
    }


def print_human_report(report: Mapping[str, Any]) -> None:
    s = report["summary"]
    d = s["domains"]
    print("\n" + "=" * 78)
    print(f"STUDIO PULSE BRAND-PARTITION GATE (Canon v{report.get('canon_version')})")
    print(
        f"Status: {report['status']} | Total: {s['total_items']} "
        f"(literary={d.get('literary', 0)}, cinema={d.get('cinema', 0)}, sandbox={d.get('sandbox', 0)}) | "
        f"Errors: {s['errors']} | Warnings: {s['warnings']}"
    )
    dist_info = s.get("dist", {})
    if dist_info.get("dist_checked"):
        print(
            f"Dist check: {len(dist_info.get('pages_checked', []))} page(s), "
            f"{dist_info.get('boards_checked', 0)} .live-board(s) verified clean"
        )
    print("=" * 78)
    if report["findings"]:
        for f in report["findings"]:
            tag = "ERROR" if f["severity"] == "error" else "WARN "
            print(f"  [{tag}] ({f['code']}) {f['item_id']}: {f['message']}")
            if f.get("excerpt"):
                print(f"          excerpt: {f['excerpt']}")
    else:
        print("  All schema, domain-partition, Canon v7.1 brand-wall, and ordering checks passed.")
    print("=" * 78 + "\n")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Brand-Partitioned Studio Pulse CI Gate (Canon v7.1)")
    parser.add_argument("--feed", default=DEFAULT_FEED_PATH, help=f"Path to live-feed.json (default: {DEFAULT_FEED_PATH})")
    parser.add_argument("--canon", default=DEFAULT_CANON_PATH, help=f"Path to canon_facts.json (default: {DEFAULT_CANON_PATH})")
    parser.add_argument("--dist", default=DEFAULT_DIST_DIR, help=f"Path to built dist/ dir (default: {DEFAULT_DIST_DIR})")
    parser.add_argument("--no-dist", action="store_true", help="Skip built dist/ .live-board inspection")
    parser.add_argument("--require-dist", action="store_true", help="Fail if --dist directory does not exist")
    parser.add_argument("--strict", action="store_true", help="Fail (exit 1) on warnings as well as errors")
    parser.add_argument("--json", dest="as_json", action="store_true", help="Emit deterministic JSON report")
    args = parser.parse_args(argv)

    try:
        report = audit_studio_pulse(
            args.feed,
            canon_path=args.canon,
            dist_dir=None if args.no_dist else args.dist,
            require_dist=args.require_dist,
            strict=args.strict,
        )
    except PulseInputError as exc:
        if args.as_json:
            print(json.dumps({"tool": "studio_pulse_gate", "status": "INPUT_ERROR", "error": str(exc)}, ensure_ascii=False))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.as_json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print_human_report(report)

    return 0 if report["status"] in ("PASS", "WARN") else 1


if __name__ == "__main__":
    raise SystemExit(main())
