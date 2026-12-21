# GoalChain Play × GoalWorld — Security Audit, Devnet Hardening & 2027 Architecture Innovation RFC

**Document ID:** `RFC-GC-20261221`  
**Date:** 2026-12-21  
**Branch:** `feat/agy-goalchain-audit-innovation-20261221`  
**Sprint Target for Product Proposals:** `for Feb 8 2027 sprint` (architecture & devnet sandbox roadmap — no production deploy or merge to `main`)  
**Canonical Devnet Program ID:** `FbDhM4itBS2Cco7c7PbNvC98Fx7Y5HxqXS1JuXdNcBwg`  
**Scope Policy:** Strictly Solana Devnet / Localnet interactive gameplay sandbox. Zero investment opportunity, zero financial return, zero revenue-share, zero token-sale, and zero mainnet deployment scope. Strict brand separation between GoalWorld literary surfaces (`/book` and *The Neural Wars*) and GoalChain Play (`play.goalworld.fun`).

---

## 1. Executive Summary

During the 2026-12-21 engineering hardening pass across the GoalChain monorepo (`goalchain-sdk`, `goalchain_api`, `goalchain_oracle`, `goalchain_webapp`, and repository-level verification tooling), we executed a full-stack security, correctness, and devnet-hygiene audit. The audit uncovered **6 P0 security/network-guardrail blockers**, **7 P1 functional/correctness bugs**, and **4 P2 determinism, testability, and brand-boundary issues** across runtime TypeScript/React/Node services.

Every P0 and P1 issue — plus 3 of 4 P2 issues — has been fixed on `feat/agy-goalchain-audit-innovation-20261221` with automated regression coverage (`node:test` suites across all four packages plus an offline, secret-safe repository auditor `scripts/goalchain_devnet_audit.mjs`). One advisory P2 warning (`goalchain_webapp/src/ui/TheNeuralWarsUniverse.tsx:1125-1130`, legacy literary/mainnet copy entanglement) is intentionally tracked as a non-blocking `[WARN]` for clean architectural decoupling in the **Feb 8 2027 sprint** (see Proposal 2).

Building on this verified baseline, Section 4 presents **7 concrete 2027 Architecture & Innovation Proposals** designed to evolve GoalChain Play into a fast, provably fair, arcade-first Solana Devnet football-tactics sandbox while strengthening GoalWorld's multi-brand ecosystem without violating literary purity, zero-spend constraints, or security boundaries.

---

## 2. Hardened System Architecture (Post-Audit Baseline)

```mermaid
flowchart LR
    subgraph Literary["GoalWorld Literary Surface (Zero Crypto / Zero Wallet)"]
        BOOK["goalworld_site/src/pages/book.html (/book)"]
    end

    subgraph PlayClient["GoalChain Play Webapp (goalchain_webapp)"]
        UI["React + Vite SPA (Wallet-Free Routes via warmupPolicy.ts)"]
        SIM["Seeded SimEngine WebWorker (getReplayDigest)"]
        CLIENT["goalchainClient.ts + explorerLinks.ts (Devnet-only)"]
    end

    subgraph SharedSDK["@goalchain/sdk (Single Guardrail Seam)"]
        GUARD["networkGuard.ts (assertDevnetCluster, validateDevnetRpcUrl)"]
        ENV["goalchain_program_environment.ts (resolveGoalchainEnv)"]
        RETRY["utils/retry.ts (RequestTimeoutError, fetchWithTimeoutAndRetry)"]
        IDL["Bundled Anchor 0.30 IDL + PROGRAM_ID"]
    end

    subgraph Backend["goalchain_api (Hardened Express Service)"]
        SEC["security.ts (HMAC fail-closed, Ops Auth, SSRF & Path Guards)"]
        API["REST Routes (64kb cap, CORS allowlist, execFile)"]
    end

    subgraph Oracle["goalchain_oracle (Devnet Sandbox Daemon)"]
        OSVC["OracleService.ts + KmsWallet (SDK IDL Fallback)"]
        FEED["Chainlink / Drift / SportsApi (Devnet + 10s Timeout)"]
        CRANK["vault_crank.ts + contributor_epoch_hook.ts (execFileSync)"]
    end

    subgraph Chain["Solana Devnet / Localnet Only"]
        PROG["goalchain_program (Anchor 0.30, FbDhM4...NcBwg)"]
    end

    subgraph Audit["Offline CI Hygiene Gate"]
        AUD["scripts/goalchain_devnet_audit.mjs"]
    end

    UI --> SIM
    UI --> CLIENT
    CLIENT --> SharedSDK
    API --> SEC
    API --> SharedSDK
    OSVC --> SharedSDK
    FEED --> SharedSDK
    CRANK --> SharedSDK
    CLIENT --> PROG
    API --> PROG
    OSVC --> PROG
    AUD -. "Static + Config + Brand Boundary Checks" .-> Literary
    AUD -. "Devnet + Security + Test Checks" .-> SharedSDK
    AUD -. "Security + Route Checks" .-> Backend
    AUD -. "Devnet + IDL Checks" .-> Oracle
```

---

## 3. Verified Codebase Audit & Remediation Ledger (P0 / P1 / P2)

All findings below are grounded in real files inspected and remediated on branch `feat/agy-goalchain-audit-innovation-20261221`.

### 3.1 P0 — Critical Security & Devnet-Guardrail Blockers

