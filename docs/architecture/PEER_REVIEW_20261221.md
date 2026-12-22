# GoalChain Play — Adversarial Security & Architecture Peer Review Report

**Document ID:** `PR-GC-20261221`  
**Date:** 2026-12-22  
**Branch:** `feat/agy-goalchain-audit-innovation-20261221`  
**Sprint Flag:** `for Feb 8 2027 sprint` (no merge to `main`, no production deploy, zero spend, zero real transactions)  
**Canonical Devnet Program ID:** `FbDhM4itBS2Cco7c7PbNvC98Fx7Y5HxqXS1JuXdNcBwg`  
**Scope Policy:** Strictly Solana Devnet / Localnet interactive gameplay sandbox. Zero investment opportunity, zero financial return, zero revenue-share, zero token-sale, and zero mainnet deployment scope. Strict brand separation between GoalWorld literary surfaces (`/book` and *The Neural Wars*) and GoalChain Play (`play.goalworld.fun`).

**Verdict:** `REVIEW: approved` *(0 P0/P1 findings remaining; 0 audit blocks; 1 tracked P2 advisory warning scheduled for Feb 8 2027 decoupling)*

---

## 1. Commits & Scope Reviewed

This peer review covers the full three-wave security audit, devnet-guardrail architecture, and adversarial hardening sequence on `feat/agy-goalchain-audit-innovation-20261221`:

| Wave | Commit / State | Scope & Key Deliverables |
|---|---|---|
| **Wave 1 (Initial Hardening & RFC)** | `9b40ad8c` *(54 files, +4,576 / -1,137)* | Introduced `@goalchain/sdk` single guardrail seam (`networkGuard.ts`, `goalchain_program_environment.ts`), Anchor 0.30 IDL & `PROGRAM_ID` parity (`FbDhM4...NcBwg`), `goalchain_api/src/security.ts` (fail-closed HMAC, ops auth, SSRF & path-traversal guards, `execFile` replacement), Oracle devnet enforcement & IDL account fix (`builderContributorEpoch`), Webapp Anchor camelCase decoding + rAF leak fix + seeded deterministic `SimEngine`, `scripts/goalchain_devnet_audit.mjs` offline auditor, initial 38-test suite, and `docs/architecture/INNOVATION_PROPOSALS_20261221.md`. |
| **Wave 2 (Pass C — Adversarial Bypass Hardening)** | `c6e40276` *(32 files, +2,081 / -409)* | Hardened `networkGuard.ts` against uppercase/trailing-dot FQDNs, third-party mainnet-by-default RPC providers (Helius, QuickNode, Alchemy, Ankr, Shyft, Triton, Syndica, Jito regional engines), raw remote IPv4/IPv6 literals, authority `@` / backslash / control-char differentials, percent-encoded paths, and `wss://` smuggling. Added bounded LRU `createBoundedRateLimiter`, reverse-proxy header rejection on loopback dev ops fallback, prototype-pollution sanitization, `canonicalJson` cycle detection, retry `NaN`/negative/overflow & circular-`.cause` hardening, Oracle `jitoBundle`/`priorityFees`/`vault_crank` mainnet Connection blocks, Webapp `goalchainClient` devnet enforcement + `SimEngine` zero/`NaN` `tickRate` safety, and expanded `goalchain_devnet_audit.mjs`. |
| **Wave 3 (Pass C Completion — Opus 5.5 + Gemini Neon XHigh)** | Working tree on top of `c6e40276` *(30+ files)* | **SDK:** Added invisible Unicode format char & C1 rejection, IDNA/punycode homoglyph blocking (`hasPunycodeLabel`, `hasExplicitSandboxMarker`), untyped non-string cluster guard, and **runtime Solana cluster genesis-hash proof** (`SOLANA_GENESIS_HASHES`, `assertSandboxGenesisHash`, `verifyDevnetConnection`) to defeat neutral custom domains or loopback tunnels proxying mainnet-beta. Isolated throwing `shouldRetry`/`onRetry` hooks, untyped `retryableStatusCodes`, and `response.body.cancel()` faults in `retry.ts`. **API:** Added case/whitespace-insensitive `isProductionEnv`, IPv6 `/64` + IPv4-mapped IPv6 `normalizeRateLimitKey`, right-most `X-Forwarded-For` hop extraction, throttled O(n) expired-entry pruning, `NaN`/throwing clock resilience, extended IPv4/IPv6 SSRF blocking (TEST-NET, benchmarking, IPv4-compat `::/96`, SIIT `::ffff:0:0/96`, NAT64 `64:ff9b::/96` & `64:ff9b:1::/48`, 6to4 `2002::/16`, Unicode invisibles), and `unhandledRejection` safety handler. **Oracle:** Enforced hard fee/tip ceilings (`MAX_JITO_TIP_LAMPORTS = 1_000_000`, `MAX_PRIORITY_FEE_MICRO_LAMPORTS = 2_000_000`, `MAX_COMPUTE_UNITS = 1_400_000`), prototype-safe lookups (`TIP_MULTIPLIERS`, `parseGitScoreOutput`, `rarityYield`), remote tip-account sanitization & bundle size checks (`1..5`), critical on-chain `txStatus.value.err !== null` bugfix in `waitForBundleConfirmation`, critical `NaN < minExcessSol` bypass fix in `computeVaultCrankSplit`, removal of fabricated `exec_err_*` transaction hashes in `vault_crank.ts`, and runtime `verifyDevnetConnection()` across `vault_crank.ts`, `jitoBundle.ts`, `OracleService.ts`, `contributor_epoch_hook.ts`, and `initialize_mainnet.ts`. **Webapp:** Added runtime `verifyDevnetConnection()` before wallet signing in `placeFixtureBet`, `claimFixturePayout`, and `refundFixtureBet`, Solana `u64::MAX` cap in `parseAmountToBaseUnits`, HTTP(S) origin validation in `opsClient.ts`, `NaN` `matchDuration`/GK-stamina guards in `SimEngine`, and empty-strategy/`parseFloat(".")` guards in `YieldCalculator.tsx`. |

