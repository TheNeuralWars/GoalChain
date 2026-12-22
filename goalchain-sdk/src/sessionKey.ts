/**
 * GoalChain Devnet Ephemeral Session Keys & Gameplay Action Bitmask
 * -----------------------------------------------------------------
 * Strictly Solana DEVNET / LOCALNET interactive gameplay sandbox ONLY.
 * ZERO mainnet support. Play credits only. Zero real funds.
 *
 * Provides:
 *  - Gameplay-only action bitmask (`SESSION_ACTION_BITS`, `ALLOWED_GAMEPLAY_MASK = 0b1111`)
 *    with strict rejection of zero or privileged/unknown bits.
 *  - Hard TTL bounds (`MIN_SESSION_TTL_SECONDS = 60`, `MAX_SESSION_TTL_SECONDS = 86_400`).
 *  - Deterministic SessionGrant PDA derivation (`['session', manager, sessionKey]`).
 *  - Isomorphic Ed25519 & HMAC-SHA256 envelope signing and verification (Browser + Node).
 *  - Explicit monotonic / unique nonce replay tracker (`SessionNonceTracker`).
 */

import { PublicKey } from '@solana/web3.js';
import {
  assertDevnetCluster,
  validateDevnetRpcUrl,
  validatePublicKey,
  type SandboxCluster,
} from './networkGuard.js';
import { DEFAULT_PROGRAM_ID_BASE58 } from './goalchain_program_environment.js';

export const SESSION_GRANT_VERSION = 1 as const;
export const SESSION_GRANT_DOMAIN = 'goalchain:devnet-session-grant:v1' as const;
export const SESSION_ACTION_DOMAIN = 'goalchain:devnet-session-action:v1' as const;
export const SESSION_SEED = 'session' as const;

export const DEVNET_SANDBOX_HUD_BADGE =
  'Devnet Sandbox Session · Play Credits Only · Zero Real Funds' as const;

export const MIN_SESSION_TTL_SECONDS = 60 as const;
export const MAX_SESSION_TTL_SECONDS = 86_400 as const;
export const DEFAULT_SESSION_TTL_SECONDS = 3_600 as const;
export const DEFAULT_MAX_SESSION_ACTIONS = 100 as const;
export const HARD_MAX_SESSION_ACTIONS = 1_000 as const;

export const SESSION_ACTION_BITS = Object.freeze({
  FEED_POTION: 1 << 0,
  EQUIP_LOCKER_ITEM: 1 << 1,
  PICK_SANDBOX_FIXTURE: 1 << 2,
  CLAIM_DAILY_PLAY_CREDITS: 1 << 3,
} as const);

export const ALLOWED_GAMEPLAY_MASK =
  (SESSION_ACTION_BITS.FEED_POTION |
    SESSION_ACTION_BITS.EQUIP_LOCKER_ITEM |
    SESSION_ACTION_BITS.PICK_SANDBOX_FIXTURE |
    SESSION_ACTION_BITS.CLAIM_DAILY_PLAY_CREDITS) as 15;

export type SessionActionName = keyof typeof SESSION_ACTION_BITS;
export type SessionActionBit = (typeof SESSION_ACTION_BITS)[SessionActionName];
export type SessionSignatureScheme = 'ed25519' | 'hmac-sha256';
export type SessionNonce = number | string;

export const SESSION_ACTION_NAMES: readonly SessionActionName[] = Object.freeze([
  'FEED_POTION',
  'EQUIP_LOCKER_ITEM',
  'PICK_SANDBOX_FIXTURE',
  'CLAIM_DAILY_PLAY_CREDITS',
]);

export type SessionKeyErrorCode =
  | 'INVALID_ACTION_MASK'
  | 'INVALID_ACTION_BIT'
  | 'INVALID_TTL'
  | 'INVALID_TIMESTAMP'
  | 'INVALID_MAX_ACTIONS'
  | 'INVALID_NONCE'
  | 'NONCE_REPLAY'
  | 'NONCE_CAPACITY_EXCEEDED'
  | 'INVALID_SIGNATURE'
  | 'INVALID_SIGNER'
  | 'SESSION_EXPIRED'
  | 'SESSION_REVOKED'
  | 'ACTION_NOT_PERMITTED'
  | 'INVALID_GRANT';

export class SessionKeyError extends Error {
  public readonly code: SessionKeyErrorCode;
  public readonly details: Record<string, unknown>;

  constructor(
    code: SessionKeyErrorCode,
    message: string,
    details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = 'SessionKeyError';
    this.code = code;
    this.details = details;
  }
}

export interface SessionGrantPdaResult {
  readonly pda: PublicKey;
  readonly pdaBase58: string;
  readonly bump: number;
  readonly programId: string;
  readonly seeds: readonly [typeof SESSION_SEED, string, string];
}

export interface SessionGrant {
  readonly version: typeof SESSION_GRANT_VERSION;
  readonly domain: typeof SESSION_GRANT_DOMAIN;
  readonly sessionId: string;
  readonly cluster: SandboxCluster;
  readonly rpcUrl?: string;
  readonly programId: string;
  readonly pda: string;
  readonly pdaBump: number;
  readonly manager: string;
  readonly sessionKey: string;
  readonly actionMask: number;
  readonly allowedActions: readonly SessionActionName[];
  readonly issuedAt: number;
  readonly expiresAt: number;
  readonly ttlSeconds: number;
  readonly maxActions: number;
  readonly revoked: boolean;
  readonly revokedAt: number | null;
  readonly revocationReason: string | null;
  readonly hudBadge: typeof DEVNET_SANDBOX_HUD_BADGE;
  readonly signatureScheme?: SessionSignatureScheme;
  readonly signature?: string;
}

export interface CreateSessionGrantInput {
  manager: string | PublicKey;
  sessionKey: string | PublicKey;
  actionMask?: number;
  ttlSeconds?: number;
  cluster?: string | null;
  rpcUrl?: string;
  programId?: string | PublicKey;
  issuedAt?: number;
  expiresAt?: number;
  maxActions?: number;
  hmacSecret?: string | Uint8Array;
  signatureScheme?: SessionSignatureScheme;
  signature?: string;
}

export type SessionValidationReason =
  | 'valid'
  | 'invalid_shape'
  | 'disallowed_cluster'
  | 'invalid_rpc_url'
  | 'invalid_pubkey'
  | 'invalid_action_mask'
  | 'invalid_ttl'
  | 'expired'
  | 'revoked'
  | 'pda_mismatch'
  | 'session_id_mismatch'
  | 'invalid_hud_badge'
  | 'invalid_max_actions'
  | 'signature_required'
  | 'invalid_signature';

export interface SessionGrantValidationResult {
  readonly valid: boolean;
  readonly reason: SessionValidationReason;
  readonly error?: string;
  readonly remainingTtlSeconds: number;
  readonly allowedActions: readonly SessionActionName[];
}

export interface ValidateSessionGrantOptions {
  nowSec?: number;
  expectedProgramId?: string | PublicKey;
  requireSignature?: boolean;
  hmacSecret?: string | Uint8Array;
}

export interface SessionActionEnvelope {
  readonly version: typeof SESSION_GRANT_VERSION;
  readonly domain: typeof SESSION_ACTION_DOMAIN;
  readonly sessionId: string;
  readonly cluster: SandboxCluster;
  readonly manager: string;
  readonly sessionKey: string;
  readonly actionBit: SessionActionBit;
  readonly actionName: SessionActionName;
  readonly nonce: SessionNonce;
  readonly issuedAt: number;
  readonly payloadHash: string;
  readonly signatureScheme?: SessionSignatureScheme;
  readonly signature?: string;
}

export interface CreateActionEnvelopeInput {
  grant: SessionGrant;
  actionBit: number;
  nonce: SessionNonce;
  payload?: unknown;
  issuedAt?: number;
  hmacSecret?: string | Uint8Array;
}

export type SessionSigner =
  | { readonly scheme: 'hmac-sha256'; readonly secret: string | Uint8Array }
  | { readonly scheme: 'ed25519'; readonly secretKey: Uint8Array };

export type SessionVerifier =
  | { readonly scheme: 'hmac-sha256'; readonly secret: string | Uint8Array }
  | { readonly scheme: 'ed25519'; readonly publicKey?: string | PublicKey };

export interface NonceConsumeResult {
  readonly accepted: boolean;
  readonly reason: 'accepted' | 'invalid_nonce' | 'nonce_replay' | 'nonce_not_monotonic' | 'nonce_capacity_exceeded';
  readonly error?: string;
  readonly highestNumericNonce: number;
  readonly seenCount: number;
}

// ─── Pure-TS SHA-256 & HMAC-SHA256 (synchronous, zero-dep, Browser + Node) ────

const SHA256_K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);

