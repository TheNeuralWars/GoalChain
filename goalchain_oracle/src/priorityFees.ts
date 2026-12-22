import { Connection, ComputeBudgetProgram, TransactionInstruction, PublicKey } from "@solana/web3.js";
import { fetchWithTimeout, validateDevnetRpcUrl } from "@goalchain/sdk";

/**
 * Cache entry for priority fee estimates
 */
interface CacheEntry {
  value: number;
  timestamp: number;
}

// 10-second TTL bounded cache for priority fee estimates
const PRIORITY_FEE_CACHE: Map<string, CacheEntry> = new Map();
const CACHE_TTL_MS = 10_000; // 10 seconds
const MAX_CACHE_ENTRIES = 256;

/**
 * Generates a deterministic cache key without mutating the caller's array.
 */
function getCacheKey(accountKeys: string[]): string {
  return [...accountKeys].sort().join(',');
}

function isHeliusHostname(rpcUrl: string): boolean {
  try {
    const host = new URL(rpcUrl).hostname.toLowerCase().replace(/\.+$/, "");
    return host === "helius-rpc.com" || host.endsWith(".helius-rpc.com") || host.endsWith(".helius.xyz");
  } catch {
    return false;
  }
}

function setBoundedCacheEntry(key: string, value: number): void {
  const now = Date.now();
  if (PRIORITY_FEE_CACHE.has(key)) {
    PRIORITY_FEE_CACHE.delete(key);
  }
  if (PRIORITY_FEE_CACHE.size >= MAX_CACHE_ENTRIES) {
    // Evict expired entries first, then oldest entry
    for (const [k, entry] of PRIORITY_FEE_CACHE.entries()) {
      if (now - entry.timestamp >= CACHE_TTL_MS) {
        PRIORITY_FEE_CACHE.delete(k);
      }
    }
    if (PRIORITY_FEE_CACHE.size >= MAX_CACHE_ENTRIES) {
      const oldestKey = PRIORITY_FEE_CACHE.keys().next().value;
      if (oldestKey !== undefined) {
        PRIORITY_FEE_CACHE.delete(oldestKey);
      }
    }
  }
  PRIORITY_FEE_CACHE.set(key, { value, timestamp: now });
}

/**
 * Checks if cached entry is still valid
 */
function isCacheValid(entry: CacheEntry): boolean {
  return Date.now() - entry.timestamp < CACHE_TTL_MS;
}

/**
 * Fetches the priority fee estimate from Helius RPC if available,
 * or queries the standard Solana RPC native prioritization fees.
 * Results are cached for 10 seconds.
 */
export async function getPriorityFeeEstimate(
    connection: Connection,
    accountKeys: string[]
): Promise<number> {
    const rpcUrl = validateDevnetRpcUrl(connection.rpcEndpoint);
    const cacheKey = getCacheKey(accountKeys);
    const cached = PRIORITY_FEE_CACHE.get(cacheKey);
    
    if (cached && isCacheValid(cached)) {
        console.log(`[Priority Fees] Cache hit for ${accountKeys.length} accounts: ${cached.value} micro-lamports`);
        return cached.value;
    }

    let estimate: number | null = null;

    // 1. Try Helius if it is a validated Helius devnet hostname
    if (isHeliusHostname(rpcUrl)) {
        try {
            const response = await fetchWithTimeout(rpcUrl, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    jsonrpc: "2.0",
                    id: "helius-priority-fee",
                    method: "getPriorityFeeEstimate",
                    params: [
                        {
                            accountKeys,
                            options: {
                                recommended: true,
                            },
                        },
                    ],
                }),
                timeoutMs: 5000, // 5 second timeout for Helius
            });

            if (response.ok) {
                const data = (await response.json()) as any;
                const rawEst = data?.result?.priorityFeeEstimate;
                if (typeof rawEst === "number" && Number.isFinite(rawEst) && rawEst >= 0) {
                    estimate = Math.max(10000, Math.ceil(rawEst));
                    console.log(`[Priority Fees] Helius recommended estimate: ${estimate} micro-lamports`);
                }
            }
        } catch (err) {
            console.warn("[Priority Fees] Failed to query Helius API, falling back to standard Solana native query:", err);
        }
    }

    // 2. Fallback: Query standard Solana RPC native prioritization fees
    if (estimate === null) {
        try {
            console.log(`[Priority Fees] Querying standard Solana native prioritization fees...`);
            const recentFees = await connection.getRecentPrioritizationFees({
                lockedWritableAccounts: accountKeys.map(k => new PublicKey(k))
            });

            if (recentFees && recentFees.length > 0) {
                const sorted = recentFees
                    .map(f => f.prioritizationFee)
                    .filter((fee): fee is number => typeof fee === "number" && Number.isFinite(fee) && fee >= 0)
                    .sort((a, b) => a - b);
                if (sorted.length > 0) {
                    estimate = sorted[Math.floor(sorted.length * 0.75)]; // 75th percentile
                    console.log(`[Priority Fees] Solana native 75th-percentile estimate: ${estimate} micro-lamports`);
                    estimate = Math.max(estimate, 10000); // Ensure at least 10,000 micro-lamports
                }
            }
        } catch (err) {
            console.warn("[Priority Fees] Failed to query Solana native prioritization fees:", err);
        }
    }

    // 3. Last resort fallback
    if (estimate === null) {
        estimate = 10000;
        console.log(`[Priority Fees] Using default fallback: 10,000 micro-lamports.`);
    }

    // Cache the result with bounded size eviction
    setBoundedCacheEntry(cacheKey, estimate);

    return estimate;
}

/**
 * Generates compute budget and priority fee instructions.
 */
export async function getPriorityFeeInstructions(
    connection: Connection,
    accountKeys: string[],
    computeUnitsLimit: number = 200000
): Promise<TransactionInstruction[]> {
    const microLamports = await getPriorityFeeEstimate(connection, accountKeys);

    return [
        ComputeBudgetProgram.setComputeUnitLimit({ units: computeUnitsLimit }),
        ComputeBudgetProgram.setComputeUnitPrice({ microLamports })
    ];
}

/**
 * Clears the priority fee cache (useful for testing)
 */
export function clearPriorityFeeCache(): void {
    PRIORITY_FEE_CACHE.clear();
}