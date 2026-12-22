# GoalChain Devnet Chaos & Simulation Harness + Unified CI Quality Gate

**Document ID:** `ARCH-GC-CHAOS-20261222`  
**Date:** 2026-12-22  
**Branch:** `feat/agy-goalchain-devnet-sim-harness-20261222`  
**Sprint Flag:** `for Feb 8 2027 sprint` (no merge to `main`, no production deploy, zero spend, zero real transactions, zero secret reads)  
**Canonical Devnet Program ID:** `FbDhM4itBS2Cco7c7PbNvC98Fx7Y5HxqXS1JuXdNcBwg`  
**Scope Policy:** Strictly Solana Devnet / Localnet interactive gameplay sandbox. Zero investment opportunity, zero financial return, zero revenue-share, zero token-sale, and zero mainnet deployment scope. Strict brand boundary separating GoalWorld literary surfaces (`/book` and *The Neural Wars*) from GoalChain Play (`play.goalworld.fun`).

---

## 1. Executive Summary

This architecture adds two deterministic, zero-network verification layers to the GoalChain monorepo so Nico and future engineering agents can validate the entire GoalChain stack — `@goalchain/sdk`, `goalchain_api`, `goalchain_oracle`, `goalchain_webapp`, on-chain parimutuel settlement invariants, and repository hygiene — in a single offline command:

1. **Offline Devnet Chaos & Simulation Harness** (`scripts/goalchain_devnet_chaos_harness.mjs`): executes deterministic fixture lifecycle simulations, adversarial RPC/Jito fault injections, and API security burst stress tests entirely offline with mocked transport, mocked clock, and seeded PRNG (`0` external RPC calls, `0` spend, deterministic SHA-256 replay digest).
2. **Unified GoalChain CI Quality Gate** (`scripts/goalchain_ci_gate.mjs`): orchestrates all 5 repository test suites (`sdk`, `api`, `oracle`, `webapp`, `devnet-hygiene`), the strict hygiene auditor (`scripts/goalchain_devnet_audit.mjs --strict`), and the strict chaos harness (`scripts/goalchain_devnet_chaos_harness.mjs --strict`) with aligned terminal reporting and machine-readable `--json` output.

---

## 2. System Architecture

```mermaid
flowchart TD
    CLI["Unified CI Quality Gate\n(scripts/goalchain_ci_gate.mjs)"]

    subgraph G1["5 Core Test Suites"]
        SDK["1. @goalchain/sdk\n(tsc + node:test)"]
        API["2. goalchain_api\n(tsc + node:test + Express HTTP)"]
        ORA["3. goalchain_oracle\n(tsc --noEmit + tsc + node:test)"]
        WEB["4. goalchain_webapp\n(node:test + i18n + warmup + route-meta)"]
        HYG["5. Devnet Hygiene\n(tests/test_goalchain_devnet_hygiene.mjs)"]
    end

    subgraph G2["Static & Runtime Quality Gates"]
        AUD["6. Devnet Hygiene Auditor\n(scripts/goalchain_devnet_audit.mjs --strict)"]
        CHAOS["7. Devnet Chaos & Sim Harness\n(scripts/goalchain_devnet_chaos_harness.mjs --strict)"]
    end

    subgraph ENG["Offline Chaos Engine (Zero External Network)"]
        GUARD["Offline Transport Guard\n(globalThis.fetch isolator)"]
        CLK["MockClock + Mulberry32 Seeded PRNG"]
        S1["Suite 1: Fixture Lifecycle Simulator\n(Anchor u128/u64 math + Webapp SimEngine + Oracle economy)"]
        S2["Suite 2: Adversarial RPC & Jito Fault Suite\n(SDK networkGuard/retry + OracleService/jitoBundle)"]
        S3["Suite 3: API Security Stress Harness\n(createBoundedRateLimiter + SSRF + prototype pollution)"]
    end

    CLI --> G1
    CLI --> G2
    CHAOS --> GUARD
    CHAOS --> CLK
    GUARD --> S1
    GUARD --> S2
    GUARD --> S3
    S1 --> REP["Deterministic JSON / Table Report\n(SHA-256 Digest + Exit Code 0/1)"]
    S2 --> REP
    S3 --> REP
    G1 --> OUT["CI Gate Summary Table / JSON\n(7/7 Gates · Exit Code 0/1)"]
    AUD --> OUT
    REP --> OUT
```

