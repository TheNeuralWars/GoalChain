/**
 * Proof-of-Matchday: Isomorphic Canonical Replay Transcript & SHA-256 Verifier
 * ----------------------------------------------------------------------------
 * Shared zero-dependency specification across @goalchain/sdk, goalchain_oracle,
 * goalchain_api, and goalchain_webapp.
 *
 * Canonical transcript format (v1):
 *   goalchain:proof-of-matchday:v1
 *   seed=<uint32>
 *   cfg=<matchDuration>:<tickRate>:<eventProbability>
 *   events=<count>
 *   <id>:<tick>:<type>:<team>:<playerId>
 *   ...
 *
 * Hashing works identically in Browser/WebWorker (WebCrypto SubtleCrypto)
 * and Node.js (WebCrypto or dynamic node:crypto fallback) with zero external deps.
 */

export const REPLAY_PROOF_VERSION = 1 as const;
export const REPLAY_PROOF_DOMAIN = 'goalchain:proof-of-matchday:v1' as const;
export const MAX_REPLAY_EVENTS = 100_000;
export const MAX_UINT32 = 0xffff_ffff;

/** Max chars of a malformed `expectedRoot` echoed back in diagnostics (prevents reflection amplification). */
export const MAX_REPORTED_ROOT_PREVIEW = 80;

const SHA256_HEX_RE = /^[0-9a-f]{64}$/i;
const CANONICAL_ESCAPE_RE = /[%:\r\n\0]/g;
/**
 * Unpaired UTF-16 surrogates are silently replaced by U+FFFD inside `TextEncoder`, so
 * `"p\uD800"` and `"p\uFFFD"` would hash to the same bytes (canonicalization collision).
 * Canonical string fields must therefore be well-formed Unicode.
 */
const LONE_SURROGATE_RE = /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/;

export interface ReplayConfigInput {
  matchDuration?: number;
  tickRate?: number;
  eventProbability?: number;
  commentaryInterval?: number;
  seed?: number;
}

export interface NormalizedReplayConfig {
  matchDuration: number;
  tickRate: number;
  eventProbability: number;
}

export interface ReplayEventInput {
  id: number;
  tick?: number;
  minute?: number;
  second?: number;
  type: string;
  team: 'home' | 'away' | string;
  playerId?: string | null;
}

export interface ReplayProofInput {
  seed: number;
  config?: ReplayConfigInput | null;
  events: readonly ReplayEventInput[];
}

export interface VerifyReplayProofInput extends ReplayProofInput {
  expectedRoot: string;
  /** Optional claimed final score; rejected with `score_mismatch` unless it equals the GOAL-derived score. */
  expectedScore?: ReplayScore | null;
}

export interface CanonicalTranscriptResult {
  version: typeof REPLAY_PROOF_VERSION;
  domain: typeof REPLAY_PROOF_DOMAIN;
  seed: number;
  config: NormalizedReplayConfig;
  eventCount: number;
  lines: string[];
  transcript: string;
  transcriptBytes: number;
}

export type ReplayVerificationReason =
  | 'verified'
  | 'root_mismatch'
  | 'score_mismatch'
  | 'invalid_expected_root'
  | 'invalid_input';

export interface ReplayScore {
  home: number;
  away: number;
}

export interface ReplayProofVerification {
  valid: boolean;
  reason: ReplayVerificationReason;
  computedRoot: string | null;
  expectedRoot: string | null;
  eventCount: number;
  transcriptBytes: number;
  /**
   * Score derived from the committed `GOAL` events. The SHA-256 root binds this score;
   * any out-of-band `score` field in a proof bundle is NOT bound and must be ignored
   * unless it matches `derivedScore` (see `expectedScore`).
   */
  derivedScore: ReplayScore | null;
  error?: string;
}

export interface ReplayProofCommitment {
  version: typeof REPLAY_PROOF_VERSION;
  domain: typeof REPLAY_PROOF_DOMAIN;
  algorithm: 'SHA-256';
  seed: number;
  config: NormalizedReplayConfig;
  eventCount: number;
  transcriptBytes: number;
  replayRoot: string;
  replayRootBytes: Uint8Array;
}

