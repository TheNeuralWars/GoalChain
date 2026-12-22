/**
 * GoalChain Devnet Deterministic Season Snapshot & Badge-Claim Export Verifier
 * ----------------------------------------------------------------------------
 * Pure offline-testable canonical snapshot builder, Merkle inclusion prover/verifier,
 * and anti-double-mint badge-claim export verifier for Solana Devnet seasons.
 *
 * Hard Policy & Security Guarantees:
 *  - Solana DEVNET ONLY — fails closed on mainnet, mainnet-beta, testnet, localnet,
 *    or any non-devnet cluster, RPC URL, genesis hash, or obfuscated text marker
 *    (including Unicode NFKC, combining-mark, ZWSP/invisible, and homoglyph variants).
 *  - ZERO investment / financial-return / token-yield / profit / ROI / APR / APY /
 *    staking-yield / presale / airdrop-value language — fails closed across all
 *    season titles, badge names, descriptions, notes, identifiers, and metadata
 *    (with NFKC + combining-mark + ZWSP + homoglyph folding).
 *  - Strict schema-version enforcement (`SEASON_SNAPSHOT_SCHEMA_VERSION = "1.0.0"`).
 *  - Null-prototype internal lookup tables and frozen null-prototype canonical records;
 *    explicit fail-closed rejection of `__proto__`, `constructor`, and `prototype` keys
 *    in JS objects, arrays, and raw JSON strings (plus duplicate JSON key rejection).
 *  - Strict non-negative BigInt bounds (`0n <= score/points <= MAX_SAFE_BIGINT`),
 *    rejecting negatives, overflow, NaN, Infinity, floats, unsafe JS numbers, and
 *    non-canonical numeric strings.
 *  - Duplicate-claim / double-mint prevention on devnet: fails closed on duplicate
 *    `claimId`, duplicate `(wallet, seasonId, badgeId)` composite key, duplicate
 *    `mintNonce`, duplicate `txSignature`, or conflicting replay entries.
 *  - Deterministic sorted-key Canonical JSON, SHA-256 snapshot digest, and domain-
 *    separated binary Merkle trees with odd-leaf domain separation (`0x00` leaf,
 *    `0x01` internal pair, `0x02` empty, `0x03` odd-node promotion) plus Merkle
 *    inclusion proof generation and constant-time verification.
 */