### Layered Design Principles

- **Hard Offline Isolation (`withOfflineTransportGuard`)**: `globalThis.fetch` is replaced for the full lifetime of `runChaosHarness()` with a deterministic router. Any code path that attempts to reach an unmocked URL immediately throws `OfflineNetworkEscapeError` (`code: 'OFFLINE_NETWORK_ESCAPE'`), increments `networkIsolation.externalCallsAttempted`, and fails the harness. No live devnet or mainnet RPC endpoint is ever dialed.
- **Deterministic Clock & PRNG (`createMockClock`, `createSeededRng`)**: All fixture cutoff checks, rate-limiter window expirations, and Monte Carlo fuzz trials run against a virtual monotonic clock and a 32-bit `mulberry32` PRNG seeded by `--seed` (default `20261222`). Two runs with the same `--seed` and `--fuzz-trials` produce an identical SHA-256 `digest`.
- **Real Production Module Execution (Zero Stubs)**: Rather than re-implementing mocked copies of GoalChain guardrails, the chaos harness imports and stresses the actual compiled production artifacts across packages:
  - `goalchain-sdk/dist/index.js` (`verifyDevnetConnection`, `assertSandboxGenesisHash`, `validateDevnetRpcUrl`, `fetchWithTimeout`, `fetchWithTimeoutAndRetry`, `retryWithBackoff`, `computeBackoffDelay`, `isRetryableError`)
  - `goalchain_api/dist/security.js` (`createBoundedRateLimiter`, `normalizeRateLimitKey`, `sanitizePlainObject`, `validateCoachChatPayload`, `validateWhitelistPayload`, `validateJupiterQuotePayload`, `validateAlertWebhookUrl`, `isAuthorizedOpsRequest`, `verifyHmacSha256Signature`, `sanitizeRunId`, `canonicalJson`)
  - `goalchain_oracle/dist/jitoBundle.js`, `OracleService.js`, `vault_crank.js`, `economy/rarityYield.js`
  - `goalchain_webapp/src/workers/sim-engine.ts` (`SimEngine`)
- **Contract-Faithful On-Chain Math Mirror (`FixtureLedgerSimulator`)**: Mirrors the exact integer-division and checked-arithmetic rules from `goalchain_program/programs/goalchain_program/src/lib.rs` and `constants.rs` (`GCH_LAMPORTS = 1_000_000`, `MAX_FEE_BPS = 100`, `DEFAULT_FEE_BURN_BPS = 4_000`, `DEFAULT_FEE_JACKPOT_BPS = 4_000`, remaining `2_000` bps to treasury). `assertLedgerInvariants()` runs after **every** mutation (create, bet, status change, claim, refund, dust sweep) rather than only at teardown.
- **Safe Process Execution in CI Gate**: `scripts/goalchain_ci_gate.mjs` spawns child processes exclusively with `spawnSync(cmd, args, { shell: false })`, passes `GOALCHAIN_CLUSTER=devnet` and `NODE_ENV=test`, enforces per-gate timeouts (`180s`), never reads `.env*` or secret directories, and auto-builds `goalchain_webapp/dist/` when absent so `check:route-meta` succeeds on clean checkouts.

---

## 3. Threat & Fault Model

