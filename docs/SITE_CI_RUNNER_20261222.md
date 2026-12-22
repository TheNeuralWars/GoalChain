# GoalWorld Site — Unified CI Runner (`2026-12-22`)

**Branch:** `feat/agy-goalworld-site-unified-ci-20261222`
**Scope:** Zero-dependency unified CI orchestrator, reader accessibility & Canon v7.1 audit integration, and regression suite for `goalworld_site/`.
**CLI:** `goalworld_site/tools/site_ci_runner.py`
**Tests:** `goalworld_site/tools/tests/test_site_ci_runner.py` (plus `goalworld_site/tools/reader_a11y_canon_audit.py` & `goalworld_site/tools/tests/test_reader_a11y_canon_audit.py`)
**Status:** `REVIEW: approved`

---

## Overview

`site_ci_runner.py` provides a single-command, zero-dependency (Python 3 standard library only, offline) CI and release verification pipeline for `goalworld_site/` under **Canon v7.1**. It orchestrates all four site verification stages in deterministic canonical order and emits either a human-readable scorecard or a structured JSON report suitable for automated CI gates.

### Fail-Closed Guarantees

- **Zero-work never passes:** Selecting `0` gates or discovering `0` unit tests always fails closed (exit `1`), handling both Python `< 3.12` (`Ran 0 tests ... OK`, exit `0`) and Python `3.12+` (`Ran 0 tests ... NO TESTS RAN`, exit `5`).
- **Strict subprocess verification:** Non-zero child exit codes, timeouts, malformed/non-JSON output, missing schema fields, or contradictory JSON (`rc=0` with errors/failed status) fail closed (exit `1`).
- **Strict CLI validation:** Unknown or empty `--only` gate names, missing/invalid paths, invalid `--timeout`, or unrecognized flags exit `2` immediately (never silently skipped).
- **Recursion safety ceiling:** Tracks nesting via `GOALWORLD_SITE_CI_DEPTH` (`MAX_CI_DEPTH = 3`) so nested CI/test invocations cannot loop infinitely.

---

## The 4 Unified CI Gates

| # | Gate ID | Underlying Tool / Action | What It Validates |
|---|---|---|---|
| 1 | `build` | Optional `node goalworld_site/build.mjs` (`--build`) + `dist/` preflight check | Executes a fresh site build when `--build` is set (otherwise runs preflight verification), confirms `dist/` exists with built HTML files and required core artifacts (`index.html`, `book.html`, `assets/css/site.css`), and verifies `0` unresolved `{{PLACEHOLDER}}` template tokens across all built HTML pages. |
| 2 | `launch_readiness` | `goalworld_site/tools/launch_readiness_gate.py --json` (forwards `--strict`, `--press-zip`, and `--build` if `build` gate is excluded via `--only`) | Runs all **7 launch readiness sub-gates**: (1) `build`, (2) `site_health`, (3) `links`, (4) `banned_strings`, (5) `seo_structured_data`, (6) `press_kit_zip`, and (7) `kit_book_funnel` (Kit Free form `10366763`, double opt-in, Canon v7.1 copy & pricing `$0.99` launch week / `$3.99` regular, zero brand/spoiler leaks). |
| 3 | `reader_a11y_canon` | `goalworld_site/tools/reader_a11y_canon_audit.py --json` (forwards `--strict`) | Audits literary reader accessibility (WCAG 2.1 landmarks, ARIA, keyboard focusability, labels, reduced motion, mobile `<=480px` resilience), typography bounds, pure-stdlib WCAG 2.1 contrast math (AA `>= 4.5:1`, AAA `>= 7.0:1` on primary reading prose under `--strict`), Canon v7.1 invariants (`15 chapters + epilogue`, Kora Vega = partner, `2027` only, `Neo-Citania`, honest `Made with AI` disclosure, zero GoalChain/Solana/crypto/unverified store leaks), and Kit form `10366763`. Auto-adapts between `book_surface` mode (current branch: `book.html` + `universe.html`) and `dedicated_reader` mode (when `dist/reader.html` is present). |
| 4 | `unittests` | `python3 -m unittest discover -s goalworld_site/tools/tests -p test_*.py -v` | Executes the complete `goalworld_site/tools/tests` suite, parses exact `Ran N tests` and status tokens (`OK`, `FAILED`, `NO TESTS RAN`), fails on any failure/error/unexpected success/zero-test discovery, and treats skipped tests as warnings (blocking under `--strict`). |

---

## CLI Usage & Flags

```bash
# Default strict pre-deploy / CI run across all 4 gates (recommended)
python3 goalworld_site/tools/site_ci_runner.py --strict

# Rebuild dist/ fresh with node goalworld_site/build.mjs, then run all 4 gates strictly
python3 goalworld_site/tools/site_ci_runner.py --build --strict

# Emit machine-readable JSON report for CI pipelines
python3 goalworld_site/tools/site_ci_runner.py --strict --json

# Stop immediately on the first failing gate
python3 goalworld_site/tools/site_ci_runner.py --strict --fail-fast

# Run a targeted subset of gates (executed in canonical order)
python3 goalworld_site/tools/site_ci_runner.py --strict --only build,launch_readiness,reader_a11y_canon
```