| ID | Severity | File(s) & Symbol(s) | Real Vulnerability / Defect Found | Concrete Fix Implemented on Branch | Regression Test Evidence |
| --- | --- | --- | --- | --- | --- |
| **P0-01** | **P0** | `goalchain-sdk/src/goalchain_program_environment.ts`, `goalchain-sdk/src/networkGuard.ts`, `goalchain-sdk/src/index.ts` | `ClusterName` permitted `'mainnet'` and called `clusterApiUrl('mainnet-beta')`; env variables were frozen once at module load with no URL protocol, credential, or mainnet host validation. | Created `networkGuard.ts` (`assertDevnetCluster`, `validateDevnetRpcUrl`, `validateDevnetBlockEngineUrl`, `isMainnetEndpoint`, `validatePublicKey`, `buildDevnetExplorerUrl`, `DevnetGuardrailError`). Locked `ClusterName` to `'devnet' \| 'localnet'`, added dynamic `resolveGoalchainEnv()`, and rejected remote HTTP, embedded URL userinfo, and mainnet hosts/paths/queries. | `goalchain-sdk/tests/sdk.test.mjs` (11/11 passing) |
| **P0-02** | **P0** | `goalchain_oracle/src/vault_crank.ts`, `goalchain_oracle/src/jitoBundle.ts`, `goalchain_oracle/src/OracleService.ts`, `goalchain_oracle/src/scraper/providers/chainlink.ts`, `goalchain_oracle/src/scraper/providers/drift.ts`, `goalchain_oracle/src/initialize_mainnet.ts` | `vault_crank.ts` used `rpcUrl.includes("helius")` to classify mainnet (misclassifying `devnet.helius-rpc.com` and attempting live Jupiter v6 swaps); `jitoBundle.ts` exposed `BLOCK_ENGINE_URLS.mainnet` and regional mainnet endpoints; `chainlink.ts` and `drift.ts` defaulted to `https://api.mainnet-beta.solana.com` without fetch timeouts; `OracleService.ts` and `initialize_mainnet.ts` crashed offline when local Anchor `target/idl/` was missing. | Enforced `validateDevnetRpcUrl` and `validateDevnetBlockEngineUrl` across all Oracle entry points; removed mainnet Block Engine URLs and live mainnet swap branch from `vault_crank.ts` (replacing with validated devnet sandbox path + pure `computeVaultCrankSplit`); wired bundled `@goalchain/sdk` IDL fallback; added 10s `fetchWithTimeout` to Chainlink & Drift providers. | `goalchain_oracle/tests/oracle.test.mjs` (9/9 passing) |
| **P0-03** | **P0** | `goalchain_api/src/index.ts` (`GET /api/marketing/runs/:id/log`, `PUT/DELETE/POST /api/marketing/runs/:id*`), `goalchain_api/src/security.ts` | `req.params.id` was joined directly via `path.join(logsDir, \`${id}.log\`)`, exposing arbitrary path traversal reads outside `logsDir`. | Added `sanitizeRunId()` (`^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`, blocking `..`, `/`, `\`) and `resolveSafeChildPath()` (null-byte, absolute path, and resolved base-dir prefix boundary validation) on every `:id` marketing route. | `goalchain_api/tests/api.test.mjs` (unit + HTTP `400` traversal integration test) |
| **P0-04** | **P0** | `goalchain_api/src/index.ts` (`POST /api/ops/crank`, `POST /api/economy/health/alert`, mutating `/api/marketing/*`), `goalchain_api/src/security.ts` | State-mutating ops/marketing endpoints lacked auth; `POST /api/ops/crank` called shell `exec("npm run vault-crank")` with no timeout or concurrency lock; `sendEconomyHealthAlert()` sent raw `fetch()` to arbitrary URLs (cloud-metadata SSRF risk); API used wildcard `cors()` and unbounded JSON body parsing. | Added `requireOpsAuth` (`isAuthorizedOpsRequest` with constant-time `GOALCHAIN_OPS_API_KEY` check, fail-closed in `NODE_ENV=production`, loopback-only fallback in local dev); switched to `execFile("npm", ["run", "vault-crank"], { timeout: 120_000, maxBuffer: 512KB })` + `vaultCrankInFlight` `409` guard; added `validateAlertWebhookUrl()` blocking metadata hosts (`169.254.169.254`, `metadata.google.internal`, etc.) and remote HTTP; restricted CORS via `getAllowedCorsOrigins()` and capped `express.json({ limit: "64kb" })`. | `goalchain_api/tests/api.test.mjs` + `scripts/goalchain_devnet_audit.mjs` |
| **P0-05** | **P0** | `goalchain_api/src/index.ts` (`POST /api/zealy/webhook`), `goalchain_api/src/security.ts` | Two duplicate `app.post("/api/zealy/webhook")` routes existed: the first shadowed the second, failed OPEN when `ZEALY_WEBHOOK_SECRET` was unset, and used non-constant-time `!==`; the shadowed handler called `crypto.timingSafeEqual()` without length guard (crashing with `RangeError` 500 on malformed signatures) and failed OPEN (`whitelisted = true`) when `whitelist.json` was corrupt. | Consolidated into a single fail-closed webhook backed by `verifyHmacSha256Signature()` (64-hex format check + `safeEqualStrings`), strict Solana pubkey validation via `validatePublicKey()`, fail-closed `503` on unreadable allowlist, URL-encoded Discord role call with 8s timeout, and 1,000-entry rotation cap. | `goalchain_api/tests/api.test.mjs` (fail-closed unset secret `401`, short sig `401` not `500`, invalid pubkey `400`) |
| **P0-06** | **P0** | `goalchain_oracle/src/contributor_epoch_hook.ts` | Executed shell-interpolated `execSync(\`git log -n ${windowCommits} ...\`)` and ran `main()` unconditionally on module import. | Replaced with `execFileSync("git", ["log", "-n", String(safeWindow), "--numstat", "--format=@@@%ae"])` with clamped integer window (`1..5000`), extracted pure `parseGitScoreOutput()`, enforced `validateDevnetRpcUrl()`, and guarded execution behind `isDirectExecution` + exported `runContributorEpochHook()`. | `goalchain_oracle/tests/oracle.test.mjs` + `scripts/goalchain_devnet_audit.mjs` |

### 3.2 P1 — High-Impact Correctness & Runtime Reliability Bugs

| ID | Severity | File(s) & Symbol(s) | Real Bug Found | Concrete Fix Implemented on Branch | Regression Test Evidence |
| --- | --- | --- | --- | --- | --- |
| **P1-01** | **P1** | `goalchain_oracle/src/contributor_epoch_hook.ts:137` | Idempotency lookup invoked `(oracle.program.account as any).builderEpoch.fetch(builderEpochPda)`, whereas the Anchor 0.30 IDL defines account `BuilderContributorEpoch` (`program.account.builderContributorEpoch`). Because `builderEpoch` is `undefined`, `.fetch()` threw a `TypeError` silently swallowed by `catch`, breaking resume/skip logic for existing or finalized epochs. | Fixed to `(oracle.program.account as any).builderContributorEpoch.fetchNullable(builderEpochPda)`. | `goalchain_oracle/tests/oracle.test.mjs` (verifies IDL account handle & source regression) |
| **P1-02** | **P1** | `goalchain_api/src/index.ts:1570` (`GET /api/marketing/pipeline/health`) | Passed `{ timeout: 8 }` (milliseconds instead of seconds) to `execFileSync("python3", [pipelineHealthScript])`, killing the Python process after 8ms before interpreter boot. | Corrected to `{ timeout: 8000, maxBuffer: 256KB }` and hoisted `execFileSync` to top-level import. | `scripts/goalchain_devnet_audit.mjs` (`checkSecurityHygiene` sub-100ms timeout guard) |
| **P1-03** | **P1** | `goalchain-sdk/src/utils/retry.ts` | `isRetryableError()` ignored custom `retryableStatusCodes`; `fetchWithTimeout()` threw a plain `Error` (non-retryable) and leaked external `AbortSignal` listeners; wrapping `fetchWithTimeout()` inside `retryWithBackoff()` never retried HTTP 429/503 responses because `fetch()` resolves on HTTP error statuses; jitter `+ Math.random() * 1000` ignored small `baseDelayMs`. | Added typed `RequestTimeoutError` (`code = 'ETIMEDOUT'`, retryable), `RetryableHttpError`, `fetchWithTimeoutAndRetry()` (retries 408/429/5xx and returns final `Response` on exhaustion), proportional bounded jitter, and `finally` cleanup of `AbortSignal` listeners. Wired into `goalchain_api` Jupiter sandbox quote proxy. | `goalchain-sdk/tests/sdk.test.mjs` (4 retry/timeout tests) |
| **P1-04** | **P1** | `goalchain_webapp/src/lib/goalchainClient.ts:206-226` (`fetchFixtures`) | Read snake_case `live.score_a`, `live.score_b`, `live.is_ft`, `live.is_ht`, whereas Anchor 0.30 decodes `LiveMatchState` fields into camelCase (`scoreA`, `scoreB`, `isFt`, `isHt`), silently dropping on-chain scores and full-time state overrides. | Updated to defensive dual-read (`live.scoreA ?? live.score_a`, `live.scoreB ?? live.score_b`, `live.isFt ?? live.is_ft`, `live.isHt ?? live.is_ht`). | `goalchain_webapp/tests/webapp.test.mjs` |
| **P1-05** | **P1** | `goalchain_webapp/src/components/YieldCalculator.tsx` | Included `displayValues` inside the `useEffect` dependency array while animating via `requestAnimationFrame` → `setDisplayValues()`, creating an infinite re-trigger loop with uncanceled rAF handles on unmount. | Tracked interpolation state in `currentValuesRef = useRef<YieldResult \| null>(null)`, removed `displayValues` from deps, and added `cancelAnimationFrame(rafId)` cleanup. | `goalchain_webapp/tests/webapp.test.mjs` |
| **P1-06** | **P1** | `goalchain_webapp/src/lib/explorerLinks.ts` | `connection.rpcEndpoint.includes('devnet') ? 'devnet' : 'mainnet'` silently pointed custom devnet RPCs and localnet validators to Solana Mainnet Explorer. | Delegated both `explorerTxUrl()` and `explorerProgramUrl()` to `@goalchain/sdk`'s `buildDevnetExplorerUrl()`. | `goalchain_webapp/tests/webapp.test.mjs` + `goalchain-sdk/tests/sdk.test.mjs` |
| **P1-07** | **P1** | `goalchain_api/src/index.ts` (`/api/whitelist`, `/api/coach/chat`, `/api/solana/jupiter/quote`, `/api/noahai/commentary`), `goalchain_api/src/security.ts` | Missing Solana pubkey and type-confusion guards on public POST routes; missing timeouts on Gemini API calls; legacy Coach prompt referenced mainnet liquid-staking mechanics instead of the Devnet gameplay sandbox. | Added `validateWhitelistPayload`, `validateCoachChatPayload`, `validateJupiterQuotePayload`, 15s `fetchWithTimeout` on Gemini calls, and Devnet sandbox copy across Coach & NoahAI endpoints. | `goalchain_api/tests/api.test.mjs` |

### 3.3 P2 — Determinism, Hygiene, Test Infrastructure & Tracked Architectural Debt

| ID | Severity | File(s) & Symbol(s) | Issue Found | Status & Resolution |
| --- | --- | --- | --- | --- |
| **P2-01** | **P2** | `goalchain_oracle/src/priorityFees.ts`, `goalchain_oracle/src/scraper/providers/sportsApi.ts` | `accountKeys.sort()` mutated caller arrays in place; priority fee cache grew unbounded; Helius `response.ok` was unchecked; `sportsApi.ts` lacked request timeout and trusted unbounded `Retry-After`. | **Fixed.** Non-mutating `[...accountKeys].sort()`, bounded 256-entry TTL+FIFO cache, `response.ok` check, 10s `fetchWithTimeout`, and 60s `MAX_RETRY_AFTER_SECONDS` cap. |
| **P2-02** | **P2** | `goalchain_webapp/src/workers/sim-engine.ts`, `goalchain_webapp/src/workers/types.ts` | Match simulator seeded exclusively from `Date.now()`, consumed RNG inside wall-clock-throttled `generateCommentary()` (so UI commentary intervals mutated match outcomes), and `reset()` failed to restore initial rosters, tactics, or seed. | **Fixed.** Added optional 32-bit `config.seed`, deterministic commentary template selection by `event.id`, `getSeed()`, FNV-1a 32-bit `getReplayDigest()`, and full `reset()` restoration. |
| **P2-03** | **P2** | `goalchain-sdk/package.json`, `goalchain_api/package.json`, `goalchain_oracle/package.json`, `goalchain_webapp/package.json`, `scripts/goalchain_devnet_audit.mjs`, `tests/test_goalchain_devnet_hygiene.mjs` | Packages lacked runnable offline unit tests; `goalchain_api` bound TCP sockets on import and Oracle CLI scripts executed `main()` on import; no unified offline CI hygiene auditor existed for devnet/canonical-config/policy/brand checks. | **Fixed.** Added `require.main === module` and `isDirectExecution` guards, zero-dependency `node:test` suites across all 4 packages, and `scripts/goalchain_devnet_audit.mjs` (with 8 unit+live tests in `tests/test_goalchain_devnet_hygiene.mjs`). |
| **P2-04** | **P2 (Tracked)** | `goalchain_webapp/src/ui/TheNeuralWarsUniverse.tsx:1125-1130`, `goalchain_program/programs/goalchain_program/src/lib.rs` (4,080 LOC), `goalchain_api/src/index.ts` (1,734 LOC), `goalchain_api/dist/` tracking asymmetry | `TheNeuralWarsUniverse.tsx` mixes *The Neural Wars* literary canon with Solana Mainnet/tokenization copy (flagged `[WARN]` by `goalchain_devnet_audit.mjs`); Anchor program and Express API remain monolithic; `.gitignore` ignores `dist/` while legacy `goalchain_api/dist/index.js` remains tracked (creating drift against newly compiled `dist/security.js`). | **Tracked for Feb 8 2027 sprint.** Addressed systematically in Proposals 2, 3, and 4 below; `goalworld_site/src/pages/book.html` already passes brand-boundary audit with 0 blocks. |

---

## 4. 2027 Architecture & Innovation Proposals (GoalChain Play Devnet Sandbox × GoalWorld)

> **Guardrails for all 7 proposals:**
> - **Network:** Strictly Solana Devnet / Localnet sandbox. Zero mainnet deployment plans, zero investment opportunity, zero financial return, zero revenue-share, and zero token-sale language.
> - **Cost:** Zero-spend architecture (open-source tooling, Solana Devnet RPCs, local SQLite/JSONL, and deterministic offline fallbacks).
> - **Brand Boundary:** Strict separation between GoalWorld's literary launch (`/book`, *The Neural Wars*) and GoalChain Play (`play.goalworld.fun`). Zero crypto terms or wallet prompts ever leak onto `/book`.
> - **Delivery Discipline:** All product code ships only on feature branches tagged `for Feb 8 2027 sprint` behind October review gates.
> - **Metrics Honesty:** Where production telemetry does not yet exist, baseline metrics are explicitly marked `not verified (instrumentation prerequisite)`.

---

### Proposal 1: Verifiable Deterministic Matchday Engine & Devnet Replay Proof Ledger ("Proof-of-Matchday")

#### Problem & Opportunity
`SimEngine` (`goalchain_webapp/src/workers/sim-engine.ts`) now guarantees deterministic match replays and emits an FNV-1a 32-bit `getReplayDigest()`. However, the simulation currently lives exclusively inside `goalchain_webapp`, cannot be independently re-executed by `goalchain_oracle` or tournament verifiers, and uses a 32-bit non-cryptographic hash unsuitable for tamper-evident Devnet tournament leaderboards.

#### Target Architecture

```mermaid
flowchart LR
    subgraph Shared["packages/sim-core (Shared Pure TS)"]
        ENG["Deterministic SimEngine v2 (SplitMix32 + Fixed-Point Physics)"]
        MERKLE["Canonical SHA-256 Event Transcript + Replay Root"]
    end

    subgraph Client["GoalChain Play Browser (WebWorker)"]
        PRE["Pre-Match Lineup + Tactics Commitment"]
        RUN_C["Client Replay Execution (60fps UI)"]
    end

    subgraph Verifier["goalchain_oracle Match Verifier"]
        SEED["Devnet Slot-Hash + Fixture Seed Derivation"]
        RUN_S["Headless Node Re-Simulation"]
        CMP{"Digest Match?"}
    end

    subgraph Devnet["Solana Devnet (goalchain_program)"]
        PDA["PlayerMatchRecord / LiveMatchState PDA (32-byte replay_root)"]
    end

    PRE --> SEED
    SEED --> RUN_C
    SEED --> RUN_S
    ENG --> RUN_C
    ENG --> RUN_S
    RUN_C --> MERKLE
    RUN_S --> MERKLE
    MERKLE --> CMP
    CMP -- "Match (Verified)" --> PDA
    CMP -- "Mismatch (Dispute Log)" --> Verifier
```

#### Technical Feasibility
- **High (low risk, zero external cost).** `SimEngine` has zero DOM dependencies (verified by running directly under Node `v24` in `goalchain_webapp/tests/webapp.test.mjs`). Extracting it into an isomorphic workspace package (`@goalchain/sim-core`) lets browser WebWorkers and Node oracle verifiers execute identical bit-for-bit match logic.
- Upgrading from 32-bit FNV-1a to WebCrypto / `node:crypto` SHA-256 over canonical event arrays (`id:tick:type:team:playerId`) takes `<1ms` per 90-minute match simulation and fits cleanly into a `[u8; 32]` account field on Solana Devnet.

#### First PR Scope (`for Feb 8 2027 sprint`)
- Extract `goalchain_webapp/src/workers/sim-engine.ts` + `types.ts` into `packages/sim-core/` with cross-runtime SHA-256 `computeReplayRoot()` (keeping `getReplayDigest()` backward-compatible).
- Add a headless CLI verifier `goalchain_oracle/src/cli/commands/verify-replay.ts` that accepts `{ seed, homeTeam, awayTeam, tacticalEvents }` and outputs `{ finalScore, replayRoot, eventCount }`.
- Add cross-runtime parity tests asserting identical SHA-256 roots across 100 seeded matches in both Node and browser bundle builds.

#### Measurable KPIs
- **Determinism parity:** `100%` identical SHA-256 replay roots across Node CLI and browser WebWorker over 1,000 randomized seeds (Baseline: 32-bit FNV-1a verified in 1 unit test).
- **Verification throughput:** `>= 250` full 90-minute matches verified/second on a single CPU core (`<4ms`/match).
- **Dispute latency:** `< 2s` end-to-end replay verification for tournament ladder challenges (Baseline: not verified — feature does not exist yet).

---

### Proposal 2: Strict Brand-Boundary Architecture & One-Way Wallet-Free Bridge (`goalworld.fun` ↔ `play.goalworld.fun`)

#### Problem & Opportunity
`scripts/goalchain_devnet_audit.mjs` currently emits `[WARN] (brand-boundary)` on `goalchain_webapp/src/ui/TheNeuralWarsUniverse.tsx:1125-1130`, where *The Neural Wars* literary canon is entangled with legacy "Solana Mainnet" and IP tokenization copy. Meanwhile, `goalchain_webapp` still bundles literary reader and editorial components alongside Solana wallet routes, creating bundle bloat and brand confusion. By contrast, `goalworld_site/src/pages/book.html` passes strict brand-boundary checks with zero crypto leakage, and `goalchain_webapp/src/wallet/warmupPolicy.ts` proves that route-level wallet isolation works cleanly.

#### Target Architecture

```mermaid
flowchart TD
    subgraph LiteraryZone["Literary Zone: goalworld.fun (/book, /about, /press)"]
        B_HTML["Static Literary Pages (Zero Wallet, Zero Crypto Terms)"]
        B_WAIT["Reader Waitlist & Sample Chapters"]
    end

    subgraph BoundaryGate["Automated Brand-Boundary CI Gate"]
        AUD_B["goalchain_devnet_audit.mjs (Hard Block on Cross-Leak)"]
        WALL_G["warmupPolicy.ts (Zero Solana Chunk on Literary Routes)"]
    end

    subgraph PlayZone["Interactive Sandbox Zone: play.goalworld.fun (goalchain_webapp)"]
        ARCADE["GoalChain Play Arcade (Estadio, Club, Coleccion, Simulador)"]
        LEGACY["Archive Legacy Entangled View (TheNeuralWarsUniverse.tsx -> archive/)"]
        BRIDGE["One-Way Opt-In Lore Card (No Crypto Claims, External Link to /book)"]
    end

    B_HTML -. "NEVER links to wallet/staking/tokens" .-> PlayZone
    ARCADE --> BRIDGE
    BRIDGE -- "Clean Outbound HTTPS Link (No Wallet Params)" --> B_HTML
    AUD_B -. "Enforces 0 Crypto Terms" .-> LiteraryZone
    AUD_B -. "Enforces 0 Mainnet/Tokenized-IP Claims" .-> PlayZone
    WALL_G -. "Verifies 0 kB Solana JS on Non-Play Routes" .-> PlayZone
```

#### Technical Feasibility
- **Very High.** The enforcement machinery already exists in `scripts/goalchain_devnet_audit.mjs` (`checkBrandBoundaryHygiene`) and `goalchain_webapp/scripts/check-wallet-warmup.mjs` (33/33 checks passing).
- Following the repository's non-deletion rule, legacy entangled views (`TheNeuralWarsUniverse.tsx`) are archived with backup under `archive/` and replaced by a clean, non-transactional brand-safe info card linking readers outward to `goalworld.fun/book` without carrying any wallet query parameters or tokenization claims.

#### First PR Scope (`for Feb 8 2027 sprint`)
- Archive legacy mainnet/tokenization copy from `goalchain_webapp/src/ui/TheNeuralWarsUniverse.tsx` into `archive/legacy_ui/` and replace the active route copy with Devnet-only, brand-clean sandbox copy (or clean redirect notice to `goalworld.fun/book` with zero crypto wording).
- Promote the `TheNeuralWarsUniverse.tsx` audit check in `scripts/goalchain_devnet_audit.mjs` from `warn` to `block`, and extend `checkBrandBoundaryHygiene()` to scan all pages under `goalworld_site/src/pages/*.html`.
- Update `goalchain_webapp/scripts/check-route-meta.mjs` to assert zero forbidden mainnet/tokenization strings in built route HTML shells.

#### Measurable KPIs
- **Brand-boundary audit score:** `0 block, 0 warn` across all `goalworld_site` and `goalchain_webapp` surfaces (Baseline: `0 block, 1 warn` on 2026-12-21).
- **Literary route JS overhead:** `0 kB` of `@solana/*` or wallet-adapter bundles fetched on `/book` and wallet-free routes (Baseline: wallet-free policy verified on 6 routes via `check:wallet-warmup`).
- **Editorial review turnaround:** Zero brand-leak rejections during October `QUALITY_BAR` reviews (Baseline: not verified).

---

### Proposal 3: Modular Anchor Program Decomposition & 2-of-3 Devnet Oracle Quorum

#### Problem & Opportunity
`goalchain_program/programs/goalchain_program/src/lib.rs` has grown to **4,080 lines** in a single file containing 47 `pub fn` entry points (builder fund, fixtures, parimutuel sandbox pools, player stats, rentals, wagers, stamina potions, locker-room items, and legacy presale hooks). Simultaneously, `goalchain_oracle/src/OracleService.ts` operates as a single-key `oracle_authority` SPOF: if a single sports API provider returns corrupt scores or stalls, live Devnet match resolution either halts or writes bad state.

#### Target Architecture

```mermaid
flowchart LR
    subgraph Feeds["Multi-Source Free/Open Fixture Feeds"]
        F1["SportsApiProvider (football-data.org)"]
        F2["Secondary Open Feed (OpenLigaDB / Mirror)"]
        F3["Deterministic Devnet Fallback Sim"]
    end

    subgraph Quorum["Oracle Quorum Aggregator (goalchain_oracle)"]
        SIGN1["Attester Node A (KmsWallet)"]
        SIGN2["Attester Node B (KmsWallet)"]
        AGG["2-of-3 Quorum Consensus + Divergence Circuit Breaker"]
    end

    subgraph Program["Modular Anchor 0.30 Program (goalchain_program)"]
        MOD1["instructions/fixtures.rs + live_state.rs"]
        MOD2["instructions/players_stamina.rs"]
        MOD3["instructions/builder_epochs.rs"]
        MOD4["instructions/sandbox_markets.rs"]
        STATE["state/*.rs + errors.rs (Strict IDL Parity)"]
    end

    F1 --> SIGN1
    F2 --> SIGN2
    F3 --> AGG
    SIGN1 --> AGG
    SIGN2 --> AGG
    AGG -- "2-of-3 Signed Attestation (Devnet Only)" --> MOD1
    MOD1 --> STATE
    MOD2 --> STATE
    MOD3 --> STATE
    MOD4 --> STATE
```

#### Technical Feasibility
- **High.** Anchor 0.30 natively supports multi-file `instructions/` and `state/` modules without altering on-chain PDA seeds (`constants.rs`) or instruction discriminators — meaning zero breaking migration for existing Devnet accounts if instruction signatures stay preserved.
- `KmsWallet` (`goalchain_oracle/src/secureSigner.ts`) already decouples signing from raw disk keypairs; extending it to produce off-chain Ed25519 score attestations (`match_id | minute | score_a | score_b | is_ft | timestamp`) verified before `oracle_upsert_live_state` requires zero paid infrastructure.

#### First PR Scope (`for Feb 8 2027 sprint`)
- Refactor `goalchain_program/programs/goalchain_program/src/lib.rs` into domain modules (`instructions/{fixtures,players,builder_fund,markets,wagers}.rs` + `errors.rs`) while asserting byte-identical Anchor IDL instruction discriminators via a CI snapshot test.
- Implement `goalchain_oracle/src/quorum/attestation.ts` (Ed25519 attestation signing, 2-of-3 score consensus, and divergence circuit-breaker that halts on-chain writes when providers disagree).
- Add automated Anchor IDL account-name contract checks to `goalchain_oracle/tests/oracle.test.mjs` so mismatches like `builderEpoch` vs `builderContributorEpoch` (P1-01) fail in CI immediately.

#### Measurable KPIs
- **Maintainability:** Largest Rust source file in `goalchain_program/src/` reduced from `4,080 LOC` to `< 500 LOC` per module with `0` discriminator regressions.
- **Oracle fault tolerance:** `100%` rejection of single-provider spoofed or corrupt fixture scores in chaos unit tests (Baseline: 0% — single provider trusted directly).
- **IDL/consumer drift defects:** `0` runtime `undefined.fetch()` mismatches across SDK/API/Oracle (Baseline: 2 caught on this branch — `LiveMatchState` casing and `builderContributorEpoch`).

---

### Proposal 4: Modular API Gateway, Read-Through Devnet Indexer & Real-Time Matchday Fanout

#### Problem & Opportunity
`goalchain_api/src/index.ts` is a **1,734-line monolith** combining on-chain economy telemetry, Gemini AI Coach caching, Jupiter sandbox quote proxying, Hermes marketing pipeline triggers, NoahAI commentary, and Zealy webhooks. In addition, every connected browser client independently polls Devnet RPC endpoints (`fetchFixtures`), which causes rapid HTTP `429` rate-limiting during live matchdays on free Devnet RPC tiers. Also, `goalchain_api/dist/index.js` is tracked in git while `dist/` is gitignored, creating build-artifact drift (`dist/security.js` untracked).

#### Target Architecture

```mermaid
flowchart LR
    subgraph DevnetRPC["Solana Devnet RPC (1 Single Upstream Stream)"]
        WS_SUB["onProgramAccountChange + Polling Fallback"]
    end

    subgraph ModularAPI["Modular goalchain_api"]
        IDX["services/devnetIndexer.ts (SQLite + In-Memory TTL Cache)"]
        FAN["realtime/matchdayStream.ts (SSE / WebSocket Fanout)"]
        R_PLAY["routes/matchday.ts + routes/economy.ts"]
        R_AI["routes/coach.ts"]
        R_OPS["routes/ops.ts (requireOpsAuth + Rate Limiter)"]
        R_HOOK["routes/webhooks.ts (HMAC Fail-Closed)"]
    end

    subgraph Clients["Browser Clients (play.goalworld.fun)"]
        C1["Matchday Viewer 1..N"]
        C2["Ops Console (Loopback / API Key)"]
    end

    WS_SUB --> IDX
    IDX --> FAN
    IDX --> R_PLAY
    FAN -- "1-to-N Live Score Push (Zero Client RPC Load)" --> C1
    R_PLAY --> C1
    R_AI --> C1
    R_OPS --> C2
```

#### Technical Feasibility
- **High.** Node `v24` includes built-in SQLite (`node:sqlite`) and zero-dependency HTTP Server-Sent Events (SSE) over Express — requiring zero paid Redis/Kafka services.
- One single Devnet account-change subscription + bounded 15s fallback poll inside `devnetIndexer.ts` eliminates redundant `getProgramAccounts` bursts from browsers, cutting Devnet RPC consumption by an order of magnitude.

#### First PR Scope (`for Feb 8 2027 sprint`)
- Split `goalchain_api/src/index.ts` into `src/routes/{health,economy,matchday,coach,ops,webhooks}.ts`, `src/middleware/{opsAuth,rateLimit}.ts`, and `src/services/devnetIndexer.ts` (keeping `export const app` intact for `api.test.mjs`).
- Add `GET /api/matchday/stream` (SSE endpoint with 25s keepalive heartbeats, max connection cap, and graceful disconnect cleanup) backed by the cached Devnet `Fixture` + `LiveMatchState` snapshot.
- Resolve `goalchain_api/dist/` build hygiene by consistently building via `npm run build` in CI and documenting artifact boundaries (without deleting tracked files without explicit approval).

#### Measurable KPIs
- **Devnet RPC call reduction:** `>= 90%` reduction in upstream Devnet `getProgramAccounts` calls at 100 concurrent simulated viewers (from `~600 req/min` client polling to `<= 4 req/min` indexer refresh; Baseline: not verified under load).
- **Live score propagation p95:** `< 1.5s` from Devnet `LiveMatchState` slot confirmation to connected SSE browser clients.
- **API modularity:** `goalchain_api/src/index.ts` reduced from `1,734 LOC` to `< 180 LOC` bootstrap composition with `100%` route integration test coverage.

---

### Proposal 5: Gasless Ephemeral Session Keys & Arcade-First Devnet Sandbox Onboarding

#### Problem & Opportunity
Today, trying GoalChain Play's on-chain sandbox features (`feed_potion`, `equip_locker_room_item`, sandbox fixture predictions, `claim_daily_salary` play credits) requires installing a Solana browser wallet, switching it manually to Devnet, finding a Devnet SOL faucet, and signing a wallet popup for every single tactical click. That 5-minute setup kills first-session retention for football-strategy players.

#### Target Architecture

```mermaid
sequenceDiagram
    participant Player as Browser Player (No Wallet Needed)
    participant App as GoalChain Play Webapp
    participant Relayer as Devnet Sandbox Relayer (goalchain_api)
    participant Program as goalchain_program (Solana Devnet)

    Player->>App: Click "Play Matchday Now"
    App->>App: Generate Ephemeral Ed25519 Session Key (IndexedDB, 24h TTL)
    App->>Relayer: POST /api/sandbox/session (sessionPubkey, rate-limited)
    Relayer->>Relayer: Validate Devnet Cluster + Per-IP Quota (Zero Mainnet)
    Relayer->>Program: Create SessionGrant PDA (allowlist: gameplay ix only) + Fee Payer
    Program-->>Relayer: Confirmed Devnet Session PDA
    Relayer-->>App: Session Active + Starter Devnet Play Credits
    Player->>App: Apply Tactics / Use Stamina Potion / Lock Sandbox Pick
    App->>Program: Sign Silently with Ephemeral Session Key (Zero Popup)
    Program-->>App: Verified On-Chain State Update (Devnet)
    Note over Player,App: Optional later: Link Phantom/Solflare wallet to claim persistent profile
```

#### Technical Feasibility
- **Medium-High.** Anchor 0.30 natively supports delegate/session PDAs (`seeds = [b"session", manager, session_key]`) storing `{ authority, session_key, expires_at, allowed_actions_bitmap }`. Gameplay instructions (`feed_potion`, `equip_locker_room_item`, `place_bet` sandbox pick) accept either the manager wallet OR a valid non-expired `SessionGrant` PDA whose bitmap permits that specific action — while admin, config, and transfer-authority instructions strictly forbid session keys.
- Devnet SOL for fee sponsorship is free via Devnet faucets and strictly isolated by `networkGuard.ts` (`DevnetGuardrailError` blocks any non-devnet RPC).

#### First PR Scope (`for Feb 8 2027 sprint`)
- Add `SessionGrant` account struct and `create_sandbox_session` / `revoke_sandbox_session` Anchor instructions with explicit bitmask permissions and strict 24h max TTL (`<= 86_400s`), plus hostile Anchor tests verifying a session key CANNOT call `update_config`, `spend_builder_fund`, or expired actions.
- Implement `goalchain_webapp/src/wallet/ephemeralSession.ts` (WebCrypto Ed25519 key storage + clear "Devnet Sandbox Session — Zero Real Funds" HUD badge).
- Add rate-limited `POST /api/sandbox/session` endpoint in `goalchain_api` guarded by `assertDevnetCluster()` and sliding-window IP throttling.

#### Measurable KPIs
- **Time to first interactive matchday action:** `< 15 seconds` from landing on `play.goalworld.fun` (Baseline: not verified; current manual wallet + Devnet faucet flow typically takes 3–5 minutes).
- **Popup friction:** `0` wallet signing interruptions during a 5-action tactical matchday loop once a sandbox session is active.
- **Security invariant:** `100%` of hostile session-escalation tests (expired TTL, disallowed instruction bit, cross-manager PDA spoofing) fail closed on-chain.

---

### Proposal 6: Grounded Tactical Matchday Copilot (Deterministic Replay Analyzer + Optional LLM Layer)

#### Problem & Opportunity
Currently, `POST /api/noahai/commentary` (`goalchain_api/src/index.ts:1588-1607`) selects randomly from 4 hardcoded Spanish strings, and `POST /api/coach/chat` lacks structured access to the player's actual `SimEngine` match event timeline or on-chain `ParodyPlayer` stamina state. Meanwhile, relying purely on paid or rate-limited LLM APIs violates zero-spend resilience when API keys are unavailable.

#### Target Architecture

```mermaid
flowchart LR
    subgraph Telemetry["Matchday Context Input"]
        SIM_LOG["SimEngine Event Log + Replay Digest"]
        CHAIN_ST["Devnet ParodyPlayer Stamina + Synergy + Formation"]
    end

    subgraph Sanitizer["Input Guard & Schema Layer (goalchain_api)"]
        VAL["validateCoachPayload + Prompt-Injection Stripper"]
        RULES["Deterministic Tactical Rule Engine (Zero-Spend Core)"]
    end

    subgraph OptionalLLM["Optional Phrasing Layer (Bounded 15s Timeout)"]
        GEM["Gemini Flash Context Cache (If Key Configured)"]
    end

    subgraph Output["Typed Tactical Advice Response"]
        JSON_OUT["{ tacticalCall, staminaAlert, citedEvents[], mode: deterministic|llm }"]
    end

    SIM_LOG --> VAL
    CHAIN_ST --> VAL
    VAL --> RULES
    RULES -- "Structured Findings (Always Works Offline)" --> OptionalLLM
    RULES -- "Zero-Spend / Timeout Fallback" --> JSON_OUT
    OptionalLLM -- "Schema-Validated Concise EN/ES Copy" --> JSON_OUT
```

#### Technical Feasibility
- **Very High.** Because `SimEngine` emits typed `MatchEvent` logs (`goal`, `shot_on_target`, `save`, `yellow_card`, `tactical_shift`, stamina drain per tick), a pure TypeScript rule analyzer can compute real tactical diagnostics (e.g., flank weakness, stamina exhaustion < 30%, Home Advantage activation, optimal counter-formation) in `< 2ms` with **zero LLM spend**.
- When a Gemini API key is configured, the LLM only narrates the already-verified structured findings (eliminating hallucinated stats and enforcing strict brand separation from *The Neural Wars* literary characters).

#### First PR Scope (`for Feb 8 2027 sprint`)
- Build `goalchain_api/src/services/tacticalAnalyzer.ts` consuming `{ formation, players[], recentEvents[], replayDigest }` and returning deterministic, cited tactical recommendations in EN/ES.
- Upgrade `POST /api/noahai/commentary` and `POST /api/coach/chat` to compute deterministic findings first, optionally polish with Gemini via `fetchWithTimeout(..., { timeoutMs: 15000 })`, and fall back seamlessly to the deterministic engine with explicit `mode: "deterministic" | "llm"` transparency.
- Add unit tests verifying zero prompt-injection execution, strict schema conformance, and 100% offline fallback availability.

#### Measurable KPIs
- **Offline/zero-spend availability:** `100%` of tactical commentary and coach requests succeed with grounded match-event citations even with `GEMINI_API_KEY` unset (Baseline: `POST /api/coach/chat` currently returns fallback error without key; NoahAI returns random ungrounded templates).
- **Citation accuracy:** `100%` of referenced stamina values, minutes, and player IDs match the submitted `SimEngine` snapshot (verified by schema unit tests).
- **Latency p95:** `< 20ms` in deterministic mode; `< 1,800ms` with optional LLM narration (bounded by 15s timeout).

---

### Proposal 7: GoalWorld Cross-Ecosystem Read-Only Telemetry Bus & Automated PR Hygiene Gate

#### Problem & Opportunity
GoalWorld spans three distinct pillars — literary canon (*Fractured Code* / *The Neural Wars*), interactive Devnet sandbox (`GoalChain Play`), and AI audiovisual production (`hermes/` + cinema studio) — yet operational observability and release gates are fragmented across manual scripts. While `scripts/goalchain_devnet_audit.mjs` now validates 6 hygiene domains locally, it is not yet wired into a unified PR gate or a read-only telemetry feed for Hermes autonomous ops.

#### Target Architecture

```mermaid
flowchart LR
    subgraph Sources["Read-Only Telemetry Producers (Zero Signing Access)"]
        AUDIT["scripts/goalchain_devnet_audit.mjs (--json)"]
        ECON["goalchain_api /api/economy/health (Sandbox Sink/Emit Ratio)"]
        PLAY_MET["Webapp Build Budgets (i18n, route-meta, wallet-warmup, presskit)"]
    end

    subgraph Bus["Append-Only Signed JSONL Telemetry Bus (artifacts/telemetry/)"]
        SCHEMA["Versioned Event Envelope (v1: ts, source, domain, status, payload)"]
        REDACT["Secret-Path & PII Redaction Filter (isSecretPath)"]
    end

    subgraph Consumers["Consumers (Strict Least-Privilege)"]
        CI["GitHub Actions PR Gate (Blocks P0/Devnet/Brand Regressions)"]
        HERMES["Hermes Read-Only Observer (Honcho Memory Digest -> STATUS.md)"]
        OCT["October QUALITY_BAR Review Pack Generator"]
    end

    AUDIT --> REDACT
    ECON --> REDACT
    PLAY_MET --> REDACT
    REDACT --> SCHEMA
    SCHEMA --> CI
    SCHEMA --> HERMES
    SCHEMA --> OCT
```

#### Technical Feasibility
- **Very High.** All underlying checks already run offline in under 10 seconds total (`goalchain-sdk` 290ms, `goalchain_api` 360ms, `goalchain_oracle` 420ms, `goalchain_webapp` unit + i18n + wallet-warmup + route-meta + presskit ~2s, `goalchain_devnet_audit.mjs` 65ms).
- Enforcing strict secret-path exclusion (`isSecretPath` skipping `.env*`, `config.env`, `creds/`, `secrets/`, `auth.json`, `*.pem/*.key`) guarantees zero secret leakage into telemetry logs or Hermes summaries.

#### First PR Scope (`for Feb 8 2027 sprint`)
- Add `.github/workflows/goalchain-devnet-hygiene.yml` running every package check (`goalchain-sdk`, `goalchain_api`, `goalchain_oracle`, `goalchain_webapp`) plus `node scripts/goalchain_devnet_audit.mjs --strict --json` and `node --test tests/test_goalchain_devnet_hygiene.mjs` on every PR.
- Add `scripts/emit_goalchain_telemetry.mjs` producing a redacted, versioned JSONL health snapshot (test counts, audit block/warn counts, bundle weights, canonical config hash) into `artifacts/telemetry/goalchain_health.jsonl`.
- Wire a read-only Hermes summary adapter that formats `STATUS.md` evidence tables for October `QUALITY_BAR` sign-off without ever touching signing keys, deployment configs, or external communications.

#### Measurable KPIs
- **CI gate runtime:** `< 90 seconds` full cold-cache PR run across all 4 Node/TS packages + devnet hygiene auditor (Baseline: `< 8s` warm local execution).
- **Regression escape rate:** `0` mainnet RPC leaks, `0` unauthenticated ops routes, `0` brand-boundary leaks onto `/book`, and `0` stubbed package test scripts merged to protected branches.
- **Review pack readiness:** `100%` automated generation of `QUALITY_BAR` evidence summaries (commands, pass counts, bundle budgets) before October review.

---

## 5. 2027 Sequencing Roadmap (`for Feb 8 2027 sprint` → Q3 2027)

```mermaid
flowchart LR
    S1["Phase 1 (Feb 8 2027 Sprint): P2 Brand Decoupling + P7 CI Hygiene Gate"] --> S2["Phase 2 (Q1-Q2 2027): P1 Verifiable Match Engine + P4 Modular API/SSE Indexer"]
    S2 --> S3["Phase 3 (Q2 2027): P3 Modular Anchor Program + 2-of-3 Devnet Oracle Quorum"]
    S3 --> S4["Phase 4 (Q2-Q3 2027): P5 Gasless Devnet Session Keys + P6 Grounded Tactical Copilot"]
```

| Priority | Proposal | Primary Repo Surface | Risk Reduction / Impact | Dependency |
| --- | --- | --- | --- | --- |
| **1** | **Proposal 2** — Brand-Boundary Decoupling | `goalchain_webapp`, `goalworld_site`, `scripts/` | Eliminates final `[WARN]`, protects *The Neural Wars* book launch | None (ready immediately) |
| **2** | **Proposal 7** — CI Hygiene Gate & Telemetry Bus | `.github/workflows/`, `scripts/`, `hermes/` | Locks in all P0/P1/P2 fixes permanently on every PR | None (ready immediately) |
| **3** | **Proposal 1** — Verifiable Matchday Replay Ledger | `packages/sim-core`, `goalchain_webapp`, `goalchain_oracle` | Provable fairness for Devnet tournaments & replays | Builds on `SimEngine` seed fix |
| **4** | **Proposal 4** — Modular API + SSE Devnet Indexer | `goalchain_api` | Eliminates 1,734-LOC monolith & Devnet 429 RPC throttling | Builds on `security.ts` |
| **5** | **Proposal 3** — Modular Anchor + 2-of-3 Oracle Quorum | `goalchain_program`, `goalchain_oracle` | Eliminates 4,080-LOC Rust monolith & single-oracle SPOF | Builds on `KmsWallet` + IDL checks |
| **6** | **Proposal 5** — Gasless Devnet Session Keys | `goalchain_program`, `goalchain_webapp`, `goalchain_api` | Cuts onboarding friction to `<15s` arcade play | Requires Proposal 3 modular Anchor |
| **7** | **Proposal 6** — Grounded Tactical Matchday Copilot | `goalchain_api`, `goalchain_webapp` | Zero-spend real tactical coaching grounded in match logs | Requires Proposal 1 + Proposal 4 |

---

## 6. Verification & Compliance Sign-Off Checklist

- [x] Strictly Solana Devnet / Localnet sandbox enforced at SDK, API, Oracle, and Webapp layers (`DevnetGuardrailError`).
- [x] Zero investment opportunity, zero financial return, zero revenue-share, and zero token-sale language (verified by `scripts/goalchain_devnet_audit.mjs` policy scanner against this exact RFC).
- [x] Zero marketplace brand names and zero crypto/wallet leakage onto GoalWorld literary `/book` pages.
- [x] Zero secrets accessed or logged (`.env*`, `config.env`, `creds/`, `secrets/`, `auth.json`, `*.pem/*.key` excluded via `isSecretPath`).
- [x] Zero production deploys, zero merges to `main`, zero external sends, and zero paid infrastructure dependencies.
- [ ] October `QUALITY_BAR` review gate (`REVIEW: pending` on branch `feat/agy-goalchain-audit-innovation-20261221`).
