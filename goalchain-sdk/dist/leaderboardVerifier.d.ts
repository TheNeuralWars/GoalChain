/**
 * GoalChain Devnet Deterministic Achievement-Proof & Leaderboard Replay Verifier
 * ------------------------------------------------------------------------------
 * Pure offline-testable verification and deterministic leaderboard replay engine.
 *
 * Hard Guarantees:
 *  - Solana DEVNET ONLY — fails closed on mainnet, mainnet-beta, testnet, localnet,
 *    or any non-devnet RPC URL / cluster tag (reuses `networkGuard.ts`).
 *  - ZERO investment / financial-return language — fails closed on ROI, APY, APR,
 *    yield, profit, profit-share, revenue-share, dividend, guaranteed return,
 *    passive income, invest/investment, financial advice, token-sale, etc.,
 *    including Unicode NFKC, combining-mark, ZWSP/invisible, and homoglyph evasion.
 *  - Deterministic canonicalization with strict finite safe-integer enforcement and
 *    fail-closed rejection of `__proto__`, `constructor`, and `prototype` keys.
 *  - Cryptographic SHA-256 receipt digests and domain-separated HMAC-SHA256 auth tags
 *    backed by Node's `crypto.createHash('sha256')`, `crypto.createHmac('sha256')`,
 *    and `crypto.timingSafeEqual` (with isomorphic browser-safe fallback).
 *  - Bounded-capacity anti-replay nonce store (`maxNonces`) with deterministic
 *    oldest-timestamp + FIFO eviction and watermark tombstone tracking so evicted
 *    nonces can never be replayed via stale timestamps.
 *  - Order-invariant deterministic leaderboard replay with total-order tie-breaking:
 *      score DESC -> verifiedCount DESC -> earliestAchievedAtMs ASC -> playerId UTF-8 ASC
 *    plus domain-separated SHA-256 Merkle roots and snapshot digest.
 */