| # | Threat / Fault Class | Concrete Adversarial Vectors Simulated | Target GoalChain Seam | Verified Invariant & Failure Mode |
|---|---|---|---|---|
| **T1** | **Base-Unit Drift / Rounding Exploit / Double Claim** | Prime & 1-unit bets forcing integer-division dust, double-claim, loser claim, refund on completed fixture, claim on cancelled fixture, 25 seeded fuzz lifecycles | `FixtureLedgerSimulator` (mirrors `lib.rs`), `SimEngine`, `vault_crank.ts`, `rarityYield.ts` | Exact `BigInt` conservation (`users + vaults + treasury + jackpot + burned === initialTotalSupply`) on every step; vault drains to `0n` post-sweep/refund; `sweptDust < winnerCount`; zero `NaN`/`Infinity` metrics |
| **T2** | **`u64::MAX` / `u128` Arithmetic Overflow & JS Precision Loss** | Bets near `u64::MAX` (`~1.23e19` and exact `18_446_744_073_709_551_615n`, far above `Number.MAX_SAFE_INTEGER`), `u64::MAX + 1n` rejection, decimal `"18446744073709.551616"`, `"1e6"`, `"0x10"`, `NaN`, `-1` | `FixtureLedgerSimulator.placeBet`, `claimBetPayout`, `parseDecimalToBaseUnitsU64` | Atomic rollback on overflow (vault untouched), intermediate `(bet * totalPool) <= u128::MAX`, every balance/pool/payout in `[0n, MAX_U64]` |
| **T3** | **Transient RPC Storms, Hung Sockets & Backoff DoS** | `HTTP 429 -> 503 -> 503 -> 200` storm, exhausted `503`, non-retryable `400`, hung socket timeout, `timeout -> 503 -> 200`, `AbortSignal` mid-backoff, `NaN`/negative/overflow delays, circular `.cause`, throwing `onRetry` | `@goalchain/sdk` (`fetchWithTimeout`, `fetchWithTimeoutAndRetry`, `retryWithBackoff`, `computeBackoffDelay`) | Clean recovery on transient codes, intermediate response body streams cancelled, `RequestTimeoutError` (`ETIMEDOUT`) retried while `AbortError` cancels promptly (`< 1s`), zero `NaN` delays or stack overflow |
| **T4** | **Mainnet Proxy / Tunnel Genesis Spoofing** | Neutral custom domain (`https://rpc.neutral-corp.example`) and loopback SSH tunnel (`http://127.0.0.1:8899`) returning Solana mainnet-beta genesis (`5eykt4UsFv8P8NJdTREpY1vzqKqZKvdpKuc147dw2N9d`), remote random genesis, malformed hashes | `@goalchain/sdk` (`verifyDevnetConnection`, `assertSandboxGenesisHash`), `OracleService`, `executeVaultCrankBundle` | 100% rejected with `DevnetGuardrailError` before signing/sending; mainnet URL rejected before calling `getGenesisHash()`; valid devnet/testnet/loopback-localnet accepted |
| **T5** | **Jito False-Positive `Landed` & Tip Drain Attacks** | Block Engine reporting `status: "Landed"` while on-chain `getSignatureStatus` has `err: { InstructionError: ... }`; `1e15` µL fee spike; `__proto__`/`constructor` priority tier; 90 mixed/malformed tip accounts; regional mainnet Jito engines | `goalchain_oracle/dist/jitoBundle.js` (`waitForBundleConfirmation`, `calculateJitoTip`, `createTipInstruction`, `fetchTipAccounts`, `submitBundle`) | `Landed` with on-chain `err !== null` coerced to `Failed`; tip hard-capped at `MAX_JITO_TIP_LAMPORTS` (`1_000_000`); tip list validated & capped `<= 64`; mainnet/regional engines rejected |
| **T6** | **Mainnet URL Smuggling (Punycode / IPv6 / `wss://` / Unicode)** | 48 vectors: Cyrillic homoglyph `devn\u0435t.helius-rpc.com`, `xn--devnet--abc`, raw IPv4/IPv6 `[2606:4700::1]`, `wss://` mainnet (both default & opt-in), `\u200B`/`\u00AD`/`\u202E`/`\uFEFF`/CRLF/`\\@`/`@`, trailing FQDN dots, `%6d%61%69%6e%6e%65%74` | `@goalchain/sdk` (`validateDevnetRpcUrl`, `isMainnetEndpoint`) | 100% rejection with `DevnetGuardrailError`; 100% acceptance of legitimate devnet HTTPS/WSS and loopback controls |
| **T7** | **Rate-Limiter Quota Bypass & Map Memory Exhaustion** | 500 IPv6 `/64` lower-bit rotations (mixed case, brackets, `%eth0`), dual-stack IPv4-mapped IPv6, 2,000-key distributed flood against `maxEntries: 64`, `NaN`/throwing clocks | `goalchain_api/dist/security.js` (`createBoundedRateLimiter`, `normalizeRateLimitKey`) | 500 `/64` hosts collapse to `1` bucket (`10` allowed / `490` blocked); map size strictly `<= maxEntries` on every request; faulty clocks fail safe |
| **T8** | **`X-Forwarded-For` Spoofing & Ops Auth Bypass** | 50 forged `X-Forwarded-For` bursts (`trustProxy: false` and `trustProxy: true` left-hop injection), reverse-proxy forwarding headers on dev loopback, ambiguous/conflicting auth headers, `NODE_ENV=" Production\n"`, missing/short HMAC | `goalchain_api/dist/security.js` (`createBoundedRateLimiter.middleware`, `isAuthorizedOpsRequest`, `verifyHmacSha256Signature`) | 0 quota bypasses (HTTP 429 + `Retry-After`), 100% ops auth denial on spoofed/proxied/prod-unset requests, fail-closed HMAC |
| **T9** | **Prototype Pollution & Payload DoS** | JSON-parsed `__proto__`, `constructor`, `prototype` (top-level & nested), depth-15 nesting, 200-key floods, 10,000-char strings, cyclic JSON, hex/scientific amounts, path traversal IDs | `goalchain_api/dist/security.js` (`sanitizePlainObject`, `validateCoachChatPayload`, `validateWhitelistPayload`, `validateJupiterQuotePayload`, `canonicalJson`, `sanitizeRunId`) | `Object.prototype` untouched, zero forbidden own keys survive recursively, strict key/depth/string bounds, 100% invalid payload rejection |
| **T10** | **Outbound Webhook SSRF** | 39 vectors: AWS/GCP/Azure/Alibaba IMDS, RFC1918, CGNAT, TEST-NET, benchmarking, IPv4-mapped/compat/SIIT/NAT64/6to4/ULA/link-local IPv6, `file://`/`gopher://`, remote `http://`, embedded creds, Unicode invisibles, CRLF | `goalchain_api/dist/security.js` (`validateAlertWebhookUrl`) | 100% malicious SSRF URL rejection; valid HTTPS & loopback alert hooks pass |