/**
 * Injective percent-encoding for canonical field delimiters (`%`, `:`, CR, LF, NUL).
 * Normal identifiers like `home_9` or `LIONEL_SATOSHI` pass through verbatim while
 * adversarial delimiter/newline injections cannot forge second-preimage collisions.
 */
function encodeCanonicalField(value: string): string {
  return value.replace(
    CANONICAL_ESCAPE_RE,
    (ch) => '%' + ch.charCodeAt(0).toString(16).toUpperCase().padStart(2, '0'),
  );
}

function normalizeFiniteNumber(value: number): number {
  return Object.is(value, -0) ? 0 : value;
}

/**
 * Validates a canonical string field: correct type, bounded length, and well-formed
 * UTF-16 (no unpaired surrogates that `TextEncoder` would collapse into U+FFFD).
 */
function assertCanonicalString(
  value: unknown,
  field: string,
  maxLength: number,
  allowEmpty: boolean,
): string {
  if (typeof value !== 'string' || value.length > maxLength || (!allowEmpty && value.length === 0)) {
    throw new RangeError(
      `Invalid ${field}: expected ${allowEmpty ? '' : 'non-empty '}string (<= ${maxLength} chars)`,
    );
  }
  if (LONE_SURROGATE_RE.test(value)) {
    throw new RangeError(`Invalid ${field}: contains unpaired UTF-16 surrogate (not well-formed Unicode)`);
  }
  return value;
}

function readOwn(obj: object, key: string): unknown {
  return Object.prototype.hasOwnProperty.call(obj, key)
    ? (obj as Record<string, unknown>)[key]
    : undefined;
}

function assertConfigObject(config: unknown): Record<string, unknown> {
  if (config !== undefined && config !== null && (typeof config !== 'object' || Array.isArray(config))) {
    throw new TypeError('Invalid replay config: expected plain object or undefined');
  }
  return (config ?? {}) as Record<string, unknown>;
}

/**
 * Validates and normalizes a uint32 deterministic RNG seed.
 */
export function normalizeReplaySeed(seed: unknown): number {
  if (
    typeof seed !== 'number' ||
    !Number.isInteger(seed) ||
    seed < 0 ||
    seed > MAX_UINT32
  ) {
    throw new RangeError(
      `Invalid replay seed: expected uint32 integer in [0, ${MAX_UINT32}]`,
    );
  }
  return seed >>> 0;
}

export const DEFAULT_REPLAY_CONFIG: Readonly<NormalizedReplayConfig> = Object.freeze({
  matchDuration: 45,
  tickRate: 1000,
  eventProbability: 30,
});

function strictConfigNumber(
  raw: Record<string, unknown>,
  key: keyof NormalizedReplayConfig,
  isValid: (v: number) => boolean,
  rule: string,
): number {
  const value = readOwn(raw, key);
  if (value === undefined) return DEFAULT_REPLAY_CONFIG[key];
  if (typeof value !== 'number' || !Number.isFinite(value) || !isValid(value)) {
    throw new RangeError(`Invalid replay config.${key}: expected finite number ${rule}`);
  }
  return normalizeFiniteNumber(value);
}

/**
 * STRICT canonical normalization of the simulation configuration fields that affect
 * match determinism (used by every transcript / verification path).
 *
 * - Absent fields take `DEFAULT_REPLAY_CONFIG` values (semantic equivalence by design).
 * - Present-but-invalid fields (NaN, ±Infinity, non-number, out of range) THROW instead of
 *   being silently defaulted/clamped, so `{ matchDuration: -5 }` can never alias a proof
 *   committed with `{ matchDuration: 45 }` (config aliasing / non-canonical acceptance).
 * - Only own properties are read (inherited / prototype-polluted keys are ignored).
 * - UI-only throttling (`commentaryInterval`) is excluded so presentation intervals never
 *   alter cryptographic matchday proofs.
 *
 * Engines that tolerate sloppy runtime config must first map it through
 * `resolveEffectiveReplayConfig()` and commit to that effective config.
 */
