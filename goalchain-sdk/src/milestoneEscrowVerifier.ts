/**
 * GoalChain Devnet Deterministic Milestone Escrow & Reward-Claim State-Machine Verifier
 * -------------------------------------------------------------------------------------
 * Pure, offline-testable deterministic SHA-256 canonical digest builder and fail-closed
 * state-machine verifier for Solana Devnet achievement-milestone escrow ledgers.
 *
 * Hard Guarantees:
 *  - Strictly Solana DEVNET ONLY (`cluster` / `network` === `"devnet"` strictly; rejects
 *    mainnet, mainnet-beta, testnet, localnet, and Unicode/ZWSP/homoglyph variants).
 *  - Zero-investment / zero-financial-return / zero-token-sale / zero-securities policy
 *    scanner across all string keys and values (NFKC, invisible format chars, combining
 *    marks, and Cyrillic / Greek / Armenian / small-caps homoglyph folding).
 *  - Monotonic achievement-milestone state machine with strict terminal states:
 *      Allowed ONLY: `pending -> verified`, `verified -> claimed`,
 *                    `pending -> expired`, `verified -> expired`.
 *      Terminal states (`claimed`, `expired`) cannot transition further.
 *  - Ledger-wide idempotency-key replay protection and duplicate reward-claim rejection.
 *  - Strict 64-char lowercase hex SHA-256 validation, strict canonical Solana Base58
 *    pubkey validation (32-44 Base58 chars, no 0/O/I/l, 32-byte PublicKey roundtrip),
 *    strict finite safe non-negative integer timestamps (monotonic non-decreasing per
 *    milestone), and strict u64 BigInt bounds `[0n, 2^64 - 1]`.
 *  - Single-read TOCTOU-safe snapshotting with Proxy, getter/setter accessor, Symbol-key,
 *    non-plain-object, sparse-array, and prototype-pollution rejection.
 *  - Deterministic SHA-256 canonical digest powered by Node's `node:crypto`
 *    (`createHash('sha256')` & `timingSafeEqual`) with explicit domain separation.
 */

import { SOLANA_GENESIS_HASHES, validatePublicKey } from './networkGuard.js';
import {
  assertStrictDevnetRpcUrl,
  compareUtf8Codepoints,
} from './leaderboardVerifier.js';

// ─── Node Built-in Bindings (`node:crypto`, `node:util`) ─────────────────────

interface NodeCryptoHash {
  update(data: string | Uint8Array): NodeCryptoHash;
  digest(encoding: 'hex'): string;
}

interface NodeCryptoModule {
  createHash(algorithm: string): NodeCryptoHash;
  timingSafeEqual(a: Uint8Array, b: Uint8Array): boolean;
}

interface NodeUtilTypes {
  isProxy?: (value: unknown) => boolean;
  isMap?: (value: unknown) => boolean;
  isSet?: (value: unknown) => boolean;
  isWeakMap?: (value: unknown) => boolean;
  isWeakSet?: (value: unknown) => boolean;
  isDate?: (value: unknown) => boolean;
  isRegExp?: (value: unknown) => boolean;
  isPromise?: (value: unknown) => boolean;
  isNativeError?: (value: unknown) => boolean;
  isArrayBufferView?: (value: unknown) => boolean;
  isAnyArrayBuffer?: (value: unknown) => boolean;
  isBoxedPrimitive?: (value: unknown) => boolean;
  isArgumentsObject?: (value: unknown) => boolean;
  isGeneratorObject?: (value: unknown) => boolean;
  isMapIterator?: (value: unknown) => boolean;
  isSetIterator?: (value: unknown) => boolean;
  isModuleNamespaceObject?: (value: unknown) => boolean;
  isExternal?: (value: unknown) => boolean;
  isCryptoKey?: (value: unknown) => boolean;
  isKeyObject?: (value: unknown) => boolean;
}

interface NodeUtilModule {
  types?: NodeUtilTypes;
}

const TEXT_ENCODER = new TextEncoder();
let cachedNodeCrypto: NodeCryptoModule | undefined;
let cachedNodeUtil: NodeUtilModule | null | undefined;

function getNodeCrypto(): NodeCryptoModule {
  if (cachedNodeCrypto) {
    return cachedNodeCrypto;
  }
  const g = globalThis as {
    process?: { getBuiltinModule?: (id: string) => unknown };
  };
  const mod = g.process?.getBuiltinModule?.('node:' + 'crypto') as NodeCryptoModule | undefined;
  if (!mod || typeof mod.createHash !== 'function' || typeof mod.timingSafeEqual !== 'function') {
    throw new MilestoneEscrowError(
      'INVALID_INPUT',
      'Node.js built-in crypto module (node:crypto) is required for deterministic SHA-256 milestone escrow verification.',
    );
  }
  cachedNodeCrypto = mod;
  return mod;
}

function getNodeUtilTypes(): NodeUtilTypes | undefined {
  if (cachedNodeUtil === undefined) {
    const g = globalThis as {
      process?: { getBuiltinModule?: (id: string) => unknown };
    };
    const mod = g.process?.getBuiltinModule?.('node:' + 'util') as NodeUtilModule | undefined;
    cachedNodeUtil = mod ?? null;
  }
  return cachedNodeUtil?.types;
}

function isProxyValue(value: unknown): boolean {
  if (value === null || (typeof value !== 'object' && typeof value !== 'function')) {
    return false;
  }
  return Boolean(getNodeUtilTypes()?.isProxy?.(value));
}

/**
 * Detects exotic built-in objects (Map, Set, WeakMap, WeakSet, Date, RegExp, Promise,
 * TypedArray/DataView/ArrayBuffer, boxed primitives, native Errors, arguments, iterators,
 * generators, CryptoKey, KeyObject, etc.) even when their prototype has been spoofed via
 * `Object.setPrototypeOf(exotic, Object.prototype)` or `Object.setPrototypeOf(exotic, null)`.
 */
function isExoticBuiltinObject(value: object): boolean {
  const types = getNodeUtilTypes();
  if (!types) {
    return false;
  }
  return Boolean(
    types.isMap?.(value) ||
      types.isSet?.(value) ||
      types.isWeakMap?.(value) ||
      types.isWeakSet?.(value) ||
      types.isDate?.(value) ||
      types.isRegExp?.(value) ||
      types.isPromise?.(value) ||
      types.isNativeError?.(value) ||
      types.isArrayBufferView?.(value) ||
      types.isAnyArrayBuffer?.(value) ||
      types.isBoxedPrimitive?.(value) ||
      types.isArgumentsObject?.(value) ||
      types.isGeneratorObject?.(value) ||
      types.isMapIterator?.(value) ||
      types.isSetIterator?.(value) ||
      types.isModuleNamespaceObject?.(value) ||
      types.isExternal?.(value) ||
      types.isCryptoKey?.(value) ||
      types.isKeyObject?.(value),
  );
}

function sha256HexUtf8(data: string): string {
  return getNodeCrypto().createHash('sha256').update(TEXT_ENCODER.encode(data)).digest('hex');
}

function constantTimeHexEqual(a: string, b: string): boolean {
  if (typeof a !== 'string' || typeof b !== 'string') {
    return false;
  }
  if (!SHA256_HEX_RE.test(a) || !SHA256_HEX_RE.test(b)) {
    return false;
  }
  const bytesA = TEXT_ENCODER.encode(a);
  const bytesB = TEXT_ENCODER.encode(b);
  if (bytesA.byteLength !== bytesB.byteLength) {
    return false;
  }
  return getNodeCrypto().timingSafeEqual(bytesA, bytesB);
}

// ─── Protocol Constants ──────────────────────────────────────────────────────

export const MILESTONE_ESCROW_SCHEMA_VERSION = '1.0.0' as const;
export const MILESTONE_ESCROW_CLUSTER = 'devnet' as const;
export const MILESTONE_ESCROW_DIGEST_DOMAIN = 'goalchain:devnet-milestone-escrow:v1' as const;

export const MILESTONE_ESCROW_STATES = Object.freeze([
  'pending',
  'verified',
  'claimed',
  'expired',
] as const);

export const MILESTONE_ESCROW_TERMINAL_STATES = Object.freeze([
  'claimed',
  'expired',
] as const);

export const MILESTONE_ESCROW_MIN_U64 = 0n;
export const MILESTONE_ESCROW_MAX_U64 = (1n << 64n) - 1n;

export const MILESTONE_ESCROW_MAX_MILESTONES = 10_000 as const;
export const MILESTONE_ESCROW_MAX_TRANSITIONS = 50_000 as const;
export const MILESTONE_ESCROW_MAX_METADATA_DEPTH = 8 as const;
export const MILESTONE_ESCROW_MAX_METADATA_KEYS = 64 as const;
export const MILESTONE_ESCROW_MAX_METADATA_ARRAY_LENGTH = 128 as const;
export const MILESTONE_ESCROW_MAX_METADATA_NODES = 512 as const;
export const MILESTONE_ESCROW_MAX_STRING_LENGTH = 1_024 as const;
export const MILESTONE_ESCROW_MAX_IDENTIFIER_LENGTH = 128 as const;
export const MILESTONE_ESCROW_MAX_IDEMPOTENCY_KEY_LENGTH = 128 as const;

// ─── Types & Errors ──────────────────────────────────────────────────────────

export type MilestoneCluster = typeof MILESTONE_ESCROW_CLUSTER;
export type MilestoneState = (typeof MILESTONE_ESCROW_STATES)[number];
export type MilestoneTerminalState = (typeof MILESTONE_ESCROW_TERMINAL_STATES)[number];
export type MilestoneU64Input = bigint | number | string;

export type CanonicalMilestoneMetadataPrimitive = string | number | boolean | bigint | null;
export type CanonicalMilestoneMetadataValue =
  | CanonicalMilestoneMetadataPrimitive
  | readonly CanonicalMilestoneMetadataValue[]
  | { readonly [key: string]: CanonicalMilestoneMetadataValue };

export type MilestoneEscrowFindingSeverity = 'P0' | 'P1' | 'P2';

export type MilestoneEscrowFindingCode =
  | 'INVALID_INPUT'
  | 'SCHEMA_VERSION_MISMATCH'
  | 'NON_DEVNET_NETWORK'
  | 'FINANCIAL_LANGUAGE_VIOLATION'
  | 'ACCESSOR_PROPERTY_REJECTED'
  | 'SYMBOL_KEY_REJECTED'
  | 'PROTOTYPE_POLLUTION_REJECTED'
  | 'PROXY_OBJECT_REJECTED'
  | 'INVALID_PUBKEY'
  | 'INVALID_HASH_FORMAT'
  | 'INVALID_TIMESTAMP'
  | 'INVALID_EXPIRY_WINDOW'
  | 'TIMESTAMP_BEFORE_CREATION'
  | 'TIMESTAMP_REGRESSION'
  | 'TIMESTAMP_OUT_OF_BOUNDS'
  | 'BIGINT_BOUNDS_VIOLATION'
  | 'ZERO_REWARD_LAMPORTS'
  | 'REWARD_LAMPORTS_MISMATCH'
  | 'REWARD_OVERFLOW'
  | 'DUPLICATE_MILESTONE_ID'
  | 'UNKNOWN_MILESTONE_ID'
  | 'INVALID_INITIAL_STATE'
  | 'INVALID_STATE'
  | 'INVALID_STATE_TRANSITION'
  | 'TERMINAL_STATE_TRANSITION'
  | 'DUPLICATE_CLAIM_REJECTED'
  | 'INVALID_IDEMPOTENCY_KEY'
  | 'DUPLICATE_IDEMPOTENCY_KEY'
  | 'MISSING_VERIFIER_REFERENCE'
  | 'PROOF_HASH_MISMATCH'
  | 'VERIFY_AFTER_EXPIRY'
  | 'CLAIM_AFTER_EXPIRY'
  | 'PREMATURE_EXPIRY'
  | 'CLAIMANT_PUBKEY_MISMATCH'
  | 'LEDGER_ID_MISMATCH'
  | 'ESCROW_PUBKEY_MISMATCH'
  | 'AUTHORITY_PUBKEY_MISMATCH'
  | 'LEDGER_DIGEST_MISMATCH'
  | 'INVALID_METADATA';

export class MilestoneEscrowError extends Error {
  public readonly code: MilestoneEscrowFindingCode;
  public readonly field?: string;
  public readonly details?: Readonly<Record<string, unknown>>;

  constructor(
    code: MilestoneEscrowFindingCode,
    message: string,
    field?: string,
    details?: Record<string, unknown>,
  ) {
    super(message);
    this.name = 'MilestoneEscrowError';
    this.code = code;
    this.field = field;
    if (details && typeof details === 'object') {
      const safe = Object.create(null) as Record<string, unknown>;
      for (const k of Object.getOwnPropertyNames(details)) {
        if (isForbiddenProtoKey(k)) continue;
        safe[k] = details[k];
      }
      this.details = Object.freeze(safe);
    }
  }
}

export interface MilestoneDefinitionInput {
  readonly milestoneId: string;
  readonly title: string;
  readonly description?: string;
  readonly achievementKey?: string;
  readonly rewardLamports: MilestoneU64Input;
  readonly createdAtMs: number;
  readonly expiresAtMs: number;
  readonly claimantPubkey?: string;
  readonly proofCommitmentSha256?: string;
  readonly initialState?: MilestoneState | string;
  readonly cluster?: string;
  readonly network?: string;
  readonly metadata?: Readonly<Record<string, unknown>>;
}

export interface MilestoneTransitionInput {
  readonly idempotencyKey: string;
  readonly milestoneId: string;
  readonly fromState: MilestoneState | string;
  readonly toState: MilestoneState | string;
  readonly timestampMs: number;
  readonly proofHashSha256?: string;
  readonly verifierPubkey?: string;
  readonly verifierRef?: string;
  readonly claimantPubkey?: string;
  readonly rewardLamports?: MilestoneU64Input;
  readonly claimProofSha256?: string;
  readonly reason?: string;
  readonly cluster?: string;
  readonly network?: string;
  readonly metadata?: Readonly<Record<string, unknown>>;
}

export interface MilestoneEscrowLedgerInput {
  readonly schemaVersion?: string;
  readonly ledgerId: string;
  readonly cluster?: MilestoneCluster | string;
  readonly network?: MilestoneCluster | string;
  readonly rpcUrl?: string;
  readonly escrowPubkey: string;
  readonly authorityPubkey: string;
  readonly title?: string;
  readonly description?: string;
  readonly milestones: readonly MilestoneDefinitionInput[];
  readonly transitions: readonly MilestoneTransitionInput[];
  readonly ledgerDigestSha256?: string;
}

export interface VerifyMilestoneEscrowOptions {
  readonly expectedLedgerId?: string;
  readonly expectedEscrowPubkey?: string;
  readonly expectedAuthorityPubkey?: string;
  readonly expectedLedgerDigestSha256?: string;
  readonly minTimestampMs?: number;
  readonly maxTimestampMs?: number;
  readonly requireGlobalMonotonicTimestamps?: boolean;
}

export interface MilestoneEscrowFinding {
  readonly code: MilestoneEscrowFindingCode;
  readonly severity: MilestoneEscrowFindingSeverity;
  readonly field: string;
  readonly milestoneId?: string;
  readonly transitionIndex?: number;
  readonly message: string;
  readonly details?: Readonly<Record<string, unknown>>;
}

export interface MilestoneEscrowVerificationReport {
  readonly ok: boolean;
  readonly verdict: 'PASS' | 'FAIL';
  readonly schemaVersion: string | null;
  readonly cluster: string | null;
  readonly network: string | null;
  readonly ledgerId: string | null;
  readonly escrowPubkey: string | null;
  readonly authorityPubkey: string | null;
  readonly milestoneCount: number;
  readonly transitionCount: number;
  readonly finalStates: Readonly<Record<string, MilestoneState>>;
  readonly totalEscrowLamports: bigint;
  readonly totalClaimedLamports: bigint;
  readonly totalExpiredLamports: bigint;
  readonly ledgerDigestSha256: string | null;
  readonly findings: readonly MilestoneEscrowFinding[];
}

// ─── Unicode, Homoglyph, Prototype-Pollution & Policy Guardrails ─────────────

const VALID_STATE_SET = new Set<string>(MILESTONE_ESCROW_STATES);
const TERMINAL_STATE_SET = new Set<string>(MILESTONE_ESCROW_TERMINAL_STATES);

const FORBIDDEN_PROTO_KEYS = new Set<string>([
  '__proto__',
  'constructor',
  'prototype',
  '__definegetter__',
  '__definesetter__',
  '__lookupgetter__',
  '__lookupsetter__',
]);

const FORBIDDEN_PROTO_ALNUM = new Set<string>([
  'constructor',
  'prototype',
  'definegetter',
  'definesetter',
  'lookupgetter',
  'lookupsetter',
]);

const INVISIBLE_FORMAT_REPLACE_RE =
  /[\p{Cf}\u00AD\u034F\u061C\u115F\u1160\u17B4\u17B5\u180B-\u180E\u200B-\u200F\u202A-\u202E\u2060-\u206F\u2800\u3164\uFE00-\uFE0F\uFEFF\uFFA0\uFFF9-\uFFFB\u{E0000}-\u{E007F}\u{E0100}-\u{E01EF}]/gu;
const INVISIBLE_FORMAT_TEST_RE =
  /[\p{Cf}\u00AD\u034F\u061C\u115F\u1160\u17B4\u17B5\u180B-\u180E\u200B-\u200F\u202A-\u202E\u2060-\u206F\u2800\u3164\uFE00-\uFE0F\uFEFF\uFFA0\uFFF9-\uFFFB\u{E0000}-\u{E007F}\u{E0100}-\u{E01EF}]/u;
const EXOTIC_WHITESPACE_RE = /[\u00A0\u1680\u2000-\u200A\u202F\u205F\u3000]/;
const EXOTIC_NARROW_SPACE_OR_CTRL_REPLACE_RE =
  /[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F-\u009F\u2000-\u200A\u202F\u205F]/g;
const CONTROL_CHAR_RE = /[\u0000-\u001F\u007F-\u009F\u2028\u2029]/;
const CONTROL_CHAR_GLOBAL_RE = /[\u0000-\u001F\u007F-\u009F\u2028\u2029]/g;
const LONE_SURROGATE_RE =
  /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/;
const LONE_SURROGATE_GLOBAL_RE =
  /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/g;
const NON_ASCII_RE = /[^\x00-\x7F]/;

const SHA256_HEX_RE = /^[0-9a-f]{64}$/;
const BASE58_PUBKEY_RE = /^[1-9A-HJ-NP-Za-km-z]{32,44}$/;
const IDENTIFIER_RE = /^[A-Za-z0-9][A-Za-z0-9._:@/-]{0,127}$/;
const IDEMPOTENCY_KEY_RE = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/;
const CANONICAL_UINT_RE = /^(?:0|[1-9][0-9]{0,19})$/;

/**
 * Unified confusable homoglyph map covering Cyrillic, Greek, Armenian,
 * IPA/small-caps, stroked Latin, and Roman-numeral lookalikes.
 * Preserves ASCII case for uppercase lookalikes so camelCase boundary splitting stays intact.
 */
