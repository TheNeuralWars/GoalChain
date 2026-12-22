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

const SHA256_HEX_RE = /^[0-9a-f]{64}$/i;
const CANONICAL_ESCAPE_RE = /[%:\r\n\0]/g;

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
  | 'invalid_expected_root'
  | 'invalid_input';

export interface ReplayProofVerification {
  valid: boolean;
  reason: ReplayVerificationReason;
  computedRoot: string | null;
  expectedRoot: string | null;
  eventCount: number;
  transcriptBytes: number;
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

/**
 * Normalizes simulation configuration fields that affect match determinism.
 * Excludes UI-only throttling (`commentaryInterval`) so presentation intervals
 * never alter cryptographic matchday proofs.
 */
export function normalizeReplayConfig(
  config?: ReplayConfigInput | null,
): NormalizedReplayConfig {
  if (config !== undefined && config !== null && (typeof config !== 'object' || Array.isArray(config))) {
    throw new TypeError('Invalid replay config: expected plain object or undefined');
  }
  const raw = config ?? {};
  const matchDuration =
    typeof raw.matchDuration === 'number' &&
    Number.isFinite(raw.matchDuration) &&
    raw.matchDuration > 0
      ? normalizeFiniteNumber(raw.matchDuration)
      : 45;

  const tickRate =
    typeof raw.tickRate === 'number' &&
    Number.isFinite(raw.tickRate) &&
    raw.tickRate > 0
      ? normalizeFiniteNumber(raw.tickRate)
      : 1000;

  const eventProbability =
    typeof raw.eventProbability === 'number' && Number.isFinite(raw.eventProbability)
      ? normalizeFiniteNumber(Math.max(0, Math.min(100, raw.eventProbability)))
      : 30;

  return { matchDuration, tickRate, eventProbability };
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
export function formatCanonicalEventLine(event: ReplayEventInput): string {
  if (!event || typeof event !== 'object' || Array.isArray(event)) {
    throw new TypeError('Replay event must be an object');
  }
  if (
    typeof event.id !== 'number' ||
    !Number.isSafeInteger(event.id) ||
    event.id < 0
  ) {
    throw new RangeError('Invalid event.id: expected non-negative safe integer');
  }

  const tick = resolveCanonicalEventTick(event);

  if (typeof event.type !== 'string' || event.type.length === 0 || event.type.length > 64) {
    throw new RangeError('Invalid event.type: expected non-empty string (<= 64 chars)');
  }
  if (event.team !== 'home' && event.team !== 'away') {
    throw new RangeError('Invalid event.team: expected "home" or "away"');
  }

  let playerId = '';
  if (event.playerId !== undefined && event.playerId !== null) {
    if (typeof event.playerId !== 'string' || event.playerId.length > 128) {
      throw new RangeError('Invalid event.playerId: expected string (<= 128 chars)');
    }
    playerId = encodeCanonicalField(event.playerId);
  }

  return `${event.id}:${tick}:${encodeCanonicalField(event.type)}:${event.team}:${playerId}`;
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

/**
 * Verifies a Proof-of-Matchday claim `{ seed, config, events, expectedRoot }`
 * using constant-time SHA-256 root comparison. Never throws on tampered/malformed
 * verification inputs; returns a structured diagnostic result.
 */
export async function verifyReplayProof(
  input: VerifyReplayProofInput,
): Promise<ReplayProofVerification> {
  if (!input || typeof input !== 'object' || Array.isArray(input)) {
    return {
      valid: false,
      reason: 'invalid_input',
      computedRoot: null,
      expectedRoot: null,
      eventCount: 0,
      transcriptBytes: 0,
      error: 'Verification payload must be an object',
    };
  }

  if (!isValidReplayRoot(input.expectedRoot)) {
    return {
      valid: false,
      reason: 'invalid_expected_root',
      computedRoot: null,
      expectedRoot: typeof input.expectedRoot === 'string' ? input.expectedRoot : null,
      eventCount: Array.isArray(input.events) ? input.events.length : 0,
      transcriptBytes: 0,
      error: 'expectedRoot must be a 64-character hexadecimal SHA-256 digest',
    };
  }

  const normalizedExpected = input.expectedRoot.toLowerCase();
  let canonical: CanonicalTranscriptResult;
  try {
    canonical = buildCanonicalEventTranscript({
      seed: input.seed,
      config: input.config,
      events: input.events,
    });
  } catch (err) {
    return {
      valid: false,
      reason: 'invalid_input',
      computedRoot: null,
      expectedRoot: normalizedExpected,
      eventCount: Array.isArray(input.events) ? input.events.length : 0,
      transcriptBytes: 0,
      error: err instanceof Error ? err.message : String(err),
    };
  }

  const computedRoot = await sha256Hex(canonical.transcript);
  const match = constantTimeEqualHex(computedRoot, normalizedExpected);

  return {
    valid: match,
    reason: match ? 'verified' : 'root_mismatch',
    computedRoot,
    expectedRoot: normalizedExpected,
    eventCount: canonical.eventCount,
    transcriptBytes: canonical.transcriptBytes,
  };
}
