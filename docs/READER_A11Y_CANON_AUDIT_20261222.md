# Fractured Code Reader Accessibility, Typography & Canon v7.1 Audit CLI

- **Date:** 2026-12-22
- **Branch:** `feat/agy-reader-accessibility-canon-audit-20261222`
- **Base Commit:** `a468ea80` (Front 1 interactive reader hardening)
- **Tool:** `goalworld_site/tools/reader_a11y_canon_audit.py` (offline, zero-dependency Python 3 stdlib)
- **Tests:** `goalworld_site/tools/tests/test_reader_a11y_canon_audit.py`
- **Status:** `REVIEW: approved`

---

## Audit Coverage (4 Pillars)

1. **Reader Controls & Accessibility (WCAG 2.1 / ARIA)**
   - Verifies `<html lang>`, `<title>`, zoom-safe `<meta name="viewport">`, single `<h1>`, skip-link + valid `#main` target, semantic landmarks (`<header>`, `<nav>` with distinct `aria-label` when multiple, single `<main>`, `<footer>`), zero duplicate IDs, zero positive `tabindex`, valid `aria-controls`/`aria-labelledby`/`aria-describedby` references, image `alt` attributes, and accessible names for all buttons and form inputs.
   - Verifies `[data-reader-controls]` region label & group labels, keyboard-focusable S/M/L font-size buttons with descriptive `aria-label` and `aria-pressed`, Obsidian/Amber Terminal/Paper Sepia theme toggles with `aria-pressed`, line-height toggle, matching `[data-reader-surface]` defaults, sticky `role="progressbar"` (`aria-valuemin/max/now` + target ID), Dossier ARIA tablist wiring, and `reader-ui.js` live-region / `prefers-reduced-motion` / arrow-key / `localStorage` guards.

2. **Typography & Mobile Resilience**
   - Enforces safe long-form reading bounds parsed directly from `dist/assets/css/site.css`:
     - Body `line-height`: `1.65` (`>= 1.5`)
     - Reader standard `--r-line-height`: `1.8` (`[1.5, 2.2]`)
     - Reader relaxed `--r-line-height`: `2.12` (`[1.8, 2.5]`, `> standard`)
     - Reader font sizes: `sm=0.98rem`, `md=1.12rem`, `lg=1.28rem` (monotonic, `sm >= 0.875rem`, `md >= 1.0rem`, `lg <= 2.0rem`)
     - Reader prose measure: `66.0ch` (`[45ch, 80ch]`)
   - Enforces `@media (prefers-reduced-motion: reduce)` animation/transition suppression, global `:focus-visible` + theme-aware `.reader-surface :focus-visible` outlines, `@media (max-width: <=480px)` responsive rules, `>=44px` mobile touch targets, `overflow-x` guards, sticky `scroll-margin-top` clearance, and `.reading-progress` styling.

3. **WCAG 2.1 Contrast Math (Stdlib RGB Relative Luminance + Alpha Compositing)**
   - Parses `:root`, `.reader-surface`, and every `.reader-surface[data-theme="*"]` block with `var(--token)` resolution and Porter-Duff `source-over` RGBA compositing.
   - Enforces WCAG AA (`>= 4.5:1`) on all foreground/background token pairs, reports WCAG AAA (`>= 7.0:1`), enforces `color-scheme: light` on light themes, and enforces WCAG AAA (`>= 7.0:1`) on primary reading body prose in `--strict` mode.

4. **Canon v7.1 & Kit Form `10366763` Integrity**
   - Verifies Kit Free waitlist form `10366763` (`data-sv-form="10366763"`, `action` and `data-kit-endpoint` set to `https://app.kit.com/forms/10366763/subscriptions`, `POST`, `email_address` input, `arc_interest` checkbox, submit button, and `role="status"` live region) on both `book.html` and `reader.html`.
   - Enforces strict Canon v7.1: `15 chapters + epilogue`, Kora Vega = `partner` (never `sister`), `$0.99` launch week / `$3.99` regular, `2027` only (blocks exact 2027 launch dates), `Neo-Citania` (blocks `Neo-Veridia`), honest `Made with AI` disclosure (blocks AI voices/TTS), zero marketplace/pre-order terms, and zero GoalChain/Solana/crypto/web3/wallet leaks across HTML, loaded JS, and `site.webmanifest`.

