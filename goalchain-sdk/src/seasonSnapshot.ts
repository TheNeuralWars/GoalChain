/**
 * GoalChain Devnet Deterministic Season Snapshot & Badge-Claim Export Verifier
 * ----------------------------------------------------------------------------
 * Pure offline-testable canonical snapshot builder, Merkle inclusion prover/verifier,
 * and anti-double-mint badge-claim export verifier for Solana Devnet seasons.
 *
 * Hard Policy & Security Guarantees:
 *  - Solana DEVNET ONLY — fails closed on mainnet, mainnet-beta, testnet, localnet,
 *    or any non-devnet cluster, RPC URL, genesis hash, or obfuscated text marker
 *    (including Unicode NFKC, combining-mark, ZWSP/invisible, and homoglyph variants).
 *  - ZERO investment / financial-return / token-yield / profit / ROI / APR / APY /
 *    staking-yield / presale / airdrop-value language — fails closed across all
 *    season titles, badge names, descriptions, notes, identifiers, and metadata
 *    (with NFKC + combining-mark + ZWSP + homoglyph folding).
 *  - Strict schema-version enforcement (`SEASON_SNAPSHOT_SCHEMA_VERSION = "1.0.0"`).
 *  - Null-prototype internal lookup tables and frozen null-prototype canonical records;
 *    explicit fail-closed rejection of `__proto__`, `constructor`, and `prototype` keys
 *    in JS objects, arrays, and raw JSON strings (plus duplicate JSON key rejection).
 *  - Strict non-negative BigInt bounds (`0n <= score/points <= MAX_SAFE_BIGINT`),
 *    rejecting negatives, overflow, NaN, Infinity, floats, unsafe JS numbers, and
 *    non-canonical numeric strings.
 *  - Duplicate-claim / double-mint prevention on devnet: fails closed on duplicate
 *    `claimId`, duplicate `(wallet, seasonId, badgeId)` composite key, duplicate
 *    `mintNonce`, duplicate `txSignature`, or conflicting replay entries.
 *  - Deterministic sorted-key Canonical JSON, SHA-256 snapshot digest, and domain-
 *    separated binary Merkle trees with odd-leaf domain separation (`0x00` leaf,
 *    `0x01` internal pair, `0x02` empty, `0x03` odd-node promotion) plus Merkle
 *    inclusion proof generation and constant-time verification.
 */

import {
  DevnetGuardrailError,
  SOLANA_GENESIS_HASHES,
  validatePublicKey,
} from './networkGuard.js';
import {
  type CanonicalJsonValue,
  type DevnetOnlyCluster,
  assertStrictDevnetCluster,
  assertStrictDevnetRpcUrl,
  compareUtf8Codepoints,
  normalizeTextForPolicyScan,
  scanFinancialReturnLanguage,
  timingSafeEqualHex,
} from './leaderboardVerifier.js';

// ─── Protocol & Schema Constants ─────────────────────────────────────────────

export const SEASON_SNAPSHOT_SCHEMA_VERSION = '1.0.0' as const;
export const SEASON_SNAPSHOT_DOMAIN = 'goalchain:devnet-season-snapshot:v1' as const;
export const SEASON_SNAPSHOT_HMAC_DOMAIN = 'goalchain:devnet-season-snapshot-hmac:v1' as const;
export const SEASON_SNAPSHOT_PLAYER_LEAF_DOMAIN =
  'goalchain:devnet-season-player-leaf:v1' as const;
export const SEASON_SNAPSHOT_CLAIM_LEAF_DOMAIN =
  'goalchain:devnet-season-claim-leaf:v1' as const;
export const SEASON_SNAPSHOT_MERKLE_NODE_DOMAIN =
  'goalchain:devnet-season-merkle-node:v1' as const;
export const SEASON_SNAPSHOT_MERKLE_ODD_DOMAIN =
  'goalchain:devnet-season-merkle-odd:v1' as const;
export const SEASON_SNAPSHOT_MERKLE_EMPTY_DOMAIN =
  'goalchain:devnet-season-merkle-empty:v1' as const;

export const SEASON_MERKLE_LEAF_PREFIX_BYTE = 0x00 as const;
export const SEASON_MERKLE_NODE_PREFIX_BYTE = 0x01 as const;
export const SEASON_MERKLE_EMPTY_PREFIX_BYTE = 0x02 as const;
export const SEASON_MERKLE_ODD_PREFIX_BYTE = 0x03 as const;

/** Minimum non-negative BigInt bound (`0n`). */
export const MIN_SAFE_BIGINT = 0n;
/** Maximum non-negative BigInt bound (`2^64 - 1`, exact Solana `u64::MAX`). */
export const MAX_SAFE_BIGINT = (1n << 64n) - 1n;

export const MAX_SEASON_ENTRIES = 10_000 as const;
export const MAX_SEASON_JSON_BYTES = 16 * 1024 * 1024;
export const MAX_SEASON_JSON_DEPTH = 16 as const;
export const MAX_SEASON_JSON_NODES = 100_000 as const;
export const MAX_SEASON_METADATA_DEPTH = 6 as const;
export const MAX_SEASON_METADATA_KEYS = 64 as const;
export const MAX_SEASON_METADATA_ARRAY_LENGTH = 64 as const;
export const MAX_SEASON_METADATA_NODES = 256 as const;
export const MAX_SEASON_METADATA_STRING_LENGTH = 256 as const;
export const MAX_SEASON_TEXT_LENGTH = 280 as const;
export const MAX_SEASON_IDENTIFIER_LENGTH = 128 as const;

// ─── Types & Errors ──────────────────────────────────────────────────────────

export type SafeBigIntInput = bigint | number | string;

export type SeasonSnapshotErrorCode =
  | 'INVALID_INPUT'
  | 'SCHEMA_VERSION_MISMATCH'
  | 'PROTOTYPE_POLLUTION_KEY'
  | 'DUPLICATE_JSON_KEY'
  | 'FINANCIAL_LANGUAGE_VIOLATION'
  | 'BIGINT_OUT_OF_BOUNDS'
  | 'BIGINT_OVERFLOW'
  | 'INVALID_NUMBER'
  | 'INVALID_WALLET'
  | 'INVALID_TX_SIGNATURE'
  | 'INVALID_NONCE'
  | 'SEASON_MISMATCH'
  | 'DUPLICATE_PLAYER_WALLET'
  | 'DUPLICATE_PLAYER_ID'
  | 'DUPLICATE_CLAIM_ID'
  | 'DUPLICATE_COMPOSITE_CLAIM'
  | 'DUPLICATE_MINT_NONCE'
  | 'DUPLICATE_TX_SIGNATURE'
  | 'CONFLICTING_REPLAY_ENTRY'
  | 'INVALID_MERKLE_PROOF'
  | 'INVALID_CONFIG'
  | 'INVALID_JSON';

export class SeasonSnapshotError extends Error {
  public readonly code: SeasonSnapshotErrorCode;
  public readonly details: Readonly<Record<string, unknown>>;

  constructor(
    code: SeasonSnapshotErrorCode,
    message: string,
    details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = 'SeasonSnapshotError';
    this.code = code;
    const safeDetails: Record<string, unknown> = Object.create(null);
    if (details !== null && typeof details === 'object') {
      for (const key of Object.getOwnPropertyNames(details)) {
        if (FORBIDDEN_OBJECT_KEYS.has(key)) continue;
        safeDetails[key] = details[key];
      }
    }
    this.details = Object.freeze(safeDetails);
  }
}

export interface SeasonPlayerInput {
  readonly wallet: string;
  readonly playerId?: string;
  readonly score: SafeBigIntInput;
  readonly points: SafeBigIntInput;
  readonly matchesPlayed?: SafeBigIntInput;
  readonly notes?: string;
  readonly metadata?: Readonly<Record<string, unknown>>;
}

export interface CanonicalSeasonPlayerEntry {
  readonly rank: number;
  readonly wallet: string;
  readonly playerId?: string;
  readonly score: string;
  readonly points: string;
  readonly matchesPlayed?: string;
  readonly notes?: string;
  readonly metadata?: Readonly<Record<string, CanonicalJsonValue>>;
}

export interface BadgeClaimInput {
  readonly claimId: string;
  readonly wallet: string;
  readonly seasonId: string;
  readonly badgeId: string;
  readonly badgeName: string;
  readonly description?: string;
  readonly notes?: string;
  readonly points: SafeBigIntInput;
  readonly score?: SafeBigIntInput;
  readonly claimedAtMs: number;
  readonly mintNonce: string;
  readonly txSignature?: string;
  readonly metadata?: Readonly<Record<string, unknown>>;
}

export interface CanonicalBadgeClaimEntry {
  readonly claimId: string;
  readonly wallet: string;
  readonly seasonId: string;
  readonly badgeId: string;
  readonly badgeName: string;
  readonly description?: string;
  readonly notes?: string;
  readonly points: string;
  readonly score?: string;
  readonly claimedAtMs: number;
  readonly mintNonce: string;
  readonly txSignature?: string;
  readonly metadata?: Readonly<Record<string, CanonicalJsonValue>>;
}

export interface SeasonSnapshotInput {
  readonly schemaVersion?: string;
  readonly cluster?: string;
  readonly rpcUrl?: string;
  readonly genesisHash?: string;
  readonly seasonId: string;
  readonly seasonTitle: string;
  readonly description?: string;
  readonly notes?: string;
  readonly snapshotAtMs: number;
  readonly snapshotSlot?: SafeBigIntInput;
  readonly players?: readonly SeasonPlayerInput[];
  readonly badgeClaims?: readonly BadgeClaimInput[];
  readonly metadata?: Readonly<Record<string, unknown>>;
}

export interface SeasonSnapshotTotals {
  readonly playerCount: number;
  readonly badgeClaimCount: number;
  readonly totalPlayerScore: string;
  readonly totalPlayerPoints: string;
  readonly totalClaimPoints: string;
}

export interface CanonicalSeasonSnapshotPayload {
  readonly schemaVersion: typeof SEASON_SNAPSHOT_SCHEMA_VERSION;
  readonly domain: typeof SEASON_SNAPSHOT_DOMAIN;
  readonly cluster: DevnetOnlyCluster;
  readonly rpcUrl?: string;
  readonly genesisHash?: string;
  readonly seasonId: string;
  readonly seasonTitle: string;
  readonly description?: string;
  readonly notes?: string;
  readonly snapshotAtMs: number;
  readonly snapshotSlot?: string;
  readonly players: readonly CanonicalSeasonPlayerEntry[];
  readonly badgeClaims: readonly CanonicalBadgeClaimEntry[];
  readonly totals: SeasonSnapshotTotals;
  readonly playersMerkleRoot: string;
  readonly badgeClaimsMerkleRoot: string;
  readonly merkleRoot: string;
  readonly metadata?: Readonly<Record<string, CanonicalJsonValue>>;
}

export interface DevnetSeasonSnapshot extends CanonicalSeasonSnapshotPayload {
  readonly digestAlgorithm: 'SHA-256';
  readonly snapshotSha256: string;
  readonly authScheme?: 'hmac-sha256';
  readonly authTag?: string;
}

export interface BuildSeasonSnapshotOptions {
  readonly hmacSecret?: string | Uint8Array;
}

export interface VerifySeasonSnapshotOptions {
  readonly cluster?: string;
  readonly rpcUrl?: string;
  readonly expectedSeasonId?: string;
  readonly hmacSecret?: string | Uint8Array;
  readonly requireHmac?: boolean;
  readonly requireCanonicalFormatting?: boolean;
}

export type SeasonSnapshotVerificationReason =
  | 'verified'
  | 'invalid_json'
  | 'duplicate_json_key'
  | 'non_canonical_json'
  | 'invalid_shape'
  | 'schema_version_mismatch'
  | 'prototype_pollution_key'
  | 'disallowed_cluster'
  | 'disallowed_rpc_url'
  | 'disallowed_genesis_hash'
  | 'disallowed_network_marker'
  | 'financial_language_violation'
  | 'bigint_out_of_bounds'
  | 'bigint_overflow'
  | 'invalid_number'
  | 'invalid_wallet'
  | 'invalid_tx_signature'
  | 'invalid_nonce'
  | 'season_mismatch'
  | 'duplicate_player'
  | 'duplicate_claim'
  | 'conflicting_replay_entry'
  | 'non_canonical_order'
  | 'totals_mismatch'
  | 'players_merkle_root_mismatch'
  | 'badge_claims_merkle_root_mismatch'
  | 'merkle_root_mismatch'
  | 'invalid_digest_format'
  | 'snapshot_digest_mismatch'
  | 'hmac_secret_required'
  | 'invalid_hmac_format'
  | 'hmac_mismatch';

export interface SeasonSnapshotVerificationResult {
  readonly valid: boolean;
  readonly reason: SeasonSnapshotVerificationReason;
  readonly error?: string;
  readonly computedSnapshotSha256: string | null;
  readonly expectedSnapshotSha256: string | null;
  readonly computedMerkleRoot: string | null;
  readonly expectedMerkleRoot: string | null;
  readonly hmacVerified: boolean;
  readonly snapshot: DevnetSeasonSnapshot | null;
}

export type SeasonMerkleSiblingPosition = 'left' | 'right';

export interface SeasonMerkleProofStep {
  readonly position: SeasonMerkleSiblingPosition;
  readonly sibling: string;
}

export interface SeasonMerkleInclusionProof {
  readonly schemaVersion: typeof SEASON_SNAPSHOT_SCHEMA_VERSION;
  readonly leafDomain: string;
  readonly leaf: string;
  readonly leafHash: string;
  readonly leafIndex: number;
  readonly leafCount: number;
  readonly proof: readonly SeasonMerkleProofStep[];
  readonly root: string;
}

export type SeasonMerkleProofVerificationReason =
  | 'verified'
  | 'invalid_proof'
  | 'schema_version_mismatch'
  | 'prototype_pollution_key'
  | 'invalid_leaf_domain'
  | 'invalid_proof_length'
  | 'invalid_sibling_order'
  | 'invalid_hash_format'
  | 'leaf_hash_mismatch'
  | 'root_mismatch';

export interface SeasonMerkleProofVerificationResult {
  readonly valid: boolean;
  readonly reason: SeasonMerkleProofVerificationReason;
  readonly error?: string;
  readonly computedRoot: string | null;
  readonly expectedRoot: string | null;
}

export interface SeasonPolicyScanResult {
  readonly clean: boolean;
  readonly matchedRules: readonly string[];
  readonly normalizedText: string;
}

export interface ClaimRegistryStats {
  readonly claimCount: number;
  readonly compositeCount: number;
  readonly mintNonceCount: number;
  readonly txSignatureCount: number;
}

// ─── Node Built-in Crypto Resolution (Isomorphic Browser-Safe Fallback) ──────

interface NodeCryptoLike {
  createHash(algorithm: string): {
    update(data: string | Uint8Array): {
      digest(): Uint8Array;
      digest(encoding: 'hex'): string;
    };
  };
  createHmac(algorithm: string, key: string | Uint8Array): {
    update(data: string | Uint8Array): {
      digest(): Uint8Array;
      digest(encoding: 'hex'): string;
    };
  };
  timingSafeEqual(a: Uint8Array, b: Uint8Array): boolean;
}

const TEXT_ENCODER = new TextEncoder();
let cachedNodeCrypto: NodeCryptoLike | null | undefined = undefined;

function getNodeCryptoSync(): NodeCryptoLike | null {
  if (cachedNodeCrypto !== undefined) {
    return cachedNodeCrypto;
  }
  try {
    const g = globalThis as {
      process?: {
        getBuiltinModule?: (id: string) => NodeCryptoLike | undefined;
      };
    };
    const mod = g.process?.getBuiltinModule?.('node:' + 'crypto');
    if (
      mod &&
      typeof mod.createHash === 'function' &&
      typeof mod.createHmac === 'function' &&
      typeof mod.timingSafeEqual === 'function'
    ) {
      cachedNodeCrypto = mod;
      return cachedNodeCrypto;
    }
  } catch {
    // Browser runtime without node:crypto: fall back to pure-TS SHA-256/HMAC.
  }
  cachedNodeCrypto = null;
  return null;
}

const FALLBACK_SHA256_K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);

const FALLBACK_SHA256_INIT = new Uint32Array([
  0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
]);

function rotr32(x: number, n: number): number {
  return (x >>> n) | (x << (32 - n));
}