const SHA256_INIT = new Uint32Array([
  0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
]);

const TEXT_ENCODER = new TextEncoder();

// DER prefixes for Ed25519 raw 32-byte keys (RFC 8410)
const ED25519_PKCS8_PREFIX = Uint8Array.from([
  0x30, 0x2e, 0x02, 0x01, 0x00, 0x30, 0x05, 0x06, 0x03, 0x2b, 0x65, 0x70, 0x04, 0x22, 0x04, 0x20,
]);
const ED25519_SPKI_PREFIX = Uint8Array.from([
  0x30, 0x2a, 0x30, 0x05, 0x06, 0x03, 0x2b, 0x65, 0x70, 0x03, 0x21, 0x00,
]);

const HEX_64_RE = /^[0-9a-f]{64}$/i;
const HEX_128_RE = /^[0-9a-f]{128}$/i;
const STRING_NONCE_RE = /^[A-Za-z0-9._:-]{1,128}$/;

function rotr(x: number, n: number): number {
  return (x >>> n) | (x << (32 - n));
}

function sha256BytesSync(data: Uint8Array): Uint8Array {
  const bitLen = data.length * 8;
  const padLen = ((56 - ((data.length + 1) % 64)) + 64) % 64;
  const totalLen = data.length + 1 + padLen + 8;
  const buf = new Uint8Array(totalLen);
  buf.set(data, 0);
  buf[data.length] = 0x80;

  const view = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
  const hiBits = Math.floor(bitLen / 0x1_0000_0000);
  const loBits = bitLen >>> 0;
  view.setUint32(totalLen - 8, hiBits, false);
  view.setUint32(totalLen - 4, loBits, false);

  const h = new Uint32Array(SHA256_INIT);
  const w = new Uint32Array(64);

  for (let offset = 0; offset < totalLen; offset += 64) {
    for (let i = 0; i < 16; i++) {
      w[i] = view.getUint32(offset + i * 4, false);
    }
    for (let i = 16; i < 64; i++) {
      const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
      const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
    }

    let a = h[0];
    let b = h[1];
    let c = h[2];
    let d = h[3];
    let e = h[4];
    let f = h[5];
    let g = h[6];
    let hh = h[7];

    for (let i = 0; i < 64; i++) {
      const S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
      const ch = (e & f) ^ (~e & g);
      const temp1 = (hh + S1 + ch + SHA256_K[i] + w[i]) >>> 0;
      const S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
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
  for (let i = 0; i < 8; i++) {
    outView.setUint32(i * 4, h[i], false);
  }
  return out;
}

function bytesToHex(bytes: Uint8Array): string {
  let out = '';
  for (let i = 0; i < bytes.length; i++) {
    out += bytes[i].toString(16).padStart(2, '0');
  }
  return out;
}

function hexToBytes(hex: string): Uint8Array<ArrayBuffer> {
  const clean = hex.trim().toLowerCase();
  if (clean.length === 0 || clean.length % 2 !== 0 || !/^[0-9a-f]+$/.test(clean)) {
    throw new SessionKeyError('INVALID_SIGNATURE', 'Expected even-length hexadecimal string.');
  }
  const out = new Uint8Array(new ArrayBuffer(clean.length / 2));
  for (let i = 0; i < out.length; i++) {
    out[i] = parseInt(clean.slice(i * 2, i * 2 + 2), 16);
  }
  return out;
}

type TimingSafeEqualFn = (a: Uint8Array, b: Uint8Array) => boolean;
let cachedTimingSafeEqual: TimingSafeEqualFn | null | undefined = undefined;

function getNodeTimingSafeEqualSync(): TimingSafeEqualFn | null {
  if (cachedTimingSafeEqual !== undefined) {
    return cachedTimingSafeEqual;
  }
  try {
    const g = globalThis as {
      process?: {
        getBuiltinModule?: (id: string) => { timingSafeEqual?: TimingSafeEqualFn } | undefined;
      };
    };
    const mod = g.process?.getBuiltinModule?.('node:' + 'crypto');
    if (mod && typeof mod.timingSafeEqual === 'function') {
      cachedTimingSafeEqual = mod.timingSafeEqual;
      return cachedTimingSafeEqual;
    }
  } catch {
    // Non-Node / browser runtime — fall back to pure-TS constant-time path.
  }
  return null;
}

async function ensureNodeTimingSafeEqualAsync(): Promise<TimingSafeEqualFn | null> {
  const syncFn = getNodeTimingSafeEqualSync();
  if (syncFn) return syncFn;
  try {
    const nodeCryptoSpec = 'node:' + 'crypto';
    const mod = (await import(/* @vite-ignore */ nodeCryptoSpec)) as {
      timingSafeEqual?: TimingSafeEqualFn;
    };
    if (mod && typeof mod.timingSafeEqual === 'function') {
      cachedTimingSafeEqual = mod.timingSafeEqual;
      return cachedTimingSafeEqual;
    }
  } catch {
    // Browser runtime without node:crypto.
  }
  cachedTimingSafeEqual = null;
  return null;
}

/**
 * Constant-time string comparison backed by `crypto.timingSafeEqual` on Node.js
 * (comparing 32-byte SHA-256 digests first so length mismatches cannot short-circuit
 * or throw `RangeError`, then verifying raw byte equality on matched lengths), with a
 * fixed-iteration XOR fallback in browser environments.
 */
export function constantTimeEqualStrings(a: string, b: string): boolean {
  if (typeof a !== 'string' || typeof b !== 'string') {
    return false;
  }
  const bytesA = TEXT_ENCODER.encode(a);
  const bytesB = TEXT_ENCODER.encode(b);
  const hashA = sha256BytesSync(bytesA);
  const hashB = sha256BytesSync(bytesB);

  const tse = getNodeTimingSafeEqualSync();
  if (tse) {
    const digestsMatch = tse(hashA, hashB);
    if (bytesA.byteLength !== bytesB.byteLength) {
      return false;
    }
    return digestsMatch && (bytesA.byteLength === 0 || tse(bytesA, bytesB));
  }

  let diff = bytesA.byteLength ^ bytesB.byteLength;
  for (let i = 0; i < 32; i++) {
    diff |= hashA[i] ^ hashB[i];
  }
  if (bytesA.byteLength === bytesB.byteLength) {
    for (let i = 0; i < bytesA.byteLength; i++) {
      diff |= bytesA[i] ^ bytesB[i];
    }
  }
  return diff === 0;
}

function toSecretBytes(secret: string | Uint8Array): Uint8Array {
  if (typeof secret === 'string') {
    if (secret.length === 0) {
      throw new SessionKeyError('INVALID_SIGNER', 'HMAC secret must be a non-empty string.');
    }
    return TEXT_ENCODER.encode(secret);
  }
  if (secret instanceof Uint8Array && secret.byteLength > 0) {
    return secret;
  }
  throw new SessionKeyError('INVALID_SIGNER', 'HMAC secret must be a non-empty string or Uint8Array.');
}

/**
 * Synchronous, zero-dependency HMAC-SHA256 hex digest (works identically in Browser and Node).
 */
export function hmacSha256HexSync(message: string | Uint8Array, secret: string | Uint8Array): string {
  const msgBytes = typeof message === 'string' ? TEXT_ENCODER.encode(message) : message;
  const rawKey = toSecretBytes(secret);
  const blockSize = 64;
  const keyBlock = new Uint8Array(blockSize);
  if (rawKey.length > blockSize) {
    keyBlock.set(sha256BytesSync(rawKey), 0);
  } else {
    keyBlock.set(rawKey, 0);
  }

  const oKeyPad = new Uint8Array(blockSize + 32);
  const iKeyPad = new Uint8Array(blockSize + msgBytes.length);
  for (let i = 0; i < blockSize; i++) {
    oKeyPad[i] = keyBlock[i] ^ 0x5c;
    iKeyPad[i] = keyBlock[i] ^ 0x36;
  }
  iKeyPad.set(msgBytes, blockSize);
  const innerHash = sha256BytesSync(iKeyPad);
  oKeyPad.set(innerHash, blockSize);
  const mac = sha256BytesSync(oKeyPad);
  return bytesToHex(mac);
}

/**
 * Deterministic canonical JSON serializer (sorted own keys, strips prototype-pollution keys).
 */
export function canonicalSessionJson(value: unknown, depth: number = 0): string {
  if (depth > 8) {
    throw new SessionKeyError('INVALID_GRANT', 'Payload nesting depth exceeds maximum allowed (8).');
  }
  if (value === null || value === undefined) return 'null';
  if (typeof value === 'boolean') return value ? 'true' : 'false';
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) {
      throw new SessionKeyError('INVALID_GRANT', 'Non-finite numbers are not allowed in session payloads.');
    }
    return JSON.stringify(Object.is(value, -0) ? 0 : value);
  }
  if (typeof value === 'string') return JSON.stringify(value);
  if (Array.isArray(value)) {
    return `[${value.map((item) => canonicalSessionJson(item, depth + 1)).join(',')}]`;
  }
  if (typeof value === 'object') {
    const obj = value as Record<string, unknown>;
    const keys = Object.keys(obj)
      .filter((k) => k !== '__proto__' && k !== 'constructor' && k !== 'prototype')
      .sort();
    const parts: string[] = [];
    for (const k of keys) {
      const v = obj[k];
      if (v === undefined) continue;
      parts.push(`${JSON.stringify(k)}:${canonicalSessionJson(v, depth + 1)}`);
    }
    return `{${parts.join(',')}}`;
  }
  throw new SessionKeyError('INVALID_GRANT', `Unsupported session payload value type: ${typeof value}`);
}

