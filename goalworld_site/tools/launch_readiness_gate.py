#!/usr/bin/env python3
"""Fractured Code & GoalWorld Launch Readiness Gate CLI.

Unified, zero-dependency (Python 3 stdlib only) pre-deploy verification harness
for ``goalworld_site/`` that validates all 7 launch-blocking invariants in a
single command before any future deploy:

  1. build                Fresh site build (optional --build) & placeholder sanity
  2. site_health          site_health_audit.py --strict (SEO, a11y, canon, funnel, assets)
  3. links                check_links.py (internal links, assets, #anchors)
  4. banned_strings       check_banned_strings.py --strict (zero blocks; zero reader hits)
  5. seo_structured_data  JSON-LD (@context/@type), sitemap.xml parity, robots.txt, llms.txt
  6. press_kit_zip        Pure-Python zipfile integrity, path-traversal guard, media & zero leaks
  7. kit_book_funnel      Kit form 10366763, double opt-in & Canon v7.1 on book.html/universe.html

Usage:
  python3 goalworld_site/tools/launch_readiness_gate.py [dist_dir] [--build] [--strict] [--json]
                                                        [--press-zip PATH] [--site-dir PATH]

Exit codes:
  0 = PASS (0 errors; and 0 warnings when --strict is set)
  1 = FAIL (1+ errors, or 1+ warnings under --strict)
  2 = Usage / invalid CLI argument / missing or invalid path error
"""

from __future__ import annotations

import argparse
import dataclasses
import html
import json
import os
import re
import stat
import subprocess
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from html.parser import HTMLParser
from typing import Any

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SITE_DIR = os.path.dirname(TOOLS_DIR)
DEFAULT_DIST_DIR = os.path.join(DEFAULT_SITE_DIR, "dist")

ORIGIN = "https://goalworld.fun"
KIT_FORM_ID = "10366763"
KIT_ENDPOINT = f"https://app.kit.com/forms/{KIT_FORM_ID}/subscriptions"

READER_SURFACE_PAGES = {
    "book.html",
    "book/index.html",
    "universe.html",
    "universe/index.html",
}

TEXT_EXTENSIONS = {
    ".txt", ".md", ".markdown", ".json", ".html", ".htm", ".xml", ".svg",
    ".csv", ".tsv", ".yml", ".yaml", ".rst", ".rtf", ".ics", ".css", ".js",
}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".svg", ".gif", ".avif"}
VOID_HTML_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}
SUBPROCESS_TIMEOUT_SECS = 120
MAX_ZIP_UNCOMPRESSED_BYTES = 100 * 1024 * 1024  # 100 MB safety ceiling
MAX_ZIP_ENTRIES = 500
MAX_ZIP_COMPRESSION_RATIO = 100.0
MAX_ZIP_NESTING_DEPTH = 8
MAX_UNKNOWN_TEXT_SCAN_BYTES = 5 * 1024 * 1024
ZIP_READ_CHUNK_BYTES = 64 * 1024

CSS_HIDDEN_RE = re.compile(
    r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0(?:\.0+)?)\s*(?:!important\s*)?(?:;|$)",
    re.IGNORECASE,
)
RAW_JSONLD_SCRIPT_OPEN_RE = re.compile(
    r"<script\b[^>]*?(?:ld\+json|json\+ld)[^>]*>",
    re.IGNORECASE,
)
HTML_COMMENT_RE = re.compile(r"<!--[\s\S]*?-->")

UNRESOLVED_PLACEHOLDER_RE = re.compile(r"\{\{[A-Z_]+\}\}")
CANON_CHAPTER_COUNT_RE = re.compile(
    r"\b15\s+chapters\s*\+\s*epilogue\b|\bfifteen\s+chapters\s+and\s+an\s+epilogue\b",
    re.IGNORECASE,
)
CANON_KORA_PARTNER_RE = re.compile(
    r"Kora\s+Vega[^.!?\n]{0,140}\bpartner\b|\bpartner\b[^.!?\n]{0,140}Kora\s+Vega",
    re.IGNORECASE,
)
DOUBLE_OPTIN_HTML_RE = re.compile(
    r"(?:check\s+your\s+(?:inbox|email)[^.!?\n]{0,90}confirm|confirm(?:ation)?\s+link)",
    re.IGNORECASE,
)

# Strict Canon v7.1 & brand-separation rules (shared across book/universe & press-kit text files)
BRAND_LEAK_RULES: list[tuple[str, re.Pattern[str], str]] = [
    ("brand-goalchain", re.compile(r"\bGoalChain\b", re.IGNORECASE), "GoalChain leak on book/press surface"),
    ("brand-solana", re.compile(r"\bSolana\b", re.IGNORECASE), "Solana leak on book/press surface"),
    ("brand-tokens", re.compile(r"\btokens?\b", re.IGNORECASE), "Token/tokens leak on book/press surface"),
    ("brand-crypto", re.compile(r"\bcrypto(?:currency)?\b", re.IGNORECASE), "Crypto leak on book/press surface"),
    ("brand-blockchain", re.compile(r"\bblockchain\b", re.IGNORECASE), "Blockchain leak on book/press surface"),
    ("brand-web3", re.compile(r"\bweb3\b", re.IGNORECASE), "Web3 leak on book/press surface"),
    ("brand-wallet", re.compile(r"\bwallet\b", re.IGNORECASE), "Wallet leak on book/press surface"),
    ("brand-nft", re.compile(r"\bNFTs?\b", re.IGNORECASE), "NFT leak on book/press surface"),
    ("brand-onchain", re.compile(r"\bon-?chain\b", re.IGNORECASE), "On-chain leak on book/press surface"),
    ("brand-staking", re.compile(r"\bstaking\b", re.IGNORECASE), "Staking leak on book/press surface"),
    ("brand-airdrop", re.compile(r"\bairdrops?\b", re.IGNORECASE), "Airdrop leak on book/press surface"),
    ("brand-defi", re.compile(r"\bDeFi\b", re.IGNORECASE), "DeFi leak on book/press surface"),
    ("brand-tokenomics", re.compile(r"\btokenomics\b", re.IGNORECASE), "Tokenomics leak on book/press surface"),
    ("brand-matchday", re.compile(r"\bMatchday\b", re.IGNORECASE), "Matchday game leak on book/press surface"),
    ("brand-devnet", re.compile(r"\bDevnet\b", re.IGNORECASE), "Devnet leak on book/press surface"),
    ("brand-play-url", re.compile(r"play\.goalworld\.fun", re.IGNORECASE), "play.goalworld.fun link leak on book/press surface"),
]

STORE_AND_CLAIM_RULES: list[tuple[str, re.Pattern[str], str]] = [
    ("store-amazon", re.compile(r"\bAmazon\b", re.IGNORECASE), "Unverified store name (Amazon)"),
    ("store-kindle", re.compile(r"\bKindle\b", re.IGNORECASE), "Unverified store name (Kindle)"),
    ("store-kdp", re.compile(r"\bKDP\b", re.IGNORECASE), "Unverified store/program name (KDP)"),
    ("store-apple-books", re.compile(r"\bApple\s+Books\b", re.IGNORECASE), "Unverified store name (Apple Books)"),
    ("store-kobo", re.compile(r"\bKobo\b", re.IGNORECASE), "Unverified store name (Kobo)"),
    ("store-bn", re.compile(r"\bBarnes\s*(?:&|and)\s*Noble\b", re.IGNORECASE), "Unverified store name (Barnes & Noble)"),
    ("store-audible", re.compile(r"\bAudible\b", re.IGNORECASE), "Unverified store name (Audible)"),
    ("claim-preorder", re.compile(r"\bpre-?order\b|\bprerreserva\b", re.IGNORECASE), "Banned pre-order claim"),
    ("claim-available-now", re.compile(r"\bavailable\s+now\b", re.IGNORECASE), "Unverified 'available now' launch claim"),
]

CANON_V71_VIOLATION_RULES: list[tuple[str, re.Pattern[str], str]] = [
    ("canon-neo-veridia", re.compile(r"Neo[- ]Veridia", re.IGNORECASE), "Pre-v7 city name 'Neo-Veridia' (canon is 'Neo-Citania')"),
    (
        "canon-kora-sister",
        re.compile(
            r"Kora(?:\s+Vega)?[^.!?\n]{0,120}\b(?:sister|sibling)\b"
            r"|\b(?:sister|sibling)\b[^.!?\n]{0,120}\bKora\b"
            r"|\bKora\s+Chen\b",
            re.IGNORECASE,
        ),
        "Canon v7.1 violation: Kora Vega is Mileo Chen's partner, NOT sister",
    ),
    ("canon-void-voice", re.compile(r"Voice\s+of\s+the\s+Void", re.IGNORECASE), "Non-canon phrase 'Voice of the Void'"),
    ("policy-ai-voices", re.compile(r"\bAI\s+voices?\b|\bTTS\b|text[- ]to[- ]speech", re.IGNORECASE), "Policy violation: must not advertise AI voices / TTS"),
    (
        "canon-stale-launch-year",
        re.compile(
            r"\b(?:releas(?:e|es|ing)|launch(?:es|ing)?|coming|publish(?:ed|ing)?|debut|waitlist|edition|book\s*1)[^.!?\n]{0,45}\b202[56]\b"
            r"|\b202[56]\b[^.!?\n]{0,35}\b(?:release|launch|debut|waitlist|edition|publication)\b",
            re.IGNORECASE,
        ),
        "Canon v7.1 violation: stale 2025/2026 launch year (public text must use 2027 only)",
    ),
    (
        "canon-chapter-count-drift",
        re.compile(
            r"\b(?:(?:[1-9]|1[0-4]|1[6-9]|2\d)\s+chapters?\b"
            r"|(?:ten|eleven|twelve|thirteen|fourteen|sixteen|seventeen|eighteen|nineteen|twenty)\s+chapters?\b)",
            re.IGNORECASE,
        ),
        "Canon v7.1 violation: chapter count drift (must be 15 chapters + epilogue)",
    ),
    (
        "canon-pricing-drift",
        re.compile(r"\$(?!0\.99\b|3\.99\b)\d+\.\d{2}\b"),
        "Canon v7.1 violation: non-canon price (must be $0.99 launch week, then $3.99 regular)",
    ),
]

UNIVERSE_SPOILER_RULES: list[tuple[str, re.Pattern[str], str]] = [
    ("spoiler-reconfigured-renaissance", re.compile(r"Reconfigured\s+Renaissance\s+Protocol", re.IGNORECASE), "Book 1 ending spoiler leak"),
    ("spoiler-architect-ally", re.compile(r"Architect[^.]{0,80}(?:converted\s+ally|parasite\s+to\s+facilitator)", re.IGNORECASE), "Book 1 ending spoiler leak"),
    ("spoiler-first-invitation", re.compile(r"\bFirst\s+Invitation\b", re.IGNORECASE), "Book 1 epilogue spoiler leak"),
]

PRESS_BANNED_CLAIMS_EXTRA: list[tuple[str, re.Pattern[str], str]] = [
    ("claim-usdc-royalties", re.compile(r"USDC\s+royalties", re.IGNORECASE), "Banned financial claim: USDC royalties"),
    ("claim-zero-value-loss", re.compile(r"zero\s+value\s+loss", re.IGNORECASE), "Banned financial claim: Zero Value Loss"),
    ("claim-infinity-burn", re.compile(r"infinity\s+burn", re.IGNORECASE), "Banned token claim: Infinity Burn"),
    ("claim-trust-17k-74k", re.compile(r"17\s?k\b[^.]{0,40}74\s?k|17,000[^.]{0,40}74,000", re.IGNORECASE), "Banned expansion boast (17k -> 74k)"),
    ("claim-legal-invest", re.compile(r"play[- ]to[- ]earn|buyback|burn mechanism|\binvest(?:ment|ors?)?\b|revenue[- ]share", re.IGNORECASE), "Banned investment/revenue-share language"),
]
LEGAL_INVEST_ALLOW_RE = re.compile(r"(?:never|not|no|nor|nothing|without)\b[^.]{0,60}$", re.IGNORECASE)


@dataclasses.dataclass
class GateFinding:
    gate: str
    severity: str  # "error" | "warning"
    code: str
    target: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {
            "gate": self.gate,
            "severity": self.severity,
            "code": self.code,
            "target": self.target,
            "message": self.message,
        }


@dataclasses.dataclass
class GateResult:
    id: str
    name: str
    status: str  # "PASS" | "WARN" | "FAIL"
    duration_ms: int
    summary: str
    metrics: dict[str, Any]
    findings: list[GateFinding]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "status": self.status,
            "duration_ms": self.duration_ms,
            "summary": self.summary,
            "errors": sum(1 for f in self.findings if f.severity == "error"),
            "warnings": sum(1 for f in self.findings if f.severity == "warning"),
            "metrics": self.metrics,
            "findings": [f.to_dict() for f in self.findings],
        }


