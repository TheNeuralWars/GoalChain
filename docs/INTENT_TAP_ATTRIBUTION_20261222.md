# Intent-Tap Multi-Channel Distribution Engine & Zero-Cookie Attribution Ledger (`2026-12-22`)

**Branch:** `feat/agy-intent-tap-attribution-20261222`
**Canon:** `v7.1` (locked · *The Neural Wars: Fractured Code* · release window `2027` only)
**Waitlist Form:** Kit form `10366763` (`https://app.kit.com/forms/10366763/subscriptions`, untouched, double opt-in)
**Dependencies:** Zero third-party dependencies (browser vanilla JS + Python 3 standard library only)
**Policy:** Human 1-tap approval only (zero auto-posting) · Zero cookies · Zero browser storage · Zero PII

---

## 1. Architecture

```text
goalworld_site/src/data/intent-queue-2027.json  (12 Canon v7.1 cards paired with FC-R01..FC-R12)
                      │
                      ▼  validated against canon/v7.1/canon_facts.json + banned_strings.json
                      │  (reuses living_canon_compiler.py; X 280-char t.co=23 check)
goalworld_site/tools/intent_deck.py build --strict --out-html <deck.html>
                      │
                      ▼  self-contained local HTML deck (CSP: default-src 'none', zero network calls)
        ┌─────────────┴─────────────┐
        │ 1-Tap X Web Intent Link   │ 1-Click Meta / Threads Clipboard Copy
        │ x.com/intent/tweet?text=… │ (data-copy-text strictly HTML-escaped)
        └─────────────┬─────────────┘
                      ▼  reader clicks https://goalworld.fun/(book|reader|dossier|press)?ref=<slug>
goalworld_site/src/assets/js/site.js  (window.GWAttribution — stateless, zero cookies/storage)
        • reads ?ref= (falls back to ?utm_source= only when ?ref= is absent)
        • sanitizes to ^[a-z0-9][a-z0-9_-]{0,47}$ (rejects email/PII)
        • formats fields[source] = "<page_slug>:<ref>" (fallback: "book-page")
                      │
                      ▼  FormData POST to Kit form 10366763 (unchanged)
              Kit Subscriber Export CSV
                      │
                      ▼  allowlisted source/arc_interest columns ONLY (emails/names/IPs discarded)
goalworld_site/tools/intent_deck.py rollup --csv <export.csv> [--format markdown|json|both]
                      │
                      ▼
        Zero-PII Attribution Summary (by channel, page, and hook ID)
```

---

## 2. Components

| File | Role | Key Guarantees |
|---|---|---|
| `goalworld_site/src/assets/js/site.js` | Stateless `GWAttribution` helper wired into `[data-waitlist-form]` FormData submission | Reads `?ref=` (fallback `?utm_source=` only if `?ref=` absent), sanitizes to `^[a-z0-9][a-z0-9_-]{0,47}$`, emits `fields[source] = <page_slug>:<ref>` (e.g. `reader:x-h01`, `book:reel-r01`), falls back to `book-page` (or `data-default-source`). Zero `document.cookie`, `localStorage`, `sessionStorage`, `indexedDB`, or PII. Kit form `10366763` untouched. |
| `goalworld_site/src/data/intent-queue-2027.json` | Curated 12-card launch queue paired with `FC-R01`..`FC-R12` | Locked to Canon v7.1: `2027` window only, `15 chapters + epilogue`, `$0.99` launch week / `$3.99` regular, Kora Vega as Mileo Chen's partner, explicit `Made with AI` visual craft disclosure on all 12 cards, zero unverified retailer/date/cross-brand leaks. |
| `goalworld_site/tools/intent_deck.py` | Python 3 stdlib CLI (`build` + `rollup`) | Reuses `living_canon_compiler.py` (`canon/v7.1/canon_facts.json` + `banned_strings.json`), enforces X weighted length `<= 280` (`t.co` = `23` chars/URL, emoji = `2`), validates `ref` slug & `https://goalworld.fun/(book\|reader\|dossier\|press)` targets, escapes all HTML/attributes with `html.escape(..., quote=True)`, neutralizes non-intent URLs, ships CSP `default-src 'none'`, and computes zero-PII CSV rollups. |
| `goalworld_site/tools/tests/test_intent_deck.py` | Unit & integration test suite (`20` tests) | Covers `site.js` static + Node VM sanitization & FormData wiring, `FC-R01..FC-R12` default queue, X Web Intent encoding & `t.co` boundary math, Canon v7.1 / brand / store / exact-date / homoglyph / metadata-pricing rejection, HTML XSS + CSP + Living Canon Compiler deck audit, and zero-PII Kit CSV rollups. |

---

## 3. CLI Commands & Exit Codes

### Build & Validate Approval Deck

```bash
# Strict Canon v7.1 validation + generate self-contained local HTML Approval Deck
python3 goalworld_site/tools/intent_deck.py build \
  --strict \
  --out-html /tmp/intent_deck_sample.html

# Optional: custom queue path or machine-readable JSON report
python3 goalworld_site/tools/intent_deck.py build \
  --queue goalworld_site/src/data/intent-queue-2027.json \
  --strict \
  --json
```

