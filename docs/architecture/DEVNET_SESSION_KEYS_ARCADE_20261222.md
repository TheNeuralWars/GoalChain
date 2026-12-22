# Devnet Ephemeral Session Keys & `<15s` Arcade Matchday Relayer

**Document ID:** `ARCH-GC-DEVNET-SESSION-KEYS-20261222`  
**Date:** 2026-12-22  
**Branch:** `feat/agy-devnet-session-keys-arcade-20261222`  
**Sprint Flag:** `for Feb 8 2027 sprint` (no merge to `main`, no production deploy, zero spend, zero real funds)  
**Gate Status:** `REVIEW: pending`  
**Canonical Devnet Program ID:** `FbDhM4itBS2Cco7c7PbNvC98Fx7Y5HxqXS1JuXdNcBwg`  
**Scope Policy:** Strictly Solana Devnet / Localnet interactive gameplay sandbox (`sandboxMode: "devnet-simulated-relay"`, `playCreditsOnly: true`, `realFundsMoved: false`). Zero mainnet support, zero financial claims, zero real-value transfers.

---

## 1. Architecture Overview

The Devnet Arcade Session Keys stack enables 1-click `<15s` gasless matchday onboarding without wallet popups per action while strictly isolating ephemeral keys to sandboxed gameplay bits:

```mermaid
flowchart LR
    subgraph WEB["goalchain_webapp (Browser / Arcade HUD)"]
        MGR["ArcadeSessionManager\nsrc/wallet/ephemeralSession.ts"]
        KP["In-Memory Ephemeral Ed25519 Keypair\n(never persisted; zero-filled on wipe)"]
        HUD["Honest HUD Badge\nDevnet Sandbox Session · Play Credits Only · Zero Real Funds"]
        MGR --- KP
        MGR --- HUD
    end

    subgraph SDK["@goalchain/sdk (Shared Guardrails & Crypto)"]
        SK["sessionKey.ts\ncreateSessionGrant() · deriveSessionGrantPda()\nsignSessionGrant() · verifySessionGrantSignature()\ncreateActionEnvelope() · signActionEnvelope() · verifyActionEnvelope()\nSessionNonceTracker"]
        NG["networkGuard.ts\nassertDevnetCluster() · validateDevnetRpcUrl()"]
        SK --> NG
    end

    subgraph API["goalchain_api (Express Devnet Relayer)"]
        RT["/api/devnet/session/grant\n/api/devnet/session/relay\n/api/devnet/session/revoke\n/api/devnet/session/:sessionId"]
        REL["DevnetSessionRelayer\nsrc/services/devnetRelayer.ts\nBounded LRU · Nonce Tracker · Rate Limiters · Tombstones"]
        RT --> REL
        REL --> SK
    end

    MGR -->|"1. bootstrapArcadeSession() + signSessionGrant()"| SK
    MGR -->|"2. POST /api/devnet/session/grant"| RT
    MGR -->|"3. signGameplayAction() + POST /api/devnet/session/relay"| RT
    MGR -->|"4. revokeAndWipe() + POST /api/devnet/session/revoke"| RT
```

### Core Modules

| Package | File | Responsibility |
|---|---|---|
| `@goalchain/sdk` | `goalchain-sdk/src/sessionKey.ts` | Gameplay bitmask (`0b1111`), TTL validator (`60..86400s`), deterministic PDA derivation (`['session', manager, sessionKey]`), canonical message builders, isomorphic Ed25519 & pure-TS HMAC-SHA256 signing/verification, immutable revocation, and bounded-LRU `SessionNonceTracker`. |
| `goalchain_api` | `goalchain_api/src/services/devnetRelayer.ts` | Bounded-LRU in-memory `DevnetSessionRelayer` enforcing Devnet guardrails, grant & action signature checks, anti-replay nonces, per-session & per-manager rate limits, action caps, revocation tombstones, and simulated devnet relay receipts. |
| `goalchain_api` | `goalchain_api/src/index.ts` | Mounts the 4 `/api/devnet/session/*` Express routes backed by `devnetSessionRelayer` with `DevnetGuardrailError` → HTTP `403` mapping and `Retry-After` headers. |
| `goalchain_webapp` | `goalchain_webapp/src/wallet/ephemeralSession.ts` | Browser-safe `ArcadeSessionManager` supporting `<15s` 1-click guest or connected-wallet bootstrap, TTL countdown helpers, monotonic nonce signing, relayer HTTP helpers, non-secret `StorageLike` metadata sync, and memory zero-fill on `revokeAndWipe()`. |