export function hashSessionPayloadSync(payload: unknown): string {
  const canonical = payload === undefined ? 'null' : canonicalSessionJson(payload);
  return bytesToHex(sha256BytesSync(TEXT_ENCODER.encode(canonical)));
}

// ─── Bitmask, TTL, & Pubkey Validators ───────────────────────────────────────

/**
 * Strictly validates a gameplay session action bitmask.
 * - Rejects non-integers, 0, negative numbers, and ANY bit outside `ALLOWED_GAMEPLAY_MASK` (`0b1111`).
 * - Privileged / admin / authority / transfer / withdrawal bits are impossible by construction.
 */
export function assertValidGameplayMask(mask: unknown): number {
  if (
    typeof mask !== 'number' ||
    !Number.isFinite(mask) ||
    !Number.isSafeInteger(mask)
  ) {
    throw new SessionKeyError(
      'INVALID_ACTION_MASK',
      'Session action mask must be a finite integer bitmask.',
      { receivedType: typeof mask },
    );
  }
  if (mask <= 0) {
    throw new SessionKeyError(
      'INVALID_ACTION_MASK',
      'Session action mask must be a positive gameplay bitmask (cannot be zero or negative).',
      { mask },
    );
  }
  if (mask > ALLOWED_GAMEPLAY_MASK || (mask & ~ALLOWED_GAMEPLAY_MASK) !== 0) {
    throw new SessionKeyError(
      'INVALID_ACTION_MASK',
      `Blocked disallowed or privileged action bits in mask 0b${(mask >>> 0).toString(2)} (allowed: 0b${ALLOWED_GAMEPLAY_MASK.toString(2)}).`,
      { mask, allowedMask: ALLOWED_GAMEPLAY_MASK },
    );
  }
  return mask;
}

/**
 * Validates that `actionBit` is exactly ONE valid gameplay bit in `SESSION_ACTION_BITS`.
 */
export function assertValidSingleActionBit(actionBit: unknown): SessionActionBit {
  if (
    typeof actionBit !== 'number' ||
    !Number.isFinite(actionBit) ||
    !Number.isSafeInteger(actionBit)
  ) {
    throw new SessionKeyError('INVALID_ACTION_BIT', 'Action bit must be a single valid gameplay action bit.');
  }
  const isSingleBit = actionBit > 0 && actionBit <= ALLOWED_GAMEPLAY_MASK && (actionBit & (actionBit - 1)) === 0;
  if (!isSingleBit || (actionBit & ~ALLOWED_GAMEPLAY_MASK) !== 0) {
    throw new SessionKeyError(
      'INVALID_ACTION_BIT',
      `Blocked unknown or privileged action bit ${actionBit}; only single gameplay bits within 0b${ALLOWED_GAMEPLAY_MASK.toString(2)} are permitted.`,
      { actionBit, allowedMask: ALLOWED_GAMEPLAY_MASK },
    );
  }
  return actionBit as SessionActionBit;
}

export function getActionNameFromBit(actionBit: number): SessionActionName {
  const validBit = assertValidSingleActionBit(actionBit);
  for (const name of SESSION_ACTION_NAMES) {
    if (SESSION_ACTION_BITS[name] === validBit) return name;
  }
  throw new SessionKeyError('INVALID_ACTION_BIT', `Unknown action bit: ${actionBit}`);
}

export function decodeActionMask(mask: number): readonly SessionActionName[] {
  const validMask = assertValidGameplayMask(mask);
  const actions: SessionActionName[] = [];
  for (const name of SESSION_ACTION_NAMES) {
    if ((validMask & SESSION_ACTION_BITS[name]) !== 0) {
      actions.push(name);
    }
  }
  return Object.freeze(actions);
}

/**
 * Enforces hard session TTL bounds: `60 <= ttlSeconds <= 86_400` (1 min to 24 hours).
 */
export function assertValidSessionTtl(ttlSeconds: unknown): number {
  if (
    typeof ttlSeconds !== 'number' ||
    !Number.isFinite(ttlSeconds) ||
    !Number.isSafeInteger(ttlSeconds)
  ) {
    throw new SessionKeyError(
      'INVALID_TTL',
      `Session TTL must be a finite integer between ${MIN_SESSION_TTL_SECONDS} and ${MAX_SESSION_TTL_SECONDS} seconds.`,
      { ttlSeconds },
    );
  }
  if (ttlSeconds < MIN_SESSION_TTL_SECONDS || ttlSeconds > MAX_SESSION_TTL_SECONDS) {
    throw new SessionKeyError(
      'INVALID_TTL',
      `Session TTL (${ttlSeconds}s) out of bounds [${MIN_SESSION_TTL_SECONDS}s, ${MAX_SESSION_TTL_SECONDS}s].`,
      { ttlSeconds, minTtl: MIN_SESSION_TTL_SECONDS, maxTtl: MAX_SESSION_TTL_SECONDS },
    );
  }
  return ttlSeconds;
}

function normalizePubkeyInput(value: string | PublicKey, fieldName: string): PublicKey {
  if (value instanceof PublicKey) {
    return validatePublicKey(value.toBase58(), fieldName);
  }
  if (
    typeof value === 'object' &&
    value !== null &&
    typeof (value as { toBase58?: unknown }).toBase58 === 'function'
  ) {
    return validatePublicKey((value as { toBase58: () => string }).toBase58(), fieldName);
  }
  return validatePublicKey(value, fieldName);
}

const MAX_SAFE_ISSUED_AT_SECONDS = Number.MAX_SAFE_INTEGER - MAX_SESSION_TTL_SECONDS;

function normalizeUnixSeconds(value: unknown, fieldName: string): number {
  if (
    typeof value !== 'number' ||
    !Number.isFinite(value) ||
    !Number.isSafeInteger(value) ||
    value <= 0 ||
    value > MAX_SAFE_ISSUED_AT_SECONDS
  ) {
    throw new SessionKeyError(
      'INVALID_TIMESTAMP',
      `${fieldName} must be a positive safe-integer Unix timestamp in seconds.`,
    );
  }
  return value;
}

function normalizeMaxActions(value: unknown): number {
  if (value === undefined) return DEFAULT_MAX_SESSION_ACTIONS;
  if (
    typeof value !== 'number' ||
    !Number.isInteger(value) ||
    value < 1 ||
    value > HARD_MAX_SESSION_ACTIONS
  ) {
    throw new SessionKeyError(
      'INVALID_MAX_ACTIONS',
      `maxActions must be an integer in [1, ${HARD_MAX_SESSION_ACTIONS}].`,
      { value },
    );
  }
  return value;
}

// ─── Deterministic SessionGrant PDA & ID Derivation ──────────────────────────

/**
 * Deterministically derives the `SessionGrant` PDA using seeds:
 *   `['session', manager.toBytes(), sessionKey.toBytes()]`
 */
export function deriveSessionGrantPda(
  manager: string | PublicKey,
  sessionKey: string | PublicKey,
  programId: string | PublicKey = DEFAULT_PROGRAM_ID_BASE58,
): SessionGrantPdaResult {
  const managerPk = normalizePubkeyInput(manager, 'manager');
  const sessionPk = normalizePubkeyInput(sessionKey, 'sessionKey');
  const programPk = normalizePubkeyInput(programId, 'programId');

  const seedBytes: Uint8Array[] = [
    TEXT_ENCODER.encode(SESSION_SEED),
    managerPk.toBytes(),
    sessionPk.toBytes(),
  ];

  const [pda, bump] = PublicKey.findProgramAddressSync(seedBytes, programPk);
  return Object.freeze({
    pda,
    pdaBase58: pda.toBase58(),
    bump,
    programId: programPk.toBase58(),
    seeds: Object.freeze([SESSION_SEED, managerPk.toBase58(), sessionPk.toBase58()] as const),
  });
}

