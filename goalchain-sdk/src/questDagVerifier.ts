import {
  SandboxCluster,
  assertDevnetCluster,
  assertSandboxGenesisHash,
  validateDevnetRpcUrl,
} from './networkGuard.js';

interface NodeCryptoHash {
  update(data: string, encoding: 'utf8'): NodeCryptoHash;
  digest(encoding: 'hex'): string;
}

interface NodeCryptoModule {
  createHash(algorithm: string): NodeCryptoHash;
  timingSafeEqual(a: Uint8Array, b: Uint8Array): boolean;
}

const TEXT_ENCODER = new TextEncoder();

function getNodeCrypto(): NodeCryptoModule {
  const g = globalThis as {
    process?: { getBuiltinModule?: (id: string) => unknown };
  };
  const mod = g.process?.getBuiltinModule?.('node:' + 'crypto') as NodeCryptoModule | undefined;
  if (!mod || typeof mod.createHash !== 'function' || typeof mod.timingSafeEqual !== 'function') {
    throw new QuestDagError(
      'INVALID_INPUT',
      'Node.js crypto module (node:crypto) is required for deterministic SHA-256 verification.',
    );
  }
  return mod;
}

function constantTimeHexEqual(a: string, b: string): boolean {
  const aBytes = TEXT_ENCODER.encode(a);
  const bBytes = TEXT_ENCODER.encode(b);
  if (aBytes.length !== bBytes.length) return false;
  return getNodeCrypto().timingSafeEqual(aBytes, bBytes);
}

export const QUEST_DAG_SCHEMA_VERSION = '1.0.0' as const;
export const QUEST_DAG_MAX_U64 = 18446744073709551615n;
const MAX_QUESTS_PER_DAG = 10_000;
const MAX_CLAIMS_PER_VERIFICATION = 50_000;

export type QuestU64Input = bigint | number | string;

export type QuestDagErrorCode =
  | 'INVALID_INPUT'
  | 'SCHEMA_VERSION_MISMATCH'
  | 'DEVNET_GUARDRAIL_VIOLATION'
  | 'FINANCIAL_LANGUAGE_VIOLATION'
  | 'PROTOTYPE_POLLUTION_REJECTED'
  | 'NUMERIC_BOUNDS_VIOLATION'
  | 'DUPLICATE_QUEST_ID'
  | 'DANGLING_PREREQUISITE'
  | 'CYCLE_DETECTED'
  | 'UNKNOWN_QUEST_ID'
  | 'MISSING_PREREQUISITE_UNLOCK'
  | 'INVALID_CLAIM_DIGEST'
  | 'CONFLICTING_UNLOCK_REPLAY'
  | 'POINTS_MISMATCH'
  | 'UNLOCK_ORDER_VIOLATION';

export class QuestDagError extends Error {
  public readonly code: QuestDagErrorCode;
  public readonly field?: string;
  public readonly details?: Record<string, unknown>;

  constructor(
    code: QuestDagErrorCode,
    message: string,
    field?: string,
    details?: Record<string, unknown>,
  ) {
    super(message);
    this.name = 'QuestDagError';
    this.code = code;
    this.field = field;
    this.details = details;
  }
}

export interface QuestNodeInput {
  id: string;
  title: string;
  description: string;
  milestoneTier: string;
  points: QuestU64Input;
  prerequisites: readonly string[];
}

export interface ValidatedQuestNode {
  readonly id: string;
  readonly title: string;
  readonly description: string;
  readonly milestoneTier: string;
  readonly points: bigint;
  readonly prerequisites: readonly string[];
}

export interface QuestDagInput {
  schemaVersion?: string;
  dagId: string;
  cluster: SandboxCluster | string;
  rpcUrl?: string;
  genesisHash?: string;
  title?: string;
  description?: string;
  quests: readonly QuestNodeInput[];
}

export interface ValidatedQuestDag {
  readonly schemaVersion: typeof QUEST_DAG_SCHEMA_VERSION;
  readonly dagId: string;
  readonly cluster: SandboxCluster;
  readonly rpcUrl?: string;
  readonly genesisHash?: string;
  readonly title?: string;
  readonly description?: string;
  readonly topologicalOrder: readonly string[];
  readonly orderedQuests: readonly ValidatedQuestNode[];
  readonly questsById: ReadonlyMap<string, ValidatedQuestNode>;
  readonly milestoneTiers: readonly string[];
  readonly totalPossiblePoints: bigint;
  readonly dagDigestSha256: string;
}

export interface UnlockClaimDigestInput {
  cluster: SandboxCluster | string;
  dagId: string;
  dagDigestSha256: string;
  playerId: string;
  questId: string;
  nonce: string;
  points: QuestU64Input;
  unlockedAtMs: QuestU64Input;
  slot: QuestU64Input;
}

export interface QuestUnlockClaimInput {
  questId: string;
  playerId: string;
  nonce: string;
  points: QuestU64Input;
  unlockedAtMs: QuestU64Input;
  slot: QuestU64Input;
  claimDigestSha256: string;
}

export interface ValidatedQuestUnlockClaim {
  readonly questId: string;
  readonly playerId: string;
  readonly nonce: string;
  readonly points: bigint;
  readonly unlockedAtMs: bigint;
  readonly slot: bigint;
  readonly claimDigestSha256: string;
}

export interface VerifyQuestUnlocksInput {
  dag: ValidatedQuestDag | QuestDagInput;
  playerId: string;
  claims: readonly QuestUnlockClaimInput[];
}

export interface DuplicateReplayRecord {
  readonly questId: string;
  readonly nonce: string;
  readonly claimDigestSha256: string;
  readonly claimIndex: number;
}

export interface MilestoneTierSummary {
  readonly milestoneTier: string;
  readonly unlockedCount: number;
  readonly totalCount: number;
  readonly unlockedPoints: bigint;
  readonly totalPoints: bigint;
  readonly completed: boolean;
}