export declare const LEADERBOARD_VERIFIER_VERSION: 1;
export declare const ACHIEVEMENT_RECEIPT_DOMAIN: "goalchain:devnet-achievement-receipt:v1";
export declare const ACHIEVEMENT_HMAC_DOMAIN: "goalchain:devnet-achievement-hmac:v1";
export declare const LEADERBOARD_SNAPSHOT_DOMAIN: "goalchain:devnet-leaderboard-snapshot:v1";
export declare const LEADERBOARD_MERKLE_LEAF_DOMAIN: "goalchain:devnet-leaderboard-leaf:v1";
export declare const LEADERBOARD_MERKLE_NODE_DOMAIN: "goalchain:devnet-leaderboard-node:v1";
export declare const MERKLE_LEAF_PREFIX_BYTE: 0;
export declare const MERKLE_NODE_PREFIX_BYTE: 1;
export declare const MERKLE_EMPTY_PREFIX_BYTE: 2;
export declare const DEFAULT_MAX_NONCES: 4096;
export declare const HARD_MAX_NONCES: 100000;
export declare const DEFAULT_MAX_CLOCK_DRIFT_MS: 60000;
export declare const HARD_MAX_CLOCK_DRIFT_MS: 86400000;
export declare const MAX_METADATA_DEPTH: 6;
export declare const MAX_METADATA_KEYS: 64;
export declare const MAX_METADATA_ARRAY_LENGTH: 64;
export declare const MAX_METADATA_NODES: 256;
export declare const MAX_METADATA_STRING_LENGTH: 256;
export declare const MAX_TITLE_LENGTH: 160;
export declare const MAX_IDENTIFIER_LENGTH: 128;
export type DevnetOnlyCluster = 'devnet';
export type CanonicalJsonPrimitive = string | number | boolean | null;
export type CanonicalJsonValue = CanonicalJsonPrimitive | readonly CanonicalJsonValue[] | {
    readonly [key: string]: CanonicalJsonValue;
};
export type LeaderboardVerifierErrorCode = 'INVALID_INPUT' | 'INVALID_NUMBER' | 'PROTOTYPE_POLLUTION_KEY' | 'FINANCIAL_LANGUAGE_VIOLATION' | 'INVALID_NONCE' | 'INVALID_DIGEST' | 'INVALID_HMAC' | 'INVALID_TIMESTAMP' | 'INVALID_CONFIG' | 'SCORE_OVERFLOW' | 'RECEIPT_VERIFICATION_FAILED';
export declare class LeaderboardVerifierError extends Error {
    readonly code: LeaderboardVerifierErrorCode;
    readonly details: Readonly<Record<string, unknown>>;
    constructor(code: LeaderboardVerifierErrorCode, message: string, details?: Record<string, unknown>);
}
export interface AchievementProofInput {
    readonly cluster?: string;
    readonly rpcUrl?: string;
    readonly seasonId: string;
    readonly playerId: string;
    readonly achievementId: string;
    readonly title: string;
    readonly score: number;
    readonly achievedAtMs: number;
    readonly nonce: string;
    readonly replayRoot?: string;
    readonly metadata?: Readonly<Record<string, unknown>>;
}
export interface CanonicalAchievementPayload {
    readonly version: typeof LEADERBOARD_VERIFIER_VERSION;
    readonly domain: typeof ACHIEVEMENT_RECEIPT_DOMAIN;
    readonly cluster: DevnetOnlyCluster;
    readonly rpcUrl?: string;
    readonly seasonId: string;
    readonly playerId: string;
    readonly achievementId: string;
    readonly title: string;
    readonly score: number;
    readonly achievedAtMs: number;
    readonly nonce: string;
    readonly replayRoot?: string;
    readonly metadata?: Readonly<Record<string, CanonicalJsonValue>>;
}
export interface AchievementReceipt extends CanonicalAchievementPayload {
    readonly digestAlgorithm: 'SHA-256';
    readonly receiptDigest: string;
    readonly authScheme?: 'hmac-sha256';
    readonly authTag?: string;
}
export interface CreateAchievementReceiptOptions {
    readonly hmacSecret?: string | Uint8Array;
}
export type NonceStoreReason = 'accepted' | 'invalid_nonce' | 'invalid_timestamp' | 'nonce_replay' | 'nonce_stale_tombstone' | 'nonce_capacity_exceeded';
export interface NonceStoreDecision {
    readonly accepted: boolean;
    readonly reason: NonceStoreReason;
    readonly error?: string;
    readonly evictedNonce?: string;
    readonly evictedTimestampMs?: number;
    readonly evictedWatermarkMs: number;
    readonly activeCount: number;
    readonly evictionCount: number;
}
export interface NonceStoreStats {
    readonly activeCount: number;
    readonly maxNonces: number;
    readonly evictedWatermarkMs: number;
    readonly evictionCount: number;
    readonly totalAccepted: number;
    readonly oldestActiveTimestampMs: number | null;
    readonly newestActiveTimestampMs: number | null;
}
export interface BoundedNonceStoreOptions {
    readonly maxNonces?: number;
    readonly initialWatermarkMs?: number;
}
export type ReceiptVerificationReason = 'verified' | 'invalid_shape' | 'prototype_pollution_key' | 'disallowed_cluster' | 'disallowed_rpc_url' | 'financial_language_violation' | 'invalid_number' | 'invalid_timestamp' | 'clock_drift_future' | 'clock_drift_expired' | 'invalid_nonce' | 'nonce_replay' | 'nonce_stale_tombstone' | 'nonce_capacity_exceeded' | 'season_mismatch' | 'invalid_replay_root' | 'invalid_digest_format' | 'digest_mismatch' | 'hmac_secret_required' | 'invalid_hmac_format' | 'hmac_mismatch';
export interface VerifyReceiptOptions {
    readonly cluster?: string;
    readonly rpcUrl?: string;
    readonly hmacSecret?: string | Uint8Array;
    readonly requireHmac?: boolean;
    readonly nowMs?: number;
    readonly maxFutureDriftMs?: number;
    readonly maxPastAgeMs?: number;
    readonly expectedSeasonId?: string;
    readonly nonceStore?: BoundedAntiReplayNonceStore;
}
export interface ReceiptVerificationResult {
    readonly valid: boolean;
    readonly reason: ReceiptVerificationReason;
    readonly error?: string;
    readonly computedDigest: string | null;
    readonly expectedDigest: string | null;
    readonly hmacVerified: boolean;
    readonly payload: CanonicalAchievementPayload | null;
}
export interface LeaderboardEntry {
    readonly rank: number;
    readonly playerId: string;
    readonly score: number;
    readonly verifiedCount: number;
    readonly earliestAchievedAtMs: number;
    readonly latestAchievedAtMs: number;
    readonly achievementIds: readonly string[];
}
export interface RejectedReceiptRecord {
    readonly index: number;
    readonly nonce: string | null;
    readonly playerId: string | null;
    readonly reason: ReceiptVerificationReason | 'duplicate_achievement' | 'score_overflow';
    readonly error: string;
}
export interface ReplayLeaderboardOptions {
    readonly cluster?: string;
    readonly rpcUrl?: string;
    readonly hmacSecret?: string | Uint8Array;
    readonly requireHmac?: boolean;
    readonly nowMs?: number;
    readonly maxFutureDriftMs?: number;
    readonly maxPastAgeMs?: number;
    readonly expectedSeasonId?: string;
    readonly maxNonces?: number;
    readonly initialWatermarkMs?: number;
    readonly nonceStore?: BoundedAntiReplayNonceStore;
    readonly uniqueAchievementPerPlayer?: boolean;
    readonly failFast?: boolean;
}
export interface LeaderboardSnapshot {
    readonly version: typeof LEADERBOARD_VERIFIER_VERSION;
    readonly domain: typeof LEADERBOARD_SNAPSHOT_DOMAIN;
    readonly cluster: DevnetOnlyCluster;
    readonly seasonId: string | null;
    readonly seasonIds: readonly string[];
    readonly valid: boolean;
    readonly entries: readonly LeaderboardEntry[];
    readonly acceptedCount: number;
    readonly rejectedCount: number;
    readonly rejectedReceipts: readonly RejectedReceiptRecord[];
    readonly acceptedReceiptDigests: readonly string[];
    readonly merkleRoot: string;
    readonly receiptsMerkleRoot: string;
    readonly snapshotDigest: string;
    readonly nonceWatermarkMs: number;
    readonly activeNonceCount: number;
    readonly evictionCount: number;
}
export interface SnapshotVerificationResult {
    readonly valid: boolean;
    readonly reason: 'verified' | 'invalid_snapshot' | 'disallowed_cluster' | 'merkle_root_mismatch' | 'receipts_merkle_root_mismatch' | 'snapshot_digest_mismatch';
    readonly error?: string;
    readonly computedSnapshotDigest: string | null;
    readonly expectedSnapshotDigest: string | null;
}
export interface FinancialLanguageScanResult {
    readonly clean: boolean;
    readonly matchedRules: readonly string[];
    readonly normalizedText: string;
}
export type MerkleSiblingPosition = 'left' | 'right';
export interface MerkleProofStep {
    readonly position: MerkleSiblingPosition;
    readonly sibling: string;
}
export interface MerkleInclusionProof {
    readonly version: typeof LEADERBOARD_VERIFIER_VERSION;
    readonly leaf: string;
    readonly leafHash: string;
    readonly leafIndex: number;
    readonly leafCount: number;
    readonly proof: readonly MerkleProofStep[];
    readonly root: string;
}
export type MerkleProofVerificationReason = 'verified' | 'invalid_proof' | 'prototype_pollution_key' | 'invalid_proof_length' | 'invalid_sibling_order' | 'invalid_hash_format' | 'leaf_hash_mismatch' | 'root_mismatch';
export interface MerkleProofVerificationResult {
    readonly valid: boolean;
    readonly reason: MerkleProofVerificationReason;
    readonly error?: string;
    readonly computedRoot: string | null;
    readonly expectedRoot: string | null;
}
/**
 * Constant-time equality comparison for SHA-256 / HMAC-SHA256 hex digests using
 * Node's `crypto.timingSafeEqual` (without leaking length mismatches via `RangeError`).
 */