export function buildCanonicalSessionGrantMessage(
  grant: Pick<
    SessionGrant,
    | 'version'
    | 'domain'
    | 'cluster'
    | 'programId'
    | 'pda'
    | 'manager'
    | 'sessionKey'
    | 'actionMask'
    | 'issuedAt'
    | 'expiresAt'
    | 'maxActions'
  >,
): string {
  return [
    grant.domain,
    `v=${grant.version}`,
    `cluster=${grant.cluster}`,
    `program=${grant.programId}`,
    `pda=${grant.pda}`,
    `manager=${grant.manager}`,
    `sessionKey=${grant.sessionKey}`,
    `mask=${grant.actionMask}`,
    `issuedAt=${grant.issuedAt}`,
    `expiresAt=${grant.expiresAt}`,
    `maxActions=${grant.maxActions}`,
  ].join('\n');
}

export function computeSessionId(
  grant: Pick<
    SessionGrant,
    | 'version'
    | 'domain'
    | 'cluster'
    | 'programId'
    | 'pda'
    | 'manager'
    | 'sessionKey'
    | 'actionMask'
    | 'issuedAt'
    | 'expiresAt'
    | 'maxActions'
  >,
): string {
  const canonical = buildCanonicalSessionGrantMessage(grant);
  const digest = bytesToHex(sha256BytesSync(TEXT_ENCODER.encode(canonical)));
  return `sess_${digest.slice(0, 32)}`;
}

export function buildCanonicalActionEnvelopeMessage(
  envelope: Pick<
    SessionActionEnvelope,
    | 'version'
    | 'domain'
    | 'sessionId'
    | 'cluster'
    | 'manager'
    | 'sessionKey'
    | 'actionBit'
    | 'nonce'
    | 'issuedAt'
    | 'payloadHash'
  >,
): string {
  return [
    envelope.domain,
    `v=${envelope.version}`,
    `sessionId=${envelope.sessionId}`,
    `cluster=${envelope.cluster}`,
    `manager=${envelope.manager}`,
    `sessionKey=${envelope.sessionKey}`,
    `actionBit=${envelope.actionBit}`,
    `nonce=${typeof envelope.nonce === 'number' ? 'n' : 's'}:${String(envelope.nonce)}`,
    `issuedAt=${envelope.issuedAt}`,
    `payloadHash=${envelope.payloadHash}`,
  ].join('\n');
}

// ─── Ed25519 / HMAC Signing & Verification Helpers ───────────────────────────

function extractEd25519Seed32(secretKey: Uint8Array): Uint8Array {
  if (!(secretKey instanceof Uint8Array)) {
    throw new SessionKeyError('INVALID_SIGNER', 'Ed25519 secretKey must be a Uint8Array.');
  }
  if (secretKey.byteLength === 64) {
    return secretKey.slice(0, 32);
  }
  if (secretKey.byteLength === 32) {
    return secretKey.slice(0, 32);
  }
  throw new SessionKeyError(
    'INVALID_SIGNER',
    `Ed25519 secretKey must be 32 or 64 bytes (got ${secretKey.byteLength}).`,
  );
}

function concatBytes(a: Uint8Array, b: Uint8Array): Uint8Array<ArrayBuffer> {
  const out = new Uint8Array(new ArrayBuffer(a.byteLength + b.byteLength));
  out.set(a, 0);
  out.set(b, a.byteLength);
  return out;
}

function encodeUtf8ArrayBuffer(text: string): Uint8Array<ArrayBuffer> {
  const encoded = TEXT_ENCODER.encode(text);
  const copy = new Uint8Array(new ArrayBuffer(encoded.byteLength));
  copy.set(encoded, 0);
  return copy;
}

async function signEd25519Hex(message: string, secretKey: Uint8Array): Promise<string> {
  const seed = extractEd25519Seed32(secretKey);
  const pkcs8 = concatBytes(ED25519_PKCS8_PREFIX, seed);
  const msgBytes = encodeUtf8ArrayBuffer(message);

  const subtle = globalThis.crypto?.subtle;
  if (subtle && typeof subtle.importKey === 'function' && typeof subtle.sign === 'function') {
    const key = await subtle.importKey('pkcs8', pkcs8, { name: 'Ed25519' }, false, ['sign']);
    const sigBuffer = await subtle.sign('Ed25519', key, msgBytes);
    return bytesToHex(new Uint8Array(sigBuffer));
  }

  // Indirection avoids static bundler resolution in browser builds.
  const nodeCryptoSpec = 'node:' + 'crypto';
  const nodeCrypto = (await import(/* @vite-ignore */ nodeCryptoSpec)) as {
    createPrivateKey: (opts: { key: Uint8Array; format: 'der'; type: 'pkcs8' }) => unknown;
    sign: (alg: null, data: Uint8Array, key: unknown) => Uint8Array;
  };
  const privKey = nodeCrypto.createPrivateKey({ key: pkcs8, format: 'der', type: 'pkcs8' });
  return bytesToHex(new Uint8Array(nodeCrypto.sign(null, msgBytes, privKey)));
}

async function verifyEd25519Hex(
  message: string,
  signatureHex: string,
  publicKey: string | PublicKey,
): Promise<boolean> {
  if (typeof signatureHex !== 'string' || !HEX_128_RE.test(signatureHex.trim())) {
    return false;
  }
  let pkBytes: Uint8Array;
  try {
    pkBytes = normalizePubkeyInput(publicKey, 'publicKey').toBytes();
  } catch {
    return false;
  }

  const spki = concatBytes(ED25519_SPKI_PREFIX, pkBytes);
  const sigBytes = hexToBytes(signatureHex);
  const msgBytes = encodeUtf8ArrayBuffer(message);

  const subtle = globalThis.crypto?.subtle;
  if (subtle && typeof subtle.importKey === 'function' && typeof subtle.verify === 'function') {
    try {
      const key = await subtle.importKey('spki', spki, { name: 'Ed25519' }, false, ['verify']);
      return await subtle.verify('Ed25519', key, sigBytes, msgBytes);
    } catch {
      return false;
    }
  }

  try {
    const nodeCryptoSpec = 'node:' + 'crypto';
    const nodeCrypto = (await import(/* @vite-ignore */ nodeCryptoSpec)) as {
      createPublicKey: (opts: { key: Uint8Array; format: 'der'; type: 'spki' }) => unknown;
      verify: (alg: null, data: Uint8Array, key: unknown, sig: Uint8Array) => boolean;
    };
    const pubKey = nodeCrypto.createPublicKey({ key: spki, format: 'der', type: 'spki' });
    return nodeCrypto.verify(null, msgBytes, pubKey, sigBytes);
  } catch {
    return false;
  }
}

// ─── SessionGrant Lifecycle API ──────────────────────────────────────────────

/**
 * Creates an immutable Devnet/Localnet `SessionGrant` enforcing:
 *  - `assertDevnetCluster(cluster)` (throws `DevnetGuardrailError` on mainnet/unknown)
 *  - `validateDevnetRpcUrl(rpcUrl)` when provided (throws `DevnetGuardrailError` on mainnet RPC)
 *  - `assertValidGameplayMask(actionMask)` (rejects 0 or any non-gameplay bit outside `0b1111`)
 *  - `assertValidSessionTtl(ttlSeconds)` (`60 <= ttl <= 86_400`)
 *  - Deterministic PDA derivation (`['session', manager, sessionKey]`)
 *  - Optional immediate HMAC-SHA256 signing when `hmacSecret` is provided.
 */