const HOMOGLYPH_MAP: ReadonlyMap<string, string> = new Map<string, string>([
  // Cyrillic lookalikes
  ['\u0430', 'a'], ['\u0410', 'A'],
  ['\u0432', 'b'], ['\u0412', 'B'],
  ['\u0441', 'c'], ['\u0421', 'C'],
  ['\u0501', 'd'], ['\u0500', 'D'],
  ['\u0435', 'e'], ['\u0415', 'E'], ['\u0451', 'e'], ['\u0401', 'E'], ['\u0454', 'e'], ['\u0404', 'E'],
  ['\u0511', 'e'], ['\u0510', 'E'], ['\u04D9', 'e'], ['\u04D8', 'E'],
  ['\u04D5', 'ae'],
  ['\u04BB', 'h'], ['\u04BA', 'H'], ['\u043D', 'h'], ['\u041D', 'H'],
  ['\u0456', 'i'], ['\u0406', 'I'], ['\u0457', 'i'], ['\u0407', 'I'], ['\u04CF', 'l'], ['\u04C0', 'I'],
  ['\u0458', 'j'], ['\u0408', 'J'],
  ['\u043A', 'k'], ['\u041A', 'K'],
  ['\u043C', 'm'], ['\u041C', 'M'],
  ['\u043E', 'o'], ['\u041E', 'O'], ['\u04E9', 'o'], ['\u04E8', 'O'],
  ['\u0440', 'p'], ['\u0420', 'P'],
  ['\u051B', 'q'], ['\u051A', 'Q'],
  ['\u0433', 'r'],
  ['\u0455', 's'], ['\u0405', 'S'],
  ['\u0442', 't'], ['\u0422', 'T'],
  ['\u0443', 'y'], ['\u0423', 'Y'], ['\u04AF', 'y'], ['\u04AE', 'Y'],
  ['\u0475', 'v'], ['\u0474', 'V'],
  ['\u051D', 'w'], ['\u051C', 'W'], ['\u0461', 'w'], ['\u0460', 'W'],
  ['\u0445', 'x'], ['\u0425', 'X'],
  // Greek lookalikes
  ['\u03B1', 'a'], ['\u0391', 'A'],
  ['\u03B2', 'b'], ['\u0392', 'B'],
  ['\u03B3', 'y'],
  ['\u03B5', 'e'], ['\u0395', 'E'], ['\u03F5', 'e'],
  ['\u03B6', 'z'], ['\u0396', 'Z'],
  ['\u0397', 'H'], ['\u03B7', 'n'],
  ['\u03B9', 'i'], ['\u0399', 'I'],
  ['\u03F3', 'j'], ['\u037F', 'J'],
  ['\u03BA', 'k'], ['\u039A', 'K'], ['\u03F0', 'k'],
  ['\u039C', 'M'], ['\u03BC', 'm'],
  ['\u039D', 'N'], ['\u03BD', 'v'],
  ['\u03BF', 'o'], ['\u039F', 'O'],
  ['\u03C1', 'p'], ['\u03A1', 'P'], ['\u03F1', 'p'],
  ['\u03F2', 'c'], ['\u03F9', 'C'],
  ['\u03C2', 's'],
  ['\u03C4', 't'], ['\u03A4', 'T'],
  ['\u03C5', 'u'], ['\u03A5', 'Y'], ['\u03D2', 'Y'],
  ['\u03C7', 'x'], ['\u03A7', 'X'],
  ['\u03C9', 'w'],
  // Armenian lookalikes
  ['\u0561', 'a'],
  ['\u0564', 'd'],
  ['\u0584', 'f'],
  ['\u0570', 'h'],
  ['\u0575', 'j'],
  ['\u056C', 'l'], ['\u0582', 'l'],
  ['\u0578', 'n'], ['\u057C', 'n'],
  ['\u0585', 'o'], ['\u0555', 'O'],
  ['\u0569', 'p'],
  ['\u0580', 'r'],
  ['\u054F', 'S'],
  ['\u057D', 'u'], ['\u054D', 'U'],
  ['\u057E', 'v'],
  ['\u0581', 'g'],
  ['\u0566', 'q'],
  // Cherokee Latin-identical lookalikes (UTS #39)
  ['\u13A0', 'D'], ['\u13A1', 'R'], ['\u13A2', 'T'], ['\u13A4', 'O'], ['\u13A5', 'i'],
  ['\u13AA', 'A'], ['\u13AB', 'J'], ['\u13AC', 'E'], ['\u13B7', 'M'], ['\u13BB', 'H'],
  ['\u13BE', 'G'], ['\u13C3', 'Z'], ['\u13CF', 'b'], ['\u13D5', 'S'], ['\u13D9', 'V'],
  ['\u13DE', 'L'], ['\u13DF', 'C'], ['\u13E2', 'P'], ['\u13E6', 'K'], ['\u13EB', 'W'],
  ['\u13F4', 'B'],
  // Latin extended / IPA / small-caps / Roman numeral lookalikes
  ['\u0131', 'i'], ['\u0130', 'I'], ['\u0268', 'i'], ['\u0197', 'I'],
  ['\u017F', 's'],
  ['\u0192', 'f'],
  ['\u00D8', 'O'], ['\u00F8', 'o'],
  ['\u0275', 'o'],
  ['\u0110', 'D'], ['\u0111', 'd'],
  ['\u0141', 'L'], ['\u0142', 'l'], ['\u023D', 'L'], ['\u019A', 'l'],
  ['\uA781', 'l'],
  ['\u00DF', 'ss'],
  ['\u00E6', 'ae'], ['\u00C6', 'AE'],
  ['\u0153', 'oe'], ['\u0152', 'OE'],
  ['\u0180', 'b'], ['\u023C', 'c'], ['\u0247', 'e'], ['\u025B', 'e'],
  ['\u01E5', 'g'], ['\u0127', 'h'], ['\u0249', 'j'], ['\u019E', 'n'],
  ['\u024D', 'r'], ['\u0167', 't'], ['\u0166', 'T'], ['\u0289', 'u'],
  ['\u024F', 'y'], ['\u024E', 'Y'], ['\u01B6', 'z'], ['\u01B5', 'Z'],
  ['\u0251', 'a'],
  ['\u0261', 'g'],
  ['\u0269', 'i'],
  ['\u028B', 'v'],
  ['\u1D00', 'a'], ['\u0299', 'b'], ['\u1D04', 'c'], ['\u1D05', 'd'], ['\u1D07', 'e'],
  ['\uA730', 'f'], ['\u0262', 'g'], ['\u029C', 'h'], ['\u026A', 'i'], ['\u1D0A', 'j'],
  ['\u1D0B', 'k'], ['\u029F', 'l'], ['\u1D0D', 'm'], ['\u0274', 'n'], ['\u1D0F', 'o'],
  ['\u1D18', 'p'], ['\uA7AF', 'q'], ['\u0280', 'r'], ['\uA731', 's'], ['\u1D1B', 't'],
  ['\u1D1C', 'u'], ['\u1D20', 'v'], ['\u1D21', 'w'], ['\u028F', 'y'], ['\u1D22', 'z'],
  ['\u2170', 'i'], ['\u217C', 'l'],
  ['\uFF04', '$'],
]);

function mapConfusableChar(ch: string): string {
  const repl = HOMOGLYPH_MAP.get(ch);
  if (repl !== undefined) {
    return repl;
  }
  const cp = ch.codePointAt(0);
  if (cp !== undefined) {
    // Squared / negative-circled / negative-squared Latin A-Z (not folded by NFKC)
    if (cp >= 0x1f130 && cp <= 0x1f149) {
      return String.fromCharCode(0x41 + (cp - 0x1f130));
    }
    if (cp >= 0x1f150 && cp <= 0x1f169) {
      return String.fromCharCode(0x41 + (cp - 0x1f150));
    }
    if (cp >= 0x1f170 && cp <= 0x1f189) {
      return String.fromCharCode(0x41 + (cp - 0x1f170));
    }
  }
  return ch;
}

interface FoldedPolicyForms {
  readonly folded: string;
  readonly spaced: string;
  readonly camelSplit: string;
  readonly collapsedSpelled: string;
  readonly perTokenCompact: string;
  readonly percentSpaced: string;
  readonly percentPerTokenCompact: string;
}

function buildFoldedForms(cleaned: string): FoldedPolicyForms {
  const nfkc = cleaned.normalize('NFKC');
  const strippedMarks = nfkc.normalize('NFD').replace(/\p{M}/gu, '');

  let mappedPreserveCase = '';
  for (const ch of strippedMarks) {
    mappedPreserveCase += mapConfusableChar(ch);
  }
  const finalMarksStripped = mappedPreserveCase.normalize('NFD').replace(/\p{M}/gu, '');
  const camelPreSplit = finalMarksStripped
    .replace(/([a-z])([A-Z])/g, '$1 $2')
    .replace(/([A-Z]+)([A-Z][a-z])/g, '$1 $2')
    .replace(/([a-zA-Z])(\d)/g, '$1 $2')
    .replace(/(\d)([a-zA-Z])/g, '$1 $2');

  const folded = finalMarksStripped.toLowerCase();
  const spaced = folded.replace(/[^a-z0-9]+/g, ' ').trim();
  const camelSplit = camelPreSplit.toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
  const collapsedSpelled = spaced.replace(
    /\b([a-z])(?:\s+([a-z])){2,}\b/g,
    (match) => match.replace(/\s+/g, ''),
  );
  const perTokenCompact = folded
    .split(/\s+/)
    .map((tok) => tok.replace(/[^a-z0-9]+/g, ''))
    .filter((tok) => tok.length > 0)
    .join(' ');

  const withPercentWord = folded.replace(/%/g, ' percent ');
  const percentSpaced = withPercentWord.replace(/[^a-z0-9]+/g, ' ').trim();
  const percentPerTokenCompact = withPercentWord
    .split(/\s+/)
    .map((tok) => tok.replace(/[^a-z0-9]+/g, ''))
    .filter((tok) => tok.length > 0)
    .join(' ');

  return {
    folded,
    spaced,
    camelSplit,
    collapsedSpelled,
    perTokenCompact,
    percentSpaced,
    percentPerTokenCompact,
  };
}

function foldPolicyText(raw: string): {
  readonly primary: FoldedPolicyForms;
  readonly exoticCollapsed: FoldedPolicyForms | null;
} {
  const withoutInvisible = raw.replace(INVISIBLE_FORMAT_REPLACE_RE, '');
  const primary = buildFoldedForms(withoutInvisible);
  const withoutExoticNarrow = withoutInvisible.replace(
    EXOTIC_NARROW_SPACE_OR_CTRL_REPLACE_RE,
    '',
  );
  const exoticCollapsed =
    withoutExoticNarrow !== withoutInvisible ? buildFoldedForms(withoutExoticNarrow) : null;
  return { primary, exoticCollapsed };
}

function isForbiddenProtoKey(key: string): boolean {
  const rawLower = key.trim().toLowerCase();
  if (FORBIDDEN_PROTO_KEYS.has(rawLower)) {
    return true;
  }
  const { primary, exoticCollapsed } = foldPolicyText(key);
  const candidates = exoticCollapsed ? [primary.folded, exoticCollapsed.folded] : [primary.folded];
  for (const folded of candidates) {
    const foldedTrim = folded.trim();
    if (FORBIDDEN_PROTO_KEYS.has(foldedTrim)) {
      return true;
    }
    const noSpaces = foldedTrim.replace(/\s+/g, '');
    if (FORBIDDEN_PROTO_KEYS.has(noSpaces)) {
      return true;
    }
    const alnumOnly = foldedTrim.replace(/[^a-z0-9]+/g, '');
    if (FORBIDDEN_PROTO_ALNUM.has(alnumOnly)) {
      return true;
    }
    if (alnumOnly === 'proto' && key.toLowerCase() !== 'proto') {
      return true;
    }
  }
  return false;
}

const NON_DEVNET_TEXT_RULES: ReadonlyArray<{
  readonly id: string;
  readonly rx: RegExp;
  readonly compactOnly?: boolean;
}> = Object.freeze([
  { id: 'mainnet_marker', rx: /\b(?:mainnet(?:[\s_-]*beta)?|main[\s_-]*net(?:[\s_-]*beta)?)\b/i },
  { id: 'testnet_marker', rx: /\b(?:testnet|test[\s_-]*net)\b/i },
  { id: 'localnet_marker', rx: /\b(?:localnet|local[\s_-]*net)\b/i },
  {
    id: 'non_devnet_genesis',
    rx: new RegExp(
      `(?:${SOLANA_GENESIS_HASHES.mainnetBeta}|${SOLANA_GENESIS_HASHES.testnet})`,
      'i',
    ),
  },
  {
    id: 'mainnet_rpc_host',
    rx: /\b(?:api\.solana\.com|api\.metaplex\.solana\.com|solana-api\.projectserum\.com|solana\.public-rpc\.com|solana-rpc\.publicnode\.com|solana\.llamarpc\.com|ssc-dao\.genesysgo\.net|solana\.drpc\.org|rpc\.helius\.xyz|rpc\.shyft\.to|rpc\.triton\.one|free\.rpcpool\.com|rpc\.ankr\.com\/solana(?![_-]devnet)(?:\/|$|\s|\?))\b/i,
  },
  {
    id: 'compact_non_devnet',
    rx: /(?:mainnetbeta|mainnet|testnet|localnet)/i,
    compactOnly: true,
  },
]);

const FINANCIAL_POLICY_RULES: ReadonlyArray<{
  readonly id: string;
  readonly rx: RegExp;
  readonly compactOnly?: boolean;
}> = Object.freeze([
  { id: 'roi', rx: /\b(?:roi|return\s+on\s+investment)\b/i },
  { id: 'apy_apr', rx: /\b(?:apy|apr|annual\s+percentage\s+(?:yield|rate))\b/i },
  {
    id: 'yield',
    rx: /\b(?:yield|yields|yielding|yielded|yield[\s_-]*farm(?:ing|er|s)?|staking[\s_-]*yield|token[\s_-]*yield)\b/i,
  },
  {
    id: 'profit',
    rx: /\b(?:profit|profits|profitable|profitability|profiteering|staking[\s_-]*profit(?:s|able)?|profit[\s_-]*shar(?:e|es|ing)|revenue[\s_-]*shar(?:e|es|ing)|rev[\s_-]*share|revshare|equity[\s_-]*share|reparto\s+de\s+(?:beneficios|ingresos|ganancias))\b/i,
  },
  {
    id: 'investment',
    rx: /\b(?:invest|invests|invested|investing|investor|investors|investment|investments|reinvest(?:s|ed|ing|ment|ments)?|inversi[oó]n(?:es)?|invertir|inversor(?:es)?)\b/i,
  },
  {
    id: 'securities',
    rx: /\b(?:securities|security\s+(?:token|tokens|offering|offerings|law|laws)|unregistered\s+security|financial\s+securit(?:y|ies)|investment\s+securit(?:y|ies)|investment\s+contract|howey\s+test|valores\s+financieros)\b/i,
  },
  { id: 'dividend', rx: /\b(?:dividend|dividends|dividendo|dividendos)\b/i },
  {
    id: 'financial_return',
    rx: /\b(?:guaranteed\s+(?:return|returns|profit|profits|gain|gains|income|yield|yields|payout|payouts)|risk[\s_-]*free\s+(?:return|returns|profit|profits|yield|income)|financial\s+(?:return|returns|gain|gains|yield|reward|rewards|advice|advisor|adviser)|(?:annual|monthly|weekly|daily|expected|projected|high)\s+returns?|\d+x\s*(?:return|returns|gain|gains|profit|profits)|\d+\s*(?:%|percent)\s+(?:return|returns|gain|gains|interest|payout|payouts)|(?:earn|compound|annual|monthly)\s+interest|interest\s+(?:rate|payout|payouts)|capital\s+(?:gain|gains|appreciation)|rendimientos?\s+(?:garantizados?|financieros?|pasivos?)|retornos?\s+(?:garantizados?|financieros?)|ganancias?\s+(?:garantizadas?|financieras?|pasivas?))\b/i,
  },
  {
    id: 'passive_income',
    rx: /\b(?:passive\s+(?:income|earnings?|revenue|returns?)|ingresos?\s+pasivos?)\b/i,
  },
  {
    id: 'token_sale',
    rx: /\b(?:token\s+(?:sale|sales|presale|pre\s+sale|launch\s+price)|coin\s+sale|presale|pre\s+sale|crowdsale|ico|ido|ieo|sto|private\s+sale|public\s+sale|seed\s+round|venta\s+de\s+tokens?|preventa)\b/i,
  },
  {
    id: 'monetary_payout',
    rx: /\b(?:staking\s+(?:reward|rewards|income|return|returns|apy|apr|roi)|liquidity\s+(?:pool|mining)|airdrop\s+(?:value|worth|valuation|payout|profit)|cash\s+out|cashout|(?:cash|fiat|usd|usdc|monetary)\s+(?:reward|rewards|payout|payouts|prize|prizes|gain|gains)|real\s+money|earn\s+money|make\s+money|buy\s+tokens?|sell\s+tokens?|trade\s+tokens?|shareholder|shareholders)\b/i,
  },
  {
    id: 'compact_financial_evasion',
    rx: /\b(?:guaranteedreturn|guaranteedreturns|guaranteedprofit|guaranteedprofits|guaranteedpayout|riskfreereturn|riskfreeprofit|financialreturn|financialreturns|financialadvice|financialadvisor|financialadviser|financialsecurity|financialsecurities|investmentreturn|investmentsecurity|investmentsecurities|returnoninvestment|passiveincome|tokensale|tokensales|tokenpresale|coinsale|presale|crowdsale|publicsale|privatesale|seedround|revenueshare|profitshare|equityshare|revshare|stakingprofit|stakingprofits|stakingyield|stakingreward|stakingrewards|tokenyield|yieldfarming|yieldfarm|liquiditypool|liquiditymining|airdropvalue|capitalgain|capitalgains|securities|securitytoken|securitytokens|securityoffering|unregisteredsecurity|investmentcontract|howeytest|dividend|dividends|investment|investments|investor|investors|reinvest|cashout|cashreward|cashrewards|cashpayout|cashpayouts|usdpayout|usdcpayout|fiatpayout|monetaryreward|monetarypayout|earnmoney|makemoney|realmoney|buytoken|buytokens|selltoken|selltokens|tradetoken|tradetokens|shareholder|shareholders|annualreturn|monthlyreturn|weeklyreturn|dailyreturn|expectedreturn|projectedreturn|highreturn|highreturns|earninterest|compoundinterest|interestrate|interestpayout|roi|apy|apr|ico|ido|ieo|sto|yield|profit)\b/i,
    compactOnly: true,
  },
  {
    id: 'compound_financial_token',
    rx: /(?:guaranteedreturn|guaranteedprofit|financialreturn|returnoninvestment|passiveincome|tokensale|tokenpresale|coinsale|presale|crowdsale|revenueshare|profitshare|revshare|stakingprofit|stakingyield|stakingreward|yieldfarm|liquiditypool|liquiditymining|securitytoken|securityoffering|investmentcontract|unregisteredsecurity|capitalgains|howeytest|dividend|cashout|shareholder)/i,
    compactOnly: true,
  },
]);

function matchesForms(
  forms: FoldedPolicyForms,
  rx: RegExp,
  compactOnly: boolean | undefined,
): boolean {
  if (compactOnly) {
    return (
      rx.test(forms.perTokenCompact) ||
      rx.test(forms.collapsedSpelled) ||
      rx.test(forms.camelSplit) ||
      rx.test(forms.percentPerTokenCompact)
    );
  }
  return (
    rx.test(forms.folded) ||
    rx.test(forms.spaced) ||
    rx.test(forms.camelSplit) ||
    rx.test(forms.collapsedSpelled) ||
    rx.test(forms.perTokenCompact) ||
    rx.test(forms.percentSpaced) ||
    rx.test(forms.percentPerTokenCompact)
  );
}

function scanNonDevnetText(raw: string): readonly string[] {
  const { primary, exoticCollapsed } = foldPolicyText(raw);
  const hits: string[] = [];
  for (const rule of NON_DEVNET_TEXT_RULES) {
    const matched =
      (!rule.compactOnly && rule.rx.test(raw)) ||
      matchesForms(primary, rule.rx, rule.compactOnly) ||
      (exoticCollapsed !== null && matchesForms(exoticCollapsed, rule.rx, rule.compactOnly));
    if (matched) {
      hits.push(rule.id);
    }
  }
  return hits;
}