export function normalizeReplayConfig(
  config?: ReplayConfigInput | null,
): NormalizedReplayConfig {
  const raw = assertConfigObject(config);
  return {
    matchDuration: strictConfigNumber(raw, 'matchDuration', (v) => v > 0, '> 0'),
    tickRate: strictConfigNumber(raw, 'tickRate', (v) => v > 0, '> 0'),
    eventProbability: strictConfigNumber(
      raw,
      'eventProbability',
      (v) => v >= 0 && v <= 100,
      'in [0, 100]',
    ),
  };
}

/**
 * LENIENT mapping from a raw runtime `SimConfig` to the configuration the simulation
 * engine ACTUALLY executes with (mirrors `SimEngine.step()` fallbacks: invalid duration
 * -> 45, invalid tick rate -> 1000, probability clamped to [0, 100], NaN -> 30).
 * The result always passes strict `normalizeReplayConfig()`.
 */
export function resolveEffectiveReplayConfig(
  config?: ReplayConfigInput | null,
): NormalizedReplayConfig {
  const raw = assertConfigObject(config);
  const md = readOwn(raw, 'matchDuration');
  const tr = readOwn(raw, 'tickRate');
  const ep = readOwn(raw, 'eventProbability');
  return {
    matchDuration:
      typeof md === 'number' && Number.isFinite(md) && md > 0
        ? normalizeFiniteNumber(md)
        : DEFAULT_REPLAY_CONFIG.matchDuration,
    tickRate:
      typeof tr === 'number' && Number.isFinite(tr) && tr > 0
        ? normalizeFiniteNumber(tr)
        : DEFAULT_REPLAY_CONFIG.tickRate,
    eventProbability:
      typeof ep === 'number' && Number.isFinite(ep)
        ? normalizeFiniteNumber(Math.max(0, Math.min(100, ep)))
        : DEFAULT_REPLAY_CONFIG.eventProbability,
  };
}

/**
 * Derives the final score bound by a transcript (count of `GOAL` events per team).
 */
export function deriveReplayScore(events: readonly ReplayEventInput[]): ReplayScore {
  let home = 0;
  let away = 0;
  for (const e of events) {
    if (e && e.type === 'GOAL') {
      if (e.team === 'home') home++;
      else if (e.team === 'away') away++;
    }
  }
  return { home, away };
}

/**
 * Resolves the canonical integer tick for a match event:
 * - Uses explicit non-negative integer `tick` when supplied (and enforces parity if `minute`/`second` also exist).
 * - Otherwise derives exact match seconds `minute * 60 + second` with strict `0 <= second <= 59`.
 */
export function resolveCanonicalEventTick(event: ReplayEventInput): number {
  const hasTick = event.tick !== undefined;
  const hasMinute = event.minute !== undefined;
  const hasSecond = event.second !== undefined;

  let clockTick: number | null = null;
  if (hasMinute || hasSecond) {
    if (
      typeof event.minute !== 'number' ||
      !Number.isSafeInteger(event.minute) ||
      event.minute < 0
    ) {
      throw new RangeError('Invalid event.minute: expected non-negative safe integer');
    }
    if (
      typeof event.second !== 'number' ||
      !Number.isSafeInteger(event.second) ||
      event.second < 0 ||
      event.second > 59
    ) {
      throw new RangeError('Invalid event.second: expected integer in [0, 59]');
    }
    clockTick = event.minute * 60 + event.second;
  }

  if (hasTick) {
    if (
      typeof event.tick !== 'number' ||
      !Number.isSafeInteger(event.tick) ||
      event.tick < 0
    ) {
      throw new RangeError('Invalid event.tick: expected non-negative safe integer');
    }
    if (clockTick !== null && event.tick !== clockTick) {
      throw new RangeError(
        `Inconsistent event timing: tick (${event.tick}) !== minute*60+second (${clockTick})`,
      );
    }
    return event.tick;
  }

  if (clockTick === null) {
    throw new RangeError('Event must provide either `tick` or both `minute` and `second`');
  }
  return clockTick;
}

