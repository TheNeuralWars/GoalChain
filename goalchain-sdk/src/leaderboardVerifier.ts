/**
 * GoalChain Devnet Deterministic Achievement-Proof & Leaderboard Replay Verifier
 * ------------------------------------------------------------------------------
 * Pure offline-testable verification and deterministic leaderboard replay engine.
 *
 * Hard Guarantees:
 *  - Solana DEVNET ONLY — fails closed on mainnet, mainnet-beta, testnet, localnet,
 *    or any non-devnet RPC URL / cluster tag (reuses `networkGuard.ts`).
 *  - ZERO investment / financial-return language — fails closed on ROI, APY, APR,
 *    yield, profit, profit-share, revenue-share, dividend, guaranteed return,
 *    passive income, invest/investment, financial advice, token-sale, etc.,
 *    including Unicode NFKC, combining-mark, ZWSP/invisible, and homoglyph evasion.
 *  - Deterministic canonicalization with strict finite safe-integer enforcement and
 *    fail-closed rejection of `__proto__`, `constructor`, and `prototype` keys.
 *  - Cryptographic SHA-256 receipt digests and domain-separated HMAC-SHA256 auth tags
 *    backed by Node's `crypto.createHash('sha256')`, `crypto.createHmac('sha256')`,
 *    and `crypto.timingSafeEqual` (with isomorphic browser-safe fallback).
 *  - Bounded-capacity anti-replay nonce store (`maxNonces`) with deterministic
 *    oldest-timestamp + FIFO eviction and watermark tombstone tracking so evicted
 *    nonces can never be replayed via stale timestamps.
 *  - Order-invariant deterministic leaderboard replay with total-order tie-breaking:
 *      score DESC -> verifiedCount DESC -> earliestAchievedAtMs ASC -> playerId UTF-8 ASC
 *    plus domain-separated SHA-256 Merkle roots and snapshot digest.
 */

import {
  DevnetGuardrailError,
  assertDevnetCluster,
  isLoopbackUrl,
  validateDevnetRpcUrl,
} from './networkGuard.js';
import { isValidReplayRoot } from './replayProof.js';

// ─── Protocol Constants ──────────────────────────────────────────────────────

export const LEADERBOARD_VERIFIER_VERSION = 1 as const;
export const ACHIEVEMENT_RECEIPT_DOMAIN = 'goalchain:devnet-achievement-receipt:v1' as const;
export const ACHIEVEMENT_HMAC_DOMAIN = 'goalchain:devnet-achievement-hmac:v1' as const;
export const LEADERBOARD_SNAPSHOT_DOMAIN = 'goalchain:devnet-leaderboard-snapshot:v1' as const;
export const LEADERBOARD_MERKLE_LEAF_DOMAIN = 'goalchain:devnet-leaderboard-leaf:v1' as const;
export const LEADERBOARD_MERKLE_NODE_DOMAIN = 'goalchain:devnet-leaderboard-node:v1' as const;
export const MERKLE_LEAF_PREFIX_BYTE = 0x00 as const;
export const MERKLE_NODE_PREFIX_BYTE = 0x01 as const;
export const MERKLE_EMPTY_PREFIX_BYTE = 0x02 as const;

export const DEFAULT_MAX_NONCES = 4_096 as const;
export const HARD_MAX_NONCES = 100_000 as const;
export const DEFAULT_MAX_CLOCK_DRIFT_MS = 60_000 as const;
export const HARD_MAX_CLOCK_DRIFT_MS = 86_400_000 as const;
export const MAX_METADATA_DEPTH = 6 as const;
export const MAX_METADATA_KEYS = 64 as const;
export const MAX_METADATA_ARRAY_LENGTH = 64 as const;
export const MAX_METADATA_NODES = 256 as const;
export const MAX_METADATA_STRING_LENGTH = 256 as const;
export const MAX_TITLE_LENGTH = 160 as const;
export const MAX_IDENTIFIER_LENGTH = 128 as const;

// ─── Types & Errors ──────────────────────────────────────────────────────────

export type DevnetOnlyCluster = 'devnet';

export type CanonicalJsonPrimitive = string | number | boolean | null;
export type CanonicalJsonValue =
  | CanonicalJsonPrimitive
  | readonly CanonicalJsonValue[]
  | { readonly [key: string]: CanonicalJsonValue };

export type LeaderboardVerifierErrorCode =
  | 'INVALID_INPUT'
  | 'INVALID_NUMBER'
  | 'PROTOTYPE_POLLUTION_KEY'
  | 'FINANCIAL_LANGUAGE_VIOLATION'
  | 'INVALID_NONCE'
  | 'INVALID_DIGEST'
  | 'INVALID_HMAC'
  | 'INVALID_TIMESTAMP'
  | 'INVALID_CONFIG'
  | 'SCORE_OVERFLOW'
  | 'RECEIPT_VERIFICATION_FAILED';

export class LeaderboardVerifierError extends Error {
  public readonly code: LeaderboardVerifierErrorCode;
  public readonly details: Readonly<Record<string, unknown>>;

  constructor(
    code: LeaderboardVerifierErrorCode,
    message: string,
    details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = 'LeaderboardVerifierError';
    this.code = code;
    const safeDetails: Record<string, unknown> = Object.create(null);
    if (details !== null && typeof details === 'object') {
      for (const key of Object.keys(details)) {
        if (key === '__proto__' || key === 'constructor' || key === 'prototype') continue;
        safeDetails[key] = details[key];
      }
    }
    this.details = Object.freeze(safeDetails);
  }
}

export interface AchievementProofInput {
  readonly cluster?: string;
  readonly rpcUrl?: string;
  readonly seasonId: string;
  readonly playerId: string;
  readonly achievementId: string;
  readonly title: string;
  readonly score: number;
  readonly achievedAtMs: number;
  readonly nonce: string;
  readonly replayRoot?: string;
  readonly metadata?: Readonly<Record<string, unknown>>;
}

export interface CanonicalAchievementPayload {
  readonly version: typeof LEADERBOARD_VERIFIER_VERSION;
  readonly domain: typeof ACHIEVEMENT_RECEIPT_DOMAIN;
  readonly cluster: DevnetOnlyCluster;
  readonly rpcUrl?: string;
  readonly seasonId: string;
  readonly playerId: string;
  readonly achievementId: string;
  readonly title: string;
  readonly score: number;
  readonly achievedAtMs: number;
  readonly nonce: string;
  readonly replayRoot?: string;
  readonly metadata?: Readonly<Record<string, CanonicalJsonValue>>;
}

export interface AchievementReceipt extends CanonicalAchievementPayload {
  readonly digestAlgorithm: 'SHA-256';
  readonly receiptDigest: string;
  readonly authScheme?: 'hmac-sha256';
  readonly authTag?: string;
}

export interface CreateAchievementReceiptOptions {
  readonly hmacSecret?: string | Uint8Array;
}

export type NonceStoreReason =
  | 'accepted'
  | 'invalid_nonce'
  | 'invalid_timestamp'
  | 'nonce_replay'
  | 'nonce_stale_tombstone'
  | 'nonce_capacity_exceeded';

export interface NonceStoreDecision {
  readonly accepted: boolean;
  readonly reason: NonceStoreReason;
  readonly error?: string;
  readonly evictedNonce?: string;
  readonly evictedTimestampMs?: number;
  readonly evictedWatermarkMs: number;
  readonly activeCount: number;
  readonly evictionCount: number;
}

export interface NonceStoreStats {
  readonly activeCount: number;
  readonly maxNonces: number;
  readonly evictedWatermarkMs: number;
  readonly evictionCount: number;
  readonly totalAccepted: number;
  readonly oldestActiveTimestampMs: number | null;
  readonly newestActiveTimestampMs: number | null;
}

export interface BoundedNonceStoreOptions {
  readonly maxNonces?: number;
  readonly initialWatermarkMs?: number;
}

export type ReceiptVerificationReason =
  | 'verified'
  | 'invalid_shape'
  | 'prototype_pollution_key'
  | 'disallowed_cluster'
  | 'disallowed_rpc_url'
  | 'financial_language_violation'
  | 'invalid_number'
  | 'invalid_timestamp'
  | 'clock_drift_future'
  | 'clock_drift_expired'
  | 'invalid_nonce'
  | 'nonce_replay'
  | 'nonce_stale_tombstone'
  | 'nonce_capacity_exceeded'
  | 'season_mismatch'
  | 'invalid_replay_root'
  | 'invalid_digest_format'
  | 'digest_mismatch'
  | 'hmac_secret_required'
  | 'invalid_hmac_format'
  | 'hmac_mismatch';

export interface VerifyReceiptOptions {
  readonly cluster?: string;
  readonly rpcUrl?: string;
  readonly hmacSecret?: string | Uint8Array;
  readonly requireHmac?: boolean;
  readonly nowMs?: number;
  readonly maxFutureDriftMs?: number;
  readonly maxPastAgeMs?: number;
  readonly expectedSeasonId?: string;
  readonly nonceStore?: BoundedAntiReplayNonceStore;
}

export interface ReceiptVerificationResult {
  readonly valid: boolean;
  readonly reason: ReceiptVerificationReason;
  readonly error?: string;
  readonly computedDigest: string | null;
  readonly expectedDigest: string | null;
  readonly hmacVerified: boolean;
  readonly payload: CanonicalAchievementPayload | null;
}

export interface LeaderboardEntry {
  readonly rank: number;
  readonly playerId: string;
  readonly score: number;
  readonly verifiedCount: number;
  readonly earliestAchievedAtMs: number;
  readonly latestAchievedAtMs: number;
  readonly achievementIds: readonly string[];
}

export interface RejectedReceiptRecord {
  readonly index: number;
  readonly nonce: string | null;
  readonly playerId: string | null;
  readonly reason: ReceiptVerificationReason | 'duplicate_achievement' | 'score_overflow';
  readonly error: string;
}

export interface ReplayLeaderboardOptions {
  readonly cluster?: string;
  readonly rpcUrl?: string;
  readonly hmacSecret?: string | Uint8Array;
  readonly requireHmac?: boolean;
  readonly nowMs?: number;
  readonly maxFutureDriftMs?: number;
  readonly maxPastAgeMs?: number;
  readonly expectedSeasonId?: string;
  readonly maxNonces?: number;
  readonly initialWatermarkMs?: number;
  readonly nonceStore?: BoundedAntiReplayNonceStore;
  readonly uniqueAchievementPerPlayer?: boolean;
  readonly failFast?: boolean;
}

export interface LeaderboardSnapshot {
  readonly version: typeof LEADERBOARD_VERIFIER_VERSION;
  readonly domain: typeof LEADERBOARD_SNAPSHOT_DOMAIN;
  readonly cluster: DevnetOnlyCluster;
  readonly seasonId: string | null;
  readonly seasonIds: readonly string[];
  readonly valid: boolean;
  readonly entries: readonly LeaderboardEntry[];
  readonly acceptedCount: number;
  readonly rejectedCount: number;
  readonly rejectedReceipts: readonly RejectedReceiptRecord[];
  readonly acceptedReceiptDigests: readonly string[];
  readonly merkleRoot: string;
  readonly receiptsMerkleRoot: string;
  readonly snapshotDigest: string;
  readonly nonceWatermarkMs: number;
  readonly activeNonceCount: number;
  readonly evictionCount: number;
}

export interface SnapshotVerificationResult {
  readonly valid: boolean;
  readonly reason:
    | 'verified'
    | 'invalid_snapshot'
    | 'disallowed_cluster'
    | 'merkle_root_mismatch'
    | 'receipts_merkle_root_mismatch'
    | 'snapshot_digest_mismatch';
  readonly error?: string;
  readonly computedSnapshotDigest: string | null;
  readonly expectedSnapshotDigest: string | null;
}

export interface FinancialLanguageScanResult {
  readonly clean: boolean;
  readonly matchedRules: readonly string[];
  readonly normalizedText: string;
}

export type MerkleSiblingPosition = 'left' | 'right';

export interface MerkleProofStep {
  readonly position: MerkleSiblingPosition;
  readonly sibling: string;
}

export interface MerkleInclusionProof {
  readonly version: typeof LEADERBOARD_VERIFIER_VERSION;
  readonly leaf: string;
  readonly leafHash: string;
  readonly leafIndex: number;
  readonly leafCount: number;
  readonly proof: readonly MerkleProofStep[];
  readonly root: string;
}

export type MerkleProofVerificationReason =
  | 'verified'
  | 'invalid_proof'
  | 'prototype_pollution_key'
  | 'invalid_proof_length'
  | 'invalid_sibling_order'
  | 'invalid_hash_format'
  | 'leaf_hash_mismatch'
  | 'root_mismatch';

export interface MerkleProofVerificationResult {
  readonly valid: boolean;
  readonly reason: MerkleProofVerificationReason;
  readonly error?: string;
  readonly computedRoot: string | null;
  readonly expectedRoot: string | null;
}

