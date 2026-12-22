import { Connection, PublicKey, clusterApiUrl } from '@solana/web3.js';
import {
    SandboxCluster,
    assertDevnetCluster,
    validateDevnetRpcUrl,
    validatePublicKey,
} from './networkGuard.js';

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

export const DEFAULT_PROGRAM_ID_BASE58 = 'FbDhM4itBS2Cco7c7PbNvC98Fx7Y5HxqXS1JuXdNcBwg';
export const DEFAULT_LOCALNET_RPC = 'http://127.0.0.1:8899';
const PLACEHOLDER_MINT = '<PENDING_MINT_BASE58>';

export interface GoalchainEnvConfig {
    readonly cluster: ClusterName;
    readonly rpcUrl: string;
    readonly programId: string;
    readonly gchTokenMint: string;
}

function readProcessEnv(): Record<string, string | undefined> {
    try {
        const proc = (globalThis as { process?: { env?: Record<string, string | undefined> } }).process;
        if (proc && proc.env) return proc.env;
    } catch {
        // ignore - browser environment without process
    }
    return {};
}

function readVar(env: Record<string, string | undefined>, name: string, fallback: string): string {
    const value = env[name];
    if (typeof value === 'string' && value.trim().length > 0) {
        return value.trim();
    }
    return fallback;
}

/**
 * Dynamically resolves and validates the GoalChain environment configuration
 * from an explicit env map (or `process.env` when omitted).
 * Always enforces devnet/localnet-only cluster and RPC URL guardrails.
 */
export function resolveGoalchainEnv(
    env: Record<string, string | undefined> = readProcessEnv(),
): GoalchainEnvConfig {
    const cluster = assertDevnetCluster(env.GOALCHAIN_CLUSTER);
    const defaultRpc =
        cluster === 'localnet' ? DEFAULT_LOCALNET_RPC : clusterApiUrl('devnet');
    const rawRpc = readVar(env, 'RPC_URL', defaultRpc);
    const rpcUrl = validateDevnetRpcUrl(rawRpc);
    const programId = readVar(env, 'PROGRAM_ID', DEFAULT_PROGRAM_ID_BASE58);
    const gchTokenMint = readVar(env, 'GCH_TOKEN_MINT', '');

    return Object.freeze({
        cluster,
        rpcUrl,
        programId,
        gchTokenMint,
    });
}

const INITIAL_ENV = resolveGoalchainEnv();

/**
 * Active cluster name (strictly 'devnet' or 'localnet').
 */
export function getCluster(
    env?: Record<string, string | undefined>,
): ClusterName {
    return env ? resolveGoalchainEnv(env).cluster : resolveGoalchainEnv().cluster;
}

/**
 * Validated Devnet/Localnet RPC endpoint this environment will dial.
 */
export function getRpcUrl(
    env?: Record<string, string | undefined>,
): string {
    return env ? resolveGoalchainEnv(env).rpcUrl : resolveGoalchainEnv().rpcUrl;
}

/**
 * Program ID this environment targets (as PublicKey).
 * Throws if the value is invalid - a malformed program ID is an
 * emergency-stop condition, not a runtime degradation.
 */
export function getProgramId(
    env?: Record<string, string | undefined>,
): PublicKey {
    const base58 = env ? resolveGoalchainEnv(env).programId : resolveGoalchainEnv().programId;
    return validatePublicKey(base58, 'PROGRAM_ID');
}

/**
 * GCH SPL mint this environment uses, if it has been resolved.
 * Returns null until the mint is initialised on the target cluster.
 * Consumers should fetch the live value from on-chain global_config then.
 */
export function getGchTokenMint(
    env?: Record<string, string | undefined>,
): PublicKey | null {
    const raw = (env ? resolveGoalchainEnv(env).gchTokenMint : resolveGoalchainEnv().gchTokenMint).trim();
    if (!raw || raw === PLACEHOLDER_MINT) {
        return null;
    }
    try {
        return validatePublicKey(raw, 'GCH_TOKEN_MINT');
    } catch {
        return null;
    }
}

/**
 * Cached Connection getter. Always prefers validated devnet/localnet RPC URLs.
 */
let _connection: Connection | null = null;
let _connectionRpcUrl: string | null = null;
let _connectionCommitment: 'processed' | 'confirmed' | 'finalized' | null = null;

export function getConnection(
    commitment: 'processed' | 'confirmed' | 'finalized' = 'confirmed',
    rpcUrlOverride?: string,
): Connection {
    const targetRpc = rpcUrlOverride !== undefined
        ? validateDevnetRpcUrl(rpcUrlOverride)
        : getRpcUrl();

    if (
        !_connection ||
        _connectionRpcUrl !== targetRpc ||
        _connectionCommitment !== commitment
    ) {
        _connection = new Connection(targetRpc, commitment);
        _connectionRpcUrl = targetRpc;
        _connectionCommitment = commitment;
    }
    return _connection;
}

/**
 * Reset the cached connection - primarily for tests and dynamic hot-swap.
 */
export function resetConnectionForTesting(): void {
    _connection = null;
    _connectionRpcUrl = null;
    _connectionCommitment = null;
}

/**
 * Read-only env snapshot captured at module init for diagnostics and MCP servers.
 * Prefer `resolveGoalchainEnv()` when reading dynamic env changes at runtime.
 */
export const GOALCHAIN_ENV: GoalchainEnvConfig = INITIAL_ENV;