def _first_attrs(attrs: list[tuple[str, str | None]]) -> tuple[dict[str, str], set[str]]:
    """HTML5 first-attribute-wins parser that also records duplicate attribute names."""
    out: dict[str, str] = {}
    dups: set[str] = set()
    for k, v in attrs:
        kl = k.lower()
        if kl in out:
            dups.add(kl)
        else:
            out[kl] = v if v is not None else ""
    return out, dups


def _is_elem_hidden(a: dict[str, str]) -> bool:
    if "hidden" in a or "inert" in a:
        return True
    if a.get("aria-hidden", "").strip().lower() == "true":
        return True
    style = a.get("style", "")
    if style and CSS_HIDDEN_RE.search(style):
        return True
    return False


class StructuredHtmlInspector(HTMLParser):
    """Lightweight HTML parser for JSON-LD, canonicals, forms, links, and visible text."""

    SKIP_TEXT_TAGS = {"script", "style", "template"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.canonical: str | None = None
        self.jsonld_blocks: list[str] = []
        self.malformed_jsonld_scripts: list[str] = []
        self.unclosed_jsonld_scripts: int = 0
        self.jsonld_script_tags_seen: int = 0
        self._in_jsonld = False
        self._cur_jsonld: list[str] = []

        self.forms: list[dict[str, Any]] = []
        self._cur_form: dict[str, Any] | None = None
        self.links: list[str] = []
        self.link_details: list[dict[str, Any]] = []

        # Stack of (tag, is_hidden, is_fieldset_disabled) for non-void elements
        self._tag_stack: list[tuple[str, bool, bool]] = []
        self._skip_depth = 0
        self._visible_parts: list[str] = []
        self._noscript_depth = 0
        self._noscript_parts: list[str] = []

    def _ancestor_hidden(self) -> bool:
        return any(h for _, h, _ in self._tag_stack)

    def _ancestor_disabled(self) -> bool:
        return any(d for _, _, d in self._tag_stack)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        a, dups = _first_attrs(attrs)
        elem_hidden = _is_elem_hidden(a)
        effective_hidden = elem_hidden or self._ancestor_hidden()
        fieldset_disabled = (t == "fieldset" and "disabled" in a)
        effective_disabled = ("disabled" in a) or self._ancestor_disabled()

        if t not in VOID_HTML_TAGS:
            self._tag_stack.append((t, elem_hidden, fieldset_disabled))

        if t in self.SKIP_TEXT_TAGS:
            self._skip_depth += 1
        if t == "noscript":
            self._noscript_depth += 1

        if t == "link":
            rels = set(a.get("rel", "").lower().split())
            if "canonical" in rels and a.get("href", "").strip():
                self.canonical = a["href"].strip()
        elif t == "script":
            raw_type = a.get("type", "").strip()
            raw_type_lower = raw_type.lower()
            mime = raw_type_lower.split(";", 1)[0].strip()
            params = raw_type_lower.split(";", 1)[1].strip() if ";" in raw_type_lower else ""
            if mime == "application/ld+json":
                self.jsonld_script_tags_seen += 1
                if "type" in dups:
                    self.malformed_jsonld_scripts.append("duplicate 'type' attribute on JSON-LD <script> tag")
                if "src" in a:
                    self.malformed_jsonld_scripts.append("JSON-LD <script> tag must not have a 'src' attribute")
                if params and not re.fullmatch(r"charset\s*=\s*['\"]?utf-8['\"]?", params, re.IGNORECASE):
                    self.malformed_jsonld_scripts.append(f"invalid media-type parameter on JSON-LD <script>: {raw_type!r}")
                self._in_jsonld = True
                self._cur_jsonld = []
            elif "ld+json" in raw_type_lower or "json+ld" in raw_type_lower:
                self.jsonld_script_tags_seen += 1
                self.malformed_jsonld_scripts.append(f"malformed JSON-LD <script> type attribute: {raw_type!r}")
        elif t == "a" and a.get("href", "").strip():
            href = a["href"].strip()
            self.links.append(href)
            self.link_details.append({"href": href, "hidden": effective_hidden})
        elif t == "form":
            self._cur_form = {
                "id": a.get("id", "").strip(),
                "action": a.get("action", "").strip(),
                "method": a.get("method", "").strip().lower(),
                "data-kit-endpoint": a.get("data-kit-endpoint", "").strip(),
                "data-sv-form": a.get("data-sv-form", "").strip(),
                "has_waitlist_attr": "data-waitlist-form" in a,
                "hidden": effective_hidden,
                "disabled": effective_disabled,
                "inputs": [],
                "submits": [],
                "has_submit": False,
            }
            self.forms.append(self._cur_form)
        elif t == "input" and self._cur_form is not None:
            itype = (a.get("type") or "text").strip().lower()
            inp_hidden = effective_hidden or itype == "hidden"
            inp_disabled = effective_disabled
            inp_readonly = "readonly" in a
            self._cur_form["inputs"].append({
                "type": itype,
                "name": a.get("name", "").strip(),
                "id": a.get("id", "").strip(),
                "disabled": inp_disabled,
                "readonly": inp_readonly,
                "hidden": inp_hidden,
            })
            if itype == "submit":
                self._cur_form["submits"].append({
                    "tag": "input",
                    "disabled": inp_disabled,
                    "hidden": inp_hidden,
                })
                self._cur_form["has_submit"] = True
        elif t == "button" and self._cur_form is not None:
            btype = (a.get("type") or "submit").strip().lower()
            if btype == "submit":
                self._cur_form["submits"].append({
                    "tag": "button",
                    "disabled": effective_disabled,
                    "hidden": effective_hidden,
                })
                self._cur_form["has_submit"] = True
        elif t == "meta":
            name = a.get("name", "").lower()
            prop = a.get("property", "").lower()
            content = a.get("content", "").strip()
            if content and (name in ("description", "twitter:description") or prop in ("og:description", "og:title")):
                self._visible_parts.append(content)

        for k in ("alt", "title", "aria-label"):
            if a.get(k):
                self._visible_parts.append(a[k])

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "script" and self._in_jsonld:
            self.jsonld_blocks.append("".join(self._cur_jsonld).strip())
            self._in_jsonld = False
            self._cur_jsonld = []
        if t == "form":
            self._cur_form = None
        if t == "noscript" and self._noscript_depth > 0:
            self._noscript_depth -= 1
        if t in self.SKIP_TEXT_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        if t not in VOID_HTML_TAGS:
            for idx in range(len(self._tag_stack) - 1, -1, -1):
                if self._tag_stack[idx][0] == t:
                    del self._tag_stack[idx:]
                    break

    def close(self) -> None:
        super().close()
        if self._in_jsonld:
            self.unclosed_jsonld_scripts += 1
            self._in_jsonld = False
            self._cur_jsonld = []

    def handle_data(self, data: str) -> None:
        if self._in_jsonld:
            self._cur_jsonld.append(data)
            return
        if self._noscript_depth > 0:
            self._noscript_parts.append(data)
        if self._skip_depth == 0:
            self._visible_parts.append(data)

    @property
    def visible_text(self) -> str:
        return re.sub(r"\s+", " ", html.unescape(" ".join(self._visible_parts))).strip()

    @property
    def noscript_text(self) -> str:
        return re.sub(r"\s+", " ", html.unescape(" ".join(self._noscript_parts))).strip()


def _read_utf8(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def _parse_html(raw_html: str) -> StructuredHtmlInspector:
    parser = StructuredHtmlInspector()
    parser.feed(raw_html)
    parser.close()
    return parser


def _gate_status(findings: list[GateFinding], strict: bool) -> str:
    has_err = any(f.severity == "error" for f in findings)
    has_warn = any(f.severity == "warning" for f in findings)
    if has_err or (strict and has_warn):
        return "FAIL"
    if has_warn:
        return "WARN"
    return "PASS"


def _list_html_files(dist_dir: str) -> list[str]:
    out: list[str] = []
    for root, _, files in os.walk(dist_dir):
        for fn in sorted(files):
            if fn.endswith(".html"):
                rel = os.path.relpath(os.path.join(root, fn), dist_dir).replace(os.sep, "/")
                out.append(rel)
    out.sort()
    return out


# ---------------------------------------------------------------------------
# Gate 1: Fresh Site Build & Artifact Integrity
# ---------------------------------------------------------------------------

def run_gate_build(
    dist_dir: str,
    site_dir: str,
    run_build: bool,
    strict: bool,
) -> GateResult:
    t0 = time.monotonic()
    findings: list[GateFinding] = []
    build_script = os.path.join(site_dir, "build.mjs")
    build_exit: int | None = None

    if run_build:
        if not os.path.isfile(build_script):
            findings.append(GateFinding(
                "build", "error", "build-script-missing", build_script,
                f"build.mjs not found at {build_script}",
            ))
        else:
            try:
                proc = subprocess.run(
                    ["node", build_script],
                    cwd=site_dir,
                    capture_output=True,
                    text=True,
                    timeout=SUBPROCESS_TIMEOUT_SECS,
                    check=False,
                )
                build_exit = proc.returncode
                if proc.returncode != 0:
                    detail = (proc.stderr or proc.stdout or "").strip().splitlines()
                    msg = detail[-1] if detail else f"exit code {proc.returncode}"
                    findings.append(GateFinding(
                        "build", "error", "build-failed", "build.mjs",
                        f"node build.mjs failed (exit {proc.returncode}): {msg}",
                    ))
            except subprocess.TimeoutExpired as exc:
                findings.append(GateFinding(
                    "build", "error", "build-timeout", "build.mjs",
                    f"node build.mjs timed out after {exc.timeout}s",
                ))
            except OSError as exc:
                findings.append(GateFinding(
                    "build", "error", "build-exec-error", "build.mjs",
                    f"Failed executing node build.mjs: {exc}",
                ))

    html_files = _list_html_files(dist_dir) if os.path.isdir(dist_dir) else []
    unresolved_count = 0
    for rel in html_files:
        full = os.path.join(dist_dir, rel)
        try:
            raw = _read_utf8(full)
        except OSError as exc:
            findings.append(GateFinding("build", "error", "build-unreadable-html", rel, f"Cannot read built page: {exc}"))
            continue
        if not raw.strip():
            findings.append(GateFinding(
                "build", "error", "build-empty-html", rel,
                "Built HTML file is empty (0 bytes or whitespace-only)",
            ))
            continue
        left = UNRESOLVED_PLACEHOLDER_RE.findall(raw)
        if left:
            unresolved_count += len(left)
            findings.append(GateFinding(
                "build", "error", "build-unresolved-placeholder", rel,
                f"Unresolved template placeholders in built HTML: {', '.join(sorted(set(left)))}",
            ))

    if not html_files and not findings:
        findings.append(GateFinding("build", "error", "build-empty-dist", dist_dir, "No built HTML files found in dist/"))

    dur = int((time.monotonic() - t0) * 1000)
    mode = "fresh-build" if run_build else "preflight"
    status = _gate_status(findings, strict)
    summary = (
        f"mode={mode}, {len(html_files)} HTML files, {unresolved_count} unresolved placeholders"
        + (f", build_exit={build_exit}" if build_exit is not None else "")
    )
    return GateResult(
        id="build",
        name="Site Build & Artifact Sanity",
        status=status,
        duration_ms=dur,
        summary=summary,
        metrics={
            "mode": mode,
            "build_executed": run_build,
            "build_exit_code": build_exit,
            "html_files": len(html_files),
            "unresolved_placeholders": unresolved_count,
        },
        findings=findings,
    )


# ---------------------------------------------------------------------------
# Gate 2: site_health_audit.py --strict
# ---------------------------------------------------------------------------

def run_gate_site_health(dist_dir: str, strict: bool) -> GateResult:
    t0 = time.monotonic()
    findings: list[GateFinding] = []
    script = os.path.join(TOOLS_DIR, "site_health_audit.py")
    metrics: dict[str, Any] = {
        "pages_audited": 0,
        "canonical_pages": 0,
        "mirror_pages": 0,
        "image_count": 0,
        "exit_code": None,
    }

    if not os.path.isfile(script):
        findings.append(GateFinding("site_health", "error", "tool-missing", script, "site_health_audit.py not found"))
    else:
        cmd = [sys.executable, script, dist_dir, "--strict", "--format", "json"]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=SUBPROCESS_TIMEOUT_SECS, check=False)
            metrics["exit_code"] = proc.returncode
            payload: Any = None
            raw_out = (proc.stdout or "").strip()
            if not raw_out:
                findings.append(GateFinding(
                    "site_health", "error", "health-empty-output", "site_health_audit.py",
                    f"site_health_audit.py produced empty stdout (exit {proc.returncode})",
                ))
            else:
                try:
                    payload = json.loads(raw_out)
                except json.JSONDecodeError as exc:
                    findings.append(GateFinding(
                        "site_health", "error", "health-json-parse-error", "site_health_audit.py",
                        f"Could not parse JSON output from site_health_audit.py: {exc}",
                    ))
                else:
                    if (
                        not isinstance(payload, dict)
                        or not isinstance(payload.get("summary"), dict)
                        or not isinstance(payload.get("findings"), list)
                    ):
                        findings.append(GateFinding(
                            "site_health", "error", "health-json-schema-error", "site_health_audit.py",
                            "site_health_audit.py returned unexpected JSON schema (expected object with 'summary' and 'findings')",
                        ))
                        payload = None

            if isinstance(payload, dict):
                s = payload["summary"]
                metrics["pages_audited"] = int(s.get("pages_audited", 0))
                metrics["canonical_pages"] = int(s.get("canonical_pages", 0))
                metrics["mirror_pages"] = int(s.get("mirror_pages", 0))
                assets = payload.get("assets")
                metrics["image_count"] = int(assets.get("image_count", 0)) if isinstance(assets, dict) else 0
                for f in payload["findings"]:
                    if not isinstance(f, dict):
                        findings.append(GateFinding(
                            "site_health", "error", "health-json-schema-error", "site_health_audit.py",
                            f"Malformed finding entry in site_health_audit.py output: {f!r}",
                        ))
                        continue
                    findings.append(GateFinding(
                        gate="site_health",
                        severity=str(f.get("severity", "error")),
                        code=str(f.get("code", "health-finding")),
                        target=str(f.get("target", dist_dir)),
                        message=str(f.get("message", "Site health audit violation")),
                    ))
                if proc.returncode == 0 and metrics["pages_audited"] <= 0:
                    findings.append(GateFinding(
                        "site_health", "error", "health-zero-pages", "site_health_audit.py",
                        "site_health_audit.py exited 0 but reported 0 audited pages",
                    ))

            if proc.returncode < 0 or proc.returncode >= 2 or (proc.returncode != 0 and not findings):
                err_msg = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
                findings.append(GateFinding(
                    "site_health", "error", "health-nonzero-exit", "site_health_audit.py",
                    f"site_health_audit.py --strict failed (exit {proc.returncode}): {err_msg}",
                ))
        except subprocess.TimeoutExpired as exc:
            findings.append(GateFinding(
                "site_health", "error", "health-timeout", script,
                f"site_health_audit.py timed out after {exc.timeout}s",
            ))
        except OSError as exc:
            findings.append(GateFinding("site_health", "error", "health-exec-error", script, str(exc)))

    dur = int((time.monotonic() - t0) * 1000)
    status = _gate_status(findings, strict)
    err_cnt = sum(1 for f in findings if f.severity == "error")
    warn_cnt = sum(1 for f in findings if f.severity == "warning")
    summary = (
        f"{metrics['pages_audited']} pages ({metrics['canonical_pages']} canonical), "
        f"{metrics['image_count']} images, {err_cnt} errors, {warn_cnt} warnings"
    )
    return GateResult(
        id="site_health",
        name="Site Health Audit (--strict)",
        status=status,
        duration_ms=dur,
        summary=summary,
        metrics=metrics,
        findings=findings,
    )


# ---------------------------------------------------------------------------
# Gate 3: check_links.py
# ---------------------------------------------------------------------------

def run_gate_links(dist_dir: str, strict: bool) -> GateResult:
    t0 = time.monotonic()
    findings: list[GateFinding] = []
    script = os.path.join(TOOLS_DIR, "check_links.py")
    metrics: dict[str, Any] = {
        "pages": 0,
        "links_checked": 0,
        "broken_count": 0,
        "exit_code": None,
    }

    if not os.path.isfile(script):
        findings.append(GateFinding("links", "error", "tool-missing", script, "check_links.py not found"))
    else:
        cmd = [sys.executable, script, dist_dir]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=SUBPROCESS_TIMEOUT_SECS, check=False)
            metrics["exit_code"] = proc.returncode
            out = proc.stdout or ""
            m = re.search(r"pages:\s*(\d+)\s+links checked:\s*(\d+)", out)
            if m:
                metrics["pages"] = int(m.group(1))
                metrics["links_checked"] = int(m.group(2))

            in_broken = False
            for line in out.splitlines():
                if line.strip() == "BROKEN:":
                    in_broken = True
                    continue
                if in_broken and line.strip():
                    entry = line.strip()
                    target = entry.split(":", 1)[0].strip() if ":" in entry else dist_dir
                    findings.append(GateFinding("links", "error", "link-broken", target, entry))

            if proc.returncode == 0 and (not m or metrics["pages"] <= 0):
                findings.append(GateFinding(
                    "links", "error", "link-output-malformed", "check_links.py",
                    "check_links.py exited 0 without valid 'pages: N  links checked: M' summary (possible silent failure)",
                ))

            if proc.returncode != 0 and not findings:
                err_msg = (proc.stderr or out or f"exit {proc.returncode}").strip()
                findings.append(GateFinding(
                    "links", "error", "link-check-failed", "check_links.py",
                    f"check_links.py failed (exit {proc.returncode}): {err_msg}",
                ))
        except subprocess.TimeoutExpired as exc:
            findings.append(GateFinding(
                "links", "error", "link-timeout", script,
                f"check_links.py timed out after {exc.timeout}s",
            ))
        except OSError as exc:
            findings.append(GateFinding("links", "error", "link-exec-error", script, str(exc)))

    metrics["broken_count"] = len(findings)
    dur = int((time.monotonic() - t0) * 1000)
    status = _gate_status(findings, strict)
    summary = (
        f"{metrics['pages']} pages, {metrics['links_checked']} internal links checked, "
        f"{metrics['broken_count']} broken"
    )
    return GateResult(
        id="links",
        name="Internal Link & Anchor Check",
        status=status,
        duration_ms=dur,
        summary=summary,
        metrics=metrics,
        findings=findings,
    )


