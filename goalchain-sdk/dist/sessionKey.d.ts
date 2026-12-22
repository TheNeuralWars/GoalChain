/**
 * GoalChain Devnet Ephemeral Session Keys & Gameplay Action Bitmask
 * -----------------------------------------------------------------
 * Strictly Solana DEVNET / LOCALNET interactive gameplay sandbox ONLY.
 * ZERO mainnet support. Play credits only. Zero real funds.
 *
 * Provides:
 *  - Gameplay-only action bitmask (`SESSION_ACTION_BITS`, `ALLOWED_GAMEPLAY_MASK = 0b1111`)
 *    with strict rejection of zero or privileged/unknown bits.
 *  - Hard TTL bounds (`MIN_SESSION_TTL_SECONDS = 60`, `MAX_SESSION_TTL_SECONDS = 86_400`).
 *  - Deterministic SessionGrant PDA derivation (`['session', manager, sessionKey]`).
 *  - Isomorphic Ed25519 & HMAC-SHA256 envelope signing and verification (Browser + Node).
 *  - Explicit monotonic / unique nonce replay tracker (`SessionNonceTracker`).
 */
import { PublicKey } from '@solana/web3.js';
import { type SandboxCluster } from './networkGuard.js';
export declare const SESSION_GRANT_VERSION: 1;
export declare const SESSION_GRANT_DOMAIN: "goalchain:devnet-session-grant:v1";
export declare const SESSION_ACTION_DOMAIN: "goalchain:devnet-session-action:v1";
export declare const SESSION_SEED: "session";
export declare const DEVNET_SANDBOX_HUD_BADGE: "Devnet Sandbox Session \u00B7 Play Credits Only \u00B7 Zero Real Funds";
export declare const MIN_SESSION_TTL_SECONDS: 60;
export declare const MAX_SESSION_TTL_SECONDS: 86400;
export declare const DEFAULT_SESSION_TTL_SECONDS: 3600;
export declare const DEFAULT_MAX_SESSION_ACTIONS: 100;
export declare const HARD_MAX_SESSION_ACTIONS: 1000;
export declare const SESSION_ACTION_BITS: Readonly<{
    readonly FEED_POTION: number;
    readonly EQUIP_LOCKER_ITEM: number;
    readonly PICK_SANDBOX_FIXTURE: number;
    readonly CLAIM_DAILY_PLAY_CREDITS: number;
}>;
export declare const ALLOWED_GAMEPLAY_MASK: 15;
export type SessionActionName = keyof typeof SESSION_ACTION_BITS;
export type SessionActionBit = (typeof SESSION_ACTION_BITS)[SessionActionName];
export type SessionSignatureScheme = 'ed25519' | 'hmac-sha256';
export type SessionNonce = number | string;
export declare const SESSION_ACTION_NAMES: readonly SessionActionName[];
export type SessionKeyErrorCode = 'INVALID_ACTION_MASK' | 'INVALID_ACTION_BIT' | 'INVALID_TTL' | 'INVALID_TIMESTAMP' | 'INVALID_MAX_ACTIONS' | 'INVALID_NONCE' | 'NONCE_REPLAY' | 'NONCE_CAPACITY_EXCEEDED' | 'INVALID_SIGNATURE' | 'INVALID_SIGNER' | 'SESSION_EXPIRED' | 'SESSION_REVOKED' | 'ACTION_NOT_PERMITTED' | 'INVALID_GRANT';
export declare class SessionKeyError extends Error {
    readonly code: SessionKeyErrorCode;
    readonly details: Record<string, unknown>;
    constructor(code: SessionKeyErrorCode, message: string, details?: Record<string, unknown>);
}
export interface SessionGrantPdaResult {
    readonly pda: PublicKey;
    readonly pdaBase58: string;
    readonly bump: number;
    readonly programId: string;
    readonly seeds: readonly [typeof SESSION_SEED, string, string];
}
export interface SessionGrant {
    readonly version: typeof SESSION_GRANT_VERSION;
    readonly domain: typeof SESSION_GRANT_DOMAIN;
    readonly sessionId: string;
    readonly cluster: SandboxCluster;
    readonly rpcUrl?: string;
    readonly programId: string;
    readonly pda: string;
    readonly pdaBump: number;
    readonly manager: string;
    readonly sessionKey: string;
    readonly actionMask: number;
    readonly allowedActions: readonly SessionActionName[];
    readonly issuedAt: number;
    readonly expiresAt: number;
    readonly ttlSeconds: number;
    readonly maxActions: number;
    readonly revoked: boolean;
    readonly revokedAt: number | null;
    readonly revocationReason: string | null;
    readonly hudBadge: typeof DEVNET_SANDBOX_HUD_BADGE;
    readonly signatureScheme?: SessionSignatureScheme;
    readonly signature?: string;
}
export interface CreateSessionGrantInput {
    manager: string | PublicKey;
    sessionKey: string | PublicKey;
    actionMask?: number;
    ttlSeconds?: number;
    cluster?: string | null;
    rpcUrl?: string;
    programId?: string | PublicKey;
    issuedAt?: number;
    expiresAt?: number;
    maxActions?: number;
    hmacSecret?: string | Uint8Array;
    signatureScheme?: SessionSignatureScheme;
    signature?: string;
}
export type SessionValidationReason = 'valid' | 'invalid_shape' | 'disallowed_cluster' | 'invalid_rpc_url' | 'invalid_pubkey' | 'invalid_action_mask' | 'invalid_ttl' | 'expired' | 'revoked' | 'pda_mismatch' | 'session_id_mismatch' | 'invalid_hud_badge' | 'invalid_max_actions' | 'signature_required' | 'invalid_signature';
export interface SessionGrantValidationResult {
    readonly valid: boolean;
    readonly reason: SessionValidationReason;
    readonly error?: string;
    readonly remainingTtlSeconds: number;
    readonly allowedActions: readonly SessionActionName[];
}
export interface ValidateSessionGrantOptions {
    nowSec?: number;
    expectedProgramId?: string | PublicKey;
    requireSignature?: boolean;
    hmacSecret?: string | Uint8Array;
}
export interface SessionActionEnvelope {
    readonly version: typeof SESSION_GRANT_VERSION;
    readonly domain: typeof SESSION_ACTION_DOMAIN;
    readonly sessionId: string;
    readonly cluster: SandboxCluster;
    readonly manager: string;
    readonly sessionKey: string;
    readonly actionBit: SessionActionBit;
    readonly actionName: SessionActionName;
    readonly nonce: SessionNonce;
    readonly issuedAt: number;
    readonly payloadHash: string;
    readonly signatureScheme?: SessionSignatureScheme;
    readonly signature?: string;
}
export interface CreateActionEnvelopeInput {
    grant: SessionGrant;
    actionBit: number;
    nonce: SessionNonce;
    payload?: unknown;
    issuedAt?: number;
    hmacSecret?: string | Uint8Array;
}
export type SessionSigner = {
    readonly scheme: 'hmac-sha256';
    readonly secret: string | Uint8Array;
} | {
    readonly scheme: 'ed25519';
    readonly secretKey: Uint8Array;
};
export type SessionVerifier = {
    readonly scheme: 'hmac-sha256';
    readonly secret: string | Uint8Array;
} | {
    readonly scheme: 'ed25519';
    readonly publicKey?: string | PublicKey;
};
export interface NonceConsumeResult {
    readonly accepted: boolean;
    readonly reason: 'accepted' | 'invalid_nonce' | 'nonce_replay' | 'nonce_not_monotonic' | 'nonce_capacity_exceeded';
    readonly error?: string;
    readonly highestNumericNonce: number;
    readonly seenCount: number;
}
/**
 * Constant-time string comparison backed by `crypto.timingSafeEqual` on Node.js
 * (comparing 32-byte SHA-256 digests first so length mismatches cannot short-circuit
 * or throw `RangeError`, then verifying raw byte equality on matched lengths), with a
 * fixed-iteration XOR fallback in browser environments.
 */
