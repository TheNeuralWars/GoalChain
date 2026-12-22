# Diegetic Reader Experience (Rank #4) & Client-Side Quote-Card Studio (Rank #5)

- **Date:** 2026-12-22
- **Branch:** `feat/agy-diegetic-reader-and-quote-studio-20261222`
- **Base Commit:** `5e98d16c`
- **Scope:** `goalworld_site/` static reader funnel (`reader.html`, `site.css`, `reader-ui.js`, `dossier-snippets.json`, `build.mjs`, `test_reader_experience.py`)
- **Canon Target:** Canon v7.1 (strict) · Zero spend · Zero servers/trackers · Zero deletions
- **Status:** `REVIEW: approved`

---

## Overview

This pass implements two flagship interactive enhancements on the *Fractured Code* Chapter 1 reader (`/reader.html`) and shareable quote cards with zero runtime dependencies, zero backend services, and full WCAG 2.1 AA/AAA compliance:

1. **Rank #4 — Diegetic 432 Hz → 528 Hz Resonance Shift, Inline Dossier Lens & 90% Read-Depth Callout**
2. **Rank #5 — Zero-Server HTML5 Canvas Quote-Card Studio (1080×1350 PNG Export)**

---

## Rank #4 — Diegetic 432→528 Hz Reader & Inline Dossier Lens

### 1. Diegetic 432 Hz → 528 Hz Resonance Shift
- **Scroll-Driven Ambient Chromatics:** As readers progress through *Chapter 1: Threshold* (`#reader-text`), an rAF-throttled scroll handler in `goalworld_site/src/assets/js/reader-ui.js` interpolates `--resonance-phase` (`0.000` → `1.000`) and updates `--resonance-accent`, `--resonance-edge`, `--resonance-glow`, and `--resonance-bar` across three canon color anchors:
  - **0%–30% (`slate`):** `#708090` — `432 Hz · Compliance Grid` (Neo-Citania pacification wave)
  - **30%–70% (`copper`):** `#B87333` — `158th Leaf · Copper Anomaly` (biological variance)
  - **70%–100% (`indigo`):** `#4B0082` — `528 Hz · Serpent’s Coil` (dormant genetic counter-resonance)
- **Live Readout & Toolbar Toggle:**
  - The sticky progress bar (`[data-reading-progress="#reader-text"][data-ambient-shift="on"]`) displays a live stage indicator (`[data-resonance-readout]` / `[data-resonance-label]`).
  - The reader toolbar exposes an `Ambient Shift` toggle (`[data-reader-ambient]`, `aria-pressed`) persisted in `localStorage` (`gw_reader_prefs_v1`).
- **Accessibility & Motion Safety:**
  - Automatically defaults to `off` (`Static mode`) whenever `prefers-reduced-motion: reduce` is enabled and reacts to live media-query changes.
  - Shifts affect only peripheral accents, borders, and progress chrome; reading prose contrast remains untouched (WCAG AAA across all three reading themes: Obsidian `15.24:1`, Amber Terminal `13.50:1`, Paper Sepia `14.57:1`).

