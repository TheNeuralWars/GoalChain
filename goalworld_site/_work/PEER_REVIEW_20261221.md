# Peer Review & Hardening Pass — Front 1 (`goalworld_site/`)

- **Date:** 2026-12-22
- **Branch:** `feat/agy-reader-experience-20261221` (base commit `d4a53b7f`)
- **Scope:** `/book`, `/reader`, `/dossier`, `/press`, `build.mjs`, `layout.html`, `site.js`, `reader-ui.js`, `site.css`, `press-metadata.json`, `site.webmanifest`, `tools/make_press_zip.py`, `tools/tests/`
- **Standard:** `QUALITY_BAR.md`, Canon v7.1, WCAG 2.1 AA, strict literary/crypto brand separation
- **Verdict:** `PASS-WITH-FIXES` (initial audit) → **`REVIEW: approved`** (post-hardening & verification)

---

## Findings Identified & Fixed

1. **P1 — Brand-separation leak in shared `site.js` loaded on literary pages** (`src/assets/js/site.js:139-148`)
   - *Finding:* `site.js` (loaded on `/book`, `/reader`, `/dossier`, `/press`) embedded the 404 quick-search map containing literal `wallet`, `token`, `goalchain`, and `https://play.goalworld.fun/`.
   - *Fix:* Extracted 404 quick-search to `src/assets/js/notfound.js`, injected via `{{PAGE_SCRIPTS}}` in `src/layout.html` / `build.mjs` exclusively on `404.html`. Added a build-time brand-separation assertion in `build.mjs` scanning all 4 literary pages (canonical + mirrors), `press-metadata.json`, `site.webmanifest`, and shared scripts.

2. **P1 — Brand-separation leaks in `site.webmanifest`, literary `<head>` catalog links, and literary footer** (`src/site.webmanifest:4`, `src/layout.html:29-39,95`, `build.mjs:238-259`)
   - *Finding:* `site.webmanifest` (linked in `<head>` of every literary page) advertised `"World Cup 2026 matchday on Solana"`. Literary pages also linked `ard.json` / `ai-catalog.json` (advertising `play.goalworld.fun` and `Solana Devnet`), broken `/browserconfig.xml` (404), and `/collect.html` in the footer.
   - *Fix:* Updated `site.webmanifest` description to GoalWorld Story & Cinema Studio; gated `ard.json` / `ai-catalog.json` and `/collect.html` footer link off `LITERARY_SLUGS` in `build.mjs`; removed broken `browserconfig.xml` meta and updated deprecated `apple-mobile-web-app-capable` to `mobile-web-app-capable`.

3. **P1 — Retired pre-v7 city name (`neo-veridia`) in Press Kit download filename & zip archive** (`src/pages/press.html:201`, `tools/make_press_zip.py`, `src/assets/press-metadata.json`)
   - *Finding:* Journalists downloading hero art or `press-kit.zip` received `press-hero-neo-veridia.jpg` instead of Canon v7.1 `Neo-Citania`.
   - *Fix:* Added `src/assets/img/press/press-hero-neo-citania.jpg` (preserving the legacy file without deletion), pointed `press.html` and `press-metadata.json` (`hero_neo_citania_jpg`) to it, excluded legacy `press-hero-neo-veridia.jpg` from `press-kit.zip`, and bundled `press-metadata.json` into `press-kit.zip`.

4. **P1 — Stale FAQ copy contradicting live Kit Free form 10366763** (`src/pages/book.html:585`)
   - *Finding:* `/book` FAQ stated `(currently being wired to our direct reader list)` despite Kit Free form `10366763` being live with double opt-in.
   - *Fix:* Updated FAQ answer to match the live Kit Free double opt-in waitlist on `/book#waitlist` and `/reader#waitlist`.

5. **P1 — Missing `"Made with AI"` labels on `/book` character portraits & cover `alt`** (`src/pages/book.html:25,425-448`)
   - *Finding:* `press-metadata.json` commits that all character portraits and working cover art are labelled `Made with AI`, but the 3 portrait `<figure>` cards on `/book` lacked visible `Made with AI` badges and `alt` disclosures.
   - *Fix:* Added high-contrast `.ai-pill` badges (`Made with AI`) and `— Made with AI` alt text to all 3 portrait cards and working cover art on `/book`.

6. **P1 — Paper Sepia contrast failures & invisible scene breaks** (`src/assets/css/site.css:1425-1505`, `src/pages/book.html:190,194`)
   - *Finding:* Inside `.reader-surface[data-theme="sepia"]` (`#f3ead8`), `.prose a`, `:focus-visible`, and `.expand-btn:hover` inherited `var(--green)` (`#e5a93c` → **1.74:1**, WCAG AA fail), and `/book` inline `<hr style="border-top:1px solid var(--line)">` painted `rgba(255,255,255,0.08)` (invisible on sepia).
   - *Fix:* Added `color-scheme: light`, `.reader-surface a`, `.reader-surface :focus-visible`, and `.reader-surface .expand-btn:hover` bound to `var(--r-accent)` (**5.69:1** on Paper Sepia, **9.08:1** Obsidian, **11.99:1** Amber Terminal); replaced inline `<hr>` elements in `/book` with `.scene-break` dividers matching `/reader`.

7. **P1 — Screen-reader live region timing & focus-preserving clipboard fallback** (`src/assets/js/reader-ui.js:10-68`, `src/assets/css/site.css:1569-1589`)
   - *Finding:* Copy toast was lazily injected and toggled via `hidden = true` (`display: none !important;`), causing screen readers to miss announcements (WCAG 4.1.3) and drop repeated identical copy notices; `fallbackCopy` mounted at `top: -9999px` without saving/restoring focus.
   - *Fix:* Pre-mounted persistent `role="status" aria-live="polite" aria-atomic="true"` toast (opacity/pointer-events only, never `display: none`) + next-frame text refresh so back-to-back copies reliably re-announce; added focus-preserving `preventScroll: true` clipboard fallback.