export declare function constantTimeEqualStrings(a: string, b: string): boolean;
/**
 * Synchronous, zero-dependency HMAC-SHA256 hex digest (works identically in Browser and Node).
 */
export declare function hmacSha256HexSync(message: string | Uint8Array, secret: string | Uint8Array): string;
/**
 * Deterministic canonical JSON serializer (sorted own keys, strips prototype-pollution keys).
 */
export declare function canonicalSessionJson(value: unknown, depth?: number): string;
export declare function hashSessionPayloadSync(payload: unknown): string;
/**
 * Strictly validates a gameplay session action bitmask.
 * - Rejects non-integers, 0, negative numbers, and ANY bit outside `ALLOWED_GAMEPLAY_MASK` (`0b1111`).
 * - Privileged / admin / authority / transfer / withdrawal bits are impossible by construction.
 */
export declare function assertValidGameplayMask(mask: unknown): number;
/**
 * Validates that `actionBit` is exactly ONE valid gameplay bit in `SESSION_ACTION_BITS`.
 */
export declare function assertValidSingleActionBit(actionBit: unknown): SessionActionBit;
export declare function getActionNameFromBit(actionBit: number): SessionActionName;
export declare function decodeActionMask(mask: number): readonly SessionActionName[];
/**
 * Enforces hard session TTL bounds: `60 <= ttlSeconds <= 86_400` (1 min to 24 hours).
 */
