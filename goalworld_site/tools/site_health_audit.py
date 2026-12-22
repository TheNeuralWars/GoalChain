#!/usr/bin/env python3
"""Automated Site, Funnel, SEO, Accessibility, Link, Canon v7.1 & Asset Health Audit Suite.

Zero external dependencies (Python 3 stdlib only). Audits a built goalworld_site
dist/ directory across six dimensions:
  1. SEO & social metadata (title, description, canonical, OG, Twitter, JSON-LD)
  2. Accessibility & SVG widget hygiene (lang, viewport, single h1, img alt,
     control/input labels, landmarks, duplicate IDs, interactive SVG inside role="img")
  3. Brand-separation & Canon v7.1 hygiene (zero crypto/GoalChain/Solana/NFT leaks on
     book/universe surfaces, zero store names, 15 chapters + epilogue, Kora Vega = partner,
     $0.99 launch / $3.99 regular pricing, 2027-only launch year, honest "Made with AI"
     disclosure, zero Book 1 ending spoilers on /universe, universe-canon.json schema & safety)
  4. Kit Free waitlist funnel integrity (form 10366763 on /book; CTA on /universe)
  5. Internal & relative link + anchor integrity (href/src/srcset/preload resolution,
     mirror-page relative path safety, path-traversal guard, #fragment anchor checks)
  6. Asset weight budget (flags images > 1.5 MB and unreadable/broken asset symlinks)

Usage:
  python3 tools/site_health_audit.py [dist_dir] [--strict] [--format table|json]
                                     [--max-image-bytes 1572864]

Exit codes:
  0 = pass (0 errors; and 0 warnings when --strict is set)
  1 = audit failure (errors found, or warnings found under --strict)
  2 = invalid CLI arguments or missing/invalid target directory / HTML files
"""

from __future__ import annotations

import argparse
import dataclasses
import html
import json
import math
import os
import re
import sys
import urllib.parse
from html.parser import HTMLParser
from typing import Any

KIT_FORM_ID = "10366763"
KIT_ENDPOINT = f"https://app.kit.com/forms/{KIT_FORM_ID}/subscriptions"
DEFAULT_MAX_IMAGE_BYTES = int(1.5 * 1024 * 1024)  # 1.5 MB = 1,572,864 bytes

IMAGE_EXTS = {".webp", ".png", ".jpg", ".jpeg", ".gif", ".avif", ".svg"}
SKIP_TEXT_TAGS = {"script", "style", "noscript", "template"}
VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}
LOCAL_LINK_RELS = {
    "stylesheet", "icon", "apple-touch-icon", "manifest", "ard", "ai-catalog",
}

HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
SAFE_ASSET_PATH_RE = re.compile(r"^/assets/[A-Za-z0-9._/-]+$")

READER_SURFACE_PAGES = {
    "book.html",
    "book/index.html",
    "universe.html",
    "universe/index.html",
}

BOOK_PAGES = {"book.html", "book/index.html"}
UNIVERSE_PAGES = {"universe.html", "universe/index.html"}

BRAND_LEAK_RULES: list[tuple[str, re.Pattern[str], str]] = [
    ("brand-goalchain", re.compile(r"\bGoalChain\b", re.IGNORECASE), "GoalChain leak on reader surface"),
    ("brand-solana", re.compile(r"\bSolana\b", re.IGNORECASE), "Solana leak on reader surface"),
    ("brand-tokens", re.compile(r"\btokens?\b", re.IGNORECASE), "Token/tokens leak on reader surface"),
    ("brand-crypto", re.compile(r"\bcrypto(?:currency)?\b", re.IGNORECASE), "Crypto leak on reader surface"),
    ("brand-blockchain", re.compile(r"\bblockchain\b", re.IGNORECASE), "Blockchain leak on reader surface"),
    ("brand-web3", re.compile(r"\bweb3\b", re.IGNORECASE), "Web3 leak on reader surface"),
    ("brand-wallet", re.compile(r"\bwallet\b", re.IGNORECASE), "Wallet leak on reader surface"),
    ("brand-nft", re.compile(r"\bNFTs?\b", re.IGNORECASE), "NFT leak on reader surface"),
    ("brand-onchain", re.compile(r"\bon-?chain\b", re.IGNORECASE), "On-chain leak on reader surface"),
    ("brand-staking", re.compile(r"\bstaking\b", re.IGNORECASE), "Staking leak on reader surface"),
    ("brand-airdrop", re.compile(r"\bairdrops?\b", re.IGNORECASE), "Airdrop leak on reader surface"),
    ("brand-defi", re.compile(r"\bDeFi\b", re.IGNORECASE), "DeFi leak on reader surface"),
    ("brand-tokenomics", re.compile(r"\btokenomics\b", re.IGNORECASE), "Tokenomics leak on reader surface"),
    ("brand-matchday", re.compile(r"\bMatchday\b", re.IGNORECASE), "Matchday game leak on reader surface"),
    ("brand-devnet", re.compile(r"\bDevnet\b", re.IGNORECASE), "Devnet leak on reader surface"),
    ("brand-play-url", re.compile(r"play\.goalworld\.fun", re.IGNORECASE), "play.goalworld.fun link leak on reader surface"),
]

STORE_AND_LAUNCH_RULES: list[tuple[str, re.Pattern[str], str]] = [
    ("store-amazon", re.compile(r"\bAmazon\b", re.IGNORECASE), "Unverified store name (Amazon) on reader surface"),
    ("store-kindle", re.compile(r"\bKindle\b", re.IGNORECASE), "Unverified store name (Kindle) on reader surface"),
    ("store-kdp", re.compile(r"\bKDP\b", re.IGNORECASE), "Unverified store/program name (KDP) on reader surface"),
    ("store-apple-books", re.compile(r"\bApple\s+Books\b", re.IGNORECASE), "Unverified store name (Apple Books) on reader surface"),
    ("store-kobo", re.compile(r"\bKobo\b", re.IGNORECASE), "Unverified store name (Kobo) on reader surface"),
    ("store-bn", re.compile(r"\bBarnes\s*(?:&|and)\s*Noble\b", re.IGNORECASE), "Unverified store name (Barnes & Noble) on reader surface"),
    ("store-audible", re.compile(r"\bAudible\b", re.IGNORECASE), "Unverified store name (Audible) on reader surface"),
    ("claim-preorder", re.compile(r"\bpre-?order\b|\bprerreserva\b", re.IGNORECASE), "Banned pre-order claim"),
]

GLOBAL_CANON_RULES: list[tuple[str, re.Pattern[str], str]] = [
    ("canon-neo-veridia", re.compile(r"Neo[- ]Veridia", re.IGNORECASE), "Pre-v7 city name 'Neo-Veridia'; canon is 'Neo-Citania'"),
    (
        "canon-kora-sister",
        re.compile(
            r"Kora(?:\s+Vega)?[^.!?\n]{0,120}\b(?:sister|sibling)\b"
            r"|\b(?:sister|sibling)\b[^.!?\n]{0,120}\bKora\b"
            r"|\bKora\s+Chen\b",
            re.IGNORECASE,
        ),
        "Canon v7.1 error: Kora Vega is Mileo Chen's partner, never sister",
    ),
    ("canon-void-voice", re.compile(r"Voice\s+of\s+the\s+Void", re.IGNORECASE), "Non-canon phrase 'Voice of the Void'"),
    ("policy-ai-voices", re.compile(r"\bAI\s+voices?\b|\bTTS\b|text[- ]to[- ]speech", re.IGNORECASE), "Policy error: must not advertise AI voices / TTS"),
]