### 2. Inline Dossier Slide-Over Lens & `dossier-snippets.json`
- **Data Payload (`goalworld_site/src/data/dossier-snippets.json` → `dist/data/dossier-snippets.json`):**
  - Schema: `gw-dossier-snippets-v1`, `canon_version: "v7.1"`, `spoiler_scope: "chapter-1-safe"`.
  - Size: **4,964 bytes (`4.85 KB`)**, strictly enforced under a `5 KB` (`5,120 B`) budget in `goalworld_site/build.mjs`.
  - **6 Canon-Verified Entities:**
    1. `mileo-chen` — Mileo Chen (Protagonist · Age 32 · `432 Hz -> 528 Hz`)
    2. `kora-vega` — Kora Vega (Fractured Operative · Age 24 · Mileo Chen's partner)
    3. `the-link` — The Link (432 Hz) (Neural Implant · 2088 · Protocols 17-A & 23-R)
    4. `neo-citania` — Neo-Citania (Surface Metropolis · 2148 · Founded 2130)
    5. `158th-leaf` — The 158th Copper-Gold Leaf (Biological Anomaly · text-only card)
    6. `serpents-coil` — The Serpent's Coil (528 Hz) (Dormant Genetic Lattice · Indigo wrist signature)
- **In-Prose Triggers & Non-Modal Dialog (`reader.html` + `reader-ui.js`):**
  - Six semantic `<button type="button" class="lore-trigger" data-lore-id="..." aria-haspopup="dialog" aria-controls="lore-drawer" aria-expanded="false">` terms embedded in Chapter 1 prose and the post-sample teaser.
  - Opens `<aside id="lore-drawer" class="lore-drawer" role="dialog" aria-modal="false" aria-labelledby="lore-drawer-title" data-lore-drawer hidden>` lazily hydrated from `/data/dossier-snippets.json`.
  - Built strictly with safe DOM APIs (`document.createElement` / `textContent`), allowlisted `/assets/img/*.webp` portrait paths, allowlisted `/dossier.html#<slug>` deep links, honest `Made with AI` badge on concept-art portraits, offline fallback state, `Escape` / outside-click / re-click dismissal, focus restoration to the invoking trigger, and polite `role="status"` screen-reader announcements.
- **Build-Time Referential Guard (`build.mjs`):**
  - Validates JSON structure, `< 5 KB` payload ceiling, non-empty `entities` map, and verifies every `data-lore-id` in built `dist/reader.html` resolves to a valid key in `dossier-snippets.json`.

### 3. `>=90%` Read-Depth Waitlist Callout
- `<aside id="depth-callout" role="region" aria-label="Chapter 1 completion waitlist callout" data-depth-callout hidden>` appears once Chapter 1 read depth reaches `>=90%`, automatically hides when `#waitlist` is visible in the viewport, supports session dismissal (`sessionStorage` key `gw_depth_callout_dismissed_v1`), and jumps directly to the Kit Free waitlist form (`#waitlist`, focusing `#waitlist-email`).

---

## Rank #5 — Client-Side Canvas Quote-Card Studio

- **Zero-Server 1080×1350 PNG Generator (`reader-ui.js`):**
  - Each `[data-quote-card]` pull-quote card on `/reader.html` (3 Chapter 1 quotes: Mileo Chen, *1: Threshold*, Emma Lockhart) includes a `Save image card` action (`[data-quote-card-export]`, `aria-label="Save image card (1080x1350 PNG)"`) alongside `Copy quote`. Any `[data-quote-card]` lacking an explicit export button is also progressively enhanced at runtime.
  - `renderQuoteCardCanvas(quoteText, citeText)` composes a portrait `1080×1350` editorial card locally via HTML5 Canvas 2D:
    - Dark-obsidian ground (`#0a0b0e`) with restrained copper-gold (`rgba(184,115,51,0.22)`) and 528 Hz indigo (`rgba(75,0,130,0.28)`) atmospheric washes and a crisp hairline frame.
    - Top resonance gradient bar with `THE NEURAL WARS · CHAPTER 1: THRESHOLD` and `432 Hz → 528 Hz` header.
    - Adaptive serif font sizing (`60px` / `52px` / `46px`) with word-wrapping (`wrapCanvasLines`), copper-to-indigo vertical accent bar, verbatim v7.1 quote text, and speaker attribution.
    - Editorial footer: `Fractured Code · Nico Pez · 2027`, `15 Chapters + Epilogue · Neo-Citania, 2148`, and `goalworld.fun/reader` watermark.
  - Exports via `canvas.toBlob("image/png")` (with `canvas.toDataURL("image/png")` fallback) to a deterministic slug filename (`fractured-code-<slug>.png`), updates button state (`Card saved`), and triggers the persistent accessible toast (`Saved 1080×1350 quote card PNG.`).
  - Zero external fonts, zero remote image fetches (never taints canvas), zero social pixels or tracking scripts.

---

## Files Changed

| File | Change | Role |
| :--- | :---: | :--- |
| `goalworld_site/src/data/dossier-snippets.json` | New (`4.85 KB`) | 6 spoiler-safe Chapter 1 Canon v7.1 dossier cards |
| `goalworld_site/build.mjs` | `+28 / -1` | Copies & validates `dossier-snippets.json` (`<5 KB`, ID cross-check, brand-separation scan) |
| `goalworld_site/src/pages/reader.html` | `+93 / -11` | Resonance readout/toggle, 6 inline `.lore-trigger` buttons, `#lore-drawer`, `#depth-callout`, Quote Studio export buttons |
| `goalworld_site/src/assets/js/reader-ui.js` | `+719 / -20` | Ambient resonance engine, read-depth callout, safe-DOM inline dossier drawer, HTML5 Canvas 1080×1350 PNG Quote Studio |
| `goalworld_site/src/assets/css/site.css` | `+452 / -0` | Diegetic shift chrome, lore triggers/drawer, depth callout, quote-card action styles, reduced-motion & `<=480px` `>=44px` touch rules |
| `goalworld_site/tools/tests/test_reader_experience.py` | `+574 / -7` | 3 new test suites covering schema/canon guards, DOM/CSS/JS contracts, and live Node DOM/Canvas execution of `reader-ui.js` |

---

## Canon v7.1 Compliance Checklist

| Rule | Status | Evidence |
| :--- | :---: | :--- |
| Book structure (`15 chapters + epilogue`) | **PASS** | Enforced in `dossier-snippets.json`, `depth-callout`, Canvas footer, and audit regexes |
| Kora Vega = Mileo Chen's **partner** (never sister) | **PASS** | Verified in `dossier-snippets.json`, `reader.html`, and strict Canon v7.1 audit |
| Pricing (`$0.99` launch week / `$3.99` regular) | **PASS** | Consistent across `dossier-snippets.json`, `depth-callout`, and `reader.html` |
| Release framing (`2027` only; no exact 2027 date) | **PASS** | Verified across HTML, JSON, Canvas renderer, and strict audit |
| Setting (`Neo-Citania`, 2148; zero `Neo-Veridia`) | **PASS** | Verified across all 37 built files and `dossier-snippets.json` |
| Honest AI disclosure (`Made with AI`, zero AI voices) | **PASS** | All 5 portrait cards in `dossier-snippets.json` carry explicit `Made with AI` pills & `alt` text |
| Zero marketplace names / pre-order / live-launch claims | **PASS** | `build.mjs` banned-claims scan: **0 violations across 37 output files** |
| Strict brand separation (zero GoalChain / Solana / crypto / web3 leaks) | **PASS** | `build.mjs` brand-separation scan (including `data/dossier-snippets.json`): **0 leaks across 14 literary files & shared scripts** |
| Kit Free Waitlist Form `10366763` intact | **PASS** | Preserved on `book.html` and `reader.html`; `#depth-callout` links directly to `#waitlist` |
| Namespace safety (no global `const`/`let`) | **PASS** | `reader-ui.js` remains a self-contained IIFE using `var`/function scope only |

---

## Verification Evidence (Exact Counts)

### 1. Site Build (`node goalworld_site/build.mjs`)
- **Exit code:** `0`
- **Pages built:** `15` (`404`, `about`, `book`, `cinema`, `collect`, `dossier`, `faq`, `index`, `live`, `press`, `privacy`, `reader`, `roadmap`, `studio`, `terms`)
- **Dossier snippets:** `dossier-snippets.json` (`6 entities`, `4,964 bytes` / `4.85 KB`, `< 5 KB` check OK)
- **Artifacts:** `sitemap.xml` (`14 urls`, `lastmod 2026-12-22`), `press-metadata.json` (`2026-12-22`), `press-kit.zip` (`769 KB`)
- **Banned-claims check:** `0 violations` across `37` output files
- **Brand-separation check:** `0 leaks` across `14` literary files & shared scripts

### 2. Strict Accessibility, Typography & Canon v7.1 Audit (`python3 goalworld_site/tools/reader_a11y_canon_audit.py --strict`)
- **Exit code:** `0`
- **Verdict:** `PASS (strict mode) — 0 errors, 0 warnings, 18/18 AA, 15/18 AAA`
- **Targets audited:** `book.html`, `reader.html`, `dossier.html`, `press.html`, `assets/js/live-feed-render.js`, `assets/js/site.js`, `assets/js/reader-ui.js`, `assets/css/site.css`
- **Typography & Mobile Resilience:** `body=1.65`, reader `standard=1.8`, `relaxed=2.12`; sizes `sm=0.98rem`, `md=1.12rem`, `lg=1.28rem`; measure `66.0ch`; `reduced-motion=True`, `focus-visible=True/True`, `mobile<=480px=True`, `touch>=44px=True`

### 3. Automated Test Suite (`python3 -m unittest discover -s goalworld_site/tools/tests -v`)
- **Exit code:** `0`
- **Total:** **54/54 tests passing (`OK`)**
  - `test_reader_a11y_canon_audit.py`: **21/21** (`TestReaderA11yCanonAudit`: 16, `TestWcagContrastMath`: 5)
  - `test_reader_experience.py`: **16/16** (includes 3 new suites: `test_dossier_snippets_json_schema_triggers_and_canon_guards`, `test_diegetic_resonance_lore_drawer_depth_callout_and_quote_studio`, and `test_reader_ui_runtime_behavior_in_node`)
  - `test_check_banned_strings.py`: **9/9**
  - `test_book_funnel.py`: **8/8**

---

`REVIEW: approved`

---

## Cross-Account Peer-Review Hardening (2026-12-22 — Spanish Quote-Card Studio)
- **Keyboard & ARIA (`.quote-studio-toggle`):** Added `ArrowLeft`/`ArrowRight`/`Home`/`End` preset switching with focus handoff (`reader-ui.js`), static `[data-quote-lang-status]` `role="status" aria-live="polite"` announcer (`reader.html`), and high-contrast pill `:focus-visible` ring `#fef3c7` + active contrast (`site.css`).
- **Canvas Diacritic & Overflow Guards:** Hardened `renderQuoteCardCanvas` with NFC normalization (`áéíóúñ¿¡—`), RAE em-dash/delimiter word-splitting, `[60..32]` adaptive font step-down, 2-line cite wrapping, and vertical line-clamping (`…»`) locked above `y=1044` so text/sidebar never collide with `goalworld.fun/es/book` (`y=1178`).
- **WCAG 3.1.2 & Canon v7.1 Parity:** Verified `lang="es"` on ES toggle, `#quote-panel-es`, all 4 ES quote cards, localized studio chrome, and dynamic Spanish copy/export toasts (`showToast`/`announceSr`) with zero crypto/store/exact-date/hermana leaks.
- **Verification & Verdict:** `build.mjs` OK (18 pages, 0 banned/brand leaks), `living_canon_compiler.py --strict` PASS (6/6, 0 err/warn), `reader_a11y_canon_audit.py --strict` PASS (18/18 AA, 15/18 AAA), `test_reader_experience.py` 22/22 OK (+3 regressions) — `REVIEW: approved`.