---

## 2. Security Guardrails

| Guardrail | Enforcement Mechanism | Failure Mode |
|---|---|---|
| **Devnet / Localnet Only** | `assertDevnetCluster()` allows only `devnet` and `localnet`; `validateDevnetRpcUrl()` blocks mainnet endpoints, insecure remote `http://`, credentials in URLs, raw remote IPs, and punycode hosts. Enforced in SDK, Relayer constructor/methods, Express routes, and Webapp manager. | Throws `DevnetGuardrailError` (`DEVNET_GUARDRAIL_VIOLATION`) / HTTP `403`. |
| **Gameplay-Only Bitmask (`<= 0b1111`)** | `ALLOWED_GAMEPLAY_MASK = 0b1111` (`15`) permits only 4 bits: `FEED_POTION` (`1 << 0`), `EQUIP_LOCKER_ITEM` (`1 << 1`), `PICK_SANDBOX_FIXTURE` (`1 << 2`), `CLAIM_DAILY_PLAY_CREDITS` (`1 << 3`). `assertValidGameplayMask()` and `assertValidSingleActionBit()` reject `0`, `null`, negative, non-integer, and any bit `>= 1 << 4`. | Throws `SessionKeyError` (`INVALID_ACTION_MASK` / `INVALID_ACTION_BIT`) / HTTP `400` (grant) or `403` (relay). |
| **Hard TTL Bounds (`60s <= TTL <= 86400s`)** | `MIN_SESSION_TTL_SECONDS = 60`, `MAX_SESSION_TTL_SECONDS = 86_400`, default `3_600`. `assertValidSessionTtl()` rejects out-of-range, non-integer, `null`, or non-finite TTLs; `isSessionExpired()` and `canExecuteAction()` fail closed once `nowSec >= expiresAt`. | Throws `SessionKeyError` (`INVALID_TTL` / `SESSION_EXPIRED`) / HTTP `400` or `403`. |
| **Honest HUD Badge & Sandbox Disclosure** | Canonical constant `DEVNET_SANDBOX_HUD_BADGE = "Devnet Sandbox Session · Play Credits Only · Zero Real Funds"`. Verified in `validateSessionGrant()` (`invalid_hud_badge` on tamper), included on every Relayer API response, and exposed in `ArcadeSessionSnapshot.hudBadge`. Relay receipts explicitly declare `sandboxMode: "devnet-simulated-relay"`, `realFundsMoved: false`, and `playCreditsOnly: true`. | Validation rejects tampered badge (`invalid_hud_badge`). |
| **Cryptographic Signatures & Cross-Realm Pubkeys** | Supports Ed25519 (WebCrypto `SubtleCrypto` / `node:crypto`) and synchronous HMAC-SHA256 over domain-separated canonical messages (`goalchain:devnet-session-grant:v1`, `goalchain:devnet-session-action:v1`). Forged action signatures fail closed (`401 INVALID_SIGNATURE`) before consuming nonces or rate-limit quota. `normalizePubkeyInput` validates cross-package `@solana/web3.js` `PublicKey` instances safely via `validatePublicKey()`. | Returns `false` / HTTP `401`. |
| **Anti-Replay Nonces, Caps & Revocation** | `SessionNonceTracker` enforces strictly monotonic positive integer nonces (`nonce > highestNumericNonce`) and bounded unique ASCII string nonces. Relayer enforces bounded-LRU session storage, per-manager active session caps, per-session total action caps (`HARD_MAX_SESSION_ACTIONS = 1000`), per-session & per-manager sliding-window rate limits, and revocation tombstones preventing replay or re-registration. Webapp `revokeAndWipe()` zero-fills ephemeral `secretKey` bytes in memory and clears stored metadata. | HTTP `409` (`NONCE_REPLAY` / `NONCE_NOT_MONOTONIC`), `429` (caps/rate limits), `403` (`SESSION_REVOKED`). |