---

## 4. Exact CLI Usage

### 4.1 Offline Chaos & Simulation Harness

```bash
# Standard human-readable summary
node scripts/goalchain_devnet_chaos_harness.mjs

# Strict CI mode (exits 0 on full pass, 1 on any failure/warning/external-net attempt)
node scripts/goalchain_devnet_chaos_harness.mjs --strict

# Machine-readable JSON report with custom seed and fuzz trial count
node scripts/goalchain_devnet_chaos_harness.mjs --strict --json --seed 20261222 --fuzz-trials 25
```

| Flag | Default | Description |
|---|---|---|
| `--strict` | `false` | Fails (`exit 1`) on any failed scenario, warning, or external network escape attempt |
| `--json` | `false` | Emits strictly valid JSON report to stdout (internal noisy logs suppressed during mocked fault runs) |
| `--seed <uint32>` | `20261222` | Deterministic seed for `mulberry32` PRNG and webapp `SimEngine` |
| `--fuzz-trials <n>` | `25` | Number of deterministic randomized fixture lifecycle trials (`1..500`) |
| `--root <path>` | repo root | Custom repository root directory |
| `--help` | — | Prints CLI usage and exits `0` |

### 4.2 Unified GoalChain CI Quality Gate

```bash
# Run all 7 gates (SDK, API, Oracle, Webapp, Devnet Hygiene, Devnet Audit --strict, Chaos Harness --strict)
node scripts/goalchain_ci_gate.mjs

# Emit structured JSON report
node scripts/goalchain_ci_gate.mjs --json

# Stop immediately on first failing gate
node scripts/goalchain_ci_gate.mjs --fail-fast

# Run a targeted subset of gates
node scripts/goalchain_ci_gate.mjs --only devnet-audit,devnet-chaos --json

# Force fresh webapp production build before running webapp tests/route-meta checks
node scripts/goalchain_ci_gate.mjs --build-webapp
```

| Flag | Default | Description |
|---|---|---|
| `--json` | `false` | Emits full structured JSON report (per-gate exit codes, parsed test metrics, duration, failure tails) |
| `--fail-fast` | `false` | Skips remaining gates after the first failing gate |
| `--only <csv>` | all 7 gates | Filter subset of gate IDs (`sdk,api,oracle,webapp,devnet-hygiene,devnet-audit,devnet-chaos`) |
| `--build-webapp` | `false` | Forces `cd goalchain_webapp && npm run build` prior to `npm test` (also triggered automatically if `dist/index.html` is absent) |
| `--seed <uint32>` | `20261222` | Forwards deterministic PRNG seed to `devnet-chaos` gate |
| `--verbose` | `false` | Includes stdout/stderr tails for passing gates in JSON output |
| `--root <path>` | repo root | Custom repository root directory |