export declare function timingSafeEqualHex(a: string, b: string): boolean;
/**
 * Strictly enforces Solana DEVNET ONLY cluster tag.
 * Reuses `assertDevnetCluster` from `networkGuard.ts` and additionally rejects
 * `localnet`, `testnet`, `mainnet`, `mainnet-beta`, blank strings, control/ZWSP,
 * non-ASCII/NFKC/homoglyph/exotic-whitespace characters, and non-string values.
 */
export declare function assertStrictDevnetCluster(rawCluster: unknown, options?: {
    allowUndefinedDefault?: boolean;
}): DevnetOnlyCluster;
/**
 * Strictly enforces Solana DEVNET ONLY HTTPS RPC URLs.
 * Reuses `validateDevnetRpcUrl` and `isLoopbackUrl` from `networkGuard.ts`,
 * then fails closed on loopback/localnet, testnet, non-ASCII/NFKC/ZWSP/homoglyph
 * URL tricks, deep multi-encoding, decoded `..` path traversal, and any remote URL
 * lacking an explicit devnet endpoint identifier.
 */
export declare function assertStrictDevnetRpcUrl(rawUrl: unknown): string;
/**
 * Normalizes untrusted text to defeat Unicode evasion attacks before policy scanning:
 *  1. Strips zero-width spaces, soft hyphens, variation selectors, bidi overrides, and tag chars.
 *  2. Applies NFKC normalization (folds fullwidth ASCII, ligatures, math alphanumerics).
 *  3. Strips Unicode combining diacritical marks via NFD decomposition BEFORE homoglyph
 *     folding so accented Cyrillic (`ё`) and Greek (`ί`, `ό`) fold cleanly to ASCII.
 *  4. Folds Cyrillic / Greek / stroked-Latin confusable homoglyphs via a prototype-free Map.
 *  5. Runs a final combining-mark strip and normalizes whitespace and control characters.
 */
