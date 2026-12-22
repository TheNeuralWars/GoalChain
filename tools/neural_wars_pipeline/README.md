# The Neural Wars — Film, Canon & Visual Pipeline Tooling

Zero-dependency (Python 3 stdlib + static HTML/JS + `ffmpeg`) operator toolkit for **The Neural Wars: Fractured Code (v7.1)** book marketing, locked film canon, visual QC review, and 9:16 vertical shortform assembly.

No `pip install` or external CDN required.

## 30-Second Quickstart

Run via individual scripts or the unified package entrypoint (`python3 -m tools.neural_wars_pipeline <lint|qc|shortform>`):

```bash
# 1. Lint public book/marketing pages (strict brand separation + canon v7.1 + AI disclosure)
python3 tools/neural_wars_pipeline/canon_lint.py goalworld_site/src/pages/book.html \
  --profile book-public --require-ai-disclosure

# 2. Lint film storyboards/prompts against WORLD_TOKENS.json & character locks (SARIF for CI)
python3 tools/neural_wars_pipeline/canon_lint.py docs/publishing/the_neural_wars_trilogy/FILM/scenes/ \
  --profile film-prompt --format sarif

# 3. Generate a self-contained local Visual QC contact-sheet app for film drafts
python3 tools/neural_wars_pipeline/qc_reviewer.py \
  --input-dir docs/assets/img/neuralwars/film_draft \
  --ledger docs/publishing/the_neural_wars_trilogy/FILM/ledger.json \
  --output /tmp/fractured_code_qc.html \
  --export-manifest /tmp/fractured_code_qc.json

# 4. Dry-run a muted-first 9:16 vertical reel with validated SRT captions & hook card
python3 tools/neural_wars_pipeline/shortform_assembler.py assemble \
  --input docs/assets/img/neuralwars/film_draft/FC-S01_cut_v1.mp4 \
  --output /tmp/fc_s01_reel_9x16.mp4 \
  --hook-title "2148 NEO-CITANIA" \
  --hook-subtitle "432 Hz cage. 528 Hz awakening." \
  --ai-disclosure-badge \
  --dry-run --command-format json

# 5. Run the full stdlib unittest suite
python3 -m unittest discover -s tools/neural_wars_pipeline/tests -v
```

---

## Tool 1: Canon & Brand-Separation Linter (`canon_lint.py`)

Enforces Canon v7.1 and strict brand separation across `.md`, `.html`, `.htm`, `.txt`, and `.json` files.

### Profiles & Rules

| Rule ID | Profile | Severity | What it catches |
|---|---|---|---|
| `CANON-KORA-RELATION` | `book-public`, `film-prompt`, `all` | error | Calling **Kora Vega** Mileo's sister/sibling/hermana (context-windowed; canon: **partner**). |
| `CANON-NO-EXACT-DATE` | `book-public`, `all` | error | Exact launch dates (`April 6`, `Feb 8, 2027`, `February 2027`, `Q1 2027`, `2027-02-08`, `8 de febrero`) and non-2027 release years (`2026 release`, `coming in 2026`). Public copy uses `2027` only. |
| `CANON-NO-STORE-NAMES` | `book-public`, `all` | error | Marketplace names (`Amazon`, `Kindle`, `KDP`, `Kobo`, `Apple Books`, `Barnes & Noble`, `Gumroad`, `Smashwords`, etc.). |
| `CANON-BRAND-SEPARATION` | `book-public`, `film-prompt`, `all` | error | Any leak of `GoalChain`, `Solana`, `SOL`, `token`, `crypto`, `blockchain`, `web3`, `NFT`, `devnet`, `mainnet`, `on-chain`, `DeFi`, `DAO`, `staking` on book, lore, or film prompt surfaces (`GoalWorld` is allowed). |
| `CANON-LEGACY-NAMES` | `book-public`, `film-prompt`, `all` | error | Pre-v7 legacy names (`Neo-Veridia` / `Veridia` → `Neo-Citania`, `Eli Roth` → `Owen Roth`, `Voice of the Void`), including hyphenated/accented variants. |
| `CANON-PRICING` | `book-public`, `all` | error | Canon v7.1 eBook pricing mismatches (`$0.99` launch week / `$3.99` regular). |
| `CANON-AI-DISCLOSURE` | `book-public`, `all` (`--require-ai-disclosure`) | error | Missing honest `"Made with AI"` disclosure. |
| `CANON-CHAPTER-COUNT` | `book-public`, `all` | warning | Non-15 chapter counts or out-of-range chapter refs (`Chapter 16+`) when describing *Fractured Code* (v7.1 canon: `15 chapters + epilogue`). |
| `FILM-BANNED-DRIFT` | `film-prompt`, `all` | error | Positive (non-negated) panel/layout terms (`upper frame`, `diptych`, `quad-split`), cues (`Mark`, `SIERRA MARK`), `cut to`, or printed faction labels on wardrobe. |
| `FILM-CHAR-LOCK-DRIFT` | `film-prompt`, `all` | error | Frozen character lock contradictions (Coil on right wrist, Sierra scar on right cheek, Kora scar on left ear or right clavicle, wrong principal eye colors, copper vest on male). |
| `FILM-SCHEMA-TOKENS` | `film-prompt`, `all` | error / warning | Storyboard JSON `character_ids` / `location_id` not present in `WORLD_TOKENS.json`, or locked principal missing `lock_sheet_id`. |
| `LINT-JSON-INVALID` | `book-public`, `film-prompt`, `all` | error | Syntactically malformed `.json` input files. |