export interface QuestUnlockVerificationResult {
  readonly dagId: string;
  readonly cluster: SandboxCluster;
  readonly dagDigestSha256: string;
  readonly playerId: string;
  readonly unlockedQuestIds: readonly string[];
  readonly totalPoints: bigint;
  readonly milestonesReached: readonly string[];
  readonly milestoneProgress: readonly MilestoneTierSummary[];
  readonly duplicateReplays: readonly DuplicateReplayRecord[];
  readonly stateRootSha256: string;
}

const FORBIDDEN_PROTO_KEYS = new Set([
  '__proto__',
  'constructor',
  'prototype',
  '__definegetter__',
  '__definesetter__',
  '__lookupgetter__',
  '__lookupsetter__',
]);

const INVISIBLE_FORMAT_REPLACE_RE =
  /[\u00AD\u034F\u061C\u115F\u1160\u17B4\u17B5\u180E\u200B-\u200F\u202A-\u202E\u2060-\u206F\uFE00-\uFE0F\uFEFF\uFFA0]/g;
const INVISIBLE_FORMAT_TEST_RE =
  /[\u00AD\u034F\u061C\u115F\u1160\u17B4\u17B5\u180E\u200B-\u200F\u202A-\u202E\u2060-\u206F\uFE00-\uFE0F\uFEFF\uFFA0]/;
const CONTROL_CHAR_RE = /[\u0000-\u001F\u007F-\u009F]/;
const IDENTIFIER_RE = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/;
const SHA256_HEX_RE = /^[0-9a-f]{64}$/;
const DECIMAL_UINT_RE = /^(0|[1-9]\d*)$/;

const HOMOGLYPH_MAP: ReadonlyMap<string, string> = new Map([
  // Cyrillic lookalikes
  ['\u0430', 'a'], ['\u0410', 'a'],
  ['\u0432', 'b'], ['\u0412', 'b'],
  ['\u0441', 'c'], ['\u0421', 'c'],
  ['\u0501', 'd'], ['\u0500', 'd'],
  ['\u0435', 'e'], ['\u0415', 'e'], ['\u0451', 'e'], ['\u0401', 'e'], ['\u0454', 'e'], ['\u0404', 'e'],
  ['\u0261', 'g'],
  ['\u04BB', 'h'], ['\u04BA', 'h'], ['\u043D', 'h'], ['\u041D', 'h'],
  ['\u0456', 'i'], ['\u0406', 'i'], ['\u0457', 'i'], ['\u0407', 'i'], ['\u04CF', 'i'], ['\u04C0', 'i'], ['\u0131', 'i'],
  ['\u0458', 'j'], ['\u0408', 'j'],
  ['\u043A', 'k'], ['\u041A', 'k'],
  ['\u043C', 'm'], ['\u041C', 'm'],
  ['\u043E', 'o'], ['\u041E', 'o'], ['\u04E9', 'o'], ['\u04E8', 'o'],
  ['\u0440', 'p'], ['\u0420', 'p'],
  ['\u051B', 'q'], ['\u051A', 'q'],
  ['\u0433', 'r'],
  ['\u0578', 'n'],
  ['\u0455', 's'], ['\u0405', 's'],
  ['\u0442', 't'], ['\u0422', 't'],
  ['\u0443', 'y'], ['\u0423', 'y'], ['\u04AF', 'y'], ['\u04AE', 'y'],
  ['\u0475', 'v'], ['\u0474', 'v'],
  ['\u051D', 'w'], ['\u051C', 'w'],
  ['\u0445', 'x'], ['\u0425', 'x'],
  // Greek lookalikes
  ['\u03B1', 'a'], ['\u0391', 'a'],
  ['\u03B2', 'b'], ['\u0392', 'b'],
  ['\u03B5', 'e'], ['\u0395', 'e'],
  ['\u03B6', 'z'], ['\u0396', 'z'],
  ['\u0397', 'h'], ['\u03B7', 'n'],
  ['\u03B9', 'i'], ['\u0399', 'i'],
  ['\u03BA', 'k'], ['\u039A', 'k'],
  ['\u039C', 'm'],
  ['\u039D', 'n'], ['\u03BD', 'v'],
  ['\u03BF', 'o'], ['\u039F', 'o'],
  ['\u03C1', 'p'], ['\u03A1', 'p'],
  ['\u03F2', 'c'], ['\u03F9', 'c'],
  ['\u03C4', 't'], ['\u03A4', 't'],
  ['\u03C5', 'y'], ['\u03A5', 'y'],
  ['\u03C7', 'x'], ['\u03A7', 'x'],
  // Armenian & Latin small-cap / IPA lookalikes (parity with seasonSnapshot)
  ['\u017F', 's'], ['\u0251', 'a'], ['\u0269', 'i'], ['\u028B', 'v'],
  ['\u0570', 'h'], ['\u057D', 'u'], ['\u0585', 'o'],
  ['\u1D04', 'c'], ['\u1D07', 'e'], ['\u1D0F', 'o'],
  ['\u1D18', 'p'], ['\u1D1B', 't'], ['\u1D20', 'v'],
]);

const MAINNET_TEXT_PATTERNS: readonly RegExp[] = [
  /\bmainnet\b/i,
  /\bmainnet\s+beta\b/i,
  /\bsolana\s+mainnet\b/i,
];

const MAINNET_COMPACT_PATTERNS: readonly RegExp[] = [/mainnet/i];