---

## Verified WCAG 2.1 Contrast Table (`dist/assets/css/site.css`)

| Theme | Pair | Foreground | Background | Ratio | WCAG Level |
| :--- | :--- | :--- | :--- | ---: | :--- |
| `root` | `body_ink` (primary) | `#f4f4f6` | `#0a0b0e` | `17.92:1` | **AAA** |
| `root` | `muted_text` | `#bdbec2` | `#0a0b0e` | `10.58:1` | **AAA** |
| `root` | `faint_text` | `#88898d` | `#0a0b0e` | `5.64:1` | **AA** |
| `root` | `accent_amber` | `#e5a93c` | `#0a0b0e` | `9.44:1` | **AAA** |
| `root` | `accent_cyan` | `#7fb2ff` | `#0a0b0e` | `9.10:1` | **AAA** |
| `root` | `accent_purple` | `#b8acff` | `#0a0b0e` | `9.73:1` | **AAA** |
| `obsidian` | `prose_ink` (primary) | `#e6e6e9` | `#0f1117` | `15.24:1` | **AAA** |
| `obsidian` | `muted_text` | `#b1b1b7` | `#0f1117` | `8.90:1` | **AAA** |
| `obsidian` | `accent_link` | `#e5a93c` | `#0f1117` | `9.08:1` | **AAA** |
| `obsidian` | `inline_code` | `#86efac` | `#162924` | `10.85:1` | **AAA** |
| `terminal` | `prose_ink` (primary) | `#f6cf83` | `#0a0804` | `13.50:1` | **AAA** |
| `terminal` | `muted_text` | `#bd9f65` | `#0a0804` | `7.94:1` | **AAA** |
| `terminal` | `accent_link` | `#fbbf24` | `#0a0804` | `11.99:1` | **AAA** |
| `terminal` | `inline_code` | `#fde68a` | `#2c2208` | `12.64:1` | **AAA** |
| `sepia` | `prose_ink` (primary) | `#1f1912` | `#f3ead8` | `14.57:1` | **AAA** |
| `sepia` | `muted_text` | `#534636` | `#f3ead8` | `7.65:1` | **AAA** |
| `sepia` | `accent_link` | `#8a4b08` | `#f3ead8` | `5.69:1` | **AA** |
| `sepia` | `inline_code` | `#14532d` | `#dddcc8` | `6.57:1` | **AA** |

Summary: **18/18 WCAG AA (`>= 4.5:1`)**, **15/18 WCAG AAA (`>= 7.0:1`)**, **4/4 primary body/prose pairs WCAG AAA**.

---

## CLI Usage & Exit Codes

```bash
# Default target (goalworld_site/dist), strict mode (recommended for CI)
python3 goalworld_site/tools/reader_a11y_canon_audit.py --strict

# Custom dist directory + machine-readable JSON output
python3 goalworld_site/tools/reader_a11y_canon_audit.py /path/to/dist --strict --json
```

| Exit Code | Meaning |
| :---: | :--- |
| `0` | Pass (0 errors; and 0 warnings when `--strict` is set) |
| `1` | Audit failure (one or more errors, or any warning in `--strict` mode) |
| `2` | Usage error or missing target `dist/` / required reader entry files |

---

## Verification Evidence

- `node goalworld_site/build.mjs`: **PASS** (`15 pages built`, `0 banned-claims violations`, `0 brand-separation leaks`)
- `python3 goalworld_site/tools/reader_a11y_canon_audit.py --strict`: **PASS** (`exit 0`, `0 errors`, `0 warnings`, `18/18 AA`, `15/18 AAA`, pages `book.html`, `reader.html`, `dossier.html`, `press.html`)
- `python3 -m unittest discover -s goalworld_site/tools/tests -v`: **PASS** (`46/46` tests green in `2.65s`):
  - `test_reader_a11y_canon_audit.py`: **16/16** (`TestWcagContrastMath`: 3, `TestReaderA11yCanonAudit`: 13)
  - `test_reader_experience.py`: **13/13**
  - `test_book_funnel.py`: **8/8**
  - `test_check_banned_strings.py`: **9/9**

---

