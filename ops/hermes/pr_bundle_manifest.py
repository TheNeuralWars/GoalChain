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
  - Refuses symlinks (including dangling symlinks, direct/ancestor parent-dir
    symlink escapes, and non-regular files) via full ancestor ``os.lstat`` +
    ``dir_fd`` ``O_DIRECTORY | O_NOFOLLOW`` + ``os.fstat`` on both ``--out-md``
    and ``--out-json``.
  - Unicode NFKC/NFD & zero-width/BiDi-hardened forbidden-term & secret
    scanners plus fail-closed validation of PR titles, branch names & SHAs.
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
import datetime
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import unicodedata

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

SCHEMA_VERSION = "1.1.0"
DEFAULT_WAVE_ID = "20261222"
DEFAULT_GENERATED_DATE = "2026-12-22"
DEFAULT_BASE_BRANCH = "main"
STANDALONE_OPS_ID = "peer-qa-relay"
STANDALONE_OPS_BRANCH = "feat/agy-peer-qa-relay-20261222"

PR_BUNDLE_ORDER: Tuple[str, ...] = tuple(CONSOLIDATED_BUNDLE_ORDER) + (STANDALONE_OPS_ID,)

_VALID_BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,254}$")
_VALID_SHA_RE = re.compile(r"^[0-9a-f]{7,40}$")
_MALFORMED_TITLE_PLACEHOLDER_RE = re.compile(r"^(?:tbd|todo|wip|untitled|placeholder|n/a|\.+|\?+)$", re.IGNORECASE)
_INVISIBLE_FILLER_CHARS = frozenset({"\u115f", "\u1160", "\u3164", "\uffa0"})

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
        "head_sha": "3e71bc09",
        "pr_title": "feat(site): consolidate GoalWorld Site, Living Canon v7.1 & EN/ES Reader Wave (2026-12-22)",
        "merge_rationale": (
            "Merge #1 — establishes the locked Canon v7.1 source of truth "
            "(`canon/v7.1/canon_facts.json`), strict Living Canon Compiler, "
            "EN/ES literary surfaces including Bilingual EN/ES Spoiler-Free 15-Chapter + "
            "Epilogue Companion Index (`chapter-guide.json`, `chapter-guide.js` cookie-free "
            "`localStorage` bookmarking with no-JS fallback, semantic HTML/CSS & `@media print` "
            "rules, XSS/prototype-pollution & Canon v7.1 guards) on `/book` and `/es/book`, "
            "cross-account peer-review hardened Bilingual "
            "EN/ES Canon v7.1 Glossary & Universe Timeline (`universe-glossary.json`, "
            "`universe-glossary.js`, semantic `<dl>`/`<ol>`, XSS/HTML/script-closing escaping, "
            "prototype-pollution & URL filter fallback, strict EN/ES key & order parity, "
            "Canon v7.1 drift, ARIA 1.2/no-JS fallback/print CSS) on `/universe` and "
            "`/es/universe`, cross-account peer-review hardened Accessible bilingual EN/ES "
            "Canon-Safe Reader & Press FAQ (`book-faq.json`, native `<details>`/`<summary>`, "
            "print/a11y CSS) + hardened `FAQPage` JSON-LD escaping, EN/ES parity & Canon v7.1 "
            "guards on `/book` and `/es/book` built deterministically via `build.mjs`, "
            "cross-account peer-review hardened Deterministic "
            "bilingual EN/ES Press-Room Machine-Readable JSON Exports (`press-pack-en.json` / "
            "`press-pack-es.json`, full array schema parity & timezone determinism) & print-ready "
            "dossier stylesheet (`print-dossier.css`, `@media print`) linked across `/press`, "
            "`/dossier`, `/book`, and `/es/book`, cross-account peer-review hardened Bilingual "
            "EN/ES Honest '2027' Launch Milestone Roadmap & `book-quotes.js` XSS/prototype-pollution "
            "guarded Shareable Canon Quote Deep-Links (`/book`, `/es/book`), "
            "the cross-account peer-reviewed Bilingual Interactive Canon v7.1 Character & Faction "
            "Explorer + Reading Guide (`/universe`, `/es/universe`), hardened Bilingual "
            "SEO/hreflang/JSON-LD parity, Press-Kit/Intent-Queue EN/ES, Kit 10366763 endpoint "
            "allowlist & XSS-safe deck integrity, and brand-wall CI baseline (4/4 strict CI gates "
            "PASS) relied on by all downstream PRs."
        ),
        "summary": (
            "Consolidates the GoalWorld literary web platform and Living Canon v7.1 toolchain "
            "into a single verified PR (`3e71bc09`) spanning 18 built pages and 12 literary surfaces: "
            "Bilingual EN/ES Spoiler-Free 15-Chapter + Epilogue Companion Index "
            "(`chapter-guide.json`, `chapter-guide.js` cookie-free `localStorage` bookmarking "
            "with no-JS fallback, semantic HTML/CSS & `@media print` rules on `/book` and "
            "`/es/book`, XSS/prototype-pollution & Canon v7.1 guards), "
            "cross-account peer-review hardened Bilingual EN/ES Canon v7.1 Glossary & Universe "
            "Timeline (`universe-glossary.json`, `universe-glossary.js`, `build.mjs`, `site.css`, "
            "`print-dossier.css`: semantic `<dl>`/`<ol>`, XSS/HTML/script-closing escaping, "
            "prototype-pollution & URL filter fallback, strict EN/ES key & order parity, "
            "Canon v7.1 drift, ARIA 1.2/no-JS fallback/print CSS) on `/universe` and `/es/universe`, "
            "cross-account peer-review hardened Accessible bilingual EN/ES Canon-Safe Reader & "
            "Press FAQ (`book-faq.json`, native `<details>`/`<summary>`, print/a11y CSS) + "
            "hardened `FAQPage` JSON-LD escaping, EN/ES parity & Canon v7.1 guards on `/book` and "
            "`/es/book` built deterministically via `build.mjs`, "
            "cross-account peer-review hardened Deterministic bilingual EN/ES Press-Room "
            "Machine-Readable JSON Exports (`press-pack-en.json` / `press-pack-es.json`, full array "
            "schema parity & timezone determinism) & print-ready dossier stylesheet "
            "(`print-dossier.css`, `@media print` preserving inline lore triggers & expanded prose), "
            "linked across `/press`, `/dossier`, `/book`, and `/es/book`, with strict Canon v7.1 guards, "
            "EN/ES book landing pages (`/book`, `/es/book`) with cross-account peer-review hardened "
            "Bilingual EN/ES Honest '2027' Launch Milestone Roadmap and XSS-safe Shareable Canon "
            "Quote Deep-Links (`goalworld_site/src/assets/js/book-quotes.js`, `book.html`, "
            "`es-book.html`, `site.css`, `build.mjs`: zero-dependency XSS/prototype-pollution guards, "
            "hardened hash deep-links/pathname safety, clipboard/ARIA contracts, "
            "and Canon v7.1 Kit 10366763 CTA compliance), interactive spoiler-free Universe Atlas "
            "with cross-account peer-reviewed Bilingual EN/ES Interactive Canon v7.1 Character & "
            "Faction Explorer + Reading Guide (`goalworld_site/src/assets/js/canon-explorer.js`: "
            "zero-dependency XSS & prototype-pollution resistance, NFD diacritic keyword search, "
            "roving keyboard navigation, polite `aria-live` filtering, and NFKC/ZWSP/NFD policy "
            "folding + EN/ES entity parity in `build.mjs` on `/universe` and `/es/universe`), "
            "diegetic 432 Hz -> 528 Hz Reader & EN+ES Quote-Card Studio "
            "with Canvas PNG export and WCAG 3.1.2 keyboard/ARIA hardening (`/reader`), Dossier (`/dossier`), "
            "Press Kit (`/press`), EN+ES 2027 zero-cookie Kit 10366763 Intent-Tap attribution decks "
            "with cross-account peer-review hardening (Bilingual SEO, Canon v7.1 guards, Kit endpoint "
            "allowlist & XSS-safe deck escaping), Studio Pulse gate, strict Bilingual EN/ES "
            "SEO/hreflang/sitemap/JSON-LD parity + Press-Kit/Intent-Queue EN/ES/Kit 10366763 integrity "
            "suites, bilingual editorial parity verification, and unified strict site CI "
            "(272 site unit tests across 4/4 strict CI gates PASS, 0 errors, 0 warnings + 14 editorial parity tests = 286 verified tests)."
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
                "label": "Build GoalWorld static site (18 pages, 12 literary surfaces)",
                "command": "node goalworld_site/build.mjs",
                "scope": "build",
            },
            {
                "label": "Run full GoalWorld Site & Canon unittest suite (272 tests, 4/4 strict CI gates PASS)",
                "command": "python3 -m unittest discover -s goalworld_site/tools/tests -v",
                "scope": "unit_tests",
            },
            {
                "label": "Run Bilingual Editorial Parity unittest suite (14 tests)",
                "command": "python3 -m unittest discover -s scripts/editorial_suite/tests -v",
                "scope": "unit_tests",
            },
        ),
        "test_counts": {
            "total": 286,
            "runner": (
                "python3 -m unittest discover -s goalworld_site/tools/tests -v && "
                "python3 -m unittest discover -s scripts/editorial_suite/tests -v"
            ),
            "suites": (
                {"file": "goalworld_site/tools/tests/test_bilingual_seo_schema.py", "count": 8},
                {"file": "goalworld_site/tools/tests/test_book_chapter_companion.py", "count": 10},
                {"file": "goalworld_site/tools/tests/test_book_faq_and_jsonld.py", "count": 9},
                {"file": "goalworld_site/tools/tests/test_book_funnel.py", "count": 8},
                {"file": "goalworld_site/tools/tests/test_book_roadmap_and_quotes.py", "count": 6},
                {"file": "goalworld_site/tools/tests/test_check_banned_strings.py", "count": 9},
                {"file": "goalworld_site/tools/tests/test_es_book_surface.py", "count": 11},
                {"file": "goalworld_site/tools/tests/test_es_universe_surface.py", "count": 9},
                {"file": "goalworld_site/tools/tests/test_intent_deck.py", "count": 27},
                {"file": "goalworld_site/tools/tests/test_launch_readiness_gate.py", "count": 17},
                {"file": "goalworld_site/tools/tests/test_living_canon_compiler.py", "count": 29},
                {"file": "goalworld_site/tools/tests/test_press_kit_and_canon_parity.py", "count": 9},
                {"file": "goalworld_site/tools/tests/test_press_pack_export_and_print_css.py", "count": 9},
                {"file": "goalworld_site/tools/tests/test_reader_a11y_canon_audit.py", "count": 23},
                {"file": "goalworld_site/tools/tests/test_reader_experience.py", "count": 22},
                {"file": "goalworld_site/tools/tests/test_site_ci_runner.py", "count": 18},
                {"file": "goalworld_site/tools/tests/test_studio_pulse_gate.py", "count": 16},
                {"file": "goalworld_site/tools/tests/test_universe_and_health.py", "count": 13},
                {"file": "goalworld_site/tools/tests/test_universe_canon_explorer.py", "count": 9},
                {"file": "goalworld_site/tools/tests/test_universe_glossary_and_timeline.py", "count": 10},
                {"file": "scripts/editorial_suite/tests/test_bilingual_parity.py", "count": 14},
            ),
        },
        "checklist": (
            "Verified head `3e71bc09`: 272 site unit tests (4/4 strict CI gates PASS, 0 errors, 0 warnings) + 14 editorial parity tests (`286` total, including peer-review hardened Bilingual EN/ES Spoiler-Free 15-Chapter + Epilogue Companion Index [`chapter-guide.json`, `chapter-guide.js` cookie-free `localStorage` bookmarking with no-JS fallback, semantic HTML/CSS & `@media print` rules on `/book` and `/es/book`, XSS/JSON-LD escaping, prototype-pollution, disabled/quota-exceeded/corrupted localStorage fallback, keyboard roving tabindex, print CSS & Canon v7.1 guards in `test_book_chapter_companion.py` [10 tests, including 4 peer-review hardening tests] + `test_bilingual_parity.py` [14 tests]], cross-account peer-review hardened Bilingual EN/ES Canon v7.1 Glossary & Universe Timeline [`universe-glossary.json`, `universe-glossary.js`, `build.mjs`, `site.css`, `print-dossier.css`: semantic `<dl>`/`<ol>`, XSS/HTML/script-closing escaping, prototype-pollution & URL filter fallback, strict EN/ES key & order parity, Canon v7.1 drift, ARIA 1.2/no-JS fallback/print CSS on `/universe` and `/es/universe` in `test_universe_glossary_and_timeline.py` [10 tests, including 4 peer-review regression tests]], cross-account peer-review hardened Accessible bilingual EN/ES Canon-Safe Reader & Press FAQ [`book-faq.json`, native `<details>`/`<summary>`, print/a11y CSS] + hardened `FAQPage` JSON-LD escaping, EN/ES parity & Canon v7.1 guards on `/book` and `/es/book` built deterministically via `build.mjs` in `test_book_faq_and_jsonld.py` [9 tests], cross-account peer-review hardened Deterministic bilingual EN/ES Press-Room Machine-Readable JSON Exports [`press-pack-en.json` / `press-pack-es.json`, full array schema parity & timezone determinism] & print-ready dossier stylesheet [`print-dossier.css`, `@media print`] linked across `/press`, `/dossier`, `/book`, and `/es/book` with strict Canon v7.1 guards in `test_press_pack_export_and_print_css.py` [9 tests], cross-account peer-review hardened Bilingual EN/ES Honest '2027' Launch Milestone Roadmap & `book-quotes.js` XSS/prototype-pollution/hash deep-link/ARIA guards in `book-quotes.js` / `book.html` / `es-book.html` / `site.css` / `build.mjs` / `test_book_roadmap_and_quotes.py` [6 tests], plus cross-account peer-reviewed Bilingual EN/ES Interactive Canon v7.1 Character & Faction Explorer + Reading Guide in `canon-explorer.js` / `test_universe_canon_explorer.py` [9 tests] with XSS/prototype-pollution resistance, NFD diacritic keyword search, NFKC/ZWSP/NFD policy folding & EN/ES entity parity in `build.mjs`, plus hardened Bilingual SEO, Canon v7.1 guards, Kit 10366763 endpoint allowlist & XSS-safe deck) across 18 built pages, 12 literary surfaces, and EN+ES Quote Studio & Intent Decks.",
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
        "head_sha": "1ee5f7bb",
        "pr_title": "feat(film): consolidate Neural Wars Film Pipeline, Continuity QC & Pre-QC Review Board (2026-12-22)",
        "merge_rationale": (
            "Merge #2 — builds on Canon v7.1 locked tokens from Merge #1 to land visual "
            "canon continuity QC, Asset-to-Reel Factory (12 verified reel recipes), "
            "Canon v7.1 / 'Made with AI' disclosure / zero-AI-voice / lineage integrity gates, "
            "cross-account peer-reviewed hardening across `visual_drift_preqc.py`, "
            "`trailer_pack.py`, `caption_sync.py`, `festival_bundle.py`, `audio_spec.py`, "
            "`storyboard_pack.py`, `color_lut_spec.py`, and `canon_lint.py` "
            "(Armenian/Cyrillic homoglyph, Me enclosing-mark, Spanish-negation evasion & "
            "ZWSP/Braille filler folding, `O_NONBLOCK` dir opens & FIFO safety, strict finite "
            "JSON/bool-as-int/secret-key guards, canonical IDs, symlink/traversal refusal & "
            "regression tests), `preqc review-sheet` + `preqc director-pack`, the "
            "deterministic `preqc festival-bundle` Festival Dossier & Tech-Spec Pack CLI (8 fail-closed gates), "
            "the peer-review hardened `preqc trailer-pack` Teaser/Trailer Cut Readiness & Shot-Continuity "
            "Matrix CLI (7 fail-closed gates), the peer-review hardened `preqc caption-sync` bilingual EN/ES "
            "SRT/VTT track validator & normalizer CLI, the cross-account peer-review hardened "
            "`preqc audio-spec` CLI (`tools/neural_wars_pipeline/audio_spec.py`) validating Audio Mix & "
            "Voice-Authenticity Metadata Packs (LUFS/dBTP/sample-rate/channels/bool/NaN/Inf across "
            "`x`/`youtube`/`festival`, hardened zero-AI-voice `human_nico`/`captions_only` anti-spoofing "
            "guard, mandatory `'Made with AI'` disclosure, Canon v7.1 homoglyph/ZWSP/Me-mark lint, "
            "`O_NONBLOCK` FIFO/symlink & strict JSON depth/NUL/path safety), the cross-account "
            "peer-review hardened `preqc storyboard-pack` CLI validator & JSON/Markdown director "
            "beat-sheet exporter (`tools/neural_wars_pipeline/storyboard_pack.py`) for 9:16 vertical "
            "reels and 16:9 trailer cuts (timing/NaN/Inf/bool-as-int, non-monotonic beat indices/"
            "timecodes, aspect-ratio/pacing edge cases, transition/continuity cues, Canon v7.1, "
            "explicit `'Made with AI'` label, hardened zero-AI-voice `human_nico`/`captions_only` "
            "anti-spoofing/homoglyph guard, strict JSON depth/NUL/path safety, deterministic "
            "JSON/Markdown, and fail-closed exit codes), and the deterministic `preqc color-luts` "
            "CLI validator & JSON/Markdown report exporter (`tools/neural_wars_pipeline/color_lut_spec.py`, "
            "wired into `visual_drift_preqc.py` & `__main__.py`: Rec.709/HDR10-PQ/HDR-HLG transfer "
            "& color-space bounds, palette WCAG contrast & shot-to-shot luminance continuity, LUT "
            "cube/CDL reference integrity with anti-traversal/NUL/symlink guards, Canon v7.1 & "
            "explicit `'Made with AI'` + zero-AI-voice guardrails, and strict JSON safety)."
        ),
        "summary": (
            "Consolidates The Neural Wars visual production and offline QC pipeline (`1ee5f7bb`, "
            "201 pipeline unit tests): Canon v7.1 prompt/storyboard linter, continuity validator, "
            "Asset-to-Reel 9:16 vertical shortform factory with 12 verified reel recipes (`FC-R01..FC-R12`) "
            "and pure-NumPy 528 Hz sound bed for the 2027 campaign, chapter-to-shot lineage graph, "
            "hardened `preqc review-sheet` HTML visual-drift review board (WCAG toolbar, palette swatches, "
            "XSS & `O_NOFOLLOW` symlink guards), cross-account peer-reviewed `preqc director-pack` "
            "JSON+Markdown shot-card manifest with parent-dir symlink/traversal refusal, homoglyph/ZWSP "
            "evasion defense, strict finite JSON validation, canonical ID collision folding, malformed-token "
            "fallback resilience, deterministic zero-drift SHA-256, and fail-closed craft-gate hardening, "
            "the cross-account peer-reviewed `preqc festival-bundle` CLI subcommand "
            "(`tools/neural_wars_pipeline/festival_bundle.py`) plus hardened `canon_lint.py` and "
            "`visual_drift_preqc.py` (expanded Armenian/Cyrillic homoglyph/Me-mark/ZWSP/Braille filler "
            "folding, Spanish-negation disclosure evasion defense, `O_NONBLOCK` dir opens & FIFO safety, "
            "strict finite JSON/bool-as-int/secret-key guards) compiling deterministic, "
            "submission-ready Festival Dossier & Tech-Spec Packs (JSON + Markdown) enforcing 8 fail-closed "
            "gates (Canon v7.1 compliance, explicit `'Made with AI'` disclosure, zero-AI-voice, SHA-256 "
            "asset checksums inside allowed root, strict finite tech-spec schema, strict finite JSON, "
            "`O_NOFOLLOW` symlink/traversal refusal, and zero secrets/placeholders), "
            "the cross-account peer-review hardened `preqc trailer-pack` CLI subcommand "
            "(`tools/neural_wars_pipeline/trailer_pack.py`, wired into `visual_drift_preqc.py` & `__main__.py`) "
            "generating byte-deterministic JSON + Markdown Teaser/Trailer Cut Readiness & Shot-Continuity "
            "Matrices enforcing 7 fail-closed gates (beat pacing/runtime, aspect/FPS uniformity, shot continuity, "
            "explicit `'Made with AI'` end-card & captions with Spanish-negation evasion defense, "
            "zero-AI-voice with Armenian/Cyrillic homoglyph/Me-mark/ZWSP folding, Canon v7.1 lint, and "
            "`O_NONBLOCK` dir/FIFO/symlink/strict finite JSON safety), "
            "the cross-account peer-review hardened `preqc caption-sync` CLI "
            "(`tools/neural_wars_pipeline/caption_sync.py`, wired in `visual_drift_preqc.py` & `__main__.py`) "
            "validating & normalizing bilingual EN/ES SRT/VTT tracks (monotonic timestamps, CPS/line-length, "
            "mandatory `'Made with AI'` end-card with Spanish-negation evasion defense, zero AI voiceover, "
            "Canon v7.1 homoglyph/Me-mark/ZWSP lint, `O_NONBLOCK` dir/FIFO/symlink safety, plus 4 peer-review "
            "regression tests across `test_caption_sync.py` and `test_trailer_pack.py`), "
            "the cross-account peer-review hardened `preqc audio-spec` CLI (`tools/neural_wars_pipeline/audio_spec.py`, "
            "wired into `visual_drift_preqc.py` & `__main__.py`, `test_audio_spec.py` [15 tests, including 6 "
            "peer-review regression tests]) validating Audio Mix & Voice-Authenticity Metadata Packs "
            "(LUFS/dBTP/sample-rate/channels/bool/NaN/Inf across `x`/`youtube`/`festival`, hardened "
            "zero-AI-voice `human_nico`/`captions_only` anti-spoofing guard, mandatory `'Made with AI'` "
            "disclosure, Canon v7.1 homoglyph/ZWSP/Me-mark lint, `O_NONBLOCK` FIFO/symlink & strict JSON "
            "depth/NUL/path safety), "
            "the cross-account peer-review hardened `preqc storyboard-pack` CLI validator & JSON/Markdown "
            "director beat-sheet exporter (`tools/neural_wars_pipeline/storyboard_pack.py`, wired into "
            "`visual_drift_preqc.py` & `__main__.py`, `test_storyboard_pack.py` [12 tests, including 5 "
            "peer-review regression tests]) for 9:16 vertical reels and 16:9 trailer cuts (timing/NaN/Inf/"
            "bool-as-int, non-monotonic beat indices/timecodes, aspect-ratio/pacing edge cases, transition/"
            "continuity cues, Canon v7.1, explicit `'Made with AI'` disclosure, hardened zero-AI-voice "
            "`human_nico`/`captions_only` anti-spoofing/homoglyph guard, strict JSON depth/NUL/path safety, "
            "deterministic JSON/Markdown, and fail-closed exit codes), "
            "the deterministic `preqc color-luts` CLI validator & JSON/Markdown report exporter "
            "(`tools/neural_wars_pipeline/color_lut_spec.py`, wired into `visual_drift_preqc.py` & "
            "`__main__.py`, `test_color_lut_spec.py` [7 tests]: Rec.709/HDR10-PQ/HDR-HLG transfer & "
            "color-space bounds, palette WCAG contrast & shot-to-shot luminance continuity, LUT cube/CDL "
            "reference integrity with anti-traversal/NUL/symlink guards, Canon v7.1 & explicit `'Made with AI'` "
            "+ zero-AI-voice guardrails, and strict JSON safety), "
            "plus the Canon v7.1 / 'Made with AI' disclosure / zero-AI-voice / lineage integrity suite."
        ),
        "included_branches": (
            "feat/agy-film-pipeline-tooling-20261221",
            "feat/agy-film-canon-continuity-qc-20261222",
            "feat/agy-asset-to-reel-factory-20261222",
            "feat/agy-visual-drift-preqc-lineage-20261222",
        ),
        "extra_verification_commands": (
            {
                "label": "Run full Neural Wars Film Pipeline unittest suite (201 tests)",
                "command": "python3 -m unittest discover -s tools/neural_wars_pipeline/tests -v",
                "scope": "unit_tests",
            },
            {
                "label": "Run deterministic preqc director-pack shot-card manifest (--strict)",
                "command": (
                    "python3 -m tools.neural_wars_pipeline preqc director-pack "
                    "--film-dir docs/publishing/the_neural_wars_trilogy/FILM --limit 6 --strict"
                ),
                "scope": "strict_gate",
            },
        ),
        "test_counts": {
            "total": 201,
            "runner": "python3 -m unittest discover -s tools/neural_wars_pipeline/tests -v",
            "suites": (
                {"file": "tools/neural_wars_pipeline/tests/test_audio_spec.py", "count": 15},
                {"file": "tools/neural_wars_pipeline/tests/test_canon_continuity_qc.py", "count": 36},
                {"file": "tools/neural_wars_pipeline/tests/test_canon_lint.py", "count": 16},
                {"file": "tools/neural_wars_pipeline/tests/test_caption_sync.py", "count": 13},
                {"file": "tools/neural_wars_pipeline/tests/test_color_lut_spec.py", "count": 7},
                {"file": "tools/neural_wars_pipeline/tests/test_festival_bundle.py", "count": 13},
                {"file": "tools/neural_wars_pipeline/tests/test_qc_reviewer.py", "count": 6},
                {"file": "tools/neural_wars_pipeline/tests/test_reel_canon_and_disclosure_gate.py", "count": 13},
                {"file": "tools/neural_wars_pipeline/tests/test_shortform_assembler.py", "count": 20},
                {"file": "tools/neural_wars_pipeline/tests/test_storyboard_pack.py", "count": 12},
                {"file": "tools/neural_wars_pipeline/tests/test_trailer_pack.py", "count": 11},
                {"file": "tools/neural_wars_pipeline/tests/test_visual_drift_preqc.py", "count": 39},
            ),
        },
        "checklist": (
            "Verified head `1ee5f7bb`: 201 film-pipeline unit tests green; includes deterministic `preqc color-luts` CLI validator & JSON/Markdown report exporter (`tools/neural_wars_pipeline/color_lut_spec.py`, wired into `visual_drift_preqc.py` & `__main__.py`, `test_color_lut_spec.py` [7 tests]: Rec.709/HDR10-PQ/HDR-HLG transfer & color-space bounds, palette WCAG contrast & shot-to-shot luminance continuity, LUT cube/CDL reference integrity with anti-traversal/NUL/symlink guards, Canon v7.1 & explicit `'Made with AI'` + zero-AI-voice guardrails, strict JSON safety), cross-account peer-review hardened `preqc storyboard-pack` CLI validator & JSON/Markdown director beat-sheet exporter (`tools/neural_wars_pipeline/storyboard_pack.py`, wired into `visual_drift_preqc.py` & `__main__.py`, `test_storyboard_pack.py` [12 tests, including 5 peer-review regression tests] for 9:16 vertical reels and 16:9 trailer cuts: timing/NaN/Inf/bool-as-int, non-monotonic beat indices/timecodes, aspect-ratio/pacing edge cases, transition/continuity cues, Canon v7.1, explicit `'Made with AI'` label, hardened zero-AI-voice `human_nico`/`captions_only` anti-spoofing/homoglyph guard, strict JSON depth/NUL/path safety, deterministic JSON/Markdown, and fail-closed exit codes), cross-account peer-review hardened `preqc audio-spec` CLI (`tools/neural_wars_pipeline/audio_spec.py`, wired into `visual_drift_preqc.py` & `__main__.py`, `test_audio_spec.py` [15 tests, including 6 peer-review regression tests] validating Audio Mix & Voice-Authenticity Metadata Packs: LUFS/dBTP/sample-rate/channels/bool/NaN/Inf across `x`/`youtube`/`festival`, hardened zero-AI-voice `human_nico`/`captions_only` anti-spoofing guard, mandatory `'Made with AI'` disclosure, Canon v7.1 homoglyph/ZWSP/Me-mark lint, `O_NONBLOCK` FIFO/symlink & strict JSON depth/NUL/path safety), cross-account peer-review hardened `preqc caption-sync` CLI (`caption_sync.py`, wired in `visual_drift_preqc.py` & `__main__.py`, `test_caption_sync.py` [13 tests] validating & normalizing bilingual EN/ES SRT/VTT tracks: monotonic timestamps, CPS/line-length, mandatory `'Made with AI'` end-card with Spanish-negation evasion defense, zero AI voiceover, Canon v7.1 homoglyph/Me-mark/ZWSP lint, `O_NONBLOCK` dir/FIFO/symlink safety), cross-account peer-review hardened `preqc trailer-pack` deterministic Teaser/Trailer Cut Readiness & Shot-Continuity Matrix CLI (`trailer_pack.py`, wired into `visual_drift_preqc.py` & `__main__.py`, `test_trailer_pack.py` [11 tests] enforcing 7 fail-closed gates: beat pacing/runtime, aspect/FPS uniformity, shot continuity, `'Made with AI'` end-card & captions with Spanish-negation evasion defense, zero-AI-voice with Armenian/Cyrillic homoglyph/Me-mark/ZWSP folding, Canon v7.1 lint, `O_NONBLOCK` dir/FIFO/symlink & strict finite JSON safety), cross-account peer-reviewed `preqc festival-bundle` deterministic Festival Dossier & Tech-Spec Pack CLI (`festival_bundle.py` / `test_festival_bundle.py`, 13 tests enforcing 8 fail-closed gates) plus hardened `canon_lint.py` and `visual_drift_preqc.py` (expanded homoglyph/Me-mark/Spanish-negation/ZWSP/Braille filler folding, `O_NONBLOCK` dir opens & FIFO safety, strict finite JSON/bool-as-int/secret-key guards, canonical IDs, symlink/traversal refusal & 4 regression tests), `preqc director-pack`, `preqc review-sheet`, Canon v7.1 / 'Made with AI' disclosure / zero-AI-voice / lineage integrity suite, and 12 verified reel recipes (`FC-R01..FC-R12`) validated.",
            "Explicit `'Made with AI'` disclosure enforced across all AI video assets, recipes, Pre-QC review sheets, director packs, festival bundles, trailer packs, bilingual EN/ES SRT/VTT caption tracks, audio-spec metadata packs, storyboard packs, and color-LUT spec reports.",
            "Zero AI voice policy strictly enforced (Nico's human voice or captions-only across all reels, festival dossiers, trailer packs, caption-sync tracks, audio-spec packs, storyboard packs, color-LUT spec reports, and tooling).",
            "Canon v7.1 visual invariants enforced: Neo-Citania palette, Mileo Chen, Kora Vega (Mileo Chen's partner / pareja), Sierra Catalano, 432 Hz -> 528 Hz visual resonance, release window `2027` only.",
            "Strict literary/film brand wall preserved (zero unverified retailer/store names, zero exact launch dates, zero Book 1 ending spoilers).",
            "`preqc review-sheet`, `preqc director-pack`, `preqc festival-bundle`, `preqc trailer-pack`, `preqc caption-sync`, `preqc audio-spec`, `preqc storyboard-pack` & `preqc color-luts` hardened against XSS/Markdown injection, homoglyph/Me-mark/ZWSP/Spanish-negation evasion, non-finite JSON, malformed hex/world/tech-spec tokens, SHA-256 asset mismatch, subprocess hangs, non-deterministic timestamp drift, craft-gate bypasses, `O_NONBLOCK` dir/FIFO traps, and parent/target symlink/traversal (`O_NOFOLLOW`).",
            "Zero secrets, zero paid API calls during offline QC, zero production deploy; awaits human review gate before merge to `main`.",
        ),
    },
    "goalchain-devnet": {
        "kind": "consolidated_bundle",
        "merge_order": 3,
        "head_sha": "48c0640b",
        "pr_title": "feat(goalchain): consolidate Devnet Arcade Sandbox, Proof-of-Matchday & Ephemeral Session Keys (2026-12-22)",
        "merge_rationale": (
            "Merge #3 — isolated GoalChain Play Devnet sandbox kept cleanly separated from "
            "literary surfaces (Merge #1) and film tooling (Merge #2); ships offline Arcade "
            "E2E smoke verification, cross-account peer-reviewed Devnet session LRU tombstone / "
            "clock-boundary / no-mainnet fail-closed hardening, the cross-account peer-reviewed "
            "pure offline-testable Deterministic Devnet Achievement-Proof & Leaderboard Replay "
            "Verifier (`goalchain-sdk/src/leaderboardVerifier.ts` + rebuilt `goalchain-sdk/dist/`), "
            "the cross-account peer-review hardened Deterministic Devnet Season Snapshot & "
            "Badge-Claim Export Verifier (`goalchain-sdk/src/seasonSnapshot.ts` + rebuilt "
            "`goalchain-sdk/dist/`: TOCTOU getter/Symbol/ZWSP-proto rejection), "
            "the cross-account peer-review hardened pure offline-testable Deterministic Devnet "
            "Quest-DAG & Milestone Unlock Verifier (`goalchain-sdk/src/questDagVerifier.ts` + "
            "rebuilt `goalchain-sdk/dist/`: TOCTOU getter/Symbol/ZWSP-proto rejection, "
            "Armenian/small-cap homoglyph parity & diamond/disconnected DAG tests), "
            "the cross-account peer-review hardened pure offline-testable Deterministic Devnet "
            "Event-Log & Audit-Trail Hash-Chain Verifier (`goalchain-sdk/src/auditChainVerifier.ts`, "
            "exported in `index.ts`, rebuilt `goalchain-sdk/dist/`: strict 64-hex/genesis/seq/timestamp "
            "bounds, SHA-256 hash-chain continuity, tamper/gap/fork detection, TOCTOU/Proxy/Symbol/"
            "prototype-pollution & BigInt u64 bounds hardening, homoglyph/ZWSP/NFKC evasion defense, "
            "strict devnet-only & zero-investment fail-closed guards), "
            "the cross-account peer-review hardened deterministic offline-testable Devnet Milestone Escrow "
            "State-Machine & Replay Verifier (`goalchain-sdk/src/milestoneEscrowVerifier.ts`, exported in "
            "`index.ts`, rebuilt `goalchain-sdk/dist/`: devnet-only & zero-investment/zero-token-sale guards, "
            "monotonic `pending -> verified -> claimed | expired` state machine, case-insensitive idempotency "
            "replay & global high-water-mark timestamp rollback protection, cross-transition consistency, "
            "TOCTOU/Proxy/exotic built-ins/array-index getters/non-enumerable properties, Cherokee/"
            "negative-squared/Unicode-tag/FVS/interlinear homoglyph & non-ASCII cluster/state/policy spoofing, "
            "obfuscated prototype-pollution keys, strict hex/Base58/u64 & lone-surrogate sanitization, and "
            "deterministic canonical digest fallback), "
            "and Devnet-only guardrails."
        ),
        "summary": (
            "Consolidates the GoalChain Play Devnet-only arcade sandbox (`48c0640b`) across SDK, API, "
            "and webapp: Anchor IDL & Devnet guardrails, offline chaos/simulation harness, webapp "
            "E2E/i18n/a11y audit fixes (0 a11y/i18n/E2E findings), deterministic SHA-256 Proof-of-Matchday "
            "verifier with EN/ES Tactical Copilot, gasless ephemeral Devnet session keys (<15s arcade "
            "onboarding) with cross-account peer-reviewed Devnet session LRU tombstone survival, "
            "clock-boundary & cross-type nonce replay defense, and zero-mainnet fail-closed hardening, "
            "the cross-account peer-reviewed pure offline-testable Deterministic Devnet "
            "Achievement-Proof & Leaderboard Replay Verifier (`goalchain-sdk/src/leaderboardVerifier.ts` "
            "+ rebuilt `goalchain-sdk/dist/`: SHA-256/HMAC-SHA256 receipts, prototype-pollution & "
            "BigInt/numeric bounds hardening, bounded anti-replay nonce store with watermark eviction "
            "boundary & tombstone tracking, order-invariant deterministic leaderboard replay with "
            "Merkle odd-leaf/single-leaf SHA-256 snapshot verification, and Unicode zero-mainnet & "
            "zero-investment fail-closed guards), the cross-account peer-review hardened Deterministic "
            "Devnet Season Snapshot & Badge-Claim Export Verifier (`goalchain-sdk/src/seasonSnapshot.ts`, "
            "exported in `index.ts`, rebuilt `goalchain-sdk/dist/`: canonical JSON + odd-leaf "
            "domain-separated Merkle roots & proofs, duplicate-claim/double-mint prevention via "
            "`DevnetBadgeClaimRegistry`, schema versioning, TOCTOU getter/Symbol/ZWSP-proto "
            "rejection & BigInt bounds hardening, and strict devnet-only & zero-investment/zero-yield "
            "fail-closed guards), the cross-account peer-review hardened pure offline-testable "
            "Deterministic Devnet Quest-DAG & Milestone Unlock Verifier (`goalchain-sdk/src/questDagVerifier.ts`, "
            "exported in `index.ts`, rebuilt `goalchain-sdk/dist/`: cycle detection, diamond & "
            "disconnected DAG deterministic validation, prerequisite-proof verification, idempotent "
            "replay protection, TOCTOU getter/Symbol/ZWSP-proto rejection, Armenian/small-cap "
            "homoglyph parity, BigInt u64 hardening, and strict devnet-only & zero-investment "
            "fail-closed guards), the cross-account peer-review hardened pure offline-testable "
            "Deterministic Devnet Event-Log & Audit-Trail Hash-Chain Verifier "
            "(`goalchain-sdk/src/auditChainVerifier.ts`, exported in `index.ts`, rebuilt "
            "`goalchain-sdk/dist/`: strict 64-hex/genesis/seq/timestamp bounds, SHA-256 hash-chain "
            "continuity, tamper/gap/fork detection, TOCTOU/Proxy/Symbol/prototype-pollution & BigInt "
            "u64 bounds hardening, homoglyph/ZWSP/NFKC evasion defense, and strict devnet-only & "
            "zero-investment fail-closed guards), and the cross-account peer-review hardened "
            "deterministic offline-testable Devnet Milestone Escrow State-Machine & Replay Verifier "
            "(`goalchain-sdk/src/milestoneEscrowVerifier.ts`, exported in `index.ts`, rebuilt "
            "`goalchain-sdk/dist/`: devnet-only & zero-investment/zero-token-sale guards, monotonic "
            "`pending -> verified -> claimed | expired` state machine, case-insensitive idempotency "
            "replay & global high-water-mark timestamp rollback protection, cross-transition consistency, "
            "TOCTOU/Proxy/exotic built-ins/array-index getters/non-enumerable properties, Cherokee/"
            "negative-squared/Unicode-tag/FVS/interlinear homoglyph & non-ASCII cluster/state/policy "
            "spoofing, obfuscated prototype-pollution keys, strict hex/Base58/u64 & lone-surrogate "
            "sanitization, and deterministic canonical digest fallback), "
            "all 12 Node suites green (151 verified Node tests across core 91 across 7 suites [SDK, "
            "Season Snapshot, Quest-DAG, Hardened Audit-Chain, API, Webapp, Arcade E2E] + extended 60 "
            "across 5 suites [a11y/i18n, chaos, Devnet hygiene, 11/11 Leaderboard Replay Verifier, "
            "13/13 Hardened Milestone Escrow Verifier]) plus 7/7 unified CI gates and unified offline Devnet "
            "Arcade E2E smoke harness (`7/7` checks, `229` assertions)."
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
                "label": "Run core GoalChain SDK, Season Snapshot, Quest-DAG, Hardened Audit-Chain, API, Webapp & Arcade E2E Node tests (91 tests)",
                "command": (
                    "node --test goalchain-sdk/tests/sdk.test.mjs "
                    "goalchain-sdk/tests/seasonSnapshot.test.mjs "
                    "goalchain-sdk/tests/questDagVerifier.test.mjs "
                    "goalchain-sdk/tests/auditChainVerifier.test.mjs "
                    "goalchain_api/tests/api.test.mjs "
                    "goalchain_webapp/tests/webapp.test.mjs "
                    "tests/test_goalchain_arcade_e2e.mjs"
                ),
                "scope": "unit_tests",
            },
            {
                "label": (
                    "Run Webapp a11y/i18n, Chaos Harness, Devnet Hygiene, "
                    "Leaderboard Replay Verifier & Hardened Milestone Escrow Verifier Node tests (60 tests)"
                ),
                "command": (
                    "node --test goalchain_webapp/tests/webapp_a11y_i18n_e2e.test.mjs "
                    "tests/test_goalchain_chaos_harness.mjs "
                    "tests/test_goalchain_devnet_hygiene.mjs "
                    "tests/test_goalchain_leaderboard_verifier.mjs "
                    "goalchain-sdk/tests/milestoneEscrowVerifier.test.mjs"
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
            "total": 151,
            "runner": (
                "node --test goalchain-sdk/tests/sdk.test.mjs goalchain-sdk/tests/seasonSnapshot.test.mjs "
                "goalchain-sdk/tests/questDagVerifier.test.mjs goalchain-sdk/tests/auditChainVerifier.test.mjs "
                "goalchain_api/tests/api.test.mjs goalchain_webapp/tests/webapp.test.mjs "
                "goalchain_webapp/tests/webapp_a11y_i18n_e2e.test.mjs "
                "tests/test_goalchain_arcade_e2e.mjs tests/test_goalchain_chaos_harness.mjs "
                "tests/test_goalchain_devnet_hygiene.mjs tests/test_goalchain_leaderboard_verifier.mjs "
                "goalchain-sdk/tests/milestoneEscrowVerifier.test.mjs"
            ),
            "suites": (
                {"file": "goalchain-sdk/tests/sdk.test.mjs", "count": 23},
                {"file": "goalchain-sdk/tests/seasonSnapshot.test.mjs", "count": 5},
                {"file": "goalchain-sdk/tests/questDagVerifier.test.mjs", "count": 9},
                {"file": "goalchain-sdk/tests/auditChainVerifier.test.mjs", "count": 9},
                {"file": "goalchain_api/tests/api.test.mjs", "count": 19},
                {"file": "goalchain_webapp/tests/webapp.test.mjs", "count": 12},
                {"file": "tests/test_goalchain_arcade_e2e.mjs", "count": 14},
                {"file": "goalchain_webapp/tests/webapp_a11y_i18n_e2e.test.mjs", "count": 11},
                {"file": "tests/test_goalchain_chaos_harness.mjs", "count": 16},
                {"file": "tests/test_goalchain_devnet_hygiene.mjs", "count": 9},
                {"file": "tests/test_goalchain_leaderboard_verifier.mjs", "count": 11},
                {"file": "goalchain-sdk/tests/milestoneEscrowVerifier.test.mjs", "count": 13},
            ),
        },
        "checklist": (
            "Verified head `48c0640b`: Devnet-only; includes cross-account peer-review hardened deterministic offline-testable Devnet Milestone Escrow State-Machine & Replay Verifier (`goalchain-sdk/src/milestoneEscrowVerifier.ts`, exported in `index.ts`, rebuilt `goalchain-sdk/dist/`, `goalchain-sdk/tests/milestoneEscrowVerifier.test.mjs` [13 tests, including 6 targeted peer-review regression tests]: devnet-only & zero-investment/zero-token-sale guards, monotonic `pending -> verified -> claimed | expired` state machine, case-insensitive idempotency replay & global high-water-mark timestamp rollback protection, cross-transition consistency, TOCTOU/Proxy/exotic built-ins/array-index getters/non-enumerable properties, Cherokee/negative-squared/Unicode-tag/FVS/interlinear homoglyph & non-ASCII cluster/state/policy spoofing, obfuscated prototype-pollution keys, strict hex/Base58/u64 & lone-surrogate sanitization, deterministic canonical digest fallback), cross-account peer-review hardened pure offline-testable Deterministic Devnet Event-Log & Audit-Trail Hash-Chain Verifier (`goalchain-sdk/src/auditChainVerifier.ts`, exported in `index.ts`, rebuilt `goalchain-sdk/dist/`, `goalchain-sdk/tests/auditChainVerifier.test.mjs` [9 tests]: strict 64-hex/genesis/seq/timestamp bounds, SHA-256 hash-chain continuity, tamper/gap/fork detection, TOCTOU/Proxy/Symbol/prototype-pollution & BigInt u64 bounds hardening, homoglyph/ZWSP/NFKC evasion defense, strict devnet-only & zero-investment fail-closed guards), cross-account peer-review hardened pure offline-testable Deterministic Devnet Quest-DAG & Milestone Unlock Verifier (`goalchain-sdk/src/questDagVerifier.ts`, exported in `index.ts`, rebuilt `goalchain-sdk/dist/`, `goalchain-sdk/tests/questDagVerifier.test.mjs` [9 tests]: cycle detection, diamond & disconnected DAG deterministic validation, prerequisite-proof verification, idempotent replay protection, TOCTOU getter/Symbol/ZWSP-proto rejection, Armenian/small-cap homoglyph parity, BigInt u64 hardening, strict devnet-only & zero-investment fail-closed guards), cross-account peer-review hardened Deterministic Devnet Season Snapshot & Badge-Claim Export Verifier (`goalchain-sdk/src/seasonSnapshot.ts`, exported in `index.ts`, rebuilt `goalchain-sdk/dist/`, `goalchain-sdk/tests/seasonSnapshot.test.mjs` [5 tests]: canonical JSON + odd-leaf domain-separated Merkle roots & proofs, duplicate-claim/double-mint prevention via `DevnetBadgeClaimRegistry`, schema versioning, TOCTOU getter/Symbol/ZWSP-proto rejection & BigInt bounds hardening, strict devnet-only & zero-investment/zero-yield fail-closed guards), cross-account peer-reviewed Deterministic Devnet Achievement-Proof & Leaderboard Replay Verifier (`goalchain-sdk/src/leaderboardVerifier.ts` + rebuilt `goalchain-sdk/dist/`, `tests/test_goalchain_leaderboard_verifier.mjs` [11 tests] hardening prototype-pollution, BigInt/numeric bounds, Merkle odd-leaf/single-leaf edge cases, Unicode zero-mainnet and zero-investment guards, and nonce watermark eviction boundary), and cross-account peer-reviewed Devnet session LRU tombstone/clock-boundary/no-mainnet fail-closed hardening; all 12 Node suites green (`151` Node tests: core 91 across 7 suites + extended 60 across 5 suites + `7/7` unified CI gates + `7/7` offline Arcade E2E smoke with `229` assertions + `0` a11y/i18n/E2E findings).",
            "Solana Devnet / Localnet sandbox strictly enforced across SDK, API, webapp, milestone-escrow verifier, audit-chain verifier, quest-DAG verifier, season snapshot verifier, leaderboard replay verifier, and smoke harness (zero mainnet RPC endpoints, zero mainnet deployment, zero real-money claims).",
            "Arcade copy compliance verified: zero investment language, zero presale language, zero revenue-share language, zero yield language, zero P2E language.",
            "Brand-wall book guard verified in `goalchain_arcade_e2e_smoke.mjs --strict` (literary surfaces remain completely decoupled from Devnet arcade tooling).",
            "Canon v7.1 global copy discipline respected where referenced: `2027` window only, zero unverified retailer/store names, Kora Vega = Mileo Chen's partner / pareja, `'Made with AI'` & zero AI voice.",
            "Offline fetch guard (`withOfflineFetchGuard`), safe-integer & clock-drift hardening, anti-replay nonce tombstones, and timing-safe SHA-256/HMAC-SHA256 verification green (`7/7` smoke checks, `229` assertions).",
            "Zero secrets, zero production deploy, zero treasury actions; awaits human review gate before merge to `main`.",
        ),
    },
    STANDALONE_OPS_ID: {
        "kind": "standalone_ops",
        "merge_order": 4,
        "head_sha": None,
        "branch": STANDALONE_OPS_BRANCH,
        "label": "Peer-Mesh QA Relay, PR Bundle Manifest & Offline Bundle Runner Ops",
        "domain": "ops",
        "owner_role": "hermes",
        "default_reviewer": "grokbot",
        "priority": "P0",
        "impact": 9,
        "pr_title": "feat(ops): add Peer-Mesh QA Relay, PR Bundle Manifest & Offline Bundle Verification Runner (2026-12-22)",
        "merge_rationale": (
            "Merge #4 — standalone ops branch unifying cross-bundle governance; integrates "
            "`CONSOLIDATED_BUNDLE_GATES` for all 3 consolidated PR bundles (Merges #1-#3), "
            "Sunday 15-Minute Decision Packet compilation, deterministic PR manifest generation, "
            "and the offline `verify_all_bundles.py` PR-bundle verification runner."
        ),
        "summary": (
            "Delivers the offline, Python 3 stdlib-only Peer-Mesh Autonomous QA Relay "
            "(`ops/hermes/peer_qa_relay.py`, schema `1.2.0`), Deterministic PR-Bundle "
            "Verification Manifest & Copy-Paste GitHub PR Description Generator "
            "(`ops/hermes/pr_bundle_manifest.py`), and End-to-End Offline PR-Bundle Verification Runner "
            "(`ops/hermes/verify_all_bundles.py`, 59 ops unit tests). Enforces non-author peer routing, "
            "canonical 4-bundle offline verification matrix (`--dry-run`, `--branch`, `--strict`, "
            "`--out-json` with deterministic strict finite `integrity_sha256` and atomic temp+replace writes, "
            "plus `--verify-json`, hardened offline-command guard blocking flag/env/URL/subshell/non-string/case "
            "evasions, trailing-slash/FIFO/symlink refusal, and 1:1 manifest-to-runner branch/SHA cross-consistency checks), "
            "secret redaction, ancestor-hardened `O_DIRECTORY | O_NOFOLLOW` symlink refusal, "
            "Unicode NFKC/NFD & zero-width scanner hardening, fail-closed PR title/branch validation, "
            "strict 5-item Sunday Decision Packet caps, and Canon v7.1 / Film / Devnet-Only policy "
            "gates across all 4 wave PRs."
        ),
        "included_branches": (
            STANDALONE_OPS_BRANCH,
        ),
        "required_gates": (
            {
                "id": "ops/hermes/tests unittest suite",
                "command": "python3 -m unittest discover -s ops/hermes/tests -p 'test_*.py' -v",
                "description": (
                    "Offline Peer-Mesh QA Relay (32 tests) + PR Bundle Manifest (9 tests) + "
                    "Offline PR Verification Runner (18 tests) suite — 59 ops unit tests"
                ),
            },
            {
                "id": "verify_all_bundles.py --dry-run --strict",
                "command": "python3 ops/hermes/verify_all_bundles.py --dry-run --strict",
                "description": "Offline end-to-end 4-bundle PR verification matrix, branch & command-spec gate",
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
            "Python 3 stdlib only, zero external network calls, zero destructive git ops, zero secrets",
            "Ancestor-hardened O_DIRECTORY | O_NOFOLLOW symlink refusal and atomic temp+replace output writes",
            "Unicode NFKC/NFD & zero-width bypass resistance plus fail-closed PR title/branch validation",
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
            "total": 59,
            "runner": "python3 -m unittest discover -s ops/hermes/tests -p 'test_*.py' -v",
            "suites": (
                {"file": "ops/hermes/tests/test_peer_qa_relay.py", "count": 32},
                {"file": "ops/hermes/tests/test_pr_bundle_manifest.py", "count": 9},
                {"file": "ops/hermes/tests/test_verify_all_bundles.py", "count": 18},
            ),
        },
        "checklist": (
            "Python 3 stdlib only; zero external network calls, zero destructive git ops, zero third-party packages, zero spend (`peer_qa_relay.py` schema `1.2.0` + `pr_bundle_manifest.py` + `verify_all_bundles.py`, 59 ops unit tests green).",
            "Kernel-enforced `O_DIRECTORY | O_NOFOLLOW` ancestor & target symlink refusal, trailing-slash/FIFO rejection, and atomic temp+replace writes verified on `--out-md`, `--out-json`, `--verify-json`, and `--bundle-status`.",
            "Unicode NFKC/NFD & zero-width/BiDi bypass hardening verified on forbidden-term, secret, and offline-command guards; strict finite RFC 8259 JSON (`allow_nan=False`) and fail-closed rejection enforced on empty/malformed PR titles, branch names, and SHAs.",
            "Deterministic JSON verification manifest & offline runner matrix cover all 3 consolidated PR bundles (`3e71bc09`, `1ee5f7bb`, `48c0640b`) + standalone ops branch (`4/4` branches, 697 verified automated tests, 19/19 dry-run checks) with 1:1 branch/SHA cross-consistency testing.",
            "Strict public-copy compliance verified across all generated PR descriptions: `2027` window only, zero unverified retailer/store names, zero exact launch dates, Kora Vega = Mileo Chen's partner / pareja, Devnet-only sandbox, zero investment language, `'Made with AI'` & zero AI voice.",
            "Zero secrets in code, manifests, docs, or test fixtures; defense-in-depth secret redaction active.",
            "Zero production deploy, zero automatic git push/merge; awaits human review gate before merge to `main`.",
        ),
    },
}


# ---------------------------------------------------------------------------
# Fail-Closed Field Validators & Unicode Normalization
# ---------------------------------------------------------------------------


def _normalize_for_security_scan(text: str) -> str:
    """Normalize text for bypass-resistant secret and forbidden-term scanning.

    Applies NFKC compatibility folding (collapsing fullwidth ASCII and ligatures),
    decomposes via NFD, and strips Unicode format/zero-width/BiDi controls
    (category ``Cf``), invisible filler codepoints, and non-spacing combining
    marks (category ``Mn``) while preserving ``\\n`` so line numbers remain exact.
    """
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFD", unicodedata.normalize("NFKC", text))
    return "".join(
        ch
        for ch in decomposed
        if unicodedata.category(ch) not in ("Cf", "Mn") and ch not in _INVISIBLE_FILLER_CHARS
    )


def validate_branch_name(value: Any, label: str = "branch") -> str:
    """Fail-closed git branch name validator preventing malformed refs and injection."""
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
    segments = value.split("/")
    if any(not seg or seg.startswith(".") or seg.endswith(".lock") for seg in segments):
        raise ValueError(f"{label} contains an invalid path segment: {value!r}")
    return value


def validate_pr_title(value: Any, label: str = "pr_title") -> str:
    """Fail-closed PR title validator rejecting empty, multiline, control, or Markdown-breaking titles."""
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a non-empty string")
    if not value or value != value.strip():
        raise ValueError(f"{label} must not be empty or have surrounding whitespace")
    if len(value) < 5 or len(value) > 200:
        raise ValueError(f"{label} length must be between 5 and 200 characters (got {len(value)})")
    if any(ch in ("\n", "\r", "\t", "\u2028", "\u2029", "`", "<", ">") for ch in value):
        raise ValueError(f"{label} contains forbidden multiline or Markdown/HTML break characters")
    if any(
        unicodedata.category(ch) in ("Cc", "Cf") or ch in _INVISIBLE_FILLER_CHARS
        for ch in value
    ):
        raise ValueError(f"{label} contains forbidden control or invisible Unicode characters")
    if not any(ch.isalnum() for ch in value) or _MALFORMED_TITLE_PLACEHOLDER_RE.fullmatch(value):
        raise ValueError(f"{label} must be a meaningful PR title, not a placeholder: {value!r}")
    return value


def validate_head_sha(value: Any, label: str = "head_sha", required: bool = False) -> Optional[str]:
    """Validate optional/required short-or-full lowercase git commit SHA."""
    if value is None:
        if required:
            raise ValueError(f"{label} is required for consolidated bundles")
        return None
    if not isinstance(value, str) or not _VALID_SHA_RE.fullmatch(value):
        raise ValueError(f"{label} must be a 7-40 char lowercase hex git SHA: {value!r}")
    return value


def validate_pr_entry(entry: Mapping[str, Any], index: int = 0) -> List[Dict[str, Any]]:
    """Validate a manifest PR entry dict and return BLOCK findings for malformed fields."""
    findings: List[Dict[str, Any]] = []
    scope = f"pr_entry[{index}]"
    if not isinstance(entry, Mapping):
        return [
            {
                "rule_id": "MANIFEST-INVALID-ENTRY",
                "severity": "BLOCK",
                "scope": scope,
                "message": "PR entry must be a JSON object/mapping.",
            }
        ]

    bundle_id = entry.get("bundle_id")
    if isinstance(bundle_id, str) and bundle_id.strip():
        scope = f"pr:{bundle_id}"
    else:
        findings.append(
            {
                "rule_id": "MANIFEST-INVALID-BUNDLE-ID",
                "severity": "BLOCK",
                "scope": scope,
                "message": "PR entry 'bundle_id' must be a non-empty string.",
            }
        )

    try:
        validate_pr_title(entry.get("pr_title"), label="pr_title")
    except ValueError as exc:
        findings.append(
            {
                "rule_id": "MANIFEST-INVALID-PR-TITLE",
                "severity": "BLOCK",
                "scope": scope,
                "message": str(exc),
            }
        )

    for field_name in ("branch", "base_branch"):
        try:
            validate_branch_name(entry.get(field_name), label=field_name)
        except ValueError as exc:
            findings.append(
                {
                    "rule_id": "MANIFEST-INVALID-BRANCH-NAME",
                    "severity": "BLOCK",
                    "scope": scope,
                    "message": str(exc),
                }
            )

    included = entry.get("included_branches")
    if not isinstance(included, list) or len(included) == 0:
        findings.append(
            {
                "rule_id": "MANIFEST-INVALID-BRANCH-NAME",
                "severity": "BLOCK",
                "scope": scope,
                "message": "PR entry 'included_branches' must be a non-empty list of valid branch names.",
            }
        )
    else:
        for idx_b, inc_branch in enumerate(included):
            try:
                validate_branch_name(inc_branch, label=f"included_branches[{idx_b}]")
            except ValueError as exc:
                findings.append(
                    {
                        "rule_id": "MANIFEST-INVALID-BRANCH-NAME",
                        "severity": "BLOCK",
                        "scope": scope,
                        "message": str(exc),
                    }
                )

    kind = entry.get("kind")
    try:
        validate_head_sha(
            entry.get("head_sha"),
            label="head_sha",
            required=(kind == "consolidated_bundle"),
        )
    except ValueError as exc:
        findings.append(
            {
                "rule_id": "MANIFEST-INVALID-HEAD-SHA",
                "severity": "BLOCK",
                "scope": scope,
                "message": str(exc),
            }
        )

    summary = entry.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        findings.append(
            {
                "rule_id": "MANIFEST-INVALID-SUMMARY",
                "severity": "BLOCK",
                "scope": scope,
                "message": "PR entry 'summary' must be a non-empty string.",
            }
        )

    return findings


# ---------------------------------------------------------------------------
# Safe Filesystem Helpers (Ancestor + Target O_NOFOLLOW Symlink Refusal)
# ---------------------------------------------------------------------------


def _split_safe_output_components(target_path: Path, label: str) -> Tuple[bool, Tuple[str, ...], str]:
    """Validate raw output path syntax and split into (is_abs, parent_parts, filename)."""
    raw = str(target_path)
    if not raw or not raw.strip():
        raise ValueError(f"Output path for {label} must not be empty")
    if "\x00" in raw:
        raise ValueError(f"Output path for {label} contains NUL byte")
    if raw.endswith("/") or (os.sep and raw.endswith(os.sep)):
        raise ValueError(f"Refusing directory path for {label}: {target_path}")

    parts = target_path.parts
    if not parts:
        raise ValueError(f"Output path for {label} has no path components: {target_path}")

    is_abs = target_path.is_absolute()
    rel_parts = parts[1:] if is_abs else parts
    if not rel_parts:
        raise ValueError(f"Refusing root/empty path for {label}: {target_path}")

    target_name = rel_parts[-1]
    if target_name in ("", ".", ".."):
        raise ValueError(f"Refusing directory/traversal leaf for {label}: {target_path}")

    parent_parts = rel_parts[:-1]
    return is_abs, parent_parts, target_name


def _assert_no_symlink_in_target_or_parent(target_path: Path, label: str) -> None:
    """Reject symlinks and non-regular files at ``target_path`` and ANY ancestor directory."""
    is_abs, parent_parts, target_name = _split_safe_output_components(target_path, label)
    cur = Path(target_path.anchor) if is_abs else Path(".")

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
        raise ValueError(f"Refusing symlink for {label}: {target_path}")
    if stat.S_ISDIR(lstat_res.st_mode):
        raise ValueError(f"Refusing directory path for {label}: {target_path}")
    if not stat.S_ISREG(lstat_res.st_mode):
        raise ValueError(f"Refusing non-regular file for {label}: {target_path}")


def safe_write_text(target_path: Path, content: str, label: str) -> None:
    """Safely write UTF-8 text via component-by-component ``O_DIRECTORY | O_NOFOLLOW`` walk."""
    _assert_no_symlink_in_target_or_parent(target_path, label)
    is_abs, parent_parts, target_name = _split_safe_output_components(target_path, label)

    base_dir = target_path.anchor if is_abs else "."
    open_dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    nofollow_dir_flags = open_dir_flags | getattr(os, "O_NOFOLLOW", 0)

    cur_fd = -1
    file_fd = -1
    try:
        cur_fd = os.open(base_dir, open_dir_flags)
        for part in parent_parts:
            if part in ("", "."):
                continue
            try:
                next_fd = os.open(part, nofollow_dir_flags, dir_fd=cur_fd)
            except FileNotFoundError:
                if part == "..":
                    raise ValueError(f"Invalid parent traversal for {label}: {target_path}")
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

        file_flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
        try:
            file_fd = os.open(target_name, file_flags, 0o644, dir_fd=cur_fd)
        except OSError as exc:
            raise ValueError(
                f"Refusing unsafe or symlink output path for {label} ({exc.strerror or exc}): {target_path}"
            ) from exc

        fstat_res = os.fstat(file_fd)
        if not stat.S_ISREG(fstat_res.st_mode):
            raise ValueError(f"Opened output target for {label} is not a regular file: {target_path}")

        with os.fdopen(file_fd, "w", encoding="utf-8", newline="\n") as fh:
            file_fd = -1
            fh.write(content)
    finally:
        if file_fd >= 0:
            os.close(file_fd)
        if cur_fd >= 0:
            os.close(cur_fd)


# ---------------------------------------------------------------------------
# Deterministic Digest & Manifest Builder
# ---------------------------------------------------------------------------


def canonical_json_bytes(obj: Any) -> bytes:
    """Serialize ``obj`` into canonical deterministic UTF-8 JSON bytes (forbids NaN/Infinity)."""
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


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

    base_branch = validate_branch_name(base_branch, label="base_branch")
    branch = validate_branch_name(branch, label=f"{bundle_id}.branch")
    pr_title = validate_pr_title(sup.get("pr_title"), label=f"{bundle_id}.pr_title")
    kind = str(sup["kind"])
    head_sha = validate_head_sha(
        sup.get("head_sha"),
        label=f"{bundle_id}.head_sha",
        required=(kind == "consolidated_bundle"),
    )
    included_branches = [
        validate_branch_name(b, label=f"{bundle_id}.included_branches[{idx}]")
        for idx, b in enumerate(sup["included_branches"])
    ]
    if not included_branches:
        raise ValueError(f"Empty included_branches for '{bundle_id}'")

    entry_core: Dict[str, Any] = {
        "bundle_id": bundle_id,
        "kind": kind,
        "merge_order": int(sup["merge_order"]),
        "head_sha": head_sha,
        "branch": branch,
        "base_branch": base_branch,
        "label": label,
        "pr_title": pr_title,
        "domain": domain,
        "owner_role": owner_role,
        "default_reviewer": default_reviewer,
        "priority": priority,
        "impact": impact,
        "merge_rationale": str(sup["merge_rationale"]),
        "summary": str(sup["summary"]),
        "included_branches": included_branches,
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
    seen_hits: set[Tuple[str, str, Optional[int], str]] = set()

    normalized_text = _normalize_for_security_scan(text)
    scan_variants: List[str] = [text]
    if normalized_text != text:
        scan_variants.append(normalized_text)

    def _record(rule_id: str, message: str, line: Optional[int]) -> None:
        key = (rule_id, scope, line, message)
        if key not in seen_hits:
            seen_hits.add(key)
            findings.append(
                {
                    "rule_id": rule_id,
                    "severity": "BLOCK",
                    "scope": scope,
                    "message": message,
                    "line": line,
                }
            )

    for variant in scan_variants:
        # 1. Secret scan (zero tolerance, resistant to zero-width/NFD obfuscation)
        _, secret_hits = redact_secrets(variant)
        for hit in secret_hits:
            _record(
                f"MANIFEST-SECRET-{hit['kind']}",
                f"Accidental secret pattern ({hit['kind']}) detected in {scope} and redacted.",
                hit.get("line"),
            )

        # 2. Fallback public-copy forbidden patterns (store names, exact 2027 dates, pre-order, canon drift, spoilers)
        for rule_id, pattern, reason in _FALLBACK_FORBIDDEN_PUBLIC_COPY_RULES:
            match = pattern.search(variant)
            if match:
                _record(rule_id, reason, variant.count("\n", 0, match.start()) + 1)

        # 3. Dynamic rules from canon_facts.json (when loaded)
        if isinstance(canon_facts, dict):
            release = canon_facts.get("release", {})
            for group_key in ("forbidden_store_rules", "forbidden_exact_date_rules", "forbidden_claim_rules"):
                for rule in release.get(group_key, []):
                    pat = rule.get("pattern")
                    if not pat:
                        continue
                    match = re.search(pat, variant, re.IGNORECASE)
                    if match:
                        _record(
                            f"CANON-{str(rule.get('id', group_key)).upper()}",
                            str(rule.get("reason") or "Canon v7.1 release rule violated"),
                            variant.count("\n", 0, match.start()) + 1,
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

    # 0. Fail-closed structural validation of base_branch and every PR entry (titles, branches, SHAs)
    try:
        validate_branch_name(manifest_payload.get("base_branch"), label="base_branch")
    except ValueError as exc:
        findings.append(
            {
                "rule_id": "MANIFEST-INVALID-BRANCH-NAME",
                "severity": "BLOCK",
                "scope": "manifest",
                "message": str(exc),
            }
        )

    raw_prs = manifest_payload.get("prs")
    if not isinstance(raw_prs, list) or not raw_prs:
        findings.append(
            {
                "rule_id": "MANIFEST-EMPTY-PR-LIST",
                "severity": "BLOCK",
                "scope": "manifest",
                "message": "Manifest 'prs' list must be non-empty.",
            }
        )
        prs_list: List[Any] = []
    else:
        prs_list = raw_prs
        for idx, pr_item in enumerate(prs_list):
            findings.extend(validate_pr_entry(pr_item, index=idx))

    # 1. Verify all 3 CONSOLIDATED_BUNDLE_GATES branches + standalone ops branch are present
    present_branches = {
        pr["branch"]
        for pr in prs_list
        if isinstance(pr, Mapping) and isinstance(pr.get("branch"), str)
    }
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
    normalized_markdown = _normalize_for_security_scan(full_markdown)
    if not _KORA_PARTNER_RE.search(normalized_markdown):
        findings.append(
            {
                "rule_id": "MANIFEST-MISSING-KORA-PARTNER",
                "severity": "BLOCK",
                "scope": "markdown",
                "message": "PR descriptions must explicitly affirm Kora Vega as Mileo Chen's partner / pareja.",
            }
        )
    if "2027" not in normalized_markdown:
        findings.append(
            {
                "rule_id": "MANIFEST-MISSING-2027-WINDOW",
                "severity": "BLOCK",
                "scope": "markdown",
                "message": "PR descriptions must explicitly state the '2027' release window.",
            }
        )

    # 4. Domain-specific preflight checks via peer_qa_relay.py (on both raw & Unicode-normalized copy)
    def _variants(section_text: str) -> List[str]:
        norm = _normalize_for_security_scan(section_text)
        return [section_text] if norm == section_text else [section_text, norm]

    site_md = pr_sections.get("goalworld-site", "")
    if site_md:
        for variant in _variants(site_md):
            for f in run_literary_canon_preflight(variant, {"spoilers_allowed": False}, canon_facts):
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
        for variant in _variants(film_md):
            for f in run_film_preflight(variant, {}, canon_facts, require_made_with_ai=True):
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
        for variant in _variants(gc_md):
            for f in run_goalchain_preflight(variant, canon_facts):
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


def _format_head_sha_badge(pr: Mapping[str, Any]) -> str:
    head_sha = pr.get("head_sha")
    if isinstance(head_sha, str) and head_sha:
        return f"`{head_sha}`"
    return "`HEAD (schema 1.2.0)`"


def _render_single_pr_section(pr: Dict[str, Any], total_prs: int) -> str:
    kind_badge = (
        "Consolidated PR Bundle"
        if pr["kind"] == "consolidated_bundle"
        else "Standalone Ops Branch"
    )
    head_sha_badge = _format_head_sha_badge(pr)
    lines: List[str] = [
        f"## PR #{pr['merge_order']} — `{pr['branch']}` ({kind_badge})",
        "",
        f"**Copy-Paste GitHub PR Title:** `{pr['pr_title']}`",
        "",
        (
            f"**Head -> Base:** `{pr['branch']}` ({head_sha_badge}) -> `{pr['base_branch']}` · "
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
        "| Order | Branch | Verified Head | Kind | Domain | Required Strict Gates | Exact Tests | Owner -> Peer |",
        "|---:|---|---|---|---|---:|---:|---|",
    ]

    for pr in prs:
        kind_label = "Consolidated Bundle" if pr["kind"] == "consolidated_bundle" else "Standalone Ops"
        lines.append(
            f"| {pr['merge_order']} | `{pr['branch']}` | {_format_head_sha_badge(pr)} | {kind_label} | `{pr['domain']}` | "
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
    try:
        datetime.date.fromisoformat(args.date)
    except ValueError:
        sys.stderr.write("[pr_bundle_manifest] ERROR: --date is not a valid calendar date\n")
        return 2

    if not re.fullmatch(r"[A-Za-z0-9._-]+", args.wave):
        sys.stderr.write("[pr_bundle_manifest] ERROR: --wave contains invalid characters\n")
        return 2

    try:
        validate_branch_name(args.base, label="--base")
    except ValueError as exc:
        sys.stderr.write(redact_text_only(f"[pr_bundle_manifest] ERROR: {exc}\n"))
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