### Zero-PII Kit CSV Attribution Rollup

```bash
# Markdown summary (default)
python3 goalworld_site/tools/intent_deck.py rollup --csv /path/to/kit-export.csv

# Machine-readable JSON summary written to file
python3 goalworld_site/tools/intent_deck.py rollup \
  --csv /path/to/kit-export.csv \
  --json \
  --out /tmp/attribution_rollup.json

# Combined Markdown + JSON
python3 goalworld_site/tools/intent_deck.py rollup \
  --csv /path/to/kit-export.csv \
  --format both
```

**Accepted Kit CSV source column headers** (case-insensitive allowlist; all PII columns are ignored on read): `fields[source]`, `source`, `custom_field_source`, `fields.source`, `source_tag`. Optional aggregate-only column: `fields[arc_interest]` / `arc_interest`. Any malformed or email-like source value is bucketed as `redacted` and never echoed.

### Exit Codes

| Code | Meaning |
|---:|---|
| `0` | **PASS** — All cards valid (0 errors; 0 warnings under `--strict`) or rollup succeeded. |
| `1` | **FAIL** — Validation error, Canon v7.1 / brand violation, or warning under `--strict` (fails closed; no HTML written). |
| `2` | **Input / Usage Error** — Missing file, unreadable path, malformed JSON/CSV, or missing allowlisted source column. |

---

## 4. Verification Summary (`2026-12-22`)

| Check Command | Verdict | Exact Observed Result |
|---|---|---|
| `node goalworld_site/build.mjs` | **PASS** | `14` pages built (`26` HTML files), `sitemap.xml` (`13` URLs), `press-kit.zip` (`767 KB`), `0` banned-claim violations across `35` output files |
| `python3 goalworld_site/tools/living_canon_compiler.py --strict` | **PASS** | `6/6` targets PASS, `0` errors, `0` warnings (`51` rules compiled, `43` canaries passed, Kit `10366763=OK`) |
| `python3 goalworld_site/tools/intent_deck.py build --strict --out-html /tmp/intent_deck_sample.html` | **PASS** | `12/12` cards valid (`FC-R01`..`FC-R12`), `0` errors, `0` warnings; generated HTML also passes `living_canon_compiler.py --strict --literary-surface /tmp/intent_deck_sample.html` (`6/6` PASS) |
| `python3 -m unittest discover -s goalworld_site/tools/tests -p 'test_intent_deck.py' -v` | **PASS** | **`20` tests OK** (`0` failures, `0` errors, `0` skipped) |
| `python3 -m unittest discover -s goalworld_site/tools/tests -v` | **PASS** | **`137` tests OK** across all 8 test modules in `goalworld_site/tools/tests/` (`0` failures, `0` errors, `0` skipped) |

### Breakdown of `test_intent_deck.py` (`20` Tests)

- **`TestSiteJsZeroCookieAttribution` (`3` tests):** static zero-cookie/storage + Kit `10366763` integrity; Node VM `sanitizeRef` / `resolveSource` matrix (16 assertions); Node VM `[data-waitlist-form]` FormData submission (`?ref=`, `?utm_source=`, default fallback).
- **`TestXIntentAndTcoCounting` (`4` tests):** exact `t.co=23` weighted boundary (`280` pass / `281` fail), trailing punctuation outside URL, RFC-3986 X Web Intent round-trip, and >280 card rejection.
- **`TestDefaultQueueAndCanonRejection` (`8` tests):** 12-card `FC-R01..FC-R12` strict pass, 16-case Canon v7.1 / brand / retailer / exact-date / spoiler / homoglyph rejection matrix, missing `Made with AI` craft note rejection, invalid `ref` & `target_url` rejection, duplicate `ref` & URL mismatch rejection, auto-append tracked URL when omitted, queue-level pricing drift rejection, and fail-closed `--strict` CLI check.
- **`TestHtmlDeckXssAndSecurity` (`2` tests):** raw XSS payload escaping + forged `javascript:` intent URL neutralization + strict CSP / zero-storage check; full CLI strict HTML generation + `living_canon_compiler.py --strict --literary-surface` validation.
- **`TestKitCsvAttributionRollupZeroPii` (`3` tests):** channel/page/hook aggregation with 16-secret zero-PII assertion (including poisoned email/XSS `fields[source]` rows) across API + CLI JSON/Markdown outputs, column alias + underscore slug support, and fail-closed exit code `2` on missing file or missing source column.

---

## 5. Peer-Review Hardening (`2026-12-22`)
- **Status:** `REVIEW: approved`
- **HTML/JSON escaping:** `_esc` and `safe_json_for_html` escape `<`, `>`, `&`, `\u2028`, and `\u2029`, preventing `</script>` breakout and JS line-separator injection.
- **Symlink refusal:** `--out-html`, `--csv` (and `--out`) reject live and dangling symlinks via `_refuse_symlink` + `O_NOFOLLOW` (exit `2`).
- **Formula neutralization & verification:** `sanitize_rollup_label` neutralizes leading `=`, `+`, `-`, `@` on untrusted `rollup` labels; `test_intent_deck.py` passes **`23/23` tests OK** and strict `build` passes (`12/12` cards, `/tmp/intent_deck_sample.html`).