function scanFinancialText(raw: string): readonly string[] {
  const { primary, exoticCollapsed } = foldPolicyText(raw);
  const hits: string[] = [];
  for (const rule of FINANCIAL_POLICY_RULES) {
    const matched =
      matchesForms(primary, rule.rx, rule.compactOnly) ||
      (exoticCollapsed !== null && matchesForms(exoticCollapsed, rule.rx, rule.compactOnly));
    if (matched) {
      hits.push(rule.id);
    }
  }
  return hits;
}

// ─── Single-Read TOCTOU-Safe Snapshotting ────────────────────────────────────

interface SnapshotBudget {
  nodes: number;
  readonly maxNodes: number;
  readonly maxDepth: number;
  readonly topLevelArrayLimits?: Readonly<Record<string, number>>;
  readonly metadataAtDepth?: number;
}

/**
 * Snapshots an untrusted JS object graph ONCE into null-prototype containers.
 * - Rejects Proxy instances (via `node:util` `types.isProxy`).
 * - Rejects non-plain prototypes and exotic built-ins.
 * - Rejects Symbol keys on every object and array.
 * - Inspects property descriptors BEFORE reading any value and rejects all
 *   getter/setter accessors (defeating TOCTOU property flipping).
 * - Rejects `__proto__`, `constructor`, `prototype`, and invisible/homoglyph
 *   obfuscated variants on every object and array.
 * - Rejects sparse arrays, non-index array properties, circular references,
 *   and excessive depth/node counts.
 */
function snapshotUntrustedRecord(
  value: unknown,
  fieldPath: string,
  budget: SnapshotBudget,
  depth: number,
  ancestors: Set<object>,
  maxKeysPerObject: number = MILESTONE_ESCROW_MAX_METADATA_KEYS,
): Record<string, unknown> {
  if (depth > budget.maxDepth) {
    throw new MilestoneEscrowError(
      'INVALID_INPUT',
      `${fieldPath} exceeds maximum nesting depth (${budget.maxDepth}).`,
      fieldPath,
    );
  }
  if (isProxyValue(value)) {
    throw new MilestoneEscrowError(
      'PROXY_OBJECT_REJECTED',
      `${fieldPath} must be a plain object (Proxy instances are rejected).`,
      fieldPath,
    );
  }
  if (value === null || typeof value !== 'object' || Array.isArray(value)) {
    throw new MilestoneEscrowError('INVALID_INPUT', `${fieldPath} must be a plain object.`, fieldPath);
  }
  const proto = Object.getPrototypeOf(value);
  if (proto !== Object.prototype && proto !== null) {
    throw new MilestoneEscrowError(
      'PROTOTYPE_POLLUTION_REJECTED',
      `${fieldPath} has an unsafe or custom prototype.`,
      fieldPath,
    );
  }
  if (ancestors.has(value)) {
    throw new MilestoneEscrowError(
      'INVALID_INPUT',
      `${fieldPath} contains a circular object reference.`,
      fieldPath,
    );
  }
  if (Object.getOwnPropertySymbols(value).length > 0) {
    throw new MilestoneEscrowError(
      'SYMBOL_KEY_REJECTED',
      `${fieldPath} must not contain Symbol keys.`,
      fieldPath,
    );
  }
  if (
    Object.prototype.toString.call(value) !== '[object Object]' ||
    isExoticBuiltinObject(value)
  ) {
    throw new MilestoneEscrowError(
      'PROTOTYPE_POLLUTION_REJECTED',
      `${fieldPath} must be a plain object (exotic built-in instances are rejected).`,
      fieldPath,
    );
  }

  const ownKeys = Object.getOwnPropertyNames(value);
  if (ownKeys.length > maxKeysPerObject) {
    throw new MilestoneEscrowError(
      'INVALID_INPUT',
      `${fieldPath} exceeds maximum allowed key count (${maxKeysPerObject}).`,
      fieldPath,
    );
  }

  const snap = Object.create(null) as Record<string, unknown>;
  ancestors.add(value);
  try {
    for (const key of ownKeys) {
      const safeKey = sanitizeDiagnosticString(key);
      const keyPath = `${fieldPath}.${safeKey}`;
      const desc = Object.getOwnPropertyDescriptor(value, key);
      if (!desc) {
        throw new MilestoneEscrowError(
          'INVALID_INPUT',
          `${keyPath} disappeared during single-read snapshotting (TOCTOU protection).`,
          keyPath,
        );
      }
      if (typeof desc.get === 'function' || typeof desc.set === 'function' || !('value' in desc)) {
        throw new MilestoneEscrowError(
          'ACCESSOR_PROPERTY_REJECTED',
          `${keyPath} uses a disallowed getter/setter accessor (TOCTOU protection).`,
          keyPath,
          { key: safeKey },
        );
      }
      if (isForbiddenProtoKey(key)) {
        throw new MilestoneEscrowError(
          'PROTOTYPE_POLLUTION_REJECTED',
          `${fieldPath} contains forbidden prototype-pollution key "${safeKey}".`,
          keyPath,
          { key: safeKey },
        );
      }
      if (!desc.enumerable) {
        throw new MilestoneEscrowError(
          'INVALID_INPUT',
          `${keyPath} uses a disallowed non-enumerable property.`,
          keyPath,
        );
      }
      budget.nodes += 1;
      if (budget.nodes > budget.maxNodes) {
        throw new MilestoneEscrowError(
          'INVALID_INPUT',
          `${fieldPath} exceeds maximum allowed node count (${budget.maxNodes}).`,
          fieldPath,
        );
      }
      const nextVal = desc.value;
      if (isProxyValue(nextVal)) {
        throw new MilestoneEscrowError(
          'PROXY_OBJECT_REJECTED',
          `${keyPath} must be a plain value (Proxy instances are rejected).`,
          keyPath,
        );
      }
      const topArrayLimit =
        depth === 0 &&
        budget.topLevelArrayLimits &&
        Object.prototype.hasOwnProperty.call(budget.topLevelArrayLimits, key)
          ? budget.topLevelArrayLimits[key]
          : undefined;
      if (topArrayLimit !== undefined && Array.isArray(nextVal)) {
        snap[key] = snapshotUntrustedArray(
          nextVal,
          keyPath,
          budget,
          depth + 1,
          ancestors,
          topArrayLimit,
        );
      } else if (
        budget.metadataAtDepth !== undefined &&
        depth === budget.metadataAtDepth &&
        key === 'metadata' &&
        nextVal !== null &&
        typeof nextVal === 'object' &&
        !Array.isArray(nextVal)
      ) {
        const metaBudget: SnapshotBudget = {
          nodes: 0,
          maxNodes: MILESTONE_ESCROW_MAX_METADATA_NODES + 8,
          maxDepth: MILESTONE_ESCROW_MAX_METADATA_DEPTH + 1,
        };
        snap[key] = snapshotUntrustedRecord(nextVal, keyPath, metaBudget, 0, ancestors);
      } else {
        snap[key] = snapshotUntrustedValue(nextVal, keyPath, budget, depth + 1, ancestors);
      }
    }
  } finally {
    ancestors.delete(value);
  }
  return snap;
}

function snapshotUntrustedArray(
  arr: unknown[],
  fieldPath: string,
  budget: SnapshotBudget,
  depth: number,
  ancestors: Set<object>,
  maxLength: number = MILESTONE_ESCROW_MAX_METADATA_ARRAY_LENGTH,
): unknown[] {
  if (depth > budget.maxDepth) {
    throw new MilestoneEscrowError(
      'INVALID_INPUT',
      `${fieldPath} exceeds maximum nesting depth (${budget.maxDepth}).`,
      fieldPath,
    );
  }
  if (isProxyValue(arr)) {
    throw new MilestoneEscrowError(
      'PROXY_OBJECT_REJECTED',
      `${fieldPath} must be a plain array (Proxy instances are rejected).`,
      fieldPath,
    );
  }
  if (Object.getPrototypeOf(arr) !== Array.prototype) {
    throw new MilestoneEscrowError(
      'PROTOTYPE_POLLUTION_REJECTED',
      `${fieldPath} array has an unsafe or mutated prototype.`,
      fieldPath,
    );
  }
  if (ancestors.has(arr)) {
    throw new MilestoneEscrowError(
      'INVALID_INPUT',
      `${fieldPath} contains a circular array reference.`,
      fieldPath,
    );
  }
  if (Object.getOwnPropertySymbols(arr).length > 0) {
    throw new MilestoneEscrowError(
      'SYMBOL_KEY_REJECTED',
      `${fieldPath} array must not contain Symbol keys.`,
      fieldPath,
    );
  }

  const lenDesc = Object.getOwnPropertyDescriptor(arr, 'length');
  if (
    !lenDesc ||
    typeof lenDesc.get === 'function' ||
    typeof lenDesc.set === 'function' ||
    !('value' in lenDesc)
  ) {
    throw new MilestoneEscrowError(
      'ACCESSOR_PROPERTY_REJECTED',
      `${fieldPath}.length uses a disallowed accessor (TOCTOU protection).`,
      `${fieldPath}.length`,
    );
  }
  const len = lenDesc.value;
  if (
    typeof len !== 'number' ||
    !Number.isInteger(len) ||
    !Number.isSafeInteger(len) ||
    len < 0 ||
    len > maxLength
  ) {
    throw new MilestoneEscrowError(
      'INVALID_INPUT',
      `${fieldPath} array exceeds maximum length (${maxLength}) or has invalid length.`,
      fieldPath,
    );
  }

  const rawItems: unknown[] = new Array(len);
  const seen = new Uint8Array(len);
  let foundCount = 0;

  for (const key of Object.getOwnPropertyNames(arr)) {
    const safeKey = sanitizeDiagnosticString(key);
    const desc = Object.getOwnPropertyDescriptor(arr, key);
    if (!desc) {
      throw new MilestoneEscrowError(
        'INVALID_INPUT',
        `${fieldPath}[${safeKey}] disappeared during single-read snapshotting (TOCTOU protection).`,
        `${fieldPath}[${safeKey}]`,
      );
    }
    if (typeof desc.get === 'function' || typeof desc.set === 'function' || !('value' in desc)) {
      throw new MilestoneEscrowError(
        'ACCESSOR_PROPERTY_REJECTED',
        `${fieldPath}[${safeKey}] uses a disallowed getter/setter accessor (TOCTOU protection).`,
        `${fieldPath}[${safeKey}]`,
        { key: safeKey },
      );
    }
    if (isForbiddenProtoKey(key)) {
      throw new MilestoneEscrowError(
        'PROTOTYPE_POLLUTION_REJECTED',
        `${fieldPath} array contains forbidden prototype-pollution property "${safeKey}".`,
        `${fieldPath}.${safeKey}`,
        { key: safeKey },
      );
    }
    if (key === 'length') {
      if (desc.value !== len) {
        throw new MilestoneEscrowError(
          'INVALID_INPUT',
          `${fieldPath}.length mutated during single-read snapshotting (TOCTOU protection).`,
          `${fieldPath}.length`,
        );
      }
      continue;
    }
    if (!desc.enumerable) {
      throw new MilestoneEscrowError(
        'INVALID_INPUT',
        `${fieldPath}[${safeKey}] uses a disallowed non-enumerable property.`,
        `${fieldPath}[${safeKey}]`,
      );
    }
    const idx = Number(key);
    if (!Number.isInteger(idx) || idx < 0 || idx >= len || String(idx) !== key) {
      throw new MilestoneEscrowError(
        'INVALID_INPUT',
        `${fieldPath} array contains unexpected non-index property "${safeKey}".`,
        `${fieldPath}.${safeKey}`,
      );
    }
    if (seen[idx] !== 0) {
      throw new MilestoneEscrowError(
        'INVALID_INPUT',
        `${fieldPath}[${idx}] appeared more than once during snapshotting.`,
        `${fieldPath}[${idx}]`,
      );
    }
    seen[idx] = 1;
    rawItems[idx] = desc.value;
    foundCount += 1;
  }

  if (foundCount !== len) {
    let missingIdx = 0;
    while (missingIdx < len && seen[missingIdx] !== 0) {
      missingIdx += 1;
    }
    const itemPath = `${fieldPath}[${missingIdx}]`;
    throw new MilestoneEscrowError(
      'INVALID_INPUT',
      `${itemPath} is a sparse array hole, which is not permitted.`,
      itemPath,
    );
  }

  const out: unknown[] = new Array(len);
  ancestors.add(arr);
  try {
    for (let i = 0; i < len; i++) {
      const itemPath = `${fieldPath}[${i}]`;
      budget.nodes += 1;
      if (budget.nodes > budget.maxNodes) {
        throw new MilestoneEscrowError(
          'INVALID_INPUT',
          `${fieldPath} exceeds maximum allowed node count (${budget.maxNodes}).`,
          fieldPath,
        );
      }
      out[i] = snapshotUntrustedValue(rawItems[i], itemPath, budget, depth + 1, ancestors);
    }
  } finally {
    ancestors.delete(arr);
  }
  return out;
}

function snapshotUntrustedValue(
  value: unknown,
  fieldPath: string,
  budget: SnapshotBudget,
  depth: number,
  ancestors: Set<object>,
): unknown {
  if (
    value === null ||
    value === undefined ||
    typeof value === 'string' ||
    typeof value === 'number' ||
    typeof value === 'boolean' ||
    typeof value === 'bigint'
  ) {
    return value;
  }
  if (isProxyValue(value)) {
    throw new MilestoneEscrowError(
      'PROXY_OBJECT_REJECTED',
      `${fieldPath} must be a plain value (Proxy instances are rejected).`,
      fieldPath,
    );
  }
  if (typeof value === 'symbol' || typeof value === 'function') {
    throw new MilestoneEscrowError(
      'INVALID_INPUT',
      `${fieldPath} has unsupported value type "${typeof value}".`,
      fieldPath,
    );
  }
  if (Array.isArray(value)) {
    return snapshotUntrustedArray(value, fieldPath, budget, depth, ancestors);
  }
  return snapshotUntrustedRecord(value, fieldPath, budget, depth, ancestors);
}

// ─── Strict Field, Pubkey, Timestamp, U64 & Policy Validators ────────────────

/**
 * Strictly validates that `cluster` / `network` is Solana `"devnet"` ONLY.
 * Rejects `mainnet`, `mainnet-beta`, `testnet`, `localnet`, padded/cased strings,
 * Unicode/homoglyph/ZWSP variants, and non-strings.
 */
export function assertMilestoneDevnetCluster(
  value: unknown,
  field: string = 'cluster',
): MilestoneCluster {
  if (typeof value !== 'string') {
    throw new MilestoneEscrowError(
      'NON_DEVNET_NETWORK',
      `${field} must be strictly "devnet" (received ${typeof value}).`,
      field,
    );
  }
  if (
    value !== MILESTONE_ESCROW_CLUSTER ||
    INVISIBLE_FORMAT_TEST_RE.test(value) ||
    CONTROL_CHAR_RE.test(value) ||
    LONE_SURROGATE_RE.test(value) ||
    NON_ASCII_RE.test(value)
  ) {
    const safeReceived = sanitizeDiagnosticString(value);
    throw new MilestoneEscrowError(
      'NON_DEVNET_NETWORK',
      `Blocked non-devnet cluster/network "${safeReceived}". GoalChain milestone escrows strictly permit "devnet" only.`,
      field,
      { received: safeReceived, allowed: MILESTONE_ESCROW_CLUSTER },
    );
  }
  return MILESTONE_ESCROW_CLUSTER;
}

/**
 * Strictly validates an unsigned 64-bit integer within `[0n, (1n << 64n) - 1n]`.
 * Rejects booleans, NaN, Infinity, -Infinity, floats, -0, unsafe JS integers,
 * negative numbers/bigints, overflow values, and non-canonical strings.
 */
export function parseMilestoneU64(value: unknown, field: string): bigint {
  let parsed: bigint;
  if (typeof value === 'bigint') {
    parsed = value;
  } else if (typeof value === 'number') {
    if (
      !Number.isFinite(value) ||
      !Number.isInteger(value) ||
      !Number.isSafeInteger(value) ||
      Object.is(value, -0)
    ) {
      throw new MilestoneEscrowError(
        'BIGINT_BOUNDS_VIOLATION',
        `${field} must be a finite non-negative safe integer (or bigint / canonical decimal string).`,
        field,
      );
    }
    parsed = BigInt(value);
  } else if (typeof value === 'string') {
    if (
      INVISIBLE_FORMAT_TEST_RE.test(value) ||
      CONTROL_CHAR_RE.test(value) ||
      LONE_SURROGATE_RE.test(value) ||
      NON_ASCII_RE.test(value) ||
      !CANONICAL_UINT_RE.test(value)
    ) {
      throw new MilestoneEscrowError(
        'BIGINT_BOUNDS_VIOLATION',
        `${field} must be a canonical non-negative base-10 integer string.`,
        field,
      );
    }
    parsed = BigInt(value);
  } else {
    throw new MilestoneEscrowError(
      'BIGINT_BOUNDS_VIOLATION',
      `${field} must be a bigint u64, safe integer, or canonical decimal string (received ${typeof value}).`,
      field,
    );
  }

  if (parsed < MILESTONE_ESCROW_MIN_U64 || parsed > MILESTONE_ESCROW_MAX_U64) {
    throw new MilestoneEscrowError(
      'BIGINT_BOUNDS_VIOLATION',
      `${field} (${parsed.toString(10)}) is out of u64 bounds [0, ${MILESTONE_ESCROW_MAX_U64.toString(10)}].`,
      field,
      { value: parsed.toString(10), max: MILESTONE_ESCROW_MAX_U64.toString(10) },
    );
  }
  return parsed;
}

function addU64Checked(a: bigint, b: bigint, field: string): bigint {
  if (b > MILESTONE_ESCROW_MAX_U64 - a) {
    throw new MilestoneEscrowError(
      'REWARD_OVERFLOW',
      `${field} exceeds u64 maximum (${MILESTONE_ESCROW_MAX_U64.toString(10)}).`,
      field,
    );
  }
  return a + b;
}

function parseSafeTimestampMs(value: unknown, field: string): number {
  if (
    typeof value !== 'number' ||
    !Number.isFinite(value) ||
    !Number.isInteger(value) ||
    !Number.isSafeInteger(value) ||
    Object.is(value, -0) ||
    value < 0
  ) {
    throw new MilestoneEscrowError(
      'INVALID_TIMESTAMP',
      `${field} must be a finite non-negative safe integer timestamp in milliseconds (received ${typeof value === 'number' ? String(value) : typeof value}).`,
      field,
    );
  }
  return value;
}

function sanitizeDiagnosticString(raw: unknown, maxLen: number = 96): string {
  if (typeof raw !== 'string') {
    return String(raw);
  }
  const clean = raw
    .replace(LONE_SURROGATE_GLOBAL_RE, '\uFFFD')
    .replace(CONTROL_CHAR_GLOBAL_RE, '')
    .replace(INVISIBLE_FORMAT_REPLACE_RE, '');
  if (clean.length <= maxLen) {
    return clean;
  }
  // Avoid splitting a valid UTF-16 surrogate pair at the truncation boundary
  const cut =
    maxLen > 0 &&
    clean.charCodeAt(maxLen - 1) >= 0xd800 &&
    clean.charCodeAt(maxLen - 1) <= 0xdbff
      ? maxLen - 1
      : maxLen;
  return `${clean.slice(0, cut)}...`;
}

/**
 * Strictly validates a canonical Solana Base58 public key (32-44 Base58 chars,
 * alphabet `[1-9A-HJ-NP-Za-km-z]` with no `0/O/I/l`, exact 32-byte PublicKey roundtrip).
 */
