/**
 * GoalChain Devnet Sandbox Session Relayer
 * ----------------------------------------
 * Strictly Solana DEVNET / LOCALNET gameplay sandbox ONLY.
 * ZERO mainnet support. Play credits only. Zero real funds.
 *
 * Enforces:
 *  - Devnet/localnet cluster & RPC URL guardrails (`assertDevnetCluster`, `validateDevnetRpcUrl`)
 *  - Hard SessionGrant TTL bounds (`60s <= ttl <= 86_400s`)
 *  - Gameplay-only action bitmask (`ALLOWED_GAMEPLAY_MASK = 0b1111`, rejects 0 & privileged bits)
 *  - Monotonic & unique anti-replay nonces (`SessionNonceTracker`)
 *  - Per-session action caps, per-session rate limits, per-manager rate limits & active session caps
 *  - Bounded-LRU memory storage for sessions & revocation tombstones
 *  - Explicit revocation with immediate relay rejection
 */

import crypto from "crypto";
import {
  ALLOWED_GAMEPLAY_MASK,
  DEFAULT_MAX_SESSION_ACTIONS,
  DEVNET_SANDBOX_HUD_BADGE,
  HARD_MAX_SESSION_ACTIONS,
  MAX_SESSION_TTL_SECONDS,
  MIN_SESSION_TTL_SECONDS,
  PROGRAM_ID,
  SessionKeyError,
  SessionNonceTracker,
  assertDevnetCluster,
  assertValidGameplayMask,
  assertValidSessionTtl,
  assertValidSingleActionBit,
  canExecuteAction,
  createActionEnvelope,
  createSessionGrant,
  getActionNameFromBit,
  getSessionRemainingTtlSeconds,
  hashSessionPayloadSync,
  isSessionExpired,
  revokeSessionGrant,
  validateDevnetRpcUrl,
  validatePublicKey,
  validateSessionGrant,
  verifyActionEnvelope,
  verifySessionGrantSignature,
  type SandboxCluster,
  type SessionActionBit,
  type SessionActionName,
  type SessionGrant,
  type SessionNonce,
  type SessionSignatureScheme,
} from "@goalchain/sdk";
import { createBoundedRateLimiter, sanitizePlainObject } from "../security";

const SESSION_ID_RE = /^sess_[0-9a-f]{32}$/;
const PROTOTYPE_POLLUTION_KEYS = new Set(["__proto__", "constructor", "prototype"]);

function isForbiddenProtoKeyString(value: unknown): boolean {
  return typeof value === "string" && PROTOTYPE_POLLUTION_KEYS.has(value.trim());
}

function containsPrototypePollutionKey(
  value: unknown,
  depth: number = 0,
  seen: Set<object> = new Set(),
): boolean {
  if (value === null || value === undefined || typeof value !== "object") {
    return false;
  }
  if (depth > 12) return true;
  const ref = value as object;
  if (seen.has(ref)) return true;
  seen.add(ref);
  try {
    if (Array.isArray(value)) {
      for (let i = 0; i < value.length; i++) {
        if (containsPrototypePollutionKey(value[i], depth + 1, seen)) {
          return true;
        }
      }
      return false;
    }
    for (const key of Object.getOwnPropertyNames(value)) {
      if (PROTOTYPE_POLLUTION_KEYS.has(key)) {
        return true;
      }
      if (
        containsPrototypePollutionKey(
          (value as Record<string, unknown>)[key],
          depth + 1,
          seen,
        )
      ) {
        return true;
      }
    }
    return false;
  } finally {
    seen.delete(ref);
  }
}

export interface DevnetSessionRelayerOptions {
  cluster?: string;
  rpcUrl?: string;
  programId?: string;
  maxSessions?: number;
  maxRevocationTombstones?: number;
  maxActiveSessionsPerManager?: number;
  maxActionsPerSession?: number;
  sessionRateLimitMax?: number;
  sessionRateLimitWindowMs?: number;
  managerRateLimitMax?: number;
  managerRateLimitWindowMs?: number;
  hmacSecret?: string;
  requireGrantSignature?: boolean;
  requireActionSignature?: boolean;
  now?: () => number;
}

export interface RegisterSessionGrantInput {
  manager: string;
  sessionKey: string;
  actionMask?: number;
  ttlSeconds?: number;
  cluster?: string;
  rpcUrl?: string;
  programId?: string;
  issuedAt?: number;
  maxActions?: number;
  signatureScheme?: SessionSignatureScheme;
  signature?: string;
}

export interface RelaySessionActionInput {
  sessionId: string;
  actionBit: number;
  nonce: SessionNonce;
  payload?: unknown;
  issuedAt?: number;
  cluster?: string;
  rpcUrl?: string;
  signatureScheme?: SessionSignatureScheme;
  signature?: string;
}

export interface RevokeSessionInput {
  sessionId: string;
  manager?: string;
  reason?: string;
  cluster?: string;
}

