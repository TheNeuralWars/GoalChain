# Unified Offline End-to-End Devnet Arcade Smoke Harness

**Document ID:** `ARCH-GC-DEVNET-ARCADE-E2E-SMOKE-20261222`  
**Date:** 2026-12-22  
**Branch:** `feat/agy-bundle-goalchain-devnet-20261222`  
**Sprint Flag:** `for Feb 8 2027 sprint` (no merge to `main`, no production deploy, zero spend, zero real funds)  
**Gate Status:** `REVIEW: pending`  
**Scope Policy:** Strictly Solana Devnet / Localnet interactive gameplay sandbox ONLY (`assertDevnetCluster()`). Zero mainnet support, zero real-fund movement, zero external RPC or LLM calls (fail-closed `globalThis.fetch` trap during execution), zero literary-surface changes.

---

## 1. Purpose & Architecture

`scripts/goalchain_arcade_e2e_smoke.mjs` is a single-command, offline, deterministic end-to-end smoke verifier that exercises the real compiled modules across `@goalchain/sdk`, `goalchain_api`, `goalchain_webapp`, and the GoalWorld literary brand wall (`goalworld_site/src/pages/book.html`) in one pass (~300 ms).

```mermaid
flowchart LR
    WEB["goalchain_webapp\nsrc/wallet/ephemeralSession.ts\nArcadeSessionManager + HUD Badge"]
    SDK["@goalchain/sdk\ndist/networkGuard.js · dist/sessionKey.js\ndist/replayProof.js"]
    API["goalchain_api\ndist/services/devnetRelayer.js\ndist/services/tacticalAnalyzer.js\ndist/security.js"]
    BOOK["goalworld_site\nsrc/pages/book.html\nLiterary Brand-Wall Guard"]
    HARNESS["scripts/goalchain_arcade_e2e_smoke.mjs\n7 Checks · Fail-Closed Fetch Trap · SHA-256 Digest"]

    HARNESS --> SDK
    HARNESS --> API
    HARNESS --> WEB
    HARNESS --> BOOK
    WEB -->|"Ed25519 Grant + Action Envelope"| API
    SDK -->|"Replay Root SHA-256"| API
```

### Offline vs. Live Boundary (Honest Disclosure)
- **Execution mode:** `offline-devnet-sandbox-only` — uses real compiled SDK/API/Webapp code with deterministic Ed25519 keypairs (`Keypair.fromSeed`), fixed clock (`1800000000`), in-memory `DevnetSessionRelayer` (`sandboxMode: "devnet-simulated-relay"`, `playCreditsOnly: true`, `realFundsMoved: false`), and `$0` deterministic Tactical Copilot (`analyzeTactics`).
- **Network isolation:** Installs a fail-closed `globalThis.fetch` guard during the run and verifies `networkIsolation.externalFetchCallsAttempted === 0`. No live Solana RPC, no mainnet endpoint, and no external LLM APIs are contacted.

---

## 2. The 7 Deterministic Offline Checks

| # | Check ID | Compiled Modules Exercised | Assertions | What Is Proven |
|---:|---|---|---:|---|
| 1 | `devnet_cluster_guardrail` | `goalchain-sdk/dist/networkGuard.js` | 14 | `assertDevnetCluster()` accepts `devnet` / `localnet` / default and throws `DevnetGuardrailError` (`DEVNET_GUARDRAIL_VIOLATION`) on `mainnet-beta`, `mainnet`, `testnet`; `validateDevnetRpcUrl()` allows devnet/loopback and blocks mainnet RPCs. |
| 2 | `ephemeral_session_grant_and_bitmask` | `goalchain-sdk/dist/sessionKey.js` | 28 | Creates & Ed25519-signs a 24h (`86400s`) `SessionGrant` with `ALLOWED_GAMEPLAY_MASK = 0b1111`, verifies deterministic PDA (`['session', manager, sessionKey]`), rejects privileged bit `1 << 4`, zero/negative masks, TTL `> 86400` or `< 60`, and `mainnet-beta`, and enforces expiry boundary. |
| 3 | `devnet_relayer_lifecycle_antireplay` | `goalchain_api/dist/services/devnetRelayer.js`, `goalchain-sdk/dist/sessionKey.js` | 31 | Proves full `DevnetSessionRelayer` lifecycle: mainnet constructor rejection -> Ed25519 grant (`201`) -> signed gameplay relay (`200`, `realFundsMoved: false`) -> anti-replay nonce rejection (`409 NONCE_REPLAY`) -> monotonic nonce `2` -> privileged bit `1 << 4` rejection (`403`) -> explicit revoke (`200`) -> post-revoke relay & re-grant rejection (`403 SESSION_REVOKED`). |
| 4 | `matchday_replay_proof_tamper` | `goalchain-sdk/dist/replayProof.js` | 16 | Generates deterministic 64-hex SHA-256 `replayRoot` + 32-byte digest across matchday events, verifies `2-1` score, and proves single-byte event tamper (`root_mismatch`), single-nibble root flip (`root_mismatch`), and out-of-band score forgery (`score_mismatch`) are rejected. |
| 5 | `zero_spend_tactical_copilot_en_es` | `goalchain_api/dist/services/tacticalAnalyzer.js` (`analyzeTactics`), `goalchain_api/dist/security.js` | 27 | Anchors Check 4's `replayRoot` into deterministic EN & ES Tactical Copilot (`spendUsd: 0`, byte-for-byte deterministic), verifies EN/ES prompt-injection & env-probe stripping (`stripPromptInjection`, `validateCoachChatPayload`), and verifies zero investment/yield/mainnet terms in all outputs. |
| 6 | `honest_hud_and_ephemeral_session` | `goalchain_webapp/src/wallet/ephemeralSession.ts`, `goalchain-sdk/dist/sessionKey.js`, `goalchain_api/dist/services/devnetRelayer.js` | 23 | Verifies exact canonical HUD badge (`Devnet Sandbox Session · Play Credits Only · Zero Real Funds`), audits `ephemeralSession.ts` for zero mainnet/investment terms in executable code and non-negated copy, bootstraps `ArcadeSessionManager` on `devnet`, proves Webapp -> API Relayer Ed25519 handoff, and verifies `revokeAndWipe()`. |
| 7 | `brand_wall_literary_book_guard` | `goalworld_site/src/pages/book.html` | 6 | Confirms zero GoalChain, Solana, `$GCH`, parimutuel, staking, devnet/mainnet, or web3 leaks in both visible text and raw HTML/metadata of `book.html` while keeping *The Neural Wars: Fractured Code* literary content intact. |