import { type CanonicalJsonValue, type DevnetOnlyCluster } from './leaderboardVerifier.js';
export declare const SEASON_SNAPSHOT_SCHEMA_VERSION: "1.0.0";
export declare const SEASON_SNAPSHOT_DOMAIN: "goalchain:devnet-season-snapshot:v1";
export declare const SEASON_SNAPSHOT_HMAC_DOMAIN: "goalchain:devnet-season-snapshot-hmac:v1";
export declare const SEASON_SNAPSHOT_PLAYER_LEAF_DOMAIN: "goalchain:devnet-season-player-leaf:v1";
export declare const SEASON_SNAPSHOT_CLAIM_LEAF_DOMAIN: "goalchain:devnet-season-claim-leaf:v1";
export declare const SEASON_SNAPSHOT_MERKLE_NODE_DOMAIN: "goalchain:devnet-season-merkle-node:v1";
export declare const SEASON_SNAPSHOT_MERKLE_ODD_DOMAIN: "goalchain:devnet-season-merkle-odd:v1";
export declare const SEASON_SNAPSHOT_MERKLE_EMPTY_DOMAIN: "goalchain:devnet-season-merkle-empty:v1";
export declare const SEASON_MERKLE_LEAF_PREFIX_BYTE: 0;
export declare const SEASON_MERKLE_NODE_PREFIX_BYTE: 1;
export declare const SEASON_MERKLE_EMPTY_PREFIX_BYTE: 2;
export declare const SEASON_MERKLE_ODD_PREFIX_BYTE: 3;
/** Minimum non-negative BigInt bound (`0n`). */
export declare const MIN_SAFE_BIGINT = 0n;
/** Maximum non-negative BigInt bound (`2^64 - 1`, exact Solana `u64::MAX`). */
export declare const MAX_SAFE_BIGINT: bigint;
export declare const MAX_SEASON_ENTRIES: 10000;
export declare const MAX_SEASON_JSON_BYTES: number;
export declare const MAX_SEASON_JSON_DEPTH: 16;
export declare const MAX_SEASON_JSON_NODES: 100000;
export declare const MAX_SEASON_METADATA_DEPTH: 6;
export declare const MAX_SEASON_METADATA_KEYS: 64;
export declare const MAX_SEASON_METADATA_ARRAY_LENGTH: 64;
export declare const MAX_SEASON_METADATA_NODES: 256;
export declare const MAX_SEASON_METADATA_STRING_LENGTH: 256;
export declare const MAX_SEASON_TEXT_LENGTH: 280;
export declare const MAX_SEASON_IDENTIFIER_LENGTH: 128;
export type SafeBigIntInput = bigint | number | string;
export type SeasonSnapshotErrorCode = 'INVALID_INPUT' | 'SCHEMA_VERSION_MISMATCH' | 'PROTOTYPE_POLLUTION_KEY' | 'DUPLICATE_JSON_KEY' | 'FINANCIAL_LANGUAGE_VIOLATION' | 'BIGINT_OUT_OF_BOUNDS' | 'BIGINT_OVERFLOW' | 'INVALID_NUMBER' | 'INVALID_WALLET' | 'INVALID_TX_SIGNATURE' | 'INVALID_NONCE' | 'SEASON_MISMATCH' | 'DUPLICATE_PLAYER_WALLET' | 'DUPLICATE_PLAYER_ID' | 'DUPLICATE_CLAIM_ID' | 'DUPLICATE_COMPOSITE_CLAIM' | 'DUPLICATE_MINT_NONCE' | 'DUPLICATE_TX_SIGNATURE' | 'CONFLICTING_REPLAY_ENTRY' | 'INVALID_MERKLE_PROOF' | 'INVALID_CONFIG' | 'INVALID_JSON';
export declare class SeasonSnapshotError extends Error {
    readonly code: SeasonSnapshotErrorCode;
    readonly details: Readonly<Record<string, unknown>>;
    constructor(code: SeasonSnapshotErrorCode, message: string, details?: Record<string, unknown>);
}
export interface SeasonPlayerInput {
    readonly wallet: string;
    readonly playerId?: string;
    readonly score: SafeBigIntInput;
    readonly points: SafeBigIntInput;
    readonly matchesPlayed?: SafeBigIntInput;
    readonly notes?: string;
    readonly metadata?: Readonly<Record<string, unknown>>;
}
export interface CanonicalSeasonPlayerEntry {
    readonly rank: number;
    readonly wallet: string;
    readonly playerId?: string;
    readonly score: string;
    readonly points: string;
    readonly matchesPlayed?: string;
    readonly notes?: string;
    readonly metadata?: Readonly<Record<string, CanonicalJsonValue>>;
}
export interface BadgeClaimInput {
    readonly claimId: string;
    readonly wallet: string;
    readonly seasonId: string;
    readonly badgeId: string;
    readonly badgeName: string;
    readonly description?: string;
    readonly notes?: string;
    readonly points: SafeBigIntInput;
    readonly score?: SafeBigIntInput;
    readonly claimedAtMs: number;
    readonly mintNonce: string;
    readonly txSignature?: string;
    readonly metadata?: Readonly<Record<string, unknown>>;
}
export interface CanonicalBadgeClaimEntry {
    readonly claimId: string;
    readonly wallet: string;
    readonly seasonId: string;
    readonly badgeId: string;
    readonly badgeName: string;
    readonly description?: string;
    readonly notes?: string;
    readonly points: string;
    readonly score?: string;
    readonly claimedAtMs: number;
    readonly mintNonce: string;
    readonly txSignature?: string;
    readonly metadata?: Readonly<Record<string, CanonicalJsonValue>>;
}
export interface SeasonSnapshotInput {
    readonly schemaVersion?: string;
    readonly cluster?: string;
    readonly rpcUrl?: string;
    readonly genesisHash?: string;
    readonly seasonId: string;
    readonly seasonTitle: string;
    readonly description?: string;
    readonly notes?: string;
    readonly snapshotAtMs: number;
    readonly snapshotSlot?: SafeBigIntInput;
    readonly players?: readonly SeasonPlayerInput[];
    readonly badgeClaims?: readonly BadgeClaimInput[];
    readonly metadata?: Readonly<Record<string, unknown>>;
}
export interface SeasonSnapshotTotals {
    readonly playerCount: number;
    readonly badgeClaimCount: number;
    readonly totalPlayerScore: string;
    readonly totalPlayerPoints: string;
    readonly totalClaimPoints: string;
}
export interface CanonicalSeasonSnapshotPayload {
    readonly schemaVersion: typeof SEASON_SNAPSHOT_SCHEMA_VERSION;
    readonly domain: typeof SEASON_SNAPSHOT_DOMAIN;
    readonly cluster: DevnetOnlyCluster;
    readonly rpcUrl?: string;
    readonly genesisHash?: string;
    readonly seasonId: string;
    readonly seasonTitle: string;
    readonly description?: string;
    readonly notes?: string;
    readonly snapshotAtMs: number;
    readonly snapshotSlot?: string;
    readonly players: readonly CanonicalSeasonPlayerEntry[];
    readonly badgeClaims: readonly CanonicalBadgeClaimEntry[];
    readonly totals: SeasonSnapshotTotals;
    readonly playersMerkleRoot: string;
    readonly badgeClaimsMerkleRoot: string;
    readonly merkleRoot: string;
    readonly metadata?: Readonly<Record<string, CanonicalJsonValue>>;
}
export interface DevnetSeasonSnapshot extends CanonicalSeasonSnapshotPayload {
    readonly digestAlgorithm: 'SHA-256';
    readonly snapshotSha256: string;
    readonly authScheme?: 'hmac-sha256';
    readonly authTag?: string;
}
export interface BuildSeasonSnapshotOptions {
    readonly hmacSecret?: string | Uint8Array;
}
export interface VerifySeasonSnapshotOptions {
    readonly cluster?: string;
    readonly rpcUrl?: string;
    readonly expectedSeasonId?: string;
    readonly hmacSecret?: string | Uint8Array;
    readonly requireHmac?: boolean;
    readonly requireCanonicalFormatting?: boolean;
}
export type SeasonSnapshotVerificationReason = 'verified' | 'invalid_json' | 'duplicate_json_key' | 'non_canonical_json' | 'invalid_shape' | 'schema_version_mismatch' | 'prototype_pollution_key' | 'disallowed_cluster' | 'disallowed_rpc_url' | 'disallowed_genesis_hash' | 'disallowed_network_marker' | 'financial_language_violation' | 'bigint_out_of_bounds' | 'bigint_overflow' | 'invalid_number' | 'invalid_wallet' | 'invalid_tx_signature' | 'invalid_nonce' | 'season_mismatch' | 'duplicate_player' | 'duplicate_claim' | 'conflicting_replay_entry' | 'non_canonical_order' | 'totals_mismatch' | 'players_merkle_root_mismatch' | 'badge_claims_merkle_root_mismatch' | 'merkle_root_mismatch' | 'invalid_digest_format' | 'snapshot_digest_mismatch' | 'hmac_secret_required' | 'invalid_hmac_format' | 'hmac_mismatch';
export interface SeasonSnapshotVerificationResult {
    readonly valid: boolean;
    readonly reason: SeasonSnapshotVerificationReason;
    readonly error?: string;
    readonly computedSnapshotSha256: string | null;
    readonly expectedSnapshotSha256: string | null;
    readonly computedMerkleRoot: string | null;
    readonly expectedMerkleRoot: string | null;
    readonly hmacVerified: boolean;
    readonly snapshot: DevnetSeasonSnapshot | null;
}
export type SeasonMerkleSiblingPosition = 'left' | 'right';
export interface SeasonMerkleProofStep {
    readonly position: SeasonMerkleSiblingPosition;
    readonly sibling: string;
}
export interface SeasonMerkleInclusionProof {
    readonly schemaVersion: typeof SEASON_SNAPSHOT_SCHEMA_VERSION;
    readonly leafDomain: string;
    readonly leaf: string;
    readonly leafHash: string;
    readonly leafIndex: number;
    readonly leafCount: number;
    readonly proof: readonly SeasonMerkleProofStep[];
    readonly root: string;
}
export type SeasonMerkleProofVerificationReason = 'verified' | 'invalid_proof' | 'schema_version_mismatch' | 'prototype_pollution_key' | 'invalid_leaf_domain' | 'invalid_proof_length' | 'invalid_sibling_order' | 'invalid_hash_format' | 'leaf_hash_mismatch' | 'root_mismatch';
export interface SeasonMerkleProofVerificationResult {
    readonly valid: boolean;
    readonly reason: SeasonMerkleProofVerificationReason;
    readonly error?: string;
    readonly computedRoot: string | null;
    readonly expectedRoot: string | null;
}
export interface SeasonPolicyScanResult {
    readonly clean: boolean;
    readonly matchedRules: readonly string[];
    readonly normalizedText: string;
}
export interface ClaimRegistryStats {
    readonly claimCount: number;
    readonly compositeCount: number;
    readonly mintNonceCount: number;
    readonly txSignatureCount: number;
}
/**
 * Normalizes untrusted text with invisible-char stripping, NFKC, combining-mark removal,
 * and Cyrillic/Greek/Latin/Armenian confusable homoglyph folding.
 */