export interface RelayerFailure {
  readonly ok: false;
  readonly statusCode: number;
  readonly code: string;
  readonly error: string;
  readonly hudBadge: typeof DEVNET_SANDBOX_HUD_BADGE;
  readonly retryAfterSec?: number;
}

export interface RegisterSessionGrantSuccess {
  readonly ok: true;
  readonly statusCode: 201;
  readonly sandbox: true;
  readonly hudBadge: typeof DEVNET_SANDBOX_HUD_BADGE;
  readonly grant: SessionGrant;
  readonly limits: {
    readonly maxActions: number;
    readonly remainingActions: number;
    readonly sessionRateLimitMax: number;
    readonly managerRateLimitMax: number;
  };
}

export interface RelayReceipt {
  readonly relayId: string;
  readonly sandboxMode: "devnet-simulated-relay";
  readonly realFundsMoved: false;
  readonly playCreditsOnly: true;
  readonly cluster: SandboxCluster;
  readonly sessionId: string;
  readonly manager: string;
  readonly sessionKey: string;
  readonly actionBit: SessionActionBit;
  readonly actionName: SessionActionName;
  readonly nonce: SessionNonce;
  readonly payloadHash: string;
  readonly simulatedTxHash: string;
  readonly signatureVerified: boolean;
  readonly relayedAt: number;
}

export interface RelaySessionActionSuccess {
  readonly ok: true;
  readonly statusCode: 200;
  readonly sandbox: true;
  readonly hudBadge: typeof DEVNET_SANDBOX_HUD_BADGE;
  readonly receipt: RelayReceipt;
  readonly sessionSummary: {
    readonly sessionId: string;
    readonly actionsExecuted: number;
    readonly maxActions: number;
    readonly remainingActions: number;
    readonly remainingTtlSeconds: number;
  };
}

export interface RevokeSessionSuccess {
  readonly ok: true;
  readonly statusCode: 200;
  readonly sandbox: true;
  readonly hudBadge: typeof DEVNET_SANDBOX_HUD_BADGE;
  readonly sessionId: string;
  readonly revoked: true;
  readonly revokedAt: number;
  readonly reason: string;
}

export interface SessionStatusSuccess {
  readonly ok: true;
  readonly statusCode: 200;
  readonly sandbox: true;
  readonly hudBadge: typeof DEVNET_SANDBOX_HUD_BADGE;
  readonly session: {
    readonly sessionId: string;
    readonly cluster: SandboxCluster;
    readonly pda: string;
    readonly manager: string;
    readonly sessionKey: string;
    readonly active: boolean;
    readonly expired: boolean;
    readonly revoked: boolean;
    readonly revokedAt: number | null;
    readonly revocationReason: string | null;
    readonly remainingTtlSeconds: number;
    readonly actionsExecuted: number;
    readonly maxActions: number;
    readonly remainingActions: number;
    readonly lastNonce: SessionNonce | null;
    readonly allowedActions: readonly SessionActionName[];
    readonly grant: SessionGrant;
  };
}

export type RelayerResult<T> = T | RelayerFailure;

interface StoredSessionRecord {
  grant: SessionGrant;
  actionsExecuted: number;
  effectiveMaxActions: number;
  lastNonce: SessionNonce | null;
  lastActionAt: number | null;
}

interface RevocationTombstone {
  readonly manager: string;
  readonly revokedAt: number;
  readonly reason: string;
  readonly expiresAt: number;
}

function clampInt(raw: unknown, fallback: number, min: number, max: number): number {
  if (typeof raw !== "number" || !Number.isFinite(raw)) return fallback;
  return Math.max(min, Math.min(max, Math.floor(raw)));
}

export function isValidSessionIdFormat(value: unknown): value is string {
  return typeof value === "string" && SESSION_ID_RE.test(value.trim());
}

/**
 * In-memory, bounded-LRU, rate-limited Devnet Sandbox Relayer.
 */
export class DevnetSessionRelayer {
  public readonly cluster: SandboxCluster;
  public readonly rpcUrl?: string;
  public readonly programId: string;
  public readonly maxSessions: number;
  public readonly maxRevocationTombstones: number;
  public readonly maxActiveSessionsPerManager: number;
  public readonly maxActionsPerSession: number;
  public readonly sessionRateLimitMax: number;
  public readonly managerRateLimitMax: number;

  private readonly hmacSecret?: string;
  private readonly requireGrantSignature: boolean;
  private readonly requireActionSignature: boolean;
  private readonly nowFn: () => number;

  private readonly sessions: Map<string, StoredSessionRecord>;
  private readonly revocations: Map<string, RevocationTombstone>;
  private readonly sessionLocks: Map<string, Promise<void>>;
  private readonly nonceTracker: SessionNonceTracker;
  private readonly sessionRateLimiter: ReturnType<typeof createBoundedRateLimiter>;
  private readonly managerRateLimiter: ReturnType<typeof createBoundedRateLimiter>;