// ─── Node Crypto Resolution (Zero Static Node Import for Browser Safety) ────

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
    // Browser / non-Node runtime: fall back to pure-TS SHA-256/HMAC implementation.
  }
  cachedNodeCrypto = null;
  return null;
}

// Pure-TS SHA-256 fallback (only invoked in browser runtimes without node:crypto)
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

function sha256Bytes(data: Uint8Array): Uint8Array {
  const nc = getNodeCryptoSync();
  if (nc) {
    return nc.createHash('sha256').update(data).digest();
  }
  return sha256BytesFallback(data);
}

function sha256HexBytesSync(bytes: Uint8Array): string {
  const nc = getNodeCryptoSync();
  if (nc) {
    return nc.createHash('sha256').update(bytes).digest('hex');
  }
  return bytesToHexLower(sha256BytesFallback(bytes));
}

function sha256HexSync(data: string): string {
  return sha256HexBytesSync(TEXT_ENCODER.encode(data));
}

function hexToBytes32Strict(hex: string): Uint8Array {
  const normalized = hex.toLowerCase();
  const out = new Uint8Array(32);
  for (let i = 0; i < 32; i++) {
    out[i] = parseInt(normalized.slice(i * 2, i * 2 + 2), 16);
  }
  return out;
}

function normalizeHmacSecret(secret: string | Uint8Array): Uint8Array {
  if (typeof secret === 'string') {
    if (secret.length === 0) {
      throw new LeaderboardVerifierError('INVALID_CONFIG', 'HMAC secret must be a non-empty string.');
    }
    return TEXT_ENCODER.encode(secret);
  }
  if (secret instanceof Uint8Array && secret.byteLength > 0) {
    return secret;
  }
  throw new LeaderboardVerifierError(
    'INVALID_CONFIG',
    'HMAC secret must be a non-empty string or Uint8Array.',
  );
}

