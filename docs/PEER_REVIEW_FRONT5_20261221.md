# Adversarial Peer Review & Hardening Report — Front 5 (`/universe` Atlas & Site Health Audit)

- **Branch:** `feat/agy-universe-interactive-20261221`
- **Base Commit Reviewed:** `4f7b35f1` (`feat(site): add interactive /universe atlas, SVG connection map & site health audit CLI`)
- **Date:** 2026-12-22
- **Scope:** Interactive `/universe` Timeline & Lore Atlas, SVG Connection Map, `build.mjs` prerender/JSON embedding, `universe-canon.json`, `site.css`, `site_health_audit.py`, and regression test suite (`goalworld_site/tools/tests/test_universe_and_health.py`).
- **Constraints Observed:** Branch-only (no `main` modifications, no deploy, no secrets accessed, zero spend, zero deletions, no git commit performed).
- **Verdict:** **PASS** — `REVIEW: approved`

---

## 1. Executive Summary

An adversarial peer review of commit `4f7b35f1` uncovered **12 concrete security, accessibility (WCAG 2.1 AA / ARIA), responsive mobile UX, Canon v7.1 enforcement, and static-audit blind spots** across six files. Every finding has been remediated in place, the static site has been rebuilt cleanly (`node goalworld_site/build.mjs`), new regression tests covering all hardening fixes have been added to `goalworld_site/tools/tests/test_universe_and_health.py`, and the full verification suite passes with **30/30 tests green** and **0 errors / 0 warnings** under `site_health_audit.py --strict`.

---

## 2. Adversarial Findings & Fixes Applied