export declare function normalizeTextForPolicyScan(raw: string): string;
/**
 * Scans a string for disallowed investment / financial-return language after full
 * Unicode/ZWSP/diacritic/homoglyph normalization. Fails closed unconditionally.
 */
export declare function scanFinancialReturnLanguage(text: string): FinancialLanguageScanResult;
/**
 * Recursively enforces zero investment / financial-return language across a string or
 * canonical metadata structure (checking both object keys and string values),
 * with cycle protection and prototype-pollution key rejection.
 */
export declare function assertNoFinancialReturnLanguage(value: unknown, fieldPath?: string, visited?: Set<object>, depth?: number): void;
/**
 * Deterministic UTF-8 codepoint lexicographical comparator (never locale-dependent).
 * For well-formed Unicode strings (no lone surrogates), Unicode scalar value order is
 * mathematically identical to UTF-8 byte order.
 */
export declare function compareUtf8Codepoints(a: string, b: string): number;
/**
 * Single-read validation and normalization of an achievement-proof payload.
 * Fails closed on prototype pollution, unknown unauthenticated keys, non-devnet
 * clusters/RPCs, financial-return language, unsafe integers, NaN/Infinity,
 * malformed timestamps, and invalid fields.
 */
export declare function normalizeAchievementPayload(rawInput: unknown, options?: {
    allowDefaultCluster?: boolean;
    requireVersionAndDomain?: boolean;
    allowReceiptEnvelopeKeys?: boolean;
}): CanonicalAchievementPayload;
/**
 * Canonicalizes an achievement-proof payload into a deterministic sorted-key JSON string.
 */
export declare function canonicalizeAchievementPayload(input: AchievementProofInput | CanonicalAchievementPayload | AchievementReceipt): string;
/**
 * Computes the domain-separated SHA-256 hex digest of an achievement-proof payload.
 */
export declare function computeAchievementReceiptDigest(input: AchievementProofInput | CanonicalAchievementPayload | AchievementReceipt): string;
/**
 * Computes the domain-separated HMAC-SHA256 hex authentication tag over an
 * achievement-proof payload and its SHA-256 digest.
 */
export declare function computeAchievementReceiptHmac(input: AchievementProofInput | CanonicalAchievementPayload | AchievementReceipt, hmacSecret: string | Uint8Array): string;
/**
 * Creates an immutable, deterministic Solana Devnet achievement receipt with a
 * domain-separated SHA-256 digest and optional HMAC-SHA256 authentication tag.
 */
export declare function createAchievementReceipt(input: AchievementProofInput, options?: CreateAchievementReceiptOptions): AchievementReceipt;
/**
 * Bounded-capacity anti-replay nonce store (`maxNonces`) with:
 *  - O(1) duplicate active nonce rejection (`nonce_replay`).
 *  - Deterministic min-timestamp + FIFO (min-heap) eviction in O(log maxNonces).
 *  - Monotonic `evictedWatermarkMs` tombstone tracking so EVERY evicted nonce
 *    (and any stale timestamp <= evictedWatermarkMs) is permanently rejected fail-closed
 *    with `nonce_stale_tombstone`.
 *  - Fail-closed capacity protection if the store is full of timestamps >= incoming timestamp
 *    so eviction can never break the zero-replay watermark invariant.
 */
export declare class BoundedAntiReplayNonceStore {
    readonly maxNonces: number;
    private readonly active;
    private readonly heap;
    private evictedWatermarkMs;
    private evictionCount;
    private totalAccepted;
    private nextSeq;
    private newestActiveTimestampMs;
    constructor(options?: BoundedNonceStoreOptions);
    private heapPush;
    private heapPop;
    has(nonce: string): boolean;
    getEvictedWatermarkMs(): number;
    getStats(): NonceStoreStats;
    /**
     * Non-mutating anti-replay check. Performs identical validation, duplicate, tombstone,
     * and capacity checks as `consume()` without modifying state.
     */
    peek(nonce: unknown, achievedAtMs: unknown): NonceStoreDecision;
    /**
     * Validates and records `(nonce, achievedAtMs)`. Evicts the oldest-timestamp active
     * nonce (FIFO tie-break) when at capacity and advances `evictedWatermarkMs`.
     */
    consume(nonce: unknown, achievedAtMs: unknown): NonceStoreDecision;
    clear(resetWatermark?: boolean): void;
}
export declare const AntiReplayNonceStore: typeof BoundedAntiReplayNonceStore;
/**
 * Verifies a Devnet achievement receipt fail-closed without throwing on malformed receipts.
 * (Misconfigured verifier `options` — e.g. non-devnet cluster/RPC — still throw immediately.)
 *
 * All stateless policy, schema, clock-drift, SHA-256 digest, and HMAC checks execute
 * BEFORE mutating `nonceStore` so forged receipts cannot poison anti-replay state.
 */