### 4.3 Chaos Harness & CI Gate Automated Test Suite

```bash
node --test tests/test_goalchain_chaos_harness.mjs
```

---

## 5. Verification Results (Offline · Zero Spend)

All verification commands below were executed locally on branch `feat/agy-goalchain-devnet-sim-harness-20261222` with zero external RPC calls, zero spend, and zero secret reads.

### 5.1 Unified CI Quality Gate (`node scripts/goalchain_ci_gate.mjs`)

| # | Gate | Command | Status | Verified Counts |
|---|---|---|---|---|
| 1 | **SDK Suite** | `cd goalchain-sdk && npm test` | **PASS** | `15/15` unit tests passed |
| 2 | **API Suite** | `cd goalchain_api && npm test` | **PASS** | `9/9` unit/integration tests passed |
| 3 | **Oracle Suite** | `cd goalchain_oracle && npm test` | **PASS** | `11/11` lint + build + unit tests passed |
| 4 | **Webapp Suite** | `cd goalchain_webapp && npm test` | **PASS** | `7/7` unit tests · `33/33` wallet warmup · `170/170` route-meta · `i18n` OK |
| 5 | **Devnet Hygiene** | `node --test tests/test_goalchain_devnet_hygiene.mjs` | **PASS** | `9/9` hygiene tests passed |
| 6 | **Devnet Audit** | `node scripts/goalchain_devnet_audit.mjs --strict` | **PASS** | `0 block`, `1 warn` *(tracked P2 legacy UI warning in `TheNeuralWarsUniverse.tsx`)* |
| 7 | **Chaos Harness** | `node scripts/goalchain_devnet_chaos_harness.mjs --strict` | **PASS** | `14/14` chaos scenarios · `319` assertions · `0` external network calls · digest `00da763c2b207cf8` |
| — | **OVERALL** | `node scripts/goalchain_ci_gate.mjs` | **PASS** | **7/7 gates passed · 51/51 stack unit tests · 14/14 chaos scenarios** |

### 5.2 Chaos & CI Gate Test Suite (`node --test tests/test_goalchain_chaos_harness.mjs`)

- **12/12** `node:test` cases passing (0 failed), covering:
  - Offline fetch escape blocking & `globalThis.fetch` restoration
  - Deterministic PRNG / MockClock invariants & invalid-range rejections
  - Solana `u64::MAX` decimal parser limits & malformed/NaN rejection
  - `FixtureLedgerSimulator` contract state-transition guards + 5 corrupted-ledger negative tests proving `assertLedgerInvariants` catches base-unit leaks, vault mismatches, `u64` overflow, `NaN` telemetry, and over-claim
  - Full `runChaosHarness` byte-identical SHA-256 digest determinism across repeated runs & variance across distinct seeds
  - Negative sabotage regression proofs (sabotaged `verifyDevnetConnection`, `waitForBundleConfirmation`, `createBoundedRateLimiter`, and `validateAlertWebhookUrl` all fail the harness loudly)
  - Chaos CLI `--strict`, `--json`, `--seed`, `--help`, and exit code `1` on bad flags
  - CI Gate parsers, `--fail-fast` skipping, failing custom gate exit code `1`, corrupt JSON audit rejection, unknown `--only` selector failure, real isolated mainnet-RPC audit violation returning exit code `1`, and live `--only devnet-audit,devnet-chaos --json` pass
  - Policy-language hygiene scan verification on this document (`0` violations)

### 5.3 Honest Scope Note (Offline Simulation vs Live Devnet)

- This harness and CI gate are **strictly offline** by design: all RPC, Jito Block Engine, clock, and fixture ledger interactions are deterministic simulations or direct invocations of real SDK/API/Oracle/Webapp logic against mocked transports.
- Live Solana Devnet cluster liveness, RPC latency, and on-chain Anchor program deployment smoke checks remain separate operator steps (never invoked automatically by this offline gate).

---

## 6. Adversarial Peer Review & Hardening

**Verdict:** `PASS`  
**Gate Status:** `REVIEW: approved`  
**Scope:** Hardening pass across `scripts/goalchain_ci_gate.mjs`, `scripts/goalchain_devnet_chaos_harness.mjs`, and `tests/test_goalchain_chaos_harness.mjs` (branch `feat/agy-goalchain-devnet-sim-harness-20261222`, offline, devnet-only, zero spend, zero secret reads).