export function createSessionGrant(input: CreateSessionGrantInput): SessionGrant {
  if (!input || typeof input !== 'object' || Array.isArray(input)) {
    throw new SessionKeyError('INVALID_GRANT', 'Session grant input must be an object.');
  }

  const cluster = assertDevnetCluster(input.cluster);
  const rpcUrl = input.rpcUrl !== undefined ? validateDevnetRpcUrl(input.rpcUrl) : undefined;
  const managerPk = normalizePubkeyInput(input.manager, 'manager');
  const sessionPk = normalizePubkeyInput(input.sessionKey, 'sessionKey');
  const programPk = normalizePubkeyInput(
    input.programId === undefined ? DEFAULT_PROGRAM_ID_BASE58 : input.programId,
    'programId',
  );

  const actionMask = assertValidGameplayMask(
    input.actionMask === undefined ? ALLOWED_GAMEPLAY_MASK : input.actionMask,
  );
  const allowedActions = decodeActionMask(actionMask);
  const issuedAt = normalizeUnixSeconds(
    input.issuedAt === undefined ? Math.floor(Date.now() / 1000) : input.issuedAt,
    'issuedAt',
  );
  let ttlSeconds: number;
  let expiresAt: number;
  if (input.expiresAt !== undefined) {
    expiresAt = normalizeUnixSeconds(input.expiresAt, 'expiresAt');
    if (expiresAt <= issuedAt) {
      throw new SessionKeyError(
        'INVALID_TIMESTAMP',
        'expiresAt must be strictly greater than issuedAt (backward drift rejected).',
      );
    }
    const span = expiresAt - issuedAt;
    assertValidSessionTtl(span);
    if (input.ttlSeconds !== undefined) {
      const explicitTtl = assertValidSessionTtl(input.ttlSeconds);
      if (explicitTtl !== span) {
        throw new SessionKeyError(
          'INVALID_TTL',
          `ttlSeconds (${explicitTtl}s) does not match expiresAt - issuedAt (${span}s).`,
        );
      }
    }
    ttlSeconds = span;
  } else {
    ttlSeconds = assertValidSessionTtl(
      input.ttlSeconds === undefined ? DEFAULT_SESSION_TTL_SECONDS : input.ttlSeconds,
    );
    expiresAt = issuedAt + ttlSeconds;
  }
  if (
    !Number.isSafeInteger(expiresAt) ||
    expiresAt <= issuedAt ||
    expiresAt - issuedAt > MAX_SESSION_TTL_SECONDS ||
    expiresAt - issuedAt !== ttlSeconds
  ) {
    throw new SessionKeyError(
      'INVALID_TIMESTAMP',
      'Session grant issuedAt/expiresAt bounds violated.',
    );
  }
  const maxActions = normalizeMaxActions(input.maxActions);

  const pdaInfo = deriveSessionGrantPda(managerPk, sessionPk, programPk);
  const baseFields = {
    version: SESSION_GRANT_VERSION,
    domain: SESSION_GRANT_DOMAIN,
    cluster,
    programId: programPk.toBase58(),
    pda: pdaInfo.pdaBase58,
    manager: managerPk.toBase58(),
    sessionKey: sessionPk.toBase58(),
    actionMask,
    issuedAt,
    expiresAt,
    maxActions,
  };
  const sessionId = computeSessionId(baseFields);

  let signatureScheme: SessionSignatureScheme | undefined = input.signatureScheme;
  let signature: string | undefined = input.signature;

  if (input.hmacSecret !== undefined) {
    signatureScheme = 'hmac-sha256';
    signature = hmacSha256HexSync(buildCanonicalSessionGrantMessage(baseFields), input.hmacSecret);
  } else if (signature !== undefined) {
    if (signatureScheme !== 'ed25519' && signatureScheme !== 'hmac-sha256') {
      throw new SessionKeyError(
        'INVALID_SIGNATURE',
        'signatureScheme ("ed25519" or "hmac-sha256") is required when signature is supplied.',
      );
    }
    const rx = signatureScheme === 'ed25519' ? HEX_128_RE : HEX_64_RE;
    if (typeof signature !== 'string' || !rx.test(signature.trim())) {
      throw new SessionKeyError('INVALID_SIGNATURE', `Malformed ${signatureScheme} signature hex.`);
    }
    signature = signature.trim().toLowerCase();
  }

  return Object.freeze({
    ...baseFields,
    ...(rpcUrl !== undefined ? { rpcUrl } : {}),
    sessionId,
    pdaBump: pdaInfo.bump,
    allowedActions,
    ttlSeconds,
    revoked: false,
    revokedAt: null,
    revocationReason: null,
    hudBadge: DEVNET_SANDBOX_HUD_BADGE,
    ...(signatureScheme !== undefined ? { signatureScheme } : {}),
    ...(signature !== undefined ? { signature } : {}),
  });
}

/**
 * Signs a `SessionGrant` envelope using either Ed25519 or HMAC-SHA256.
 * Returns a new frozen signed `SessionGrant`.
 */
export async function signSessionGrant(
  grant: SessionGrant,
  signer: SessionSigner,
): Promise<SessionGrant> {
  if (!grant || typeof grant !== 'object' || Array.isArray(grant)) {
    throw new SessionKeyError('INVALID_GRANT', 'Session grant must be an object.');
  }
  assertDevnetCluster(grant.cluster);
  if (grant.rpcUrl !== undefined) {
    validateDevnetRpcUrl(grant.rpcUrl);
  }
  const check = validateSessionGrant(grant, { nowSec: grant.issuedAt });
  if (!check.valid) {
    throw new SessionKeyError('INVALID_GRANT', check.error ?? `Cannot sign invalid grant (${check.reason}).`);
  }
  const canonical = buildCanonicalSessionGrantMessage(grant);
  if (signer.scheme === 'hmac-sha256') {
    const signature = hmacSha256HexSync(canonical, signer.secret);
    return Object.freeze({ ...grant, signatureScheme: 'hmac-sha256', signature });
  }
  if (signer.scheme === 'ed25519') {
    const signature = await signEd25519Hex(canonical, signer.secretKey);
    return Object.freeze({ ...grant, signatureScheme: 'ed25519', signature });
  }
  throw new SessionKeyError('INVALID_SIGNER', 'Unsupported session signature scheme.');
}

/**
 * Verifies the Ed25519 or HMAC-SHA256 signature attached to a `SessionGrant`.
 */
export async function verifySessionGrantSignature(
  grant: SessionGrant,
  verifier: SessionVerifier,
): Promise<boolean> {
  if (!grant || typeof grant !== 'object' || typeof grant.signature !== 'string') {
    return false;
  }
  try {
    assertDevnetCluster(grant.cluster);
    if (grant.rpcUrl !== undefined) {
      validateDevnetRpcUrl(grant.rpcUrl);
    }
  } catch {
    return false;
  }
  if (grant.signatureScheme !== verifier.scheme) {
    return false;
  }
  const canonical = buildCanonicalSessionGrantMessage(grant);
  if (verifier.scheme === 'hmac-sha256') {
    if (!HEX_64_RE.test(grant.signature)) return false;
    try {
      await ensureNodeTimingSafeEqualAsync();
      const expected = hmacSha256HexSync(canonical, verifier.secret);
      return constantTimeEqualStrings(expected, grant.signature.toLowerCase());
    } catch {
      return false;
    }
  }
  if (verifier.scheme === 'ed25519') {
    const targetPubkey = verifier.publicKey ?? grant.manager;
    return verifyEd25519Hex(canonical, grant.signature, targetPubkey);
  }
  return false;
}

/**
 * Returns true if the session grant is expired (or has corrupted/out-of-bounds timestamps).
 * Fails closed on invalid/non-finite timestamps.
 */
export function isSessionExpired(
  grant: Pick<SessionGrant, 'issuedAt' | 'expiresAt'>,
  nowSec: number = Math.floor(Date.now() / 1000),
): boolean {
  if (!grant || typeof grant !== 'object') return true;
  if (
    typeof nowSec !== 'number' ||
    !Number.isFinite(nowSec) ||
    nowSec <= 0 ||
    typeof grant.issuedAt !== 'number' ||
    !Number.isSafeInteger(grant.issuedAt) ||
    grant.issuedAt <= 0 ||
    typeof grant.expiresAt !== 'number' ||
    !Number.isSafeInteger(grant.expiresAt) ||
    grant.expiresAt <= grant.issuedAt
  ) {
    return true;
  }
  const ttl = grant.expiresAt - grant.issuedAt;
  if (ttl < MIN_SESSION_TTL_SECONDS || ttl > MAX_SESSION_TTL_SECONDS) {
    return true;
  }
  // Reject backward clock drift (`nowSec < issuedAt`) which would otherwise extend
  // effective lifetime past `MAX_SESSION_TTL_SECONDS`.
  if (nowSec < grant.issuedAt) {
    return true;
  }
  return nowSec >= grant.expiresAt;
}

/**
 * Returns remaining TTL in whole seconds (`0` when expired, backward-drifted, or revoked).
 */
export function getSessionRemainingTtlSeconds(
  grant: Pick<SessionGrant, 'issuedAt' | 'expiresAt' | 'revoked'>,
  nowSec: number = Math.floor(Date.now() / 1000),
): number {
  if (!grant || grant.revoked || isSessionExpired(grant, nowSec)) {
    return 0;
  }
  return Math.min(MAX_SESSION_TTL_SECONDS, Math.max(0, Math.floor(grant.expiresAt - nowSec)));
}

/**
 * Pure check whether a grant authorizes a single gameplay action bit right now.
 * Enforces: not revoked, not expired, valid cluster, valid single gameplay bit,
 * grant bitmask contains no privileged bits, and requested bit is set.
 */