export function validateMilestonePubkey(value: unknown, field: string): string {
  if (typeof value !== 'string') {
    throw new MilestoneEscrowError(
      'INVALID_PUBKEY',
      `${field} must be a canonical Solana Base58 public key string (received ${typeof value}).`,
      field,
    );
  }
  if (LONE_SURROGATE_RE.test(value)) {
    throw new MilestoneEscrowError(
      'INVALID_PUBKEY',
      `${field} must not contain unpaired UTF-16 surrogates.`,
      field,
    );
  }
  if (isForbiddenProtoKey(value)) {
    throw new MilestoneEscrowError(
      'PROTOTYPE_POLLUTION_REJECTED',
      `${field} rejects forbidden prototype-pollution token.`,
      field,
    );
  }
  if (
    value === SOLANA_GENESIS_HASHES.mainnetBeta ||
    value === SOLANA_GENESIS_HASHES.testnet
  ) {
    throw new MilestoneEscrowError(
      'NON_DEVNET_NETWORK',
      `${field} cannot use a non-devnet Solana genesis hash.`,
      field,
    );
  }

  const isStrictBase58Format =
    value.trim() === value &&
    !CONTROL_CHAR_RE.test(value) &&
    !INVISIBLE_FORMAT_TEST_RE.test(value) &&
    !NON_ASCII_RE.test(value) &&
    BASE58_PUBKEY_RE.test(value);

  if (!isStrictBase58Format) {
    // Surface explicit policy violations if an obfuscated non-devnet/financial string was injected
    const nonDevnetHits = scanNonDevnetText(value);
    if (nonDevnetHits.length > 0) {
      throw new MilestoneEscrowError(
        'NON_DEVNET_NETWORK',
        `${field} references disallowed non-devnet network marker (${nonDevnetHits.join(', ')}).`,
        field,
        { matchedRules: nonDevnetHits },
      );
    }
    const financialHits = scanFinancialText(value);
    if (financialHits.length > 0) {
      throw new MilestoneEscrowError(
        'FINANCIAL_LANGUAGE_VIOLATION',
        `${field} contains prohibited investment or financial-return language (${financialHits.join(', ')}).`,
        field,
        { matchedRules: financialHits },
      );
    }
    throw new MilestoneEscrowError(
      'INVALID_PUBKEY',
      `${field} must be a 32-44 character canonical Solana Base58 public key (excluding 0, O, I, l).`,
      field,
    );
  }

  // Block vanity mainnet/testnet/localnet strings even if Base58-shaped
  if (/(?:mainnet|testnet|localnet)/i.test(value)) {
    throw new MilestoneEscrowError(
      'NON_DEVNET_NETWORK',
      `${field} references disallowed non-devnet marker.`,
      field,
    );
  }

  try {
    const pk = validatePublicKey(value, field);
    const bytes = pk.toBytes();
    const canonical = pk.toBase58();
    if (bytes.byteLength !== 32 || canonical !== value) {
      throw new MilestoneEscrowError(
        'INVALID_PUBKEY',
        `${field} is not in canonical 32-byte Solana Base58 representation.`,
        field,
      );
    }
    return canonical;
  } catch (err) {
    if (err instanceof MilestoneEscrowError) {
      throw err;
    }
    throw new MilestoneEscrowError(
      'INVALID_PUBKEY',
      err instanceof Error ? err.message : `${field} is not a valid Solana Base58 public key.`,
      field,
    );
  }
}

function validateSha256Hex(value: unknown, field: string): string {
  if (typeof value !== 'string') {
    throw new MilestoneEscrowError(
      'INVALID_HASH_FORMAT',
      `${field} must be a 64-character lowercase hex SHA-256 digest.`,
      field,
    );
  }
  if (!SHA256_HEX_RE.test(value)) {
    if (!LONE_SURROGATE_RE.test(value)) {
      const nonDevnetHits = scanNonDevnetText(value);
      if (nonDevnetHits.length > 0) {
        throw new MilestoneEscrowError(
          'NON_DEVNET_NETWORK',
          `${field} references disallowed non-devnet network marker (${nonDevnetHits.join(', ')}).`,
          field,
          { matchedRules: nonDevnetHits },
        );
      }
      const financialHits = scanFinancialText(value);
      if (financialHits.length > 0) {
        throw new MilestoneEscrowError(
          'FINANCIAL_LANGUAGE_VIOLATION',
          `${field} contains prohibited investment or financial-return language (${financialHits.join(', ')}).`,
          field,
          { matchedRules: financialHits },
        );
      }
    }
    throw new MilestoneEscrowError(
      'INVALID_HASH_FORMAT',
      `${field} must be a 64-character lowercase hex SHA-256 digest.`,
      field,
    );
  }
  return value;
}

function assertPolicyTextSafe(
  value: unknown,
  field: string,
  maxLength: number,
  options: { allowEmpty?: boolean; identifierOnly?: boolean; idempotencyKey?: boolean } = {},
): string {
  if (typeof value !== 'string') {
    throw new MilestoneEscrowError(
      options.idempotencyKey ? 'INVALID_IDEMPOTENCY_KEY' : 'INVALID_INPUT',
      `${field} must be a string.`,
      field,
    );
  }
  if (LONE_SURROGATE_RE.test(value)) {
    throw new MilestoneEscrowError(
      options.idempotencyKey ? 'INVALID_IDEMPOTENCY_KEY' : 'INVALID_INPUT',
      `${field} must not contain unpaired UTF-16 surrogates.`,
      field,
    );
  }
  if (value.length > maxLength) {
    throw new MilestoneEscrowError(
      options.idempotencyKey ? 'INVALID_IDEMPOTENCY_KEY' : 'INVALID_INPUT',
      `${field} exceeds maximum length (${maxLength}).`,
      field,
    );
  }

  if ((options.identifierOnly || options.idempotencyKey) && isForbiddenProtoKey(value)) {
    throw new MilestoneEscrowError(
      'PROTOTYPE_POLLUTION_REJECTED',
      `${field} rejects forbidden prototype-pollution identifier "${sanitizeDiagnosticString(value)}".`,
      field,
    );
  }

  // Run policy scans BEFORE invisible/non-ASCII format checks so obfuscated attacks
  // always surface NON_DEVNET_NETWORK or FINANCIAL_LANGUAGE_VIOLATION.
  const nonDevnetHits = scanNonDevnetText(value);
  if (nonDevnetHits.length > 0) {
    throw new MilestoneEscrowError(
      'NON_DEVNET_NETWORK',
      `${field} references disallowed non-devnet network marker (${nonDevnetHits.join(', ')}).`,
      field,
      { matchedRules: nonDevnetHits },
    );
  }

  const financialHits = scanFinancialText(value);
  if (financialHits.length > 0) {
    throw new MilestoneEscrowError(
      'FINANCIAL_LANGUAGE_VIOLATION',
      `${field} contains prohibited investment or financial-return language (${financialHits.join(', ')}).`,
      field,
      { matchedRules: financialHits },
    );
  }

  if (CONTROL_CHAR_RE.test(value)) {
    throw new MilestoneEscrowError(
      options.idempotencyKey ? 'INVALID_IDEMPOTENCY_KEY' : 'INVALID_INPUT',
      `${field} must not contain control characters.`,
      field,
    );
  }
  if (INVISIBLE_FORMAT_TEST_RE.test(value)) {
    throw new MilestoneEscrowError(
      options.idempotencyKey ? 'INVALID_IDEMPOTENCY_KEY' : 'INVALID_INPUT',
      `${field} must not contain invisible Unicode format characters.`,
      field,
    );
  }
  if (EXOTIC_WHITESPACE_RE.test(value)) {
    throw new MilestoneEscrowError(
      options.idempotencyKey ? 'INVALID_IDEMPOTENCY_KEY' : 'INVALID_INPUT',
      `${field} must not contain non-ASCII or exotic Unicode whitespace characters.`,
      field,
    );
  }

  if (options.idempotencyKey) {
    if (
      value.length === 0 ||
      value.trim() !== value ||
      NON_ASCII_RE.test(value) ||
      !IDEMPOTENCY_KEY_RE.test(value)
    ) {
      throw new MilestoneEscrowError(
        'INVALID_IDEMPOTENCY_KEY',
        `${field} must be a non-empty ASCII/hex idempotency identifier (1-${MILESTONE_ESCROW_MAX_IDEMPOTENCY_KEY_LENGTH} chars, matching [A-Za-z0-9._:-]).`,
        field,
      );
    }
    return value;
  }

  if (options.identifierOnly) {
    if (
      value.length === 0 ||
      value.trim() !== value ||
      NON_ASCII_RE.test(value) ||
      !IDENTIFIER_RE.test(value)
    ) {
      throw new MilestoneEscrowError(
        'INVALID_INPUT',
        `${field} must be a canonical ASCII identifier (1-${MILESTONE_ESCROW_MAX_IDENTIFIER_LENGTH} chars, no leading/trailing whitespace).`,
        field,
      );
    }
    return value;
  }

  if (!options.allowEmpty && value.trim().length === 0) {
    throw new MilestoneEscrowError('INVALID_INPUT', `${field} must be a non-empty string.`, field);
  }
  return value;
}

function decodePercentBounded(raw: string, maxPasses: number = 6): string {
  let current = raw;
  for (let i = 0; i < maxPasses; i++) {
    let next: string;
    try {
      next = decodeURIComponent(current);
    } catch {
      break;
    }
    if (next === current) {
      break;
    }
    current = next;
  }
  return current;
}

function validateMilestoneDevnetRpcUrl(rawUrl: unknown, field: string): string {
  if (typeof rawUrl !== 'string') {
    throw new MilestoneEscrowError(
      'NON_DEVNET_NETWORK',
      `${field} must be a strict Solana devnet HTTPS URL string (received ${typeof rawUrl}).`,
      field,
    );
  }
  if (rawUrl.length === 0 || rawUrl.length > MILESTONE_ESCROW_MAX_STRING_LENGTH) {
    throw new MilestoneEscrowError(
      'NON_DEVNET_NETWORK',
      `${field} must be between 1 and ${MILESTONE_ESCROW_MAX_STRING_LENGTH} characters.`,
      field,
    );
  }
  if (LONE_SURROGATE_RE.test(rawUrl)) {
    throw new MilestoneEscrowError(
      'NON_DEVNET_NETWORK',
      `${field} must not contain unpaired UTF-16 surrogates.`,
      field,
    );
  }

  const decodedUrl = decodePercentBounded(rawUrl, 6);
  const decodedQuerySpace = decodedUrl.replace(/\+/g, ' ');
  const rawNonDevnet = scanNonDevnetText(rawUrl);
  const decodedNonDevnet = decodedQuerySpace !== rawUrl ? scanNonDevnetText(decodedQuerySpace) : [];
  const allNonDevnet = rawNonDevnet.length > 0 ? rawNonDevnet : decodedNonDevnet;
  if (allNonDevnet.length > 0) {
    throw new MilestoneEscrowError(
      'NON_DEVNET_NETWORK',
      `${field} references disallowed non-devnet network marker (${allNonDevnet.join(', ')}).`,
      field,
      { matchedRules: allNonDevnet },
    );
  }

  const rawFin = scanFinancialText(rawUrl);
  const decodedFin = decodedQuerySpace !== rawUrl ? scanFinancialText(decodedQuerySpace) : [];
  const allFin = rawFin.length > 0 ? rawFin : decodedFin;
  if (allFin.length > 0) {
    throw new MilestoneEscrowError(
      'FINANCIAL_LANGUAGE_VIOLATION',
      `${field} contains prohibited investment or financial-return language (${allFin.join(', ')}).`,
      field,
      { matchedRules: allFin },
    );
  }

  if (rawUrl.trim() !== rawUrl) {
    throw new MilestoneEscrowError(
      'NON_DEVNET_NETWORK',
      `${field} must not contain leading or trailing whitespace.`,
      field,
    );
  }

  let validated: string;
  try {
    validated = assertStrictDevnetRpcUrl(rawUrl);
  } catch (err) {
    throw new MilestoneEscrowError(
      'NON_DEVNET_NETWORK',
      err instanceof Error ? err.message : 'Invalid devnet rpcUrl.',
      field,
    );
  }
  if (validated !== rawUrl) {
    throw new MilestoneEscrowError(
      'NON_DEVNET_NETWORK',
      `${field} must be in canonical form without extraneous whitespace or normalization changes.`,
      field,
    );
  }
  return validated;
}

function canonicalizeMetadataValue(
  value: unknown,
  fieldPath: string,
  depth: number,
  nodeCounter: { count: number },
): CanonicalMilestoneMetadataValue {
  if (depth > MILESTONE_ESCROW_MAX_METADATA_DEPTH) {
    throw new MilestoneEscrowError(
      'INVALID_METADATA',
      `${fieldPath} exceeds maximum metadata nesting depth (${MILESTONE_ESCROW_MAX_METADATA_DEPTH}).`,
      fieldPath,
    );
  }
  nodeCounter.count += 1;
  if (nodeCounter.count > MILESTONE_ESCROW_MAX_METADATA_NODES) {
    throw new MilestoneEscrowError(
      'INVALID_METADATA',
      `${fieldPath} exceeds maximum metadata node budget (${MILESTONE_ESCROW_MAX_METADATA_NODES}).`,
      fieldPath,
    );
  }

  if (value === null || typeof value === 'boolean') {
    return value;
  }
  if (typeof value === 'number') {
    if (!Number.isFinite(value) || Object.is(value, -0)) {
      throw new MilestoneEscrowError(
        'BIGINT_BOUNDS_VIOLATION',
        `${fieldPath} must be a finite number (NaN, Infinity, and -0 are rejected).`,
        fieldPath,
      );
    }
    return value;
  }
  if (typeof value === 'bigint') {
    return parseMilestoneU64(value, fieldPath);
  }
  if (typeof value === 'string') {
    return assertPolicyTextSafe(value, fieldPath, MILESTONE_ESCROW_MAX_STRING_LENGTH, {
      allowEmpty: true,
    });
  }
  if (Array.isArray(value)) {
    if (value.length > MILESTONE_ESCROW_MAX_METADATA_ARRAY_LENGTH) {
      throw new MilestoneEscrowError(
        'INVALID_METADATA',
        `${fieldPath} exceeds maximum metadata array length (${MILESTONE_ESCROW_MAX_METADATA_ARRAY_LENGTH}).`,
        fieldPath,
      );
    }
    const out: CanonicalMilestoneMetadataValue[] = [];
    for (let i = 0; i < value.length; i++) {
      if (value[i] === undefined) {
        throw new MilestoneEscrowError(
          'INVALID_METADATA',
          `${fieldPath}[${i}] cannot be undefined inside a metadata array.`,
          `${fieldPath}[${i}]`,
        );
      }
      out.push(canonicalizeMetadataValue(value[i], `${fieldPath}[${i}]`, depth + 1, nodeCounter));
    }
    return Object.freeze(out);
  }
  if (typeof value === 'object') {
    const rec = value as Record<string, unknown>;
    const keys = Object.getOwnPropertyNames(rec).sort(compareUtf8Codepoints);
    if (keys.length > MILESTONE_ESCROW_MAX_METADATA_KEYS) {
      throw new MilestoneEscrowError(
        'INVALID_METADATA',
        `${fieldPath} exceeds maximum metadata key count (${MILESTONE_ESCROW_MAX_METADATA_KEYS}).`,
        fieldPath,
      );
    }
    const out: Record<string, CanonicalMilestoneMetadataValue> = {};
    for (const key of keys) {
      const kPath = `${fieldPath}.${key}`;
      if (isForbiddenProtoKey(key)) {
        throw new MilestoneEscrowError(
          'PROTOTYPE_POLLUTION_REJECTED',
          `${fieldPath} contains forbidden prototype-pollution key "${key}".`,
          kPath,
          { key },
        );
      }
      assertPolicyTextSafe(key, kPath, MILESTONE_ESCROW_MAX_IDENTIFIER_LENGTH, {
        allowEmpty: false,
      });
      const v = rec[key];
      if (v === undefined) {
        throw new MilestoneEscrowError(
          'INVALID_METADATA',
          `${kPath} cannot be undefined inside a metadata object.`,
          kPath,
        );
      }
      Object.defineProperty(out, key, {
        value: canonicalizeMetadataValue(v, kPath, depth + 1, nodeCounter),
        enumerable: true,
        writable: false,
        configurable: false,
      });
    }
    return Object.freeze(out);
  }

  throw new MilestoneEscrowError(
    'INVALID_METADATA',
    `${fieldPath} has unsupported metadata type "${typeof value}".`,
    fieldPath,
  );
}

function validateCanonicalMetadata(
  rawMetadata: unknown,
  fieldPath: string,
): Readonly<Record<string, CanonicalMilestoneMetadataValue>> | null {
  if (rawMetadata === undefined) {
    return null;
  }
  if (rawMetadata === null || typeof rawMetadata !== 'object' || Array.isArray(rawMetadata)) {
    throw new MilestoneEscrowError(
      'INVALID_METADATA',
      `${fieldPath} must be a plain JSON-safe object.`,
      fieldPath,
    );
  }
  const nodeCounter = { count: 0 };
  return canonicalizeMetadataValue(rawMetadata, fieldPath, 0, nodeCounter) as Readonly<
    Record<string, CanonicalMilestoneMetadataValue>
  >;
}

// ─── State-Machine Transition Table ──────────────────────────────────────────

/**
 * Pure monotonic state-machine transition predicate.
 * Allowed transitions ONLY:
 *  - `pending -> verified`
 *  - `verified -> claimed`
 *  - `pending -> expired`
 *  - `verified -> expired`
 * Terminal states (`claimed`, `expired`) have zero outgoing transitions.
 */
export function isAllowedMilestoneTransition(
  fromState: MilestoneState,
  toState: MilestoneState,
): boolean {
  if (fromState === 'pending') {
    return toState === 'verified' || toState === 'expired';
  }
  if (fromState === 'verified') {
    return toState === 'claimed' || toState === 'expired';
  }
  return false;
}

function parseMilestoneState(value: unknown, field: string): MilestoneState {
  if (typeof value !== 'string') {
    throw new MilestoneEscrowError(
      'INVALID_STATE',
      `${field} must be a valid milestone state ("pending" | "verified" | "claimed" | "expired").`,
      field,
    );
  }
  if (!VALID_STATE_SET.has(value)) {
    if (!LONE_SURROGATE_RE.test(value)) {
      const nonDevnetHits = scanNonDevnetText(value);
      if (nonDevnetHits.length > 0) {
        throw new MilestoneEscrowError(
          'NON_DEVNET_NETWORK',
          `${field} references disallowed non-devnet network marker (${nonDevnetHits.join(', ')}).`,
          field,
          { matchedRules: nonDevnetHits },
        );
      }
      const financialHits = scanFinancialText(value);
      if (financialHits.length > 0) {
        throw new MilestoneEscrowError(
          'FINANCIAL_LANGUAGE_VIOLATION',
          `${field} contains prohibited investment or financial-return language (${financialHits.join(', ')}).`,
          field,
          { matchedRules: financialHits },
        );
      }
    }
    throw new MilestoneEscrowError(
      'INVALID_STATE',
      `${field} has unknown milestone state "${sanitizeDiagnosticString(value)}". Expected one of: pending, verified, claimed, expired.`,
      field,
    );
  }
  return value as MilestoneState;
}

// ─── Collision-Free Type-Tagged Hash Preimage & Canonical JSON ───────────────

function encodeCanonicalHashValue(value: CanonicalMilestoneMetadataValue): string {
  if (value === null) {
    return 'N';
  }
  if (typeof value === 'boolean') {
    return value ? 'B:1' : 'B:0';
  }
  if (typeof value === 'number') {
    return `F:${JSON.stringify(Object.is(value, -0) ? 0 : value)}`;
  }
  if (typeof value === 'bigint') {
    return `U:${value.toString(10)}`;
  }
  if (typeof value === 'string') {
    return `S:${value.length}:${JSON.stringify(value)}`;
  }
  if (Array.isArray(value)) {
    return `A:[${value.map((item) => encodeCanonicalHashValue(item)).join(',')}]`;
  }
  const rec = value as Readonly<Record<string, CanonicalMilestoneMetadataValue>>;
  const keys = Object.keys(rec).sort(compareUtf8Codepoints);
  const parts = keys.map((k) => `${JSON.stringify(k)}=>${encodeCanonicalHashValue(rec[k])}`);
  return `O:{${parts.join(',')}}`;
}