const FINANCIAL_SPACED_PATTERNS: readonly RegExp[] = [
  /\b(apy|apr|roi|ico|ido|ieo)\b/i,
  /\ba\s+p\s+y\b/i,
  /\ba\s+p\s+r\b/i,
  /\br\s+o\s+i\b/i,
  /\b(yield|yields|yielding|dividend|dividends|profit|profits|profitable|profiteering)\b/i,
  /\b(investment|investments|investor|investors|invest|investing)\b/i,
  /\b(presale|crowdsale|payout|payouts|cashout|shareholder|shareholders|monetize|monetization)\b/i,
  /\b(guaranteed\s+(return|returns|profit|profits|gain|gains|income|yield))\b/i,
  /\b(financial\s+(return|returns|gain|gains|yield|security|securities))\b/i,
  /\b(investment\s+(return|returns|opportunity|vehicle|security|securities))\b/i,
  /\b(return\s+on\s+investment|(annual|monthly|expected|high)\s+returns?)\b/i,
  /\b(token\s+(sale|sales|presale|pre\s+sale)|coin\s+sale|pre\s+sale)\b/i,
  /\b(passive\s+income|earn\s+income|real\s+money|make\s+money|earn\s+money|cash\s+out|monetary\s+rewards?)\b/i,
  /\b((revenue|rev|profit)\s+shar(e|ing))\b/i,
  /\b(staking\s+(yield|rewards?)|yield\s+farm(ing)?|liquidity\s+(pool|mining))\b/i,
  /\b(price\s+appreciation|buy\s+tokens?|sell\s+tokens?|trade\s+tokens?)\b/i,
];

const FINANCIAL_COMPACT_PATTERNS: readonly RegExp[] = [
  /guaranteedreturn/i,
  /guaranteedprofit/i,
  /financialreturn/i,
  /investmentreturn/i,
  /returnoninvestment/i,
  /passiveincome/i,
  /tokensale/i,
  /tokenpresale/i,
  /revenueshar/i,
  /profitshar/i,
  /stakingyield/i,
  /yieldfarm/i,
  /dividend/i,
  /investment/i,
];

function compareCanonicalStrings(a: string, b: string): number {
  if (a < b) return -1;
  if (a > b) return 1;
  return 0;
}

function foldPolicyText(raw: string): { folded: string; spaced: string; compact: string } {
  const withoutInvisible = raw.replace(INVISIBLE_FORMAT_REPLACE_RE, '');
  const nfkc = withoutInvisible.normalize('NFKC');
  const strippedMarks = nfkc.normalize('NFD').replace(/\p{M}/gu, '');
  let mapped = '';
  for (const ch of strippedMarks) {
    mapped += HOMOGLYPH_MAP.get(ch) ?? ch;
  }
  const folded = mapped.toLowerCase();
  const spaced = folded.replace(/[^a-z0-9]+/g, ' ').trim();
  const compact = folded.replace(/[^a-z0-9]+/g, '');
  return { folded, spaced, compact };
}

function assertSafeRecord(value: unknown, field: string): Record<string, unknown> {
  if (value === null || typeof value !== 'object' || Array.isArray(value)) {
    throw new QuestDagError('INVALID_INPUT', `${field} must be a plain object.`, field);
  }
  const proto = Object.getPrototypeOf(value);
  if (proto !== Object.prototype && proto !== null) {
    throw new QuestDagError(
      'PROTOTYPE_POLLUTION_REJECTED',
      `${field} has an unsafe or mutated object prototype.`,
      field,
    );
  }
  if (Object.getOwnPropertySymbols(value).length > 0) {
    throw new QuestDagError(
      'INVALID_INPUT',
      `${field} must not contain Symbol keys.`,
      field,
    );
  }
  for (const key of Object.getOwnPropertyNames(value)) {
    const desc = Object.getOwnPropertyDescriptor(value, key);
    if (desc && (typeof desc.get === 'function' || typeof desc.set === 'function')) {
      throw new QuestDagError(
        'PROTOTYPE_POLLUTION_REJECTED',
        `${field} contains disallowed accessor/getter property "${key}" (TOCTOU protection).`,
        field,
        { key },
      );
    }
    const foldedKey = foldPolicyText(key).folded.trim();
    if (FORBIDDEN_PROTO_KEYS.has(key.toLowerCase()) || FORBIDDEN_PROTO_KEYS.has(foldedKey)) {
      throw new QuestDagError(
        'PROTOTYPE_POLLUTION_REJECTED',
        `${field} contains forbidden prototype-pollution key "${key}".`,
        field,
        { key },
      );
    }
  }
  return value as Record<string, unknown>;
}

function assertNotPrototypePollutionToken(value: string, field: string): void {
  const rawLower = value.trim().toLowerCase();
  const folded = foldPolicyText(value).folded.trim();
  if (FORBIDDEN_PROTO_KEYS.has(rawLower) || FORBIDDEN_PROTO_KEYS.has(folded)) {
    throw new QuestDagError(
      'PROTOTYPE_POLLUTION_REJECTED',
      `${field} rejects prototype-pollution identifier "${value}".`,
      field,
      { value },
    );
  }
}

export function assertQuestPolicyTextSafe(value: unknown, field: string, maxLength: number): string {
  if (typeof value !== 'string') {
    throw new QuestDagError('INVALID_INPUT', `${field} must be a string.`, field);
  }
  const trimmed = value.trim();
  if (trimmed.length === 0 || trimmed.length > maxLength) {
    throw new QuestDagError(
      'INVALID_INPUT',
      `${field} must be a non-empty string up to ${maxLength} characters.`,
      field,
    );
  }
  assertNotPrototypePollutionToken(trimmed, field);

  const { spaced, compact } = foldPolicyText(trimmed);

  if (
    MAINNET_TEXT_PATTERNS.some((rx) => rx.test(spaced)) ||
    MAINNET_COMPACT_PATTERNS.some((rx) => rx.test(compact))
  ) {
    throw new QuestDagError(
      'DEVNET_GUARDRAIL_VIOLATION',
      `${field} references disallowed Solana mainnet language. GoalChain quests are strictly Devnet/Localnet only.`,
      field,
    );
  }

  if (
    FINANCIAL_SPACED_PATTERNS.some((rx) => rx.test(spaced)) ||
    FINANCIAL_COMPACT_PATTERNS.some((rx) => rx.test(compact))
  ) {
    throw new QuestDagError(
      'FINANCIAL_LANGUAGE_VIOLATION',
      `${field} contains prohibited investment or financial-return language.`,
      field,
    );
  }

  if (CONTROL_CHAR_RE.test(trimmed)) {
    throw new QuestDagError('INVALID_INPUT', `${field} must not contain control characters.`, field);
  }
  if (INVISIBLE_FORMAT_TEST_RE.test(trimmed)) {
    throw new QuestDagError(
      'INVALID_INPUT',
      `${field} must not contain invisible Unicode format characters.`,
      field,
    );
  }

  return trimmed;
}