export declare function assertValidSessionTtl(ttlSeconds: unknown): number;
/**
 * Deterministically derives the `SessionGrant` PDA using seeds:
 *   `['session', manager.toBytes(), sessionKey.toBytes()]`
 */
export declare function deriveSessionGrantPda(manager: string | PublicKey, sessionKey: string | PublicKey, programId?: string | PublicKey): SessionGrantPdaResult;
export declare function buildCanonicalSessionGrantMessage(grant: Pick<SessionGrant, 'version' | 'domain' | 'cluster' | 'programId' | 'pda' | 'manager' | 'sessionKey' | 'actionMask' | 'issuedAt' | 'expiresAt' | 'maxActions'>): string;
export declare function computeSessionId(grant: Pick<SessionGrant, 'version' | 'domain' | 'cluster' | 'programId' | 'pda' | 'manager' | 'sessionKey' | 'actionMask' | 'issuedAt' | 'expiresAt' | 'maxActions'>): string;
export declare function buildCanonicalActionEnvelopeMessage(envelope: Pick<SessionActionEnvelope, 'version' | 'domain' | 'sessionId' | 'cluster' | 'manager' | 'sessionKey' | 'actionBit' | 'nonce' | 'issuedAt' | 'payloadHash'>): string;
/**
 * Creates an immutable Devnet/Localnet `SessionGrant` enforcing:
 *  - `assertDevnetCluster(cluster)` (throws `DevnetGuardrailError` on mainnet/unknown)
 *  - `validateDevnetRpcUrl(rpcUrl)` when provided (throws `DevnetGuardrailError` on mainnet RPC)
 *  - `assertValidGameplayMask(actionMask)` (rejects 0 or any non-gameplay bit outside `0b1111`)
 *  - `assertValidSessionTtl(ttlSeconds)` (`60 <= ttl <= 86_400`)
 *  - Deterministic PDA derivation (`['session', manager, sessionKey]`)
 *  - Optional immediate HMAC-SHA256 signing when `hmacSecret` is provided.
 */
export declare function createSessionGrant(input: CreateSessionGrantInput): SessionGrant;
/**
 * Signs a `SessionGrant` envelope using either Ed25519 or HMAC-SHA256.
 * Returns a new frozen signed `SessionGrant`.
 */