/**
 * Deterministic RFC-8259 canonical JSON stringifier with UTF-8 codepoint sorted keys.
 * Serializes `bigint` values as canonical base-10 decimal strings and fails closed on
 * unsafe types, prototypes, Symbols, circular references, and forbidden keys.
 */
function canonicalJsonStringify(
  value: unknown,
  depth: number = 0,
  ancestors: Set<object> = new Set(),
): string {
  if (depth > MILESTONE_ESCROW_MAX_METADATA_DEPTH + 6) {
    throw new MilestoneEscrowError(
      'INVALID_METADATA',
      `Canonical JSON exceeds maximum nesting depth (${MILESTONE_ESCROW_MAX_METADATA_DEPTH + 6}).`,
    );
  }
  if (isProxyValue(value)) {
    throw new MilestoneEscrowError('PROXY_OBJECT_REJECTED', 'Canonical JSON rejects Proxy objects.');
  }
  if (value === null || typeof value === 'boolean') {
    return JSON.stringify(value);
  }
  if (typeof value === 'string') {
    if (LONE_SURROGATE_RE.test(value)) {
      throw new MilestoneEscrowError(
        'INVALID_METADATA',
        'Canonical JSON rejects strings containing unpaired UTF-16 surrogates.',
      );
    }
    return JSON.stringify(value);
  }
  if (typeof value === 'number') {
    if (!Number.isFinite(value) || Object.is(value, -0)) {
      throw new MilestoneEscrowError(
        'BIGINT_BOUNDS_VIOLATION',
        'Canonical JSON rejects NaN, Infinity, -Infinity, and -0.',
      );
    }
    return JSON.stringify(value);
  }
  if (typeof value === 'bigint') {
    return JSON.stringify(value.toString(10));
  }
  if (value === undefined || typeof value === 'function' || typeof value === 'symbol') {
    throw new MilestoneEscrowError(
      'INVALID_METADATA',
      `Canonical JSON rejects unsupported value type "${typeof value}".`,
    );
  }
  if (typeof value !== 'object') {
    throw new MilestoneEscrowError('INVALID_METADATA', 'Canonical JSON received unsupported value.');
  }
  if (ancestors.has(value)) {
    throw new MilestoneEscrowError('INVALID_METADATA', 'Canonical JSON rejects circular references.');
  }
  if (Object.getOwnPropertySymbols(value).length > 0) {
    throw new MilestoneEscrowError('SYMBOL_KEY_REJECTED', 'Canonical JSON rejects Symbol keys.');
  }
  if (Array.isArray(value)) {
    if (Object.getPrototypeOf(value) !== Array.prototype) {
      throw new MilestoneEscrowError(
        'PROTOTYPE_POLLUTION_REJECTED',
        'Canonical JSON rejects arrays with mutated prototypes.',
      );
    }
    const lenDesc = Object.getOwnPropertyDescriptor(value, 'length');
    if (
      !lenDesc ||
      typeof lenDesc.get === 'function' ||
      typeof lenDesc.set === 'function' ||
      !('value' in lenDesc) ||
      typeof lenDesc.value !== 'number' ||
      !Number.isSafeInteger(lenDesc.value) ||
      lenDesc.value < 0
    ) {
      throw new MilestoneEscrowError('INVALID_METADATA', 'Canonical JSON rejects invalid array length.');
    }
    const len = lenDesc.value;
    const rawItems: unknown[] = new Array(len);
    const seen = new Uint8Array(len);
    let found = 0;
    for (const k of Object.getOwnPropertyNames(value)) {
      const desc = Object.getOwnPropertyDescriptor(value, k);
      if (!desc) {
        throw new MilestoneEscrowError('INVALID_METADATA', 'Canonical JSON detected disappearing array property.');
      }
      if (typeof desc.get === 'function' || typeof desc.set === 'function' || !('value' in desc)) {
        throw new MilestoneEscrowError(
          'ACCESSOR_PROPERTY_REJECTED',
          'Canonical JSON rejects getter/setter accessors on arrays.',
        );
      }
      if (isForbiddenProtoKey(k)) {
        throw new MilestoneEscrowError(
          'PROTOTYPE_POLLUTION_REJECTED',
          `Canonical JSON rejects forbidden array key "${sanitizeDiagnosticString(k)}".`,
        );
      }
      if (k === 'length') {
        if (desc.value !== len) {
          throw new MilestoneEscrowError('INVALID_METADATA', 'Canonical JSON detected mutated array length.');
        }
        continue;
      }
      if (!desc.enumerable) {
        throw new MilestoneEscrowError('INVALID_METADATA', 'Canonical JSON rejects non-enumerable array elements.');
      }
      const idx = Number(k);
      if (!Number.isInteger(idx) || idx < 0 || idx >= len || String(idx) !== k) {
        throw new MilestoneEscrowError('INVALID_METADATA', 'Canonical JSON rejects non-index array properties.');
      }
      seen[idx] = 1;
      rawItems[idx] = desc.value;
      found += 1;
    }
    if (found !== len) {
      throw new MilestoneEscrowError('INVALID_METADATA', 'Canonical JSON rejects sparse arrays.');
    }
    ancestors.add(value);
    try {
      const items: string[] = [];
      for (let i = 0; i < len; i++) {
        items.push(canonicalJsonStringify(rawItems[i], depth + 1, ancestors));
      }
      return `[${items.join(',')}]`;
    } finally {
      ancestors.delete(value);
    }
  }
  const proto = Object.getPrototypeOf(value);
  if (
    (proto !== Object.prototype && proto !== null) ||
    Object.prototype.toString.call(value) !== '[object Object]' ||
    isExoticBuiltinObject(value)
  ) {
    throw new MilestoneEscrowError(
      'PROTOTYPE_POLLUTION_REJECTED',
      'Canonical JSON rejects non-plain objects.',
    );
  }
  const keys = Object.getOwnPropertyNames(value).sort(compareUtf8Codepoints);
  ancestors.add(value);
  try {
    const pairs: string[] = [];
    for (const k of keys) {
      if (isForbiddenProtoKey(k)) {
        throw new MilestoneEscrowError(
          'PROTOTYPE_POLLUTION_REJECTED',
          `Canonical JSON rejects forbidden key "${sanitizeDiagnosticString(k)}".`,
        );
      }
      if (LONE_SURROGATE_RE.test(k)) {
        throw new MilestoneEscrowError(
          'INVALID_METADATA',
          'Canonical JSON rejects object keys containing unpaired UTF-16 surrogates.',
        );
      }
      const desc = Object.getOwnPropertyDescriptor(value, k);
      if (!desc) {
        throw new MilestoneEscrowError('INVALID_METADATA', 'Canonical JSON detected disappearing property.');
      }
      if (typeof desc.get === 'function' || typeof desc.set === 'function' || !('value' in desc)) {
        throw new MilestoneEscrowError(
          'ACCESSOR_PROPERTY_REJECTED',
          `Canonical JSON rejects getter/setter accessor at "${sanitizeDiagnosticString(k)}".`,
        );
      }
      if (!desc.enumerable) {
        throw new MilestoneEscrowError(
          'INVALID_METADATA',
          `Canonical JSON rejects non-enumerable property "${sanitizeDiagnosticString(k)}".`,
        );
      }
      const v = desc.value;
      if (v === undefined) {
        throw new MilestoneEscrowError(
          'INVALID_METADATA',
          `Canonical JSON rejects undefined property value at "${sanitizeDiagnosticString(k)}".`,
        );
      }
      pairs.push(`${JSON.stringify(k)}:${canonicalJsonStringify(v, depth + 1, ancestors)}`);
    }
    return `{${pairs.join(',')}}`;
  } finally {
    ancestors.delete(value);
  }
}

// ─── Allowed Property Sets & Findings Helpers ────────────────────────────────

const ALLOWED_LEDGER_KEYS = new Set<string>([
  'schemaVersion',
  'ledgerId',
  'cluster',
  'network',
  'rpcUrl',
  'escrowPubkey',
  'authorityPubkey',
  'title',
  'description',
  'milestones',
  'transitions',
  'ledgerDigestSha256',
]);

const ALLOWED_MILESTONE_KEYS = new Set<string>([
  'milestoneId',
  'title',
  'description',
  'achievementKey',
  'rewardLamports',
  'createdAtMs',
  'expiresAtMs',
  'claimantPubkey',
  'proofCommitmentSha256',
  'initialState',
  'cluster',
  'network',
  'metadata',
]);

const ALLOWED_TRANSITION_KEYS = new Set<string>([
  'idempotencyKey',
  'milestoneId',
  'fromState',
  'toState',
  'timestampMs',
  'proofHashSha256',
  'verifierPubkey',
  'verifierRef',
  'claimantPubkey',
  'rewardLamports',
  'claimProofSha256',
  'reason',
  'cluster',
  'network',
  'metadata',
]);

const ALLOWED_VERIFY_OPTION_KEYS = new Set<string>([
  'expectedLedgerId',
  'expectedEscrowPubkey',
  'expectedAuthorityPubkey',
  'expectedLedgerDigestSha256',
  'minTimestampMs',
  'maxTimestampMs',
  'requireGlobalMonotonicTimestamps',
]);

function severityForCode(code: MilestoneEscrowFindingCode): MilestoneEscrowFindingSeverity {
  switch (code) {
    case 'SCHEMA_VERSION_MISMATCH':
    case 'TIMESTAMP_OUT_OF_BOUNDS':
      return 'P1';
    default:
      return 'P0';
  }
}

function makeFinding(
  code: MilestoneEscrowFindingCode,
  field: string,
  message: string,
  extra: {
    milestoneId?: string;
    transitionIndex?: number;
    details?: Record<string, unknown>;
  } = {},
): MilestoneEscrowFinding {
  const safeField = field.replace(LONE_SURROGATE_GLOBAL_RE, '\uFFFD');
  const safeMessage = message.replace(LONE_SURROGATE_GLOBAL_RE, '\uFFFD');
  const base: {
    code: MilestoneEscrowFindingCode;
    severity: MilestoneEscrowFindingSeverity;
    field: string;
    milestoneId?: string;
    transitionIndex?: number;
    message: string;
    details?: Readonly<Record<string, unknown>>;
  } = {
    code,
    severity: severityForCode(code),
    field: safeField,
    message: safeMessage,
  };
  if (extra.milestoneId !== undefined) {
    base.milestoneId = extra.milestoneId;
  }
  if (extra.transitionIndex !== undefined) {
    base.transitionIndex = extra.transitionIndex;
  }
  if (extra.details) {
    const safe = Object.create(null) as Record<string, unknown>;
    for (const k of Object.getOwnPropertyNames(extra.details).sort(compareUtf8Codepoints)) {
      if (isForbiddenProtoKey(k)) continue;
      const v = extra.details[k];
      if (v !== undefined) {
        safe[k] = v;
      }
    }
    base.details = Object.freeze(safe);
  }
  return Object.freeze(base);
}

function makeFailedReport(
  findings: MilestoneEscrowFinding[],
  partial: {
    schemaVersion?: string | null;
    cluster?: string | null;
    network?: string | null;
    ledgerId?: string | null;
    escrowPubkey?: string | null;
    authorityPubkey?: string | null;
    milestoneCount?: number;
    transitionCount?: number;
    finalStates?: Readonly<Record<string, MilestoneState>>;
    totalEscrowLamports?: bigint;
    totalClaimedLamports?: bigint;
    totalExpiredLamports?: bigint;
  } = {},
): MilestoneEscrowVerificationReport {
  return Object.freeze({
    ok: false,
    verdict: 'FAIL',
    schemaVersion: partial.schemaVersion ?? null,
    cluster: partial.cluster ?? null,
    network: partial.network ?? null,
    ledgerId: partial.ledgerId ?? null,
    escrowPubkey: partial.escrowPubkey ?? null,
    authorityPubkey: partial.authorityPubkey ?? null,
    milestoneCount: partial.milestoneCount ?? 0,
    transitionCount: partial.transitionCount ?? 0,
    finalStates: partial.finalStates ?? Object.freeze({}),
    totalEscrowLamports: partial.totalEscrowLamports ?? 0n,
    totalClaimedLamports: partial.totalClaimedLamports ?? 0n,
    totalExpiredLamports: partial.totalExpiredLamports ?? 0n,
    ledgerDigestSha256: null,
    findings: Object.freeze(findings),
  });
}

// ─── Internal Canonical Structures & Verification Engine ─────────────────────

interface CanonicalMilestoneRecord {
  readonly milestoneId: string;
  readonly title: string;
  readonly description: string | null;
  readonly achievementKey: string | null;
  readonly rewardLamports: bigint;
  readonly createdAtMs: number;
  readonly expiresAtMs: number;
  readonly claimantPubkey: string | null;
  readonly proofCommitmentSha256: string | null;
  readonly metadata: Readonly<Record<string, CanonicalMilestoneMetadataValue>> | null;
}

interface CanonicalTransitionRecord {
  readonly idempotencyKey: string;
  readonly milestoneId: string;
  readonly fromState: MilestoneState;
  readonly toState: MilestoneState;
  readonly timestampMs: number;
  readonly proofHashSha256: string | null;
  readonly verifierPubkey: string | null;
  readonly verifierRef: string | null;
  readonly claimantPubkey: string | null;
  readonly rewardLamports: bigint | null;
  readonly claimProofSha256: string | null;
  readonly reason: string | null;
  readonly metadata: Readonly<Record<string, CanonicalMilestoneMetadataValue>> | null;
}

interface MilestoneRuntimeTracker {
  readonly definition: CanonicalMilestoneRecord;
  state: MilestoneState;
  lastTimestampMs: number;
  verifiedProofHashSha256: string | null;
  claimedByPubkey: string | null;
  claimedLamports: bigint | null;
}

function computeCanonicalLedgerDigestFromValidated(params: {
  readonly schemaVersion: typeof MILESTONE_ESCROW_SCHEMA_VERSION;
  readonly cluster: MilestoneCluster;
  readonly network: MilestoneCluster;
  readonly ledgerId: string;
  readonly escrowPubkey: string;
  readonly authorityPubkey: string;
  readonly rpcUrl: string | null;
  readonly title: string | null;
  readonly description: string | null;
  readonly sortedMilestones: readonly CanonicalMilestoneRecord[];
  readonly transitions: readonly CanonicalTransitionRecord[];
  readonly finalStates: Readonly<Record<string, MilestoneState>>;
  readonly totalEscrowLamports: bigint;
  readonly totalClaimedLamports: bigint;
  readonly totalExpiredLamports: bigint;
}): string {
  const preimagePayload: CanonicalMilestoneMetadataValue = {
    schemaVersion: params.schemaVersion,
    cluster: params.cluster,
    network: params.network,
    ledgerId: params.ledgerId,
    escrowPubkey: params.escrowPubkey,
    authorityPubkey: params.authorityPubkey,
    rpcUrl: params.rpcUrl,
    title: params.title,
    description: params.description,
    milestones: params.sortedMilestones.map((m) => ({
      milestoneId: m.milestoneId,
      title: m.title,
      description: m.description,
      achievementKey: m.achievementKey,
      rewardLamports: m.rewardLamports,
      createdAtMs: m.createdAtMs,
      expiresAtMs: m.expiresAtMs,
      claimantPubkey: m.claimantPubkey,
      proofCommitmentSha256: m.proofCommitmentSha256,
      metadata: m.metadata,
    })),
    transitions: params.transitions.map((t) => ({
      idempotencyKey: t.idempotencyKey,
      milestoneId: t.milestoneId,
      fromState: t.fromState,
      toState: t.toState,
      timestampMs: t.timestampMs,
      proofHashSha256: t.proofHashSha256,
      verifierPubkey: t.verifierPubkey,
      verifierRef: t.verifierRef,
      claimantPubkey: t.claimantPubkey,
      rewardLamports: t.rewardLamports,
      claimProofSha256: t.claimProofSha256,
      reason: t.reason,
      metadata: t.metadata,
    })),
    finalStates: params.finalStates,
    totalEscrowLamports: params.totalEscrowLamports,
    totalClaimedLamports: params.totalClaimedLamports,
    totalExpiredLamports: params.totalExpiredLamports,
  };

  const preimage = `${MILESTONE_ESCROW_DIGEST_DOMAIN}\n${encodeCanonicalHashValue(preimagePayload)}`;
  return sha256HexUtf8(preimage);
}

interface ParsedVerifyOptions {
  readonly expectedLedgerId?: string;
  readonly expectedEscrowPubkey?: string;
  readonly expectedAuthorityPubkey?: string;
  readonly expectedLedgerDigestSha256?: string;
  readonly minTimestampMs?: number;
  readonly maxTimestampMs?: number;
  readonly requireGlobalMonotonicTimestamps: boolean;
}

function scanUnexpectedValueRecursive(
  value: unknown,
  fieldPath: string,
  findings: MilestoneEscrowFinding[],
  extra: { milestoneId?: string; transitionIndex?: number },
  budget: { remaining: number },
  depth: number,
): void {
  if (budget.remaining <= 0 || depth > MILESTONE_ESCROW_MAX_METADATA_DEPTH) {
    return;
  }
  budget.remaining -= 1;
  if (typeof value === 'string') {
    if (!LONE_SURROGATE_RE.test(value)) {
      const nonDevnetHits = scanNonDevnetText(value);
      if (nonDevnetHits.length > 0) {
        findings.push(
          makeFinding(
            'NON_DEVNET_NETWORK',
            fieldPath,
            `${fieldPath} references disallowed non-devnet network marker (${nonDevnetHits.join(', ')}).`,
            { ...extra, details: { matchedRules: nonDevnetHits } },
          ),
        );
      }
      const financialHits = scanFinancialText(value);
      if (financialHits.length > 0) {
        findings.push(
          makeFinding(
            'FINANCIAL_LANGUAGE_VIOLATION',
            fieldPath,
            `${fieldPath} contains prohibited investment or financial-return language (${financialHits.join(', ')}).`,
            { ...extra, details: { matchedRules: financialHits } },
          ),
        );
      }
    }
    return;
  }
  if (Array.isArray(value)) {
    for (let i = 0; i < value.length && budget.remaining > 0; i++) {
      scanUnexpectedValueRecursive(value[i], `${fieldPath}[${i}]`, findings, extra, budget, depth + 1);
    }
    return;
  }
  if (value !== null && typeof value === 'object') {
    const rec = value as Record<string, unknown>;
    for (const k of Object.getOwnPropertyNames(rec)) {
      if (budget.remaining <= 0) break;
      const safeK = sanitizeDiagnosticString(k);
      const childPath = `${fieldPath}.${safeK}`;
      scanUnexpectedValueRecursive(k, childPath, findings, extra, budget, depth + 1);
      scanUnexpectedValueRecursive(rec[k], childPath, findings, extra, budget, depth + 1);
    }
  }
}

function recordUnexpectedProperty(
  key: string,
  value: unknown,
  parentPath: string,
  parentLabel: string,
  findings: MilestoneEscrowFinding[],
  extra: { milestoneId?: string; transitionIndex?: number } = {},
): void {
  const safeKey = sanitizeDiagnosticString(key);
  const propPath = `${parentPath}.${safeKey}`;
  const budget = { remaining: 256 };
  scanUnexpectedValueRecursive(key, propPath, findings, extra, budget, 0);
  scanUnexpectedValueRecursive(value, propPath, findings, extra, budget, 0);
  findings.push(
    makeFinding(
      'INVALID_INPUT',
      propPath,
      `${parentLabel} contains unexpected property "${safeKey}".`,
      extra,
    ),
  );
}