  constructor(options: DevnetSessionRelayerOptions = {}) {
    // Hard guardrail: fails fast with DevnetGuardrailError if mainnet/disallowed cluster or RPC is passed
    this.cluster = assertDevnetCluster(options.cluster ?? "devnet");
    this.rpcUrl =
      options.rpcUrl !== undefined ? validateDevnetRpcUrl(options.rpcUrl) : undefined;
    this.programId =
      options.programId !== undefined
        ? validatePublicKey(options.programId, "programId").toBase58()
        : PROGRAM_ID.toBase58();

    this.maxSessions = clampInt(options.maxSessions, 2048, 1, 20_000);
    this.maxRevocationTombstones = clampInt(options.maxRevocationTombstones, 4096, 1, 50_000);
    this.maxActiveSessionsPerManager = clampInt(options.maxActiveSessionsPerManager, 5, 1, 50);
    this.maxActionsPerSession = clampInt(
      options.maxActionsPerSession,
      DEFAULT_MAX_SESSION_ACTIONS,
      1,
      HARD_MAX_SESSION_ACTIONS,
    );
    this.sessionRateLimitMax = clampInt(options.sessionRateLimitMax, 30, 1, 5_000);
    const sessionRateLimitWindowMs = clampInt(
      options.sessionRateLimitWindowMs,
      60_000,
      100,
      3_600_000,
    );
    this.managerRateLimitMax = clampInt(options.managerRateLimitMax, 120, 1, 10_000);
    const managerRateLimitWindowMs = clampInt(
      options.managerRateLimitWindowMs,
      60_000,
      100,
      3_600_000,
    );

    this.hmacSecret =
      typeof options.hmacSecret === "string" && options.hmacSecret.length > 0
        ? options.hmacSecret
        : undefined;
    this.requireGrantSignature = Boolean(options.requireGrantSignature);
    this.requireActionSignature = Boolean(options.requireActionSignature);
    this.nowFn = options.now ?? (() => Date.now());

    this.sessions = new Map();
    this.revocations = new Map();
    this.sessionLocks = new Map();
    this.nonceTracker = new SessionNonceTracker({
      maxSessions: Math.max(1024, this.maxSessions),
      maxStringNoncesPerSession: Math.max(256, this.maxActionsPerSession),
    });
    this.sessionRateLimiter = createBoundedRateLimiter({
      windowMs: sessionRateLimitWindowMs,
      maxRequests: this.sessionRateLimitMax,
      maxEntries: Math.max(1024, this.maxSessions),
      now: () => this.nowMs(),
    });
    this.managerRateLimiter = createBoundedRateLimiter({
      windowMs: managerRateLimitWindowMs,
      maxRequests: this.managerRateLimitMax,
      maxEntries: Math.max(1024, this.maxSessions),
      now: () => this.nowMs(),
    });
  }

  private nowMs(): number {
    const val = this.nowFn();
    return Number.isFinite(val) && val > 0 ? val : Date.now();
  }

  private nowSec(): number {
    return Math.floor(this.nowMs() / 1000);
  }

  private fail(
    statusCode: number,
    code: string,
    error: string,
    retryAfterSec?: number,
  ): RelayerFailure {
    return {
      ok: false,
      statusCode,
      code,
      error,
      hudBadge: DEVNET_SANDBOX_HUD_BADGE,
      ...(retryAfterSec !== undefined ? { retryAfterSec } : {}),
    };
  }

  private async withSessionLock<T>(sessionId: string, fn: () => Promise<T>): Promise<T> {
    const previous = this.sessionLocks.get(sessionId) ?? Promise.resolve();
    let release!: () => void;
    const current = new Promise<void>((resolve) => {
      release = resolve;
    });
    const tail = previous.then(
      () => current,
      () => current,
    );
    this.sessionLocks.set(sessionId, tail);
    await previous;
    try {
      return await fn();
    } finally {
      release();
      if (this.sessionLocks.get(sessionId) === tail) {
        this.sessionLocks.delete(sessionId);
      }
    }
  }

  private pruneExpiredSessions(nowSec: number): void {
    for (const [id, record] of this.sessions.entries()) {
      if (isSessionExpired(record.grant, nowSec)) {
        this.sessions.delete(id);
        this.nonceTracker.clearSession(id);
      }
    }
    // Retain revocation tombstones until cache capacity requires reclaiming expired entries,
    // ensuring revoked sessionIds can never be re-granted or replayed.
    if (this.revocations.size >= this.maxRevocationTombstones) {
      for (const [id, tomb] of this.revocations.entries()) {
        if (nowSec >= tomb.expiresAt) {
          this.revocations.delete(id);
        }
      }
    }
  }

  private evictIfNeeded(nowSec: number): void {
    if (this.sessions.size < this.maxSessions) return;
    this.pruneExpiredSessions(nowSec);
    while (this.sessions.size >= this.maxSessions) {
      const oldestId = this.sessions.keys().next().value;
      if (oldestId === undefined) break;
      this.sessions.delete(oldestId);
      this.nonceTracker.clearSession(oldestId);
    }
  }