export declare function verifyAchievementReceipt(receipt: unknown, options?: VerifyReceiptOptions): ReceiptVerificationResult;
/**
 * Deterministic total-order comparator for leaderboard entries:
 *   1. score DESC
 *   2. verifiedCount DESC
 *   3. earliestAchievedAtMs ASC
 *   4. playerId lexicographical ASC (UTF-8 codepoint order, never locale-dependent)
 */
export declare function compareLeaderboardEntries(a: Pick<LeaderboardEntry, 'score' | 'verifiedCount' | 'earliestAchievedAtMs' | 'playerId'>, b: Pick<LeaderboardEntry, 'score' | 'verifiedCount' | 'earliestAchievedAtMs' | 'playerId'>): number;
/**
 * Computes a domain-separated SHA-256 Merkle root over an ordered array of canonical
 * leaf strings. Uses distinct leaf/node domain prefixes and odd-node promotion (no
 * duplicate-last-leaf malleability).
 */
export declare function computeMerkleRoot(leaves: readonly string[]): string;
/**
 * Replays an ordered or unordered batch of Devnet achievement receipts into a canonical
 * leaderboard snapshot with deterministic tie-breaking, anti-replay enforcement,
 * domain-separated Merkle roots, and a deterministic SHA-256 snapshot digest.
 *
 * Shuffling the input receipt array produces identical leaderboard rankings, Merkle roots,
 * and `snapshotDigest`.
 */
export declare function replayLeaderboard(receipts: readonly unknown[], options?: ReplayLeaderboardOptions): LeaderboardSnapshot;
/**
 * Replays a batch of receipts independently and verifies a claimed `LeaderboardSnapshot`
 * using constant-time SHA-256 Merkle root and snapshot digest comparisons.
 */
export declare function verifyLeaderboardSnapshot(snapshot: unknown, receipts: readonly unknown[], options?: ReplayLeaderboardOptions): SnapshotVerificationResult;
export interface DevnetLeaderboardVerifierConfig {
    readonly cluster?: string;
    readonly rpcUrl?: string;
    readonly hmacSecret?: string | Uint8Array;
    readonly requireHmac?: boolean;
    readonly maxNonces?: number;
    readonly initialWatermarkMs?: number;
    readonly maxFutureDriftMs?: number;
    readonly maxPastAgeMs?: number;
    readonly expectedSeasonId?: string;
    readonly uniqueAchievementPerPlayer?: boolean;
}
/**
 * Stateful Solana Devnet achievement-proof & leaderboard replay verifier encapsulating
 * strict devnet-only config, optional HMAC secret, clock-drift boundaries, and a bounded
 * anti-replay nonce store with watermark tombstones.
 */
export declare class DevnetLeaderboardVerifier {
    readonly cluster: DevnetOnlyCluster;
    readonly rpcUrl?: string;
    readonly requireHmac: boolean;
    readonly maxFutureDriftMs: number;
    readonly maxPastAgeMs?: number;
    readonly expectedSeasonId?: string;
    readonly uniqueAchievementPerPlayer: boolean;
    readonly nonceStore: BoundedAntiReplayNonceStore;
    private readonly hmacSecret?;
    constructor(config?: DevnetLeaderboardVerifierConfig);
    createReceipt(input: AchievementProofInput): AchievementReceipt;
    verifyReceipt(receipt: unknown, overrides?: {
        nowMs?: number;
        consumeNonce?: boolean;
    }): ReceiptVerificationResult;
    replayBatch(receipts: readonly unknown[], overrides?: {
        nowMs?: number;
        failFast?: boolean;
    }): LeaderboardSnapshot;
    verifySnapshot(snapshot: unknown, receipts: readonly unknown[], overrides?: {
        nowMs?: number;
    }): SnapshotVerificationResult;
    getNonceStats(): NonceStoreStats;
    reset(resetWatermark?: boolean): void;
}