# ---------------------------------------------------------------------------
# Gate 4: check_banned_strings.py --strict
# ---------------------------------------------------------------------------

def run_gate_banned_strings(dist_dir: str, strict: bool) -> GateResult:
    t0 = time.monotonic()
    findings: list[GateFinding] = []
    script = os.path.join(TOOLS_DIR, "check_banned_strings.py")
    metrics: dict[str, Any] = {
        "files_scanned": 0,
        "blocking_hits": 0,
        "reader_surface_warnings": 0,
        "non_reader_advisories": 0,
        "exit_code": None,
    }

    if not os.path.isfile(script):
        findings.append(GateFinding("banned_strings", "error", "tool-missing", script, "check_banned_strings.py not found"))
    else:
        cmd = [sys.executable, script, dist_dir, "--strict", "--json"]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=SUBPROCESS_TIMEOUT_SECS, check=False)
            metrics["exit_code"] = proc.returncode
            payload: Any = None
            raw_out = (proc.stdout or "").strip()
            if not raw_out:
                findings.append(GateFinding(
                    "banned_strings", "error", "banned-empty-output", "check_banned_strings.py",
                    f"check_banned_strings.py produced empty stdout (exit {proc.returncode})",
                ))
            else:
                try:
                    payload = json.loads(raw_out)
                except json.JSONDecodeError as exc:
                    findings.append(GateFinding(
                        "banned_strings", "error", "banned-json-parse-error", "check_banned_strings.py",
                        f"Could not parse JSON output from check_banned_strings.py: {exc}",
                    ))
                else:
                    if (
                        not isinstance(payload, dict)
                        or not isinstance(payload.get("hits"), dict)
                        or not isinstance(payload.get("files"), int)
                        or not isinstance(payload.get("block"), int)
                    ):
                        findings.append(GateFinding(
                            "banned_strings", "error", "banned-json-schema-error", "check_banned_strings.py",
                            "check_banned_strings.py returned unexpected JSON schema (expected object with int 'files'/'block' and dict 'hits')",
                        ))
                        payload = None

            if isinstance(payload, dict):
                metrics["files_scanned"] = payload["files"]
                metrics["blocking_hits"] = payload["block"]
                dist_abs = os.path.abspath(dist_dir)
                hits_by_file = payload["hits"]
                non_reader_advisories = 0
                reader_warns = 0
                extracted_blocks = 0

                for fp, hit_list in hits_by_file.items():
                    if not isinstance(hit_list, list):
                        findings.append(GateFinding(
                            "banned_strings", "error", "banned-json-schema-error", str(fp),
                            "Malformed hit list in check_banned_strings.py output",
                        ))
                        continue
                    rel = os.path.relpath(os.path.abspath(fp), dist_abs).replace(os.sep, "/")
                    is_reader_surface = rel in READER_SURFACE_PAGES
                    for h in hit_list:
                        if not isinstance(h, dict):
                            findings.append(GateFinding(
                                "banned_strings", "error", "banned-json-schema-error", rel,
                                f"Malformed hit item in check_banned_strings.py output: {h!r}",
                            ))
                            continue
                        sev = h.get("severity", "block")
                        rule = h.get("rule", "unknown")
                        reason = h.get("reason", "Banned string matched")
                        match_val = h.get("match", "")
                        if sev == "block":
                            extracted_blocks += 1
                            findings.append(GateFinding(
                                "banned_strings", "error", f"banned-{rule}", rel,
                                f"Blocking string [{rule}] matched {match_val!r}: {reason}",
                            ))
                        elif is_reader_surface:
                            reader_warns += 1
                            findings.append(GateFinding(
                                "banned_strings", "error", f"banned-reader-{rule}", rel,
                                f"Reader-surface warning [{rule}] matched {match_val!r}: {reason}",
                            ))
                        else:
                            # Non-blocking hub advisories (e.g., World Cup on football/hub pages)
                            # match check_banned_strings.py --strict semantics (exit 0).
                            non_reader_advisories += 1

                metrics["reader_surface_warnings"] = reader_warns
                metrics["non_reader_advisories"] = non_reader_advisories

                if proc.returncode == 0 and metrics["files_scanned"] <= 0:
                    findings.append(GateFinding(
                        "banned_strings", "error", "banned-empty-scan", "check_banned_strings.py",
                        "check_banned_strings.py exited 0 but scanned 0 files",
                    ))
                if metrics["blocking_hits"] > 0 and extracted_blocks == 0:
                    findings.append(GateFinding(
                        "banned_strings", "error", "banned-count-mismatch", "check_banned_strings.py",
                        f"check_banned_strings.py reported {metrics['blocking_hits']} blocking hits but none were present in 'hits'",
                    ))

            if proc.returncode != 0 and not any(f.severity == "error" for f in findings):
                err_msg = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
                findings.append(GateFinding(
                    "banned_strings", "error", "banned-nonzero-exit", "check_banned_strings.py",
                    f"check_banned_strings.py --strict failed (exit {proc.returncode}): {err_msg}",
                ))
        except subprocess.TimeoutExpired as exc:
            findings.append(GateFinding(
                "banned_strings", "error", "banned-timeout", script,
                f"check_banned_strings.py timed out after {exc.timeout}s",
            ))
        except OSError as exc:
            findings.append(GateFinding("banned_strings", "error", "banned-exec-error", script, str(exc)))

    dur = int((time.monotonic() - t0) * 1000)
    status = _gate_status(findings, strict)
    summary = (
        f"{metrics['files_scanned']} files, {metrics['blocking_hits']} block, "
        f"{metrics['reader_surface_warnings']} reader warns"
        + (
            f" ({metrics['non_reader_advisories']} non-blocking hub advisories)"
            if metrics["non_reader_advisories"]
            else ""
        )
    )
    return GateResult(
        id="banned_strings",
        name="Banned Strings Guard (--strict)",
        status=status,
        duration_ms=dur,
        summary=summary,
        metrics=metrics,
        findings=findings,
    )


# ---------------------------------------------------------------------------
# Gate 5: Structured-Data & SEO Verifier (JSON-LD, sitemap.xml, robots.txt, llms.txt)
# ---------------------------------------------------------------------------

def _is_valid_schema_org_uri(val: str) -> bool:
    s = val.strip()
    if not s:
        return False
    parsed = urllib.parse.urlparse(s)
    if parsed.scheme.lower() not in ("http", "https"):
        return False
    if (parsed.hostname or "").lower() not in ("schema.org", "www.schema.org"):
        return False
    if parsed.port is not None or parsed.username or parsed.password:
        return False
    if parsed.query or parsed.fragment:
        return False
    return parsed.path in ("", "/", "/docs/jsonldcontext.jsonld")


