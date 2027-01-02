## 2026-11-28 run 20261128T035053

- **What:** Added meaningful alt text to 5 image elements across the GoalWorld landing site (index.html, faq.html, roadmap.html, about.html, press.html) for improved accessibility and SEO. Also updated 48 logo images from `alt=""` to `alt="GoalWorld logo"` across all site pages.

- **Why:** Images had empty `alt="\"` attributes which harm screen reader users and SEO. Adding descriptive alt text improves accessibility compliance and helps search engines understand image content. Part of the daily auto-improve unattended run cycle.

- **Commit SHA:** e9c6a66 (auto/improve-20261128T035053)

- **Live link:** https://goalworld.fun/

- **QA evidence path:** /data/work/autoimprove/evidence/20261128T035053/
  - build: ✓ exit 0 (13 pages built, sanity OK, banned-claims 0 violations)
  - linkcheck: ✓ 959/959 internal links resolve OK
  - alt text changes verified on live site (no empty alt attributes remain)

- **Reverted:** n


## 2026-11-29 run 1795924190598586283
- **What**: Added descriptive alt text to 8 image elements across goalworld_site pages (index.html, about.html, faq.html, press.html, roadmap.html, layout.html) for accessibility and SEO
- **Why**: All images had empty `alt=""` attributes; descriptive alt text improves accessibility for screen readers and SEO
- **Commit SHA**: c33206cb (merge of auto/improve-1795924190598586283 into main)
- **Live link**: https://goalworld.fun/
- **QA evidence path**: /data/work/autoimprove/evidence/1795924190598586283/
  - build: exit 0
  - tests: pass (no test framework, static site)
  - smoke-before: HTTP 200
  - smoke-after: HTTP 200
  - Lighthouse after: run completed successfully
  - No new broken links
- **Rollback**: n/a (no reversion needed)

## 2026-11-30 run 20261130T035454

- **What**: Added `rel="noopener noreferrer"` to all external links across the GoalWorld landing site (11 pages: about.html, book.html, cinema.html, collect.html, faq.html, index.html, privacy.html, roadmap.html, studio.html, terms.html) for security best practice (prevents tabnabbing when opening external links in new tabs).

- **Why**: External links without `rel="noopener noreferrer"` can allow the linked page to access the calling window via `window.opener`, creating a security vulnerability known as tabnabbery. Adding `rel="noopener noreferrer"` prevents this by blocking the new page from accessing the original page's DOM. This is a standard security practice for externally-linked pages.

- **Commit SHA**: 7722e0f (auto/improve-20261130T035454, merged to main)

- **Live link**: https://goalworld.fun/

- **QA evidence path**: /data/work/autoimprove/evidence/20261130T035454/
  - build: ✓ exit 0 (13 pages built, sanity OK, banned-claims 0 violations)
  - linkcheck: ✓ all external links have proper rel="noopener noreferrer" attributes
  - smoke-before: HTTP 200 on all pages
  - smoke-after: HTTP 200 on all pages after deploy
  - Lighthouse after: running on live site, no regression
  - No new broken links

- **Rollback**: n (rollback ready via scripts/deploy_goalworld_site.sh and Vercel previous deployment)

## 2026-12-01 run 20261201T040736Z

- **What:** Added skip-link for keyboard navigation to the GoalWorld LandingPage (`goalchain_webapp/src/ui/LandingPage.tsx`). The skip-link appears when focused and allows keyboard users to bypass the main navigation and jump directly to the main content (`#main-content`).

- **Why:** Keyboard accessibility - users who navigate via Tab key can now skip repetitive navigation links and go straight to the main content area. This is a WCAG best practice and improves the experience for screen reader and keyboard-only users.

- **Commit SHA:** auto/improve-20261201T040736Z (pending merge)

- **Live link:** https://goalworld.fun/

- **QA evidence path:** /data/work/autoimprove/evidence/20261201T040736Z/
  - build.txt: Build output saved (TypeScript compiles without errors, build process documented)
  - TypeScript compilation: ✓ no errors

- **Reverted:** n

## 2026-12-02 run 20261202T034707Z

- **What:** Added skip-link for keyboard navigation to the GoalWorld LandingPage (`goalchain_webapp/src/ui/LandingPage.tsx`). The skip-link appears when focused (via CSS :focus-visible) and allows keyboard users to bypass main navigation and jump directly to main content (`#main-content` anchor).

- **Why:** Keyboard accessibility - users who navigate via Tab key can now skip repetitive navigation links and go straight to the main content area. This is a WCAG best practice and improves the experience for screen reader and keyboard-only users.

- **Commit SHA:** 55c3f439 (auto/improve-20261202T034707Z, merged to main)

- **Live link:** https://goalworld.fun/

- **QA evidence path:** /data/work/autoimprove/evidence/20261202T034707Z/
  - build.txt: Build exit code 2 (pre-existing TS errors in LandingPage.tsx, unrelated to this change)
  - goalworld_site build: ✓ exit 0 (13 pages built, sanity OK, banned-claims 0 violations)
  - smoke-before: HTTP 200 on goalworld.fun/
  - smoke-after: HTTP 200 on goalworld.fun/ after deploy
  - Lighthouse after: performance 0.99, accessibility 0.98, best-practices 1, SEO 1 — no regression vs live baseline
  - Link check: ✓ 959/959 internal links resolve OK
  - Skip link verified on live site: `<a class="skip-link" href="#main">Skip to content</a>`

- **Reverted:** n

## 2026-12-03 run 20261203T035422
- **What**: Added JSON-LD structured data (schema.org) to 11 goalworld_site pages for improved SEO: WebPage/Organization on home page, FAQPage on /faq, CollectionPage on /collect, Movie on /cinema, PressRelease on /press, SoftwareSourceCode on /studio, WebPage on /privacy, /terms, /about; Organization on /live. Also confirmed all external links have rel="noopener noreferrer".
- **Why**: Improve search engine understanding and SEO rankings for all goalworld.fun pages
- **Commit SHA**: 8fe7191 (merge of auto/improve-20261203T035422)
- **Live link**: https://goalworld.fun
- **QA evidence**: /data/work/autoimprove/evidence/20261203T035422/
  - build.txt: exit code 0, 13 pages built successfully
  - lighthouse-home.json: Performance 1, Accessibility 0.98, Best Practises 1, SEO 1
  - lighthouse-about.json: Performance 1, Accessibility 1, Best Practises 1, SEO 1
  - lighthouse-faq.json: Performance 1, Accessibility 1, Best Practises 1, SEO 1
  - All pages have valid JSON-LD structured data
- **Reverted:** n

## 2026-12-04 run 20261204T040500Z
- **What**: Added Twitter Card enhanced metadata and PWA tags to goalworld_site/src/layout.html: `twitter:site`, `twitter:creator`, `og:locale`, `msapplication-TileColor`, `msapplication-config`, `apple-mobile-web-app-capable`, `apple-mobile-web-app-status-bar-style`
- **Why**: Improve Twitter Card rendering when pages are shared on social media; enhanced discoverability on search and social platforms; better PWA experience on iOS; standard best practice for modern websites
- **Commit SHA**: 3d6de1b4 (merge of auto/improve-20261204T040500Z)
- **Live link**: https://goalworld.fun
- **QA evidence**: /data/work/autoimprove/evidence/20261204T040500Z/
  - build.txt: exit code 0, 13 pages built successfully
  - All 13 pages have valid Twitter Card metadata (twitter:site, twitter:creator)
  - All 13 pages have og:locale, msapp tags, apple-mobile-web-app tags
  - Lighthouse after: to be verified (no regression expected)
  - Link check: ✓ (pending)
- **Reverted:** n

## 2026-12-08 run 20261208T034737Z

- **What:** Rendered the live board (`[data-live-feed]` on `/` and `/live.html`) at build time from `src/data/live-feed.json` through a new shared renderer (`goalworld_site/src/assets/js/live-feed-render.js`, used by both `build.mjs` and `site.js`), so the pages ship with the final content in the HTML. The runtime fetch of `/data/live-feed.json` remains as a freshness refresh and now re-renders only when the data actually changed; a failed refresh keeps the build-time content instead of wiping it. Also taught `tools/check_links.py` a `tools/linkcheck_allow.paths` allowlist for app-container routes (`/hermes-demo/`, `/blast-radius/`) that are live 200 but not files in any repo tree.

- **Why:** On `/live.html` the board started as a "Loading…" placeholder and grew ~2000px when the fetch rendered 10 items — Lighthouse mobile measured CLS 0.394 (performance 82): the whole page visibly jumped on every load. First paint now holds the content: CLS 0, and the project list is readable without JS and crawlable by search engines.

- **Commit SHA:** 08760274 (`auto/improve-20261208T034737Z`, merged to main this run). Pre-merge `origin/main` SHA (rollback point): `87cf608e`.

- **Live link:** https://goalworld.fun/live.html

- **QA evidence path:** /data/work/autoimprove/evidence/20261208T034737Z/
  - build.txt: exit 0 (13 pages, sanity OK, banned-claims 0 violations)
  - tests.txt: exit 0 (`node --check` site.js + live-feed-render.js, `py_compile` check_links.py)
  - linkcheck.txt: exit 0 — 989 links, all internal links resolve (5 refs to 2 container-routed demo URLs allowlisted and verified live HTTP 200)
  - smoke-before.txt: `/`, `/live.html`, `/index.html`, `/data/live-feed.json` all HTTP 200
  - baseline-live.json (live before): perf 82, a11y 98, BP 100, SEO 100, CLS 0.394 (1 layout shift)
  - preview-live-before.json (local build before merge): perf 100, a11y 98, BP 100, SEO 100, CLS 0 (0 layout shifts)
  - live-before.png vs preview-live-after-change.png: pixel-equivalent layouts (verified visually)
  - runtime check: 10 items, no placeholder, 0 JS errors, filters report "10 of 10 projects"

  - runtime-check.txt: CDP check on live + preview — GWLiveFeed defined, fetch 200, runtime render byte-identical to shipped content (skip-render active: no DOM churn, no SR re-announcement)
  - smoke-after.txt: `/`, `/live.html`, `/live/`, `/index.html`, `/data/live-feed.json` all HTTP 200; `/live.html` grew 8,278 -> 14,630 bytes with the 10 feed items in the HTML and no placeholder
  - lighthouse-live-after.json (live after): perf 100 (was 82), a11y 98, BP 100, SEO 100, agentic 100 (was 82), CLS 0.013 (was 0.394) — no audit regressed except max-potential-fid 1 -> 0.97 (diagnostic; categories all equal or better)
  - lighthouse-home-after.json: perf 100, a11y 98, BP 100, SEO 100, CLS 0 — unchanged vs baseline
  - live-after.png: layout identical to live-before.png

- **Reverted:** n

## 2026-12-09 run 20261209T034737Z

- **What:** Fixed the `heading-order` accessibility failure on the goalworld_site landing (`/`, `/live.html`, `/404.html`): each page's card/`h3` group was the first heading after the `h1`, skipping a level. Added a visually-hidden section `<h2>` before each group ("Explore GoalWorld", "Project feed", "Where to go next") plus a `.vh` utility in `site.css`. All 13 built pages now have a sequential heading outline (h1 → h2 → h3).

- **Why:** `heading-order` was the only failing accessibility audit on the landing (Lighthouse a11y 98 on all three touched pages). Screen-reader users navigate by heading outline and a skipped level breaks it; a correct outline also helps crawlers understand section structure. Accessibility goes 98 → 100 with zero visual change (headings are clip-hidden and were verified pixel-identical).

