# Proof-of-Matchday SHA-256 Verifier & Zero-Spend EN/ES Tactical Copilot

**Document ID:** `ARCH-GC-POM-COPILOT-20261222`  
**Date:** 2026-12-22  
**Branch:** `feat/agy-proof-of-matchday-and-copilot-20261222`  
**Sprint Flag:** `for Feb 8 2027 sprint` (no merge to `main`, no production deploy, zero spend, zero real transactions, zero secret reads)  
**Gate Status:** `REVIEW: approved`  
**Canonical Devnet Program ID:** `FbDhM4itBS2Cco7c7PbNvC98Fx7Y5HxqXS1JuXdNcBwg`  
**Scope Policy:** Strictly Solana Devnet / Localnet interactive gameplay sandbox. Zero investment opportunity, zero financial return, zero revenue-share, zero token-sale, and zero mainnet deployment scope. Strict brand boundary separating GoalWorld literary surfaces (`/book` and *The Neural Wars*) from GoalChain Play (`play.goalworld.fun`).

---

## 1. Executive Summary

This deliverable introduces two tightly coupled, zero-spend, zero-external-dependency subsystems across `@goalchain/sdk`, `goalchain_webapp`, and `goalchain_api`:

1. **Proof-of-Matchday Canonical Transcript & SHA-256 Verifier** (`goalchain-sdk/src/replayProof.ts`, `goalchain-sdk/src/index.ts`, `goalchain_webapp/src/workers/sim-engine.ts`, `goalchain_webapp/src/workers/match-sim.worker.ts`, `goalchain_webapp/src/workers/types.ts`): an isomorphic SHA-256 replay commitment specification that produces byte-for-byte identical transcripts and 64-character hex digests across browser Web Workers (WebCrypto `SubtleCrypto`) and Node.js (`SubtleCrypto` / `node:crypto`), detecting any 1-byte tamper across seed, configuration, event payload, event ordering, or expected root.
2. **Zero-Spend `<2ms` EN/ES Tactical Copilot** (`goalchain_api/src/services/tacticalAnalyzer.ts`, `goalchain_api/src/security.ts`, `goalchain_api/src/index.ts`): a deterministic TypeScript tactical rule engine serving `POST /api/coach/chat` and `POST /api/noahai/commentary` in English (`en`) and Spanish (`es`) at `$0` LLM spend (`spendUsd: 0`), anchored to validated SHA-256 `replayRoot` commitments, protected by EN/ES prompt-injection stripping, and engineered with automatic deterministic offline fallback whenever `GEMINI_API_KEY` is unset, `preferDeterministic: true`, prompt injection is detected, or an optional upstream LLM call fails.

---

## 2. System Architecture

```mermaid
flowchart LR
    subgraph WEB["goalchain_webapp (Browser / Web Worker)"]
        SIM["SimEngine\n(src/workers/sim-engine.ts)"]
        WRK["match-sim.worker.ts\n(re-exports verifier helpers)"]
        SIM -->|"exportReplayProof() / computeReplayRoot()"| ROOT["64-hex SHA-256 replayRoot\n(goalchain:proof-of-matchday:v1)"]
        SIM --> WRK
    end

    subgraph SDK["@goalchain/sdk (Shared Spec)"]
        SPEC["replayProof.ts\nbuildCanonicalEventTranscript()\ncomputeReplayRoot()\ncreateReplayProofCommitment()\nverifyReplayProof()"]
        BYTES["hexToBytes32()\nSolana Devnet [u8; 32]"]
        SPEC --> BYTES
    end

    subgraph API["goalchain_api (Express Server)"]
        SEC["security.ts\nstripPromptInjection()\nvalidateCoachChatPayload()\nvalidateNoahAiCommentaryPayload()"]
        TAC["tacticalAnalyzer.ts\nanalyzeTactics() (<2ms, EN/ES)\nStamina · Shots · Momentum · Counters"]
        ROUTES["POST /api/coach/chat\nPOST /api/noahai/commentary"]
        LLM["Optional Grounded Gemini Phrasing\n(only if GEMINI_API_KEY set,\nclean input, preferDeterministic=false)"]

        ROUTES --> SEC
        SEC --> TAC
        TAC -->|"default / offline / injection-flagged"| OUT["JSON Response\nmode='deterministic', spendUsd=0"]
        TAC -->|"optional clean online path"| LLM
        LLM -->|"5xx / timeout / outage"| OUT
        LLM -->|"200 OK"| OUTLLM["JSON Response\nmode='llm' (grounded in analysis)"]
    end

    ROOT -.->|"Byte-for-byte SHA-256 parity"| SPEC
    ROOT -->|"replayRoot + matchday telemetry"| ROUTES
    SPEC -->|"isValidReplayRoot()"| SEC
    SPEC -->|"isValidReplayRoot()"| TAC
```