  private recordRevocationTombstone(
    sessionId: string,
    tombstone: RevocationTombstone,
    nowSec: number,
  ): void {
    if (this.revocations.size >= this.maxRevocationTombstones) {
      for (const [id, existing] of this.revocations.entries()) {
        if (nowSec >= existing.expiresAt) this.revocations.delete(id);
      }
      while (this.revocations.size >= this.maxRevocationTombstones) {
        const oldestId = this.revocations.keys().next().value;
        if (oldestId === undefined) break;
        this.revocations.delete(oldestId);
      }
    }
    this.revocations.delete(sessionId);
    this.revocations.set(sessionId, tombstone);
  }

  private countActiveSessionsForManager(manager: string, nowSec: number): number {
    let count = 0;
    for (const [id, record] of this.sessions.entries()) {
      if (isSessionExpired(record.grant, nowSec)) {
        this.sessions.delete(id);
        this.nonceTracker.clearSession(id);
        continue;
      }
      if (!record.grant.revoked && record.grant.manager === manager) {
        count += 1;
      }
    }
    return count;
  }

  /**
   * Registers a Devnet/Localnet SessionGrant in the bounded-LRU relayer store.
   * Throws `DevnetGuardrailError` on mainnet/disallowed cluster or mainnet RPC URL.
   */
  public async registerGrant(
    input: RegisterSessionGrantInput,
  ): Promise<RelayerResult<RegisterSessionGrantSuccess>> {
    if (!input || typeof input !== "object" || Array.isArray(input)) {
      return this.fail(400, "INVALID_PAYLOAD", "Grant payload must be a JSON object.");
    }
    if (
      containsPrototypePollutionKey(input) ||
      isForbiddenProtoKeyString(input.manager) ||
      isForbiddenProtoKeyString(input.sessionKey)
    ) {
      return this.fail(
        400,
        "PROTOTYPE_POLLUTION_REJECTED",
        "Prototype-pollution keys (__proto__, constructor, prototype) are forbidden.",
      );
    }

    // Hard Devnet guardrail — throws DevnetGuardrailError on mainnet/disallowed cluster or RPC
    const cluster = assertDevnetCluster(input.cluster ?? this.cluster);
    const rpcUrl =
      input.rpcUrl !== undefined ? validateDevnetRpcUrl(input.rpcUrl) : this.rpcUrl;

    const nowSec = this.nowSec();

    // Validate bitmask & TTL explicitly so error codes are clear and deterministic
    let actionMask: number;
    try {
      actionMask = assertValidGameplayMask(
        input.actionMask === undefined ? ALLOWED_GAMEPLAY_MASK : input.actionMask,
      );
    } catch (err) {
      return this.fail(
        400,
        "INVALID_ACTION_MASK",
        err instanceof Error ? err.message : "Invalid gameplay action bitmask.",
      );
    }

    let ttlSeconds: number;
    try {
      ttlSeconds = assertValidSessionTtl(
        input.ttlSeconds === undefined ? 3_600 : input.ttlSeconds,
      );
    } catch (err) {
      return this.fail(
        400,
        "INVALID_TTL",
        err instanceof Error
          ? err.message
          : `TTL must be between ${MIN_SESSION_TTL_SECONDS} and ${MAX_SESSION_TTL_SECONDS} seconds.`,
      );
    }

    const requestedMaxActions =
      input.maxActions !== undefined ? input.maxActions : this.maxActionsPerSession;
    if (
      typeof requestedMaxActions !== "number" ||
      !Number.isSafeInteger(requestedMaxActions) ||
      requestedMaxActions < 1 ||
      requestedMaxActions > HARD_MAX_SESSION_ACTIONS
    ) {
      return this.fail(
        400,
        "INVALID_MAX_ACTIONS",
        `maxActions must be an integer in [1, ${HARD_MAX_SESSION_ACTIONS}].`,
      );
    }
    const effectiveMaxActions = Math.min(requestedMaxActions, this.maxActionsPerSession);

    const issuedAt = input.issuedAt === undefined ? nowSec : input.issuedAt;
    if (
      typeof issuedAt !== "number" ||
      !Number.isSafeInteger(issuedAt) ||
      issuedAt <= 0 ||
      issuedAt > nowSec
    ) {
      return this.fail(
        400,
        "INVALID_TIMESTAMP",
        "issuedAt must be a valid Unix timestamp in seconds and cannot be in the future.",
      );
    }

    let grant: SessionGrant;
    try {
      const rawExpiresAt = (input as unknown as Record<string, unknown>).expiresAt;
      grant = createSessionGrant({
        manager: input.manager,
        sessionKey: input.sessionKey,
        actionMask,
        ttlSeconds,
        cluster,
        rpcUrl,
        programId: input.programId ?? this.programId,
        issuedAt,
        ...(rawExpiresAt !== undefined ? { expiresAt: rawExpiresAt as number } : {}),
        maxActions: requestedMaxActions,
        signatureScheme: input.signatureScheme,
        signature: input.signature,
      });
    } catch (err) {
      if (err instanceof SessionKeyError) {
        return this.fail(400, err.code, err.message);
      }
      return this.fail(
        400,
        "INVALID_GRANT",
        err instanceof Error ? err.message : "Invalid session grant parameters.",
      );
    }

    return this.withSessionLock(grant.sessionId, async () => {
      const lockedNowSec = this.nowSec();

      // Refuse re-registration of explicitly revoked sessions immediately (before validation/expiry)
      const existingBefore = this.sessions.get(grant.sessionId);
      if (this.revocations.has(grant.sessionId) || existingBefore?.grant.revoked) {
        return this.fail(403, "SESSION_REVOKED", "Session grant was already revoked and cannot be re-granted.");
      }

      const validation = validateSessionGrant(grant, {
        nowSec: lockedNowSec,
        expectedProgramId: this.programId,
        requireSignature: this.requireGrantSignature,
      });
      if (!validation.valid) {
        const statusCode =
          validation.reason === "signature_required"
            ? 401
            : validation.reason === "expired" || validation.reason === "revoked"
              ? 403
              : 400;
        return this.fail(
          statusCode,
          validation.reason.toUpperCase(),
          validation.error ?? `Session grant invalid (${validation.reason}).`,
        );
      }

      // Verify attached signature (or required signature) fail-closed
      if (grant.signature !== undefined || this.requireGrantSignature) {
        let sigOk = false;
        if (grant.signatureScheme === "ed25519") {
          sigOk = await verifySessionGrantSignature(grant, {
            scheme: "ed25519",
            publicKey: grant.manager,
          });
        } else if (grant.signatureScheme === "hmac-sha256") {
          if (!this.hmacSecret) {
            return this.fail(
              401,
              "HMAC_SECRET_NOT_CONFIGURED",
              "Relayer HMAC secret is not configured to verify HMAC-SHA256 grants.",
            );
          }
          sigOk = await verifySessionGrantSignature(grant, {
            scheme: "hmac-sha256",
            secret: this.hmacSecret,
          });
        }
        if (!sigOk) {
          return this.fail(401, "INVALID_SIGNATURE", "Session grant signature verification failed.");
        }
      }

      // Re-check revocation atomically after async signature verification
      const existing = this.sessions.get(grant.sessionId);
      if (this.revocations.has(grant.sessionId) || existing?.grant.revoked) {
        return this.fail(403, "SESSION_REVOKED", "Session grant was already revoked and cannot be re-granted.");
      }

      const postVerifyNowSec = this.nowSec();
      if (!existing) {
        const activeForManager = this.countActiveSessionsForManager(grant.manager, postVerifyNowSec);
        if (activeForManager >= this.maxActiveSessionsPerManager) {
          return this.fail(
            429,
            "MANAGER_SESSION_LIMIT_EXCEEDED",
            `Manager already has ${activeForManager} active devnet sandbox sessions (max ${this.maxActiveSessionsPerManager}). Revoke an existing session first.`,
          );
        }
        this.evictIfNeeded(postVerifyNowSec);
        this.sessions.set(grant.sessionId, {
          grant,
          actionsExecuted: 0,
          effectiveMaxActions,
          lastNonce: null,
          lastActionAt: null,
        });
      } else {
        // Refresh LRU position if identical active session is re-submitted
        this.sessions.delete(grant.sessionId);
        this.sessions.set(grant.sessionId, existing);
      }

      const stored = this.sessions.get(grant.sessionId)!;
      return {
        ok: true,
        statusCode: 201,
        sandbox: true,
        hudBadge: DEVNET_SANDBOX_HUD_BADGE,
        grant: stored.grant,
        limits: {
          maxActions: stored.effectiveMaxActions,
          remainingActions: Math.max(0, stored.effectiveMaxActions - stored.actionsExecuted),
          sessionRateLimitMax: this.sessionRateLimitMax,
          managerRateLimitMax: this.managerRateLimitMax,
        },
      };
    });
  }

