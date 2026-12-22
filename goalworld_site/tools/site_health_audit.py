#!/usr/bin/env python3
"""Automated Site, Funnel, SEO, Accessibility, Canon & Asset Health Audit Suite.

Zero external dependencies (Python 3 stdlib only). Audits a built goalworld_site
dist/ directory across five dimensions:
  1. SEO & social metadata (title, description, canonical, OG, Twitter, JSON-LD)
  2. Accessibility basics (lang, viewport, single h1, img alt, control labels, landmarks)
  3. Brand-separation & Canon v7.1 hygiene (zero crypto/GoalChain/Solana leaks on
     book/universe surfaces, zero store names, zero Kora-sister / Neo-Veridia errors,
     honest "Made with AI" disclosure, zero Book 1 ending spoilers on /universe)
  4. Kit Free waitlist funnel integrity (form 10366763 on /book; CTA on /universe)
  5. Asset weight budget (flags images > 1.5 MB) and preload target verification

Usage:
  python3 tools/site_health_audit.py [dist_dir] [--strict] [--format table|json]
                                     [--max-image-bytes 1572864]

Exit codes:
  0 = pass (0 errors; and 0 warnings when --strict is set)
  1 = audit failure (errors found, or warnings found under --strict)
  2 = invalid CLI arguments or missing target directory / HTML files
"""

from __future__ import annotations

import argparse
import dataclasses
import html
import json
import os
import re
import sys
from html.parser import HTMLParser
from typing import Any

KIT_FORM_ID = "10366763"
KIT_ENDPOINT = f"https://app.kit.com/forms/{KIT_FORM_ID}/subscriptions"
DEFAULT_MAX_IMAGE_BYTES = int(1.5 * 1024 * 1024)  # 1.5 MB = 1,572,864 bytes

IMAGE_EXTS = {".webp", ".png", ".jpg", ".jpeg", ".gif", ".avif", ".svg"}
SKIP_TEXT_TAGS = {"script", "style", "noscript", "template"}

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
        re.compile(r"Kora[^.]{0,80}\bsister\b|\bsister\b[^.]{0,80}Kora|\bKora\s+Chen\b", re.IGNORECASE),
        "Canon v7.1 error: Kora Vega is Mileo Chen's partner, never sister",
    ),
    ("canon-void-voice", re.compile(r"Voice\s+of\s+the\s+Void", re.IGNORECASE), "Non-canon phrase 'Voice of the Void'"),
    ("policy-ai-voices", re.compile(r"\bAI\s+voices?\b|\bTTS\b|text[- ]to[- ]speech", re.IGNORECASE), "Policy error: must not advertise AI voices / TTS"),
]

UNIVERSE_SPOILER_RULES: list[tuple[str, re.Pattern[str], str]] = [
    ("spoiler-reconfigured-renaissance", re.compile(r"Reconfigured\s+Renaissance\s+Protocol", re.IGNORECASE), "Book 1 ending spoiler leak"),
    ("spoiler-architect-ally", re.compile(r"Architect[^.]{0,80}(?:converted\s+ally|parasite\s+to\s+facilitator)", re.IGNORECASE), "Book 1 ending spoiler leak"),
    ("spoiler-first-invitation", re.compile(r"\bFirst\s+Invitation\b", re.IGNORECASE), "Book 1 epilogue spoiler leak"),
]