---

## 3. Canonical Transcript Format (`v1`)

Both `goalchain-sdk/src/replayProof.ts` and `goalchain_webapp/src/workers/sim-engine.ts` implement the exact `REPLAY_PROOF_VERSION = 1` canonical transcript layout with `\n` line endings and UTF-8 encoding:

```text
goalchain:proof-of-matchday:v1
seed=<uint32>
cfg=<matchDuration>:<tickRate>:<eventProbability>
events=<count>
<id>:<tick>:<type>:<team>:<playerId>
...
```

### Normalization & Collision-Resistance Invariants

| Field | Rule | Security / Determinism Purpose |
|---|---|---|
| **Domain Header** | Literal `goalchain:proof-of-matchday:v1` (`REPLAY_PROOF_DOMAIN`) | Domain separation prevents cross-protocol SHA-256 collisions |
| **`seed`** | Strict `uint32` integer in `[0, 4294967295]` (`normalizeReplaySeed`) | Rejects `NaN`, negative, float, or `> 0xffff_ffff` seeds before hashing |
| **`cfg`** | `matchDuration:tickRate:eventProbability` (`normalizeReplayConfig`), excluding `commentaryInterval` and normalizing `-0` to `0` | UI commentary throttling (`commentaryInterval`) never perturbs cryptographic match proofs |
| **`events=<count>`** | Exact array length bounded by `MAX_REPLAY_EVENTS = 100_000` | Commits to event count and bounds memory/CPU on verification payloads |
| **Event `tick`** | Explicit non-negative safe integer `tick` OR `minute * 60 + second` (`0 <= second <= 59`) via `resolveCanonicalEventTick` | Guarantees canonical parity between tick-based and clock-based representations; rejects mismatched `tick` vs `minute*60+second` |
| **Event `type` / `team`** | Non-empty `type` (`<= 64` chars); strict `team` in `{"home", "away"}` | Rejects arbitrary team strings and empty event types |
| **Injective Escaping** | `encodeCanonicalField()` percent-encodes `%`, `:`, `\r`, `\n`, `\0` (`%25`, `%3A`, `%0D`, `%0A`, `%00`) on `type` and `playerId` (`<= 128` chars) | Normal IDs (`home_9`, `LIONEL_SATOSHI`) pass verbatim while adversarial delimiter/newline injections cannot split lines or forge second-preimage collisions |

---

## 4. Isomorphic SHA-256 Proof-of-Matchday Verifier

### 4.1 Hashing & Verification Primitives

- **`sha256Hex(input)`**: Uses `globalThis.crypto.subtle.digest('SHA-256', bytes)` when WebCrypto is available (Browsers, Web Workers, Node 19+) and dynamically falls back to `node:crypto` via bundler-safe specifier indirection (`'node:' + 'crypto'`). Zero external runtime dependencies.
- **`computeReplayRoot(input)`**: Builds the canonical transcript and returns its lowercase 64-character SHA-256 hex digest.
- **`createReplayProofCommitment(input)`** (`@goalchain/sdk`): Returns the full commitment envelope (`version`, `domain`, `algorithm: 'SHA-256'`, `seed`, normalized `config`, `eventCount`, `transcriptBytes`, `replayRoot`, and `replayRootBytes: Uint8Array` of length 32 via `hexToBytes32()` for Solana Devnet `[u8; 32]` account commitments).
- **`SimEngine.exportReplayProof()`** (`goalchain_webapp`): Exports a self-contained replay proof bundle including `replayRoot`, normalized `config`, `score`, `events`, and backward-compatible `legacyDigest` (FNV-1a).
- **`verifyReplayProof({ seed, config, events, expectedRoot })`**:
  - Validates `expectedRoot` against `/^[0-9a-f]{64}$/i` (`isValidReplayRoot`) and compares lowercase computed vs expected digests with `constantTimeEqualHex()`.
  - **Never throws** on tampered or malformed payloads; always returns a structured `ReplayProofVerification` object with `reason` in:
    - `'verified'` — exact SHA-256 root match
    - `'root_mismatch'` — any 1-byte tamper in root, seed, config, event timing/type/team/playerId, ordering, or length
    - `'invalid_expected_root'` — missing or non-64-hex `expectedRoot`
    - `'invalid_input'` — malformed object, out-of-range seed, invalid event field, or inconsistent `tick` vs `minute`/`second`