  /**
   * Relays a scoped gameplay action through the Devnet Sandbox Relayer.
   * Enforces: cluster guardrail, active/non-revoked/non-expired session, bitmask,
   * signature (if supplied/required), anti-replay nonce, per-session & per-manager caps.
   */
  public async relayAction(
    input: RelaySessionActionInput,
  ): Promise<RelayerResult<RelaySessionActionSuccess>> {
    if (!input || typeof input !== "object" || Array.isArray(input)) {
      return this.fail(400, "INVALID_PAYLOAD", "Relay payload must be a JSON object.");
    }
    if (
      isForbiddenProtoKeyString(input.sessionId) ||
      containsPrototypePollutionKey(input)
    ) {
      return this.fail(
        400,
        "PROTOTYPE_POLLUTION_REJECTED",
        "Prototype-pollution keys (__proto__, constructor, prototype) are forbidden.",
      );
    }

    // Hard Devnet guardrail — throws DevnetGuardrailError on mainnet/disallowed cluster or RPC
    const cluster = assertDevnetCluster(input.cluster ?? this.cluster);
    if (input.rpcUrl !== undefined) {
      validateDevnetRpcUrl(input.rpcUrl);
    }

    if (!isValidSessionIdFormat(input.sessionId)) {
      return this.fail(400, "INVALID_SESSION_ID", "sessionId must match sess_<32-hex>.");
    }

    const sessionId = input.sessionId.trim();

    // Serialize rapid concurrent burst calls per sessionId so monotonic nonce checks,
    // revocation checks, and action caps cannot race across async signature verification.
    return this.withSessionLock(sessionId, async () => {
      const nowSec = this.nowSec();

      if (this.revocations.has(sessionId)) {
        return this.fail(403, "SESSION_REVOKED", "Session has been revoked and cannot relay actions.");
      }

      const record = this.sessions.get(sessionId);
      if (!record) {
        return this.fail(404, "SESSION_NOT_FOUND", `Devnet session "${sessionId}" not found.`);
      }

      // Refresh LRU order
      this.sessions.delete(sessionId);
      this.sessions.set(sessionId, record);

      if (record.grant.cluster !== cluster) {
        return this.fail(
          403,
          "CLUSTER_MISMATCH",
          `Session is bound to "${record.grant.cluster}" and cannot relay on "${cluster}".`,
        );
      }

      if (record.grant.revoked) {
        return this.fail(403, "SESSION_REVOKED", "Session has been revoked and cannot relay actions.");
      }

      if (isSessionExpired(record.grant, nowSec)) {
        return this.fail(403, "SESSION_EXPIRED", "Session has expired; create a fresh Devnet session.");
      }

      // Reject unknown / privileged / zero / multi-bit action bits
      let validBit: SessionActionBit;
      try {
        validBit = assertValidSingleActionBit(input.actionBit);
      } catch (err) {
        return this.fail(
          403,
          "PRIVILEGED_OR_INVALID_ACTION_BIT",
          err instanceof Error ? err.message : "Action bit is outside allowed gameplay mask.",
        );
      }

      if (!canExecuteAction(record.grant, validBit, nowSec)) {
        return this.fail(
          403,
          "ACTION_NOT_PERMITTED",
          `Action ${getActionNameFromBit(validBit)} (bit ${validBit}) is not enabled in session mask 0b${record.grant.actionMask.toString(2)}.`,
        );
      }

      // Sanitize optional action payload
      const safePayload =
        input.payload !== undefined &&
        input.payload !== null &&
        typeof input.payload === "object" &&
        !Array.isArray(input.payload)
          ? sanitizePlainObject(input.payload, { maxDepth: 4, maxKeys: 24, maxStringLength: 256 })
          : input.payload ?? null;

      // Verify optional / required action signature BEFORE consuming nonce or action budget
      let signatureVerified = false;
      if (input.signature !== undefined || this.requireActionSignature) {
        if (
          typeof input.signature !== "string" ||
          (input.signatureScheme !== "ed25519" && input.signatureScheme !== "hmac-sha256")
        ) {
          return this.fail(
            401,
            "SIGNATURE_REQUIRED",
            "Valid signature and signatureScheme ('ed25519' or 'hmac-sha256') are required.",
          );
        }

        const envelopeIssuedAt = input.issuedAt ?? nowSec;
        let envelope;
        try {
          envelope = {
            ...createActionEnvelope({
              grant: record.grant,
              actionBit: validBit,
              nonce: input.nonce,
              payload: safePayload,
              issuedAt: envelopeIssuedAt,
            }),
            signatureScheme: input.signatureScheme,
            signature: input.signature.trim().toLowerCase(),
          };
        } catch (err) {
          return this.fail(
            400,
            err instanceof SessionKeyError ? err.code : "INVALID_ENVELOPE",
            err instanceof Error ? err.message : "Invalid action envelope.",
          );
        }

        if (input.signatureScheme === "ed25519") {
          signatureVerified = await verifyActionEnvelope(
            envelope,
            record.grant,
            { scheme: "ed25519", publicKey: record.grant.sessionKey },
            nowSec,
          );
        } else {
          if (!this.hmacSecret) {
            return this.fail(
              401,
              "HMAC_SECRET_NOT_CONFIGURED",
              "Relayer HMAC secret is not configured to verify HMAC-SHA256 action envelopes.",
            );
          }
          signatureVerified = await verifyActionEnvelope(
            envelope,
            record.grant,
            { scheme: "hmac-sha256", secret: this.hmacSecret },
            nowSec,
          );
        }

        if (!signatureVerified) {
          return this.fail(
            401,
            "INVALID_SIGNATURE",
            "Ephemeral session action signature verification failed.",
          );
        }
      }

      // Atomic post-await re-checks so synchronous revocation or expiration occurring during
      // async signature verification immediately blocks relay before consuming nonce/quota.
      const commitNowSec = this.nowSec();
      if (this.revocations.has(sessionId) || record.grant.revoked) {
        return this.fail(403, "SESSION_REVOKED", "Session has been revoked and cannot relay actions.");
      }
      if (isSessionExpired(record.grant, commitNowSec)) {
        return this.fail(403, "SESSION_EXPIRED", "Session has expired; create a fresh Devnet session.");
      }

      // Per-session total action cap
      if (record.actionsExecuted >= record.effectiveMaxActions) {
        return this.fail(
          429,
          "SESSION_ACTION_CAP_EXCEEDED",
          `Session action cap (${record.effectiveMaxActions}) reached; open a new Devnet session.`,
        );
      }

      // Anti-replay monotonic/unique nonce check BEFORE consuming rate-limit quotas so legitimate
      // replay checks report 409 NONCE_REPLAY cleanly and never burn action cap.
      const nonceResult = this.nonceTracker.consume(sessionId, input.nonce);
      if (!nonceResult.accepted) {
        const statusCode =
          nonceResult.reason === "invalid_nonce"
            ? 400
            : nonceResult.reason === "nonce_capacity_exceeded"
              ? 429
              : 409;
        return this.fail(
          statusCode,
          nonceResult.reason.toUpperCase(),
          nonceResult.error ?? "Nonce rejected.",
        );
      }

      // Per-session rate limit
      const sessionLimit = this.sessionRateLimiter.check(`sess:${sessionId}`);
      if (!sessionLimit.allowed) {
        return this.fail(
          429,
          "SESSION_RATE_LIMIT_EXCEEDED",
          `Session relay rate limit (${this.sessionRateLimitMax} actions/window) exceeded.`,
          sessionLimit.retryAfterSec,
        );
      }

      // Per-manager rate limit across all active sessions
      const managerLimit = this.managerRateLimiter.check(`mgr:${record.grant.manager}`);
      if (!managerLimit.allowed) {
        return this.fail(
          429,
          "MANAGER_RATE_LIMIT_EXCEEDED",
          `Manager relay rate limit (${this.managerRateLimitMax} actions/window) exceeded.`,
          managerLimit.retryAfterSec,
        );
      }

      record.actionsExecuted += 1;
      record.lastNonce = input.nonce;
      record.lastActionAt = commitNowSec;

      const actionName = getActionNameFromBit(validBit);
      const payloadHash = hashSessionPayloadSync(safePayload);
      const simulatedTxHash = crypto
        .createHash("sha256")
        .update(
          `goalchain:devnet-relay:v1|${cluster}|${sessionId}|${validBit}|${String(input.nonce)}|${payloadHash}|${commitNowSec}`,
        )
        .digest("hex");

      return {
        ok: true,
        statusCode: 200,
        sandbox: true,
        hudBadge: DEVNET_SANDBOX_HUD_BADGE,
        receipt: {
          relayId: `rly_${simulatedTxHash.slice(0, 24)}`,
          sandboxMode: "devnet-simulated-relay",
          realFundsMoved: false,
          playCreditsOnly: true,
          cluster,
          sessionId,
          manager: record.grant.manager,
          sessionKey: record.grant.sessionKey,
          actionBit: validBit,
          actionName,
          nonce: input.nonce,
          payloadHash,
          simulatedTxHash,
          signatureVerified,
          relayedAt: commitNowSec,
        },
        sessionSummary: {
          sessionId,
          actionsExecuted: record.actionsExecuted,
          maxActions: record.effectiveMaxActions,
          remainingActions: Math.max(0, record.effectiveMaxActions - record.actionsExecuted),
          remainingTtlSeconds: getSessionRemainingTtlSeconds(record.grant, commitNowSec),
        },
      };
    });
  }

