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
/** Max chars of a malformed `expectedRoot` echoed back in diagnostics (prevents reflection amplification). */
export declare const MAX_REPORTED_ROOT_PREVIEW = 80;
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
    /** Optional claimed final score; rejected with `score_mismatch` unless it equals the GOAL-derived score. */
    expectedScore?: ReplayScore | null;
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
export type ReplayVerificationReason = 'verified' | 'root_mismatch' | 'score_mismatch' | 'invalid_expected_root' | 'invalid_input';
export interface ReplayScore {
    home: number;
    away: number;
}
export interface ReplayProofVerification {
    valid: boolean;
    reason: ReplayVerificationReason;
    computedRoot: string | null;
    expectedRoot: string | null;
    eventCount: number;
    transcriptBytes: number;
    /**
     * Score derived from the committed `GOAL` events. The SHA-256 root binds this score;
     * any out-of-band `score` field in a proof bundle is NOT bound and must be ignored
     * unless it matches `derivedScore` (see `expectedScore`).
     */
    derivedScore: ReplayScore | null;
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
export declare const DEFAULT_REPLAY_CONFIG: Readonly<NormalizedReplayConfig>;
/**
 * STRICT canonical normalization of the simulation configuration fields that affect
 * match determinism (used by every transcript / verification path).
 *
 * - Absent fields take `DEFAULT_REPLAY_CONFIG` values (semantic equivalence by design).
 * - Present-but-invalid fields (NaN, ±Infinity, non-number, out of range) THROW instead of
 *   being silently defaulted/clamped, so `{ matchDuration: -5 }` can never alias a proof
 *   committed with `{ matchDuration: 45 }` (config aliasing / non-canonical acceptance).
 * - Only own properties are read (inherited / prototype-polluted keys are ignored).
 * - UI-only throttling (`commentaryInterval`) is excluded so presentation intervals never
 *   alter cryptographic matchday proofs.
 *
 * Engines that tolerate sloppy runtime config must first map it through
 * `resolveEffectiveReplayConfig()` and commit to that effective config.
 */
export declare function normalizeReplayConfig(config?: ReplayConfigInput | null): NormalizedReplayConfig;
/**
 * LENIENT mapping from a raw runtime `SimConfig` to the configuration the simulation
 * engine ACTUALLY executes with (mirrors `SimEngine.step()` fallbacks: invalid duration
 * -> 45, invalid tick rate -> 1000, probability clamped to [0, 100], NaN -> 30).
 * The result always passes strict `normalizeReplayConfig()`.
 */
export declare function resolveEffectiveReplayConfig(config?: ReplayConfigInput | null): NormalizedReplayConfig;
/**
 * Derives the final score bound by a transcript (count of `GOAL` events per team).
 */
export declare function deriveReplayScore(events: readonly ReplayEventInput[]): ReplayScore;
/**
 * Resolves the canonical integer tick for a match event:
 * - Uses explicit non-negative integer `tick` when supplied (and enforces parity if `minute`/`second` also exist).
 * - Otherwise derives exact match seconds `minute * 60 + second` with strict `0 <= second <= 59`.
 */
export declare function resolveCanonicalEventTick(event: ReplayEventInput): number;
/**
 * Formats a single match event into the canonical `id:tick:type:team:playerId` record.
 */
export declare function formatCanonicalEventLine(rawEvent: ReplayEventInput): string;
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
 * Verifies a Proof-of-Matchday claim `{ seed, config, events, expectedRoot, expectedScore? }`
 * using constant-time SHA-256 root comparison.
 *
 * Never throws (including on hostile getters / Proxies / non-object payloads); always
 * returns a structured diagnostic result. Malformed `expectedRoot` values are echoed back
 * truncated to `MAX_REPORTED_ROOT_PREVIEW` chars to avoid reflection amplification.
 */
export declare function verifyReplayProof(input: VerifyReplayProofInput): Promise<ReplayProofVerification>;