### 6.1 Findings Fixed

| # | Severity | Component | Vulnerability / False-Green Vector Found | Concrete Hardening Applied |
|---|---|---|---|---|
| **H1** | **P1** | `scripts/goalchain_ci_gate.mjs` | **False-green gate aggregation & parser loopholes:** `node-test` gates exiting `0` with `0` executed tests, missing summaries, cancelled tests, or multi-block runs masking an earlier failure could pass; `webapp-suite` matched raw `"i18n"` echoes (e.g. `> npm run check:i18n`) without verifying explicit `OK` markers or requiring warmup/route-meta/unit presence; `devnet-audit` / `devnet-chaos` accepted partial/non-integer JSON summaries or `0` scenarios; empty `gates: []` returned `PASS`. | Summed all `node:test` blocks (`total`/`pass`/`fail`/`cancelled`/`skipped`) and failed on `total <= 0`, `pass <= 0`, `fail > 0`, `cancelled > 0`, or missing summary; required explicit `check-i18n-keys: OK` / `OVERALL: PASS` / positive `route-meta` / unit checks for `webapp-suite`; enforced strict integer + 64-hex digest schemas and positive scenario/assertion counts with `0` warnings / `0` external calls on audit & chaos JSON; required `selectedGates.length > 0` for overall `PASS`. |
| **H2** | **P1** | `scripts/goalchain_ci_gate.mjs` | **Child environment leakage & timeout/signal blind spots:** Host RPC/key env vars (`SOLANA_RPC_URL`, `RPC_URL`, `MAINNET_RPC_URL`, `HELIUS_API_KEY`, `GOALCHAIN_OPS_API_KEY`, `JITO_BLOCK_ENGINE_URL`) could bleed into child suites; `ETIMEDOUT` and signal kills were not explicitly surfaced (`timedOut`/`signal`), and `--only` / `--seed` / `--root` accepted empty/malformed/overflow values. | Added `SCRUBBED_CHILD_ENV_KEYS` scrubbing + `SOLANA_CLUSTER=devnet` enforcement in `buildChildEnv()`; forwarded `--root` to `devnet-chaos`; validated `timeoutMs` (positive integer) and surfaced `timedOut` + `signal` failure details; rejected empty/flag-like `--only`, `--root`, and `> uint32::MAX` `--seed` with `RangeError` / exit `1`. |
| **H3** | **P1** | `scripts/goalchain_devnet_chaos_harness.mjs` | **Swallowed external network escapes & zero-assertion scenarios:** Standalone suites (`runFixtureLifecycleSimulation`, `runApiSecurityStressSuite`, `runAdversarialRpcFaultSuite`) did not fail a scenario if code under test caught/swallowed `OfflineNetworkEscapeError` or executed `0` assertions. | Wired `networkTracker` into `makeScenarioRunner()` across all 3 suites; failed any scenario with `scenarioAssertions === 0` or `networkTracker.externalCallsAttempted > extBefore`; enforced `totalScenarios > 0`, `passedScenarios === totalScenarios`, `totalAssertions > 0`, and `externalCallsBlocked === 0` in `runChaosHarness()`. |
| **H4** | **P1** | `scripts/goalchain_devnet_chaos_harness.mjs` | **Silent seed/fuzz coercion & `seed=0` collision:** `(Number(seed) >>> 0) || DEFAULT_SEED` silently turned `NaN`/`-1`/`> uint32::MAX` into valid runs and collapsed `seed=0` onto `1`/`DEFAULT_SEED`; `fuzzTrials: NaN` silently ran `0` trials; `nextBigInt` truncated ranges `> 2^64`; `createMockClock` accepted `NaN`/negative timestamps. | Added strict `normalizeSeed()` (`[0, 4_294_967_295]`, keeping `seed=0` distinct from `seed=1` and `DEFAULT_SEED`), `normalizeFuzzTrials()` (`[1, 500]`), safe-integer bounds in `nextInt()`, arbitrary-width bit accumulation in `nextBigInt()`, finite non-negative clock checks, and strict CLI parsing for `--seed`, `--fuzz-trials`, and `--root`. |
| **H5** | **P1** | `scripts/goalchain_devnet_chaos_harness.mjs` | **Ledger state-machine & `u64::MAX` overflow gaps:** `FixtureLedgerSimulator.placeBet()` checked user balance before `checked_add` pool overflow (preventing a `1n` bet from proving atomic `MathOverflow` on a saturated `u64::MAX` pool); `updateFixtureStatus()` lacked guards against post-settlement flips, illegal status reversals (`Cancelled -> Completed`, `Completed -> Upcoming/Live`), or setting a `winner` on non-`Completed` states; `snapshot()` used prototype-bearing objects; `assertLedgerInvariants()` did not reject mixed claims+refunds, unsettled outflows, missing winners, or negative telemetry. | Aligned `placeBet()` `MathOverflow` check order with Anchor `lib.rs` `checked_add`, added `InvalidUser`, `FixtureAlreadySettled`, `InvalidStatusTransition`, `UnexpectedWinnerForStatus`, and `cutoffBufferSeconds <= 86400` guards; switched `snapshot()` maps to `Object.create(null)`; tightened `assertLedgerInvariants()` for mutually exclusive outflows, unsettled-state outflows, completed-winner presence, and non-negative finite telemetry; added direct scenario assertions for premature dust sweep, post-settlement/post-cancel bets, exact `MAX_U64 + 1n` rollback, `MAX_U64 / 1n` telemetry, and `SimEngine` `FULLTIME` convergence. |
| **H6** | **P2** | `scripts/goalchain_devnet_chaos_harness.mjs` | **Adversarial coverage expansion (RPC/Jito/URL/API/SSRF):** Expanded negative vectors across Jito tip bounds (`0`, `-1`, `NaN`, `1.5`, malformed `selectTipAccount`, empty `submitBundle`), dynamic `spoofedVectorsBlocked` counting (`11` vectors), empty/non-string URL inputs (`45` HTTP + `8` WS = `53` malicious vectors), rate-limiter expired-bucket pruning / LRU eviction / invalid-option clamping / `X-RateLimit-*` headers / array XFF / missing `remoteAddress`, `resolveSafeChildPath` & `getAllowedCorsOrigins`, and alternate IPv4/IPv6/multicast/empty SSRF webhook payloads (`53/53` blocked). | Added all expanded negative & positive control assertions directly in Suites 2 and 3, raising deterministic chaos assertions from `319` to `375` (`+56`). |
| **H7** | **P2** | `tests/test_goalchain_chaos_harness.mjs` | **Regression lock-in for peer-review fixes:** Needed dedicated tests that fail loudly if any hardening guard regresses. | Added 4 dedicated peer-review hardening `node:test` cases (`12 -> 16` total tests), covering strict uint32/`seed=0`/`fuzzTrials` validation, `FixtureLedgerSimulator` state-transition & invariant failures, swallowed external `fetch` detection inside standalone RPC suite, and CI Gate false-green/timeout/CLI rejection paths. |

