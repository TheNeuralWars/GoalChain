import { PublicKey } from '@solana/web3.js';
/**
 * Error thrown when a caller attempts to configure or dial a disallowed network
 * (e.g., Solana mainnet-beta or an unsafe RPC URL).
 */
export class DevnetGuardrailError extends Error {
    code = 'DEVNET_GUARDRAIL_VIOLATION';
    details;
    constructor(message, details = {}) {
        super(message);
        this.name = 'DevnetGuardrailError';
        this.details = details;
    }
}
/**
 * Error thrown when an input fails strict schema/format validation.
 */
export class ValidationError extends Error {
    code = 'VALIDATION_ERROR';
    field;
    constructor(field, message) {
        super(message);
        this.name = 'ValidationError';
        this.field = field;
    }
}
const LOOPBACK_HOSTS = new Set(['localhost', '127.0.0.1', '::1', '[::1]']);
const MAINNET_HOST_PATTERNS = [
    /(^|[.-])mainnet([.-]|$)/i,
    /mainnet-beta/i,
    /solana-mainnet/i,
    /mainnet\.block-engine\.jito\.wtf/i,
    /^(ny|frankfurt|amsterdam|tokyo|slc)\.mainnet\.block-engine\.jito\.wtf$/i,
    /^(ny|frankfurt|amsterdam|tokyo)\.block-engine\.jito\.wtf$/i,
    /api\.mainnet\.solana\.com/i,
];
const MAINNET_PATH_OR_QUERY_PATTERNS = [
    /mainnet-beta/i,
    /(^|[/=?&_-])mainnet([/=?&_-]|$)/i,
];
/**
 * Returns true if the URL targets a loopback address (local validator / local dev).
 */
export function isLoopbackUrl(rawUrl) {
    try {
        const parsed = new URL(rawUrl);
        return LOOPBACK_HOSTS.has(parsed.hostname.toLowerCase());
    }
    catch {
        return false;
    }
}
/**
 * Accurately determines whether an RPC or Block Engine URL appears to target Solana Mainnet.
 * Unlike naive substring checks (e.g. `url.includes("helius")`), this recognizes devnet
 * endpoints hosted by providers such as `https://devnet.helius-rpc.com`.
 */
export function isMainnetEndpoint(rawUrl) {
    if (!rawUrl || typeof rawUrl !== 'string')
        return false;
    let parsed;
    try {
        parsed = new URL(rawUrl.trim());
    }
    catch {
        return /mainnet/i.test(rawUrl);
    }
    const host = parsed.hostname.toLowerCase();
    if (LOOPBACK_HOSTS.has(host))
        return false;
    if (MAINNET_HOST_PATTERNS.some((rx) => rx.test(host))) {
        return true;
    }
    const pathAndQuery = `${parsed.pathname}${parsed.search}`;
    if (MAINNET_PATH_OR_QUERY_PATTERNS.some((rx) => rx.test(pathAndQuery))) {
        return true;
    }
    return false;
}
/**
 * Strictly validates that a requested cluster name is an allowed sandbox cluster
 * (`devnet` or `localnet`). Defaults to `devnet` when unset/blank.
 * Throws `DevnetGuardrailError` on `mainnet`, `mainnet-beta`, or unknown clusters.
 */
export function assertDevnetCluster(rawCluster) {
    if (rawCluster === undefined || rawCluster === null || rawCluster.trim() === '') {
        return 'devnet';
    }
    const normalized = rawCluster.trim().toLowerCase();
    if (normalized === 'devnet' || normalized === 'localnet') {
        return normalized;
    }
    throw new DevnetGuardrailError(`Blocked disallowed cluster "${rawCluster}". GoalChain Play is strictly restricted to Solana devnet or localnet.`, { requestedCluster: rawCluster, allowedClusters: ['devnet', 'localnet'] });
}
/**
 * Validates that an RPC URL is syntactically valid, uses a safe protocol, contains no
 * embedded userinfo credentials, and does NOT point to Solana Mainnet.
 * Returns the trimmed, normalized URL string.
 */
export function validateDevnetRpcUrl(rawUrl, options = {}) {
    const { requireHttpsForRemote = true } = options;
    if (typeof rawUrl !== 'string' || rawUrl.trim().length === 0) {
        throw new DevnetGuardrailError('RPC URL must be a non-empty string.');
    }
    const trimmed = rawUrl.trim();
    let parsed;
    try {
        parsed = new URL(trimmed);
    }
    catch {
        throw new DevnetGuardrailError(`Invalid RPC URL format: "${trimmed}"`, {
            rpcUrl: trimmed,
        });
    }
    if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') {
        throw new DevnetGuardrailError(`Unsupported RPC URL protocol "${parsed.protocol}". Only https:// (or http:// for loopback localnet) is permitted.`, { protocol: parsed.protocol });
    }
    if (parsed.username || parsed.password) {
        throw new DevnetGuardrailError('RPC URL must not contain embedded username/password credentials.');
    }
    const host = parsed.hostname.toLowerCase();
    const loopback = LOOPBACK_HOSTS.has(host);
    if (requireHttpsForRemote && !loopback && parsed.protocol !== 'https:') {
        throw new DevnetGuardrailError(`Remote RPC URL must use https:// (got "${parsed.protocol}" for host "${host}").`, { host, protocol: parsed.protocol });
    }
    if (isMainnetEndpoint(trimmed)) {
        throw new DevnetGuardrailError(`Blocked mainnet RPC endpoint "${parsed.origin}". GoalChain Play is strictly Solana devnet/localnet only.`, { origin: parsed.origin });
    }
    return trimmed;
}
/**
 * Validates a Jito Block Engine URL, allowing only testnet/devnet or loopback URLs.
 */
export function validateDevnetBlockEngineUrl(rawUrl) {
    const validated = validateDevnetRpcUrl(rawUrl);
    const parsed = new URL(validated);
    const host = parsed.hostname.toLowerCase();
    if (LOOPBACK_HOSTS.has(host)) {
        return validated;
    }
    if (!host.includes('testnet') && !host.includes('devnet')) {
        throw new DevnetGuardrailError(`Blocked non-sandbox Jito Block Engine host "${host}". Use testnet/devnet Block Engine only.`, { host });
    }
    return validated;
}
/**
 * Validates and constructs a Solana PublicKey from an untrusted string.
 */
export function validatePublicKey(value, fieldName = 'publicKey') {
    if (typeof value !== 'string') {
        throw new ValidationError(fieldName, `${fieldName} must be a base58 string.`);
    }
    const trimmed = value.trim();
    if (trimmed.length < 32 || trimmed.length > 44) {
        throw new ValidationError(fieldName, `${fieldName} has invalid base58 length.`);
    }
    if (!/^[1-9A-HJ-NP-Za-km-z]+$/.test(trimmed)) {
        throw new ValidationError(fieldName, `${fieldName} contains non-base58 characters.`);
    }
    try {
        return new PublicKey(trimmed);
    }
    catch {
        throw new ValidationError(fieldName, `${fieldName} is not a valid Solana public key.`);
    }
}
/**
 * Builds a strictly Devnet/Localnet Solana Explorer URL — never links to Mainnet.
 */
export function buildDevnetExplorerUrl(kind, value, rpcEndpoint) {
    const encodedValue = encodeURIComponent(value.trim());
    if (rpcEndpoint && isLoopbackUrl(rpcEndpoint)) {
        return `https://explorer.solana.com/${kind}/${encodedValue}?cluster=custom&customUrl=${encodeURIComponent(rpcEndpoint)}`;
    }
    return `https://explorer.solana.com/${kind}/${encodedValue}?cluster=devnet`;
}