export declare function signSessionGrant(grant: SessionGrant, signer: SessionSigner): Promise<SessionGrant>;
/**
 * Verifies the Ed25519 or HMAC-SHA256 signature attached to a `SessionGrant`.
 */
export declare function verifySessionGrantSignature(grant: SessionGrant, verifier: SessionVerifier): Promise<boolean>;
/**
 * Returns true if the session grant is expired (or has corrupted/out-of-bounds timestamps).
 * Fails closed on invalid/non-finite timestamps.
 */
export declare function isSessionExpired(grant: Pick<SessionGrant, 'issuedAt' | 'expiresAt'>, nowSec?: number): boolean;
/**
 * Returns remaining TTL in whole seconds (`0` when expired, backward-drifted, or revoked).
 */
export declare function getSessionRemainingTtlSeconds(grant: Pick<SessionGrant, 'issuedAt' | 'expiresAt' | 'revoked'>, nowSec?: number): number;
/**
 * Pure check whether a grant authorizes a single gameplay action bit right now.
 * Enforces: not revoked, not expired, valid cluster, valid single gameplay bit,
 * grant bitmask contains no privileged bits, and requested bit is set.
 */
export declare function canExecuteAction(grant: SessionGrant, actionBit: number, nowSec?: number): boolean;
/**
 * Returns a new frozen revoked `SessionGrant` (never mutates the original object).
 */
export declare function revokeSessionGrant(grant: SessionGrant, reason?: string, nowSec?: number): SessionGrant;
/**
 * Comprehensively validates a `SessionGrant` without throwing.
 * Checks shape, Devnet/Localnet cluster & optional RPC URL, pubkeys, gameplay-only bitmask,
 * hard TTL bounds (`60..86400s`), expiration, revocation, deterministic PDA & sessionId parity,
 * honest HUD badge, maxActions bounds, and optional synchronous HMAC signature.
 */
export declare function validateSessionGrant(grant: unknown, options?: ValidateSessionGrantOptions): SessionGrantValidationResult;
export declare function createActionEnvelope(input: CreateActionEnvelopeInput): SessionActionEnvelope;
export declare function signActionEnvelope(envelope: SessionActionEnvelope, signer: SessionSigner): Promise<SessionActionEnvelope>;
export declare function verifyActionEnvelope(envelope: SessionActionEnvelope, grant: SessionGrant, verifier: SessionVerifier, nowSec?: number): Promise<boolean>;
export declare function validateNonceFormat(nonce: unknown): SessionNonce;
export interface SessionNonceTrackerOptions {
    maxSessions?: number;
    maxStringNoncesPerSession?: number;
}
/**
 * Bounded-memory anti-replay nonce tracker supporting:
 *  - Strictly monotonic positive integer nonces (`nonce > highestNumericNonce`),
 *    which prevent both exact replay and older rollback replay in O(1) memory.
 *  - Unique bounded ASCII string nonces (rejects duplicates; fails closed when cap reached).
 *  - Bounded-LRU session table so untrusted callers cannot exhaust memory.
 */
export declare class SessionNonceTracker {
    private readonly maxSessions;
    private readonly maxStringNoncesPerSession;
    private readonly sessions;
    constructor(options?: SessionNonceTrackerOptions);
    /**
     * Non-mutating validation check for a session nonce.
     * Performs the exact same format, monotonic, replay, and capacity checks as `consume()`
     * without mutating tracker state or evicting LRU buckets, so callers can fail closed on
     * downstream quota/rate-limit checks without burning valid nonces.
     */
    peek(sessionId: string, nonce: SessionNonce): NonceConsumeResult;
    consume(sessionId: string, nonce: SessionNonce): NonceConsumeResult;
    getState(sessionId: string): {
        highestNumericNonce: number;
        seenCount: number;
    };
    clearSession(sessionId: string): void;
    clear(): void;
    size(): number;
}
