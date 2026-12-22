import { PublicKey } from '@solana/web3.js';
/**
 * Allowed Solana sandbox clusters for GoalChain Play.
 * GoalChain operates strictly in Devnet / Localnet sandbox mode — mainnet is blocked.
 */
export type SandboxCluster = 'devnet' | 'localnet';
/**
 * Error thrown when a caller attempts to configure or dial a disallowed network
 * (e.g., Solana mainnet-beta or an unsafe RPC URL).
 */
export declare class DevnetGuardrailError extends Error {
    readonly code = "DEVNET_GUARDRAIL_VIOLATION";
    readonly details: Record<string, unknown>;
    constructor(message: string, details?: Record<string, unknown>);
}
/**
 * Error thrown when an input fails strict schema/format validation.
 */
export declare class ValidationError extends Error {
    readonly code = "VALIDATION_ERROR";
    readonly field: string;
    constructor(field: string, message: string);
}
/**
 * Returns true if the URL targets a loopback address (local validator / local dev)
 * using an HTTP(S) or WS(S) protocol without embedded credentials or control chars.
 */
export declare function isLoopbackUrl(rawUrl: string): boolean;
/**
 * Accurately determines whether an RPC or Block Engine URL appears to target Solana Mainnet.
 * Unlike naive substring checks (e.g. `url.includes("helius")`), this recognizes devnet
 * endpoints hosted by providers such as `https://devnet.helius-rpc.com` while catching
 * custom mainnet provider domains (Helius, QuickNode, Alchemy, Ankr, Shyft, Jito, etc.),
 * trailing FQDN dots, uppercase variants, WebSocket (`wss://`) URLs, and percent-encoded paths.
 */
export declare function isMainnetEndpoint(rawUrl: string): boolean;
/**
 * Strictly validates that a requested cluster name is an allowed sandbox cluster
 * (`devnet` or `localnet`). Defaults to `devnet` when unset/blank.
 * Throws `DevnetGuardrailError` on `mainnet`, `mainnet-beta`, or unknown clusters.
 */
export declare function assertDevnetCluster(rawCluster: string | undefined | null): SandboxCluster;
export interface ValidateRpcUrlOptions {
    /**
     * Allow plain HTTP (or WS when `allowWebSocket` is true) only for loopback addresses
     * (`127.0.0.1`, `localhost`, `::1`).
     * Defaults to true (non-loopback HTTP/WS is rejected).
     */
    requireHttpsForRemote?: boolean;
    /**
     * Allow `wss://` (and `ws://` for loopback) WebSocket RPC URLs.
     * Defaults to false — standard Solana JSON-RPC endpoints must use `https://` or loopback `http://`.
     */
    allowWebSocket?: boolean;
}
/**
 * Validates that an RPC URL is syntactically valid, uses a safe protocol, contains no
 * embedded userinfo credentials, control characters, backslashes, or raw remote IP literals,
 * and does NOT point to Solana Mainnet.
 * Returns the trimmed URL string.
 */
export declare function validateDevnetRpcUrl(rawUrl: string, options?: ValidateRpcUrlOptions): string;
/**
 * Validates a Jito Block Engine URL, allowing only testnet/devnet or loopback URLs.
 */
export declare function validateDevnetBlockEngineUrl(rawUrl: string): string;
/**
 * Validates and constructs a Solana PublicKey from an untrusted string.
 */
export declare function validatePublicKey(value: unknown, fieldName?: string): PublicKey;
/**
 * Builds a strictly Devnet/Localnet Solana Explorer URL — never links to Mainnet.
 */
export declare function buildDevnetExplorerUrl(kind: 'tx' | 'address', value: string, rpcEndpoint?: string): string;
