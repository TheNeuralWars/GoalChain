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
export class DevnetGuardrailError extends Error {
  public readonly code = 'DEVNET_GUARDRAIL_VIOLATION';
  public readonly details: Record<string, unknown>;

  constructor(message: string, details: Record<string, unknown> = {}) {
    super(message);
    this.name = 'DevnetGuardrailError';
    this.details = details;
  }
}

/**
 * Error thrown when an input fails strict schema/format validation.
 */
export class ValidationError extends Error {
  public readonly code = 'VALIDATION_ERROR';
  public readonly field: string;

  constructor(field: string, message: string) {
    super(message);
    this.name = 'ValidationError';
    this.field = field;
  }
}

const LOOPBACK_HOSTS = new Set(['localhost', '127.0.0.1', '::1', '[::1]', '[::ffff:7f00:1]']);

const CONTROL_OR_BACKSLASH_RE = /[\u0000-\u001F\u007F\\]/;
const IPV4_LITERAL_RE = /^\d{1,3}(\.\d{1,3}){3}$/;
const EXPLICIT_SANDBOX_HOST_RE = /(^|[.-])(devnet|testnet)([.-]|$)/i;
const BLOCK_ENGINE_SANDBOX_LABEL_RE = /(^|\.)(devnet|testnet)([.-]|$)/i;

const MAINNET_HOST_PATTERNS: readonly RegExp[] = [
  /(^|[.-])mainnet([.-]|$)/i,
  /mainnet-beta/i,
  /solana-mainnet/i,
  /^api\.solana\.com$/i,
  /^api\.metaplex\.solana\.com$/i,
  /^solana-api\.projectserum\.com$/i,
  /^solana\.public-rpc\.com$/i,
  /^solana-rpc\.publicnode\.com$/i,
  /^solana\.llamarpc\.com$/i,
  /^ssc-dao\.genesysgo\.net$/i,
  /^solana\.drpc\.org$/i,
  /^rpc\.helius\.xyz$/i,
  /^helius-rpc\.com$/i,
  /^rpc\.shyft\.to$/i,
  /^rpc\.triton\.one$/i,
  /^free\.rpcpool\.com$/i,
];

/**
 * RPC / Block Engine provider domains that default to Solana Mainnet unless an explicit
 * `devnet` or `testnet` host marker is present (e.g., `devnet.helius-rpc.com`,
 * `foo.solana-devnet.quiknode.pro`, `solana-devnet.g.alchemy.com`, `testnet.block-engine.jito.wtf`).
 */
const MAINNET_BY_DEFAULT_PROVIDER_SUFFIXES: readonly string[] = [
  '.solana.com',
  '.helius-rpc.com',
  '.helius.xyz',
  '.quiknode.pro',
  '.g.alchemy.com',
  '.shyft.to',
  '.rpcpool.com',
  '.triton.one',
  '.syndica.io',
  '.block-engine.jito.wtf',
  '.rpc.jito.wtf',
];

const MAINNET_BY_DEFAULT_EXACT_HOSTS = new Set([
  'block-engine.jito.wtf',
  'rpc.jito.wtf',
  'helius-rpc.com',
  'quiknode.pro',
]);