export declare function normalizeSeasonPolicyText(raw: string): string;
/**
 * Scans text for disallowed investment / financial-return / token-yield / profit /
 * ROI / APR / APY / staking-yield / presale / airdrop-value language after full
 * NFKC + combining-mark + ZWSP + homoglyph normalization.
 */
export declare function scanSeasonFinancialLanguage(text: string): SeasonPolicyScanResult;
/**
 * Scans text for disallowed non-devnet cluster/genesis markers (mainnet, mainnet-beta,
 * testnet, localnet, mainnet/testnet genesis hashes) after Unicode/homoglyph/ZWSP folding.
 */
export declare function scanNonDevnetMarkers(text: string): SeasonPolicyScanResult;
/**
 * Strictly enforces Solana DEVNET ONLY cluster tag for season snapshots.
 * Rejects mainnet, mainnet-beta, testnet, localnet, empty/whitespace-padded strings,
 * and any Unicode/homoglyph/ZWSP-obfuscated variants.
 */
export declare function assertSeasonDevnetCluster(rawCluster: unknown, options?: {
    allowUndefinedDefault?: boolean;
}): DevnetOnlyCluster;
/**
 * Strictly enforces Solana DEVNET ONLY HTTPS RPC URLs.
 */
export declare function assertSeasonDevnetRpcUrl(rawUrl: unknown): string;
/**
 * Strictly enforces Solana DEVNET ONLY genesis hash (`EtWTRABZaYq6iMfeYKouRu166VU2xqa1wcaWoxPkrZBG`).
 * Fails closed on mainnet-beta, testnet, localnet/random, unknown, or obfuscated hashes.
 */