function hmacSha256HexNode(message: string, secret: string | Uint8Array): string {
  const keyBytes = normalizeHmacSecret(secret);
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

/**
 * Constant-time equality comparison for SHA-256 / HMAC-SHA256 hex digests using
 * Node's `crypto.timingSafeEqual` (without leaking length mismatches via `RangeError`).
 */
export function timingSafeEqualHex(a: string, b: string): boolean {
  if (typeof a !== 'string' || typeof b !== 'string') {
    return false;
  }
  const normA = a.toLowerCase();
  const normB = b.toLowerCase();
  if (!SHA256_HEX_64_RE.test(normA) || !SHA256_HEX_64_RE.test(normB)) {
    return false;
  }
  const bytesA = TEXT_ENCODER.encode(normA);
  const bytesB = TEXT_ENCODER.encode(normB);
  const nc = getNodeCryptoSync();
  if (nc) {
    const hashA = sha256Bytes(bytesA);
    const hashB = sha256Bytes(bytesB);
    const digestsMatch = nc.timingSafeEqual(hashA, hashB);
    return digestsMatch && nc.timingSafeEqual(bytesA, bytesB);
  }
  let diff = bytesA.byteLength ^ bytesB.byteLength;
  for (let i = 0; i < bytesA.byteLength; i++) {
    diff |= bytesA[i] ^ bytesB[i];
  }
  return diff === 0;
}

// ─── Strict Devnet-Only Guards (Reusing networkGuard.ts) ─────────────────────

const CONTROL_OR_INVISIBLE_RE =
  /[\u0000-\u001F\u007F-\u009F\u00AD\u034F\u061C\u115F\u1160\u17B4\u17B5\u180E\u200B-\u200F\u2028-\u202E\u2060-\u206F\u3164\uFE00-\uFE0F\uFEFF\uFFA0]|\uDB40[\uDC00-\uDC7F]/;
const LONE_SURROGATE_RE =
  /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/;
const NON_ASCII_RE = /[^\x00-\x7F]/;
const PRINTABLE_ASCII_NO_SPACE_RE = /^[\x21-\x7E]+$/;
const PERCENT_HEX_RE = /%[0-9a-fA-F]{2}/;
const PATH_TRAVERSAL_SEGMENT_RE = /(^|\/)\.\.(\/|$)/;

const EXPLICIT_DEVNET_HOST_RE = /(^|[.-])devnet([.-]|$)/i;
const DISALLOWED_CLUSTER_SEGMENT_RE =
  /(^|[/=?&_#.,:;+\s-])(mainnet|mainnet-beta|testnet|localnet)([/=?&_#.,:;+\s-]|$)/i;
const DISALLOWED_CLUSTER_COMPACT_RE = /(mainnet|mainnetbeta|testnet|localnet)/i;

function decodePercentStrict(value: string, maxPasses: number = 6): {
  decoded: string;
  exhausted: boolean;
} {
  let current = value;
  for (let i = 0; i < maxPasses; i++) {
    let next: string;
    try {
      next = decodeURIComponent(current);
    } catch {
      // Malformed percent encoding fails closed via exhausted flag when %XX remains
      return { decoded: current, exhausted: PERCENT_HEX_RE.test(current) };
    }
    if (next === current) {
      return { decoded: current, exhausted: false };
    }
    current = next;
  }
  return { decoded: current, exhausted: PERCENT_HEX_RE.test(current) };
}

/**
 * Strictly enforces Solana DEVNET ONLY cluster tag.
 * Reuses `assertDevnetCluster` from `networkGuard.ts` and additionally rejects
 * `localnet`, `testnet`, `mainnet`, `mainnet-beta`, blank strings, control/ZWSP,
 * non-ASCII/NFKC/homoglyph/exotic-whitespace characters, and non-string values.
 */
export function assertStrictDevnetCluster(
  rawCluster: unknown,
  options: { allowUndefinedDefault?: boolean } = {},
): DevnetOnlyCluster {
  if (rawCluster === undefined) {
    if (options.allowUndefinedDefault) {
      return 'devnet';
    }
    throw new DevnetGuardrailError(
      'Missing required Solana cluster tag. Leaderboard verification strictly requires cluster "devnet".',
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
    NON_ASCII_RE.test(rawCluster)
  ) {
    throw new DevnetGuardrailError(
      'Blocked cluster tag containing control, invisible Unicode, non-ASCII, or unpaired surrogate characters.',
      { allowedClusters: ['devnet'] },
    );
  }
  const trimmed = rawCluster.replace(/^ +| +$/g, '');
  if (trimmed.length === 0) {
    throw new DevnetGuardrailError(
      'Blocked empty cluster tag. Leaderboard verification strictly requires cluster "devnet".',
      { allowedClusters: ['devnet'] },
    );
  }
  const validated = assertDevnetCluster(trimmed);
  if (validated !== 'devnet') {
    throw new DevnetGuardrailError(
      `Blocked non-devnet cluster "${rawCluster}". Leaderboard verification is strictly Solana devnet ONLY.`,
      { requestedCluster: rawCluster, allowedClusters: ['devnet'] },
    );
  }
  return 'devnet';
}

/**
 * Strictly enforces Solana DEVNET ONLY HTTPS RPC URLs.
 * Reuses `validateDevnetRpcUrl` and `isLoopbackUrl` from `networkGuard.ts`,
 * then fails closed on loopback/localnet, testnet, non-ASCII/NFKC/ZWSP/homoglyph
 * URL tricks, deep multi-encoding, decoded `..` path traversal, and any remote URL
 * lacking an explicit devnet endpoint identifier.
 */
export function assertStrictDevnetRpcUrl(rawUrl: unknown): string {
  if (typeof rawUrl !== 'string') {
    throw new DevnetGuardrailError(
      `Blocked non-string RPC URL of type "${typeof rawUrl}". Strictly Solana devnet HTTPS RPC URLs only.`,
    );
  }
  if (
    CONTROL_OR_INVISIBLE_RE.test(rawUrl) ||
    LONE_SURROGATE_RE.test(rawUrl) ||
    NON_ASCII_RE.test(rawUrl)
  ) {
    throw new DevnetGuardrailError(
      'Blocked RPC URL containing control, invisible Unicode, non-ASCII/homoglyph, or unpaired surrogate characters.',
    );
  }
  const asciiTrimmed = rawUrl.replace(/^ +| +$/g, '');
  if (asciiTrimmed.length === 0 || !PRINTABLE_ASCII_NO_SPACE_RE.test(asciiTrimmed)) {
    throw new DevnetGuardrailError(
      'Blocked RPC URL containing whitespace or non-printable ASCII characters.',
    );
  }

  const validated = validateDevnetRpcUrl(asciiTrimmed, {
    requireHttpsForRemote: true,
    allowWebSocket: false,
  });

  if (isLoopbackUrl(validated)) {
    throw new DevnetGuardrailError(
      `Blocked loopback/localnet RPC URL "${validated}". Leaderboard verification is strictly Solana devnet ONLY.`,
      { rpcUrl: validated },
    );
  }

  const parsed = new URL(validated);
  if (parsed.protocol !== 'https:') {
    throw new DevnetGuardrailError(
      `Blocked non-HTTPS RPC URL protocol "${parsed.protocol}". Strictly Solana devnet HTTPS only.`,
      { protocol: parsed.protocol },
    );
  }

  const host = parsed.hostname.toLowerCase().replace(/\.+$/, '');
  if (
    host === 'localhost' ||
    host.endsWith('.localhost') ||
    host.endsWith('.local') ||
    host.endsWith('.internal')
  ) {
    throw new DevnetGuardrailError(
      `Blocked loopback/internal RPC host "${host}". Leaderboard verification is strictly Solana devnet ONLY.`,
      { host },
    );
  }

  const pathDecoded = decodePercentStrict(parsed.pathname);
  const targetDecoded = decodePercentStrict(`${parsed.pathname}${parsed.search}${parsed.hash}`);
  if (pathDecoded.exhausted || targetDecoded.exhausted) {
    throw new DevnetGuardrailError(
      `Blocked RPC URL "${parsed.origin}" with malformed or excessively nested percent-encoding.`,
      { origin: parsed.origin },
    );
  }

  const decodedPath = pathDecoded.decoded;
  const decodedTarget = targetDecoded.decoded;
  if (
    CONTROL_OR_INVISIBLE_RE.test(decodedTarget) ||
    LONE_SURROGATE_RE.test(decodedTarget) ||
    decodedTarget.includes('\\')
  ) {
    throw new DevnetGuardrailError(
      `Blocked RPC URL "${parsed.origin}" containing encoded control, invisible Unicode, or backslash characters.`,
      { origin: parsed.origin },
    );
  }
  if (PATH_TRAVERSAL_SEGMENT_RE.test(parsed.pathname) || PATH_TRAVERSAL_SEGMENT_RE.test(decodedPath)) {
    throw new DevnetGuardrailError(
      `Blocked RPC URL "${parsed.origin}" containing path traversal segments.`,
      { origin: parsed.origin },
    );
  }

  const normalizedHost = normalizeTextForPolicyScan(host);
  const normalizedTarget = normalizeTextForPolicyScan(decodedTarget);
  const compactHost = normalizedHost.replace(/[\s._:/?&=+#-]+/g, '');
  const compactTarget = normalizedTarget.replace(/[\s._:/?&=+#-]+/g, '');

  if (
    DISALLOWED_CLUSTER_SEGMENT_RE.test(host) ||
    DISALLOWED_CLUSTER_SEGMENT_RE.test(normalizedHost) ||
    DISALLOWED_CLUSTER_COMPACT_RE.test(compactHost) ||
    DISALLOWED_CLUSTER_SEGMENT_RE.test(decodedTarget) ||
    DISALLOWED_CLUSTER_SEGMENT_RE.test(normalizedTarget) ||
    DISALLOWED_CLUSTER_COMPACT_RE.test(compactTarget)
  ) {
    throw new DevnetGuardrailError(
      `Blocked non-devnet RPC URL "${parsed.origin}". Strictly Solana devnet ONLY.`,
      { origin: parsed.origin },
    );
  }

  const hasExplicitDevnetHost = EXPLICIT_DEVNET_HOST_RE.test(host);
  const isAnkrDevnet = host === 'rpc.ankr.com' && /^\/solana[_-]devnet(\/|$)/i.test(decodedPath);
  if (!hasExplicitDevnetHost && !isAnkrDevnet) {
    throw new DevnetGuardrailError(
      `Blocked non-devnet RPC URL "${parsed.origin}": hostname must explicitly target Solana devnet.`,
      { origin: parsed.origin },
    );
  }

  return validated;
}

// ─── Zero-Investment / Financial-Return Language Fail-Closed Guard ───────────

const INVISIBLE_STRIP_GLOBAL_RE =
  /[\u00AD\u034F\u061C\u115F\u1160\u17B4\u17B5\u180E\u200B-\u200F\u202A-\u202E\u2060-\u206F\u3164\uFE00-\uFE0F\uFEFF\uFFA0]|\uDB40[\uDC00-\uDC7F]/g;
const COMBINING_MARKS_GLOBAL_RE = /[\u0300-\u036f\u1AB0-\u1AFF\u1DC0-\u1DFF\u20D0-\u20FF\uFE20-\uFE2F]+/g;

const CONFUSABLE_HOMOGLYPH_MAP: ReadonlyMap<string, string> = new Map<string, string>([
  // Cyrillic Latin-confusables
  ['\u0410', 'A'], ['\u0430', 'a'],
  ['\u0412', 'B'],
  ['\u0415', 'E'], ['\u0435', 'e'],
  ['\u0406', 'I'], ['\u0456', 'i'],
  ['\u0407', 'I'], ['\u0457', 'i'],
  ['\u0408', 'J'], ['\u0458', 'j'],
  ['\u041A', 'K'], ['\u043A', 'k'],
  ['\u041C', 'M'],
  ['\u041D', 'H'],
  ['\u041E', 'O'], ['\u043E', 'o'],
  ['\u0420', 'P'], ['\u0440', 'p'],
  ['\u0421', 'C'], ['\u0441', 'c'],
  ['\u0422', 'T'],
  ['\u0423', 'Y'], ['\u0443', 'y'],
  ['\u0425', 'X'], ['\u0445', 'x'],
  ['\u0405', 'S'], ['\u0455', 's'],
  ['\u04CF', 'l'], ['\u04C0', 'I'],
  ['\u04AE', 'Y'], ['\u04AF', 'y'],
  ['\u04BB', 'h'],
  ['\u0474', 'V'], ['\u0475', 'v'],
  ['\u0501', 'd'],
  ['\u051B', 'q'], ['\u051D', 'w'],
  // Greek Latin-confusables
  ['\u0391', 'A'], ['\u03B1', 'a'],
  ['\u0392', 'B'],
  ['\u0395', 'E'], ['\u03B5', 'e'],
  ['\u0396', 'Z'],
  ['\u0397', 'H'],
  ['\u0399', 'I'], ['\u03B9', 'i'],
  ['\u039A', 'K'], ['\u03BA', 'k'],
  ['\u039C', 'M'],
  ['\u039D', 'N'], ['\u03BD', 'v'],
  ['\u039F', 'O'], ['\u03BF', 'o'],
  ['\u03A1', 'P'], ['\u03C1', 'p'],
  ['\u03A4', 'T'], ['\u03C4', 't'],
  ['\u03A5', 'Y'], ['\u03C5', 'u'],
  ['\u03A7', 'X'], ['\u03C7', 'x'],
  // Latin extended / stroked / barred lookalikes not decomposed by NFD/NFKC
  ['\u0131', 'i'],
  ['\u0130', 'I'],
  ['\u00D8', 'O'], ['\u00F8', 'o'],
  ['\u0110', 'D'], ['\u0111', 'd'],
  ['\u0141', 'L'], ['\u0142', 'l'],
  ['\u00DF', 'ss'],
]);

const CONFUSABLE_HOMOGLYPH_RE = new RegExp(
  `[${Array.from(CONFUSABLE_HOMOGLYPH_MAP.keys()).join('')}]`,
  'g',
);

const FINANCIAL_RETURN_RULES: ReadonlyArray<{ readonly id: string; readonly rx: RegExp }> =
  Object.freeze([
    { id: 'roi', rx: /\b(?:roi|r[._\s-]+o[._\s-]+i)\b/i },
    { id: 'apy_apr', rx: /\b(?:apy|apr|a[._\s-]+p[._\s-]+[yr]|annual\s+percentage\s+(?:yield|rate))\b/i },
    { id: 'yield', rx: /\b(?:yield|yields|yielding|yielded|yield[\s_-]*farm(?:ing|er|s)?)\b/i },
    {
      id: 'guaranteed_return',
      rx: /\b(?:guaranteed\s+(?:returns?|profits?|gains?|payouts?|income|yields?|earnings?)|risk[\s_-]*free\s+(?:returns?|profits?|gains?|income|yields?)|financial\s+returns?|high\s+returns?|\d+x\s+(?:returns?|gains?|profits?))\b/i,
    },
    {
      id: 'passive_income',
      rx: /\b(?:passive\s+(?:income|earnings?|revenue|returns?))\b/i,
    },
    {
      id: 'invest',
      rx: /\b(?:invest|invests|invested|investing|investor|investors|investment|investments|return\s+on\s+investment|inversi[oó]n(?:es)?|invertir|inversor(?:es)?)\b/i,
    },
    {
      id: 'dividend',
      rx: /\b(?:dividends?|dividendos?)\b/i,
    },
    {
      id: 'profit',
      rx: /\b(?:profits?|profitable|profitability|profit[\s_-]*shar(?:e|es|ing)|profitshar(?:e|es|ing)|revenue[\s_-]*shar(?:e|es|ing)|revenueshar(?:e|es|ing)|rev[\s_-]*share|revshare|equity[\s_-]*share|reparto\s+de\s+(?:beneficios|ingresos|ganancias))\b/i,
    },
    {
      id: 'staking',
      rx: /\b(?:staking|restaking|re[\s_-]*staking|liquid[\s_-]*staking|auto[\s_-]*staking|stake[\s_-]*to[\s_-]*earn|stake\s+(?:tokens?|coins?|sol|funds?|crypto|for\s+(?:rewards?|yield|apy|apr|profit|returns?)))\b/i,
    },
    {
      id: 'buy_token',
      rx: /\b(?:buy(?:ing)?\s+(?:our\s+|the\s+|your\s+)?(?:tokens?|coins?|sol|\$[a-z0-9]+)|purchase\s+(?:tokens?|coins?)|token[\s_-]*purchase|comprar\s+(?:tokens?|monedas?))\b/i,
    },
    {
      id: 'financial_advice',
      rx: /\b(?:financial\s+(?:advice|advisor|adviser)|investment\s+advice|trading\s+advice|asesoramiento\s+financiero|consejo\s+financiero)\b/i,
    },
    {
      id: 'token_sale_and_payouts',
      rx: /\b(?:token[\s_-]*sale|tokensale|pre[\s_-]*sale|ico|ido|ieo|capital\s+gains?|real[\s_-]*money\s+(?:payouts?|prizes?|rewards?|earnings?)|earn\s+real\s+money|cash[\s_-]*out\s+(?:profits?|earnings?|rewards?|money)|rendimientos?\s+(?:garantizados?|financieros?|pasivos?)|ingresos?\s+pasivos?|retornos?\s+(?:garantizados?|financieros?)|venta\s+de\s+tokens?|preventa)\b/i,
    },
  ]);

/**
 * Normalizes untrusted text to defeat Unicode evasion attacks before policy scanning:
 *  1. Strips zero-width spaces, soft hyphens, variation selectors, bidi overrides, and tag chars.
 *  2. Applies NFKC normalization (folds fullwidth ASCII, ligatures, math alphanumerics).
 *  3. Strips Unicode combining diacritical marks via NFD decomposition BEFORE homoglyph
 *     folding so accented Cyrillic (`ё`) and Greek (`ί`, `ό`) fold cleanly to ASCII.
 *  4. Folds Cyrillic / Greek / stroked-Latin confusable homoglyphs via a prototype-free Map.
 *  5. Runs a final combining-mark strip and normalizes whitespace and control characters.
 */
export function normalizeTextForPolicyScan(raw: string): string {
  const strippedInvisible = raw.replace(INVISIBLE_STRIP_GLOBAL_RE, '');
  const nfkc = strippedInvisible.normalize('NFKC');
  const deaccented = nfkc.normalize('NFD').replace(COMBINING_MARKS_GLOBAL_RE, '');
  const folded = deaccented.replace(
    CONFUSABLE_HOMOGLYPH_RE,
    (ch) => CONFUSABLE_HOMOGLYPH_MAP.get(ch) ?? ch,
  );
  const finalClean = folded.normalize('NFD').replace(COMBINING_MARKS_GLOBAL_RE, '');
  return finalClean
    .replace(/[\u0000-\u001F\u007F-\u009F]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

/**
 * Scans a string for disallowed investment / financial-return language after full
 * Unicode/ZWSP/diacritic/homoglyph normalization. Fails closed unconditionally.
 */
export function scanFinancialReturnLanguage(text: string): FinancialLanguageScanResult {
  if (typeof text !== 'string') {
    throw new LeaderboardVerifierError('INVALID_INPUT', 'Policy scan input must be a string.');
  }
  const normalizedText = normalizeTextForPolicyScan(text);
  // Also evaluate punctuation-spaced, camelCase/digit-split, and spelled-out forms
  // (`profit_share`, `profitShare`, `highROI`, `200APY`, `R O I`, `Y.I.E.L.D`, `P-R-O-F-I-T`).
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

  const matched: string[] = [];
  for (const rule of FINANCIAL_RETURN_RULES) {
    if (
      rule.rx.test(normalizedText) ||
      rule.rx.test(spacedPunctuation) ||
      rule.rx.test(camelAndDigitSplit) ||
      rule.rx.test(collapsedSpelledOut)
    ) {
      matched.push(rule.id);
    }
  }
  return Object.freeze({
    clean: matched.length === 0,
    matchedRules: Object.freeze(matched),
    normalizedText,
  });
}

/**
 * Recursively enforces zero investment / financial-return language across a string or
 * canonical metadata structure (checking both object keys and string values),
 * with cycle protection and prototype-pollution key rejection.
 */
export function assertNoFinancialReturnLanguage(
  value: unknown,
  fieldPath: string = 'metadata',
  visited: Set<object> = new Set(),
  depth: number = 0,
): void {
  if (depth > MAX_METADATA_DEPTH + 4) {
    throw new LeaderboardVerifierError(
      'INVALID_INPUT',
      `Policy scan nesting depth exceeded at ${fieldPath}.`,
      { field: fieldPath },
    );
  }
  if (typeof value === 'string') {
    const scan = scanFinancialReturnLanguage(value);
    if (!scan.clean) {
      throw new LeaderboardVerifierError(
        'FINANCIAL_LANGUAGE_VIOLATION',
        `Rejected disallowed investment / financial-return language in ${fieldPath} (${scan.matchedRules.join(', ')}).`,
        { field: fieldPath, matchedRules: scan.matchedRules },
      );
    }
    return;
  }
  if (Array.isArray(value)) {
    if (visited.has(value)) {
      throw new LeaderboardVerifierError('INVALID_INPUT', `Circular reference in ${fieldPath}.`, {
        field: fieldPath,
      });
    }
    visited.add(value);
    try {
      for (let i = 0; i < value.length; i++) {
        assertNoFinancialReturnLanguage(value[i], `${fieldPath}[${i}]`, visited, depth + 1);
      }
    } finally {
      visited.delete(value);
    }
    return;
  }
  if (value !== null && typeof value === 'object') {
    if (visited.has(value)) {
      throw new LeaderboardVerifierError('INVALID_INPUT', `Circular reference in ${fieldPath}.`, {
        field: fieldPath,
      });
    }
    const ownKeys = assertNoForbiddenKeys(value, fieldPath);
    const rec = value as Record<string, unknown>;
    visited.add(value);
    try {
      for (const key of ownKeys) {
        assertNoFinancialReturnLanguage(key, `${fieldPath}.${key}(key)`, visited, depth + 1);
        assertNoFinancialReturnLanguage(rec[key], `${fieldPath}.${key}`, visited, depth + 1);
      }
    } finally {
      visited.delete(value);
    }
  }
}

// ─── UTF-8 Codepoint Ordering & Strict Canonicalization ──────────────────────

const FORBIDDEN_OBJECT_KEYS = new Set(['__proto__', 'constructor', 'prototype']);
const IDENTIFIER_RE = /^[A-Za-z0-9][A-Za-z0-9._:@/-]{0,127}$/;
const NONCE_RE = /^[A-Za-z0-9._:-]{1,128}$/;

/**
 * Deterministic UTF-8 codepoint lexicographical comparator (never locale-dependent).
 * For well-formed Unicode strings (no lone surrogates), Unicode scalar value order is
 * mathematically identical to UTF-8 byte order.
 */
export function compareUtf8Codepoints(a: string, b: string): number {
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    const cpA = a.codePointAt(i)!;
    const cpB = b.codePointAt(j)!;
    if (cpA !== cpB) {
      return cpA < cpB ? -1 : 1;
    }
    i += cpA > 0xffff ? 2 : 1;
    j += cpB > 0xffff ? 2 : 1;
  }
  if (a.length === b.length) return 0;
  return a.length < b.length ? -1 : 1;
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
    throw new LeaderboardVerifierError(
      'INVALID_INPUT',
      `Symbol keys are not permitted in ${fieldPath}.`,
      { field: fieldPath },
    );
  }
  const ownKeys = Object.getOwnPropertyNames(obj);
  for (const key of ownKeys) {
    if (FORBIDDEN_OBJECT_KEYS.has(key)) {
      throw new LeaderboardVerifierError(
        'PROTOTYPE_POLLUTION_KEY',
        `Rejected forbidden prototype-pollution key "${key}" in ${fieldPath}.`,
        { field: fieldPath, key },
      );
    }
  }
  return ownKeys;
}

function assertSafeInteger(
  value: unknown,
  field: string,
  min: number,
  max: number = Number.MAX_SAFE_INTEGER,
): number {
  if (typeof value !== 'number' || !Number.isFinite(value) || !Number.isSafeInteger(value)) {
    throw new LeaderboardVerifierError(
      'INVALID_NUMBER',
      `${field} must be a finite safe integer.`,
      { field, receivedType: typeof value },
    );
  }
  const normalized = Object.is(value, -0) ? 0 : value;
  if (normalized < min || normalized > max) {
    throw new LeaderboardVerifierError(
      'INVALID_NUMBER',
      `${field} (${normalized}) out of allowed range [${min}, ${max}].`,
      { field, value: normalized, min, max },
    );
  }
  return normalized;
}

function assertCleanIdentifier(value: unknown, field: string): string {
  if (typeof value !== 'string') {
    throw new LeaderboardVerifierError('INVALID_INPUT', `${field} must be a non-empty string.`, {
      field,
    });
  }
  if (LONE_SURROGATE_RE.test(value)) {
    throw new LeaderboardVerifierError(
      'INVALID_INPUT',
      `${field} contains unpaired UTF-16 surrogate.`,
      { field },
    );
  }
  if (FORBIDDEN_OBJECT_KEYS.has(value)) {
    throw new LeaderboardVerifierError(
      'PROTOTYPE_POLLUTION_KEY',
      `${field} cannot use reserved prototype key "${value}".`,
      { field, key: value },
    );
  }
  // Scan financial language BEFORE rejecting ZWSP so obfuscated financial terms report policy violation.
  assertNoFinancialReturnLanguage(value, field);
  if (CONTROL_OR_INVISIBLE_RE.test(value)) {
    throw new LeaderboardVerifierError(
      'INVALID_INPUT',
      `${field} must not contain control or invisible Unicode characters.`,
      { field },
    );
  }
  if (
    value.length === 0 ||
    value.length > MAX_IDENTIFIER_LENGTH ||
    value.trim() !== value ||
    !IDENTIFIER_RE.test(value)
  ) {
    throw new LeaderboardVerifierError(
      'INVALID_INPUT',
      `${field} must be 1-${MAX_IDENTIFIER_LENGTH} ASCII identifier chars without leading/trailing whitespace.`,
      { field },
    );
  }
  return value;
}

function assertCleanNonce(value: unknown): string {
  if (typeof value !== 'string') {
    throw new LeaderboardVerifierError('INVALID_NONCE', 'nonce must be a non-empty ASCII string.');
  }
  if (FORBIDDEN_OBJECT_KEYS.has(value)) {
    throw new LeaderboardVerifierError(
      'PROTOTYPE_POLLUTION_KEY',
      `nonce cannot use reserved prototype key "${value}".`,
      { key: value },
    );
  }
  if (
    CONTROL_OR_INVISIBLE_RE.test(value) ||
    LONE_SURROGATE_RE.test(value) ||
    value.trim() !== value ||
    !NONCE_RE.test(value)
  ) {
    throw new LeaderboardVerifierError(
      'INVALID_NONCE',
      'nonce must be 1-128 ASCII characters matching [A-Za-z0-9._:-].',
    );
  }
  return value;
}

function assertCleanTitle(value: unknown): string {
  if (typeof value !== 'string') {
    throw new LeaderboardVerifierError('INVALID_INPUT', 'title must be a non-empty string.', {
      field: 'title',
    });
  }
  if (LONE_SURROGATE_RE.test(value)) {
    throw new LeaderboardVerifierError(
      'INVALID_INPUT',
      'title contains unpaired UTF-16 surrogate.',
      { field: 'title' },
    );
  }
  // Check zero-investment / financial-return language FIRST (handles ZWSP / Unicode evasion).
  assertNoFinancialReturnLanguage(value, 'title');
  if (CONTROL_OR_INVISIBLE_RE.test(value)) {
    throw new LeaderboardVerifierError(
      'INVALID_INPUT',
      'title must not contain control or invisible Unicode characters.',
      { field: 'title' },
    );
  }
  const trimmed = value.trim();
  if (trimmed.length === 0 || trimmed.length > MAX_TITLE_LENGTH || trimmed !== value) {
    throw new LeaderboardVerifierError(
      'INVALID_INPUT',
      `title must be a trimmed non-empty string (<= ${MAX_TITLE_LENGTH} chars).`,
      { field: 'title' },
    );
  }
  return value;
}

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
  if (state.nodes > MAX_METADATA_NODES) {
    throw new LeaderboardVerifierError(
      'INVALID_INPUT',
      `metadata exceeds maximum allowed node count (${MAX_METADATA_NODES}).`,
      { field: fieldPath },
    );
  }
  if (depth > MAX_METADATA_DEPTH) {
    throw new LeaderboardVerifierError(
      'INVALID_INPUT',
      `metadata nesting depth exceeds maximum (${MAX_METADATA_DEPTH}).`,
      { field: fieldPath },
    );
  }
  if (value === null || typeof value === 'boolean') {
    return value;
  }
  if (typeof value === 'bigint') {
    throw new LeaderboardVerifierError(
      'INVALID_NUMBER',
      'Canonical JSON serialization only permits finite safe integers (BigInt values are not permitted).',
    );
  }
  if (typeof value === 'number') {
    if (!Number.isFinite(value) || !Number.isSafeInteger(value)) {
      throw new LeaderboardVerifierError(
        'INVALID_NUMBER',
        `${fieldPath} must be a finite safe integer (NaN, Infinity, floats, and unsafe integers are rejected).`,
        { field: fieldPath },
      );
    }
    return Object.is(value, -0) ? 0 : value;
  }
  if (typeof value === 'string') {
    if (LONE_SURROGATE_RE.test(value)) {
      throw new LeaderboardVerifierError(
        'INVALID_INPUT',
        `${fieldPath} contains unpaired UTF-16 surrogate.`,
        { field: fieldPath },
      );
    }
    assertNoFinancialReturnLanguage(value, fieldPath);
    if (CONTROL_OR_INVISIBLE_RE.test(value)) {
      throw new LeaderboardVerifierError(
        'INVALID_INPUT',
        `${fieldPath} must not contain control or invisible Unicode characters.`,
        { field: fieldPath },
      );
    }
    if (value.length > MAX_METADATA_STRING_LENGTH) {
      throw new LeaderboardVerifierError(
        'INVALID_INPUT',
        `${fieldPath} exceeds maximum length (${MAX_METADATA_STRING_LENGTH}).`,
        { field: fieldPath },
      );
    }
    return value;
  }
  if (Array.isArray(value)) {
    if (state.ancestors.has(value)) {
      throw new LeaderboardVerifierError('INVALID_INPUT', `Circular reference in ${fieldPath}.`, {
        field: fieldPath,
      });
    }
    if (value.length > MAX_METADATA_ARRAY_LENGTH) {
      throw new LeaderboardVerifierError(
        'INVALID_INPUT',
        `${fieldPath} array exceeds maximum length (${MAX_METADATA_ARRAY_LENGTH}).`,
        { field: fieldPath },
      );
    }
    if (Object.getOwnPropertySymbols(value).length > 0) {
      throw new LeaderboardVerifierError(
        'INVALID_INPUT',
        `Symbol keys are not permitted on array at ${fieldPath}.`,
        { field: fieldPath },
      );
    }
    // Reject own polluted keys or non-index properties attached onto array instances
    for (const key of Object.getOwnPropertyNames(value)) {
      if (FORBIDDEN_OBJECT_KEYS.has(key)) {
        throw new LeaderboardVerifierError(
          'PROTOTYPE_POLLUTION_KEY',
          `Rejected forbidden prototype-pollution key "${key}" on array at ${fieldPath}.`,
          { field: fieldPath, key },
        );
      }
      if (key !== 'length') {
        const idx = Number(key);
        if (!Number.isInteger(idx) || idx < 0 || idx >= value.length || String(idx) !== key) {
          throw new LeaderboardVerifierError(
            'INVALID_INPUT',
            `Unexpected non-index own property "${key}" on array at ${fieldPath}.`,
            { field: fieldPath, key },
          );
        }
      }
    }
    state.ancestors.add(value);
    try {
      const out: CanonicalJsonValue[] = [];
      for (let i = 0; i < value.length; i++) {
        if (!Object.prototype.hasOwnProperty.call(value, i)) {
          throw new LeaderboardVerifierError(
            'INVALID_INPUT',
            `Sparse array hole at ${fieldPath}[${i}] is not permitted.`,
            { field: `${fieldPath}[${i}]` },
          );
        }
        out.push(sanitizeMetadataValue(value[i], `${fieldPath}[${i}]`, depth + 1, state));
      }
      return Object.freeze(out);
    } finally {
      state.ancestors.delete(value);
    }
  }
  if (isPlainObject(value)) {
    if (state.ancestors.has(value)) {
      throw new LeaderboardVerifierError('INVALID_INPUT', `Circular reference in ${fieldPath}.`, {
        field: fieldPath,
      });
    }
    const ownKeys = assertNoForbiddenKeys(value, fieldPath);
    if (ownKeys.length > MAX_METADATA_KEYS) {
      throw new LeaderboardVerifierError(
        'INVALID_INPUT',
        `${fieldPath} exceeds maximum key count (${MAX_METADATA_KEYS}).`,
        { field: fieldPath },
      );
    }
    const sortedKeys = [...ownKeys].sort(compareUtf8Codepoints);
    state.ancestors.add(value);
    try {
      const out: Record<string, CanonicalJsonValue> = Object.create(null);
      for (const k of sortedKeys) {
        if (LONE_SURROGATE_RE.test(k)) {
          throw new LeaderboardVerifierError(
            'INVALID_INPUT',
            `metadata key in ${fieldPath} contains unpaired UTF-16 surrogate.`,
            { field: fieldPath },
          );
        }
        assertNoFinancialReturnLanguage(k, `${fieldPath}.${k}(key)`);
        if (CONTROL_OR_INVISIBLE_RE.test(k)) {
          throw new LeaderboardVerifierError(
            'INVALID_INPUT',
            `metadata key in ${fieldPath} must not contain control or invisible Unicode characters.`,
            { field: fieldPath },
          );
        }
        const desc = Object.getOwnPropertyDescriptor(value, k);
        if (!desc || !desc.enumerable) {
          throw new LeaderboardVerifierError(
            'INVALID_INPUT',
            `Non-enumerable own key "${k}" is not permitted in ${fieldPath}.`,
            { field: fieldPath, key: k },
          );
        }
        const rawVal = value[k];
        if (rawVal === undefined) {
          throw new LeaderboardVerifierError(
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
  throw new LeaderboardVerifierError(
    'INVALID_INPUT',
    `Unsupported value type "${typeof value}" in ${fieldPath}.`,
    { field: fieldPath },
  );
}

function sanitizeMetadataObject(
  rawMetadata: unknown,
): Readonly<Record<string, CanonicalJsonValue>> | undefined {
  if (rawMetadata === undefined) return undefined;
  if (!isPlainObject(rawMetadata)) {
    throw new LeaderboardVerifierError(
      'INVALID_INPUT',
      'metadata must be a plain JSON object when provided.',
      { field: 'metadata' },
    );
  }
  const state: SanitizeState = { nodes: 0, ancestors: new Set() };
  return sanitizeMetadataValue(rawMetadata, 'metadata', 0, state) as Readonly<
    Record<string, CanonicalJsonValue>
  >;
}

/**
 * Serializes an already-validated canonical value into deterministic sorted-key JSON
 * using UTF-8 codepoint key order.
 */
function serializeCanonicalJson(value: CanonicalJsonValue): string {
  if (value === null) return 'null';
  if (typeof value === 'boolean') return value ? 'true' : 'false';
  if (typeof value === 'bigint') {
    throw new LeaderboardVerifierError(
      'INVALID_NUMBER',
      'Canonical JSON serialization only permits finite safe integers (BigInt values are not permitted).',
    );
  }
  if (typeof value === 'number') {
    if (!Number.isFinite(value) || !Number.isSafeInteger(value)) {
      throw new LeaderboardVerifierError(
        'INVALID_NUMBER',
        'Canonical JSON serialization only permits finite safe integers.',
      );
    }
    return JSON.stringify(Object.is(value, -0) ? 0 : value);
  }
  if (typeof value === 'string') return JSON.stringify(value);
  if (Array.isArray(value)) {
    return `[${value.map((item) => serializeCanonicalJson(item)).join(',')}]`;
  }
  const rec = value as Record<string, CanonicalJsonValue>;
  const keys = Object.keys(rec).sort(compareUtf8Codepoints);
  const parts: string[] = [];
  for (const k of keys) {
    const v = rec[k];
    if (v === undefined) continue;
    parts.push(`${JSON.stringify(k)}:${serializeCanonicalJson(v)}`);
  }
  return `{${parts.join(',')}}`;
}

const ALLOWED_PAYLOAD_KEYS = new Set([
  'version',
  'domain',
  'cluster',
  'rpcUrl',
  'seasonId',
  'playerId',
  'achievementId',
  'title',
  'score',
  'achievedAtMs',
  'nonce',
  'replayRoot',
  'metadata',
]);

const ALLOWED_RECEIPT_KEYS = new Set([
  ...ALLOWED_PAYLOAD_KEYS,
  'digestAlgorithm',
  'receiptDigest',
  'authScheme',
  'authTag',
]);

/**
 * Single-read validation and normalization of an achievement-proof payload.
 * Fails closed on prototype pollution, unknown unauthenticated keys, non-devnet
 * clusters/RPCs, financial-return language, unsafe integers, NaN/Infinity,
 * malformed timestamps, and invalid fields.
 */
export function normalizeAchievementPayload(
  rawInput: unknown,
  options: {
    allowDefaultCluster?: boolean;
    requireVersionAndDomain?: boolean;
    allowReceiptEnvelopeKeys?: boolean;
  } = {},
): CanonicalAchievementPayload {
  if (!isPlainObject(rawInput)) {
    throw new LeaderboardVerifierError(
      'INVALID_INPUT',
      'Achievement proof payload must be a plain object.',
    );
  }

  // Reject prototype-pollution keys (enumerable or non-enumerable) on top-level input.
  const ownKeys = assertNoForbiddenKeys(rawInput, 'payload');
  const allowedKeys = options.allowReceiptEnvelopeKeys
    ? ALLOWED_RECEIPT_KEYS
    : ALLOWED_PAYLOAD_KEYS;
  for (const key of ownKeys) {
    if (!allowedKeys.has(key)) {
      throw new LeaderboardVerifierError(
        'INVALID_INPUT',
        `Unexpected unauthenticated top-level field "${key}" in achievement payload.`,
        { field: key },
      );
    }
  }

  // Single-read snapshot of all known fields (defeats getter / Proxy TOCTOU attacks).
  const readOwn = (key: string): unknown =>
    Object.prototype.hasOwnProperty.call(rawInput, key) ? rawInput[key] : undefined;

  const rawVersion = readOwn('version');
  const rawDomain = readOwn('domain');
  const rawCluster = readOwn('cluster');
  const rawRpcUrl = readOwn('rpcUrl');
  const rawSeasonId = readOwn('seasonId');
  const rawPlayerId = readOwn('playerId');
  const rawAchievementId = readOwn('achievementId');
  const rawTitle = readOwn('title');
  const rawScore = readOwn('score');
  const rawAchievedAtMs = readOwn('achievedAtMs');
  const rawNonce = readOwn('nonce');
  const rawReplayRoot = readOwn('replayRoot');
  const rawMetadata = readOwn('metadata');

  if (options.requireVersionAndDomain) {
    if (rawVersion !== LEADERBOARD_VERIFIER_VERSION) {
      throw new LeaderboardVerifierError(
        'INVALID_INPUT',
        `Unsupported achievement receipt version: expected ${LEADERBOARD_VERIFIER_VERSION}.`,
      );
    }
    if (rawDomain !== ACHIEVEMENT_RECEIPT_DOMAIN) {
      throw new LeaderboardVerifierError(
        'INVALID_INPUT',
        `Unsupported achievement receipt domain: expected "${ACHIEVEMENT_RECEIPT_DOMAIN}".`,
      );
    }
  } else {
    if (rawVersion !== undefined && rawVersion !== LEADERBOARD_VERIFIER_VERSION) {
      throw new LeaderboardVerifierError(
        'INVALID_INPUT',
        `Unsupported achievement payload version: expected ${LEADERBOARD_VERIFIER_VERSION}.`,
      );
    }
    if (rawDomain !== undefined && rawDomain !== ACHIEVEMENT_RECEIPT_DOMAIN) {
      throw new LeaderboardVerifierError(
        'INVALID_INPUT',
        `Unsupported achievement payload domain: expected "${ACHIEVEMENT_RECEIPT_DOMAIN}".`,
      );
    }
  }

  const cluster = assertStrictDevnetCluster(rawCluster, {
    allowUndefinedDefault: options.allowDefaultCluster === true,
  });
  const rpcUrl = rawRpcUrl !== undefined ? assertStrictDevnetRpcUrl(rawRpcUrl) : undefined;
  const seasonId = assertCleanIdentifier(rawSeasonId, 'seasonId');
  const playerId = assertCleanIdentifier(rawPlayerId, 'playerId');
  const achievementId = assertCleanIdentifier(rawAchievementId, 'achievementId');
  const title = assertCleanTitle(rawTitle);
  const score = assertSafeInteger(rawScore, 'score', 0, Number.MAX_SAFE_INTEGER);
  const achievedAtMs = assertSafeInteger(rawAchievedAtMs, 'achievedAtMs', 1, Number.MAX_SAFE_INTEGER);
  const nonce = assertCleanNonce(rawNonce);

  let replayRoot: string | undefined;
  if (rawReplayRoot !== undefined) {
    if (!isValidReplayRoot(rawReplayRoot)) {
      throw new LeaderboardVerifierError(
        'INVALID_DIGEST',
        'replayRoot must be a 64-character hexadecimal SHA-256 digest when provided.',
        { field: 'replayRoot' },
      );
    }
    replayRoot = rawReplayRoot.toLowerCase();
  }

  const metadata = sanitizeMetadataObject(rawMetadata);

  const normalized: CanonicalAchievementPayload = Object.freeze({
    version: LEADERBOARD_VERIFIER_VERSION,
    domain: ACHIEVEMENT_RECEIPT_DOMAIN,
    cluster,
    ...(rpcUrl !== undefined ? { rpcUrl } : {}),
    seasonId,
    playerId,
    achievementId,
    title,
    score,
    achievedAtMs,
    nonce,
    ...(replayRoot !== undefined ? { replayRoot } : {}),
    ...(metadata !== undefined ? { metadata } : {}),
  });

  return normalized;
}

/**
 * Canonicalizes an achievement-proof payload into a deterministic sorted-key JSON string.
 */
export function canonicalizeAchievementPayload(
  input: AchievementProofInput | CanonicalAchievementPayload | AchievementReceipt,
): string {
  const normalized = normalizeAchievementPayload(input, {
    allowDefaultCluster: true,
    allowReceiptEnvelopeKeys: true,
  });
  return serializeCanonicalJson(normalized as unknown as CanonicalJsonValue);
}

/**
 * Computes the domain-separated SHA-256 hex digest of an achievement-proof payload.
 */
export function computeAchievementReceiptDigest(
  input: AchievementProofInput | CanonicalAchievementPayload | AchievementReceipt,
): string {
  const canonical = canonicalizeAchievementPayload(input);
  return sha256HexSync(`${ACHIEVEMENT_RECEIPT_DOMAIN}\n${canonical}`);
}

/**
 * Computes the domain-separated HMAC-SHA256 hex authentication tag over an
 * achievement-proof payload and its SHA-256 digest.
 */
export function computeAchievementReceiptHmac(
  input: AchievementProofInput | CanonicalAchievementPayload | AchievementReceipt,
  hmacSecret: string | Uint8Array,
): string {
  const canonical = canonicalizeAchievementPayload(input);
  const receiptDigest = sha256HexSync(`${ACHIEVEMENT_RECEIPT_DOMAIN}\n${canonical}`);
  return hmacSha256HexNode(
    `${ACHIEVEMENT_HMAC_DOMAIN}\n${receiptDigest}\n${canonical}`,
    hmacSecret,
  );
}

/**
 * Creates an immutable, deterministic Solana Devnet achievement receipt with a
 * domain-separated SHA-256 digest and optional HMAC-SHA256 authentication tag.
 */
export function createAchievementReceipt(
  input: AchievementProofInput,
  options: CreateAchievementReceiptOptions = {},
): AchievementReceipt {
  const normalized = normalizeAchievementPayload(input, { allowDefaultCluster: true });
  const canonical = serializeCanonicalJson(normalized as unknown as CanonicalJsonValue);
  const receiptDigest = sha256HexSync(`${ACHIEVEMENT_RECEIPT_DOMAIN}\n${canonical}`);

  if (options.hmacSecret !== undefined) {
    const authTag = hmacSha256HexNode(
      `${ACHIEVEMENT_HMAC_DOMAIN}\n${receiptDigest}\n${canonical}`,
      options.hmacSecret,
    );
    return Object.freeze({
      ...normalized,
      digestAlgorithm: 'SHA-256' as const,
      receiptDigest,
      authScheme: 'hmac-sha256' as const,
      authTag,
    });
  }

  return Object.freeze({
    ...normalized,
    digestAlgorithm: 'SHA-256' as const,
    receiptDigest,
  });
}

// ─── Bounded Anti-Replay Nonce Store with Watermark Tombstone ────────────────

interface NonceHeapEntry {
  readonly nonce: string;
  readonly achievedAtMs: number;
  readonly seq: number;
}

function compareHeapEntries(a: NonceHeapEntry, b: NonceHeapEntry): number {
  if (a.achievedAtMs !== b.achievedAtMs) {
    return a.achievedAtMs < b.achievedAtMs ? -1 : 1;
  }
  return a.seq < b.seq ? -1 : a.seq > b.seq ? 1 : 0;
}

/**
 * Bounded-capacity anti-replay nonce store (`maxNonces`) with:
 *  - O(1) duplicate active nonce rejection (`nonce_replay`).
 *  - Deterministic min-timestamp + FIFO (min-heap) eviction in O(log maxNonces).
 *  - Monotonic `evictedWatermarkMs` tombstone tracking so EVERY evicted nonce
 *    (and any stale timestamp <= evictedWatermarkMs) is permanently rejected fail-closed
 *    with `nonce_stale_tombstone`.
 *  - Fail-closed capacity protection if the store is full of timestamps >= incoming timestamp
 *    so eviction can never break the zero-replay watermark invariant.
 */
export class BoundedAntiReplayNonceStore {
  public readonly maxNonces: number;
  private readonly active: Map<string, number>;
  private readonly heap: NonceHeapEntry[];
  private evictedWatermarkMs: number;
  private evictionCount: number;
  private totalAccepted: number;
  private nextSeq: number;
  private newestActiveTimestampMs: number | null;

  constructor(options: BoundedNonceStoreOptions = {}) {
    const rawMax = options.maxNonces ?? DEFAULT_MAX_NONCES;
    this.maxNonces = assertSafeInteger(rawMax, 'maxNonces', 1, HARD_MAX_NONCES);

    const rawWatermark = options.initialWatermarkMs ?? 0;
    this.evictedWatermarkMs = assertSafeInteger(
      rawWatermark,
      'initialWatermarkMs',
      0,
      Number.MAX_SAFE_INTEGER,
    );

    this.active = new Map();
    this.heap = [];
    this.evictionCount = 0;
    this.totalAccepted = 0;
    this.nextSeq = 1;
    this.newestActiveTimestampMs = null;
  }

  private heapPush(entry: NonceHeapEntry): void {
    this.heap.push(entry);
    let idx = this.heap.length - 1;
    while (idx > 0) {
      const parent = (idx - 1) >> 1;
      if (compareHeapEntries(this.heap[idx], this.heap[parent]) >= 0) break;
      const tmp = this.heap[parent];
      this.heap[parent] = this.heap[idx];
      this.heap[idx] = tmp;
      idx = parent;
    }
  }

  private heapPop(): NonceHeapEntry | undefined {
    if (this.heap.length === 0) return undefined;
    const min = this.heap[0];
    const last = this.heap.pop()!;
    if (this.heap.length > 0) {
      this.heap[0] = last;
      let idx = 0;
      const len = this.heap.length;
      while (true) {
        const left = idx * 2 + 1;
        const right = left + 1;
        let smallest = idx;
        if (left < len && compareHeapEntries(this.heap[left], this.heap[smallest]) < 0) {
          smallest = left;
        }
        if (right < len && compareHeapEntries(this.heap[right], this.heap[smallest]) < 0) {
          smallest = right;
        }
        if (smallest === idx) break;
        const tmp = this.heap[idx];
        this.heap[idx] = this.heap[smallest];
        this.heap[smallest] = tmp;
        idx = smallest;
      }
    }
    return min;
  }

  public has(nonce: string): boolean {
    return typeof nonce === 'string' && this.active.has(nonce);
  }

  public getEvictedWatermarkMs(): number {
    return this.evictedWatermarkMs;
  }

  public getStats(): NonceStoreStats {
    return Object.freeze({
      activeCount: this.active.size,
      maxNonces: this.maxNonces,
      evictedWatermarkMs: this.evictedWatermarkMs,
      evictionCount: this.evictionCount,
      totalAccepted: this.totalAccepted,
      oldestActiveTimestampMs: this.heap.length > 0 ? this.heap[0].achievedAtMs : null,
      newestActiveTimestampMs: this.newestActiveTimestampMs,
    });
  }

  /**
   * Non-mutating anti-replay check. Performs identical validation, duplicate, tombstone,
   * and capacity checks as `consume()` without modifying state.
   */
  public peek(nonce: unknown, achievedAtMs: unknown): NonceStoreDecision {
    let validNonce: string;
    try {
      validNonce = assertCleanNonce(nonce);
    } catch (err) {
      return Object.freeze({
        accepted: false,
        reason: 'invalid_nonce',
        error: err instanceof Error ? err.message : String(err),
        evictedWatermarkMs: this.evictedWatermarkMs,
        activeCount: this.active.size,
        evictionCount: this.evictionCount,
      });
    }

    if (
      typeof achievedAtMs !== 'number' ||
      !Number.isFinite(achievedAtMs) ||
      !Number.isSafeInteger(achievedAtMs) ||
      achievedAtMs <= 0
    ) {
      return Object.freeze({
        accepted: false,
        reason: 'invalid_timestamp',
        error: 'achievedAtMs must be a positive finite safe integer.',
        evictedWatermarkMs: this.evictedWatermarkMs,
        activeCount: this.active.size,
        evictionCount: this.evictionCount,
      });
    }

    if (this.active.has(validNonce)) {
      return Object.freeze({
        accepted: false,
        reason: 'nonce_replay',
        error: `Rejected duplicate active nonce "${validNonce}".`,
        evictedWatermarkMs: this.evictedWatermarkMs,
        activeCount: this.active.size,
        evictionCount: this.evictionCount,
      });
    }

    if (this.evictedWatermarkMs > 0 && achievedAtMs <= this.evictedWatermarkMs) {
      return Object.freeze({
        accepted: false,
        reason: 'nonce_stale_tombstone',
        error: `Rejected stale timestamp ${achievedAtMs} <= evicted watermark tombstone ${this.evictedWatermarkMs}.`,
        evictedWatermarkMs: this.evictedWatermarkMs,
        activeCount: this.active.size,
        evictionCount: this.evictionCount,
      });
    }

    if (this.active.size >= this.maxNonces) {
      const victim = this.heap[0];
      if (!victim || achievedAtMs <= victim.achievedAtMs) {
        return Object.freeze({
          accepted: false,
          reason: 'nonce_capacity_exceeded',
          error: `Nonce store at capacity (${this.maxNonces}) and incoming timestamp ${achievedAtMs} does not advance past oldest active timestamp ${victim?.achievedAtMs ?? 'n/a'}.`,
          evictedWatermarkMs: this.evictedWatermarkMs,
          activeCount: this.active.size,
          evictionCount: this.evictionCount,
        });
      }
      return Object.freeze({
        accepted: true,
        reason: 'accepted',
        evictedNonce: victim.nonce,
        evictedTimestampMs: victim.achievedAtMs,
        evictedWatermarkMs: Math.max(this.evictedWatermarkMs, victim.achievedAtMs),
        activeCount: this.active.size,
        evictionCount: this.evictionCount + 1,
      });
    }

    return Object.freeze({
      accepted: true,
      reason: 'accepted',
      evictedWatermarkMs: this.evictedWatermarkMs,
      activeCount: this.active.size + 1,
      evictionCount: this.evictionCount,
    });
  }

  /**
   * Validates and records `(nonce, achievedAtMs)`. Evicts the oldest-timestamp active
   * nonce (FIFO tie-break) when at capacity and advances `evictedWatermarkMs`.
   */
  public consume(nonce: unknown, achievedAtMs: unknown): NonceStoreDecision {
    const dryRun = this.peek(nonce, achievedAtMs);
    if (!dryRun.accepted) {
      return dryRun;
    }

    const validNonce = nonce as string;
    const ts = achievedAtMs as number;
    let evictedNonce: string | undefined;
    let evictedTimestampMs: number | undefined;

    if (this.active.size >= this.maxNonces) {
      const victim = this.heapPop()!;
      this.active.delete(victim.nonce);
      this.evictedWatermarkMs = Math.max(this.evictedWatermarkMs, victim.achievedAtMs);
      this.evictionCount += 1;
      evictedNonce = victim.nonce;
      evictedTimestampMs = victim.achievedAtMs;
    }

    this.active.set(validNonce, ts);
    this.heapPush({ nonce: validNonce, achievedAtMs: ts, seq: this.nextSeq++ });
    this.totalAccepted += 1;
    if (this.newestActiveTimestampMs === null || ts > this.newestActiveTimestampMs) {
      this.newestActiveTimestampMs = ts;
    }

    return Object.freeze({
      accepted: true,
      reason: 'accepted',
      ...(evictedNonce !== undefined ? { evictedNonce } : {}),
      ...(evictedTimestampMs !== undefined ? { evictedTimestampMs } : {}),
      evictedWatermarkMs: this.evictedWatermarkMs,
      activeCount: this.active.size,
      evictionCount: this.evictionCount,
    });
  }

  public clear(resetWatermark: boolean = false): void {
    this.active.clear();
    this.heap.length = 0;
    this.newestActiveTimestampMs = null;
    if (resetWatermark) {
      this.evictedWatermarkMs = 0;
      this.evictionCount = 0;
      this.totalAccepted = 0;
      this.nextSeq = 1;
    }
  }
}

export const AntiReplayNonceStore = BoundedAntiReplayNonceStore;

// ─── Receipt Verification ────────────────────────────────────────────────────

function validateVerifierConfigOptions(options: VerifyReceiptOptions | ReplayLeaderboardOptions): {
  cluster: DevnetOnlyCluster;
  rpcUrl?: string;
  nowMs?: number;
  maxFutureDriftMs: number;
  maxPastAgeMs?: number;
  expectedSeasonId?: string;
  hmacSecret?: string | Uint8Array;
  requireHmac: boolean;
} {
  if (options !== undefined && !isPlainObject(options)) {
    throw new LeaderboardVerifierError('INVALID_CONFIG', 'Verifier options must be a plain object.');
  }
  const opts: VerifyReceiptOptions | ReplayLeaderboardOptions = options ?? {};
  assertNoForbiddenKeys(opts, 'options');

  const cluster = assertStrictDevnetCluster(opts.cluster, { allowUndefinedDefault: true });
  const rpcUrl = opts.rpcUrl !== undefined ? assertStrictDevnetRpcUrl(opts.rpcUrl) : undefined;

  let nowMs: number | undefined;
  if (opts.nowMs !== undefined) {
    nowMs = assertSafeInteger(opts.nowMs, 'nowMs', 1, Number.MAX_SAFE_INTEGER);
  }

  const maxFutureDriftMs = assertSafeInteger(
    opts.maxFutureDriftMs ?? DEFAULT_MAX_CLOCK_DRIFT_MS,
    'maxFutureDriftMs',
    0,
    HARD_MAX_CLOCK_DRIFT_MS,
  );

  let maxPastAgeMs: number | undefined;
  if (opts.maxPastAgeMs !== undefined) {
    maxPastAgeMs = assertSafeInteger(
      opts.maxPastAgeMs,
      'maxPastAgeMs',
      0,
      Number.MAX_SAFE_INTEGER,
    );
  }

  let expectedSeasonId: string | undefined;
  if (opts.expectedSeasonId !== undefined) {
    expectedSeasonId = assertCleanIdentifier(opts.expectedSeasonId, 'expectedSeasonId');
  }

  if (opts.hmacSecret !== undefined) {
    normalizeHmacSecret(opts.hmacSecret);
  }

  return {
    cluster,
    rpcUrl,
    nowMs,
    maxFutureDriftMs,
    maxPastAgeMs,
    expectedSeasonId,
    hmacSecret: opts.hmacSecret,
    requireHmac: opts.requireHmac === true,
  };
}

function mapErrorToVerificationReason(err: unknown): {
  reason: Exclude<ReceiptVerificationReason, 'verified'>;
  error: string;
} {
  if (err instanceof DevnetGuardrailError) {
    const msg = err.message;
    if (/rpc|url|protocol|loopback|hostname|origin/i.test(msg)) {
      return { reason: 'disallowed_rpc_url', error: msg };
    }
    return { reason: 'disallowed_cluster', error: msg };
  }
  if (err instanceof LeaderboardVerifierError) {
    switch (err.code) {
      case 'PROTOTYPE_POLLUTION_KEY':
        return { reason: 'prototype_pollution_key', error: err.message };
      case 'FINANCIAL_LANGUAGE_VIOLATION':
        return { reason: 'financial_language_violation', error: err.message };
      case 'INVALID_NUMBER':
        return {
          reason: err.details.field === 'achievedAtMs' ? 'invalid_timestamp' : 'invalid_number',
          error: err.message,
        };
      case 'INVALID_TIMESTAMP':
        return { reason: 'invalid_timestamp', error: err.message };
      case 'INVALID_NONCE':
        return { reason: 'invalid_nonce', error: err.message };
      case 'INVALID_DIGEST':
        return {
          reason:
            err.details.field === 'replayRoot' ? 'invalid_replay_root' : 'invalid_digest_format',
          error: err.message,
        };
      case 'INVALID_HMAC':
        return { reason: 'invalid_hmac_format', error: err.message };
      default:
        return { reason: 'invalid_shape', error: err.message };
    }
  }
  return {
    reason: 'invalid_shape',
    error: err instanceof Error ? err.message : String(err),
  };
}

function failedReceiptResult(
  reason: Exclude<ReceiptVerificationReason, 'verified'>,
  error: string,
  partial: Partial<ReceiptVerificationResult> = {},
): ReceiptVerificationResult {
  return Object.freeze({
    valid: false,
    reason,
    error,
    computedDigest: null,
    expectedDigest: null,
    hmacVerified: false,
    payload: null,
    ...partial,
  });
}

/**
 * Verifies a Devnet achievement receipt fail-closed without throwing on malformed receipts.
 * (Misconfigured verifier `options` — e.g. non-devnet cluster/RPC — still throw immediately.)
 *
 * All stateless policy, schema, clock-drift, SHA-256 digest, and HMAC checks execute
 * BEFORE mutating `nonceStore` so forged receipts cannot poison anti-replay state.
 */
export function verifyAchievementReceipt(
  receipt: unknown,
  options: VerifyReceiptOptions = {},
): ReceiptVerificationResult {
  const cfg = validateVerifierConfigOptions(options);

  if (!isPlainObject(receipt)) {
    return failedReceiptResult('invalid_shape', 'Achievement receipt must be a plain object.');
  }

  // Snapshot receipt-envelope fields once to prevent TOCTOU getters.
  let rawDigestAlgorithm: unknown;
  let rawReceiptDigest: unknown;
  let rawAuthScheme: unknown;
  let rawAuthTag: unknown;
  let payload: CanonicalAchievementPayload;

  try {
    assertNoForbiddenKeys(receipt, 'receipt');
    const readOwn = (key: string): unknown =>
      Object.prototype.hasOwnProperty.call(receipt, key) ? receipt[key] : undefined;

    rawDigestAlgorithm = readOwn('digestAlgorithm');
    rawReceiptDigest = readOwn('receiptDigest');
    rawAuthScheme = readOwn('authScheme');
    rawAuthTag = readOwn('authTag');

    payload = normalizeAchievementPayload(receipt, {
      allowDefaultCluster: false,
      requireVersionAndDomain: true,
      allowReceiptEnvelopeKeys: true,
    });
  } catch (err) {
    const mapped = mapErrorToVerificationReason(err);
    return failedReceiptResult(mapped.reason, mapped.error);
  }

  if (cfg.expectedSeasonId !== undefined && payload.seasonId !== cfg.expectedSeasonId) {
    return failedReceiptResult(
      'season_mismatch',
      `Receipt seasonId "${payload.seasonId}" does not match expected season "${cfg.expectedSeasonId}".`,
      { payload },
    );
  }

  // Clock-drift boundary enforcement (when evaluation clock `nowMs` is supplied)
  if (cfg.nowMs !== undefined) {
    if (
      cfg.maxFutureDriftMs > Number.MAX_SAFE_INTEGER - cfg.nowMs ||
      payload.achievedAtMs > cfg.nowMs + cfg.maxFutureDriftMs
    ) {
      return failedReceiptResult(
        'clock_drift_future',
        `Receipt timestamp ${payload.achievedAtMs} exceeds future clock-drift boundary (${cfg.nowMs} + ${cfg.maxFutureDriftMs}).`,
        { payload },
      );
    }
    if (cfg.maxPastAgeMs !== undefined) {
      const minAllowedMs = Math.max(0, cfg.nowMs - cfg.maxPastAgeMs);
      if (payload.achievedAtMs < minAllowedMs) {
        return failedReceiptResult(
          'clock_drift_expired',
          `Receipt timestamp ${payload.achievedAtMs} precedes maxPastAgeMs boundary (${minAllowedMs}).`,
          { payload },
        );
      }
    }
  }

  if (rawDigestAlgorithm !== 'SHA-256') {
    return failedReceiptResult(
      'invalid_digest_format',
      'Receipt digestAlgorithm must be "SHA-256".',
      { payload },
    );
  }

  if (typeof rawReceiptDigest !== 'string' || !SHA256_HEX_64_RE.test(rawReceiptDigest)) {
    return failedReceiptResult(
      'invalid_digest_format',
      'receiptDigest must be a 64-character hexadecimal SHA-256 digest.',
      { payload },
    );
  }

  const normalizedExpectedDigest = rawReceiptDigest.toLowerCase();
  const canonical = serializeCanonicalJson(payload as unknown as CanonicalJsonValue);
  const computedDigest = sha256HexSync(`${ACHIEVEMENT_RECEIPT_DOMAIN}\n${canonical}`);

  if (!timingSafeEqualHex(computedDigest, normalizedExpectedDigest)) {
    return failedReceiptResult(
      'digest_mismatch',
      'Receipt SHA-256 digest mismatch — payload has been tampered with.',
      {
        computedDigest,
        expectedDigest: normalizedExpectedDigest,
        payload,
      },
    );
  }

  // Domain-separated HMAC-SHA256 verification (anti-downgrade: never silently ignore present authTag)
  const hasAuthFields = rawAuthScheme !== undefined || rawAuthTag !== undefined;
  let hmacVerified = false;

  if (cfg.requireHmac || cfg.hmacSecret !== undefined || hasAuthFields) {
    if (cfg.hmacSecret === undefined) {
      return failedReceiptResult(
        'hmac_secret_required',
        'Receipt carries HMAC authentication or requireHmac is enabled, but no hmacSecret was configured.',
        {
          computedDigest,
          expectedDigest: normalizedExpectedDigest,
          payload,
        },
      );
    }
    if (rawAuthScheme !== 'hmac-sha256') {
      return failedReceiptResult(
        'invalid_hmac_format',
        'Receipt authScheme must be "hmac-sha256".',
        {
          computedDigest,
          expectedDigest: normalizedExpectedDigest,
          payload,
        },
      );
    }
    if (typeof rawAuthTag !== 'string' || !SHA256_HEX_64_RE.test(rawAuthTag)) {
      return failedReceiptResult(
        'invalid_hmac_format',
        'Receipt authTag must be a 64-character hexadecimal HMAC-SHA256 tag.',
        {
          computedDigest,
          expectedDigest: normalizedExpectedDigest,
          payload,
        },
      );
    }
    const expectedTag = hmacSha256HexNode(
      `${ACHIEVEMENT_HMAC_DOMAIN}\n${computedDigest}\n${canonical}`,
      cfg.hmacSecret,
    );
    if (!timingSafeEqualHex(expectedTag, rawAuthTag.toLowerCase())) {
      return failedReceiptResult(
        'hmac_mismatch',
        'Receipt HMAC-SHA256 authentication tag verification failed.',
        {
          computedDigest,
          expectedDigest: normalizedExpectedDigest,
          payload,
        },
      );
    }
    hmacVerified = true;
  }

  // Anti-replay nonce check (ONLY after all cryptographic & policy checks succeed)
  if (options.nonceStore !== undefined) {
    const decision = options.nonceStore.consume(payload.nonce, payload.achievedAtMs);
    if (!decision.accepted) {
      return failedReceiptResult(
        decision.reason as Exclude<ReceiptVerificationReason, 'verified'>,
        decision.error ?? `Nonce rejected (${decision.reason}).`,
        {
          computedDigest,
          expectedDigest: normalizedExpectedDigest,
          hmacVerified,
          payload,
        },
      );
    }
  }

  return Object.freeze({
    valid: true,
    reason: 'verified',
    computedDigest,
    expectedDigest: normalizedExpectedDigest,
    hmacVerified,
    payload,
  });
}

// ─── Deterministic Leaderboard Replay, Tie-Breaking & Merkle Snapshot ────────

/**
 * Deterministic total-order comparator for leaderboard entries:
 *   1. score DESC
 *   2. verifiedCount DESC
 *   3. earliestAchievedAtMs ASC
 *   4. playerId lexicographical ASC (UTF-8 codepoint order, never locale-dependent)
 */
export function compareLeaderboardEntries(
  a: Pick<LeaderboardEntry, 'score' | 'verifiedCount' | 'earliestAchievedAtMs' | 'playerId'>,
  b: Pick<LeaderboardEntry, 'score' | 'verifiedCount' | 'earliestAchievedAtMs' | 'playerId'>,
): number {
  if (a.score !== b.score) {
    return a.score > b.score ? -1 : 1;
  }
  if (a.verifiedCount !== b.verifiedCount) {
    return a.verifiedCount > b.verifiedCount ? -1 : 1;
  }
  if (a.earliestAchievedAtMs !== b.earliestAchievedAtMs) {
    return a.earliestAchievedAtMs < b.earliestAchievedAtMs ? -1 : 1;
  }
  return compareUtf8Codepoints(a.playerId, b.playerId);
}

/**
 * Computes a domain-separated SHA-256 Merkle root over an ordered array of canonical
 * leaf strings. Uses distinct leaf/node domain prefixes and odd-node promotion (no
 * duplicate-last-leaf malleability).
 */
export function computeMerkleRoot(leaves: readonly string[]): string {
  if (leaves.length === 0) {
    return sha256HexSync(`${LEADERBOARD_MERKLE_LEAF_DOMAIN}:empty`);
  }
  let level: string[] = leaves.map((leaf) =>
    sha256HexSync(`${LEADERBOARD_MERKLE_LEAF_DOMAIN}\n${leaf}`),
  );
  while (level.length > 1) {
    const next: string[] = [];
    for (let i = 0; i < level.length; i += 2) {
      if (i + 1 < level.length) {
        next.push(
          sha256HexSync(`${LEADERBOARD_MERKLE_NODE_DOMAIN}\n${level[i]}:${level[i + 1]}`),
        );
      } else {
        // Odd node promotion avoids CVE-2012-2459 trailing-leaf duplication malleability.
        next.push(level[i]);
      }
    }
    level = next;
  }
  return level[0];
}

function serializeLeaderboardEntryForLeaf(entry: LeaderboardEntry): string {
  return serializeCanonicalJson({
    achievementIds: entry.achievementIds,
    earliestAchievedAtMs: entry.earliestAchievedAtMs,
    latestAchievedAtMs: entry.latestAchievedAtMs,
    playerId: entry.playerId,
    rank: entry.rank,
    score: entry.score,
    verifiedCount: entry.verifiedCount,
  });
}

function computeSnapshotDigestFromParts(parts: {
  cluster: DevnetOnlyCluster;
  seasonId: string | null;
  seasonIds: readonly string[];
  acceptedCount: number;
  entries: readonly LeaderboardEntry[];
  merkleRoot: string;
  receiptsMerkleRoot: string;
}): string {
  const canonical = serializeCanonicalJson({
    acceptedCount: parts.acceptedCount,
    cluster: parts.cluster,
    domain: LEADERBOARD_SNAPSHOT_DOMAIN,
    entries: parts.entries.map((e) => ({
      achievementIds: e.achievementIds,
      earliestAchievedAtMs: e.earliestAchievedAtMs,
      latestAchievedAtMs: e.latestAchievedAtMs,
      playerId: e.playerId,
      rank: e.rank,
      score: e.score,
      verifiedCount: e.verifiedCount,
    })),
    entryCount: parts.entries.length,
    merkleRoot: parts.merkleRoot,
    receiptsMerkleRoot: parts.receiptsMerkleRoot,
    seasonId: parts.seasonId,
    seasonIds: parts.seasonIds,
    version: LEADERBOARD_VERIFIER_VERSION,
  });
  return sha256HexSync(`${LEADERBOARD_SNAPSHOT_DOMAIN}\n${canonical}`);
}

interface PlayerAccumulator {
  playerId: string;
  score: number;
  verifiedCount: number;
  earliestAchievedAtMs: number;
  latestAchievedAtMs: number;
  achievementIds: Set<string>;
}

/**
 * Replays an ordered or unordered batch of Devnet achievement receipts into a canonical
 * leaderboard snapshot with deterministic tie-breaking, anti-replay enforcement,
 * domain-separated Merkle roots, and a deterministic SHA-256 snapshot digest.
 *
 * Shuffling the input receipt array produces identical leaderboard rankings, Merkle roots,
 * and `snapshotDigest`.
 */
export function replayLeaderboard(
  receipts: readonly unknown[],
  options: ReplayLeaderboardOptions = {},
): LeaderboardSnapshot {
  const cfg = validateVerifierConfigOptions(options);
  if (!Array.isArray(receipts)) {
    throw new LeaderboardVerifierError('INVALID_INPUT', 'receipts must be an array.');
  }

  const nonceStore =
    options.nonceStore ??
    new BoundedAntiReplayNonceStore({
      maxNonces: options.maxNonces,
      initialWatermarkMs: options.initialWatermarkMs,
    });
  const uniqueAchievementPerPlayer = options.uniqueAchievementPerPlayer === true;
  const failFast = options.failFast === true;

  const rejected: RejectedReceiptRecord[] = [];
  interface VerifiedCandidate {
    readonly index: number;
    readonly digest: string;
    readonly payload: CanonicalAchievementPayload;
  }
  const candidates: VerifiedCandidate[] = [];

  // Phase 1: Stateless cryptographic, schema, devnet-only, financial-language, & clock checks.
  for (let i = 0; i < receipts.length; i++) {
    const raw = receipts[i];
    const check = verifyAchievementReceipt(raw, {
      cluster: cfg.cluster,
      rpcUrl: cfg.rpcUrl,
      hmacSecret: cfg.hmacSecret,
      requireHmac: cfg.requireHmac,
      nowMs: cfg.nowMs,
      maxFutureDriftMs: cfg.maxFutureDriftMs,
      maxPastAgeMs: cfg.maxPastAgeMs,
      expectedSeasonId: cfg.expectedSeasonId,
    });

    if (!check.valid || !check.payload || !check.computedDigest) {
      const rec: RejectedReceiptRecord = Object.freeze({
        index: i,
        nonce: check.payload?.nonce ?? null,
        playerId: check.payload?.playerId ?? null,
        reason: check.reason,
        error: check.error ?? `Receipt verification failed (${check.reason}).`,
      });
      if (failFast) {
        if (check.reason === 'disallowed_cluster' || check.reason === 'disallowed_rpc_url') {
          throw new DevnetGuardrailError(rec.error, { index: i, reason: check.reason });
        }
        throw new LeaderboardVerifierError(
          check.reason === 'financial_language_violation'
            ? 'FINANCIAL_LANGUAGE_VIOLATION'
            : check.reason === 'prototype_pollution_key'
            ? 'PROTOTYPE_POLLUTION_KEY'
            : 'RECEIPT_VERIFICATION_FAILED',
          rec.error,
          { index: i, reason: check.reason },
        );
      }
      rejected.push(rec);
      continue;
    }

    candidates.push({
      index: i,
      digest: check.computedDigest,
      payload: check.payload,
    });
  }

  // Phase 2: Canonicalize processing order so shuffled input batches produce identical
  // anti-replay eviction trajectories, accepted sets, rankings, and snapshot digests.
  candidates.sort((a, b) => {
    if (a.payload.achievedAtMs !== b.payload.achievedAtMs) {
      return a.payload.achievedAtMs < b.payload.achievedAtMs ? -1 : 1;
    }
    const digestCmp = compareUtf8Codepoints(a.digest, b.digest);
    if (digestCmp !== 0) return digestCmp;
    return compareUtf8Codepoints(a.payload.nonce, b.payload.nonce);
  });

  // Phase 3: Stateful anti-replay consumption & deterministic score aggregation.
  const byPlayer = new Map<string, PlayerAccumulator>();
  const acceptedDigests: string[] = [];
  const seasons = new Set<string>();

  for (const item of candidates) {
    const { payload, digest, index } = item;

    // Check uniqueAchievementPerPlayer BEFORE consuming nonce if configured
    const existing = byPlayer.get(payload.playerId);
    if (uniqueAchievementPerPlayer && existing && existing.achievementIds.has(payload.achievementId)) {
      const rec: RejectedReceiptRecord = Object.freeze({
        index,
        nonce: payload.nonce,
        playerId: payload.playerId,
        reason: 'duplicate_achievement',
        error: `Player "${payload.playerId}" already earned achievement "${payload.achievementId}".`,
      });
      if (failFast) {
        throw new LeaderboardVerifierError('RECEIPT_VERIFICATION_FAILED', rec.error, {
          index,
          reason: rec.reason,
        });
      }
      rejected.push(rec);
      continue;
    }

    // Safe-integer overflow guard BEFORE consuming nonce
    if (existing && payload.score > Number.MAX_SAFE_INTEGER - existing.score) {
      const rec: RejectedReceiptRecord = Object.freeze({
        index,
        nonce: payload.nonce,
        playerId: payload.playerId,
        reason: 'score_overflow',
        error: `Player "${payload.playerId}" score addition would exceed Number.MAX_SAFE_INTEGER.`,
      });
      if (failFast) {
        throw new LeaderboardVerifierError('SCORE_OVERFLOW', rec.error, {
          index,
          playerId: payload.playerId,
        });
      }
      rejected.push(rec);
      continue;
    }

    const nonceDecision = nonceStore.consume(payload.nonce, payload.achievedAtMs);
    if (!nonceDecision.accepted) {
      const rec: RejectedReceiptRecord = Object.freeze({
        index,
        nonce: payload.nonce,
        playerId: payload.playerId,
        reason: nonceDecision.reason as ReceiptVerificationReason,
        error: nonceDecision.error ?? `Nonce rejected (${nonceDecision.reason}).`,
      });
      if (failFast) {
        throw new LeaderboardVerifierError('RECEIPT_VERIFICATION_FAILED', rec.error, {
          index,
          reason: rec.reason,
        });
      }
      rejected.push(rec);
      continue;
    }

    acceptedDigests.push(digest);
    seasons.add(payload.seasonId);

    if (!existing) {
      byPlayer.set(payload.playerId, {
        playerId: payload.playerId,
        score: payload.score,
        verifiedCount: 1,
        earliestAchievedAtMs: payload.achievedAtMs,
        latestAchievedAtMs: payload.achievedAtMs,
        achievementIds: new Set([payload.achievementId]),
      });
    } else {
      existing.score += payload.score;
      existing.verifiedCount += 1;
      if (payload.achievedAtMs < existing.earliestAchievedAtMs) {
        existing.earliestAchievedAtMs = payload.achievedAtMs;
      }
      if (payload.achievedAtMs > existing.latestAchievedAtMs) {
        existing.latestAchievedAtMs = payload.achievedAtMs;
      }
      existing.achievementIds.add(payload.achievementId);
    }
  }

  // Phase 4: Deterministic total-order sorting & Merkle/SHA-256 snapshot digest
  const unsortedEntries: Omit<LeaderboardEntry, 'rank'>[] = [];
  for (const acc of byPlayer.values()) {
    unsortedEntries.push({
      playerId: acc.playerId,
      score: acc.score,
      verifiedCount: acc.verifiedCount,
      earliestAchievedAtMs: acc.earliestAchievedAtMs,
      latestAchievedAtMs: acc.latestAchievedAtMs,
      achievementIds: Object.freeze([...acc.achievementIds].sort(compareUtf8Codepoints)),
    });
  }

  unsortedEntries.sort(compareLeaderboardEntries);

  const entries: LeaderboardEntry[] = unsortedEntries.map((entry, idx) =>
    Object.freeze({
      rank: idx + 1,
      ...entry,
    }),
  );

  const sortedAcceptedDigests = Object.freeze([...acceptedDigests].sort(compareUtf8Codepoints));
  const sortedSeasonIds = Object.freeze([...seasons].sort(compareUtf8Codepoints));
  const seasonId =
    cfg.expectedSeasonId ?? (sortedSeasonIds.length === 1 ? sortedSeasonIds[0] : null);

  const entryLeaves = entries.map(serializeLeaderboardEntryForLeaf);
  const merkleRoot = computeMerkleRoot(entryLeaves);
  const receiptsMerkleRoot = computeMerkleRoot(sortedAcceptedDigests);
  const snapshotDigest = computeSnapshotDigestFromParts({
    cluster: 'devnet',
    seasonId,
    seasonIds: sortedSeasonIds,
    acceptedCount: sortedAcceptedDigests.length,
    entries,
    merkleRoot,
    receiptsMerkleRoot,
  });

  const stats = nonceStore.getStats();

  return Object.freeze({
    version: LEADERBOARD_VERIFIER_VERSION,
    domain: LEADERBOARD_SNAPSHOT_DOMAIN,
    cluster: 'devnet' as const,
    seasonId,
    seasonIds: sortedSeasonIds,
    valid: rejected.length === 0,
    entries: Object.freeze(entries),
    acceptedCount: sortedAcceptedDigests.length,
    rejectedCount: rejected.length,
    rejectedReceipts: Object.freeze(rejected),
    acceptedReceiptDigests: sortedAcceptedDigests,
    merkleRoot,
    receiptsMerkleRoot,
    snapshotDigest,
    nonceWatermarkMs: stats.evictedWatermarkMs,
    activeNonceCount: stats.activeCount,
    evictionCount: stats.evictionCount,
  });
}

/**
 * Replays a batch of receipts independently and verifies a claimed `LeaderboardSnapshot`
 * using constant-time SHA-256 Merkle root and snapshot digest comparisons.
 */
export function verifyLeaderboardSnapshot(
  snapshot: unknown,
  receipts: readonly unknown[],
  options: ReplayLeaderboardOptions = {},
): SnapshotVerificationResult {
  if (!isPlainObject(snapshot)) {
    return Object.freeze({
      valid: false,
      reason: 'invalid_snapshot',
      error: 'Snapshot must be a plain object.',
      computedSnapshotDigest: null,
      expectedSnapshotDigest: null,
    });
  }

  try {
    assertNoForbiddenKeys(snapshot, 'snapshot');
  } catch (err) {
    return Object.freeze({
      valid: false,
      reason: 'invalid_snapshot',
      error: err instanceof Error ? err.message : String(err),
      computedSnapshotDigest: null,
      expectedSnapshotDigest: null,
    });
  }

  try {
    assertStrictDevnetCluster(snapshot.cluster, { allowUndefinedDefault: false });
  } catch (err) {
    return Object.freeze({
      valid: false,
      reason: 'disallowed_cluster',
      error: err instanceof Error ? err.message : String(err),
      computedSnapshotDigest: null,
      expectedSnapshotDigest: null,
    });
  }

  if (
    snapshot.version !== LEADERBOARD_VERIFIER_VERSION ||
    snapshot.domain !== LEADERBOARD_SNAPSHOT_DOMAIN ||
    typeof snapshot.merkleRoot !== 'string' ||
    typeof snapshot.receiptsMerkleRoot !== 'string' ||
    typeof snapshot.snapshotDigest !== 'string' ||
    !SHA256_HEX_64_RE.test(snapshot.merkleRoot) ||
    !SHA256_HEX_64_RE.test(snapshot.receiptsMerkleRoot) ||
    !SHA256_HEX_64_RE.test(snapshot.snapshotDigest)
  ) {
    return Object.freeze({
      valid: false,
      reason: 'invalid_snapshot',
      error: 'Snapshot is missing required version, domain, or valid 64-char hex SHA-256 roots.',
      computedSnapshotDigest: null,
      expectedSnapshotDigest:
        typeof snapshot.snapshotDigest === 'string' ? snapshot.snapshotDigest : null,
    });
  }

  const replayed = replayLeaderboard(receipts, {
    ...options,
    nonceStore: undefined,
    maxNonces: options.nonceStore?.maxNonces ?? options.maxNonces,
    failFast: false,
  });

  if (!timingSafeEqualHex(replayed.merkleRoot, snapshot.merkleRoot)) {
    return Object.freeze({
      valid: false,
      reason: 'merkle_root_mismatch',
      error: 'Replayed leaderboard Merkle root does not match claimed snapshot merkleRoot.',
      computedSnapshotDigest: replayed.snapshotDigest,
      expectedSnapshotDigest: snapshot.snapshotDigest.toLowerCase(),
    });
  }

  if (!timingSafeEqualHex(replayed.receiptsMerkleRoot, snapshot.receiptsMerkleRoot)) {
    return Object.freeze({
      valid: false,
      reason: 'receipts_merkle_root_mismatch',
      error: 'Replayed receipts Merkle root does not match claimed snapshot receiptsMerkleRoot.',
      computedSnapshotDigest: replayed.snapshotDigest,
      expectedSnapshotDigest: snapshot.snapshotDigest.toLowerCase(),
    });
  }

  if (!timingSafeEqualHex(replayed.snapshotDigest, snapshot.snapshotDigest)) {
    return Object.freeze({
      valid: false,
      reason: 'snapshot_digest_mismatch',
      error: 'Replayed snapshot digest does not match claimed snapshotDigest.',
      computedSnapshotDigest: replayed.snapshotDigest,
      expectedSnapshotDigest: snapshot.snapshotDigest.toLowerCase(),
    });
  }

  return Object.freeze({
    valid: true,
    reason: 'verified',
    computedSnapshotDigest: replayed.snapshotDigest,
    expectedSnapshotDigest: snapshot.snapshotDigest.toLowerCase(),
  });
}

// ─── Stateful Devnet Leaderboard Verifier Facade ─────────────────────────────

export interface DevnetLeaderboardVerifierConfig {
  readonly cluster?: string;
  readonly rpcUrl?: string;
  readonly hmacSecret?: string | Uint8Array;
  readonly requireHmac?: boolean;
  readonly maxNonces?: number;
  readonly initialWatermarkMs?: number;
  readonly maxFutureDriftMs?: number;
  readonly maxPastAgeMs?: number;
  readonly expectedSeasonId?: string;
  readonly uniqueAchievementPerPlayer?: boolean;
}

/**
 * Stateful Solana Devnet achievement-proof & leaderboard replay verifier encapsulating
 * strict devnet-only config, optional HMAC secret, clock-drift boundaries, and a bounded
 * anti-replay nonce store with watermark tombstones.
 */
export class DevnetLeaderboardVerifier {
  public readonly cluster: DevnetOnlyCluster;
  public readonly rpcUrl?: string;
  public readonly requireHmac: boolean;
  public readonly maxFutureDriftMs: number;
  public readonly maxPastAgeMs?: number;
  public readonly expectedSeasonId?: string;
  public readonly uniqueAchievementPerPlayer: boolean;
  public readonly nonceStore: BoundedAntiReplayNonceStore;
  private readonly hmacSecret?: string | Uint8Array;

  constructor(config: DevnetLeaderboardVerifierConfig = {}) {
    const validated = validateVerifierConfigOptions(config);
    this.cluster = validated.cluster;
    this.rpcUrl = validated.rpcUrl;
    this.hmacSecret = validated.hmacSecret;
    this.requireHmac = validated.requireHmac;
    this.maxFutureDriftMs = validated.maxFutureDriftMs;
    this.maxPastAgeMs = validated.maxPastAgeMs;
    this.expectedSeasonId = validated.expectedSeasonId;
    this.uniqueAchievementPerPlayer = config.uniqueAchievementPerPlayer === true;
    this.nonceStore = new BoundedAntiReplayNonceStore({
      maxNonces: config.maxNonces,
      initialWatermarkMs: config.initialWatermarkMs,
    });
  }

  public createReceipt(input: AchievementProofInput): AchievementReceipt {
    return createAchievementReceipt(
      {
        ...input,
        cluster: input.cluster ?? this.cluster,
        ...(input.rpcUrl === undefined && this.rpcUrl !== undefined ? { rpcUrl: this.rpcUrl } : {}),
      },
      { hmacSecret: this.hmacSecret },
    );
  }

  public verifyReceipt(
    receipt: unknown,
    overrides: { nowMs?: number; consumeNonce?: boolean } = {},
  ): ReceiptVerificationResult {
    return verifyAchievementReceipt(receipt, {
      cluster: this.cluster,
      rpcUrl: this.rpcUrl,
      hmacSecret: this.hmacSecret,
      requireHmac: this.requireHmac,
      nowMs: overrides.nowMs,
      maxFutureDriftMs: this.maxFutureDriftMs,
      maxPastAgeMs: this.maxPastAgeMs,
      expectedSeasonId: this.expectedSeasonId,
      nonceStore: overrides.consumeNonce === false ? undefined : this.nonceStore,
    });
  }

  public replayBatch(
    receipts: readonly unknown[],
    overrides: { nowMs?: number; failFast?: boolean } = {},
  ): LeaderboardSnapshot {
    return replayLeaderboard(receipts, {
      cluster: this.cluster,
      rpcUrl: this.rpcUrl,
      hmacSecret: this.hmacSecret,
      requireHmac: this.requireHmac,
      nowMs: overrides.nowMs,
      maxFutureDriftMs: this.maxFutureDriftMs,
      maxPastAgeMs: this.maxPastAgeMs,
      expectedSeasonId: this.expectedSeasonId,
      nonceStore: this.nonceStore,
      uniqueAchievementPerPlayer: this.uniqueAchievementPerPlayer,
      failFast: overrides.failFast,
    });
  }

  public verifySnapshot(
    snapshot: unknown,
    receipts: readonly unknown[],
    overrides: { nowMs?: number } = {},
  ): SnapshotVerificationResult {
    return verifyLeaderboardSnapshot(snapshot, receipts, {
      cluster: this.cluster,
      rpcUrl: this.rpcUrl,
      hmacSecret: this.hmacSecret,
      requireHmac: this.requireHmac,
      nowMs: overrides.nowMs,
      maxFutureDriftMs: this.maxFutureDriftMs,
      maxPastAgeMs: this.maxPastAgeMs,
      expectedSeasonId: this.expectedSeasonId,
      maxNonces: this.nonceStore.maxNonces,
      uniqueAchievementPerPlayer: this.uniqueAchievementPerPlayer,
    });
  }

  public getNonceStats(): NonceStoreStats {
    return this.nonceStore.getStats();
  }

  public reset(resetWatermark: boolean = false): void {
    this.nonceStore.clear(resetWatermark);
  }
}