> **Export Note:** `goalchain_api/dist/services/tacticalAnalyzer.js` exports the deterministic analyzer as `analyzeTactics` (the harness resolves `analyzeTacticalMatch ?? analyzeTactics` cleanly).

---

## 3. CLI Usage

```bash
# Human-readable strict verification (exits 0 only on 7/7 PASS, 0 warnings, 0 ext calls)
node scripts/goalchain_arcade_e2e_smoke.mjs --strict

# Machine-readable JSON report (deterministic SHA-256 digest + per-check metrics)
node scripts/goalchain_arcade_e2e_smoke.mjs --strict --json

# Custom workspace root or usage help
node scripts/goalchain_arcade_e2e_smoke.mjs --root /path/to/repo --strict --json
node scripts/goalchain_arcade_e2e_smoke.mjs --help
```

### Exit Codes
- `0` — `PASS` (all 7 checks green, `externalFetchCallsAttempted === 0`, and `warnings === 0` under `--strict`)
- `1` — `FAIL` (check failure, warning under `--strict`, or missing compiled artifacts)
- `2` — Invalid CLI arguments

### Key JSON Output Fields (`--json`)
- Top-level: `harness`, `version`, `mode`, `strict`, `root`, `timestamp`, `hudBadge`, `digest` (64-hex deterministic SHA-256), `networkIsolation` (`offlineSafe`, `externalFetchCallsAttempted`), `summary` (`status`, `totalChecks`, `passedChecks`, `failedChecks`, `warnings`, `totalAssertions`, `durationMs`), and `checks[]` (`index`, `id`, `name`, `status`, `assertions`, `durationMs`, `warnings`, `details`, `error`).

---

## 4. Verification & Exact Test Counts

All 6 verification suites were executed offline and passed 100% green:

| Suite Command | Result | Exact Counts |
|---|---|---|
| `node scripts/goalchain_arcade_e2e_smoke.mjs --strict` | **PASS** | **7/7** checks · **145** assertions · **0** warnings · **0** external calls (digest `b6f714bd1454fb55fd1377963390cd16bbb4601494be6e8a38cfc7e8dd2b5535`) |
| `node --test tests/test_goalchain_arcade_e2e.mjs` | **PASS** | **11/11** tests pass, **0** fail |
| `node --test goalchain-sdk/tests/sdk.test.mjs` | **PASS** | **22/22** tests pass, **0** fail |
| `node --test goalchain_api/tests/api.test.mjs` | **PASS** | **17/17** tests pass, **0** fail |
| `node --test goalchain_webapp/tests/webapp.test.mjs` | **PASS** | **12/12** tests pass, **0** fail |
| `node goalchain_webapp/scripts/check_webapp_a11y_i18n_e2e.mjs --strict` | **PASS** | **0** block, **0** warn (4 locale files / 1414 keys / 22 interpolated; 9 HTML / 120 asset refs; 56 TSX / 18 imgs / 174 buttons / 10 `_blank`) |
| **Combined `node:test` Total** | **PASS** | **62/62** unit & integration tests pass, **0** fail |

---

## 5. Cross-Account Peer-Review Hardening Note (2026-12-22)
- **Status:** `REVIEW: approved` — adversarial cross-account peer review & hardening pass completed on `scripts/goalchain_arcade_e2e_smoke.mjs` and `tests/test_goalchain_arcade_e2e.mjs` (zero spend, zero mainnet, zero external calls).
- **Replay & Binding Hardening:** Check 4 now enforces forged `matchId` (Devnet fixture PDA + Ed25519 envelope), `seed`, non-scoring `actor`/`team`, `timestamp` shift/swap, and conflicting `tick` tamper rejection.
- **Session & Devnet Guardrails:** Check 2 explicitly tests `ttlSeconds=59`/`86401`/`NaN` and `actionMask=-1`/`NaN`/`0` (plus `60s` min boundary); Check 1 blocks `api.mainnet-beta.solana.com`, custom mainnet RPCs (Helius/QuickNode/Alchemy/Ankr/proxy), and mainnet genesis hashes.
- **Fail-Closed Network Trap & Verification:** `withOfflineFetchGuard` locks `globalThis.fetch` non-writable, fails checks immediately even on caught `fetch()` calls, and restores the descriptor cleanly — 100% green: smoke **7/7** (229 assertions, digest `dfba101639e882468f09158dfeaafbac2e1a296c3d02dcfa61b6da072ab0d682`), E2E **14/14**, SDK **22/22**, API **17/17**, Webapp **12/12** (**65/65** total).