export function canExecuteAction(
  grant: SessionGrant,
  actionBit: number,
  nowSec: number = Math.floor(Date.now() / 1000),
): boolean {
  if (!grant || typeof grant !== 'object' || grant.revoked) return false;
  try {
    assertDevnetCluster(grant.cluster);
    if (grant.rpcUrl !== undefined) {
      validateDevnetRpcUrl(grant.rpcUrl);
    }
    const validMask = assertValidGameplayMask(grant.actionMask);
    const validBit = assertValidSingleActionBit(actionBit);
    if (isSessionExpired(grant, nowSec)) return false;
    return (validMask & validBit) === validBit;
  } catch {
    return false;
  }
}

/**
 * Returns a new frozen revoked `SessionGrant` (never mutates the original object).
 */
export function revokeSessionGrant(
  grant: SessionGrant,
  reason: string = 'user_revoked',
  nowSec: number = Math.floor(Date.now() / 1000),
): SessionGrant {
  if (!grant || typeof grant !== 'object') {
    throw new SessionKeyError('INVALID_GRANT', 'Cannot revoke a non-object session grant.');
  }
  assertDevnetCluster(grant.cluster);
  if (grant.rpcUrl !== undefined) {
    validateDevnetRpcUrl(grant.rpcUrl);
  }
  const safeReason =
    typeof reason === 'string' && reason.trim().length > 0
      ? reason.trim().slice(0, 128)
      : 'user_revoked';
  const rawRevokedAt =
    typeof nowSec === 'number' && Number.isFinite(nowSec) && nowSec > 0
      ? Math.floor(nowSec)
      : Math.floor(Date.now() / 1000);
  const revokedAt =
    typeof grant.issuedAt === 'number' && Number.isSafeInteger(grant.issuedAt) && rawRevokedAt < grant.issuedAt
      ? grant.issuedAt
      : rawRevokedAt;

  return Object.freeze({
    ...grant,
    revoked: true,
    revokedAt: grant.revoked && grant.revokedAt !== null ? grant.revokedAt : revokedAt,
    revocationReason:
      grant.revoked && grant.revocationReason !== null ? grant.revocationReason : safeReason,
  });
}

/**
 * Comprehensively validates a `SessionGrant` without throwing.
 * Checks shape, Devnet/Localnet cluster & optional RPC URL, pubkeys, gameplay-only bitmask,
 * hard TTL bounds (`60..86400s`), expiration, revocation, deterministic PDA & sessionId parity,
 * honest HUD badge, maxActions bounds, and optional synchronous HMAC signature.
 */
export function validateSessionGrant(
  grant: unknown,
  options: ValidateSessionGrantOptions = {},
): SessionGrantValidationResult {
  const fail = (
    reason: Exclude<SessionValidationReason, 'valid'>,
    error: string,
  ): SessionGrantValidationResult =>
    Object.freeze({
      valid: false,
      reason,
      error,
      remainingTtlSeconds: 0,
      allowedActions: Object.freeze([]),
    });

  if (!grant || typeof grant !== 'object' || Array.isArray(grant)) {
    return fail('invalid_shape', 'Session grant must be a plain object.');
  }

  const g = grant as Record<string, unknown>;
  if (g.version !== SESSION_GRANT_VERSION || g.domain !== SESSION_GRANT_DOMAIN) {
    return fail('invalid_shape', 'Unsupported session grant version or domain.');
  }

  if (g.hudBadge !== DEVNET_SANDBOX_HUD_BADGE) {
    return fail(
      'invalid_hud_badge',
      `Session grant must carry canonical HUD badge "${DEVNET_SANDBOX_HUD_BADGE}".`,
    );
  }

  let cluster: SandboxCluster;
  try {
    cluster = assertDevnetCluster(g.cluster as string);
  } catch (err) {
    return fail('disallowed_cluster', err instanceof Error ? err.message : String(err));
  }

  if (g.rpcUrl !== undefined) {
    try {
      validateDevnetRpcUrl(g.rpcUrl as string);
    } catch (err) {
      return fail('invalid_rpc_url', err instanceof Error ? err.message : String(err));
    }
  }

  let managerPk: PublicKey;
  let sessionPk: PublicKey;
  let programPk: PublicKey;
  try {
    managerPk = validatePublicKey(g.manager, 'manager');
    sessionPk = validatePublicKey(g.sessionKey, 'sessionKey');
    programPk = validatePublicKey(g.programId, 'programId');
    if (options.expectedProgramId !== undefined) {
      const expectedPk = normalizePubkeyInput(options.expectedProgramId, 'expectedProgramId');
      if (programPk.toBase58() !== expectedPk.toBase58()) {
        return fail('invalid_pubkey', 'Session grant programId does not match expected program.');
      }
    }
  } catch (err) {
    return fail('invalid_pubkey', err instanceof Error ? err.message : String(err));
  }

  let validMask: number;
  let allowedActions: readonly SessionActionName[];
  try {
    validMask = assertValidGameplayMask(g.actionMask);
    allowedActions = decodeActionMask(validMask);
  } catch (err) {
    return fail('invalid_action_mask', err instanceof Error ? err.message : String(err));
  }

  if (
    typeof g.issuedAt !== 'number' ||
    !Number.isSafeInteger(g.issuedAt) ||
    g.issuedAt <= 0 ||
    typeof g.expiresAt !== 'number' ||
    !Number.isSafeInteger(g.expiresAt) ||
    g.expiresAt <= g.issuedAt
  ) {
    return fail('invalid_ttl', 'Session grant issuedAt/expiresAt timestamps are invalid.');
  }

  const computedTtl = g.expiresAt - g.issuedAt;
  try {
    assertValidSessionTtl(computedTtl);
    if (g.ttlSeconds !== computedTtl) {
      return fail('invalid_ttl', 'Session grant ttlSeconds does not match expiresAt - issuedAt.');
    }
  } catch (err) {
    return fail('invalid_ttl', err instanceof Error ? err.message : String(err));
  }

  let maxActions: number;
  try {
    maxActions = normalizeMaxActions(g.maxActions);
  } catch (err) {
    return fail('invalid_max_actions', err instanceof Error ? err.message : String(err));
  }

  const pdaInfo = deriveSessionGrantPda(managerPk, sessionPk, programPk);
  if (g.pda !== pdaInfo.pdaBase58 || g.pdaBump !== pdaInfo.bump) {
    return fail('pda_mismatch', 'Session grant PDA does not match deterministic ["session", manager, sessionKey] derivation.');
  }

  const expectedSessionId = computeSessionId({
    version: SESSION_GRANT_VERSION,
    domain: SESSION_GRANT_DOMAIN,
    cluster,
    programId: programPk.toBase58(),
    pda: pdaInfo.pdaBase58,
    manager: managerPk.toBase58(),
    sessionKey: sessionPk.toBase58(),
    actionMask: validMask,
    issuedAt: g.issuedAt,
    expiresAt: g.expiresAt,
    maxActions,
  });
  if (g.sessionId !== expectedSessionId) {
    return fail('session_id_mismatch', 'Session grant sessionId does not match canonical grant fields.');
  }

  if (g.revoked === true) {
    return fail('revoked', 'Session grant has been revoked.');
  }
  if (g.revoked !== false) {
    return fail('invalid_shape', 'Session grant revoked flag must be boolean.');
  }

  const nowSec = options.nowSec ?? Math.floor(Date.now() / 1000);
  if (typeof nowSec !== 'number' || !Number.isFinite(nowSec) || nowSec <= 0) {
    return fail('invalid_ttl', 'Evaluation timestamp nowSec must be a positive finite number.');
  }
  if (nowSec < g.issuedAt || g.expiresAt - nowSec > MAX_SESSION_TTL_SECONDS) {
    return fail(
      'invalid_ttl',
      'Session grant timestamp drifted backward or remaining lifetime exceeds MAX_SESSION_TTL_SECONDS.',
    );
  }
  if (isSessionExpired({ issuedAt: g.issuedAt, expiresAt: g.expiresAt }, nowSec)) {
    return fail('expired', 'Session grant has expired.');
  }

  if (options.requireSignature) {
    if (typeof g.signature !== 'string' || (g.signatureScheme !== 'ed25519' && g.signatureScheme !== 'hmac-sha256')) {
      return fail('signature_required', 'Session grant signature is required.');
    }
  }

  if (options.hmacSecret !== undefined) {
    if (g.signatureScheme !== 'hmac-sha256' || typeof g.signature !== 'string' || !HEX_64_RE.test(g.signature)) {
      return fail('invalid_signature', 'Missing or malformed HMAC-SHA256 session grant signature.');
    }
    const expectedMac = hmacSha256HexSync(
      buildCanonicalSessionGrantMessage({
        version: SESSION_GRANT_VERSION,
        domain: SESSION_GRANT_DOMAIN,
        cluster,
        programId: programPk.toBase58(),
        pda: pdaInfo.pdaBase58,
        manager: managerPk.toBase58(),
        sessionKey: sessionPk.toBase58(),
        actionMask: validMask,
        issuedAt: g.issuedAt,
        expiresAt: g.expiresAt,
        maxActions,
      }),
      options.hmacSecret,
    );
    if (!constantTimeEqualStrings(expectedMac, g.signature.toLowerCase())) {
      return fail('invalid_signature', 'HMAC-SHA256 session grant signature verification failed.');
    }
  }

  return Object.freeze({
    valid: true,
    reason: 'valid',
    remainingTtlSeconds: Math.min(MAX_SESSION_TTL_SECONDS, Math.max(0, Math.floor(g.expiresAt - nowSec))),
    allowedActions,
  });
}