/**
 * Formats a single match event into the canonical `id:tick:type:team:playerId` record.
 */
export function formatCanonicalEventLine(rawEvent: ReplayEventInput): string {
  if (!rawEvent || typeof rawEvent !== 'object' || Array.isArray(rawEvent)) {
    throw new TypeError('Replay event must be an object');
  }
  // Single-read snapshot: every field is read exactly once, so accessor/Proxy inputs cannot
  // pass validation with one value and be serialized with another (TOCTOU line injection).
  const event: ReplayEventInput = {
    id: rawEvent.id,
    tick: rawEvent.tick,
    minute: rawEvent.minute,
    second: rawEvent.second,
    type: rawEvent.type,
    team: rawEvent.team,
    playerId: rawEvent.playerId,
  };
  if (
    typeof event.id !== 'number' ||
    !Number.isSafeInteger(event.id) ||
    event.id < 0
  ) {
    throw new RangeError('Invalid event.id: expected non-negative safe integer');
  }

  const tick = resolveCanonicalEventTick(event);

  const type = assertCanonicalString(event.type, 'event.type', 64, false);
  if (event.team !== 'home' && event.team !== 'away') {
    throw new RangeError('Invalid event.team: expected "home" or "away"');
  }

  // Canonical equivalence: `undefined`, `null`, and `''` all mean "no player" and encode as ''.
  let playerId = '';
  if (event.playerId !== undefined && event.playerId !== null) {
    playerId = encodeCanonicalField(
      assertCanonicalString(event.playerId, 'event.playerId', 128, true),
    );
  }

  return `${event.id}:${tick}:${encodeCanonicalField(type)}:${event.team}:${playerId}`;
}

/**
 * Builds the deterministic canonical Proof-of-Matchday transcript over
 * `{ seed, config, events }`.
 */
export function buildCanonicalEventTranscript(
  input: ReplayProofInput,
): CanonicalTranscriptResult {
  if (!input || typeof input !== 'object' || Array.isArray(input)) {
    throw new TypeError('Replay proof input must be an object');
  }
  const seed = normalizeReplaySeed(input.seed);
  const config = normalizeReplayConfig(input.config);
  if (!Array.isArray(input.events)) {
    throw new TypeError('Replay proof events must be an array');
  }
  if (input.events.length > MAX_REPLAY_EVENTS) {
    throw new RangeError(
      `Replay event count (${input.events.length}) exceeds MAX_REPLAY_EVENTS (${MAX_REPLAY_EVENTS})`,
    );
  }

  const lines: string[] = [];
  for (let i = 0; i < input.events.length; i++) {
    lines.push(formatCanonicalEventLine(input.events[i]));
  }
  const transcript = [
    REPLAY_PROOF_DOMAIN,
    `seed=${seed}`,
    `cfg=${config.matchDuration}:${config.tickRate}:${config.eventProbability}`,
    `events=${lines.length}`,
    ...lines,
  ].join('\n');

  const transcriptBytes = new TextEncoder().encode(transcript).byteLength;

  return {
    version: REPLAY_PROOF_VERSION,
    domain: REPLAY_PROOF_DOMAIN,
    seed,
    config,
    eventCount: lines.length,
    lines,
    transcript,
    transcriptBytes,
  };
}

function bytesToHex(bytes: Uint8Array): string {
  let out = '';
  for (let i = 0; i < bytes.length; i++) {
    out += bytes[i].toString(16).padStart(2, '0');
  }
  return out;
}

/**
 * Converts a validated 64-char SHA-256 hex digest into a 32-byte Uint8Array
 * suitable for Solana Devnet `[u8; 32]` account commitments.
 */
