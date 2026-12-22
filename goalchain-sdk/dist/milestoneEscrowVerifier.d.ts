/**
 * GoalChain Devnet Deterministic Milestone Escrow & Reward-Claim State-Machine Verifier
 * -------------------------------------------------------------------------------------
 * Pure, offline-testable deterministic SHA-256 canonical digest builder and fail-closed
 * state-machine verifier for Solana Devnet achievement-milestone escrow ledgers.
 *
 * Hard Guarantees:
 *  - Strictly Solana DEVNET ONLY (`cluster` / `network` === `"devnet"` strictly; rejects
 *    mainnet, mainnet-beta, testnet, localnet, and Unicode/ZWSP/homoglyph variants).
 *  - Zero-investment / zero-financial-return / zero-token-sale / zero-securities policy
 *    scanner across all string keys and values (NFKC, invisible format chars, combining
 *    marks, and Cyrillic / Greek / Armenian / small-caps homoglyph folding).
 *  - Monotonic achievement-milestone state machine with strict terminal states:
 *      Allowed ONLY: `pending -> verified`, `verified -> claimed`,
 *                    `pending -> expired`, `verified -> expired`.
 *      Terminal states (`claimed`, `expired`) cannot transition further.
 *  - Ledger-wide idempotency-key replay protection and duplicate reward-claim rejection.
 *  - Strict 64-char lowercase hex SHA-256 validation, strict canonical Solana Base58
 *    pubkey validation (32-44 Base58 chars, no 0/O/I/l, 32-byte PublicKey roundtrip),
 *    strict finite safe non-negative integer timestamps (monotonic non-decreasing per
 *    milestone), and strict u64 BigInt bounds `[0n, 2^64 - 1]`.
 *  - Single-read TOCTOU-safe snapshotting with Proxy, getter/setter accessor, Symbol-key,
 *    non-plain-object, sparse-array, and prototype-pollution rejection.
 *  - Deterministic SHA-256 canonical digest powered by Node's `node:crypto`
 *    (`createHash('sha256')` & `timingSafeEqual`) with explicit domain separation.
 */
