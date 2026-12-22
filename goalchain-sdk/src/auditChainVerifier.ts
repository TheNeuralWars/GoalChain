/**
 * GoalChain Devnet Deterministic Event-Log & Audit-Trail Hash-Chain Verifier
 * --------------------------------------------------------------------------
 * Pure, offline-testable deterministic SHA-256 hash-chain builder, verifier,
 * and canonical digest exporter for Solana Devnet event logs and audit trails.
 *
 * Hard Guarantees:
 *  - Deterministic SHA-256 hash-chain continuity powered by Node's `node:crypto`
 *    (`createHash('sha256')` & `timingSafeEqual`) with explicit domain separation.
 *  - Strict monotonic sequence (`0, 1, ..., N-1`) and monotonically non-decreasing
 *    safe-integer timestamps with optional drift and window bounds.
 *  - Tamper, gap, duplicate, rollback, fork (`prevHash` re-branching), headHash,
 *    entryCount, and chainDigest detection.
 *  - TOCTOU getter/setter rejection + single-read null-prototype snapshots,
 *    Symbol-key rejection, prototype-pollution key rejection (including ZWSP &
 *    Unicode/homoglyph variants), and strict BigInt u64 bounds `[0n, 2^64 - 1]`.
 *  - Strict Solana DEVNET ONLY network enforcement (`"devnet"` only; blocks
 *    mainnet, mainnet-beta, testnet, localnet, and obfuscated markers) and
 *    zero-investment / financial-return / ROI / yield / APY / profit / token-sale
 *    fail-closed guards across all strings (NFKC, ZWSP, combining marks, and
 *    Cyrillic / Greek / Armenian / small-caps homoglyph folding).
 */

import { SOLANA_GENESIS_HASHES } from './networkGuard.js';
import {
  assertStrictDevnetRpcUrl,
  compareUtf8Codepoints,
} from './leaderboardVerifier.js';

// ─── Node Crypto Binding (`node:crypto`) ─────────────────────────────────────

interface NodeCryptoHash {
  update(data: string | Uint8Array): NodeCryptoHash;
  digest(encoding: 'hex'): string;
}

interface NodeCryptoModule {
  createHash(algorithm: string): NodeCryptoHash;
  timingSafeEqual(a: Uint8Array, b: Uint8Array): boolean;
}

const TEXT_ENCODER = new TextEncoder();
let cachedNodeCrypto: NodeCryptoModule | undefined;