function validateIdentifier(value: unknown, field: string): string {
  if (typeof value !== 'string') {
    throw new QuestDagError('INVALID_INPUT', `${field} must be a string identifier.`, field);
  }
  assertNotPrototypePollutionToken(value, field);
  assertQuestPolicyTextSafe(value, field, 128);
  if (value !== value.trim() || !IDENTIFIER_RE.test(value)) {
    throw new QuestDagError(
      'INVALID_INPUT',
      `${field} must match canonical identifier format (ASCII alphanumeric, . _ : -, 1-128 chars).`,
      field,
    );
  }
  return value;
}

export function assertDevnetQuestCluster(rawCluster: unknown, field: string = 'cluster'): SandboxCluster {
  if (typeof rawCluster !== 'string' || rawCluster.trim().length === 0) {
    throw new QuestDagError(
      'DEVNET_GUARDRAIL_VIOLATION',
      `${field} must be explicitly set to "devnet" or "localnet".`,
      field,
    );
  }
  const trimmed = rawCluster.trim();
  const { spaced, compact } = foldPolicyText(trimmed);
  if (
    MAINNET_TEXT_PATTERNS.some((rx) => rx.test(spaced)) ||
    MAINNET_COMPACT_PATTERNS.some((rx) => rx.test(compact))
  ) {
    throw new QuestDagError(
      'DEVNET_GUARDRAIL_VIOLATION',
      `Blocked disallowed mainnet cluster "${rawCluster}". GoalChain quests are strictly Devnet/Localnet only.`,
      field,
    );
  }
  if (INVISIBLE_FORMAT_TEST_RE.test(rawCluster) || CONTROL_CHAR_RE.test(rawCluster) || /[^\x20-\x7E]/.test(trimmed)) {
    throw new QuestDagError(
      'DEVNET_GUARDRAIL_VIOLATION',
      `${field} contains disallowed non-ASCII, control, or invisible Unicode characters.`,
      field,
    );
  }
  try {
    return assertDevnetCluster(trimmed);
  } catch (err) {
    throw new QuestDagError(
      'DEVNET_GUARDRAIL_VIOLATION',
      err instanceof Error ? err.message : `Blocked disallowed cluster "${rawCluster}".`,
      field,
    );
  }
}

export function parseQuestU64(value: unknown, field: string): bigint {
  let parsed: bigint;
  if (typeof value === 'bigint') {
    parsed = value;
  } else if (typeof value === 'number') {
    if (!Number.isFinite(value) || !Number.isInteger(value) || !Number.isSafeInteger(value)) {
      throw new QuestDagError(
        'NUMERIC_BOUNDS_VIOLATION',
        `${field} must be a finite safe integer (use bigint or decimal string for values > 2^53 - 1).`,
        field,
      );
    }
    parsed = BigInt(value);
  } else if (typeof value === 'string') {
    if (!DECIMAL_UINT_RE.test(value)) {
      throw new QuestDagError(
        'NUMERIC_BOUNDS_VIOLATION',
        `${field} must be a canonical non-negative base-10 integer string.`,
        field,
      );
    }
    parsed = BigInt(value);
  } else {
    throw new QuestDagError(
      'NUMERIC_BOUNDS_VIOLATION',
      `${field} must be a non-negative u64 bigint, safe integer, or decimal string.`,
      field,
    );
  }

  if (parsed < 0n || parsed > QUEST_DAG_MAX_U64) {
    throw new QuestDagError(
      'NUMERIC_BOUNDS_VIOLATION',
      `${field} out of u64 bounds (expected 0 <= v <= ${QUEST_DAG_MAX_U64.toString()}).`,
      field,
    );
  }
  return parsed;
}

function addU64Checked(a: bigint, b: bigint, field: string): bigint {
  const sum = a + b;
  if (sum > QUEST_DAG_MAX_U64) {
    throw new QuestDagError(
      'NUMERIC_BOUNDS_VIOLATION',
      `${field} exceeds u64 maximum (${QUEST_DAG_MAX_U64.toString()}).`,
      field,
    );
  }
  return sum;
}

function canonicalJsonStringify(value: unknown): string {
  if (value === null || typeof value === 'boolean' || typeof value === 'number' || typeof value === 'string') {
    return JSON.stringify(value);
  }
  if (typeof value === 'bigint') {
    return JSON.stringify(value.toString());
  }
  if (Array.isArray(value)) {
    return `[${value.map((item) => canonicalJsonStringify(item)).join(',')}]`;
  }
  const rec = value as Record<string, unknown>;
  const keys = Object.keys(rec).sort(compareCanonicalStrings);
  const entries = keys
    .filter((k) => rec[k] !== undefined)
    .map((k) => `${JSON.stringify(k)}:${canonicalJsonStringify(rec[k])}`);
  return `{${entries.join(',')}}`;
}

function sha256Hex(domainTag: string, payload: unknown): string {
  return getNodeCrypto()
    .createHash('sha256')
    .update(`${domainTag}\n${canonicalJsonStringify(payload)}`, 'utf8')
    .digest('hex');
}

class StringMinHeap {
  private readonly items: string[] = [];

  get size(): number {
    return this.items.length;
  }

