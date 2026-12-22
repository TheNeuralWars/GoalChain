/**
 * GoalChain <15s Arcade Matchday Onboarding & Ephemeral Devnet Session Helper
 * ---------------------------------------------------------------------------
 * Strictly Solana DEVNET / LOCALNET interactive gameplay sandbox ONLY.
 * ZERO mainnet support. Play credits only. Zero real funds.
 *
 * Designed for 1-click gasless Arcade Matchday onboarding in <15s:
 *  - Generates an in-memory ephemeral Ed25519 Solana session keypair (never persisted to disk).
 *  - Supports instant guest mode (ephemeral guest manager keypair, zero wallet popup) OR
 *    connected Devnet wallet delegation.
 *  - Enforces strict Devnet/Localnet cluster & RPC URL guardrails (never touches mainnet).
 *  - Scopes session permissions strictly to gameplay bits (`ALLOWED_GAMEPLAY_MASK = 0b1111`).
 *  - Zero-fills secret key bytes on revoke/wipe.
 */

import { Keypair, PublicKey } from '@solana/web3.js';
import {
  ALLOWED_GAMEPLAY_MASK,
  DEFAULT_MAX_SESSION_ACTIONS,
  DEFAULT_SESSION_TTL_SECONDS,
  DEVNET_SANDBOX_HUD_BADGE as SDK_DEVNET_SANDBOX_HUD_BADGE,
  MAX_SESSION_TTL_SECONDS,
  MIN_SESSION_TTL_SECONDS,
  SESSION_ACTION_BITS,
  SessionKeyError,
  assertDevnetCluster,
  assertValidGameplayMask,
  assertValidSessionTtl,
  canExecuteAction,
  createActionEnvelope,
  createSessionGrant,
  getSessionRemainingTtlSeconds,
  isSessionExpired,
  revokeSessionGrant,
  signActionEnvelope,
  signSessionGrant,
  validateDevnetRpcUrl,
  validatePublicKey,
  type SandboxCluster,
  type SessionActionEnvelope,
  type SessionActionName,
  type SessionGrant,
} from '@goalchain/sdk';

export const DEVNET_SANDBOX_HUD_BADGE = SDK_DEVNET_SANDBOX_HUD_BADGE;
export const ARCADE_ONBOARDING_TARGET_MS = 15_000 as const;
export const DEFAULT_DEVNET_SANDBOX_RPC = 'https://api.devnet.solana.com' as const;
export const DEFAULT_LOCALNET_SANDBOX_RPC = 'http://127.0.0.1:8899' as const;
export const DEFAULT_SESSION_STORAGE_KEY = 'goalchain.devnet.arcade.session.meta.v1' as const;

export {
  SESSION_ACTION_BITS,
  ALLOWED_GAMEPLAY_MASK,
  MIN_SESSION_TTL_SECONDS,
  MAX_SESSION_TTL_SECONDS,
  DEFAULT_SESSION_TTL_SECONDS,
};

export type ArcadeSessionMode = 'guest' | 'connected-wallet';

export interface StorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

export interface ArcadeSessionManagerOptions {
  cluster?: string;
  rpcUrl?: string;
  programId?: string;
  storage?: StorageLike | null;
  storageKey?: string;
  now?: () => number;
}

export interface BootstrapArcadeSessionOptions {
  /** Optional connected Devnet wallet public key. Omit for <15s 1-click guest arcade mode. */
  managerPublicKey?: string | PublicKey;
  /** Gameplay action bitmask (defaults to ALLOWED_GAMEPLAY_MASK = 0b1111). */
  actionMask?: number;
  /** Session lifetime in seconds (bounded [60, 86400], defaults to 3600). */
  ttlSeconds?: number;
  /** Max relayed actions per session (defaults to 100). */
  maxActions?: number;
  /** Explicit Devnet/Localnet cluster override (mainnet always throws DevnetGuardrailError). */
  cluster?: string;
  /** Explicit Devnet/Localnet RPC URL override (mainnet always throws DevnetGuardrailError). */
  rpcUrl?: string;
  /** Optional HMAC secret for HMAC-SHA256 signing instead of Ed25519. */
  hmacSecret?: string;
}