| # | Severity | Location | Finding | Fix Applied |
|---|---|---|---|---|
| 1 | **P1** | `goalworld_site/src/assets/js/universe-atlas.js:46-119` | **DOM/CSS/SVG injection surface on runtime JSON hydration:** Runtime-fetched `/data/universe-canon.json` fields (`accent`, `palette`, `image`, `x`/`y`, `viewBox`, `emphasis`, `kind`, `id`) were interpolated into `style="..."`, `<img src="...">`, SVG `transform`/`d`/`viewBox`, class names, and `querySelector` strings without domain validation. | Added strict sanitizers (`safeColor`, `safeAssetUrl`, `safeNum`, `safeViewBox`, `safeToken`, `safeSlug`), replaced selector interpolation with `findByDataAttr`, validated live-fetch `map.nodes` schema, and wrapped `decodeURIComponent` in `applyHash()` in `try/catch`. |
| 2 | **P1** | `goalworld_site/build.mjs:98-105,218` | **Incomplete `<script>` JSON escaping:** `JSON.stringify(...).replace(/</g, "\\u003c")` did not escape `>`, `&`, U+2028, or U+2029 in `#universe-canon-bootstrap` and `application/ld+json` blocks. | Added `safeJsonForScript(obj)` escaping `<`, `>`, `&`, `\u2028`, and `\u2029` across both bootstrap JSON and JSON-LD emitters. |
| 3 | **P1** | `goalworld_site/src/assets/js/universe-atlas.js:206-254` | **ARIA `role="img"` hid interactive SVG nodes from assistive tech:** `<svg role="img">` treats descendant elements as presentational, suppressing `role="button"` map nodes; all nodes carried `tabindex="0"` and a `focusin` handler caused focus-stealing re-renders while tabbing. | Changed `<svg>` to `role="group"`, implemented roving `tabindex` (`"0"` on active node, `"-1"` on inactive nodes) with `Arrow`/`Home`/`End`/`Enter`/`Space` navigation, removed the `focusin` re-render trap, added `.atlas-node-focus` visible focus ring, and restored focus safely after re-renders. |
| 4 | **P1** | `goalworld_site/src/pages/universe.html:57-63` | **Verbose screen-reader announcements & dossier focus management:** Placing `aria-live="polite"` on the entire `<aside data-map-dossier>` caused assistive tech to read the full dossier HTML on every map interaction. | Removed `aria-live` from `<aside data-map-dossier>`, added `tabindex="-1"` for programmatic focus when navigating from dossier links, and added a dedicated visually-hidden live status region (`<p class="vh" role="status" aria-live="polite" data-map-live>`). |
| 5 | **P1** | `goalworld_site/src/assets/js/universe-atlas.js:449,820-832` & `goalworld_site/src/assets/css/site.css:616-618` | **Keyboard focus could enter collapsed `.expand-panel` cards:** Collapsed timeline dossiers remained focusable in the DOM tab order while visually hidden at `grid-template-rows: 0fr`. | Emitted `aria-hidden="true" inert` on collapsed timeline panels, synchronized both attribute/property on toggle, and added `visibility: hidden` / `visibility: visible` transitions on `.expand-panel > div`. |
| 6 | **P1** | `goalworld_site/tools/site_health_audit.py:258,233-244,376-412` | **Audit parser blind spots:** `<svg><title>` leaked into document `<head><title>` checks; interactive SVG children inside `role="img"` went undetected; duplicate DOM `id`s, unlabeled `<input>` controls, and `aria-hidden="true"` icon-only buttons were not caught; Kit form check missed `method="post"`, `data-sv-form="10366763"`, and submit control verification. | Scoped `<title>` capture to `<head>` outside `<svg>`, tracked `VOID_TAGS` and `_aria_hidden_stack`, added `a11y-svg-interactive-in-img`, `a11y-duplicate-id`, `a11y-unlabeled-input`, and strengthened `audit_funnel` for Kit form `10366763` (`method="post"`, `data-sv-form`, email input, and submit control). |
| 7 | **P1** | `goalworld_site/tools/site_health_audit.py:70-149,690-727,891-1028` | **Incomplete Canon v7.1 & brand-separation coverage in audit CLI:** Audit missed several crypto terms (`NFT`, `on-chain`, `staking`, `airdrop`, `DeFi`, `tokenomics`), Canon v7.1 drift checks (stale 2025/2026 release years, chapter-count drift, non-$0.99/$3.99 pricing, missing Kora partner / chapter count / 2027), and schema/color/URL/coordinate validation on `data/universe-canon.json`. | Added expanded `BRAND_LEAK_RULES`, `CANON_V71_DRIFT_RULES`, required Canon v7.1 presence assertions on reader surfaces, and comprehensive `audit_universe_data_file()` schema, hex color, safe asset path, finite coordinate, and referential integrity checks. |
| 8 | **P1** | `goalworld_site/tools/site_health_audit.py:786-850,866-876,1031-1064` | **No internal link, anchor, mirror relative-path, or path-traversal check inside `site_health_audit.py`:** Broken links, missing `#fragment` anchors, broken mirror-page relative paths, path traversal (`/../`), broken image symlinks, and non-directory CLI targets were outside the health audit CLI. | Added two-pass HTML parsing and Dimension 5 (`audit_links`) covering `href`/`src`/`srcset`/`poster`/preload resolution, mirror-page relative paths, same-page & cross-page `#anchor` checks, path-traversal guards, `asset-unreadable` symlink handling, and clean exit code `2` on non-directory targets. |
| 9 | **P2** | `goalworld_site/src/assets/css/site.css:1224-2135` | **Mobile overflow, small touch targets & reduced-motion gaps:** Narrow mobile screens compressed the 960px SVG map unreadably, several interactive chips sat below 44px touch target height, long canon IDs/flex items lacked `min-width: 0` / wrapping, and `prefers-reduced-motion` left transitions and pulse animation running. | Added horizontal touch-scroll container on `<=640px` (with JS `centerSelectedNodeInStage()`), 2-column mobile spoiler toggle and `min-height: 44px` mobile touch targets, `min-width: 0` / `overflow-wrap` guards across cards/grid columns, and full `@media (prefers-reduced-motion: reduce)` + JS `scrollBehavior()` support. |
| 10 | **P2** | `goalworld_site/src/assets/css/site.css:1252,1281,1319,1737` & `goalworld_site/src/data/universe-canon.json:91` | **WCAG AA contrast shortfalls on dark surfaces:** Deep Lore active button gradient (`#8b7cf6 -> #4b0082` with `#f4f4f6`), Era IV accent (`#B87333`), SVG strata labels (`0.36`), dimmed nodes (`0.58`), and node sublabels (`0.68`) were low-contrast on dark backgrounds. | Darkened Deep Lore active gradient to `#5b3ec4 -> #4b0082`, brightened Era IV accent to `#d6924a`, and raised SVG strata label (`0.62`), dim node (`0.72`), and sublabel (`0.80`) opacities. |
| 11 | **P3** | `goalworld_site/src/data/universe-canon.json:260,302,424,446` | **Raw Markdown backticks rendered literally in HTML:** Four location lock tokens (`neo_citania_glass`, `tunnel_six`, `medical_bay_yggdrasil`, `node_17_server_cathedral`) carried raw backticks in plain-text JSON strings. | Removed raw Markdown backticks so visible copy renders cleanly. |
| 12 | **P2** | `goalworld_site/tools/tests/test_universe_and_health.py` | **Regression coverage gap for hardening pass:** New sanitizers, script escaping, roving tabindex, `inert` panels, and `site_health_audit.py` v1.1 checks lacked automated regression tests. | Added 3 dedicated test methods and expanded existing assertions (+295/-4 lines) covering every P1–P3 hardening fix above. |