  push(value: string): void {
    this.items.push(value);
    let idx = this.items.length - 1;
    while (idx > 0) {
      const parent = (idx - 1) >> 1;
      if (compareCanonicalStrings(this.items[idx], this.items[parent]) >= 0) break;
      [this.items[idx], this.items[parent]] = [this.items[parent], this.items[idx]];
      idx = parent;
    }
  }

  pop(): string {
    const top = this.items[0];
    const last = this.items.pop()!;
    if (this.items.length > 0) {
      this.items[0] = last;
      let idx = 0;
      const len = this.items.length;
      while (true) {
        const left = (idx << 1) + 1;
        const right = left + 1;
        let smallest = idx;
        if (left < len && compareCanonicalStrings(this.items[left], this.items[smallest]) < 0) {
          smallest = left;
        }
        if (right < len && compareCanonicalStrings(this.items[right], this.items[smallest]) < 0) {
          smallest = right;
        }
        if (smallest === idx) break;
        [this.items[idx], this.items[smallest]] = [this.items[smallest], this.items[idx]];
        idx = smallest;
      }
    }
    return top;
  }
}

function isValidatedQuestDag(value: unknown): value is ValidatedQuestDag {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false;
  const candidate = value as Record<string, unknown>;
  return (
    typeof candidate.dagDigestSha256 === 'string' &&
    Array.isArray(candidate.orderedQuests) &&
    candidate.questsById instanceof Map
  );
}

function computeCanonicalDagDigestFromParts(parts: {
  schemaVersion: string;
  dagId: string;
  cluster: SandboxCluster;
  title?: string;
  description?: string;
  topologicalOrder: readonly string[];
  questsById: ReadonlyMap<string, ValidatedQuestNode>;
}): string {
  const canonicalQuests = parts.topologicalOrder.map((id) => {
    const q = parts.questsById.get(id)!;
    return {
      id: q.id,
      title: q.title,
      description: q.description,
      milestoneTier: q.milestoneTier,
      points: q.points.toString(),
      prerequisites: [...q.prerequisites],
    };
  });
  return sha256Hex('goalchain:quest-dag:v1', {
    schemaVersion: parts.schemaVersion,
    dagId: parts.dagId,
    cluster: parts.cluster,
    title: parts.title ?? null,
    description: parts.description ?? null,
    topologicalOrder: [...parts.topologicalOrder],
    quests: canonicalQuests,
  });
}

/**
 * Validates a GoalChain Devnet quest DAG, checks for cycles and dangling prerequisites,
 * computes a deterministic Kahn topological ordering (lexicographic tie-breaking), and
 * computes the canonical SHA-256 DAG digest.
 */