export interface ArcadeTtlStatus {
  readonly remainingSeconds: number;
  readonly totalTtlSeconds: number;
  readonly expiresAt: number | null;
  readonly isExpired: boolean;
  readonly percentRemaining: number;
}

export interface ArcadeSessionSnapshot {
  readonly active: boolean;
  readonly mode: ArcadeSessionMode | null;
  readonly hudBadge: typeof DEVNET_SANDBOX_HUD_BADGE;
  readonly cluster: SandboxCluster;
  readonly rpcUrl: string;
  readonly grant: SessionGrant | null;
  readonly remainingTtlSeconds: number;
  readonly ttlPercentRemaining: number;
  readonly allowedActions: readonly SessionActionName[];
  readonly nextNonce: number;
  readonly actionsSigned: number;
  readonly bootstrapDurationMs: number;
  readonly withinOnboardingBudget: boolean;
  readonly revoked: boolean;
}

export interface RelayerHttpResult {
  readonly ok: boolean;
  readonly status: number;
  readonly data: Record<string, unknown>;
}

type SnapshotListener = (snapshot: ArcadeSessionSnapshot) => void;

function defaultRpcForCluster(cluster: SandboxCluster): string {
  return cluster === 'localnet' ? DEFAULT_LOCALNET_SANDBOX_RPC : DEFAULT_DEVNET_SANDBOX_RPC;
}

function validateRelayerApiBaseUrl(rawUrl: string): string {
  const validated = validateDevnetRpcUrl(rawUrl, { allowWebSocket: false });
  return validated.replace(/\/+$/, '');
}

/**
 * Browser-safe ephemeral Devnet session manager for <15s Arcade Matchday onboarding.
 * Ephemeral private keys live strictly in JS heap memory and are zero-filled on wipe/revoke.
 */
export class ArcadeSessionManager {
  public readonly hudBadge: typeof DEVNET_SANDBOX_HUD_BADGE;

  private cluster: SandboxCluster;
  private rpcUrl: string;
  private readonly programId?: string;
  private readonly storage: StorageLike | null;
  private readonly storageKey: string;
  private readonly nowFn: () => number;

  private mode: ArcadeSessionMode | null;
  private grant: SessionGrant | null;
  private sessionKeypair: Keypair | null;
  private hmacSecret: string | null;
  private nextNonce: number;
  private actionsSigned: number;
  private bootstrapDurationMs: number;
  private readonly listeners: Set<SnapshotListener>;

  constructor(options: ArcadeSessionManagerOptions = {}) {
    this.hudBadge = DEVNET_SANDBOX_HUD_BADGE;
    this.cluster = assertDevnetCluster(options.cluster ?? 'devnet');
    this.rpcUrl = validateDevnetRpcUrl(
      options.rpcUrl ?? defaultRpcForCluster(this.cluster),
    );
    this.programId =
      options.programId !== undefined
        ? validatePublicKey(options.programId, 'programId').toBase58()
        : undefined;
    this.storage = options.storage ?? null;
    this.storageKey = options.storageKey ?? DEFAULT_SESSION_STORAGE_KEY;
    this.nowFn = options.now ?? (() => Date.now());

    this.mode = null;
    this.grant = null;
    this.sessionKeypair = null;
    this.hmacSecret = null;
    this.nextNonce = 1;
    this.actionsSigned = 0;
    this.bootstrapDurationMs = 0;
    this.listeners = new Set();
  }

  private nowMs(): number {
    const val = this.nowFn();
    return Number.isFinite(val) && val > 0 ? val : Date.now();
  }

  private nowSec(overrideSec?: number): number {
    if (typeof overrideSec === 'number' && Number.isFinite(overrideSec) && overrideSec > 0) {
      return Math.floor(overrideSec);
    }
    return Math.floor(this.nowMs() / 1000);
  }

  private zeroOutKeypair(kp: Keypair | null): void {
    if (!kp) return;
    try {
      kp.secretKey.fill(0);
    } catch {
      // Ignore if secretKey is non-writable in a custom runtime
    }
  }