export declare function assertSeasonDevnetGenesisHash(rawGenesisHash: unknown): string;
/**
 * Validates `schemaVersion` strictly against `SEASON_SNAPSHOT_SCHEMA_VERSION` (`"1.0.0"`).
 */
export declare function assertValidSeasonSchemaVersion(rawVersion: unknown, options?: {
    allowUndefinedDefault?: boolean;
}): typeof SEASON_SNAPSHOT_SCHEMA_VERSION;
/**
 * Parses and validates a non-negative integer within `[min, max]` (default `[0n, MAX_SAFE_BIGINT]`).
 * Rejects negatives, overflow, NaN, Infinity, non-integer floats, unsafe JS numbers
 * (> Number.MAX_SAFE_INTEGER), non-canonical strings (signs, whitespace, leading zeros),
 * and non-numeric types.
 */
export declare function parseBoundedNonNegativeBigInt(value: unknown, field: string, bounds?: {
    readonly min?: bigint;
    readonly max?: bigint;
}): bigint;
/**
 * Deterministically serializes an already-validated canonical value into sorted-key JSON
 * using UTF-8 codepoint key order (never locale-dependent).
 */
export declare function serializeCanonicalSeasonJson(value: CanonicalJsonValue): string;
/**
 * Strict RFC 8259 JSON parser built for untrusted snapshots:
 *  - Constructs EVERY JSON object with `Object.create(null)` (zero prototype chain).
 *  - Fails closed at parse time on `__proto__`, `constructor`, or `prototype` keys.
 *  - Fails closed at parse time on duplicate keys in the same JSON object (defeats
 *    parser-differential smuggling such as `{"cluster":"mainnet","cluster":"devnet"}`).
 *  - Enforces maximum byte size, nesting depth, and node counts.
 *  - Rejects lone UTF-16 surrogates and non-finite/unsafe numbers.
 */
