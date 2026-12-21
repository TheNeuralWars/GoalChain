import { Connection, PublicKey } from '@solana/web3.js';
import { SandboxCluster } from './networkGuard.js';
export type ClusterName = SandboxCluster;
/**
 * goalchain_program_environment.ts
 *
 * Typed, devnet-enforced seam for the network/cluster/program-ID/mint quartet
 * used by GoalChain consumers (SDK, API, Oracle, Webapp).
 *
 * Reads the env quartet (with strict devnet/localnet guardrails):
 *   GOALCHAIN_CLUSTER   - localnet | devnet (default: devnet; mainnet is blocked)
 *   RPC_URL             - Solana JSON-RPC endpoint (validated non-mainnet)
 *   PROGRAM_ID          - Anchor program pubkey (default: SDK PROGRAM_ID)
 *   GCH_TOKEN_MINT      - GCH SPL mint pubkey (default: empty -> resolve on-chain)
 */
export declare const DEFAULT_PROGRAM_ID_BASE58 = "FbDhM4itBS2Cco7c7PbNvC98Fx7Y5HxqXS1JuXdNcBwg";
export declare const DEFAULT_LOCALNET_RPC = "http://127.0.0.1:8899";
export interface GoalchainEnvConfig {
    readonly cluster: ClusterName;
    readonly rpcUrl: string;
    readonly programId: string;
    readonly gchTokenMint: string;
}
/**
 * Dynamically resolves and validates the GoalChain environment configuration
 * from an explicit env map (or `process.env` when omitted).
 * Always enforces devnet/localnet-only cluster and RPC URL guardrails.
 */
export declare function resolveGoalchainEnv(env?: Record<string, string | undefined>): GoalchainEnvConfig;
/**
 * Active cluster name (strictly 'devnet' or 'localnet').
 */
export declare function getCluster(env?: Record<string, string | undefined>): ClusterName;
/**
 * Validated Devnet/Localnet RPC endpoint this environment will dial.
 */
export declare function getRpcUrl(env?: Record<string, string | undefined>): string;
/**
 * Program ID this environment targets (as PublicKey).
 * Throws if the value is invalid - a malformed program ID is an
 * emergency-stop condition, not a runtime degradation.
 */
export declare function getProgramId(env?: Record<string, string | undefined>): PublicKey;
/**
 * GCH SPL mint this environment uses, if it has been resolved.
 * Returns null until the mint is initialised on the target cluster.
 * Consumers should fetch the live value from on-chain global_config then.
 */
export declare function getGchTokenMint(env?: Record<string, string | undefined>): PublicKey | null;
export declare function getConnection(commitment?: 'processed' | 'confirmed' | 'finalized', rpcUrlOverride?: string): Connection;
/**
 * Reset the cached connection - primarily for tests and dynamic hot-swap.
 */
export declare function resetConnectionForTesting(): void;
/**
 * Read-only env snapshot captured at module init for diagnostics and MCP servers.
 * Prefer `resolveGoalchainEnv()` when reading dynamic env changes at runtime.
 */
export declare const GOALCHAIN_ENV: GoalchainEnvConfig;