def _has_valid_schema_context(ctx: Any) -> bool:
    if isinstance(ctx, str):
        return _is_valid_schema_org_uri(ctx)
    if isinstance(ctx, dict):
        vocab = ctx.get("@vocab")
        return isinstance(vocab, str) and _is_valid_schema_org_uri(vocab)
    if isinstance(ctx, list) and ctx:
        has_schema = False
        for item in ctx:
            if isinstance(item, str):
                if not item.strip():
                    return False
                if _is_valid_schema_org_uri(item):
                    has_schema = True
                else:
                    # Any other string context must at least be a valid http(s) URI
                    p = urllib.parse.urlparse(item.strip())
                    if p.scheme.lower() not in ("http", "https") or not p.hostname:
                        return False
            elif isinstance(item, dict):
                if not item:
                    return False
                if _has_valid_schema_context(item):
                    has_schema = True
            else:
                return False
        return has_schema
    return False


def _has_valid_type(val: Any) -> bool:
    if isinstance(val, str):
        return bool(val.strip())
    if isinstance(val, list) and val:
        return all(isinstance(v, str) and bool(v.strip()) for v in val)
    return False


def _extract_node_types(node: dict[str, Any]) -> set[str]:
    t = node.get("@type")
    if isinstance(t, str) and t.strip():
        return {t.strip()}
    if isinstance(t, list):
        return {str(v).strip() for v in t if isinstance(v, str) and v.strip()}
    return set()


def _validate_jsonld_block(
    parsed: dict[str, Any],
    rel: str,
    blk_idx: int,
) -> tuple[bool, list[dict[str, Any]], list[GateFinding]]:
    """Recursively validate a JSON-LD block including nested @graph and embedded entities."""
    block_findings: list[GateFinding] = []
    collected: list[dict[str, Any]] = []
    block_ok = True

    def fail(code: str, message: str) -> None:
        nonlocal block_ok
        block_ok = False
        block_findings.append(GateFinding("seo_structured_data", "error", code, rel, message))

    if not _has_valid_schema_context(parsed.get("@context")):
        fail("seo-jsonld-missing-context", f"JSON-LD block #{blk_idx} missing valid schema.org @context")

    def walk_embedded(value: Any, path: str, depth: int) -> None:
        if depth > 16:
            fail("seo-jsonld-invalid-graph", f"JSON-LD block #{blk_idx} exceeds max nesting depth at {path}")
            return
        if isinstance(value, dict):
            if "@context" in value and not _has_valid_schema_context(value["@context"]):
                fail("seo-jsonld-missing-context", f"JSON-LD block #{blk_idx} {path} has invalid @context")
            if "@type" in value and not _has_valid_type(value["@type"]):
                fail("seo-jsonld-missing-type", f"JSON-LD block #{blk_idx} {path} has empty or invalid @type")
            if "@graph" in value:
                walk_graph_container(value["@graph"], f"{path}.@graph", depth + 1)
            for k, v in value.items():
                if k in ("@context", "@type", "@graph"):
                    continue
                walk_embedded(v, f"{path}.{k}", depth + 1)
        elif isinstance(value, list):
            for i, item in enumerate(value, 1):
                walk_embedded(item, f"{path}[{i}]", depth + 1)

    def walk_graph_container(graph: Any, path: str, depth: int) -> None:
        if depth > 16:
            fail("seo-jsonld-invalid-graph", f"JSON-LD block #{blk_idx} exceeds max @graph nesting depth at {path}")
            return
        if not isinstance(graph, list) or not graph:
            fail("seo-jsonld-invalid-graph", f"JSON-LD block #{blk_idx} has empty or non-list {path}")
            return
        for n_idx, node in enumerate(graph, 1):
            node_path = f"{path}[{n_idx}]"
            if not isinstance(node, dict):
                fail("seo-jsonld-missing-type", f"JSON-LD block #{blk_idx} {node_path} is not a JSON object")
                continue
            if "@context" in node and not _has_valid_schema_context(node["@context"]):
                fail("seo-jsonld-missing-context", f"JSON-LD block #{blk_idx} {node_path} has invalid @context")
            if "@graph" in node:
                if "@type" in node:
                    if not _has_valid_type(node["@type"]):
                        fail("seo-jsonld-missing-type", f"JSON-LD block #{blk_idx} {node_path} has empty or invalid @type")
                    else:
                        collected.append(node)
                walk_graph_container(node["@graph"], f"{node_path}.@graph", depth + 1)
            else:
                if not _has_valid_type(node.get("@type")):
                    fail("seo-jsonld-missing-type", f"JSON-LD block #{blk_idx} {node_path} missing valid @type")
                else:
                    collected.append(node)
            for k, v in node.items():
                if k in ("@context", "@type", "@graph"):
                    continue
                walk_embedded(v, f"{node_path}.{k}", depth + 1)

    if "@graph" in parsed:
        if "@type" in parsed:
            if not _has_valid_type(parsed["@type"]):
                fail("seo-jsonld-missing-type", f"JSON-LD block #{blk_idx} has empty or invalid @type")
            else:
                collected.append(parsed)
        walk_graph_container(parsed["@graph"], "@graph", 1)
        for k, v in parsed.items():
            if k in ("@context", "@type", "@graph"):
                continue
            walk_embedded(v, k, 1)
    else:
        if not _has_valid_type(parsed.get("@type")):
            fail("seo-jsonld-missing-type", f"JSON-LD block #{blk_idx} missing required @type")
        else:
            collected.append(parsed)
        for k, v in parsed.items():
            if k in ("@context", "@type"):
                continue
            walk_embedded(v, k, 1)

    return block_ok, collected, block_findings


def _resolve_sitemap_loc_to_dist(dist_dir: str, loc: str, expected_origin: str = ORIGIN) -> tuple[str | None, str | None]:
    parsed = urllib.parse.urlparse(loc)
    if parsed.scheme.lower() != "https":
        return None, "seo-sitemap-non-https"
    if not parsed.netloc or parsed.username or parsed.password or parsed.port is not None:
        return None, "seo-sitemap-broken-url"
    loc_origin = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}".rstrip("/")
    if expected_origin and loc_origin != expected_origin.rstrip("/").lower():
        return None, "seo-sitemap-wrong-origin"
    path = parsed.path or "/"
    dist_abs = os.path.abspath(dist_dir)
    if path == "/":
        candidate = os.path.join(dist_abs, "index.html")
        return ("index.html", None) if os.path.isfile(candidate) else (None, "seo-sitemap-broken-url")

    rel_raw = path.lstrip("/")
    candidates = [os.path.normpath(os.path.join(dist_abs, rel_raw))]
    if not os.path.splitext(rel_raw)[1]:
        candidates.append(os.path.normpath(os.path.join(dist_abs, rel_raw + ".html")))
        candidates.append(os.path.normpath(os.path.join(dist_abs, rel_raw, "index.html")))

    for c in candidates:
        try:
            if os.path.commonpath([dist_abs, c]) != dist_abs:
                continue
        except ValueError:
            continue
        if os.path.isfile(c):
            return os.path.relpath(c, dist_abs).replace(os.sep, "/"), None
    return None, "seo-sitemap-broken-url"