export function hexToBytes32(hex: string): Uint8Array {
  if (!isValidReplayRoot(hex)) {
    throw new RangeError('Expected 64-character hex SHA-256 digest');
  }
  const normalized = hex.toLowerCase();
  const out = new Uint8Array(32);
  for (let i = 0; i < 32; i++) {
    out[i] = parseInt(normalized.slice(i * 2, i * 2 + 2), 16);
  }
  return out;
}

/**
 * Checks whether a value is a well-formed 64-character SHA-256 hex string.
 */
export function isValidReplayRoot(value: unknown): value is string {
  return typeof value === 'string' && SHA256_HEX_RE.test(value);
}

/**
 * Constant-time comparison of two equal-length hex digests (browser & Node safe).
 */
export function constantTimeEqualHex(a: string, b: string): boolean {
  if (typeof a !== 'string' || typeof b !== 'string' || a.length !== b.length) {
    return false;
  }
  let diff = 0;
  for (let i = 0; i < a.length; i++) {
    diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  }
  return diff === 0;
}

/**
 * Isomorphic zero-dependency SHA-256 hex digest:
 * uses WebCrypto SubtleCrypto when available (Browser, WebWorker, Node 19+)
 * and falls back cleanly to `node:crypto` on Node environments without WebCrypto.
 */
export async function sha256Hex(input: string): Promise<string> {
  if (typeof input !== 'string') {
    throw new TypeError('sha256Hex input must be a string');
  }
  const bytes = new TextEncoder().encode(input);
  const subtle = globalThis.crypto?.subtle;
  if (subtle && typeof subtle.digest === 'function') {
    const digestBuffer = await subtle.digest('SHA-256', bytes);
    return bytesToHex(new Uint8Array(digestBuffer));
  }

  // Indirection avoids static bundler resolution errors for browser/WebWorker builds.
  const nodeCryptoSpec = 'node:' + 'crypto';
  const nodeCrypto = (await import(/* @vite-ignore */ nodeCryptoSpec)) as {
    createHash: (alg: string) => {
      update: (data: Uint8Array) => { digest: (enc: 'hex') => string };
    };
  };
  return nodeCrypto.createHash('sha256').update(bytes).digest('hex');
}

/**
 * Computes the canonical SHA-256 hex replay root for `{ seed, config, events }`.
 */
export async function computeReplayRoot(input: ReplayProofInput): Promise<string> {
  const { transcript } = buildCanonicalEventTranscript(input);
  return sha256Hex(transcript);
}

/**
 * Builds a complete replay proof commitment including 32-byte digest bytes.
 */
export async function createReplayProofCommitment(
  input: ReplayProofInput,
): Promise<ReplayProofCommitment> {
  const canonical = buildCanonicalEventTranscript(input);
  const replayRoot = await sha256Hex(canonical.transcript);
  return {
    version: REPLAY_PROOF_VERSION,
    domain: REPLAY_PROOF_DOMAIN,
    algorithm: 'SHA-256',
    seed: canonical.seed,
    config: canonical.config,
    eventCount: canonical.eventCount,
    transcriptBytes: canonical.transcriptBytes,
    replayRoot,
    replayRootBytes: hexToBytes32(replayRoot),
  };
}

function deriveScoreFromCanonicalLines(lines: readonly string[]): ReplayScore {
  let home = 0;
  let away = 0;
  for (const line of lines) {
    // Canonical line: <id>:<tick>:<type>:<team>:<playerId> — `type` is percent-encoded, so
    // fields [2] and [3] are always delimiter-free.
    const parts = line.split(':');
    if (parts[2] === 'GOAL') {
      if (parts[3] === 'home') home++;
      else if (parts[3] === 'away') away++;
    }
  }
  return { home, away };
}

function failedVerification(
  reason: Exclude<ReplayVerificationReason, 'verified'>,
  error: string,
  partial: Partial<ReplayProofVerification> = {},
): ReplayProofVerification {
  return {
    valid: false,
    reason,
    computedRoot: null,
    expectedRoot: null,
    eventCount: 0,
    transcriptBytes: 0,
    derivedScore: null,
    error,
    ...partial,
  };
}