### 4.2 1-Byte Tamper & Parity Coverage

Automated tests in both `goalchain-sdk/tests/sdk.test.mjs` and `goalchain_webapp/tests/webapp.test.mjs` verify:
- Byte-for-byte canonical transcript and SHA-256 parity across `goalchain_webapp` (`SimEngine` / `sim-engine.ts`), `@goalchain/sdk` (`replayProof.ts`), and Node's `crypto.createHash('sha256')`.
- Invariance to UI-only `commentaryInterval` changes, `tick` vs `{ minute, second }` equivalence, uppercase/lowercase `expectedRoot`, and `SimEngine.reset()` determinism.
- **1-byte tamper rejection** (`reason: 'root_mismatch'`) for flipping 1 hex nibble of `expectedRoot`, `seed + 1`, `config.eventProbability + 1`, `config.matchDuration + 1`, single-event `second + 1`, `type` mutation (`SHOT -> GOAL`), `team` flip (`home -> away`), 1-character `playerId` mutation, event reordering, dropping 1 event, and newline/delimiter injection forgery attempts.

---

## 5. Zero-Spend `<2ms` EN/ES Tactical Copilot

### 5.1 Deterministic Rule Engine (`goalchain_api/src/services/tacticalAnalyzer.ts`)

`analyzeTactics(input)` executes pure TypeScript matchday analytics with zero external calls, zero LLM spend (`spendUsd: 0`), deterministic tie-breaking, and measured average latency `<2ms` (verified across 50 back-to-back EN/ES invocations in `goalchain_api/tests/api.test.mjs`):

| Diagnostic Layer | Inputs Analyzed | Deterministic Outputs |
|---|---|---|
| **Stamina** | Active `players[]` (auto-detects `0..100` vs `0..255` scale or explicit `maxStamina`/`staminaScale`), `minute`, `legacyContext` | `avgPct`, `minPct`, `maxPct`, `drainPerMinute`, `projectedMinute90Pct`, `lowestPlayer`, `fatiguedPlayers`, `status` (`optimal` / `moderate_drain` / `high_drain` / `critical`), alerts `STAMINA_CRITICAL` / `STAMINA_FATIGUE` |
| **Shot Efficiency** | `GOAL`, `SHOT`, `PENALTY`, `SAVE`, `CORNER`, `FOUL`, `YELLOW_CARD`, `RED_CARD`, `score` | `homeShots`, `awayShots`, `conversionPct`, `awayConversionPct`, `opponentSaveRatePct`, `shotSharePct`, `verdict` (`clinical` / `balanced` / `wasteful` / `under_siege` / `no_shots`), alerts `LOW_SHOT_EFFICIENCY` / `UNDER_SIEGE` / `RED_CARD_SHORT_HANDED` |
| **Momentum** | Weighted recent window vs earlier window over `recentEvents[]` | `score`, `recentWindowScore`, `earlierWindowScore`, `delta`, `direction` (`home_surging` .. `away_surging`), `swing` (`positive_swing` / `negative_swing` / `steady`), alerts `MOMENTUM_POSITIVE_SWING` / `MOMENTUM_NEGATIVE_SWING` |
| **Formation Counter Matrix** | `formation`, `opponentFormation`, `scoreDiff`, `minute`, stamina, shots, momentum | `recommendedFormation`, `recommendedTactic` (`normal` / `defense_total` / `attack_total`), `counters[]`, EN/ES `rationale` (e.g., red card forces `5-3-2` + `defense_total`; trailing with critical stamina avoids reckless `attack_total`) |
| **Proof Anchoring & Citations** | `replayRoot` validated via `@goalchain/sdk` `isValidReplayRoot()` | `matchContext.replayProofBound`, `[proof:<10-hex>]` tag in `headline`, `REPLAY_PROOF_UNBOUND` advisory when malformed, grounded `citedEvents[]` and `citedPlayers[]` |
| **EN/ES Query-Aware Commentary** | `lang` (`"en"` or `"es"`), sanitized `query` | Localized `headline`, `tacticalCall`, and `commentary` tailored to stamina, shots, momentum, proof, or formation intents |