function parseVerifyOptions(options: VerifyMilestoneEscrowOptions | undefined): ParsedVerifyOptions {
  if (options === undefined) {
    return Object.freeze({ requireGlobalMonotonicTimestamps: false });
  }
  const snap = snapshotUntrustedRecord(
    options,
    'options',
    { nodes: 0, maxNodes: 64, maxDepth: 2 },
    0,
    new Set(),
  );
  for (const key of Object.getOwnPropertyNames(snap)) {
    if (!ALLOWED_VERIFY_OPTION_KEYS.has(key)) {
      const safeKey = sanitizeDiagnosticString(key);
      const optFindings: MilestoneEscrowFinding[] = [];
      recordUnexpectedProperty(key, snap[key], 'options', 'options', optFindings);
      const first = optFindings[0];
      throw new MilestoneEscrowError(
        first?.code ?? 'INVALID_INPUT',
        first?.message ?? `options contains unexpected property "${safeKey}".`,
        first?.field ?? `options.${safeKey}`,
      );
    }
  }

  const expectedLedgerId =
    snap.expectedLedgerId !== undefined
      ? assertPolicyTextSafe(
          snap.expectedLedgerId,
          'options.expectedLedgerId',
          MILESTONE_ESCROW_MAX_IDENTIFIER_LENGTH,
          { identifierOnly: true },
        )
      : undefined;
  const expectedEscrowPubkey =
    snap.expectedEscrowPubkey !== undefined
      ? validateMilestonePubkey(snap.expectedEscrowPubkey, 'options.expectedEscrowPubkey')
      : undefined;
  const expectedAuthorityPubkey =
    snap.expectedAuthorityPubkey !== undefined
      ? validateMilestonePubkey(snap.expectedAuthorityPubkey, 'options.expectedAuthorityPubkey')
      : undefined;
  const expectedLedgerDigestSha256 =
    snap.expectedLedgerDigestSha256 !== undefined
      ? validateSha256Hex(snap.expectedLedgerDigestSha256, 'options.expectedLedgerDigestSha256')
      : undefined;
  const minTimestampMs =
    snap.minTimestampMs !== undefined
      ? parseSafeTimestampMs(snap.minTimestampMs, 'options.minTimestampMs')
      : undefined;
  const maxTimestampMs =
    snap.maxTimestampMs !== undefined
      ? parseSafeTimestampMs(snap.maxTimestampMs, 'options.maxTimestampMs')
      : undefined;

  if (
    minTimestampMs !== undefined &&
    maxTimestampMs !== undefined &&
    minTimestampMs > maxTimestampMs
  ) {
    throw new MilestoneEscrowError(
      'INVALID_TIMESTAMP',
      `options.minTimestampMs (${minTimestampMs}) cannot exceed options.maxTimestampMs (${maxTimestampMs}).`,
      'options.minTimestampMs',
    );
  }

  let requireGlobalMonotonicTimestamps = false;
  if (snap.requireGlobalMonotonicTimestamps !== undefined) {
    if (typeof snap.requireGlobalMonotonicTimestamps !== 'boolean') {
      throw new MilestoneEscrowError(
        'INVALID_INPUT',
        'options.requireGlobalMonotonicTimestamps must be a boolean.',
        'options.requireGlobalMonotonicTimestamps',
      );
    }
    requireGlobalMonotonicTimestamps = snap.requireGlobalMonotonicTimestamps;
  }

  return Object.freeze({
    expectedLedgerId,
    expectedEscrowPubkey,
    expectedAuthorityPubkey,
    expectedLedgerDigestSha256,
    minTimestampMs,
    maxTimestampMs,
    requireGlobalMonotonicTimestamps,
  });
}

function buildSortedFinalStates(
  trackers: Record<string, MilestoneRuntimeTracker>,
): Readonly<Record<string, MilestoneState>> {
  const sortedIds = Object.getOwnPropertyNames(trackers).sort(compareUtf8Codepoints);
  const out: Record<string, MilestoneState> = {};
  for (const id of sortedIds) {
    Object.defineProperty(out, id, {
      value: trackers[id].state,
      enumerable: true,
      writable: false,
      configurable: false,
    });
  }
  return Object.freeze(out);
}