function isScoreShape(value: unknown): value is ReplayScore {
  return (
    !!value &&
    typeof value === 'object' &&
    !Array.isArray(value) &&
    Number.isSafeInteger((value as ReplayScore).home) &&
    Number.isSafeInteger((value as ReplayScore).away) &&
    (value as ReplayScore).home >= 0 &&
    (value as ReplayScore).away >= 0
  );
}

/**
 * Verifies a Proof-of-Matchday claim `{ seed, config, events, expectedRoot, expectedScore? }`
 * using constant-time SHA-256 root comparison.
 *
 * Never throws (including on hostile getters / Proxies / non-object payloads); always
 * returns a structured diagnostic result. Malformed `expectedRoot` values are echoed back
 * truncated to `MAX_REPORTED_ROOT_PREVIEW` chars to avoid reflection amplification.
 */
export async function verifyReplayProof(
  input: VerifyReplayProofInput,
): Promise<ReplayProofVerification> {
  try {
    if (!input || typeof input !== 'object' || Array.isArray(input)) {
      return failedVerification('invalid_input', 'Verification payload must be an object');
    }

    const rawExpected: unknown = input.expectedRoot;
    const rawEvents: unknown = input.events;
    const reportedCount = Array.isArray(rawEvents) ? rawEvents.length : 0;

    if (!isValidReplayRoot(rawExpected)) {
      return failedVerification(
        'invalid_expected_root',
        'expectedRoot must be a 64-character hexadecimal SHA-256 digest',
        {
          expectedRoot:
            typeof rawExpected === 'string' ? rawExpected.slice(0, MAX_REPORTED_ROOT_PREVIEW) : null,
          eventCount: reportedCount,
        },
      );
    }

    const normalizedExpected = rawExpected.toLowerCase();
    const rawExpectedScore: unknown = input.expectedScore;
    if (rawExpectedScore !== undefined && rawExpectedScore !== null && !isScoreShape(rawExpectedScore)) {
      return failedVerification(
        'invalid_input',
        'expectedScore must be { home, away } with non-negative safe integers',
        { expectedRoot: normalizedExpected, eventCount: reportedCount },
      );
    }

    let canonical: CanonicalTranscriptResult;
    try {
      canonical = buildCanonicalEventTranscript({
        seed: input.seed,
        config: input.config,
        events: rawEvents as readonly ReplayEventInput[],
      });
    } catch (err) {
      return failedVerification(
        'invalid_input',
        err instanceof Error ? err.message : String(err),
        { expectedRoot: normalizedExpected, eventCount: reportedCount },
      );
    }

    const computedRoot = await sha256Hex(canonical.transcript);
    const rootMatch = constantTimeEqualHex(computedRoot, normalizedExpected);
    // Derive the score from the already-validated canonical lines (not a second read of
    // caller objects), so the reported score is exactly what the root commits to.
    const derivedScore = deriveScoreFromCanonicalLines(canonical.lines);
    const scoreMatch =
      !isScoreShape(rawExpectedScore) ||
      (rawExpectedScore.home === derivedScore.home && rawExpectedScore.away === derivedScore.away);

    const base = {
      computedRoot,
      expectedRoot: normalizedExpected,
      eventCount: canonical.eventCount,
      transcriptBytes: canonical.transcriptBytes,
      derivedScore,
    };
    if (!rootMatch) {
      return { valid: false, reason: 'root_mismatch', ...base };
    }
    if (!scoreMatch) {
      return {
        valid: false,
        reason: 'score_mismatch',
        ...base,
        error: `expectedScore does not match GOAL-derived score ${derivedScore.home}-${derivedScore.away}`,
      };
    }
    return { valid: true, reason: 'verified', ...base };
  } catch (err) {
    return failedVerification(
      'invalid_input',
      `Verification aborted: ${err instanceof Error ? err.message : String(err)}`,
    );
  }
}