export declare function parseCanonicalJsonStrict(rawJson: string): unknown;
/**
 * Computes a domain-separated SHA-256 leaf digest:
 * `SHA-256(0x00 || UTF8(leafDomain) || 0x00 || UTF8(leaf))`.
 */
export declare function computeSeasonMerkleLeafHash(leaf: string, leafDomain?: string): string;
/**
 * Computes a domain-separated SHA-256 internal pair node digest:
 * `SHA-256(0x01 || UTF8(SEASON_SNAPSHOT_MERKLE_NODE_DOMAIN) || 0x00 || left32 || right32)`.
 */
export declare function computeSeasonMerkleNodeHash(leftHex: string, rightHex: string): string;
/**
 * Computes a domain-separated SHA-256 odd-leaf/odd-node promotion digest:
 * `SHA-256(0x03 || UTF8(SEASON_SNAPSHOT_MERKLE_ODD_DOMAIN) || 0x00 || child32)`.
 *
 * Unlike trailing-leaf duplication (`Pair(x, x)`), using a dedicated `0x03` prefix
 * eliminates CVE-2012-2459 duplication malleability AND binds tree arity (`leafCount`)
 * directly into the Merkle root so rightmost promoted leaves cannot be spoofed at a
 * smaller tree size.
 */
export declare function computeSeasonMerkleOddHash(childHex: string): string;
/**
 * Computes the domain-separated empty Merkle root for a given leaf domain:
 * `SHA-256(0x02 || UTF8(SEASON_SNAPSHOT_MERKLE_EMPTY_DOMAIN) || 0x00 || UTF8(leafDomain))`.
 */
export declare function computeSeasonMerkleEmptyRoot(leafDomain?: string): string;
/**
 * Computes a deterministic domain-separated SHA-256 Merkle root over an ordered array
 * of canonical leaf strings with explicit `0x03` odd-node domain separation.
 */
export declare function computeSeasonMerkleRoot(leaves: readonly string[], leafDomain?: string): string;
/**
 * Generates a deterministic Merkle inclusion proof for `leaves[leafIndex]`.
 */
export declare function generateSeasonMerkleProof(leaves: readonly string[], leafIndex: number, leafDomain?: string): SeasonMerkleInclusionProof;
/**
 * Verifies a `SeasonMerkleInclusionProof` against an expected Merkle root (and optional
 * expected leaf domain) using constant-time SHA-256 comparison. Never throws on malformed
 * proof objects.
 */
export declare function verifySeasonMerkleProof(proofInput: unknown, expectedRoot: string, expectedLeafDomain?: string): SeasonMerkleProofVerificationResult;
/**
 * Deterministic total-order comparator for season player standings:
 *   1. score (BigInt) DESC
 *   2. points (BigInt) DESC
 *   3. wallet UTF-8 codepoint ASC (unique)
 */
export declare function compareSeasonPlayers(a: Pick<CanonicalSeasonPlayerEntry, 'score' | 'points' | 'wallet'>, b: Pick<CanonicalSeasonPlayerEntry, 'score' | 'points' | 'wallet'>): number;
/**
 * Deterministic total-order comparator for devnet badge claims:
 *   1. claimedAtMs ASC
 *   2. wallet UTF-8 codepoint ASC
 *   3. badgeId UTF-8 codepoint ASC
 *   4. claimId UTF-8 codepoint ASC (unique)
 */
export declare function compareBadgeClaims(a: Pick<CanonicalBadgeClaimEntry, 'claimedAtMs' | 'wallet' | 'badgeId' | 'claimId'>, b: Pick<CanonicalBadgeClaimEntry, 'claimedAtMs' | 'wallet' | 'badgeId' | 'claimId'>): number;
/** Serializes a canonical player entry into its deterministic Merkle leaf JSON string. */
export declare function serializeCanonicalPlayerLeaf(entry: CanonicalSeasonPlayerEntry): string;
/** Serializes a canonical badge-claim entry into its deterministic Merkle leaf JSON string. */
export declare function serializeCanonicalBadgeClaimLeaf(entry: CanonicalBadgeClaimEntry): string;
/**
 * Builds a deterministic, immutable, Solana Devnet Season Snapshot & Badge-Claim Export
 * with canonical sorting, duplicate-claim / double-mint prevention, BigInt bounds
 * enforcement, domain-separated Merkle roots, SHA-256 snapshot digest, and optional
 * HMAC-SHA256 authentication tag.
 */
