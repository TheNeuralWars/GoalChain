# Fractured Code & GoalWorld — Launch Readiness Gate (`2026-12-22`)

**Branch:** `feat/agy-launch-readiness-gate-20261222`
**Scope:** Zero-dependency pre-deploy launch readiness CLI and regression suite for `goalworld_site/` (Canon v7.1).
**CLI:** `goalworld_site/tools/launch_readiness_gate.py`
**Tests:** `goalworld_site/tools/tests/test_launch_readiness_gate.py`

---

## Overview

`launch_readiness_gate.py` unifies every launch-blocking verification invariant for *The Neural Wars: Fractured Code* and `goalworld_site/` into a single Python 3 standard-library command (zero external dependencies, zero network calls, zero external archive binaries). It executes seven structured gates over the built `goalworld_site/dist/` artifact and outputs either a human-readable scorecard or machine-readable JSON for CI/release gates.

---

## The 7 Launch Gates

| # | Gate ID | What It Validates |
|---|---|---|
| 1 | `build` | Optional fresh site build (`--build` invokes `node goalworld_site/build.mjs`), verifies built HTML files exist in `dist/`, and confirms zero unresolved `{{PLACEHOLDER}}` template tokens across all built pages. |
| 2 | `site_health` | Executes `goalworld_site/tools/site_health_audit.py --strict --format json` across all canonical and mirror pages: SEO metadata, accessibility & ARIA hygiene, Canon v7.1 & brand separation, waitlist funnel wiring, internal refs/anchors, preload targets, image weight budget (<= 1.5 MB), and `data/universe-canon.json` schema/integrity. |
| 3 | `links` | Executes `goalworld_site/tools/check_links.py` across `dist/` to verify every internal `href`/`src` and `#fragment` anchor resolves cleanly. |
| 4 | `banned_strings` | Executes `goalworld_site/tools/check_banned_strings.py --strict --json`. Enforces zero blocking violations across the entire site AND escalates any `warn`-level hit on reader surfaces (`book.html`, `book/index.html`, `universe.html`, `universe/index.html`) to a blocking error. Non-reader hub advisories (e.g., football/hub mentions on `index.html`, `faq.html`, `live.html`, `roadmap.html`) are reported transparently without failing `--strict` per `check_banned_strings.py` semantics. |
| 5 | `seo_structured_data` | Pure-Python structured-data & crawler verifier: parses every `<script type="application/ld+json">` block and requires valid `schema.org` `@context` and `@type` (root or every `@graph` node), enforces page-specific schema (`WebPage`, `WebSite`+`Organization` on `index.html`, `Book` by Nico Pez v7.1 on `book.html`, `BookSeries` on `universe.html`, `FAQPage` on `faq.html`, zero JSON-LD on `404.html`), verifies 1:1 `sitemap.xml` URL parity against built canonical pages (no broken URLs, wrong origins, duplicates, or `404.html`), and checks `robots.txt` (non-empty, `User-agent`, `Sitemap`, no `Disallow: /`) and `llms.txt` (exists, non-empty). |
| 6 | `press_kit_zip` | Pure-Python `zipfile` verifier (auto-discovers `dist/press-kit.zip`, `dist/assets/img/press/press-kit.zip`, `dist/press/press-kit.zip`, or any `.zip` linked by `press.html`; override via `--press-zip`). Validates non-empty file size, full ZIP CRC integrity (`testzip() is None`), zero path-traversal (`..`, absolute/drive paths, NUL bytes) or Unix symlink entries, 100 MB safety ceiling, non-zero member sizes, required brand logo + cover/key-art/fact-sheet contents, and scans every text-like archive file (`.svg`, `.txt`, `.md`, `.json`, `.html`, etc.) for zero banned claims, Canon v7.1 errors, or crypto/GoalChain/Solana leaks. |
| 7 | `kit_book_funnel` | Deep verifier for Kit Free form `10366763` and Canon v7.1 book-funnel invariants across `book.html`, `universe.html`, extensionless mirrors (`book/index.html`, `universe/index.html`), and `assets/js/site.js`. Confirms exact form endpoint `https://app.kit.com/forms/10366763/subscriptions` (`action`, `data-kit-endpoint`, `method="post"`, `data-sv-form="10366763"`), `email_address` + `arc_interest` + submit controls, double opt-in confirmation copy in HTML and JS, Kit attribution fields (`source`, `funnel`, `lang`, `arc_interest`), mirror parity, zero Book 1 ending spoilers on `/universe`, and strict Canon v7.1 copy (`15 chapters + epilogue`, Kora Vega = partner not sister, `$0.99` launch week / `$3.99` regular pricing with zero pricing drift, `2027` only, `Made with AI` disclosure, zero GoalChain/Solana/crypto/unverified store leaks). |

---

## CLI Usage & Exit Codes

