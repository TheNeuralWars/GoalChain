# Fractured Code (v7.1) Asset-to-Reel Factory — Engineering & Verification Report

- **Sprint Stamp:** `20261222`
- **Branch:** `feat/agy-asset-to-reel-factory-20261222`
- **Core Modules:**
  - `tools/neural_wars_pipeline/shortform_assembler.py` (`neural-wars-shortform-assembler v1.1.0`, Python 3 stdlib + `ffmpeg`/`ffprobe`)
  - `docs/publishing/the_neural_wars_trilogy/FILM/audio/bed_v3_procedural.py` (pure-NumPy procedural stereo underscore generator, zero `scipy`, zero paid APIs)
  - `docs/publishing/the_neural_wars_trilogy/FILM/plans/REEL_RECIPES_Q1_2027.json` (12 Canon v7.1 shortform reel recipes across `FC-S01`–`FC-S08`)
- **Test Suite:** `tools/neural_wars_pipeline/tests/test_shortform_assembler.py` (19 tests) + full `tools/neural_wars_pipeline` suite = **77 tests total (100% green)**
- **Canon Baseline:** *The Neural Wars: Fractured Code* **v7.1** (15 chapters + epilogue; Kora Vega is Mileo Chen's partner; `$0.99` launch week / `$3.99` regular eBook; public launch year `2027`; Neo-Citania; 432 Hz / 528 Hz motif; muted-first or instrumental procedural audio bed only — zero synthetic AI voices; mandatory `"Made with AI"` disclosure badge on all batch reels; end-card CTA to `goalworld.fun/reader`)
- **Final Verdict:** `REVIEW: approved`

---

## 1. Factory Architecture & Components

The Asset-to-Reel Factory converts QC-approved film assets (`.mp4`/`.mov`/`.webm` clips and `.png`/`.jpg`/`.webp` keyframes) from a `qc_reviewer.py` manifest into ready-to-review **9:16 vertical (`1080x1920`, 30 fps, H.264 `yuv420p` High@L4.1, `+faststart`)** shortform reels with burned-in SRT subtitles, opening hook cards, copper-gold `goalworld.fun/reader` end-cards, and mandatory `"Made with AI"` badges.

| Component | Path | Responsibility |
|---|---|---|
| Shortform Assembler (`v1.1.0`) | `tools/neural_wars_pipeline/shortform_assembler.py` | Single-asset `assemble`, manifest-driven `batch-from-manifest`, SRT validation (`validate-srt`), beat JSON conversion (`beats-to-srt`), still-image Ken Burns `zoompan` (`zoom-in`, `zoom-out`, `pan-left`, `pan-right`), end-card overlay, `PASS`-only QC gate, mandatory `"Made with AI"` enforcement, and no-AI-voice guard. |
| Procedural Audio Bed | `docs/publishing/the_neural_wars_trilogy/FILM/audio/bed_v3_procedural.py` | Pure-NumPy stereo 16-bit PCM WAV underscore (`44100 Hz`) combining sub-drone, sparse 72 BPM industrial pulse, filtered noise pads, and indigo-cold harmonics (528 Hz as soft partial). Causal one-pole lowpass `_one_pole_lp()` uses exact blockwise FFT convolution with boundary carry propagation (matches scalar IIR recurrence to float64 precision without `scipy`). |
| Reel Recipe Catalog | `docs/publishing/the_neural_wars_trilogy/FILM/plans/REEL_RECIPES_Q1_2027.json` | 12 Canon v7.1 recipes (`FC-R01` through `FC-R12`) spanning `FC-S01`–`FC-S08` (7 video recipes at `6.0s` + 5 still-image Ken Burns recipes at `8.0s`; mixed `muted` and `bed` audio modes; `<= 42` chars/line caption beats). |
| Unit & Regression Tests | `tools/neural_wars_pipeline/tests/test_shortform_assembler.py` | 19 unit & integration tests covering SRT/beats validation, ffmpeg command generation, hardening/subprocess errors, `batch-from-manifest` `PASS`-only filtering and `FAIL` rejection, still-image `zoompan` + end-card argv construction, mandatory `"Made with AI"` enforcement, no-AI-voice guards, and pure-NumPy `bed_v3_procedural.py` smoke + IIR accuracy verification. |

### Key Safety & Quality Invariants

- **Strict QC Verdict Gate:** `batch-from-manifest` defaults to `--only-verdict PASS` (optionally permitting `PASS_WITH_NOTES`). Requesting `FAIL` raises a validation error (CLI exit code `2`), and `FAIL`/`UNREVIEWED` assets are logged in `rejected_assets` while recipes targeting them are skipped with `matched_asset_rejected_by_qc_verdict`.
- **Keeper Priority & Path Safety:** Supports `--keepers-first`, `--keepers-only`, `--reel-id`, and `--limit`. When `--assets-root` is supplied, every manifest `rel_path` is checked with `.resolve()` + `is_relative_to()` to block path traversal and NUL bytes.
- **Still-Image Ken Burns (`zoompan`):** Automatically detects `.png`/`.jpg`/`.jpeg`/`.webp`, upscales to a `1.5x` even working canvas (`1620x2880` for `1080x1920`), synthesizes exact frame counts (`d = round(duration_s * fps)`), applies `setsar=1`, and appends `format=yuv420p` to prevent deprecated `yuvj420p` output.
- **Mandatory `"Made with AI"` Watermark:** Every batch reel enforces `ai_disclosure_badge=True` (rendering `drawtext=...text='Made with AI'`). Any recipe setting `ai_disclosure_badge`, `made_with_ai`, or `ai_disclosure` to a falsy value is hard-rejected (CLI exit code `1`).
- **Strict No-AI-Voice Policy:** Only `muted` (`-an`) or pure instrumental procedural WAV beds (`audio_mode="bed"`) are permitted. `keep_source_audio` is forced `False` in batch mode; recipe keys indicating synthetic voice/TTS (`ai_voice`, `tts`, `tts_engine`, `voice_model`, `voiceover`, `voiceover_path`, `synthetic_voice`, `narration_audio`), unsupported `audio_mode` values, and audio bed paths matching synthetic voice/TTS naming patterns are hard-rejected.

---

## 2. CLI Usage

All subcommands run via the unified pipeline CLI (`python3 -m tools.neural_wars_pipeline shortform ...`) or directly via `python3 -m tools.neural_wars_pipeline.shortform_assembler ...`.

### Generate Pure-NumPy Instrumental Audio Bed

```bash
# Synthesize a 16-second loopable stereo 44.1 kHz procedural underscore WAV
python3 docs/publishing/the_neural_wars_trilogy/FILM/audio/bed_v3_procedural.py \
  /workspace/agy-sprint-20261221/rendered-reels/bed_528hz_sample.wav 16
```

### Batch-Assemble Reels from QC Manifest (Dry-Run & Live Render)

```bash
# 1. Dry-run plan (validates PASS-only assets, beats->SRT, guards; writes nothing to output-dir)
python3 -m tools.neural_wars_pipeline shortform batch-from-manifest \
  --manifest /workspace/agy-sprint-20261221/rendered-reels/qc_manifest_sample.json \
  --recipes docs/publishing/the_neural_wars_trilogy/FILM/plans/REEL_RECIPES_Q1_2027.json \
  --assets-root docs/publishing/the_neural_wars_trilogy/FILM/renders \
  --audio-bed /workspace/agy-sprint-20261221/rendered-reels/bed_528hz_sample.wav \
  --output-dir /workspace/agy-sprint-20261221/rendered-reels \
  --keepers-first --limit 3 \
  --dry-run --command-format json

# 2. Live render (PASS-only default, keeper priority, writes MP4 + SRT + JSON report)
python3 -m tools.neural_wars_pipeline shortform batch-from-manifest \
  --manifest /workspace/agy-sprint-20261221/rendered-reels/qc_manifest_sample.json \
  --recipes docs/publishing/the_neural_wars_trilogy/FILM/plans/REEL_RECIPES_Q1_2027.json \
  --assets-root docs/publishing/the_neural_wars_trilogy/FILM/renders \
  --audio-bed /workspace/agy-sprint-20261221/rendered-reels/bed_528hz_sample.wav \
  --output-dir /workspace/agy-sprint-20261221/rendered-reels \
  --keepers-first --limit 3 --preset fast --overwrite \
  --report-out /workspace/agy-sprint-20261221/rendered-reels/batch_render_report.json
```

### Single-Asset Assembly (Still Image Ken Burns + End-Card + Badge)

```bash
python3 -m tools.neural_wars_pipeline shortform assemble \
  --input docs/publishing/the_neural_wars_trilogy/FILM/renders/FC-S01/FC-S01-01.png \
  --output /tmp/sample_still_reel.mp4 \
  --duration 8.0 --ken-burns zoom-in --ken-burns-zoom 0.12 \
  --audio-bed /workspace/agy-sprint-20261221/rendered-reels/bed_528hz_sample.wav \
  --hook-title "432 HZ CAGE" --hook-subtitle "528 Hz refusal — Fractured Code" \
  --end-card --end-card-url "goalworld.fun/reader" \
  --ai-disclosure-badge --dry-run --command-format json
```

---

## 3. Rendered Sample Artifacts & `ffprobe` Verification

Sample renders were written outside the repository working tree under `/workspace/agy-sprint-20261221/rendered-reels/` (no binaries staged inside git).

### Batch Execution Summary (`batch_render_report.json`)

- **Report path:** `/workspace/agy-sprint-20261221/rendered-reels/batch_render_report.json` (`84,162` bytes)
- **Sample manifest:** `/workspace/agy-sprint-20261221/rendered-reels/qc_manifest_sample.json` (`172,254` bytes; `229` total assets: `3` `PASS` with `keeper=true`, `1` `PASS` with `keeper=false`, `1` `FAIL` (`FC-S02__FC-S02-01.mp4`), and `224` `UNREVIEWED`)
- **Batch metrics:** `dry_run: false`, `planned_count: 3`, `rendered_count: 3`, `rejected_asset_count: 225` (`224` `UNREVIEWED` + `1` `FAIL`), `skipped_recipe_count: 8` (including `FC-R04-labyrinth-descent` skipped specifically because `FC-S02__FC-S02-01.mp4` had status `FAIL`), `error_count: 0`, `warnings: []` across all 3 rendered reels.

### Rendered 1080x1920 Reels (`ffprobe` Verified from `batch_render_report.json`)

| Reel ID | Output Path | Paired SRT | Source Asset (`status` / `keeper`) | Type & Motion | Audio Mode | Size (bytes) | `ffprobe` Stream Summary |
|---|---|---|---|---|---|---|---|
| `FC-R01-sector17-link-cut` | `/workspace/agy-sprint-20261221/rendered-reels/FC-R01-sector17-link-cut.mp4` | `/workspace/agy-sprint-20261221/rendered-reels/FC-R01-sector17-link-cut.srt` (`214` B) | `FC-S01__FC-S01-01.mp4` (`PASS` / `true`) | `video` (`cover`) | `muted` (`-an`) | `6,099,339` | `h264`, `1080x1920`, `6.0s`, `has_video=true`, `has_audio=false` |
| `FC-R02-copper-leaf-refusal` | `/workspace/agy-sprint-20261221/rendered-reels/FC-R02-copper-leaf-refusal.mp4` | `/workspace/agy-sprint-20261221/rendered-reels/FC-R02-copper-leaf-refusal.srt` (`219` B) | `FC-S01__FC-S01-01.png` (`PASS` / `true`) | `image` (`zoom-in`, 240 frames @ 30 fps) | `bed` (`bed_528hz_sample.wav`, AAC 192k 48 kHz stereo) | `2,459,221` | `h264`, `1080x1920`, `8.0s`, `has_video=true`, `has_audio=true` |
| `FC-R03-kora-vega-partner` | `/workspace/agy-sprint-20261221/rendered-reels/FC-R03-kora-vega-partner.mp4` | `/workspace/agy-sprint-20261221/rendered-reels/FC-R03-kora-vega-partner.srt` (`206` B) | `FC-S01__FC-S01-03.mp4` (`PASS` / `true`) | `video` (`cover`) | `bed` (`bed_528hz_sample.wav`, AAC 192k 48 kHz stereo) | `8,502,963` | `h264`, `1080x1920`, `6.0s`, `has_video=true`, `has_audio=true` |

### Procedural Audio Bed & Frame-Check Artifacts

- **Procedural WAV bed:** `/workspace/agy-sprint-20261221/rendered-reels/bed_528hz_sample.wav` (`2,822,444` bytes; `ffprobe`: `pcm_s16le`, `44100 Hz`, `2` channels, `16.000s`, `1411.2 kbps`)
- **Visual inspection frames** under `/workspace/agy-sprint-20261221/rendered-reels/verify_frames/`:
  - `/workspace/agy-sprint-20261221/rendered-reels/verify_frames/r01_hook.png` (`1,471,614` bytes)
  - `/workspace/agy-sprint-20261221/rendered-reels/verify_frames/r01_endcard.png` (`1,696,584` bytes)
  - `/workspace/agy-sprint-20261221/rendered-reels/verify_frames/r02_kb_mid.png` (`1,712,085` bytes)
  - `/workspace/agy-sprint-20261221/rendered-reels/verify_frames/r02_endcard.png` (`1,480,812` bytes)

---

## 4. Canon v7.1 & Policy Compliance

| Requirement | Enforcement & Evidence | Status |
|---|---|---|
| Canon v7.1 facts (15 chapters + epilogue; Kora Vega = Mileo Chen's partner; `$0.99` launch week / `$3.99` regular; `2027` only; Neo-Citania; 432 Hz / 528 Hz) | Verified across all 12 recipes in `REEL_RECIPES_Q1_2027.json` via `python3 -m tools.neural_wars_pipeline.canon_lint --profile all --require-ai-disclosure` → `PASS (profile=all, files=1, errors=0, warnings=0)`. | PASS |
| No store names & no exact launch dates | Recipes, default end-card titles, and documentation reference only year `2027` and `goalworld.fun/reader` with zero marketplace names or calendar launch dates. | PASS |
| Mandatory `"Made with AI"` disclosure | Hard-enforced in `plan_batch_from_manifest()` (`ai_disclosure_badge=True` on all items; recipe disable attempts fail with batch error + CLI exit code `1`). Present in `drawtext` chain of all 3 rendered reels. | PASS |
| Zero synthetic AI voiceover | Enforced in `_assert_no_ai_voice_audio_path()` and `plan_batch_from_manifest()` (`FORBIDDEN_VOICE_RECIPE_KEYS`, `audio_mode in {"muted", "bed"}`, `keep_source_audio=False`). Audio beds are pure-NumPy instrumental WAV only. | PASS |
| Zero spend / local-only / unpublished | All code uses Python stdlib, NumPy, and local `ffmpeg`/`ffprobe`. No deploys, no publishing, no external API spend, no modifications to `main`. | PASS |

---

## 5. Test Suite Verification

Command executed from repository root:

```bash
python3 -m unittest discover -s tools/neural_wars_pipeline -v
```

| Test Module | Test Count | Result |
|---|---:|---|
| `tools/neural_wars_pipeline/tests/test_shortform_assembler.py` | **19** | PASS (14 prior + 5 new factory/guard/`bed_v3_procedural` tests) |
| `tools/neural_wars_pipeline/tests/test_canon_continuity_qc.py` | **36** | PASS |
| `tools/neural_wars_pipeline/tests/test_canon_lint.py` | **16** | PASS |
| `tools/neural_wars_pipeline/tests/test_qc_reviewer.py` | **6** | PASS |
| **Total** | **77** | **100% Green (0 failures, 0 errors)** |

### Newly Added Tests in `test_shortform_assembler.py` (`TestAssetToReelFactoryAndGuards`)

1. `test_batch_from_manifest_pass_only_filtering_and_rejects_fail` — Verifies `PASS`-only default filtering, `FAIL` rejection in `parse_only_verdicts` and CLI `--only-verdict FAIL` (exit code `2`), `matched_asset_rejected_by_qc_verdict` diagnostics, `--keepers-first` ordering, `--keepers-only` filtering, `--assets-root` traversal guard, and live dry-run JSON against `REEL_RECIPES_Q1_2027.json`.
2. `test_still_image_zoompan_argv_construction_and_end_card` — Verifies all 4 Ken Burns motions (`zoom-in`, `zoom-out`, `pan-left`, `pan-right`), `cover`/`contain` 1.5x working canvas (`1620x2880`), `zoompan` frame count (`d=240`), `format=yuv420p`, copper-gold `goalworld.fun/reader` end-card, looped instrumental audio fade-out, and invalid still-image option rejection.
3. `test_mandatory_made_with_ai_enforcement` — Verifies implicit enforcement of `"Made with AI"` when omitted from recipes and hard rejection (API error + CLI exit code `1`) when a recipe tries to disable it (`false`, `0`, `"false"`, `"off"`).
4. `test_no_ai_voice_guard` — Verifies rejection of synthetic voice/TTS audio paths, forbidden voice recipe keys, and invalid `audio_mode` values while allowing clean procedural instrumental WAV beds.
5. `test_bed_v3_procedural_pure_numpy_smoke_and_iir_accuracy` — Verifies AST import purity (contains `numpy`, zero `scipy`), exact float64 equivalence of blockwise `_one_pole_lp()` against scalar IIR recurrence across block boundaries, stereo `build()` output shape/finiteness/peak/decorrelation, and 16-bit stereo PCM `write_wav()` integrity.

---

## 6. Review Verdict

- **Status:** `REVIEW: approved`
- **Summary:** All 3 deliverables (`bed_v3_procedural.py`, `shortform_assembler.py v1.1.0`, `REEL_RECIPES_Q1_2027.json`) and 3 real `1080x1920` rendered reels + procedural WAV bed are verified on disk, Canon v7.1 compliant (`canon_lint` 0 errors / 0 warnings), and backed by 77/77 passing tests.