function verifyMilestoneEscrowLedgerInternal(
  input: unknown,
  options: VerifyMilestoneEscrowOptions | undefined,
  ignoreDeclaredDigestMismatch: boolean,
): {
  readonly report: MilestoneEscrowVerificationReport;
  readonly computedDigest: string | null;
} {
  const findings: MilestoneEscrowFinding[] = [];

  // 1. Validate & snapshot options
  let parsedOpts: ParsedVerifyOptions;
  try {
    parsedOpts = parseVerifyOptions(options);
  } catch (err) {
    if (err instanceof MilestoneEscrowError) {
      findings.push(makeFinding(err.code, err.field ?? 'options', err.message));
    } else {
      findings.push(
        makeFinding(
          'INVALID_INPUT',
          'options',
          err instanceof Error ? err.message : 'Invalid verification options.',
        ),
      );
    }
    return { report: makeFailedReport(findings), computedDigest: null };
  }

  // 2. Single-read TOCTOU-safe deep snapshot of untrusted ledger
  const maxNodes =
    (MILESTONE_ESCROW_MAX_MILESTONES + MILESTONE_ESCROW_MAX_TRANSITIONS + 2) * 32;
  let snap: Record<string, unknown>;
  try {
    snap = snapshotUntrustedRecord(
      input,
      'ledger',
      {
        nodes: 0,
        maxNodes,
        maxDepth: MILESTONE_ESCROW_MAX_METADATA_DEPTH + 4,
        topLevelArrayLimits: {
          milestones: MILESTONE_ESCROW_MAX_MILESTONES,
          transitions: MILESTONE_ESCROW_MAX_TRANSITIONS,
        },
        metadataAtDepth: 2,
      },
      0,
      new Set(),
    );
  } catch (err) {
    if (err instanceof MilestoneEscrowError) {
      findings.push(makeFinding(err.code, err.field ?? 'ledger', err.message));
    } else {
      findings.push(
        makeFinding(
          'INVALID_INPUT',
          'ledger',
          err instanceof Error ? err.message : 'Failed to snapshot milestone escrow ledger.',
        ),
      );
    }
    return { report: makeFailedReport(findings), computedDigest: null };
  }

  for (const key of Object.getOwnPropertyNames(snap)) {
    if (!ALLOWED_LEDGER_KEYS.has(key)) {
      recordUnexpectedProperty(key, snap[key], 'ledger', 'ledger', findings);
    }
  }

  // 3. Top-level schemaVersion, strict devnet cluster/network, ledgerId, pubkeys, rpcUrl, copy
  let schemaVersion: string | null = MILESTONE_ESCROW_SCHEMA_VERSION;
  if (snap.schemaVersion !== undefined) {
    schemaVersion =
      typeof snap.schemaVersion === 'string'
        ? sanitizeDiagnosticString(snap.schemaVersion, 64)
        : null;
    if (snap.schemaVersion !== MILESTONE_ESCROW_SCHEMA_VERSION) {
      if (typeof snap.schemaVersion === 'string' && !LONE_SURROGATE_RE.test(snap.schemaVersion)) {
        const nonDevnetHits = scanNonDevnetText(snap.schemaVersion);
        if (nonDevnetHits.length > 0) {
          findings.push(
            makeFinding(
              'NON_DEVNET_NETWORK',
              'ledger.schemaVersion',
              `ledger.schemaVersion references disallowed non-devnet network marker (${nonDevnetHits.join(', ')}).`,
              { details: { matchedRules: nonDevnetHits } },
            ),
          );
        }
        const financialHits = scanFinancialText(snap.schemaVersion);
        if (financialHits.length > 0) {
          findings.push(
            makeFinding(
              'FINANCIAL_LANGUAGE_VIOLATION',
              'ledger.schemaVersion',
              `ledger.schemaVersion contains prohibited investment or financial-return language (${financialHits.join(', ')}).`,
              { details: { matchedRules: financialHits } },
            ),
          );
        }
      }
      findings.push(
        makeFinding(
          'SCHEMA_VERSION_MISMATCH',
          'ledger.schemaVersion',
          `Unsupported schemaVersion "${sanitizeDiagnosticString(snap.schemaVersion)}". Expected "${MILESTONE_ESCROW_SCHEMA_VERSION}".`,
        ),
      );
    }
  }

  let validatedCluster: MilestoneCluster | null = null;
  const hasCluster = Object.prototype.hasOwnProperty.call(snap, 'cluster');
  const hasNetwork = Object.prototype.hasOwnProperty.call(snap, 'network');
  let reportedCluster: string | null = hasCluster
    ? typeof snap.cluster === 'string'
      ? sanitizeDiagnosticString(snap.cluster, 64)
      : null
    : null;
  let reportedNetwork: string | null = hasNetwork
    ? typeof snap.network === 'string'
      ? sanitizeDiagnosticString(snap.network, 64)
      : null
    : null;

  if (!hasCluster && !hasNetwork) {
    findings.push(
      makeFinding(
        'NON_DEVNET_NETWORK',
        'ledger.cluster',
        'Ledger must explicitly declare cluster and/or network strictly equal to "devnet".',
      ),
    );
  } else {
    let clusterOk = true;
    let networkOk = true;
    if (hasCluster) {
      try {
        assertMilestoneDevnetCluster(snap.cluster, 'ledger.cluster');
      } catch (err) {
        clusterOk = false;
        if (err instanceof MilestoneEscrowError) {
          findings.push(makeFinding(err.code, err.field ?? 'ledger.cluster', err.message));
        } else {
          findings.push(makeFinding('NON_DEVNET_NETWORK', 'ledger.cluster', 'Invalid cluster.'));
        }
      }
    }
    if (hasNetwork) {
      try {
        assertMilestoneDevnetCluster(snap.network, 'ledger.network');
      } catch (err) {
        networkOk = false;
        if (err instanceof MilestoneEscrowError) {
          findings.push(makeFinding(err.code, err.field ?? 'ledger.network', err.message));
        } else {
          findings.push(makeFinding('NON_DEVNET_NETWORK', 'ledger.network', 'Invalid network.'));
        }
      }
    }
    if (clusterOk && networkOk) {
      validatedCluster = MILESTONE_ESCROW_CLUSTER;
      reportedCluster = MILESTONE_ESCROW_CLUSTER;
      reportedNetwork = MILESTONE_ESCROW_CLUSTER;
    }
  }

  let validatedLedgerId: string | null = null;
  const reportedLedgerId =
    typeof snap.ledgerId === 'string' ? sanitizeDiagnosticString(snap.ledgerId, 128) : null;
  try {
    validatedLedgerId = assertPolicyTextSafe(
      snap.ledgerId,
      'ledger.ledgerId',
      MILESTONE_ESCROW_MAX_IDENTIFIER_LENGTH,
      { identifierOnly: true },
    );
    if (
      parsedOpts.expectedLedgerId !== undefined &&
      validatedLedgerId !== parsedOpts.expectedLedgerId
    ) {
      findings.push(
        makeFinding(
          'LEDGER_ID_MISMATCH',
          'ledger.ledgerId',
          `ledgerId "${validatedLedgerId}" does not match options.expectedLedgerId "${parsedOpts.expectedLedgerId}".`,
        ),
      );
    }
  } catch (err) {
    if (err instanceof MilestoneEscrowError) {
      findings.push(makeFinding(err.code, err.field ?? 'ledger.ledgerId', err.message));
    } else {
      findings.push(makeFinding('INVALID_INPUT', 'ledger.ledgerId', 'Invalid ledgerId.'));
    }
  }

  let validatedEscrowPubkey: string | null = null;
  try {
    validatedEscrowPubkey = validateMilestonePubkey(snap.escrowPubkey, 'ledger.escrowPubkey');
    if (
      parsedOpts.expectedEscrowPubkey !== undefined &&
      validatedEscrowPubkey !== parsedOpts.expectedEscrowPubkey
    ) {
      findings.push(
        makeFinding(
          'ESCROW_PUBKEY_MISMATCH',
          'ledger.escrowPubkey',
          `escrowPubkey "${validatedEscrowPubkey}" does not match options.expectedEscrowPubkey.`,
        ),
      );
    }
  } catch (err) {
    if (err instanceof MilestoneEscrowError) {
      findings.push(makeFinding(err.code, err.field ?? 'ledger.escrowPubkey', err.message));
    } else {
      findings.push(makeFinding('INVALID_PUBKEY', 'ledger.escrowPubkey', 'Invalid escrowPubkey.'));
    }
  }

  let validatedAuthorityPubkey: string | null = null;
  try {
    validatedAuthorityPubkey = validateMilestonePubkey(
      snap.authorityPubkey,
      'ledger.authorityPubkey',
    );
    if (
      parsedOpts.expectedAuthorityPubkey !== undefined &&
      validatedAuthorityPubkey !== parsedOpts.expectedAuthorityPubkey
    ) {
      findings.push(
        makeFinding(
          'AUTHORITY_PUBKEY_MISMATCH',
          'ledger.authorityPubkey',
          `authorityPubkey "${validatedAuthorityPubkey}" does not match options.expectedAuthorityPubkey.`,
        ),
      );
    }
  } catch (err) {
    if (err instanceof MilestoneEscrowError) {
      findings.push(makeFinding(err.code, err.field ?? 'ledger.authorityPubkey', err.message));
    } else {
      findings.push(
        makeFinding('INVALID_PUBKEY', 'ledger.authorityPubkey', 'Invalid authorityPubkey.'),
      );
    }
  }

  let validatedRpcUrl: string | null = null;
  if (snap.rpcUrl !== undefined) {
    try {
      validatedRpcUrl = validateMilestoneDevnetRpcUrl(snap.rpcUrl, 'ledger.rpcUrl');
    } catch (err) {
      if (err instanceof MilestoneEscrowError) {
        findings.push(makeFinding(err.code, err.field ?? 'ledger.rpcUrl', err.message));
      } else {
        findings.push(makeFinding('NON_DEVNET_NETWORK', 'ledger.rpcUrl', 'Invalid devnet rpcUrl.'));
      }
    }
  }

  let validatedTitle: string | null = null;
  if (snap.title !== undefined) {
    try {
      validatedTitle = assertPolicyTextSafe(snap.title, 'ledger.title', 256, { allowEmpty: false });
    } catch (err) {
      if (err instanceof MilestoneEscrowError) {
        findings.push(makeFinding(err.code, err.field ?? 'ledger.title', err.message));
      } else {
        findings.push(makeFinding('INVALID_INPUT', 'ledger.title', 'Invalid title.'));
      }
    }
  }

  let validatedDescription: string | null = null;
  if (snap.description !== undefined) {
    try {
      validatedDescription = assertPolicyTextSafe(
        snap.description,
        'ledger.description',
        MILESTONE_ESCROW_MAX_STRING_LENGTH,
        { allowEmpty: false },
      );
    } catch (err) {
      if (err instanceof MilestoneEscrowError) {
        findings.push(makeFinding(err.code, err.field ?? 'ledger.description', err.message));
      } else {
        findings.push(makeFinding('INVALID_INPUT', 'ledger.description', 'Invalid description.'));
      }
    }
  }

  let declaredLedgerDigest: string | null = null;
  let declaredDigestFormatErrorCount = 0;
  if (snap.ledgerDigestSha256 !== undefined) {
    const beforeDigestFindingCount = findings.length;
    try {
      declaredLedgerDigest = validateSha256Hex(snap.ledgerDigestSha256, 'ledger.ledgerDigestSha256');
    } catch (err) {
      if (err instanceof MilestoneEscrowError) {
        findings.push(makeFinding(err.code, err.field ?? 'ledger.ledgerDigestSha256', err.message));
      } else {
        findings.push(
          makeFinding(
            'INVALID_HASH_FORMAT',
            'ledger.ledgerDigestSha256',
            'Invalid ledgerDigestSha256.',
          ),
        );
      }
      declaredDigestFormatErrorCount = findings.length - beforeDigestFindingCount;
    }
  }

  // 4. Validate milestones & transitions array shapes
  if (!Array.isArray(snap.milestones)) {
    findings.push(
      makeFinding('INVALID_INPUT', 'ledger.milestones', 'ledger.milestones must be an array.'),
    );
  }
  if (!Array.isArray(snap.transitions)) {
    findings.push(
      makeFinding('INVALID_INPUT', 'ledger.transitions', 'ledger.transitions must be an array.'),
    );
  }
  if (!Array.isArray(snap.milestones) || !Array.isArray(snap.transitions)) {
    return {
      report: makeFailedReport(findings, {
        schemaVersion,
        cluster: reportedCluster,
        network: reportedNetwork,
        ledgerId: validatedLedgerId ?? reportedLedgerId,
        escrowPubkey: validatedEscrowPubkey,
        authorityPubkey: validatedAuthorityPubkey,
        milestoneCount: Array.isArray(snap.milestones) ? snap.milestones.length : 0,
        transitionCount: Array.isArray(snap.transitions) ? snap.transitions.length : 0,
      }),
      computedDigest: null,
    };
  }

  const rawMilestones = snap.milestones as unknown[];
  const rawTransitions = snap.transitions as unknown[];

  if (rawMilestones.length > MILESTONE_ESCROW_MAX_MILESTONES) {
    findings.push(
      makeFinding(
        'INVALID_INPUT',
        'ledger.milestones',
        `ledger.milestones exceeds maximum supported count (${MILESTONE_ESCROW_MAX_MILESTONES}).`,
      ),
    );
    return {
      report: makeFailedReport(findings, {
        schemaVersion,
        cluster: reportedCluster,
        network: reportedNetwork,
        ledgerId: validatedLedgerId ?? reportedLedgerId,
        escrowPubkey: validatedEscrowPubkey,
        authorityPubkey: validatedAuthorityPubkey,
        milestoneCount: rawMilestones.length,
        transitionCount: rawTransitions.length,
      }),
      computedDigest: null,
    };
  }

  if (rawTransitions.length > MILESTONE_ESCROW_MAX_TRANSITIONS) {
    findings.push(
      makeFinding(
        'INVALID_INPUT',
        'ledger.transitions',
        `ledger.transitions exceeds maximum supported count (${MILESTONE_ESCROW_MAX_TRANSITIONS}).`,
      ),
    );
    return {
      report: makeFailedReport(findings, {
        schemaVersion,
        cluster: reportedCluster,
        network: reportedNetwork,
        ledgerId: validatedLedgerId ?? reportedLedgerId,
        escrowPubkey: validatedEscrowPubkey,
        authorityPubkey: validatedAuthorityPubkey,
        milestoneCount: rawMilestones.length,
        transitionCount: rawTransitions.length,
      }),
      computedDigest: null,
    };
  }

  // 5. Validate every milestone definition
  const trackers = Object.create(null) as Record<string, MilestoneRuntimeTracker>;
  const knownMalformedMilestoneIds = Object.create(null) as Record<string, true>;
  const canonicalMilestones: CanonicalMilestoneRecord[] = [];
  let totalEscrowLamports = 0n;

  for (let i = 0; i < rawMilestones.length; i++) {
    const mField = `ledger.milestones[${i}]`;
    const rawM = rawMilestones[i];
    if (rawM === null || typeof rawM !== 'object' || Array.isArray(rawM)) {
      findings.push(makeFinding('INVALID_INPUT', mField, `${mField} must be a plain object.`));
      continue;
    }
    const mRec = rawM as Record<string, unknown>;
    for (const key of Object.getOwnPropertyNames(mRec)) {
      if (!ALLOWED_MILESTONE_KEYS.has(key)) {
        recordUnexpectedProperty(key, mRec[key], mField, mField, findings);
      }
    }

    if (Object.prototype.hasOwnProperty.call(mRec, 'cluster')) {
      try {
        assertMilestoneDevnetCluster(mRec.cluster, `${mField}.cluster`);
      } catch (err) {
        if (err instanceof MilestoneEscrowError) {
          findings.push(makeFinding(err.code, err.field ?? `${mField}.cluster`, err.message));
        }
      }
    }
    if (Object.prototype.hasOwnProperty.call(mRec, 'network')) {
      try {
        assertMilestoneDevnetCluster(mRec.network, `${mField}.network`);
      } catch (err) {
        if (err instanceof MilestoneEscrowError) {
          findings.push(makeFinding(err.code, err.field ?? `${mField}.network`, err.message));
        }
      }
    }

    let milestoneId: string | null = null;
    try {
      milestoneId = assertPolicyTextSafe(
        mRec.milestoneId,
        `${mField}.milestoneId`,
        MILESTONE_ESCROW_MAX_IDENTIFIER_LENGTH,
        { identifierOnly: true },
      );
      if (trackers[milestoneId] !== undefined || knownMalformedMilestoneIds[milestoneId]) {
        findings.push(
          makeFinding(
            'DUPLICATE_MILESTONE_ID',
            `${mField}.milestoneId`,
            `Duplicate milestoneId "${milestoneId}".`,
            { milestoneId },
          ),
        );
        milestoneId = null;
      }
    } catch (err) {
      if (err instanceof MilestoneEscrowError) {
        findings.push(makeFinding(err.code, err.field ?? `${mField}.milestoneId`, err.message));
      } else {
        findings.push(makeFinding('INVALID_INPUT', `${mField}.milestoneId`, 'Invalid milestoneId.'));
      }
    }

    const mIdExtra = milestoneId !== null ? { milestoneId } : {};

    if (mRec.initialState !== undefined) {
      try {
        const initState = parseMilestoneState(mRec.initialState, `${mField}.initialState`);
        if (initState !== 'pending') {
          findings.push(
            makeFinding(
              'INVALID_INITIAL_STATE',
              `${mField}.initialState`,
              `Milestone must initialize in "pending" state (received "${initState}").`,
              mIdExtra,
            ),
          );
        }
      } catch (err) {
        if (err instanceof MilestoneEscrowError) {
          findings.push(makeFinding(err.code, err.field ?? `${mField}.initialState`, err.message, mIdExtra));
        }
      }
    }

    let title: string | null = null;
    try {
      title = assertPolicyTextSafe(mRec.title, `${mField}.title`, 256, { allowEmpty: false });
    } catch (err) {
      if (err instanceof MilestoneEscrowError) {
        findings.push(makeFinding(err.code, err.field ?? `${mField}.title`, err.message, mIdExtra));
      } else {
        findings.push(makeFinding('INVALID_INPUT', `${mField}.title`, 'Invalid milestone title.', mIdExtra));
      }
    }

    let description: string | null = null;
    if (mRec.description !== undefined) {
      try {
        description = assertPolicyTextSafe(
          mRec.description,
          `${mField}.description`,
          MILESTONE_ESCROW_MAX_STRING_LENGTH,
          { allowEmpty: false },
        );
      } catch (err) {
        if (err instanceof MilestoneEscrowError) {
          findings.push(makeFinding(err.code, err.field ?? `${mField}.description`, err.message, mIdExtra));
        } else {
          findings.push(
            makeFinding('INVALID_INPUT', `${mField}.description`, 'Invalid milestone description.', mIdExtra),
          );
        }
      }
    }

    let achievementKey: string | null = null;
    if (mRec.achievementKey !== undefined) {
      try {
        achievementKey = assertPolicyTextSafe(
          mRec.achievementKey,
          `${mField}.achievementKey`,
          MILESTONE_ESCROW_MAX_IDENTIFIER_LENGTH,
          { identifierOnly: true },
        );
      } catch (err) {
        if (err instanceof MilestoneEscrowError) {
          findings.push(
            makeFinding(err.code, err.field ?? `${mField}.achievementKey`, err.message, mIdExtra),
          );
        }
      }
    }

    let rewardLamports: bigint | null = null;
    try {
      rewardLamports = parseMilestoneU64(mRec.rewardLamports, `${mField}.rewardLamports`);
      totalEscrowLamports = addU64Checked(totalEscrowLamports, rewardLamports, 'totalEscrowLamports');
    } catch (err) {
      if (err instanceof MilestoneEscrowError) {
        findings.push(
          makeFinding(err.code, err.field ?? `${mField}.rewardLamports`, err.message, mIdExtra),
        );
      } else {
        findings.push(
          makeFinding('BIGINT_BOUNDS_VIOLATION', `${mField}.rewardLamports`, 'Invalid rewardLamports.', mIdExtra),
        );
      }
    }

    let createdAtMs: number | null = null;
    try {
      createdAtMs = parseSafeTimestampMs(mRec.createdAtMs, `${mField}.createdAtMs`);
      if (parsedOpts.minTimestampMs !== undefined && createdAtMs < parsedOpts.minTimestampMs) {
        findings.push(
          makeFinding(
            'TIMESTAMP_OUT_OF_BOUNDS',
            `${mField}.createdAtMs`,
            `createdAtMs (${createdAtMs}) is earlier than minTimestampMs (${parsedOpts.minTimestampMs}).`,
            mIdExtra,
          ),
        );
      }
      if (parsedOpts.maxTimestampMs !== undefined && createdAtMs > parsedOpts.maxTimestampMs) {
        findings.push(
          makeFinding(
            'TIMESTAMP_OUT_OF_BOUNDS',
            `${mField}.createdAtMs`,
            `createdAtMs (${createdAtMs}) exceeds maxTimestampMs (${parsedOpts.maxTimestampMs}).`,
            mIdExtra,
          ),
        );
      }
    } catch (err) {
      if (err instanceof MilestoneEscrowError) {
        findings.push(makeFinding(err.code, err.field ?? `${mField}.createdAtMs`, err.message, mIdExtra));
      }
    }

    let expiresAtMs: number | null = null;
    try {
      expiresAtMs = parseSafeTimestampMs(mRec.expiresAtMs, `${mField}.expiresAtMs`);
    } catch (err) {
      if (err instanceof MilestoneEscrowError) {
        findings.push(makeFinding(err.code, err.field ?? `${mField}.expiresAtMs`, err.message, mIdExtra));
      }
    }

    if (createdAtMs !== null && expiresAtMs !== null && expiresAtMs <= createdAtMs) {
      findings.push(
        makeFinding(
          'INVALID_EXPIRY_WINDOW',
          `${mField}.expiresAtMs`,
          `expiresAtMs (${expiresAtMs}) must be strictly greater than createdAtMs (${createdAtMs}).`,
          { ...mIdExtra, details: { createdAtMs, expiresAtMs } },
        ),
      );
    }

    let claimantPubkey: string | null = null;
    if (mRec.claimantPubkey !== undefined) {
      try {
        claimantPubkey = validateMilestonePubkey(mRec.claimantPubkey, `${mField}.claimantPubkey`);
      } catch (err) {
        if (err instanceof MilestoneEscrowError) {
          findings.push(
            makeFinding(err.code, err.field ?? `${mField}.claimantPubkey`, err.message, mIdExtra),
          );
        }
      }
    }

    let proofCommitmentSha256: string | null = null;
    if (mRec.proofCommitmentSha256 !== undefined) {
      try {
        proofCommitmentSha256 = validateSha256Hex(
          mRec.proofCommitmentSha256,
          `${mField}.proofCommitmentSha256`,
        );
      } catch (err) {
        if (err instanceof MilestoneEscrowError) {
          findings.push(
            makeFinding(
              err.code,
              err.field ?? `${mField}.proofCommitmentSha256`,
              err.message,
              mIdExtra,
            ),
          );
        }
      }
    }

    let metadata: Readonly<Record<string, CanonicalMilestoneMetadataValue>> | null = null;
    try {
      metadata = validateCanonicalMetadata(mRec.metadata, `${mField}.metadata`);
    } catch (err) {
      if (err instanceof MilestoneEscrowError) {
        findings.push(makeFinding(err.code, err.field ?? `${mField}.metadata`, err.message, mIdExtra));
      }
    }

    if (
      milestoneId !== null &&
      title !== null &&
      rewardLamports !== null &&
      createdAtMs !== null &&
      expiresAtMs !== null
    ) {
      const def: CanonicalMilestoneRecord = Object.freeze({
        milestoneId,
        title,
        description,
        achievementKey,
        rewardLamports,
        createdAtMs,
        expiresAtMs,
        claimantPubkey,
        proofCommitmentSha256,
        metadata,
      });
      canonicalMilestones.push(def);
      trackers[milestoneId] = {
        definition: def,
        state: 'pending',
        lastTimestampMs: createdAtMs,
        verifiedProofHashSha256: null,
        claimedByPubkey: null,
        claimedLamports: null,
      };
    } else if (milestoneId !== null) {
      knownMalformedMilestoneIds[milestoneId] = true;
    }
  }

  // 6. Execute and verify state-machine transitions with replay & idempotency protection
  const seenIdempotencyKeys = Object.create(null) as Record<
    string,
    { readonly index: number; readonly rawKey: string }
  >;
  const claimedMilestoneFirstIndex = Object.create(null) as Record<string, number>;
  const canonicalTransitions: CanonicalTransitionRecord[] = [];
  let totalClaimedLamports = 0n;
  let totalExpiredLamports = 0n;
  let prevGlobalTimestampMs: number | null = null;

  for (let i = 0; i < rawTransitions.length; i++) {
    const tField = `ledger.transitions[${i}]`;
    const rawT = rawTransitions[i];
    if (rawT === null || typeof rawT !== 'object' || Array.isArray(rawT)) {
      findings.push(
        makeFinding('INVALID_INPUT', tField, `${tField} must be a plain object.`, {
          transitionIndex: i,
        }),
      );
      continue;
    }
    const tRec = rawT as Record<string, unknown>;
    const startFindingCount = findings.length;

    for (const key of Object.getOwnPropertyNames(tRec)) {
      if (!ALLOWED_TRANSITION_KEYS.has(key)) {
        recordUnexpectedProperty(key, tRec[key], tField, tField, findings, { transitionIndex: i });
      }
    }

    if (Object.prototype.hasOwnProperty.call(tRec, 'cluster')) {
      try {
        assertMilestoneDevnetCluster(tRec.cluster, `${tField}.cluster`);
      } catch (err) {
        if (err instanceof MilestoneEscrowError) {
          findings.push(
            makeFinding(err.code, err.field ?? `${tField}.cluster`, err.message, {
              transitionIndex: i,
            }),
          );
        }
      }
    }
    if (Object.prototype.hasOwnProperty.call(tRec, 'network')) {
      try {
        assertMilestoneDevnetCluster(tRec.network, `${tField}.network`);
      } catch (err) {
        if (err instanceof MilestoneEscrowError) {
          findings.push(
            makeFinding(err.code, err.field ?? `${tField}.network`, err.message, {
              transitionIndex: i,
            }),
          );
        }
      }
    }

    // 6a. Strict idempotencyKey + ledger-wide case-insensitive replay rejection
    let idempotencyKey: string | null = null;
    try {
      idempotencyKey = assertPolicyTextSafe(
        tRec.idempotencyKey,
        `${tField}.idempotencyKey`,
        MILESTONE_ESCROW_MAX_IDEMPOTENCY_KEY_LENGTH,
        { idempotencyKey: true },
      );
      const idempotencyLookupKey = idempotencyKey.toLowerCase();
      const existingIdem = seenIdempotencyKeys[idempotencyLookupKey];
      if (existingIdem !== undefined) {
        const collisionKind =
          existingIdem.rawKey === idempotencyKey
            ? 'replayed'
            : `collides case-insensitively with "${existingIdem.rawKey}"`;
        findings.push(
          makeFinding(
            'DUPLICATE_IDEMPOTENCY_KEY',
            `${tField}.idempotencyKey`,
            `Duplicate idempotencyKey "${idempotencyKey}" ${collisionKind} (first seen at transitions[${existingIdem.index}]).`,
            {
              transitionIndex: i,
              details: {
                idempotencyKey,
                firstIdempotencyKey: existingIdem.rawKey,
                firstTransitionIndex: existingIdem.index,
                duplicateTransitionIndex: i,
              },
            },
          ),
        );
      } else {
        seenIdempotencyKeys[idempotencyLookupKey] = { index: i, rawKey: idempotencyKey };
      }
    } catch (err) {
      if (err instanceof MilestoneEscrowError) {
        findings.push(
          makeFinding(err.code, err.field ?? `${tField}.idempotencyKey`, err.message, {
            transitionIndex: i,
          }),
        );
      } else {
        findings.push(
          makeFinding('INVALID_IDEMPOTENCY_KEY', `${tField}.idempotencyKey`, 'Invalid idempotencyKey.', {
            transitionIndex: i,
          }),
        );
      }
    }

    // 6b. milestoneId lookup
    let milestoneId: string | null = null;
    try {
      milestoneId = assertPolicyTextSafe(
        tRec.milestoneId,
        `${tField}.milestoneId`,
        MILESTONE_ESCROW_MAX_IDENTIFIER_LENGTH,
        { identifierOnly: true },
      );
    } catch (err) {
      if (err instanceof MilestoneEscrowError) {
        findings.push(
          makeFinding(err.code, err.field ?? `${tField}.milestoneId`, err.message, {
            transitionIndex: i,
          }),
        );
      } else {
        findings.push(
          makeFinding('INVALID_INPUT', `${tField}.milestoneId`, 'Invalid milestoneId.', {
            transitionIndex: i,
          }),
        );
      }
    }

    const tracker = milestoneId !== null ? trackers[milestoneId] : undefined;
    const tCtx = {
      ...(milestoneId !== null ? { milestoneId } : {}),
      transitionIndex: i,
    };

    if (
      milestoneId !== null &&
      tracker === undefined &&
      !knownMalformedMilestoneIds[milestoneId]
    ) {
      findings.push(
        makeFinding(
          'UNKNOWN_MILESTONE_ID',
          `${tField}.milestoneId`,
          `Transition references unknown milestoneId "${milestoneId}".`,
          tCtx,
        ),
      );
    }

    // 6c. fromState & toState parsing
    let fromState: MilestoneState | null = null;
    try {
      fromState = parseMilestoneState(tRec.fromState, `${tField}.fromState`);
    } catch (err) {
      if (err instanceof MilestoneEscrowError) {
        findings.push(makeFinding(err.code, err.field ?? `${tField}.fromState`, err.message, tCtx));
      }
    }

    let toState: MilestoneState | null = null;
    try {
      toState = parseMilestoneState(tRec.toState, `${tField}.toState`);
    } catch (err) {
      if (err instanceof MilestoneEscrowError) {
        findings.push(makeFinding(err.code, err.field ?? `${tField}.toState`, err.message, tCtx));
      }
    }

    // 6d. Timestamp validation & per-milestone monotonicity
    let timestampMs: number | null = null;
    try {
      timestampMs = parseSafeTimestampMs(tRec.timestampMs, `${tField}.timestampMs`);
      if (parsedOpts.minTimestampMs !== undefined && timestampMs < parsedOpts.minTimestampMs) {
        findings.push(
          makeFinding(
            'TIMESTAMP_OUT_OF_BOUNDS',
            `${tField}.timestampMs`,
            `Transition timestampMs (${timestampMs}) is earlier than minTimestampMs (${parsedOpts.minTimestampMs}).`,
            tCtx,
          ),
        );
      }
      if (parsedOpts.maxTimestampMs !== undefined && timestampMs > parsedOpts.maxTimestampMs) {
        findings.push(
          makeFinding(
            'TIMESTAMP_OUT_OF_BOUNDS',
            `${tField}.timestampMs`,
            `Transition timestampMs (${timestampMs}) exceeds maxTimestampMs (${parsedOpts.maxTimestampMs}).`,
            tCtx,
          ),
        );
      }
      if (
        parsedOpts.requireGlobalMonotonicTimestamps &&
        prevGlobalTimestampMs !== null &&
        timestampMs < prevGlobalTimestampMs
      ) {
        findings.push(
          makeFinding(
            'TIMESTAMP_REGRESSION',
            `${tField}.timestampMs`,
            `Global timestamp regression at transitions[${i}]: ${timestampMs} < previous ${prevGlobalTimestampMs}.`,
            { ...tCtx, details: { prevTimestampMs: prevGlobalTimestampMs, timestampMs } },
          ),
        );
      }
      prevGlobalTimestampMs =
        prevGlobalTimestampMs === null ? timestampMs : Math.max(prevGlobalTimestampMs, timestampMs);

      if (tracker !== undefined) {
        if (timestampMs < tracker.definition.createdAtMs) {
          findings.push(
            makeFinding(
              'TIMESTAMP_BEFORE_CREATION',
              `${tField}.timestampMs`,
              `Transition timestampMs (${timestampMs}) precedes milestone createdAtMs (${tracker.definition.createdAtMs}).`,
              {
                ...tCtx,
                details: { createdAtMs: tracker.definition.createdAtMs, timestampMs },
              },
            ),
          );
        } else if (timestampMs < tracker.lastTimestampMs) {
          findings.push(
            makeFinding(
              'TIMESTAMP_REGRESSION',
              `${tField}.timestampMs`,
              `Non-monotonic timestamp for milestone "${tracker.definition.milestoneId}": ${timestampMs} < previous ${tracker.lastTimestampMs}.`,
              {
                ...tCtx,
                details: { prevTimestampMs: tracker.lastTimestampMs, timestampMs },
              },
            ),
          );
        }
      }
    } catch (err) {
      if (err instanceof MilestoneEscrowError) {
        findings.push(
          makeFinding(err.code, err.field ?? `${tField}.timestampMs`, err.message, tCtx),
        );
      }
    }

    // 6e. Validate optional / transition-specific fields
    let proofHashSha256: string | null = null;
    if (tRec.proofHashSha256 !== undefined) {
      try {
        proofHashSha256 = validateSha256Hex(tRec.proofHashSha256, `${tField}.proofHashSha256`);
      } catch (err) {
        if (err instanceof MilestoneEscrowError) {
          findings.push(
            makeFinding(err.code, err.field ?? `${tField}.proofHashSha256`, err.message, tCtx),
          );
        }
      }
    }

    let verifierPubkey: string | null = null;
    if (tRec.verifierPubkey !== undefined) {
      try {
        verifierPubkey = validateMilestonePubkey(tRec.verifierPubkey, `${tField}.verifierPubkey`);
      } catch (err) {
        if (err instanceof MilestoneEscrowError) {
          findings.push(
            makeFinding(err.code, err.field ?? `${tField}.verifierPubkey`, err.message, tCtx),
          );
        }
      }
    }

    let verifierRef: string | null = null;
    if (tRec.verifierRef !== undefined) {
      try {
        verifierRef = assertPolicyTextSafe(
          tRec.verifierRef,
          `${tField}.verifierRef`,
          MILESTONE_ESCROW_MAX_IDENTIFIER_LENGTH,
          { identifierOnly: true },
        );
      } catch (err) {
        if (err instanceof MilestoneEscrowError) {
          findings.push(
            makeFinding(err.code, err.field ?? `${tField}.verifierRef`, err.message, tCtx),
          );
        }
      }
    }

    let claimantPubkey: string | null = null;
    if (tRec.claimantPubkey !== undefined) {
      try {
        claimantPubkey = validateMilestonePubkey(tRec.claimantPubkey, `${tField}.claimantPubkey`);
      } catch (err) {
        if (err instanceof MilestoneEscrowError) {
          findings.push(
            makeFinding(err.code, err.field ?? `${tField}.claimantPubkey`, err.message, tCtx),
          );
        }
      }
    }

    let rewardLamports: bigint | null = null;
    if (tRec.rewardLamports !== undefined) {
      try {
        rewardLamports = parseMilestoneU64(tRec.rewardLamports, `${tField}.rewardLamports`);
      } catch (err) {
        if (err instanceof MilestoneEscrowError) {
          findings.push(
            makeFinding(err.code, err.field ?? `${tField}.rewardLamports`, err.message, tCtx),
          );
        }
      }
    }

    let claimProofSha256: string | null = null;
    if (tRec.claimProofSha256 !== undefined) {
      try {
        claimProofSha256 = validateSha256Hex(tRec.claimProofSha256, `${tField}.claimProofSha256`);
      } catch (err) {
        if (err instanceof MilestoneEscrowError) {
          findings.push(
            makeFinding(err.code, err.field ?? `${tField}.claimProofSha256`, err.message, tCtx),
          );
        }
      }
    }

    let reason: string | null = null;
    if (tRec.reason !== undefined) {
      try {
        reason = assertPolicyTextSafe(tRec.reason, `${tField}.reason`, 256, { allowEmpty: false });
      } catch (err) {
        if (err instanceof MilestoneEscrowError) {
          findings.push(makeFinding(err.code, err.field ?? `${tField}.reason`, err.message, tCtx));
        }
      }
    }

    let metadata: Readonly<Record<string, CanonicalMilestoneMetadataValue>> | null = null;
    try {
      metadata = validateCanonicalMetadata(tRec.metadata, `${tField}.metadata`);
    } catch (err) {
      if (err instanceof MilestoneEscrowError) {
        findings.push(makeFinding(err.code, err.field ?? `${tField}.metadata`, err.message, tCtx));
      }
    }

    // 6f. Enforce monotonic state-machine transition rules
    if (tracker !== undefined && fromState !== null && toState !== null) {
      const actualState = tracker.state;

      // Reject duplicate claim attempts on an already-claimed milestone explicitly
      if (
        toState === 'claimed' &&
        (actualState === 'claimed' ||
          claimedMilestoneFirstIndex[tracker.definition.milestoneId] !== undefined)
      ) {
        findings.push(
          makeFinding(
            'DUPLICATE_CLAIM_REJECTED',
            tField,
            `Duplicate reward claim rejected for milestone "${tracker.definition.milestoneId}" (already claimed at transitions[${claimedMilestoneFirstIndex[tracker.definition.milestoneId]}]).`,
            {
              ...tCtx,
              details: {
                actualState,
                declaredFromState: fromState,
                toState,
                firstClaimTransitionIndex: claimedMilestoneFirstIndex[tracker.definition.milestoneId],
              },
            },
          ),
        );
      } else if (TERMINAL_STATE_SET.has(actualState)) {
        findings.push(
          makeFinding(
            'TERMINAL_STATE_TRANSITION',
            tField,
            `Cannot transition milestone "${tracker.definition.milestoneId}" out of terminal state "${actualState}" to "${toState}".`,
            {
              ...tCtx,
              details: { actualState, declaredFromState: fromState, toState },
            },
          ),
        );
      } else if (fromState !== actualState) {
        findings.push(
          makeFinding(
            'INVALID_STATE_TRANSITION',
            `${tField}.fromState`,
            `State mismatch for milestone "${tracker.definition.milestoneId}": actual state is "${actualState}", but transition declared fromState "${fromState}" -> "${toState}".`,
            {
              ...tCtx,
              details: { actualState, declaredFromState: fromState, toState },
            },
          ),
        );
      } else if (!isAllowedMilestoneTransition(actualState, toState)) {
        findings.push(
          makeFinding(
            'INVALID_STATE_TRANSITION',
            tField,
            `Disallowed state transition "${actualState} -> ${toState}" for milestone "${tracker.definition.milestoneId}".`,
            {
              ...tCtx,
              details: { fromState: actualState, toState },
            },
          ),
        );
      } else {
        // Transition edge is structurally allowed — now verify edge preconditions
        if (actualState === 'pending' && toState === 'verified') {
          if (proofHashSha256 === null) {
            if (tRec.proofHashSha256 === undefined) {
              findings.push(
                makeFinding(
                  'INVALID_HASH_FORMAT',
                  `${tField}.proofHashSha256`,
                  `Transition "pending -> verified" requires a 64-character lowercase hex proofHashSha256.`,
                  tCtx,
                ),
              );
            }
          } else if (
            tracker.definition.proofCommitmentSha256 !== null &&
            !constantTimeHexEqual(proofHashSha256, tracker.definition.proofCommitmentSha256)
          ) {
            findings.push(
              makeFinding(
                'PROOF_HASH_MISMATCH',
                `${tField}.proofHashSha256`,
                `proofHashSha256 does not match milestone proofCommitmentSha256.`,
                tCtx,
              ),
            );
          }

          if (
            verifierPubkey === null &&
            verifierRef === null &&
            tRec.verifierPubkey === undefined &&
            tRec.verifierRef === undefined
          ) {
            findings.push(
              makeFinding(
                'MISSING_VERIFIER_REFERENCE',
                tField,
                `Transition "pending -> verified" requires either verifierPubkey or verifierRef.`,
                tCtx,
              ),
            );
          }

          if (timestampMs !== null && timestampMs > tracker.definition.expiresAtMs) {
            findings.push(
              makeFinding(
                'VERIFY_AFTER_EXPIRY',
                `${tField}.timestampMs`,
                `Cannot verify milestone "${tracker.definition.milestoneId}" after expiresAtMs (${timestampMs} > ${tracker.definition.expiresAtMs}).`,
                {
                  ...tCtx,
                  details: { timestampMs, expiresAtMs: tracker.definition.expiresAtMs },
                },
              ),
            );
          }

          if (rewardLamports !== null && rewardLamports !== tracker.definition.rewardLamports) {
            findings.push(
              makeFinding(
                'REWARD_LAMPORTS_MISMATCH',
                `${tField}.rewardLamports`,
                `Transition rewardLamports (${rewardLamports.toString(10)}) does not match milestone rewardLamports (${tracker.definition.rewardLamports.toString(10)}).`,
                tCtx,
              ),
            );
          }

          if (
            claimantPubkey !== null &&
            tracker.definition.claimantPubkey !== null &&
            claimantPubkey !== tracker.definition.claimantPubkey
          ) {
            findings.push(
              makeFinding(
                'CLAIMANT_PUBKEY_MISMATCH',
                `${tField}.claimantPubkey`,
                `claimantPubkey "${claimantPubkey}" does not match designated milestone claimantPubkey.`,
                tCtx,
              ),
            );
          }
        } else if (actualState === 'verified' && toState === 'claimed') {
          if (
            proofHashSha256 !== null &&
            tracker.verifiedProofHashSha256 !== null &&
            !constantTimeHexEqual(proofHashSha256, tracker.verifiedProofHashSha256)
          ) {
            findings.push(
              makeFinding(
                'PROOF_HASH_MISMATCH',
                `${tField}.proofHashSha256`,
                `proofHashSha256 on claim transition does not match verified proofHashSha256.`,
                tCtx,
              ),
            );
          }

          if (claimantPubkey === null) {
            if (tRec.claimantPubkey === undefined) {
              findings.push(
                makeFinding(
                  'INVALID_PUBKEY',
                  `${tField}.claimantPubkey`,
                  `Transition "verified -> claimed" requires a valid Solana Base58 claimantPubkey.`,
                  tCtx,
                ),
              );
            }
          } else if (
            tracker.definition.claimantPubkey !== null &&
            claimantPubkey !== tracker.definition.claimantPubkey
          ) {
            findings.push(
              makeFinding(
                'CLAIMANT_PUBKEY_MISMATCH',
                `${tField}.claimantPubkey`,
                `claimantPubkey "${claimantPubkey}" does not match designated milestone claimantPubkey.`,
                tCtx,
              ),
            );
          }

          if (rewardLamports === null) {
            if (tRec.rewardLamports === undefined) {
              findings.push(
                makeFinding(
                  'BIGINT_BOUNDS_VIOLATION',
                  `${tField}.rewardLamports`,
                  `Transition "verified -> claimed" requires non-zero u64 rewardLamports.`,
                  tCtx,
                ),
              );
            }
          } else {
            if (rewardLamports === 0n) {
              findings.push(
                makeFinding(
                  'ZERO_REWARD_LAMPORTS',
                  `${tField}.rewardLamports`,
                  `Reward claim for milestone "${tracker.definition.milestoneId}" must have strictly non-zero devnet rewardLamports.`,
                  tCtx,
                ),
              );
            }
            if (rewardLamports !== tracker.definition.rewardLamports) {
              findings.push(
                makeFinding(
                  'REWARD_LAMPORTS_MISMATCH',
                  `${tField}.rewardLamports`,
                  `Claimed rewardLamports (${rewardLamports.toString(10)}) does not match milestone rewardLamports (${tracker.definition.rewardLamports.toString(10)}).`,
                  tCtx,
                ),
              );
            }
          }

          if (tracker.definition.rewardLamports === 0n && rewardLamports !== 0n) {
            findings.push(
              makeFinding(
                'ZERO_REWARD_LAMPORTS',
                `${tField}.rewardLamports`,
                `Milestone "${tracker.definition.milestoneId}" has zero escrowed rewardLamports and cannot be claimed.`,
                tCtx,
              ),
            );
          }

          if (timestampMs !== null && timestampMs > tracker.definition.expiresAtMs) {
            findings.push(
              makeFinding(
                'CLAIM_AFTER_EXPIRY',
                `${tField}.timestampMs`,
                `Cannot claim milestone "${tracker.definition.milestoneId}" after expiresAtMs (${timestampMs} > ${tracker.definition.expiresAtMs}).`,
                {
                  ...tCtx,
                  details: { timestampMs, expiresAtMs: tracker.definition.expiresAtMs },
                },
              ),
            );
          }
        } else if ((actualState === 'pending' || actualState === 'verified') && toState === 'expired') {
          if (timestampMs !== null && timestampMs < tracker.definition.expiresAtMs) {
            findings.push(
              makeFinding(
                'PREMATURE_EXPIRY',
                `${tField}.timestampMs`,
                `Cannot expire milestone "${tracker.definition.milestoneId}" before expiresAtMs (${timestampMs} < ${tracker.definition.expiresAtMs}).`,
                {
                  ...tCtx,
                  details: { timestampMs, expiresAtMs: tracker.definition.expiresAtMs },
                },
              ),
            );
          }

          if (rewardLamports !== null && rewardLamports !== tracker.definition.rewardLamports) {
            findings.push(
              makeFinding(
                'REWARD_LAMPORTS_MISMATCH',
                `${tField}.rewardLamports`,
                `Transition rewardLamports (${rewardLamports.toString(10)}) does not match milestone rewardLamports (${tracker.definition.rewardLamports.toString(10)}).`,
                tCtx,
              ),
            );
          }

          if (
            claimantPubkey !== null &&
            tracker.definition.claimantPubkey !== null &&
            claimantPubkey !== tracker.definition.claimantPubkey
          ) {
            findings.push(
              makeFinding(
                'CLAIMANT_PUBKEY_MISMATCH',
                `${tField}.claimantPubkey`,
                `claimantPubkey "${claimantPubkey}" does not match designated milestone claimantPubkey.`,
                tCtx,
              ),
            );
          }

          if (proofHashSha256 !== null) {
            const expectedProof =
              actualState === 'verified'
                ? tracker.verifiedProofHashSha256
                : tracker.definition.proofCommitmentSha256;
            if (expectedProof !== null && !constantTimeHexEqual(proofHashSha256, expectedProof)) {
              findings.push(
                makeFinding(
                  'PROOF_HASH_MISMATCH',
                  `${tField}.proofHashSha256`,
                  `proofHashSha256 on expiry transition does not match milestone proof hash.`,
                  tCtx,
                ),
              );
            }
          }
        }

        // Advance state ONLY if this transition produced zero new findings (fail-closed)
        if (findings.length === startFindingCount && timestampMs !== null && idempotencyKey !== null) {
          tracker.state = toState;
          tracker.lastTimestampMs = timestampMs;
          if (toState === 'verified') {
            tracker.verifiedProofHashSha256 = proofHashSha256;
          } else if (toState === 'claimed' && rewardLamports !== null) {
            tracker.claimedByPubkey = claimantPubkey;
            tracker.claimedLamports = rewardLamports;
            claimedMilestoneFirstIndex[tracker.definition.milestoneId] = i;
            try {
              totalClaimedLamports = addU64Checked(
                totalClaimedLamports,
                rewardLamports,
                'totalClaimedLamports',
              );
            } catch (err) {
              if (err instanceof MilestoneEscrowError) {
                findings.push(makeFinding(err.code, err.field ?? 'totalClaimedLamports', err.message, tCtx));
              }
            }
          } else if (toState === 'expired') {
            try {
              totalExpiredLamports = addU64Checked(
                totalExpiredLamports,
                tracker.definition.rewardLamports,
                'totalExpiredLamports',
              );
            } catch (err) {
              if (err instanceof MilestoneEscrowError) {
                findings.push(makeFinding(err.code, err.field ?? 'totalExpiredLamports', err.message, tCtx));
              }
            }
          }

          canonicalTransitions.push(
            Object.freeze({
              idempotencyKey,
              milestoneId: tracker.definition.milestoneId,
              fromState,
              toState,
              timestampMs,
              proofHashSha256,
              verifierPubkey,
              verifierRef,
              claimantPubkey,
              rewardLamports,
              claimProofSha256,
              reason,
              metadata,
            }),
          );
        }
      }
    }
  }

  // 7. Compute deterministic canonical SHA-256 digest if structurally valid
  //    (still verify options.expectedLedgerDigestSha256 when only declared digest format failed)
  const finalStates = buildSortedFinalStates(trackers);
  let computedDigest: string | null = null;

  if (
    findings.length === declaredDigestFormatErrorCount &&
    validatedCluster !== null &&
    validatedLedgerId !== null &&
    validatedEscrowPubkey !== null &&
    validatedAuthorityPubkey !== null
  ) {
    const sortedMilestones = [...canonicalMilestones].sort((a, b) =>
      compareUtf8Codepoints(a.milestoneId, b.milestoneId),
    );
    computedDigest = computeCanonicalLedgerDigestFromValidated({
      schemaVersion: MILESTONE_ESCROW_SCHEMA_VERSION,
      cluster: validatedCluster,
      network: validatedCluster,
      ledgerId: validatedLedgerId,
      escrowPubkey: validatedEscrowPubkey,
      authorityPubkey: validatedAuthorityPubkey,
      rpcUrl: validatedRpcUrl,
      title: validatedTitle,
      description: validatedDescription,
      sortedMilestones,
      transitions: canonicalTransitions,
      finalStates,
      totalEscrowLamports,
      totalClaimedLamports,
      totalExpiredLamports,
    });

    if (
      !ignoreDeclaredDigestMismatch &&
      declaredLedgerDigest !== null &&
      !constantTimeHexEqual(declaredLedgerDigest, computedDigest)
    ) {
      findings.push(
        makeFinding(
          'LEDGER_DIGEST_MISMATCH',
          'ledger.ledgerDigestSha256',
          'Declared ledgerDigestSha256 does not match the canonical SHA-256 digest recomputed over the milestone escrow ledger.',
          {
            details: {
              expectedLedgerDigestSha256: computedDigest,
              actualLedgerDigestSha256: declaredLedgerDigest,
            },
          },
        ),
      );
    }

    if (
      parsedOpts.expectedLedgerDigestSha256 !== undefined &&
      !constantTimeHexEqual(parsedOpts.expectedLedgerDigestSha256, computedDigest)
    ) {
      findings.push(
        makeFinding(
          'LEDGER_DIGEST_MISMATCH',
          'options.expectedLedgerDigestSha256',
          'Computed ledgerDigestSha256 does not match options.expectedLedgerDigestSha256.',
          {
            details: {
              expectedLedgerDigestSha256: parsedOpts.expectedLedgerDigestSha256,
              actualLedgerDigestSha256: computedDigest,
            },
          },
        ),
      );
    }
  }

  const ok = findings.length === 0;
  const report: MilestoneEscrowVerificationReport = Object.freeze({
    ok,
    verdict: ok ? 'PASS' : 'FAIL',
    schemaVersion,
    cluster: reportedCluster,
    network: reportedNetwork,
    ledgerId: validatedLedgerId ?? reportedLedgerId,
    escrowPubkey: validatedEscrowPubkey,
    authorityPubkey: validatedAuthorityPubkey,
    milestoneCount: rawMilestones.length,
    transitionCount: rawTransitions.length,
    finalStates,
    totalEscrowLamports,
    totalClaimedLamports,
    totalExpiredLamports,
    ledgerDigestSha256: ok ? computedDigest : null,
    findings: Object.freeze(findings),
  });

  return { report, computedDigest: ok ? computedDigest : null };
}