```bash
# Validate existing built dist/ in strict mode (recommended pre-deploy check)
python3 goalworld_site/tools/launch_readiness_gate.py --strict

# Rebuild site fresh with node goalworld_site/build.mjs, then run all 7 gates strictly
python3 goalworld_site/tools/launch_readiness_gate.py --build --strict

# Emit machine-readable JSON report (for CI pipelines or automated release reviewers)
python3 goalworld_site/tools/launch_readiness_gate.py --strict --json

# Audit a custom build output directory or explicit press-kit archive
python3 goalworld_site/tools/launch_readiness_gate.py /path/to/dist --strict --press-zip /path/to/press-kit.zip
```

| Exit Code | Meaning |
|---|---|
| `0` | **PASS** — 0 errors (and 0 warnings when `--strict` is passed). |
| `1` | **FAIL** — 1+ errors in any gate (or 1+ warnings under `--strict`). |
| `2` | **Usage / Path Error** — invalid CLI arguments, nonexistent/non-directory `dist_dir`, empty `dist_dir` with no HTML files, or missing `--press-zip` path. |

---

## Verification Results (`2026-12-22`)

### 1. Fresh Site Build
```bash
node goalworld_site/build.mjs
```
- **Result:** PASS (`14` canonical pages / `26` HTML files including extensionless mirrors, `sitemap.xml` with `13` URLs, `press-kit.zip` `767 KB`, `0` banned-claim violations across `34` output files).

### 2. Unified Launch Readiness Gate (`--strict`)
```bash
python3 goalworld_site/tools/launch_readiness_gate.py --strict
```
- **Verdict:** `PASS (7/7 gates passed, 0 errors, 0 warnings)` (~`755 ms`)
  1. `build`: `PASS` — `mode=preflight`, `26` HTML files, `0` unresolved placeholders (`--build --strict` also verified `build_exit=0`)
  2. `site_health`: `PASS` — `26` pages (`14` canonical, `12` mirrors), `55` images, `0` errors, `0` warnings
  3. `links`: `PASS` — `26` pages, `1187` internal links checked, `0` broken
  4. `banned_strings`: `PASS` — `26` files, `0` block, `0` reader-surface warnings (`9` non-blocking hub advisories)
  5. `seo_structured_data`: `PASS` — `27` valid JSON-LD blocks across `26` pages, `sitemap=13/13` canonical URLs, `robots.txt=1320B`, `llms.txt=2232B`
  6. `press_kit_zip`: `PASS` — `1` archive (`assets/img/press/press-kit.zip`), `5` files (`768.9 KB` uncompressed), `5` media assets, `1` text file scanned (`goalworld-logo.svg`), `0` traversal/symlink/leak findings
  7. `kit_book_funnel`: `PASS` — Kit `10366763=OK`, `double-opt-in=OK`, `pricing($0.99/$3.99)=OK`, `0` errors

### 3. Full Automated Test Suite (`unittest`)
```bash
python3 -m unittest discover -s goalworld_site/tools/tests -v
```
- **Result:** `Ran 42 tests — OK` (`0` failures, `0` errors, `0` warnings)
  - `test_book_funnel.py`: 8 tests
  - `test_check_banned_strings.py`: 9 tests
  - `test_universe_and_health.py`: 13 tests
  - `test_launch_readiness_gate.py`: 12 tests (2 positive end-to-end tests on real `dist/` + 9 negative regression suites covering malformed JSON-LD, broken sitemap/crawler files, corrupted/empty/traversal/crypto-leaking `press-kit.zip`, tampered Kit 10366763 & double opt-in, Canon v7.1 & crypto leaks on `book.html`/`universe.html`, unresolved placeholders/broken links/banned strings, strict vs standard warning handling + 1 CLI exit-code-2 suite)

---

## Adversarial Peer Review & Hardening (`2026-12-22`)

**Status:** `REVIEW: approved`
**Verdict:** `PASS` (after hardening fixes and regression verification)
**Audited files:** `goalworld_site/tools/launch_readiness_gate.py`, `goalworld_site/tools/tests/test_launch_readiness_gate.py`

### Findings & Fixes

