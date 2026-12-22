/**
 * Proof-of-Matchday: Isomorphic Canonical Replay Transcript & SHA-256 Verifier
 * ----------------------------------------------------------------------------
 * Shared zero-dependency specification across @goalchain/sdk, goalchain_oracle,
 * goalchain_api, and goalchain_webapp.
 *
 * Canonical transcript format (v1):
 *   goalchain:proof-of-matchday:v1
 *   seed=<uint32>
 *   cfg=<matchDuration>:<tickRate>:<eventProbability>
 *   events=<count>
 *   <id>:<tick>:<type>:<team>:<playerId>
 *   ...
 *
 * Hashing works identically in Browser/WebWorker (WebCrypto SubtleCrypto)
 * and Node.js (WebCrypto or dynamic node:crypto fallback) with zero external deps.
 */
export declare const REPLAY_PROOF_VERSION: 1;
export declare const REPLAY_PROOF_DOMAIN: "goalchain:proof-of-matchday:v1";
export declare const MAX_REPLAY_EVENTS = 100000;
export declare const MAX_UINT32 = 4294967295;
export interface ReplayConfigInput {
    matchDuration?: number;
    tickRate?: number;
    eventProbability?: number;
    commentaryInterval?: number;
    seed?: number;
}
export interface NormalizedReplayConfig {
    matchDuration: number;
    tickRate: number;
    eventProbability: number;
}
export interface ReplayEventInput {
    id: number;
    tick?: number;
    minute?: number;
    second?: number;
    type: string;
    team: 'home' | 'away' | string;
    playerId?: string | null;
}
export interface ReplayProofInput {
    seed: number;
    config?: ReplayConfigInput | null;
    events: readonly ReplayEventInput[];
}
export interface VerifyReplayProofInput extends ReplayProofInput {
    expectedRoot: string;
}
export interface CanonicalTranscriptResult {
    version: typeof REPLAY_PROOF_VERSION;
    domain: typeof REPLAY_PROOF_DOMAIN;
    seed: number;
    config: NormalizedReplayConfig;
    eventCount: number;
    lines: string[];
    transcript: string;
    transcriptBytes: number;
}
export type ReplayVerificationReason = 'verified' | 'root_mismatch' | 'invalid_expected_root' | 'invalid_input';
export interface ReplayProofVerification {
    valid: boolean;
    reason: ReplayVerificationReason;
    computedRoot: string | null;
    expectedRoot: string | null;
    eventCount: number;
    transcriptBytes: number;
    error?: string;
}
export interface ReplayProofCommitment {
    version: typeof REPLAY_PROOF_VERSION;
    domain: typeof REPLAY_PROOF_DOMAIN;
    algorithm: 'SHA-256';
    seed: number;
    config: NormalizedReplayConfig;
    eventCount: number;
    transcriptBytes: number;
    replayRoot: string;
    replayRootBytes: Uint8Array;
}
/**
 * Validates and normalizes a uint32 deterministic RNG seed.
 */
export declare function normalizeReplaySeed(seed: unknown): number;
/**
 * Normalizes simulation configuration fields that affect match determinism.
 * Excludes UI-only throttling (`commentaryInterval`) so presentation intervals
 * never alter cryptographic matchday proofs.
 */
export declare function normalizeReplayConfig(config?: ReplayConfigInput | null): NormalizedReplayConfig;
/**
 * Resolves the canonical integer tick for a match event:
 * - Uses explicit non-negative integer `tick` when supplied (and enforces parity if `minute`/`second` also exist).
 * - Otherwise derives exact match seconds `minute * 60 + second` with strict `0 <= second <= 59`.
 */
export declare function resolveCanonicalEventTick(event: ReplayEventInput): number;
/**
 * Formats a single match event into the canonical `id:tick:type:team:playerId` record.
 */
export declare function formatCanonicalEventLine(event: ReplayEventInput): string;
/**
 * Builds the deterministic canonical Proof-of-Matchday transcript over
 * `{ seed, config, events }`.
 */
export declare function buildCanonicalEventTranscript(input: ReplayProofInput): CanonicalTranscriptResult;
/**
 * Converts a validated 64-char SHA-256 hex digest into a 32-byte Uint8Array
 * suitable for Solana Devnet `[u8; 32]` account commitments.
 */
export declare function hexToBytes32(hex: string): Uint8Array;
/**
 * Checks whether a value is a well-formed 64-character SHA-256 hex string.
 */
export declare function isValidReplayRoot(value: unknown): value is string;
/**
 * Constant-time comparison of two equal-length hex digests (browser & Node safe).
 */
export declare function constantTimeEqualHex(a: string, b: string): boolean;
/**
 * Isomorphic zero-dependency SHA-256 hex digest:
 * uses WebCrypto SubtleCrypto when available (Browser, WebWorker, Node 19+)
 * and falls back cleanly to `node:crypto` on Node environments without WebCrypto.
 */
export declare function sha256Hex(input: string): Promise<string>;
/**
 * Computes the canonical SHA-256 hex replay root for `{ seed, config, events }`.
 */
export declare function computeReplayRoot(input: ReplayProofInput): Promise<string>;
/**
 * Builds a complete replay proof commitment including 32-byte digest bytes.
 */
export declare function createReplayProofCommitment(input: ReplayProofInput): Promise<ReplayProofCommitment>;
/**
 * Verifies a Proof-of-Matchday claim `{ seed, config, events, expectedRoot }`
 * using constant-time SHA-256 root comparison. Never throws on tampered/malformed
 * verification inputs; returns a structured diagnostic result.
 */
export declare function verifyReplayProof(input: VerifyReplayProofInput): Promise<ReplayProofVerification>;
