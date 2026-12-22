# Fractured Code (v7.1) Film Canon & Storyboard Continuity QC — Engineering & Review Report

- **Date:** 2026-12-22
- **Branch:** `feat/agy-film-canon-continuity-qc-20261222`
- **Module:** `tools/neural_wars_pipeline/canon_continuity_qc.py` (`neural-wars-canon-continuity-qc v1.0.0`, schema `1.0.0`, Python 3 stdlib only, zero third-party dependencies)
- **Test Suite:** `tools/neural_wars_pipeline/tests/test_canon_continuity_qc.py` (36 tests) + existing pipeline suite (36 tests) = **72 tests total**
- **Canon Baseline:** *The Neural Wars: Fractured Code* **v7.1** (15 chapters + epilogue; Kora Vega = Mileo Chen's partner, never sister/sibling, never Kora Chen; `$0.99` launch week / `$3.99` regular eBook; public launch year `2027` only; Neo-Citania; zero GoalChain/Solana/crypto/token/web3 leaks on narrative surfaces; captions-first / Nico's voice — zero synthetic AI voiceover; `"Made with AI"` disclosure for AI video)
- **Final Verdict:** `REVIEW: approved`

---

## 1. Purpose & Architecture

`canon_continuity_qc.py` is an offline, zero-dependency, **pre-spend quality-control gate** for *The Neural Wars* film pipeline. It audits scene storyboards, shot-lists, visual prompts, audio/caption manifests, SRT subtitle tracks, and prompt documentation **before** any image/video generation spend occurs.

### Core Public API & Data Models

| Symbol | Role |
|---|---|
| `QcConfig` | Immutable validation configuration (`strict`, duration bounds, WPM thresholds, `check_assets_exist`, `base_dir`, `world_tokens`) |
| `QcFinding` | Structured finding record (`file`, `category`, `rule_id`, `severity`, `shot_id`, `location`, `line`, `message`, `match`) |
| `AuditReport` | Aggregated report with `error_count`, `warning_count`, `passed`, `summary_by_category()`, and JSON serialization (`to_dict()`) |
| `parse_timecode_seconds()` | Parses finite numeric seconds, `HH:MM:SS[,.]mmm`, and `MM:SS[,.]mmm` timecodes |
| `validate_local_asset_path()` | Enforces traversal, absolute-escape, NUL-byte, symlink-containment, and optional on-disk existence invariants |
| `audit_content()` / `audit_file()` / `audit_paths()` | Library entrypoints for in-memory strings, single files, or multi-target directory scans |
| `format_text_report()` / `format_json_report()` | Human-readable CLI summary and schema-versioned (`1.0.0`) JSON output |
| `build_arg_parser()` / `main()` | CLI argument validation, safe output guards, and deterministic exit-code handling |

---

## 2. CLI Usage

The validator is exposed both through the unified pipeline CLI (`tools/neural_wars_pipeline/__main__.py`, registered under the `continuity` subcommand) and directly as a module/script:

```bash
# 1. Unified package CLI (registered subcommand in tools/neural_wars_pipeline/__main__.py)
python3 -m tools.neural_wars_pipeline continuity <path_or_dir>... [options]

# 2. Direct module execution
python3 -m tools.neural_wars_pipeline.canon_continuity_qc <path_or_dir>... [options]

# 3. Direct script execution
python3 tools/neural_wars_pipeline/canon_continuity_qc.py <path_or_dir>... [options]
```

### Common Examples

```bash
# Strict JSON pre-spend audit of a shot or scene against WORLD_TOKENS.json
python3 -m tools.neural_wars_pipeline continuity \
  docs/publishing/the_neural_wars_trilogy/FILM/schemas/shot_schema_v2.example.json \
  --world-tokens docs/publishing/the_neural_wars_trilogy/FILM/WORLD_TOKENS.json \
  --strict --json

# Audit a full directory with local asset containment & existence checks, writing a JSON report
python3 tools/neural_wars_pipeline/canon_continuity_qc.py \
  docs/publishing/the_neural_wars_trilogy/FILM/scenes/ \
  --base-dir docs/publishing/the_neural_wars_trilogy/FILM \
  --check-assets-exist \
  --json --output /tmp/film_qc_report.json --overwrite

# Print tool version
python3 -m tools.neural_wars_pipeline continuity --version
```

