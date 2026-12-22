# Peer-Mesh Autonomous QA Relay & Sunday 15-Minute Decision Packet (`2026-12-22`)

**Branch:** `feat/agy-peer-qa-relay-20261222`
**Origin:** Rank #6 (`Peer-Mesh Autonomous QA Relay & Sunday 15-Minute Decision Packet`) from `AGY_3ACCOUNT_SPRINT_20261221.md`
**CLI:** `ops/hermes/peer_qa_relay.py`
**Tests:** `ops/hermes/tests/test_peer_qa_relay.py`
**Dependencies:** None (offline Python 3 standard library only; zero network calls, zero spend)
**Status:** `REVIEW: approved`

---

## Overview

`ops/hermes/peer_qa_relay.py` replaces repetitive inbox polling and unbounded decision backlogs with a deterministic, offline Peer-Mesh QA Relay and **Sunday 15-Minute Decision Packet** compiler:

1. **Pending Artifact Discovery:** Recursively scans `--inbox <dir>` for Markdown files whose YAML frontmatter contains `review: pending` or `REVIEW: pending` (case-insensitive). Skips non-pending artifacts, plain Markdown without frontmatter, hidden dotfiles/directories, and symlinks (preventing directory-escape reads), and enforces a 2 MiB per-file safety limit.
2. **Non-Author Peer Routing (`reviewer != author`):**
   - Normalizes agent identities across casing and aliases (e.g., `Grok Bot` / `grok_bot` -> `grokbot`, `Hermes` / `hermes-vps` -> `hermes`).
   - **Cleanly rejects self-review** (`PEER-SELF-REVIEW`) whenever the assigned reviewer resolves to the artifact's author, and fails closed when `author` metadata is missing (`PEER-MISSING-AUTHOR`).
   - Supports multi-peer broadcast pools (e.g., `reviewer: grokbot | hermes | muse`) by filtering out the author and selecting the first eligible peer, and deterministically auto-routes unassigned artifacts via domain peer pools (`literary`, `film`, `goalchain`, `social`, `ops`, `general`).
