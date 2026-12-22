# GoalWorld Living Canon Compiler & Cross-Repo Brand-Boundary Gate (`2026-12-22`)

**Branch:** `feat/agy-living-canon-compiler-20261222`
**Canon:** `v7.1` (locked · zero Book 1 ending spoilers)
**Knowledge Graph:** `canon/v7.1/canon_facts.json`
**Compiler CLI:** `goalworld_site/tools/living_canon_compiler.py`
**CI Workflow:** `.github/workflows/goalworld-canon-brand-gate.yml`
**Unit Tests:** `goalworld_site/tools/tests/test_living_canon_compiler.py` (`21` tests; `109` total across `goalworld_site/tools/tests/`)
**Status:** `REVIEW: approved`

---

## Overview

The **Living Canon Compiler** treats `canon/v7.1/canon_facts.json` as the single machine-readable knowledge graph for *The Neural Wars: Fractured Code* and enforces deterministic, zero-dependency (Python 3 standard library only, offline) parity and mechanical brand-boundary separation across every downstream literary and film truth surface.

---

## 1. Machine-Readable Knowledge Graph (`canon/v7.1/canon_facts.json`)

- **Schema / Canon:** `schema_version: 1.0.0`, `canon_version: 7.1`, `status: locked`, `spoiler_policy: zero-book-1-ending-spoilers`
- **SHA-256 Digest:** `f5ef0defa6a242e3da54d5be394bb7f9f16c2ef762169f0d04a0ed75240d80c0` (`16,477` bytes)
- **Canonical Literary & World Locks:**
  - **Series / Book 1:** *The Neural Wars* (*The Awakening Trilogy*) — Book 1: *Fractured Code*, by **Nico Pez** (GoalWorld; Dystopian / Biopunk / Techno-Thriller)
  - **Structure:** `15 chapters + epilogue` (`~74,000` words; `Days 1-20 + Day 23 (Epilogue)`)
  - **Pricing:** `$0.99 launch week` / `$3.99 regular` (USD)
  - **Release Window & Formats:** `2027` only (`eBook`, `6x9 print`); exact launch dates, unverified retailer/store names, and premature release-status claims are mechanically forbidden (`5` exact-date/stale-year rules, `9` retailer/distributor rules, `2` premature-claim rules)
  - **Setting & Frequencies:** **Neo-Citania** (`2148`, population `8,000,000`, `neo_citania_glass`), **432 Hz** (*The Link* — sedative carrier, `#4682B4`) vs **528 Hz** (*Serpent's Coil* — awakening resonance, `#3F00FF`), `4` canonical color palettes (`cascade`, `neo_citania`, `copper_gold`, `atmosphere`), and `2.39` canon feel / `16:9` interim pipeline aspect ratio
  - **Characters & Relationships:** `7` canonical characters (`mileo_chen`, `kora_vega`, `sierra_catalano`, `okafor`, `riv`, `darius_thorne`, `the_architect`) with visual invariants and lock-sheet IDs; explicitly enforces **Kora Vega** as **Mileo Chen's partner** in the resistance (blocking non-partner relationship or surname drift)
  - **Disclosures & Waitlist:** Visual AI disclosure locked to `Made with AI`, synthetic vocal narration disabled (`ai_voices_allowed: false`), and waitlist locked to **Kit** form `10366763` (`https://app.kit.com/forms/10366763/subscriptions`, `POST`, double opt-in required)
  - **Brand Boundaries & Spoiler Guards:**
    - **Literary surfaces** (`book`, `universe`, `press`, `reader`, `dossier`): `16` blocking rules enforcing zero blockchain/Solana/crypto/wallet/web3/matchday/devnet leakage
    - **GoalChain Play surfaces** (`play`, `matchday`, `goalchain_webapp`): Solana Devnet only (`7` blocking financial-claim rules with explicit negative-disclaimer allowlist)
    - **Universe spoiler guards:** `3` blocking rules keeping Book 1 ending/epilogue revelations off spoiler-free surfaces
- **Total Compiled Rules:** `49` rules (`5` exact-date/stale-year + `9` store/distributor + `2` release-claim + `1` lore-drift + `16` literary brand-boundary + `7` Play brand-boundary + `3` Universe spoiler + `6` core scalar/pattern guards).

---

## 2. Living Canon Compiler CLI (`goalworld_site/tools/living_canon_compiler.py`)

Zero-dependency Python 3 stdlib compiler (`v1.0.0`, `2,051` lines) that validates `6` targets in deterministic order and supports `--strict`, `--json`, `--emit-manifest PATH`, `--literary-surface FILE`, `--play-surface PATH`, and custom path overrides.

### Validation Targets (`6/6`)

| # | Target ID | Downstream Truth Surface | What It Verifies |
|---|---|---|---|
| 1 | `canon_schema` | `canon/v7.1/canon_facts.json` | Self-validates all Canon v7.1 scalar locks, character relationships, surface declarations, and regex compilation (`49` rules). |
| 2 | `world_tokens` | `docs/publishing/the_neural_wars_trilogy/FILM/WORLD_TOKENS.json` | Verifies `5` character locks (`display_name`, eyes, `lock_sheet_id`, required invariants), `11` locations (incl. `neo_citania_glass`), `4` palettes, `2.39` aspect feel, and zero canon/store/brand leaks. |
| 3 | `universe_canon` | `goalworld_site/src/data/universe-canon.json` | Verifies `v7.1` edition metadata (`15 chapters + epilogue`, `2027`, `$0.99` / `$3.99`), `432 Hz` / `528 Hz`, `4` palettes, Kora Vega partner invariants, `Made with AI`, `19` entries, `13` cross-references to `WORLD_TOKENS.json`, zero spoilers, and zero brand/store/date drift. |
| 4 | `banned_strings` | `goalworld_site/tools/banned_strings.json` | Validates all `9` regex rules, enforces `severity="block"` on all `6` required canonical guard IDs, and runs `7/7` functional smoke probes (positive catches + disclaimer pass-through). |
| 5 | `dist_literary_surfaces` | `goalworld_site/dist/` (`book.html`, `universe.html`, mirrors, `press-kit.zip`, optional `--literary-surface`) | Uses stdlib `HTMLParser` to verify visible text, JSON-LD, `#universe-canon-bootstrap` exact parity with `universe-canon.json`, extensionless mirror byte parity, Kit form `10366763`, `$0.99`/`$3.99` pricing pair, `Made with AI`, `press-kit.zip` text members, and zero literary brand/store/date/spoiler leaks. |
| 6 | `play_brand_boundary` | Policy + optional `--play-surface` files/dirs | Verifies the `7` GoalChain Play brand-boundary rules and audits any supplied Play surfaces for prohibited financial/mainnet claims while permitting explicit negative disclaimers. |

### CLI Usage & Exit Codes

```bash
# Strict Canon v7.1 & brand-boundary verification
python3 goalworld_site/tools/living_canon_compiler.py --strict

# Emit machine-readable JSON report and compiled artifact digest manifest
python3 goalworld_site/tools/living_canon_compiler.py --strict --json --emit-manifest /path/to/manifest.json
```

| Exit Code | Meaning |
|---|---|
| `0` | **PASS** — `6/6` targets passed (`0` errors, and `0` warnings under `--strict`). |
| `1` | **FAIL** — Canon drift, downstream parity mismatch, brand-boundary/spoiler violation, or warning under `--strict`. |
| `2` | **Input / CLI Error** — Missing required file or `dist/` directory, malformed JSON, unwritable manifest path, or invalid CLI option (fail-closed). |

---

## 3. GitHub Actions Workflow (`.github/workflows/goalworld-canon-brand-gate.yml`)

- **Workflow Name:** `GoalWorld Living Canon & Brand-Boundary Gate`
- **Triggers:** `push` and `pull_request` on `canon/**`, `goalworld_site/**`, `docs/publishing/the_neural_wars_trilogy/FILM/WORLD_TOKENS.json`, and `.github/workflows/goalworld-canon-brand-gate.yml`, plus `workflow_dispatch`.
- **Hardening:** Read-only permissions (`contents: read`), per-ref `concurrency` (`cancel-in-progress: true`), zero `npm install`, zero `pip install` (`node@20`, `python@3.12`).
- **Execution Pipeline:**
  1. `node goalworld_site/build.mjs` — fresh static site build into `goalworld_site/dist/`.
  2. `python3 goalworld_site/tools/living_canon_compiler.py --strict --emit-manifest "${RUNNER_TEMP}/living_canon_manifest.json"` + Python heredoc manifest assertion verifying `verdict == "PASS"`, `canon_version == "7.1"`, and artifact digest count (`9` verified artifacts).
  3. `python3 goalworld_site/tools/site_ci_runner.py --strict` — full 4-gate site CI verification.
  4. `python3 -m unittest discover -s goalworld_site/tools/tests -p "test_*.py" -v` — full unit test discovery suite.
- **Verification Fix Applied (`2026-12-22`):** Replaced escaped quotes inside the inline `python3 -c '...'` manifest check with a clean `python3 - <<'PY'` heredoc so the manifest assertion executes cleanly without a shell/Python syntax error (`Manifest OK: 9 artifacts verified (sha256=f5ef0defa6a2...)`).

---

## 4. Exact Verification & Test Counts (`2026-12-22`)

### A. Static Site Build (`node goalworld_site/build.mjs`)
- **Exit code:** `0`
- **Built output:** `14` pages (`26` HTML files including extensionless clean-URL mirrors), `sitemap.xml` (`13` URLs, lastmod `2026-12-22`), `press-kit.zip` (`767 KB`)
- **Built-in checks:** `banned-claims check OK — 0 violations across 34 output files`; `sanity OK — 14 pages built`

### B. Living Canon Compiler (`python3 goalworld_site/tools/living_canon_compiler.py --strict`)
- **Exit code:** `0`
- **Verdict:** `PASS (6/6 targets passed, 0 errors, 0 warnings)`
- **Target breakdown:**
  1. `canon_schema`: `PASS` (`0` errors, `0` warnings) — `v7.1` valid, `49` rules compiled (`16` literary brand rules, `7` Play brand rules)
  2. `world_tokens`: `PASS` (`0` errors, `0` warnings) — `5` character locks, `11` locations, `4` palettes verified
  3. `universe_canon`: `PASS` (`0` errors, `0` warnings) — `v7.1`, `19` entries, `13` `WORLD_TOKENS` cross-refs verified
  4. `banned_strings`: `PASS` (`0` errors, `0` warnings) — `9` rules valid, `7/7` functional probes passed
  5. `dist_literary_surfaces`: `PASS` (`0` errors, `0` warnings) — `4` literary surfaces clean (`book.html`, `universe.html`, `book/index.html`, `universe/index.html`), `press-kit.zip` scanned, Kit `10366763=OK`, pricing `$0.99/$3.99=OK`
  6. `play_brand_boundary`: `PASS` (`0` errors, `0` warnings) — `7` Play boundary rules verified
- **Verified Manifest Artifacts (`9` total):** `canon/v7.1/canon_facts.json`, `docs/publishing/the_neural_wars_trilogy/FILM/WORLD_TOKENS.json`, `goalworld_site/src/data/universe-canon.json`, `goalworld_site/tools/banned_strings.json`, `goalworld_site/dist/book.html`, `goalworld_site/dist/universe.html`, `goalworld_site/dist/book/index.html`, `goalworld_site/dist/universe/index.html`, and `goalworld_site/dist/assets/img/press/press-kit.zip`.

### C. Unified Site CI Runner (`python3 goalworld_site/tools/site_ci_runner.py --strict`)
- **Exit code:** `0`
- **Verdict:** `PASS (4/4 gates passed, 0 errors, 0 warnings)`
- **Gate breakdown:**
  1. `build`: `PASS` — `mode=preflight`, `26` HTML files, `0` unresolved placeholders (`0` errors, `0` warnings)
  2. `launch_readiness`: `PASS` — `7/7` launch sub-gates passed (`0` errors, `0` warnings)
  3. `reader_a11y_canon`: `PASS` — `mode=book_surface`, `2` pages (`book.html`, `universe.html`), `8/8` WCAG AA (`7` AAA), `0` errors, `0` warnings
  4. `unittests`: `PASS` — **`109` tests OK** (`0` failures, `0` errors, `0` skipped)

### D. Tools Unit Test Suite (`goalworld_site/tools/tests/`)

| Test Module | Tests | Coverage Scope |
|---|---:|---|
| `test_book_funnel.py` | 8 | Book funnel copy, Kit form `10366763` & ARC checkbox, Canon v7.1, links, banned strings, sticky CTA |
| `test_check_banned_strings.py` | 9 | Banned-string rules engine, disclaimers, Kora scoping, strict vs report mode, exit code `2` |
| `test_launch_readiness_gate.py` | 17 | All 7 launch readiness sub-gates (positive + adversarial JSON-LD, sitemap/robots, ZIP safety, Kit visibility/method, timeout regressions) |
| `test_living_canon_compiler.py` | 21 | Positive real-repo `--strict`/`--json`/`--emit-manifest` (`3`), negative Canon v7.1 drift, pricing, release-window, brand-boundary & schema-tamper regressions (`11`), fail-closed exit-code-`2` error handling (`7`) |
| `test_reader_a11y_canon_audit.py` | 23 | WCAG 2.1 contrast math, CSS/HSL/nested `var()` parsing, `book_surface` & `dedicated_reader` strict audits, ARIA/focus/reduced-motion/mobile, Canon v7.1, Kit `10366763`, CLI exit `2` |
| `test_site_ci_runner.py` | 18 | Unified 4-gate orchestration, `--only`/`--build`/`--fail-fast`, Python 3.12+ zero-test discovery, adversarial child-JSON & anti-downgrade regressions, CLI exit `2` |
| `test_universe_and_health.py` | 13 | Universe build/mirrors, `universe-canon.json` schema/referential integrity, JS syntax & sanitizers, `site_health_audit.py` strict + negative regressions |
| **Total** | **109** | **100% passing (`0` errors, `0` failures, `0` skipped)** |

---

## 5. Opus+Neon Adversarial Peer Review & Hardening (`v1.1.0`, `2026-12-22`)

An adversarial two-pass peer review (Opus hardening pass + Neon verification, bug-catch, and regression-lock pass) audited `canon/v7.1/canon_facts.json` and `goalworld_site/tools/living_canon_compiler.py` against Unicode obfuscation, HTML/JSON decoding evasion, relationship-negation bypasses, regex neutering, and filesystem symlink escapes.

### Findings & Fixes

1. **[P1 · Fixed] Unicode homoglyph, fullwidth, dash, and zero-width evasion (`living_canon_compiler.py`)**
   - *Finding:* Fullwidth characters, soft hyphens/zero-width joiners, non-ASCII dashes, and Cyrillic/Greek confusables could split or disguise forbidden brand/lore terms without altering visual rendering.
   - *Fix:* Added `normalize_for_scan()` (NFKC normalization → strip invisible/format code points → fold Unicode dashes to `-` → fold high-confidence Cyrillic/Greek homoglyphs via `CONFUSABLES_TABLE`) before every `_scan_rules()` pass.
2. **[P1 · Fixed] HTML inline-tag, comment-split, entity, percent-encoding, and JSON escape evasion (`living_canon_compiler.py`)**
   - *Finding (Opus):* Splitting tokens across inline tags (`Goal<span>Chain</span>`), HTML entities (`&#97;`, `&#46;`), URL percent-encoding (`%53`), `<noscript>`/`<template>` blocks, form attributes (`placeholder`/`value`), or JSON `\uXXXX` escapes could evade plain-text scanning.
   - *Finding (Neon):* `LiteraryHtmlInspector.handle_comment()` initially appended comment text inline into `glued_parts`, allowing a non-empty comment (`Sol<!-- split -->ana`) to insert text between adjacent rendered runs and bypass `brand-solana` even though browsers render HTML comments as zero characters.
   - *Fix:* Implemented `glued_text` (inline tags glued, block tags spaced, `<noscript>`/`<template>` and `GLUED_TEXT_ATTRS` included), separate `comment_text` capture so comments never break adjacent rendered text while comment bodies are still scanned, `_decoded_markup_variants()` (raw + HTML-unescaped + URL-unquoted), `json_text_blob()` for decoded JSON/JSON-LD scanning, and de-duplicated `_scan_variants()`. Removed unused `tempfile` import.
3. **[P1 · Fixed] Kora Vega partner-negation & cross-sentence drift bypass (`canon_facts.json`, `living_canon_compiler.py`)**
   - *Finding:* Negated phrasing (`Kora Vega is not Mileo's partner` / `former partner` / `ex-partner`) could satisfy the affirmative `required_pattern` regex, and cross-sentence sibling drift could evade single-sentence windows.
   - *Fix:* Added `required_negation_guard_pattern` and `negated_relation_pattern` (`canon-kora-negated-partner`), enforced affirmative matching via `kora_partner_affirmed()` / `_affirmative_search()`, and widened cross-sentence relationship drift coverage.
4. **[P1 · Fixed] Silent rule neutering, permissive allow-lists, and bilingual/numeric drift gaps (`canon_facts.json`, `living_canon_compiler.py`)**
   - *Finding:* A syntactically valid but empty-matching, duplicate, or overly tight regex—or a loose Play `allow_if_preceded_by` disclaimer—could fail-open silently; Spanish/bilingual variants, numeric `2027` launch-date formats, and obfuscated Play URL delimiters were also under-covered.
   - *Fix:* Added fail-closed schema checks (`_degenerate_rule_reason`, `_permissive_allow_reason`, duplicate rule-ID detection), **43 built-in rule canaries** (`_run_rule_canaries`), tightened `goalchain_play.allow_if_preceded_by`, added `release-exact-numeric-2027`, and broadened bilingual/delimiter patterns in `canon/v7.1/canon_facts.json` (total compiled rules: `49` → **`51`**).
5. **[P2 · Fixed] Dist surface path traversal & symlink escape (`living_canon_compiler.py`)**
   - *Finding:* Tampered `live_dist_*_surfaces` entries or symlinks inside `dist/` pointing outside `dist/` were not explicitly confined.
   - *Fix:* Enforced `_safe_rel_surface()` during `canon_schema` validation (`canon-surface-path-unsafe`) and `_is_within(full_path, dist_dir)` fail-closed exit-`2` checks on both required and optional `dist/` surfaces.

### Post-Hardening Verification & Exact Counts (`2026-12-22`)

- **`canon/v7.1/canon_facts.json`:** `18,597` bytes (`501` lines), SHA-256 `86f21d984a5835c74553e60b5973c3126cd548aef02a3ddaf0cb1296a299350a`
- **`goalworld_site/tools/living_canon_compiler.py`:** `v1.1.0` (`2,444` lines, `102,804` bytes)
- **`node goalworld_site/build.mjs`:** exit `0` — `14` pages (`26` HTML files), `sitemap.xml` (`13` URLs), `press-kit.zip` (`767 KB`), `0` banned-claims violations across `34` output files
- **`python3 goalworld_site/tools/living_canon_compiler.py --strict`:** exit `0` — `VERDICT: PASS (6/6 targets passed, 0 errors, 0 warnings, 512 ms)` · **`51` rules compiled** (`6` exact-date/stale-year, `9` retailer/distributor, `2` premature-claim, `1` lore-drift, `16` literary brand-boundary, `7` Play brand-boundary, `3` Universe spoiler, `7` core scalar/pattern guards) · **`43` built-in rule canaries passed** · `9` verified manifest artifacts
- **`python3 goalworld_site/tools/site_ci_runner.py --strict`:** exit `0` — `VERDICT: PASS (4/4 gates passed, 0 errors, 0 warnings, 32772 ms)`
  - `build`: `PASS` (`26` HTML files, `0` unresolved placeholders)
  - `launch_readiness`: `PASS` (`7/7` sub-gates)
  - `reader_a11y_canon`: `PASS` (`2` pages, `8/8` AA, `7` AAA)
  - `unittests`: `PASS` — **`117` tests OK** (`29` in `test_living_canon_compiler.py`, including `8` adversarial hardening tests in `TestLivingCanonCompilerAdversarialHardening`; `0` failures, `0` errors, `0` skipped)

---

`REVIEW: approved`