  private persistPublicMetadata(): void {
    if (!this.storage) return;
    try {
      if (!this.grant || this.grant.revoked) {
        this.storage.removeItem(this.storageKey);
        return;
      }
      // Strictly non-secret metadata only — ephemeral private key is NEVER stored.
      this.storage.setItem(
        this.storageKey,
        JSON.stringify({
          sessionId: this.grant.sessionId,
          cluster: this.grant.cluster,
          manager: this.grant.manager,
          sessionKey: this.grant.sessionKey,
          actionMask: this.grant.actionMask,
          expiresAt: this.grant.expiresAt,
          hudBadge: DEVNET_SANDBOX_HUD_BADGE,
          mode: this.mode,
        }),
      );
    } catch {
      // Ignore browser private-mode storage quota errors
    }
  }

  private emit(): void {
    if (this.listeners.size === 0) return;
    const snap = this.getSnapshot();
    for (const listener of this.listeners) {
      try {
        listener(snap);
      } catch {
        // Never allow a UI subscriber error to break session state transitions
      }
    }
  }

  public subscribe(listener: SnapshotListener): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  /**
   * 1-click <15s guest or connected-wallet Devnet Arcade session bootstrap.
   * Always validates Devnet/Localnet guardrails, gameplay-only bitmask, and TTL <= 86_400s.
   */
  public async bootstrapArcadeSession(
    options: BootstrapArcadeSessionOptions = {},
  ): Promise<ArcadeSessionSnapshot> {
    const startMs = this.nowMs();

    // Hard Devnet guardrails BEFORE allocating any keypair or mutating state
    const targetCluster = assertDevnetCluster(options.cluster ?? this.cluster);
    const targetRpcUrl = validateDevnetRpcUrl(
      options.rpcUrl ?? (options.cluster ? defaultRpcForCluster(targetCluster) : this.rpcUrl),
    );
    const actionMask = assertValidGameplayMask(
      options.actionMask === undefined ? ALLOWED_GAMEPLAY_MASK : options.actionMask,
    );
    const ttlSeconds = assertValidSessionTtl(
      options.ttlSeconds === undefined ? DEFAULT_SESSION_TTL_SECONDS : options.ttlSeconds,
    );

    let mode: ArcadeSessionMode;
    let managerBase58: string;
    let ephemeralGuestManager: Keypair | null = null;

    if (options.managerPublicKey !== undefined) {
      mode = 'connected-wallet';
      managerBase58 =
        options.managerPublicKey instanceof PublicKey
          ? validatePublicKey(options.managerPublicKey.toBase58(), 'managerPublicKey').toBase58()
          : typeof options.managerPublicKey === 'object' &&
              options.managerPublicKey !== null &&
              typeof (options.managerPublicKey as { toBase58?: unknown }).toBase58 === 'function'
            ? validatePublicKey(
                (options.managerPublicKey as { toBase58: () => string }).toBase58(),
                'managerPublicKey',
              ).toBase58()
            : validatePublicKey(options.managerPublicKey, 'managerPublicKey').toBase58();
    } else {
      mode = 'guest';
      ephemeralGuestManager = Keypair.generate();
      managerBase58 = ephemeralGuestManager.publicKey.toBase58();
    }

    const nextSessionKeypair = Keypair.generate();
    const issuedAt = this.nowSec();

    try {
      let grant = createSessionGrant({
        manager: managerBase58,
        sessionKey: nextSessionKeypair.publicKey.toBase58(),
        actionMask,
        ttlSeconds,
        cluster: targetCluster,
        rpcUrl: targetRpcUrl,
        programId: this.programId,
        issuedAt,
        maxActions: options.maxActions ?? DEFAULT_MAX_SESSION_ACTIONS,
        hmacSecret: options.hmacSecret,
      });

      if (!options.hmacSecret && ephemeralGuestManager) {
        grant = await signSessionGrant(grant, {
          scheme: 'ed25519',
          secretKey: ephemeralGuestManager.secretKey,
        });
      }

      // Wipe any previous ephemeral keypair before replacing active state
      this.zeroOutKeypair(this.sessionKeypair);

      this.cluster = targetCluster;
      this.rpcUrl = targetRpcUrl;
      this.mode = mode;
      this.grant = grant;
      this.sessionKeypair = nextSessionKeypair;
      this.hmacSecret = options.hmacSecret ?? null;
      this.nextNonce = 1;
      this.actionsSigned = 0;
      this.bootstrapDurationMs = Math.max(0, this.nowMs() - startMs);

      this.persistPublicMetadata();
      this.emit();
      return this.getSnapshot(issuedAt);
    } catch (err) {
      this.zeroOutKeypair(nextSessionKeypair);
      throw err;
    } finally {
      // Guest manager private key is only used to sign the initial grant; zero it immediately.
      this.zeroOutKeypair(ephemeralGuestManager);
    }
  }