// ─── Action Envelopes (Ephemeral Session Signing & Verification) ─────────────

export function createActionEnvelope(input: CreateActionEnvelopeInput): SessionActionEnvelope {
  const { grant, actionBit, nonce, payload, hmacSecret } = input;
  if (!grant || typeof grant !== 'object') {
    throw new SessionKeyError('INVALID_GRANT', 'Action envelope requires a valid session grant object.');
  }
  assertDevnetCluster(grant.cluster);
  if (grant.rpcUrl !== undefined) {
    validateDevnetRpcUrl(grant.rpcUrl);
  }
  const issuedAt = normalizeUnixSeconds(
    input.issuedAt === undefined ? Math.floor(Date.now() / 1000) : input.issuedAt,
    'issuedAt',
  );
  if (grant && typeof grant === 'object' && typeof grant.issuedAt === 'number' && issuedAt < grant.issuedAt) {
    throw new SessionKeyError(
      'INVALID_TIMESTAMP',
      'Action envelope issuedAt cannot precede session grant issuedAt.',
    );
  }
  const validBit = assertValidSingleActionBit(actionBit);
  if (grant && typeof grant === 'object' && grant.revoked) {
    throw new SessionKeyError(
      'SESSION_REVOKED',
      `Session ${grant.sessionId ?? '<unknown>'} has been revoked and cannot execute actions.`,
    );
  }
  if (grant && typeof grant === 'object' && isSessionExpired(grant, issuedAt)) {
    throw new SessionKeyError(
      'SESSION_EXPIRED',
      `Session ${grant.sessionId ?? '<unknown>'} has expired and cannot execute actions.`,
    );
  }
  if (!canExecuteAction(grant, validBit, issuedAt)) {
    throw new SessionKeyError(
      'ACTION_NOT_PERMITTED',
      `Session ${grant?.sessionId ?? '<unknown>'} cannot execute action bit ${validBit}.`,
    );
  }
  validateNonceFormat(nonce);

  const base = {
    version: SESSION_GRANT_VERSION,
    domain: SESSION_ACTION_DOMAIN,
    sessionId: grant.sessionId,
    cluster: grant.cluster,
    manager: grant.manager,
    sessionKey: grant.sessionKey,
    actionBit: validBit,
    actionName: getActionNameFromBit(validBit),
    nonce,
    issuedAt,
    payloadHash: hashSessionPayloadSync(payload),
  };

  if (hmacSecret !== undefined) {
    const signature = hmacSha256HexSync(buildCanonicalActionEnvelopeMessage(base), hmacSecret);
    return Object.freeze({ ...base, signatureScheme: 'hmac-sha256', signature });
  }

  return Object.freeze(base);
}

export async function signActionEnvelope(
  envelope: SessionActionEnvelope,
  signer: SessionSigner,
): Promise<SessionActionEnvelope> {
  if (!envelope || typeof envelope !== 'object') {
    throw new SessionKeyError('INVALID_GRANT', 'Action envelope must be an object.');
  }
  assertDevnetCluster(envelope.cluster);
  assertValidSingleActionBit(envelope.actionBit);
  validateNonceFormat(envelope.nonce);
  const canonical = buildCanonicalActionEnvelopeMessage(envelope);
  if (signer.scheme === 'hmac-sha256') {
    const signature = hmacSha256HexSync(canonical, signer.secret);
    return Object.freeze({ ...envelope, signatureScheme: 'hmac-sha256', signature });
  }
  if (signer.scheme === 'ed25519') {
    const signature = await signEd25519Hex(canonical, signer.secretKey);
    return Object.freeze({ ...envelope, signatureScheme: 'ed25519', signature });
  }
  throw new SessionKeyError('INVALID_SIGNER', 'Unsupported action envelope signature scheme.');
}

export async function verifyActionEnvelope(
  envelope: SessionActionEnvelope,
  grant: SessionGrant,
  verifier: SessionVerifier,
  nowSec: number = Math.floor(Date.now() / 1000),
): Promise<boolean> {
  if (
    !envelope ||
    typeof envelope !== 'object' ||
    !grant ||
    typeof grant !== 'object' ||
    typeof envelope.signature !== 'string'
  ) {
    return false;
  }
  try {
    assertDevnetCluster(envelope.cluster);
    assertDevnetCluster(grant.cluster);
    if (grant.rpcUrl !== undefined) {
      validateDevnetRpcUrl(grant.rpcUrl);
    }
  } catch {
    return false;
  }
  if (
    envelope.version !== SESSION_GRANT_VERSION ||
    envelope.domain !== SESSION_ACTION_DOMAIN ||
    envelope.sessionId !== grant.sessionId ||
    envelope.cluster !== grant.cluster ||
    envelope.manager !== grant.manager ||
    envelope.sessionKey !== grant.sessionKey
  ) {
    return false;
  }
  if (
    typeof envelope.issuedAt !== 'number' ||
    !Number.isSafeInteger(envelope.issuedAt) ||
    envelope.issuedAt < grant.issuedAt ||
    envelope.issuedAt >= grant.expiresAt ||
    envelope.issuedAt > nowSec
  ) {
    return false;
  }
  if (!canExecuteAction(grant, envelope.actionBit, nowSec)) {
    return false;
  }
  if (envelope.signatureScheme !== verifier.scheme) {
    return false;
  }
  try {
    validateNonceFormat(envelope.nonce);
  } catch {
    return false;
  }

  const canonical = buildCanonicalActionEnvelopeMessage(envelope);
  if (verifier.scheme === 'hmac-sha256') {
    if (!HEX_64_RE.test(envelope.signature)) return false;
    try {
      await ensureNodeTimingSafeEqualAsync();
      const expected = hmacSha256HexSync(canonical, verifier.secret);
      return constantTimeEqualStrings(expected, envelope.signature.toLowerCase());
    } catch {
      return false;
    }
  }
  if (verifier.scheme === 'ed25519') {
    const targetPubkey = verifier.publicKey ?? grant.sessionKey;
    return verifyEd25519Hex(canonical, envelope.signature, targetPubkey);
  }
  return false;
}

// ─── Explicit Nonce / Replay Protection Tracker ──────────────────────────────

export function validateNonceFormat(nonce: unknown): SessionNonce {
  if (typeof nonce === 'number') {
    if (!Number.isSafeInteger(nonce) || nonce < 1) {
      throw new SessionKeyError(
        'INVALID_NONCE',
        'Numeric session nonce must be a positive safe integer (>= 1).',
      );
    }
    return nonce;
  }
  if (typeof nonce === 'string') {
    const trimmed = nonce.trim();
    if (!STRING_NONCE_RE.test(trimmed) || trimmed !== nonce) {
      throw new SessionKeyError(
        'INVALID_NONCE',
        'String session nonce must be 1-128 ASCII chars matching [A-Za-z0-9._:-].',
      );
    }
    return trimmed;
  }
  throw new SessionKeyError('INVALID_NONCE', 'Session nonce must be a positive integer or ASCII string.');
}

interface SessionNonceBucket {
  highestNumericNonce: number;
  seenStringNonces: Set<string>;
  totalConsumed: number;
}

export interface SessionNonceTrackerOptions {
  maxSessions?: number;
  maxStringNoncesPerSession?: number;
}

const CANONICAL_POSITIVE_INT_RE = /^[1-9]\d*$/;

function parseCanonicalPositiveIntString(value: string): number | null {
  if (!CANONICAL_POSITIVE_INT_RE.test(value)) return null;
  const parsed = Number(value);
  return Number.isSafeInteger(parsed) && String(parsed) === value ? parsed : null;
}

/**
 * Bounded-memory anti-replay nonce tracker supporting:
 *  - Strictly monotonic positive integer nonces (`nonce > highestNumericNonce`),
 *    which prevent both exact replay and older rollback replay in O(1) memory.
 *  - Unique bounded ASCII string nonces (rejects duplicates; fails closed when cap reached).
 *  - Bounded-LRU session table so untrusted callers cannot exhaust memory.
 */
export class SessionNonceTracker {
  private readonly maxSessions: number;
  private readonly maxStringNoncesPerSession: number;
  private readonly sessions: Map<string, SessionNonceBucket>;