## Adversarial Peer Review & Hardening

Hardened `goalworld_site/tools/reader_a11y_canon_audit.py` (`+490/-92` lines) and added 5 targeted regression tests in `goalworld_site/tools/tests/test_reader_a11y_canon_audit.py`.

### Findings & Fixes
1. **CSS Color Parser Gaps (`P1`):** `parse_css_color()` previously lacked `hsl()`/`hsla()`, failed on trailing `!important`, and accepted malformed mixed CSS Color 3/4 separators or non-finite values.
   - **Fix:** Added CSS Color 3/4 `hsl()`/`hsla()` parsing (`deg`/`rad`/`grad`/`turn`), strict comma vs. space/slash argument validation (`_split_func_color_args`, `_parse_alpha_token`), `!important` stripping (`_strip_important`), and `math.isfinite` bounds checks across color and numeric CSS parsers.
2. **CSS Lexer & Nested `var()` Bugs (`P1`):** Regex comment stripping could corrupt `/*` inside quoted strings and leave unclosed EOF comments; naive `split(";")` broke data-URI `url(...)` declarations; non-nested `var()` regex failed on functional fallbacks like `rgba(...)` and could recurse on cyclic variables.
   - **Fix:** Replaced with quote-aware `strip_css_comments()`, quote/paren-aware `_split_css_statements()`, and balanced-paren `resolve_css_var()` with cycle detection (`visited`) and word-boundary matching.
3. **HTML Parser & Accessible-Name False Passes/Positives (`P1`):** Inert `<template>`/`<noscript>` subtrees polluted visible text and IDs; `aria-hidden="true"` icon glyphs inside buttons counted as accessible names; empty wrapping `<label><input></label>` returned a hardcoded `"wrapped-label"` string; `hidden`/`inert`/`aria-hidden` ancestors were not excluded from keyboard focusability; unclosed EOF tags were not finalized.
   - **Fix:** Ignored `<template>`/`<noscript>` subtrees (`INERT_DOM_TAGS`); tracked `hidden`/`inert`/`aria-hidden` subtree state (`is_hidden_tree`, `is_aria_hidden_tree`, `acc_text`, `is_keyboard_focusable`); propagated non-decorative `<img alt>` into `acc_text`; computed real text for wrapping `<label>` elements; enforced first-ID-wins `aria-labelledby` resolution and added `allow_content=False`; added `PageAuditParser.close()` finalization, `twitter:title`/`og:image:alt` scanning, and `application/ld+json` capture (`jsonld_texts`).
4. **Canon v7.1 & Brand-Separation Pattern Gaps (`P2`):** Negated partner copy (e.g., *"Kora Vega is not his partner"*) could false-pass `KORA_PARTNER_RX`; exact 2027 dates (`Q1 2027`, `Feb 2027`, `08.02.2027`), Unicode-dash `Neo–Veridia`, expanded bookstore/launch-claim terms (`Audible`, `Google Play Books`, `Bookshop.org`, `Available now`, `pre-ordering`), and expanded Web3 terms (`on-chain`, `cryptocurrency`, `smart contracts`, `airdrop`, `staking`, `memecoin`) were uncovered.
   - **Fix:** Hardened `KORA_PARTNER_RX`, `KORA_SISTER_RX`, `EXACT_DATE_2027_PATTERNS`, `NEO_VERIDIA_RX`, `STORE_FORBIDDEN_PATTERNS`, and `BRAND_FORBIDDEN_PATTERNS` (plus added reusable Canon/Kit regex primitives for future check wiring).

### Post-Hardening Verification
- `python3 goalworld_site/tools/reader_a11y_canon_audit.py --strict`: **PASS** (`exit 0`, `0 errors`, `0 warnings`, `18/18 AA`, `15/18 AAA`)
- `python3 -m unittest discover -s goalworld_site/tools/tests -v`: **PASS** (`51/51` tests green in `4.29s`):
  - `test_reader_a11y_canon_audit.py`: **21/21** (`TestWcagContrastMath`: 5, `TestReaderA11yCanonAudit`: 16)
  - `test_reader_experience.py`: **13/13**
  - `test_book_funnel.py`: **8/8**
  - `test_check_banned_strings.py`: **9/9**

---

`REVIEW: approved`