export declare const MILESTONE_ESCROW_SCHEMA_VERSION: "1.0.0";
export declare const MILESTONE_ESCROW_CLUSTER: "devnet";
export declare const MILESTONE_ESCROW_DIGEST_DOMAIN: "goalchain:devnet-milestone-escrow:v1";
export declare const MILESTONE_ESCROW_STATES: readonly ["pending", "verified", "claimed", "expired"];
export declare const MILESTONE_ESCROW_TERMINAL_STATES: readonly ["claimed", "expired"];
export declare const MILESTONE_ESCROW_MIN_U64 = 0n;
export declare const MILESTONE_ESCROW_MAX_U64: bigint;
export declare const MILESTONE_ESCROW_MAX_MILESTONES: 10000;
export declare const MILESTONE_ESCROW_MAX_TRANSITIONS: 50000;
export declare const MILESTONE_ESCROW_MAX_METADATA_DEPTH: 8;
export declare const MILESTONE_ESCROW_MAX_METADATA_KEYS: 64;
export declare const MILESTONE_ESCROW_MAX_METADATA_ARRAY_LENGTH: 128;
export declare const MILESTONE_ESCROW_MAX_METADATA_NODES: 512;
export declare const MILESTONE_ESCROW_MAX_STRING_LENGTH: 1024;
export declare const MILESTONE_ESCROW_MAX_IDENTIFIER_LENGTH: 128;
export declare const MILESTONE_ESCROW_MAX_IDEMPOTENCY_KEY_LENGTH: 128;
export type MilestoneCluster = typeof MILESTONE_ESCROW_CLUSTER;
export type MilestoneState = (typeof MILESTONE_ESCROW_STATES)[number];
export type MilestoneTerminalState = (typeof MILESTONE_ESCROW_TERMINAL_STATES)[number];
export type MilestoneU64Input = bigint | number | string;
export type CanonicalMilestoneMetadataPrimitive = string | number | boolean | bigint | null;
export type CanonicalMilestoneMetadataValue = CanonicalMilestoneMetadataPrimitive | readonly CanonicalMilestoneMetadataValue[] | {
    readonly [key: string]: CanonicalMilestoneMetadataValue;
};
export type MilestoneEscrowFindingSeverity = 'P0' | 'P1' | 'P2';
export type MilestoneEscrowFindingCode = 'INVALID_INPUT' | 'SCHEMA_VERSION_MISMATCH' | 'NON_DEVNET_NETWORK' | 'FINANCIAL_LANGUAGE_VIOLATION' | 'ACCESSOR_PROPERTY_REJECTED' | 'SYMBOL_KEY_REJECTED' | 'PROTOTYPE_POLLUTION_REJECTED' | 'PROXY_OBJECT_REJECTED' | 'INVALID_PUBKEY' | 'INVALID_HASH_FORMAT' | 'INVALID_TIMESTAMP' | 'INVALID_EXPIRY_WINDOW' | 'TIMESTAMP_BEFORE_CREATION' | 'TIMESTAMP_REGRESSION' | 'TIMESTAMP_OUT_OF_BOUNDS' | 'BIGINT_BOUNDS_VIOLATION' | 'ZERO_REWARD_LAMPORTS' | 'REWARD_LAMPORTS_MISMATCH' | 'REWARD_OVERFLOW' | 'DUPLICATE_MILESTONE_ID' | 'UNKNOWN_MILESTONE_ID' | 'INVALID_INITIAL_STATE' | 'INVALID_STATE' | 'INVALID_STATE_TRANSITION' | 'TERMINAL_STATE_TRANSITION' | 'DUPLICATE_CLAIM_REJECTED' | 'INVALID_IDEMPOTENCY_KEY' | 'DUPLICATE_IDEMPOTENCY_KEY' | 'MISSING_VERIFIER_REFERENCE' | 'PROOF_HASH_MISMATCH' | 'VERIFY_AFTER_EXPIRY' | 'CLAIM_AFTER_EXPIRY' | 'PREMATURE_EXPIRY' | 'CLAIMANT_PUBKEY_MISMATCH' | 'LEDGER_ID_MISMATCH' | 'ESCROW_PUBKEY_MISMATCH' | 'AUTHORITY_PUBKEY_MISMATCH' | 'LEDGER_DIGEST_MISMATCH' | 'INVALID_METADATA';
export declare class MilestoneEscrowError extends Error {
    readonly code: MilestoneEscrowFindingCode;
    readonly field?: string;
    readonly details?: Readonly<Record<string, unknown>>;
    constructor(code: MilestoneEscrowFindingCode, message: string, field?: string, details?: Record<string, unknown>);
}
export interface MilestoneDefinitionInput {
    readonly milestoneId: string;
    readonly title: string;
    readonly description?: string;
    readonly achievementKey?: string;
    readonly rewardLamports: MilestoneU64Input;
    readonly createdAtMs: number;
    readonly expiresAtMs: number;
    readonly claimantPubkey?: string;
    readonly proofCommitmentSha256?: string;
    readonly initialState?: MilestoneState | string;
    readonly cluster?: string;
    readonly network?: string;
    readonly metadata?: Readonly<Record<string, unknown>>;
}
export interface MilestoneTransitionInput {
    readonly idempotencyKey: string;
    readonly milestoneId: string;
    readonly fromState: MilestoneState | string;
    readonly toState: MilestoneState | string;
    readonly timestampMs: number;
    readonly proofHashSha256?: string;
    readonly verifierPubkey?: string;
    readonly verifierRef?: string;
    readonly claimantPubkey?: string;
    readonly rewardLamports?: MilestoneU64Input;
    readonly claimProofSha256?: string;
    readonly reason?: string;
    readonly cluster?: string;
    readonly network?: string;
    readonly metadata?: Readonly<Record<string, unknown>>;
}
export interface MilestoneEscrowLedgerInput {
    readonly schemaVersion?: string;
    readonly ledgerId: string;
    readonly cluster?: MilestoneCluster | string;
    readonly network?: MilestoneCluster | string;
    readonly rpcUrl?: string;
    readonly escrowPubkey: string;
    readonly authorityPubkey: string;
    readonly title?: string;
    readonly description?: string;
    readonly milestones: readonly MilestoneDefinitionInput[];
    readonly transitions: readonly MilestoneTransitionInput[];
    readonly ledgerDigestSha256?: string;
}
export interface VerifyMilestoneEscrowOptions {
    readonly expectedLedgerId?: string;
    readonly expectedEscrowPubkey?: string;
    readonly expectedAuthorityPubkey?: string;
    readonly expectedLedgerDigestSha256?: string;
    readonly minTimestampMs?: number;
    readonly maxTimestampMs?: number;
    readonly requireGlobalMonotonicTimestamps?: boolean;
}
export interface MilestoneEscrowFinding {
    readonly code: MilestoneEscrowFindingCode;
    readonly severity: MilestoneEscrowFindingSeverity;
    readonly field: string;
    readonly milestoneId?: string;
    readonly transitionIndex?: number;
    readonly message: string;
    readonly details?: Readonly<Record<string, unknown>>;
}
export interface MilestoneEscrowVerificationReport {
    readonly ok: boolean;
    readonly verdict: 'PASS' | 'FAIL';
    readonly schemaVersion: string | null;
    readonly cluster: string | null;
    readonly network: string | null;
    readonly ledgerId: string | null;
    readonly escrowPubkey: string | null;
    readonly authorityPubkey: string | null;
    readonly milestoneCount: number;
    readonly transitionCount: number;
    readonly finalStates: Readonly<Record<string, MilestoneState>>;
    readonly totalEscrowLamports: bigint;
    readonly totalClaimedLamports: bigint;
    readonly totalExpiredLamports: bigint;
    readonly ledgerDigestSha256: string | null;
    readonly findings: readonly MilestoneEscrowFinding[];
}
/**
 * Strictly validates that `cluster` / `network` is Solana `"devnet"` ONLY.
 * Rejects `mainnet`, `mainnet-beta`, `testnet`, `localnet`, padded/cased strings,
 * Unicode/homoglyph/ZWSP variants, and non-strings.
 */