### Primary CLI Flags

| Flag | Default | Behavior |
|---|---|---|
| `[dist_dir]` | `goalworld_site/dist` | Positional path to built site output directory. |
| `--strict` | `false` | Strict mode: treats warnings (including sub-AAA primary reading prose or skipped unit tests) as blocking failures across all gates. |
| `--json` | `false` | Prints the complete structured JSON report (version, canon, summary, per-gate metrics, and findings) to `stdout`. |
| `--build` | `false` | Runs a fresh `node goalworld_site/build.mjs` inside Gate 1 (`build`), or delegates `--build` to `launch_readiness_gate.py` if Gate 1 is omitted via `--only`. |
| `--fail-fast` | `false` | Halts execution immediately after the first failing gate and marks remaining selected gates `SKIPPED`. |
| `--only GATES` | all 4 gates | Comma-separated subset of canonical gate IDs: `build`, `launch_readiness`, `reader_a11y_canon`, `unittests`. Deduplicated and always executed in canonical order; empty or unknown tokens exit `2`. |

### Additional Configuration Flags

| Flag | Default | Behavior |
|---|---|---|
| `--site-dir DIR` | `goalworld_site` | Path to site source directory containing `build.mjs`. |
| `--tests-dir DIR` | `goalworld_site/tools/tests` | Directory for `unittest discover`. |
| `--tests-pattern GLOB` | `test_*.py` | Filename glob passed to `unittest discover -p`. |
| `--press-zip FILE` | auto-discovered | Explicit `press-kit.zip` path forwarded to `launch_readiness_gate.py`. |
| `--timeout SECS` | `180` | Per-subprocess timeout in seconds (must be a positive integer). |

---

## Exit Codes

| Exit Code | Meaning |
|---|---|
| `0` | **PASS** — Every selected gate executed and passed (`>= 1` gate executed, `0` failed gates, `0` errors, and `0` warnings under `--strict`). |
| `1` | **FAIL** — One or more gates failed, `0` gates/tests executed, child subprocess timed out or returned malformed/contradictory output, or any warning occurred under `--strict`. |
| `2` | **Usage / Path Error** — Unknown or empty `--only` gate name, unrecognized CLI flag, non-positive `--timeout`, or missing/invalid `dist_dir`, `--site-dir`, `build.mjs` (under `--build`), `--tests-dir`, or `--press-zip`. |

---

## Verification & Exact Gate / Test Counts (`2026-12-22`)

### 1. Unified CI Runner (`--strict`)
```bash
python3 goalworld_site/tools/site_ci_runner.py --strict
```
- **Exit code:** `0`
- **Verdict:** `PASS (4/4 gates passed, 0 errors, 0 warnings)`
- **Gate breakdown:**
  1. `build`: `PASS` — `mode=preflight`, `26` HTML files, `0` unresolved placeholders (`0` errors, `0` warnings)
  2. `launch_readiness`: `PASS` — `7/7` launch sub-gates passed (`build`, `site_health`, `links`, `banned_strings`, `seo_structured_data`, `press_kit_zip`, `kit_book_funnel`), `0` errors, `0` warnings
  3. `reader_a11y_canon`: `PASS` — `mode=book_surface`, `2` audited pages (`book.html`, `universe.html`), `8/8` WCAG AA passed (`7` AAA; both primary prose pairs `root` and `sample_prose` AAA), `0` errors, `0` warnings
  4. `unittests`: `PASS` — `84` tests OK (`0` failures, `0` errors, `0` skipped)

### 2. Full Tools Unit Test Discovery Suite (`unittest`)
```bash
python3 -m unittest discover -s goalworld_site/tools/tests -v
```
- **Exit code:** `0`
- **Total:** **84 tests** across **6 test modules** (`0` errors, `0` failures, `0` skipped)

| Test Module | Tests | Coverage Scope |
|---|---:|---|
| `test_book_funnel.py` | 8 | Book funnel copy, Kit form `10366763` & ARC checkbox, Canon v7.1, links, banned strings, sticky CTA |
| `test_check_banned_strings.py` | 9 | Banned-string rules engine, disclaimers, Kora scoping, strict vs report mode, exit code `2` |
| `test_launch_readiness_gate.py` | 17 | All 7 launch readiness gates (positive + adversarial JSON-LD, sitemap/robots, ZIP bomb/CRC/magic-byte, Kit visibility/method, fail-closed timeout regressions) |
| `test_reader_a11y_canon_audit.py` | 23 | WCAG 2.1 contrast math, CSS/HSL/nested `var()` parsing, `book_surface` & `dedicated_reader` strict audits, ARIA/focus/reduced-motion/mobile, Canon v7.1, Kit `10366763`, CLI exit `2` |
| `test_site_ci_runner.py` | 14 | `--only` parsing, `unittest` output parsing (incl. Python 3.12+ `NO TESTS RAN`), E2E `--strict`/`--json`/`--build`/`--only`, negative corruption & `--fail-fast`, fail-closed malformed/contradictory/zero-gate/recursion guards, CLI exit `2` |
| `test_universe_and_health.py` | 13 | Universe build/mirrors, `universe-canon.json` schema/referential integrity, JS syntax & sanitizers, `site_health_audit.py` strict + negative regressions |
| **Total** | **84** | **100% passing (0 errors, 0 failures, 0 warnings)** |

