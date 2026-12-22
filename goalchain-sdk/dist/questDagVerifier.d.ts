import { SandboxCluster } from './networkGuard.js';
export declare const QUEST_DAG_SCHEMA_VERSION: "1.0.0";
export declare const QUEST_DAG_MAX_U64 = 18446744073709551615n;
export type QuestU64Input = bigint | number | string;
export type QuestDagErrorCode = 'INVALID_INPUT' | 'SCHEMA_VERSION_MISMATCH' | 'DEVNET_GUARDRAIL_VIOLATION' | 'FINANCIAL_LANGUAGE_VIOLATION' | 'PROTOTYPE_POLLUTION_REJECTED' | 'NUMERIC_BOUNDS_VIOLATION' | 'DUPLICATE_QUEST_ID' | 'DANGLING_PREREQUISITE' | 'CYCLE_DETECTED' | 'UNKNOWN_QUEST_ID' | 'MISSING_PREREQUISITE_UNLOCK' | 'INVALID_CLAIM_DIGEST' | 'CONFLICTING_UNLOCK_REPLAY' | 'POINTS_MISMATCH' | 'UNLOCK_ORDER_VIOLATION';
export declare class QuestDagError extends Error {
    readonly code: QuestDagErrorCode;
    readonly field?: string;
    readonly details?: Record<string, unknown>;
    constructor(code: QuestDagErrorCode, message: string, field?: string, details?: Record<string, unknown>);
}
export interface QuestNodeInput {
    id: string;
    title: string;
    description: string;
    milestoneTier: string;
    points: QuestU64Input;
    prerequisites: readonly string[];
}
export interface ValidatedQuestNode {
    readonly id: string;
    readonly title: string;
    readonly description: string;
    readonly milestoneTier: string;
    readonly points: bigint;
    readonly prerequisites: readonly string[];
}
export interface QuestDagInput {
    schemaVersion?: string;
    dagId: string;
    cluster: SandboxCluster | string;
    rpcUrl?: string;
    genesisHash?: string;
    title?: string;
    description?: string;
    quests: readonly QuestNodeInput[];
}
export interface ValidatedQuestDag {
    readonly schemaVersion: typeof QUEST_DAG_SCHEMA_VERSION;
    readonly dagId: string;
    readonly cluster: SandboxCluster;
    readonly rpcUrl?: string;
    readonly genesisHash?: string;
    readonly title?: string;
    readonly description?: string;
    readonly topologicalOrder: readonly string[];
    readonly orderedQuests: readonly ValidatedQuestNode[];
    readonly questsById: ReadonlyMap<string, ValidatedQuestNode>;
    readonly milestoneTiers: readonly string[];
    readonly totalPossiblePoints: bigint;
    readonly dagDigestSha256: string;
}
export interface UnlockClaimDigestInput {
    cluster: SandboxCluster | string;
    dagId: string;
    dagDigestSha256: string;
    playerId: string;
    questId: string;
    nonce: string;
    points: QuestU64Input;
    unlockedAtMs: QuestU64Input;
    slot: QuestU64Input;
}
export interface QuestUnlockClaimInput {
    questId: string;
    playerId: string;
    nonce: string;
    points: QuestU64Input;
    unlockedAtMs: QuestU64Input;
    slot: QuestU64Input;
    claimDigestSha256: string;
}
export interface ValidatedQuestUnlockClaim {
    readonly questId: string;
    readonly playerId: string;
    readonly nonce: string;
    readonly points: bigint;
    readonly unlockedAtMs: bigint;
    readonly slot: bigint;
    readonly claimDigestSha256: string;
}
export interface VerifyQuestUnlocksInput {
    dag: ValidatedQuestDag | QuestDagInput;
    playerId: string;
    claims: readonly QuestUnlockClaimInput[];
}
export interface DuplicateReplayRecord {
    readonly questId: string;
    readonly nonce: string;
    readonly claimDigestSha256: string;
    readonly claimIndex: number;
}
export interface MilestoneTierSummary {
    readonly milestoneTier: string;
    readonly unlockedCount: number;
    readonly totalCount: number;
    readonly unlockedPoints: bigint;
    readonly totalPoints: bigint;
    readonly completed: boolean;
}
export interface QuestUnlockVerificationResult {
    readonly dagId: string;
    readonly cluster: SandboxCluster;
    readonly dagDigestSha256: string;
    readonly playerId: string;
    readonly unlockedQuestIds: readonly string[];
    readonly totalPoints: bigint;
    readonly milestonesReached: readonly string[];
    readonly milestoneProgress: readonly MilestoneTierSummary[];
    readonly duplicateReplays: readonly DuplicateReplayRecord[];
    readonly stateRootSha256: string;
}
export declare function assertQuestPolicyTextSafe(value: unknown, field: string, maxLength: number): string;
export declare function assertDevnetQuestCluster(rawCluster: unknown, field?: string): SandboxCluster;
export declare function parseQuestU64(value: unknown, field: string): bigint;
/**
 * Validates a GoalChain Devnet quest DAG, checks for cycles and dangling prerequisites,
 * computes a deterministic Kahn topological ordering (lexicographic tie-breaking), and
 * computes the canonical SHA-256 DAG digest.
 */
export declare function validateQuestDag(input: QuestDagInput): ValidatedQuestDag;
/**
 * Computes the canonical order-independent SHA-256 digest of a validated Devnet quest DAG.
 */
export declare function computeQuestDagDigest(dag: ValidatedQuestDag | QuestDagInput): string;
/**
 * Computes the deterministic SHA-256 proof digest for a player's quest unlock claim,
 * bound to the validated Devnet cluster, DAG ID, and DAG digest.
 */
export declare function computeUnlockClaimDigest(input: UnlockClaimDigestInput): string;
/**
 * Verifies a player's sequential quest unlock receipts against a validated Devnet quest DAG:
 * - Enforces prerequisite unlock ordering and monotonic slot/timestamp causality.
 * - Verifies deterministic SHA-256 claim digests in constant time.
 * - Deduplicates exact duplicate replays idempotently while failing closed on conflicting replays.
 * - Emits a canonical, deterministic player milestone summary and state root SHA-256.
 */
export declare function verifyQuestUnlocks(input: VerifyQuestUnlocksInput): QuestUnlockVerificationResult;