export declare function assertMilestoneDevnetCluster(value: unknown, field?: string): MilestoneCluster;
/**
 * Strictly validates an unsigned 64-bit integer within `[0n, (1n << 64n) - 1n]`.
 * Rejects booleans, NaN, Infinity, -Infinity, floats, -0, unsafe JS integers,
 * negative numbers/bigints, overflow values, and non-canonical strings.
 */
export declare function parseMilestoneU64(value: unknown, field: string): bigint;
/**
 * Strictly validates a canonical Solana Base58 public key (32-44 Base58 chars,
 * alphabet `[1-9A-HJ-NP-Za-km-z]` with no `0/O/I/l`, exact 32-byte PublicKey roundtrip).
 */
export declare function validateMilestonePubkey(value: unknown, field: string): string;
/**
 * Pure monotonic state-machine transition predicate.
 * Allowed transitions ONLY:
 *  - `pending -> verified`
 *  - `verified -> claimed`
 *  - `pending -> expired`
 *  - `verified -> expired`
 * Terminal states (`claimed`, `expired`) have zero outgoing transitions.
 */
export declare function isAllowedMilestoneTransition(fromState: MilestoneState, toState: MilestoneState): boolean;
/**
 * Computes the deterministic SHA-256 canonical digest over a valid Solana Devnet
 * achievement-milestone escrow and reward-claim ledger.
 * Fails closed by throwing `MilestoneEscrowError` if any security, policy, input,
 * or state-machine invariant fails.
 */
export declare function computeMilestoneEscrowDigest(input: MilestoneEscrowLedgerInput): string;
/**
 * Fail-closed verifier for a GoalChain Devnet achievement-milestone escrow &
 * reward-claim state-machine ledger.
 * Never throws on untrusted/tampered/hostile inputs; always returns a frozen report:
 * `{ ok, verdict: "PASS" | "FAIL", cluster, milestoneCount, transitionCount, finalStates, ledgerDigestSha256, findings, ... }`.
 */
export declare function verifyMilestoneEscrowLedger(input: unknown, options?: VerifyMilestoneEscrowOptions): MilestoneEscrowVerificationReport;
/**
 * Exports a deterministic, canonical sorted-key JSON summary string for a Devnet
 * milestone escrow ledger verification result, including
 * `{ ok, verdict: "PASS" | "FAIL", cluster, milestoneCount, transitionCount, finalStates, ledgerDigestSha256, findings }`.
 * Operates solely on the single-read verified snapshot (defeating TOCTOU mutation)
 * and fails closed with `ledgerDigestSha256: null` and structured `findings` if invalid.
 */
export declare function exportMilestoneEscrowSummary(input: unknown, options?: VerifyMilestoneEscrowOptions): string;