CANON_V71_DRIFT_RULES: list[tuple[str, re.Pattern[str], str]] = [
    (
        "canon-stale-launch-year",
        re.compile(
            r"\b(?:releas(?:e|es|ing)|launch(?:es|ing)?|coming|publish(?:ed|ing)?|debut|waitlist|edition|book\s*1)[^.!?\n]{0,45}\b202[56]\b"
            r"|\b202[56]\b[^.!?\n]{0,35}\b(?:release|launch|debut|waitlist|edition|publication)\b",
            re.IGNORECASE,
        ),
        "Canon v7.1 error: stale 2025/2026 launch year on reader surface (must be 2027 only)",
    ),
    (
        "canon-chapter-count-drift",
        re.compile(
            r"\b(?:(?:[1-9]|1[0-4]|1[6-9]|2\d)\s+chapters?\b"
            r"|(?:ten|eleven|twelve|thirteen|fourteen|sixteen|seventeen|eighteen|nineteen|twenty)\s+chapters?\b)",
            re.IGNORECASE,
        ),
        "Canon v7.1 error: chapter count drift (Fractured Code is 15 chapters + epilogue)",
    ),
    (
        "canon-pricing-drift",
        re.compile(r"\$(?!0\.99\b|3\.99\b)\d+\.\d{2}\b"),
        "Canon v7.1 error: non-canon pricing (must be $0.99 launch week, then $3.99 regular)",
    ),
]

CANON_CHAPTER_COUNT_RE = re.compile(
    r"\b15\s+chapters\s*\+\s*epilogue\b|\bfifteen\s+chapters\s+and\s+an\s+epilogue\b",
    re.IGNORECASE,
)
CANON_KORA_PARTNER_RE = re.compile(
    r"Kora\s+Vega[^.!?\n]{0,140}\bpartner\b|\bpartner\b[^.!?\n]{0,140}Kora\s+Vega",
    re.IGNORECASE,
)

UNIVERSE_SPOILER_RULES: list[tuple[str, re.Pattern[str], str]] = [
    ("spoiler-reconfigured-renaissance", re.compile(r"Reconfigured\s+Renaissance\s+Protocol", re.IGNORECASE), "Book 1 ending spoiler leak"),
    ("spoiler-architect-ally", re.compile(r"Architect[^.]{0,80}(?:converted\s+ally|parasite\s+to\s+facilitator)", re.IGNORECASE), "Book 1 ending spoiler leak"),
    ("spoiler-first-invitation", re.compile(r"\bFirst\s+Invitation\b", re.IGNORECASE), "Book 1 epilogue spoiler leak"),
]


@dataclasses.dataclass
class Finding:
    severity: str  # "error" | "warning"
    category: str  # "seo" | "a11y" | "canon" | "funnel" | "links" | "assets" | "io"
    code: str
    target: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {
            "severity": self.severity,
            "category": self.category,
            "code": self.code,
            "target": self.target,
            "message": self.message,
        }