export function validateQuestDag(input: QuestDagInput): ValidatedQuestDag {
  const rec = assertSafeRecord(input, 'dag');

  if (rec.schemaVersion !== undefined && rec.schemaVersion !== QUEST_DAG_SCHEMA_VERSION) {
    throw new QuestDagError(
      'SCHEMA_VERSION_MISMATCH',
      `Unsupported quest DAG schemaVersion "${String(rec.schemaVersion)}". Expected "${QUEST_DAG_SCHEMA_VERSION}".`,
      'schemaVersion',
    );
  }

  const dagId = validateIdentifier(rec.dagId, 'dagId');
  const cluster = assertDevnetQuestCluster(rec.cluster, 'cluster');

  let rpcUrl: string | undefined;
  if (rec.rpcUrl !== undefined) {
    try {
      rpcUrl = validateDevnetRpcUrl(rec.rpcUrl as string);
    } catch (err) {
      throw new QuestDagError(
        'DEVNET_GUARDRAIL_VIOLATION',
        err instanceof Error ? err.message : 'Invalid devnet rpcUrl.',
        'rpcUrl',
      );
    }
  }

  let genesisHash: string | undefined;
  if (rec.genesisHash !== undefined) {
    try {
      assertSandboxGenesisHash(rec.genesisHash, rpcUrl);
      genesisHash = (rec.genesisHash as string).trim();
    } catch (err) {
      throw new QuestDagError(
        'DEVNET_GUARDRAIL_VIOLATION',
        err instanceof Error ? err.message : 'Invalid devnet genesisHash.',
        'genesisHash',
      );
    }
  }

  const title = rec.title !== undefined ? assertQuestPolicyTextSafe(rec.title, 'title', 200) : undefined;
  const description =
    rec.description !== undefined
      ? assertQuestPolicyTextSafe(rec.description, 'description', 2000)
      : undefined;

  if (!Array.isArray(rec.quests) || rec.quests.length === 0) {
    throw new QuestDagError('INVALID_INPUT', 'quests must be a non-empty array.', 'quests');
  }
  if (rec.quests.length > MAX_QUESTS_PER_DAG) {
    throw new QuestDagError(
      'INVALID_INPUT',
      `quests exceeds maximum supported size (${MAX_QUESTS_PER_DAG}).`,
      'quests',
    );
  }

  const questsById = new Map<string, ValidatedQuestNode>();
  const tierSet = new Set<string>();
  let totalPossiblePoints = 0n;

  for (let i = 0; i < rec.quests.length; i++) {
    const qField = `quests[${i}]`;
    const qRec = assertSafeRecord(rec.quests[i], qField);
    const id = validateIdentifier(qRec.id, `${qField}.id`);
    if (questsById.has(id)) {
      throw new QuestDagError('DUPLICATE_QUEST_ID', `Duplicate quest id "${id}".`, `${qField}.id`, { id });
    }
    const qTitle = assertQuestPolicyTextSafe(qRec.title, `${qField}.title`, 200);
    const qDesc = assertQuestPolicyTextSafe(qRec.description, `${qField}.description`, 2000);
    const milestoneTier = assertQuestPolicyTextSafe(qRec.milestoneTier, `${qField}.milestoneTier`, 64);
    const points = parseQuestU64(qRec.points, `${qField}.points`);
    totalPossiblePoints = addU64Checked(totalPossiblePoints, points, 'totalPossiblePoints');

    if (!Array.isArray(qRec.prerequisites)) {
      throw new QuestDagError(
        'INVALID_INPUT',
        `${qField}.prerequisites must be an array of quest IDs.`,
        `${qField}.prerequisites`,
      );
    }

    const prereqSeen = new Set<string>();
    const validatedPrereqs: string[] = [];
    for (let j = 0; j < qRec.prerequisites.length; j++) {
      const prereqId = validateIdentifier(qRec.prerequisites[j], `${qField}.prerequisites[${j}]`);
      if (prereqId === id) {
        throw new QuestDagError(
          'CYCLE_DETECTED',
          `Quest "${id}" cannot depend on itself (self-loop cycle).`,
          `${qField}.prerequisites[${j}]`,
          { cycleParticipantIds: [id] },
        );
      }
      if (prereqSeen.has(prereqId)) {
        throw new QuestDagError(
          'INVALID_INPUT',
          `Quest "${id}" lists duplicate prerequisite "${prereqId}".`,
          `${qField}.prerequisites[${j}]`,
        );
      }
      prereqSeen.add(prereqId);
      validatedPrereqs.push(prereqId);
    }
    validatedPrereqs.sort(compareCanonicalStrings);

    const validatedNode: ValidatedQuestNode = Object.freeze({
      id,
      title: qTitle,
      description: qDesc,
      milestoneTier,
      points,
      prerequisites: Object.freeze(validatedPrereqs),
    });
    questsById.set(id, validatedNode);
    tierSet.add(milestoneTier);
  }

  // Verify all prerequisites exist and build Kahn's in-degree + adjacency maps
  const inDegree = new Map<string, number>();
  const dependents = new Map<string, string[]>();
  for (const id of questsById.keys()) {
    inDegree.set(id, 0);
    dependents.set(id, []);
  }

  for (const node of questsById.values()) {
    for (const prereqId of node.prerequisites) {
      if (!questsById.has(prereqId)) {
        throw new QuestDagError(
          'DANGLING_PREREQUISITE',
          `Quest "${node.id}" references unknown prerequisite "${prereqId}".`,
          'prerequisites',
          { questId: node.id, missingPrerequisiteId: prereqId },
        );
      }
      dependents.get(prereqId)!.push(node.id);
      inDegree.set(node.id, (inDegree.get(node.id) ?? 0) + 1);
    }
  }

  // Deterministic Kahn's topological sort with lexicographic tie-breaking
  const readyHeap = new StringMinHeap();
  for (const [id, deg] of inDegree.entries()) {
    if (deg === 0) readyHeap.push(id);
  }

  const topologicalOrder: string[] = [];
  while (readyHeap.size > 0) {
    const current = readyHeap.pop();
    topologicalOrder.push(current);
    const nextNodes = dependents.get(current)!;
    for (const depId of nextNodes) {
      const nextDeg = (inDegree.get(depId) ?? 0) - 1;
      inDegree.set(depId, nextDeg);
      if (nextDeg === 0) {
        readyHeap.push(depId);
      }
    }
  }

  if (topologicalOrder.length !== questsById.size) {
    const cycleParticipantIds = Array.from(inDegree.entries())
      .filter(([, deg]) => deg > 0)
      .map(([id]) => id)
      .sort(compareCanonicalStrings);
    throw new QuestDagError(
      'CYCLE_DETECTED',
      `Quest DAG contains a dependency cycle involving: ${cycleParticipantIds.join(', ')}.`,
      'quests',
      { cycleParticipantIds },
    );
  }

  const orderedQuests = Object.freeze(topologicalOrder.map((id) => questsById.get(id)!));
  const milestoneTiers = Object.freeze(Array.from(tierSet).sort(compareCanonicalStrings));
  const dagDigestSha256 = computeCanonicalDagDigestFromParts({
    schemaVersion: QUEST_DAG_SCHEMA_VERSION,
    dagId,
    cluster,
    title,
    description,
    topologicalOrder,
    questsById,
  });

  return Object.freeze({
    schemaVersion: QUEST_DAG_SCHEMA_VERSION,
    dagId,
    cluster,
    rpcUrl,
    genesisHash,
    title,
    description,
    topologicalOrder: Object.freeze(topologicalOrder),
    orderedQuests,
    questsById,
    milestoneTiers,
    totalPossiblePoints,
    dagDigestSha256,
  });
}

function revalidateDagInputOrValidated(dag: ValidatedQuestDag | QuestDagInput): ValidatedQuestDag {
  if (isValidatedQuestDag(dag)) {
    const rec = assertSafeRecord(dag, 'dag');
    const revalidated = validateQuestDag({
      schemaVersion: rec.schemaVersion as string | undefined,
      dagId: dag.dagId,
      cluster: dag.cluster,
      rpcUrl: dag.rpcUrl,
      genesisHash: dag.genesisHash,
      title: dag.title,
      description: dag.description,
      quests: dag.orderedQuests,
    });
    const orderMatches =
      Array.isArray(dag.topologicalOrder) &&
      dag.topologicalOrder.length === revalidated.topologicalOrder.length &&
      dag.topologicalOrder.every((id, idx) => id === revalidated.topologicalOrder[idx]);
    if (
      !orderMatches ||
      !SHA256_HEX_RE.test(dag.dagDigestSha256) ||
      !constantTimeHexEqual(dag.dagDigestSha256, revalidated.dagDigestSha256)
    ) {
      throw new QuestDagError(
        'INVALID_INPUT',
        'ValidatedQuestDag integrity mismatch; DAG may have been mutated after validation.',
        'dag.dagDigestSha256',
      );
    }
    return revalidated;
  }
  return validateQuestDag(dag);
}

/**
 * Computes the canonical order-independent SHA-256 digest of a validated Devnet quest DAG.
 */