---

## 3. API Endpoints

All endpoints return `hudBadge: "Devnet Sandbox Session · Play Credits Only · Zero Real Funds"` on both success and error responses.

| Method & Path | Purpose | Key Request Fields | Responses |
|---|---|---|---|
| `POST /api/devnet/session/grant` | Validate and register a Devnet/Localnet `SessionGrant` (with deterministic PDA & `sessionId`). | `manager`, `sessionKey`, optional `actionMask` (default `0b1111`), `ttlSeconds` (default `3600`, max `86400`), `cluster`, `rpcUrl`, `programId`, `issuedAt`, `maxActions`, `signatureScheme`, `signature`. | `201` registered grant + limits; `400` invalid payload/mask/TTL; `401` invalid/missing signature; `403` `DEVNET_GUARDRAIL_VIOLATION` / expired / revoked; `429` manager active session cap. |
| `POST /api/devnet/session/relay` | Verify scope, signature, nonce, and quotas; emit a simulated Devnet gameplay relay receipt. | `sessionId` (`sess_<32-hex>`), `actionBit` (single bit in `0b1111`), `nonce` (monotonic int `>= 1` or ASCII string), optional `payload`, `issuedAt`, `cluster`, `rpcUrl`, `signatureScheme`, `signature`. | `200` `RelayReceipt` + `sessionSummary`; `400` malformed id/nonce/payload; `401` invalid signature; `403` guardrail / cluster mismatch / revoked / expired / unpermitted bit; `404` not found; `409` nonce replay; `429` rate limit or action cap (`Retry-After`). |
| `POST /api/devnet/session/revoke` | Immediately revoke a session and write a bounded revocation tombstone until expiry. | `sessionId`, optional `manager` (must match owner if supplied), `reason`, `cluster`. | `200` `{ revoked: true, revokedAt, reason }`; `400` invalid input; `403` guardrail or `MANAGER_MISMATCH`; `404` not found. |
| `GET /api/devnet/session/:sessionId` | Inspect active/expired/revoked state, remaining TTL, action counters, last nonce, and grant metadata. | Path param `sessionId` (`sess_<32-hex>`). | `200` session status summary + `grant`; `400` `INVALID_SESSION_ID`; `404` `SESSION_NOT_FOUND`. |

---

## 4. Verification & Exact Test Counts

TypeScript compilation (`./node_modules/.bin/tsc` in `goalchain-sdk` and `goalchain_api`; `./node_modules/.bin/tsc --noEmit` in `goalchain_webapp`) succeeded with zero errors.

| Test Suite Command | Total | Pass | Fail | Coverage Highlights |
|---|---:|---:|---:|---|
| `node --test goalchain-sdk/tests/sdk.test.mjs` | **21** | **21** | **0** | Bitmask `0b1111` & null/zero/privileged rejection, TTL `[60, 86400]`, Devnet/Localnet guardrails, deterministic PDA `['session', manager, sessionKey]`, Ed25519 & HMAC signing, revocation, `SessionNonceTracker`, plus existing SDK/Proof-of-Matchday tests. |
| `node --test goalchain_api/tests/api.test.mjs` | **15** | **15** | **0** | `DevnetSessionRelayer` unit tests (mainnet rejection, TTL, bitmask, forged signature fail-closed, anti-replay, rate limits, action caps, revocation) + Express HTTP integration across all 4 `/api/devnet/session/*` endpoints, plus existing API security/Copilot tests. |
| `node --test goalchain_webapp/tests/webapp.test.mjs` | **12** | **12** | **0** | `ArcadeSessionManager` `<15s` 1-click guest bootstrap, honest HUD badge, TTL helpers, mainnet `DevnetGuardrailError`, TTL/bitmask enforcement, signing, and safe `revokeAndWipe`, plus existing SimEngine/Proof-of-Matchday tests. |
| **Combined Total** | **48** | **48** | **0** | **100% green** (mock/in-memory simulated relay; no mainnet or live RPC writes). |