const MAINNET_PATH_OR_QUERY_PATTERNS: readonly RegExp[] = [
  /mainnet-beta/i,
  /(^|[/=?&_#.-])mainnet([/=?&_#.-]|$)/i,
];

function normalizeHostname(hostname: string): string {
  return hostname.toLowerCase().replace(/\.+$/, '');
}

function hasAuthorityAtSign(trimmedUrl: string): boolean {
  const schemeEnd = trimmedUrl.indexOf('://');
  if (schemeEnd === -1) return false;
  const rest = trimmedUrl.slice(schemeEnd + 3);
  const authorityEnd = rest.search(/[/?#]/);
  const authority = authorityEnd === -1 ? rest : rest.slice(0, authorityEnd);
  return authority.includes('@');
}

function isRawIpHost(normalizedHost: string): boolean {
  if (normalizedHost.startsWith('[') && normalizedHost.endsWith(']')) {
    return true;
  }
  if (normalizedHost.includes(':')) {
    return true;
  }
  return IPV4_LITERAL_RE.test(normalizedHost);
}

function safeDecodeRepeated(value: string, maxPasses: number = 2): string {
  let current = value;
  for (let i = 0; i < maxPasses; i++) {
    try {
      const next = decodeURIComponent(current);
      if (next === current) break;
      current = next;
    } catch {
      break;
    }
  }
  return current;
}

/**
 * Returns true if the URL targets a loopback address (local validator / local dev)
 * using an HTTP(S) or WS(S) protocol without embedded credentials or control chars.
 */
export function isLoopbackUrl(rawUrl: string): boolean {
  if (!rawUrl || typeof rawUrl !== 'string') return false;
  if (CONTROL_OR_BACKSLASH_RE.test(rawUrl)) return false;
  const trimmed = rawUrl.trim();
  if (!trimmed || hasAuthorityAtSign(trimmed)) return false;
  try {
    const parsed = new URL(trimmed);
    if (
      parsed.protocol !== 'http:' &&
      parsed.protocol !== 'https:' &&
      parsed.protocol !== 'ws:' &&
      parsed.protocol !== 'wss:'
    ) {
      return false;
    }
    if (parsed.username || parsed.password) return false;
    const host = normalizeHostname(parsed.hostname);
    return LOOPBACK_HOSTS.has(host);
  } catch {
    return false;
  }
}

/**
 * Accurately determines whether an RPC or Block Engine URL appears to target Solana Mainnet.
 * Unlike naive substring checks (e.g. `url.includes("helius")`), this recognizes devnet
 * endpoints hosted by providers such as `https://devnet.helius-rpc.com` while catching
 * custom mainnet provider domains (Helius, QuickNode, Alchemy, Ankr, Shyft, Jito, etc.),
 * trailing FQDN dots, uppercase variants, WebSocket (`wss://`) URLs, and percent-encoded paths.
 */
export function isMainnetEndpoint(rawUrl: string): boolean {
  if (!rawUrl || typeof rawUrl !== 'string') return false;
  const trimmed = rawUrl.trim();
  if (!trimmed) return false;

  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    return /mainnet/i.test(safeDecodeRepeated(trimmed));
  }

  const host = normalizeHostname(parsed.hostname);
  if (LOOPBACK_HOSTS.has(host)) return false;

  if (MAINNET_HOST_PATTERNS.some((rx) => rx.test(host))) {
    return true;
  }

  const hasExplicitSandbox = EXPLICIT_SANDBOX_HOST_RE.test(host);
  if (
    !hasExplicitSandbox &&
    (MAINNET_BY_DEFAULT_EXACT_HOSTS.has(host) ||
      MAINNET_BY_DEFAULT_PROVIDER_SUFFIXES.some((suffix) => host.endsWith(suffix)))
  ) {
    return true;
  }

  const decodedPath = safeDecodeRepeated(parsed.pathname);
  if (host === 'rpc.ankr.com' && /^\/solana(\/|$)/i.test(decodedPath)) {
    return true;
  }

  const decodedPathQueryHash = safeDecodeRepeated(`${parsed.pathname}${parsed.search}${parsed.hash}`);
  if (MAINNET_PATH_OR_QUERY_PATTERNS.some((rx) => rx.test(decodedPathQueryHash))) {
    return true;
  }

  return false;
}

/**
 * Strictly validates that a requested cluster name is an allowed sandbox cluster
 * (`devnet` or `localnet`). Defaults to `devnet` when unset/blank.
 * Throws `DevnetGuardrailError` on `mainnet`, `mainnet-beta`, or unknown clusters.
 */
export function assertDevnetCluster(rawCluster: string | undefined | null): SandboxCluster {
  if (rawCluster === undefined || rawCluster === null || rawCluster.trim() === '') {
    return 'devnet';
  }
  const normalized = rawCluster.trim().toLowerCase();
  if (normalized === 'devnet' || normalized === 'localnet') {
    return normalized;
  }
  throw new DevnetGuardrailError(
    `Blocked disallowed cluster "${rawCluster}". GoalChain Play is strictly restricted to Solana devnet or localnet.`,
    { requestedCluster: rawCluster, allowedClusters: ['devnet', 'localnet'] },
  );
}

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
export function validateDevnetRpcUrl(
  rawUrl: string,
  options: ValidateRpcUrlOptions = {},
): string {
  const { requireHttpsForRemote = true, allowWebSocket = false } = options;

  if (typeof rawUrl !== 'string' || rawUrl.trim().length === 0) {
    throw new DevnetGuardrailError('RPC URL must be a non-empty string.');
  }

  if (CONTROL_OR_BACKSLASH_RE.test(rawUrl)) {
    throw new DevnetGuardrailError(
      'RPC URL must not contain control characters or backslashes.',
    );
  }

  const trimmed = rawUrl.trim();
  if (hasAuthorityAtSign(trimmed)) {
    throw new DevnetGuardrailError(
      'RPC URL must not contain embedded username/password credentials or "@" in authority.',
    );
  }

  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    throw new DevnetGuardrailError(`Invalid RPC URL format: "${trimmed}"`, {
      rpcUrl: trimmed,
    });
  }

  const allowedProtocols = allowWebSocket
    ? new Set(['https:', 'http:', 'wss:', 'ws:'])
    : new Set(['https:', 'http:']);

  if (!allowedProtocols.has(parsed.protocol)) {
    throw new DevnetGuardrailError(
      `Unsupported RPC URL protocol "${parsed.protocol}". Only https:// (or http:// for loopback localnet) is permitted.`,
      { protocol: parsed.protocol },
    );
  }

  if (parsed.username || parsed.password) {
    throw new DevnetGuardrailError(
      'RPC URL must not contain embedded username/password credentials.',
    );
  }

  const host = normalizeHostname(parsed.hostname);
  if (!host) {
    throw new DevnetGuardrailError('RPC URL must specify a non-empty hostname.');
  }

  const loopback = LOOPBACK_HOSTS.has(host);

  if (!loopback && isRawIpHost(host)) {
    throw new DevnetGuardrailError(
      `Blocked raw remote IP RPC host "${host}". Use an explicit devnet hostname or loopback localnet.`,
      { host },
    );
  }

  const isSecureProtocol = parsed.protocol === 'https:' || parsed.protocol === 'wss:';
  if (requireHttpsForRemote && !loopback && !isSecureProtocol) {
    throw new DevnetGuardrailError(
      `Remote RPC URL must use a secure protocol (got "${parsed.protocol}" for host "${host}").`,
      { host, protocol: parsed.protocol },
    );
  }

  if (isMainnetEndpoint(trimmed)) {
    throw new DevnetGuardrailError(
      `Blocked mainnet RPC endpoint "${parsed.origin}". GoalChain Play is strictly Solana devnet/localnet only.`,
      { origin: parsed.origin },
    );
  }

  return trimmed;
}

/**
 * Validates a Jito Block Engine URL, allowing only testnet/devnet or loopback URLs.
 */
export function validateDevnetBlockEngineUrl(rawUrl: string): string {
  const validated = validateDevnetRpcUrl(rawUrl);
  const parsed = new URL(validated);
  const host = normalizeHostname(parsed.hostname);

  if (LOOPBACK_HOSTS.has(host)) {
    return validated;
  }

  if (!BLOCK_ENGINE_SANDBOX_LABEL_RE.test(host)) {
    throw new DevnetGuardrailError(
      `Blocked non-sandbox Jito Block Engine host "${host}". Use testnet/devnet Block Engine only.`,
      { host },
    );
  }

  return validated;
}

/**
 * Validates and constructs a Solana PublicKey from an untrusted string.
 */
export function validatePublicKey(value: unknown, fieldName: string = 'publicKey'): PublicKey {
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
  } catch {
    throw new ValidationError(fieldName, `${fieldName} is not a valid Solana public key.`);
  }
}

/**
 * Builds a strictly Devnet/Localnet Solana Explorer URL — never links to Mainnet.
 */
export function buildDevnetExplorerUrl(
  kind: 'tx' | 'address',
  value: string,
  rpcEndpoint?: string,
): string {
  const encodedValue = encodeURIComponent(value.trim());
  if (rpcEndpoint && isLoopbackUrl(rpcEndpoint)) {
    return `https://explorer.solana.com/${kind}/${encodedValue}?cluster=custom&customUrl=${encodeURIComponent(rpcEndpoint.trim())}`;
  }
  return `https://explorer.solana.com/${kind}/${encodedValue}?cluster=devnet`;
}