3. **Deterministic Preflight Gates (Blocks `REVIEW: approved` on Failure):**
   - **Secret-Pattern Detection & Redaction (All Domains):** Detects and redacts GitHub tokens, `sk-` / `xai-` API keys, AWS access keys, Google API keys, Slack/Discord/Telegram tokens, JWTs, Bearer tokens, PEM private key blocks, URL-embedded credentials, and credential assignments across frontmatter and body. Benign template placeholders (`YOUR_API_KEY`, `REDACTED`, `<placeholder>`) do not false-positive. Every finding snippet, stderr message, Markdown packet, and JSON payload runs through defense-in-depth redaction so raw secrets never appear in logs or outputs.
   - **Canon v7.1 Drift & Brand Separation (`domain=literary`):** Dynamically loads `canon/v7.1/canon_facts.json` (failing closed with `PREFLIGHT-CANON-UNAVAILABLE` if absent) to block chapter-count drift (`15 chapters + epilogue`), pricing drift (`$0.99` launch week / `$3.99` regular), exact launch dates (`2027` window only), unverified store/retailer names, unverified pre-order / "available now" claims, city/lore/relationship drift (`Neo-Citania`, Kora Vega as Mileo Chen's partner), synthetic AI voice claims, literary-to-crypto brand leaks, and Book 1 ending spoilers.
   - **Solana Devnet / No-Investment Policy (`domain=goalchain`):** Enforces `brand_boundaries.goalchain_play` rules from `canon_facts.json` plus explicit Devnet checks — blocking investment, presale, mainnet-SOL, mainnet RPC/deploy, revenue-share, buyback, play-to-earn, yield/APY/APR, and financial-return language (while permitting explicit negated disclaimers such as `"zero investment, no mainnet SOL"`). Emits an advisory warning (`GOALCHAIN-MISSING-DEVNET-FRAMING`, escalated under `--strict`) if Solana/on-chain concepts appear without explicit `Devnet`, `Localnet`, or `sandbox` framing.
4. **Sunday 15-Minute Decision Packet (`<= 5` Binary A/B Cap + Overflow Queue):**
   - Promotes only preflight-passing, peer-routed items requiring Nico's human gate (`human_gate: true`, default). Blocked items are returned to peers (`recommended_review_state: changes_requested`) and excluded from Nico's gate; `human_gate: false` items route to a dedicated Peer-Only section without consuming Nico slots.
   - Deterministically sorts eligible items by priority (`P0` -> `P3`), impact score (`10` -> `1`), oldest date first, and path.
   - Strictly enforces the **<= 5 binary A/B items** cap (`--max-items` validates `1..5`; <= 3 min/item = <= 15 min budget) and explicitly queues items `#6+` into a visible **Overflow Queue (`QUEUED_NEXT_SUNDAY`)** table so nothing is silently dropped.

---

## CLI Usage & Exit Codes

```bash
# Scan an inbox and print the 1-page Sunday 15-Minute Decision Packet to stdout
python3 ops/hermes/peer_qa_relay.py --inbox /path/to/inbox

# Write the Markdown packet to a file and emit machine-readable redacted JSON on stdout
python3 ops/hermes/peer_qa_relay.py \
  --inbox /path/to/inbox \
  --out artifacts/weekly/SUNDAY_DECISION_PACKET_20261227.md \
  --json \
  --strict

# Override Canon v7.1 JSON path, attach Consolidated PR Bundle status, or pin deterministic date / tighter cap (1..5)
python3 ops/hermes/peer_qa_relay.py \
  --inbox /path/to/inbox \
  --canon canon/v7.1/canon_facts.json \
  --bundle-status artifacts/weekly/bundle_status.json \
  --max-items 5 \
  --date 2026-12-27 \
  --strict
```

| Flag | Description |
|---|---|
| `--inbox <dir>` | Required directory of Markdown artifacts to scan for `review: pending` / `REVIEW: pending`. |
| `--out <file>` | Optional output path for the rendered Markdown Decision Packet (creates parent directories as needed). |
| `--canon <file>` | Optional override path to `canon/v7.1/canon_facts.json` (auto-discovered from repo root by default). |
| `--bundle-status <file>` | Optional regular JSON file (rejects symlinks & `>1 MiB`) reporting Consolidated PR Bundle gate results for Sunday Decision Packet readiness & P0 blocker escalation. |
| `--max-items <1..5>` | Cap on binary A/B items in Nico's packet (hard-capped at `5`, default `5`). |
| `--date <YYYY-MM-DD>` | Optional deterministic date stamp for packet headers. |
| `--json` | Emit full redacted machine-readable JSON report to stdout (schema `1.2.0`). |
| `--strict` | Escalate advisory warnings (e.g., missing explicit Devnet framing or unreported registered bundles) to blocking failures (exit `1`). |

| Exit Code | Meaning |
|---|---|
| `0` | **PASS** — 0 blocking failures (and 0 warnings under `--strict`), including graceful empty-inbox runs and all-green `--bundle-status` runs. |
| `1` | **FAIL** — 1+ blocking routing/preflight/bundle-gate failures (self-review, missing author, secret detected, Canon v7.1 drift, Film `Made with AI`/AI-voice breach, GoalChain policy breach, failed/missing strict bundle gate), or 1+ warnings when `--strict` is set. |
| `2` | **Usage / Path Error** — missing or non-directory `--inbox`, missing/corrupt `--canon`, missing/symlink/oversized/corrupt `--bundle-status`, directory `--out`, invalid `--max-items` (`<1` or `>5`), malformed `--date`, or invalid CLI flags. |

---

## Automated Test Verification (`2026-12-22`)

Command executed:

```bash
python3 -m unittest discover -s ops/hermes/tests -v
```

- **Result:** `Ran 20 tests in 1.067s — OK` (**20/20 passing, 0 failures, 0 errors**)
- **Test Breakdown (`ops/hermes/tests/test_peer_qa_relay.py`):**
  - `TestPeerRoutingAndSelfReview` (**5 tests**): exact self-review rejection (`author == reviewer`), alias/case-normalized self-review rejection (`Grok Bot` vs `grok_bot`), missing-author fail-closed rejection, deterministic non-author auto-routing for unassigned reviewers, and multi-peer pool filtering (`grokbot | hermes | muse`).
  - `TestFiveItemCapAndOverflowQueue` (**1 test**): 8 human-gate items across `P0..P3` and impacts `2..10` plus 1 `human_gate: false` peer-only item and 1 already-approved item — verifies exact top-5 selection & sort order, 3-item `QUEUED_NEXT_SUNDAY` overflow table, `<= 15 min` budget, and `--out` + `--json` parity.
  - `TestDeterministicPreflightChecks` (**5 tests**): Canon v7.1 forbidden drift blocking (`domain=literary`), dynamic loading of `forbidden_store_rules` and `forbidden_exact_date_rules` from JSON, clean Canon v7.1 literary pass (`--strict`), GoalChain investment/presale/yield/revenue-share/mainnet-RPC blocking (`domain=goalchain`), and clean GoalChain Devnet pass + `--strict` missing-Devnet warning escalation.
  - `TestSecretPatternRedaction` (**3 tests**): end-to-end detection, approval blocking, and complete redaction of 6 synthetic secret types (GitHub token, `sk-` key, AWS key, JWT, credential assignment with punctuation, URL credentials) across stdout/JSON/Markdown/stderr; PEM private-key block & Bearer redaction; zero false positives on benign placeholders.
  - `TestEmptyInboxAndBadPaths` (**6 tests**): graceful exit `0` on empty inbox (`--strict`), graceful skip of non-pending/hidden files, literary fail-closed when `canon_facts.json` is unavailable, safe symlink ignoring inside `--inbox`, direct Markdown stdout rendering, and exit code `2` across 7 bad-path / invalid-argument cases.

---

## Review Gate

- **Policy Compliance:** Offline, zero external dependencies, `$0` spend, zero files deleted, zero real secrets accessed, zero store names or exact launch dates, strictly scoped to feature branch `feat/agy-peer-qa-relay-20261222`.
- **Verdict:** `REVIEW: approved`

---

## Adversarial Peer Review & Hardening (`2026-12-22`)

An adversarial peer review of `ops/hermes/peer_qa_relay.py` (`+95/-9` lines, schema bumped `1.0.0` -> `1.1.0`) identified secret-detection bypasses and negation-boundary gaps, which were hardened and locked down with 5 targeted regression tests in `ops/hermes/tests/test_peer_qa_relay.py`.

### Findings & Fixes

1. **Truncated PEM, PGP & Age Private/Secret Keys:** Full-block matching missed PGP `PRIVATE KEY BLOCK` / generic `SECRET KEY` headers, truncated PEM headers leaked subsequent `Proc-Type`/`DEK-Info`/base64 payload lines, and `age` keys were undetected.
   - **Fix:** Widened `PRIVATE_KEY` for PGP/secret key blocks, extended `PRIVATE_KEY_HEADER` to redact trailing header metadata and base64 key lines (including escaped CRLF), and added `AGE_SECRET_KEY`.
2. **HTTP Auth, Cookie & Custom API-Key Headers:** Non-Bearer `Authorization` / `Proxy-Authorization` schemes (`Basic`, `Token`, `Api-Key`, `Digest`, `OAuth`, etc.), `Cookie` / `Set-Cookie` values, and `X-*-Key` / `X-*-Token` headers (including JSON-quoted headers) bypassed redaction.
   - **Fix:** Added `AUTHORIZATION_HEADER`, `COOKIE_HEADER`, and `X_API_KEY_HEADER` rules.
3. **Padded JWTs, Short/Padded Bearer Tokens & Cross-Line Over-Match:** Trailing `=` padding broke `\b` boundaries on `JWT_TOKEN` and `BEARER_TOKEN`, 16–19 char Bearer tokens were skipped, and `\s+` allowed cross-line false positives.
   - **Fix:** Replaced word-boundary anchors with safe lookarounds for padded `JWT_TOKEN` and `BEARER_TOKEN` (`>= 16` chars, horizontal `[ \t]+` whitespace only).
4. **Non-HTTP URI Credentials, JSON-Quoted Assignments & Query Secrets:** `URL_CREDENTIALS` only matched `http(s)://` (`>= 6` chars), `CREDENTIAL_ASSIGNMENT` missed JSON-quoted keys (`"api_key": "..."`), and secrets in URL query params (`?token=...&sig=...`) were undetected.
   - **Fix:** Generalized `URL_CREDENTIALS` to arbitrary URI schemes (`postgres://`, `redis://`, etc., `>= 4` chars), allowed optional quotes after keys in `CREDENTIAL_ASSIGNMENT`, and added `URL_QUERY_SECRET`.
5. **Negation-Window Clause-Breaker Bypass:** `_DEFAULT_GOALCHAIN_NEGATION` allowed an earlier `no`/`not`/`zero` to cross em/en dashes, pipes, or parentheses (`—`, `–`, `|`, `(`, `)`) and excuse a subsequent forbidden term.
   - **Fix:** Added `—–|()` clause breakers to `_DEFAULT_GOALCHAIN_NEGATION` (plus hardened boundary regex/cap constants and `SCHEMA_VERSION = "1.1.0"`).

### Hardening Verification

- **Command:** `python3 -m unittest discover -s ops/hermes/tests -v`
- **Result:** `Ran 25 tests in 1.270s — OK` (**25/25 passing**, 0 failures, 0 errors: 20 baseline + 5 hardening regression tests).
- **Verdict:** `REVIEW: approved`

---

## Consolidated Bundle Gate Matrix (`2026-12-22`, Schema `1.2.0`)

`ops/hermes/peer_qa_relay.py` now wires the 3 consolidated PR bundles and their 7 strict gates into `CONSOLIDATED_BUNDLE_GATES`, supporting both optional `--bundle-status <file.json>` evaluation and bundle-tagged (`bundle:` / `branch:`) inbox Markdown artifacts, rendered into a dedicated **Consolidated PR Bundle Readiness** section in both JSON (`bundle_readiness`) and Markdown Sunday Decision Packets.

| Bundle ID | Consolidated PR Branch | Domain | Required Strict Gates | Domain Policy Invariants |
|---|---|---|---|---|
| `goalworld-site` | `feat/agy-bundle-goalworld-site-20261222` | `literary` | `es/book`, `es/universe`, `living_canon_compiler.py --strict`, `studio_pulse_gate.py --strict`, `site_ci_runner.py --strict` | Canon v7.1 locked facts (`15 chapters + epilogue`, `$0.99`/`$3.99`, `2027`, `Neo-Citania`), verified Spanish surfaces (`es/book`, `es/universe`), strict literary/crypto brand separation |
| `film-pipeline` | `feat/agy-bundle-film-pipeline-20261222` | `film` | `preqc review-sheet` | Visual-drift `preqc review-sheet` board verified, explicit `"Made with AI"` disclosure required, zero synthetic AI voices (Nico's voice or captions-only) |
| `goalchain-devnet` | `feat/agy-bundle-goalchain-devnet-20261222` | `goalchain` | `goalchain_arcade_e2e_smoke.mjs --strict` | Solana Devnet / Localnet sandbox only (no mainnet RPC/deploy/SOL), offline Arcade E2E smoke green (`--strict`), zero investment / presale / revenue-share / yield / P2E language |

### Enforcement & Escalation Behavior

- **Fail-Closed Blocking & Nico Queue Escalation:** Any failed or missing strict gate (`BUNDLE-GATE-FAILED`, `BUNDLE-GATE-MISSING`), domain policy breach (`CANON-*`, `FILM-NO-AI-VOICES`, `FILM-MISSING-MADE-WITH-AI`, `GOALCHAIN-*`, `BUNDLE-POLICY-*`), or credential leak (`PREFLIGHT-SECRET-*`) marks the bundle `BLOCKED` (`approval_allowed: false`, `merge_ready: false`, exit code `1`) and escalates a P0 binary A/B blocker item (`ESCALATED_BUNDLE_BLOCKER`) into Nico's Sunday Decision Packet while respecting the strict `<= 5` item / `<= 15 min` cap.
- **Symlink, Path & Secret Safety Preserved:** `--bundle-status` enforces `os.lstat` + `O_NOFOLLOW` symlink rejection, regular-file verification, and a `1 MiB` DoS cap (`exit 2` on violation). All bundle metadata fields (`summary`, `notes`, `evidence`, gate `details`, and keys) are recursively secret-scanned and redacted before any report or packet emission.
- **Backward Compatibility:** Omitting `--bundle-status` preserves all existing inbox-only workflows (`bundle_readiness.provided: false`).

### Schema `1.2.0` Verification

- **Command:** `python3 -m unittest discover -s ops/hermes/tests -v`
- **Result:** `Ran 29 tests — OK` (**29/29 passing**, 0 failures, 0 errors: 20 baseline + 5 hardening regression + 4 `TestConsolidatedBundleGates` tests covering registry integrity, 3-bundle Sunday Decision Packet rendering & symlink rejection, failing-gate blocking & P0 escalation to Nico's decision queue, and secret-redaction preservation on bundle metadata).

---

## Cross-Account Peer-Review Hardening (`2026-12-22`, Schema `1.2.0`)
- **Hardening Scope:** Deferred multi-secret snippet construction in `redact_secrets` (preventing same-line sibling leaks), added optional capture-group fallback for schemeless auth headers, expanded `CREDENTIAL_ASSIGNMENT`/`URL_QUERY_SECRET` patterns, and capped recursive redaction at depth `64` (`[REDACTED:MAX_DEPTH]`).
- **Regression Coverage:** Added 3 tests in `ops/hermes/tests/test_peer_qa_relay.py` covering malformed `--bundle-status` reports (fail-closed exit `2`/`1`), direct/dangling symlink & unsafe-file refusal on `--bundle-status`, and nested bundle secret redaction, depth guard & Markdown table escaping.
- **Verification:** `python3 -m unittest discover -s ops/hermes/tests -v` — `Ran 32 tests in 2.390s — OK` (**32/32 passing**, 0 failures, 0 errors).
- **Verdict:** `REVIEW: approved`

---

## Cross-Account Peer-Review Hardening — PR Bundle Manifest (`2026-12-22`, Manifest Schema `1.1.0`)
- **Bundle Sync:** Synced verified heads and test counts across all 4 wave PRs: `goalworld-site` (`c0a1387f`, 202 site + 13 editorial parity = 215), `film-pipeline` (`5c27d58f`, 114 tests, `preqc review-sheet` + `preqc director-pack` + 12 reel recipes), `goalchain-devnet` (`470a1f5a`, 101 Node tests + 229 Arcade E2E assertions + LRU/rate-limit stress hardening, Devnet-only), and `peer-qa-relay` (schema `1.2.0` + `pr_bundle_manifest.py`, 41 ops tests; `471` total).
- **Hardening Scope:** Replaced single-level parent `lstat` with full ancestor symlink walk and `dir_fd` `O_DIRECTORY | O_NOFOLLOW` writes on `--out-md`/`--out-json`, added NFKC/NFD + zero-width/BiDi normalization to secret and public-copy scanners, and enforced fail-closed validation on PR titles, branch names, SHAs, and CLI `--base`/`--date`.
- **Regression & Verification:** Added 3 regression tests in `ops/hermes/tests/test_pr_bundle_manifest.py`, regenerated `docs/PR_BUNDLE_DESCRIPTIONS_20261222.md` (`--strict`, SHA-256 `22e492d603f104f6079f6fd52204638517e991a68eb98fe2a5f52802e6814739`), and verified `python3 -m unittest discover -s ops/hermes/tests -v` — **41/41 passing (`OK`)**.
- **Verdict:** `REVIEW: approved`