---

## 2. Security & Devnet-Guardrail Audit Matrix

| Domain / Attack Surface | Control & Enforcement Seam | Primary Files Verified | Verification Proof | Status |
|---|---|---|---|---|
| **Static Mainnet RPC / WS / Jito Blocking** | Strict allowlist (`devnet` / `localnet`), third-party mainnet-by-default suffixes, trailing FQDN dots, percent-decoding, raw remote IP block, `wss://` opt-in, Unicode invisible & punycode homoglyph blocking | `goalchain-sdk/src/networkGuard.ts`, `goalchain-sdk/src/goalchain_program_environment.ts`, `scripts/goalchain_devnet_audit.mjs` | `sdk.test.mjs` (15/15) + `test_goalchain_devnet_hygiene.mjs` (9/9) | **PASS** |
| **Runtime Mainnet Proxy Defense (Genesis-Hash Proof)** | `verifyDevnetConnection()` & `assertSandboxGenesisHash()` reject mainnet-beta genesis (`5eykt4UsFv8P8NJdTREpY1vzqKqZKvdpKuc147dw2N9d`) even behind neutral custom domains or loopback tunnels before any signing/broadcast | `goalchain-sdk/src/networkGuard.ts`, `goalchain_oracle/src/vault_crank.ts`, `goalchain_oracle/src/jitoBundle.ts`, `goalchain_oracle/src/OracleService.ts`, `goalchain_oracle/src/contributor_epoch_hook.ts`, `goalchain_oracle/src/initialize_mainnet.ts`, `goalchain_webapp/src/lib/goalchainClient.ts` | `sdk.test.mjs`, `oracle.test.mjs` (11/11), `webapp.test.mjs` (7/7) | **PASS** |
| **API Auth, Webhooks & Fail-Closed Production** | Case/whitespace-insensitive `isProductionEnv()`, fail-closed HMAC-SHA256 (`safeEqualStrings` SHA-256 digest `timingSafeEqual`), ambiguous/conflicting auth header rejection, proxy forwarding headers block loopback dev bypass | `goalchain_api/src/security.ts`, `goalchain_api/src/index.ts` | `api.test.mjs` (9/9, incl. live Express HTTP integration) | **PASS** |
| **API Rate Limiting & DoS Resistance** | Bounded LRU `createBoundedRateLimiter`, IPv4-mapped IPv6 & IPv6 `/64` key normalization, right-most `X-Forwarded-For` hop when `trustProxy: true`, throttled expired-entry sweeps, `NaN`/throwing clock fallback | `goalchain_api/src/security.ts`, `goalchain_api/src/index.ts` | `api.test.mjs` (unit + middleware assertions) | **PASS** |
| **SSRF, Path Traversal, Prototype Pollution & Command Injection** | Extended IPv4/IPv6 private/metadata/TEST-NET/SIIT/NAT64/6to4/Unicode SSRF guard (`validateAlertWebhookUrl`), `sanitizeRunId` + `resolveSafeChildPath`, recursive `sanitizePlainObject`, `canonicalJson` cycle detection, `execFile`/`execFileSync` (zero shell interpolation) | `goalchain_api/src/security.ts`, `goalchain_api/src/index.ts`, `goalchain_oracle/src/contributor_epoch_hook.ts` | `api.test.mjs`, `oracle.test.mjs`, `goalchain_devnet_audit.mjs` | **PASS** |
| **Oracle Economic & Execution Blast-Radius Controls** | `MAX_JITO_TIP_LAMPORTS` (0.001 SOL), `MAX_PRIORITY_FEE_MICRO_LAMPORTS` (2M µL/CU), `MAX_COMPUTE_UNITS` (1.4M), `computeVaultCrankSplit` finite non-negative invariant guard (blocks `NaN < minExcessSol`), honest empty `tx_hashes` on error, `waitForBundleConfirmation` fails on `txStatus.value.err !== null`, tip-account pubkey validation & `<= 64` cap | `goalchain_oracle/src/jitoBundle.ts`, `goalchain_oracle/src/priorityFees.ts`, `goalchain_oracle/src/vault_crank.ts`, `goalchain_oracle/src/economy/rarityYield.ts` | `oracle.test.mjs` (11/11) | **PASS** |
| **SDK Retry & Timeout Resilience** | Typed `RequestTimeoutError` vs non-retryable `AbortError`, `NaN`/negative/overflow delay clamping, circular `.cause` loop guard, `AbortSignal` wakeup during backoff, untyped status-code sanitization, isolated `shouldRetry`/`onRetry`/`body.cancel()` faults | `goalchain-sdk/src/utils/retry.ts` | `sdk.test.mjs` (15/15) | **PASS** |
| **Webapp Signing Safety, Determinism & Route Hygiene** | Runtime `verifyDevnetConnection()` on all 3 signing flows, `u64::MAX` bet amount cap, `opsClient` HTTP(S) scheme guard, deterministic seeded `SimEngine` (`getReplayDigest`) with `NaN` guards, `YieldCalculator` rAF cleanup & `NaN` input guards, devnet-only `explorerLinks`, wallet-free literary routes (`warmupPolicy`) | `goalchain_webapp/src/lib/goalchainClient.ts`, `goalchain_webapp/src/lib/opsClient.ts`, `goalchain_webapp/src/lib/explorerLinks.ts`, `goalchain_webapp/src/workers/sim-engine.ts`, `goalchain_webapp/src/components/YieldCalculator.tsx` | `webapp.test.mjs` (7/7), `check:i18n`, `check:wallet-warmup` (33/33), `check:route-meta` (170/170), `vite build` | **PASS** |
| **Canonical Config Parity & Secret Safety** | Parity across `docs/ECONOMIC_CANONICAL_CONFIG.json`, SDK `PROGRAM_ID`, bundled Anchor 0.30 IDL, `Anchor.toml`, and Rust `constants.rs`; zero reads of `.env*`, `creds/`, `secrets/`, or private keys | `scripts/goalchain_devnet_audit.mjs`, `goalchain-sdk/src/index.ts`, `goalchain-sdk/src/goalchain_program.json`, `goalchain_program/Anchor.toml`, `goalchain_program/programs/goalchain_program/src/constants.rs` | `goalchain_devnet_audit.mjs --strict` (`0 block`) | **PASS** |
| **Brand Boundary Separation (`/book` vs Play)** | Literary `/book` page (`goalworld_site/src/pages/book.html`) verified free of GoalChain/Solana/crypto terms (`0 block`); 1 legacy screen in `goalchain_webapp` flagged as non-blocking `[WARN]` | `goalworld_site/src/pages/book.html`, `goalchain_webapp/src/ui/TheNeuralWarsUniverse.tsx` | `goalchain_devnet_audit.mjs --strict` (`0 block, 1 warn`) | **PASS (1 tracked WARN)** |