def run_gate_seo_structured_data(dist_dir: str, strict: bool) -> GateResult:
    t0 = time.monotonic()
    findings: list[GateFinding] = []
    html_files = _list_html_files(dist_dir)
    valid_blocks = 0
    expected_canonical_urls: dict[str, str] = {}  # canonical_url -> rel_page

    # 1. Validate JSON-LD across every HTML page
    for rel in html_files:
        is_mirror = "/" in rel and rel.endswith("/index.html")
        is_404 = rel == "404.html"
        full = os.path.join(dist_dir, rel)
        try:
            raw = _read_utf8(full)
        except OSError as exc:
            findings.append(GateFinding("seo_structured_data", "error", "seo-unreadable-html", rel, str(exc)))
            continue
        doc = _parse_html(raw)

        if not is_mirror and not is_404:
            expected_url = doc.canonical or (f"{ORIGIN}/" if rel == "index.html" else f"{ORIGIN}/{rel}")
            if expected_url in expected_canonical_urls:
                findings.append(GateFinding(
                    "seo_structured_data", "error", "seo-duplicate-canonical", rel,
                    f"Duplicate canonical URL {expected_url!r} shared with {expected_canonical_urls[expected_url]}",
                ))
            else:
                expected_canonical_urls[expected_url] = rel

        # Detect malformed / unclosed JSON-LD <script> tags that could otherwise be silently skipped
        for msg in doc.malformed_jsonld_scripts:
            findings.append(GateFinding(
                "seo_structured_data", "error", "seo-jsonld-malformed-script-tag", rel, msg,
            ))
        if doc.unclosed_jsonld_scripts > 0:
            findings.append(GateFinding(
                "seo_structured_data", "error", "seo-jsonld-unclosed-script", rel,
                f"Found {doc.unclosed_jsonld_scripts} unclosed <script type='application/ld+json'> tag(s)",
            ))
        raw_no_comments = HTML_COMMENT_RE.sub("", raw)
        raw_jsonld_tags = RAW_JSONLD_SCRIPT_OPEN_RE.findall(raw_no_comments)
        if len(raw_jsonld_tags) > doc.jsonld_script_tags_seen:
            findings.append(GateFinding(
                "seo_structured_data", "error", "seo-jsonld-malformed-script-tag", rel,
                f"Detected {len(raw_jsonld_tags) - doc.jsonld_script_tags_seen} malformed JSON-LD <script> tag(s) ignored by HTML parser",
            ))

        if is_404:
            if doc.jsonld_blocks or doc.jsonld_script_tags_seen > 0 or raw_jsonld_tags:
                findings.append(GateFinding(
                    "seo_structured_data", "error", "seo-404-has-jsonld", rel,
                    "404.html must not contain JSON-LD structured data",
                ))
            continue

        if not doc.jsonld_blocks:
            findings.append(GateFinding(
                "seo_structured_data", "error", "seo-jsonld-missing", rel,
                "Missing <script type='application/ld+json'> structured data block",
            ))
            continue

        page_nodes: list[dict[str, Any]] = []
        for idx, blk in enumerate(doc.jsonld_blocks, 1):
            try:
                parsed = json.loads(blk)
            except json.JSONDecodeError as exc:
                findings.append(GateFinding(
                    "seo_structured_data", "error", "seo-jsonld-invalid", rel,
                    f"Malformed JSON-LD block #{idx}: {exc}",
                ))
                continue

            if not isinstance(parsed, dict):
                findings.append(GateFinding(
                    "seo_structured_data", "error", "seo-jsonld-not-object", rel,
                    f"JSON-LD block #{idx} must be a JSON object (got {type(parsed).__name__})",
                ))
                continue

            block_ok, nodes, blk_findings = _validate_jsonld_block(parsed, rel, idx)
            findings.extend(blk_findings)
            page_nodes.extend(nodes)
            if block_ok:
                valid_blocks += 1

        if not is_mirror and page_nodes:
            node_types = set().union(*(_extract_node_types(n) for n in page_nodes))
            if "WebPage" not in node_types:
                findings.append(GateFinding(
                    "seo_structured_data", "error", "seo-jsonld-missing-webpage", rel,
                    "Canonical page missing WebPage JSON-LD node",
                ))
            else:
                wp = next((n for n in page_nodes if "WebPage" in _extract_node_types(n)), None)
                if wp and doc.canonical and wp.get("url") != doc.canonical:
                    findings.append(GateFinding(
                        "seo_structured_data", "error", "seo-jsonld-canonical-mismatch", rel,
                        f"WebPage.url ({wp.get('url')!r}) does not match canonical ({doc.canonical!r})",
                    ))
            if rel == "index.html":
                for req_type in ("WebSite", "Organization"):
                    if req_type not in node_types:
                        findings.append(GateFinding(
                            "seo_structured_data", "error", f"seo-jsonld-missing-{req_type.lower()}", rel,
                            f"Home page missing {req_type} JSON-LD node",
                        ))
            elif rel == "book.html":
                book_node = next((n for n in page_nodes if "Book" in _extract_node_types(n)), None)
                if not book_node:
                    findings.append(GateFinding(
                        "seo_structured_data", "error", "seo-jsonld-missing-book", rel,
                        "book.html missing Book JSON-LD node",
                    ))
                else:
                    author = book_node.get("author")
                    author_name = author.get("name") if isinstance(author, dict) else author
                    if author_name != "Nico Pez":
                        findings.append(GateFinding(
                            "seo_structured_data", "error", "seo-jsonld-book-author", rel,
                            f"Book JSON-LD author must be 'Nico Pez' (got {author_name!r})",
                        ))
                    if "7.1" not in str(book_node.get("bookEdition", "")):
                        findings.append(GateFinding(
                            "seo_structured_data", "error", "seo-jsonld-book-edition", rel,
                            f"Book JSON-LD bookEdition must reference v7.1 (got {book_node.get('bookEdition')!r})",
                        ))
            elif rel == "universe.html":
                if "BookSeries" not in node_types:
                    findings.append(GateFinding(
                        "seo_structured_data", "error", "seo-jsonld-missing-bookseries", rel,
                        "universe.html missing BookSeries JSON-LD node",
                    ))
            elif rel == "faq.html":
                faq_node = next((n for n in page_nodes if "FAQPage" in _extract_node_types(n)), None)
                if not faq_node or not isinstance(faq_node.get("mainEntity"), list) or not faq_node["mainEntity"]:
                    findings.append(GateFinding(
                        "seo_structured_data", "error", "seo-jsonld-missing-faqpage", rel,
                        "faq.html missing FAQPage JSON-LD node with non-empty mainEntity",
                    ))

    # 2. Validate sitemap.xml matches canonical built pages
    sitemap_path = os.path.join(dist_dir, "sitemap.xml")
    sitemap_urls: list[str] = []
    if not os.path.isfile(sitemap_path):
        findings.append(GateFinding(
            "seo_structured_data", "error", "seo-sitemap-missing", "sitemap.xml",
            "dist/sitemap.xml is missing",
        ))
    else:
        try:
            tree = ET.parse(sitemap_path)
            root = tree.getroot()
            if "}" in root.tag:
                root_ns, root_tag = root.tag[1:].split("}", 1)
                if root_ns not in (
                    "http://www.sitemaps.org/schemas/sitemap/0.9",
                    "https://www.sitemaps.org/schemas/sitemap/0.9",
                ):
                    findings.append(GateFinding(
                        "seo_structured_data", "error", "seo-sitemap-invalid-namespace", "sitemap.xml",
                        f"Unexpected XML namespace on <urlset>: {root_ns!r}",
                    ))
            else:
                root_tag = root.tag

            if root_tag != "urlset":
                findings.append(GateFinding(
                    "seo_structured_data", "error", "seo-sitemap-invalid-root", "sitemap.xml",
                    f"Expected <urlset> root element in sitemap.xml (got <{root_tag}>)",
                ))

            loc_elements: list[ET.Element] = []
            for child in list(root):
                c_tag = child.tag.split("}", 1)[-1] if "}" in child.tag else child.tag
                if c_tag == "url":
                    child_locs = [
                        sub for sub in list(child)
                        if (sub.tag.split("}", 1)[-1] if "}" in sub.tag else sub.tag) == "loc"
                    ]
                    if not child_locs:
                        findings.append(GateFinding(
                            "seo_structured_data", "error", "seo-sitemap-empty-loc", "sitemap.xml",
                            "<url> element in sitemap.xml is missing required <loc> child",
                        ))
                    elif len(child_locs) > 1:
                        findings.append(GateFinding(
                            "seo_structured_data", "error", "seo-sitemap-invalid-structure", "sitemap.xml",
                            f"<url> element in sitemap.xml contains {len(child_locs)} <loc> children (expected 1)",
                        ))
                    loc_elements.extend(child_locs)
                elif c_tag == "loc":
                    findings.append(GateFinding(
                        "seo_structured_data", "error", "seo-sitemap-invalid-structure", "sitemap.xml",
                        "Found <loc> element directly under <urlset> instead of inside <url>",
                    ))
                    loc_elements.append(child)

            seen_locs: set[str] = set()
            seen_norm_locs: set[str] = set()
            for elem in loc_elements:
                loc = (elem.text or "").strip()
                if not loc:
                    findings.append(GateFinding(
                        "seo_structured_data", "error", "seo-sitemap-empty-loc", "sitemap.xml",
                        "Empty <loc> element in sitemap.xml",
                    ))
                    continue
                parsed_loc = urllib.parse.urlparse(loc)
                norm_loc = f"{parsed_loc.scheme.lower()}://{parsed_loc.netloc.lower()}{parsed_loc.path}"
                if parsed_loc.query:
                    norm_loc += f"?{parsed_loc.query}"
                if parsed_loc.fragment:
                    norm_loc += f"#{parsed_loc.fragment}"

                if loc in seen_locs or norm_loc in seen_norm_locs:
                    findings.append(GateFinding(
                        "seo_structured_data", "error", "seo-sitemap-duplicate-url", "sitemap.xml",
                        f"Duplicate URL in sitemap.xml: {loc}",
                    ))
                    continue
                seen_locs.add(loc)
                seen_norm_locs.add(norm_loc)
                sitemap_urls.append(loc)

                if parsed_loc.scheme.lower() != "https":
                    findings.append(GateFinding(
                        "seo_structured_data", "error", "seo-sitemap-non-https", "sitemap.xml",
                        f"sitemap.xml URL must use HTTPS: {loc}",
                    ))
                    continue
                if parsed_loc.query or parsed_loc.fragment or "/../" in parsed_loc.path or "/./" in parsed_loc.path:
                    findings.append(GateFinding(
                        "seo_structured_data", "error", "seo-sitemap-invalid-url", "sitemap.xml",
                        f"sitemap.xml URL must not contain query/fragment/dot segments: {loc}",
                    ))
                    continue
                if parsed_loc.path.endswith("/404.html"):
                    findings.append(GateFinding(
                        "seo_structured_data", "error", "seo-sitemap-includes-404", "sitemap.xml",
                        f"sitemap.xml must not list 404.html ({loc})",
                    ))
                    continue
                resolved, resolve_err = _resolve_sitemap_loc_to_dist(dist_dir, loc)
                if not resolved:
                    code = resolve_err or "seo-sitemap-broken-url"
                    msg = (
                        f"sitemap.xml URL uses unexpected origin (expected {ORIGIN}): {loc}"
                        if code == "seo-sitemap-wrong-origin"
                        else f"sitemap.xml URL does not map to any built page in dist/: {loc}"
                    )
                    findings.append(GateFinding("seo_structured_data", "error", code, "sitemap.xml", msg))

            if not sitemap_urls:
                findings.append(GateFinding(
                    "seo_structured_data", "error", "seo-sitemap-empty", "sitemap.xml",
                    "sitemap.xml contains zero <loc> URLs",
                ))
            else:
                # Verify 1:1 parity with canonical built pages
                for canon_url, rel_page in sorted(expected_canonical_urls.items()):
                    if canon_url not in seen_locs:
                        findings.append(GateFinding(
                            "seo_structured_data", "error", "seo-sitemap-missing-page", "sitemap.xml",
                            f"Canonical built page {rel_page} ({canon_url}) missing from sitemap.xml",
                        ))
                for loc in sorted(seen_locs):
                    if loc not in expected_canonical_urls and not urllib.parse.urlparse(loc).path.endswith("/404.html"):
                        # Only emit extra-url error if it wasn't already flagged broken/wrong-origin/non-https
                        parsed_extra = urllib.parse.urlparse(loc)
                        if parsed_extra.query or parsed_extra.fragment:
                            continue
                        resolved_extra, _ = _resolve_sitemap_loc_to_dist(dist_dir, loc)
                        if resolved_extra:
                            findings.append(GateFinding(
                                "seo_structured_data", "error", "seo-sitemap-noncanonical-url", "sitemap.xml",
                                f"sitemap.xml URL does not match any page's canonical URL: {loc}",
                            ))
        except (ET.ParseError, OSError) as exc:
            findings.append(GateFinding(
                "seo_structured_data", "error", "seo-sitemap-invalid-xml", "sitemap.xml",
                f"Failed to parse sitemap.xml: {exc}",
            ))

    # 3. Validate robots.txt exists and is non-empty + well-formed
    robots_path = os.path.join(dist_dir, "robots.txt")
    robots_bytes = 0
    if not os.path.isfile(robots_path):
        findings.append(GateFinding("seo_structured_data", "error", "seo-robots-missing", "robots.txt", "dist/robots.txt is missing"))
    else:
        try:
            robots_raw = _read_utf8(robots_path)
            robots_bytes = len(robots_raw.encode("utf-8"))
            if not robots_raw.strip():
                findings.append(GateFinding("seo_structured_data", "error", "seo-robots-empty", "robots.txt", "dist/robots.txt is empty"))
            else:
                has_user_agent = False
                sitemap_directives: list[str] = []
                blocks_all = False
                for raw_line in robots_raw.splitlines():
                    clean_line = raw_line.split("#", 1)[0].strip()
                    if not clean_line:
                        continue
                    if re.match(r"^User-agent\s*:\s*\S+", clean_line, re.IGNORECASE):
                        has_user_agent = True
                    m_sm = re.match(r"^Sitemap\s*:\s*(\S+)", clean_line, re.IGNORECASE)
                    if m_sm:
                        sitemap_directives.append(m_sm.group(1))
                    if re.fullmatch(r"Disallow\s*:\s*/\*?", clean_line, re.IGNORECASE):
                        blocks_all = True

                if not has_user_agent:
                    findings.append(GateFinding("seo_structured_data", "error", "seo-robots-no-user-agent", "robots.txt", "robots.txt missing User-agent directive"))
                if not sitemap_directives:
                    findings.append(GateFinding("seo_structured_data", "error", "seo-robots-no-sitemap", "robots.txt", "robots.txt missing Sitemap directive pointing to sitemap.xml"))
                else:
                    valid_sm = any(
                        u.lower().startswith(f"{ORIGIN.lower()}/") and u.lower().endswith("sitemap.xml")
                        for u in sitemap_directives
                    )
                    if not valid_sm:
                        findings.append(GateFinding(
                            "seo_structured_data", "error", "seo-robots-invalid-sitemap", "robots.txt",
                            f"robots.txt Sitemap directive must point to HTTPS {ORIGIN}/sitemap.xml (got {sitemap_directives!r})",
                        ))
                if blocks_all:
                    findings.append(GateFinding("seo_structured_data", "error", "seo-robots-blocks-all", "robots.txt", "robots.txt contains 'Disallow: /' blocking site indexing"))
        except OSError as exc:
            findings.append(GateFinding("seo_structured_data", "error", "seo-robots-unreadable", "robots.txt", str(exc)))

    # 4. Validate llms.txt exists and is non-empty
    llms_path = os.path.join(dist_dir, "llms.txt")
    llms_bytes = 0
    if not os.path.isfile(llms_path):
        findings.append(GateFinding("seo_structured_data", "error", "seo-llms-missing", "llms.txt", "dist/llms.txt is missing"))
    else:
        try:
            llms_raw = _read_utf8(llms_path)
            llms_bytes = len(llms_raw.encode("utf-8"))
            if not llms_raw.strip():
                findings.append(GateFinding("seo_structured_data", "error", "seo-llms-empty", "llms.txt", "dist/llms.txt is empty"))
        except OSError as exc:
            findings.append(GateFinding("seo_structured_data", "error", "seo-llms-unreadable", "llms.txt", str(exc)))

    dur = int((time.monotonic() - t0) * 1000)
    status = _gate_status(findings, strict)
    summary = (
        f"{valid_blocks} valid JSON-LD blocks across {len(html_files)} pages, "
        f"sitemap={len(sitemap_urls)}/{len(expected_canonical_urls)} canonical URLs, "
        f"robots.txt={robots_bytes}B, llms.txt={llms_bytes}B"
    )
    return GateResult(
        id="seo_structured_data",
        name="Structured Data, Sitemap & Crawler SEO",
        status=status,
        duration_ms=dur,
        summary=summary,
        metrics={
            "html_pages_checked": len(html_files),
            "jsonld_blocks_valid": valid_blocks,
            "sitemap_urls": len(sitemap_urls),
            "canonical_pages": len(expected_canonical_urls),
            "robots_txt_bytes": robots_bytes,
            "llms_txt_bytes": llms_bytes,
        },
        findings=findings,
    )


# ---------------------------------------------------------------------------
# Gate 6: Press-Kit ZIP Verifier (pure Python zipfile)
# ---------------------------------------------------------------------------

def _is_unsafe_zip_member(name: str) -> str | None:
    if "\x00" in name:
        return "null byte in zip member name"
    if name.startswith(("/", "\\")):
        return "absolute path in zip member"
    if re.match(r"^[A-Za-z]:", name):
        return "Windows drive prefix in zip member"
    if "\\" in name:
        return "backslash path separator in zip member"
    parts = [p for p in name.split("/") if p]
    if any(p == ".." for p in parts):
        return "parent-directory traversal ('..') in zip member"
    return None