@dataclasses.dataclass
class Finding:
    severity: str  # "error" | "warning"
    category: str  # "seo" | "a11y" | "canon" | "funnel" | "assets"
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
    """Extracts SEO, accessibility, form, link, preload, JSON-LD, and visible text signals."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lang: str | None = None
        self.title_chunks: list[str] = []
        self._in_title = False
        self._in_head = False
        self._svg_depth = 0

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
        self.images: list[dict[str, Any]] = []
        self.unlabeled_controls: list[dict[str, str]] = []
        self._ctrl_stack: list[dict[str, Any]] = []
        self._aria_hidden_depth = 0
        self._aria_hidden_tags: list[bool] = []

        self.forms: list[dict[str, Any]] = []
        self._current_form: dict[str, Any] | None = None
        self.links: list[str] = []

        self._skip_text_depth = 0
        self._visible_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k.lower(): (v if v is not None else "") for k, v in attrs}
        void_tags = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

        is_aria_hidden = a.get("aria-hidden", "").lower() == "true"
        if tag not in void_tags:
            self._aria_hidden_tags.append(is_aria_hidden)
            if is_aria_hidden:
                self._aria_hidden_depth += 1

        if tag in SKIP_TEXT_TAGS:
            self._skip_text_depth += 1

        if tag == "html":
            self.lang = a.get("lang", "").strip() or None
        elif tag == "head":
            self._in_head = True
        elif tag == "title" and self._in_head and self._svg_depth == 0:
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
            if "canonical" in rels and a.get("href"):
                self.canonical = a["href"].strip()
            if "preload" in rels:
                self.preloads.append({
                    "href": a.get("href", "").strip(),
                    "as": a.get("as", "").strip(),
                    "imagesrcset": a.get("imagesrcset", "").strip(),
                })
        elif tag == "script" and a.get("type", "").lower() == "application/ld+json":
            self._in_jsonld = True
            self._cur_jsonld = []
        elif tag == "h1":
            self._in_h1 = True
            self._cur_h1 = []
        elif tag == "img":
            role = a.get("role", "").lower()
            decorative = is_aria_hidden or self._aria_hidden_depth > 0 or role in ("presentation", "none")
            has_alt_attr = "alt" in a
            alt_val = a.get("alt", "").strip()
            self.images.append({
                "src": a.get("src", ""),
                "has_alt": has_alt_attr,
                "alt": alt_val,
                "decorative": decorative,
            })
            if alt_val and self._ctrl_stack:
                self._ctrl_stack[-1]["has_label"] = True
        elif tag == "svg":
            self._svg_depth += 1
            if (a.get("aria-label") or a.get("aria-labelledby") or "").strip() and self._ctrl_stack:
                self._ctrl_stack[-1]["has_label"] = True
        elif tag == "a":
            href = a.get("href", "").strip()
            if href:
                self.links.append(href)
                if href == "#main" or "skip-link" in a.get("class", "").split():
                    self.has_skip_link = True
                has_lbl = bool((a.get("aria-label") or a.get("aria-labelledby") or a.get("title") or "").strip())
                self._ctrl_stack.append({"tag": "a", "href": href, "has_label": has_lbl, "text": []})
        elif tag == "button":
            has_lbl = bool((a.get("aria-label") or a.get("aria-labelledby") or a.get("title") or "").strip())
            self._ctrl_stack.append({"tag": "button", "href": "", "has_label": has_lbl, "text": []})
            if self._current_form is not None and a.get("type", "submit").lower() == "submit":
                self._current_form["has_submit"] = True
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
        elif tag == "input" and self._current_form is not None:
            self._current_form["inputs"].append({
                "type": a.get("type", "").lower(),
                "name": a.get("name", ""),
                "id": a.get("id", ""),
            })
            if a.get("type", "").lower() == "submit":
                self._current_form["has_submit"] = True

        # Visible accessible attribute text (matches check_banned_strings.py)
        for k in ("alt", "title", "aria-label"):
            if a.get(k):
                self._visible_parts.append(a[k])

    def handle_endtag(self, tag: str) -> None:
        if self._aria_hidden_tags:
            was_hidden = self._aria_hidden_tags.pop()
            if was_hidden and self._aria_hidden_depth > 0:
                self._aria_hidden_depth -= 1

        if tag in SKIP_TEXT_TAGS and self._skip_text_depth > 0:
            self._skip_text_depth -= 1

        if tag == "head":
            self._in_head = False
        elif tag == "svg" and self._svg_depth > 0:
            self._svg_depth -= 1
        elif tag == "title" and self._in_title:
            self._in_title = False
        elif tag == "script" and self._in_jsonld:
            self._in_jsonld = False
            self.jsonld_blocks.append("".join(self._cur_jsonld).strip())
            self._cur_jsonld = []
        elif tag == "h1" and self._in_h1:
            self._in_h1 = False
            self.h1_texts.append(re.sub(r"\s+", " ", "".join(self._cur_h1)).strip())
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
        if self._ctrl_stack:
            self._ctrl_stack[-1]["text"].append(data)
        if not self._skip_text_depth:
            self._visible_parts.append(data)

    @property
    def title(self) -> str:
        return re.sub(r"\s+", " ", "".join(self.title_chunks)).strip()

    @property
    def visible_text(self) -> str:
        return re.sub(r"\s+", " ", html.unescape(" ".join(self._visible_parts))).strip()


def _parse_html_page(raw_html: str) -> PageAuditParser:
    parser = PageAuditParser()
    parser.feed(raw_html)
    parser.close()
    return parser


def _resolve_dist_path(dist_dir: str, rel_page: str, url_ref: str) -> str | None:
    if not url_ref or url_ref.startswith(("http://", "https://", "data:", "mailto:", "tel:")):
        return None
    clean = url_ref.split("#", 1)[0].split("?", 1)[0]
    if not clean:
        return None
    if clean.startswith("/"):
        return os.path.join(dist_dir, clean.lstrip("/"))
    return os.path.normpath(os.path.join(dist_dir, os.path.dirname(rel_page), clean))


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

    return findings


def audit_brand_and_canon(rel_page: str, raw_html: str, doc: PageAuditParser) -> list[Finding]:
    findings: list[Finding] = []
    vis = doc.visible_text

    # Global canon checks across all HTML pages
    for code, rx, msg in GLOBAL_CANON_RULES:
        m = rx.search(vis)
        if m:
            findings.append(Finding("error", "canon", code, rel_page, f"{msg} (matched {m.group(0)!r})"))

    # Strict brand-separation & reader hygiene on /book and /universe surfaces
    if rel_page in READER_SURFACE_PAGES:
        for code, rx, msg in BRAND_LEAK_RULES:
            m = rx.search(raw_html) or rx.search(vis)
            if m:
                findings.append(Finding("error", "canon", code, rel_page, f"{msg} (matched {m.group(0)!r})"))

        for code, rx, msg in STORE_AND_LAUNCH_RULES:
            m = rx.search(vis)
            if m:
                findings.append(Finding("error", "canon", code, rel_page, f"{msg} (matched {m.group(0)!r})"))

        if "made with ai" not in vis.lower():
            findings.append(Finding("error", "canon", "canon-missing-ai-disclosure", rel_page, "Reader surface missing honest 'Made with AI' disclosure"))

    if rel_page in UNIVERSE_PAGES:
        for code, rx, msg in UNIVERSE_SPOILER_RULES:
            m = rx.search(vis)
            if m:
                findings.append(Finding("error", "canon", code, rel_page, f"{msg} (matched {m.group(0)!r})"))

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
            resolved = _resolve_dist_path(dist_dir, rel_page, url_ref)
            if resolved and not os.path.isfile(resolved):
                findings.append(Finding(
                    "error",
                    "assets",
                    "asset-missing-preload",
                    rel_page,
                    f"Preload target does not exist in dist/: {url_ref}",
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
                size = os.path.getsize(full)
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


def audit_universe_data_file(dist_dir: str) -> tuple[dict[str, Any] | None, list[Finding]]:
    json_path = os.path.join(dist_dir, "data", "universe-canon.json")
    if not os.path.isfile(json_path):
        return None, []

    rel = "data/universe-canon.json"
    findings: list[Finding] = []
    with open(json_path, encoding="utf-8") as fh:
        raw = fh.read()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        findings.append(Finding("error", "canon", "canon-invalid-json", rel, f"Invalid JSON: {exc}"))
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
    for code, rx, msg in UNIVERSE_SPOILER_RULES:
        m = rx.search(raw)
        if m:
            findings.append(Finding("error", "canon", code, rel, f"{msg} (matched {m.group(0)!r})"))

    # Verify all referenced images in entries exist inside dist/
    for entry in data.get("entries", []):
        img = entry.get("image", "")
        if img and img.startswith("/"):
            target = os.path.join(dist_dir, img.lstrip("/"))
            if not os.path.isfile(target):
                findings.append(Finding("error", "assets", "asset-missing-canon-img", rel, f"Entry {entry.get('id')!r} references missing image {img}"))

    meta = {
        "path": rel,
        "valid": True,
        "eras": len(data.get("eras", [])),
        "entries": len(data.get("entries", [])),
        "map_nodes": len(data.get("map", {}).get("nodes", [])),
        "map_edges": len(data.get("map", {}).get("edges", [])),
    }
    return meta, findings


def audit_dist(dist_dir: str, max_image_bytes: int = DEFAULT_MAX_IMAGE_BYTES, strict: bool = False) -> dict[str, Any]:
    dist_abs = os.path.abspath(dist_dir)
    if not os.path.isdir(dist_abs):
        raise FileNotFoundError(f"dist directory not found: {dist_abs}")

    html_files: list[str] = []
    for root, _, files in os.walk(dist_abs):
        for fn in sorted(files):
            if fn.endswith(".html"):
                rel = os.path.relpath(os.path.join(root, fn), dist_abs).replace(os.sep, "/")
                html_files.append(rel)
    html_files.sort()
    if not html_files:
        raise ValueError(f"no HTML files found in {dist_abs}")

    all_findings: list[Finding] = []
    page_reports: list[dict[str, Any]] = []

    for rel_page in html_files:
        full_path = os.path.join(dist_abs, rel_page)
        with open(full_path, encoding="utf-8", errors="replace") as fh:
            raw_html = fh.read()
        doc = _parse_html_page(raw_html)

        seo_f = audit_seo(rel_page, doc)
        a11y_f = audit_accessibility(rel_page, doc)
        canon_f = audit_brand_and_canon(rel_page, raw_html, doc)
        funnel_f = audit_funnel(rel_page, doc)
        preload_f = audit_preloads(dist_abs, rel_page, doc)

        pf = seo_f + a11y_f + canon_f + funnel_f + preload_f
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
        "version": "1.0",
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
    lines.append("=" * 84)
    lines.append(
        f"Target : {report['dist_dir']}\n"
        f"Mode   : {'strict' if report['strict'] else 'standard'}  |  "
        f"Pages: {s['pages_audited']} ({s['canonical_pages']} canonical, {s['mirror_pages']} mirrors)  |  "
        f"Errors: {s['errors']}  |  Warnings: {s['warnings']}"
    )
    lines.append("-" * 84)
    header = f"{'PAGE':<24} {'SEO':<6} {'A11Y':<6} {'CANON':<6} {'FUNNEL':<7} {'PRELOAD':<8} {'ERR':>3} {'WRN':>3}  STATUS"
    lines.append(header)
    lines.append("-" * 84)

    for p in report["pages"]:
        if p["is_mirror"] and p["errors"] == 0 and p["warnings"] == 0:
            continue
        c = p["checks"]
        lines.append(
            f"{p['page']:<24} {c['seo']:<6} {c['a11y']:<6} {c['canon']:<6} {c['funnel']:<7} {c['preload']:<8} "
            f"{p['errors']:>3} {p['warnings']:>3}  {p['status']}"
        )

    lines.append("-" * 84)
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
        lines.append("-" * 84)
        lines.append("FINDINGS:")
        for f in report["findings"]:
            lines.append(f"  [{f['severity'].upper():<7}] [{f['category']}:{f['code']}] {f['target']} — {f['message']}")

    lines.append("=" * 84)
    verdict = "PASS" if report["passed"] else "FAIL"
    lines.append(f"VERDICT: {verdict} ({s['errors']} errors, {s['warnings']} warnings)")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    default_dist = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dist")
    ap = argparse.ArgumentParser(description="Audit built GoalWorld dist/ for SEO, a11y, canon, funnel, and asset weight.")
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
    except (FileNotFoundError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.format == "json":
        print(json.dumps(report, indent=2, sort_keys=False))
    else:
        print(format_table(report))

    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