  constructor(options: SessionNonceTrackerOptions = {}) {
    this.maxSessions =
      typeof options.maxSessions === 'number' && Number.isInteger(options.maxSessions) && options.maxSessions >= 1
        ? Math.min(50_000, options.maxSessions)
        : 4_096;
    this.maxStringNoncesPerSession =
      typeof options.maxStringNoncesPerSession === 'number' &&
      Number.isInteger(options.maxStringNoncesPerSession) &&
      options.maxStringNoncesPerSession >= 1
        ? Math.min(10_000, options.maxStringNoncesPerSession)
        : 512;
    this.sessions = new Map();
  }

  /**
   * Non-mutating validation check for a session nonce.
   * Performs the exact same format, monotonic, replay, and capacity checks as `consume()`
   * without mutating tracker state or evicting LRU buckets, so callers can fail closed on
   * downstream quota/rate-limit checks without burning valid nonces.
   */
  public peek(sessionId: string, nonce: SessionNonce): NonceConsumeResult {
    const normalizedId = typeof sessionId === 'string' ? sessionId.trim() : '';
    if (normalizedId.length === 0) {
      return {
        accepted: false,
        reason: 'invalid_nonce',
        error: 'sessionId must be a non-empty string.',
        highestNumericNonce: 0,
        seenCount: 0,
      };
    }

    const bucket = this.sessions.get(normalizedId);
    let validNonce: SessionNonce;
    try {
      validNonce = validateNonceFormat(nonce);
    } catch (err) {
      return {
        accepted: false,
        reason: 'invalid_nonce',
        error: err instanceof Error ? err.message : String(err),
        highestNumericNonce: bucket?.highestNumericNonce ?? 0,
        seenCount: bucket?.totalConsumed ?? 0,
      };
    }

    const highest = bucket?.highestNumericNonce ?? 0;
    const seenCount = bucket?.totalConsumed ?? 0;

    if (typeof validNonce === 'number') {
      if (validNonce <= highest) {
        return {
          accepted: false,
          reason: validNonce === highest ? 'nonce_replay' : 'nonce_not_monotonic',
          error: `Rejected non-monotonic or replayed numeric nonce ${validNonce} (last accepted: ${highest}).`,
          highestNumericNonce: highest,
          seenCount,
        };
      }
      if (bucket?.seenStringNonces.has(String(validNonce))) {
        return {
          accepted: false,
          reason: 'nonce_replay',
          error: `Rejected replayed nonce ${validNonce} (already consumed as string "${validNonce}").`,
          highestNumericNonce: highest,
          seenCount,
        };
      }
      return {
        accepted: true,
        reason: 'accepted',
        highestNumericNonce: highest,
        seenCount,
      };
    }

    if (bucket?.seenStringNonces.has(validNonce)) {
      return {
        accepted: false,
        reason: 'nonce_replay',
        error: `Rejected replayed nonce "${validNonce}".`,
        highestNumericNonce: highest,
        seenCount,
      };
    }

    const numericAlias = parseCanonicalPositiveIntString(validNonce);
    if (numericAlias !== null && numericAlias <= highest) {
      return {
        accepted: false,
        reason: numericAlias === highest ? 'nonce_replay' : 'nonce_not_monotonic',
        error: `Rejected non-monotonic or replayed numeric-string nonce "${validNonce}" (last accepted: ${highest}).`,
        highestNumericNonce: highest,
        seenCount,
      };
    }

    if (bucket && bucket.seenStringNonces.size >= this.maxStringNoncesPerSession) {
      return {
        accepted: false,
        reason: 'nonce_capacity_exceeded',
        error: `Session nonce capacity (${this.maxStringNoncesPerSession}) exceeded; rotate session.`,
        highestNumericNonce: highest,
        seenCount,
      };
    }

    return {
      accepted: true,
      reason: 'accepted',
      highestNumericNonce: highest,
      seenCount,
    };
  }

  public consume(sessionId: string, nonce: SessionNonce): NonceConsumeResult {
    const normalizedId = typeof sessionId === 'string' ? sessionId.trim() : '';
    if (normalizedId.length === 0) {
      return {
        accepted: false,
        reason: 'invalid_nonce',
        error: 'sessionId must be a non-empty string.',
        highestNumericNonce: 0,
        seenCount: 0,
      };
    }

    let validNonce: SessionNonce;
    try {
      validNonce = validateNonceFormat(nonce);
    } catch (err) {
      const existing = this.sessions.get(normalizedId);
      return {
        accepted: false,
        reason: 'invalid_nonce',
        error: err instanceof Error ? err.message : String(err),
        highestNumericNonce: existing?.highestNumericNonce ?? 0,
        seenCount: existing?.totalConsumed ?? 0,
      };
    }

    let bucket = this.sessions.get(normalizedId);
    if (!bucket) {
      while (this.sessions.size >= this.maxSessions) {
        const oldestKey = this.sessions.keys().next().value;
        if (oldestKey === undefined) break;
        this.sessions.delete(oldestKey);
      }
      bucket = {
        highestNumericNonce: 0,
        seenStringNonces: new Set(),
        totalConsumed: 0,
      };
      this.sessions.set(normalizedId, bucket);
    } else {
      // Refresh LRU position
      this.sessions.delete(normalizedId);
      this.sessions.set(normalizedId, bucket);
    }

    if (typeof validNonce === 'number') {
      if (validNonce <= bucket.highestNumericNonce) {
        return {
          accepted: false,
          reason: validNonce === bucket.highestNumericNonce ? 'nonce_replay' : 'nonce_not_monotonic',
          error: `Rejected non-monotonic or replayed numeric nonce ${validNonce} (last accepted: ${bucket.highestNumericNonce}).`,
          highestNumericNonce: bucket.highestNumericNonce,
          seenCount: bucket.totalConsumed,
        };
      }
      if (bucket.seenStringNonces.has(String(validNonce))) {
        return {
          accepted: false,
          reason: 'nonce_replay',
          error: `Rejected replayed nonce ${validNonce} (already consumed as string "${validNonce}").`,
          highestNumericNonce: bucket.highestNumericNonce,
          seenCount: bucket.totalConsumed,
        };
      }
      bucket.highestNumericNonce = validNonce;
      bucket.totalConsumed += 1;
      return {
        accepted: true,
        reason: 'accepted',
        highestNumericNonce: bucket.highestNumericNonce,
        seenCount: bucket.totalConsumed,
      };
    }

    if (bucket.seenStringNonces.has(validNonce)) {
      return {
        accepted: false,
        reason: 'nonce_replay',
        error: `Rejected replayed nonce "${validNonce}".`,
        highestNumericNonce: bucket.highestNumericNonce,
        seenCount: bucket.totalConsumed,
      };
    }

    const numericAlias = parseCanonicalPositiveIntString(validNonce);
    if (numericAlias !== null && numericAlias <= bucket.highestNumericNonce) {
      return {
        accepted: false,
        reason: numericAlias === bucket.highestNumericNonce ? 'nonce_replay' : 'nonce_not_monotonic',
        error: `Rejected non-monotonic or replayed numeric-string nonce "${validNonce}" (last accepted: ${bucket.highestNumericNonce}).`,
        highestNumericNonce: bucket.highestNumericNonce,
        seenCount: bucket.totalConsumed,
      };
    }

    if (bucket.seenStringNonces.size >= this.maxStringNoncesPerSession) {
      return {
        accepted: false,
        reason: 'nonce_capacity_exceeded',
        error: `Session nonce capacity (${this.maxStringNoncesPerSession}) exceeded; rotate session.`,
        highestNumericNonce: bucket.highestNumericNonce,
        seenCount: bucket.totalConsumed,
      };
    }

    bucket.seenStringNonces.add(validNonce);
    bucket.totalConsumed += 1;
    return {
      accepted: true,
      reason: 'accepted',
      highestNumericNonce: bucket.highestNumericNonce,
      seenCount: bucket.totalConsumed,
    };
  }

  public getState(sessionId: string): { highestNumericNonce: number; seenCount: number } {
    const normalizedId = typeof sessionId === 'string' ? sessionId.trim() : '';
    const bucket = normalizedId ? this.sessions.get(normalizedId) : undefined;
    return {
      highestNumericNonce: bucket?.highestNumericNonce ?? 0,
      seenCount: bucket?.totalConsumed ?? 0,
    };
  }

  public clearSession(sessionId: string): void {
    const normalizedId = typeof sessionId === 'string' ? sessionId.trim() : '';
    if (normalizedId) {
      this.sessions.delete(normalizedId);
    }
  }

  public clear(): void {
    this.sessions.clear();
  }

  public size(): number {
    return this.sessions.size;
  }
}