---

## 3. Canon v7.1 & Hard-Constraint Verification Checklist

Verified directly against rebuilt `goalworld_site/dist/` output:

- [x] **Book 1 Structure (`15 chapters + epilogue`):** Confirmed in `dist/book.html`, `dist/universe.html`, and `dist/data/universe-canon.json` (`"15 chapters + epilogue (~74,000 words)"`); enforced by `site_health_audit.py`.
- [x] **Kora Vega = Partner (NEVER sister / never Kora Chen):** Confirmed in `dist/book.html`, `dist/universe.html`, and `dist/data/universe-canon.json`; zero matches for sister/sibling/Kora Chen across all 26 HTML pages and JSON.
- [x] **Pricing (`$0.99 launch week` / `$3.99 regular`):** Confirmed in `dist/universe.html` and `dist/data/universe-canon.json`; zero pricing drift across reader surfaces.
- [x] **Release Window (`2027` only in public text):** Confirmed `"2027"` on `dist/book.html`, `dist/universe.html`, and `dist/data/universe-canon.json`; verified **0 occurrences** of specific month/day/quarter 2027 dates or stale 2025/2026 launch claims across `dist/`.
- [x] **Strict Brand Separation (ZERO GoalChain / Solana / crypto / NFT / store names on book surfaces):** Verified **0 blocks and 0 warnings** on `dist/book.html`, `dist/universe.html`, and `dist/data/universe-canon.json` via both `site_health_audit.py --strict` and `check_banned_strings.py --strict`.
- [x] **Kit Free Waitlist Form `10366763` Intact:** Verified `action="https://app.kit.com/forms/10366763/subscriptions"`, `data-kit-endpoint`, `data-sv-form="10366763"`, `method="post"`, email input `name="email_address"`, and submit button on `dist/book.html`; verified clean `/book.html#waitlist` CTA on `dist/universe.html`.
- [x] **Honest Craft & AI Disclosure ("Made with AI", no AI voices, zero Book 1 ending spoilers on `/universe`):** Confirmed on both `dist/book.html` and `dist/universe.html`.

---

## 4. Verification & Exact Test Results

All syntax checks, build checks, unit/integration tests, link checks, banned-string scans, and strict health audits executed cleanly with **0 errors**:

| Check / Command | Scope | Result |
|---|---|---|
| `node --check goalworld_site/build.mjs && node --check goalworld_site/src/assets/js/universe-atlas.js` | Modified JS/MJS syntax | **PASS** (0 syntax errors; all 4 JS assets pass `node --check`) |
| `python3 -m py_compile goalworld_site/tools/site_health_audit.py && python3 -m json.tool goalworld_site/src/data/universe-canon.json` | Python syntax & JSON validity + CSS brace balance (`527/527`) | **PASS** (0 errors) |
| `node goalworld_site/build.mjs` | Full static rebuild into `goalworld_site/dist/` | **PASS** — 14 canonical pages (+ 12 extensionless mirrors), `sitemap.xml` (13 URLs), `press-kit.zip` (767 KB), banned-claims check OK (**0 violations across 34 output files**) |
| `python3 -m unittest discover -s goalworld_site/tools/tests -v` | Full test suite across 3 modules | **PASS — 30/30 tests OK (1.913s)** (`test_book_funnel.py`: 8/8, `test_check_banned_strings.py`: 9/9, `test_universe_and_health.py`: 13/13) |
| `python3 goalworld_site/tools/site_health_audit.py` & `--strict` | All 6 audit dimensions across `dist/` | **VERDICT: PASS (0 errors, 0 warnings)** — 26 pages (14 canonical, 12 mirrors), 55 images (3.36 MB total, largest 252.6 KB / 1.50 MB budget, 0 oversized), `data/universe-canon.json` (4 eras, 19 entries, 10 nodes, 15 edges) |
| `python3 goalworld_site/tools/check_links.py goalworld_site/dist` | Full internal link resolution | **PASS** — 26 pages, **1,187 links checked, 0 broken** |
| `python3 goalworld_site/tools/check_banned_strings.py goalworld_site/dist --strict` | Strict banned-strings scan | **PASS** — 26 files scanned: **0 blocks** (9 non-blocking warnings on non-book studio pages only; **0 blocks, 0 warnings** on `dist/book.html` and `dist/universe.html`) |

---

## 5. Final Verdict

All adversarial peer-review findings (P1–P3) are resolved, covered by automated regression tests, and verified on the rebuilt `goalworld_site/dist/` output with zero errors and full Canon v7.1 compliance.

`REVIEW: approved`
