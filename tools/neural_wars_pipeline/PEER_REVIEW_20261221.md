# Adversarial Peer Review & Hardening Report — Front 2 Film Pipeline Tooling

- **Date:** 2026-12-21
- **Branch:** `feat/agy-film-pipeline-tooling-20261221`
- **Scope:** `tools/neural_wars_pipeline/` (`__main__.py`, `canon_lint.py`, `qc_reviewer.py`, `templates/qc_reviewer_app.js`, `shortform_assembler.py`, `tests/`, `README.md`)
- **Canon Baseline:** *The Neural Wars: Fractured Code* **v7.1** (15 chapters + epilogue, Kora Vega = partner, `$0.99` launch week / `$3.99` regular, `2027` only, Neo-Citania, zero GoalChain/Solana/crypto/token leaks on film/lore/book surfaces, `"Made with AI"` disclosure)
- **Initial Audit Verdict:** `PASS-WITH-FIXES`
- **Post-Hardening Verdict:** `PASS`
- **Gate Status:** `REVIEW: approved`

---

## Findings Audited & Resolved

### P0 — Critical Canon, Security & Data-Integrity Issues

1. **Missing pre-v7 legacy name detection (`Neo-Veridia`, `Eli Roth`, `Voice of the Void`)** — `tools/neural_wars_pipeline/canon_lint.py`
   - **Risk:** Pre-v7 city/character names (including hyphenated, en/em-dash, spaced, and accented/decomposed Unicode variants like `Neo–Verídia`, `Neo-Veri\u0301dia`, `Eli Roth`) passed linting undetected on both book and film surfaces.
   - **Fix:** Added Unicode accent/dash/quote-folding with exact original-offset mapping (`_fold_accents_with_map`) and new rule `CANON-LEGACY-NAMES` across `book-public`, `film-prompt`, and `all` profiles (with explicit canon negation support so valid docs like `"Neo-Citania (never Neo-Veridia)"` produce zero false positives).

2. **Brand separation not enforced in `film-prompt` profile & missing subtle crypto/token variants** — `tools/neural_wars_pipeline/canon_lint.py`
   - **Risk:** `CANON-BRAND-SEPARATION` ran only on `book-public`/`all`, allowing `GoalChain`/`Solana`/`crypto`/`token`/`web3` leaks in `film-prompt` surfaces, and missed hyphenated/compound variants (`Goal-Chain`, `crypto-wallet`, `token-gated`, `web-3`, `DAO`, `SPL`, `staking`, `dApp`, `play-to-earn`).
   - **Fix:** Extended `BRAND_SEPARATION_CI_RE` / `BRAND_SEPARATION_CS_RE` and ran `_check_brand_separation_block` inside `_check_prompt_text_block` so storyboard prompt fields and markdown/text prompts reject all crypto/web3 leaks without false-positiving on legacy filesystem path fields (`image_path`) in internal scene JSONs.

3. **Date/year rule missed lowercase months, month-year/quarter windows, and `2026` release regressions** — `tools/neural_wars_pipeline/canon_lint.py`
   - **Risk:** English month patterns lacked `re.IGNORECASE` (`april 6, 2027`, `feb 8, 2027` slipped through), and `2026 release`, `Releasing in 2026`, `Coming February 2027`, `Q1 2027`, `2027-02`, `08.02.2027` were completely uncaught.
   - **Fix:** Hardened `EXACT_DATE_PATTERNS` (case-insensitive English/Spanish months while guarding English modal verb `may`, month+year, quarter/season+year, dotted/dashed dates, and non-2027 release/launch/edition year regressions) with zero false positives on valid `2027` copy and `© 2026` copyright lines.

4. **Subtle `CANON-KORA-RELATION` edge cases & cross-sentence false positive** — `tools/neural_wars_pipeline/canon_lint.py`
   - **Risk:** Missed reverse phrasing (`Kora's brother Mileo`, `hermano de Kora`), `hermanita`/`half-sister`/`step-sister`, and `"Mileo Chen's"` in negations; could false-positive across sentences when another named character (e.g., Emma) appeared in the `sister` sentence.
   - **Fix:** Added `KORA_BROTHER_MILEO_RE`, expanded `SISTER_TERM_RE` & `NEGATED_SISTER_RE`, normalized apostrophes/dashes, and added same-sentence named-subject disambiguation.

5. **Silent overwrites & in-place input file destruction (`ffmpeg -y` hardcoded)** — `tools/neural_wars_pipeline/shortform_assembler.py`, `qc_reviewer.py`, `canon_lint.py`
   - **Risk:** `shortform_assembler.py` hardcoded `-y` (allowing `--input == --output` to truncate the source video in place and silently clobbering existing renders/SRTs); `qc_reviewer.py` and `canon_lint.py -o` silently overwrote existing files.
   - **Fix:** Switched `ffmpeg` default to `-n` (`-y` only when `--overwrite` / `-f` is passed), added explicit `--overwrite` opt-in across all three CLIs, refused all input/output collisions and directory targets with exit code `2`, and added atomic writes in `qc_reviewer.py`.

6. **`ffmpeg` filtergraph escaping broke on apostrophes/commas/semicolons in `drawtext` & `subtitles`** — `tools/neural_wars_pipeline/shortform_assembler.py`
   - **Risk:** Verified empirically with `/usr/bin/ffmpeg`: `r"\'"` inside single-quoted `drawtext=text='...'` and `subtitles='...'` caused `ffmpeg` exit code `234`/`254` on apostrophes (e.g., `"Kora's..."`, `kora's.srt`).
   - **Fix:** Replaced with empirically verified `'\''` + newline/comma/semicolon escaping in `escape_drawtext` and two-level `'\\\''` escaping in `escape_ffmpeg_filter_path` (validated end-to-end with real `ffmpeg` encode + `ffprobe` check).