  /**
   * Explicitly revokes a session and writes a bounded revocation tombstone so
   * the session cannot be replayed or re-registered before expiry.
   */
  public revokeSession(input: RevokeSessionInput): RelayerResult<RevokeSessionSuccess> {
    if (!input || typeof input !== "object" || Array.isArray(input)) {
      return this.fail(400, "INVALID_PAYLOAD", "Revoke payload must be a JSON object.");
    }
    if (
      isForbiddenProtoKeyString(input.sessionId) ||
      isForbiddenProtoKeyString(input.manager) ||
      containsPrototypePollutionKey(input)
    ) {
      return this.fail(
        400,
        "PROTOTYPE_POLLUTION_REJECTED",
        "Prototype-pollution keys (__proto__, constructor, prototype) are forbidden.",
      );
    }

    assertDevnetCluster(input.cluster ?? this.cluster);

    if (!isValidSessionIdFormat(input.sessionId)) {
      return this.fail(400, "INVALID_SESSION_ID", "sessionId must match sess_<32-hex>.");
    }

    const sessionId = input.sessionId.trim();
    const nowSec = this.nowSec();
    const safeReason =
      typeof input.reason === "string" && input.reason.trim().length > 0
        ? input.reason.trim().slice(0, 128)
        : "user_revoked";

    let normalizedManager: string | undefined;
    if (input.manager !== undefined) {
      try {
        normalizedManager = validatePublicKey(input.manager, "manager").toBase58();
      } catch (err) {
        return this.fail(
          400,
          "INVALID_MANAGER",
          err instanceof Error ? err.message : "Invalid manager public key.",
        );
      }
    }

    const existingTombstone = this.revocations.get(sessionId);
    const record = this.sessions.get(sessionId);

    if (!record && !existingTombstone) {
      return this.fail(404, "SESSION_NOT_FOUND", `Devnet session "${sessionId}" not found.`);
    }

    const ownerManager = record?.grant.manager ?? existingTombstone!.manager;
    if (normalizedManager !== undefined && normalizedManager !== ownerManager) {
      return this.fail(
        403,
        "MANAGER_MISMATCH",
        "Supplied manager public key does not own this session.",
      );
    }

    if (record) {
      record.grant = revokeSessionGrant(record.grant, safeReason, nowSec);
      this.recordRevocationTombstone(
        sessionId,
        {
          manager: record.grant.manager,
          revokedAt: record.grant.revokedAt ?? nowSec,
          reason: record.grant.revocationReason ?? safeReason,
          expiresAt: record.grant.expiresAt,
        },
        nowSec,
      );
      this.nonceTracker.clearSession(sessionId);
      return {
        ok: true,
        statusCode: 200,
        sandbox: true,
        hudBadge: DEVNET_SANDBOX_HUD_BADGE,
        sessionId,
        revoked: true,
        revokedAt: record.grant.revokedAt ?? nowSec,
        reason: record.grant.revocationReason ?? safeReason,
      };
    }

    return {
      ok: true,
      statusCode: 200,
      sandbox: true,
      hudBadge: DEVNET_SANDBOX_HUD_BADGE,
      sessionId,
      revoked: true,
      revokedAt: existingTombstone!.revokedAt,
      reason: existingTombstone!.reason,
    };
  }