| # | Sev | Gate / Surface | Adversarial Finding | Hardening Fix Implemented |
|---|---|---|---|---|
| 1 | **P0** | Gate 6 (`press_kit_zip`) | Upfront `zf.testzip()` decompressed every archive member before enforcing size/ratio ceilings, exposing the gate to ZIP bombs (high compression ratio, forged `file_size`, excessive entry count), and skipped directory entries during traversal/symlink audits. | Replaced upfront `testzip()` with pre-decompression guards (`MAX_ZIP_ENTRIES = 500`, `MAX_ZIP_COMPRESSION_RATIO = 100.0` on files `> 1 MB`, `MAX_ZIP_NESTING_DEPTH = 8`), full pre-audit of all entries (including directories) for traversal/backslash/symlink/Unix special files (FIFO/CHR/BLK/SOCK) and case-colliding duplicate members, plus bounded chunked streaming (`_read_zip_member_bounded` with `zf.open(info, "r")`) enforcing `MAX_ZIP_UNCOMPRESSED_BYTES`, CRC integrity (`press-zip-corrupt-crc`), and actual-vs-header size parity (`press-zip-size-mismatch`). |
| 2 | **P1** | Gate 6 (`press_kit_zip`) | Media verification trusted file extensions alone (allowing fake/empty `.png`/`.jpg`/`.svg`/`.pdf` files to satisfy logo/media checks), and text leak scanning missed UTF-16 BOM payloads, extensionless BOM files, and whitespace-only text entries. | Added `_validate_image_bytes` magic-header checks (PNG, JPEG, WebP, GIF, AVIF, SVG `<svg>`) and `%PDF-` header validation (`press-zip-invalid-media`); added `_decode_text_bytes` UTF-16/UTF-8 BOM decoding, BOM-aware `_is_text_zip_member` up to `5 MB` (stripping trailing dots/spaces), empty/whitespace text rejection (`press-zip-empty-text-entry`), and expanded `_discover_press_zips` for relative and same-origin `press.html` links. |
| 3 | **P1** | Gate 7 (`kit_book_funnel`) | Kit form `10366763` validation only checked attribute presence on the first matched form and defaulted `js_optin_ok = True` when `assets/js/site.js` was missing; hidden/disabled forms, controls, or CTAs and missing extensionless mirrors could slip through. | Upgraded `StructuredHtmlInspector` with HTML5 first-attribute-wins parsing (`_first_attrs`) and ancestor stack tracking for `hidden`, `inert`, `aria-hidden="true"`, inline CSS `display:none`/`visibility:hidden`/`opacity:0`, and `<fieldset disabled>`. Gate 7 now validates every Kit form instance, enforces `data-waitlist-form`, diagnoses wrong HTTP method (`funnel-kit-wrong-method`), verifies visible/enabled `email_address`, `arc_interest`, and submit controls, fails closed when `assets/js/site.js`, `book/index.html`, or `universe/index.html` is missing, and requires a visible waitlist CTA on `universe.html`. |
| 4 | **P1** | Gate 5 (`seo_structured_data`) | `@context` validation used a substring `"schema.org"` match (bypassable via `https://evil.example/schema.org`), `@graph` validation was shallow (1 level), malformed/unclosed JSON-LD `<script>` tags could be silently ignored, `sitemap.xml` accepted non-HTTPS/query/misstructured `<loc>` elements, and `robots.txt` regexes matched commented-out directives. | Added strict URI parser `_is_valid_schema_org_uri` and recursive `_validate_jsonld_block` (nested `@graph` & embedded entity `@context`/`@type` up to depth 16); added raw-vs-parsed JSON-LD `<script>` tag and unclosed-tag guards (`seo-jsonld-malformed-script-tag`, `seo-jsonld-unclosed-script`) plus duplicate canonical detection (`seo-duplicate-canonical`); tightened `sitemap.xml` namespace, `<url><loc>` structure, HTTPS-only, dot/query/fragment, and normalized duplicate checks; parsed `robots.txt` line-by-line stripping `#` comments and validating `Sitemap:` origin and `Disallow: /*` blocking. |
| 5 | **P2** | Gates 1–4 (`build`, `site_health`, `links`, `banned_strings`) | Empty built HTML files passed Gate 1, and subprocess gates could silently pass on empty/malformed/zero-page exit-0 output or lump timeouts into generic OS errors. | Added `build-empty-html` check in Gate 1, explicit `SUBPROCESS_TIMEOUT_SECS = 120` timeout findings (`*-timeout`), strict JSON schema & empty-output/zero-scan/count-mismatch fail-closed guards across Gates 2–4 (`health-empty-output`, `health-json-schema-error`, `health-zero-pages`, `link-output-malformed`, `banned-empty-output`, `banned-json-schema-error`, `banned-empty-scan`, `banned-count-mismatch`). |

### Post-Hardening Verification

- `python3 -m py_compile goalworld_site/tools/launch_readiness_gate.py goalworld_site/tools/tests/test_launch_readiness_gate.py` — **PASS**
- `node goalworld_site/build.mjs` — **PASS** (`14` canonical pages / `26` HTML files, `sitemap.xml` `13` URLs, `press-kit.zip` `767 KB`, `0` banned-claim violations across `34` output files)
- `python3 goalworld_site/tools/launch_readiness_gate.py --strict` — **PASS** (`VERDICT: PASS (7/7 gates passed, 0 errors, 0 warnings)`, `803 ms`)
- `python3 -m unittest discover -s goalworld_site/tools/tests -v` — **PASS** (`Ran 47 tests in 12.584s — OK`, `0` failures, `0` errors, `0` warnings):
  - `test_book_funnel.py`: **8** tests
  - `test_check_banned_strings.py`: **9** tests
  - `test_universe_and_health.py`: **13** tests
  - `test_launch_readiness_gate.py`: **17** tests (`12` baseline tests + `5` new adversarial hardening regression test suites covering JSON-LD/script-tag spoofing, sitemap/robots hardening, ZIP bombs/CRC/magic-bytes/UTF-16/structure, Kit form visibility/disabled/method/missing-asset guards, and Gate 1–4 fail-closed/timeout handling)

`REVIEW: approved`
