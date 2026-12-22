# Bilingual Wave-2 Canon Translation Pipeline (*Código Fracturado*) & Brand-Clean Studio Pulse

**Branch:** `feat/agy-codigo-fracturado-bilingual-pipeline-20261222`  
**Canon Lock:** v7.1 (`canon/v7.1/canon_facts.json` + `canon/v7.1/es_glossary_v7_1.json`)  
**Release Window Policy:** `2027` only (no exact launch dates, no retailer names, zero crypto/sandbox bleed onto literary surfaces).

---

## 1. Architecture Overview

This milestone ships two zero-dependency (Python 3 stdlib + Node.js stdlib) governance pipelines that enforce Canon v7.1 and the GoalWorld literary/sandbox brand wall across Spanish manuscript translation and the Studio Pulse live board:

1. **Glossary-Locked Bilingual Parity Engine**
   - **Glossary Source of Truth:** `canon/v7.1/es_glossary_v7_1.json` (21 locked EN→ES canon terms, 17 forbidden ES drift/brand rules, and Rioplatense / neutral-ES / Peninsular register detectors).
   - **Auditor CLI:** `scripts/editorial_suite/bilingual_parity.py` (v2.0.0, backwards-compatible with `compare_editions()` and `--book {1,2}`).
   - **Checks performed:**
     - **Structural parity:** EN↔ES chapter count, heading count, paragraph alignment, word-ratio drift, and dialogue-turn parity (`"..."` / `“...”` vs Spanish rayas `—` / `«...»`).
     - **Glossary lock:** Verifies locked Canon v7.1 Spanish terms (`Neo-Citania`, `Kora Vega`, `pareja`, `Mileo Chen`, `Emma Lockhart`, `Sierra Catalano`, `158.ª hoja`, `Espiral de la Serpiente`, `Protocolo 23-R`, `432 Hz`, `528 Hz`, `15 capítulos + epílogo`, `$0.99`, `$3.99`, `2027`, `Código Fracturado`, `Las Guerras Neuronales`, `El Vínculo`, `Los Fracturados`, `El Arquitecto`, `Red Yggdrasil`) whenever present in EN, and blocks forbidden mistranslations (`Neo-Veridia`, `158va hoja`, `Bobina de la Serpiente`, `Protocolo 23R`).
     - **Forbidden ES Canon drift & Brand Wall:** Blocks `Kora ... hermana/hermano`, `hermana de Mileo`, `Kora Chen`, wrong chapter counts, non-canonical prices, exact 2027 launch dates, stale 2025/2026 release claims, retailer names, pre-order / available-now claims, AI voice claims, and any `GoalChain` / `Solana` / crypto / token / wallet / NFT / `Devnet` / `Matchday` bleed (while allowing ordinary Spanish physical `"billetera"` in narrative prose).
     - **Register consistency warnings:** Detects Rioplatense voseo/lexical markers in a neutral-ES target, mixed voseo+tuteo within the same chapter, and Peninsular `vosotros` forms; escalates warnings to exit code `1` under `--strict`.

2. **Brand-Partitioned Studio Pulse**
   - **Partitioned Feed (`goalworld_site/src/data/live-feed.json`, schema v2.0.0):**
     - Every item declares an explicit `"domain": "literary" | "cinema" | "sandbox"` and is ordered chronologically descending by `updated`.
     - Current live inventory: **8 items** total — **4 `literary`** + **2 `cinema`** (public-safe 2027 milestones with explicit `"Made with AI"` disclosures on cinema items; stale hackathon, Gate-2/G2, and crypto clutter removed from literary-visible entries) + **2 `sandbox`** (strictly partitioned away from literary surfaces).
   - **Shared Build & Runtime Renderer (`goalworld_site/src/assets/js/live-feed-render.js` + `site.js` + `build.mjs`):**
     - Fail-closed default domain filter: `LITERARY_DOMAINS = ["literary", "cinema"]`. Items with `domain: "sandbox"` or missing/invalid `domain` are excluded by default.
     - Hard brand wall: `surface: "literary"` overrides any domain option so `sandbox` items can never render on literary surfaces (`book`, `universe`, `press`, `reader`, `dossier`, `cinema`).
     - `goalworld_site/build.mjs` stamps `data-domains="literary,cinema"` onto pre-rendered `.live-board` blocks and fails the build if any `data-domain="sandbox"` item leaks into a literary board.
   - **Studio Pulse CI Gate (`goalworld_site/tools/studio_pulse_gate.py`):**
     - Validates feed schema, required fields, unique slugs, domain-to-kind integrity, descending chronological ordering, zero Canon v7.1 / brand / stale hackathon / Gate-2 leaks on `literary` + `cinema` entries, Play financial-language policy on `sandbox` entries, and built `dist/` `.live-board` cleanliness.

