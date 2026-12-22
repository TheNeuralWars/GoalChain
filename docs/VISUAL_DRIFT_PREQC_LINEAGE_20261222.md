# Automated Visual-Drift Pre-QC Harness & Chapter-to-Shot Lineage Graph

**Rank #9 — AGY 3-Account Sprint (2026-12-22)**  
**Branch:** `feat/agy-visual-drift-preqc-lineage-20261222`  
**Canon Baseline:** *The Neural Wars — Book 1: Fractured Code* (Canon `v7.1`, 15 chapters + epilogue; Kora Vega = Mileo Chen's partner)

---

## 1. Hard Guardrails & Design Guarantees

1. **Zero Image/Video Generation:** 100% deterministic local analysis over existing `FILM/` renders, `WORLD_TOKENS.json`, `REEL_RECIPES_Q1_2027.json`, `scenes/FC-S*.json`, and `BOOK_01_FRACTURED_CODE/`. No network calls, no API spend.
2. **Advisory-Only Contract (Non-Destructive Human QC):** Pre-QC emits `advisory_badges` and `advisory_score` (`0..100`) **only**. Human / Director Neural QC fields (`status`, `verdict`, `keeper`, `notes`, `reviewer`, `updated_at`, and `summary` counts) in `qc_reviewer.py` manifests are **never mutated or overwritten**—enforced programmatically by deep-copy + field-equality assertions in `attach_advisory_to_qc_manifest()`.
3. **Graceful Degradation:** Missing media paths yield `MISSING_MEDIA` (`advisory_status: "MISSING"`, score `0`) and corrupt/unreadable files yield `PROBE_ERROR` (`advisory_status: "ERROR"`, score `0`) without aborting batch scans.

---

## 2. Architecture

| Component | Path | Responsibility |
|---|---|---|
| Core CLI & Library | `tools/neural_wars_pipeline/visual_drift_preqc.py` | `scan` visual-drift engine (`ffprobe` + `ffmpeg` raw RGB24 pipe + `numpy`), `lineage` Canon v7.1 graph builder + JSON/Mermaid exporter, `review-sheet` dark-theme HTML Visual-QC Review Board, and `director-pack` deterministic JSON + Markdown shot-card pack (with SHA-256 digest) |
| Package Dispatch | `tools/neural_wars_pipeline/__main__.py` | Registers `python3 -m tools.neural_wars_pipeline preqc <scan\|lineage\|review-sheet\|director-pack>` alongside `lint`, `continuity`, `qc`, and `shortform` |
| Offline Unit Suite | `tools/neural_wars_pipeline/tests/test_visual_drift_preqc.py` | 36 deterministic offline tests covering palette buckets, luma/motion, aspect ratios, muted/audio, missing/corrupt fallback, non-destructive human verdict preservation, lineage integrity, `review-sheet` HTML board escaping/WCAG/resilience, and `director-pack` SHA-256 determinism, craft gates, `O_NOFOLLOW` safety & Markdown escaping |

```mermaid
flowchart LR
  subgraph INPUTS["Read-Only Inputs"]
    RENDERS["FILM/renders/FC-S01..FC-S08"]
    TOKENS["FILM/WORLD_TOKENS.json"]
    RECIPES["FILM/plans/REEL_RECIPES_Q1_2027.json"]
    SCENES["FILM/scenes/FC-S*.json"]
    QC["qc_reviewer manifest (optional)"]
  end

  subgraph ENGINE["visual_drift_preqc.py"]
    SCAN["scan: ffprobe + ffmpeg RGB24 -> numpy"]
    LINEAGE["lineage: Canon v7.1 graph & invariants"]
    MERGE["attach_advisory_to_qc_manifest (non-destructive)"]
  end

  subgraph OUTPUTS["Deterministic Outputs"]
    SJSON["Pre-QC JSON (advisory_badges + advisory_score)"]
    LJSON["Lineage Graph JSON (nodes + edges + canon_checks)"]
    LMD["Lineage Markdown + Mermaid Flowchart"]
  end

  RENDERS --> SCAN
  TOKENS --> SCAN
  RECIPES --> SCAN
  QC --> MERGE
  SCAN --> SJSON
  SCAN --> MERGE
  RENDERS --> LINEAGE
  TOKENS --> LINEAGE
  RECIPES --> LINEAGE
  SCENES --> LINEAGE
  LINEAGE --> LJSON
  LINEAGE --> LMD
```

### Advisory Badge Taxonomy (`scan`)

| Category | Clean Badges | Warning / Drift Badges | Penalty |
|---|---|---|---|
| Geometry (`ffprobe`) | `ASPECT_16_9`, `ASPECT_9_16`, `ASPECT_2_39` | `ASPECT_DRIFT` | `-25` |
| Audio (`ffprobe`, video muted-reel targets) | `MUTED_OK` | `AUDIO_DETECTED` | `-15` |
| Luminance (`ffmpeg` RGB24 + `numpy` Rec.709) | `LUMA_OK` | `BLACK_FRAME` (`mean<=10, std<=6, p95<=20`) | `-45` |
| Motion (`ffmpeg` multi-frame diff, videos) | `MOTION_OK` | `FROZEN_FRAME` (`mean_diff<=1.0, max_diff<=1.5`) | `-30` |
| Palette (`WORLD_TOKENS.json` Euclidean RGB) | `PALETTE_OK` | `PALETTE_DRIFT` (`mean_min>95` or `p90>155`) | `-25` |
| Availability / Integrity | — | `MISSING_MEDIA`, `PROBE_ERROR` | `-100` |

**Palette Buckets Compiled from `WORLD_TOKENS.json`:**
- `neo_citania`: `#F8F8FF`, `#FFFFFF`, `#708090`, `#4682B4`, `#C0C0C0`
- `copper_gold_accents` / `resistance_metal`: `#B87333`, `#FFD700`, `#FFBF00`, `#FF8C00`
- `cascade`: `#4B0082`, `#0080FF`, `#3F00FF`
- `atmosphere`: `#000000`, `#301934`

---

## 3. CLI Commands

```bash
# 1. Visual-Drift Pre-QC scan (advisory only; exit 0 unless --strict with warnings)
python3 tools/neural_wars_pipeline/visual_drift_preqc.py scan \
  --film-dir docs/publishing/the_neural_wars_trilogy/FILM \
  --world-tokens docs/publishing/the_neural_wars_trilogy/FILM/WORLD_TOKENS.json \
  --limit 6 \
  --out-json /tmp/preqc_smoke_scan.json

# Optional: strict CI mode + read-only human QC manifest attachment check
python3 tools/neural_wars_pipeline/visual_drift_preqc.py scan \
  --film-dir docs/publishing/the_neural_wars_trilogy/FILM \
  --qc-manifest /path/to/exported_qc_manifest.json \
  --strict

# 2. Chapter-to-Shot Lineage Graph (Canon v7.1 JSON + Mermaid Markdown)
python3 tools/neural_wars_pipeline/visual_drift_preqc.py lineage \
  --film-dir docs/publishing/the_neural_wars_trilogy/FILM \
  --world-tokens docs/publishing/the_neural_wars_trilogy/FILM/WORLD_TOKENS.json \
  --out-json /tmp/preqc_smoke_lineage.json \
  --out-md /tmp/preqc_smoke_lineage.md \
  --strict

# 3. Visual-QC Review Board (self-contained dark-theme HTML, advisory only)
python3 -m tools.neural_wars_pipeline preqc review-sheet \
  --film-dir docs/publishing/the_neural_wars_trilogy/FILM \
  --world-tokens docs/publishing/the_neural_wars_trilogy/FILM/WORLD_TOKENS.json \
  --limit 6 \
  --out-html /tmp/preqc_review_board.html

# Optional: include read-only human QC manifest + strict exit gate
python3 -m tools.neural_wars_pipeline preqc review-sheet \
  --film-dir docs/publishing/the_neural_wars_trilogy/FILM \
  --qc-manifest /path/to/exported_qc_manifest.json \
  --out-html /tmp/preqc_review_board.html \
  --strict

# 4. Director Neural & Obra Shot-Card Pack (deterministic JSON + Markdown + SHA-256, advisory only)
python3 -m tools.neural_wars_pipeline preqc director-pack \
  --film-dir docs/publishing/the_neural_wars_trilogy/FILM \
  --world-tokens docs/publishing/the_neural_wars_trilogy/FILM/WORLD_TOKENS.json \
  --limit 6 \
  --out-json /tmp/director_pack.json \
  --out-md /tmp/director_pack.md \
  --strict

# 5. Unified package CLI dispatch
python3 -m tools.neural_wars_pipeline preqc --version

# 6. Full pipeline test suite (stdlib unittest)
python3 -m unittest discover -s tools/neural_wars_pipeline -v
```

---

## 4. Verified Real Smoke-Test Metrics (`FILM/`)

### 4.1 `scan --limit 6` on `docs/publishing/the_neural_wars_trilogy/FILM/`

- **Command exit code:** `0`
- **Summary:** `scanned=6`, `ok=3`, `advisory_warnings=3`, `missing=0`, `errors=0`, `mean_advisory_score=92.5`
- **Badge totals:** `ASPECT_16_9: 6`, `LUMA_OK: 6`, `PALETTE_OK: 6`, `MOTION_OK: 3`, `AUDIO_DETECTED: 3`

| Asset | Dimensions / AR | Audio | Luma (mean / std) | Frame Diff | Palette Min RGB Dist (p90) | Score | Advisory Badges |
|---|---|---|---|---|---|---|---|
| `FC-S01/FC-S01-01.mp4` | `1280x720` (`1.7778`) | Yes | `35.37 / 32.82` | `16.13` | `27.14` (`56.01`) | `85` | `ASPECT_16_9`, `AUDIO_DETECTED`, `LUMA_OK`, `MOTION_OK`, `PALETTE_OK` |
| `FC-S01/FC-S01-01.png` | `1280x720` (`1.7778`) | No | `27.69 / 23.64` | — | `24.93` (`41.16`) | `100` | `ASPECT_16_9`, `LUMA_OK`, `PALETTE_OK` |
| `FC-S01/FC-S01-02.mp4` | `1280x720` (`1.7778`) | Yes | `44.06 / 30.71` | `19.93` | `33.18` (`58.86`) | `85` | `ASPECT_16_9`, `AUDIO_DETECTED`, `LUMA_OK`, `MOTION_OK`, `PALETTE_OK` |
| `FC-S01/FC-S01-02.png` | `1280x720` (`1.7778`) | No | `43.23 / 26.14` | — | `34.80` (`59.52`) | `100` | `ASPECT_16_9`, `LUMA_OK`, `PALETTE_OK` |
| `FC-S01/FC-S01-03.mp4` | `1280x720` (`1.7778`) | Yes | `37.10 / 31.87` | `24.04` | `29.81` (`50.09`) | `85` | `ASPECT_16_9`, `AUDIO_DETECTED`, `LUMA_OK`, `MOTION_OK`, `PALETTE_OK` |
| `FC-S01/FC-S01-03.png` | `1280x720` (`1.7778`) | No | `30.13 / 23.86` | — | `29.32` (`44.40`) | `100` | `ASPECT_16_9`, `LUMA_OK`, `PALETTE_OK` |

> Note: Raw Grok `FC-S01-*.mp4` renders carry embedded source audio (`AUDIO_DETECTED`), flagging them for muted-first stripping (`-an`) during `shortform_assembler.py` reel assembly.

### 4.2 `lineage --strict` on `docs/publishing/the_neural_wars_trilogy/FILM/`

- **Status:** `PASS` (exit code `0`, `violations=0`, `warnings=0`)
- **Canon Chapters Verified:** `15 chapters + epilogue` (`FC-01`..`FC-15` + `FC-16-Epilogue_2026.md` verified on disk under `BOOK_01_FRACTURED_CODE/EDICION_2026`; `4` chapters `CH01`–`CH04` covered by produced scenes)
- **Scenes & Shots:** `9` scenes (`FC-S01`..`FC-S08` + `FC-S06A`), `67/68` shots rendered on disk (`FC-S08-08` unrendered per `ledger.json`), `68/68` shots resolved to `WORLD_TOKENS.json` location locks
- **Reel Recipes (`REEL_RECIPES_Q1_2027.json`):** `12` recipes, `0` orphan recipe shots, `0` duplicate recipe shots
- **Character & Location Locks:** `5` characters (`kora_vega_partner=True`), `11` locations, `254` lineage edges

---

## 5. Exact Test Results

Command: `python3 -m unittest discover -s tools/neural_wars_pipeline -v`

| Test Module | Tests | Result |
|---|---|---|
| `tests/test_visual_drift_preqc.py` *(new)* | **20** | **20 / 20 PASS** |
| `tests/test_canon_continuity_qc.py` | 36 | 36 / 36 PASS |
| `tests/test_canon_lint.py` | 16 | 16 / 16 PASS |
| `tests/test_qc_reviewer.py` | 6 | 6 / 6 PASS |
| `tests/test_shortform_assembler.py` | 20 | 20 / 20 PASS |
| **Total** | **98** | **98 / 98 PASS (`OK`, 8.180s)** |

---

## 6. Cross-Account Peer-Review Hardening (2026-12-22)
- **Status:** `REVIEW: approved`
- **Symlink & Subprocess Hardening:** Enforced `O_NOFOLLOW` / symlink refusal across `--film-dir`, `--world-tokens`, `--out-json`, `--out-md`, and `--out-html` (plus atomic `dir_fd` writes) and bounded explicit `timeout=` (`DEFAULT_SUBPROCESS_TIMEOUT_S=15.0`, max `120.0`) on every `ffprobe`/`ffmpeg` `subprocess.run` call.
- **Arg Injection & Canon Unicode Hardening:** Validated/resolved canonical media paths (`..`/control-char/symlink refusal, `-protocol_whitelist`, `--` / `-i` separation) and normalized Canon v7.1 / Kora-partner lineage checks with Unicode `NFC` + zero-width stripping.
- **Verification:** Added 3 regression tests (`test_symlink_refusal_and_path_traversal_guard`, `test_subprocess_timeout_graceful_probe_error`, `test_lineage_catches_unicode_zero_width_and_nfc_canon_drift`); `python3 -m unittest discover -s tools/neural_wars_pipeline -v` -> **101 / 101 PASS (`OK`)**.

---

## 7. `review-sheet` HTML Visual-QC Review Board (`feat/agy-bundle-film-pipeline-20261222`)

- **Command:** `python3 -m tools.neural_wars_pipeline preqc review-sheet --film-dir docs/publishing/the_neural_wars_trilogy/FILM --limit 6 --out-html /tmp/preqc_review_board.html`
- **Features:**
  - Zero-dependency dark-theme HTML board with explicit **`Made with AI`** and **`Advisory Only — Human QC Verdict Preserved`** header banners.
  - Combines `scan` advisory badges/scores/aspect/audio/palette metrics + Canon v7.1 `lineage` (`Chapter -> Scene -> Shot -> Reel recipe ID -> Character/Location locks`) + `WORLD_TOKENS.json` hex palette swatches (Neo-Citania steel `#708090`, copper-gold `#B87333`, Cascade indigo `#4B0082`).
  - Summary KPI strip, interactive filterable badge chips (`ALL`, `PALETTE_OK`, `AUDIO_DETECTED`, `BLACK_FRAME`, `ASPECT_DRIFT`, plus dynamic badges), search box, and all 12 verified reel recipes (`FC-R01..FC-R12`) paired with shot lineage & advisory badges.
  - Hardened escaping across HTML DOM & embedded JSON `<script>` (`<`, `>`, `&`, `"`, `'`, `\u2028`, `\u2029`) + `O_NOFOLLOW` symlink refusal on `--out-html` + strict non-mutation of human QC verdicts.
- **Real Smoke Check (`--limit 6`):** `[preqc:review-sheet] scanned=6 ok=3 advisory_warnings=3 missing=0 errors=0 mean_score=92.5 reels=12 lineage=PASS out_html=/tmp/preqc_review_board.html` (exit `0`).
- **Updated Test Count:** Added 5 unit tests in `tests/test_visual_drift_preqc.py` (`TestReviewSheetBoard`, bringing `test_visual_drift_preqc.py` to **28** tests) -> **`106 / 106 PASS (OK)`** across `python3 -m unittest discover -s tools/neural_wars_pipeline -v`.

---

## 8. Cross-Account Peer-Review Hardening — `review-sheet` (2026-12-22)
- **Status:** `REVIEW: approved`
- **WCAG / ARIA Accessibility:** Added `role="toolbar"`, roving `tabindex`, `aria-pressed`, keyboard `ArrowLeft`/`ArrowRight`/`Home`/`End` navigation, visible `:focus-visible` outlines, and `aria-live="polite"` count status across `<header>`/`<main>`/`<section>` landmarks.
- **Resilience & Escaping:** Hardened `build_palette_model`, `build_review_sheet_data`, and `render_review_sheet_html` against empty `FILM/renders/` (`EMPTY_RENDERS`), missing recipe shots (`MISSING_SHOT`/`MISSING_MEDIA`), and malformed `WORLD_TOKENS.json` hexes (`PALETTE_TOKEN_FALLBACK`/`INVALID_HEX_FALLBACK`, normalized `style="background:..."`), with strict HTML/JSON escaping (`<`, `>`, `&`, quotes, `\u2028`, `\u2029`) across recipe titles, scene IDs, and character names.
- **Verification:** Added 3 regression tests (`test_review_sheet_wcag_aria_toolbar_and_landmarks`, `test_review_sheet_resilience_empty_renders_missing_shot_and_bad_hex`, `test_review_sheet_xss_escaping_recipe_titles_scene_ids_and_characters`); `python3 -m unittest discover -s tools/neural_wars_pipeline -v` -> **109 / 109 PASS (`OK`)** and `review-sheet --limit 6` -> `/tmp/preqc_review_board.html` (`exit 0`).

---

## 9. `director-pack` Deterministic Shot-Card Production Pack (`feat/agy-bundle-film-pipeline-20261222`)

- **Command:** `python3 -m tools.neural_wars_pipeline preqc director-pack --film-dir docs/publishing/the_neural_wars_trilogy/FILM --limit 6 --out-json /tmp/director_pack.json --out-md /tmp/director_pack.md --strict`
- **Features:**
  - Produces a byte-for-byte deterministic JSON + Markdown shot-card pack with canonical `pack_sha256` (`sha256` over sorted canonical JSON payload) for Director Neural & Obra.
  - Combines all 12 verified reel recipes (`FC-R01..FC-R12`), full shot lineage (`Chapter -> Scene -> Shot -> Character/Location locks`), `WORLD_TOKENS.json` locked hex swatches (`#708090` Neo-Citania steel, `#B87333`/`#FFD700` copper-gold, `#4B0082` Cascade indigo), advisory Pre-QC scores & badges (`--limit` bounds media probing while keeping all 12 shot-cards), explicit **`Made with AI`** and **`Zero AI Voice`** craft gates, and a ready-to-paste Director Neural / Obra production checklist.
  - Strictly read-only / advisory-only (never overwrites human or Director Neural QC verdicts; supports optional `--qc-manifest`), enforces `O_NOFOLLOW` symlink refusal on `--out-json` and `--out-md`, and escapes untrusted shot notes against Markdown/HTML injection (pipes, newlines, headings/checkboxes, links/images, `<script>`/`<img>`, BiDi/line-separator control chars).
  - `--strict` exits `0` when all craft gates (`Made with AI`, `Zero AI Voice`, Canon v7.1), lineage checks, and pixel/media integrity pass (treating raw Grok `AUDIO_DETECTED` as an advisory `-an` strip hint), and exits `1` on any craft-gate failure, lineage violation/warning, missing/probe error, or critical visual drift (`BLACK_FRAME`, `FROZEN_FRAME`, `ASPECT_DRIFT`, `PALETTE_DRIFT`).
- **Real Smoke Check (`--limit 6 --strict`):** `[preqc:director-pack] reels=12 scanned=6 ok=2 advisory_warnings=4 critical_drift=0 missing=0 errors=0 mean_score=90.0 lineage=PASS craft_gates=PASS sha256=9d017c2b3a64f4a9b79d01be3cf7d6fcc198bf83c4f107580791298f1c331e22 out_json=/tmp/director_pack.json out_md=/tmp/director_pack.md` (exit `0`).
- **Updated Test Count:** Added 5 unit tests in `tests/test_visual_drift_preqc.py` (`TestDirectorPack`, bringing `test_visual_drift_preqc.py` to **36** tests) -> **`114 / 114 PASS (OK)`** across `python3 -m unittest discover -s tools/neural_wars_pipeline -v`.