function sha256BytesFallback(data: Uint8Array): Uint8Array {
  const bitLen = data.length * 8;
  const padLen = ((56 - ((data.length + 1) % 64)) + 64) % 64;
  const totalLen = data.length + 1 + padLen + 8;
  const buf = new Uint8Array(totalLen);
  buf.set(data, 0);
  buf[data.length] = 0x80;
  const view = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
  view.setUint32(totalLen - 8, Math.floor(bitLen / 0x1_0000_0000), false);
  view.setUint32(totalLen - 4, bitLen >>> 0, false);

  const h = new Uint32Array(FALLBACK_SHA256_INIT);
  const w = new Uint32Array(64);
  for (let offset = 0; offset < totalLen; offset += 64) {
    for (let i = 0; i < 16; i++) w[i] = view.getUint32(offset + i * 4, false);
    for (let i = 16; i < 64; i++) {
      const s0 = rotr32(w[i - 15], 7) ^ rotr32(w[i - 15], 18) ^ (w[i - 15] >>> 3);
      const s1 = rotr32(w[i - 2], 17) ^ rotr32(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
    }
    let [a, b, c, d, e, f, g, hh] = h;
    for (let i = 0; i < 64; i++) {
      const S1 = rotr32(e, 6) ^ rotr32(e, 11) ^ rotr32(e, 25);
      const ch = (e & f) ^ (~e & g);
      const temp1 = (hh + S1 + ch + FALLBACK_SHA256_K[i] + w[i]) >>> 0;
      const S0 = rotr32(a, 2) ^ rotr32(a, 13) ^ rotr32(a, 22);
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const temp2 = (S0 + maj) >>> 0;
      hh = g;
      g = f;
      f = e;
      e = (d + temp1) >>> 0;
      d = c;
      c = b;
      b = a;
      a = (temp1 + temp2) >>> 0;
    }
    h[0] = (h[0] + a) >>> 0;
    h[1] = (h[1] + b) >>> 0;
    h[2] = (h[2] + c) >>> 0;
    h[3] = (h[3] + d) >>> 0;
    h[4] = (h[4] + e) >>> 0;
    h[5] = (h[5] + f) >>> 0;
    h[6] = (h[6] + g) >>> 0;
    h[7] = (h[7] + hh) >>> 0;
  }
  const out = new Uint8Array(32);
  const outView = new DataView(out.buffer);
  for (let i = 0; i < 8; i++) outView.setUint32(i * 4, h[i], false);
  return out;
}

function bytesToHexLower(bytes: Uint8Array): string {
  let out = '';
  for (let i = 0; i < bytes.length; i++) {
    out += bytes[i].toString(16).padStart(2, '0');
  }
  return out;
}

function sha256HexBytes(bytes: Uint8Array): string {
  const nc = getNodeCryptoSync();
  if (nc) {
    return nc.createHash('sha256').update(bytes).digest('hex');
  }
  return bytesToHexLower(sha256BytesFallback(bytes));
}

function sha256HexString(data: string): string {
  return sha256HexBytes(TEXT_ENCODER.encode(data));
}

function concatBytes(parts: readonly Uint8Array[]): Uint8Array {
  let total = 0;
  for (const p of parts) total += p.byteLength;
  const out = new Uint8Array(total);
  let offset = 0;
  for (const p of parts) {
    out.set(p, offset);
    offset += p.byteLength;
  }
  return out;
}

function normalizeHmacKey(secret: string | Uint8Array): Uint8Array {
  if (typeof secret === 'string') {
    if (secret.length === 0) {
      throw new SeasonSnapshotError('INVALID_CONFIG', 'HMAC secret must be a non-empty string.');
    }
    return TEXT_ENCODER.encode(secret);
  }
  if (secret instanceof Uint8Array && secret.byteLength > 0) {
    return secret;
  }
  throw new SeasonSnapshotError(
    'INVALID_CONFIG',
    'HMAC secret must be a non-empty string or Uint8Array.',
  );
}

function hmacSha256Hex(message: string, secret: string | Uint8Array): string {
  const keyBytes = normalizeHmacKey(secret);
  const msgBytes = TEXT_ENCODER.encode(message);
  const nc = getNodeCryptoSync();
  if (nc) {
    return nc.createHmac('sha256', keyBytes).update(msgBytes).digest('hex');
  }
  const blockSize = 64;
  const keyBlock = new Uint8Array(blockSize);
  if (keyBytes.length > blockSize) {
    keyBlock.set(sha256BytesFallback(keyBytes), 0);
  } else {
    keyBlock.set(keyBytes, 0);
  }
  const oKeyPad = new Uint8Array(blockSize + 32);
  const iKeyPad = new Uint8Array(blockSize + msgBytes.length);
  for (let i = 0; i < blockSize; i++) {
    oKeyPad[i] = keyBlock[i] ^ 0x5c;
    iKeyPad[i] = keyBlock[i] ^ 0x36;
  }
  iKeyPad.set(msgBytes, blockSize);
  oKeyPad.set(sha256BytesFallback(iKeyPad), blockSize);
  return bytesToHexLower(sha256BytesFallback(oKeyPad));
}

const SHA256_HEX_64_RE = /^[0-9a-f]{64}$/i;

function hexToBytes32Strict(hex: string, field: string): Uint8Array {
  if (typeof hex !== 'string' || !SHA256_HEX_64_RE.test(hex)) {
    throw new SeasonSnapshotError(
      'INVALID_MERKLE_PROOF',
      `${field} must be a 64-character hexadecimal SHA-256 digest.`,
      { field },
    );
  }
  const normalized = hex.toLowerCase();
  const out = new Uint8Array(32);
  for (let i = 0; i < 32; i++) {
    out[i] = parseInt(normalized.slice(i * 2, i * 2 + 2), 16);
  }
  return out;
}

// ─── Null-Prototype & Prototype-Pollution Hardening ──────────────────────────

const FORBIDDEN_OBJECT_KEYS = new Set(['__proto__', 'constructor', 'prototype']);

function createNullProtoRecord<T = unknown>(): Record<string, T> {
  return Object.create(null) as Record<string, T>;
}

function freezeNullProto<T extends object>(entries: T): Readonly<T> {
  const out = Object.create(null) as Record<string, unknown>;
  for (const key of Object.getOwnPropertyNames(entries)) {
    if (FORBIDDEN_OBJECT_KEYS.has(key)) {
      throw new SeasonSnapshotError(
        'PROTOTYPE_POLLUTION_KEY',
        `Rejected forbidden prototype-pollution key "${key}".`,
        { key },
      );
    }
    const val = (entries as Record<string, unknown>)[key];
    if (val !== undefined) {
      out[key] = val;
    }
  }
  return Object.freeze(out) as Readonly<T>;
}

function hasNullKey<T>(record: Record<string, T>, key: string): boolean {
  return Object.prototype.hasOwnProperty.call(record, key);
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  if (value === null || typeof value !== 'object' || Array.isArray(value)) {
    return false;
  }
  const proto = Object.getPrototypeOf(value);
  return proto === Object.prototype || proto === null;
}

function assertNoForbiddenKeys(obj: object, fieldPath: string): string[] {
  if (Object.getOwnPropertySymbols(obj).length > 0) {
    throw new SeasonSnapshotError(
      'INVALID_INPUT',
      `Symbol keys are not permitted in ${fieldPath}.`,
      { field: fieldPath },
    );
  }
  const ownKeys = Object.getOwnPropertyNames(obj);
  for (const key of ownKeys) {
    const desc = Object.getOwnPropertyDescriptor(obj, key);
    if (desc && (typeof desc.get === 'function' || typeof desc.set === 'function')) {
      throw new SeasonSnapshotError(
        'PROTOTYPE_POLLUTION_KEY',
        `Rejected disallowed accessor/getter property "${key}" in ${fieldPath} (TOCTOU protection).`,
        { field: fieldPath, key },
      );
    }
    const cleanedKey = key.replace(/[\u200B-\u200F\u202A-\u202E\u2060-\u206F\uFEFF\u00AD]/g, '').replace(EXTRA_INVISIBLE_GLOBAL_RE, '').trim().toLowerCase();
    if (FORBIDDEN_OBJECT_KEYS.has(key) || FORBIDDEN_OBJECT_KEYS.has(cleanedKey)) {
      throw new SeasonSnapshotError(
        'PROTOTYPE_POLLUTION_KEY',
        `Rejected forbidden prototype-pollution key "${key}" in ${fieldPath}.`,
        { field: fieldPath, key },
      );
    }
  }
  return ownKeys;
}

function assertArrayIntegrity(arr: unknown[], fieldPath: string): void {
  if (Object.getOwnPropertySymbols(arr).length > 0) {
    throw new SeasonSnapshotError(
      'INVALID_INPUT',
      `Symbol keys are not permitted on array at ${fieldPath}.`,
      { field: fieldPath },
    );
  }
  for (const key of Object.getOwnPropertyNames(arr)) {
    if (FORBIDDEN_OBJECT_KEYS.has(key)) {
      throw new SeasonSnapshotError(
        'PROTOTYPE_POLLUTION_KEY',
        `Rejected forbidden prototype-pollution key "${key}" on array at ${fieldPath}.`,
        { field: fieldPath, key },
      );
    }
    if (key !== 'length') {
      const idx = Number(key);
      if (!Number.isInteger(idx) || idx < 0 || idx >= arr.length || String(idx) !== key) {
        throw new SeasonSnapshotError(
          'INVALID_INPUT',
          `Unexpected non-index own property "${key}" on array at ${fieldPath}.`,
          { field: fieldPath, key },
        );
      }
    }
  }
  for (let i = 0; i < arr.length; i++) {
    if (!Object.prototype.hasOwnProperty.call(arr, i)) {
      throw new SeasonSnapshotError(
        'INVALID_INPUT',
        `Sparse array hole at ${fieldPath}[${i}] is not permitted.`,
        { field: `${fieldPath}[${i}]` },
      );
    }
  }
}

// ─── Unicode / Homoglyph / ZWSP Folding & Policy Guards ──────────────────────

const CONTROL_OR_INVISIBLE_RE =
  /[\u0000-\u001F\u007F-\u009F\u00AD\u034F\u061C\u115F\u1160\u17B4\u17B5\u180E\u200B-\u200F\u2028-\u202E\u2060-\u206F\u2800\u3164\uFE00-\uFE0F\uFEFF\uFFA0]|\uDB40[\uDC00-\uDC7F]/;
const EXTRA_INVISIBLE_GLOBAL_RE = /[\u2800\u180E\u034F\u115F\u1160\u17B4\u17B5\u3164\uFFA0]/g;
const LONE_SURROGATE_RE =
  /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/;
const NON_ASCII_RE = /[^\x00-\x7F]/;
const PRINTABLE_ASCII_NO_SPACE_RE = /^[\x21-\x7E]+$/;
const IDENTIFIER_RE = /^[A-Za-z0-9][A-Za-z0-9._:@/-]{0,127}$/;
const NONCE_RE = /^[A-Za-z0-9._:-]{1,128}$/;
const BASE58_TX_SIG_RE = /^[1-9A-HJ-NP-Za-km-z]{64,88}$/;
const CANONICAL_UNSIGNED_INT_RE = /^(?:0|[1-9][0-9]{0,20})$/;

// Extended confusable homoglyphs layered on top of leaderboardVerifier's normalization.
const EXTRA_HOMOGLYPH_MAP: ReadonlyMap<string, string> = new Map<string, string>([
  ['\u017F', 's'], // Latin small long s
  ['\u0261', 'g'], // Latin small script g
  ['\u0570', 'h'], // Armenian small ho
  ['\u0578', 'n'], // Armenian small vo
  ['\u0585', 'o'], // Armenian small oh
  ['\u1D04', 'c'], // Latin small capital c
  ['\u1D07', 'e'], // Latin small capital e
  ['\u1D0F', 'o'], // Latin small capital o
  ['\u1D18', 'p'], // Latin small capital p
  ['\u1D1B', 't'], // Latin small capital t
  ['\u1D20', 'v'], // Latin small capital v
  ['\u217C', 'l'], // Small Roman numeral fifty
  ['\u2170', 'i'], // Small Roman numeral one
  ['\uFF04', '$'], // Fullwidth dollar
]);

const EXTRA_HOMOGLYPH_RE = new RegExp(
  `[${Array.from(EXTRA_HOMOGLYPH_MAP.keys()).join('')}]`,
  'g',
);

/**
 * Normalizes untrusted text with invisible-char stripping, NFKC, combining-mark removal,
 * and Cyrillic/Greek/Latin/Armenian confusable homoglyph folding.
 */
export function normalizeSeasonPolicyText(raw: string): string {
  const preCleaned = raw
    .replace(EXTRA_INVISIBLE_GLOBAL_RE, '')
    .replace(EXTRA_HOMOGLYPH_RE, (ch) => EXTRA_HOMOGLYPH_MAP.get(ch) ?? ch);
  return normalizeTextForPolicyScan(preCleaned);
}

function buildPolicyScanVariants(normalizedText: string): readonly string[] {
  const spacedPunctuation = normalizedText
    .replace(/[-_/.,:;!?()[\]{}|\\+*~`"'^]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
  const camelAndDigitSplit = spacedPunctuation
    .replace(/([a-z])([A-Z])/g, '$1 $2')
    .replace(/([A-Z]+)([A-Z][a-z])/g, '$1 $2')
    .replace(/([a-zA-Z])(\d)/g, '$1 $2')
    .replace(/(\d)([a-zA-Z])/g, '$1 $2');
  const collapsedSpelledOut = spacedPunctuation.replace(
    /\b([a-zA-Z])(?:\s+([a-zA-Z])){2,}\b/g,
    (match) => match.replace(/\s+/g, ''),
  );
  // Collapse punctuation within individual tokens without merging separate English words
  // (avoids false positives like "Fastest Net" -> "FastestNet" matching "testnet").
  const perTokenCompact = normalizedText
    .split(/\s+/)
    .map((tok) => tok.replace(/[-_/.,:;!?()[\]{}|\\+*~`"'^]+/g, ''))
    .join(' ');
  return [normalizedText, spacedPunctuation, camelAndDigitSplit, collapsedSpelledOut, perTokenCompact];
}

const SEASON_EXTRA_FINANCIAL_RULES: ReadonlyArray<{
  readonly id: string;
  readonly rx: RegExp;
  readonly matchCompact?: boolean;
}> = Object.freeze([
  {
    id: 'airdrop_value',
    rx: /\b(?:airdrop[\s_-]*(?:value|worth|valuation|payout|price|profit|return|rewards?\s+worth|usd|usdc|sol|cash|money)|airdropvalue|airdropworth|valued?\s+at\s+\$?\d+|(?:cash|fiat|monetary|real[\s_-]*world|dollar|usd|usdc|token)[\s_-]*value)\b/i,
  },
  {
    id: 'token_and_staking_yield',
    rx: /\b(?:token[\s_-]*yield|staking[\s_-]*yield|stake[\s_-]*yield|yield[\s_-]*bearing|yield[\s_-]*rate|interest[\s_-]*rate|compound[\s_-]*interest|(?:annual|expected|monthly|weekly|daily|net|target|projected)[\s_-]*returns?|financial[\s_-]*gains?)\b/i,
  },
  {
    id: 'presale_and_token_launch',
    rx: /\b(?:presale|pre[\s_-]*sale|private[\s_-]*sale|public[\s_-]*sale|seed[\s_-]*round|whitelist[\s_-]*sale|token[\s_-]*launch\s+price)\b/i,
  },
  {
    id: 'monetary_redemption',
    rx: /\b(?:redeem(?:able)?\s+for\s+(?:cash|fiat|usd|usdc|money|sol)|cash[\s_-]*payouts?|monetary[\s_-]*(?:rewards?|prizes?|payouts?|incentives?|compensation)|earn\s+(?:usd|usdc|dollars|money|cash|sol|crypto))\b/i,
  },
  {
    id: 'compact_financial_evasion',
    rx: /(?:tokenyield|stakingyield|airdropvalue|profitshare|revenueshare|financialreturn|guaranteedreturn|passiveincome|tokensale|presale)/i,
    matchCompact: true,
  },
]);

const NON_DEVNET_TEXT_RULES: ReadonlyArray<{
  readonly id: string;
  readonly rx: RegExp;
  readonly matchCompact?: boolean;
}> = Object.freeze([
  {
    id: 'mainnet_marker',
    rx: /\b(?:mainnet(?:[\s_-]*beta)?|main[\s_-]*net(?:[\s_-]*beta)?)\b/i,
  },
  {
    id: 'testnet_marker',
    rx: /\b(?:testnet|test[\s_-]*net)\b/i,
  },
  {
    id: 'localnet_marker',
    rx: /\b(?:localnet|local[\s_-]*net)\b/i,
  },
  {
    id: 'non_devnet_genesis_marker',
    rx: new RegExp(
      `(?:${SOLANA_GENESIS_HASHES.mainnetBeta}|${SOLANA_GENESIS_HASHES.testnet})`,
      'i',
    ),
  },
  {
    id: 'mainnet_compact_marker',
    rx: /(?:mainnetbeta|mainnet|testnet|localnet)/i,
    matchCompact: true,
  },
]);

/**
 * Scans text for disallowed investment / financial-return / token-yield / profit /
 * ROI / APR / APY / staking-yield / presale / airdrop-value language after full
 * NFKC + combining-mark + ZWSP + homoglyph normalization.
 */
export function scanSeasonFinancialLanguage(text: string): SeasonPolicyScanResult {
  if (typeof text !== 'string') {
    throw new SeasonSnapshotError('INVALID_INPUT', 'Policy scan input must be a string.');
  }
  const normalizedText = normalizeSeasonPolicyText(text);
  const baseScan = scanFinancialReturnLanguage(normalizedText);
  const matched = new Set<string>(baseScan.matchedRules);

  const [norm, spaced, camelSplit, collapsed, perTokenCompact] =
    buildPolicyScanVariants(normalizedText);
  for (const rule of SEASON_EXTRA_FINANCIAL_RULES) {
    if (rule.matchCompact) {
      if (rule.rx.test(perTokenCompact) || rule.rx.test(collapsed)) {
        matched.add(rule.id);
      }
    } else if (
      rule.rx.test(norm) ||
      rule.rx.test(spaced) ||
      rule.rx.test(camelSplit) ||
      rule.rx.test(collapsed) ||
      rule.rx.test(perTokenCompact)
    ) {
      matched.add(rule.id);
    }
  }

  return Object.freeze({
    clean: matched.size === 0,
    matchedRules: Object.freeze([...matched]),
    normalizedText,
  });
}

/**
 * Scans text for disallowed non-devnet cluster/genesis markers (mainnet, mainnet-beta,
 * testnet, localnet, mainnet/testnet genesis hashes) after Unicode/homoglyph/ZWSP folding.
 */
export function scanNonDevnetMarkers(text: string): SeasonPolicyScanResult {
  if (typeof text !== 'string') {
    throw new SeasonSnapshotError('INVALID_INPUT', 'Network marker scan input must be a string.');
  }
  const normalizedText = normalizeSeasonPolicyText(text);
  const matched = new Set<string>();
  const [norm, spaced, camelSplit, collapsed, perTokenCompact] =
    buildPolicyScanVariants(normalizedText);

  for (const rule of NON_DEVNET_TEXT_RULES) {
    if (rule.matchCompact) {
      if (rule.rx.test(perTokenCompact) || rule.rx.test(collapsed)) {
        matched.add(rule.id);
      }
    } else if (
      rule.rx.test(norm) ||
      rule.rx.test(spaced) ||
      rule.rx.test(camelSplit) ||
      rule.rx.test(collapsed) ||
      rule.rx.test(perTokenCompact)
    ) {
      matched.add(rule.id);
    }
  }

  return Object.freeze({
    clean: matched.size === 0,
    matchedRules: Object.freeze([...matched]),
    normalizedText,
  });
}

/**
 * Strictly enforces Solana DEVNET ONLY cluster tag for season snapshots.
 * Rejects mainnet, mainnet-beta, testnet, localnet, empty/whitespace-padded strings,
 * and any Unicode/homoglyph/ZWSP-obfuscated variants.
 */
export function assertSeasonDevnetCluster(
  rawCluster: unknown,
  options: { allowUndefinedDefault?: boolean } = {},
): DevnetOnlyCluster {
  if (rawCluster === undefined) {
    if (options.allowUndefinedDefault) {
      return 'devnet';
    }
    throw new DevnetGuardrailError(
      'Missing required Solana cluster tag. Season snapshot strictly requires cluster "devnet".',
      { allowedClusters: ['devnet'] },
    );
  }
  if (typeof rawCluster !== 'string') {
    throw new DevnetGuardrailError(
      `Blocked non-string cluster tag of type "${typeof rawCluster}". Strictly Solana devnet only.`,
      { allowedClusters: ['devnet'] },
    );
  }
  if (
    CONTROL_OR_INVISIBLE_RE.test(rawCluster) ||
    LONE_SURROGATE_RE.test(rawCluster) ||
    NON_ASCII_RE.test(rawCluster) ||
    rawCluster.trim() !== rawCluster
  ) {
    throw new DevnetGuardrailError(
      'Blocked cluster tag containing whitespace, control, invisible Unicode, non-ASCII/homoglyph, or unpaired surrogate characters.',
      { allowedClusters: ['devnet'] },
    );
  }
  return assertStrictDevnetCluster(rawCluster, { allowUndefinedDefault: false });
}

/**
 * Strictly enforces Solana DEVNET ONLY HTTPS RPC URLs.
 */
export function assertSeasonDevnetRpcUrl(rawUrl: unknown): string {
  return assertStrictDevnetRpcUrl(rawUrl);
}

/**
 * Strictly enforces Solana DEVNET ONLY genesis hash (`EtWTRABZaYq6iMfeYKouRu166VU2xqa1wcaWoxPkrZBG`).
 * Fails closed on mainnet-beta, testnet, localnet/random, unknown, or obfuscated hashes.
 */
export function assertSeasonDevnetGenesisHash(rawGenesisHash: unknown): string {
  if (typeof rawGenesisHash !== 'string') {
    throw new DevnetGuardrailError(
      `Blocked non-string genesisHash of type "${typeof rawGenesisHash}". Strictly Solana devnet genesis hash only.`,
      { allowedGenesisHash: SOLANA_GENESIS_HASHES.devnet },
    );
  }
  if (
    CONTROL_OR_INVISIBLE_RE.test(rawGenesisHash) ||
    LONE_SURROGATE_RE.test(rawGenesisHash) ||
    NON_ASCII_RE.test(rawGenesisHash) ||
    !PRINTABLE_ASCII_NO_SPACE_RE.test(rawGenesisHash)
  ) {
    throw new DevnetGuardrailError(
      'Blocked genesisHash containing whitespace, control, invisible Unicode, non-ASCII/homoglyph, or unpaired surrogate characters.',
      { allowedGenesisHash: SOLANA_GENESIS_HASHES.devnet },
    );
  }
  if (rawGenesisHash !== SOLANA_GENESIS_HASHES.devnet) {
    throw new DevnetGuardrailError(
      `Blocked non-devnet genesisHash "${rawGenesisHash}". Season snapshots strictly require Solana devnet genesis hash.`,
      {
        requestedGenesisHash: rawGenesisHash,
        allowedGenesisHash: SOLANA_GENESIS_HASHES.devnet,
      },
    );
  }
  return SOLANA_GENESIS_HASHES.devnet;
}

/**
 * Validates `schemaVersion` strictly against `SEASON_SNAPSHOT_SCHEMA_VERSION` (`"1.0.0"`).
 */
export function assertValidSeasonSchemaVersion(
  rawVersion: unknown,
  options: { allowUndefinedDefault?: boolean } = {},
): typeof SEASON_SNAPSHOT_SCHEMA_VERSION {
  if (rawVersion === undefined) {
    if (options.allowUndefinedDefault) {
      return SEASON_SNAPSHOT_SCHEMA_VERSION;
    }
    throw new SeasonSnapshotError(
      'SCHEMA_VERSION_MISMATCH',
      `Missing required schemaVersion: expected "${SEASON_SNAPSHOT_SCHEMA_VERSION}".`,
      { expected: SEASON_SNAPSHOT_SCHEMA_VERSION },
    );
  }
  if (typeof rawVersion !== 'string') {
    throw new SeasonSnapshotError(
      'SCHEMA_VERSION_MISMATCH',
      `Invalid schemaVersion type "${typeof rawVersion}": expected "${SEASON_SNAPSHOT_SCHEMA_VERSION}".`,
      { expected: SEASON_SNAPSHOT_SCHEMA_VERSION },
    );
  }
  if (
    CONTROL_OR_INVISIBLE_RE.test(rawVersion) ||
    LONE_SURROGATE_RE.test(rawVersion) ||
    NON_ASCII_RE.test(rawVersion) ||
    rawVersion !== SEASON_SNAPSHOT_SCHEMA_VERSION
  ) {
    throw new SeasonSnapshotError(
      'SCHEMA_VERSION_MISMATCH',
      `Unsupported season snapshot schemaVersion "${rawVersion}": expected "${SEASON_SNAPSHOT_SCHEMA_VERSION}".`,
      { expected: SEASON_SNAPSHOT_SCHEMA_VERSION, received: rawVersion },
    );
  }
  return SEASON_SNAPSHOT_SCHEMA_VERSION;
}

function assertCleanPolicyText(value: string, fieldPath: string): void {
  const finScan = scanSeasonFinancialLanguage(value);
  if (!finScan.clean) {
    throw new SeasonSnapshotError(
      'FINANCIAL_LANGUAGE_VIOLATION',
      `Rejected disallowed investment / financial-return language in ${fieldPath} (${finScan.matchedRules.join(', ')}).`,
      { field: fieldPath, matchedRules: finScan.matchedRules },
    );
  }
  const netScan = scanNonDevnetMarkers(value);
  if (!netScan.clean) {
    throw new DevnetGuardrailError(
      `Blocked disallowed non-devnet cluster/genesis marker in ${fieldPath} (${netScan.matchedRules.join(', ')}).`,
      { field: fieldPath, matchedRules: netScan.matchedRules },
    );
  }
}

// ─── Strict BigInt & Primitive Validators ────────────────────────────────────

/**
 * Parses and validates a non-negative integer within `[min, max]` (default `[0n, MAX_SAFE_BIGINT]`).
 * Rejects negatives, overflow, NaN, Infinity, non-integer floats, unsafe JS numbers
 * (> Number.MAX_SAFE_INTEGER), non-canonical strings (signs, whitespace, leading zeros),
 * and non-numeric types.
 */
export function parseBoundedNonNegativeBigInt(
  value: unknown,
  field: string,
  bounds: { readonly min?: bigint; readonly max?: bigint } = {},
): bigint {
  const min = bounds.min ?? MIN_SAFE_BIGINT;
  const max = bounds.max ?? MAX_SAFE_BIGINT;

  let parsed: bigint;
  if (typeof value === 'bigint') {
    parsed = value;
  } else if (typeof value === 'number') {
    if (!Number.isFinite(value) || !Number.isSafeInteger(value)) {
      throw new SeasonSnapshotError(
        'BIGINT_OUT_OF_BOUNDS',
        `${field} must be a finite safe integer (received non-finite, float, or unsafe JS number).`,
        { field, receivedType: typeof value },
      );
    }
    const normalized = Object.is(value, -0) ? 0 : value;
    parsed = BigInt(normalized);
  } else if (typeof value === 'string') {
    if (
      CONTROL_OR_INVISIBLE_RE.test(value) ||
      LONE_SURROGATE_RE.test(value) ||
      NON_ASCII_RE.test(value) ||
      !CANONICAL_UNSIGNED_INT_RE.test(value)
    ) {
      throw new SeasonSnapshotError(
        'BIGINT_OUT_OF_BOUNDS',
        `${field} string must be a canonical non-negative base-10 integer without whitespace, signs, decimals, or leading zeros.`,
        { field },
      );
    }
    parsed = BigInt(value);
  } else {
    throw new SeasonSnapshotError(
      'BIGINT_OUT_OF_BOUNDS',
      `${field} must be a non-negative bigint, finite safe integer, or canonical integer string.`,
      { field, receivedType: typeof value },
    );
  }

  if (parsed < min || parsed > max) {
    throw new SeasonSnapshotError(
      'BIGINT_OUT_OF_BOUNDS',
      `${field} (${parsed.toString(10)}) is out of allowed BigInt bounds [${min.toString(10)}, ${max.toString(10)}].`,
      { field, value: parsed.toString(10), min: min.toString(10), max: max.toString(10) },
    );
  }
  return parsed;
}

function addBoundedBigInt(
  a: bigint,
  b: bigint,
  field: string,
  max: bigint = MAX_SAFE_BIGINT,
): bigint {
  if (b > max - a) {
    throw new SeasonSnapshotError(
      'BIGINT_OVERFLOW',
      `${field} addition overflowed MAX_SAFE_BIGINT (${max.toString(10)}).`,
      { field, max: max.toString(10) },
    );
  }
  return a + b;
}

function assertSafeInteger(
  value: unknown,
  field: string,
  min: number,
  max: number = Number.MAX_SAFE_INTEGER,
): number {
  if (typeof value !== 'number' || !Number.isFinite(value) || !Number.isSafeInteger(value)) {
    throw new SeasonSnapshotError(
      'INVALID_NUMBER',
      `${field} must be a finite safe integer.`,
      { field, receivedType: typeof value },
    );
  }
  const normalized = Object.is(value, -0) ? 0 : value;
  if (normalized < min || normalized > max) {
    throw new SeasonSnapshotError(
      'INVALID_NUMBER',
      `${field} (${normalized}) out of allowed range [${min}, ${max}].`,
      { field, value: normalized, min, max },
    );
  }
  return normalized;
}

function assertCleanIdentifier(value: unknown, field: string): string {
  if (typeof value !== 'string') {
    throw new SeasonSnapshotError('INVALID_INPUT', `${field} must be a non-empty string.`, {
      field,
    });
  }
  if (LONE_SURROGATE_RE.test(value)) {
    throw new SeasonSnapshotError(
      'INVALID_INPUT',
      `${field} contains unpaired UTF-16 surrogate.`,
      { field },
    );
  }
  if (FORBIDDEN_OBJECT_KEYS.has(value)) {
    throw new SeasonSnapshotError(
      'PROTOTYPE_POLLUTION_KEY',
      `${field} cannot use reserved prototype key "${value}".`,
      { field, key: value },
    );
  }
  // Policy checks run BEFORE rejecting ZWSP so obfuscated attacks report policy violations.
  assertCleanPolicyText(value, field);
  if (CONTROL_OR_INVISIBLE_RE.test(value) || NON_ASCII_RE.test(value)) {
    throw new SeasonSnapshotError(
      'INVALID_INPUT',
      `${field} must contain only printable ASCII identifier characters.`,
      { field },
    );
  }
  if (
    value.length === 0 ||
    value.length > MAX_SEASON_IDENTIFIER_LENGTH ||
    value.trim() !== value ||
    !IDENTIFIER_RE.test(value)
  ) {
    throw new SeasonSnapshotError(
      'INVALID_INPUT',
      `${field} must be 1-${MAX_SEASON_IDENTIFIER_LENGTH} ASCII identifier chars without leading/trailing whitespace.`,
      { field },
    );
  }
  return value;
}

function assertCleanNonce(value: unknown, field: string): string {
  if (typeof value !== 'string') {
    throw new SeasonSnapshotError('INVALID_NONCE', `${field} must be a non-empty ASCII string.`, {
      field,
    });
  }
  if (LONE_SURROGATE_RE.test(value)) {
    throw new SeasonSnapshotError(
      'INVALID_NONCE',
      `${field} contains unpaired UTF-16 surrogate.`,
      { field },
    );
  }
  if (FORBIDDEN_OBJECT_KEYS.has(value)) {
    throw new SeasonSnapshotError(
      'PROTOTYPE_POLLUTION_KEY',
      `${field} cannot use reserved prototype key "${value}".`,
      { field, key: value },
    );
  }
  assertCleanPolicyText(value, field);
  if (
    CONTROL_OR_INVISIBLE_RE.test(value) ||
    NON_ASCII_RE.test(value) ||
    value.trim() !== value ||
    !NONCE_RE.test(value)
  ) {
    throw new SeasonSnapshotError(
      'INVALID_NONCE',
      `${field} must be 1-128 ASCII characters matching [A-Za-z0-9._:-].`,
      { field },
    );
  }
  return value;
}

function assertCleanFreeText(
  value: unknown,
  field: string,
  maxLength: number = MAX_SEASON_TEXT_LENGTH,
): string {
  if (typeof value !== 'string') {
    throw new SeasonSnapshotError('INVALID_INPUT', `${field} must be a non-empty string.`, {
      field,
    });
  }
  if (LONE_SURROGATE_RE.test(value)) {
    throw new SeasonSnapshotError(
      'INVALID_INPUT',
      `${field} contains unpaired UTF-16 surrogate.`,
      { field },
    );
  }
  assertCleanPolicyText(value, field);
  if (CONTROL_OR_INVISIBLE_RE.test(value)) {
    throw new SeasonSnapshotError(
      'INVALID_INPUT',
      `${field} must not contain control or invisible Unicode characters.`,
      { field },
    );
  }
  const trimmed = value.trim();
  if (trimmed.length === 0 || trimmed.length > maxLength || trimmed !== value) {
    throw new SeasonSnapshotError(
      'INVALID_INPUT',
      `${field} must be a trimmed non-empty string (<= ${maxLength} chars).`,
      { field },
    );
  }
  return value;
}

function assertCanonicalWallet(value: unknown, field: string): string {
  if (typeof value !== 'string') {
    throw new SeasonSnapshotError('INVALID_WALLET', `${field} must be a Solana base58 public key.`, {
      field,
    });
  }
  if (
    CONTROL_OR_INVISIBLE_RE.test(value) ||
    LONE_SURROGATE_RE.test(value) ||
    NON_ASCII_RE.test(value) ||
    value.trim() !== value
  ) {
    throw new SeasonSnapshotError(
      'INVALID_WALLET',
      `${field} must be a trimmed ASCII base58 Solana public key.`,
      { field },
    );
  }
  if (FORBIDDEN_OBJECT_KEYS.has(value)) {
    throw new SeasonSnapshotError(
      'PROTOTYPE_POLLUTION_KEY',
      `${field} cannot use reserved prototype key "${value}".`,
      { field, key: value },
    );
  }
  try {
    const pk = validatePublicKey(value, field);
    const canonical = pk.toBase58();
    if (canonical !== value) {
      throw new SeasonSnapshotError(
        'INVALID_WALLET',
        `${field} is not in canonical Solana base58 representation.`,
        { field },
      );
    }
    return canonical;
  } catch (err) {
    if (err instanceof SeasonSnapshotError) throw err;
    throw new SeasonSnapshotError(
      'INVALID_WALLET',
      err instanceof Error ? err.message : `${field} is not a valid Solana public key.`,
      { field },
    );
  }
}

function assertCanonicalTxSignature(value: unknown, field: string): string {
  if (typeof value !== 'string') {
    throw new SeasonSnapshotError(
      'INVALID_TX_SIGNATURE',
      `${field} must be a Solana base58 transaction signature string.`,
      { field },
    );
  }
  if (
    CONTROL_OR_INVISIBLE_RE.test(value) ||
    LONE_SURROGATE_RE.test(value) ||
    NON_ASCII_RE.test(value) ||
    value.trim() !== value ||
    !BASE58_TX_SIG_RE.test(value)
  ) {
    throw new SeasonSnapshotError(
      'INVALID_TX_SIGNATURE',
      `${field} must be a 64-88 character base58 Solana transaction signature.`,
      { field },
    );
  }
  return value;
}

// ─── Metadata Sanitization (Null-Prototype + Policy + Bounds) ────────────────

interface SanitizeState {
  nodes: number;
  ancestors: Set<object>;
}

function sanitizeMetadataValue(
  value: unknown,
  fieldPath: string,
  depth: number,
  state: SanitizeState,
): CanonicalJsonValue {
  state.nodes += 1;
  if (state.nodes > MAX_SEASON_METADATA_NODES) {
    throw new SeasonSnapshotError(
      'INVALID_INPUT',
      `metadata exceeds maximum allowed node count (${MAX_SEASON_METADATA_NODES}).`,
      { field: fieldPath },
    );
  }
  if (depth > MAX_SEASON_METADATA_DEPTH) {
    throw new SeasonSnapshotError(
      'INVALID_INPUT',
      `metadata nesting depth exceeds maximum (${MAX_SEASON_METADATA_DEPTH}).`,
      { field: fieldPath },
    );
  }
  if (value === null || typeof value === 'boolean') {
    return value;
  }
  if (typeof value === 'bigint') {
    throw new SeasonSnapshotError(
      'BIGINT_OUT_OF_BOUNDS',
      `Raw BigInt is not permitted in canonical JSON ${fieldPath}; encode u64/BigInt values as bounded canonical decimal strings.`,
      { field: fieldPath },
    );
  }
  if (typeof value === 'number') {
    if (!Number.isFinite(value) || !Number.isSafeInteger(value)) {
      throw new SeasonSnapshotError(
        'INVALID_NUMBER',
        `${fieldPath} must be a finite safe integer (NaN, Infinity, floats, and unsafe integers are rejected).`,
        { field: fieldPath },
      );
    }
    return Object.is(value, -0) ? 0 : value;
  }
  if (typeof value === 'string') {
    if (LONE_SURROGATE_RE.test(value)) {
      throw new SeasonSnapshotError(
        'INVALID_INPUT',
        `${fieldPath} contains unpaired UTF-16 surrogate.`,
        { field: fieldPath },
      );
    }
    assertCleanPolicyText(value, fieldPath);
    if (CONTROL_OR_INVISIBLE_RE.test(value)) {
      throw new SeasonSnapshotError(
        'INVALID_INPUT',
        `${fieldPath} must not contain control or invisible Unicode characters.`,
        { field: fieldPath },
      );
    }
    if (value.length > MAX_SEASON_METADATA_STRING_LENGTH) {
      throw new SeasonSnapshotError(
        'INVALID_INPUT',
        `${fieldPath} exceeds maximum length (${MAX_SEASON_METADATA_STRING_LENGTH}).`,
        { field: fieldPath },
      );
    }
    return value;
  }
  if (Array.isArray(value)) {
    if (state.ancestors.has(value)) {
      throw new SeasonSnapshotError('INVALID_INPUT', `Circular reference in ${fieldPath}.`, {
        field: fieldPath,
      });
    }
    if (value.length > MAX_SEASON_METADATA_ARRAY_LENGTH) {
      throw new SeasonSnapshotError(
        'INVALID_INPUT',
        `${fieldPath} array exceeds maximum length (${MAX_SEASON_METADATA_ARRAY_LENGTH}).`,
        { field: fieldPath },
      );
    }
    assertArrayIntegrity(value, fieldPath);
    state.ancestors.add(value);
    try {
      const out: CanonicalJsonValue[] = [];
      for (let i = 0; i < value.length; i++) {
        out.push(sanitizeMetadataValue(value[i], `${fieldPath}[${i}]`, depth + 1, state));
      }
      return Object.freeze(out);
    } finally {
      state.ancestors.delete(value);
    }
  }
  if (isPlainObject(value)) {
    if (state.ancestors.has(value)) {
      throw new SeasonSnapshotError('INVALID_INPUT', `Circular reference in ${fieldPath}.`, {
        field: fieldPath,
      });
    }
    const ownKeys = assertNoForbiddenKeys(value, fieldPath);
    if (ownKeys.length > MAX_SEASON_METADATA_KEYS) {
      throw new SeasonSnapshotError(
        'INVALID_INPUT',
        `${fieldPath} exceeds maximum key count (${MAX_SEASON_METADATA_KEYS}).`,
        { field: fieldPath },
      );
    }
    const sortedKeys = [...ownKeys].sort(compareUtf8Codepoints);
    state.ancestors.add(value);
    try {
      const out = createNullProtoRecord<CanonicalJsonValue>();
      for (const k of sortedKeys) {
        if (LONE_SURROGATE_RE.test(k)) {
          throw new SeasonSnapshotError(
            'INVALID_INPUT',
            `metadata key in ${fieldPath} contains unpaired UTF-16 surrogate.`,
            { field: fieldPath },
          );
        }
        assertCleanPolicyText(k, `${fieldPath}.${k}(key)`);
        if (CONTROL_OR_INVISIBLE_RE.test(k)) {
          throw new SeasonSnapshotError(
            'INVALID_INPUT',
            `metadata key in ${fieldPath} must not contain control or invisible Unicode characters.`,
            { field: fieldPath },
          );
        }
        const desc = Object.getOwnPropertyDescriptor(value, k);
        if (!desc || !desc.enumerable) {
          throw new SeasonSnapshotError(
            'INVALID_INPUT',
            `Non-enumerable own key "${k}" is not permitted in ${fieldPath}.`,
            { field: fieldPath, key: k },
          );
        }
        const rawVal = value[k];
        if (rawVal === undefined) {
          throw new SeasonSnapshotError(
            'INVALID_INPUT',
            `Undefined value for key "${k}" is not permitted in ${fieldPath}.`,
            { field: fieldPath, key: k },
          );
        }
        out[k] = sanitizeMetadataValue(rawVal, `${fieldPath}.${k}`, depth + 1, state);
      }
      return Object.freeze(out);
    } finally {
      state.ancestors.delete(value);
    }
  }
  throw new SeasonSnapshotError(
    'INVALID_INPUT',
    `Unsupported value type "${typeof value}" in ${fieldPath}.`,
    { field: fieldPath },
  );
}

function sanitizeMetadataObject(
  rawMetadata: unknown,
  fieldPath: string,
): Readonly<Record<string, CanonicalJsonValue>> | undefined {
  if (rawMetadata === undefined) return undefined;
  if (!isPlainObject(rawMetadata)) {
    throw new SeasonSnapshotError(
      'INVALID_INPUT',
      `${fieldPath} must be a plain JSON object when provided.`,
      { field: fieldPath },
    );
  }
  const state: SanitizeState = { nodes: 0, ancestors: new Set() };
  return sanitizeMetadataValue(rawMetadata, fieldPath, 0, state) as Readonly<
    Record<string, CanonicalJsonValue>
  >;
}

// ─── Strict Canonical JSON Serializer & Null-Prototype Parser ────────────────

/**
 * Deterministically serializes an already-validated canonical value into sorted-key JSON
 * using UTF-8 codepoint key order (never locale-dependent).
 */
export function serializeCanonicalSeasonJson(value: CanonicalJsonValue): string {
  if (value === null) return 'null';
  if (typeof value === 'boolean') return value ? 'true' : 'false';
  if (typeof value === 'bigint') {
    throw new SeasonSnapshotError(
      'BIGINT_OUT_OF_BOUNDS',
      'Canonical JSON serialization does not permit raw BigInt values; use canonical decimal strings.',
    );
  }
  if (typeof value === 'number') {
    if (!Number.isFinite(value) || !Number.isSafeInteger(value)) {
      throw new SeasonSnapshotError(
        'INVALID_NUMBER',
        'Canonical JSON serialization only permits finite safe integers.',
      );
    }
    return JSON.stringify(Object.is(value, -0) ? 0 : value);
  }
  if (typeof value === 'string') {
    if (LONE_SURROGATE_RE.test(value)) {
      throw new SeasonSnapshotError(
        'INVALID_INPUT',
        'Canonical JSON serialization rejects strings with unpaired UTF-16 surrogates.',
      );
    }
    return JSON.stringify(value);
  }
  if (Array.isArray(value)) {
    return `[${value.map((item) => serializeCanonicalSeasonJson(item)).join(',')}]`;
  }
  if (!isPlainObject(value)) {
    throw new SeasonSnapshotError(
      'INVALID_INPUT',
      'Canonical JSON serialization only permits plain JSON objects.',
    );
  }
  const ownKeys = assertNoForbiddenKeys(value, 'canonicalJson');
  const keys = ownKeys.sort(compareUtf8Codepoints);
  const parts: string[] = [];
  for (const k of keys) {
    const v = value[k];
    if (v === undefined) continue;
    parts.push(`${JSON.stringify(k)}:${serializeCanonicalSeasonJson(v as CanonicalJsonValue)}`);
  }
  return `{${parts.join(',')}}`;
}

/**
 * Strict RFC 8259 JSON parser built for untrusted snapshots:
 *  - Constructs EVERY JSON object with `Object.create(null)` (zero prototype chain).
 *  - Fails closed at parse time on `__proto__`, `constructor`, or `prototype` keys.
 *  - Fails closed at parse time on duplicate keys in the same JSON object (defeats
 *    parser-differential smuggling such as `{"cluster":"mainnet","cluster":"devnet"}`).
 *  - Enforces maximum byte size, nesting depth, and node counts.
 *  - Rejects lone UTF-16 surrogates and non-finite/unsafe numbers.
 */
export function parseCanonicalJsonStrict(rawJson: string): unknown {
  if (typeof rawJson !== 'string') {
    throw new SeasonSnapshotError('INVALID_JSON', 'JSON input must be a string.');
  }
  if (TEXT_ENCODER.encode(rawJson).byteLength > MAX_SEASON_JSON_BYTES) {
    throw new SeasonSnapshotError(
      'INVALID_JSON',
      `JSON payload exceeds maximum allowed size (${MAX_SEASON_JSON_BYTES} bytes).`,
    );
  }
  if (LONE_SURROGATE_RE.test(rawJson)) {
    throw new SeasonSnapshotError(
      'INVALID_JSON',
      'JSON payload contains unpaired UTF-16 surrogate.',
    );
  }

  let pos = 0;
  const len = rawJson.length;
  let nodes = 0;

  function skipWs(): void {
    while (pos < len) {
      const c = rawJson.charCodeAt(pos);
      if (c === 0x20 || c === 0x09 || c === 0x0a || c === 0x0d) {
        pos += 1;
      } else {
        break;
      }
    }
  }

  function parseString(): string {
    if (rawJson.charCodeAt(pos) !== 0x22) {
      throw new SeasonSnapshotError('INVALID_JSON', `Expected '"' at position ${pos}.`);
    }
    const start = pos;
    pos += 1;
    let escaped = false;
    while (pos < len) {
      const ch = rawJson.charCodeAt(pos);
      if (escaped) {
        escaped = false;
        pos += 1;
        continue;
      }
      if (ch === 0x5c) {
        escaped = true;
        pos += 1;
        continue;
      }
      if (ch < 0x20) {
        throw new SeasonSnapshotError(
          'INVALID_JSON',
          `Unescaped control character in JSON string at position ${pos}.`,
        );
      }
      if (ch === 0x22) {
        pos += 1;
        const slice = rawJson.slice(start, pos);
        let decoded: unknown;
        try {
          decoded = JSON.parse(slice);
        } catch (err) {
          throw new SeasonSnapshotError(
            'INVALID_JSON',
            `Invalid JSON string escape at position ${start}: ${err instanceof Error ? err.message : String(err)}`,
          );
        }
        if (typeof decoded !== 'string' || LONE_SURROGATE_RE.test(decoded)) {
          throw new SeasonSnapshotError(
            'INVALID_JSON',
            `JSON string at position ${start} decodes to an unpaired UTF-16 surrogate.`,
          );
        }
        return decoded;
      }
      pos += 1;
    }
    throw new SeasonSnapshotError('INVALID_JSON', `Unterminated JSON string starting at ${start}.`);
  }

  function parseNumber(): number {
    const start = pos;
    if (rawJson.charCodeAt(pos) === 0x2d) pos += 1;
    if (pos >= len) {
      throw new SeasonSnapshotError('INVALID_JSON', `Unexpected end of JSON number at ${start}.`);
    }
    if (rawJson.charCodeAt(pos) === 0x30) {
      pos += 1;
    } else if (rawJson.charCodeAt(pos) >= 0x31 && rawJson.charCodeAt(pos) <= 0x39) {
      while (pos < len && rawJson.charCodeAt(pos) >= 0x30 && rawJson.charCodeAt(pos) <= 0x39) {
        pos += 1;
      }
    } else {
      throw new SeasonSnapshotError('INVALID_JSON', `Invalid JSON number at position ${start}.`);
    }
    if (pos < len && rawJson.charCodeAt(pos) === 0x2e) {
      pos += 1;
      const fracStart = pos;
      while (pos < len && rawJson.charCodeAt(pos) >= 0x30 && rawJson.charCodeAt(pos) <= 0x39) {
        pos += 1;
      }
      if (pos === fracStart) {
        throw new SeasonSnapshotError('INVALID_JSON', `Invalid fractional number at ${start}.`);
      }
    }
    if (pos < len && (rawJson.charCodeAt(pos) === 0x65 || rawJson.charCodeAt(pos) === 0x45)) {
      pos += 1;
      if (pos < len && (rawJson.charCodeAt(pos) === 0x2b || rawJson.charCodeAt(pos) === 0x2d)) {
        pos += 1;
      }
      const expStart = pos;
      while (pos < len && rawJson.charCodeAt(pos) >= 0x30 && rawJson.charCodeAt(pos) <= 0x39) {
        pos += 1;
      }
      if (pos === expStart) {
        throw new SeasonSnapshotError('INVALID_JSON', `Invalid exponent in number at ${start}.`);
      }
    }
    const token = rawJson.slice(start, pos);
    const num = Number(token);
    if (!Number.isFinite(num)) {
      throw new SeasonSnapshotError('INVALID_NUMBER', `Non-finite JSON number "${token}".`);
    }
    if (Number.isSafeInteger(num)) {
      const canonicalToken = token === '-0' ? '0' : token;
      if (
        !/^-?(?:0|[1-9][0-9]*)$/.test(canonicalToken) ||
        BigInt(canonicalToken) !== BigInt(num)
      ) {
        throw new SeasonSnapshotError(
          'INVALID_NUMBER',
          `Non-canonical or precision-losing JSON number "${token}".`,
        );
      }
    }
    return Object.is(num, -0) ? 0 : num;
  }

  function parseValue(depth: number): unknown {
    nodes += 1;
    if (nodes > MAX_SEASON_JSON_NODES) {
      throw new SeasonSnapshotError(
        'INVALID_JSON',
        `JSON payload exceeds maximum node count (${MAX_SEASON_JSON_NODES}).`,
      );
    }
    if (depth > MAX_SEASON_JSON_DEPTH) {
      throw new SeasonSnapshotError(
        'INVALID_JSON',
        `JSON payload exceeds maximum nesting depth (${MAX_SEASON_JSON_DEPTH}).`,
      );
    }
    skipWs();
    if (pos >= len) {
      throw new SeasonSnapshotError('INVALID_JSON', 'Unexpected end of JSON input.');
    }
    const ch = rawJson.charCodeAt(pos);
    if (ch === 0x7b) {
      // Object -> null-prototype record
      pos += 1;
      const obj = createNullProtoRecord<unknown>();
      skipWs();
      if (pos < len && rawJson.charCodeAt(pos) === 0x7d) {
        pos += 1;
        return obj;
      }
      while (true) {
        skipWs();
        const key = parseString();
        if (FORBIDDEN_OBJECT_KEYS.has(key)) {
          throw new SeasonSnapshotError(
            'PROTOTYPE_POLLUTION_KEY',
            `Rejected forbidden prototype-pollution key "${key}" in JSON payload.`,
            { key },
          );
        }
        if (hasNullKey(obj, key)) {
          throw new SeasonSnapshotError(
            'DUPLICATE_JSON_KEY',
            `Rejected duplicate JSON object key "${key}".`,
            { key },
          );
        }
        skipWs();
        if (pos >= len || rawJson.charCodeAt(pos) !== 0x3a) {
          throw new SeasonSnapshotError('INVALID_JSON', `Expected ':' after key at ${pos}.`);
        }
        pos += 1;
        obj[key] = parseValue(depth + 1);
        skipWs();
        if (pos >= len) {
          throw new SeasonSnapshotError('INVALID_JSON', 'Unterminated JSON object.');
        }
        const sep = rawJson.charCodeAt(pos);
        if (sep === 0x7d) {
          pos += 1;
          return obj;
        }
        if (sep === 0x2c) {
          pos += 1;
          continue;
        }
        throw new SeasonSnapshotError('INVALID_JSON', `Expected ',' or '}' at position ${pos}.`);
      }
    }
    if (ch === 0x5b) {
      // Array
      pos += 1;
      const arr: unknown[] = [];
      skipWs();
      if (pos < len && rawJson.charCodeAt(pos) === 0x5d) {
        pos += 1;
        return arr;
      }
      while (true) {
        arr.push(parseValue(depth + 1));
        skipWs();
        if (pos >= len) {
          throw new SeasonSnapshotError('INVALID_JSON', 'Unterminated JSON array.');
        }
        const sep = rawJson.charCodeAt(pos);
        if (sep === 0x5d) {
          pos += 1;
          return arr;
        }
        if (sep === 0x2c) {
          pos += 1;
          continue;
        }
        throw new SeasonSnapshotError('INVALID_JSON', `Expected ',' or ']' at position ${pos}.`);
      }
    }
    if (ch === 0x22) return parseString();
    if (ch === 0x2d || (ch >= 0x30 && ch <= 0x39)) return parseNumber();
    if (rawJson.startsWith('true', pos)) {
      pos += 4;
      return true;
    }
    if (rawJson.startsWith('false', pos)) {
      pos += 5;
      return false;
    }
    if (rawJson.startsWith('null', pos)) {
      pos += 4;
      return null;
    }
    throw new SeasonSnapshotError('INVALID_JSON', `Unexpected JSON token at position ${pos}.`);
  }

  const parsed = parseValue(0);
  skipWs();
  if (pos !== len) {
    throw new SeasonSnapshotError(
      'INVALID_JSON',
      `Unexpected trailing content in JSON payload at position ${pos}.`,
    );
  }
  return parsed;
}

// ─── Domain-Separated Merkle Tree (0x00 Leaf, 0x01 Pair, 0x02 Empty, 0x03 Odd)

const ZERO_BYTE = new Uint8Array([0x00]);
const LEAF_PREFIX = new Uint8Array([SEASON_MERKLE_LEAF_PREFIX_BYTE]);
const NODE_PREFIX = new Uint8Array([SEASON_MERKLE_NODE_PREFIX_BYTE]);
const EMPTY_PREFIX = new Uint8Array([SEASON_MERKLE_EMPTY_PREFIX_BYTE]);
const ODD_PREFIX = new Uint8Array([SEASON_MERKLE_ODD_PREFIX_BYTE]);
const NODE_DOMAIN_BYTES = TEXT_ENCODER.encode(SEASON_SNAPSHOT_MERKLE_NODE_DOMAIN);
const ODD_DOMAIN_BYTES = TEXT_ENCODER.encode(SEASON_SNAPSHOT_MERKLE_ODD_DOMAIN);
const EMPTY_DOMAIN_BYTES = TEXT_ENCODER.encode(SEASON_SNAPSHOT_MERKLE_EMPTY_DOMAIN);

/**
 * Computes a domain-separated SHA-256 leaf digest:
 * `SHA-256(0x00 || UTF8(leafDomain) || 0x00 || UTF8(leaf))`.
 */
export function computeSeasonMerkleLeafHash(
  leaf: string,
  leafDomain: string = SEASON_SNAPSHOT_CLAIM_LEAF_DOMAIN,
): string {
  if (typeof leaf !== 'string' || LONE_SURROGATE_RE.test(leaf)) {
    throw new SeasonSnapshotError('INVALID_INPUT', 'Merkle leaf must be a well-formed string.');
  }
  if (typeof leafDomain !== 'string' || leafDomain.length === 0 || LONE_SURROGATE_RE.test(leafDomain)) {
    throw new SeasonSnapshotError('INVALID_INPUT', 'Merkle leafDomain must be a non-empty string.');
  }
  return sha256HexBytes(
    concatBytes([
      LEAF_PREFIX,
      TEXT_ENCODER.encode(leafDomain),
      ZERO_BYTE,
      TEXT_ENCODER.encode(leaf),
    ]),
  );
}

/**
 * Computes a domain-separated SHA-256 internal pair node digest:
 * `SHA-256(0x01 || UTF8(SEASON_SNAPSHOT_MERKLE_NODE_DOMAIN) || 0x00 || left32 || right32)`.
 */
export function computeSeasonMerkleNodeHash(leftHex: string, rightHex: string): string {
  const leftBytes = hexToBytes32Strict(leftHex, 'left');
  const rightBytes = hexToBytes32Strict(rightHex, 'right');
  return sha256HexBytes(
    concatBytes([NODE_PREFIX, NODE_DOMAIN_BYTES, ZERO_BYTE, leftBytes, rightBytes]),
  );
}

/**
 * Computes a domain-separated SHA-256 odd-leaf/odd-node promotion digest:
 * `SHA-256(0x03 || UTF8(SEASON_SNAPSHOT_MERKLE_ODD_DOMAIN) || 0x00 || child32)`.
 *
 * Unlike trailing-leaf duplication (`Pair(x, x)`), using a dedicated `0x03` prefix
 * eliminates CVE-2012-2459 duplication malleability AND binds tree arity (`leafCount`)
 * directly into the Merkle root so rightmost promoted leaves cannot be spoofed at a
 * smaller tree size.
 */
export function computeSeasonMerkleOddHash(childHex: string): string {
  const childBytes = hexToBytes32Strict(childHex, 'oddChild');
  return sha256HexBytes(concatBytes([ODD_PREFIX, ODD_DOMAIN_BYTES, ZERO_BYTE, childBytes]));
}

/**
 * Computes the domain-separated empty Merkle root for a given leaf domain:
 * `SHA-256(0x02 || UTF8(SEASON_SNAPSHOT_MERKLE_EMPTY_DOMAIN) || 0x00 || UTF8(leafDomain))`.
 */
export function computeSeasonMerkleEmptyRoot(
  leafDomain: string = SEASON_SNAPSHOT_CLAIM_LEAF_DOMAIN,
): string {
  if (typeof leafDomain !== 'string' || leafDomain.length === 0 || LONE_SURROGATE_RE.test(leafDomain)) {
    throw new SeasonSnapshotError('INVALID_INPUT', 'Merkle leafDomain must be a non-empty string.');
  }
  return sha256HexBytes(
    concatBytes([EMPTY_PREFIX, EMPTY_DOMAIN_BYTES, ZERO_BYTE, TEXT_ENCODER.encode(leafDomain)]),
  );
}

/**
 * Computes a deterministic domain-separated SHA-256 Merkle root over an ordered array
 * of canonical leaf strings with explicit `0x03` odd-node domain separation.
 */
export function computeSeasonMerkleRoot(
  leaves: readonly string[],
  leafDomain: string = SEASON_SNAPSHOT_CLAIM_LEAF_DOMAIN,
): string {
  if (!Array.isArray(leaves)) {
    throw new SeasonSnapshotError('INVALID_INPUT', 'leaves must be an array of strings.');
  }
  assertArrayIntegrity(leaves, 'leaves');
  if (leaves.length === 0) {
    return computeSeasonMerkleEmptyRoot(leafDomain);
  }
  let level: string[] = leaves.map((leaf) => computeSeasonMerkleLeafHash(leaf, leafDomain));
  while (level.length > 1) {
    const next: string[] = [];
    for (let i = 0; i < level.length; i += 2) {
      if (i + 1 < level.length) {
        next.push(computeSeasonMerkleNodeHash(level[i], level[i + 1]));
      } else {
        next.push(computeSeasonMerkleOddHash(level[i]));
      }
    }
    level = next;
  }
  return level[0];
}

type MerkleTraversalAction =
  | { readonly kind: 'pair'; readonly position: SeasonMerkleSiblingPosition }
  | { readonly kind: 'odd' };

function computeMerkleTraversalPlan(leafIndex: number, leafCount: number): MerkleTraversalAction[] {
  const plan: MerkleTraversalAction[] = [];
  let idx = leafIndex;
  let width = leafCount;
  while (width > 1) {
    if (idx % 2 === 1) {
      plan.push({ kind: 'pair', position: 'left' });
    } else if (idx + 1 < width) {
      plan.push({ kind: 'pair', position: 'right' });
    } else {
      plan.push({ kind: 'odd' });
    }
    idx = idx >>> 1;
    width = (width + 1) >>> 1;
  }
  return plan;
}

/**
 * Generates a deterministic Merkle inclusion proof for `leaves[leafIndex]`.
 */
export function generateSeasonMerkleProof(
  leaves: readonly string[],
  leafIndex: number,
  leafDomain: string = SEASON_SNAPSHOT_CLAIM_LEAF_DOMAIN,
): SeasonMerkleInclusionProof {
  if (!Array.isArray(leaves)) {
    throw new SeasonSnapshotError('INVALID_INPUT', 'leaves must be an array of strings.');
  }
  assertArrayIntegrity(leaves, 'leaves');
  if (leaves.length === 0) {
    throw new SeasonSnapshotError(
      'INVALID_MERKLE_PROOF',
      'Cannot generate a Merkle inclusion proof for an empty leaf list.',
    );
  }
  const idx = assertSafeInteger(leafIndex, 'leafIndex', 0, leaves.length - 1);
  let level: string[] = leaves.map((leaf) => computeSeasonMerkleLeafHash(leaf, leafDomain));
  const leafHash = level[idx];
  const steps: SeasonMerkleProofStep[] = [];
  let cursor = idx;

  while (level.length > 1) {
    if (cursor % 2 === 1) {
      steps.push(freezeNullProto({ position: 'left' as const, sibling: level[cursor - 1] }));
    } else if (cursor + 1 < level.length) {
      steps.push(freezeNullProto({ position: 'right' as const, sibling: level[cursor + 1] }));
    }
    const next: string[] = [];
    for (let i = 0; i < level.length; i += 2) {
      if (i + 1 < level.length) {
        next.push(computeSeasonMerkleNodeHash(level[i], level[i + 1]));
      } else {
        next.push(computeSeasonMerkleOddHash(level[i]));
      }
    }
    cursor = cursor >>> 1;
    level = next;
  }

  return freezeNullProto<SeasonMerkleInclusionProof>({
    schemaVersion: SEASON_SNAPSHOT_SCHEMA_VERSION,
    leafDomain,
    leaf: leaves[idx],
    leafHash,
    leafIndex: idx,
    leafCount: leaves.length,
    proof: Object.freeze(steps),
    root: level[0],
  });
}

const ALLOWED_MERKLE_PROOF_KEYS = new Set([
  'schemaVersion',
  'leafDomain',
  'leaf',
  'leafHash',
  'leafIndex',
  'leafCount',
  'proof',
  'root',
]);

const ALLOWED_MERKLE_STEP_KEYS = new Set(['position', 'sibling']);

function failedMerkleProofResult(
  reason: Exclude<SeasonMerkleProofVerificationReason, 'verified'>,
  error: string,
  computedRoot: string | null = null,
  expectedRoot: string | null = null,
): SeasonMerkleProofVerificationResult {
  return freezeNullProto<SeasonMerkleProofVerificationResult>({
    valid: false,
    reason,
    error,
    computedRoot,
    expectedRoot,
  });
}

/**
 * Verifies a `SeasonMerkleInclusionProof` against an expected Merkle root (and optional
 * expected leaf domain) using constant-time SHA-256 comparison. Never throws on malformed
 * proof objects.
 */
export function verifySeasonMerkleProof(
  proofInput: unknown,
  expectedRoot: string,
  expectedLeafDomain?: string,
): SeasonMerkleProofVerificationResult {
  try {
    return verifySeasonMerkleProofInner(proofInput, expectedRoot, expectedLeafDomain);
  } catch (err) {
    const normalizedExpectedRoot =
      typeof expectedRoot === 'string' && SHA256_HEX_64_RE.test(expectedRoot)
        ? expectedRoot.toLowerCase()
        : null;
    if (err instanceof SeasonSnapshotError && err.code === 'PROTOTYPE_POLLUTION_KEY') {
      return failedMerkleProofResult(
        'prototype_pollution_key',
        err.message,
        null,
        normalizedExpectedRoot,
      );
    }
    return failedMerkleProofResult(
      'invalid_proof',
      `Merkle proof verification aborted: ${err instanceof Error ? err.message : String(err)}`,
      null,
      normalizedExpectedRoot,
    );
  }
}

function verifySeasonMerkleProofInner(
  proofInput: unknown,
  expectedRoot: string,
  expectedLeafDomain?: string,
): SeasonMerkleProofVerificationResult {
  if (typeof expectedRoot !== 'string' || !SHA256_HEX_64_RE.test(expectedRoot)) {
    return failedMerkleProofResult(
      'invalid_hash_format',
      'expectedRoot must be a 64-character hexadecimal SHA-256 digest.',
      null,
      typeof expectedRoot === 'string' ? expectedRoot : null,
    );
  }
  const normalizedExpectedRoot = expectedRoot.toLowerCase();

  if (!isPlainObject(proofInput)) {
    return failedMerkleProofResult(
      'invalid_proof',
      'Merkle inclusion proof must be a plain object.',
      null,
      normalizedExpectedRoot,
    );
  }

  let ownKeys: string[];
  try {
    ownKeys = assertNoForbiddenKeys(proofInput, 'proof');
  } catch (err) {
    return failedMerkleProofResult(
      err instanceof SeasonSnapshotError && err.code === 'PROTOTYPE_POLLUTION_KEY'
        ? 'prototype_pollution_key'
        : 'invalid_proof',
      err instanceof Error ? err.message : String(err),
      null,
      normalizedExpectedRoot,
    );
  }

  for (const key of ownKeys) {
    if (!ALLOWED_MERKLE_PROOF_KEYS.has(key)) {
      return failedMerkleProofResult(
        'invalid_proof',
        `Unexpected field "${key}" in Merkle inclusion proof.`,
        null,
        normalizedExpectedRoot,
      );
    }
  }

  const readOwn = (key: string): unknown =>
    Object.prototype.hasOwnProperty.call(proofInput, key) ? proofInput[key] : undefined;

  const schemaVersion = readOwn('schemaVersion');
  const leafDomain = readOwn('leafDomain');
  const leaf = readOwn('leaf');
  const leafHash = readOwn('leafHash');
  const leafIndex = readOwn('leafIndex');
  const leafCount = readOwn('leafCount');
  const steps = readOwn('proof');
  const claimedRoot = readOwn('root');

  if (schemaVersion !== SEASON_SNAPSHOT_SCHEMA_VERSION) {
    return failedMerkleProofResult(
      'schema_version_mismatch',
      `Proof schemaVersion must be "${SEASON_SNAPSHOT_SCHEMA_VERSION}".`,
      null,
      normalizedExpectedRoot,
    );
  }

  if (
    typeof leafDomain !== 'string' ||
    leafDomain.length === 0 ||
    LONE_SURROGATE_RE.test(leafDomain)
  ) {
    return failedMerkleProofResult(
      'invalid_leaf_domain',
      'Proof leafDomain must be a non-empty well-formed string.',
      null,
      normalizedExpectedRoot,
    );
  }
  if (expectedLeafDomain !== undefined && leafDomain !== expectedLeafDomain) {
    return failedMerkleProofResult(
      'invalid_leaf_domain',
      `Proof leafDomain "${leafDomain}" does not match expected "${expectedLeafDomain}".`,
      null,
      normalizedExpectedRoot,
    );
  }

  if (typeof leaf !== 'string' || LONE_SURROGATE_RE.test(leaf)) {
    return failedMerkleProofResult(
      'invalid_proof',
      'Proof leaf must be a well-formed string.',
      null,
      normalizedExpectedRoot,
    );
  }

  if (typeof leafHash !== 'string' || !SHA256_HEX_64_RE.test(leafHash)) {
    return failedMerkleProofResult(
      'invalid_hash_format',
      'Proof leafHash must be a 64-character hexadecimal SHA-256 digest.',
      null,
      normalizedExpectedRoot,
    );
  }

  if (typeof claimedRoot !== 'string' || !SHA256_HEX_64_RE.test(claimedRoot)) {
    return failedMerkleProofResult(
      'invalid_hash_format',
      'Proof root must be a 64-character hexadecimal SHA-256 digest.',
      null,
      normalizedExpectedRoot,
    );
  }

  if (
    typeof leafCount !== 'number' ||
    !Number.isSafeInteger(leafCount) ||
    leafCount < 1 ||
    leafCount > MAX_SEASON_ENTRIES ||
    typeof leafIndex !== 'number' ||
    !Number.isSafeInteger(leafIndex) ||
    leafIndex < 0 ||
    leafIndex >= leafCount
  ) {
    return failedMerkleProofResult(
      'invalid_proof',
      'Proof leafIndex/leafCount bounds are invalid.',
      null,
      normalizedExpectedRoot,
    );
  }

  if (!Array.isArray(steps)) {
    return failedMerkleProofResult(
      'invalid_proof',
      'Proof steps must be an array.',
      null,
      normalizedExpectedRoot,
    );
  }
  try {
    assertArrayIntegrity(steps, 'proof.proof');
  } catch (err) {
    return failedMerkleProofResult(
      err instanceof SeasonSnapshotError && err.code === 'PROTOTYPE_POLLUTION_KEY'
        ? 'prototype_pollution_key'
        : 'invalid_proof',
      err instanceof Error ? err.message : String(err),
      null,
      normalizedExpectedRoot,
    );
  }

  const computedLeafHash = computeSeasonMerkleLeafHash(leaf, leafDomain);
  if (!timingSafeEqualHex(computedLeafHash, leafHash)) {
    return failedMerkleProofResult(
      'leaf_hash_mismatch',
      'Proof leafHash does not match computed domain-separated SHA-256 leaf digest.',
      null,
      normalizedExpectedRoot,
    );
  }

  const plan = computeMerkleTraversalPlan(leafIndex, leafCount);
  const expectedPairSteps = plan.filter((a) => a.kind === 'pair').length;
  if (steps.length !== expectedPairSteps) {
    return failedMerkleProofResult(
      'invalid_proof_length',
      `Expected ${expectedPairSteps} sibling proof step(s) for leafIndex=${leafIndex}, leafCount=${leafCount}; got ${steps.length}.`,
      null,
      normalizedExpectedRoot,
    );
  }

  let acc = computedLeafHash;
  let stepCursor = 0;

  for (const action of plan) {
    if (action.kind === 'odd') {
      acc = computeSeasonMerkleOddHash(acc);
      continue;
    }

    const rawStep = steps[stepCursor++];
    if (!isPlainObject(rawStep)) {
      return failedMerkleProofResult(
        'invalid_proof',
        `Proof step[${stepCursor - 1}] must be a plain object.`,
        null,
        normalizedExpectedRoot,
      );
    }
    let stepKeys: string[];
    try {
      stepKeys = assertNoForbiddenKeys(rawStep, `proof.proof[${stepCursor - 1}]`);
    } catch (err) {
      return failedMerkleProofResult(
        err instanceof SeasonSnapshotError && err.code === 'PROTOTYPE_POLLUTION_KEY'
          ? 'prototype_pollution_key'
          : 'invalid_proof',
        err instanceof Error ? err.message : String(err),
        null,
        normalizedExpectedRoot,
      );
    }
    for (const sk of stepKeys) {
      if (!ALLOWED_MERKLE_STEP_KEYS.has(sk)) {
        return failedMerkleProofResult(
          'invalid_proof',
          `Unexpected field "${sk}" in proof step[${stepCursor - 1}].`,
          null,
          normalizedExpectedRoot,
        );
      }
    }

    const position = Object.prototype.hasOwnProperty.call(rawStep, 'position')
      ? rawStep.position
      : undefined;
    const sibling = Object.prototype.hasOwnProperty.call(rawStep, 'sibling')
      ? rawStep.sibling
      : undefined;

    if (position !== action.position) {
      return failedMerkleProofResult(
        'invalid_sibling_order',
        `Proof step[${stepCursor - 1}] position "${String(position)}" does not match expected "${action.position}".`,
        null,
        normalizedExpectedRoot,
      );
    }
    if (typeof sibling !== 'string' || !SHA256_HEX_64_RE.test(sibling)) {
      return failedMerkleProofResult(
        'invalid_hash_format',
        `Proof step[${stepCursor - 1}].sibling must be a 64-character hexadecimal SHA-256 digest.`,
        null,
        normalizedExpectedRoot,
      );
    }
    acc =
      position === 'left'
        ? computeSeasonMerkleNodeHash(sibling, acc)
        : computeSeasonMerkleNodeHash(acc, sibling);
  }

  if (
    !timingSafeEqualHex(acc, claimedRoot) ||
    !timingSafeEqualHex(acc, normalizedExpectedRoot)
  ) {
    return failedMerkleProofResult(
      'root_mismatch',
      'Computed Merkle root does not match expected root.',
      acc,
      normalizedExpectedRoot,
    );
  }

  return freezeNullProto<SeasonMerkleProofVerificationResult>({
    valid: true,
    reason: 'verified',
    computedRoot: acc,
    expectedRoot: normalizedExpectedRoot,
  });
}

// ─── Canonical Ordering & Leaf Serialization ─────────────────────────────────

/**
 * Deterministic total-order comparator for season player standings:
 *   1. score (BigInt) DESC
 *   2. points (BigInt) DESC
 *   3. wallet UTF-8 codepoint ASC (unique)
 */
export function compareSeasonPlayers(
  a: Pick<CanonicalSeasonPlayerEntry, 'score' | 'points' | 'wallet'>,
  b: Pick<CanonicalSeasonPlayerEntry, 'score' | 'points' | 'wallet'>,
): number {
  const scoreA = BigInt(a.score);
  const scoreB = BigInt(b.score);
  if (scoreA !== scoreB) return scoreA > scoreB ? -1 : 1;

  const ptsA = BigInt(a.points);
  const ptsB = BigInt(b.points);
  if (ptsA !== ptsB) return ptsA > ptsB ? -1 : 1;

  return compareUtf8Codepoints(a.wallet, b.wallet);
}

/**
 * Deterministic total-order comparator for devnet badge claims:
 *   1. claimedAtMs ASC
 *   2. wallet UTF-8 codepoint ASC
 *   3. badgeId UTF-8 codepoint ASC
 *   4. claimId UTF-8 codepoint ASC (unique)
 */
export function compareBadgeClaims(
  a: Pick<CanonicalBadgeClaimEntry, 'claimedAtMs' | 'wallet' | 'badgeId' | 'claimId'>,
  b: Pick<CanonicalBadgeClaimEntry, 'claimedAtMs' | 'wallet' | 'badgeId' | 'claimId'>,
): number {
  if (a.claimedAtMs !== b.claimedAtMs) {
    return a.claimedAtMs < b.claimedAtMs ? -1 : 1;
  }
  const walletCmp = compareUtf8Codepoints(a.wallet, b.wallet);
  if (walletCmp !== 0) return walletCmp;
  const badgeCmp = compareUtf8Codepoints(a.badgeId, b.badgeId);
  if (badgeCmp !== 0) return badgeCmp;
  return compareUtf8Codepoints(a.claimId, b.claimId);
}

/** Serializes a canonical player entry into its deterministic Merkle leaf JSON string. */
export function serializeCanonicalPlayerLeaf(entry: CanonicalSeasonPlayerEntry): string {
  return serializeCanonicalSeasonJson(entry as unknown as CanonicalJsonValue);
}

/** Serializes a canonical badge-claim entry into its deterministic Merkle leaf JSON string. */
export function serializeCanonicalBadgeClaimLeaf(entry: CanonicalBadgeClaimEntry): string {
  return serializeCanonicalSeasonJson(entry as unknown as CanonicalJsonValue);
}

function makeCompositeClaimKey(wallet: string, seasonId: string, badgeId: string): string {
  // Null byte separator cannot appear in validated wallet/seasonId/badgeId -> collision-free.
  return `${wallet}\u0000${seasonId.toLowerCase()}\u0000${badgeId.toLowerCase()}`;
}

// ─── Input Validation & Anti-Double-Mint Normalization ───────────────────────

const ALLOWED_PLAYER_INPUT_KEYS = new Set([
  'rank',
  'wallet',
  'playerId',
  'score',
  'points',
  'matchesPlayed',
  'notes',
  'metadata',
]);

const ALLOWED_CLAIM_INPUT_KEYS = new Set([
  'claimId',
  'wallet',
  'seasonId',
  'badgeId',
  'badgeName',
  'description',
  'notes',
  'points',
  'score',
  'claimedAtMs',
  'mintNonce',
  'txSignature',
  'metadata',
]);

const ALLOWED_SNAPSHOT_INPUT_KEYS = new Set([
  'schemaVersion',
  'domain',
  'cluster',
  'rpcUrl',
  'genesisHash',
  'seasonId',
  'seasonTitle',
  'description',
  'notes',
  'snapshotAtMs',
  'snapshotSlot',
  'players',
  'badgeClaims',
  'metadata',
]);

const ALLOWED_SNAPSHOT_ENVELOPE_KEYS = new Set([
  ...ALLOWED_SNAPSHOT_INPUT_KEYS,
  'totals',
  'playersMerkleRoot',
  'badgeClaimsMerkleRoot',
  'merkleRoot',
  'digestAlgorithm',
  'snapshotSha256',
  'authScheme',
  'authTag',
]);

const ALLOWED_TOTALS_KEYS = new Set([
  'playerCount',
  'badgeClaimCount',
  'totalPlayerScore',
  'totalPlayerPoints',
  'totalClaimPoints',
]);

interface NormalizedPlayerDraft {
  readonly providedRank?: number;
  readonly wallet: string;
  readonly playerId?: string;
  readonly scoreBigInt: bigint;
  readonly pointsBigInt: bigint;
  readonly score: string;
  readonly points: string;
  readonly matchesPlayed?: string;
  readonly notes?: string;
  readonly metadata?: Readonly<Record<string, CanonicalJsonValue>>;
}

function normalizeSinglePlayer(
  raw: unknown,
  index: number,
  allowRankField: boolean,
): NormalizedPlayerDraft {
  const fieldPath = `players[${index}]`;
  if (!isPlainObject(raw)) {
    throw new SeasonSnapshotError('INVALID_INPUT', `${fieldPath} must be a plain object.`, {
      field: fieldPath,
    });
  }
  const ownKeys = assertNoForbiddenKeys(raw, fieldPath);
  for (const key of ownKeys) {
    if (!ALLOWED_PLAYER_INPUT_KEYS.has(key) || (!allowRankField && key === 'rank')) {
      throw new SeasonSnapshotError(
        'INVALID_INPUT',
        `Unexpected field "${key}" in ${fieldPath}.`,
        { field: `${fieldPath}.${key}` },
      );
    }
  }

  const readOwn = (key: string): unknown =>
    Object.prototype.hasOwnProperty.call(raw, key) ? raw[key] : undefined;

  const rawRank = readOwn('rank');
  const rawWallet = readOwn('wallet');
  const rawPlayerId = readOwn('playerId');
  const rawScore = readOwn('score');
  const rawPoints = readOwn('points');
  const rawMatchesPlayed = readOwn('matchesPlayed');
  const rawNotes = readOwn('notes');
  const rawMetadata = readOwn('metadata');

  let providedRank: number | undefined;
  if (allowRankField) {
    providedRank = assertSafeInteger(rawRank, `${fieldPath}.rank`, 1, MAX_SEASON_ENTRIES);
  }

  const wallet = assertCanonicalWallet(rawWallet, `${fieldPath}.wallet`);
  const playerId =
    rawPlayerId !== undefined ? assertCleanIdentifier(rawPlayerId, `${fieldPath}.playerId`) : undefined;
  const scoreBigInt = parseBoundedNonNegativeBigInt(rawScore, `${fieldPath}.score`);
  const pointsBigInt = parseBoundedNonNegativeBigInt(rawPoints, `${fieldPath}.points`);
  const matchesPlayed =
    rawMatchesPlayed !== undefined
      ? parseBoundedNonNegativeBigInt(rawMatchesPlayed, `${fieldPath}.matchesPlayed`).toString(10)
      : undefined;
  const notes =
    rawNotes !== undefined ? assertCleanFreeText(rawNotes, `${fieldPath}.notes`) : undefined;
  const metadata = sanitizeMetadataObject(rawMetadata, `${fieldPath}.metadata`);

  return {
    providedRank,
    wallet,
    playerId,
    scoreBigInt,
    pointsBigInt,
    score: scoreBigInt.toString(10),
    points: pointsBigInt.toString(10),
    matchesPlayed,
    notes,
    metadata,
  };
}

function normalizeSingleBadgeClaim(
  raw: unknown,
  index: number,
  expectedSeasonId: string,
): { readonly claim: CanonicalBadgeClaimEntry; readonly pointsBigInt: bigint } {
  const fieldPath = `badgeClaims[${index}]`;
  if (!isPlainObject(raw)) {
    throw new SeasonSnapshotError('INVALID_INPUT', `${fieldPath} must be a plain object.`, {
      field: fieldPath,
    });
  }
  const ownKeys = assertNoForbiddenKeys(raw, fieldPath);
  for (const key of ownKeys) {
    if (!ALLOWED_CLAIM_INPUT_KEYS.has(key)) {
      throw new SeasonSnapshotError(
        'INVALID_INPUT',
        `Unexpected field "${key}" in ${fieldPath}.`,
        { field: `${fieldPath}.${key}` },
      );
    }
  }

  const readOwn = (key: string): unknown =>
    Object.prototype.hasOwnProperty.call(raw, key) ? raw[key] : undefined;

  const claimId = assertCleanIdentifier(readOwn('claimId'), `${fieldPath}.claimId`);
  const wallet = assertCanonicalWallet(readOwn('wallet'), `${fieldPath}.wallet`);
  const seasonId = assertCleanIdentifier(readOwn('seasonId'), `${fieldPath}.seasonId`);
  if (seasonId !== expectedSeasonId) {
    throw new SeasonSnapshotError(
      'SEASON_MISMATCH',
      `${fieldPath}.seasonId "${seasonId}" does not match snapshot seasonId "${expectedSeasonId}".`,
      { field: `${fieldPath}.seasonId`, seasonId, expectedSeasonId },
    );
  }
  const badgeId = assertCleanIdentifier(readOwn('badgeId'), `${fieldPath}.badgeId`);
  const badgeName = assertCleanFreeText(readOwn('badgeName'), `${fieldPath}.badgeName`);
  const rawDescription = readOwn('description');
  const description =
    rawDescription !== undefined
      ? assertCleanFreeText(rawDescription, `${fieldPath}.description`)
      : undefined;
  const rawNotes = readOwn('notes');
  const notes =
    rawNotes !== undefined ? assertCleanFreeText(rawNotes, `${fieldPath}.notes`) : undefined;
  const pointsBigInt = parseBoundedNonNegativeBigInt(readOwn('points'), `${fieldPath}.points`);
  const rawScore = readOwn('score');
  const score =
    rawScore !== undefined
      ? parseBoundedNonNegativeBigInt(rawScore, `${fieldPath}.score`).toString(10)
      : undefined;
  const claimedAtMs = assertSafeInteger(
    readOwn('claimedAtMs'),
    `${fieldPath}.claimedAtMs`,
    1,
    Number.MAX_SAFE_INTEGER,
  );
  const mintNonce = assertCleanNonce(readOwn('mintNonce'), `${fieldPath}.mintNonce`);
  const rawTxSignature = readOwn('txSignature');
  const txSignature =
    rawTxSignature !== undefined
      ? assertCanonicalTxSignature(rawTxSignature, `${fieldPath}.txSignature`)
      : undefined;
  const metadata = sanitizeMetadataObject(readOwn('metadata'), `${fieldPath}.metadata`);

  const claim = freezeNullProto<CanonicalBadgeClaimEntry>({
    claimId,
    wallet,
    seasonId,
    badgeId,
    badgeName,
    ...(description !== undefined ? { description } : {}),
    ...(notes !== undefined ? { notes } : {}),
    points: pointsBigInt.toString(10),
    ...(score !== undefined ? { score } : {}),
    claimedAtMs,
    mintNonce,
    ...(txSignature !== undefined ? { txSignature } : {}),
    ...(metadata !== undefined ? { metadata } : {}),
  });

  return { claim, pointsBigInt };
}

function serializePlayerDraftForConflictCheck(draft: NormalizedPlayerDraft): string {
  return serializeCanonicalSeasonJson({
    ...(draft.matchesPlayed !== undefined ? { matchesPlayed: draft.matchesPlayed } : {}),
    ...(draft.metadata !== undefined ? { metadata: draft.metadata } : {}),
    ...(draft.notes !== undefined ? { notes: draft.notes } : {}),
    ...(draft.playerId !== undefined ? { playerId: draft.playerId } : {}),
    points: draft.points,
    score: draft.score,
    wallet: draft.wallet,
  });
}

// ─── Core Snapshot Builder & Serializer ──────────────────────────────────────

interface NormalizedSnapshotArtifacts {
  readonly payload: CanonicalSeasonSnapshotPayload;
  readonly canonicalPayloadJson: string;
  readonly snapshotSha256: string;
  readonly inputPlayersWereSortedWithValidRanks: boolean;
  readonly inputClaimsWereSorted: boolean;
}

function normalizeAndComputeSnapshot(
  rawInput: unknown,
  mode: 'build' | 'verify',
): NormalizedSnapshotArtifacts {
  if (!isPlainObject(rawInput)) {
    throw new SeasonSnapshotError('INVALID_INPUT', 'Season snapshot input must be a plain object.');
  }

  const ownKeys = assertNoForbiddenKeys(rawInput, 'seasonSnapshot');
  const allowedKeys =
    mode === 'verify' ? ALLOWED_SNAPSHOT_ENVELOPE_KEYS : ALLOWED_SNAPSHOT_INPUT_KEYS;
  for (const key of ownKeys) {
    if (!allowedKeys.has(key)) {
      throw new SeasonSnapshotError(
        'INVALID_INPUT',
        `Unexpected unauthenticated top-level field "${key}" in season snapshot.`,
        { field: key },
      );
    }
  }

  // Single-read snapshot of top-level fields (defeats getter / Proxy TOCTOU attacks).
  const readOwn = (key: string): unknown =>
    Object.prototype.hasOwnProperty.call(rawInput, key) ? rawInput[key] : undefined;

  const rawSchemaVersion = readOwn('schemaVersion');
  const rawDomain = readOwn('domain');
  const rawCluster = readOwn('cluster');
  const rawRpcUrl = readOwn('rpcUrl');
  const rawGenesisHash = readOwn('genesisHash');
  const rawSeasonId = readOwn('seasonId');
  const rawSeasonTitle = readOwn('seasonTitle');
  const rawDescription = readOwn('description');
  const rawNotes = readOwn('notes');
  const rawSnapshotAtMs = readOwn('snapshotAtMs');
  const rawSnapshotSlot = readOwn('snapshotSlot');
  const rawPlayers = readOwn('players');
  const rawBadgeClaims = readOwn('badgeClaims');
  const rawMetadata = readOwn('metadata');

  const schemaVersion = assertValidSeasonSchemaVersion(rawSchemaVersion, {
    allowUndefinedDefault: mode === 'build',
  });

  if (mode === 'verify') {
    if (rawDomain !== SEASON_SNAPSHOT_DOMAIN) {
      throw new SeasonSnapshotError(
        'INVALID_INPUT',
        `Unsupported season snapshot domain: expected "${SEASON_SNAPSHOT_DOMAIN}".`,
        { field: 'domain' },
      );
    }
  } else if (rawDomain !== undefined && rawDomain !== SEASON_SNAPSHOT_DOMAIN) {
    throw new SeasonSnapshotError(
      'INVALID_INPUT',
      `Unsupported season snapshot domain: expected "${SEASON_SNAPSHOT_DOMAIN}".`,
      { field: 'domain' },
    );
  }

  const cluster = assertSeasonDevnetCluster(rawCluster, {
    allowUndefinedDefault: mode === 'build',
  });
  const rpcUrl = rawRpcUrl !== undefined ? assertSeasonDevnetRpcUrl(rawRpcUrl) : undefined;
  const genesisHash =
    rawGenesisHash !== undefined ? assertSeasonDevnetGenesisHash(rawGenesisHash) : undefined;
  const seasonId = assertCleanIdentifier(rawSeasonId, 'seasonId');
  const seasonTitle = assertCleanFreeText(rawSeasonTitle, 'seasonTitle');
  const description =
    rawDescription !== undefined ? assertCleanFreeText(rawDescription, 'description') : undefined;
  const notes = rawNotes !== undefined ? assertCleanFreeText(rawNotes, 'notes') : undefined;
  const snapshotAtMs = assertSafeInteger(
    rawSnapshotAtMs,
    'snapshotAtMs',
    1,
    Number.MAX_SAFE_INTEGER,
  );
  const snapshotSlot =
    rawSnapshotSlot !== undefined
      ? parseBoundedNonNegativeBigInt(rawSnapshotSlot, 'snapshotSlot').toString(10)
      : undefined;
  const metadata = sanitizeMetadataObject(rawMetadata, 'metadata');

  // Players normalization + null-prototype uniqueness + BigInt totals
  let playersList: unknown[];
  if (rawPlayers === undefined) {
    if (mode === 'verify') {
      throw new SeasonSnapshotError('INVALID_INPUT', 'players array is required on snapshot.');
    }
    playersList = [];
  } else if (!Array.isArray(rawPlayers)) {
    throw new SeasonSnapshotError('INVALID_INPUT', 'players must be an array.');
  } else {
    assertArrayIntegrity(rawPlayers, 'players');
    if (rawPlayers.length > MAX_SEASON_ENTRIES) {
      throw new SeasonSnapshotError(
        'INVALID_INPUT',
        `players exceeds maximum allowed count (${MAX_SEASON_ENTRIES}).`,
      );
    }
    playersList = rawPlayers;
  }

  const seenPlayerWallets = createNullProtoRecord<string>();
  const seenPlayerIds = createNullProtoRecord<string>();
  const playerDrafts: NormalizedPlayerDraft[] = [];
  let totalPlayerScoreBigInt = 0n;
  let totalPlayerPointsBigInt = 0n;

  for (let i = 0; i < playersList.length; i++) {
    const draft = normalizeSinglePlayer(playersList[i], i, mode === 'verify');
    const draftFingerprint = serializePlayerDraftForConflictCheck(draft);

    if (hasNullKey(seenPlayerWallets, draft.wallet)) {
      const prevFingerprint = seenPlayerWallets[draft.wallet];
      if (prevFingerprint !== draftFingerprint) {
        throw new SeasonSnapshotError(
          'CONFLICTING_REPLAY_ENTRY',
          `Conflicting replay entry for duplicate player wallet "${draft.wallet}".`,
          { wallet: draft.wallet, conflictType: 'player_wallet' },
        );
      }
      throw new SeasonSnapshotError(
        'DUPLICATE_PLAYER_WALLET',
        `Duplicate player wallet "${draft.wallet}" in season snapshot.`,
        { wallet: draft.wallet },
      );
    }
    seenPlayerWallets[draft.wallet] = draftFingerprint;

    if (draft.playerId !== undefined) {
      const foldedId = draft.playerId.toLowerCase();
      if (hasNullKey(seenPlayerIds, foldedId)) {
        throw new SeasonSnapshotError(
          'DUPLICATE_PLAYER_ID',
          `Duplicate playerId "${draft.playerId}" in season snapshot.`,
          { playerId: draft.playerId },
        );
      }
      seenPlayerIds[foldedId] = draft.wallet;
    }

    totalPlayerScoreBigInt = addBoundedBigInt(
      totalPlayerScoreBigInt,
      draft.scoreBigInt,
      'totals.totalPlayerScore',
    );
    totalPlayerPointsBigInt = addBoundedBigInt(
      totalPlayerPointsBigInt,
      draft.pointsBigInt,
      'totals.totalPlayerPoints',
    );
    playerDrafts.push(draft);
  }

  const sortedDrafts = [...playerDrafts].sort(compareSeasonPlayers);
  let inputPlayersWereSortedWithValidRanks = true;
  if (mode === 'verify') {
    for (let i = 0; i < sortedDrafts.length; i++) {
      if (
        playerDrafts[i].wallet !== sortedDrafts[i].wallet ||
        playerDrafts[i].providedRank !== i + 1
      ) {
        inputPlayersWereSortedWithValidRanks = false;
        break;
      }
    }
  }

  const players: CanonicalSeasonPlayerEntry[] = sortedDrafts.map((draft, idx) =>
    freezeNullProto<CanonicalSeasonPlayerEntry>({
      rank: idx + 1,
      wallet: draft.wallet,
      ...(draft.playerId !== undefined ? { playerId: draft.playerId } : {}),
      score: draft.score,
      points: draft.points,
      ...(draft.matchesPlayed !== undefined ? { matchesPlayed: draft.matchesPlayed } : {}),
      ...(draft.notes !== undefined ? { notes: draft.notes } : {}),
      ...(draft.metadata !== undefined ? { metadata: draft.metadata } : {}),
    }),
  );

  // Badge claims normalization + null-prototype anti-double-mint checks + BigInt totals
  let claimsList: unknown[];
  if (rawBadgeClaims === undefined) {
    if (mode === 'verify') {
      throw new SeasonSnapshotError('INVALID_INPUT', 'badgeClaims array is required on snapshot.');
    }
    claimsList = [];
  } else if (!Array.isArray(rawBadgeClaims)) {
    throw new SeasonSnapshotError('INVALID_INPUT', 'badgeClaims must be an array.');
  } else {
    assertArrayIntegrity(rawBadgeClaims, 'badgeClaims');
    if (rawBadgeClaims.length > MAX_SEASON_ENTRIES) {
      throw new SeasonSnapshotError(
        'INVALID_INPUT',
        `badgeClaims exceeds maximum allowed count (${MAX_SEASON_ENTRIES}).`,
      );
    }
    claimsList = rawBadgeClaims;
  }

  const seenClaimIds = createNullProtoRecord<string>();
  const seenCompositeKeys = createNullProtoRecord<string>();
  const seenMintNonces = createNullProtoRecord<string>();
  const seenTxSignatures = createNullProtoRecord<string>();

  const claimEntries: CanonicalBadgeClaimEntry[] = [];
  let totalClaimPointsBigInt = 0n;

  for (let i = 0; i < claimsList.length; i++) {
    const { claim, pointsBigInt } = normalizeSingleBadgeClaim(claimsList[i], i, seasonId);
    const claimLeafJson = serializeCanonicalBadgeClaimLeaf(claim);
    const foldedClaimId = claim.claimId.toLowerCase();
    const compositeKey = makeCompositeClaimKey(claim.wallet, claim.seasonId, claim.badgeId);
    const foldedMintNonce = claim.mintNonce.toLowerCase();

    if (hasNullKey(seenClaimIds, foldedClaimId)) {
      const prevJson = seenClaimIds[foldedClaimId];
      if (prevJson !== claimLeafJson) {
        throw new SeasonSnapshotError(
          'CONFLICTING_REPLAY_ENTRY',
          `Conflicting replay entry for duplicate claimId "${claim.claimId}".`,
          { claimId: claim.claimId, conflictType: 'claimId' },
        );
      }
      throw new SeasonSnapshotError(
        'DUPLICATE_CLAIM_ID',
        `Duplicate claimId "${claim.claimId}" rejected to prevent replay/double-mint.`,
        { claimId: claim.claimId },
      );
    }

    if (hasNullKey(seenCompositeKeys, compositeKey)) {
      throw new SeasonSnapshotError(
        'DUPLICATE_COMPOSITE_CLAIM',
        `Duplicate badge claim for composite key (${claim.wallet}, ${claim.seasonId}, ${claim.badgeId}) — double-mint rejected.`,
        {
          wallet: claim.wallet,
          seasonId: claim.seasonId,
          badgeId: claim.badgeId,
          claimId: claim.claimId,
          existingClaimId: seenCompositeKeys[compositeKey],
        },
      );
    }

    if (hasNullKey(seenMintNonces, foldedMintNonce)) {
      throw new SeasonSnapshotError(
        'DUPLICATE_MINT_NONCE',
        `Duplicate mintNonce "${claim.mintNonce}" rejected to prevent double-mint replay.`,
        {
          mintNonce: claim.mintNonce,
          claimId: claim.claimId,
          existingClaimId: seenMintNonces[foldedMintNonce],
        },
      );
    }

    if (claim.txSignature !== undefined) {
      if (hasNullKey(seenTxSignatures, claim.txSignature)) {
        throw new SeasonSnapshotError(
          'DUPLICATE_TX_SIGNATURE',
          `Duplicate devnet txSignature "${claim.txSignature}" rejected to prevent double-mint replay.`,
          {
            txSignature: claim.txSignature,
            claimId: claim.claimId,
            existingClaimId: seenTxSignatures[claim.txSignature],
          },
        );
      }
      seenTxSignatures[claim.txSignature] = claim.claimId;
    }

    seenClaimIds[foldedClaimId] = claimLeafJson;
    seenCompositeKeys[compositeKey] = claim.claimId;
    seenMintNonces[foldedMintNonce] = claim.claimId;

    totalClaimPointsBigInt = addBoundedBigInt(
      totalClaimPointsBigInt,
      pointsBigInt,
      'totals.totalClaimPoints',
    );
    claimEntries.push(claim);
  }

  const sortedClaims = [...claimEntries].sort(compareBadgeClaims);
  let inputClaimsWereSorted = true;
  if (mode === 'verify') {
    for (let i = 0; i < sortedClaims.length; i++) {
      if (claimEntries[i].claimId !== sortedClaims[i].claimId) {
        inputClaimsWereSorted = false;
        break;
      }
    }
  }

  const frozenPlayers = Object.freeze(players);
  const frozenClaims = Object.freeze(sortedClaims);

  const playerLeaves = frozenPlayers.map(serializeCanonicalPlayerLeaf);
  const claimLeaves = frozenClaims.map(serializeCanonicalBadgeClaimLeaf);
  const playersMerkleRoot = computeSeasonMerkleRoot(
    playerLeaves,
    SEASON_SNAPSHOT_PLAYER_LEAF_DOMAIN,
  );
  const badgeClaimsMerkleRoot = computeSeasonMerkleRoot(
    claimLeaves,
    SEASON_SNAPSHOT_CLAIM_LEAF_DOMAIN,
  );
  const merkleRoot = computeSeasonMerkleNodeHash(playersMerkleRoot, badgeClaimsMerkleRoot);

  const totals = freezeNullProto<SeasonSnapshotTotals>({
    playerCount: frozenPlayers.length,
    badgeClaimCount: frozenClaims.length,
    totalPlayerScore: totalPlayerScoreBigInt.toString(10),
    totalPlayerPoints: totalPlayerPointsBigInt.toString(10),
    totalClaimPoints: totalClaimPointsBigInt.toString(10),
  });

  const payload = freezeNullProto<CanonicalSeasonSnapshotPayload>({
    schemaVersion,
    domain: SEASON_SNAPSHOT_DOMAIN,
    cluster,
    ...(rpcUrl !== undefined ? { rpcUrl } : {}),
    ...(genesisHash !== undefined ? { genesisHash } : {}),
    seasonId,
    seasonTitle,
    ...(description !== undefined ? { description } : {}),
    ...(notes !== undefined ? { notes } : {}),
    snapshotAtMs,
    ...(snapshotSlot !== undefined ? { snapshotSlot } : {}),
    players: frozenPlayers,
    badgeClaims: frozenClaims,
    totals,
    playersMerkleRoot,
    badgeClaimsMerkleRoot,
    merkleRoot,
    ...(metadata !== undefined ? { metadata } : {}),
  });

  const canonicalPayloadJson = serializeCanonicalSeasonJson(
    payload as unknown as CanonicalJsonValue,
  );
  const snapshotSha256 = sha256HexString(`${SEASON_SNAPSHOT_DOMAIN}\n${canonicalPayloadJson}`);

  return {
    payload,
    canonicalPayloadJson,
    snapshotSha256,
    inputPlayersWereSortedWithValidRanks,
    inputClaimsWereSorted,
  };
}

/**
 * Builds a deterministic, immutable, Solana Devnet Season Snapshot & Badge-Claim Export
 * with canonical sorting, duplicate-claim / double-mint prevention, BigInt bounds
 * enforcement, domain-separated Merkle roots, SHA-256 snapshot digest, and optional
 * HMAC-SHA256 authentication tag.
 */
export function buildSeasonSnapshot(
  input: SeasonSnapshotInput,
  options: BuildSeasonSnapshotOptions = {},
): DevnetSeasonSnapshot {
  if (options !== undefined && !isPlainObject(options)) {
    throw new SeasonSnapshotError('INVALID_CONFIG', 'Build options must be a plain object.');
  }
  const opts: BuildSeasonSnapshotOptions = options ?? {};
  assertNoForbiddenKeys(opts, 'options');

  const { payload, canonicalPayloadJson, snapshotSha256 } = normalizeAndComputeSnapshot(
    input,
    'build',
  );

  if (opts.hmacSecret !== undefined) {
    const authTag = hmacSha256Hex(
      `${SEASON_SNAPSHOT_HMAC_DOMAIN}\n${snapshotSha256}\n${canonicalPayloadJson}`,
      opts.hmacSecret,
    );
    return freezeNullProto<DevnetSeasonSnapshot>({
      ...payload,
      digestAlgorithm: 'SHA-256' as const,
      snapshotSha256,
      authScheme: 'hmac-sha256' as const,
      authTag,
    });
  }

  return freezeNullProto<DevnetSeasonSnapshot>({
    ...payload,
    digestAlgorithm: 'SHA-256' as const,
    snapshotSha256,
  });
}

/**
 * Serializes a validated `DevnetSeasonSnapshot` into its byte-deterministic sorted-key
 * Canonical JSON export string.
 */
export function serializeSeasonSnapshotExport(snapshot: DevnetSeasonSnapshot): string {
  if (!isPlainObject(snapshot)) {
    throw new SeasonSnapshotError('INVALID_INPUT', 'snapshot must be a plain object.');
  }
  assertNoForbiddenKeys(snapshot, 'snapshot');
  return serializeCanonicalSeasonJson(snapshot as unknown as CanonicalJsonValue);
}

// ─── Inclusion Proof Helpers Bound to a Season Snapshot ──────────────────────

/**
 * Generates a Merkle inclusion proof for a player wallet inside a `DevnetSeasonSnapshot`.
 */
export function generatePlayerInclusionProof(
  snapshot: DevnetSeasonSnapshot,
  wallet: string,
): SeasonMerkleInclusionProof {
  if (!isPlainObject(snapshot) || !Array.isArray(snapshot.players)) {
    throw new SeasonSnapshotError('INVALID_INPUT', 'Valid season snapshot is required.');
  }
  const canonicalWallet = assertCanonicalWallet(wallet, 'wallet');
  const idx = snapshot.players.findIndex((p) => p.wallet === canonicalWallet);
  if (idx === -1) {
    throw new SeasonSnapshotError(
      'INVALID_MERKLE_PROOF',
      `Player wallet "${canonicalWallet}" not found in season snapshot.`,
      { wallet: canonicalWallet },
    );
  }
  const leaves = snapshot.players.map(serializeCanonicalPlayerLeaf);
  return generateSeasonMerkleProof(leaves, idx, SEASON_SNAPSHOT_PLAYER_LEAF_DOMAIN);
}

/**
 * Generates a Merkle inclusion proof for a badge claim (`claimId`) inside a `DevnetSeasonSnapshot`.
 */
export function generateBadgeClaimInclusionProof(
  snapshot: DevnetSeasonSnapshot,
  claimId: string,
): SeasonMerkleInclusionProof {
  if (!isPlainObject(snapshot) || !Array.isArray(snapshot.badgeClaims)) {
    throw new SeasonSnapshotError('INVALID_INPUT', 'Valid season snapshot is required.');
  }
  const cleanClaimId = assertCleanIdentifier(claimId, 'claimId');
  const idx = snapshot.badgeClaims.findIndex((c) => c.claimId === cleanClaimId);
  if (idx === -1) {
    throw new SeasonSnapshotError(
      'INVALID_MERKLE_PROOF',
      `Badge claim "${cleanClaimId}" not found in season snapshot.`,
      { claimId: cleanClaimId },
    );
  }
  const leaves = snapshot.badgeClaims.map(serializeCanonicalBadgeClaimLeaf);
  return generateSeasonMerkleProof(leaves, idx, SEASON_SNAPSHOT_CLAIM_LEAF_DOMAIN);
}

/**
 * Verifies a player inclusion proof against a `DevnetSeasonSnapshot` or hex `playersMerkleRoot`.
 */
export function verifyPlayerInclusionProof(
  proof: unknown,
  snapshotOrRoot: DevnetSeasonSnapshot | string,
): SeasonMerkleProofVerificationResult {
  const expectedRoot =
    typeof snapshotOrRoot === 'string'
      ? snapshotOrRoot
      : isPlainObject(snapshotOrRoot) && typeof snapshotOrRoot.playersMerkleRoot === 'string'
      ? snapshotOrRoot.playersMerkleRoot
      : '';
  return verifySeasonMerkleProof(proof, expectedRoot, SEASON_SNAPSHOT_PLAYER_LEAF_DOMAIN);
}

/**
 * Verifies a badge-claim inclusion proof against a `DevnetSeasonSnapshot` or hex `badgeClaimsMerkleRoot`.
 */
export function verifyBadgeClaimInclusionProof(
  proof: unknown,
  snapshotOrRoot: DevnetSeasonSnapshot | string,
): SeasonMerkleProofVerificationResult {
  const expectedRoot =
    typeof snapshotOrRoot === 'string'
      ? snapshotOrRoot
      : isPlainObject(snapshotOrRoot) && typeof snapshotOrRoot.badgeClaimsMerkleRoot === 'string'
      ? snapshotOrRoot.badgeClaimsMerkleRoot
      : '';
  return verifySeasonMerkleProof(proof, expectedRoot, SEASON_SNAPSHOT_CLAIM_LEAF_DOMAIN);
}

// ─── Offline Snapshot Verifier (Object & Raw JSON) ───────────────────────────

function validateVerifyOptions(options: VerifySeasonSnapshotOptions): {
  cluster: DevnetOnlyCluster;
  rpcUrl?: string;
  expectedSeasonId?: string;
  hmacSecret?: string | Uint8Array;
  requireHmac: boolean;
  requireCanonicalFormatting: boolean;
} {
  if (options !== undefined && !isPlainObject(options)) {
    throw new SeasonSnapshotError('INVALID_CONFIG', 'Verify options must be a plain object.');
  }
  const opts: VerifySeasonSnapshotOptions = options ?? {};
  assertNoForbiddenKeys(opts, 'options');

  const cluster = assertSeasonDevnetCluster(opts.cluster, { allowUndefinedDefault: true });
  const rpcUrl = opts.rpcUrl !== undefined ? assertSeasonDevnetRpcUrl(opts.rpcUrl) : undefined;
  const expectedSeasonId =
    opts.expectedSeasonId !== undefined
      ? assertCleanIdentifier(opts.expectedSeasonId, 'expectedSeasonId')
      : undefined;
  if (opts.hmacSecret !== undefined) {
    normalizeHmacKey(opts.hmacSecret);
  }
  return {
    cluster,
    rpcUrl,
    expectedSeasonId,
    hmacSecret: opts.hmacSecret,
    requireHmac: opts.requireHmac === true,
    requireCanonicalFormatting: opts.requireCanonicalFormatting === true,
  };
}

function mapErrorToSnapshotReason(err: unknown): {
  reason: Exclude<SeasonSnapshotVerificationReason, 'verified'>;
  error: string;
} {
  if (err instanceof DevnetGuardrailError) {
    const msg = err.message;
    if (/genesis/i.test(msg)) return { reason: 'disallowed_genesis_hash', error: msg };
    if (/rpc|url|protocol|loopback|hostname|origin/i.test(msg)) {
      return { reason: 'disallowed_rpc_url', error: msg };
    }
    if (/marker/i.test(msg)) return { reason: 'disallowed_network_marker', error: msg };
    return { reason: 'disallowed_cluster', error: msg };
  }
  if (err instanceof SeasonSnapshotError) {
    switch (err.code) {
      case 'INVALID_JSON':
        return { reason: 'invalid_json', error: err.message };
      case 'DUPLICATE_JSON_KEY':
        return { reason: 'duplicate_json_key', error: err.message };
      case 'SCHEMA_VERSION_MISMATCH':
        return { reason: 'schema_version_mismatch', error: err.message };
      case 'PROTOTYPE_POLLUTION_KEY':
        return { reason: 'prototype_pollution_key', error: err.message };
      case 'FINANCIAL_LANGUAGE_VIOLATION':
        return { reason: 'financial_language_violation', error: err.message };
      case 'BIGINT_OUT_OF_BOUNDS':
        return { reason: 'bigint_out_of_bounds', error: err.message };
      case 'BIGINT_OVERFLOW':
        return { reason: 'bigint_overflow', error: err.message };
      case 'INVALID_NUMBER':
        return { reason: 'invalid_number', error: err.message };
      case 'INVALID_WALLET':
        return { reason: 'invalid_wallet', error: err.message };
      case 'INVALID_TX_SIGNATURE':
        return { reason: 'invalid_tx_signature', error: err.message };
      case 'INVALID_NONCE':
        return { reason: 'invalid_nonce', error: err.message };
      case 'SEASON_MISMATCH':
        return { reason: 'season_mismatch', error: err.message };
      case 'DUPLICATE_PLAYER_WALLET':
      case 'DUPLICATE_PLAYER_ID':
        return { reason: 'duplicate_player', error: err.message };
      case 'DUPLICATE_CLAIM_ID':
      case 'DUPLICATE_COMPOSITE_CLAIM':
      case 'DUPLICATE_MINT_NONCE':
      case 'DUPLICATE_TX_SIGNATURE':
        return { reason: 'duplicate_claim', error: err.message };
      case 'CONFLICTING_REPLAY_ENTRY':
        return { reason: 'conflicting_replay_entry', error: err.message };
      default:
        return { reason: 'invalid_shape', error: err.message };
    }
  }
  return {
    reason: 'invalid_shape',
    error: err instanceof Error ? err.message : String(err),
  };
}

function failedSnapshotResult(
  reason: Exclude<SeasonSnapshotVerificationReason, 'verified'>,
  error: string,
  partial: Partial<SeasonSnapshotVerificationResult> = {},
): SeasonSnapshotVerificationResult {
  return freezeNullProto<SeasonSnapshotVerificationResult>({
    valid: false,
    reason,
    error,
    computedSnapshotSha256: null,
    expectedSnapshotSha256: null,
    computedMerkleRoot: null,
    expectedMerkleRoot: null,
    hmacVerified: false,
    snapshot: null,
    ...partial,
  });
}

function verifyClaimedTotals(rawTotals: unknown, expected: SeasonSnapshotTotals): string | null {
  if (!isPlainObject(rawTotals)) {
    return 'totals must be a plain object.';
  }
  const keys = assertNoForbiddenKeys(rawTotals, 'totals');
  for (const key of keys) {
    if (!ALLOWED_TOTALS_KEYS.has(key)) {
      return `Unexpected field "${key}" in totals.`;
    }
  }
  const readOwn = (key: string): unknown =>
    Object.prototype.hasOwnProperty.call(rawTotals, key) ? rawTotals[key] : undefined;

  if (
    readOwn('playerCount') !== expected.playerCount ||
    readOwn('badgeClaimCount') !== expected.badgeClaimCount ||
    readOwn('totalPlayerScore') !== expected.totalPlayerScore ||
    readOwn('totalPlayerPoints') !== expected.totalPlayerPoints ||
    readOwn('totalClaimPoints') !== expected.totalClaimPoints
  ) {
    return 'Claimed totals do not match recomputed deterministic BigInt aggregates.';
  }
  return null;
}

/**
 * Independently verifies a `DevnetSeasonSnapshot` object fail-closed without throwing on
 * untrusted/tampered snapshots. (Misconfigured verifier options throw immediately.)
 */
export function verifySeasonSnapshot(
  rawSnapshot: unknown,
  options: VerifySeasonSnapshotOptions = {},
): SeasonSnapshotVerificationResult {
  const cfg = validateVerifyOptions(options);

  if (!isPlainObject(rawSnapshot)) {
    return failedSnapshotResult('invalid_shape', 'Season snapshot must be a plain object.');
  }

  let rawTotals: unknown;
  let rawPlayersMerkleRoot: unknown;
  let rawBadgeClaimsMerkleRoot: unknown;
  let rawMerkleRoot: unknown;
  let rawDigestAlgorithm: unknown;
  let rawSnapshotSha256: unknown;
  let rawAuthScheme: unknown;
  let rawAuthTag: unknown;
  let computed: NormalizedSnapshotArtifacts;

  try {
    assertNoForbiddenKeys(rawSnapshot, 'seasonSnapshot');
    const readOwn = (key: string): unknown =>
      Object.prototype.hasOwnProperty.call(rawSnapshot, key) ? rawSnapshot[key] : undefined;

    rawTotals = readOwn('totals');
    rawPlayersMerkleRoot = readOwn('playersMerkleRoot');
    rawBadgeClaimsMerkleRoot = readOwn('badgeClaimsMerkleRoot');
    rawMerkleRoot = readOwn('merkleRoot');
    rawDigestAlgorithm = readOwn('digestAlgorithm');
    rawSnapshotSha256 = readOwn('snapshotSha256');
    rawAuthScheme = readOwn('authScheme');
    rawAuthTag = readOwn('authTag');

    computed = normalizeAndComputeSnapshot(rawSnapshot, 'verify');
  } catch (err) {
    const mapped = mapErrorToSnapshotReason(err);
    return failedSnapshotResult(mapped.reason, mapped.error);
  }

  const { payload, canonicalPayloadJson, snapshotSha256 } = computed;

  if (cfg.expectedSeasonId !== undefined && payload.seasonId !== cfg.expectedSeasonId) {
    return failedSnapshotResult(
      'season_mismatch',
      `Snapshot seasonId "${payload.seasonId}" does not match expected "${cfg.expectedSeasonId}".`,
      { computedSnapshotSha256: snapshotSha256, computedMerkleRoot: payload.merkleRoot },
    );
  }

  if (!computed.inputPlayersWereSortedWithValidRanks || !computed.inputClaimsWereSorted) {
    return failedSnapshotResult(
      'non_canonical_order',
      'Snapshot players/ranks or badgeClaims are not in canonical sorted order.',
      { computedSnapshotSha256: snapshotSha256, computedMerkleRoot: payload.merkleRoot },
    );
  }

  try {
    const totalsErr = verifyClaimedTotals(rawTotals, payload.totals);
    if (totalsErr !== null) {
      return failedSnapshotResult('totals_mismatch', totalsErr, {
        computedSnapshotSha256: snapshotSha256,
        computedMerkleRoot: payload.merkleRoot,
      });
    }
  } catch (err) {
    const mapped = mapErrorToSnapshotReason(err);
    return failedSnapshotResult(mapped.reason, mapped.error, {
      computedSnapshotSha256: snapshotSha256,
      computedMerkleRoot: payload.merkleRoot,
    });
  }

  if (
    typeof rawPlayersMerkleRoot !== 'string' ||
    !SHA256_HEX_64_RE.test(rawPlayersMerkleRoot)
  ) {
    return failedSnapshotResult(
      'invalid_digest_format',
      'playersMerkleRoot must be a 64-character hexadecimal SHA-256 digest.',
      { computedSnapshotSha256: snapshotSha256, computedMerkleRoot: payload.merkleRoot },
    );
  }
  if (!timingSafeEqualHex(payload.playersMerkleRoot, rawPlayersMerkleRoot)) {
    return failedSnapshotResult(
      'players_merkle_root_mismatch',
      'Recomputed playersMerkleRoot does not match claimed snapshot playersMerkleRoot.',
      { computedSnapshotSha256: snapshotSha256, computedMerkleRoot: payload.merkleRoot },
    );
  }

  if (
    typeof rawBadgeClaimsMerkleRoot !== 'string' ||
    !SHA256_HEX_64_RE.test(rawBadgeClaimsMerkleRoot)
  ) {
    return failedSnapshotResult(
      'invalid_digest_format',
      'badgeClaimsMerkleRoot must be a 64-character hexadecimal SHA-256 digest.',
      { computedSnapshotSha256: snapshotSha256, computedMerkleRoot: payload.merkleRoot },
    );
  }
  if (!timingSafeEqualHex(payload.badgeClaimsMerkleRoot, rawBadgeClaimsMerkleRoot)) {
    return failedSnapshotResult(
      'badge_claims_merkle_root_mismatch',
      'Recomputed badgeClaimsMerkleRoot does not match claimed snapshot badgeClaimsMerkleRoot.',
      { computedSnapshotSha256: snapshotSha256, computedMerkleRoot: payload.merkleRoot },
    );
  }

  if (typeof rawMerkleRoot !== 'string' || !SHA256_HEX_64_RE.test(rawMerkleRoot)) {
    return failedSnapshotResult(
      'invalid_digest_format',
      'merkleRoot must be a 64-character hexadecimal SHA-256 digest.',
      { computedSnapshotSha256: snapshotSha256, computedMerkleRoot: payload.merkleRoot },
    );
  }
  const expectedMerkleRoot = rawMerkleRoot.toLowerCase();
  if (!timingSafeEqualHex(payload.merkleRoot, expectedMerkleRoot)) {
    return failedSnapshotResult(
      'merkle_root_mismatch',
      'Recomputed combined merkleRoot does not match claimed snapshot merkleRoot.',
      {
        computedSnapshotSha256: snapshotSha256,
        computedMerkleRoot: payload.merkleRoot,
        expectedMerkleRoot,
      },
    );
  }

  if (rawDigestAlgorithm !== 'SHA-256') {
    return failedSnapshotResult(
      'invalid_digest_format',
      'digestAlgorithm must be "SHA-256".',
      {
        computedSnapshotSha256: snapshotSha256,
        computedMerkleRoot: payload.merkleRoot,
        expectedMerkleRoot,
      },
    );
  }

  if (typeof rawSnapshotSha256 !== 'string' || !SHA256_HEX_64_RE.test(rawSnapshotSha256)) {
    return failedSnapshotResult(
      'invalid_digest_format',
      'snapshotSha256 must be a 64-character hexadecimal SHA-256 digest.',
      {
        computedSnapshotSha256: snapshotSha256,
        computedMerkleRoot: payload.merkleRoot,
        expectedMerkleRoot,
      },
    );
  }

  const expectedSnapshotSha256 = rawSnapshotSha256.toLowerCase();
  if (!timingSafeEqualHex(snapshotSha256, expectedSnapshotSha256)) {
    return failedSnapshotResult(
      'snapshot_digest_mismatch',
      'Snapshot SHA-256 digest mismatch — payload has been tampered with.',
      {
        computedSnapshotSha256: snapshotSha256,
        expectedSnapshotSha256,
        computedMerkleRoot: payload.merkleRoot,
        expectedMerkleRoot,
      },
    );
  }

  // Domain-separated HMAC-SHA256 verification (anti-downgrade: never skip present auth fields)
  const hasAuthFields = rawAuthScheme !== undefined || rawAuthTag !== undefined;
  let hmacVerified = false;

  if (cfg.requireHmac || cfg.hmacSecret !== undefined || hasAuthFields) {
    if (cfg.hmacSecret === undefined) {
      return failedSnapshotResult(
        'hmac_secret_required',
        'Snapshot carries HMAC authentication or requireHmac is enabled, but no hmacSecret was configured.',
        {
          computedSnapshotSha256: snapshotSha256,
          expectedSnapshotSha256,
          computedMerkleRoot: payload.merkleRoot,
          expectedMerkleRoot,
        },
      );
    }
    if (rawAuthScheme !== 'hmac-sha256') {
      return failedSnapshotResult(
        'invalid_hmac_format',
        'Snapshot authScheme must be "hmac-sha256".',
        {
          computedSnapshotSha256: snapshotSha256,
          expectedSnapshotSha256,
          computedMerkleRoot: payload.merkleRoot,
          expectedMerkleRoot,
        },
      );
    }
    if (typeof rawAuthTag !== 'string' || !SHA256_HEX_64_RE.test(rawAuthTag)) {
      return failedSnapshotResult(
        'invalid_hmac_format',
        'Snapshot authTag must be a 64-character hexadecimal HMAC-SHA256 tag.',
        {
          computedSnapshotSha256: snapshotSha256,
          expectedSnapshotSha256,
          computedMerkleRoot: payload.merkleRoot,
          expectedMerkleRoot,
        },
      );
    }
    const expectedTag = hmacSha256Hex(
      `${SEASON_SNAPSHOT_HMAC_DOMAIN}\n${snapshotSha256}\n${canonicalPayloadJson}`,
      cfg.hmacSecret,
    );
    if (!timingSafeEqualHex(expectedTag, rawAuthTag.toLowerCase())) {
      return failedSnapshotResult(
        'hmac_mismatch',
        'Snapshot HMAC-SHA256 authentication tag verification failed.',
        {
          computedSnapshotSha256: snapshotSha256,
          expectedSnapshotSha256,
          computedMerkleRoot: payload.merkleRoot,
          expectedMerkleRoot,
        },
      );
    }
    hmacVerified = true;
  }

  const verifiedSnapshot = freezeNullProto<DevnetSeasonSnapshot>({
    ...payload,
    digestAlgorithm: 'SHA-256' as const,
    snapshotSha256,
    ...(hmacVerified
      ? { authScheme: 'hmac-sha256' as const, authTag: (rawAuthTag as string).toLowerCase() }
      : {}),
  });

  return freezeNullProto<SeasonSnapshotVerificationResult>({
    valid: true,
    reason: 'verified',
    computedSnapshotSha256: snapshotSha256,
    expectedSnapshotSha256,
    computedMerkleRoot: payload.merkleRoot,
    expectedMerkleRoot,
    hmacVerified,
    snapshot: verifiedSnapshot,
  });
}

/**
 * Parses a raw JSON export string using the strict null-prototype RFC 8259 parser
 * (rejecting `__proto__`/`constructor`/`prototype` keys and duplicate object keys at
 * parse time) and verifies the resulting Devnet Season Snapshot fail-closed.
 */
export function verifySeasonSnapshotJson(
  rawJson: unknown,
  options: VerifySeasonSnapshotOptions = {},
): SeasonSnapshotVerificationResult {
  const cfg = validateVerifyOptions(options);
  if (typeof rawJson !== 'string') {
    return failedSnapshotResult('invalid_json', 'Snapshot JSON input must be a string.');
  }

  let parsed: unknown;
  try {
    parsed = parseCanonicalJsonStrict(rawJson);
  } catch (err) {
    const mapped = mapErrorToSnapshotReason(err);
    return failedSnapshotResult(mapped.reason, mapped.error);
  }

  const result = verifySeasonSnapshot(parsed, options);
  if (!result.valid || !result.snapshot) {
    return result;
  }

  if (cfg.requireCanonicalFormatting) {
    const canonicalExport = serializeSeasonSnapshotExport(result.snapshot);
    if (rawJson !== canonicalExport) {
      return failedSnapshotResult(
        'non_canonical_json',
        'Snapshot JSON string is not byte-identical to its canonical sorted-key serialization.',
        {
          computedSnapshotSha256: result.computedSnapshotSha256,
          expectedSnapshotSha256: result.expectedSnapshotSha256,
          computedMerkleRoot: result.computedMerkleRoot,
          expectedMerkleRoot: result.expectedMerkleRoot,
          hmacVerified: result.hmacVerified,
        },
      );
    }
  }

  return result;
}

// ─── Stateful Null-Prototype Anti-Double-Mint Devnet Claim Registry ──────────

/**
 * Stateful null-prototype registry that enforces cross-batch / cross-snapshot
 * anti-double-mint invariants on Solana Devnet:
 *  - Rejects duplicate `claimId` (distinguishing exact replay vs conflicting replay)
 *  - Rejects duplicate `(wallet, seasonId, badgeId)` composite keys
 *  - Rejects duplicate `mintNonce`
 *  - Rejects duplicate `txSignature`
 */
export class DevnetBadgeClaimRegistry {
  private readonly claimsById: Record<string, string>;
  private readonly claimIdByComposite: Record<string, string>;
  private readonly claimIdByMintNonce: Record<string, string>;
  private readonly claimIdByTxSignature: Record<string, string>;
  private claimCount: number;
  private compositeCount: number;
  private mintNonceCount: number;
  private txSignatureCount: number;

  constructor() {
    this.claimsById = createNullProtoRecord<string>();
    this.claimIdByComposite = createNullProtoRecord<string>();
    this.claimIdByMintNonce = createNullProtoRecord<string>();
    this.claimIdByTxSignature = createNullProtoRecord<string>();
    this.claimCount = 0;
    this.compositeCount = 0;
    this.mintNonceCount = 0;
    this.txSignatureCount = 0;
  }

  public hasClaimId(claimId: string): boolean {
    return typeof claimId === 'string' && hasNullKey(this.claimsById, claimId.toLowerCase());
  }

  public hasCompositeClaim(wallet: string, seasonId: string, badgeId: string): boolean {
    if (
      typeof wallet !== 'string' ||
      typeof seasonId !== 'string' ||
      typeof badgeId !== 'string'
    ) {
      return false;
    }
    return hasNullKey(this.claimIdByComposite, makeCompositeClaimKey(wallet, seasonId, badgeId));
  }

  public hasMintNonce(mintNonce: string): boolean {
    return (
      typeof mintNonce === 'string' && hasNullKey(this.claimIdByMintNonce, mintNonce.toLowerCase())
    );
  }

  public hasTxSignature(txSignature: string): boolean {
    return typeof txSignature === 'string' && hasNullKey(this.claimIdByTxSignature, txSignature);
  }

  public getStats(): ClaimRegistryStats {
    return freezeNullProto<ClaimRegistryStats>({
      claimCount: this.claimCount,
      compositeCount: this.compositeCount,
      mintNonceCount: this.mintNonceCount,
      txSignatureCount: this.txSignatureCount,
    });
  }

  /**
   * Validates and atomically records a single badge claim. Fails closed without mutating
   * state if ANY duplicate or conflicting replay invariant is violated.
   */
  public recordClaim(rawClaim: BadgeClaimInput | CanonicalBadgeClaimEntry): CanonicalBadgeClaimEntry {
    if (!isPlainObject(rawClaim)) {
      throw new SeasonSnapshotError('INVALID_INPUT', 'Badge claim must be a plain object.');
    }
    const rawSeasonId = Object.prototype.hasOwnProperty.call(rawClaim, 'seasonId')
      ? rawClaim.seasonId
      : undefined;
    const seasonId = assertCleanIdentifier(rawSeasonId, 'claim.seasonId');
    const { claim } = normalizeSingleBadgeClaim(rawClaim, 0, seasonId);
    const leafJson = serializeCanonicalBadgeClaimLeaf(claim);

    const foldedClaimId = claim.claimId.toLowerCase();
    const compositeKey = makeCompositeClaimKey(claim.wallet, claim.seasonId, claim.badgeId);
    const foldedMintNonce = claim.mintNonce.toLowerCase();

    if (hasNullKey(this.claimsById, foldedClaimId)) {
      const existingJson = this.claimsById[foldedClaimId];
      if (existingJson !== leafJson) {
        throw new SeasonSnapshotError(
          'CONFLICTING_REPLAY_ENTRY',
          `Conflicting replay detected for claimId "${claim.claimId}".`,
          { claimId: claim.claimId, conflictType: 'claimId' },
        );
      }
      throw new SeasonSnapshotError(
        'DUPLICATE_CLAIM_ID',
        `Duplicate claimId "${claim.claimId}" already recorded.`,
        { claimId: claim.claimId },
      );
    }

    if (hasNullKey(this.claimIdByComposite, compositeKey)) {
      throw new SeasonSnapshotError(
        'DUPLICATE_COMPOSITE_CLAIM',
        `Duplicate composite claim (${claim.wallet}, ${claim.seasonId}, ${claim.badgeId}) — double-mint rejected.`,
        {
          wallet: claim.wallet,
          seasonId: claim.seasonId,
          badgeId: claim.badgeId,
          existingClaimId: this.claimIdByComposite[compositeKey],
        },
      );
    }

    if (hasNullKey(this.claimIdByMintNonce, foldedMintNonce)) {
      throw new SeasonSnapshotError(
        'DUPLICATE_MINT_NONCE',
        `Duplicate mintNonce "${claim.mintNonce}" already recorded.`,
        {
          mintNonce: claim.mintNonce,
          existingClaimId: this.claimIdByMintNonce[foldedMintNonce],
        },
      );
    }

    if (claim.txSignature !== undefined && hasNullKey(this.claimIdByTxSignature, claim.txSignature)) {
      throw new SeasonSnapshotError(
        'DUPLICATE_TX_SIGNATURE',
        `Duplicate txSignature "${claim.txSignature}" already recorded.`,
        {
          txSignature: claim.txSignature,
          existingClaimId: this.claimIdByTxSignature[claim.txSignature],
        },
      );
    }

    this.claimsById[foldedClaimId] = leafJson;
    this.claimIdByComposite[compositeKey] = claim.claimId;
    this.claimIdByMintNonce[foldedMintNonce] = claim.claimId;
    this.claimCount += 1;
    this.compositeCount += 1;
    this.mintNonceCount += 1;
    if (claim.txSignature !== undefined) {
      this.claimIdByTxSignature[claim.txSignature] = claim.claimId;
      this.txSignatureCount += 1;
    }

    return claim;
  }

  /**
   * Verifies an entire `DevnetSeasonSnapshot` and atomically records all of its badge
   * claims (all-or-nothing: if any claim conflicts, the registry is left unmodified).
   */
  public recordSnapshot(
    snapshot: DevnetSeasonSnapshot,
    options: VerifySeasonSnapshotOptions = {},
  ): readonly CanonicalBadgeClaimEntry[] {
    const verification = verifySeasonSnapshot(snapshot, options);
    if (!verification.valid || !verification.snapshot) {
      throw new SeasonSnapshotError(
        'INVALID_INPUT',
        `Cannot record unverified season snapshot (${verification.reason}): ${verification.error ?? ''}`,
        { reason: verification.reason },
      );
    }

    const claims = verification.snapshot.badgeClaims;
    // Dry-run conflict check against current state before committing anything (atomic).
    for (const claim of claims) {
      const leafJson = serializeCanonicalBadgeClaimLeaf(claim);
      const foldedClaimId = claim.claimId.toLowerCase();
      const compositeKey = makeCompositeClaimKey(claim.wallet, claim.seasonId, claim.badgeId);
      const foldedMintNonce = claim.mintNonce.toLowerCase();

      if (hasNullKey(this.claimsById, foldedClaimId)) {
        if (this.claimsById[foldedClaimId] !== leafJson) {
          throw new SeasonSnapshotError(
            'CONFLICTING_REPLAY_ENTRY',
            `Conflicting replay detected in snapshot for claimId "${claim.claimId}".`,
            { claimId: claim.claimId, conflictType: 'claimId' },
          );
        }
        throw new SeasonSnapshotError(
          'DUPLICATE_CLAIM_ID',
          `Duplicate claimId "${claim.claimId}" already recorded in registry.`,
          { claimId: claim.claimId },
        );
      }
      if (hasNullKey(this.claimIdByComposite, compositeKey)) {
        throw new SeasonSnapshotError(
          'DUPLICATE_COMPOSITE_CLAIM',
          `Duplicate composite claim (${claim.wallet}, ${claim.seasonId}, ${claim.badgeId}) already recorded.`,
          { wallet: claim.wallet, seasonId: claim.seasonId, badgeId: claim.badgeId },
        );
      }
      if (hasNullKey(this.claimIdByMintNonce, foldedMintNonce)) {
        throw new SeasonSnapshotError(
          'DUPLICATE_MINT_NONCE',
          `Duplicate mintNonce "${claim.mintNonce}" already recorded.`,
          { mintNonce: claim.mintNonce },
        );
      }
      if (
        claim.txSignature !== undefined &&
        hasNullKey(this.claimIdByTxSignature, claim.txSignature)
      ) {
        throw new SeasonSnapshotError(
          'DUPLICATE_TX_SIGNATURE',
          `Duplicate txSignature "${claim.txSignature}" already recorded.`,
          { txSignature: claim.txSignature },
        );
      }
    }

    const recorded: CanonicalBadgeClaimEntry[] = [];
    for (const claim of claims) {
      recorded.push(this.recordClaim(claim));
    }
    return Object.freeze(recorded);
  }
}