export declare function buildSeasonSnapshot(input: SeasonSnapshotInput, options?: BuildSeasonSnapshotOptions): DevnetSeasonSnapshot;
/**
 * Serializes a validated `DevnetSeasonSnapshot` into its byte-deterministic sorted-key
 * Canonical JSON export string.
 */
export declare function serializeSeasonSnapshotExport(snapshot: DevnetSeasonSnapshot): string;
/**
 * Generates a Merkle inclusion proof for a player wallet inside a `DevnetSeasonSnapshot`.
 */
export declare function generatePlayerInclusionProof(snapshot: DevnetSeasonSnapshot, wallet: string): SeasonMerkleInclusionProof;
/**
 * Generates a Merkle inclusion proof for a badge claim (`claimId`) inside a `DevnetSeasonSnapshot`.
 */
export declare function generateBadgeClaimInclusionProof(snapshot: DevnetSeasonSnapshot, claimId: string): SeasonMerkleInclusionProof;
/**
 * Verifies a player inclusion proof against a `DevnetSeasonSnapshot` or hex `playersMerkleRoot`.
 */
export declare function verifyPlayerInclusionProof(proof: unknown, snapshotOrRoot: DevnetSeasonSnapshot | string): SeasonMerkleProofVerificationResult;
/**
 * Verifies a badge-claim inclusion proof against a `DevnetSeasonSnapshot` or hex `badgeClaimsMerkleRoot`.
 */
export declare function verifyBadgeClaimInclusionProof(proof: unknown, snapshotOrRoot: DevnetSeasonSnapshot | string): SeasonMerkleProofVerificationResult;
/**
 * Independently verifies a `DevnetSeasonSnapshot` object fail-closed without throwing on
 * untrusted/tampered snapshots. (Misconfigured verifier options throw immediately.)
 */
export declare function verifySeasonSnapshot(rawSnapshot: unknown, options?: VerifySeasonSnapshotOptions): SeasonSnapshotVerificationResult;
/**
 * Parses a raw JSON export string using the strict null-prototype RFC 8259 parser
 * (rejecting `__proto__`/`constructor`/`prototype` keys and duplicate object keys at
 * parse time) and verifies the resulting Devnet Season Snapshot fail-closed.
 */
export declare function verifySeasonSnapshotJson(rawJson: unknown, options?: VerifySeasonSnapshotOptions): SeasonSnapshotVerificationResult;
/**
 * Stateful null-prototype registry that enforces cross-batch / cross-snapshot
 * anti-double-mint invariants on Solana Devnet:
 *  - Rejects duplicate `claimId` (distinguishing exact replay vs conflicting replay)
 *  - Rejects duplicate `(wallet, seasonId, badgeId)` composite keys
 *  - Rejects duplicate `mintNonce`
 *  - Rejects duplicate `txSignature`
 */
export declare class DevnetBadgeClaimRegistry {
    private readonly claimsById;
    private readonly claimIdByComposite;
    private readonly claimIdByMintNonce;
    private readonly claimIdByTxSignature;
    private claimCount;
    private compositeCount;
    private mintNonceCount;
    private txSignatureCount;
    constructor();
    hasClaimId(claimId: string): boolean;
    hasCompositeClaim(wallet: string, seasonId: string, badgeId: string): boolean;
    hasMintNonce(mintNonce: string): boolean;
    hasTxSignature(txSignature: string): boolean;
    getStats(): ClaimRegistryStats;
    /**
     * Validates and atomically records a single badge claim. Fails closed without mutating
     * state if ANY duplicate or conflicting replay invariant is violated.
     */
    recordClaim(rawClaim: BadgeClaimInput | CanonicalBadgeClaimEntry): CanonicalBadgeClaimEntry;
    /**
     * Verifies an entire `DevnetSeasonSnapshot` and atomically records all of its badge
     * claims (all-or-nothing: if any claim conflicts, the registry is left unmodified).
     */
    recordSnapshot(snapshot: DevnetSeasonSnapshot, options?: VerifySeasonSnapshotOptions): readonly CanonicalBadgeClaimEntry[];
}