### 6.2 Post-Hardening Verification Counts (Offline · Zero Spend)

| Verification Command | Result | Exact Verified Counts |
|---|---|---|
| `node --test tests/test_goalchain_chaos_harness.mjs` | **PASS** | `16/16` passed · `0` failed · `0` cancelled · `0` skipped |
| `node scripts/goalchain_devnet_chaos_harness.mjs --strict --json` | **PASS** | `3/3` suites · `14/14` scenarios · `375` assertions (`130` fixture + `120` RPC/Jito + `125` API security) · `0` warnings · `0` external network calls (`15` mocked) · deterministic SHA-256 digest `c5d2009bda6434c1fa9eab7eea879218c5606b548ec707a198dbf0730bdd5b56` |
| `node scripts/goalchain_ci_gate.mjs` | **PASS** | `7/7` gates passed (`sdk` `15/15`, `api` `9/9`, `oracle` `11/11`, `webapp` `7/7` unit · `33` warmup · `170` route-meta · `i18n`, `devnet-hygiene` `9/9`, `devnet-audit` `0` block / `1` warn, `devnet-chaos` `14/14` · `375` assertions) · `51/51` stack unit tests · `0` audit blocks |
| `node scripts/goalchain_devnet_audit.mjs --strict` | **PASS** | `0` block · `1` warn *(tracked P2 legacy UI warning in `TheNeuralWarsUniverse.tsx`)* · `0` policy-language violations on this document |