### Ignore Pragmas

For legitimate internal notes (never use to silence real public leaks):

```html
<!-- canon-lint: ignore-line -->
<!-- canon-lint: ignore-line CANON-NO-STORE-NAMES -->
<!-- canon-lint: ignore-next-line -->
```
```text
# canon-lint: ignore-line
// canon-lint: ignore-next-line CANON-NO-EXACT-DATE
```

### Output Formats & Exit Codes

- `--format text` (default, supports `--color auto|always|never`), `--format json`, `--format sarif` (SARIF 2.1.0 for GitHub Actions Code Scanning), `--version` (`-V`), and `--overwrite` for safe `-o` report output.
- Exit codes: `0` = clean, `1` = lint errors found (or warnings with `--fail-on-warning`), `2` = bad usage / missing path / invalid `--world-tokens` / zero matched files.

---

## Tool 2: Local Visual QC & Contact-Sheet Reviewer (`qc_reviewer.py`)

Scans render directories (images + videos), auto-parses `FC-S##` scene/shot tags, pairs `.mp4` cuts with matching `_poster.jpg` thumbnails, enriches metadata from `FILM/ledger.json`, and builds a single self-contained HTML file (`templates/qc_reviewer_app.js` embedded inline).

### Features & Keyboard Shortcuts

- **Contact Sheet Grid + Detail Lightbox**: Hover videos for muted looping preview; press `Enter` or click a tile for full-resolution inspection and live notes editing.
- **Instant Filtering**: `ALL`, `PASS`, `PASS_WITH_NOTES`, `FAIL`, `UNREVIEWED`, `★ Keepers`, Scene dropdown, Media type, and text search (`/`).
- **Round-Trip Persistence**: Auto-saves to `localStorage`; 1-click **Export Manifest JSON** and **Import Manifest** let Nico and Director Neural exchange reviews cleanly. Pass `--manifest <exported.json>` on subsequent runs to preserve prior verdicts and archive removed assets.

| Key | Action |
|---|---|
| `1` / `2` / `3` / `0` | Mark `PASS` / `PASS_WITH_NOTES` / `FAIL` / `UNREVIEWED` |
| `K` | Toggle Keeper star (`★`) |
| `J` / `→` / `↓` | Next asset |
| `P` / `←` / `↑` | Previous asset |
| `Enter` / `Esc` | Open / close Detail Inspector |
| `/` | Focus search box |

---

## Tool 3: Shortform Assembly & Subtitles Helper (`shortform_assembler.py`)

Builds vertical **9:16 (1080×1920, H.264 `yuv420p`, `+faststart`)** shortform renders aligned with Fractured Code's **muted-first / captions-first** policy (no synthetic AI voiceovers).

### Subcommands

- `validate-srt <file.srt> [--format json|text] [--max-chars 42] [--strict-warnings]`
  - Validates SubRip syntax, strictly positive durations, zero timestamp overlaps, and flags readability warnings (`>42` chars/line, `>2` lines, `>22` chars/sec).
- `beats-to-srt <beats.json> [-o out.srt] [--wrap-chars 42]`
  - Converts `[{"start": 0.0, "end": 2.4, "text": "..."}]` (or `{"beats": [...]}`) into canonical wrapped `.srt`.
- `assemble -i <in.mp4> -o <out.mp4> [--dry-run] [--probe] [--overwrite] [--command-format shell|json]`
  - Defaults to muted output (`-an`) and no silent overwrites (`-n` unless `--overwrite` / `-f` is explicitly supplied) unless `--audio-bed <file>` (instrumental bed with fade-in/out) or `--keep-source-audio` is supplied.
  - Supports `--srt` / `--beats` subtitle burn-in with TikTok/Reels/Shorts safe margins, `--fit cover|contain`, `--hook-title` / `--hook-subtitle`, `--ai-disclosure-badge`, and `--probe` (`ffprobe` stream/duration preflight).
  - `--dry-run` validates every input and subtitle file and outputs the deterministic `ffmpeg` argv without encoding.

---

## Package Layout

```text
tools/neural_wars_pipeline/
├── __init__.py
├── __main__.py
├── canon_lint.py
├── qc_reviewer.py
├── shortform_assembler.py
├── templates/
│   └── qc_reviewer_app.js
├── tests/
│   ├── __init__.py
│   ├── test_canon_lint.py
│   ├── test_qc_reviewer.py
│   └── test_shortform_assembler.py
└── README.md
```