---

## 2. CLI Usage

### Bilingual Parity Auditor

```bash
# Audit a single EN/ES chapter pair with strict canon & register enforcement
python3 scripts/editorial_suite/bilingual_parity.py \
  --en path/to/chapter_01_en.md \
  --es path/to/chapter_01_es.md \
  --glossary canon/v7.1/es_glossary_v7_1.json \
  --strict

# Audit full EN/ES edition directories and emit deterministic JSON
python3 scripts/editorial_suite/bilingual_parity.py \
  --en path/to/en_chapters/ \
  --es path/to/es_chapters/ \
  --glossary canon/v7.1/es_glossary_v7_1.json \
  --register neutral \
  --strict \
  --json
```

Exit codes: `0` = PASS (or WARN without `--strict`), `1` = FAIL (errors, or warnings under `--strict`), `2` = missing input / malformed glossary.

### Studio Pulse Gate & Site Build

```bash
# Rebuild static site with domain-partitioned pre-rendered Studio Pulse boards
node goalworld_site/build.mjs

# Validate live-feed.json + built dist/ boards under Canon v7.1 strict rules
python3 goalworld_site/tools/studio_pulse_gate.py --strict

# Machine-readable JSON output with required dist/ check
python3 goalworld_site/tools/studio_pulse_gate.py --strict --require-dist --json

# Run full Living Canon Compiler cross-repo gate
python3 goalworld_site/tools/living_canon_compiler.py --strict
```

---

## 3. Verification & Test Counts

All verification commands and offline test suites passed 100% on `2026-12-22`:

| Check / Test Suite | Command | Result |
| --- | --- | --- |
| Static site build & banned-claims check | `node goalworld_site/build.mjs` | **PASS** — 14 pages built, 0 violations across 34 output files |
| Living Canon Compiler (Canon v7.1) | `python3 goalworld_site/tools/living_canon_compiler.py --strict` | **PASS** — 6/6 targets, 0 errors, 0 warnings |
| Studio Pulse Gate | `python3 goalworld_site/tools/studio_pulse_gate.py --strict` | **PASS** — 8 items (4 literary, 2 cinema, 2 sandbox), 2 `.live-board`s clean, 0 errors, 0 warnings |
| Bilingual Parity Unit Tests | `python3 -m unittest discover -s scripts/editorial_suite/tests -v` | **PASS** — **12 / 12 tests** OK |
| Studio Pulse Gate Unit Tests | `python3 -m unittest discover -s goalworld_site/tools/tests -p 'test_studio_pulse_gate.py' -v` | **PASS** — **14 / 14 tests** OK |
| **New Tests Total** | `test_bilingual_parity.py` + `test_studio_pulse_gate.py` | **26 / 26 tests** OK |

---

## 4. Cross-Account Peer-Review Hardening (`2026-12-22`)
- **Bilingual Parity (`bilingual_parity.py`):** Strip zero-width/soft-hyphen chars (`\u200b-\u200f\u2060\ufeff\u00ad`) before `unicodedata.normalize('NFC', ...)` so NFD and zero-width bypasses (`her\u200bmana`, `Co\u0301digo`, `Co\u200b\u0301digo`) cannot evade Canon v7.1 or glossary rules.
- **Studio Pulse Gate (`studio_pulse_gate.py`):** Refuse symlinks via `is_symlink()` + `os.O_NOFOLLOW` on `--feed` and `--dist` (including `dist/` HTML files), reject padded/non-canonical `domain` values (`' Literary '`, `'SANDBOX'`), and enforce strict ASCII ISO-8601 `YYYY-MM-DD` real calendar dates.
- **Verification:** Added 3 regression tests (`test_bilingual_parity.py`: 13/13 OK; `test_studio_pulse_gate.py`: 16/16 OK; total 29/29 OK); `python3 goalworld_site/tools/studio_pulse_gate.py --strict` PASS (0 errors, 0 warnings).
- **Verdict:** `REVIEW: approved`