// ─── Public API ──────────────────────────────────────────────────────────────

/**
 * Computes the deterministic SHA-256 canonical digest over a valid Solana Devnet
 * achievement-milestone escrow and reward-claim ledger.
 * Fails closed by throwing `MilestoneEscrowError` if any security, policy, input,
 * or state-machine invariant fails.
 */
export function computeMilestoneEscrowDigest(input: MilestoneEscrowLedgerInput): string {
  const { report, computedDigest } = verifyMilestoneEscrowLedgerInternal(input, undefined, true);
  if (!report.ok || computedDigest === null) {
    const first = report.findings[0];
    throw new MilestoneEscrowError(
      first?.code ?? 'INVALID_INPUT',
      first?.message ?? 'Cannot compute digest for an invalid Devnet milestone escrow ledger.',
      first?.field ?? 'ledger',
    );
  }
  return computedDigest;
}

/**
 * Fail-closed verifier for a GoalChain Devnet achievement-milestone escrow &
 * reward-claim state-machine ledger.
 * Never throws on untrusted/tampered/hostile inputs; always returns a frozen report:
 * `{ ok, verdict: "PASS" | "FAIL", cluster, milestoneCount, transitionCount, finalStates, ledgerDigestSha256, findings, ... }`.
 */
export function verifyMilestoneEscrowLedger(
  input: unknown,
  options?: VerifyMilestoneEscrowOptions,
): MilestoneEscrowVerificationReport {
  return verifyMilestoneEscrowLedgerInternal(input, options, false).report;
}

/**
 * Exports a deterministic, canonical sorted-key JSON summary string for a Devnet
 * milestone escrow ledger verification result, including
 * `{ ok, verdict: "PASS" | "FAIL", cluster, milestoneCount, transitionCount, finalStates, ledgerDigestSha256, findings }`.
 * Operates solely on the single-read verified snapshot (defeating TOCTOU mutation)
 * and fails closed with `ledgerDigestSha256: null` and structured `findings` if invalid.
 */
export function exportMilestoneEscrowSummary(
  input: unknown,
  options?: VerifyMilestoneEscrowOptions,
): string {
  const { report } = verifyMilestoneEscrowLedgerInternal(input, options, false);

  const serializedFindings = report.findings.map((f) => {
    const rec = Object.create(null) as Record<string, unknown>;
    rec.code = f.code;
    rec.field = f.field;
    rec.message = f.message;
    rec.severity = f.severity;
    if (f.milestoneId !== undefined) {
      rec.milestoneId = f.milestoneId;
    }
    if (f.transitionIndex !== undefined) {
      rec.transitionIndex = f.transitionIndex;
    }
    if (f.details !== undefined) {
      rec.details = f.details;
    }
    return rec;
  });

  const summary = Object.create(null) as Record<string, unknown>;
  summary.authorityPubkey = report.authorityPubkey;
  summary.cluster = report.cluster;
  summary.escrowPubkey = report.escrowPubkey;
  summary.finalStates = report.finalStates;
  summary.findings = serializedFindings;
  summary.ledgerDigestSha256 = report.ledgerDigestSha256;
  summary.ledgerId = report.ledgerId;
  summary.milestoneCount = report.milestoneCount;
  summary.network = report.network;
  summary.ok = report.ok;
  summary.schemaVersion = report.schemaVersion;
  summary.totalClaimedLamports = report.totalClaimedLamports.toString(10);
  summary.totalEscrowLamports = report.totalEscrowLamports.toString(10);
  summary.totalExpiredLamports = report.totalExpiredLamports.toString(10);
  summary.transitionCount = report.transitionCount;
  summary.verdict = report.verdict;

  return canonicalJsonStringify(summary);
}