export function computeQuestDagDigest(dag: ValidatedQuestDag | QuestDagInput): string {
  return revalidateDagInputOrValidated(dag).dagDigestSha256;
}

/**
 * Computes the deterministic SHA-256 proof digest for a player's quest unlock claim,
 * bound to the validated Devnet cluster, DAG ID, and DAG digest.
 */
export function computeUnlockClaimDigest(input: UnlockClaimDigestInput): string {
  const rec = assertSafeRecord(input, 'claim');
  const cluster = assertDevnetQuestCluster(rec.cluster, 'cluster');
  const dagId = validateIdentifier(rec.dagId, 'dagId');
  if (typeof rec.dagDigestSha256 !== 'string' || !SHA256_HEX_RE.test(rec.dagDigestSha256)) {
    throw new QuestDagError(
      'INVALID_INPUT',
      'dagDigestSha256 must be a 64-character lowercase hex SHA-256 digest.',
      'dagDigestSha256',
    );
  }
  const playerId = validateIdentifier(rec.playerId, 'playerId');
  const questId = validateIdentifier(rec.questId, 'questId');
  const nonce = validateIdentifier(rec.nonce, 'nonce');
  const points = parseQuestU64(rec.points, 'points');
  const unlockedAtMs = parseQuestU64(rec.unlockedAtMs, 'unlockedAtMs');
  const slot = parseQuestU64(rec.slot, 'slot');

  return sha256Hex('goalchain:quest-unlock-claim:v1', {
    cluster,
    dagDigestSha256: rec.dagDigestSha256,
    dagId,
    nonce,
    playerId,
    points: points.toString(),
    questId,
    slot: slot.toString(),
    unlockedAtMs: unlockedAtMs.toString(),
  });
}

/**
 * Verifies a player's sequential quest unlock receipts against a validated Devnet quest DAG:
 * - Enforces prerequisite unlock ordering and monotonic slot/timestamp causality.
 * - Verifies deterministic SHA-256 claim digests in constant time.
 * - Deduplicates exact duplicate replays idempotently while failing closed on conflicting replays.
 * - Emits a canonical, deterministic player milestone summary and state root SHA-256.
 */