### Supported CLI Flags

| Flag | Default | Description |
|---|---|---|
| `paths` | *(required, 1+)* | Storyboard JSON, audio manifest JSON, SRT, Markdown, text files, or directories |
| `--strict` | `False` | Exit `1` on warnings as well as errors, and enforce stricter completeness checks |
| `--json` | `False` | Emit machine-readable JSON report (`schema_version: "1.0.0"`) |
| `--ext` | `.json,.srt,.md,.txt` | Comma-separated file extensions included during directory discovery |
| `--world-tokens PATH` | auto-discovered | Explicit path to `WORLD_TOKENS.json` |
| `--min-shot-duration FLOAT` | `0.5` | Minimum valid shot duration in seconds |
| `--max-shot-duration FLOAT` | `15.0` | Maximum valid shot duration in seconds |
| `--max-scene-duration FLOAT` | `120.0` | Default maximum total scene duration budget in seconds |
| `--warn-wpm FLOAT` | `160.0` | Warning WPM ceiling for voiceover/captions |
| `--max-wpm FLOAT` | `180.0` | Error WPM ceiling for voiceover/captions |
| `--base-dir DIR` | `None` | Root directory for local asset symlink-containment and existence checks |
| `--check-assets-exist` | `False` | Fail (`HYGIENE-ASSET-MISSING`) if relative local asset paths do not exist on disk |
| `-o, --output PATH` | stdout | Write report to a file (refuses overwriting existing files unless `--overwrite` is set; never overwrites an input file) |
| `--overwrite` | `False` | Opt-in flag permitting overwrite of an existing `--output` file |
| `-V, --version` | — | Print `neural-wars-canon-continuity-qc 1.0.0` and exit `0` |

### Exit Codes

- **`0` (PASS):** No errors found (warnings allowed unless `--strict` is set).
- **`1` (FAIL):** One or more validation errors found, or any warnings found under `--strict`.
- **`2` (USAGE / CONFIG / IO ERROR):** Invalid arguments, non-finite/inverted numeric bounds, missing target/tokens/`--base-dir`, empty discovery set, directory output target, input/output collision, or existing `--output` without `--overwrite`.

---

## 3. Four QC Validation Pillars

All findings are grouped into four domain pillars (plus `schema` for malformed JSON / non-object shot entries):

### Pillar 1 — Canon v7.1 & Character Locks (`canon`)

Audits every narrative, prompt, caption, voiceover, and metadata text surface against *Fractured Code* v7.1 canon and `WORLD_TOKENS.json` locks:

- **Relationship & Identity (`CANON-KORA-RELATION`, `CANON-KORA-NAME`):** Kora Vega is Mileo Chen's **partner** (never sister/sibling, never `Kora Chen`), with negation-aware guards so explicit canon notes like `"never Kora Chen, never Mileo's sister"` produce zero false positives.
- **Structure & Pricing (`CANON-CHAPTER-COUNT`, `CANON-PRICING`):** Enforces **15 chapters + epilogue** (catching wrong integer/spelled-out EN/ES totals, `chapter_count` fields, and Chapter 16+ overflow) and canonical `$0.99` launch week / `$3.99` regular eBook pricing.
- **Launch Window (`CANON-LAUNCH-DATE`):** Enforces public launch year **`2027` only**; catches stale `2025`/`2026`/`2028`/`2029` release claims, quarter/season windows, ISO/slash/month-day exact dates, and invalid `launch_year` / `launch_date` metadata fields.
- **Brand & Surface Separation (`CANON-BRAND-SEPARATION`, `CANON-LEGACY-NAMES`, `CANON-NO-STORE-NAMES`):** Blocks any GoalChain/Solana/crypto/token/web3 leak, pre-v7 legacy names (`Neo-Veridia`, `Eli Roth`, `Voice of the Void` with Unicode accent/dash folding), and retail/marketplace names on book/film surfaces.
- **Frozen Visual Locks & World Tokens (`CANON-CHAR-LOCK`, `CANON-LOCK-SHEET-MISSING`, `CANON-VISUAL-DRIFT`, `CANON-WORLD-TOKENS`):** Verifies `character_ids` and `location_id` against `WORLD_TOKENS.json`, `lock_sheet_id`/`lock_sheet_ids` alignment, and frozen physical invariants (Mileo's vivid green eyes & LEFT-wrist Serpent Coil never glowing in pre-cut Level-7 regulation tunic; Kora's brown eyes with indigo flecks, fibrous scar ridge behind RIGHT ear, bone-conduction ridge under LEFT clavicle, no cybernetic ear implant or cheek/forehead scar; Sierra's hazel eyes & pale scar on LEFT cheek; copper-bronze vest gender lock; banned diptych/multi-panel/HUD/watermark/printed-label visual drift).
- **Voice Policy (`CANON-NO-AI-VOICE`):** Rejects synthetic/AI voiceover markers (`ai`, `ai_voice`, `synthetic`, `tts`, `cloned`, `voice_clone`, `neural_tts`, etc.) to enforce the captions-first / Nico's voice policy.

### Pillar 2 — Storyboard & Shot-List Continuity (`continuity` & `schema`)

Audits structural and cinematic coherence across multi-shot scenes and standalone shot manifests:

- **Shot Sequencing (`CONTINUITY-EMPTY-SHOTS`, `CONTINUITY-MAX-SHOTS-EXCEEDED`, `CONTINUITY-SHOT-ID-MISSING`, `CONTINUITY-SHOT-ID-FORMAT`, `CONTINUITY-SHOT-ID-DUPLICATE`, `CONTINUITY-SHOT-ID-PREFIX`, `CONTINUITY-SHOT-ID-ORDER`, `CONTINUITY-SHOT-ID-GAP`, `CONTINUITY-SHOT-ORDER`):** Guarantees non-empty scenes, `max_shots` compliance, unique/consistent-prefix sequential shot IDs without gaps or inversions, and monotonic `order` fields.
- **Duration & Pacing Budgets (`CONTINUITY-DURATION-INVALID`, `CONTINUITY-DURATION-BOUNDS`, `CONTINUITY-SCENE-BUDGET`):** Enforces finite positive durations within configurable shot bounds (`0.5s`–`15.0s` default) and total scene duration within `duration_budget_s` / `--max-scene-duration` (`120.0s` default).
- **Aspect Ratio Discipline (`CONTINUITY-ASPECT-RATIO`, `CONTINUITY-ASPECT-MISSING`, `CONTINUITY-ASPECT-MISMATCH`):** Restricts ratios to canonical `16:9`, `9:16`, or `2.39:1` and flags intra-scene ratio mismatches.
- **Prompt Completeness (`CONTINUITY-PROMPT-MISSING`, `CONTINUITY-PROMPT-EMPTY`, `CONTINUITY-CAMERA-EMPTY`, `CONTINUITY-LIGHTING-EMPTY`):** Requires non-empty visual prompts (`image_prompt`/`video_prompt`), camera direction, and explicit lighting specs or lighting cues.
- **Wardrobe & Location Continuity (`CONTINUITY-WARDROBE-DRIFT`, `CONTINUITY-LOCATION-JUMP`):** Tracks per-character wardrobe across consecutive shots (both structured `wardrobe` maps and prose `wardrobe_ref`), permitting explicit motivated transitions (e.g., `ON (pre-cut) -> AFTER cut`) while catching unmotivated costume swaps and unmotivated location jumps (requiring `location_transition` or transition verbs/cuts).
- **Schema Integrity (`SCHEMA-JSON-INVALID`, `SCHEMA-SHOT-TYPE`):** Fails cleanly with exact line numbers on malformed JSON or non-object shot entries.

### Pillar 3 — Audio / Caption Sync Invariants (`audio_sync`)

Audits shot-level captions/voiceover, scene-level caption tracks, standalone audio manifests, and `.srt` files:

- **Syntax & Timecode Validity (`AUDIO-CUE-SCHEMA`, `AUDIO-SRT-SYNTAX`, `AUDIO-TIMECODE-INVALID`):** Supports seconds, milliseconds (`start_ms`/`end_ms`), `HH:MM:SS,mmm`, and `MM:SS.mmm`; rejects inverted (`end <= start`), negative, non-finite, or unparseable timestamps.
- **Temporal Ordering & Bounds (`AUDIO-TIMECODE-NON-MONOTONIC`, `AUDIO-TIMECODE-OVERLAP`, `AUDIO-TIMECODE-OUT-OF-BOUNDS`, `AUDIO-UNKNOWN-SHOT-REF`):** Enforces monotonic start times, non-overlapping cues (`TIME_EPSILON_S = 1e-3`), strict containment within shot/scene/manifest duration bounds, and valid `shot_id` cross-references.
- **Readability & Content (`AUDIO-EMPTY-TEXT`, `AUDIO-WPM-HIGH`, `AUDIO-WPM-EXCEEDED`):** Rejects empty/whitespace cues, warns above `160.0` WPM (failing in `--strict` mode), and fails above `180.0` WPM.

### Pillar 4 — Asset & Manifest Hygiene (`hygiene`)

Audits every single-path key (`path`, `wardrobe_doc`, `image_path`, `audio_path`, `srt_path`, etc.), list-path key (`reference_images`, `ref_paths`, etc.), markdown local link, and text field:

- **Path Traversal & Symlink Containment (`HYGIENE-PATH-TRAVERSAL`):** Catches `..` segments, URL-encoded traversal (`%2e%2e`), markdown link traversal (`../outside/ref.png`), and symlinks resolving outside `--base-dir`.
- **Absolute & Unsafe Path Escapes (`HYGIENE-ABSOLUTE-PATH`, `HYGIENE-UNSAFE-PATH`):** Rejects POSIX root `/`, home `~`, Windows drive letters (`C:\...`), UNC paths, `file://` URIs, and NUL-byte/control-char injections.
- **Asset Existence (`HYGIENE-ASSET-MISSING`):** Optional `--check-assets-exist` verification that relative local asset paths exist on disk.
- **Template & Unfinished Markers (`HYGIENE-PLACEHOLDER`, `HYGIENE-UNFINISHED-MARKER`):** Catches unresolved `{{...}}`, `${...}`, `TODO`, `FIXME`, `TBD`, and `TBC` markers while avoiding false positives on bilingual Spanish prose (`"En todo Neo-Citania..."`).

---

## 4. Adversarial Peer Review Checklist & Edge-Case Coverage

Every high-risk edge case across security, canon accuracy, temporal math, bilingual false positives, CLI safety, and real repository fixtures is verified by dedicated tests in `tools/neural_wars_pipeline/tests/test_canon_continuity_qc.py`:

| Review Area | Adversarial Edge Cases Verified | Test Coverage |
|---|---|---|
| **Positive Baseline & Strict Mode** | Clean multi-shot storyboard (`3` shots, `7` cues), `16:9` / `9:16` / `2.39:1`, motivated wardrobe cut (`ON -> AFTER`), Spanish `"todo"` zero false positive, explicit Kora negations allowed | `TestPositivePasses` (4 tests) + `test_kora_name_and_relation_negations_allowed` |
| **Canon v7.1 Drift** | `Kora Chen` & sister phrasing, wrong chapter count (`12`, `14`, `Chapter 16`), GoalChain/Solana/NFT/`$SOL`/web3/blockchain leaks, stale `2025`/`2026` & exact dates (`April 6, 2026`, `Feb 8, 2027`, ISO dates, `launch_year: "2026"`), wrong pricing, retail store names, pre-v7 legacy names (`Neo-Veridia`, `Eli Roth`, `Voice of the Void`) | `TestCanonAndCharacterLocks` (8 tests) |
| **Character & Visual Locks** | Mileo right-wrist Coil, Coil glowing in Level-7 tunic, brown eyes; Kora cybernetic ear implant, left-ear scar, cheek scar, right clavicle; Sierra right-cheek scar & blue eyes; male copper-vest drift; diptych/label/HUD/watermark prompts; unknown `WORLD_TOKENS` IDs & `lock_sheet_ids` mismatch; AI voiceover flag (`voice_type: "ai"`) | `test_forbidden_visual_traits_and_character_locks_caught`, `test_world_tokens_unknown_ids_and_lock_sheet_mismatch`, `test_ai_voice_flag_rejected` |
| **Storyboard Continuity** | Duplicate/gap/out-of-order/prefix-mismatch shot IDs; `0s`, `<0.5s`, `>15s`, scene budget overrun; invalid (`4:3`, `1:1`) & mixed (`16:9` vs `9:16`) aspects; empty image/video/camera/lighting prompts; unmotivated wardrobe drift (prose & structured dict) and unmotivated location jumps; empty `shots` & `max_shots` overrun | `TestStoryboardContinuityChecks` (5 tests) + `test_multi_scene_empty_shots_max_shots_and_structured_wardrobe_dict` |
| **Audio & Caption Sync** | Non-monotonic cues, overlapping cues, out-of-bounds cues, unknown `shot_id` ref; `360 WPM` error vs `171.4 WPM` warning-only (standard pass, `--strict` fail); inverted/overlapping SRT cues with inline canon & placeholder errors; `start_ms`/`end_ms`, `MM:SS.mmm`, and whitespace-only captions | `TestAudioAndCaptionSyncInvariants` (6 tests) |
| **Path Security & Hygiene** | `../`, `locks/../../`, `%2e%2e/`, `/etc/passwd`, `~/`, `C:\...`, `file:///`, NUL byte `\x00`, symlink escape outside `--base-dir`, missing asset under `--check-assets-exist`, markdown link traversal, `{{...}}` / `${...}` / `TODO` / `TBD`, malformed JSON | `TestAssetAndManifestHygiene` (4 tests) |
| **CLI Safety & Exit Codes** | Exit `0` pass, warning-only `0` vs `--strict` `1`, error `1`, exit `2` on missing path / negative `--max-wpm` / inverted duration bounds / missing `--world-tokens` / empty dir / input-output collision / existing `-o` without `--overwrite`; umbrella `continuity --version` dispatch | `TestCliAndRealPipelineIntegration` (3 tests) |
| **Real Repo Film Fixtures** | `shot_schema_v2.example.json` against real `WORLD_TOKENS.json` passes `--strict` (`0` errors); `OPENING.json` passes `--strict`; `FC-S01.json` (`8` shots) logs `0` canon/continuity errors while catching legacy absolute paths (`HYGIENE-ABSOLUTE-PATH`); `FC-S06A_ACTION_INSERT.json` logs `0` canon errors while catching `../wardrobe.md` (`HYGIENE-PATH-TRAVERSAL`) | `test_integration_with_real_repo_film_fixtures` |

---

## 5. Verification & Test Results

Command executed from repository root (`/workspace/agy-sprint-20261221/front8-film-qc`):

```bash
python3 -m unittest discover -s tools/neural_wars_pipeline -v
```

- **Suite breakdown:**
  - `tests/test_canon_continuity_qc.py` — **36 tests** (30 baseline covering all 4 pillars, CLI exit codes `0`/`1`/`2`, umbrella dispatch, real repo film fixtures + 6 peer-review hardening regression tests)
  - `tests/test_canon_lint.py`, `tests/test_qc_reviewer.py`, `tests/test_shortform_assembler.py` — **36 tests** (zero regressions across existing pipeline tools)
- **Result:** **`72/72 OK`** (0 failures, 0 errors, 0 skips).

---

## 6. Final Verdict

**`REVIEW: approved`**

All four pre-spend validation pillars, adversarial edge cases, CLI safety guards, and real *Fractured Code* (v7.1) film fixture integrations are verified with **72/72** passing unit and integration tests. Ready for branch review and integration (no commit/merge to `main`, no deploy, zero spend).

---

## 7. Adversarial Peer Review & Hardening

An adversarial peer review of `tools/neural_wars_pipeline/canon_continuity_qc.py` identified six concrete security, Canon v7.1, continuity, audio-sync, and CLI/IO hardening gaps (`PASS-WITH-FIXES` prior to remediation), all of which have been resolved and locked down with dedicated regression tests in `TestPeerReviewHardeningRegressions`:

### Findings & Fixes

1. **[P0 — Security / Path Hygiene] Multi-encoded traversal, decoded NUL/control bytes, leading backslash, non-HTTP URI schemes, and intermediate symlink-directory escapes (`validate_local_asset_path`)**
   - **Finding:** Single-pass `unquote()` missed double-encoded escapes (`%252e%252e/...`, `%252fetc/passwd`); NUL/control checks ran before percent-decoding (`renders/shot%00.png` slipped through); single leading backslashes (`\Windows\...`) and non-HTTP(S) URI schemes (`javascript:`, `data:`, `ftp://`, `smb://`) were unblocked; and symlink containment was skipped when a leaf file did not exist yet inside an intermediate symlinked directory pointing outside `--base-dir`.
   - **Fix:** Iteratively URL-decode up to 5 rounds until stable; inspect both raw and decoded strings for control/NUL bytes, non-HTTP(S) URI schemes (`HYGIENE-UNSAFE-PATH`), leading backslashes (`HYGIENE-ABSOLUTE-PATH`), and traversal segments (`HYGIENE-PATH-TRAVERSAL`); always check `candidate.resolve(strict=False).is_relative_to(root_res)` under `--base-dir` (while still flagging broken leaf symlinks).

2. **[P0 — Canon v7.1] `CANON-NO-AI-VOICE` enforcement gaps across manifest scopes and engine strings (`_check_ai_voice_fields`)**
   - **Finding:** Synthetic voiceover checks ran only inside per-cue dicts and matched exact lowercase tokens only, missing scene-level, `audio_manifest`-level, track-level, and shot-level flags as well as compound/versioned TTS names (`"ElevenLabs v2"`, `"OpenAI TTS"`, `"neural-tts"`, `"play.ht"`).
   - **Fix:** Added `_check_ai_voice_fields()` matching booleans (`ai_voice`, `synthetic_voice`) and regex-matched synthetic/TTS engine values across manifest/scene, audio-manifest/track, shot, and cue scopes, while keeping human/Nico/captions metadata clean.

3. **[P0 — Canon v7.1] Missing top-level canon metadata checks on multi-scene & audio manifests, structured `wardrobe` dict leaks, and lock-negation / parenthetical attribution bugs (`_check_manifest_canon_metadata`, `_check_canon_text`)**
   - **Finding:** Multi-scene (`scenes`/`storyboards`) and standalone audio manifests bypassed top-level `title`/`launch_year`/`chapter_count`/`pricing` checks; structured `shot["wardrobe"]` dicts skipped canon text checks; an earlier unrelated negation inside a character-lock match masked a subsequent real violation (e.g. `"Kora Vega has a scar behind her right ear, not her left, and wears a cybernetic ear implant"`); and parenthetical possessive relations (`"Kora Vega (Mileo's partner), ... brown eyes"`) could falsely attribute Kora's traits to Mileo.
   - **Fix:** Applied `_check_manifest_canon_metadata()` across storyboard, multi-scene, and standalone audio manifests; audited structured `wardrobe`/`character_wardrobe` values for Canon v7.1 drifts; scoped inline lock negations to the immediate trailing clause while guarding parenthetical possessive relation clauses.

4. **[P1 — Continuity & Crash Hardening] Unhandled `start_shot_index` crash, silent invalid `max_shots`/duration overrides, scene-vs-shot aspect mismatch, and `"none"` location transition (`_audit_storyboard_object`, `_is_location_transition_shot`, `_location_tokens`)**
   - **Finding:** Non-numeric `start_shot_index` raised an unhandled `ValueError`; invalid `max_shots`, negative/inverted `min_shot_duration_s`/`max_shot_duration_s`, and invalid/inverted `min_duration_s` were silently ignored; all-`9:16` shots inside a `16:9` scene escaped `CONTINUITY-ASPECT-MISMATCH`; truthy `transition: "none"` falsely suppressed `CONTINUITY-LOCATION-JUMP`; and singular/plural location words (`"Tunnel"` vs `"tunnels"`) caused false warnings on real scenes (e.g. `FC-S02.json`).
   - **Fix:** Validated `start_shot_index` (`CONTINUITY-SHOT-ORDER`), `max_shots` (`CONTINUITY-MAX-SHOTS-INVALID`), shot duration bounds (`CONTINUITY-DURATION-INVALID`), and min/max scene budgets (`CONTINUITY-SCENE-BUDGET`); enforced scene-vs-shot aspect compatibility (`CONTINUITY-ASPECT-MISMATCH`); excluded no-op strings (`none`, `false`, `continuous`, etc.) from location transitions; and normalized simple trailing plural `s` in `_location_tokens()`.

5. **[P1 — Audio Sync] Hidden cue overlaps after nested cues & inaccurate SRT line numbers (`_audit_cue_track`, `_audit_srt_payload`)**
   - **Finding:** Overwriting `prev_end` with a shorter nested cue's end time (`[0, 5]`, `[1, 2]`, `[3, 4]`) hid the third cue's overlap with the first cue; SRT cue findings always reported `line=1` because source lines were omitted.
   - **Fix:** Tracked running `max_end = max(max_end, end_s)` in `_audit_cue_track()` and passed `lines=text.splitlines()` from `_audit_srt_payload()`.

6. **[P1 — I/O & CLI Safety] UTF-8 BOM parsing failure, dangling-symlink `--output` overwrite bypass, and stdout `BrokenPipeError` (`audit_content`, `audit_file`, `main`)**
   - **Finding:** UTF-8 BOM-prefixed JSON failed with `SCHEMA-JSON-INVALID`; `--output` pointing to a dangling symlink bypassed the overwrite guard because `.exists()` was `False`; piping CLI output to `head` emitted a Python traceback on `BrokenPipeError`.
   - **Fix:** Decoded files with `utf-8-sig` and stripped leading `\ufeff` in `audit_content()`; checked `(args.output.exists() or args.output.is_symlink())` before writing without `--overwrite`; handled `BrokenPipeError` cleanly on stdout.

### Post-Hardening Verification

Command executed from `/workspace/agy-sprint-20261221/front8-film-qc`:

```bash
python3 -m unittest discover -s tools/neural_wars_pipeline -v
```

- **Exact test count:** **72 tests** (`36` in `tools/neural_wars_pipeline/tests/test_canon_continuity_qc.py` — 30 baseline + 6 new peer-review regression tests — plus `36` across `test_canon_lint.py`, `test_qc_reviewer.py`, and `test_shortform_assembler.py`).
- **Result:** **`72/72 OK`** (0 failures, 0 errors, 0 skips; also verified `72/72 OK` under `python3 -W error`).
- **Post-Hardening Verdict:** **`REVIEW: approved`**
