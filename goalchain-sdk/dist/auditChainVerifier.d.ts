/**
 * GoalChain Devnet Deterministic Event-Log & Audit-Trail Hash-Chain Verifier
 * --------------------------------------------------------------------------
 * Pure, offline-testable deterministic SHA-256 hash-chain builder, verifier,
 * and canonical digest exporter for Solana Devnet event logs and audit trails.
 *
 * Hard Guarantees:
 *  - Deterministic SHA-256 hash-chain continuity powered by Node's `node:crypto`
 *    (`createHash('sha256')` & `timingSafeEqual`) with explicit domain separation.
 *  - Strict monotonic sequence (`0, 1, ..., N-1`) and monotonically non-decreasing
 *    safe-integer timestamps with optional drift and window bounds.
 *  - Tamper, gap, duplicate, rollback, fork (`prevHash` re-branching), headHash,
 *    entryCount, and chainDigest detection.
 *  - TOCTOU getter/setter rejection + single-read null-prototype snapshots,
 *    Symbol-key rejection, prototype-pollution key rejection (including ZWSP &
 *    Unicode/homoglyph variants), and strict BigInt u64 bounds `[0n, 2^64 - 1]`.
 *  - Strict Solana DEVNET ONLY network enforcement (`"devnet"` only; blocks
 *    mainnet, mainnet-beta, testnet, localnet, and obfuscated markers) and
 *    zero-investment / financial-return / ROI / yield / APY / profit / token-sale
 *    fail-closed guards across all strings (NFKC, ZWSP, combining marks, and
 *    Cyrillic / Greek / Armenian / small-caps homoglyph folding).
 */
export declare const AUDIT_CHAIN_SCHEMA_VERSION: "1.0.0";
export declare const AUDIT_CHAIN_NETWORK: "devnet";
export declare const AUDIT_CHAIN_GENESIS_DOMAIN: "goalchain:devnet-audit-genesis:v1";
export declare const AUDIT_CHAIN_ENTRY_DOMAIN: "goalchain:devnet-audit-entry:v1";
export declare const AUDIT_CHAIN_DIGEST_DOMAIN: "goalchain:devnet-audit-chain:v1";
export declare const AUDIT_CHAIN_MIN_U64 = 0n;
export declare const AUDIT_CHAIN_MAX_U64: bigint;
export declare const AUDIT_CHAIN_MAX_ENTRIES: 10000;
export declare const AUDIT_CHAIN_MAX_PAYLOAD_DEPTH: 8;
export declare const AUDIT_CHAIN_MAX_PAYLOAD_KEYS: 64;
export declare const AUDIT_CHAIN_MAX_PAYLOAD_ARRAY_LENGTH: 128;
export declare const AUDIT_CHAIN_MAX_PAYLOAD_NODES: 512;
export declare const AUDIT_CHAIN_MAX_STRING_LENGTH: 1024;
export declare const AUDIT_CHAIN_MAX_IDENTIFIER_LENGTH: 128;
export type AuditNetwork = typeof AUDIT_CHAIN_NETWORK;
export type AuditU64Input = bigint | number | string;
export type CanonicalAuditPayloadPrimitive = string | number | boolean | bigint | null;
export type CanonicalAuditPayloadValue = CanonicalAuditPayloadPrimitive | readonly CanonicalAuditPayloadValue[] | {
    readonly [key: string]: CanonicalAuditPayloadValue;
};
export type AuditFindingSeverity = 'P0' | 'P1' | 'P2';
export type AuditFindingCode = 'INVALID_INPUT' | 'SCHEMA_VERSION_MISMATCH' | 'NON_DEVNET_NETWORK' | 'FINANCIAL_LANGUAGE_VIOLATION' | 'ACCESSOR_PROPERTY_REJECTED' | 'SYMBOL_KEY_REJECTED' | 'PROTOTYPE_POLLUTION_REJECTED' | 'BIGINT_BOUNDS_VIOLATION' | 'AMOUNT_OVERFLOW' | 'TOTAL_AMOUNT_MISMATCH' | 'INVALID_TIMESTAMP' | 'TIMESTAMP_REGRESSION' | 'TIMESTAMP_DRIFT_EXCEEDED' | 'TIMESTAMP_OUT_OF_BOUNDS' | 'INVALID_HASH_FORMAT' | 'GENESIS_HASH_MISMATCH' | 'ENTRY_HASH_MISMATCH' | 'PREV_HASH_CONTINUITY_BROKEN' | 'FORK_DETECTED' | 'INVALID_SEQUENCE' | 'SEQUENCE_GAP' | 'SEQUENCE_DUPLICATE' | 'SEQUENCE_ROLLBACK' | 'ENTRY_COUNT_MISMATCH' | 'HEAD_HASH_MISMATCH' | 'CHAIN_DIGEST_MISMATCH' | 'CHAIN_ID_MISMATCH' | 'NETWORK_MISMATCH' | 'INVALID_PAYLOAD';
export declare class AuditChainError extends Error {
    readonly code: AuditFindingCode;
    readonly field?: string;
    readonly details?: Readonly<Record<string, unknown>>;
    constructor(code: AuditFindingCode, message: string, field?: string, details?: Record<string, unknown>);
}
export interface AuditGenesisInput {
    readonly network?: string;
    readonly chainId: string;
    readonly genesisSeed?: string;
}
export interface AuditEntryHashInput {
    readonly network: AuditNetwork | string;
    readonly chainId: string;
    readonly seq: number;
    readonly timestampMs: number;
    readonly prevHash: string;
    readonly eventType: string;
    readonly actor: string;
    readonly amountLamports?: AuditU64Input;
    readonly payload?: Readonly<Record<string, unknown>>;
    readonly entryHash?: string;
}
export interface AuditEventInput {
    readonly timestampMs: number;
    readonly eventType: string;
    readonly actor: string;
    readonly amountLamports?: AuditU64Input;
    readonly payload?: Readonly<Record<string, unknown>>;
}
export interface BuildAuditChainInput {
    readonly schemaVersion?: string;
    readonly network?: string;
    readonly chainId: string;
    readonly genesisSeed?: string;
    readonly rpcUrl?: string;
    readonly entries: readonly AuditEventInput[];
}
export interface AuditEntry {
    readonly network: AuditNetwork;
    readonly chainId: string;
    readonly seq: number;
    readonly timestampMs: number;
    readonly prevHash: string;
    readonly eventType: string;
    readonly actor: string;
    readonly amountLamports?: bigint;
    readonly payload: Readonly<Record<string, CanonicalAuditPayloadValue>>;
    readonly entryHash: string;
}
export interface DevnetAuditChain {
    readonly schemaVersion: typeof AUDIT_CHAIN_SCHEMA_VERSION;
    readonly network: AuditNetwork;
    readonly chainId: string;
    readonly genesisSeed?: string;
    readonly rpcUrl?: string;
    readonly entryCount: number;
    readonly genesisHash: string;
    readonly headHash: string;
    readonly totalAmountLamports: bigint;
    readonly chainDigestSha256: string;
    readonly entries: readonly AuditEntry[];
}
export interface VerifyAuditChainOptions {
    readonly expectedChainId?: string;
    readonly expectedGenesisHash?: string;
    readonly minTimestampMs?: number;
    readonly maxTimestampMs?: number;
    readonly maxStepDeltaMs?: number;
    readonly maxDriftMs?: number;
    readonly referenceNowMs?: number;
}
export interface AuditVerificationFinding {
    readonly code: AuditFindingCode;
    readonly severity: AuditFindingSeverity;
    readonly field: string;
    readonly seq?: number;
    readonly message: string;
    readonly details?: Readonly<Record<string, unknown>>;
}
export interface AuditChainVerificationReport {
    readonly ok: boolean;
    readonly verdict: 'PASS' | 'FAIL';
    readonly schemaVersion: string | null;
    readonly network: string | null;
    readonly chainId: string | null;
    readonly entryCount: number;
    readonly genesisHash: string | null;
    readonly headHash: string | null;
    readonly totalAmountLamports: bigint;
    readonly chainDigestSha256: string | null;
    readonly findings: readonly AuditVerificationFinding[];
}
/**
 * Strictly validates that `network` is Solana `"devnet"` ONLY.
 * Rejects `mainnet`, `mainnet-beta`, `testnet`, `localnet`, blank/padded strings,
 * non-ASCII/homoglyph/ZWSP variants, and non-strings.
 */