---

## Fixes Applied in Final Polish

- **Python 3.12+ zero-test discovery compatibility (`site_ci_runner.py`):** Added `UNITTEST_NO_TESTS_RE` recognition for `NO TESTS RAN` and handled Python 3.12+ exit code `5` cleanly when `tests_run == 0`, so empty test directories report the exact `zero-tests-discovered` fail-closed finding across both Python `< 3.12` and Python `3.12+` (verified on Python `3.13.5`), without false `unparseable-output` noise. Added direct parser coverage in `test_site_ci_runner.py`.

---

## Adversarial Peer Review & Hardening (`2026-12-22`)

### Summary of Hardening Fixes (`git diff --stat` — code/tests)

- `goalworld_site/tools/site_ci_runner.py` (`450` lines changed):
  - **Timeout & CLI boundary hardening:** Added `MAX_TIMEOUT_SECS = 86400`, strict non-bool/integer range checks for `--timeout` and non-empty `--tests-pattern` (exit `2`), safe byte/text decoding on `TimeoutExpired`, distinct `subprocess-timeout` error codes + `timed_out` metric, immediate fail-closed returns on `build.mjs` exec/timeout errors, and 0-byte core artifact detection (`build-empty-core-artifact`).
  - **Strict child JSON & counter reconciliation:** Added `_require_nonneg_int()` (rejects bool/float/str/negative values), strict `findings` list/object validation, `launch_readiness` per-sub-gate status/counter reconciliation (`inconsistent-subgates`) with summary counter propagation, and `reader_a11y_canon` `audit_mode` enum, `audited_pages` string, and WCAG AA/AAA count integrity checks (`invalid-contrast-counts`, `inconsistent-contrast-pass`).
  - **Anti-downgrade & zero-work guards:** Added `_has_dedicated_reader_entry()` defense-in-depth (`reader-mode-downgrade`, `reader-page-unaudited`), runs `build.mjs` when `--build` is paired with `--only reader_a11y_canon`, scopes `unittest` status-token parsing strictly after the final `Ran N tests` line (preventing earlier `OK` spoofing), fails closed when 100% of discovered tests are skipped (`all-tests-skipped`, even without `--strict`), and requires `gates_skipped == 0` plus `gates_warned == 0` (under `--strict`) for overall `passed`.
- `goalworld_site/tools/reader_a11y_canon_audit.py` (`54` lines changed):
  - Enforces all `REQUIRED_READER_THEMES` (`sepia`, `terminal`) in `.reader-surface` CSS overrides (`contrast-theme-missing-<theme>`).
  - Detects `reader.html`, clean-URL `reader/index.html`, and broken/non-regular entries (`os.path.lexists` → `reader-entry-invalid`) so dedicated reader mode never silently downgrades to `book_surface`.
  - Strips query/hash strings from local script `src` attributes and requires `/assets/js/reader-ui.js` to be present and audited in dedicated reader mode (`a11y-reader-js-missing`).
- `goalworld_site/tools/tests/test_site_ci_runner.py` (`263` lines changed):
  - Added 4 adversarial regression tests (`14` → `18` tests) plus tail-scoping parser assertions and expanded `--timeout`/`--tests-pattern` exit-`2` validation covering timeouts + `--fail-fast` JSON schema stability, malformed/contradictory/boolean/negative child JSON, `--build --only reader_a11y_canon`, 100%-skipped test suites, `reader.html`/`reader/index.html`/broken-symlink anti-downgrade, and missing `sepia` reader theme.
- **Code/test diff total:** `3 files changed, 682 insertions(+), 85 deletions(-)` (prior to appending this review section).

### Post-Hardening Verification (`--strict`, Canon v7.1)

Command: `python3 goalworld_site/tools/site_ci_runner.py --strict` → **Exit `0`** (`VERDICT: PASS — 4/4 gates passed, 0 errors, 0 warnings`)

- **Gate counts (4/4 PASS):**
  1. `build`: `PASS` — `mode=preflight`, `26` HTML files, `0` unresolved placeholders (`0` errors, `0` warnings)
  2. `launch_readiness`: `PASS` — `7/7` launch sub-gates passed (`0` errors, `0` warnings)
  3. `reader_a11y_canon`: `PASS` — `mode=book_surface`, `2` pages (`book.html`, `universe.html`), `8/8` WCAG AA (`7` AAA), `0` errors, `0` warnings
  4. `unittests`: `PASS` — **`88` tests OK** (`0` failures, `0` errors, `0` skipped)
- **Exact unit test breakdown (`88` tests across `6` modules):** `test_book_funnel.py` (`8`), `test_check_banned_strings.py` (`9`), `test_launch_readiness_gate.py` (`17`), `test_reader_a11y_canon_audit.py` (`23`), `test_site_ci_runner.py` (`18`), `test_universe_and_health.py` (`13`).

---

`REVIEW: approved`