7. **Relative URI scheme injection & symlink path traversal in `qc_reviewer.py` (and `canon_lint.py`)** — `tools/neural_wars_pipeline/qc_reviewer.py:106`, `canon_lint.py`
   - **Risk:** Leaving `:` unescaped in relative `src` URIs (`quote(posix_rel, safe="/:._-~")`) allowed filenames like `javascript:alert(1).png` or `clip:01.mp4` to be interpreted as URL schemes; symlinks pointing outside `--input-dir` crashed `relative_to()` with `ValueError`; broken symlinks crashed `.stat()` with `FileNotFoundError`.
   - **Fix:** Removed `:` from relative `quote()` safe chars (`%3A`), added `<script>` hardening (`<!--`, `\u2028`, `\u2029`), skipped broken symlinks, and blocked symlink traversal outside scanned roots in both `qc_reviewer.py` and `canon_lint.py`.

---

### P1 — Robustness, Schema, Subprocess & UI Bugs

8. **Missing Canon v7.1 pricing check (`$0.99` launch week / `$3.99` regular)** — `tools/neural_wars_pipeline/canon_lint.py`
   - **Fix:** Added clause-scoped `CANON-PRICING` rule catching swapped or wrong launch/regular/eBook prices while leaving paperback/print prices and valid `$0.99 launch week / $3.99 regular` copy clean.

9. **Silent swallowing of malformed JSON & invalid `--world-tokens` / `--ledger` / `--manifest` files** — `tools/neural_wars_pipeline/canon_lint.py`, `qc_reviewer.py`
   - **Fix:** Added `LINT-JSON-INVALID` error finding with exact `lineno`/`colno` for malformed `.json` inputs; made explicit `--world-tokens`, `--manifest`, and `--ledger` fail loudly with clear stderr messages and exit code `2` instead of silently ignoring errors or crashing with tracebacks.

10. **Unhandled `TypeError` / `NaN` / `bool` / `null` crashes & missing `ffprobe` / subprocess error handling** — `tools/neural_wars_pipeline/shortform_assembler.py`
    - **Fix:** Added `_parse_finite_float` and strict string check in `beats_to_cues` (preventing `TypeError` on `null` and `"None"` text cues), added `probe_media()` with `MediaProbeError` (`--probe` + live preflight + duration auto-detection for `afade`), wrapped `subprocess.run` with `--timeout` and `(OSError, TimeoutExpired)` handling, validated 0-byte files, subtitle extensions, even dimensions (`yuv420p`), CRF `0–51`, x264 presets, and `--hook-font` existence.

11. **Lightbox modal opened blank after closing & reopening the same asset + JS prototype lookup bug** — `tools/neural_wars_pipeline/templates/qc_reviewer_app.js`
    - **Fix:** Cleared `data-current-id` when closing the modal so reopening the same asset re-renders media; switched `reviews`/`seenScenes` maps to `Object.create(null)` with `hasOwn` guards; added `rel_path` matching on manifest import; replaced hardcoded `"MP4"` badge with actual uppercase media extension.

12. **Multi-cycle `archived_reviews` loss & `asset_id` collision** — `tools/neural_wars_pipeline/qc_reviewer.py`
    - **Fix:** Carried forward `archived_reviews` across regeneration cycles (and automatically restored entries when assets reappear on disk) and deduplicated colliding `a/b.jpg` vs `a__b.jpg` IDs with a deterministic short SHA-1 suffix.

---

### P2 — CLI Ergonomics & Consistency

13. **Missing `--version` / `-V` flags on individual CLIs & contradictory `--fail-on-warning` status** — `tools/neural_wars_pipeline/canon_lint.py`, `qc_reviewer.py`, `shortform_assembler.py`, `__main__.py`
    - **Fix:** Added `--version` / `-V` to all three sub-CLIs and `-V` to `__main__.py`; passed `fail_on_warning` into text/JSON report formatters so `"status": "fail"` / `FAIL` matches exit code `1`; expanded `CANON-CHAPTER-COUNT` to catch spelled-out English, Spanish `capítulos`, and `Chapter 16+` references; synced `README.md`.

---

## Verification & Test Results

Command executed:

```bash
python3 -W error -m unittest discover -s tools/neural_wars_pipeline/tests -v
```

- **Result:** `Ran 36 tests in 0.994s — OK` (**36/36 passed, 0 warnings, 0 skips**).
- **Smoke checks verified:**
  - `python3 -W error -m tools.neural_wars_pipeline --version` / `-V` and `lint|qc|shortform --version` all exit `0`.
  - `canon_lint.py goalworld_site/src/pages/book.html --profile book-public --require-ai-disclosure --fail-on-warning` → `PASS (errors=0, warnings=0)`.
  - `node --check` passes on standalone `templates/qc_reviewer_app.js` and on inline JS extracted from generated QC HTML.
  - Real `ffmpeg` + `ffprobe` end-to-end 9:16 muted-first encode verified on Unicode path + apostrophe/comma/semicolon/colon/bracket subtitle path & hook card (`has_video=True`, `has_audio=False`, exact target dimensions).

## Final Verdict

**`REVIEW: approved`** — All P0, P1, and P2 findings identified during adversarial review have been fixed, documented, and locked down with zero-warning regression tests.