---

## 5. Cross-Account Peer-Review Hardening (`REVIEW: approved`)
- **Gate Verdict:** `REVIEW: approved` (2026-12-22, cross-account security hardening pass; no commit/merge to `main`, Devnet sandbox only).
- **SDK Hardening (`goalchain-sdk/src/sessionKey.ts`):** Enforced strict finite safe-integer positive bounds on `actionMask`/`ttlSeconds`, blocked backward `issuedAt`/`expiresAt`/`nowSec` drift and `> MAX_SESSION_TTL_SECONDS` lifetimes, and wired `constantTimeEqualStrings()` to `crypto.timingSafeEqual` (32-byte digest + raw-byte check) closing HMAC timing side channels.
- **Relayer Hardening (`goalchain_api/src/services/devnetRelayer.ts`):** Added per-session FIFO lock serialization (`withSessionLock`) for strict monotonic/replay nonce rejection across rapid concurrent bursts, recursive rejection of `__proto__`/`constructor`/`prototype` across `sessionId`/`manager`/payloads (`400 PROTOTYPE_POLLUTION_REJECTED`), and atomic post-await revocation checks + persistent bounded tombstones preventing re-grant or replay of revoked `sessionId`s (`403 SESSION_REVOKED`).
- **Verification:** Rebuilt `goalchain-sdk` & `goalchain_api` (`tsc`) and typechecked `goalchain_webapp` (`tsc --noEmit`); all 3 test suites pass 100% green (**51/51**: SDK **22/22**, API **17/17**, Webapp **12/12**).

### Cross-Account Adversarial Hardening Pass 2 (`REVIEW: approved`)
- **Verdict:** `REVIEW: approved` (2026-12-22, cross-account adversarial stress & boundary hardening pass; Devnet sandbox only, uncommitted).
- **SDK Fixes (`goalchain-sdk/src/sessionKey.ts`):** Type-tagged canonical action-envelope nonces (`n:`/`s:`) + unified numeric/string alias checks in `SessionNonceTracker` (closing `1` vs `"1"` signed replay), and enforced fail-closed `assertDevnetCluster()`/`validateDevnetRpcUrl()` across `signSessionGrant`, `verifySessionGrantSignature`, `revokeSessionGrant`, `createActionEnvelope`, `signActionEnvelope`, and `verifyActionEnvelope`.
- **Relayer Fixes (`goalchain_api/src/services/devnetRelayer.ts`, `goalchain_api/src/index.ts`):** Enforced fail-closed `assertDevnetCluster()`/`validateDevnetRpcUrl()` on `revokeSession`, `getSessionStatus`, and `GET /api/devnet/session/:sessionId` (`403`), hardened `BoundedFixedWindowQuota` to retain saturated active windows under eviction without early resets or negative tokens, and included overflow `evictedRevocations` in `getStats().revocationTombstoneCount`.
- **Verification (5/5 suites 100% green):** `sdk.test.mjs` **23/23**, `api.test.mjs` **19/19**, `webapp.test.mjs` **12/12**, `test_goalchain_arcade_e2e.mjs` **14/14**, and `goalchain_arcade_e2e_smoke.mjs --strict` **7/7 checks (229 assertions, 0 warnings, 0 ext calls)**; rebuilt `goalchain-sdk` & `goalchain_api` via `tsc` with zero errors.