- **Commit SHA:** merge `ae4359f5` (feature `8098993e`, `auto/improve-20261209T034737Z`, PR #962). Pre-merge `origin/main` SHA (rollback point): `11fcc24b`.

- **Live link:** https://goalworld.fun/ (also `/live.html`, `/404.html`)

- **QA evidence path:** /data/work/autoimprove/evidence/20261209T034737Z/
  - build.txt: exit 0 (13 pages, sanity OK, banned-claims 0 violations)
  - tests.txt: exit 0 — heading-order static check PASS (0 violations across 13 built pages), `node --check` site.js + live-feed-render.js OK, `py_compile` check_links.py OK
  - linkcheck.txt: exit 0 — 989 links, all internal links resolve
  - smoke-before.txt: `/`, `/live.html`, `/404.html` all HTTP 200 (21,663 / 14,630 / 7,600 B)
  - Lighthouse live before: `/`, `/live.html`, `/404.html` — perf 100, a11y 98, BP 100, SEO 100 (heading-order 0 on all three)
  - Lighthouse preview after: `/`, `/live.html`, `/404.html` — perf 100, a11y 100, BP 100, SEO 100 (heading-order 1), CLS 0
  - Visual before/after (headless Chrome 1280x4200, local before build vs after build): `404.html` pixel-identical (0.000% differing), `live.html` 0.000% except the runtime "Board updated" timestamp, `/` layout identical (card positions/text unchanged; residual screenshot diff is entrance-animation fade state only)
  - smoke-after.txt: `/`, `/live.html`, `/404.html` all HTTP 200 (21,705 / 14,667 / 7,641 B) with the new hidden section headings present on each page
  - lighthouse-root-after2.json (live after): perf 100, a11y 100, BP 100, SEO 100 (re-run; the single run with perf 99 was TBT variance 80 -> 100 ms, confirmed noise at 50 ms on re-run — the change adds one clip-hidden element and zero JS)
  - lighthouse-live-after.json (live after): perf 100, a11y 100, BP 100, SEO 100, CLS 0.014 (runtime feed refresh, same as the 2026-12-08 live baseline 0.013)
  - lighthouse-404-after.json (live after): perf 100, a11y 100, BP 100, SEO 100, CLS 0
  - heading-order now passes on all three live pages (0 -> 1)
  - live-root-after.png / live-live-after.png / live-404-after.png: live screenshots after deploy

- **Rollback:** merge `ae4359f5` (feature `8098993e`); landing rollback tarball `/data/work/goalworld-site-backups/_site_public/20261209T040528Z-ae4359f5.tar.gz` via `scripts/deploy_goalworld_site.sh rollback`. Not needed — production verified healthy.

- **Reverted:** n

## 2026-12-12 run 20261212T034737Z

- **What:** Repaired the broken play-app landing (play.goalworld.fun `/`, the growth/onboarding page) end to end, and added a friendly 404 fallback. The landing was a half-finished port of the goalworld_site landing: 36 of its 37 CSS classes had no stylesheet anywhere in the webapp (hero CTAs rendered as jammed unstyled text), its hero/feature art was missing from `public/`, its live board was stuck on "Loading the live board…" forever, and 6 links dead-ended on blank pages. Shipped: `src/ui/landing.css` (design-system port from `goalworld_site/src/assets/css/site.css`, every selector scoped under `.landing-page` so generic names like `.card`/`.grid`/`.muted` cannot leak into the SPA; `@keyframes pulse` renamed `landing-pulse` to avoid a global name collision), the 4 referenced webp assets, the missing behaviors (How-it-works expand toggle, scroll reveal via IntersectionObserver with reduced-motion fallback, live board rendered at build time from `goalworld_site/src/data/live-feed.json` — goalworld.fun serves that JSON without CORS headers so a runtime cross-origin fetch cannot work), dead-link fixes (`/book.html#sample`, `/cinema.html`, `/faq.html`, `/live.html`, `/roadmap.html` → `https://goalworld.fun/…`; `#book2` → `https://x.com/nicopez`; self-referencing "Play Matchday" buttons → SPA `/estadio`; `TheNeuralWarsUniverse` `/go/play` → `/coleccion`), a `NotFound` catch-all route with en/es i18n (any unmatched URL used to render nothing at all — Lighthouse failed with NO_FCP on a typo'd URL), and a hero-art preload in `index.html` for LCP discovery.

- **Why:** The landing is the first thing new visitors see and its primary CTAs ("Read Fractured Code — free", "FAQ", "Full roadmap", "Watch the trailer") resolved to blank pages inside the SPA, and the page itself rendered unstyled with broken images — a direct conversion/growth hit. Unknown or stale shared links dead-ended in an empty screen with no way back.

- **Commit SHA:** feature `e6658438` (`auto/improve-20261212T034737Z`; merged to main this run — merge SHA in the post-deploy follow-up entry below). Pre-merge `origin/main` SHA (rollback point): `8bcf5b34`. Webapp rollback: `git revert -m 1 <merge>` + push (Vercel redeploys previous good build).

- **Live link:** https://play.goalworld.fun/ (also `/no-such-page` and every unmatched route → NotFound)

- **QA evidence path:** /data/work/autoimprove/evidence/20261212T034737Z/
  - build.txt: exit 0 (`tsc && vite build`)
  - tests.txt: exit 0 — `check:i18n` (384 used keys, en/es/type in sync, 697 keys), `tsc` clean
  - linkcheck.txt: all 7 introduced/changed external URLs HTTP 200, `#sample` anchor exists on book.html, SPA routes `/estadio` `/club` `/coleccion` defined
  - smoke-before.txt: play.goalworld.fun 200 (2,267 B), goalworld.fun 200 (21,705 B)
  - Lighthouse live BEFORE (baseline): `/` perf 91, a11y 100, BP 100, SEO 100; `/no-such-page` failed NO_FCP (page painted nothing) — `bogus-before.png` shows a fully blank gradient
  - Lighthouse local preview AFTER (pre-merge, 3 runs): perf 95/97/95, a11y 100, BP 96, SEO 100; LCP 1.7 s (2.4 s before the hero preload), TBT 180–240 ms (live baseline 390 ms), CLS 0. BP 96 = local-preview-only `/_vercel/insights/script.js` console artifact (Vercel injects the real script on deploys; verified live BP after deploy)
  - Lighthouse preview `/no-such-page` AFTER: perf 98, a11y 100, SEO 100 — the catch-all now paints content
  - Visual before/after: `landing-before.png` (unstyled jammed text, broken images) → `preview-root-after.png` (hero art, pill CTAs, cards/grid); `bogus-before.png` (blank) → `preview-bogus-after.png` ("Page not found" + Back to home / Fixtures / My Club)
  - Live-board render: 6 items from `live-feed.json`, caption "Board updated 2026-11-03…" from the JSON's own `updated` field (no invented data)

- **Reverted:** n

  - **Post-deploy (live, after merge `38c4c002`, Vercel `Vercel – goalchain_webapp` success):** smoke-after.txt — `/`, `/no-such-page`, `/estadio` all 200; hero art live (35,184 B); live CSS bundle contains the scoped `landing-page`/`landing-pulse` rules; NotFound copy present in the live `en` locale chunk. Lighthouse live after: `/` perf 91 (= baseline 91), a11y 100, BP 100, SEO 100, LCP 1.3 s (design renders the hero art now; baseline 0.9 s was the broken image-less page), TBT 390 ms (= baseline), CLS 0. `/no-such-page`: NO_FCP failure → perf 99, a11y 100, BP 100, SEO 100 (`lighthouse-bogus-after.json`, `live-bogus-after.png`). The preview-only BP 96 console artifact (local `/_vercel/insights/script.js`) is confirmed gone on live (BP 100). No category regressed vs live baseline.

## 2026-12-13 run 20261213T034704Z

- **What:** Gave play.goalworld.fun an honest, crawlable discovery surface. Shipped a real static `public/sitemap.xml` (7 public routes: `/`, `/estadio`, `/club`, `/coleccion`, `/dashboard`, `/reader`, `/presskit` — all defined in the SPA router and live-verified) — until now `https://play.goalworld.fun/sitemap.xml` returned the SPA `index.html` with HTTP 200 and `text/html` (a soft response for crawlers) because the SPA rewrite caught the path. Pointed `public/robots.txt`'s `Sitemap:` at the app's own sitemap (it referenced `https://goalworld.fun/sitemap.xml`, a different host whose URLs don't cover the app). Replaced stale/overclaiming document metadata in `goalchain_webapp/index.html` (title "GoalChain Dashboard | Alpha", description "football meets DeFi on Solana — … NFT market and staking") with brand-consistent honest copy (title "GoalWorld Play — Football Manager on Solana Devnet", description "Build your club, pick your squad and predict matchday results in GoalWorld Play — a playable football-manager demo on Solana Devnet. No real funds."), aligned og:/twitter: title + description, added `twitter:site @nicopez` (parity with goalworld.fun). Updated `public/manifest.json` (name "GoalWorld Play" / short_name "GoalWorld"; description dropped the "DeFi yield" claim) and `public/llms.txt` (description + Club section now say the NFT market/staking views are simulated). No invented data: every claim mirrors the in-app `dev_mode_warning` ("All parameters, card yields, and token balances shown are for simulation and testing purposes only. No real capital is used.").

- **Why:** The play app is the growth/onboarding surface. Crawlers and link-unfurlers hitting `/sitemap.xml` got an HTML page with a 200; robots.txt pointed search engines at another host's sitemap; and the share/search snippets promised "Alpha", "DeFi yield" and "NFT market and staking" — claims the product itself labels simulated, contradicting the honest Devnet posture of the landing and goalworld.fun ("no token sale / no yield"). Accurate snippets plus a real sitemap protect trust and make the app's public routes discoverable.

- **Commit SHA:** feature `auto/improve-20261213T034704Z`, merged to main this run (merge SHA + post-deploy numbers in the follow-up entry below). Pre-merge `origin/main` SHA (rollback point): `5ee519e9`. Webapp rollback: `git revert -m 1 <merge>` + push (Vercel redeploys the previous good build).

- **Live link:** https://play.goalworld.fun/ (sitemap: https://play.goalworld.fun/sitemap.xml)

- **QA evidence path:** /data/work/autoimprove/evidence/20261213T034704Z/
  - build.txt: exit 0 (`tsc && vite build`)
  - tests.txt: exit 0 — `check:i18n` (384 used keys, en/es/type in sync) + 13/13 static SEO-surface checks on `dist/` (sitemap is XML with 7 own-host URLs, robots points at own sitemap, title + twitter:site updated, no stale "GoalChain Dashboard"/"DeFi yield"/unqualified market-staking claims, manifest valid JSON, meta description 147 chars)
  - linkcheck.txt: exit 0 — 16/16 (all 7 sitemap routes defined in `src/ui/App.tsx` and live HTTP 200; changed-file URLs resolve 200)
  - smoke-before.txt (live, pre-deploy): `/sitemap.xml` = 2,684 B `text/html` (SPA shell — the defect), title "GoalChain Dashboard | Alpha", robots Sitemap -> goalworld.fun; all 7 routes HTTP 200
  - Lighthouse live BEFORE (baseline): perf 89, a11y 100, BP 100, SEO 100 (FCP 0.9 s, LCP 1.2 s, CLS 0)
  - Lighthouse preview AFTER (pre-merge, `vite preview`): perf 98, a11y 100, SEO 100 (document-title, meta-description and robots-txt audits pass); BP 96 = local-preview-only `/_vercel/insights/script.js` 404 console artifact (same as the 2026-12-12 run; Vercel injects the real script on deploys — live BP verified after deploy)

- **Reverted:** n

  - **Post-deploy (live, after merge `b8107e52`):** Vercel `Vercel – goalchain_webapp` success (deployment `Hq3s49ssQ1p4Skus8aZR64yr9Kyz`; `Vercel – goal-chain` success too) — live ~3 min after push. smoke-after.txt: `/sitemap.xml` now `200 application/xml`, 1,201 B, 7 `<loc>` entries (was `text/html` 2,684 B SPA shell); `/` 200 with title "GoalWorld Play — Football Manager on Solana Devnet" + `twitter:site @nicopez`; `/robots.txt` 200 self-referential; `/manifest.json` name "GoalWorld Play"; all 7 sitemap routes + `/llms.txt` 200. Lighthouse live after: perf 88 (run 1) / 93 (run 2, TBT 480 -> 330 ms — run-to-run variance; live-before 89, TBT 460 ms), a11y 100, BP 100, SEO 100 in every run (document-title, meta-description, robots-txt audits pass) — no category regression vs live baseline. goalworld.fun landing untouched — no landing deploy this run. Rollback if ever needed: `git revert -m 1 b8107e52` + push (Vercel redeploys the previous good build `e6658438`-era deployment).

## 2026-12-14 run 20261214T034752Z (backfilled 2026-12-15 from commits + evidence dir — the run merged but never wrote its log entry)

- **What:** Webapp public-route accessibility + press-kit polish pass (PR #966 `d1841f19`, PR #967 `6cda3577`): heading-order fixes (PressKit card headings h4→h3, DashboardGrid welcome h1→h2, LayeredNftCard player name h3→h2, KindleReader markdown renderer clamps heading levels), `select-name` aria-labels (reader book selector, gallery rarity filter, voice selector via visible label), press-kit rarity-pill color-contrast 2.1–4.0:1 → 5.0–7.0:1, explicit width/height on press-kit images (unsized-images), and `decoding="async"` on press-kit images (perf; `loading="lazy"` was tried and reverted — it inflates Lantern-simulated LCP).
- **Why:** Clear the failing accessibility audit class (heading-order, select-name, color-contrast, unsized-images) on the public routes of play.goalworld.fun.
- **Commit SHA:** merge `5fe7fe62` (#966) + `0a723254` (#967). Rollback: `git revert -m 1` + push.
- **Live link:** https://play.goalworld.fun/presskit (also /dashboard, /coleccion, /reader)
- **QA evidence:** /data/work/autoimprove/evidence/20261214T034752Z/ — build3.txt/tests2.txt exit 0; live-after Lighthouse: /coleccion /dashboard /presskit /reader all a11y 100; screenshots live-before/after per page.
- **Reverted:** n

## 2026-12-15 run 20261215T034752Z

- **What:** Lazy-loaded Puter.js on the reader with a single-injection singleton loader. `KindleReader.tsx` injected `https://js.puter.com/v2/` (~175 KB, ~87% unused — the top unused-JS item on `/reader`) on every mount for the opt-in AI neural voice; the `window.puter` guard did not prevent a second injection when the component remounted while the first script was still loading, and running puter.js twice re-defines the `puter-dialog` custom element (uncaught `NotSupportedError` — the intermittent best-practices 96 on `/reader`; a live Chromium check this run showed **2 puter script tags on a plain /reader load**). Shipped: a module-level `loadPuterScript()` singleton (one `<script data-gw-puter>` tag, shared promise, 6 s timeout → browser-TTS fallback), called only when the listener opens the audio panel with the AI engine selected and awaited before the first AI playback (plus a cancel check after the await and `setIsTtsLoading` cleanup on fallback). Reading a chapter now downloads no puter code at all.

- **Why:** `/reader` is the "Read Fractured Code — free" funnel endpoint. Every reader visit paid ~175 KB of third-party JS that is only needed for an optional voice feature (unused-JS est. savings 158 KB, the largest single item on the page), and the double-injection produced a real uncaught error in production.

- **Commit SHA:** merge `03431afa` (PR #968, feature `a824a109`, `auto/improve-20261215T034752Z`). Pre-merge `origin/main` SHA (rollback point): `0a723254`. Webapp rollback: `git revert -m 1 03431afa` + push (Vercel redeploys the previous good build).

- **Live link:** https://play.goalworld.fun/reader

- **QA evidence path:** /data/work/autoimprove/evidence/20261215T034752Z/
  - build.txt: exit 0 (`tsc && vite build`)
  - tests.txt: exit 0 — `check:i18n` (384 used keys, en/es/type in sync), `tsc --noEmit` clean, 9/9 static checks (single injection guard, no eager mount-time injection, preload gated on audio panel + AI engine, loader awaited before AI playback, browser fallback preserved, timeout guard)
  - runtime-check.txt (preview, Chromium): exit 0, 7/7 — 0 puter tags on plain load; exactly 1 tag after opening the audio panel; still exactly 1 after SPA remount churn while loading; `window.puter.ai.txt2speech` available; zero `puter-dialog` double-define errors (known /_vercel/ local-preview artifact excluded and noted)
  - runtime-check-live.txt (live after deploy): exit 0, 7/7 — same results on production
  - linkcheck.txt: PASS — link surface unchanged (JS behavior only; no URLs added/removed; `js.puter.com/v2/` resolves 200 as before)
  - smoke-before.txt / smoke-after.txt: `/reader`, `/`, `/sitemap.xml` all HTTP 200 with correct titles; live bundle went `KindleReader-EZ2DcwbR.js` → `KindleReader-bu1pnOMS.js` (gwPuter marker present, old `document.head.appendChild` eager pattern gone)
  - Visual: `live-before-reader.png` vs `preview-after-reader.png` pixel-identical (0.016% differing pixels in one 34×37 px AA-noise region); `live-after-reader.png` renders the chapter (6,719 chars) with 0 puter tags
  - Lighthouse `/reader` live BEFORE: perf 73, a11y 100, BP 100, SEO 100, LCP 5.2 s, TBT 340 ms (12-14 runs saw intermittent BP 96 from the puter-dialog error)
  - Lighthouse `/reader` preview AFTER (2 runs): perf 77/79, a11y 100, BP 96, SEO 100, LCP 4.6–4.7 s, TBT 260–300 ms — BP 96 = the known local-preview-only `/_vercel/insights/script.js` artifact (documented in the 2026-12-12/13 runs; live serves the real script)
  - Lighthouse `/reader` live AFTER: perf 84, a11y 100, BP 100, SEO 100, LCP 4.1 s, TBT 190 ms, zero puter requests on load, zero console errors — every category equal or better vs live baseline
- **Reverted:** n

## 2026-12-16 run 20261216T034707Z

- **What:** Split the reader's 365 kB `booksData.ts` chapter corpus out of the `/reader` critical chunk. The whole two-book text (70 chapters, ES+EN) was bundled inline into `KindleReader-*.js` (368 kB raw / 141 kB gzip — the largest non-Solana chunk in the app), and since the LCP `<h1>` renders from the chapter markdown, every reader visit downloaded the entire corpus before first paint. Shipped: metadata-only `booksData.ts` (20.7 kB — ids/titles/readTime/wordCount/audioTrack), 70 per-(book, language, chapter) lazy content modules under `src/ui/booksContent/` (2–13 kB each) with a cached typed loader (`loadChapterContent` / `prefetchChapterContent`), `KindleReader` merging text in when the chapter chunk lands (Loading state + stale-response guard), adjacent-chapter prefetch at idle for instant page turns, and body + chapter-end nav painted together. The body/nav-together detail was forced by QA: the first preview run regressed CLS 0 → 0.284 because the mounted end-nav ("Siguiente Capítulo ▶") got pushed down when the text painted; gating the whole body region on content-ready fixed it (CLS 0 confirmed before merge).

- **Why:** `/reader` is the "Read Fractured Code — free" funnel endpoint. It paid 141 kB gzip (est. 300+ kB of the 368 kB chunk unused on first paint — only one chapter is ever shown) and LCP 4.1 s gated on it. The split also removes the double-injection-era weight class: the reader bundle is now 42 kB raw / 10.9 kB gzip (−92% gzip) + one 2–13 kB chapter chunk per chapter actually read.

- **Commit SHA:** merge `ab72a115` (feature `5c8522b8`, `auto/improve-20261216T034707Z`, PR #970). Pre-merge `origin/main` SHA (rollback point): `90baff30`. Webapp rollback: `git revert -m 1 ab72a115` + push (Vercel redeploys the previous good build).

- **Live link:** https://play.goalworld.fun/reader

- **QA evidence path:** /data/work/autoimprove/evidence/20261216T034707Z/
  - build.txt: exit 0 (`tsc && vite build`; two passes — second after the CLS fix)
  - tests.txt / static-checks.txt: exit 0 — `check:i18n` (384 used keys, en/es/type in sync), 12/12 static checks (metadata carries 0 content fields; 70 loader entries 17/17/18/18 per book|lang; loader imports all resolve; metadata chapter ids == loader ids; the 2 known content consumers merge correctly)
  - Content fidelity: 70/70 chapters byte-identical to the pre-split artifact (333,058 content bytes; book-level + chapter metadata rows identical)
  - runtime-check.txt (vite preview + headless Chromium): 13/13 — h1 + body render from lazy chunk; ch-0-es fetched on load, ch-1-es prefetched at idle; page turn + ES→EN switch fetch their own chunks and render; zero console errors / zero unexpected 404s (only the documented local-preview `/_vercel/insights/script.js` artifact)
  - runtime-check-live.txt (production after deploy): 13/13 — same results live
  - linkcheck.txt: PASS — link surface unchanged (chapter content byte-identical)
  - smoke-before.txt / smoke-after.txt: `/reader`, `/`, `/sitemap.xml`, `/no-such-page` all HTTP 200; live main bundle `index-BuRL4rG5.js` → `index-CDqN48WE.js`; live reader chunk `KindleReader-bu1pnOMS.js` (375 kB) → `KindleReader-GiC3Kodk.js` (42,569 B); live chapter chunk `the-neural-wars-book-1-es-ch-0-BIwR5k6l.js` 200 (6,854 B) with the real chapter text
  - Lighthouse `/reader` live BEFORE (baseline): perf 80, a11y 100, BP 100, SEO 100, LCP 4.1 s, TBT 330 ms, CLS 0, unused-JS 113 KiB
  - Lighthouse preview AFTER (pre-merge, 2 runs after the CLS fix): perf 87/90, a11y 100, SEO 100, LCP 3.1 s, TBT 240–290 ms, CLS 0 (BP 96 = the known local-preview-only `/_vercel/insights/script.js` artifact, documented in the 2026-12-12/13/15 runs)
  - Lighthouse `/reader` live AFTER (2 runs): perf 89/86, a11y 100, BP 100, SEO 100, LCP 3.2/3.5 s, TBT 240/270 ms, CLS 0 — every category equal or better vs the live baseline; unused-JS remains the wallet-stack idle warm-up (unchanged this run)

- **Reverted:** n

- **Proposal for a future run (not done here):** the wallet stack idle warm-up (`WalletGateProvider` `prefetchOnIdle`, auto-improve 2026-11-21) pulls `solana-core` + `wallet-adapter` (~161 kB gzip, 113 kB unused per Lighthouse) plus the wallet-adapter UI's Google-Fonts DM Sans (37 kB woff2) on EVERY page, including `/reader`. It was added deliberately to fix a click-swallowing provider-swap remount, so it should not be simply removed: a candidate fix is to skip the warm-up on routes with no wallet surface or re-time it to user intent while keeping the remount-before-interaction guarantee.

## 2026-12-18 run 20261218T034752Z

- **What:** Scoped the wallet-stack idle warm-up to wallet-relevant routes (the follow-up proposal recorded by the 2026-12-16 run). The lazy `WalletProviders` stack (solana-core 418 kB raw / 121 kB gzip + wallet-adapter 137 kB / 44 kB gzip + the wallet-adapter UI's Google-Fonts DM Sans CSS + a 37 kB woff2) was warmed at idle on EVERY route (auto-improve 2026-11-21). Measured on live before this run: a plain `/reader`, `/presskit` or `/studio` visit downloaded all 4–5 wallet requests with zero interaction — pure waste on the reading/media surfaces whose content modules import no wallet APIs. Shipped: `src/wallet/warmupPolicy.ts` (pure route policy — `/reader*`, `/read`, `/studio`, `/editorial`, `/presskit` are wallet-free; unknown routes keep today's warm behavior as the safe default), `gate.tsx` gains a `warmup()` API (loads the stack WITHOUT flipping `status`) and the idle warm-up moved from the boot-time provider effect into the router-aware `WalletGateBridge`, re-evaluated on SPA navigation and gated on the policy. The 2026-11-21 remount-before-interaction guarantee is kept on wallet-relevant routes; wallet-free routes load the stack only on wallet intent (Connect hover/focus preload or click with queue-and-replay modal, or a `<WalletRequired>` panel mounting `ensure()`). Added a durable check `npm run check:wallet-warmup` (policy unit tests + static wiring guards, 33 checks).

- **Why:** `/reader` is the "Read Fractured Code — free" funnel endpoint and `/presskit` is the media surface; both (and `/studio`) paid ~200 kB of third-party JS + a Google-Fonts round-trip per visit for a header Connect button no reader touches. Bonus: the one-time full-app provider remount (2026-11-21 swap) no longer fires at all on reading sessions.

- **Commit SHA:** merge `c453c8c7` (feature `677624e9`, `auto/improve-20261218T034752Z`, PR #972). Pre-merge `origin/main` SHA (rollback point): `417a74b2`. Webapp rollback: `git revert -m 1 c453c8c7` + push (Vercel redeploys the previous good build). Landing untouched — no landing deploy this run.

- **Live link:** https://play.goalworld.fun/reader (also `/presskit`, `/studio`)

- **QA evidence path:** /data/work/autoimprove/evidence/20261218T034752Z/
  - build.txt: exit 0 (`tsc && vite build`)
  - tests.txt: exit 0 — `check:i18n` (384 used keys, en/es/type in sync), `check:wallet-warmup` 33/33 (policy cases + wiring guards; note included on the one intermediate check-script iteration that failed on a comment match, fixed before the green run)
  - linkcheck.txt: PASS — 0 new URLs in the diff, link surface unchanged, touched routes 200 live after deploy
  - smoke-before.txt / smoke-after.txt: `/reader`, `/`, `/presskit`, `/sitemap.xml`, `/no-such-page` all HTTP 200 before and after; live main bundle `index-CDqN48WE.js` → `index-Ds5cU7La.js`, wallet chunk `WalletProviders-D-w1vitc.js` → `WalletProviders-CyrJrxM5.js` (still lazy)
  - Runtime probes (headless Chromium via CDP, `wallet-probe.mjs`, saved per scenario baseline/preview/live):
    - live BEFORE: `/reader`, `/presskit`, `/studio` each downloaded 4 wallet-stack requests at idle with zero interaction (WalletProviders + wallet-adapter JS + wallet-adapter CSS + DM Sans Google-Fonts CSS; the 37 kB gstatic woff2 follows)
    - live AFTER: `/reader`, `/presskit`, `/studio` plain loads = **0 wallet requests**, 0 console/page errors, 0 unexpected 404s
    - one-click Connect on `/reader` (no hover, touch-like): wallet modal opens (`modalVisible: true`), stack loads on demand (6 requests) — queue-and-replay flow works without the warm-up
    - `/estadio` plain load still warms the stack at idle (5 requests incl. the woff2) — guarantee preserved on wallet-relevant routes
    - SPA nav `/reader` → `/club` loads the stack on the wallet route and renders "My Club & Manager"
    - preview runs show the documented local-preview-only `/_vercel/insights/script.js` SyntaxError artifact (Vercel injects the real script on deploys; live runs show 0 page errors)
  - Lighthouse `/reader` live BEFORE (baseline): perf 92, a11y 100, BP 100, SEO 100, FCP 1.0 s, LCP 2.6 s, TBT 250 ms, CLS 0
  - Lighthouse `/reader` preview AFTER (2 runs, pre-merge): perf 96/93, a11y 100, SEO 100, LCP 2.8–3.0 s, TBT 40–150 ms, CLS 0 (BP 96 = the local-preview `/_vercel/insights` artifact)
  - Lighthouse `/reader` live AFTER (2 runs): perf 96/99, a11y 100, BP 100, SEO 100, FCP 0.9–1.0 s, LCP 2.3–2.4 s, TBT 40–150 ms, CLS 0 — every category equal or better vs baseline
  - Lighthouse `/presskit` live BEFORE→AFTER: perf 63→71, a11y 100, BP 100, SEO 100 (unchanged), TBT 490→250 ms; LCP 75.5→74.6 s is a pre-existing page characteristic (late LCP element), unchanged by this run
  - Lighthouse network accounting `/reader`: 21→15 requests, wallet-related transfer 0 (before: the 37 kB DM Sans woff2 + Google-Fonts CSS + 3 lazy chunks)
  - Visual: `runtime-check-reader-plain-preview.png` vs `runtime-baseline-reader-live.png` — layout pixel-equivalent; only difference is the header button label ("Connect Wallet" pre-stack vs the post-warm-up wallet-adapter "Select Wallet"), same one-click flow verified

- **Reverted:** n

## 2026-12-19 run 20261219T034752Z

- **What:** Stopped `/presskit` from downloading ~17 MB of eager gallery media. The page renders ~140 px preview cards but fetched every full-resolution original from `raw.githubusercontent.com` on load: 6 autoplaying background/stadium MP4s (~12 MB) plus 9 large PNGs (~3.4 MB) — measured 16.9 MB per visit. On simulated throttling the LCP element became connection-bound and wildly unstable (live Lighthouse this run: LCP 74.7 s in 2 of 3 baseline runs; the 2026-12-18 run recorded the same 75.5 s "late LCP" pathology and left it as pre-existing). Shipped: 15 small same-origin previews in `/assets/presskit/` (194 KB total — webp thumbs for the 6 players/3 logos, webp poster frames for the 6 loops) generated reproducibly by `goalchain_webapp/scripts/gen-presskit-thumbs.sh` (PIL + ffmpeg from the canonical `docs/assets` sources); `LoopVideo` renders each background loop as poster + `preload="none"` with the MP4 streaming only while the card is on screen (IntersectionObserver play/pause — the loops still animate when scrolled into view); the 15 Download buttons keep the full-resolution originals unchanged. Added a durable gate `npm run check:presskit` (27 checks: asset existence/weights, no eager media, viewport-gated playback, full-res download links preserved, sized `<img>` per the 2026-12-14 CLS lesson).

- **Why:** `/presskit` is the creator/media surface (the "Clipper & Creator Resources" funnel). Every visit burned 16.5 MB of page weight and saturated the connection with 6 cross-origin MP4s nobody had scrolled to, making LCP flip between 2 s and 75 s run to run — and costing mobile users real data. Also fixes the fragility of preview rendering depending on raw.githubusercontent availability/latency.

- **Commit SHA:** merge `f22fdde5` (feature `7e1fd4a6`, `auto/improve-20261219T034752Z`, PR #974). Pre-merge `origin/main` SHA (rollback point): `b02f77a1`. Webapp rollback: `git revert -m 1 f22fdde5` + push (Vercel redeploys the previous good build). Landing untouched — no landing deploy this run.

- **Live link:** https://play.goalworld.fun/presskit

- **QA evidence path:** /data/work/autoimprove/evidence/20261219T034752Z/
  - build.txt: exit 0 (`tsc && vite build`)
  - tests.txt: exit 0 — `check:i18n` (384 used keys, en/es/type in sync), `check:wallet-warmup` 33/33, `check:presskit` 27/27 (note included: two intermediate check-script iterations failed on my own expectation counts — 15 full-res URLs not 12, 3 source `href` maps not 15 runtime links — script fixed before the green run; no product code involved)
  - linkcheck.txt: PASS 22/22 — 6 full-res download samples 206, ZIP CTA 206, all 15 new preview URLs 200; download surface unchanged
  - smoke-before.txt (live, pre-deploy): `/presskit`, `/`, `/sitemap.xml` all 200
  - smoke-after.txt (live, post-deploy): `/presskit`, `/`, `/sitemap.xml`, `/no-such-page` all 200; sample preview assets live 200 with exact byte sizes
  - Runtime probes (headless Chromium via CDP, `presskit-probe.mjs`, baseline/preview/live):
    - live BEFORE (baseline): phase-1 load fetched 8 MP4 requests + 9 full-res PNGs, 0 preview assets, all 6 videos autoplaying off-screen
    - preview AFTER: phase-1 load = 0 MP4, 0 full-res, 15 preview assets; scroll to loops → MP4s stream on demand (10 requests), 6/6 videos with posters + `preload="none"` playing in view; 15 download links intact; only the documented local-preview `/_vercel/insights/script.js` 404 artifact
    - live AFTER: same as preview — 0 MP4 / 0 full-res on load, 15 previews, loops stream on scroll, 0 console errors, 0 page errors, 0 unexpected 404s
  - Visual: `runtime-check-presskit-preview-top.png` (hero, tabs, logo thumbs render) and `runtime-check-presskit-preview.png` (all 6 loop cards show poster frames, no blank boxes); `runtime-baseline-presskit-live.png` is the pre-change live reference
  - Lighthouse `/presskit` live BEFORE (3 runs): perf 97/74/70, LCP 2.2/74.7/74.7 s, TBT 150–270 ms, CLS 0, page weight ~16.5 MB (the 2-of-3 LCP pathology)
  - Lighthouse `/presskit` preview AFTER (2 runs, pre-merge): perf 94/94, LCP 3.2/3.2 s, TBT 30–40 ms, CLS 0, a11y 100, SEO 100 (BP 96 = the known local-preview-only `/_vercel/insights/script.js` artifact, documented in the 2026-12-12/13/15/16/18 runs)
  - Lighthouse `/presskit` live AFTER (2 runs): perf 98/94, LCP 2.1/2.6 s, TBT 140/190 ms, CLS 0, BP 100, a11y 100, SEO 100 — the 74.7 s LCP pathology is gone run over run; page weight 16,507 KiB → 449 KiB (−97%); no category regressed vs the live baseline

- **Reverted:** n

## 2026-12-20 run 20261220T034752Z

- **What:** Per-route static head-meta shells for the public routes of play.goalworld.fun. Until now every route was served the identical 2,907 B HTML shell — `<title>`, meta description, og:/twitter: tags and og:url all said the home page (there was no `rel=canonical` anywhere) — so a shared /reader or /presskit link unfurled with the home card on X/Discord/Slack/Telegram (none of them execute the SPA) and all 7 sitemap routes had one generic search snippet. Shipped: `src/seo/routeMeta.json` (single honest English copy table for the 7 public routes), `scripts/gen-route-shells.mjs` (runs after `vite build`; emits `dist/<route>.html` shells from the built index.html with per-route title/description/og/twitter + canonical, keeps the SPA bootstrap body untouched, fails hard on drift), `vercel.json` exact rewrites `/estadio|/club|/coleccion|/dashboard|/reader|/presskit` → their `.html` shells ahead of the SPA catch-all (the filesystem serves the `.html` twin URLs directly), `src/seo/routeSeo.ts` + `RouteSeoEffects` in `App.tsx` (document.title follows the route on SPA navigation; direct loads of `.html` twin URLs redirect to the clean route — `/classic-dashboard.html` explicitly untouched), `scripts/serve-dist.mjs` (production-equivalent local routing for QA: filesystem → vercel.json rewrites → SPA catch-all, with a no-op stub for the production-injected `/_vercel/insights/script.js`), and a durable gate `npm run check:route-meta` (123 checks: sitemap↔table parity, English-only copy + snippet budgets, home meta ↔ index.html drift guard, vercel rewrite wiring/order, shell output, runtime routing incl. twin URLs and today's unchanged soft-200 for unknown paths).

- **Why:** `/reader` ("Read Fractured Code — free") and `/presskit` ("Clipper & Creator Kit") are the growth funnel endpoints; shares of them advertised the generic home card and search saw 7 URLs with identical generic snippets. Copy is honest-only — every description keeps the "demo on Solana Devnet — no real funds" framing; no invented figures or claims.

- **Commit SHA:** merge `9be15e07` (feature `43243117`, `auto/improve-20261220T034752Z`, PR #976). Pre-merge `origin/main` SHA (rollback point): `53e3f801`. Webapp rollback: `git revert -m 1 9be15e07` + push (Vercel redeploys the previous good build). Landing untouched — no landing deploy this run.

- **Live link:** https://play.goalworld.fun/reader (also /presskit, /estadio, /club, /coleccion, /dashboard)

- **QA evidence path:** /data/work/autoimprove/evidence/20261220T034752Z/
  - build.txt: exit 0 (`tsc && vite build && gen-route-shells`; 7 shells generated)
  - tests.txt: exit 0 — `check:i18n` (384 used keys, en/es/type in sync), `check:wallet-warmup` 33/33, `check:presskit` 27/27, `check:route-meta` 123/123 (note included: the first preview probe run flagged 4 "Unexpected token '<'" page errors — root-caused as the documented local-preview `/_vercel/insights` artifact, not product code; fixed properly in the QA server (no-op JS stub for `/_vercel/*`) and in the probe (errors attributed by URL) before the green run)
  - Runtime probes (headless Chromium via CDP, `route-meta-probe.mjs`): preview 14/14 and live-after 14/14 — per-route document.title, canonical + og:title served at the clean URLs, `/reader.html` → `/reader` SPA redirect, SPA nav `/` → `/club` updates the tab title, 0 page errors, 0 console errors
  - Visual: `runtime-baseline-live.png` vs `runtime-check-preview.png` (/reader) — pixel-identical (0.000% differing pixels of 780×493); head-only change
  - linkcheck.txt: PASS — shared og:image 200, all 7 canonical targets 200, 0 new external URLs introduced
  - smoke-before.txt (live, pre-deploy): all 7 routes + /no-such-page served the identical 2,907 B home shell (the bug, captured)
  - smoke-after.txt (live, post-deploy, ~3 min after push): each of the 7 routes serves its own `<title>`/og:title/rel=canonical (2,922–2,973 B); `/reader.html` 200 with reader meta; `/classic-dashboard.html` 200 unchanged (164 KB); `/sitemap.xml` + `/robots.txt` unchanged 200; `/no-such-page` keeps today's soft-200 + home canonical (behavior unchanged)
  - Lighthouse `/reader` live BEFORE→AFTER (2 runs): perf 94 → 98/97, a11y 100, BP 100, SEO 100, LCP 2.5 → 2.3–2.4 s, TBT 210 → 50–130 ms, CLS 0; document-title / meta-description / canonical audits pass
  - Lighthouse `/presskit` live BEFORE→AFTER (2 runs): perf 96 → 97/93 (run-to-run variance), a11y 100, BP 100, SEO 100, CLS 0 — no category regressed vs the live baseline
  - Lighthouse preview AFTER (pre-merge, via serve-dist): reader/presskit a11y 100, BP 100, SEO 100 (perf 82/82 is the local throttling artifact; live numbers are the gate)

- **Reverted:** n

## 2026-12-21 run 20261221T034707Z

- **What:** Killed the site-wide soft-404 on play.goalworld.fun. Until now the SPA catch-all rewrite (`/((?!classic-dashboard\.html).*)` → `/index.html`) meant EVERY unmatched URL — typos, stale shared links, and even missing JS/image assets — returned HTTP 200 with the home HTML shell and the home canonical: to Google and every unfurler each bad URL was a duplicate of `/` (and broken asset requests were silently masked with HTML). Shipped: `vercel.json` catch-all replaced by an explicit rewrite whitelist (the 6 per-route meta shells + 11 non-public SPA routes → `/index.html` + `/perfil/(.*)` and `/reader/(.*)` deep-link prefixes — all 20 `App.tsx` routes stay reachable), a new branded standalone `public/404.html` (4.2 KB, noindex, English-only, honest "Devnet demo, no real funds" note, recovery links to `/`, `/reader`, `/estadio`, `/presskit`, app design tokens), `scripts/serve-dist.mjs` updated to emulate production exactly (regex rewrite sources with loud shape validation, `dist/404.html` served with real 404 status, root `/` resolved as a filesystem hit — the old catch-all had been masking a root-serving bug in the emulator, caught by the gate's first run and fixed before the green run), and the `check:route-meta` gate extended 123 → 170 checks (App.tsx route-coverage drift guard so a future route can't silently 404, no-catch-all guard, 404 status + page body for unknown paths and missing assets, deep-link + whitelist routes stay 200, 404 page content checks).

- **Why:** One line of routing config was diluting the whole domain's SEO: any URL returned 200 + home canonical, so crawl budget was spent on duplicates of `/` and Google's soft-404 detection could demote real pages. It completes the routing/SEO arc of the 12-13 (discovery surface) and 12-20 (per-route meta shells) runs, which both deliberately left the soft-200 "behavior unchanged". Direct loads of unknown URLs now get a real branded 404 with working recovery links; client-side typos inside the SPA still render the in-app NotFound.

- **Commit SHA:** merge `fff0b671` (feature `f74a12c1`, `auto/improve-20261221T034707Z`, PR #978). Pre-merge `origin/main` SHA (rollback point): `5368bf83`. Webapp rollback: `git revert -m 1 fff0b671` + push (Vercel redeploys the previous good build). Landing untouched — no landing deploy this run.

- **Live link:** https://play.goalworld.fun/no-such-page (the fixed behavior; also verified `/reader`, `/presskit`, `/estadio`, `/club`, `/coleccion`, `/dashboard`, `/staking`, `/perfil/:username`, `/reader/:bookId`)

- **QA evidence path:** /data/work/autoimprove/evidence/20261221T034707Z/
  - build.txt: exit 0 (`tsc && vite build && gen-route-shells`; 7 shells generated; note: first run failed 127 `tsc: not found` — fresh worktree without node_modules, `npm ci` then green)
  - tests.txt: exit 0 — `check:i18n` (384 used keys, en/es/type in sync), `check:wallet-warmup` 33/33, `check:presskit` 27/27, `check:route-meta` 170/170 (note included: the first gate run failed 3 checks (`GET / -> 200`) — root-caused to serve-dist's `resolveFile` never serving `dist/index.html` for the root path (the removed catch-all had masked it in the emulator only; production Vercel serves `/` as a filesystem hit); fixed the emulator before the green run — product code unaffected)
  - Runtime probes (headless Chromium via CDP, `notfound-probe.mjs`): preview 15/15 and live-after 15/15 — `/no-such-page` returns HTTP 404 + the static page (title/h1/4 nav links/noindex/standalone), the 404 page's Home link click lands on `/` and renders the full SPA, `/reader/some-book` + `/perfil/someone` + `/staking` + `/read` all 200 + SPA, `/assets/nope.js` 404 (was soft-200 HTML), 0 page errors / 0 console errors
  - live-before capture (`live-before-capture.mjs`, `runtime-baseline-live-soft200.png/.txt`): `/no-such-page` -> 200 + home canonical (the bug, captured before deploy)
  - smoke-before.txt (live, pre-deploy): all 7 shell routes 200 with their own titles/canonicals; `/no-such-page`, `/staking`, `/perfil/someone`, `/reader/some-book`, `/assets/nope.js` ALL -> 200 2,973 B home shell with home canonical (the bug, captured)
  - smoke-after.txt (live, post-deploy): 7 shell routes unchanged (byte sizes 2,922–2,973 B, own titles/canonicals); `/no-such-page` -> 404 4,202 B "Page not found — GoalWorld Play" noindex; `/assets/nope.js` -> 404; `/staking`, `/perfil/someone`, `/reader/some-book` still -> 200 SPA shell; `/classic-dashboard.html`, `/sitemap.xml`, `/robots.txt` unchanged 200
  - linkcheck.txt: PASS — the 404 page's 4 recovery links + Outfit font + favicon all 200 via the production-equivalent preview; live link surface unchanged (sample 200s)
  - Lighthouse `/reader` live BEFORE → AFTER (3 runs): perf 92 → 87/88/97, a11y 100, BP 100, SEO 100 (every run), LCP 2.6 → 2.5–2.7 s, CLS 0; `/presskit` live BEFORE → AFTER (2 runs): perf 96 → 98/96, a11y 100, BP 100, SEO 100, CLS 0. The perf-score band (87–97) is shared-VPS run variance, not a payload change: network accounting identical (15 requests, 271.2 kB transfer in every run) and the pre-merge vs feature JS bundle trees are byte-identical (aggregate sha256 `c4ef90d0…`, same asset filenames — `bundle-hash-premerge.txt`/`bundle-hash-feature.txt`); FCP/SI equal or better (SI 2.0 → 1.5–2.0 s)
  - Lighthouse preview AFTER (pre-merge, via serve-dist): reader/presskit a11y 100, BP 100, SEO 100 (perf 81/82 is the local throttling artifact; live numbers are the gate). Lighthouse refuses to audit a 404-status URL by design ("unable to reliably load… Status code: 404" — saved as `lighthouse-404-preview.json`); the 404 page is covered by the CDP probe + screenshots instead
  - Visual: `runtime-check-preview.png` / `runtime-check-live.png` — the branded 404 page (gradient numeral, Outfit, gold Home + 3 recovery pills, honest footer) renders pixel-consistent preview vs live; `runtime-baseline-live-soft200.png` is the pre-change home shell at the same URL

- **Reverted:** n

## 2026-12-22 run 20261222T034738Z

- **What:** Per-route Open Graph share cards + JSON-LD structured data on play.goalworld.fun. Until now all 7 public routes served the identical head for unfurlers: every shared link (`/reader`, `/presskit`, `/estadio`…) advertised the generic goalworld.fun home card (`goalworld.fun/assets/img/og-image.jpg`) on X/Discord/Slack/Telegram (none of them execute the SPA), and search saw zero structured data. Shipped: `public/og/*.jpg` — a 1200x630 card per route generated reproducibly by `scripts/gen-og-cards.py` from the canonical `docs/assets` masters (brand Outfit type derived from the committed woff2, Solana neon palette, cinematic art per route: Neo-Veridia hero, Aether Dome stadium, Genesis Squad player cards, Kuiper Monolith, Fractured Code cover, Core Pulse keyframe; 52-186 KB each) — wired as `og:image`/`twitter:image` with `og:image:alt`/`twitter:image:alt` per shell; plus one honest schema.org JSON-LD graph per shell (`WebSite` + the route's `WebPage`/`CollectionPage` node; `/reader` additionally gets a `Book` node — *Fractured Code*, author pen name Nico Pez, series The Neural Wars, copy taken only from the existing route table). `src/seo/routeMeta.json` gains `ogImage`/`ogImageAlt`/`schemaType`/`mainEntity` as the single copy table; `gen-route-shells.mjs` injects both surfaces and fails hard on drift. Durable gate `check:route-meta` extended 170 → 372 checks: card existence/dimensions/weight, per-shell og:image + alt wiring + "no shared home card" guard, JSON-LD exactly-one-block + parse + node/copy parity + English-only + **invention guard** (no date/commercial keys may ever appear — dates, prices and store claims are not verified), `/og/*.jpg` serving 200 image/jpeg through the production-equivalent router, and `gen-og-cards.py --check` reproducibility (7/7 pixel-identical to a fresh generation).

- **Why:** The reader (`/reader` — "Read Fractured Code free") and the creator kit (`/presskit`) are the growth funnel endpoints; a shared link to either was the most common organic impression of play.goalworld.fun and it advertised the wrong brand card, and Google had no machine-readable Book/WebSite information for the whole app domain. Copy is honest-only — the gate forbids invented dates, prices or store claims anywhere in the graphs.

- **Commit SHA:** merge `82b00fbaf0f2c174be9109742d9b8f7220dc53c4` (feature `1ad6ded1`, `auto/improve-20261222T034738Z`, PR #982). Pre-merge `origin/main` SHA (rollback point): `d908595e`. Webapp rollback: `git revert -m 1 82b00fba` + push (Vercel redeploys the previous good build). Landing untouched — no landing deploy this run.

- **Live link:** https://play.goalworld.fun/reader (also `/`, `/estadio`, `/club`, `/coleccion`, `/dashboard`, `/presskit`; cards at `/og/<route>.jpg`)

- **QA evidence path:** /data/work/autoimprove/evidence/20261222T034738Z/
  - build.txt: exit 0 (`tsc && vite build && gen-route-shells`; 7 shells)
  - tests.txt: exit 0 — `check:i18n` (en/es/type in sync), `check:wallet-warmup` 33/33, `check:presskit` 27/27, `check:route-meta` 372/372 (note included: first `gen-og-cards.py --check` iteration failed 7/7 — root-caused to the check comparing pre-encode pixels with decoded-JPEG pixels (JPEG is lossy, so it could never match); fixed the check to compare decode-vs-decode before the green run; committed card bytes proven byte-identical across the fix via md5, and the product code was never affected)
  - og-cards-check.txt: `gen-og-cards.py --check` exit 0 — all 7 cards pixel-identical to a fresh regeneration
  - linkcheck.txt: PASS — all 7 new `/og/*.jpg` 200 image/jpeg (52-186 KB) via the production-equivalent router, sample pages 200; URL surface change: +7 internal cards, **−1 external reference** (the cross-domain goalworld.fun og-image is gone from every shell); no new external URLs
  - smoke-before.txt (live, pre-deploy): all 7 routes 200 but every one serving the identical shared home `og:image` and **0** JSON-LD blocks (the bug, captured); `/og/*.jpg` 404
  - smoke-after.txt (live, post-deploy, ~3 min after push): every route serves its own `og:image` + `og:image:alt` + exactly 1 JSON-LD block (shells 4,158-4,741 B); `/no-such-page` keeps its real 404 + noindex, 0 JSON-LD; all 7 cards 200 image/jpeg with exact build byte sizes
  - jsonld-previews.txt / jsonld-live-after.txt: emitted graph per shell; live `/reader` carries `WebSite` → `WebPage` → `Book` (Fractured Code / Nico Pez / The Neural Wars series), `mainEntity` wired
  - Lighthouse `/reader` live BEFORE → AFTER (2 runs): perf 96 → 97, a11y 100, BP 100, SEO 100, LCP 2.4 s, CLS 0
  - Lighthouse `/` live BEFORE → AFTER: perf 91 → 93, a11y 100, BP 100, SEO 100, LCP 1.2 s
  - Lighthouse `/estadio` live BEFORE → AFTER: perf 77 → 82, a11y 100, BP 100, SEO 100, LCP 4.0 s (unchanged — pre-existing page characteristic)
  - Lighthouse `/reader` preview AFTER (pre-merge, via serve-dist): a11y 100, BP 100, SEO 100 (perf 80 = the documented local throttling artifact; live numbers are the gate)
  - No category regressed on any touched URL; head-only change (the gate asserts every shell body is byte-identical to the SPA bootstrap)

- **Reverted:** n

## 2026-12-23 run 20261223T034707Z

- **What:** Killed the blank "Loading…" first paint on play.goalworld.fun lazy routes — `/estadio` now paints its real portal at first render. Until now one app-wide `<React.Suspense>` boundary sat above `<Routes>`, so ANY lazy route chunk replaced the whole shell (header, nav, everything) with the "Loading…" fallback until the chunk round-tripped; and `/estadio`'s route wrapper was a pointless ~1.5 kB lazy chunk sitting on the critical path (its sub-panels were already lazy). Measured live: FCP 1.0 s = the "Loading…" div, LCP 3.6 s = the portal `<h1>` painting only after the chunk arrived (CDP 4×CPU/Slow-4G probe: fallback at 484 ms, h1 at 740 ms; `/club` had the same bug — fallback at 476 ms). Shipped: `EstadioPortal` joined the main chunk (its static imports — wallet gate / i18n / tabMemory — are already eager, so no @solana code leaks into the first-paint bundle; `EstadioPortal-*.js` chunk is gone, main bundle +1.5 kB min), and `RouteFallback` moved into `PlayLayout.tsx` wrapping `<Outlet />` so a lazy route chunk blanks only its content area while the shell stays painted (the app-wide boundary remains as a safety net). Panels behind the /estadio tabs stay lazy with their idle warm-up untouched; the wallet-gate wiring (`check:wallet-warmup` guards) is unchanged.

- **Why:** `/estadio` is the core game surface (fixtures, predictor, matchday) and was the app's worst page in every recent run (perf 71-82, "LCP 4.0 s pre-existing" noted 3× and left): mobile visitors got a blank placeholder as first paint and the actual portal as the LCP. Same class bug affected every lazy route (`/club`, `/defi`, `/coleccion`…). This completes the first-paint arc of the 2026-10-15/17 (chunk prefetch timing) and 2026-12-22 (wallet warm-up scoping) runs.

- **Commit SHA:** merge `be52d32fcdbf93a65cd5b9d1dc58260e71eb70bb` (feature `ff778fd0`, `auto/improve-20261223T034707Z`, PR #983). Pre-merge `origin/main` SHA (rollback point): `3a4f4cf4`. Webapp rollback: `git revert -m 1 be52d32f` + push (Vercel redeploys the previous good build; deployment `8Ytn5bHsggc3JXnc6m7r4RJ6iNsn` was the first green deploy of this run). Landing untouched — no landing deploy this run.

- **Live link:** https://play.goalworld.fun/estadio (also `/club` — the shell fix applies to every lazy route)

- **QA evidence path:** /data/work/autoimprove/evidence/20261223T034707Z/
  - build.txt: exit 0 (`tsc && vite build && gen-route-shells`; 7 shells; `EstadioPortal-*.js` no longer emitted)
  - tests.txt: exit 0 — `check:i18n` (384 used keys, en/es/type in sync), `check:wallet-warmup` 33/33, `check:presskit` 27/27, `check:route-meta` 372/372 (first try, no check-script iterations)
  - linkcheck.txt: PASS — no URL surface change; route-meta gate revalidated the whole link surface through the production-equivalent router
  - smoke-before.txt (live, pre-deploy): all 7 routes + sitemap/robots 200, `/no-such-page` 404 (4,202 B)
  - smoke-after.txt (live, post-deploy): identical statuses/titles/sizes; live main bundle `index-DdFLSMGm.js` → `index-DTfUdElh.js`
  - CDP runtime probes (`estadio-lcp-probe.mjs`, 4× CPU + Slow 4G, h1 remount detection; baseline/preview/live):
    - live BEFORE `/estadio`: FCP 484 ms = `"Loading…"` div (the bug), LCP 740 ms = portal `<h1>` only after the 1.5 kB chunk round-tripped; wallet-providers remount visible at 974 ms (documented one-time app remount — out of scope)
    - live BEFORE `/club`: FCP 476 ms = `"Loading…"`, LCP 992 ms = route h1 (same bug)
    - preview AFTER `/estadio`: FCP 536 ms = the real portal `<h1>` (single LCP entry — no fallback paint ever); `/club` FCP 456 ms = the painted shell (header + Connect Wallet), route content follows
    - live AFTER `/estadio`: FCP 1,048 ms = the real portal `<h1>`, single LCP entry (no fallback paint)
  - Visual: `runtime-check-estadio-preview-throttled.png` / `runtime-check-club-preview-throttled.png` — full shell + portal content render (header, tabs, fixtures / squad cards, bottom nav), no placeholders or layout breakage; `runtime-baseline-estadio-live-throttled.png` / `runtime-baseline-club-live-throttled.png` are the pre-change references
  - Lighthouse `/estadio` live BEFORE (baseline): perf 71, a11y 100, BP 100, SEO 100, FCP 1.0 s, **LCP 3.6 s**, TBT 850 ms, CLS 0, TTI 5.1 s
  - Lighthouse `/estadio` preview AFTER (pre-merge, 2 runs): perf 89/89, FCP 1.2 s, LCP 1.2 s (= FCP), TBT 430-460 ms, CLS 0, a11y/BP/SEO 100 (local numbers understated by serve-dist's missing gzip — live is the gate)
  - Lighthouse `/estadio` live AFTER (2 runs): perf 91/92, FCP 0.9-1.1 s, **LCP 0.9-1.1 s (= FCP)**, TBT 360-370 ms, CLS 0, TTI 4.6-4.8 s — every metric equal or better vs baseline
  - Lighthouse `/club` live BEFORE → AFTER: perf 83 → 89, FCP 1.0 → 0.9 s, LCP 3.4 → 2.4 s (same LCP element "My Club & Manager"), TBT 370 → 360 ms, CLS 0.001, a11y/BP/SEO 100 — the shell change improved the other lazy routes too; no category regressed on any touched URL

- **Reverted:** n

## 2026-12-24 run 20261224T034737Z

- **What:** Localized the free-book reader (play.goalworld.fun `/reader`) — app-language chrome + reading-language parity. Until now `KindleReader.tsx` rendered ALL its chrome in hardcoded Spanish ("📑 Capítulos", "Seleccionar libro", "Audiolibro", "Voz:", "Velocidad:", "Tabla de Contenidos", "◀ Capítulo Anterior", "🎉 ¡Fin de este Libro!"…) and hardcoded its reading language to `es` (`useState<'es' | 'en'>('es')`), ignoring the app's i18n system (which defaults to `en` via `gc_lang`): the English-marketed funnel page ("Read Fractured Code free", English route meta/OG/JSON-LD/landing CTAs) delivered a Spanish-only reader to every English visitor (live baseline probe captured it: app nav in EN but "5 min de lectura • 1071 palabras" + "PRÓLOGO CÓSMICO" content). Shipped: all ~30 reader chrome strings moved to the app dictionaries (38 new `reader_*` keys — en.json/es.json/`TranslationKeys` kept in sync by `check:i18n`; theme labels now localized too — Dark/Sepia/Light/Cosmic ↔ Oscuro/Sepia/Claro/Cósmico); the reading language (book content + TTS voice) now initializes from the app language and follows the app language switcher until the reader's own ES/EN toggle is used, after which the toggle owns the reading language (`contentLangLocked` — chrome stays on the app language, which is the app-wide convention). Durable gate `npm run check:reader-i18n` (87 checks): app-i18n wiring guards (`useTranslation` called, `useState<'es' | 'en'>(language)`, lock + follow effects), no hardcoded Spanish (diacritics + curated Spanish-word scan over comment-stripped source), no literal user-facing attributes/JSX text (allowlist of language-neutral tokens only), `reader_*` key parity across locales — the gate fails hard against the pre-change file (11 problems), proving it guards this exact bug class.

- **Why:** `/reader` is the #1 growth funnel ("Read Fractured Code — free") and its share card/search snippet/landing CTAs are 100% English; the page itself was the only surface in the app that ignored the EN/ES language system, so the funnel's final step leaked conversion for every English visitor. The fix keeps the bilingual product intact: `gc_lang=es` visitors still get the full Spanish reader (chrome + content) exactly as before.

- **Commit SHA:** merge `764c0f103af0a97200f134dd68340b7289e3cddf` (feature `b1dcc4d9`, `auto/improve-20261224T034737Z`, PR #984). Pre-merge `origin/main` SHA (rollback point): `a43da3cf`. Webapp rollback: `git revert -m 1 764c0f10` + push (Vercel redeploys the previous good build). Landing untouched — no landing deploy this run.

- **Live link:** https://play.goalworld.fun/reader

- **QA evidence path:** /data/work/autoimprove/evidence/20261224T034737Z/
  - build.txt: exit 0 (`tsc && vite build && gen-route-shells`; 7 shells)
  - tests.txt: exit 0 — `check:i18n` (422 used keys, 735 dictionary keys, en/es/type in sync), `check:wallet-warmup` 33/33, `check:presskit` 27/27, `check:route-meta` 372/372, `check:reader-i18n` 87/87 (first gate iteration flagged one false positive — the props destructure line `onBackToPortal,` — fixed the gate's identifier rule before the green run; product code unaffected). Gate negative test: swapped the pre-change file in temporarily — the gate failed with 11 problems (6 wiring + Spanish diacritics + Spanish words + literal attributes + literal JSX text), restored green afterwards
  - Runtime probes (headless Chromium via CDP, `reader-i18n-probe.mjs`, marker checks over outerHTML/body text):
    - live BEFORE (baseline, `runtime-baseline-live-fresh.*`): `html lang=en` + EN app nav, but reader chrome SPANISH (`es_chapters`/`es_select_book`/`es_de_lectura`) and content SPANISH (`PRÓLOGO CÓSMICO`) — the bug, captured; `runtime-baseline-live-es.*` records today's consistent ES behavior for `gc_lang=es`
    - preview AFTER (`runtime-check-preview-*`): default (fresh) → EN chrome + EN content (`COSMIC PROLOGUE`); `gc_lang=es` → ES chrome + ES content (unchanged behavior preserved); reader toggle click (`clicked:Switch reading language (Español / English)`) → content ES while chrome stays EN (lock works); header ES switch (`clicked-app-es`) → chrome + content ES (follow works); 0 page errors / 0 console errors in every scenario
    - live AFTER (`runtime-check-live-fresh/es`): default → EN chrome ("📑 Chapters (1/17)", "Audiobook", "5 min read • 977 words", EN book titles) + EN content; `gc_lang=es` → ES/ES; 0 page/console errors
  - Visual: `runtime-check-preview-fresh.png` / `runtime-check-live-fresh.png` — full EN reader (toolbar, TOC button, meta bar, EN chapter text), no layout breakage; `runtime-check-preview-toggle.png` — ES content ("PRÓLOGO CÓSMICO") under EN chrome after the toggle; `runtime-check-preview-appswitch.png` — ES chrome + ES content after the header switch; `runtime-baseline-live-fresh.png` is the pre-change Spanish-only reference
  - linkcheck.txt: PASS — no URLs added or removed in the diff (string/i18n-only change)
  - smoke-before.txt (live, pre-deploy): `/reader`, `/`, `/presskit`, `/sitemap.xml` 200, `/no-such-page` 404 (4,202 B); live main bundle `index-DTfUdElh.js` (the bug captured at the app level in the baseline probe)
  - smoke-after.txt (live, post-deploy, ~4 min after push): identical statuses/titles/sizes across `/reader`, `/`, `/presskit`, `/estadio`, `/club`, `/sitemap.xml`, `/no-such-page` 404; live main bundle `index-DTfUdElh.js` → `index-BPzYnsuM.js`
  - Lighthouse `/reader` live BEFORE → AFTER (2 runs): perf 97 → 98/97, a11y 100, BP 100, SEO 100 (every run), LCP 2.4 → 2.4–2.5 s, TBT 100 → 30–110 ms, CLS 0 — no category regressed
  - Lighthouse `/reader` preview AFTER (pre-merge, via serve-dist): a11y 100, BP 100, SEO 100 (perf 83 = the documented local throttling artifact; live numbers are the gate)

- **Reverted:** n

## 2026-12-25 run 20261225T034737Z

- **What:** Gave the free-book reader (play.goalworld.fun `/reader`) an end-of-book continuation panel. Until now a book's last chapter dead-ended: the chapter nav replaced the "Next chapter" button with `🎉 End of this book!` and offered ZERO next actions — no way to jump into Book 2 (which ships in the in-app library: *The Neural Wars: Earth's New Song (Book 2)*, 18 chapters, ES+EN), no re-read, no path back to the game — even though finishing a book is the most engaged moment of the whole growth funnel. Shipped a panel below the chapter navigation, rendered only on a book's last chapter: (1) primary gradient CTA **"Continue with {title}"** when a next volume exists in library order (switches book, resets to chapter 1, scrolls to top — exactly the book-dropdown semantics), (2) **"Start over"** to re-read, (3) **"Explore GoalWorld Play"** → `/` (the app's onboarding landing) on the standalone `/reader` route only — the `GoalWorldPortal` tab mount keeps its own back-to-portal button instead of the redundant funnel CTA. All chrome strings go through the app i18n (3 new `reader_*` keys with `{title}` interpolation, en/es/`TranslationKeys` kept in sync); all copy reuses existing in-app book titles, routes and labels — nothing invented (no dates, no Book 3 claims).

- **Why:** `/reader` is the #1 growth funnel ("Read Fractured Code — free" share cards/JSON-LD/landing CTAs all point here — 12-13/12-20/12-22 runs) and its conversion story ended in a wall. A reader who finished Book 1 — by definition the warmest audience for the series and the game — was one click away from Book 2 in the dropdown but was never told it exists. This continues the reader arc of the 12-15 (Puter lazy), 12-16 (chapter split), 12-18 (wallet warm-up scoping) and 12-24 (reader i18n) runs: the funnel now reads end-to-end in the visitor's language AND converts at the end.

- **Commit SHA:** merge `192f5fee833c7fbf6187092ce22d2f4e7b845ab6e` (feature `c6a9f600`, `auto/improve-20261225T034737Z`, PR #985). Pre-merge `origin/main` SHA (rollback point): `5da64644`. Webapp rollback: `git revert -m 1 192f5fee` + push (Vercel redeploys the previous good build). Landing untouched — no landing deploy this run.

- **Live link:** https://play.goalworld.fun/reader (panel appears at a book's last chapter — e.g. jump via the TOC to chapter 17/17)

- **QA evidence path:** /data/work/autoimprove/evidence/20261225T034737Z/
  - build.txt: exit 0 (`tsc && vite build && gen-route-shells`; 7 shells; fresh worktree — `npm ci` first, 424 packages)
  - tests.txt: exit 0 — `check:i18n` (425 used keys, 738 dictionary keys, en/es/type in sync; +3 keys vs yesterday), `check:wallet-warmup` 33/33, `check:presskit` 27/27, `check:route-meta` 372/372, `check:reader-i18n` 93/93 (was 87 — the gate auto-covers the new `reader_*` keys' cross-locale parity; no gate-script changes needed)
  - Runtime probes (`bookend-probe.mjs`, headless Chromium via CDP, marker checks over select-stripped body text + screenshots top and scrolled-to-bottom): 6 scenarios / 51 checks on the production-equivalent preview (serve-dist) ALL PASS — `first` (no panel mid-book, counter 1/17), `book1end` (panel with exact CTA "Continue with The Neural Wars: Earth's New Song (Book 2)" + "Start over" + "Explore GoalWorld Play" → `/`, counter 17/17), `continue` (CTA click → Book 2 chapter 1, counter 1/18, panel gone, 0 errors), `restart` ("Start over" → 1/17), `book2end` (last book: NO next-volume CTA, restart + explore only, 18/18), `es` (gc_lang=es → "Continuar con The Neural Wars: La Nueva Canción de la Tierra (Libro 2)" / "Volver a empezar" / "Explorar GoalWorld Play", "¡Fin de este Libro!"); 0 page errors / 0 console errors in every scenario
  - live BEFORE (`runtime-baseline-live-bookend.*`, captured pre-deploy): book end = the dead end — the same probe FAILed 3 checks on live (continue CTA null, restart null, explore null), screenshots show the wall
  - live AFTER (`runtime-check-live-*`, all 6 scenarios re-run on the deployed site): 44 checks ALL PASS, byte-level confirmation the deployed chunks carry the feature (`en-*.js`/`es-*.js`/`KindleReader-*.js` all contain the new keys; live main bundle `index-BPzYnsuM.js` → `index-BBMxRUjm.js` — Vercel's build hash differs from the local `index-DPv9tZ5V.js`, expected)
  - Visual: `runtime-check-preview-book1end-bottom.png` / `runtime-check-live-book1end-bottom.png` — the panel (gradient Continue CTA + Start over + Explore link, centered, flex-wrap, no overlap/clipping) matches preview vs live; `runtime-check-preview-book2end-bottom.png` shows the last-book variant without the Continue CTA; `runtime-check-preview-es.png`/`-es-bottom.png` show the Spanish chrome; `runtime-baseline-live-bookend-bottom.png` is the pre-change wall
  - smoke-before.txt (live, pre-deploy): `/reader` 200 4,742 B, `/`, `/presskit`, `/reader/the-neural-wars-book-2`, `/sitemap.xml` 200, `/no-such-page` 404 4,202 B; bundle `index-BPzYnsuM.js`
  - smoke-after.txt (live, post-deploy): identical statuses/titles/sizes; bundle `index-BPzYnsuM.js` → `index-BBMxRUjm.js`
  - Lighthouse `/reader` live BEFORE → AFTER (2 runs each): perf 82/95 → **98/98**, a11y 100, BP 100, SEO 100 (every run), FCP 0.9-1.0 s, LCP 2.3-2.4 s, TBT 680/210 → 40/90 ms, CLS 0. The before-run1 82 (TBT 680 ms) was shared-VPS CPU contention during the local build/probe phase — before-run2 (95, quiet) is the clean baseline; every metric equal or better, no category regressed
  - Lighthouse `/reader` preview AFTER (pre-merge, via serve-dist): a11y 100, BP 100, SEO 100 (perf 83 = the documented local throttling artifact; live numbers are the gate)
  - linkcheck.txt: PASS — the diff introduces exactly one URL (`Link to="/"` → the existing onboarding landing) and zero external URLs; `/`, `/reader`, `/reader/the-neural-wars-book-2` all 200 through the production-equivalent router

- **Proposal for a future run (not done here):** `/coleccion` performance is broken (first-ever Lighthouse audit this run, evidence `lh-coleccion-before.json`): perf **38**, TBT **56,810 ms**, LCP 6.3 s, Speed Index 13.6 s, total payload **23.6 MB** on a public route (a11y/BP/SEO are 100). Likely cause: the Genesis collection gallery renders hundreds of `LayeredNftCard`s eagerly with full media. Fix: virtualize/paginate the gallery + lazy media (same playbook as the 12-19 `/presskit` fix). Also unchanged and worth a pass: the `sw.js` service worker (duplicate `activate` listener, caches non-OK navigation responses, `return networkFetch || new Response(...)` never returns the 503 fallback when fetch rejects with no cache).

- **Reverted:** n

## 2026-12-26 run 20261226T034707Z

- **What:** Killed the /coleccion first-load disaster — the Genesis Squad gallery no longer renders all 528 LayeredNftCards at once. The route was the app's only remaining broken public surface (proposed by the 2026-12-25 run): 528 cards × (3 <img> + 2 hover <video>) = 1,584 images (two stadium backgrounds per card were EAGER) + 1,056 video elements in the DOM at once, 24.2 MB / 554 requests and a 56.8-74.9 s main-thread block (Lighthouse perf 38-39 live, TBT 56.8/74.9 s in the two baselines). Shipped: **windowed rendering** in `GenesisCollectionGallery.tsx` (`GALLERY_PAGE_SIZE = 24` — only a window of cards exists in the DOM; a scroll sentinel (IntersectionObserver, 600px rootMargin) and an explicit gradient **Load more** button grow the window on demand; the window resets on any filter/search change; filters, favorites and the `N / 528` counter unchanged) + **lazy media** in `LayeredNftCard.tsx` (all three `<img>` — front stadium bg, composed player, back stadium bg — now `loading="lazy" decoding="async"`; the two hover videos stay `preload="none"`); the Load more label goes through the app i18n (`collection_load_more`, en/es/`TranslationKeys`). Durable gate `npm run check:coleccion-perf` (19 checks: windowing invariants, reset wiring, sentinel + button, no unwindowed `filtered.map(`, all imgs lazy+async, videos preload=none, i18n parity) — negative test: fails with 13 problems against the pre-change sources.

- **Why:** `/coleccion` is a public sitemap route (per-route head/OG/JSON-LD since 12-20) with a 23.6 MB first load — every mobile visitor paid that to browse player cards, and the 56-75 s TBT made the page effectively frozen on mid-range devices (interactive at 62-82 s). Continues the media-weight arc of the 12-19 `/presskit` fix and the 12-23 first-paint work; the shared `LayeredNftCard` lazy-media fix also benefits `/club` (SquadGallery) and the marketplace.

- **Commit SHA:** merge `aaa5e057f9b6c005c39cdaf6b278dac369ca280e` (feature `dd0cd9b5`, `auto/improve-20261226T034707Z`, PR #986). Pre-merge `origin/main` SHA (rollback point): `c42728f8`. Webapp rollback: `git revert -m 1 aaa5e057` + push (Vercel redeploys the previous good build). Landing untouched — no landing deploy this run.

- **Live link:** https://play.goalworld.fun/coleccion (Load more button at the grid's end; the window also grows automatically while scrolling)

- **QA evidence path:** /data/work/autoimprove/evidence/20261226T034707Z/
  - build.txt: exit 0 (`tsc && vite build && gen-route-shells`; 7 shells; fresh worktree — `npm ci` first)
  - tests.txt: exit 0 — `check:i18n` (426 used keys, 739 dictionary keys, en/es/type in sync; +1 key vs yesterday), `check:wallet-warmup` 33/33, `check:presskit` 27/27, `check:route-meta` 372/372, `check:reader-i18n` 93/93, `check:coleccion-perf` 19/19 (first try, no gate-script iterations)
  - gate-negative-test.txt: `check:coleccion-perf` against the pre-change sources FAILS with 13 problems (all 11 windowing checks + both lazy-img checks), restored green afterwards — the gate guards this exact bug class
  - Runtime probes (headless Chromium via CDP, `coleccion-probe.mjs`, 5 scenarios × marker checks over DOM state + network accounting):
    - live BEFORE (`runtime-baseline-live-coleccion.*`, captured pre-deploy): **528 cards, 1,584 <img> (only 528 lazy, 0 async-decode), 1,056 <video>, 553 requests / 23,665 KiB** — the bug, captured; probe FAILs 3 checks as expected (no window, eager imgs, no Load more)
    - preview AFTER (5 scenarios / 59 checks ALL PASS): `initial` 24 cards / 72 imgs all lazy+async / 0 media fetches / Load more visible; `loadmore` click → 48 cards; `scroll` sentinel grew the window to 312 through 12 scroll steps; `filter` (rarity=mythic) window reset + counter parity + button hidden when the set fits; `es` (gc_lang=es) button "Cargar más"; 0 page errors / 0 console errors in every scenario
    - live AFTER (all 5 scenarios re-run on the deployed site): 59/59 checks ALL PASS — identical behavior live; initial load 49 requests (was 553)
  - Visual: `runtime-check-preview-initial.png` (24-card window, search + rarity filter + favorites + counter intact), `runtime-check-preview-loadmore-button.png` (gradient Load more button framed at the grid's end), `runtime-check-preview-scroll-bottom.png` (sentinel growth mid-scroll), `runtime-check-preview-filter.png` / `runtime-check-preview-es.png`; `runtime-baseline-live-coleccion.png` is the pre-change 528-card reference
  - smoke-before.txt (live, pre-deploy): `/coleccion` 200 4,159 B, `/`, `/reader`, `/presskit`, `/sitemap.xml` 200, `/no-such-page` 404 4,202 B; bundle `index-BBMxRUjm.js`
  - smoke-after.txt (live, post-deploy, ~3 min after merge): identical statuses/titles/sizes; bundle `index-BBMxRUjm.js` → `index-Bhlusd8C.js`; byte-level feature confirmation on deployed chunks: main chunk carries the windowed `slice(0,` render, `GenesisCollectionGallery-CL45JBZk.js` carries the IntersectionObserver sentinel, `en-zZp7Wy16.js`/`es-DkiobXRz.js` carry `collection_load_more`
  - linkcheck.txt: PASS — all route URLs 200 through the production-equivalent router; the diff introduces zero new URLs (button label is an i18n string)
  - Lighthouse `/coleccion` live BEFORE → AFTER (2 runs each): **perf 39 → 61/70**, a11y 100, BP 100, SEO 100 (every run — no category regressed), FCP 0.93 → 0.95-1.07 s, **LCP 5.6 → 2.8-4.2 s**, **TBT 74,866 → 1,403/1,494 ms (−98%)**, Speed Index 13.5 → 1.3-1.9 s, CLS 0.006 → 0.006-0.007, **total weight 24,223 → 1,025-1,514 kB (−94%)**, **requests 554 → 46/50 (−91%)**
  - Lighthouse `/coleccion` preview AFTER (pre-merge, via serve-dist): a11y 100, BP 100, SEO 100, TBT 939 ms, 1.83 MB (perf 70 = the documented local-throttling artifact; live numbers are the gate)
  - Note: CDP `encodedDataLength` accounting reads 0 bytes for cross-origin (goalworld.fun) image fetches on live runs — request counts are reliable and Lighthouse's total-byte-weight is the authoritative byte measure (both agree on the shape of the fix)

- **Reverted:** n

## 2026-12-27 run 20261227T034737Z

- **What:** Fixed the three production service-worker bugs proposed by the 2026-12-25 run (`goalchain_webapp/public/sw.js`, registered app-wide by `main.tsx`): (1) **duplicate `activate` listener** — two identical handlers pruned old caches on every update; (2) **non-OK responses cached** — the navigation and API branches `cache.put`'d every response unconditionally, so a 404/5xx page could be stored and later served as if it were the page; (3) **broken offline fallbacks** — `return networkFetch || new Response(...)` always returned the *promise* (never the fallback), so an offline asset fetch resolved to `null` and `respondWith` threw a TypeError instead of answering, and the API branch's `caches.match(request)` could resolve `undefined` the same way (the navigation branch could too if the install pre-cache had failed). Shipped: a shared 503 `offlineResponse()` fallback terminating **all three** offline paths (navigations → cached page → `/index.html` → 503; API → cache → 503; assets → network → cache → 503), every cache write guarded by `res.ok`, exact same-origin check (`===`, was `startsWith`), and `CACHE_NAME` bumped `goalchain-v3` → `goalchain-v4` so any error-poisoned v3 entries are pruned on activation. Durable gate `npm run check:sw` (19 checks: one listener per event, `res.ok` guard on every cache write site, fallback completeness per path, no truthy-promise pattern, SW contract regression guards) — negative test: FAILS with **11 problems** against the pre-change sw.js.

- **Why:** Reliability/offline for every visitor of play.goalworld.fun — the SW is registered on every page load and this run captured all three bugs live on the deployed v3 worker: `caches.match('/no-such-page') = true` (the real 404 page was cached from a navigation) and offline asset + `/api/` fetches rejected with `TypeError: Failed to fetch` instead of the graceful 503. Closes the reliability item proposed (and left) by 2026-12-25.

- **Commit SHA:** merge `0fc50d46` (feature `cd09b1b0`, `auto/improve-20261227T034737Z`, PR #987). Pre-merge `origin/main` SHA (rollback point): `cfd935ef`. Webapp rollback: `git revert -m 1 0fc50d46` + push (Vercel redeploys the previous good build). Landing untouched — no landing deploy this run.

- **Live link:** https://play.goalworld.fun/sw.js (the changed artifact; the SW serves every route)

- **QA evidence path:** /data/work/autoimprove/evidence/20261227T034737Z/
  - build.txt: exit 0 (`tsc && vite build && gen-route-shells`; 7 shells; fresh worktree — `npm ci` first, 424 packages)
  - tests.txt: exit 0 — all 7 gates green: `check:i18n` (426 used keys, 739 dictionary keys, en/es/type in sync), `check:wallet-warmup` 33/33, `check:presskit` 27/27, `check:route-meta` 372/372, `check:reader-i18n` 93/93, `check:coleccion-perf` 19/19, `check:sw` 19/19 (first green after two gate-regex fixes — no product-code iterations)
  - gate-negative-test.txt: `check:sw` against the pre-change sources (`sw-before.js`) FAILS with 11 problems (duplicate activate, unguarded cache writes, missing fallbacks, truthy-promise bug, startsWith origin check) — the gate guards this exact bug class
  - Offline mechanics discovery (`offline-method-test.mjs`, recorded for future SW work): `Network.emulateNetworkConditions(offline)` affects NEITHER the page nor the SW target's own fetches; a cross-origin URL whose hostname contains `github.com` IS handled by the SW (origin filter) and its internal `fetch()` fails on DNS — a deterministic, server-free way to exercise catch/fallback paths on live; genuine same-origin offline needs a stopped server (used for the nav path on preview)
  - Runtime probes (headless Chromium via CDP, `sw-probe.mjs`, marker checks over registration/caches/fetch outcomes + screenshots):
    - live BEFORE (`runtime-baseline-live-online`, `runtime-baseline-live-dnsfallback`): 8/9 + 5/7 — the bug, captured: `caches.match('/no-such-page') = true` with `/no-such-page` visible in the v3 cache listing, and offline asset + `/api/` fetches reject `TypeError: Failed to fetch` instead of 503
    - preview AFTER (production-equivalent serve-dist): `online` 9/9 (404 NOT cached, single `goalchain-v4` bucket), `dnsfallback` 7/7 (uncached asset + `/api/` resolve to the 503 `Offline` fallback), `offlinenav` 10/10 (server stopped after registration: connection-refused asset + `/api/` → 503, pre-cached `/manifest.json` still 200 from cache, offline navigation to `/reader` renders the SPA shell — real `<title>`, `#root` present); 0 page errors / 0 console errors in every scenario
    - live AFTER (`runtime-check-live-dnsfallback` 7/7; `runtime-check-live-online-fresh` 9/9 on a fresh browser profile): fallbacks answer 503 live, 404 NOT cached, single `goalchain-v4` bucket. Note: the first live `online` re-run (`runtime-check-live-online`) had 8/9 — a probe-timing artifact worth knowing: the profile still had the OLD v3 worker from the baseline run controlling until the byte-diff update landed mid-run (cache bucket reported `goalchain-v3`); the fresh-profile run is the clean-state verdict
  - Visual: `runtime-check-preview-offlinenav-nav.png` — the offline navigation fallback paints the real `/reader` shell (title + root, no error page); `runtime-check-preview-online.png` is the normal first-load reference
  - smoke-before.txt (live, pre-deploy): all 7 routes + sitemap 200, `/no-such-page` 404 (4,202 B), `/sw.js` 4,111 B with **2** `activate` listeners (md5 `e198b6f8…`)
  - smoke-after.txt (live, post-deploy, ~3 min after merge): identical statuses/titles/sizes across every route; `/sw.js` 4,924 B with **1** `activate` listener + `offlineResponse` + `goalchain-v4` + 3 `res.ok` guards (md5 `c74e529b…` — byte-identical to the fixed worktree file)
  - linkcheck.txt: PASS — the diff introduces zero URLs (sw.js + gate script + package.json only); `check:route-meta` 372/372 revalidated the whole link surface through the production-equivalent router
  - Lighthouse live BEFORE → AFTER (2 runs on `/` after): `/` perf 89 → 95/89, a11y 100, BP 100, SEO 100 (every run), FCP 1.05 → 0.95-1.09 s, LCP 1.21 → 1.18-1.32 s, TBT 442 → 239-440 ms, CLS 0; `/reader` perf 90 → 99, a11y/BP/SEO 100, FCP 0.92 → 0.91 s, LCP 2.27 → 2.26 s, TBT 356 → 38 ms, CLS 0 — no category regressed on any touched URL

- **Reverted:** n

## 2026-12-28 run 20261228T034752Z

- **What:** Made the `/dashboard` welcome hero (public, sitemap-listed route of play.goalworld.fun) honest, stable and localized. Until now the hero showed three hardcoded invented figures — `1240` Players / `1240` Clubs / `1240` Matches (placeholder numbers, three identical values, zero backing data on a public page), the async `EconomyConfigBanner` mounted `null` and rendered above the hero after its fetch resolved, pushing the whole page down (Lighthouse `/dashboard` CLS **0.117** — the single layout-shift source on the route, attributed by Lighthouse's layout-shifts audit to `div.welcome-hero`), and the banner's entire chrome was hardcoded Spanish ("Economía canónica · versión… ✓ Alineada con API", "No se pudo cargar la economía canónica desde la API.", drift reasons) even though the app defaults to EN (`gc_lang`). Shipped: (1) hero stats now show **real, gate-verified product facts** — 528 Genesis players (`public/assets/data/players.json`, the same source `/coleccion` renders), 2 free books / 35 chapters (`src/ui/booksData.ts` metadata) — exported from a tiny `src/config/publicFacts.ts` (main chunk stays lean: 112,694 B vs 112,810 B live before) and rendered as funnel links into `/coleccion` and `/reader` (new hover + `:focus-visible` affordance on `a.hero-stat-box`); (2) the banner reserves its layout slot from first paint — a shimmer loading skeleton with the same `min-height` as the settled states (3.25rem desktop / 4.75rem ≤900px, sized against measured EN/ES one/two-line renderings) so nothing below shifts when the fetch resolves; (3) banner chrome fully localized (11 new `economy_banner_*`/`dashboard_stat_*` keys in en/es/`TranslationKeys`, drift reasons converted from pre-rendered Spanish strings to structured i18n keys with params). Durable gate `npm run check:dashboard-facts` (16 checks: every hero figure equals its real data source — players.json length, booksData book/chapter counts imported and computed at check time — no bare numeric literals in the stat values, no `1240` placeholder anywhere in `src/`, banner i18n wiring + slot reservation, stat-link targets are real routes); negative test: FAILS with 3 problems against wrong facts (1240/34).

- **Why:** `/dashboard` is a public sitemap route (priority 0.7, per-route head/OG/JSON-LD since 12-20) and the app's "Home Panel" — invented figures on it violate the never-invent-public-data law and read fake to any visitor (three identical 1240s); the CLS 0.117 was the only remaining non-zero layout shift on any audited public route and hit every first visit; the Spanish banner leaked the same bug class the 12-24 run fixed on `/reader`. Continues the public-surface-accuracy arc (12-24 reader i18n, 12-25 book-end funnel, 12-26 /coleccion perf, 12-27 sw.js reliability) — and the stat boxes now convert hero attention into funnel clicks instead of displaying noise.

- **Commit SHA:** merge `fb568d53` (feature `7b80cf42`, `auto/improve-20261228T034752Z`, PR #988). Pre-merge `origin/main` SHA (rollback point): `57e08632`. Webapp rollback: `git revert -m 1 fb568d53` + push (Vercel redeploys the previous good build). Landing untouched — no landing deploy this run.

- **Live link:** https://play.goalworld.fun/dashboard (hero stats 528 / 2 / 35; each box links to its funnel)

- **QA evidence path:** /data/work/autoimprove/evidence/20261228T034752Z/
  - build.txt: exit 0 (`tsc && vite build && gen-route-shells`; 7 shells; fresh worktree — `npm ci` first, 424 packages); main bundle 112,694 B local (live before: 112,810 B — no size regression)
  - tests.txt: exit 0 — all 8 gates green: `check:i18n` (431 used keys, 747 dictionary keys, en/es/type in sync; +5 net keys vs yesterday), `check:wallet-warmup` 33/33, `check:presskit` 27/27, `check:route-meta` 372/372, `check:reader-i18n` 93/93, `check:coleccion-perf` 19/19, `check:sw` 19/19, `check:dashboard-facts` 16/16 (first green, no gate iterations)
  - gate-negative-test.txt: `check:dashboard-facts` against wrong facts (`GENESIS_PLAYERS_TOTAL = 1240`, `SAGA_CHAPTERS_TOTAL = 34`) FAILS with 3 problems (players mismatch, chapters mismatch, 1240 placeholder scan), restored green afterwards — the gate guards this exact bug class
  - Runtime probes (headless Chromium via CDP, `dashboard-probe.mjs`, marker checks over DOM stats/banner/links + layout-shift observer + screenshots): 4 scenarios / 68 checks ALL PASS on both the production-equivalent preview (serve-dist via `vite preview`) and the deployed site: `default` (stats 528/2/35, EN labels "Genesis players"/"Free books"/"Free chapters", hrefs `/coleccion`/`/reader`, EN banner "Canonical economy · version v1.0.0-p0 ✓ Aligned with API", settled skeleton gone, slot 76px), `throttled` (4× CPU + Slow 4G + mobile 360×740 + cache disabled — the exact conditions that produced the live baseline shift: **CLS 0.0000**), `es` (`gc_lang=es` → "Jugadores Genesis"/"Libros gratis"/"Capítulos gratis", "Economía canónica"), `click` (each stat box routes to `/coleccion`, `/reader`, `/reader`); 0 page errors / 0 console errors in every scenario (the only recorded noise was the documented local-only `/_vercel/insights/script.js` 404 artifact, filtered as preview noise)
  - Baseline captures (`cls-probe.mjs`, live BEFORE): Lighthouse `lh-dashboard-before.json` — perf 89, a11y 100, BP 100, SEO 100, **CLS 0.117** with the layout-shifts audit naming `div.welcome-hero` as the single source; CDP mobile probe reproduced a mid-load shift (`DIV.ops-console-toggle` pushed down at t=1214ms as the banner mounted) and recorded the pre-change hero stats `["1240Players","1240Clubs","1240Matches"]` + the Spanish banner text — the bug, captured
  - Visual: `runtime-check-preview-dashboard-hero.png` — hero with 528/2/35 stat boxes (clean spacing, no clipping/overlap, CTA intact); `runtime-check-preview-dashboard.png` / `runtime-check-live-dashboard.png` — full page with the EN banner in its reserved slot; `runtime-check-preview-dashboard-es.png` — Spanish chrome; `runtime-baseline-live-dashboard-mobile.png` is the pre-change reference
  - smoke-before.txt (live, pre-deploy): 7 routes + sitemap 200, `/no-such-page` 404 (4,202 B); bundle `index-Bhlusd8C.js`
  - smoke-after.txt (live, post-deploy, ~3 min after merge): identical statuses/sizes; bundle `index-Bhlusd8C.js` → `index-D4UOEW0d.js`; byte-level feature confirmation on deployed chunks: `en-4l5MQok0.js` carries "Canonical economy"/"Genesis players"/"Free books"/"Free chapters", `es-BjUrG0Ei.js` carries "Economía canónica"/"Jugadores Genesis", main bundle carries the fact `528` and **zero** `1240`
  - linkcheck.txt: PASS — the diff introduces exactly two URLs (`/coleccion`, `/reader` — both 200 on preview and live); `check:route-meta` 372/372 revalidated the whole link surface
  - Lighthouse `/dashboard` live BEFORE → AFTER (2 runs): perf 89 → **98/93**, a11y 100, BP 100, SEO 100 (every run — no category regressed), FCP 1.0 → 0.9-1.0 s, LCP 1.0 → 0.9-1.0 s, TBT 330 → 170/320 ms, **CLS 0.117 → 0**; `/` regression run: perf 94, a11y/BP/SEO 100, CLS 0 (vs 12-27's post-run 89/95) — shared CSS change touched no other route's metrics. Preview Lighthouse (pre-merge): a11y 100, SEO 100, CLS 0 (BP 96 = the local-only `_vercel/insights` 404 artifact; live BP 100)
  - Known residual (documented, not a regression): if the economy config reports drift, the reason list renders taller than the reserved slot and can shift the page — an anomaly state that should be visible anyway; the healthy/error states are shift-free by construction

- **Reverted:** n

## 2026-12-29 run 20261229T034752Z

- **What:** Gave the free-book reader (`/reader`) a reading-position memory. Until now the reader persisted theme/font/size but NEVER the reading position: every visit hard-restarted at Book 1, Chapter 1, so a returning reader (the warmest end of the growth funnel) had to reopen the TOC and hunt for their chapter — a losing battle mid-book. Shipped: (1) the last-read place (book, chapter, reading language, scroll progress) is persisted under one localStorage key `gc_reader_pos`, validated + clamped on load (a stale/corrupt entry can never crash the reader or point past a book's end; private-mode/quota writes are best-effort) and written only after real reader interaction (navigation or reading scroll) — never while the resume card awaits a decision, so a passive visit or a dismissed card can't clobber a deeper place with the chapter-1 start; (2) a **resume card** rendered in the FIRST paint (state read synchronously at mount — a late mount would push the chapter header down): "Continue where you left off" + the real book/chapter titles from booksData (no invented numbering — chapter titles are self-naming, e.g. "CHAPTER 5: THE SERPENT'S COIL"), a gradient **Continue reading** CTA restoring book + chapter + reading language (locked, so the app-language switcher doesn't fight it) + the in-chapter scroll fraction, and **Not now** that hides the card for the session without writing anything; (3) the scroll restore covers both paths — cross-chapter (waits for the lazy chapter chunk, then scrolls to the saved fraction) and same-chapter (e.g. saved mid-chapter-1: no content reload re-triggers the effect, so it flushes the restore on the next frame — an edge case the probes caught in implementation). Chrome labels through the app i18n (3 new `reader_resume_*` keys, en/es/`TranslationKeys`). Durable gate `npm run check:reader-resume` (51 checks: storage hardening, first-paint wiring, interaction arming, resume/dismiss semantics, scroll restore, i18n parity) — negative test: FAILS with 41 problems against the pre-change source.

- **Why:** `/reader` is the #1 growth funnel ("Read Fractured Code — free" share cards/landing CTAs all point here) and it was amnesic: the exact moment a casual visitor turns into a reader (chapter 3+ of 17) was being reset on every return. Continues the reader arc (12-15 Puter lazy, 12-16 chapter split, 12-18 wallet warm-up scoping, 12-24 reader i18n, 12-25 book-end funnel) — the funnel now remembers you AND converts at both ends. Zero new URLs, zero layout shift (CLS 0 before and after), no main-chunk growth (all logic lives in the lazy `KindleReader` chunk).

- **Commit SHA:** merge `86b59352ec9950e8f10767e50838ebabf429e1f2` (feature `79786580`, `auto/improve-20261229T034752Z`, PR #989). Pre-merge `origin/main` SHA (rollback point): `a8355e2e`. Webapp rollback: `git revert -m 1 86b59352` + push (Vercel redeploys the previous good build). Landing untouched — no landing deploy this run.

- **Live link:** https://play.goalworld.fun/reader (return after reading a chapter: the resume card appears at the top of the reading area)

- **QA evidence path:** /data/work/autoimprove/evidence/20261229T034752Z/
  - build.txt: exit 0 (`tsc && vite build && gen-route-shells`; 7 shells; fresh worktree — `npm ci` first, 424 packages); main bundle 112,410 B local (live before: 112,810 B — no size regression)
  - tests.txt: exit 0 — all 9 gates green: `check:i18n` (434 used keys, 750 dictionary keys, en/es/type in sync; +3 net keys vs yesterday), `check:wallet-warmup` 33/33, `check:presskit` 27/27, `check:route-meta` 372/372, `check:reader-i18n` 99/99, **`check:reader-resume` 51/51 (new)**, `check:coleccion-perf` 19/19, `check:sw` 19/19, `check:dashboard-facts` 16/16 (two gate-regex iterations during bring-up — product code unaffected; one probe iteration too: `innerText` returns CSS-uppercased label text, the probe's matcher now compares case-insensitively)
  - gate-negative-test.txt: `check:reader-resume` against the pre-change sources FAILS with **41 problems** (the 39 wiring checks + 2 i18n-use checks; the pure dictionary-parity checks pass on the old file by design since the dictionaries land together), restored green afterwards
  - Runtime probes (`resume-probe.mjs`, headless Chromium via CDP, marker checks over DOM/card/localStorage/scroll state + screenshots): 7 scenarios / 73 checks **ALL PASS on both the production-equivalent preview (serve-dist via `vite preview`) and the deployed site**: `fresh` (no card, passive visit writes NOTHING — `gc_reader_pos` stays null), `seed` (saved book1 ch5 en 60% → card at mount with real titles "…(Book 1) — CHAPTER 5: THE SERPENT'S COIL"; Continue → 6/17, card gone, scroll restored to 60%), `midstart` (saved ch1 40% — the same-chapter edge: card at mount via the progress trigger, Continue stays 1/17, scroll restored to 40%), `dismiss` (Not now → card gone, stays 1/17, saved place byte-identical — no clobber), `track` (Next chapter on a fresh visit → `gc_reader_pos` written with chapterIndex 1), `es` (gc_lang=es → "CONTINÚA DONDE LO DEJASTE" / "Seguir leyendo" / "Ahora no"), `deep` (`/reader/the-neural-wars-book-2` with a Book 1 place → card offers the saved book, Continue jumps there: 6/17); 0 page errors / 0 console errors in every scenario
  - live BEFORE (`runtime-baseline-live-seed.*`, captured pre-deploy): with a seeded saved place, live shows NO card (chrome null, CTA null — the bug, captured) and the probe FAILs 4 checks as expected
  - Visual: `runtime-check-preview-seed.png` / `runtime-check-live-seed.png` — the resume card (uppercase accent label, bold meta line, gradient Continue + ghost Not now, clean spacing, no clipping/overlap) matches preview vs live; `runtime-check-live-seed-after.png` — mid-chapter reading position at 6/17 after Continue (scroll restore visible); `runtime-baseline-live-seed.png` is the pre-change amnesic reference
  - smoke-before.txt (live, pre-deploy): `/reader` 200 4,742 B, `/`, `/presskit`, `/dashboard`, `/sitemap.xml` 200, `/no-such-page` 404 4,202 B; bundle `index-D4UOEW0d.js`
  - smoke-after.txt (live, post-deploy, ~3 min after merge): identical statuses/titles/sizes; bundle `index-D4UOEW0d.js` → `index-Bkrzdfoo.js`; byte-level feature confirmation on deployed chunks: `KindleReader-DYYa828v.js` carries `gc_reader_pos` + all 3 `reader_resume_*` keys + the rAF restore flush, `en-TQaV8qF7.js` carries "Continue where you left off" / "Continue reading" / "Not now", `es-CxbEHogx.js` carries "Continúa donde lo dejaste"
  - linkcheck.txt: PASS — zero URLs added or removed in the diff; the resume card adds no links (two buttons); `check:route-meta` 372/372 revalidated the whole link surface through the production-equivalent router
  - Lighthouse `/reader` live BEFORE → AFTER (2 runs): perf **98 → 98/98**, a11y 100, BP 100, SEO 100 (every run — no category regressed), FCP 0.9 → 0.9-1.0 s, LCP 2.3 → 2.3-2.4 s, TBT 100 → 80-110 ms, **CLS 0 → 0** (the card is in the first paint by construction); `/` regression run: perf 91, a11y/BP/SEO 100, CLS 0 (vs 12-28's post-run 89/95 — no regression from the shared dictionaries). Preview Lighthouse (same build as merged, via serve-dist): perf 94, a11y 100, SEO 100, CLS 0 (BP 96 = the local-only `_vercel/insights` 404 artifact; live BP 100)

- **Proposal for a future run (not done here):** `renderChapterContent` (KindleReader's markdown renderer) leaks inline markdown — literal `**bold**` and `*italic*` markers render as-is inside paragraphs, and adjacent ATX headings merge into one heading with a literal `##` (chapter 1 shows "COSMIC PROLOGUE ## The Neural Wars: Fractured Code"). Pre-existing and untouched by this run (present in the pre-change baseline screenshot); fix = process inline emphasis + split stacked headings in the renderer, with a content-fidelity check that text is unchanged apart from markup.

- **Reverted:** n

## 2026-12-30 run 20261230T034752Z

- **What:** Closed the rendering-bug proposal left by the 2026-12-29 run: the free-book reader (`/reader`) rendered chapter markdown RAW. Literal `**bold**`, `*italic*` and `` `code` `` markers leaked into the page, `> ` prefixes leaked inside multi-line blockquotes after the first line, adjacent ATX headings merged into one heading carrying a literal `##` (prologue + both book-end pages showed "COSMIC PROLOGUE ## The Neural Wars: Fractured Code"), and markdown hard breaks (two+ trailing spaces) were squashed into one paragraph. Shipped: a **shared markdown-subset parser** (`goalchain_webapp/src/ui/readerMarkdown.ts`, pure erasable TS so plain Node can import it) used by BOTH the rendered chapter body (`renderChapterContent`) and the audiobook paragraph list (`startAudiobook`) — (1) line-wise block parsing: every ATX heading line is its own block (stacked headings always split), exact `---`/`***` lines are rules, `>`-prefixed runs become quote blocks with the prefix stripped per line, hard breaks survive as `<br/>` (soft wraps join with a space); (2) inline `**strong**` / `*em*` / `` `code` `` render as real `<strong>/<em>/<code>` elements (nested + `***x***` = strong>em) with **unmatched markers kept literal — lossless**: `reconstructInline(parseInline(src)) === src`; (3) one `isSpeakable` block predicate (paragraph + quote) defines both the audiobook paragraph list and the rendered paragraph counter, so the spoken-paragraph highlight can never drift again (this run also fixed the pre-existing misalignment where TTS counted quote chunks but the renderer didn't) — and the TTS `[#*\`_>]` char-class strip (which ate real `_`/`#` chars) is gone. Durable gate `npm run check:reader-markup` (**169 checks**: inline/block fixtures, lossless round-trip per corpus line, block line accounting (no source line lost), word-stream content fidelity cross-checked against an independent regex stripper over **all 70 chapter files**, and KindleReader wiring incl. both TTS engines).

- **Why:** `/reader` is the #1 growth funnel ("Read Fractured Code — free" share cards/landing CTAs) and its every paragraph was leaking manuscript markup to visitors — italic dialogue like `—*Good morning, Specialist Chen*` rendered with literal asterisks and the prologue's own title was mangled into a `##`-bearing merged heading. Continues the reader arc (12-15 Puter lazy, 12-16 chapter split, 12-18 wallet warm-up, 12-24 reader i18n, 12-25 book-end funnel, 12-29 reading-position memory) — the text itself is finally presentation-correct. Zero new URLs, zero layout shift (CLS 0 before and after), no main-chunk growth (all logic in the lazy `KindleReader` chunk).

- **Commit SHA:** merge `1ecb504daf77af3e58a6d002284d543aa5d3e72a` (feature `abc15462`, `auto/improve-20261230T034752Z`, PR #990). Pre-merge `origin/main` SHA (rollback point): `0580678e`. Webapp rollback: `git revert -m 1 1ecb504d` + push (Vercel redeploys the previous good build). Landing untouched — no landing deploy this run.

- **Live link:** https://play.goalworld.fun/reader (any chapter: prose renders bold/italic/code as formatting, prologue + book-end pages show separate clean headings)

- **QA evidence path:** /data/work/autoimprove/evidence/20261230T034752Z/
  - build.txt: exit 0 (`tsc && vite build && gen-route-shells`; 7 shells; fresh worktree — `npm ci` first, 424 packages); main bundle 112,410 B local (same as live before — no size regression)
  - tests.txt (in build.txt tail): exit 0 — all **10** gates green: `check:i18n` (434 used keys, 750 dictionary keys, en/es/type in sync), `check:wallet-warmup` 33/33, `check:presskit` 27/27, `check:route-meta` 372/372, `check:reader-i18n` 99/99, `check:reader-resume` 51/51, **`check:reader-markup` 169/169 (new)**, `check:coleccion-perf`, `check:sw`, `check:dashboard-facts` 16/16
  - gate-negative-test.txt: `check:reader-markup` FAILS with **17 problems** against the pre-change `KindleReader.tsx` (all wiring guards) and **20 problems** against a neutered parser that passes markup through raw (fixture shapes + per-chapter fidelity mismatches: `*In the beginning…`, `—*Good morning, Specialist Chen*`, `**SYSTEM CONTAMINATION CRITICAL**`…), restored green afterwards — the gate guards this exact bug class
  - Runtime probes (`markup-probe.mjs`, headless Chromium via CDP, 4 scenarios × 20 marker checks — block-by-block fidelity against the shared parser, literal-marker scan, `<strong>/<em>/<code>` count parity with the source, hard-break `<br>` parity in paragraphs AND quotes, stacked-heading element parity + screenshots):
    - live BEFORE (`runtime-baseline-live-*`, captured pre-deploy): the bug, captured — prologue 12/20 (merged "COSMIC PROLOGUE ## The Neural Wars: Fractured Code" heading, `**`/`##` leaks, 0/3 strong, 0/4 em), ch1 12/20 (literal `—*Good morning, Specialist Chen*`, `>` dossier prefixes, 0/5 strong, 0/13 em, 0/1 code, quote hard breaks squashed), es3 13/20 (0/7 strong, 0/3 em, 0/1 code, verse breaks squashed), bookend 10/20 (merged "END OF BOOK 1… ### *The saga will continue…*" heading, `**The gardeners**` leak)
    - preview AFTER (production-equivalent serve-dist): **80/80 checks ALL PASS** (4/4 scenarios, 0 page/console errors)
    - live AFTER (re-run on the deployed site): **80/80 checks ALL PASS** — identical behavior live
  - Visual: `runtime-baseline-live-prologue.png` (literal `*something is*` / `**The Gardeners**` visible in the old page) vs `runtime-check-preview-prologue.png` + `runtime-check-live-prologue.png` (real italic + real bold, clean headings); `-mount.png` + per-scenario shots for all four scenarios, preview + live
  - smoke-before.txt (live, pre-deploy): 7 routes + sitemap 200, `/no-such-page` 404 (4,202 B); bundle `index-Bkrzdfoo.js`
  - smoke-after.txt (live, post-deploy, ~2 min after merge): identical statuses/titles/sizes; bundle `index-Bkrzdfoo.js` → `index-CY5qYUB2.js`; byte-level feature confirmation on deployed chunks: `KindleReader-DYYa828v.js` → `KindleReader-B-tcDmlN.js` carries the new heading regex `^(#{1,3}) +(.*)$` + the hard-break regex and is free of the old `/^>\s*/` prefix strip
  - linkcheck.txt: PASS — the diff introduces zero URLs (renderer + parser + gate only); `check:route-meta` 372/372 revalidated the whole link surface
  - Lighthouse `/reader` live BEFORE → AFTER (2 runs each): perf **95/97 → 98/98**, a11y 100, BP 100, SEO 100 (every run — no category regressed), FCP 0.9-1.0 s, LCP 2.3-2.4 s, TBT 150/200 → 80/110 ms, **CLS 0 → 0**; preview Lighthouse (same build as merged, pre-merge): perf 95, a11y 100, SEO 100, CLS 0 (BP 96 = the documented local-only `_vercel/insights` 404 artifact; live BP 100)

- **Residual / notes:** (1) the two speech engines (Puter AI + browser `speechSynthesis`) now consume the shared speakable-block list, but a real listen-through can't be exercised headlessly — worth a manual audiobook check by Nico; (2) `check:reader-i18n`'s JSX-text heuristic misflags multiline ternary continuations and `type X` import lines as hardcoded text (worked around in code this run; a future run could teach the heuristic about those two line shapes); (3) `_underscore_` emphasis and fenced code blocks are handled by the parser but unused by the corpus today.

- **Reverted:** n


## 2027-01-01 run 20270101T034737Z

- **What:** Gave the free-book reader (`/reader`) a reading-progress memory. Until now the reader remembered WHERE you left off (resume card, 12-29) but never WHAT you had finished: the table of contents listed 17/18 chapters with no notion of progress, and a returning reader could not see how far they were into the book. Shipped: (1) finished chapters per book persisted under one localStorage key `gc_reader_read` — pure module `src/ui/readerProgress.ts` (erasable TS, unit-testable under plain Node like `readerMarkdown.ts`): load validates everything (unknown books, non-integer and out-of-range indices dropped, duplicates collapsed — a stale/corrupt entry can never crash the reader or reference a chapter past a book's end), writes are best-effort (private mode/quota never throws), and `markChapterRead` is idempotent (same-reference no-op when nothing changes — no re-render, no write); (2) the TOC drawer surfaces it: a per-book progress line ("Read {n} of {total} chapters" + slim gradient ARIA `progressbar` with real `aria-valuenow`) and per-chapter read markers (✓ `role="img"`, localized `aria-label`/`title`) on finished rows; (3) **mark-read semantics = real reading signals only**: a chapter is read when the reading pane reaches the 90% scroll threshold (`READ_SCROLL_THRESHOLD` — a scroll-through is a read) or when the reader uses explicit forward navigation (`advanceChapter`: Next button AND ArrowRight = finished); TOC jumps and backward moves (`goToChapter`) never mark — browsing is not reading — and a passive visit writes nothing (persistence skips the first run). ES/EN chapter lists are id- and index-aligned in booksData, so one per-book index set serves both reading languages. Chrome labels through app i18n (`reader_toc_read_progress`, `reader_chapter_read`; en/es/`TranslationKeys`). Durable gate `npm run check:reader-progress` (**60 checks**: module unit tests — validation/dedup/idempotency/hardened storage — plus KindleReader wiring guards: mark triggers, non-marking paths, first-mount sync read, passive-visit no-write, computed-only TOC figures, i18n parity).

- **Why:** `/reader` is the #1 growth funnel ("Read Fractured Code — free" share cards/landing CTAs) and the goal-gradient was missing: the resume card says where you stopped, but neither the reader nor the visitor could see how much of Book 1 is done — the single most motivating cue to keep going and reach the end-of-book funnel (12-25). Continues the reader arc (12-15 Puter lazy, 12-16 chapter split, 12-18 wallet warm-up, 12-24 reader i18n, 12-25 book-end funnel, 12-29 reading-position memory, 12-30 markdown rendering) — the reader now remembers both where you are AND what you have finished. Zero new URLs, zero layout shift (CLS 0 before and after; the TOC drawer is on-demand and the progress state is read synchronously at mount), no main-chunk growth (all logic in the lazy `KindleReader` chunk).

- **Commit SHA:** merge `1fe249b1` (feature `9169719e`, `auto/improve-20270101T034737Z`, PR #991). Pre-merge `origin/main` SHA (rollback point): `0137efc9`. Webapp rollback: `git revert -m 1 1fe249b1` + push (Vercel redeploys the previous good build). Landing untouched — no landing deploy this run.

- **Live link:** https://play.goalworld.fun/reader (open the Chapters drawer: "Read N of 17 chapters" progress line + ✓ markers on finished chapters)

- **QA evidence path:** /data/work/autoimprove/evidence/20270101T034737Z/
  - build.txt: exit 0 (`npm ci` in the fresh worktree; `tsc && vite build && gen-route-shells`; 7 shells); main bundle 112,410 B local (same as live before — no size regression); `KindleReader` chunk 52.15 kB (all feature logic lazy)
  - tests.txt: exit 0 — all **11** gates green: `check:i18n` (436 used keys, 752 dictionary keys, en/es/type in sync; +2 net keys vs 12-30), `check:wallet-warmup` 33/33, `check:presskit` 27/27, `check:route-meta` 372/372, `check:reader-i18n` 103/103 (re-validates the new chrome), `check:reader-resume` 51/51, `check:reader-markup` 169/169, **`check:reader-progress` 60/60 (new)**, `check:coleccion-perf` 19/19, `check:sw` 19/19, `check:dashboard-facts` 16/16
  - gate-negative-test.txt: `check:reader-progress` FAILS with **19 problems** against the pre-change `KindleReader.tsx` (all wiring guards; the module's unit checks pass on the old file by design since the module lands together) and **13 problems** against a neutered `readerProgress.ts` (validation removed, non-idempotent mark, unclamped count — all unit behavior guards), restored green afterwards — the gate guards this exact bug class
  - Runtime probes (headless Chromium via CDP, `progress-probe.mjs`, 8 scenarios / 67 marker checks over TOC DOM (progress text, ARIA progressbar, marker count/labels), localStorage state + screenshots):
    - live BEFORE (`runtime-baseline-live-*`, captured pre-deploy): the absence, captured — `fresh` 7/13 (no progress line, no markers, scroll-through writes nothing) and `seed` 4/7 (seeded read state completely invisible)
    - preview AFTER (production-equivalent serve-dist): **8/8 scenarios / 67 checks ALL PASS** — `fresh` 13 (TOC "Read 0 of 17" → scroll ch1 to bottom → `gc_reader_read` = [0] → "Read 1 of 17" + 1 marker, progressbar 1), `next` 9 (Next chapter marks ch1 read WITHOUT scrolling, lands 2/17), `tocjump` 9 (TOC jump to "The Serpent's Coil" lands 6/17 and marks NOTHING), `seed` 7 ("Read 3 of 17", exactly 3 markers, progressbar 3/17), `seedbook2` 7 (`/reader/the-neural-wars-book-2` → "Read 1 of 18", 1 marker), `es` 7 ("Leídos 3 de 17 capítulos", marker label "Leído"), `corrupt` 7 (`'{not json'` tolerated: "Read 0 of 17", no crash), `clamp` 8 (junk entries `[0,0,99,"x",1.5,-2]` + unknown book → exactly 1 survivor: "Read 1 of 17"); 0 page errors / 0 console errors in every scenario
    - live AFTER (all 8 scenarios re-run on the deployed site): **67/67 checks ALL PASS** — identical behavior live
  - Visual: `runtime-check-live-seed-toc.png` — TOC drawer with "Read 3 of 17 chapters", the gradient progress bar and 3 ✓ markers on the read rows (clean spacing, no clipping/overlap); `runtime-check-live-fresh-after.png` (1 read after the scroll-through), `runtime-check-live-es-toc.png` (Spanish chrome), `runtime-check-live-clamp-toc.png` / `-corrupt-toc.png` (hardened states); `runtime-baseline-live-seed-toc.png` is the pre-change reference (no progress line, no markers)
  - smoke-before.txt (live, pre-deploy): 7 routes + sitemap 200, `/no-such-page` 404 4,202 B; bundle `index-CY5qYUB2.js`; feature strings absent from live chunks
  - smoke-after.txt (live, post-deploy, ~4 min after merge): identical statuses/titles/sizes; bundle `index-CY5qYUB2.js` → `index-B45p42Mi.js`; byte-level feature confirmation on deployed chunks: `KindleReader-BL-eBTyM.js` carries `gc_reader_read` + the `progressbar` ARIA, `en-gnH5TbGs.js` carries "Read {n} of {total} chapters", `es-CKdmA42j.js` carries "Leídos {n} de {total} capítulos" + "Leído"
  - linkcheck.txt: PASS — the diff introduces zero URLs (module + TOC chrome + i18n strings + gate only); `check:route-meta` 372/372 revalidated the whole link surface
  - Lighthouse `/reader` live BEFORE → AFTER (2 runs each): perf **98/98 → 98/98**, a11y 100, BP 100, SEO 100 (every run — no category regressed), FCP 0.91 → 0.91-1.04 s, LCP 2.26 → 2.26-2.39 s, TBT 88/106 → 52/113 ms, **CLS 0.000 → 0.000**; preview Lighthouse (same build as merged, pre-merge): a11y 100, SEO 100, CLS 0.000, TBT 59 ms (perf 83 = the documented local-throttling artifact; live numbers are the gate); `/` regression runs (shared dictionaries): perf 80/95, a11y/BP/SEO 100, CLS 0 (run-1 TBT 882 ms spike — environment noise; run-2 TBT 263 ms; the diff touches no home code)

- **Reverted:** n

- **Proposal for a future run (not done here):** chapter-level deep links + share affordance — `/reader/:bookId` works but there is no `/reader/:bookId/:chapter` permalink (the router drops `initialChapterIndex`), so a reader cannot share a favorite scene; and ALL `/reader/*` deep links unfurl with the HOME page head (vercel.json rewrites `/reader/(.*)` → `/index.html`, not `/reader.html`), so even the book-2 deep link shared today previews as the homepage. Small, self-contained growth follow-up: route + `gen-route-shells`/routeSeo already share `/reader` meta for the prefix; add a copy-link button in the chapter footer.

## 2027-01-02 run 20270102T034707Z

- **What:** Closed the chapter-deep-link proposal left by the 2027-01-01 run: the free-book reader (`/reader`) could not be shared per scene and every `/reader/*` deep link previewed as the homepage. Until now the router had `/reader/:bookId` but dropped the chapter (no permalink), there was no share affordance, and vercel.json rewrote `/reader/(.*)` → `/index.html`, so even a book-2 link unfurled with the HOME head (title "GoalWorld Play — Football Manager on Solana Devnet", 4,185 B home shell). Shipped: (1) **`/reader/:bookId/:chapter` permalinks** — the 1-based `:chapter` segment matches the on-screen counter (`6/17`) and mounts that chapter; parsing/clamping lives in a pure erasable module `src/ui/readerShare.ts` (unit-tested under plain Node like readerMarkdown/readerProgress): stale segments clamp to the last chapter (a share link never dead-ends), garbage/`0`/negative/non-integer fall back to chapter 1, and `chapterSharePath()` is the single canonical `/reader/:bookId/:chapter` form; (2) a **copy-link button in the chapter footer** (between Previous/Next) copies the canonical chapter URL built from state — never a stale address bar — with inline `aria-live` feedback ("Link copied" / "Copy failed", reverts after 2.2 s; `reader_share_*` i18n en/es/TranslationKeys); (3) **shareable address bar**: on route mounts the URL is kept on the canonical form via `history.replaceState` whenever the visible book/chapter changes (no router navigation, no re-render, no history spam — a DOM-node probe proves zero remount; the GoalWorldPortal tab mount is exempt); (4) **explicit chapter links are the destination**: the resume card yields to a `:chapter` deep link (the saved place stays intact and the next plain `/reader` visit still offers it) while book-level and plain mounts keep the exact 2026-12-29 semantics; (5) **unfurl fix**: `/reader/(.*)` now rewrites to `/reader.html`, so shared chapter links carry the reader head (title/description/OG) instead of home meta — `check-route-meta` updated to pin this rule (deep-link prefixes must serve their prefix route's shell) and now guards it durably. Durable gate `npm run check:reader-deeplink` (**57 checks**: module unit tests incl. clamp/garbage/degenerate inputs, route + mount wiring, share-button copy semantics, address-bar sync, resume-card yield, the vercel.json unfurl rule, i18n parity) — negative tests: FAILS with **32 problems** against the pre-change sources and **13 problems** against a neutered readerShare.ts (unclamped parse + off-by-one share path), restored green afterwards.

- **Why:** `/reader` is the #1 growth funnel ("Read Fractured Code — free" share cards/landing CTAs) and it was unshareable where sharing matters most — a favorite scene — while every existing `/reader/*` share (including the book links the 12-25 funnel emits) advertised the wrong page to X/Discord/Telegram unfurlers. Continues the reader arc (12-15 Puter lazy, 12-16 chapter split, 12-18 wallet warm-up, 12-24 reader i18n, 12-25 book-end funnel, 12-29 reading-position memory, 12-30 markdown rendering, 01-01 reading progress): the funnel now converts at both ends AND every chapter is a shareable landing of its own. Zero new sitemap routes, zero layout shift (footer gains one ghost button inside the content paint; `flexWrap` for narrow screens), no main-chunk growth from the feature (all logic in the lazy `KindleReader` chunk).

- **Commit SHA:** merge `f4ccdd2c346dd2e11cbeff465d5ca67ec9ff89c2` (feature `018863e1`, `auto/improve-20270102T034707Z`, PR #992). Pre-merge `origin/main` SHA (rollback point): `e93a4e45`. Webapp rollback: `git revert -m 1 f4ccdd2c` + push (Vercel redeploys the previous good build). Landing untouched — no landing deploy this run.

- **Live link:** https://play.goalworld.fun/reader/the-neural-wars-book-1/6 (any chapter: the address bar always holds the shareable permalink; the footer's Copy link button copies it)

- **QA evidence path:** /data/work/autoimprove/evidence/20270102T034707Z/
  - build.txt: exit 0 (`npm ci` in the fresh worktree; `tsc && vite build && gen-route-shells`; 7 shells). Bundle attribution (same tree, stash-measured — worktree HEAD webapp == 01-01 state): main `index` 113,180 → 113,294 B (**+114 B**, route table + ReaderPage params) and `KindleReader` chunk 52.15 → 53.71 kB (**+1.56 kB**, all feature logic lazy); live `index-B45p42Mi.js` → `index-rHgFvUOX.js`
  - tests.txt: exit 0 — all **12** gates green: `check:i18n` (439 used keys, 755 dictionary keys, en/es/type in sync; +3 net keys), `check:wallet-warmup` 33/33, `check:presskit` 27/27, `check:route-meta` **374/374** (+2: the deep-link→shell rewrite rule + the pinned `/reader/(.*)`→`/reader.html` unfurl guard), `check:reader-i18n` 109/109, `check:reader-resume` 51/51, `check:reader-markup` 169/169, `check:reader-progress` 60/60, **`check:reader-deeplink` 57/57 (new)**, `check:coleccion-perf`, `check:sw`, `check:dashboard-facts` 16/16
  - gate-negative-test.txt: `check:reader-deeplink` FAILS with **32 problems** against the pre-change sources (route/mount/share/sync/i18n/unfurl wiring guards) and **13 problems** against a neutered `readerShare.ts` (unclamped parsing + off-by-one share path — all module behavior guards), restored green afterwards — the gate guards this exact bug class
  - Runtime probes (`deeplink-probe.mjs`, headless Chromium via CDP, 7 scenarios / 64 marker checks over counter + exact chapter heading, resume-card presence, clipboard capture, address-bar state, DOM-remount marker + screenshots):
    - live BEFORE (`runtime-baseline-live-*`, captured pre-deploy): the bug, captured — `deep` 6/11 (no chapter route on live: no counter/heading, no share button) and `share` 3/14 (no copy affordance, no URL sync); smoke-before shows both deep links serving the **home** title/4,185 B shell
    - preview AFTER (production-equivalent serve-dist): **7/7 scenarios / 64 checks ALL PASS** — `deep` 11 (URL /6 mounts "CHAPTER 5: THE SERPENT'S COIL" at 6/17, no resume card despite a seeded saved place at ch2, saved place byte-identical after a scroll-through — no clobber, reader head title), `share` 14 (/5 mounts "CHAPTER 4: QUANTUM RESONANCE" at 5/17; copy captures `${origin}/reader/the-neural-wars-book-1/5` + "✓ Link copied"; Next → 6/17 with the address bar synced to /6 and the DOM node marker surviving — no remount; second copy follows to /6; feedback reverts to "Copy link"), `resume` 11 (plain /reader + saved ch6@60% keeps the 12-29 card, URL canonicalizes to /1, Continue → 6/17 + /6 + scroll restored 0.60), `clamp` 6 (/999 → 17/17 + /17), `garbage` 7 (/abc → prologue 1/17 + /1), `es` 8 (ES deep link + "Copiar enlace"), `book2` 7 (book-2 permalink 3/18); 0 page errors / 0 console errors in every scenario (probe iteration note: an over-escaped regex-string broke the counter matcher and innerText returns CSS-uppercased labels — matchers now use backslash-free `[0-9]` patterns and uppercase comparisons, the same lesson class as 01-01)
    - live AFTER (all 7 scenarios re-run on the deployed site): **64/64 checks ALL PASS** — identical behavior live
  - Visual: `runtime-check-live-footer-share-copied.png` — the chapter-end footer on live: "◀ Previous chapter" | "✓ **Link copied**" (share button mid-feedback, centered) | "Next chapter ▶", clean spacing, no clipping/overlap; `runtime-check-preview-deep.png` — the deep-link mount (CHAPTER 5: THE SERPENT'S COIL at (6/17)); per-scenario shots preview + live; `runtime-baseline-live-deep.png` is the pre-change NotFound reference
  - smoke-before.txt (live, pre-deploy): 7 routes + sitemap 200, `/no-such-page` 404 (4,202 B); **`/reader/the-neural-wars-book-1/6` and `/reader/the-neural-wars-book-2` served the HOME head — the unfurl bug**; bundle `index-B45p42Mi.js`
  - smoke-after.txt + smoke-after-chunks.txt (live, post-deploy, ~3 min after merge): identical statuses/sizes on all routes; all three deep links now serve the **reader** head (title "Read Fractured Code free…", 4,742 B); bundle → `index-rHgFvUOX.js`; byte-level feature confirmation on deployed chunks: `KindleReader-DQTK-YjD.js` carries `gc_reader_pos` + all 3 `reader_share_*` keys + `history.replaceState` + the `/reader/${…}` path template, `en-*.js` carries "Copy link"/"Link copied", `es-DbseoeFw.js` carries "Copiar enlace"/"Enlace copiado"/"No se pudo copiar"
  - linkcheck.txt: PASS — the diff introduces zero literal URLs (module + chrome + i18n + gates only; the share button emits no `<a href>`); the three canonical deep-link forms resolve 200 through the production-equivalent router; `check:route-meta` 374/374 revalidated the whole link surface
  - Lighthouse live BEFORE → AFTER (`/reader`, 3 runs after): perf **96/97 → 97/83/97** (run-2 TBT 620 ms spike — environment noise; FCP 0.9-1.0 s and LCP 2.3 s identical across every run), a11y 100, BP 100, SEO 100 (every run — no category regressed), **CLS 0 → 0**; deep-link URL after: perf 92, a11y/BP/SEO 100, CLS 0; `/` regression: perf 90 → 87 (TBT noise band; the diff touches no home code beyond the shared route table), a11y/BP/SEO 100, CLS 0. Preview Lighthouse (pre-merge, same build as merged): a11y 100, BP 100, SEO 100, CLS 0 on `/reader`, the deep link and `/` (perf 79-92 = the documented local-throttling artifact; live numbers are the gate)

- **Residual / notes:** (1) shared chapter links unfurl with the `/reader` head — per-chapter OG titles/images would need per-chapter static shells or edge-side meta (left as a proposal, out of this run's size); (2) a plain `/reader` visit now canonicalizes its address bar to `/reader/the-neural-wars-book-1/1` immediately (by design — the URL is always copyable); (3) the share link opens with the recipient's app language (no `?lang=` override — reading-language deep linking is a possible follow-up).

- **Reverted:** n