---

## 3. Remaining Non-Blocking Warning & Remediation Plan

The offline hygiene audit (`node scripts/goalchain_devnet_audit.mjs --strict`) reports **0 blocking issues** and **1 non-blocking advisory warning**:

- **Finding:** `[WARN] (brand-boundary)` — `goalchain_webapp/src/ui/TheNeuralWarsUniverse.tsx`
- **Exact File & Lines:**
  - `goalchain_webapp/src/ui/TheNeuralWarsUniverse.tsx:1125` — legacy author manifesto paragraph mixing *The Neural Wars* literary universe with tokenized Solana IP language (`propiedad intelectual tokenizada sobre Solana`).
  - `goalchain_webapp/src/ui/TheNeuralWarsUniverse.tsx:1130` — legacy location footer string citing `Solana Mainnet`.
  - `goalchain_webapp/src/ui/TheNeuralWarsUniverse.tsx:1230-1232` — legacy storefront card (`Solana Genesis IP Pass`) referencing on-chain Web2 sales royalties.
  - `goalchain_webapp/src/ui/TheNeuralWarsUniverse.tsx:411, 569, 661, 1171, 1197, 1223, 1306` — legacy KDP / pre-order notification UI labels.
- **Severity:** **P2 (Non-blocking on this backend/devnet-guardrail branch)** — this component is a legacy UI view inside `goalchain_webapp` (Play), NOT the public literary funnel (`goalworld_site/src/pages/book.html`, which passes with 0 findings), and executes no Solana RPC calls or transactions.
- **Remediation Plan (`for Feb 8 2027 sprint` — aligned with Proposal 2 in `INNOVATION_PROPOSALS_20261221.md`):**
  1. Decouple *The Neural Wars* editorial showcase completely out of `goalchain_webapp` into the standalone literary universe property (`front5-universe` / `goalworld_site`), keeping `play.goalworld.fun` focused purely on the GoalChain Play devnet football-tactics sandbox.
  2. Remove all mainnet references, tokenized-IP/royalty claims, and unverified pre-order/KDP buttons from `TheNeuralWarsUniverse.tsx` (or archive/redirect the legacy route cleanly to the literary site once reviewed by October and approved by Nico).
  3. Upgrade the `brand-boundary` check in `scripts/goalchain_devnet_audit.mjs` from `warn` to `block` immediately after the decoupling PR lands.