class PageAuditParser(HTMLParser):
    """Extracts SEO, accessibility, form, link, anchor, preload, JSON-LD, and visible text signals."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lang: str | None = None
        self.title_chunks: list[str] = []
        self._in_title = False
        self._in_head = False
        self._svg_stack: list[str] = []  # role of each open <svg>
        self.svg_interactive_in_img = False

        self.meta_by_name: dict[str, str] = {}
        self.meta_by_prop: dict[str, str] = {}
        self.canonical: str | None = None
        self.preloads: list[dict[str, str]] = []
        self.jsonld_blocks: list[str] = []
        self._in_jsonld = False
        self._cur_jsonld: list[str] = []

        self.h1_texts: list[str] = []
        self._in_h1 = False
        self._cur_h1: list[str] = []

        self.has_main = False
        self.has_skip_link = False
        self.ids: list[str] = []
        self.id_set: set[str] = set()
        self.images: list[dict[str, Any]] = []
        self.unlabeled_controls: list[dict[str, str]] = []
        self._ctrl_stack: list[dict[str, Any]] = []
        self._aria_hidden_depth = 0
        self._aria_hidden_stack: list[tuple[str, bool]] = []

        self._label_depth = 0
        self._labels_for: set[str] = set()
        self._inputs_seen: list[dict[str, Any]] = []

        self.forms: list[dict[str, Any]] = []
        self._current_form: dict[str, Any] | None = None
        self.links: list[str] = []
        self.refs: list[tuple[str, str]] = []  # (kind, url_ref)

        self._skip_text_depth = 0
        self._visible_parts: list[str] = []

    def _add_srcset_refs(self, kind: str, srcset: str) -> None:
        for part in srcset.split(","):
            part = part.strip()
            if part:
                url_ref = part.split()[0]
                if url_ref:
                    self.refs.append((kind, url_ref))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k.lower(): (v if v is not None else "") for k, v in attrs}

        is_aria_hidden = a.get("aria-hidden", "").lower() == "true"
        if tag not in VOID_TAGS:
            self._aria_hidden_stack.append((tag, is_aria_hidden))
            if is_aria_hidden:
                self._aria_hidden_depth += 1

        if tag in SKIP_TEXT_TAGS:
            self._skip_text_depth += 1

        if "id" in a and a["id"].strip():
            elem_id = a["id"].strip()
            self.ids.append(elem_id)
            self.id_set.add(elem_id)

        if self._svg_stack and self._svg_stack[-1] == "img":
            role = a.get("role", "").lower()
            if role in ("button", "link", "checkbox", "radio", "menuitem", "tab") or a.get("tabindex") == "0":
                self.svg_interactive_in_img = True

        if tag == "html":
            self.lang = a.get("lang", "").strip() or None
        elif tag == "head":
            self._in_head = True
        elif tag == "title" and self._in_head and not self._svg_stack:
            self._in_title = True
        elif tag == "main":
            self.has_main = True
        elif tag == "meta":
            name = a.get("name", "").lower()
            prop = a.get("property", "").lower()
            content = a.get("content", "").strip()
            if name:
                self.meta_by_name[name] = content
            if prop:
                self.meta_by_prop[prop] = content
            if name in ("description", "twitter:description") or prop in ("og:description", "og:title"):
                if content:
                    self._visible_parts.append(content)
        elif tag == "link":
            rels = set(a.get("rel", "").lower().split())
            href = a.get("href", "").strip()
            if "canonical" in rels and href:
                self.canonical = href
            if "preload" in rels:
                self.preloads.append({
                    "href": href,
                    "as": a.get("as", "").strip(),
                    "imagesrcset": a.get("imagesrcset", "").strip(),
                })
            if rels & LOCAL_LINK_RELS and href:
                self.refs.append(("link", href))
        elif tag == "script":
            src = a.get("src", "").strip()
            if src:
                self.refs.append(("script", src))
            if a.get("type", "").lower() == "application/ld+json":
                self._in_jsonld = True
                self._cur_jsonld = []
        elif tag == "h1":
            self._in_h1 = True
            self._cur_h1 = []
        elif tag == "img":
            src = a.get("src", "").strip()
            if src:
                self.refs.append(("img", src))
            if a.get("srcset", "").strip():
                self._add_srcset_refs("img", a["srcset"].strip())
            role = a.get("role", "").lower()
            decorative = is_aria_hidden or self._aria_hidden_depth > 0 or role in ("presentation", "none")
            has_alt_attr = "alt" in a
            alt_val = a.get("alt", "").strip()
            self.images.append({
                "src": src,
                "has_alt": has_alt_attr,
                "alt": alt_val,
                "decorative": decorative,
            })
            if alt_val and self._ctrl_stack:
                self._ctrl_stack[-1]["has_label"] = True
        elif tag == "source":
            src = a.get("src", "").strip()
            if src:
                self.refs.append(("source", src))
            if a.get("srcset", "").strip():
                self._add_srcset_refs("source", a["srcset"].strip())
        elif tag == "video":
            src = a.get("src", "").strip()
            if src:
                self.refs.append(("video", src))
            poster = a.get("poster", "").strip()
            if poster:
                self.refs.append(("poster", poster))
        elif tag == "svg":
            self._svg_stack.append(a.get("role", "").lower())
            if (a.get("aria-label") or a.get("aria-labelledby") or "").strip() and self._ctrl_stack:
                self._ctrl_stack[-1]["has_label"] = True
        elif tag == "a":
            href = a.get("href", "").strip()
            if href:
                self.links.append(href)
                self.refs.append(("a", href))
                if href == "#main" or "skip-link" in a.get("class", "").split():
                    self.has_skip_link = True
                has_lbl = bool((a.get("aria-label") or a.get("aria-labelledby") or a.get("title") or "").strip())
                self._ctrl_stack.append({
                    "tag": "a",
                    "href": href,
                    "has_label": has_lbl,
                    "text": [],
                    "base_aria_depth": self._aria_hidden_depth,
                })
        elif tag == "button":
            has_lbl = bool((a.get("aria-label") or a.get("aria-labelledby") or a.get("title") or "").strip())
            self._ctrl_stack.append({
                "tag": "button",
                "href": "",
                "has_label": has_lbl,
                "text": [],
                "base_aria_depth": self._aria_hidden_depth,
            })
            btn_type = (a.get("type") or "submit").strip().lower() or "submit"
            if self._current_form is not None and btn_type == "submit":
                self._current_form["has_submit"] = True
        elif tag == "label":
            self._label_depth += 1
            if a.get("for", "").strip():
                self._labels_for.add(a["for"].strip())
        elif tag == "form":
            form_info = {
                "id": a.get("id", ""),
                "action": a.get("action", "").strip(),
                "method": a.get("method", "").strip().lower(),
                "data-kit-endpoint": a.get("data-kit-endpoint", "").strip(),
                "data-sv-form": a.get("data-sv-form", "").strip(),
                "inputs": [],
                "has_submit": False,
            }
            self.forms.append(form_info)
            self._current_form = form_info
        elif tag == "input":
            inp_type = (a.get("type") or "text").strip().lower() or "text"
            inp_info = {
                "type": inp_type,
                "name": a.get("name", ""),
                "id": a.get("id", "").strip(),
                "in_label": self._label_depth > 0,
                "has_aria": bool((a.get("aria-label") or a.get("aria-labelledby") or a.get("title") or "").strip()),
                "decorative": is_aria_hidden or self._aria_hidden_depth > 0,
            }
            self._inputs_seen.append(inp_info)
            if self._current_form is not None:
                self._current_form["inputs"].append({
                    "type": inp_type,
                    "name": a.get("name", ""),
                    "id": a.get("id", ""),
                })
                if inp_type == "submit":
                    self._current_form["has_submit"] = True

        # Visible accessible attribute text (matches check_banned_strings.py)
        for k in ("alt", "title", "aria-label"):
            if a.get(k):
                self._visible_parts.append(a[k])

    def handle_endtag(self, tag: str) -> None:
        if tag not in VOID_TAGS and self._aria_hidden_stack:
            # Unwind stack cleanly if end tag matches an ancestor (handles unclosed optional tags like <p>/<li>)
            for idx in range(len(self._aria_hidden_stack) - 1, -1, -1):
                if self._aria_hidden_stack[idx][0] == tag:
                    for _, was_hidden in self._aria_hidden_stack[idx:]:
                        if was_hidden and self._aria_hidden_depth > 0:
                            self._aria_hidden_depth -= 1
                    del self._aria_hidden_stack[idx:]
                    break

        if tag in SKIP_TEXT_TAGS and self._skip_text_depth > 0:
            self._skip_text_depth -= 1

        if tag == "head":
            self._in_head = False
        elif tag == "svg" and self._svg_stack:
            self._svg_stack.pop()
        elif tag == "title" and self._in_title:
            self._in_title = False
        elif tag == "script" and self._in_jsonld:
            self._in_jsonld = False
            self.jsonld_blocks.append("".join(self._cur_jsonld).strip())
            self._cur_jsonld = []
        elif tag == "h1" and self._in_h1:
            self._in_h1 = False
            self.h1_texts.append(re.sub(r"\s+", " ", "".join(self._cur_h1)).strip())
        elif tag == "label" and self._label_depth > 0:
            self._label_depth -= 1
        elif tag == "form":
            self._current_form = None
        elif self._ctrl_stack and self._ctrl_stack[-1]["tag"] == tag:
            ctrl = self._ctrl_stack.pop()
            txt = re.sub(r"\s+", " ", "".join(ctrl["text"])).strip()
            if not ctrl["has_label"] and not txt:
                self.unlabeled_controls.append({"tag": ctrl["tag"], "href": ctrl["href"]})

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_chunks.append(data)
        if self._in_jsonld:
            self._cur_jsonld.append(data)
        if self._in_h1:
            self._cur_h1.append(data)
        if self._ctrl_stack and self._aria_hidden_depth == self._ctrl_stack[-1]["base_aria_depth"]:
            self._ctrl_stack[-1]["text"].append(data)
        if not self._skip_text_depth:
            self._visible_parts.append(data)

    def close(self) -> None:
        super().close()
        while self._ctrl_stack:
            ctrl = self._ctrl_stack.pop()
            txt = re.sub(r"\s+", " ", "".join(ctrl["text"])).strip()
            if not ctrl["has_label"] and not txt:
                self.unlabeled_controls.append({"tag": ctrl["tag"], "href": ctrl["href"]})

    @property
    def title(self) -> str:
        return re.sub(r"\s+", " ", "".join(self.title_chunks)).strip()

    @property
    def visible_text(self) -> str:
        return re.sub(r"\s+", " ", html.unescape(" ".join(self._visible_parts))).strip()

    @property
    def duplicate_ids(self) -> list[str]:
        seen: set[str] = set()
        dups: list[str] = []
        for elem_id in self.ids:
            if elem_id in seen and elem_id not in dups:
                dups.append(elem_id)
            seen.add(elem_id)
        return dups

    @property
    def unlabeled_inputs(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for inp in self._inputs_seen:
            if inp["decorative"] or inp["type"] in ("hidden", "submit", "button", "reset", "image"):
                continue
            has_label = inp["in_label"] or inp["has_aria"] or (bool(inp["id"]) and inp["id"] in self._labels_for)
            if not has_label:
                out.append(inp)
        return out


def _parse_html_page(raw_html: str) -> PageAuditParser:
    parser = PageAuditParser()
    parser.feed(raw_html)
    parser.close()
    return parser


def _load_allowlist() -> set[str]:
    allow: set[str] = set()
    allow_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "linkcheck_allow.paths")
    if os.path.isfile(allow_file):
        try:
            with open(allow_file, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        allow.add(line.rstrip("/"))
        except OSError:
            pass
    return allow


def _is_external_or_special_url(url_ref: str) -> bool:
    low = url_ref.strip().lower()
    if not low:
        return True
    if low.startswith(("//", "http://", "https://", "mailto:", "tel:", "data:", "javascript:", "blob:")):
        return True
    return False


def _resolve_dist_path(dist_dir: str, rel_page: str, url_ref: str) -> tuple[str | None, str | None]:
    """Resolve an internal/relative URL reference safely inside dist_dir.

    Returns (resolved_path, error_code). error_code is "link-path-traversal" if
    the URL attempts to escape dist_dir.
    """
    if _is_external_or_special_url(url_ref):
        return None, None
    clean = url_ref.split("#", 1)[0].split("?", 1)[0]
    clean = urllib.parse.unquote(clean)
    if not clean:
        return None, None

    dist_abs = os.path.abspath(dist_dir)
    if clean.startswith("/"):
        candidate = os.path.normpath(os.path.join(dist_abs, clean.lstrip("/")))
    else:
        page_dir = os.path.dirname(rel_page)
        candidate = os.path.normpath(os.path.join(dist_abs, page_dir, clean))

    try:
        if os.path.commonpath([dist_abs, candidate]) != dist_abs:
            return None, "link-path-traversal"
    except ValueError:
        return None, "link-path-traversal"

    return candidate, None


def _resolve_static_file(dist_dir: str, candidate: str, allow_extensionless: bool) -> str | None:
    dist_abs = os.path.abspath(dist_dir)
    if os.path.isfile(candidate):
        return candidate
    if os.path.isdir(candidate):
        idx = os.path.join(candidate, "index.html")
        if os.path.isfile(idx):
            return idx
    if allow_extensionless and not os.path.splitext(candidate)[1]:
        for alt in (candidate + ".html", os.path.join(candidate, "index.html")):
            if os.path.commonpath([dist_abs, os.path.abspath(alt)]) == dist_abs and os.path.isfile(alt):
                return alt
    return None


def audit_seo(rel_page: str, doc: PageAuditParser) -> list[Finding]:
    findings: list[Finding] = []
    is_404 = rel_page == "404.html"

    # <title>
    if not doc.title:
        findings.append(Finding("error", "seo", "seo-missing-title", rel_page, "Missing or empty <title> tag"))
    elif len(doc.title) < 10:
        findings.append(Finding("warning", "seo", "seo-short-title", rel_page, f"<title> too short ({len(doc.title)} chars)"))
    elif len(doc.title) > 90:
        findings.append(Finding("warning", "seo", "seo-long-title", rel_page, f"<title> exceeds 90 chars ({len(doc.title)} chars)"))

    # meta description
    desc = doc.meta_by_name.get("description", "")
    if not desc:
        findings.append(Finding("error", "seo", "seo-missing-description", rel_page, "Missing or empty <meta name='description'>"))
    elif len(desc) < 40:
        findings.append(Finding("warning", "seo", "seo-short-description", rel_page, f"Meta description too short ({len(desc)} chars)"))

    # canonical
    if not doc.canonical:
        findings.append(Finding("error", "seo", "seo-missing-canonical", rel_page, "Missing <link rel='canonical'>"))
    elif not doc.canonical.startswith("https://"):
        findings.append(Finding("error", "seo", "seo-invalid-canonical", rel_page, f"Canonical URL must be https:// (got {doc.canonical!r})"))

    # Open Graph & Twitter
    for prop in ("og:title", "og:description", "og:image"):
        if not doc.meta_by_prop.get(prop):
            findings.append(Finding("error", "seo", f"seo-missing-{prop.replace(':', '-')}", rel_page, f"Missing or empty <meta property='{prop}'>"))
    if not doc.meta_by_name.get("twitter:card"):
        findings.append(Finding("error", "seo", "seo-missing-twitter-card", rel_page, "Missing or empty <meta name='twitter:card'>"))

    # JSON-LD
    if is_404:
        if doc.jsonld_blocks:
            findings.append(Finding("warning", "seo", "seo-404-jsonld", rel_page, "404.html should not carry JSON-LD structured data"))
    else:
        if not doc.jsonld_blocks:
            findings.append(Finding("error", "seo", "seo-missing-jsonld", rel_page, "Missing <script type='application/ld+json'>"))
        for idx, raw_block in enumerate(doc.jsonld_blocks):
            try:
                parsed = json.loads(raw_block)
            except json.JSONDecodeError as exc:
                findings.append(Finding("error", "seo", "seo-invalid-jsonld", rel_page, f"Malformed JSON-LD block #{idx + 1}: {exc}"))
                continue
            if not isinstance(parsed, dict) or "@context" not in parsed or ("@type" not in parsed and "@graph" not in parsed):
                findings.append(Finding("error", "seo", "seo-incomplete-jsonld", rel_page, f"JSON-LD block #{idx + 1} missing @context or @type/@graph"))

    return findings


def audit_accessibility(rel_page: str, doc: PageAuditParser) -> list[Finding]:
    findings: list[Finding] = []

    if not doc.lang:
        findings.append(Finding("error", "a11y", "a11y-missing-lang", rel_page, "Missing lang attribute on <html>"))

    vp = doc.meta_by_name.get("viewport", "")
    if not vp or "width=device-width" not in vp.replace(" ", "").lower():
        findings.append(Finding("error", "a11y", "a11y-missing-viewport", rel_page, "Missing responsive <meta name='viewport' content='width=device-width, ...'>"))

    non_empty_h1s = [h for h in doc.h1_texts if h]
    if len(doc.h1_texts) == 0 or len(non_empty_h1s) == 0:
        findings.append(Finding("error", "a11y", "a11y-missing-h1", rel_page, "Page must contain exactly one non-empty <h1> (found 0)"))
    elif len(doc.h1_texts) > 1:
        findings.append(Finding("error", "a11y", "a11y-multiple-h1", rel_page, f"Page must contain a single <h1> (found {len(doc.h1_texts)})"))

    if not doc.has_main:
        findings.append(Finding("error", "a11y", "a11y-missing-main", rel_page, "Missing <main> landmark"))

    if not doc.has_skip_link:
        findings.append(Finding("warning", "a11y", "a11y-missing-skip-link", rel_page, "Missing skip-to-content link targeting #main"))

    for img in doc.images:
        if not img["has_alt"]:
            findings.append(Finding("error", "a11y", "a11y-img-missing-alt", rel_page, f"<img> missing alt attribute: {img['src']!r}"))
        elif not img["alt"] and not img["decorative"]:
            findings.append(Finding("error", "a11y", "a11y-img-empty-alt", rel_page, f"Non-decorative <img> has empty alt attribute: {img['src']!r}"))

    for ctrl in doc.unlabeled_controls:
        findings.append(Finding(
            "error",
            "a11y",
            "a11y-unlabeled-control",
            rel_page,
            f"<{ctrl['tag']}> missing accessible text/aria-label" + (f" (href={ctrl['href']!r})" if ctrl["href"] else ""),
        ))

    for inp in doc.unlabeled_inputs:
        findings.append(Finding(
            "error",
            "a11y",
            "a11y-unlabeled-input",
            rel_page,
            f"<input type='{inp['type']}' name='{inp['name']}'> missing associated <label> or aria-label",
        ))

    for dup_id in doc.duplicate_ids:
        findings.append(Finding(
            "error",
            "a11y",
            "a11y-duplicate-id",
            rel_page,
            f"Duplicate DOM id attribute: {dup_id!r}",
        ))

    if doc.svg_interactive_in_img:
        findings.append(Finding(
            "error",
            "a11y",
            "a11y-svg-interactive-in-img",
            rel_page,
            "Interactive descendants inside <svg role='img'> are hidden by ARIA presentational-children semantics; use role='group'",
        ))

    return findings


def audit_brand_and_canon(rel_page: str, raw_html: str, doc: PageAuditParser) -> list[Finding]:
    findings: list[Finding] = []
    vis = doc.visible_text

    # Global canon checks across all HTML pages
    for code, rx, msg in GLOBAL_CANON_RULES:
        m = rx.search(vis)
        if m:
            findings.append(Finding("error", "canon", code, rel_page, f"{msg} (matched {m.group(0)!r})"))

    # Strict brand-separation & Canon v7.1 hygiene on /book and /universe surfaces
    if rel_page in READER_SURFACE_PAGES:
        for code, rx, msg in BRAND_LEAK_RULES:
            m = rx.search(raw_html) or rx.search(vis)
            if m:
                findings.append(Finding("error", "canon", code, rel_page, f"{msg} (matched {m.group(0)!r})"))

        for code, rx, msg in STORE_AND_LAUNCH_RULES:
            m = rx.search(vis)
            if m:
                findings.append(Finding("error", "canon", code, rel_page, f"{msg} (matched {m.group(0)!r})"))

        for code, rx, msg in CANON_V71_DRIFT_RULES:
            m = rx.search(vis)
            if m:
                findings.append(Finding("error", "canon", code, rel_page, f"{msg} (matched {m.group(0)!r})"))

        if "made with ai" not in vis.lower():
            findings.append(Finding("error", "canon", "canon-missing-ai-disclosure", rel_page, "Reader surface missing honest 'Made with AI' disclosure"))

        if not CANON_CHAPTER_COUNT_RE.search(vis):
            findings.append(Finding("error", "canon", "canon-missing-chapter-count", rel_page, "Reader surface missing Canon v7.1 structure ('15 chapters + epilogue')"))

        if "2027" not in vis:
            findings.append(Finding("error", "canon", "canon-missing-launch-year", rel_page, "Reader surface missing '2027' launch window"))

        if not CANON_KORA_PARTNER_RE.search(vis):
            findings.append(Finding("error", "canon", "canon-kora-partner-missing", rel_page, "Reader surface must identify Kora Vega as Mileo's partner"))

    if rel_page in UNIVERSE_PAGES:
        for code, rx, msg in UNIVERSE_SPOILER_RULES:
            m = rx.search(vis)
            if m:
                findings.append(Finding("error", "canon", code, rel_page, f"{msg} (matched {m.group(0)!r})"))
        if "$0.99" not in vis or "$3.99" not in vis:
            findings.append(Finding("error", "canon", "canon-missing-pricing", rel_page, "Universe page missing Canon v7.1 pricing ($0.99 launch week / $3.99 regular)"))

    return findings


def audit_funnel(rel_page: str, doc: PageAuditParser) -> list[Finding]:
    findings: list[Finding] = []

    if rel_page in BOOK_PAGES:
        kit_forms = [
            f for f in doc.forms
            if f.get("data-kit-endpoint") == KIT_ENDPOINT
            and f.get("action") == KIT_ENDPOINT
            and f.get("method") == "post"
            and f.get("data-sv-form") == KIT_FORM_ID
        ]
        if not kit_forms:
            findings.append(Finding(
                "error",
                "funnel",
                "funnel-kit-form-missing",
                rel_page,
                f"Expected Kit Free waitlist form {KIT_FORM_ID} ({KIT_ENDPOINT}) with method='post' and data-sv-form='{KIT_FORM_ID}'",
            ))
        else:
            kf = kit_forms[0]
            has_email = any(i["type"] == "email" and i["name"] == "email_address" for i in kf["inputs"])
            if not has_email:
                findings.append(Finding("error", "funnel", "funnel-kit-email-missing", rel_page, "Kit waitlist form missing <input type='email' name='email_address'>"))
            if not kf["has_submit"]:
                findings.append(Finding("error", "funnel", "funnel-kit-submit-missing", rel_page, "Kit waitlist form missing submit control"))

    if rel_page in UNIVERSE_PAGES:
        has_book_waitlist_link = any(
            href in ("/book.html#waitlist", "/book#waitlist", "https://goalworld.fun/book.html#waitlist")
            for href in doc.links
        )
        has_kit_form = any(f.get("data-kit-endpoint") == KIT_ENDPOINT for f in doc.forms)
        if not (has_book_waitlist_link or has_kit_form):
            findings.append(Finding(
                "error",
                "funnel",
                "funnel-universe-waitlist-missing",
                rel_page,
                f"Universe page must link cleanly to /book.html#waitlist or include Kit form {KIT_FORM_ID}",
            ))

    return findings


def audit_preloads(dist_dir: str, rel_page: str, doc: PageAuditParser) -> list[Finding]:
    findings: list[Finding] = []
    for pl in doc.preloads:
        candidates: list[str] = []
        if pl["href"]:
            candidates.append(pl["href"])
        if pl["imagesrcset"]:
            for part in pl["imagesrcset"].split(","):
                part = part.strip()
                if part:
                    candidates.append(part.split()[0])
        for url_ref in candidates:
            resolved, err = _resolve_dist_path(dist_dir, rel_page, url_ref)
            if err:
                findings.append(Finding("error", "assets", err, rel_page, f"Preload path escapes dist/: {url_ref}"))
            elif resolved and not os.path.isfile(resolved):
                findings.append(Finding(
                    "error",
                    "assets",
                    "asset-missing-preload",
                    rel_page,
                    f"Preload target does not exist in dist/: {url_ref}",
                ))
    return findings


def audit_links(
    dist_dir: str,
    rel_page: str,
    doc: PageAuditParser,
    parsed_pages: dict[str, PageAuditParser],
    allowlist: set[str],
) -> list[Finding]:
    findings: list[Finding] = []
    dist_abs = os.path.abspath(dist_dir)
    seen: set[tuple[str, str]] = set()

    for kind, url_ref in doc.refs:
        if (kind, url_ref) in seen:
            continue
        seen.add((kind, url_ref))

        if _is_external_or_special_url(url_ref):
            continue

        # Same-page fragment check (#anchor)
        if url_ref.startswith("#"):
            frag = urllib.parse.unquote(url_ref[1:])
            if frag and frag not in doc.id_set:
                findings.append(Finding(
                    "error",
                    "links",
                    "link-missing-anchor",
                    rel_page,
                    f"Same-page anchor '#{frag}' does not match any element id",
                ))
            continue

        frag = ""
        path_part = url_ref
        if "#" in path_part:
            path_part, frag = path_part.split("#", 1)
            frag = urllib.parse.unquote(frag)
        clean_path = path_part.split("?", 1)[0]

        # App-container allowlisted routes (e.g. /hermes-demo/)
        if clean_path.startswith("/") and clean_path.rstrip("/") in allowlist:
            continue

        resolved, err = _resolve_dist_path(dist_abs, rel_page, path_part)
        if err:
            findings.append(Finding(
                "error",
                "links",
                err,
                rel_page,
                f"Internal {kind} reference attempts path traversal outside dist/: {url_ref!r}",
            ))
            continue
        if not resolved:
            continue

        target_file = _resolve_static_file(dist_abs, resolved, allow_extensionless=(kind == "a"))
        if not target_file:
            code = "link-broken-target" if kind == "a" else "asset-missing-ref"
            findings.append(Finding(
                "error",
                "links",
                code,
                rel_page,
                f"Broken internal {kind} reference (missing in dist/): {url_ref!r}",
            ))
            continue

        if frag and target_file.endswith(".html"):
            target_rel = os.path.relpath(target_file, dist_abs).replace(os.sep, "/")
            target_doc = parsed_pages.get(target_rel)
            if target_doc is not None and frag not in target_doc.id_set:
                findings.append(Finding(
                    "error",
                    "links",
                    "link-missing-anchor",
                    rel_page,
                    f"Link target {url_ref!r} missing anchor id '#{frag}' in {target_rel}",
                ))

    return findings


def audit_assets(dist_dir: str, max_image_bytes: int) -> tuple[dict[str, Any], list[Finding]]:
    findings: list[Finding] = []
    assets_dir = os.path.join(dist_dir, "assets")
    image_count = 0
    total_bytes = 0
    largest = {"path": "", "bytes": 0}
    oversized: list[dict[str, Any]] = []

    if os.path.isdir(assets_dir):
        for root, _, files in os.walk(assets_dir):
            for fn in sorted(files):
                ext = os.path.splitext(fn)[1].lower()
                if ext not in IMAGE_EXTS:
                    continue
                full = os.path.join(root, fn)
                rel = os.path.relpath(full, dist_dir).replace(os.sep, "/")
                try:
                    size = os.path.getsize(full)
                except OSError as exc:
                    findings.append(Finding(
                        "error",
                        "assets",
                        "asset-unreadable",
                        rel,
                        f"Cannot stat image file (broken symlink or unreadable): {exc}",
                    ))
                    continue
                image_count += 1
                total_bytes += size
                if size > largest["bytes"]:
                    largest = {"path": rel, "bytes": size}
                if size > max_image_bytes:
                    oversized.append({"path": rel, "bytes": size})
                    findings.append(Finding(
                        "error",
                        "assets",
                        "asset-oversized-image",
                        rel,
                        f"Image size {size / (1024 * 1024):.2f} MB exceeds budget {max_image_bytes / (1024 * 1024):.2f} MB",
                    ))

    summary = {
        "image_count": image_count,
        "total_image_bytes": total_bytes,
        "max_image_bytes_budget": max_image_bytes,
        "largest_image": largest,
        "oversized_images": oversized,
    }
    return summary, findings


def _is_finite_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def audit_universe_data_file(dist_dir: str) -> tuple[dict[str, Any] | None, list[Finding]]:
    json_path = os.path.join(dist_dir, "data", "universe-canon.json")
    if not os.path.isfile(json_path):
        return None, []

    rel = "data/universe-canon.json"
    findings: list[Finding] = []
    try:
        with open(json_path, encoding="utf-8") as fh:
            raw = fh.read()
    except OSError as exc:
        findings.append(Finding("error", "io", "io-unreadable-json", rel, f"Cannot read {rel}: {exc}"))
        return {"path": rel, "valid": False}, findings

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        findings.append(Finding("error", "canon", "canon-invalid-json", rel, f"Invalid JSON: {exc}"))
        return {"path": rel, "valid": False}, findings

    if not isinstance(data, dict):
        findings.append(Finding("error", "canon", "canon-invalid-json", rel, f"Expected JSON object root, got {type(data).__name__}"))
        return {"path": rel, "valid": False}, findings

    for code, rx, msg in BRAND_LEAK_RULES:
        m = rx.search(raw)
        if m:
            findings.append(Finding("error", "canon", code, rel, f"{msg} (matched {m.group(0)!r})"))
    for code, rx, msg in STORE_AND_LAUNCH_RULES:
        m = rx.search(raw)
        if m:
            findings.append(Finding("error", "canon", code, rel, f"{msg} (matched {m.group(0)!r})"))
    for code, rx, msg in GLOBAL_CANON_RULES:
        m = rx.search(raw)
        if m:
            findings.append(Finding("error", "canon", code, rel, f"{msg} (matched {m.group(0)!r})"))
    for code, rx, msg in CANON_V71_DRIFT_RULES:
        m = rx.search(raw)
        if m:
            findings.append(Finding("error", "canon", code, rel, f"{msg} (matched {m.group(0)!r})"))
    for code, rx, msg in UNIVERSE_SPOILER_RULES:
        m = rx.search(raw)
        if m:
            findings.append(Finding("error", "canon", code, rel, f"{msg} (matched {m.group(0)!r})"))

    # Canon v7.1 metadata contract
    if str(data.get("version", "")) != "7.1":
        findings.append(Finding("error", "canon", "canon-version-mismatch", rel, f"Expected canon version '7.1', got {data.get('version')!r}"))

    edition = data.get("edition")
    if isinstance(edition, dict):
        if str(edition.get("releaseWindow", "")) != "2027":
            findings.append(Finding("error", "canon", "canon-stale-launch-year", rel, f"edition.releaseWindow must be '2027' (got {edition.get('releaseWindow')!r})"))
        if not CANON_CHAPTER_COUNT_RE.search(str(edition.get("structure", ""))):
            findings.append(Finding("error", "canon", "canon-missing-chapter-count", rel, "edition.structure must specify '15 chapters + epilogue'"))
        if "$0.99" not in str(edition.get("launchPrice", "")) or "$3.99" not in str(edition.get("regularPrice", "")):
            findings.append(Finding("error", "canon", "canon-missing-pricing", rel, "edition launchPrice/regularPrice must specify $0.99 and $3.99"))
    else:
        findings.append(Finding("error", "canon", "canon-invalid-schema", rel, "Missing or non-object 'edition' metadata"))

    eras_raw = data.get("eras")
    entries_raw = data.get("entries")
    map_raw = data.get("map")
    eras = eras_raw if isinstance(eras_raw, list) else []
    entries = entries_raw if isinstance(entries_raw, list) else []
    map_obj = map_raw if isinstance(map_raw, dict) else {}
    nodes = map_obj.get("nodes") if isinstance(map_obj.get("nodes"), list) else []
    edges = map_obj.get("edges") if isinstance(map_obj.get("edges"), list) else []

    if not isinstance(eras_raw, list) or not isinstance(entries_raw, list) or not isinstance(map_raw, dict):
        findings.append(Finding("error", "canon", "canon-invalid-schema", rel, "'eras', 'entries', and 'map' must be valid collections"))

    era_ids = {e.get("id") for e in eras if isinstance(e, dict) and e.get("id")}
    entry_ids = {e.get("id") for e in entries if isinstance(e, dict) and e.get("id")}
    node_ids = {n.get("id") for n in nodes if isinstance(n, dict) and n.get("id")}
    dist_abs = os.path.abspath(dist_dir)

    # Validate eras colors
    for era in eras:
        if not isinstance(era, dict):
            continue
        acc = era.get("accent", "")
        if acc and not HEX_COLOR_RE.match(str(acc)):
            findings.append(Finding("error", "canon", "canon-unsafe-color", rel, f"Era {era.get('id')!r} has non-hex accent color {acc!r}"))

    # Validate entries: referential integrity, image existence, safe paths & hex palettes
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        eid = entry.get("id", "<unknown>")
        if entry.get("era") not in era_ids:
            findings.append(Finding("error", "canon", "canon-broken-ref", rel, f"Entry {eid!r} references unknown era {entry.get('era')!r}"))
        if entry.get("mapNodeId") and entry.get("mapNodeId") not in node_ids:
            findings.append(Finding("error", "canon", "canon-broken-ref", rel, f"Entry {eid!r} references unknown mapNodeId {entry.get('mapNodeId')!r}"))
        related = entry.get("related")
        if related is not None and not isinstance(related, list):
            findings.append(Finding("error", "canon", "canon-invalid-schema", rel, f"Entry {eid!r} 'related' must be a list"))
        else:
            for rel_id in (related or []):
                if rel_id not in entry_ids:
                    findings.append(Finding("error", "canon", "canon-broken-ref", rel, f"Entry {eid!r} references unknown related entry {rel_id!r}"))

        palette = entry.get("palette")
        if palette is not None and not isinstance(palette, list):
            findings.append(Finding("error", "canon", "canon-invalid-schema", rel, f"Entry {eid!r} 'palette' must be a list"))
        else:
            for hex_val in (palette or []):
                if not HEX_COLOR_RE.match(str(hex_val)):
                    findings.append(Finding("error", "canon", "canon-unsafe-color", rel, f"Entry {eid!r} has non-hex palette color {hex_val!r}"))

        img = entry.get("image", "")
        if img:
            if not isinstance(img, str) or not SAFE_ASSET_PATH_RE.match(img) or ".." in img or "//" in img:
                findings.append(Finding("error", "assets", "asset-unsafe-canon-img", rel, f"Entry {eid!r} has unsafe image URL {img!r}"))
            else:
                target = os.path.normpath(os.path.join(dist_abs, img.lstrip("/")))
                if os.path.commonpath([dist_abs, target]) != dist_abs or not os.path.isfile(target):
                    findings.append(Finding("error", "assets", "asset-missing-canon-img", rel, f"Entry {eid!r} references missing image {img}"))

    # Validate SVG map nodes & edges (coordinates, colors, referential integrity)
    for node in nodes:
        if not isinstance(node, dict):
            continue
        nid = node.get("id", "<unknown>")
        if node.get("entryId") not in entry_ids:
            findings.append(Finding("error", "canon", "canon-broken-ref", rel, f"Map node {nid!r} references unknown entryId {node.get('entryId')!r}"))
        if not (_is_finite_number(node.get("x")) and _is_finite_number(node.get("y"))):
            findings.append(Finding("error", "canon", "canon-invalid-coord", rel, f"Map node {nid!r} has non-numeric coordinates ({node.get('x')!r}, {node.get('y')!r})"))
        acc = node.get("accent", "")
        if acc and not HEX_COLOR_RE.match(str(acc)):
            findings.append(Finding("error", "canon", "canon-unsafe-color", rel, f"Map node {nid!r} has non-hex accent color {acc!r}"))

    for edge in edges:
        if not isinstance(edge, dict):
            continue
        if edge.get("from") not in node_ids or edge.get("to") not in node_ids:
            findings.append(Finding("error", "canon", "canon-broken-ref", rel, f"Map edge ({edge.get('from')!r} -> {edge.get('to')!r}) references missing node"))

    meta = {
        "path": rel,
        "valid": True,
        "eras": len(eras),
        "entries": len(entries),
        "map_nodes": len(nodes),
        "map_edges": len(edges),
    }
    return meta, findings


def audit_dist(dist_dir: str, max_image_bytes: int = DEFAULT_MAX_IMAGE_BYTES, strict: bool = False) -> dict[str, Any]:
    dist_abs = os.path.abspath(dist_dir)
    if not os.path.exists(dist_abs):
        raise FileNotFoundError(f"dist directory not found: {dist_abs}")
    if not os.path.isdir(dist_abs):
        raise NotADirectoryError(f"target path is not a directory: {dist_abs}")

    html_files: list[str] = []
    for root, _, files in os.walk(dist_abs):
        for fn in sorted(files):
            if fn.endswith(".html"):
                rel = os.path.relpath(os.path.join(root, fn), dist_abs).replace(os.sep, "/")
                html_files.append(rel)
    html_files.sort()
    if not html_files:
        raise ValueError(f"no HTML files found in {dist_abs}")

    allowlist = _load_allowlist()

    # Pass 1: Read & parse all HTML pages so cross-page #anchor links can be verified accurately
    raw_by_page: dict[str, str] = {}
    parsed_by_page: dict[str, PageAuditParser] = {}
    read_errors_by_page: dict[str, list[Finding]] = {}

    for rel_page in html_files:
        full_path = os.path.join(dist_abs, rel_page)
        try:
            with open(full_path, encoding="utf-8", errors="replace") as fh:
                raw_html = fh.read()
        except OSError as exc:
            read_errors_by_page[rel_page] = [
                Finding("error", "io", "io-unreadable-html", rel_page, f"Cannot read HTML file: {exc}")
            ]
            continue
        raw_by_page[rel_page] = raw_html
        parsed_by_page[rel_page] = _parse_html_page(raw_html)

    # Pass 2: Audit every parsed page
    all_findings: list[Finding] = []
    page_reports: list[dict[str, Any]] = []

    for rel_page in html_files:
        if rel_page in read_errors_by_page:
            pf = read_errors_by_page[rel_page]
            all_findings.extend(pf)
            page_reports.append({
                "page": rel_page,
                "is_mirror": "/" in rel_page and rel_page.endswith("/index.html"),
                "title_len": 0,
                "h1_count": 0,
                "jsonld_count": 0,
                "images_count": 0,
                "preloads_count": 0,
                "errors": len(pf),
                "warnings": 0,
                "checks": {
                    "seo": "FAIL",
                    "a11y": "FAIL",
                    "canon": "FAIL",
                    "funnel": "FAIL",
                    "links": "FAIL",
                    "preload": "FAIL",
                },
                "status": "FAIL",
            })
            continue

        raw_html = raw_by_page[rel_page]
        doc = parsed_by_page[rel_page]

        seo_f = audit_seo(rel_page, doc)
        a11y_f = audit_accessibility(rel_page, doc)
        canon_f = audit_brand_and_canon(rel_page, raw_html, doc)
        funnel_f = audit_funnel(rel_page, doc)
        links_f = audit_links(dist_abs, rel_page, doc, parsed_by_page, allowlist)
        preload_f = audit_preloads(dist_abs, rel_page, doc)

        pf = seo_f + a11y_f + canon_f + funnel_f + links_f + preload_f
        all_findings.extend(pf)

        err_cnt = sum(1 for x in pf if x.severity == "error")
        warn_cnt = sum(1 for x in pf if x.severity == "warning")
        page_reports.append({
            "page": rel_page,
            "is_mirror": "/" in rel_page and rel_page.endswith("/index.html"),
            "title_len": len(doc.title),
            "h1_count": len(doc.h1_texts),
            "jsonld_count": len(doc.jsonld_blocks),
            "images_count": len(doc.images),
            "preloads_count": len(doc.preloads),
            "errors": err_cnt,
            "warnings": warn_cnt,
            "checks": {
                "seo": "PASS" if not any(x.severity == "error" for x in seo_f) else "FAIL",
                "a11y": "PASS" if not any(x.severity == "error" for x in a11y_f) else "FAIL",
                "canon": "PASS" if not any(x.severity == "error" for x in canon_f) else "FAIL",
                "funnel": "PASS" if not any(x.severity == "error" for x in funnel_f) else "FAIL",
                "links": "PASS" if not any(x.severity == "error" for x in links_f) else "FAIL",
                "preload": "PASS" if not any(x.severity == "error" for x in preload_f) else "FAIL",
            },
            "status": "FAIL" if (err_cnt > 0 or (strict and warn_cnt > 0)) else ("WARN" if warn_cnt > 0 else "PASS"),
        })

    asset_summary, asset_findings = audit_assets(dist_abs, max_image_bytes)
    all_findings.extend(asset_findings)

    data_meta, data_findings = audit_universe_data_file(dist_abs)
    all_findings.extend(data_findings)

    total_errors = sum(1 for f in all_findings if f.severity == "error")
    total_warnings = sum(1 for f in all_findings if f.severity == "warning")
    passed = (total_errors == 0) and (not strict or total_warnings == 0)

    return {
        "version": "1.1",
        "dist_dir": dist_abs,
        "strict": strict,
        "passed": passed,
        "summary": {
            "pages_audited": len(page_reports),
            "canonical_pages": sum(1 for p in page_reports if not p["is_mirror"]),
            "mirror_pages": sum(1 for p in page_reports if p["is_mirror"]),
            "errors": total_errors,
            "warnings": total_warnings,
        },
        "pages": page_reports,
        "assets": asset_summary,
        "universe_data": data_meta,
        "findings": [f.to_dict() for f in all_findings],
    }


def format_table(report: dict[str, Any]) -> str:
    lines: list[str] = []
    s = report["summary"]
    a = report["assets"]

    lines.append("GoalWorld Site Health Audit")
    lines.append("=" * 92)
    lines.append(
        f"Target : {report['dist_dir']}\n"
        f"Mode   : {'strict' if report['strict'] else 'standard'}  |  "
        f"Pages: {s['pages_audited']} ({s['canonical_pages']} canonical, {s['mirror_pages']} mirrors)  |  "
        f"Errors: {s['errors']}  |  Warnings: {s['warnings']}"
    )
    lines.append("-" * 92)
    header = f"{'PAGE':<24} {'SEO':<6} {'A11Y':<6} {'CANON':<6} {'FUNNEL':<7} {'LINKS':<6} {'PRELOAD':<8} {'ERR':>3} {'WRN':>3}  STATUS"
    lines.append(header)
    lines.append("-" * 92)

    for p in report["pages"]:
        if p["is_mirror"] and p["errors"] == 0 and p["warnings"] == 0:
            continue
        c = p["checks"]
        lines.append(
            f"{p['page']:<24} {c['seo']:<6} {c['a11y']:<6} {c['canon']:<6} {c['funnel']:<7} "
            f"{c['links']:<6} {c['preload']:<8} {p['errors']:>3} {p['warnings']:>3}  {p['status']}"
        )

    lines.append("-" * 92)
    largest = a["largest_image"]
    largest_kb = largest["bytes"] / 1024 if largest["bytes"] else 0.0
    total_mb = a["total_image_bytes"] / (1024 * 1024)
    budget_mb = a["max_image_bytes_budget"] / (1024 * 1024)
    lines.append(
        f"Assets : {a['image_count']} images ({total_mb:.2f} MB total)  |  "
        f"Largest: {largest['path'] or 'none'} ({largest_kb:.1f} KB)  |  "
        f"Budget: {budget_mb:.2f} MB  |  Oversized: {len(a['oversized_images'])}"
    )
    if report.get("universe_data"):
        ud = report["universe_data"]
        if ud.get("valid"):
            lines.append(
                f"Canon  : {ud['path']}  |  {ud['eras']} eras, {ud['entries']} entries, "
                f"{ud['map_nodes']} map nodes, {ud['map_edges']} edges"
            )

    if report["findings"]:
        lines.append("-" * 92)
        lines.append("FINDINGS:")
        for f in report["findings"]:
            lines.append(f"  [{f['severity'].upper():<7}] [{f['category']}:{f['code']}] {f['target']} — {f['message']}")

    lines.append("=" * 92)
    verdict = "PASS" if report["passed"] else "FAIL"
    lines.append(f"VERDICT: {verdict} ({s['errors']} errors, {s['warnings']} warnings)")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    default_dist = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dist")
    ap = argparse.ArgumentParser(description="Audit built GoalWorld dist/ for SEO, a11y, canon, funnel, links, and asset weight.")
    ap.add_argument("dist_dir", nargs="?", default=default_dist, help="Path to built dist/ directory")
    ap.add_argument("--strict", action="store_true", help="Fail on warnings as well as errors")
    ap.add_argument("--format", choices=("table", "json"), default="table", help="Output format (default: table)")
    ap.add_argument(
        "--max-image-bytes",
        type=int,
        default=DEFAULT_MAX_IMAGE_BYTES,
        help=f"Maximum allowed image file size in bytes (default: {DEFAULT_MAX_IMAGE_BYTES} = 1.5 MB)",
    )
    args = ap.parse_args(argv)

    if args.max_image_bytes <= 0:
        print("error: --max-image-bytes must be positive", file=sys.stderr)
        return 2

    try:
        report = audit_dist(args.dist_dir, max_image_bytes=args.max_image_bytes, strict=args.strict)
    except (FileNotFoundError, NotADirectoryError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.format == "json":
        print(json.dumps(report, indent=2, sort_keys=False))
    else:
        print(format_table(report))

    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