def _decode_text_bytes(data: bytes) -> str:
    """Decode text payload handling UTF-16 BOM, UTF-8 BOM, and standard UTF-8 cleanly."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig", errors="replace")
    return data.decode("utf-8", errors="replace")


def _validate_image_bytes(ext: str, data: bytes) -> str | None:
    """Verify minimal format signature so empty/whitespace/spoofed media files cannot pass."""
    if not data:
        return "empty media payload"
    if ext == ".png":
        if not (len(data) >= 24 and data.startswith(b"\x89PNG\r\n\x1a\n")):
            return "invalid PNG magic header"
    elif ext in (".jpg", ".jpeg"):
        if not (len(data) >= 4 and data.startswith(b"\xff\xd8\xff")):
            return "invalid JPEG magic header"
    elif ext == ".webp":
        if not (len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
            return "invalid WebP RIFF/WEBP header"
    elif ext == ".gif":
        if not (len(data) >= 10 and data[:6] in (b"GIF87a", b"GIF89a")):
            return "invalid GIF magic header"
    elif ext == ".avif":
        if not (len(data) >= 12 and data[4:8] == b"ftyp"):
            return "invalid AVIF ftyp header"
    elif ext == ".svg":
        decoded = _decode_text_bytes(data).strip()
        if not decoded or "<svg" not in decoded.lower():
            return "SVG media missing <svg> root element"
    return None


def _is_text_zip_member(filename: str, data: bytes) -> bool:
    clean_name = filename.rstrip(". ")
    ext = os.path.splitext(clean_name)[1].lower()
    if ext in TEXT_EXTENSIONS:
        return True
    if ext in IMAGE_EXTENSIONS or ext in {".pdf", ".zip", ".woff", ".woff2", ".mp4", ".webm", ".ico", ".mp3"}:
        return False
    # UTF-16 or UTF-8 BOM payloads (even without extension) must always be scanned as text
    if data.startswith((b"\xff\xfe", b"\xfe\xff", b"\xef\xbb\xbf")) and len(data) <= MAX_UNKNOWN_TEXT_SCAN_BYTES:
        return True
    # Unknown/no extension: treat as text if bounded and cleanly UTF-8 without NUL bytes
    if len(data) <= MAX_UNKNOWN_TEXT_SCAN_BYTES and b"\x00" not in data:
        try:
            data.decode("utf-8")
            return True
        except UnicodeDecodeError:
            return False
    return False


def _scan_press_text(text: str, target: str) -> list[GateFinding]:
    findings: list[GateFinding] = []
    for code, rx, msg in BRAND_LEAK_RULES + STORE_AND_CLAIM_RULES + CANON_V71_VIOLATION_RULES:
        m = rx.search(text)
        if m:
            findings.append(GateFinding(
                "press_kit_zip", "error", f"press-zip-{code}", target,
                f"Banned/crypto leak in press-kit archive ({msg}; matched {m.group(0)!r})",
            ))
    for code, rx, msg in PRESS_BANNED_CLAIMS_EXTRA:
        for m in rx.finditer(text):
            if code == "claim-legal-invest" and LEGAL_INVEST_ALLOW_RE.search(text[max(0, m.start() - 80): m.start()]):
                continue
            findings.append(GateFinding(
                "press_kit_zip", "error", f"press-zip-{code}", target,
                f"Banned claim in press-kit archive ({msg}; matched {m.group(0)!r})",
            ))
            break
    return findings


def _discover_press_zips(dist_dir: str, explicit_zip: str | None) -> list[str]:
    if explicit_zip is not None:
        return [os.path.abspath(explicit_zip)]

    dist_abs = os.path.abspath(dist_dir)
    candidates: list[str] = [
        os.path.join(dist_abs, "press-kit.zip"),
        os.path.join(dist_abs, "assets", "img", "press", "press-kit.zip"),
        os.path.join(dist_abs, "press", "press-kit.zip"),
    ]
    # Also discover any press-kit .zip linked from dist/press.html (root-relative, relative, or ORIGIN)
    press_html = os.path.join(dist_abs, "press.html")
    if os.path.isfile(press_html):
        try:
            doc = _parse_html(_read_utf8(press_html))
            for href in doc.links:
                clean = href.split("#", 1)[0].split("?", 1)[0].strip()
                if not clean.lower().endswith(".zip"):
                    continue
                if clean.lower().startswith(f"{ORIGIN.lower()}/"):
                    clean = "/" + clean[len(ORIGIN) + 1:]
                if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", clean):
                    continue
                cand = os.path.normpath(os.path.join(dist_abs, clean.lstrip("/")))
                try:
                    if os.path.commonpath([dist_abs, cand]) == dist_abs:
                        candidates.append(cand)
                except ValueError:
                    pass
        except OSError:
            pass

    found: list[str] = []
    seen: set[str] = set()
    for c in candidates:
        c_abs = os.path.abspath(c)
        if c_abs not in seen and os.path.exists(c_abs):
            seen.add(c_abs)
            found.append(c_abs)
    return found


def _read_zip_member_bounded(
    zf: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    max_bytes: int,
) -> tuple[bytes | None, str | None]:
    """Stream-read a ZipInfo member enforcing an exact decompressed byte cap (with CRC verification at EOF)."""
    chunks: list[bytes] = []
    read_total = 0
    try:
        with zf.open(info, "r") as fp:
            while True:
                to_read = min(ZIP_READ_CHUNK_BYTES, max_bytes - read_total + 1)
                chunk = fp.read(to_read)
                if not chunk:
                    break
                read_total += len(chunk)
                if read_total > max_bytes:
                    return None, "size-limit"
                chunks.append(chunk)
    except zipfile.BadZipFile as exc:
        return None, f"corrupt-crc:{exc}"
    except (RuntimeError, OSError) as exc:
        return None, f"read-error:{exc}"
    return b"".join(chunks), None


def run_gate_press_kit_zip(
    dist_dir: str,
    strict: bool,
    explicit_zip: str | None = None,
) -> GateResult:
    t0 = time.monotonic()
    findings: list[GateFinding] = []
    dist_abs = os.path.abspath(dist_dir)
    zips = _discover_press_zips(dist_abs, explicit_zip)

    total_entries = 0
    total_uncompressed = 0
    text_files_scanned = 0
    media_files_found = 0
    rel_paths: list[str] = []

    if not zips:
        findings.append(GateFinding(
            "press_kit_zip", "error", "press-zip-missing", "press-kit.zip",
            "No press-kit.zip found in dist/ (checked dist/press-kit.zip and dist/assets/img/press/press-kit.zip)",
        ))
    else:
        for zp in zips:
            try:
                rel_zip = os.path.relpath(zp, dist_abs).replace(os.sep, "/")
            except ValueError:
                rel_zip = zp
            rel_paths.append(rel_zip)

            if not os.path.isfile(zp):
                findings.append(GateFinding("press_kit_zip", "error", "press-zip-missing", rel_zip, f"Press-kit archive not found: {zp}"))
                continue

            if os.path.getsize(zp) == 0:
                findings.append(GateFinding("press_kit_zip", "error", "press-zip-empty-file", rel_zip, "Press-kit ZIP file is 0 bytes"))
                continue

            try:
                with zipfile.ZipFile(zp, "r") as zf:
                    all_infos = zf.infolist()
                    if len(all_infos) > MAX_ZIP_ENTRIES:
                        findings.append(GateFinding(
                            "press_kit_zip", "error", "press-zip-too-many-entries", rel_zip,
                            f"Press-kit ZIP contains {len(all_infos)} entries (exceeds safety limit of {MAX_ZIP_ENTRIES})",
                        ))
                        continue

                    # Pre-audit ALL entries (including directories!) for traversal, symlinks, special files & nesting
                    file_infos: list[zipfile.ZipInfo] = []
                    seen_member_names_lower: set[str] = set()
                    for info in all_infos:
                        member_target = f"{rel_zip}:{info.filename}"
                        unsafe_reason = _is_unsafe_zip_member(info.filename)
                        if unsafe_reason:
                            findings.append(GateFinding(
                                "press_kit_zip", "error", "press-zip-path-traversal", member_target,
                                f"Unsafe ZIP member path ({unsafe_reason}): {info.filename!r}",
                            ))
                            continue

                        unix_mode = info.external_attr >> 16
                        if stat.S_ISLNK(unix_mode):
                            findings.append(GateFinding(
                                "press_kit_zip", "error", "press-zip-symlink", member_target,
                                f"Symlink entries are forbidden in press-kit ZIP: {info.filename!r}",
                            ))
                            continue
                        if unix_mode and (
                            stat.S_ISFIFO(unix_mode)
                            or stat.S_ISCHR(unix_mode)
                            or stat.S_ISBLK(unix_mode)
                            or stat.S_ISSOCK(unix_mode)
                        ):
                            findings.append(GateFinding(
                                "press_kit_zip", "error", "press-zip-special-file", member_target,
                                f"Special Unix device/FIFO/socket entry forbidden in press-kit ZIP: {info.filename!r}",
                            ))
                            continue

                        parts = [p for p in info.filename.split("/") if p]
                        if len(parts) > MAX_ZIP_NESTING_DEPTH:
                            findings.append(GateFinding(
                                "press_kit_zip", "error", "press-zip-excessive-nesting", member_target,
                                f"ZIP member nesting depth ({len(parts)}) exceeds maximum ({MAX_ZIP_NESTING_DEPTH}): {info.filename!r}",
                            ))

                        if info.is_dir():
                            continue

                        norm_member = "/".join(parts).lower()
                        if norm_member in seen_member_names_lower:
                            findings.append(GateFinding(
                                "press_kit_zip", "error", "press-zip-duplicate-entry", member_target,
                                f"Duplicate (or case-colliding) ZIP member path: {info.filename!r}",
                            ))
                        else:
                            seen_member_names_lower.add(norm_member)
                        file_infos.append(info)

                    if not file_infos:
                        if not any(f.target.startswith(f"{rel_zip}:") for f in findings):
                            findings.append(GateFinding(
                                "press_kit_zip", "error", "press-zip-no-entries", rel_zip,
                                "Press-kit ZIP contains zero files",
                            ))
                        continue

                    archive_uncompressed = 0
                    has_logo = False
                    has_editorial_media_or_sheet = False
                    valid_media_or_sheet_count = 0
                    aborted_bomb = False

                    for info in file_infos:
                        total_entries += 1
                        member_target = f"{rel_zip}:{info.filename}"

                        if info.file_size <= 0:
                            findings.append(GateFinding(
                                "press_kit_zip", "error", "press-zip-zero-byte-entry", member_target,
                                f"Press-kit ZIP contains 0-byte file: {info.filename!r}",
                            ))
                            continue

                        # Guard declared size & zip-bomb compression ratio BEFORE decompressing a single byte
                        if info.file_size > MAX_ZIP_UNCOMPRESSED_BYTES or (
                            archive_uncompressed + info.file_size > MAX_ZIP_UNCOMPRESSED_BYTES
                        ):
                            findings.append(GateFinding(
                                "press_kit_zip", "error", "press-zip-size-limit", rel_zip,
                                f"Press-kit ZIP uncompressed payload exceeds {MAX_ZIP_UNCOMPRESSED_BYTES // (1024 * 1024)} MB safety limit",
                            ))
                            aborted_bomb = True
                            break

                        if info.file_size > 1024 * 1024:
                            if info.compress_size <= 0 or (info.file_size / info.compress_size) > MAX_ZIP_COMPRESSION_RATIO:
                                ratio = (info.file_size / info.compress_size) if info.compress_size > 0 else float("inf")
                                findings.append(GateFinding(
                                    "press_kit_zip", "error", "press-zip-bomb-ratio", member_target,
                                    f"Suspicious compression ratio ({ratio:.1f}x on {info.file_size}B) exceeds {MAX_ZIP_COMPRESSION_RATIO:.0f}x zip-bomb guard",
                                ))
                                aborted_bomb = True
                                break

                        remaining_budget = MAX_ZIP_UNCOMPRESSED_BYTES - archive_uncompressed
                        data, read_err = _read_zip_member_bounded(zf, info, remaining_budget)
                        if read_err is not None or data is None:
                            if read_err == "size-limit":
                                findings.append(GateFinding(
                                    "press_kit_zip", "error", "press-zip-size-limit", rel_zip,
                                    f"Press-kit ZIP actual decompressed stream exceeds {MAX_ZIP_UNCOMPRESSED_BYTES // (1024 * 1024)} MB safety limit (possible zip bomb)",
                                ))
                                aborted_bomb = True
                                break
                            if read_err and read_err.startswith("corrupt-crc:"):
                                findings.append(GateFinding(
                                    "press_kit_zip", "error", "press-zip-corrupt-crc", member_target,
                                    f"Corrupt ZIP CRC on member {info.filename!r}: {read_err.split(':', 1)[1]}",
                                ))
                                continue
                            findings.append(GateFinding(
                                "press_kit_zip", "error", "press-zip-read-error", member_target,
                                f"Cannot read member {info.filename!r}: {read_err}",
                            ))
                            continue

                        actual_size = len(data)
                        if actual_size == 0:
                            findings.append(GateFinding(
                                "press_kit_zip", "error", "press-zip-zero-byte-entry", member_target,
                                f"Press-kit ZIP member decompressed to 0 bytes: {info.filename!r}",
                            ))
                            continue
                        if actual_size != info.file_size:
                            findings.append(GateFinding(
                                "press_kit_zip", "error", "press-zip-size-mismatch", member_target,
                                f"ZIP header file_size ({info.file_size}) does not match actual decompressed size ({actual_size})",
                            ))

                        archive_uncompressed += actual_size
                        total_uncompressed += actual_size

                        base = os.path.basename(info.filename.rstrip("/")).lower()
                        ext = os.path.splitext(base.rstrip(". "))[1]
                        media_valid = True
                        if ext in IMAGE_EXTENSIONS:
                            img_err = _validate_image_bytes(ext, data)
                            if img_err:
                                media_valid = False
                                findings.append(GateFinding(
                                    "press_kit_zip", "error", "press-zip-invalid-media", member_target,
                                    f"Invalid or empty media asset {info.filename!r}: {img_err}",
                                ))
                            else:
                                media_files_found += 1
                                if "logo" in base:
                                    has_logo = True
                                    valid_media_or_sheet_count += 1
                                elif any(tok in base for tok in ("cover", "fractured-code", "keyframe", "hero", "poster", "press")):
                                    has_editorial_media_or_sheet = True
                                    valid_media_or_sheet_count += 1

                        if _is_text_zip_member(info.filename, data):
                            text_files_scanned += 1
                            decoded = _decode_text_bytes(data)
                            if not decoded.strip():
                                findings.append(GateFinding(
                                    "press_kit_zip", "error", "press-zip-empty-text-entry", member_target,
                                    f"Press-kit ZIP text file is empty/whitespace-only: {info.filename!r}",
                                ))
                            else:
                                findings.extend(_scan_press_text(decoded, member_target))
                                if ext in {".md", ".txt", ".json", ".html", ".htm", ""} and any(
                                    tok in base for tok in ("fact", "sheet", "press", "bio", "readme", "kit", "canon")
                                ):
                                    has_editorial_media_or_sheet = True
                                    valid_media_or_sheet_count += 1
                        elif ext == ".pdf" and any(
                            tok in base for tok in ("fact", "sheet", "press", "bio", "readme", "kit", "canon")
                        ):
                            if data.startswith(b"%PDF-"):
                                has_editorial_media_or_sheet = True
                                valid_media_or_sheet_count += 1
                            else:
                                findings.append(GateFinding(
                                    "press_kit_zip", "error", "press-zip-invalid-media", member_target,
                                    f"Invalid PDF press document {info.filename!r}: missing %PDF- header",
                                ))
                        elif media_valid and ext not in IMAGE_EXTENSIONS:
                            pass

                    if not aborted_bomb:
                        if not has_logo:
                            findings.append(GateFinding(
                                "press_kit_zip", "error", "press-zip-missing-logo", rel_zip,
                                "Press-kit ZIP missing expected brand logo asset (e.g. goalworld-logo.svg / goalworld-logo-512.png)",
                            ))
                        if not has_editorial_media_or_sheet or valid_media_or_sheet_count < 2:
                            findings.append(GateFinding(
                                "press_kit_zip", "error", "press-zip-missing-expected-contents", rel_zip,
                                "Press-kit ZIP missing expected cover/key-art media or fact-sheet contents",
                            ))

            except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError) as exc:
                findings.append(GateFinding(
                    "press_kit_zip", "error", "press-zip-corrupt", rel_zip,
                    f"Invalid or corrupted ZIP archive: {exc}",
                ))

    dur = int((time.monotonic() - t0) * 1000)
    status = _gate_status(findings, strict)
    summary = (
        f"{len(rel_paths)} archive(s) ({', '.join(rel_paths) or 'none'}), "
        f"{total_entries} files ({total_uncompressed / 1024:.1f} KB), "
        f"{media_files_found} media, {text_files_scanned} text scanned"
    )
    return GateResult(
        id="press_kit_zip",
        name="Press-Kit ZIP Integrity & Hygiene",
        status=status,
        duration_ms=dur,
        summary=summary,
        metrics={
            "archives_checked": len(rel_paths),
            "archive_paths": rel_paths,
            "total_entries": total_entries,
            "total_uncompressed_bytes": total_uncompressed,
            "media_files_found": media_files_found,
            "text_files_scanned": text_files_scanned,
        },
        findings=findings,
    )


# ---------------------------------------------------------------------------
# Gate 7: Kit Form 10366763 & Book-Funnel Canon v7.1 Verifier
# ---------------------------------------------------------------------------

def _check_reader_canon_page(rel: str, raw_html: str, doc: StructuredHtmlInspector) -> list[GateFinding]:
    findings: list[GateFinding] = []
    vis = doc.visible_text

    # Zero GoalChain/Solana/crypto leaks across BOTH raw HTML and visible text
    for code, rx, msg in BRAND_LEAK_RULES:
        m = rx.search(raw_html) or rx.search(vis)
        if m:
            findings.append(GateFinding(
                "kit_book_funnel", "error", code, rel,
                f"{msg} (matched {m.group(0)!r})",
            ))

    # Zero unverified stores / pre-order claims
    for code, rx, msg in STORE_AND_CLAIM_RULES:
        m = rx.search(vis)
        if m:
            findings.append(GateFinding(
                "kit_book_funnel", "error", code, rel,
                f"{msg} (matched {m.group(0)!r})",
            ))

    # Strict Canon v7.1 violations (Neo-Veridia, Kora sister, Voice of the Void, stale year, chapter/price drift)
    for code, rx, msg in CANON_V71_VIOLATION_RULES:
        m = rx.search(vis)
        if m:
            findings.append(GateFinding(
                "kit_book_funnel", "error", code, rel,
                f"{msg} (matched {m.group(0)!r})",
            ))

    # Required Canon v7.1 positive invariants
    if "neo-citania" not in vis.lower():
        findings.append(GateFinding("kit_book_funnel", "error", "canon-missing-neo-citania", rel, "Missing canon city 'Neo-Citania'"))
    if not CANON_CHAPTER_COUNT_RE.search(vis):
        findings.append(GateFinding("kit_book_funnel", "error", "canon-missing-chapter-count", rel, "Missing Canon v7.1 structure ('15 chapters + epilogue')"))
    if not CANON_KORA_PARTNER_RE.search(vis):
        findings.append(GateFinding("kit_book_funnel", "error", "canon-missing-kora-partner", rel, "Must identify Kora Vega as Mileo's partner"))
    if "2027" not in vis:
        findings.append(GateFinding("kit_book_funnel", "error", "canon-missing-2027", rel, "Missing '2027' launch window"))
    if "made with ai" not in vis.lower():
        findings.append(GateFinding("kit_book_funnel", "error", "canon-missing-ai-disclosure", rel, "Missing honest 'Made with AI' disclosure"))

    return findings


def run_gate_kit_book_funnel(dist_dir: str, strict: bool) -> GateResult:
    t0 = time.monotonic()
    findings: list[GateFinding] = []
    metrics: dict[str, Any] = {
        "kit_form_id": KIT_FORM_ID,
        "kit_endpoint_verified": False,
        "double_opt_in_verified": False,
        "pricing_verified": False,
        "book_mirror_parity": None,
        "universe_mirror_parity": None,
    }

    book_path = os.path.join(dist_dir, "book.html")
    universe_path = os.path.join(dist_dir, "universe.html")
    site_js_path = os.path.join(dist_dir, "assets", "js", "site.js")

    book_raw = ""
    universe_raw = ""
    book_doc: StructuredHtmlInspector | None = None
    universe_doc: StructuredHtmlInspector | None = None

    # 1. Verify book.html exists, Kit form 10366763, double opt-in & Canon v7.1
    if not os.path.isfile(book_path):
        findings.append(GateFinding("kit_book_funnel", "error", "funnel-book-missing", "book.html", "dist/book.html is missing"))
    else:
        book_raw = _read_utf8(book_path)
        book_doc = _parse_html(book_raw)
        findings.extend(_check_reader_canon_page("book.html", book_raw, book_doc))

        # Exact Kit Form 10366763 verification (including visibility, enabled state, method, & controls)
        kit_forms = [
            f for f in book_doc.forms
            if f["action"] == KIT_ENDPOINT
            and f["data-kit-endpoint"] == KIT_ENDPOINT
            and f["method"] == "post"
            and f["data-sv-form"] == KIT_FORM_ID
        ]
        if not kit_forms:
            # Diagnose wrong method explicitly if a Kit 10366763 form exists with non-POST method
            wrong_method_forms = [
                f for f in book_doc.forms
                if (
                    f["action"] == KIT_ENDPOINT
                    or f["data-kit-endpoint"] == KIT_ENDPOINT
                    or f["data-sv-form"] == KIT_FORM_ID
                )
                and f["method"] != "post"
            ]
            if wrong_method_forms:
                findings.append(GateFinding(
                    "kit_book_funnel", "error", "funnel-kit-wrong-method", "book.html",
                    f"Kit form {KIT_FORM_ID} must use method='post' (got {wrong_method_forms[0]['method']!r})",
                ))
            findings.append(GateFinding(
                "kit_book_funnel", "error", "funnel-kit-form-10366763-missing", "book.html",
                f"Missing exact Kit form {KIT_FORM_ID} (action={KIT_ENDPOINT!r}, data-kit-endpoint={KIT_ENDPOINT!r}, method='post', data-sv-form={KIT_FORM_ID!r})",
            ))
        else:
            all_kit_forms_ok = True
            for kf in kit_forms:
                form_ok = True
                if kf.get("hidden"):
                    form_ok = False
                    findings.append(GateFinding(
                        "kit_book_funnel", "error", "funnel-kit-form-hidden", "book.html",
                        f"Kit form {KIT_FORM_ID} (or an ancestor container) is hidden/inert/display:none",
                    ))
                if kf.get("disabled"):
                    form_ok = False
                    findings.append(GateFinding(
                        "kit_book_funnel", "error", "funnel-kit-form-disabled", "book.html",
                        f"Kit form {KIT_FORM_ID} (or an ancestor fieldset) is disabled",
                    ))
                if not kf.get("has_waitlist_attr"):
                    form_ok = False
                    findings.append(GateFinding(
                        "kit_book_funnel", "error", "funnel-kit-waitlist-attr-missing", "book.html",
                        f"Kit form {KIT_FORM_ID} missing 'data-waitlist-form' hook required by site.js",
                    ))

                email_inputs = [i for i in kf["inputs"] if i["type"] == "email" and i["name"] == "email_address"]
                if not email_inputs:
                    form_ok = False
                    findings.append(GateFinding("kit_book_funnel", "error", "funnel-kit-email-missing", "book.html", "Kit form missing <input type='email' name='email_address'>"))
                else:
                    usable_email = [
                        i for i in email_inputs
                        if not i.get("disabled") and not i.get("readonly") and not i.get("hidden")
                    ]
                    if not usable_email:
                        form_ok = False
                        if all(i.get("hidden") for i in email_inputs):
                            findings.append(GateFinding("kit_book_funnel", "error", "funnel-kit-email-hidden", "book.html", "Kit email input is hidden"))
                        else:
                            findings.append(GateFinding("kit_book_funnel", "error", "funnel-kit-email-disabled", "book.html", "Kit email input is disabled or readonly"))

                arc_inputs = [i for i in kf["inputs"] if i["type"] == "checkbox" and i["name"] == "arc_interest"]
                if not arc_inputs:
                    form_ok = False
                    findings.append(GateFinding("kit_book_funnel", "error", "funnel-kit-arc-missing", "book.html", "Kit form missing ARC checkbox <input type='checkbox' name='arc_interest'>"))
                elif not any(not i.get("disabled") and not i.get("hidden") for i in arc_inputs):
                    form_ok = False
                    findings.append(GateFinding("kit_book_funnel", "error", "funnel-kit-arc-disabled", "book.html", "Kit ARC checkbox is disabled or hidden"))

                submits = kf.get("submits", [])
                if not submits:
                    form_ok = False
                    findings.append(GateFinding("kit_book_funnel", "error", "funnel-kit-submit-missing", "book.html", "Kit form missing submit button"))
                else:
                    usable_submits = [s for s in submits if not s.get("disabled") and not s.get("hidden")]
                    if not usable_submits:
                        form_ok = False
                        if all(s.get("hidden") for s in submits):
                            findings.append(GateFinding("kit_book_funnel", "error", "funnel-kit-submit-hidden", "book.html", "Kit submit button is hidden"))
                        else:
                            findings.append(GateFinding("kit_book_funnel", "error", "funnel-kit-submit-disabled", "book.html", "Kit submit button is disabled"))

                if not form_ok:
                    all_kit_forms_ok = False

            if all_kit_forms_ok:
                metrics["kit_endpoint_verified"] = True

        # Double opt-in messaging check (book.html fallback + site.js runtime handler)
        html_optin_ok = bool(DOUBLE_OPTIN_HTML_RE.search(book_doc.noscript_text) or DOUBLE_OPTIN_HTML_RE.search(book_doc.visible_text))
        js_optin_ok = False
        if not os.path.isfile(site_js_path):
            findings.append(GateFinding(
                "kit_book_funnel", "error", "funnel-site-js-missing", "assets/js/site.js",
                "dist/assets/js/site.js is missing (cannot verify Kit waitlist JS handler or double opt-in messaging)",
            ))
        else:
            site_js = _read_utf8(site_js_path)
            js_optin_ok = bool(re.search(r"check\s+your\s+email\s+to\s+confirm", site_js, re.IGNORECASE)) and (
                "confirmation link" in site_js.lower()
            )
            if not js_optin_ok:
                findings.append(GateFinding(
                    "kit_book_funnel", "error", "funnel-double-optin-js-missing", "assets/js/site.js",
                    "site.js missing double opt-in confirmation messaging ('check your email to confirm' / 'confirmation link')",
                ))
            for required_field in ('"email_address"', '"fields[source]"', '"fields[funnel]"', '"fields[lang]"', '"fields[arc_interest]"'):
                if required_field not in site_js:
                    findings.append(GateFinding(
                        "kit_book_funnel", "error", "funnel-kit-js-field-missing", "assets/js/site.js",
                        f"site.js missing Kit form payload field {required_field}",
                    ))
        if not html_optin_ok:
            findings.append(GateFinding(
                "kit_book_funnel", "error", "funnel-double-optin-html-missing", "book.html",
                "book.html missing double opt-in confirmation messaging (inbox / confirmation link notice)",
            ))
        metrics["double_opt_in_verified"] = html_optin_ok and js_optin_ok

        # Mirror parity check (book/index.html)
        book_mirror = os.path.join(dist_dir, "book", "index.html")
        if not os.path.isfile(book_mirror):
            metrics["book_mirror_parity"] = False
            findings.append(GateFinding(
                "kit_book_funnel", "error", "funnel-book-mirror-missing", "book/index.html",
                "dist/book/index.html extensionless mirror is missing",
            ))
        else:
            mirror_raw = _read_utf8(book_mirror)
            metrics["book_mirror_parity"] = (mirror_raw == book_raw)
            if mirror_raw != book_raw:
                findings.append(GateFinding(
                    "kit_book_funnel", "error", "funnel-book-mirror-drift", "book/index.html",
                    "dist/book/index.html drifted from dist/book.html",
                ))

    # 2. Verify universe.html exists, waitlist CTA, zero spoilers & Canon v7.1
    if not os.path.isfile(universe_path):
        findings.append(GateFinding("kit_book_funnel", "error", "funnel-universe-missing", "universe.html", "dist/universe.html is missing"))
    else:
        universe_raw = _read_utf8(universe_path)
        universe_doc = _parse_html(universe_raw)
        findings.extend(_check_reader_canon_page("universe.html", universe_raw, universe_doc))

        # Zero Book 1 ending spoilers on /universe
        u_vis = universe_doc.visible_text
        for code, rx, msg in UNIVERSE_SPOILER_RULES:
            m = rx.search(u_vis)
            if m:
                findings.append(GateFinding("kit_book_funnel", "error", code, "universe.html", f"{msg} (matched {m.group(0)!r})"))

        # Visible waitlist CTA bridge to /book.html#waitlist (or visible direct Kit form)
        has_cta = any(
            not ld.get("hidden")
            and ld["href"] in ("/book.html#waitlist", "/book#waitlist", f"{ORIGIN}/book.html#waitlist")
            for ld in universe_doc.link_details
        ) or any(
            not f.get("hidden") and not f.get("disabled") and f["data-kit-endpoint"] == KIT_ENDPOINT
            for f in universe_doc.forms
        )
        if not has_cta:
            findings.append(GateFinding(
                "kit_book_funnel", "error", "funnel-universe-waitlist-missing", "universe.html",
                "universe.html missing visible waitlist CTA linking to /book.html#waitlist",
            ))

        # Pricing invariant: $0.99 launch week & $3.99 regular
        combined_vis = (book_doc.visible_text if book_doc else "") + "\n" + u_vis
        has_launch_price = "$0.99" in u_vis and "$0.99" in combined_vis
        has_regular_price = "$3.99" in u_vis and "$3.99" in combined_vis
        if not (has_launch_price and has_regular_price):
            findings.append(GateFinding(
                "kit_book_funnel", "error", "canon-missing-pricing", "universe.html",
                "Book funnel missing Canon v7.1 pricing ($0.99 launch week / $3.99 regular)",
            ))
        else:
            metrics["pricing_verified"] = True

        # Mirror parity check (universe/index.html)
        uni_mirror = os.path.join(dist_dir, "universe", "index.html")
        if not os.path.isfile(uni_mirror):
            metrics["universe_mirror_parity"] = False
            findings.append(GateFinding(
                "kit_book_funnel", "error", "funnel-universe-mirror-missing", "universe/index.html",
                "dist/universe/index.html extensionless mirror is missing",
            ))
        else:
            mirror_raw = _read_utf8(uni_mirror)
            metrics["universe_mirror_parity"] = (mirror_raw == universe_raw)
            if mirror_raw != universe_raw:
                findings.append(GateFinding(
                    "kit_book_funnel", "error", "funnel-universe-mirror-drift", "universe/index.html",
                    "dist/universe/index.html drifted from dist/universe.html",
                ))

    dur = int((time.monotonic() - t0) * 1000)
    status = _gate_status(findings, strict)
    summary = (
        f"Kit {KIT_FORM_ID}={'OK' if metrics['kit_endpoint_verified'] else 'FAIL'}, "
        f"double-opt-in={'OK' if metrics['double_opt_in_verified'] else 'FAIL'}, "
        f"pricing($0.99/$3.99)={'OK' if metrics['pricing_verified'] else 'FAIL'}, "
        f"errors={sum(1 for f in findings if f.severity == 'error')}"
    )
    return GateResult(
        id="kit_book_funnel",
        name="Kit Form 10366763 & Canon v7.1 Book Funnel",
        status=status,
        duration_ms=dur,
        summary=summary,
        metrics=metrics,
        findings=findings,
    )


# ---------------------------------------------------------------------------
# Orchestrator, Formatting & CLI
# ---------------------------------------------------------------------------

def run_all_gates(
    dist_dir: str,
    *,
    site_dir: str = DEFAULT_SITE_DIR,
    run_build: bool = False,
    strict: bool = False,
    press_zip: str | None = None,
) -> dict[str, Any]:
    t0 = time.monotonic()
    dist_abs = os.path.abspath(dist_dir)
    site_abs = os.path.abspath(site_dir)

    if run_build:
        if not os.path.isdir(site_abs):
            raise FileNotFoundError(f"site directory not found: {site_abs}")
        if os.path.exists(dist_abs) and not os.path.isdir(dist_abs):
            raise NotADirectoryError(f"target path is not a directory: {dist_abs}")
    else:
        if not os.path.exists(dist_abs):
            raise FileNotFoundError(f"dist directory not found: {dist_abs}")
        if not os.path.isdir(dist_abs):
            raise NotADirectoryError(f"target path is not a directory: {dist_abs}")
        if not _list_html_files(dist_abs):
            raise ValueError(f"no HTML files found in {dist_abs}")

    if press_zip is not None and not os.path.isfile(os.path.abspath(press_zip)):
        raise FileNotFoundError(f"--press-zip file not found: {press_zip}")

    gates: list[GateResult] = []
    g_build = run_gate_build(dist_abs, site_abs, run_build=run_build, strict=strict)
    gates.append(g_build)

    # If --build ran and still failed to create a valid dist/, raise cleanly for non-existent path
    if run_build:
        if not os.path.isdir(dist_abs) or not _list_html_files(dist_abs):
            # If build itself failed, report FAIL cleanly; if custom dist_dir was invalid, raise usage error
            if g_build.status == "PASS":
                raise FileNotFoundError(f"dist directory missing or empty after build: {dist_abs}")

    if os.path.isdir(dist_abs) and _list_html_files(dist_abs):
        gates.append(run_gate_site_health(dist_abs, strict=strict))
        gates.append(run_gate_links(dist_abs, strict=strict))
        gates.append(run_gate_banned_strings(dist_abs, strict=strict))
        gates.append(run_gate_seo_structured_data(dist_abs, strict=strict))
        gates.append(run_gate_press_kit_zip(dist_abs, strict=strict, explicit_zip=press_zip))
        gates.append(run_gate_kit_book_funnel(dist_abs, strict=strict))

    all_findings = [f for g in gates for f in g.findings]
    total_errors = sum(1 for f in all_findings if f.severity == "error")
    total_warnings = sum(1 for f in all_findings if f.severity == "warning")
    gates_passed = sum(1 for g in gates if g.status == "PASS")
    gates_warned = sum(1 for g in gates if g.status == "WARN")
    gates_failed = sum(1 for g in gates if g.status == "FAIL")
    passed = (gates_failed == 0) and (total_errors == 0) and (not strict or total_warnings == 0)

    return {
        "version": "1.0",
        "canon": "v7.1",
        "dist_dir": dist_abs,
        "site_dir": site_abs,
        "strict": strict,
        "build_requested": run_build,
        "passed": passed,
        "duration_ms": int((time.monotonic() - t0) * 1000),
        "summary": {
            "gates_total": len(gates),
            "gates_passed": gates_passed,
            "gates_warned": gates_warned,
            "gates_failed": gates_failed,
            "errors": total_errors,
            "warnings": total_warnings,
        },
        "gates": [g.to_dict() for g in gates],
        "findings": [f.to_dict() for f in all_findings],
    }


def format_report(report: dict[str, Any]) -> str:
    s = report["summary"]
    lines: list[str] = []
    lines.append("Fractured Code & GoalWorld — Launch Readiness Gate (Canon v7.1)")
    lines.append("=" * 96)
    lines.append(
        f"Target : {report['dist_dir']}\n"
        f"Mode   : {'strict' if report['strict'] else 'standard'}"
        f"{' + --build' if report['build_requested'] else ''}  |  "
        f"Gates: {s['gates_passed']}/{s['gates_total']} PASS  |  "
        f"Errors: {s['errors']}  |  Warnings: {s['warnings']}  |  "
        f"Time: {report['duration_ms']} ms"
    )
    lines.append("-" * 96)
    lines.append(f"{'#':<3} {'GATE':<22} {'STATUS':<7} {'ERR':>3} {'WRN':>3} {'TIME':>7}  SUMMARY")
    lines.append("-" * 96)

    for idx, g in enumerate(report["gates"], 1):
        lines.append(
            f"{idx:<3} {g['id']:<22} {g['status']:<7} {g['errors']:>3} {g['warnings']:>3} "
            f"{g['duration_ms']:>5}ms  {g['summary']}"
        )

    if report["findings"]:
        lines.append("-" * 96)
        lines.append("FINDINGS:")
        for f in report["findings"]:
            lines.append(
                f"  [{f['severity'].upper():<7}] [{f['gate']}:{f['code']}] {f['target']} — {f['message']}"
            )

    lines.append("=" * 96)
    verdict = "PASS" if report["passed"] else "FAIL"
    lines.append(f"VERDICT: {verdict} ({s['gates_passed']}/{s['gates_total']} gates passed, {s['errors']} errors, {s['warnings']} warnings)")
    return "\n".join(lines)


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Unified Launch Readiness Gate for Fractured Code & GoalWorld (goalworld_site/)."
    )
    ap.add_argument(
        "dist_dir",
        nargs="?",
        default=DEFAULT_DIST_DIR,
        help=f"Path to built dist/ directory (default: {DEFAULT_DIST_DIR})",
    )
    ap.add_argument("--build", action="store_true", help="Run a fresh 'node build.mjs' before executing launch gates")
    ap.add_argument("--strict", action="store_true", help="Fail on warnings as well as errors")
    ap.add_argument("--json", action="store_true", help="Output machine-readable JSON report to stdout")
    ap.add_argument("--press-zip", default=None, help="Explicit path to press-kit.zip (default: auto-discover in dist/)")
    ap.add_argument("--site-dir", default=DEFAULT_SITE_DIR, help=argparse.SUPPRESS)
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_arg_parser()
    try:
        args = ap.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
        return code

    try:
        report = run_all_gates(
            args.dist_dir,
            site_dir=args.site_dir,
            run_build=args.build,
            strict=args.strict,
            press_zip=args.press_zip,
        )
    except (FileNotFoundError, NotADirectoryError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=False))
    else:
        print(format_report(report))

    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