  public getGrant(): SessionGrant | null {
    return this.grant;
  }

  public getRemainingTtlSeconds(nowSecOverride?: number): number {
    if (!this.grant) return 0;
    return getSessionRemainingTtlSeconds(this.grant, this.nowSec(nowSecOverride));
  }

  public getTtlStatus(nowSecOverride?: number): ArcadeTtlStatus {
    if (!this.grant) {
      return Object.freeze({
        remainingSeconds: 0,
        totalTtlSeconds: 0,
        expiresAt: null,
        isExpired: true,
        percentRemaining: 0,
      });
    }
    const now = this.nowSec(nowSecOverride);
    const remaining = this.grant.revoked ? 0 : getSessionRemainingTtlSeconds(this.grant, now);
    const expired = this.grant.revoked || isSessionExpired(this.grant, now);
    const pct =
      this.grant.ttlSeconds > 0
        ? Math.max(0, Math.min(100, Math.round((remaining / this.grant.ttlSeconds) * 100)))
        : 0;
    return Object.freeze({
      remainingSeconds: remaining,
      totalTtlSeconds: this.grant.ttlSeconds,
      expiresAt: this.grant.expiresAt,
      isExpired: expired,
      percentRemaining: pct,
    });
  }

  public isExpired(nowSecOverride?: number): boolean {
    if (!this.grant) return true;
    return this.grant.revoked || isSessionExpired(this.grant, this.nowSec(nowSecOverride));
  }

  public isActive(nowSecOverride?: number): boolean {
    return Boolean(this.grant && this.sessionKeypair && !this.isExpired(nowSecOverride));
  }

  public canPerform(actionBit: number, nowSecOverride?: number): boolean {
    if (!this.grant || !this.sessionKeypair) return false;
    return canExecuteAction(this.grant, actionBit, this.nowSec(nowSecOverride));
  }

  public listAllowedActions(): readonly SessionActionName[] {
    if (!this.grant || this.grant.revoked) return Object.freeze([]);
    return this.grant.allowedActions;
  }

  public getSnapshot(nowSecOverride?: number): ArcadeSessionSnapshot {
    const ttl = this.getTtlStatus(nowSecOverride);
    const active = Boolean(this.grant && this.sessionKeypair && !ttl.isExpired);
    return Object.freeze({
      active,
      mode: this.mode,
      hudBadge: DEVNET_SANDBOX_HUD_BADGE,
      cluster: this.cluster,
      rpcUrl: this.rpcUrl,
      grant: this.grant,
      remainingTtlSeconds: ttl.remainingSeconds,
      ttlPercentRemaining: ttl.percentRemaining,
      allowedActions: active && this.grant ? this.grant.allowedActions : Object.freeze([]),
      nextNonce: this.nextNonce,
      actionsSigned: this.actionsSigned,
      bootstrapDurationMs: this.bootstrapDurationMs,
      withinOnboardingBudget: this.bootstrapDurationMs < ARCADE_ONBOARDING_TARGET_MS,
      revoked: Boolean(this.grant?.revoked),
    });
  }