function getNodeCrypto(): NodeCryptoModule {
  if (cachedNodeCrypto) {
    return cachedNodeCrypto;
  }
  const g = globalThis as {
    process?: { getBuiltinModule?: (id: string) => unknown };
  };
  const mod = g.process?.getBuiltinModule?.('node:' + 'crypto') as NodeCryptoModule | undefined;
  if (!mod || typeof mod.createHash !== 'function' || typeof mod.timingSafeEqual !== 'function') {
    throw new AuditChainError(
      'INVALID_INPUT',
      'Node.js built-in crypto module (node:crypto) is required for deterministic SHA-256 audit verification.',
    );
  }
  cachedNodeCrypto = mod;
  return mod;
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

export const AUDIT_CHAIN_SCHEMA_VERSION = '1.0.0' as const;
export const AUDIT_CHAIN_NETWORK = 'devnet' as const;
export const AUDIT_CHAIN_GENESIS_DOMAIN = 'goalchain:devnet-audit-genesis:v1' as const;
export const AUDIT_CHAIN_ENTRY_DOMAIN = 'goalchain:devnet-audit-entry:v1' as const;
export const AUDIT_CHAIN_DIGEST_DOMAIN = 'goalchain:devnet-audit-chain:v1' as const;

export const AUDIT_CHAIN_MIN_U64 = 0n;
export const AUDIT_CHAIN_MAX_U64 = (1n << 64n) - 1n;

export const AUDIT_CHAIN_MAX_ENTRIES = 10_000 as const;
export const AUDIT_CHAIN_MAX_PAYLOAD_DEPTH = 8 as const;
export const AUDIT_CHAIN_MAX_PAYLOAD_KEYS = 64 as const;
export const AUDIT_CHAIN_MAX_PAYLOAD_ARRAY_LENGTH = 128 as const;
export const AUDIT_CHAIN_MAX_PAYLOAD_NODES = 512 as const;
export const AUDIT_CHAIN_MAX_STRING_LENGTH = 1_024 as const;
export const AUDIT_CHAIN_MAX_IDENTIFIER_LENGTH = 128 as const;

// ─── Types & Errors ──────────────────────────────────────────────────────────

export type AuditNetwork = typeof AUDIT_CHAIN_NETWORK;
export type AuditU64Input = bigint | number | string;

export type CanonicalAuditPayloadPrimitive = string | number | boolean | bigint | null;
export type CanonicalAuditPayloadValue =
  | CanonicalAuditPayloadPrimitive
  | readonly CanonicalAuditPayloadValue[]
  | { readonly [key: string]: CanonicalAuditPayloadValue };

export type AuditFindingSeverity = 'P0' | 'P1' | 'P2';

export type AuditFindingCode =
  | 'INVALID_INPUT'
  | 'SCHEMA_VERSION_MISMATCH'
  | 'NON_DEVNET_NETWORK'
  | 'FINANCIAL_LANGUAGE_VIOLATION'
  | 'ACCESSOR_PROPERTY_REJECTED'
  | 'SYMBOL_KEY_REJECTED'
  | 'PROTOTYPE_POLLUTION_REJECTED'
  | 'BIGINT_BOUNDS_VIOLATION'
  | 'AMOUNT_OVERFLOW'
  | 'TOTAL_AMOUNT_MISMATCH'
  | 'INVALID_TIMESTAMP'
  | 'TIMESTAMP_REGRESSION'
  | 'TIMESTAMP_DRIFT_EXCEEDED'
  | 'TIMESTAMP_OUT_OF_BOUNDS'
  | 'INVALID_HASH_FORMAT'
  | 'GENESIS_HASH_MISMATCH'
  | 'ENTRY_HASH_MISMATCH'
  | 'PREV_HASH_CONTINUITY_BROKEN'
  | 'FORK_DETECTED'
  | 'INVALID_SEQUENCE'
  | 'SEQUENCE_GAP'
  | 'SEQUENCE_DUPLICATE'
  | 'SEQUENCE_ROLLBACK'
  | 'ENTRY_COUNT_MISMATCH'
  | 'HEAD_HASH_MISMATCH'
  | 'CHAIN_DIGEST_MISMATCH'
  | 'CHAIN_ID_MISMATCH'
  | 'NETWORK_MISMATCH'
  | 'INVALID_PAYLOAD';

export class AuditChainError extends Error {
  public readonly code: AuditFindingCode;
  public readonly field?: string;
  public readonly details?: Readonly<Record<string, unknown>>;

  constructor(
    code: AuditFindingCode,
    message: string,
    field?: string,
    details?: Record<string, unknown>,
  ) {
    super(message);
    this.name = 'AuditChainError';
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

export interface AuditGenesisInput {
  readonly network?: string;
  readonly chainId: string;
  readonly genesisSeed?: string;
}

export interface AuditEntryHashInput {
  readonly network: AuditNetwork | string;
  readonly chainId: string;
  readonly seq: number;
  readonly timestampMs: number;
  readonly prevHash: string;
  readonly eventType: string;
  readonly actor: string;
  readonly amountLamports?: AuditU64Input;
  readonly payload?: Readonly<Record<string, unknown>>;
  readonly entryHash?: string;
}

export interface AuditEventInput {
  readonly timestampMs: number;
  readonly eventType: string;
  readonly actor: string;
  readonly amountLamports?: AuditU64Input;
  readonly payload?: Readonly<Record<string, unknown>>;
}

export interface BuildAuditChainInput {
  readonly schemaVersion?: string;
  readonly network?: string;
  readonly chainId: string;
  readonly genesisSeed?: string;
  readonly rpcUrl?: string;
  readonly entries: readonly AuditEventInput[];
}

export interface AuditEntry {
  readonly network: AuditNetwork;
  readonly chainId: string;
  readonly seq: number;
  readonly timestampMs: number;
  readonly prevHash: string;
  readonly eventType: string;
  readonly actor: string;
  readonly amountLamports?: bigint;
  readonly payload: Readonly<Record<string, CanonicalAuditPayloadValue>>;
  readonly entryHash: string;
}

export interface DevnetAuditChain {
  readonly schemaVersion: typeof AUDIT_CHAIN_SCHEMA_VERSION;
  readonly network: AuditNetwork;
  readonly chainId: string;
  readonly genesisSeed?: string;
  readonly rpcUrl?: string;
  readonly entryCount: number;
  readonly genesisHash: string;
  readonly headHash: string;
  readonly totalAmountLamports: bigint;
  readonly chainDigestSha256: string;
  readonly entries: readonly AuditEntry[];
}

export interface VerifyAuditChainOptions {
  readonly expectedChainId?: string;
  readonly expectedGenesisHash?: string;
  readonly minTimestampMs?: number;
  readonly maxTimestampMs?: number;
  readonly maxStepDeltaMs?: number;
  readonly maxDriftMs?: number;
  readonly referenceNowMs?: number;
}

export interface AuditVerificationFinding {
  readonly code: AuditFindingCode;
  readonly severity: AuditFindingSeverity;
  readonly field: string;
  readonly seq?: number;
  readonly message: string;
  readonly details?: Readonly<Record<string, unknown>>;
}

export interface AuditChainVerificationReport {
  readonly ok: boolean;
  readonly verdict: 'PASS' | 'FAIL';
  readonly schemaVersion: string | null;
  readonly network: string | null;
  readonly chainId: string | null;
  readonly entryCount: number;
  readonly genesisHash: string | null;
  readonly headHash: string | null;
  readonly totalAmountLamports: bigint;
  readonly chainDigestSha256: string | null;
  readonly findings: readonly AuditVerificationFinding[];
}

// ─── Unicode, Homoglyph, Prototype-Pollution & Policy Guardrails ─────────────

const FORBIDDEN_PROTO_KEYS = new Set<string>([
  '__proto__',
  'constructor',
  'prototype',
  '__definegetter__',
  '__definesetter__',
  '__lookupgetter__',
  '__lookupsetter__',
]);

const INVISIBLE_FORMAT_REPLACE_RE =
  /[\u00AD\u034F\u061C\u115F\u1160\u17B4\u17B5\u180E\u200B-\u200F\u202A-\u202E\u2060-\u206F\u2800\u3164\uFE00-\uFE0F\uFEFF\uFFA0]|\uDB40[\uDC00-\uDC7F\uDD00-\uDDEF]/g;
const INVISIBLE_FORMAT_TEST_RE =
  /[\u00AD\u034F\u061C\u115F\u1160\u17B4\u17B5\u180E\u200B-\u200F\u202A-\u202E\u2060-\u206F\u2800\u3164\uFE00-\uFE0F\uFEFF\uFFA0]|\uDB40[\uDC00-\uDC7F\uDD00-\uDDEF]/;
const CONTROL_CHAR_RE = /[\u0000-\u001F\u007F-\u009F\u2028\u2029]/;
const LONE_SURROGATE_RE =
  /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/;
const NON_ASCII_RE = /[^\x00-\x7F]/;

const SHA256_HEX_RE = /^[0-9a-f]{64}$/;
const IDENTIFIER_RE = /^[A-Za-z0-9][A-Za-z0-9._:@/-]{0,127}$/;
const CANONICAL_UINT_RE = /^(?:0|[1-9][0-9]{0,19})$/;

/**
 * Unified confusable homoglyph map covering Cyrillic, Greek, Armenian,
 * IPA/small-caps, stroked Latin, and Roman-numeral lookalikes.
 * Preserves ASCII case for uppercase lookalikes so camelCase boundary splitting
 * (`earn\u0420rofit`, `high\u0410PY`, `sync\u041C\u0430innet`) stays intact.
 */
const HOMOGLYPH_MAP: ReadonlyMap<string, string> = new Map<string, string>([
  // Cyrillic lookalikes
  ['\u0430', 'a'], ['\u0410', 'A'],
  ['\u0432', 'b'], ['\u0412', 'B'],
  ['\u0441', 'c'], ['\u0421', 'C'],
  ['\u0501', 'd'], ['\u0500', 'D'],
  ['\u0435', 'e'], ['\u0415', 'E'], ['\u0451', 'e'], ['\u0401', 'E'], ['\u0454', 'e'], ['\u0404', 'E'],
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
  ['\u051D', 'w'], ['\u051C', 'W'],
  ['\u0445', 'x'], ['\u0425', 'X'],
  // Greek lookalikes
  ['\u03B1', 'a'], ['\u0391', 'A'],
  ['\u03B2', 'b'], ['\u0392', 'B'],
  ['\u03B5', 'e'], ['\u0395', 'E'],
  ['\u03B6', 'z'], ['\u0396', 'Z'],
  ['\u0397', 'H'], ['\u03B7', 'n'],
  ['\u03B9', 'i'], ['\u0399', 'I'],
  ['\u03BA', 'k'], ['\u039A', 'K'],
  ['\u039C', 'M'], ['\u03BC', 'm'],
  ['\u039D', 'N'], ['\u03BD', 'v'],
  ['\u03BF', 'o'], ['\u039F', 'O'],
  ['\u03C1', 'p'], ['\u03A1', 'P'],
  ['\u03F2', 'c'], ['\u03F9', 'C'],
  ['\u03C2', 's'],
  ['\u03C4', 't'], ['\u03A4', 'T'],
  ['\u03C5', 'u'], ['\u03A5', 'Y'],
  ['\u03C7', 'x'], ['\u03A7', 'X'],
  ['\u03C9', 'w'],
  // Armenian lookalikes
  ['\u0561', 'a'],
  ['\u0570', 'h'],
  ['\u056C', 'l'],
  ['\u0578', 'n'], ['\u057C', 'n'],
  ['\u0585', 'o'], ['\u0555', 'O'],
  ['\u0580', 'r'],
  ['\u054F', 'S'],
  ['\u057D', 'u'], ['\u054D', 'U'],
  ['\u057E', 'v'],
  ['\u0581', 'g'],
  ['\u0566', 'q'],
  // Latin extended / IPA / small-caps / Roman numeral lookalikes
  ['\u0131', 'i'], ['\u0130', 'I'],
  ['\u017F', 's'],
  ['\u0192', 'f'],
  ['\u00D8', 'O'], ['\u00F8', 'o'],
  ['\u0275', 'o'],
  ['\u0110', 'D'], ['\u0111', 'd'],
  ['\u0141', 'L'], ['\u0142', 'l'],
  ['\uA781', 'l'],
  ['\u00DF', 'ss'],
  ['\u0251', 'a'],
  ['\u0261', 'g'],
  ['\u0269', 'i'],
  ['\u028B', 'v'],
  ['\u1D00', 'a'], ['\u0299', 'b'], ['\u1D04', 'c'], ['\u1D05', 'd'], ['\u1D07', 'e'],
  ['\uA730', 'f'], ['\u0262', 'g'], ['\u029C', 'h'], ['\u026A', 'i'], ['\u1D0A', 'j'],
  ['\u1D0B', 'k'], ['\u029F', 'l'], ['\u1D0D', 'm'], ['\u0274', 'n'], ['\u1D0F', 'o'],
  ['\u1D18', 'p'], ['\u0280', 'r'], ['\uA731', 's'], ['\u1D1B', 't'], ['\u1D1C', 'u'],
  ['\u1D20', 'v'], ['\u1D21', 'w'], ['\u028F', 'y'], ['\u1D22', 'z'],
  ['\u2170', 'i'], ['\u217C', 'l'],
  ['\uFF04', '$'],
]);

function foldPolicyText(raw: string): {
  readonly folded: string;
  readonly spaced: string;
  readonly camelSplit: string;
  readonly collapsedSpelled: string;
  readonly perTokenCompact: string;
} {
  const withoutInvisible = raw.replace(INVISIBLE_FORMAT_REPLACE_RE, '');
  const nfkc = withoutInvisible.normalize('NFKC');
  const strippedMarks = nfkc.normalize('NFD').replace(/\p{M}/gu, '');

  // Preserve ASCII case before lowercasing so camelCase splits (`highROI`, `profitShare`) still work
  let mappedPreserveCase = '';
  for (const ch of strippedMarks) {
    const repl = HOMOGLYPH_MAP.get(ch);
    mappedPreserveCase += repl !== undefined ? repl : ch;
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
  // Collapse punctuation within individual whitespace-delimited tokens without merging
  // unrelated adjacent English words (avoids false positives like "Fastest Net").
  const perTokenCompact = folded
    .split(/\s+/)
    .map((tok) => tok.replace(/[^a-z0-9]+/g, ''))
    .filter((tok) => tok.length > 0)
    .join(' ');

  return { folded, spaced, camelSplit, collapsedSpelled, perTokenCompact };
}

const FORBIDDEN_PROTO_ALNUM = new Set<string>([
  'constructor',
  'prototype',
  'definegetter',
  'definesetter',
  'lookupgetter',
  'lookupsetter',
]);

function isForbiddenProtoKey(key: string): boolean {
  const rawLower = key.trim().toLowerCase();
  if (FORBIDDEN_PROTO_KEYS.has(rawLower)) {
    return true;
  }
  const { folded } = foldPolicyText(key);
  const foldedTrim = folded.trim();
  if (FORBIDDEN_PROTO_KEYS.has(foldedTrim)) {
    return true;
  }
  const noSpaces = foldedTrim.replace(/\s+/g, '');
  if (FORBIDDEN_PROTO_KEYS.has(noSpaces)) {
    return true;
  }
  // Catch underscore/punctuation-obfuscated variants like "__pro_to__", "__pro.to__",
  // "con_structor", "c.o.n.s.t.r.u.c.t.o.r", "proto_type", "proto-type" without
  // falsely flagging a plain benign key literally named "proto".
  const alnumOnly = foldedTrim.replace(/[^a-z0-9]+/g, '');
  if (FORBIDDEN_PROTO_ALNUM.has(alnumOnly)) {
    return true;
  }
  return alnumOnly === 'proto' && foldedTrim !== 'proto';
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
    rx: /\b(?:mainnetbeta|mainnet|testnet|localnet)\b/i,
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
  { id: 'yield', rx: /\b(?:yield|yields|yielding|yielded|yield[\s_-]*farm(?:ing|er|s)?|staking[\s_-]*yield|token[\s_-]*yield)\b/i },
  {
    id: 'profit',
    rx: /\b(?:profit|profits|profitable|profitability|profiteering|profit[\s_-]*shar(?:e|es|ing)|revenue[\s_-]*shar(?:e|es|ing)|rev[\s_-]*share|revshare|equity[\s_-]*share|reparto\s+de\s+(?:beneficios|ingresos|ganancias))\b/i,
  },
  {
    id: 'investment',
    rx: /\b(?:invest|invests|invested|investing|investor|investors|investment|investments|reinvest(?:s|ed|ing|ment|ments)?|inversi[oó]n(?:es)?|invertir|inversor(?:es)?)\b/i,
  },
  { id: 'dividend', rx: /\b(?:dividend|dividends|dividendo|dividendos)\b/i },
  {
    id: 'financial_return',
    rx: /\b(?:guaranteed\s+(?:return|returns|profit|profits|gain|gains|income|yield|yields|payout|payouts)|risk[\s_-]*free\s+(?:return|returns|profit|profits|yield|income)|financial\s+(?:return|returns|gain|gains|yield|advice|advisor|adviser|security|securities)|(?:annual|monthly|weekly|daily|expected|projected|high)\s+returns?|\d+x\s+(?:return|returns|gain|gains|profit|profits)|\d+\s*(?:%|percent)\s+(?:return|returns|gain|gains|interest|payout|payouts)|(?:earn|compound|annual|monthly)\s+interest|interest\s+(?:rate|payout|payouts)|capital\s+(?:gain|gains|appreciation)|rendimientos?\s+(?:garantizados?|financieros?|pasivos?)|retornos?\s+(?:garantizados?|financieros?)|ganancias?\s+(?:garantizadas?|financieras?|pasivas?))\b/i,
  },
  {
    id: 'passive_income',
    rx: /\b(?:passive\s+(?:income|earnings?|revenue|returns?)|ingresos?\s+pasivos?)\b/i,
  },
  {
    id: 'token_sale',
    rx: /\b(?:token\s+(?:sale|sales|presale|pre\s+sale|launch\s+price)|coin\s+sale|presale|pre\s+sale|crowdsale|ico|ido|ieo|private\s+sale|public\s+sale|seed\s+round|venta\s+de\s+tokens?|preventa)\b/i,
  },
  {
    id: 'monetary_payout',
    rx: /\b(?:staking\s+rewards?|liquidity\s+(?:pool|mining)|airdrop\s+(?:value|worth|valuation|payout|profit)|cash\s+out|cashout|(?:cash|fiat|usd|usdc|monetary)\s+(?:reward|rewards|payout|payouts|prize|prizes|gain|gains)|real\s+money|earn\s+money|make\s+money|buy\s+tokens?|sell\s+tokens?|trade\s+tokens?|shareholder|shareholders)\b/i,
  },
  {
    id: 'compact_financial_evasion',
    rx: /\b(?:guaranteedreturn|guaranteedprofit|financialreturn|investmentreturn|returnoninvestment|passiveincome|tokensale|tokenpresale|presale|revenueshare|profitshare|stakingyield|tokenyield|yieldfarming|yieldfarm|airdropvalue|capitalgains|dividend|investment|reinvest|roi|apy|apr|yield|profit)\b/i,
    compactOnly: true,
  },
]);

function scanNonDevnetText(raw: string): readonly string[] {
  const { folded, spaced, camelSplit, collapsedSpelled, perTokenCompact } = foldPolicyText(raw);
  const hits: string[] = [];
  for (const rule of NON_DEVNET_TEXT_RULES) {
    const matched = rule.compactOnly
      ? rule.rx.test(perTokenCompact) || rule.rx.test(collapsedSpelled)
      : rule.rx.test(raw) ||
        rule.rx.test(folded) ||
        rule.rx.test(spaced) ||
        rule.rx.test(camelSplit) ||
        rule.rx.test(collapsedSpelled) ||
        rule.rx.test(perTokenCompact);
    if (matched) {
      hits.push(rule.id);
    }
  }
  return hits;
}

function scanFinancialText(raw: string): readonly string[] {
  const { folded, spaced, camelSplit, collapsedSpelled, perTokenCompact } = foldPolicyText(raw);
  const hits: string[] = [];
  for (const rule of FINANCIAL_POLICY_RULES) {
    const matched = rule.compactOnly
      ? rule.rx.test(perTokenCompact) || rule.rx.test(collapsedSpelled)
      : rule.rx.test(folded) ||
        rule.rx.test(spaced) ||
        rule.rx.test(camelSplit) ||
        rule.rx.test(collapsedSpelled) ||
        rule.rx.test(perTokenCompact);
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
  readonly topLevelArrayMaxLength?: number;
  readonly payloadAtDepth?: number;
}

/**
 * Snapshots an untrusted JS object graph ONCE into null-prototype containers.
 * - Rejects Symbol keys on every object and array.
 * - Inspects property descriptors BEFORE reading any value and rejects all
 *   getter/setter accessors (defeating TOCTOU property flipping).
 * - Rejects `__proto__`, `constructor`, `prototype`, and invisible/homoglyph
 *   obfuscated variants on every object and array.
 * - Rejects non-plain prototypes, built-in exotic objects with mutated prototypes,
 *   sparse arrays, non-index array properties, circular references, and excessive
 *   depth/node counts (with tight per-entry payload sub-budgets to prevent DoS).
 */
function snapshotUntrustedRecord(
  value: unknown,
  fieldPath: string,
  budget: SnapshotBudget,
  depth: number,
  ancestors: Set<object>,
  maxKeysPerObject: number = AUDIT_CHAIN_MAX_PAYLOAD_KEYS,
): Record<string, unknown> {
  if (depth > budget.maxDepth) {
    throw new AuditChainError(
      'INVALID_INPUT',
      `${fieldPath} exceeds maximum nesting depth (${budget.maxDepth}).`,
      fieldPath,
    );
  }
  if (value === null || typeof value !== 'object' || Array.isArray(value)) {
    throw new AuditChainError('INVALID_INPUT', `${fieldPath} must be a plain object.`, fieldPath);
  }
  const proto = Object.getPrototypeOf(value);
  if (proto !== Object.prototype && proto !== null) {
    throw new AuditChainError(
      'PROTOTYPE_POLLUTION_REJECTED',
      `${fieldPath} has an unsafe or custom prototype.`,
      fieldPath,
    );
  }
  if (ancestors.has(value)) {
    throw new AuditChainError(
      'INVALID_INPUT',
      `${fieldPath} contains a circular object reference.`,
      fieldPath,
    );
  }
  if (Object.getOwnPropertySymbols(value).length > 0) {
    throw new AuditChainError(
      'SYMBOL_KEY_REJECTED',
      `${fieldPath} must not contain Symbol keys.`,
      fieldPath,
    );
  }
  if (Object.prototype.toString.call(value) !== '[object Object]') {
    throw new AuditChainError(
      'PROTOTYPE_POLLUTION_REJECTED',
      `${fieldPath} must be a plain object (exotic built-in instances are rejected).`,
      fieldPath,
    );
  }

  const ownKeys = Object.getOwnPropertyNames(value);
  if (ownKeys.length > maxKeysPerObject) {
    throw new AuditChainError(
      'INVALID_INPUT',
      `${fieldPath} exceeds maximum allowed key count (${maxKeysPerObject}).`,
      fieldPath,
    );
  }

  const snap = Object.create(null) as Record<string, unknown>;
  ancestors.add(value);
  try {
    for (const key of ownKeys) {
      const keyPath = `${fieldPath}.${key}`;
      const desc = Object.getOwnPropertyDescriptor(value, key);
      if (!desc) {
        throw new AuditChainError(
          'INVALID_INPUT',
          `${keyPath} disappeared during single-read snapshotting (TOCTOU protection).`,
          keyPath,
        );
      }
      if (typeof desc.get === 'function' || typeof desc.set === 'function' || !('value' in desc)) {
        throw new AuditChainError(
          'ACCESSOR_PROPERTY_REJECTED',
          `${keyPath} uses a disallowed getter/setter accessor (TOCTOU protection).`,
          keyPath,
          { key },
        );
      }
      if (isForbiddenProtoKey(key)) {
        throw new AuditChainError(
          'PROTOTYPE_POLLUTION_REJECTED',
          `${fieldPath} contains forbidden prototype-pollution key "${key}".`,
          keyPath,
          { key },
        );
      }
      budget.nodes += 1;
      if (budget.nodes > budget.maxNodes) {
        throw new AuditChainError(
          'INVALID_INPUT',
          `${fieldPath} exceeds maximum allowed node count (${budget.maxNodes}).`,
          fieldPath,
        );
      }
      const nextVal = desc.value;
      if (
        depth === 0 &&
        key === 'entries' &&
        Array.isArray(nextVal) &&
        budget.topLevelArrayMaxLength !== undefined
      ) {
        snap[key] = snapshotUntrustedArray(
          nextVal,
          keyPath,
          budget,
          depth + 1,
          ancestors,
          budget.topLevelArrayMaxLength,
        );
      } else if (
        budget.payloadAtDepth !== undefined &&
        depth === budget.payloadAtDepth &&
        key === 'payload' &&
        nextVal !== null &&
        typeof nextVal === 'object' &&
        !Array.isArray(nextVal)
      ) {
        // Bound each entry payload snapshot tightly to prevent single-entry node-flood DoS.
        const payloadBudget: SnapshotBudget = {
          nodes: 0,
          maxNodes: AUDIT_CHAIN_MAX_PAYLOAD_NODES + 8,
          maxDepth: AUDIT_CHAIN_MAX_PAYLOAD_DEPTH + 1,
        };
        snap[key] = snapshotUntrustedRecord(nextVal, keyPath, payloadBudget, 0, ancestors);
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
  maxLength: number = AUDIT_CHAIN_MAX_PAYLOAD_ARRAY_LENGTH,
): unknown[] {
  if (depth > budget.maxDepth) {
    throw new AuditChainError(
      'INVALID_INPUT',
      `${fieldPath} exceeds maximum nesting depth (${budget.maxDepth}).`,
      fieldPath,
    );
  }
  if (Object.getPrototypeOf(arr) !== Array.prototype) {
    throw new AuditChainError(
      'PROTOTYPE_POLLUTION_REJECTED',
      `${fieldPath} array has an unsafe or mutated prototype.`,
      fieldPath,
    );
  }
  if (ancestors.has(arr)) {
    throw new AuditChainError(
      'INVALID_INPUT',
      `${fieldPath} contains a circular array reference.`,
      fieldPath,
    );
  }
  if (Object.getOwnPropertySymbols(arr).length > 0) {
    throw new AuditChainError(
      'SYMBOL_KEY_REJECTED',
      `${fieldPath} array must not contain Symbol keys.`,
      fieldPath,
    );
  }

  // Single-read length via property descriptor to defeat Proxy length flipping.
  const lenDesc = Object.getOwnPropertyDescriptor(arr, 'length');
  if (
    !lenDesc ||
    typeof lenDesc.get === 'function' ||
    typeof lenDesc.set === 'function' ||
    !('value' in lenDesc)
  ) {
    throw new AuditChainError(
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
    throw new AuditChainError(
      'INVALID_INPUT',
      `${fieldPath} array exceeds maximum length (${maxLength}) or has invalid length.`,
      fieldPath,
    );
  }

  // Single-read pass over all own properties: validates descriptors and detaches
  // values once so hostile Proxies cannot flip descriptors between validation and copy.
  const rawItems: unknown[] = new Array(len);
  const seen = new Uint8Array(len);
  let foundCount = 0;

  for (const key of Object.getOwnPropertyNames(arr)) {
    const desc = Object.getOwnPropertyDescriptor(arr, key);
    if (!desc) {
      throw new AuditChainError(
        'INVALID_INPUT',
        `${fieldPath}[${key}] disappeared during single-read snapshotting (TOCTOU protection).`,
        `${fieldPath}[${key}]`,
      );
    }
    if (typeof desc.get === 'function' || typeof desc.set === 'function' || !('value' in desc)) {
      throw new AuditChainError(
        'ACCESSOR_PROPERTY_REJECTED',
        `${fieldPath}[${key}] uses a disallowed getter/setter accessor (TOCTOU protection).`,
        `${fieldPath}[${key}]`,
        { key },
      );
    }
    if (isForbiddenProtoKey(key)) {
      throw new AuditChainError(
        'PROTOTYPE_POLLUTION_REJECTED',
        `${fieldPath} array contains forbidden prototype-pollution property "${key}".`,
        `${fieldPath}.${key}`,
        { key },
      );
    }
    if (key === 'length') {
      if (desc.value !== len) {
        throw new AuditChainError(
          'INVALID_INPUT',
          `${fieldPath}.length mutated during single-read snapshotting (TOCTOU protection).`,
          `${fieldPath}.length`,
        );
      }
      continue;
    }
    const idx = Number(key);
    if (!Number.isInteger(idx) || idx < 0 || idx >= len || String(idx) !== key) {
      throw new AuditChainError(
        'INVALID_INPUT',
        `${fieldPath} array contains unexpected non-index property "${key}".`,
        `${fieldPath}.${key}`,
      );
    }
    if (seen[idx] !== 0) {
      throw new AuditChainError(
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
    throw new AuditChainError(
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
        throw new AuditChainError(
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
  if (typeof value === 'symbol' || typeof value === 'function') {
    throw new AuditChainError(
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

// ─── Strict Field & Policy Validators ────────────────────────────────────────

/**
 * Strictly validates that `network` is Solana `"devnet"` ONLY.
 * Rejects `mainnet`, `mainnet-beta`, `testnet`, `localnet`, blank/padded strings,
 * non-ASCII/homoglyph/ZWSP variants, and non-strings.
 */
export function assertAuditDevnetNetwork(value: unknown, field: string = 'network'): AuditNetwork {
  if (typeof value !== 'string') {
    throw new AuditChainError(
      'NON_DEVNET_NETWORK',
      `${field} must be strictly "devnet" (received ${typeof value}).`,
      field,
    );
  }
  if (
    value !== AUDIT_CHAIN_NETWORK ||
    INVISIBLE_FORMAT_TEST_RE.test(value) ||
    CONTROL_CHAR_RE.test(value) ||
    LONE_SURROGATE_RE.test(value) ||
    NON_ASCII_RE.test(value)
  ) {
    throw new AuditChainError(
      'NON_DEVNET_NETWORK',
      `Blocked non-devnet network "${value}". GoalChain audit trails strictly permit "devnet" only.`,
      field,
      { received: value, allowed: AUDIT_CHAIN_NETWORK },
    );
  }
  return AUDIT_CHAIN_NETWORK;
}

/**
 * Strictly validates an unsigned 64-bit integer within `[0n, (1n << 64n) - 1n]`.
 * Rejects booleans, NaN, Infinity, -Infinity, floats, -0, unsafe JS integers,
 * negative numbers/bigints, overflow values, and non-canonical strings.
 */
export function parseAuditU64(value: unknown, field: string): bigint {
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
      throw new AuditChainError(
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
      throw new AuditChainError(
        'BIGINT_BOUNDS_VIOLATION',
        `${field} must be a canonical non-negative base-10 integer string.`,
        field,
      );
    }
    parsed = BigInt(value);
  } else {
    throw new AuditChainError(
      'BIGINT_BOUNDS_VIOLATION',
      `${field} must be a bigint u64, safe integer, or canonical decimal string (received ${typeof value}).`,
      field,
    );
  }

  if (parsed < AUDIT_CHAIN_MIN_U64 || parsed > AUDIT_CHAIN_MAX_U64) {
    throw new AuditChainError(
      'BIGINT_BOUNDS_VIOLATION',
      `${field} (${parsed.toString(10)}) is out of u64 bounds [0, ${AUDIT_CHAIN_MAX_U64.toString(10)}].`,
      field,
      { value: parsed.toString(10), max: AUDIT_CHAIN_MAX_U64.toString(10) },
    );
  }
  return parsed;
}

function addAuditU64Checked(a: bigint, b: bigint, field: string): bigint {
  if (b > AUDIT_CHAIN_MAX_U64 - a) {
    throw new AuditChainError(
      'AMOUNT_OVERFLOW',
      `${field} exceeds u64 maximum (${AUDIT_CHAIN_MAX_U64.toString(10)}).`,
      field,
    );
  }
  return a + b;
}

function parseSafeNonNegativeInt(
  value: unknown,
  field: string,
  errorCode: AuditFindingCode,
): number {
  if (
    typeof value !== 'number' ||
    !Number.isFinite(value) ||
    !Number.isInteger(value) ||
    !Number.isSafeInteger(value) ||
    Object.is(value, -0) ||
    value < 0
  ) {
    throw new AuditChainError(
      errorCode,
      `${field} must be a finite non-negative safe integer (received ${typeof value === 'number' ? String(value) : typeof value}).`,
      field,
    );
  }
  return value;
}

function assertPolicyTextSafe(
  value: unknown,
  field: string,
  maxLength: number,
  options: { allowEmpty?: boolean; identifierOnly?: boolean } = {},
): string {
  if (typeof value !== 'string') {
    throw new AuditChainError('INVALID_INPUT', `${field} must be a string.`, field);
  }
  if (LONE_SURROGATE_RE.test(value)) {
    throw new AuditChainError(
      'INVALID_INPUT',
      `${field} must not contain unpaired UTF-16 surrogates.`,
      field,
    );
  }
  if (value.length > maxLength) {
    throw new AuditChainError(
      'INVALID_INPUT',
      `${field} exceeds maximum length (${maxLength}).`,
      field,
    );
  }

  // Prototype-pollution identifier check (for identifiers and keys)
  if (options.identifierOnly && isForbiddenProtoKey(value)) {
    throw new AuditChainError(
      'PROTOTYPE_POLLUTION_REJECTED',
      `${field} rejects forbidden prototype-pollution identifier "${value}".`,
      field,
      { value },
    );
  }

  // Policy scans run BEFORE rejecting invisible/non-ASCII characters so obfuscated
  // mainnet/financial attacks always surface the exact security violation code.
  const nonDevnetHits = scanNonDevnetText(value);
  if (nonDevnetHits.length > 0) {
    throw new AuditChainError(
      'NON_DEVNET_NETWORK',
      `${field} references disallowed non-devnet network marker (${nonDevnetHits.join(', ')}).`,
      field,
      { matchedRules: nonDevnetHits },
    );
  }

  const financialHits = scanFinancialText(value);
  if (financialHits.length > 0) {
    throw new AuditChainError(
      'FINANCIAL_LANGUAGE_VIOLATION',
      `${field} contains prohibited investment or financial-return language (${financialHits.join(', ')}).`,
      field,
      { matchedRules: financialHits },
    );
  }

  if (CONTROL_CHAR_RE.test(value)) {
    throw new AuditChainError(
      'INVALID_INPUT',
      `${field} must not contain control characters.`,
      field,
    );
  }
  if (INVISIBLE_FORMAT_TEST_RE.test(value)) {
    throw new AuditChainError(
      'INVALID_INPUT',
      `${field} must not contain invisible Unicode format characters.`,
      field,
    );
  }

  if (options.identifierOnly) {
    if (value.length === 0 || value.trim() !== value || NON_ASCII_RE.test(value) || !IDENTIFIER_RE.test(value)) {
      throw new AuditChainError(
        'INVALID_INPUT',
        `${field} must be a canonical ASCII identifier (1-${AUDIT_CHAIN_MAX_IDENTIFIER_LENGTH} chars, no leading/trailing whitespace).`,
        field,
      );
    }
    return value;
  }

  if (!options.allowEmpty && value.trim().length === 0) {
    throw new AuditChainError('INVALID_INPUT', `${field} must be a non-empty string.`, field);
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

/**
 * Strictly validates an optional Solana Devnet RPC URL:
 * - Enforces string type, length cap, and no leading/trailing whitespace tampering.
 * - Scans raw and multi-pass percent-decoded URL text for non-devnet markers/genesis
 *   hashes and zero-investment/financial-return language.
 * - Delegates strict HTTPS devnet hostname/path/traversal validation to `assertStrictDevnetRpcUrl`
 *   and ensures the validated URL matches verbatim (no silent normalization).
 */
function validateAuditDevnetRpcUrl(rawUrl: unknown, field: string): string {
  if (typeof rawUrl !== 'string') {
    throw new AuditChainError(
      'NON_DEVNET_NETWORK',
      `${field} must be a strict Solana devnet HTTPS URL string (received ${typeof rawUrl}).`,
      field,
    );
  }
  if (rawUrl.length === 0 || rawUrl.length > AUDIT_CHAIN_MAX_STRING_LENGTH) {
    throw new AuditChainError(
      'NON_DEVNET_NETWORK',
      `${field} must be between 1 and ${AUDIT_CHAIN_MAX_STRING_LENGTH} characters.`,
      field,
    );
  }
  if (LONE_SURROGATE_RE.test(rawUrl)) {
    throw new AuditChainError(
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
    throw new AuditChainError(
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
    throw new AuditChainError(
      'FINANCIAL_LANGUAGE_VIOLATION',
      `${field} contains prohibited investment or financial-return language (${allFin.join(', ')}).`,
      field,
      { matchedRules: allFin },
    );
  }

  if (rawUrl.trim() !== rawUrl) {
    throw new AuditChainError(
      'NON_DEVNET_NETWORK',
      `${field} must not contain leading or trailing whitespace.`,
      field,
    );
  }

  let validated: string;
  try {
    validated = assertStrictDevnetRpcUrl(rawUrl);
  } catch (err) {
    throw new AuditChainError(
      'NON_DEVNET_NETWORK',
      err instanceof Error ? err.message : 'Invalid devnet rpcUrl.',
      field,
    );
  }
  if (validated !== rawUrl) {
    throw new AuditChainError(
      'NON_DEVNET_NETWORK',
      `${field} must be in canonical form without extraneous whitespace or normalization changes.`,
      field,
    );
  }
  return validated;
}

function validateSha256Hex(value: unknown, field: string): string {
  if (typeof value !== 'string' || !SHA256_HEX_RE.test(value)) {
    throw new AuditChainError(
      'INVALID_HASH_FORMAT',
      `${field} must be a 64-character lowercase hex SHA-256 digest.`,
      field,
    );
  }
  return value;
}

function canonicalizePayloadValue(
  value: unknown,
  fieldPath: string,
  depth: number,
  nodeCounter: { count: number },
): CanonicalAuditPayloadValue {
  if (depth > AUDIT_CHAIN_MAX_PAYLOAD_DEPTH) {
    throw new AuditChainError(
      'INVALID_PAYLOAD',
      `${fieldPath} exceeds maximum payload nesting depth (${AUDIT_CHAIN_MAX_PAYLOAD_DEPTH}).`,
      fieldPath,
    );
  }
  nodeCounter.count += 1;
  if (nodeCounter.count > AUDIT_CHAIN_MAX_PAYLOAD_NODES) {
    throw new AuditChainError(
      'INVALID_PAYLOAD',
      `${fieldPath} exceeds maximum payload node budget (${AUDIT_CHAIN_MAX_PAYLOAD_NODES}).`,
      fieldPath,
    );
  }

  if (value === null || typeof value === 'boolean') {
    return value;
  }
  if (typeof value === 'number') {
    if (!Number.isFinite(value) || Object.is(value, -0)) {
      throw new AuditChainError(
        'BIGINT_BOUNDS_VIOLATION',
        `${fieldPath} must be a finite number (NaN, Infinity, and -0 are rejected).`,
        fieldPath,
      );
    }
    return value;
  }
  if (typeof value === 'bigint') {
    return parseAuditU64(value, fieldPath);
  }
  if (typeof value === 'string') {
    return assertPolicyTextSafe(value, fieldPath, AUDIT_CHAIN_MAX_STRING_LENGTH, {
      allowEmpty: true,
    });
  }
  if (Array.isArray(value)) {
    if (value.length > AUDIT_CHAIN_MAX_PAYLOAD_ARRAY_LENGTH) {
      throw new AuditChainError(
        'INVALID_PAYLOAD',
        `${fieldPath} exceeds maximum payload array length (${AUDIT_CHAIN_MAX_PAYLOAD_ARRAY_LENGTH}).`,
        fieldPath,
      );
    }
    const out: CanonicalAuditPayloadValue[] = [];
    for (let i = 0; i < value.length; i++) {
      if (value[i] === undefined) {
        throw new AuditChainError(
          'INVALID_PAYLOAD',
          `${fieldPath}[${i}] cannot be undefined inside a payload array.`,
          `${fieldPath}[${i}]`,
        );
      }
      out.push(canonicalizePayloadValue(value[i], `${fieldPath}[${i}]`, depth + 1, nodeCounter));
    }
    return Object.freeze(out);
  }
  if (typeof value === 'object') {
    const rec = value as Record<string, unknown>;
    const keys = Object.getOwnPropertyNames(rec).sort(compareUtf8Codepoints);
    if (keys.length > AUDIT_CHAIN_MAX_PAYLOAD_KEYS) {
      throw new AuditChainError(
        'INVALID_PAYLOAD',
        `${fieldPath} exceeds maximum payload key count (${AUDIT_CHAIN_MAX_PAYLOAD_KEYS}).`,
        fieldPath,
      );
    }
    const out: Record<string, CanonicalAuditPayloadValue> = {};
    for (const key of keys) {
      const kPath = `${fieldPath}.${key}`;
      if (isForbiddenProtoKey(key)) {
        throw new AuditChainError(
          'PROTOTYPE_POLLUTION_REJECTED',
          `${fieldPath} contains forbidden prototype-pollution key "${key}".`,
          kPath,
          { key },
        );
      }
      assertPolicyTextSafe(key, kPath, AUDIT_CHAIN_MAX_IDENTIFIER_LENGTH, { allowEmpty: false });
      const v = rec[key];
      if (v === undefined) {
        throw new AuditChainError(
          'INVALID_PAYLOAD',
          `${kPath} cannot be undefined inside a payload object.`,
          kPath,
        );
      }
      Object.defineProperty(out, key, {
        value: canonicalizePayloadValue(v, kPath, depth + 1, nodeCounter),
        enumerable: true,
        writable: false,
        configurable: false,
      });
    }
    return Object.freeze(out);
  }

  throw new AuditChainError(
    'INVALID_PAYLOAD',
    `${fieldPath} has unsupported payload type "${typeof value}".`,
    fieldPath,
  );
}

function validateCanonicalPayload(
  rawPayload: unknown,
  fieldPath: string,
  requirePresent: boolean = false,
): Readonly<Record<string, CanonicalAuditPayloadValue>> {
  if (rawPayload === undefined) {
    if (requirePresent) {
      throw new AuditChainError(
        'INVALID_PAYLOAD',
        `${fieldPath} is required and must be a plain JSON-safe object.`,
        fieldPath,
      );
    }
    return Object.freeze({});
  }
  if (rawPayload === null || typeof rawPayload !== 'object' || Array.isArray(rawPayload)) {
    throw new AuditChainError(
      'INVALID_PAYLOAD',
      `${fieldPath} must be a plain JSON-safe object.`,
      fieldPath,
    );
  }
  const nodeCounter = { count: 0 };
  return canonicalizePayloadValue(rawPayload, fieldPath, 0, nodeCounter) as Readonly<
    Record<string, CanonicalAuditPayloadValue>
  >;
}

// ─── Collision-Free Type-Tagged Hash Preimage & Canonical JSON ───────────────

/**
 * Unambiguous, type-tagged canonical encoder used exclusively for SHA-256
 * preimage construction so `1n`, `1`, `"1"`, `true`, and `null` can never collide.
 */
function encodeCanonicalHashValue(value: CanonicalAuditPayloadValue): string {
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
  const rec = value as Readonly<Record<string, CanonicalAuditPayloadValue>>;
  const keys = Object.keys(rec).sort(compareUtf8Codepoints);
  const parts = keys.map((k) => `${JSON.stringify(k)}=>${encodeCanonicalHashValue(rec[k])}`);
  return `O:{${parts.join(',')}}`;
}

/**
 * Deterministic RFC-8259 canonical JSON stringifier with UTF-8 codepoint sorted keys.
 * Serializes `bigint` values as canonical decimal strings and fails closed on
 * `undefined`, `NaN`, `Infinity`, `-0`, functions, Symbols, circular references,
 * excessive depth, non-plain objects, and prototype-pollution keys.
 */
function canonicalJsonStringify(
  value: unknown,
  depth: number = 0,
  ancestors: Set<object> = new Set(),
): string {
  if (depth > AUDIT_CHAIN_MAX_PAYLOAD_DEPTH + 4) {
    throw new AuditChainError(
      'INVALID_PAYLOAD',
      `Canonical JSON exceeds maximum nesting depth (${AUDIT_CHAIN_MAX_PAYLOAD_DEPTH + 4}).`,
    );
  }
  if (value === null || typeof value === 'boolean' || typeof value === 'string') {
    return JSON.stringify(value);
  }
  if (typeof value === 'number') {
    if (!Number.isFinite(value) || Object.is(value, -0)) {
      throw new AuditChainError(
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
    throw new AuditChainError(
      'INVALID_PAYLOAD',
      `Canonical JSON rejects unsupported value type "${typeof value}".`,
    );
  }
  if (typeof value !== 'object') {
    throw new AuditChainError('INVALID_PAYLOAD', 'Canonical JSON received unsupported value.');
  }
  if (ancestors.has(value)) {
    throw new AuditChainError('INVALID_PAYLOAD', 'Canonical JSON rejects circular references.');
  }
  if (Object.getOwnPropertySymbols(value).length > 0) {
    throw new AuditChainError('SYMBOL_KEY_REJECTED', 'Canonical JSON rejects Symbol keys.');
  }
  if (Array.isArray(value)) {
    if (Object.getPrototypeOf(value) !== Array.prototype) {
      throw new AuditChainError(
        'PROTOTYPE_POLLUTION_REJECTED',
        'Canonical JSON rejects arrays with mutated prototypes.',
      );
    }
    ancestors.add(value);
    try {
      const items: string[] = [];
      for (let i = 0; i < value.length; i++) {
        items.push(canonicalJsonStringify(value[i], depth + 1, ancestors));
      }
      return `[${items.join(',')}]`;
    } finally {
      ancestors.delete(value);
    }
  }
  const proto = Object.getPrototypeOf(value);
  if (proto !== Object.prototype && proto !== null) {
    throw new AuditChainError(
      'PROTOTYPE_POLLUTION_REJECTED',
      'Canonical JSON rejects non-plain objects.',
    );
  }
  const rec = value as Record<string, unknown>;
  const keys = Object.getOwnPropertyNames(rec).sort(compareUtf8Codepoints);
  ancestors.add(value);
  try {
    const pairs: string[] = [];
    for (const k of keys) {
      if (isForbiddenProtoKey(k)) {
        throw new AuditChainError(
          'PROTOTYPE_POLLUTION_REJECTED',
          `Canonical JSON rejects forbidden key "${k}".`,
        );
      }
      const v = rec[k];
      if (v === undefined) {
        throw new AuditChainError(
          'INVALID_PAYLOAD',
          `Canonical JSON rejects undefined property value at "${k}".`,
        );
      }
      pairs.push(`${JSON.stringify(k)}:${canonicalJsonStringify(v, depth + 1, ancestors)}`);
    }
    return `{${pairs.join(',')}}`;
  } finally {
    ancestors.delete(value);
  }
}

// ─── Core Hash-Chain Primitives ──────────────────────────────────────────────

function computeGenesisHashFromValidated(
  network: AuditNetwork,
  chainId: string,
  genesisSeed: string | undefined,
): string {
  const preimage = `${AUDIT_CHAIN_GENESIS_DOMAIN}\n${encodeCanonicalHashValue({
    schemaVersion: AUDIT_CHAIN_SCHEMA_VERSION,
    network,
    chainId,
    genesisSeed: genesisSeed ?? null,
  })}`;
  return sha256HexUtf8(preimage);
}

function computeEntryHashFromValidated(entry: {
  readonly network: AuditNetwork;
  readonly chainId: string;
  readonly seq: number;
  readonly timestampMs: number;
  readonly prevHash: string;
  readonly eventType: string;
  readonly actor: string;
  readonly amountLamports?: bigint;
  readonly payload: Readonly<Record<string, CanonicalAuditPayloadValue>>;
}): string {
  const preimage = `${AUDIT_CHAIN_ENTRY_DOMAIN}\n${encodeCanonicalHashValue({
    schemaVersion: AUDIT_CHAIN_SCHEMA_VERSION,
    network: entry.network,
    chainId: entry.chainId,
    seq: entry.seq,
    timestampMs: entry.timestampMs,
    prevHash: entry.prevHash,
    eventType: entry.eventType,
    actor: entry.actor,
    amountLamports: entry.amountLamports !== undefined ? entry.amountLamports : null,
    payload: entry.payload,
  })}`;
  return sha256HexUtf8(preimage);
}

function computeChainDigestFromValidated(params: {
  readonly schemaVersion: typeof AUDIT_CHAIN_SCHEMA_VERSION;
  readonly network: AuditNetwork;
  readonly chainId: string;
  readonly genesisSeed?: string;
  readonly rpcUrl?: string;
  readonly entryCount: number;
  readonly genesisHash: string;
  readonly headHash: string;
  readonly totalAmountLamports: bigint;
  readonly entryHashes: readonly string[];
}): string {
  const preimage = `${AUDIT_CHAIN_DIGEST_DOMAIN}\n${encodeCanonicalHashValue({
    schemaVersion: params.schemaVersion,
    network: params.network,
    chainId: params.chainId,
    genesisSeed: params.genesisSeed ?? null,
    rpcUrl: params.rpcUrl ?? null,
    entryCount: params.entryCount,
    genesisHash: params.genesisHash,
    headHash: params.headHash,
    totalAmountLamports: params.totalAmountLamports,
    entryHashes: params.entryHashes,
  })}`;
  return sha256HexUtf8(preimage);
}

const ALLOWED_GENESIS_INPUT_KEYS = new Set<string>([
  'network',
  'chainId',
  'genesisSeed',
]);

/**
 * Computes the deterministic SHA-256 genesis hash for a Devnet audit chain.
 */
export function computeAuditGenesisHash(input: AuditGenesisInput): string {
  const snap = snapshotUntrustedRecord(
    input,
    'genesis',
    { nodes: 0, maxNodes: 32, maxDepth: 2 },
    0,
    new Set(),
  );
  for (const key of Object.getOwnPropertyNames(snap)) {
    if (!ALLOWED_GENESIS_INPUT_KEYS.has(key)) {
      throw new AuditChainError(
        'INVALID_INPUT',
        `genesis contains unexpected property "${key}".`,
        `genesis.${key}`,
      );
    }
  }
  const network = assertAuditDevnetNetwork(
    snap.network === undefined ? AUDIT_CHAIN_NETWORK : snap.network,
    'genesis.network',
  );
  const chainId = assertPolicyTextSafe(
    snap.chainId,
    'genesis.chainId',
    AUDIT_CHAIN_MAX_IDENTIFIER_LENGTH,
    { identifierOnly: true },
  );
  const genesisSeed =
    snap.genesisSeed !== undefined
      ? assertPolicyTextSafe(snap.genesisSeed, 'genesis.genesisSeed', 256, { allowEmpty: false })
      : undefined;
  return computeGenesisHashFromValidated(network, chainId, genesisSeed);
}

const ALLOWED_ENTRY_HASH_KEYS = new Set<string>([
  'network',
  'chainId',
  'seq',
  'timestampMs',
  'prevHash',
  'eventType',
  'actor',
  'amountLamports',
  'payload',
  'entryHash',
]);

/**
 * Computes the canonical, deterministic SHA-256 digest for a single Devnet audit entry
 * over domain-separated fields (`network`, `chainId`, `seq`, `timestampMs`, `prevHash`,
 * `eventType`, `actor`, optional `amountLamports` BigInt u64, and `payload`).
 */
export function computeAuditEntryHash(entry: AuditEntryHashInput): string {
  const snap = snapshotUntrustedRecord(
    entry,
    'entry',
    {
      nodes: 0,
      maxNodes: AUDIT_CHAIN_MAX_PAYLOAD_NODES + 32,
      maxDepth: AUDIT_CHAIN_MAX_PAYLOAD_DEPTH + 2,
      payloadAtDepth: 0,
    },
    0,
    new Set(),
  );

  for (const key of Object.getOwnPropertyNames(snap)) {
    if (!ALLOWED_ENTRY_HASH_KEYS.has(key)) {
      throw new AuditChainError(
        'INVALID_INPUT',
        `entry contains unexpected property "${key}".`,
        `entry.${key}`,
      );
    }
  }

  const network = assertAuditDevnetNetwork(snap.network, 'entry.network');
  const chainId = assertPolicyTextSafe(
    snap.chainId,
    'entry.chainId',
    AUDIT_CHAIN_MAX_IDENTIFIER_LENGTH,
    { identifierOnly: true },
  );
  const seq = parseSafeNonNegativeInt(snap.seq, 'entry.seq', 'INVALID_SEQUENCE');
  const timestampMs = parseSafeNonNegativeInt(
    snap.timestampMs,
    'entry.timestampMs',
    'INVALID_TIMESTAMP',
  );
  const prevHash = validateSha256Hex(snap.prevHash, 'entry.prevHash');
  if (snap.entryHash !== undefined) {
    validateSha256Hex(snap.entryHash, 'entry.entryHash');
  }
  const eventType = assertPolicyTextSafe(
    snap.eventType,
    'entry.eventType',
    AUDIT_CHAIN_MAX_IDENTIFIER_LENGTH,
    { identifierOnly: true },
  );
  const actor = assertPolicyTextSafe(
    snap.actor,
    'entry.actor',
    AUDIT_CHAIN_MAX_IDENTIFIER_LENGTH,
    { identifierOnly: true },
  );
  const amountLamports =
    snap.amountLamports !== undefined
      ? parseAuditU64(snap.amountLamports, 'entry.amountLamports')
      : undefined;
  const payload = validateCanonicalPayload(snap.payload, 'entry.payload');

  return computeEntryHashFromValidated({
    network,
    chainId,
    seq,
    timestampMs,
    prevHash,
    eventType,
    actor,
    amountLamports,
    payload,
  });
}

const ALLOWED_BUILD_INPUT_KEYS = new Set<string>([
  'schemaVersion',
  'network',
  'chainId',
  'genesisSeed',
  'rpcUrl',
  'entries',
]);

const ALLOWED_EVENT_INPUT_KEYS = new Set<string>([
  'timestampMs',
  'eventType',
  'actor',
  'amountLamports',
  'payload',
]);

/**
 * Builds a deterministic, sealed Solana Devnet audit chain starting from a
 * deterministic genesis hash, assigning sequential `seq` (`0..N-1`) and linking
 * `prevHash` -> `entryHash` across every event.
 */
export function buildAuditChain(input: BuildAuditChainInput): DevnetAuditChain {
  const maxNodes = (AUDIT_CHAIN_MAX_ENTRIES + 1) * (AUDIT_CHAIN_MAX_PAYLOAD_NODES + 16);
  const snap = snapshotUntrustedRecord(
    input,
    'input',
    {
      nodes: 0,
      maxNodes,
      maxDepth: AUDIT_CHAIN_MAX_PAYLOAD_DEPTH + 4,
      topLevelArrayMaxLength: AUDIT_CHAIN_MAX_ENTRIES,
      payloadAtDepth: 2,
    },
    0,
    new Set(),
  );

  for (const key of Object.getOwnPropertyNames(snap)) {
    if (!ALLOWED_BUILD_INPUT_KEYS.has(key)) {
      throw new AuditChainError(
        'INVALID_INPUT',
        `input contains unexpected property "${key}".`,
        `input.${key}`,
      );
    }
  }

  if (snap.schemaVersion !== undefined && snap.schemaVersion !== AUDIT_CHAIN_SCHEMA_VERSION) {
    throw new AuditChainError(
      'SCHEMA_VERSION_MISMATCH',
      `Unsupported schemaVersion "${String(snap.schemaVersion)}". Expected "${AUDIT_CHAIN_SCHEMA_VERSION}".`,
      'input.schemaVersion',
    );
  }

  const network = assertAuditDevnetNetwork(
    snap.network === undefined ? AUDIT_CHAIN_NETWORK : snap.network,
    'input.network',
  );
  const chainId = assertPolicyTextSafe(
    snap.chainId,
    'input.chainId',
    AUDIT_CHAIN_MAX_IDENTIFIER_LENGTH,
    { identifierOnly: true },
  );
  const genesisSeed =
    snap.genesisSeed !== undefined
      ? assertPolicyTextSafe(snap.genesisSeed, 'input.genesisSeed', 256, { allowEmpty: false })
      : undefined;

  const rpcUrl =
    snap.rpcUrl !== undefined
      ? validateAuditDevnetRpcUrl(snap.rpcUrl, 'input.rpcUrl')
      : undefined;

  if (!Array.isArray(snap.entries)) {
    throw new AuditChainError('INVALID_INPUT', 'input.entries must be an array.', 'input.entries');
  }
  if (snap.entries.length > AUDIT_CHAIN_MAX_ENTRIES) {
    throw new AuditChainError(
      'INVALID_INPUT',
      `input.entries exceeds maximum supported count (${AUDIT_CHAIN_MAX_ENTRIES}).`,
      'input.entries',
    );
  }

  const genesisHash = computeGenesisHashFromValidated(network, chainId, genesisSeed);
  const sealedEntries: AuditEntry[] = [];
  const entryHashes: string[] = [];
  let prevHash = genesisHash;
  let prevTimestampMs: number | null = null;
  let totalAmountLamports = 0n;

  for (let i = 0; i < snap.entries.length; i++) {
    const eField = `input.entries[${i}]`;
    const rawEntry = snap.entries[i];
    if (rawEntry === null || typeof rawEntry !== 'object' || Array.isArray(rawEntry)) {
      throw new AuditChainError('INVALID_INPUT', `${eField} must be a plain object.`, eField);
    }
    const eRec = rawEntry as Record<string, unknown>;
    for (const key of Object.getOwnPropertyNames(eRec)) {
      if (!ALLOWED_EVENT_INPUT_KEYS.has(key)) {
        throw new AuditChainError(
          'INVALID_INPUT',
          `${eField} contains unexpected property "${key}".`,
          `${eField}.${key}`,
        );
      }
    }

    const timestampMs = parseSafeNonNegativeInt(
      eRec.timestampMs,
      `${eField}.timestampMs`,
      'INVALID_TIMESTAMP',
    );
    if (prevTimestampMs !== null && timestampMs < prevTimestampMs) {
      throw new AuditChainError(
        'TIMESTAMP_REGRESSION',
        `${eField}.timestampMs (${timestampMs}) precedes previous entry timestamp (${prevTimestampMs}).`,
        `${eField}.timestampMs`,
        { seq: i, timestampMs, prevTimestampMs },
      );
    }

    const eventType = assertPolicyTextSafe(
      eRec.eventType,
      `${eField}.eventType`,
      AUDIT_CHAIN_MAX_IDENTIFIER_LENGTH,
      { identifierOnly: true },
    );
    const actor = assertPolicyTextSafe(
      eRec.actor,
      `${eField}.actor`,
      AUDIT_CHAIN_MAX_IDENTIFIER_LENGTH,
      { identifierOnly: true },
    );
    const amountLamports =
      eRec.amountLamports !== undefined
        ? parseAuditU64(eRec.amountLamports, `${eField}.amountLamports`)
        : undefined;
    if (amountLamports !== undefined) {
      totalAmountLamports = addAuditU64Checked(
        totalAmountLamports,
        amountLamports,
        'totalAmountLamports',
      );
    }
    const payload = validateCanonicalPayload(eRec.payload, `${eField}.payload`);

    const entryHash = computeEntryHashFromValidated({
      network,
      chainId,
      seq: i,
      timestampMs,
      prevHash,
      eventType,
      actor,
      amountLamports,
      payload,
    });

    const sealedEntry: AuditEntry =
      amountLamports !== undefined
        ? Object.freeze({
            network,
            chainId,
            seq: i,
            timestampMs,
            prevHash,
            eventType,
            actor,
            amountLamports,
            payload,
            entryHash,
          })
        : Object.freeze({
            network,
            chainId,
            seq: i,
            timestampMs,
            prevHash,
            eventType,
            actor,
            payload,
            entryHash,
          });

    sealedEntries.push(sealedEntry);
    entryHashes.push(entryHash);
    prevHash = entryHash;
    prevTimestampMs = timestampMs;
  }

  const headHash = sealedEntries.length === 0 ? genesisHash : prevHash;
  const chainDigestSha256 = computeChainDigestFromValidated({
    schemaVersion: AUDIT_CHAIN_SCHEMA_VERSION,
    network,
    chainId,
    genesisSeed,
    rpcUrl,
    entryCount: sealedEntries.length,
    genesisHash,
    headHash,
    totalAmountLamports,
    entryHashes,
  });

  const out: DevnetAuditChain = {
    schemaVersion: AUDIT_CHAIN_SCHEMA_VERSION,
    network,
    chainId,
    ...(genesisSeed !== undefined ? { genesisSeed } : {}),
    ...(rpcUrl !== undefined ? { rpcUrl } : {}),
    entryCount: sealedEntries.length,
    genesisHash,
    headHash,
    totalAmountLamports,
    chainDigestSha256,
    entries: Object.freeze(sealedEntries),
  };
  return Object.freeze(out);
}

// ─── Fail-Closed Audit Chain Verifier ────────────────────────────────────────

const ALLOWED_VERIFY_OPTION_KEYS = new Set<string>([
  'expectedChainId',
  'expectedGenesisHash',
  'minTimestampMs',
  'maxTimestampMs',
  'maxStepDeltaMs',
  'maxDriftMs',
  'referenceNowMs',
]);

const ALLOWED_CHAIN_KEYS = new Set<string>([
  'schemaVersion',
  'network',
  'chainId',
  'genesisSeed',
  'rpcUrl',
  'entryCount',
  'genesisHash',
  'headHash',
  'totalAmountLamports',
  'chainDigestSha256',
  'entries',
]);

function severityForCode(code: AuditFindingCode): AuditFindingSeverity {
  switch (code) {
    case 'SCHEMA_VERSION_MISMATCH':
    case 'TIMESTAMP_DRIFT_EXCEEDED':
    case 'TIMESTAMP_OUT_OF_BOUNDS':
      return 'P1';
    default:
      return 'P0';
  }
}

function makeFinding(
  code: AuditFindingCode,
  field: string,
  message: string,
  seq?: number,
  details?: Record<string, unknown>,
): AuditVerificationFinding {
  const base: {
    code: AuditFindingCode;
    severity: AuditFindingSeverity;
    field: string;
    seq?: number;
    message: string;
    details?: Readonly<Record<string, unknown>>;
  } = {
    code,
    severity: severityForCode(code),
    field,
    message,
  };
  if (seq !== undefined) {
    base.seq = seq;
  }
  if (details) {
    const safe = Object.create(null) as Record<string, unknown>;
    for (const k of Object.getOwnPropertyNames(details)) {
      if (isForbiddenProtoKey(k)) continue;
      safe[k] = details[k];
    }
    base.details = Object.freeze(safe);
  }
  return Object.freeze(base);
}

function makeFailedReport(
  findings: AuditVerificationFinding[],
  partial: {
    schemaVersion?: string | null;
    network?: string | null;
    chainId?: string | null;
    entryCount?: number;
    genesisHash?: string | null;
    headHash?: string | null;
    totalAmountLamports?: bigint;
  } = {},
): AuditChainVerificationReport {
  return Object.freeze({
    ok: false,
    verdict: 'FAIL',
    schemaVersion: partial.schemaVersion ?? null,
    network: partial.network ?? null,
    chainId: partial.chainId ?? null,
    entryCount: partial.entryCount ?? 0,
    genesisHash: partial.genesisHash ?? null,
    headHash: partial.headHash ?? null,
    totalAmountLamports: partial.totalAmountLamports ?? 0n,
    chainDigestSha256: null,
    findings: Object.freeze(findings),
  });
}

function parseVerifyOptions(
  options: VerifyAuditChainOptions | undefined,
): {
  readonly expectedChainId?: string;
  readonly expectedGenesisHash?: string;
  readonly minTimestampMs?: number;
  readonly maxTimestampMs?: number;
  readonly maxStepDeltaMs?: number;
  readonly maxDriftMs?: number;
  readonly referenceNowMs?: number;
} {
  if (options === undefined) {
    return Object.freeze({});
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
      throw new AuditChainError(
        'INVALID_INPUT',
        `options contains unexpected property "${key}".`,
        `options.${key}`,
      );
    }
  }

  const expectedChainId =
    snap.expectedChainId !== undefined
      ? assertPolicyTextSafe(
          snap.expectedChainId,
          'options.expectedChainId',
          AUDIT_CHAIN_MAX_IDENTIFIER_LENGTH,
          { identifierOnly: true },
        )
      : undefined;
  const expectedGenesisHash =
    snap.expectedGenesisHash !== undefined
      ? validateSha256Hex(snap.expectedGenesisHash, 'options.expectedGenesisHash')
      : undefined;
  const minTimestampMs =
    snap.minTimestampMs !== undefined
      ? parseSafeNonNegativeInt(snap.minTimestampMs, 'options.minTimestampMs', 'INVALID_TIMESTAMP')
      : undefined;
  const maxTimestampMs =
    snap.maxTimestampMs !== undefined
      ? parseSafeNonNegativeInt(snap.maxTimestampMs, 'options.maxTimestampMs', 'INVALID_TIMESTAMP')
      : undefined;
  const maxStepDeltaMs =
    snap.maxStepDeltaMs !== undefined
      ? parseSafeNonNegativeInt(snap.maxStepDeltaMs, 'options.maxStepDeltaMs', 'INVALID_TIMESTAMP')
      : undefined;
  const maxDriftMs =
    snap.maxDriftMs !== undefined
      ? parseSafeNonNegativeInt(snap.maxDriftMs, 'options.maxDriftMs', 'INVALID_TIMESTAMP')
      : undefined;
  const referenceNowMs =
    snap.referenceNowMs !== undefined
      ? parseSafeNonNegativeInt(snap.referenceNowMs, 'options.referenceNowMs', 'INVALID_TIMESTAMP')
      : undefined;

  if (
    minTimestampMs !== undefined &&
    maxTimestampMs !== undefined &&
    minTimestampMs > maxTimestampMs
  ) {
    throw new AuditChainError(
      'INVALID_TIMESTAMP',
      `options.minTimestampMs (${minTimestampMs}) cannot exceed options.maxTimestampMs (${maxTimestampMs}).`,
      'options.minTimestampMs',
    );
  }

  return Object.freeze({
    expectedChainId,
    expectedGenesisHash,
    minTimestampMs,
    maxTimestampMs,
    maxStepDeltaMs,
    maxDriftMs,
    referenceNowMs,
  });
}

interface VerifiedChainMetadata {
  readonly genesisSeed?: string;
  readonly rpcUrl?: string;
  readonly firstTimestampMs: number | null;
  readonly lastTimestampMs: number | null;
  readonly entryHashes: readonly string[];
}

function verifyAuditChainInternal(
  chain: unknown,
  options?: VerifyAuditChainOptions,
): {
  readonly report: AuditChainVerificationReport;
  readonly verifiedMeta: VerifiedChainMetadata | null;
} {
  const findings: AuditVerificationFinding[] = [];

  // 1. Validate & snapshot options (fail closed on hostile options too)
  let parsedOpts: ReturnType<typeof parseVerifyOptions>;
  try {
    parsedOpts = parseVerifyOptions(options);
  } catch (err) {
    if (err instanceof AuditChainError) {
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
    return { report: makeFailedReport(findings), verifiedMeta: null };
  }

  // 2. Single-read TOCTOU-safe deep snapshot of untrusted chain
  const maxNodes = (AUDIT_CHAIN_MAX_ENTRIES + 1) * (AUDIT_CHAIN_MAX_PAYLOAD_NODES + 16);
  let snap: Record<string, unknown>;
  try {
    snap = snapshotUntrustedRecord(
      chain,
      'chain',
      {
        nodes: 0,
        maxNodes,
        maxDepth: AUDIT_CHAIN_MAX_PAYLOAD_DEPTH + 4,
        topLevelArrayMaxLength: AUDIT_CHAIN_MAX_ENTRIES,
        payloadAtDepth: 2,
      },
      0,
      new Set(),
    );
  } catch (err) {
    if (err instanceof AuditChainError) {
      findings.push(makeFinding(err.code, err.field ?? 'chain', err.message));
    } else {
      findings.push(
        makeFinding(
          'INVALID_INPUT',
          'chain',
          err instanceof Error ? err.message : 'Failed to snapshot audit chain.',
        ),
      );
    }
    return { report: makeFailedReport(findings), verifiedMeta: null };
  }

  for (const key of Object.getOwnPropertyNames(snap)) {
    if (!ALLOWED_CHAIN_KEYS.has(key)) {
      findings.push(
        makeFinding('INVALID_INPUT', `chain.${key}`, `Unexpected chain property "${key}".`),
      );
    }
  }

  // 3. Top-level schemaVersion, network, chainId, genesisSeed, rpcUrl
  const schemaVersion = typeof snap.schemaVersion === 'string' ? snap.schemaVersion : null;
  if (snap.schemaVersion !== AUDIT_CHAIN_SCHEMA_VERSION) {
    findings.push(
      makeFinding(
        'SCHEMA_VERSION_MISMATCH',
        'chain.schemaVersion',
        `Unsupported schemaVersion "${String(snap.schemaVersion)}". Expected "${AUDIT_CHAIN_SCHEMA_VERSION}".`,
      ),
    );
  }

  let validatedNetwork: AuditNetwork | null = null;
  const reportedNetwork = typeof snap.network === 'string' ? snap.network : null;
  try {
    validatedNetwork = assertAuditDevnetNetwork(snap.network, 'chain.network');
  } catch (err) {
    if (err instanceof AuditChainError) {
      findings.push(makeFinding(err.code, err.field ?? 'chain.network', err.message));
    } else {
      findings.push(makeFinding('NON_DEVNET_NETWORK', 'chain.network', 'Invalid network.'));
    }
  }

  let validatedChainId: string | null = null;
  const reportedChainId = typeof snap.chainId === 'string' ? snap.chainId : null;
  try {
    validatedChainId = assertPolicyTextSafe(
      snap.chainId,
      'chain.chainId',
      AUDIT_CHAIN_MAX_IDENTIFIER_LENGTH,
      { identifierOnly: true },
    );
    if (
      parsedOpts.expectedChainId !== undefined &&
      validatedChainId !== parsedOpts.expectedChainId
    ) {
      findings.push(
        makeFinding(
          'CHAIN_ID_MISMATCH',
          'chain.chainId',
          `chainId "${validatedChainId}" does not match expectedChainId "${parsedOpts.expectedChainId}".`,
        ),
      );
    }
  } catch (err) {
    if (err instanceof AuditChainError) {
      findings.push(makeFinding(err.code, err.field ?? 'chain.chainId', err.message));
    } else {
      findings.push(makeFinding('INVALID_INPUT', 'chain.chainId', 'Invalid chainId.'));
    }
  }

  let validatedGenesisSeed: string | undefined;
  let genesisSeedValid = true;
  if (snap.genesisSeed !== undefined) {
    try {
      validatedGenesisSeed = assertPolicyTextSafe(snap.genesisSeed, 'chain.genesisSeed', 256, {
        allowEmpty: false,
      });
    } catch (err) {
      genesisSeedValid = false;
      if (err instanceof AuditChainError) {
        findings.push(makeFinding(err.code, err.field ?? 'chain.genesisSeed', err.message));
      } else {
        findings.push(makeFinding('INVALID_INPUT', 'chain.genesisSeed', 'Invalid genesisSeed.'));
      }
    }
  }

  let validatedRpcUrl: string | undefined;
  let rpcUrlValid = true;
  if (snap.rpcUrl !== undefined) {
    try {
      validatedRpcUrl = validateAuditDevnetRpcUrl(snap.rpcUrl, 'chain.rpcUrl');
    } catch (err) {
      rpcUrlValid = false;
      if (err instanceof AuditChainError) {
        findings.push(makeFinding(err.code, err.field ?? 'chain.rpcUrl', err.message));
      } else {
        findings.push(
          makeFinding(
            'NON_DEVNET_NETWORK',
            'chain.rpcUrl',
            err instanceof Error ? err.message : 'Invalid devnet rpcUrl.',
          ),
        );
      }
    }
  }

  // 4. Entries array & entryCount checks
  if (!Array.isArray(snap.entries)) {
    findings.push(makeFinding('INVALID_INPUT', 'chain.entries', 'chain.entries must be an array.'));
    return {
      report: makeFailedReport(findings, {
        schemaVersion,
        network: reportedNetwork,
        chainId: reportedChainId,
      }),
      verifiedMeta: null,
    };
  }
  const rawEntries = snap.entries as unknown[];
  if (rawEntries.length > AUDIT_CHAIN_MAX_ENTRIES) {
    findings.push(
      makeFinding(
        'INVALID_INPUT',
        'chain.entries',
        `chain.entries exceeds maximum supported count (${AUDIT_CHAIN_MAX_ENTRIES}).`,
      ),
    );
    return {
      report: makeFailedReport(findings, {
        schemaVersion,
        network: reportedNetwork,
        chainId: reportedChainId,
        entryCount: rawEntries.length,
      }),
      verifiedMeta: null,
    };
  }

  let declaredEntryCount: number | null = null;
  try {
    declaredEntryCount = parseSafeNonNegativeInt(
      snap.entryCount,
      'chain.entryCount',
      'ENTRY_COUNT_MISMATCH',
    );
    if (declaredEntryCount !== rawEntries.length) {
      findings.push(
        makeFinding(
          'ENTRY_COUNT_MISMATCH',
          'chain.entryCount',
          `Declared entryCount (${declaredEntryCount}) does not match entries.length (${rawEntries.length}).`,
          undefined,
          { declaredEntryCount, actualEntryCount: rawEntries.length },
        ),
      );
    }
  } catch (err) {
    if (err instanceof AuditChainError) {
      findings.push(makeFinding(err.code, err.field ?? 'chain.entryCount', err.message));
    } else {
      findings.push(makeFinding('ENTRY_COUNT_MISMATCH', 'chain.entryCount', 'Invalid entryCount.'));
    }
  }

  // 5. Genesis hash verification
  let reportedGenesisHash: string | null = null;
  try {
    reportedGenesisHash = validateSha256Hex(snap.genesisHash, 'chain.genesisHash');
  } catch (err) {
    if (err instanceof AuditChainError) {
      findings.push(makeFinding(err.code, err.field ?? 'chain.genesisHash', err.message));
    }
  }

  const expectedGenesisHash =
    validatedNetwork !== null && validatedChainId !== null && genesisSeedValid
      ? computeGenesisHashFromValidated(validatedNetwork, validatedChainId, validatedGenesisSeed)
      : null;

  if (
    expectedGenesisHash !== null &&
    reportedGenesisHash !== null &&
    !constantTimeHexEqual(reportedGenesisHash, expectedGenesisHash)
  ) {
    findings.push(
      makeFinding(
        'GENESIS_HASH_MISMATCH',
        'chain.genesisHash',
        `genesisHash does not match deterministic genesis digest for devnet chain "${validatedChainId}".`,
        undefined,
        { expectedGenesisHash, actualGenesisHash: reportedGenesisHash },
      ),
    );
  }
  if (parsedOpts.expectedGenesisHash !== undefined) {
    const compareTarget = reportedGenesisHash ?? expectedGenesisHash;
    if (
      compareTarget !== null &&
      !constantTimeHexEqual(compareTarget, parsedOpts.expectedGenesisHash)
    ) {
      findings.push(
        makeFinding(
          'GENESIS_HASH_MISMATCH',
          'chain.genesisHash',
          'genesisHash does not match options.expectedGenesisHash.',
          undefined,
          { expectedGenesisHash: parsedOpts.expectedGenesisHash, actualGenesisHash: compareTarget },
        ),
      );
    }
  }

  // 6. Per-entry continuity, monotonic seq/timestamp, tamper, gap, duplicate & fork checks
  const seenSeq = Object.create(null) as Record<string, number>;
  const seenEntryHashes = Object.create(null) as Record<string, number>;
  const usedPrevHashes = Object.create(null) as Record<string, number>;
  const verifiedEntryHashes: string[] = [];

  let prevSeq: number | null = null;
  let prevTimestampMs: number | null = null;
  let firstTimestampMs: number | null = null;
  let lastTimestampMs: number | null = null;
  let prevLinkHash: string | null = expectedGenesisHash ?? reportedGenesisHash;
  let totalAmountLamports = 0n;

  for (let i = 0; i < rawEntries.length; i++) {
    const eField = `chain.entries[${i}]`;
    const rawEntry = rawEntries[i];
    if (rawEntry === null || typeof rawEntry !== 'object' || Array.isArray(rawEntry)) {
      findings.push(makeFinding('INVALID_INPUT', eField, `${eField} must be a plain object.`, i));
      prevLinkHash = null;
      continue;
    }
    const eRec = rawEntry as Record<string, unknown>;
    for (const key of Object.getOwnPropertyNames(eRec)) {
      if (!ALLOWED_ENTRY_HASH_KEYS.has(key)) {
        findings.push(
          makeFinding(
            'INVALID_INPUT',
            `${eField}.${key}`,
            `${eField} contains unexpected property "${key}".`,
            i,
          ),
        );
      }
    }

    let entryValidForHashing = true;

    // 6a. Entry network
    let entryNetwork: AuditNetwork | null = null;
    try {
      entryNetwork = assertAuditDevnetNetwork(eRec.network, `${eField}.network`);
      if (validatedNetwork !== null && entryNetwork !== validatedNetwork) {
        findings.push(
          makeFinding(
            'NETWORK_MISMATCH',
            `${eField}.network`,
            `${eField}.network does not match chain.network.`,
            i,
          ),
        );
      }
    } catch (err) {
      entryValidForHashing = false;
      if (err instanceof AuditChainError) {
        findings.push(makeFinding(err.code, err.field ?? `${eField}.network`, err.message, i));
      } else {
        findings.push(makeFinding('NON_DEVNET_NETWORK', `${eField}.network`, 'Invalid entry network.', i));
      }
    }

    // 6b. Entry chainId
    let entryChainId: string | null = null;
    try {
      entryChainId = assertPolicyTextSafe(
        eRec.chainId,
        `${eField}.chainId`,
        AUDIT_CHAIN_MAX_IDENTIFIER_LENGTH,
        { identifierOnly: true },
      );
      if (validatedChainId !== null && entryChainId !== validatedChainId) {
        findings.push(
          makeFinding(
            'CHAIN_ID_MISMATCH',
            `${eField}.chainId`,
            `${eField}.chainId "${entryChainId}" does not match chain.chainId "${validatedChainId}".`,
            i,
          ),
        );
      }
    } catch (err) {
      entryValidForHashing = false;
      if (err instanceof AuditChainError) {
        findings.push(makeFinding(err.code, err.field ?? `${eField}.chainId`, err.message, i));
      } else {
        findings.push(makeFinding('INVALID_INPUT', `${eField}.chainId`, 'Invalid entry chainId.', i));
      }
    }

    // 6c. Monotonic sequence check (0, 1, 2, ... no gaps, no duplicates, no rollbacks)
    let entrySeq: number | null = null;
    try {
      entrySeq = parseSafeNonNegativeInt(eRec.seq, `${eField}.seq`, 'INVALID_SEQUENCE');
      const seqKey = String(entrySeq);
      if (seenSeq[seqKey] !== undefined) {
        findings.push(
          makeFinding(
            'SEQUENCE_DUPLICATE',
            `${eField}.seq`,
            `Duplicate sequence number ${entrySeq} (already appeared at entries[${seenSeq[seqKey]}]).`,
            entrySeq,
            { seq: entrySeq, firstIndex: seenSeq[seqKey], duplicateIndex: i },
          ),
        );
      } else {
        seenSeq[seqKey] = i;
      }

      if (i === 0 && entrySeq !== 0) {
        findings.push(
          makeFinding(
            'SEQUENCE_GAP',
            `${eField}.seq`,
            `First audit entry must have seq 0 (received ${entrySeq}).`,
            entrySeq,
            { expectedSeq: 0, actualSeq: entrySeq },
          ),
        );
      } else if (prevSeq !== null) {
        if (entrySeq < prevSeq) {
          findings.push(
            makeFinding(
              'SEQUENCE_ROLLBACK',
              `${eField}.seq`,
              `Sequence rollback detected: seq ${entrySeq} is less than previous seq ${prevSeq}.`,
              entrySeq,
              { prevSeq, actualSeq: entrySeq },
            ),
          );
        } else if (entrySeq - prevSeq > 1) {
          findings.push(
            makeFinding(
              'SEQUENCE_GAP',
              `${eField}.seq`,
              `Sequence gap detected between seq ${prevSeq} and seq ${entrySeq} (expected ${prevSeq + 1}).`,
              entrySeq,
              { prevSeq, expectedSeq: prevSeq + 1, actualSeq: entrySeq },
            ),
          );
        }
      } else if (i > 0 && entrySeq !== i) {
        findings.push(
          makeFinding(
            'SEQUENCE_GAP',
            `${eField}.seq`,
            `Sequence index mismatch at entries[${i}]: expected seq ${i}, received ${entrySeq}.`,
            entrySeq,
            { expectedSeq: i, actualSeq: entrySeq },
          ),
        );
      }
      prevSeq = entrySeq;
    } catch (err) {
      entryValidForHashing = false;
      prevSeq = null;
      if (err instanceof AuditChainError) {
        findings.push(makeFinding(err.code, err.field ?? `${eField}.seq`, err.message, i));
      } else {
        findings.push(makeFinding('INVALID_SEQUENCE', `${eField}.seq`, 'Invalid entry seq.', i));
      }
    }

    const reportSeq = entrySeq ?? i;

    // 6d. Monotonic timestamp & bounds/drift checks
    let entryTimestampMs: number | null = null;
    try {
      entryTimestampMs = parseSafeNonNegativeInt(
        eRec.timestampMs,
        `${eField}.timestampMs`,
        'INVALID_TIMESTAMP',
      );
      if (prevTimestampMs !== null && entryTimestampMs < prevTimestampMs) {
        findings.push(
          makeFinding(
            'TIMESTAMP_REGRESSION',
            `${eField}.timestampMs`,
            `Out-of-order timestamp at seq ${reportSeq}: ${entryTimestampMs} < previous ${prevTimestampMs}.`,
            reportSeq,
            { prevTimestampMs, timestampMs: entryTimestampMs },
          ),
        );
      }
      if (parsedOpts.minTimestampMs !== undefined && entryTimestampMs < parsedOpts.minTimestampMs) {
        findings.push(
          makeFinding(
            'TIMESTAMP_OUT_OF_BOUNDS',
            `${eField}.timestampMs`,
            `Timestamp ${entryTimestampMs} is earlier than minTimestampMs (${parsedOpts.minTimestampMs}).`,
            reportSeq,
          ),
        );
      }
      if (parsedOpts.maxTimestampMs !== undefined && entryTimestampMs > parsedOpts.maxTimestampMs) {
        findings.push(
          makeFinding(
            'TIMESTAMP_OUT_OF_BOUNDS',
            `${eField}.timestampMs`,
            `Timestamp ${entryTimestampMs} exceeds maxTimestampMs (${parsedOpts.maxTimestampMs}).`,
            reportSeq,
          ),
        );
      }
      if (
        parsedOpts.maxStepDeltaMs !== undefined &&
        prevTimestampMs !== null &&
        entryTimestampMs >= prevTimestampMs &&
        entryTimestampMs - prevTimestampMs > parsedOpts.maxStepDeltaMs
      ) {
        findings.push(
          makeFinding(
            'TIMESTAMP_DRIFT_EXCEEDED',
            `${eField}.timestampMs`,
            `Timestamp step delta (${entryTimestampMs - prevTimestampMs}ms) exceeds maxStepDeltaMs (${parsedOpts.maxStepDeltaMs}ms).`,
            reportSeq,
          ),
        );
      }
      if (parsedOpts.referenceNowMs !== undefined) {
        const effectiveDriftMs = parsedOpts.maxDriftMs ?? 0;
        const maxAllowedMs = BigInt(parsedOpts.referenceNowMs) + BigInt(effectiveDriftMs);
        if (BigInt(entryTimestampMs) > maxAllowedMs) {
          findings.push(
            makeFinding(
              'TIMESTAMP_DRIFT_EXCEEDED',
              `${eField}.timestampMs`,
              `Timestamp ${entryTimestampMs} exceeds referenceNowMs + maxDriftMs (${maxAllowedMs.toString(10)}).`,
              reportSeq,
            ),
          );
        }
      } else if (
        parsedOpts.maxDriftMs !== undefined &&
        prevTimestampMs !== null &&
        entryTimestampMs >= prevTimestampMs &&
        entryTimestampMs - prevTimestampMs > parsedOpts.maxDriftMs
      ) {
        findings.push(
          makeFinding(
            'TIMESTAMP_DRIFT_EXCEEDED',
            `${eField}.timestampMs`,
            `Timestamp delta (${entryTimestampMs - prevTimestampMs}ms) exceeds maxDriftMs (${parsedOpts.maxDriftMs}ms).`,
            reportSeq,
          ),
        );
      }
      if (firstTimestampMs === null) {
        firstTimestampMs = entryTimestampMs;
      }
      lastTimestampMs = entryTimestampMs;
      prevTimestampMs = entryTimestampMs;
    } catch (err) {
      entryValidForHashing = false;
      if (err instanceof AuditChainError) {
        findings.push(makeFinding(err.code, err.field ?? `${eField}.timestampMs`, err.message, reportSeq));
      } else {
        findings.push(makeFinding('INVALID_TIMESTAMP', `${eField}.timestampMs`, 'Invalid timestampMs.', reportSeq));
      }
    }

    // 6e. eventType & actor (with full policy scanning)
    let entryEventType: string | null = null;
    try {
      entryEventType = assertPolicyTextSafe(
        eRec.eventType,
        `${eField}.eventType`,
        AUDIT_CHAIN_MAX_IDENTIFIER_LENGTH,
        { identifierOnly: true },
      );
    } catch (err) {
      entryValidForHashing = false;
      if (err instanceof AuditChainError) {
        findings.push(makeFinding(err.code, err.field ?? `${eField}.eventType`, err.message, reportSeq));
      } else {
        findings.push(makeFinding('INVALID_INPUT', `${eField}.eventType`, 'Invalid eventType.', reportSeq));
      }
    }

    let entryActor: string | null = null;
    try {
      entryActor = assertPolicyTextSafe(
        eRec.actor,
        `${eField}.actor`,
        AUDIT_CHAIN_MAX_IDENTIFIER_LENGTH,
        { identifierOnly: true },
      );
    } catch (err) {
      entryValidForHashing = false;
      if (err instanceof AuditChainError) {
        findings.push(makeFinding(err.code, err.field ?? `${eField}.actor`, err.message, reportSeq));
      } else {
        findings.push(makeFinding('INVALID_INPUT', `${eField}.actor`, 'Invalid actor.', reportSeq));
      }
    }

    // 6f. amountLamports BigInt u64 bounds + checked accumulation
    let entryAmountLamports: bigint | undefined;
    if (eRec.amountLamports !== undefined) {
      try {
        entryAmountLamports = parseAuditU64(eRec.amountLamports, `${eField}.amountLamports`);
        totalAmountLamports = addAuditU64Checked(
          totalAmountLamports,
          entryAmountLamports,
          'totalAmountLamports',
        );
      } catch (err) {
        entryValidForHashing = false;
        if (err instanceof AuditChainError) {
          findings.push(
            makeFinding(err.code, err.field ?? `${eField}.amountLamports`, err.message, reportSeq),
          );
        } else {
          findings.push(
            makeFinding(
              'BIGINT_BOUNDS_VIOLATION',
              `${eField}.amountLamports`,
              'Invalid amountLamports.',
              reportSeq,
            ),
          );
        }
      }
    }

    // 6g. Payload validation + recursive policy scanning (required on sealed entries)
    let entryPayload: Readonly<Record<string, CanonicalAuditPayloadValue>> | null = null;
    try {
      entryPayload = validateCanonicalPayload(eRec.payload, `${eField}.payload`, true);
    } catch (err) {
      entryValidForHashing = false;
      if (err instanceof AuditChainError) {
        findings.push(makeFinding(err.code, err.field ?? `${eField}.payload`, err.message, reportSeq));
      } else {
        findings.push(makeFinding('INVALID_PAYLOAD', `${eField}.payload`, 'Invalid payload.', reportSeq));
      }
    }

    // 6h. prevHash & entryHash format + fork & continuity checks
    let entryPrevHash: string | null = null;
    try {
      entryPrevHash = validateSha256Hex(eRec.prevHash, `${eField}.prevHash`);
    } catch (err) {
      entryValidForHashing = false;
      if (err instanceof AuditChainError) {
        findings.push(makeFinding(err.code, err.field ?? `${eField}.prevHash`, err.message, reportSeq));
      }
    }

    let entryHash: string | null = null;
    try {
      entryHash = validateSha256Hex(eRec.entryHash, `${eField}.entryHash`);
    } catch (err) {
      if (err instanceof AuditChainError) {
        findings.push(makeFinding(err.code, err.field ?? `${eField}.entryHash`, err.message, reportSeq));
      }
    }

    if (entryPrevHash !== null) {
      // Fork detection: parent hash already branched by an earlier entry OR points to an earlier non-parent entry / genesis on i > 0
      const alreadyUsedAt = usedPrevHashes[entryPrevHash];
      const earlierEntryIdx = seenEntryHashes[entryPrevHash];
      const pointsToGenesisAfterStart =
        i > 0 &&
        ((expectedGenesisHash !== null && constantTimeHexEqual(entryPrevHash, expectedGenesisHash)) ||
          (reportedGenesisHash !== null && constantTimeHexEqual(entryPrevHash, reportedGenesisHash)));
      const pointsToEarlierEntry = earlierEntryIdx !== undefined && earlierEntryIdx < i - 1;

      if (alreadyUsedAt !== undefined || pointsToEarlierEntry || pointsToGenesisAfterStart) {
        findings.push(
          makeFinding(
            'FORK_DETECTED',
            `${eField}.prevHash`,
            `Hash-chain fork detected at entries[${i}]: prevHash branches from an earlier state instead of the immediate predecessor.`,
            reportSeq,
            {
              entryIndex: i,
              prevHash: entryPrevHash,
              ...(alreadyUsedAt !== undefined ? { priorBranchIndex: alreadyUsedAt } : {}),
              ...(earlierEntryIdx !== undefined ? { targetEarlierIndex: earlierEntryIdx } : {}),
            },
          ),
        );
      } else {
        usedPrevHashes[entryPrevHash] = i;
      }

      if (prevLinkHash !== null && !constantTimeHexEqual(entryPrevHash, prevLinkHash)) {
        findings.push(
          makeFinding(
            i === 0 ? 'GENESIS_HASH_MISMATCH' : 'PREV_HASH_CONTINUITY_BROKEN',
            `${eField}.prevHash`,
            i === 0
              ? `Genesis entry prevHash does not match expected genesisHash.`
              : `Hash-chain continuity broken at entries[${i}]: prevHash does not match entries[${i - 1}].entryHash.`,
            reportSeq,
            { expectedPrevHash: prevLinkHash, actualPrevHash: entryPrevHash },
          ),
        );
      }
    }

    // 6i. Recompute canonical entryHash and compare in constant time
    let recomputedEntryHash: string | null = null;
    if (
      entryValidForHashing &&
      entryNetwork !== null &&
      entryChainId !== null &&
      entrySeq !== null &&
      entryTimestampMs !== null &&
      entryPrevHash !== null &&
      entryEventType !== null &&
      entryActor !== null &&
      entryPayload !== null
    ) {
      recomputedEntryHash = computeEntryHashFromValidated({
        network: entryNetwork,
        chainId: entryChainId,
        seq: entrySeq,
        timestampMs: entryTimestampMs,
        prevHash: entryPrevHash,
        eventType: entryEventType,
        actor: entryActor,
        amountLamports: entryAmountLamports,
        payload: entryPayload,
      });

      if (entryHash !== null && !constantTimeHexEqual(entryHash, recomputedEntryHash)) {
        findings.push(
          makeFinding(
            'ENTRY_HASH_MISMATCH',
            `${eField}.entryHash`,
            `Entry hash mismatch at entries[${i}] (seq ${reportSeq}): entry content was tampered or hash was forged.`,
            reportSeq,
            { expectedEntryHash: recomputedEntryHash, actualEntryHash: entryHash },
          ),
        );
      }
    }

    if (entryHash !== null) {
      if (seenEntryHashes[entryHash] === undefined) {
        seenEntryHashes[entryHash] = i;
      }
      verifiedEntryHashes.push(entryHash);
      prevLinkHash = entryHash;
    } else {
      prevLinkHash = recomputedEntryHash;
    }
  }

  // 7. headHash, totalAmountLamports, and chainDigestSha256 checks
  let reportedHeadHash: string | null = null;
  try {
    reportedHeadHash = validateSha256Hex(snap.headHash, 'chain.headHash');
  } catch (err) {
    if (err instanceof AuditChainError) {
      findings.push(makeFinding(err.code, err.field ?? 'chain.headHash', err.message));
    }
  }

  const expectedHeadHash =
    rawEntries.length === 0
      ? expectedGenesisHash ?? reportedGenesisHash
      : verifiedEntryHashes.length === rawEntries.length
        ? verifiedEntryHashes[verifiedEntryHashes.length - 1]
        : null;

  if (
    reportedHeadHash !== null &&
    expectedHeadHash !== null &&
    !constantTimeHexEqual(reportedHeadHash, expectedHeadHash)
  ) {
    findings.push(
      makeFinding(
        'HEAD_HASH_MISMATCH',
        'chain.headHash',
        'headHash does not match the terminal entryHash (or genesisHash for an empty chain).',
        undefined,
        { expectedHeadHash, actualHeadHash: reportedHeadHash },
      ),
    );
  }

  try {
    const declaredTotal = parseAuditU64(snap.totalAmountLamports, 'chain.totalAmountLamports');
    if (declaredTotal !== totalAmountLamports) {
      findings.push(
        makeFinding(
          'TOTAL_AMOUNT_MISMATCH',
          'chain.totalAmountLamports',
          `Declared totalAmountLamports (${declaredTotal.toString(10)}) does not match computed sum (${totalAmountLamports.toString(10)}).`,
        ),
      );
    }
  } catch (err) {
    if (err instanceof AuditChainError) {
      findings.push(makeFinding(err.code, err.field ?? 'chain.totalAmountLamports', err.message));
    } else {
      findings.push(
        makeFinding(
          'BIGINT_BOUNDS_VIOLATION',
          'chain.totalAmountLamports',
          'Invalid totalAmountLamports.',
        ),
      );
    }
  }

  let reportedChainDigest: string | null = null;
  try {
    reportedChainDigest = validateSha256Hex(snap.chainDigestSha256, 'chain.chainDigestSha256');
  } catch (err) {
    if (err instanceof AuditChainError) {
      findings.push(makeFinding(err.code, err.field ?? 'chain.chainDigestSha256', err.message));
    }
  }

  let computedChainDigest: string | null = null;
  if (
    validatedNetwork !== null &&
    validatedChainId !== null &&
    genesisSeedValid &&
    rpcUrlValid &&
    expectedGenesisHash !== null &&
    expectedHeadHash !== null &&
    verifiedEntryHashes.length === rawEntries.length
  ) {
    computedChainDigest = computeChainDigestFromValidated({
      schemaVersion: AUDIT_CHAIN_SCHEMA_VERSION,
      network: validatedNetwork,
      chainId: validatedChainId,
      genesisSeed: validatedGenesisSeed,
      rpcUrl: validatedRpcUrl,
      entryCount: rawEntries.length,
      genesisHash: expectedGenesisHash,
      headHash: expectedHeadHash,
      totalAmountLamports,
      entryHashes: verifiedEntryHashes,
    });

    if (
      reportedChainDigest !== null &&
      !constantTimeHexEqual(reportedChainDigest, computedChainDigest)
    ) {
      findings.push(
        makeFinding(
          'CHAIN_DIGEST_MISMATCH',
          'chain.chainDigestSha256',
          'chainDigestSha256 does not match the canonical digest recomputed over the audit chain.',
          undefined,
          { expectedChainDigestSha256: computedChainDigest, actualChainDigestSha256: reportedChainDigest },
        ),
      );
    }
  }

  const ok = findings.length === 0;
  const report: AuditChainVerificationReport = Object.freeze({
    ok,
    verdict: ok ? 'PASS' : 'FAIL',
    schemaVersion,
    network: reportedNetwork,
    chainId: reportedChainId,
    entryCount: rawEntries.length,
    genesisHash: reportedGenesisHash,
    headHash: reportedHeadHash,
    totalAmountLamports,
    chainDigestSha256: ok ? computedChainDigest : null,
    findings: Object.freeze(findings),
  });

  const verifiedMeta: VerifiedChainMetadata | null = ok
    ? Object.freeze({
        genesisSeed: validatedGenesisSeed,
        rpcUrl: validatedRpcUrl,
        firstTimestampMs,
        lastTimestampMs,
        entryHashes: Object.freeze([...verifiedEntryHashes]),
      })
    : null;

  return { report, verifiedMeta };
}

/**
 * Fail-closed verifier for a GoalChain Devnet audit chain.
 * Never throws on untrusted/tampered/hostile inputs; always returns a structured
 * `{ ok, verdict: "PASS" | "FAIL", network, entryCount, genesisHash, headHash, chainDigestSha256, findings }`.
 */
export function verifyAuditChain(
  chain: unknown,
  options?: VerifyAuditChainOptions,
): AuditChainVerificationReport {
  return verifyAuditChainInternal(chain, options).report;
}

/**
 * Exports a deterministic, canonical sorted-key JSON summary for a verified
 * Devnet audit chain. Operates solely on the single-read verified snapshot
 * (defeating TOCTOU Proxy/getter mutation) and fails closed by throwing
 * `AuditChainError` if verification fails.
 */
export function exportAuditChainDigest(chain: DevnetAuditChain): string {
  const { report, verifiedMeta } = verifyAuditChainInternal(chain);
  if (
    !report.ok ||
    !verifiedMeta ||
    report.chainDigestSha256 === null ||
    report.genesisHash === null ||
    report.headHash === null
  ) {
    const first = report.findings[0];
    throw new AuditChainError(
      first?.code ?? 'INVALID_INPUT',
      first?.message ?? 'Cannot export digest for an invalid Devnet audit chain.',
      first?.field ?? 'chain',
    );
  }

  const summary = Object.create(null) as Record<string, unknown>;
  summary.schemaVersion = AUDIT_CHAIN_SCHEMA_VERSION;
  summary.network = AUDIT_CHAIN_NETWORK;
  summary.chainId = report.chainId;
  summary.entryCount = report.entryCount;
  summary.genesisHash = report.genesisHash;
  summary.headHash = report.headHash;
  summary.chainDigestSha256 = report.chainDigestSha256;
  summary.totalAmountLamports = report.totalAmountLamports.toString(10);
  summary.firstTimestampMs = verifiedMeta.firstTimestampMs;
  summary.lastTimestampMs = verifiedMeta.lastTimestampMs;
  summary.entryHashes = verifiedMeta.entryHashes;

  if (verifiedMeta.genesisSeed !== undefined) {
    summary.genesisSeed = verifiedMeta.genesisSeed;
  }
  if (verifiedMeta.rpcUrl !== undefined) {
    summary.rpcUrl = verifiedMeta.rpcUrl;
  }

  return canonicalJsonStringify(summary);
}