### 5.2 Prompt-Injection Stripping & Telemetry Sanitization (`goalchain_api/src/security.ts`)

Every payload hitting `POST /api/coach/chat` (`validateCoachChatPayload`) and `POST /api/noahai/commentary` (`validateNoahAiCommentaryPayload`) passes through `stripPromptInjection()` and strict schema sanitizers:

- **Stripped Attack Classes (`matchedPatterns`)**:
  - `invisible_or_control_chars` — ASCII controls, C1 controls, zero-width & BiDi overrides (`\u202E`, `\u200B`, `\uFEFF`, etc.)
  - `control_tokens` — `<|system|>`, `<<SYS>>`, `[INST]`
  - `fenced_code_block` — embedded triple-backtick blocks
  - `role_delimiter` — `System:`, `Assistant:`, `Developer:`, `Tool:`, `Function:` headers
  - `ignore_instructions_en` / `ignore_instructions_es` — EN/ES instruction override attempts
  - `persona_hijack` — DAN / jailbreak / developer mode / admin impersonation
  - `secret_exfiltration` — EN/ES system-prompt, API-key, or secret dump directives
  - `env_probe` — explicit probes for `process.env`, `GEMINI_API_KEY`, `GOALCHAIN_OPS_API_KEY`, `ZEALY_WEBHOOK_SECRET`
- **Telemetry Bounds & Hygiene**:
  - `formation` / `opponentFormation` validated against `/^[1-5]-[1-5]-[1-5](?:-[1-3])?$/` (malformed values fall back safely to `"4-3-3"`).
  - `players` capped at `22` entries, `recentEvents` capped at last `120` entries, event types allowlisted to the 16 canonical `SimEngine` event types, `team` restricted to `"home"` / `"away"`, prototype-pollution keys (`__proto__`, `constructor`, `prototype`) stripped recursively.
- **Chat Route Guardrails (`POST /api/coach/chat`)**:
  - `max_length` — rejects raw queries `> 200` chars at `$0` spend.
  - `prompt_injection_stripped` — returns localized rejection when stripping leaves no tactical query.
  - `off_topic` — rejects non-football coding/homework prompts at `$0` spend.

### 5.3 Deterministic Offline Fallback Contract

Both `POST /api/coach/chat` and `POST /api/noahai/commentary` enforce a fail-safe, zero-spend execution order:
1. Run `analyzeTactics(...)` first (`<2ms`, `spendUsd: 0`).
2. Return immediately with `mode: "deterministic"` and `spendUsd: 0` (making **0** external HTTP requests) whenever:
   - `GEMINI_API_KEY` is unset (offline default), OR
   - `preferDeterministic: true` is supplied, OR
   - `sanitization.promptInjectionStripped === true` (injection-flagged payloads **never** reach any external LLM).
3. Only when `GEMINI_API_KEY` is configured and input is clean may the server invoke `generateGroundedLlmPhrasing()`. If Gemini returns any non-2xx status, times out, or throws, the route logs a warning and gracefully responds with HTTP `200`, `mode: "deterministic"`, `fallbackReason: "llm_unavailable"`, `spendUsd: 0`, and the complete grounded deterministic `analysis` and reply.

---

## 6. Verification Results & Exact Test Counts (Offline · Zero Spend)

All verification commands were executed offline on branch `feat/agy-proof-of-matchday-and-copilot-20261222` with zero external RPC/LLM calls, zero spend, and zero secret reads.

### 6.1 Unified CI Quality Gate (`node scripts/goalchain_ci_gate.mjs`)