  /**
   * Creates and signs a gasless gameplay action envelope with an auto-incrementing
   * monotonic nonce using the in-memory ephemeral session key.
   */
  public async signGameplayAction(
    actionBit: number,
    payload?: unknown,
    nowSecOverride?: number,
  ): Promise<SessionActionEnvelope> {
    const now = this.nowSec(nowSecOverride);
    if (!this.grant || !this.sessionKeypair) {
      throw new SessionKeyError(
        'SESSION_REVOKED',
        'No active Devnet arcade session; call bootstrapArcadeSession() first.',
      );
    }
    if (this.grant.revoked) {
      throw new SessionKeyError('SESSION_REVOKED', 'Arcade session has been revoked.');
    }
    if (isSessionExpired(this.grant, now)) {
      throw new SessionKeyError('SESSION_EXPIRED', 'Arcade session has expired.');
    }
    if (!canExecuteAction(this.grant, actionBit, now)) {
      throw new SessionKeyError(
        'ACTION_NOT_PERMITTED',
        `Action bit ${actionBit} is not authorized in this Devnet arcade session.`,
      );
    }

    const nonce = this.nextNonce;
    const unsignedEnvelope = createActionEnvelope({
      grant: this.grant,
      actionBit,
      nonce,
      payload,
      issuedAt: now,
    });

    const signed =
      this.hmacSecret !== null
        ? await signActionEnvelope(unsignedEnvelope, {
            scheme: 'hmac-sha256',
            secret: this.hmacSecret,
          })
        : await signActionEnvelope(unsignedEnvelope, {
            scheme: 'ed25519',
            secretKey: this.sessionKeypair.secretKey,
          });

    this.nextNonce += 1;
    this.actionsSigned += 1;
    this.emit();
    return signed;
  }

  /**
   * Registers the current ephemeral session grant with the Devnet Sandbox Relayer API.
   */
  public async registerWithRelayer(
    apiBaseUrl: string,
    fetchImpl: typeof fetch = globalThis.fetch,
  ): Promise<RelayerHttpResult> {
    if (!this.grant || this.grant.revoked) {
      throw new SessionKeyError('SESSION_REVOKED', 'No active session grant to register.');
    }
    const base = validateRelayerApiBaseUrl(apiBaseUrl);
    const response = await fetchImpl(`${base}/api/devnet/session/grant`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        manager: this.grant.manager,
        sessionKey: this.grant.sessionKey,
        actionMask: this.grant.actionMask,
        ttlSeconds: this.grant.ttlSeconds,
        cluster: this.grant.cluster,
        rpcUrl: this.grant.rpcUrl,
        programId: this.grant.programId,
        issuedAt: this.grant.issuedAt,
        maxActions: this.grant.maxActions,
        signatureScheme: this.grant.signatureScheme,
        signature: this.grant.signature,
      }),
    });
    const data = (await response.json()) as Record<string, unknown>;
    return { ok: response.ok, status: response.status, data };
  }

  /**
   * Signs and submits a gasless gameplay action to the Devnet Sandbox Relayer API.
   */
  public async relayGameplayAction(
    apiBaseUrl: string,
    actionBit: number,
    payload?: unknown,
    fetchImpl: typeof fetch = globalThis.fetch,
  ): Promise<RelayerHttpResult> {
    const base = validateRelayerApiBaseUrl(apiBaseUrl);
    const envelope = await this.signGameplayAction(actionBit, payload);
    const response = await fetchImpl(`${base}/api/devnet/session/relay`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        sessionId: envelope.sessionId,
        actionBit: envelope.actionBit,
        nonce: envelope.nonce,
        payload: payload ?? null,
        issuedAt: envelope.issuedAt,
        cluster: envelope.cluster,
        signatureScheme: envelope.signatureScheme,
        signature: envelope.signature,
      }),
    });
    const data = (await response.json()) as Record<string, unknown>;
    return { ok: response.ok, status: response.status, data };
  }

  /**
   * Safely revokes the active session, zero-fills the ephemeral private key bytes in memory,
   * clears any non-secret browser sessionStorage metadata, and notifies subscribers.
   */
  public revokeAndWipe(
    reason: string = 'user_revoked',
    nowSecOverride?: number,
  ): SessionGrant | null {
    const revokedGrant = this.grant
      ? revokeSessionGrant(this.grant, reason, this.nowSec(nowSecOverride))
      : null;

    this.zeroOutKeypair(this.sessionKeypair);
    this.sessionKeypair = null;
    this.hmacSecret = null;
    this.grant = revokedGrant;
    this.nextNonce = 1;
    this.persistPublicMetadata();
    this.emit();
    return revokedGrant;
  }
}

export function createArcadeSessionManager(
  options: ArcadeSessionManagerOptions = {},
): ArcadeSessionManager {
  return new ArcadeSessionManager(options);
}