  /**
   * Returns current status, remaining TTL, action counters, and canonical grant metadata.
   */
  public getSessionStatus(sessionId: string): RelayerResult<SessionStatusSuccess> {
    if (isForbiddenProtoKeyString(sessionId)) {
      return this.fail(
        400,
        "PROTOTYPE_POLLUTION_REJECTED",
        "Prototype-pollution keys (__proto__, constructor, prototype) are forbidden.",
      );
    }
    if (!isValidSessionIdFormat(sessionId)) {
      return this.fail(400, "INVALID_SESSION_ID", "sessionId must match sess_<32-hex>.");
    }

    const id = sessionId.trim();
    const record = this.sessions.get(id);
    if (!record) {
      return this.fail(404, "SESSION_NOT_FOUND", `Devnet session "${id}" not found.`);
    }

    const nowSec = this.nowSec();
    const expired = isSessionExpired(record.grant, nowSec);
    const revoked = record.grant.revoked || this.revocations.has(id);
    const remainingTtlSeconds = revoked
      ? 0
      : getSessionRemainingTtlSeconds(record.grant, nowSec);

    return {
      ok: true,
      statusCode: 200,
      sandbox: true,
      hudBadge: DEVNET_SANDBOX_HUD_BADGE,
      session: {
        sessionId: record.grant.sessionId,
        cluster: record.grant.cluster,
        pda: record.grant.pda,
        manager: record.grant.manager,
        sessionKey: record.grant.sessionKey,
        active: !expired && !revoked,
        expired,
        revoked,
        revokedAt: record.grant.revokedAt,
        revocationReason: record.grant.revocationReason,
        remainingTtlSeconds,
        actionsExecuted: record.actionsExecuted,
        maxActions: record.effectiveMaxActions,
        remainingActions: Math.max(0, record.effectiveMaxActions - record.actionsExecuted),
        lastNonce: record.lastNonce,
        allowedActions: record.grant.allowedActions,
        grant: record.grant,
      },
    };
  }

  public getStats(): {
    cluster: SandboxCluster;
    sessionCount: number;
    revocationTombstoneCount: number;
    maxSessions: number;
    hudBadge: typeof DEVNET_SANDBOX_HUD_BADGE;
  } {
    return {
      cluster: this.cluster,
      sessionCount: this.sessions.size,
      revocationTombstoneCount: this.revocations.size,
      maxSessions: this.maxSessions,
      hudBadge: DEVNET_SANDBOX_HUD_BADGE,
    };
  }

  public reset(): void {
    this.sessions.clear();
    this.revocations.clear();
    this.sessionLocks.clear();
    this.nonceTracker.clear();
    this.sessionRateLimiter.clear();
    this.managerRateLimiter.clear();
  }
}