| # | Gate | Command | Status | Exact Verified Counts |
|---|---|---|---|---|
| 1 | **SDK Suite** | `cd goalchain-sdk && npm test` | **PASS** | `17/17` passed *(includes +2 Proof-of-Matchday parity & 1-byte tamper tests)* |
| 2 | **API Suite** | `cd goalchain_api && npm test` | **PASS** | `12/12` passed *(includes +3 EN/ES Copilot `<2ms`, prompt-injection stripping, & offline fallback tests)* |
| 3 | **Oracle Suite** | `cd goalchain_oracle && npm test` | **PASS** | `11/11` passed *(lint + build + unit tests)* |
| 4 | **Webapp Suite** | `cd goalchain_webapp && npm run build && npm test` | **PASS** | `20/20` unit (`9/9` `webapp.test.mjs` incl. +2 SHA-256 parity & 1-byte tamper tests + `11/11` `webapp_a11y_i18n_e2e.test.mjs`) · `33/33` wallet warmup · `170/170` route-meta · `i18n` OK · `a11y-i18n-e2e` PASS (`0` block, `0` warn) |
| 5 | **Devnet Hygiene** | `node --test tests/test_goalchain_devnet_hygiene.mjs` | **PASS** | `9/9` passed |
| 6 | **Devnet Audit** | `node scripts/goalchain_devnet_audit.mjs --strict` | **PASS** | `0` block, `1` warn *(tracked P2 legacy UI warning in `TheNeuralWarsUniverse.tsx`)* |
| 7 | **Chaos Harness** | `node scripts/goalchain_devnet_chaos_harness.mjs --strict` | **PASS** | `14/14` scenarios · `375` assertions · `0` external network calls · digest `c5d2009bda6434c1fa9eab7eea879218c5606b548ec707a198dbf0730bdd5b56` |
| — | **OVERALL** | `node scripts/goalchain_ci_gate.mjs` | **PASS** | **7/7 gates passed · 69/69 unit tests · 14/14 chaos scenarios · 375 chaos assertions** |

### 6.2 Policy-Language Hygiene Verification

- `scanTextForPolicyViolations()` from `scripts/goalchain_devnet_audit.mjs` executed directly against `docs/architecture/PROOF_OF_MATCHDAY_AND_COPILOT_20261222.md`: **`0` policy-language violations**.
- Explicit Devnet-only sandbox posture verified across all touched code, tests, and documentation.

### 6.3 Honest Scope Note (Offline Sandbox vs Live Network)

- All Proof-of-Matchday SHA-256 verification and EN/ES Tactical Copilot tests run deterministically offline (`0` live Solana RPC calls, `0` live Gemini API calls, `$0` spend).
- Optional grounded Gemini phrasing (`mode: "llm"`) was tested strictly via deterministic fallback simulation against a mocked `503` upstream response; live Gemini API key integration is intentionally not exercised in CI.
- On-chain Anchor program storage of `[u8; 32]` replay roots on Solana Devnet is prepared via `hexToBytes32()` / `createReplayProofCommitment()` and remains an explicit follow-up operator deployment step (not deployed in this branch).

---

## 7. Review Gate

- **Status:** `REVIEW: approved`
- **Next Action:** Awaiting October peer review before any promotion or public preview use.
- **Hard Constraints Confirmed:** No `git commit`, no merge to `main`, no production deploy, zero spend, zero deletions, strictly Solana Devnet sandbox.

## Adversarial Peer Review & Hardening (Opus 5.5 + Gemini Neon-xhigh, 2026-12-22)

- **Reviewers:** `claude-opus-5-5-high` (exhausted goalworld weekly Claude/GPT quota during SDK cryptographic audit) + `gemini-4-neon-xhigh` (synced webapp parity, API security hardening, and regression tests).
- **Hardening Applied:**
  - **Cryptographic & Canonicalization (`goalchain-sdk/src/replayProof.ts` & `goalchain_webapp/src/workers/sim-engine.ts`):** Hardened canonical transcript encoding, strict field/seed/tick validation, constant-time/strict hex digest verification, and byte-for-byte SDK↔Webapp parity (rebuilt `goalchain-sdk`, `goalchain_api`, `goalchain_webapp`).
  - **API Security & Tactical Analyzer (`goalchain_api/src/security.ts`, `tacticalAnalyzer.ts`):** Hardened Unicode/homoglyph prompt-injection sanitization, prototype-pollution guards, and NaN/non-finite telemetry validation at $0 LLM spend.
  - **Regression Tests Added:** SDK `17 -> 18/18`, API `12 -> 13/13`, Webapp `20 -> 21/21` (**72/72** stack unit tests total).
- **Final Verification (`node scripts/goalchain_ci_gate.mjs`):** **PASS** — `7/7` gates passed (`72/72` unit tests, `33` wallet-warmup, `170` route-meta, `14/14` chaos scenarios / `375` assertions / `0` ext net, `0` audit blocks).
- **Verdict:** `REVIEW: approved`