export declare function assertAuditDevnetNetwork(value: unknown, field?: string): AuditNetwork;
/**
 * Strictly validates an unsigned 64-bit integer within `[0n, (1n << 64n) - 1n]`.
 * Rejects booleans, NaN, Infinity, -Infinity, floats, -0, unsafe JS integers,
 * negative numbers/bigints, overflow values, and non-canonical strings.
 */
export declare function parseAuditU64(value: unknown, field: string): bigint;
/**
 * Computes the deterministic SHA-256 genesis hash for a Devnet audit chain.
 */
export declare function computeAuditGenesisHash(input: AuditGenesisInput): string;
/**
 * Computes the canonical, deterministic SHA-256 digest for a single Devnet audit entry
 * over domain-separated fields (`network`, `chainId`, `seq`, `timestampMs`, `prevHash`,
 * `eventType`, `actor`, optional `amountLamports` BigInt u64, and `payload`).
 */
export declare function computeAuditEntryHash(entry: AuditEntryHashInput): string;
/**
 * Builds a deterministic, sealed Solana Devnet audit chain starting from a
 * deterministic genesis hash, assigning sequential `seq` (`0..N-1`) and linking
 * `prevHash` -> `entryHash` across every event.
 */
export declare function buildAuditChain(input: BuildAuditChainInput): DevnetAuditChain;
/**
 * Fail-closed verifier for a GoalChain Devnet audit chain.
 * Never throws on untrusted/tampered/hostile inputs; always returns a structured
 * `{ ok, verdict: "PASS" | "FAIL", network, entryCount, genesisHash, headHash, chainDigestSha256, findings }`.
 */
export declare function verifyAuditChain(chain: unknown, options?: VerifyAuditChainOptions): AuditChainVerificationReport;
/**
 * Exports a deterministic, canonical sorted-key JSON summary for a verified
 * Devnet audit chain. Operates solely on the single-read verified snapshot
 * (defeating TOCTOU Proxy/getter mutation) and fails closed by throwing
 * `AuditChainError` if verification fails.
 */
export declare function exportAuditChainDigest(chain: DevnetAuditChain): string;