8. **P1 — Anchor jumps covered by sticky header (69px) & sticky reading progress bar (105px)** (`src/assets/css/site.css:1330-1345`)
   - *Finding:* Live headless Chrome CDP confirmed `/reader.html#cubicle-74-19` landed at `top: 0` (under 105px sticky bar) and `/dossier.html#the-link` landed at `top: 0` (under 69px sticky header).
   - *Fix:* Added `scroll-margin-top: 6rem` to `section[id], article[id], [role="tabpanel"] [id]` and `scroll-margin-top: 7.75rem` to reader/book jump anchors (`#reader-text`, `#cubicle-74-19`, `#sample`, `#quotes`, `#sample-quotes`, `#post-sample`). Re-verified in Chrome: `#cubicle-74-19` lands at `top: 124px` (> 105px) and `#the-link` lands at `top: 96px` (> 69px).

9. **P1 — Header nav CTA pill padding/hover contrast failure & 880px 2-row wrap** (`src/assets/css/site.css:163-204`)
   - *Finding:* `.nav a` specificity (`0,1,1`) crushed header `Read free →` `.btn-primary` padding to `7.2px 2.4px` and turned hover text white-on-gold (**1.9:1** WCAG fail); 8 nav links wrapped onto 2 rows at `880px` before the old `860px` collapse breakpoint.
   - *Fix:* Added `.nav a.btn` / `.nav a.btn:hover` rules preserving pill padding (`0.52rem 1.15rem`) and `#0a0b0e` dark ink (**9.6:1 AAA**); added `white-space: nowrap` and raised mobile nav collapse breakpoint to `980px`; added outside-click drawer dismissal in `site.js`.

10. **P2 — Dossier "Show all sections" toggle state loss & reduced-motion hash scrolling** (`src/assets/js/reader-ui.js:206-345`)
    - *Finding:* Toggling `Show all sections` OFF always reset the user to Tab 1 instead of their previous tab, had no SR status announcement, and `syncHash()` ignored `prefers-reduced-motion: reduce`.
    - *Fix:* Preserved and restored `lastActiveTab`, updated button label (`Show all sections` ↔ `Single-tab view`), added persistent `.vh` SR announcer (`[data-gw-sr-status]`), safe `decodeURIComponent`, and `prefers-reduced-motion` support.

11. **P2 — Polish, attribution, and accessibility hardening** (`src/assets/js/site.js`, `src/assets/js/reader-ui.js`, `src/assets/css/site.css`, `src/pages/reader.html`, `src/assets/press-metadata.json`)
    - Added `data-waitlist-source="reader-page"` on `/reader` Kit Free form so signups attribute cleanly (`reader-page` vs `book-page` default).
    - Dispatched `gw:reader-layout` from `reader-ui.js` → `site.js` so reading progress recalculates immediately on font-size/line-height/theme changes.
    - Hid collapsed `.expand-panel > div` with `visibility: hidden` so screen readers skip collapsed Chapter 1 continuation until expanded.
    - Formatted `<dl>` copy targets (`#press-factsheet-body`) as clean `Term: Value` plain text lines.
    - Raised `.reader-btn` and `.copy-btn` touch targets to `40px` desktop / `44px` mobile (`<= 620px`) and aligned `Dr. Elena Vásquez` accent in `press-metadata.json`.

---

## Verification Evidence

### Static Build, Guards & Regression Suite
- `node build.mjs` — **PASS** (`15 pages built`, `0 banned-claims violations across 36 output files`, `0 brand-separation leaks across 13 literary files & shared scripts`, `press-kit.zip` 769 KB with `press-hero-neo-citania.jpg` + `press-metadata.json`).
- `python3 tools/check_banned_strings.py dist/book.html dist/reader.html dist/dossier.html dist/press.html --strict` — **PASS** (`scanned 4 files: 0 block, 0 warn`).
- `python3 tools/check_banned_strings.py dist --strict` — **PASS** (exit 0: `scanned 28 files: 0 block, 9 warn` — all 9 warnings are pre-existing non-blocking `warn` items on legacy non-literary pages `index.html`, `faq.html`, `roadmap.html`, `live.html`, intentionally outside Front 1 scope).
- `python3 tools/check_links.py dist` — **PASS** (`pages: 28`, `links checked: 1340`, `OK — all internal links resolve`).
- `python3 -m unittest discover -s tools/tests -v` — **PASS** (`30/30` tests green, including 4 new hardening regression test suites in `tools/tests/test_reader_experience.py`).

### Headless Chrome 157 Smoke & Interactive Matrix (CDP against local `dist/` HTTP server)
- **Pages tested:** `/book.html`, `/reader.html`, `/dossier.html`, `/press.html` + extensionless `/book/`, `/reader/`, `/dossier/`, `/press/`.
- **Viewports tested:** `1440×900`, `1024×768`, `990×800`, `880×800`, `390×844` (20/20 combinations OK).
- **Results:** `0` console errors, `0` uncaught JS exceptions, `0` HTTP 4xx/5xx local responses, `0` broken images (including all 14 images across all 3 Dossier panels), `0` horizontal overflow (including Amber Terminal + Large font at `390px`), `44px` mobile button touch targets, `localStorage` SecurityError graceful fallback verified, ARIA roving tabindex (`ArrowRight`/`ArrowLeft`/`Home`/`End`) + Show-All restoration + `#the-link` & `#cubicle-74-19` sticky clearance verified live.

---

## Final Status

`REVIEW: approved`