export function verifyQuestUnlocks(input: VerifyQuestUnlocksInput): QuestUnlockVerificationResult {
  const rec = assertSafeRecord(input, 'verifyQuestUnlocks');
  const dag = revalidateDagInputOrValidated(rec.dag as ValidatedQuestDag | QuestDagInput);
  const playerId = validateIdentifier(rec.playerId, 'playerId');

  if (!Array.isArray(rec.claims)) {
    throw new QuestDagError('INVALID_INPUT', 'claims must be an array.', 'claims');
  }
  if (rec.claims.length > MAX_CLAIMS_PER_VERIFICATION) {
    throw new QuestDagError(
      'INVALID_INPUT',
      `claims exceeds maximum supported length (${MAX_CLAIMS_PER_VERIFICATION}).`,
      'claims',
    );
  }

  const unlockedClaims = new Map<string, ValidatedQuestUnlockClaim>();
  const nonceToQuest = new Map<string, string>();
  const duplicateReplays: DuplicateReplayRecord[] = [];
  let totalPoints = 0n;

  for (let i = 0; i < rec.claims.length; i++) {
    const cField = `claims[${i}]`;
    const cRec = assertSafeRecord(rec.claims[i], cField);
    const questId = validateIdentifier(cRec.questId, `${cField}.questId`);
    const claimPlayerId = validateIdentifier(cRec.playerId, `${cField}.playerId`);
    if (claimPlayerId !== playerId) {
      throw new QuestDagError(
        'INVALID_INPUT',
        `Claim playerId "${claimPlayerId}" does not match expected playerId "${playerId}".`,
        `${cField}.playerId`,
      );
    }

    const quest = dag.questsById.get(questId);
    if (!quest) {
      throw new QuestDagError(
        'UNKNOWN_QUEST_ID',
        `Unlock claim references unknown quest "${questId}".`,
        `${cField}.questId`,
        { questId },
      );
    }

    const nonce = validateIdentifier(cRec.nonce, `${cField}.nonce`);
    const points = parseQuestU64(cRec.points, `${cField}.points`);
    const unlockedAtMs = parseQuestU64(cRec.unlockedAtMs, `${cField}.unlockedAtMs`);
    const slot = parseQuestU64(cRec.slot, `${cField}.slot`);

    if (typeof cRec.claimDigestSha256 !== 'string' || !SHA256_HEX_RE.test(cRec.claimDigestSha256)) {
      throw new QuestDagError(
        'INVALID_CLAIM_DIGEST',
        `${cField}.claimDigestSha256 must be a 64-character lowercase hex SHA-256 digest.`,
        `${cField}.claimDigestSha256`,
      );
    }
    const claimDigestSha256 = cRec.claimDigestSha256;

    // Idempotent duplicate replay vs conflicting replay check
    const existing = unlockedClaims.get(questId);
    if (existing) {
      const isExactDuplicate =
        existing.nonce === nonce &&
        existing.points === points &&
        existing.unlockedAtMs === unlockedAtMs &&
        existing.slot === slot &&
        constantTimeHexEqual(existing.claimDigestSha256, claimDigestSha256);
      if (isExactDuplicate) {
        duplicateReplays.push(
          Object.freeze({
            questId,
            nonce,
            claimDigestSha256,
            claimIndex: i,
          }),
        );
        continue;
      }
      throw new QuestDagError(
        'CONFLICTING_UNLOCK_REPLAY',
        `Conflicting replay detected for already-unlocked quest "${questId}".`,
        cField,
        { questId, existingNonce: existing.nonce, conflictingNonce: nonce },
      );
    }

    // Reject cross-quest nonce reuse
    const priorNonceQuest = nonceToQuest.get(nonce);
    if (priorNonceQuest !== undefined && priorNonceQuest !== questId) {
      throw new QuestDagError(
        'CONFLICTING_UNLOCK_REPLAY',
        `Nonce "${nonce}" was already consumed by quest "${priorNonceQuest}" and cannot be reused for "${questId}".`,
        `${cField}.nonce`,
        { nonce, priorQuestId: priorNonceQuest, questId },
      );
    }

    // Enforce points match the validated DAG node
    if (points !== quest.points) {
      throw new QuestDagError(
        'POINTS_MISMATCH',
        `Claim points (${points.toString()}) do not match DAG quest "${questId}" points (${quest.points.toString()}).`,
        `${cField}.points`,
      );
    }

    // Enforce every prerequisite is already unlocked and causally ordered
    for (const prereqId of quest.prerequisites) {
      const prereqClaim = unlockedClaims.get(prereqId);
      if (!prereqClaim) {
        throw new QuestDagError(
          'MISSING_PREREQUISITE_UNLOCK',
          `Cannot unlock quest "${questId}" before prerequisite "${prereqId}" is unlocked.`,
          cField,
          { questId, missingPrerequisiteId: prereqId },
        );
      }
      if (slot < prereqClaim.slot || unlockedAtMs < prereqClaim.unlockedAtMs) {
        throw new QuestDagError(
          'UNLOCK_ORDER_VIOLATION',
          `Quest "${questId}" unlock (slot=${slot.toString()}, unlockedAtMs=${unlockedAtMs.toString()}) precedes prerequisite "${prereqId}" (slot=${prereqClaim.slot.toString()}, unlockedAtMs=${prereqClaim.unlockedAtMs.toString()}).`,
          cField,
          { questId, prerequisiteId: prereqId },
        );
      }
    }

    // Verify deterministic claim digest
    const expectedDigest = computeUnlockClaimDigest({
      cluster: dag.cluster,
      dagId: dag.dagId,
      dagDigestSha256: dag.dagDigestSha256,
      playerId,
      questId,
      nonce,
      points,
      unlockedAtMs,
      slot,
    });
    if (!constantTimeHexEqual(claimDigestSha256, expectedDigest)) {
      throw new QuestDagError(
        'INVALID_CLAIM_DIGEST',
        `Claim digest verification failed for quest "${questId}".`,
        `${cField}.claimDigestSha256`,
      );
    }

    const validatedClaim: ValidatedQuestUnlockClaim = Object.freeze({
      questId,
      playerId,
      nonce,
      points,
      unlockedAtMs,
      slot,
      claimDigestSha256,
    });
    unlockedClaims.set(questId, validatedClaim);
    nonceToQuest.set(nonce, questId);
    totalPoints = addU64Checked(totalPoints, points, 'totalPoints');
  }

  // Deterministic canonical ordering of unlocked quests & milestone computation
  const unlockedQuestIds = Object.freeze(
    dag.topologicalOrder.filter((id) => unlockedClaims.has(id)),
  );

  const tierTotalCount = new Map<string, number>();
  const tierUnlockedCount = new Map<string, number>();
  const tierTotalPoints = new Map<string, bigint>();
  const tierUnlockedPoints = new Map<string, bigint>();

  for (const tier of dag.milestoneTiers) {
    tierTotalCount.set(tier, 0);
    tierUnlockedCount.set(tier, 0);
    tierTotalPoints.set(tier, 0n);
    tierUnlockedPoints.set(tier, 0n);
  }

  for (const quest of dag.orderedQuests) {
    const tier = quest.milestoneTier;
    tierTotalCount.set(tier, (tierTotalCount.get(tier) ?? 0) + 1);
    tierTotalPoints.set(tier, (tierTotalPoints.get(tier) ?? 0n) + quest.points);
    if (unlockedClaims.has(quest.id)) {
      tierUnlockedCount.set(tier, (tierUnlockedCount.get(tier) ?? 0) + 1);
      tierUnlockedPoints.set(tier, (tierUnlockedPoints.get(tier) ?? 0n) + quest.points);
    }
  }

  const milestoneProgress: MilestoneTierSummary[] = [];
  const milestonesReached: string[] = [];
  for (const tier of dag.milestoneTiers) {
    const totalCount = tierTotalCount.get(tier) ?? 0;
    const unlockedCount = tierUnlockedCount.get(tier) ?? 0;
    const completed = totalCount > 0 && unlockedCount === totalCount;
    if (completed) {
      milestonesReached.push(tier);
    }
    milestoneProgress.push(
      Object.freeze({
        milestoneTier: tier,
        unlockedCount,
        totalCount,
        unlockedPoints: tierUnlockedPoints.get(tier) ?? 0n,
        totalPoints: tierTotalPoints.get(tier) ?? 0n,
        completed,
      }),
    );
  }

  const stateRootSha256 = sha256Hex('goalchain:quest-player-state:v1', {
    schemaVersion: dag.schemaVersion,
    cluster: dag.cluster,
    dagId: dag.dagId,
    dagDigestSha256: dag.dagDigestSha256,
    playerId,
    unlockedQuestIds: [...unlockedQuestIds],
    unlockedClaims: unlockedQuestIds.map((qid) => {
      const c = unlockedClaims.get(qid)!;
      return {
        questId: c.questId,
        nonce: c.nonce,
        points: c.points.toString(),
        unlockedAtMs: c.unlockedAtMs.toString(),
        slot: c.slot.toString(),
        claimDigestSha256: c.claimDigestSha256,
      };
    }),
    totalPoints: totalPoints.toString(),
    milestonesReached,
  });

  return Object.freeze({
    dagId: dag.dagId,
    cluster: dag.cluster,
    dagDigestSha256: dag.dagDigestSha256,
    playerId,
    unlockedQuestIds,
    totalPoints,
    milestonesReached: Object.freeze(milestonesReached),
    milestoneProgress: Object.freeze(milestoneProgress),
    duplicateReplays: Object.freeze(duplicateReplays),
    stateRootSha256,
  });
}