---

## 4. Verification Commands & Exact Pass Counts

All TypeScript builds, unit/integration test suites, webapp static checks, and the strict repository hygiene audit were executed offline with zero network spend and zero secret reads:

| Suite / Gate | Exact Command | Result |
|---|---|---|
| **SDK Build & Tests** | `cd goalchain-sdk && npm test` *(runs `tsc && node --test tests/*.test.mjs`)* | **15/15 passed**, 0 failed |
| **API Build & Tests** | `cd goalchain_api && npm test` *(runs `tsc && node --test tests/*.test.mjs`)* | **9/9 passed**, 0 failed |
| **Oracle Lint, Build & Tests** | `cd goalchain_oracle && npm test` *(runs `tsc --noEmit && tsc && node --test tests/*.test.mjs`)* | **11/11 passed**, 0 failed |
| **Webapp Production Build** | `cd goalchain_webapp && npm run build` *(runs `tsc && vite build && node scripts/gen-route-shells.mjs`)* | **PASS** (602 modules, 7 route shells, 0 TS/Vite errors) |
| **Webapp Tests & Static Checks** | `cd goalchain_webapp && npm test` *(runs `node --test tests/*.test.mjs && npm run check:i18n && npm run check:wallet-warmup && npm run check:route-meta`)* | **7/7 unit tests passed**, `check:i18n` OK (384 used / 697 dict keys in sync), `check:wallet-warmup` **33/33 passed**, `check:route-meta` **170/170 passed** |
| **Repo Devnet Hygiene Tests** | `node --test tests/test_goalchain_devnet_hygiene.mjs` | **9/9 passed**, 0 failed |
| **Repo Devnet Audit CLI** | `node scripts/goalchain_devnet_audit.mjs --strict` | **PASS (`0 block, 1 warn`)** |

**Aggregate Verified Totals:** **51/51** `node:test` test cases passing (0 failed) + **203/203** webapp static/warmup/route-meta assertions passing + **384** i18n keys verified + **4/4** package builds green + **0** audit blockers.

---

## 5. Final Review Verdict

- **Status:** `REVIEW: approved`
- **Conditions Preserved:** Branch `feat/agy-goalchain-audit-innovation-20261221` only (not merged to `main`, not deployed to production, zero real transactions, zero secrets touched, Solana devnet/localnet only).
- **Next Gate:** Ready for caller verification & commit on `feat/agy-goalchain-audit-innovation-20261221`, followed by October review before any future Feb 8 2027 sprint promotion.
