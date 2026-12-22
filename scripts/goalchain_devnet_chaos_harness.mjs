#!/usr/bin/env node
/**
 * GoalChain Devnet Chaos & Simulation Harness
 * -------------------------------------------
 * 100% offline, deterministic reliability, economics, and adversarial-security
 * harness for the GoalChain Play Devnet stack (SDK + API + Oracle + Webapp + On-chain math).
 *
 * Suites:
 *   1. Deterministic Fixture Lifecycle Simulation
 *      (create/bet -> settle -> claim / dust sweep / cancel -> refund)
 *      Verifies base-unit conservation, u64 bounds, atomicity, and zero-NaN invariants.
 *   2. Adversarial RPC & Network Fault-Injection Suite
 *      Simulates HTTP 429/503 storms, timeouts, caller aborts, spoofed mainnet genesis
 *      rejection via verifyDevnetConnection, Jito landed-with-err rejection, tip ceilings,
 *      and punycode/IPv6/wss/Unicode mainnet URL injection.
 *   3. API Security Stress Harness
 *      Bursts createBoundedRateLimiter with IPv6 /64 rotation, 2,000-key floods, spoofed
 *      X-Forwarded-For headers, prototype-pollution payloads, ops auth spoofing, and
 *      extended IPv4/IPv6 SSRF webhook URLs; asserts bounded memory and 100% rejection.
 *
 * Guarantees:
 *   - Strictly offline: wraps globalThis.fetch with an isolation guard that throws
 *     OfflineNetworkEscapeError if any unmocked external network request is attempted.
 *   - Strictly devnet/localnet sandbox; zero spend, zero real transactions, zero secret reads.
 *
 * Usage:
 *   node scripts/goalchain_devnet_chaos_harness.mjs [--strict] [--json] [--seed <uint32>] [--fuzz-trials <n>]
 */

import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath, pathToFileURL } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const DEFAULT_ROOT = path.resolve(__dirname, '..');

export const MAX_U64 = 18_446_744_073_709_551_615n;
export const MAX_UINT32 = 0xffff_ffff;
export const BPS_DENOMINATOR = 10_000n;
export const DEFAULT_SEED = 20261222;
export const DEFAULT_FUZZ_TRIALS = 25;
export const MAX_FUZZ_TRIALS = 500;

/**
 * Strictly validates a uint32 seed in [0, 4_294_967_295].
 * Rejects NaN, Infinity, floats, negatives, > uint32::MAX, and non-numbers.
 */
export function normalizeSeed(raw, defaultValue = DEFAULT_SEED) {
  if (raw === undefined) return defaultValue;
  if (typeof raw !== 'number' || !Number.isInteger(raw) || raw < 0 || raw > MAX_UINT32) {
    throw new RangeError(
      `Invalid seed: expected uint32 integer in [0, ${MAX_UINT32}] (got ${String(raw)})`,
    );
  }
  return raw;
}

/**
 * Strictly validates fuzz trial count in [1, MAX_FUZZ_TRIALS].
 * Prevents NaN or <= 0 from silently running 0 trials (false-green).
 */
export function normalizeFuzzTrials(raw, defaultValue = DEFAULT_FUZZ_TRIALS) {
  if (raw === undefined) return defaultValue;
  if (typeof raw !== 'number' || !Number.isInteger(raw) || raw < 1 || raw > MAX_FUZZ_TRIALS) {
    throw new RangeError(
      `Invalid fuzzTrials: expected integer in [1, ${MAX_FUZZ_TRIALS}] (got ${String(raw)})`,
    );
  }
  return raw;
}

/**
 * Thrown whenever code under test attempts an unmocked outbound fetch call.
 */
export class OfflineNetworkEscapeError extends Error {
  constructor(url) {
    super(`Blocked unmocked outbound network call in offline chaos harness: ${String(url)}`);
    this.name = 'OfflineNetworkEscapeError';
    this.code = 'OFFLINE_NETWORK_ESCAPE';
    this.url = String(url);
  }
}

/**
 * Deterministic mulberry32 PRNG for reproducible chaos and fuzz trials.
 * Seed 0 is valid and distinct from seed 1 (mulberry32 has no 0 fixed point).
 */
export function createSeededRng(seed = DEFAULT_SEED) {
  let state = normalizeSeed(seed, DEFAULT_SEED) >>> 0;
  function nextFloat() {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = Math.imul(state ^ (state >>> 15), 1 | state);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4_294_967_296;
  }
  function nextInt(minInclusive, maxInclusive) {
    if (
      !Number.isSafeInteger(minInclusive) ||
      !Number.isSafeInteger(maxInclusive) ||
      maxInclusive < minInclusive
    ) {
      throw new RangeError(`Invalid integer range [${minInclusive}, ${maxInclusive}]`);
    }
    const span = maxInclusive - minInclusive + 1;
    return minInclusive + Math.floor(nextFloat() * span);
  }
  function nextBigInt(minInclusive, maxInclusive) {
    const min = typeof minInclusive === 'bigint' ? minInclusive : BigInt(minInclusive);
    const max = typeof maxInclusive === 'bigint' ? maxInclusive : BigInt(maxInclusive);
    if (max < min) throw new RangeError(`Invalid BigInt range [${min}, ${max}]`);
    const span = max - min + 1n;
    if (span === 1n) return min;
    let bits = 0n;
    let rand = 0n;
    while ((1n << bits) < span) {
      rand = (rand << 32n) | BigInt(Math.floor(nextFloat() * 0x1_0000_0000));
      bits += 32n;
    }
    return min + (rand % span);
  }
  function pick(items) {
    if (!Array.isArray(items) || items.length === 0) {
      throw new RangeError('pick() requires a non-empty array');
    }
    return items[nextInt(0, items.length - 1)];
  }
  return { nextFloat, nextInt, nextBigInt, pick };
}

/**
 * Deterministic virtual clock (milliseconds & Unix seconds) with zero wall-clock drift.
 */
export function createMockClock(initialMs = 1_798_000_000_000) {
  if (typeof initialMs !== 'number' || !Number.isFinite(initialMs) || initialMs < 0) {
    throw new RangeError(`createMockClock requires finite non-negative initialMs (got ${initialMs})`);
  }
  let currentMs = initialMs;
  return {
    now: () => currentMs,
    unixSeconds: () => Math.floor(currentMs / 1000),
    advanceMs: (deltaMs) => {
      if (typeof deltaMs !== 'number' || !Number.isFinite(deltaMs) || deltaMs < 0) {
        throw new RangeError(`advanceMs requires finite non-negative delta (got ${deltaMs})`);
      }
      currentMs += deltaMs;
      return currentMs;
    },
    advanceSeconds: (deltaSec) => {
      if (typeof deltaSec !== 'number' || !Number.isFinite(deltaSec) || deltaSec < 0) {
        throw new RangeError(`advanceSeconds requires finite non-negative delta (got ${deltaSec})`);
      }
      currentMs += Math.floor(deltaSec * 1000);
      return currentMs;
    },
    setMs: (ms) => {
      if (typeof ms !== 'number' || !Number.isFinite(ms) || ms < 0) {
        throw new RangeError(`setMs requires finite non-negative timestamp (got ${ms})`);
      }
      currentMs = ms;
      return currentMs;
    },
  };
}

/**
 * Installs a strict offline fetch transport guard for the duration of `fn`.
 * If `handler` is null or returns `undefined` for an unmocked URL, throws OfflineNetworkEscapeError.
 */
export async function withOfflineTransportGuard(handler, fn, tracker = null) {
  const originalFetch = globalThis.fetch;
  const stats = tracker ?? {
    externalCallsAttempted: 0,
    externalCallsBlocked: 0,
    mockedCallsHandled: 0,
  };

  globalThis.fetch = async (input, init) => {
    const urlStr =
      typeof input === 'string'
        ? input
        : input instanceof URL
          ? input.toString()
          : input && typeof input === 'object' && 'url' in input
            ? String(input.url)
            : String(input);

    if (typeof handler === 'function') {
      const result = await handler(urlStr, init);
      if (result !== undefined) {
        stats.mockedCallsHandled += 1;
        return result;
      }
    }

    stats.externalCallsAttempted += 1;
    stats.externalCallsBlocked += 1;
    throw new OfflineNetworkEscapeError(urlStr);
  };

  try {
    return await fn(stats);
  } finally {
    globalThis.fetch = originalFetch;
  }
}

/**
 * Suppresses noisy module console logs (e.g. [Jito Bundle] warnings during fault injection)
 * so `--json` stdout stays strictly valid JSON while preserving captured diagnostics.
 */
async function withCapturedConsole(fn) {
  const captured = [];
  const origLog = console.log;
  const origWarn = console.warn;
  const origError = console.error;
  console.log = (...args) => captured.push({ level: 'log', message: args.map(String).join(' ') });
  console.warn = (...args) => captured.push({ level: 'warn', message: args.map(String).join(' ') });
  console.error = (...args) => captured.push({ level: 'error', message: args.map(String).join(' ') });
  try {
    const value = await fn();
    return { value, captured };
  } finally {
    console.log = origLog;
    console.warn = origWarn;
    console.error = origError;
  }
}

/**
 * Pure BigInt base-unit parser mirroring goalchain_webapp/src/lib/goalchainClient.ts
 * (`parseAmountToBaseUnits`) with strict Solana u64::MAX enforcement.
 */
export function parseDecimalToBaseUnitsU64(amountUi, decimals = 6) {
  if (typeof amountUi !== 'string') {
    throw new RangeError('amountUi must be a numeric string');
  }
  if (!Number.isInteger(decimals) || decimals < 0 || decimals > 18) {
    throw new RangeError(`Invalid token decimals: ${decimals}`);
  }
  const normalized = amountUi.trim().replace(',', '.');
  if (!/^\d+(\.\d+)?$/.test(normalized)) {
    throw new RangeError(`Invalid decimal amount: "${amountUi}"`);
  }
  const [whole, frac = ''] = normalized.split('.');
  const fracPadded = (frac + '0'.repeat(decimals)).slice(0, decimals);
  const rawDigits = `${whole}${fracPadded}`.replace(/^0+/, '') || '0';
  const amount = BigInt(rawDigits);
  if (amount > MAX_U64) {
    throw new RangeError(`Amount ${amount.toString()} exceeds Solana u64::MAX (${MAX_U64.toString()})`);
  }
  return amount;
}

function assertU64(value, label) {
  if (typeof value !== 'bigint') {
    throw new Error(`Invariant violation (${label}): expected bigint, got ${typeof value}`);
  }
  if (value < 0n || value > MAX_U64) {
    throw new Error(`Invariant violation (${label}): ${value.toString()} outside u64 [0, ${MAX_U64.toString()}]`);
  }
}

function assertFiniteMetric(value, label) {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    throw new Error(`Invariant violation (${label}): non-finite numeric metric (${String(value)})`);
  }
  if (value < 0) {
    throw new Error(`Invariant violation (${label}): negative numeric metric (${String(value)})`);
  }
}

/**
 * Pure invariant checker over a FixtureLedgerSimulator snapshot.
 * Exported so unit tests can inject corrupted ledgers and prove violations are caught.
 */
export function assertLedgerInvariants(snapshot) {
  if (!snapshot || typeof snapshot !== 'object' || !snapshot.users || !snapshot.fixtures) {
    throw new Error('Invariant violation (snapshot): malformed ledger snapshot');
  }
  assertU64(snapshot.initialTotalSupply, 'initialTotalSupply');
  assertU64(snapshot.treasuryBalance, 'treasuryBalance');
  assertU64(snapshot.jackpotBalance, 'jackpotBalance');
  assertU64(snapshot.burnedSupply, 'burnedSupply');

  let userSum = 0n;
  for (const [user, bal] of Object.entries(snapshot.users)) {
    assertU64(bal, `user:${user}`);
    userSum += bal;
  }

  let vaultSum = 0n;
  for (const [matchId, fx] of Object.entries(snapshot.fixtures)) {
    assertU64(fx.poolA, `fixture:${matchId}:poolA`);
    assertU64(fx.poolB, `fixture:${matchId}:poolB`);
    assertU64(fx.poolDraw, `fixture:${matchId}:poolDraw`);
    assertU64(fx.vaultBalance, `fixture:${matchId}:vaultBalance`);
    assertU64(fx.totalClaimed, `fixture:${matchId}:totalClaimed`);
    assertU64(fx.totalRefunded, `fixture:${matchId}:totalRefunded`);
    assertU64(fx.totalDustSwept, `fixture:${matchId}:totalDustSwept`);

    const totalPool = fx.poolA + fx.poolB + fx.poolDraw;
    assertU64(totalPool, `fixture:${matchId}:totalPool`);
    if (fx.totalClaimed > 0n && fx.totalRefunded > 0n) {
      throw new Error(
        `Invariant violation (fixture:${matchId}): mutually exclusive outflows (totalClaimed=${fx.totalClaimed}, totalRefunded=${fx.totalRefunded})`,
      );
    }
    if (fx.totalClaimed > totalPool) {
      throw new Error(
        `Invariant violation (fixture:${matchId}): totalClaimed (${fx.totalClaimed}) > totalPool (${totalPool})`,
      );
    }
    if (fx.totalRefunded > totalPool) {
      throw new Error(
        `Invariant violation (fixture:${matchId}): totalRefunded (${fx.totalRefunded}) > totalPool (${totalPool})`,
      );
    }
    const accountedVaultOut = fx.totalClaimed + fx.totalRefunded + fx.totalDustSwept;
    if ((fx.status === 'Upcoming' || fx.status === 'Live') && accountedVaultOut > 0n) {
      throw new Error(
        `Invariant violation (fixture:${matchId}): outflows (${accountedVaultOut}) recorded while fixture status is ${fx.status}`,
      );
    }
    if (
      fx.status === 'Completed' &&
      fx.winner !== 'TeamA' &&
      fx.winner !== 'TeamB' &&
      fx.winner !== 'Draw'
    ) {
      throw new Error(
        `Invariant violation (fixture:${matchId}): Completed fixture missing valid winner (${String(fx.winner)})`,
      );
    }
    if (accountedVaultOut > totalPool) {
      throw new Error(
        `Invariant violation (fixture:${matchId}): vault outflows (${accountedVaultOut}) > totalPool (${totalPool})`,
      );
    }
    const expectedVault = totalPool - accountedVaultOut;
    if (fx.vaultBalance !== expectedVault) {
      throw new Error(
        `Invariant violation (fixture:${matchId}): vaultBalance (${fx.vaultBalance}) != expected (${expectedVault})`,
      );
    }
    vaultSum += fx.vaultBalance;

    if (fx.telemetry) {
      for (const [k, v] of Object.entries(fx.telemetry)) {
        assertFiniteMetric(v, `fixture:${matchId}:telemetry.${k}`);
      }
    }
  }

  const conservedTotal =
    userSum + vaultSum + snapshot.treasuryBalance + snapshot.jackpotBalance + snapshot.burnedSupply;

  if (conservedTotal !== snapshot.initialTotalSupply) {
    throw new Error(
      `Base-unit conservation violation: accounted=${conservedTotal.toString()} != initial=${snapshot.initialTotalSupply.toString()} (delta=${(conservedTotal - snapshot.initialTotalSupply).toString()})`,
    );
  }

  return {
    conserved: true,
    userSum,
    vaultSum,
    treasuryBalance: snapshot.treasuryBalance,
    jackpotBalance: snapshot.jackpotBalance,
    burnedSupply: snapshot.burnedSupply,
    totalSupply: conservedTotal,
  };
}

/**
 * Exact off-chain deterministic mirror of GoalChain's Anchor Fixture parimutuel state machine
 * (`goalchain_program/programs/goalchain_program/src/lib.rs`).
 */
export class FixtureLedgerSimulator {
  constructor({ config = {}, clock = createMockClock(), initialAccounts = {} } = {}) {
    const feeBps = BigInt(config.feeBps ?? 100);
    const feeBurnBps = BigInt(config.feeBurnBps ?? 4000);
    const feeJackpotBps = BigInt(config.feeJackpotBps ?? 4000);
    const cutoffBufferSeconds = Number(config.cutoffBufferSeconds ?? 300);

    if (feeBps < 0n || feeBps > 100n) {
      throw new Error(`InvalidConfig: feeBps (${feeBps}) exceeds MAX_FEE_BPS (100)`);
    }
    if (feeBurnBps < 0n || feeJackpotBps < 0n || feeBurnBps + feeJackpotBps > BPS_DENOMINATOR) {
      throw new Error('InvalidConfig: feeBurnBps + feeJackpotBps exceeds 10_000');
    }
    if (!Number.isInteger(cutoffBufferSeconds) || cutoffBufferSeconds < 0 || cutoffBufferSeconds > 24 * 60 * 60) {
      throw new Error('InvalidConfig: cutoffBufferSeconds must be an integer in [0, 86400]');
    }

    this.config = { feeBps, feeBurnBps, feeJackpotBps, cutoffBufferSeconds };
    this.clock = clock;
    this.users = new Map();
    this.fixtures = new Map();
    this.bets = new Map(); // key: `${matchId}::${user}`
    this.treasuryBalance = 0n;
    this.jackpotBalance = 0n;
    this.burnedSupply = 0n;

    let supply = 0n;
    for (const [user, rawBal] of Object.entries(initialAccounts)) {
      const bal = typeof rawBal === 'bigint' ? rawBal : BigInt(rawBal);
      assertU64(bal, `initialAccount:${user}`);
      this.users.set(user, bal);
      supply += bal;
    }
    assertU64(supply, 'initialTotalSupply');
    this.initialTotalSupply = supply;
  }

  createFixture({ matchId, teamA, teamB, startTimestamp }) {
    if (!matchId || typeof matchId !== 'string') throw new Error('InvalidMatchId');
    if (this.fixtures.has(matchId)) throw new Error(`FixtureAlreadyExists: ${matchId}`);
    if (
      !Number.isSafeInteger(startTimestamp) ||
      startTimestamp <= 0 ||
      startTimestamp < this.config.cutoffBufferSeconds
    ) {
      throw new Error('InvalidStartTimestamp');
    }
    const fx = {
      matchId,
      teamA: String(teamA || 'Team A'),
      teamB: String(teamB || 'Team B'),
      startTimestamp,
      poolA: 0n,
      poolB: 0n,
      poolDraw: 0n,
      vaultBalance: 0n,
      totalClaimed: 0n,
      totalRefunded: 0n,
      totalDustSwept: 0n,
      status: 'Upcoming',
      winner: null,
    };
    this.fixtures.set(matchId, fx);
    this.assertInvariants();
    return fx;
  }

  placeBet({ matchId, user, prediction, amount }) {
    const fx = this.fixtures.get(matchId);
    if (!fx) throw new Error(`FixtureNotFound: ${matchId}`);
    if (!user || typeof user !== 'string') throw new Error('InvalidUser');
    if (fx.status !== 'Upcoming') throw new Error('BettingClosed');

    const cutoffTs = fx.startTimestamp - this.config.cutoffBufferSeconds;
    if (this.clock.unixSeconds() > cutoffTs) {
      throw new Error('BettingClosed');
    }

    if (typeof amount !== 'bigint' || amount <= 0n) {
      throw new Error('InvalidBetAmount');
    }
    if (amount > MAX_U64) {
      throw new Error('MathOverflow');
    }
    if (prediction !== 'TeamA' && prediction !== 'TeamB' && prediction !== 'Draw') {
      throw new Error(`InvalidPrediction: ${String(prediction)}`);
    }

    const betKey = `${matchId}::${user}`;
    if (this.bets.has(betKey)) {
      throw new Error('BetAlreadyExists');
    }

    const nextPoolA = prediction === 'TeamA' ? fx.poolA + amount : fx.poolA;
    const nextPoolB = prediction === 'TeamB' ? fx.poolB + amount : fx.poolB;
    const nextPoolDraw = prediction === 'Draw' ? fx.poolDraw + amount : fx.poolDraw;
    const nextTotalPool = nextPoolA + nextPoolB + nextPoolDraw;

    // Atomic u64 overflow check BEFORE balance debit / state mutation (mirrors Anchor lib.rs checked_add order)
    if (nextPoolA > MAX_U64 || nextPoolB > MAX_U64 || nextPoolDraw > MAX_U64 || nextTotalPool > MAX_U64) {
      throw new Error('MathOverflow');
    }

    const userBal = this.users.get(user) ?? 0n;
    if (userBal < amount) {
      throw new Error('InsufficientUserBalance');
    }

    this.users.set(user, userBal - amount);
    fx.poolA = nextPoolA;
    fx.poolB = nextPoolB;
    fx.poolDraw = nextPoolDraw;
    fx.vaultBalance += amount;

    const bet = {
      owner: user,
      matchId,
      amount,
      prediction,
      betTimestamp: this.clock.unixSeconds(),
      claimed: false,
    };
    this.bets.set(betKey, bet);
    this.assertInvariants();
    return bet;
  }

  updateFixtureStatus({ matchId, status, winner = null }) {
    const fx = this.fixtures.get(matchId);
    if (!fx) throw new Error(`FixtureNotFound: ${matchId}`);
    if (!['Upcoming', 'Live', 'Completed', 'Cancelled'].includes(status)) {
      throw new Error(`InvalidMatchStatus: ${String(status)}`);
    }
    if (fx.totalClaimed > 0n || fx.totalRefunded > 0n || fx.totalDustSwept > 0n) {
      throw new Error('FixtureAlreadySettled');
    }
    if (fx.status === 'Cancelled' && status !== 'Cancelled') {
      throw new Error('InvalidStatusTransition');
    }
    if (fx.status === 'Completed' && (status === 'Upcoming' || status === 'Live')) {
      throw new Error('InvalidStatusTransition');
    }
    if (status === 'Completed') {
      if (winner !== 'TeamA' && winner !== 'TeamB' && winner !== 'Draw') {
        throw new Error('NoWinnerDeclared');
      }
    } else if (winner !== null) {
      throw new Error('UnexpectedWinnerForStatus');
    }
    fx.status = status;
    fx.winner = winner;
    this.assertInvariants();
    return fx;
  }

  claimBetPayout({ matchId, user }) {
    const fx = this.fixtures.get(matchId);
    if (!fx) throw new Error(`FixtureNotFound: ${matchId}`);
    const bet = this.bets.get(`${matchId}::${user}`);
    if (!bet) throw new Error(`BetNotFound: ${user}`);

    if (fx.status === 'Cancelled') throw new Error('UseRefundForCancelledFixture');
    if (fx.status !== 'Completed') throw new Error('MatchNotFinished');
    if (bet.claimed) throw new Error('AlreadyClaimed');
    if (!fx.winner) throw new Error('NoWinnerDeclared');
    if (bet.prediction !== fx.winner) throw new Error('NotAWinner');

    const winningPool =
      fx.winner === 'TeamA' ? fx.poolA : fx.winner === 'TeamB' ? fx.poolB : fx.poolDraw;
    if (winningPool <= 0n) throw new Error('InvalidPool');

    const totalPool = fx.poolA + fx.poolB + fx.poolDraw;
    if (totalPool > MAX_U64) throw new Error('MathOverflow');

    // Exact Rust u128 intermediate math from goalchain_program/src/lib.rs
    const grossUserShare = (bet.amount * totalPool) / winningPool;
    if (grossUserShare > MAX_U64) throw new Error('MathOverflow');

    const userFee = (grossUserShare * this.config.feeBps) / BPS_DENOMINATOR;
    const burnAmount = (userFee * this.config.feeBurnBps) / BPS_DENOMINATOR;
    const jackpotAmount = (userFee * this.config.feeJackpotBps) / BPS_DENOMINATOR;
    const treasuryAmount = userFee - burnAmount - jackpotAmount;
    const userNetShare = grossUserShare - userFee;

    if (fx.vaultBalance < grossUserShare) throw new Error('InsufficientVaultBalance');
    if (fx.totalClaimed + grossUserShare > totalPool) throw new Error('InsufficientVaultBalance');

    // Checks-effects-interactions order: mark claimed before balance updates
    bet.claimed = true;
    fx.totalClaimed += grossUserShare;
    fx.vaultBalance -= grossUserShare;

    this.users.set(user, (this.users.get(user) ?? 0n) + userNetShare);
    this.treasuryBalance += treasuryAmount;
    this.jackpotBalance += jackpotAmount;
    this.burnedSupply += burnAmount;

    this.assertInvariants();
    return {
      grossUserShare,
      userNetShare,
      userFee,
      burnAmount,
      jackpotAmount,
      treasuryAmount,
    };
  }

  refundBet({ matchId, user }) {
    const fx = this.fixtures.get(matchId);
    if (!fx) throw new Error(`FixtureNotFound: ${matchId}`);
    const bet = this.bets.get(`${matchId}::${user}`);
    if (!bet) throw new Error(`BetNotFound: ${user}`);

    if (fx.status !== 'Cancelled') throw new Error('FixtureNotCancelled');
    if (bet.claimed) throw new Error('AlreadyClaimed');
    if (fx.vaultBalance < bet.amount) throw new Error('InsufficientVaultBalance');

    bet.claimed = true;
    fx.totalRefunded += bet.amount;
    fx.vaultBalance -= bet.amount;
    this.users.set(user, (this.users.get(user) ?? 0n) + bet.amount);

    this.assertInvariants();
    return { refundedAmount: bet.amount };
  }

  sweepFixtureDust({ matchId }) {
    const fx = this.fixtures.get(matchId);
    if (!fx) throw new Error(`FixtureNotFound: ${matchId}`);
    if (fx.status !== 'Completed' && fx.status !== 'Cancelled') {
      throw new Error('MatchNotFinished');
    }
    const dust = fx.vaultBalance;
    if (dust === 0n) return { sweptDust: 0n };

    fx.vaultBalance = 0n;
    fx.totalDustSwept += dust;
    this.treasuryBalance += dust;
    this.assertInvariants();
    return { sweptDust: dust };
  }

  computeTelemetry(matchId) {
    const fx = this.fixtures.get(matchId);
    if (!fx) throw new Error(`FixtureNotFound: ${matchId}`);
    const totalPool = fx.poolA + fx.poolB + fx.poolDraw;
    // Use BigInt scaling (bps) before Number conversion so near-u64::MAX pools never produce NaN/Infinity
    const pct = (part) => (totalPool === 0n ? 0 : Number((part * 10_000n) / totalPool) / 100);
    const impliedOdds = (part) => (part === 0n ? 0 : Number((totalPool * 10_000n) / part) / 10_000);
    const settlementRatio = totalPool === 0n
      ? 0
      : Number(((fx.totalClaimed + fx.totalRefunded + fx.totalDustSwept) * 10_000n) / totalPool) / 10_000;

    return {
      poolAPct: pct(fx.poolA),
      poolBPct: pct(fx.poolB),
      poolDrawPct: pct(fx.poolDraw),
      impliedOddsA: impliedOdds(fx.poolA),
      impliedOddsB: impliedOdds(fx.poolB),
      impliedOddsDraw: impliedOdds(fx.poolDraw),
      settlementRatio,
    };
  }

  snapshot() {
    const users = Object.create(null);
    for (const [u, bal] of this.users.entries()) {
      users[u] = bal;
    }
    const fixtures = Object.create(null);
    for (const [id, fx] of this.fixtures.entries()) {
      fixtures[id] = {
        ...fx,
        telemetry: this.computeTelemetry(id),
      };
    }
    return {
      initialTotalSupply: this.initialTotalSupply,
      treasuryBalance: this.treasuryBalance,
      jackpotBalance: this.jackpotBalance,
      burnedSupply: this.burnedSupply,
      users,
      fixtures,
    };
  }

  assertInvariants() {
    return assertLedgerInvariants(this.snapshot());
  }
}

/**
 * Loads real GoalChain packages from the repository workspace (offline, no network).
 */
export async function loadGoalchainModules(rootDir = DEFAULT_ROOT) {
  const resolvedRoot = path.resolve(rootDir);
  const sdkEntry = path.join(resolvedRoot, 'goalchain-sdk/dist/index.js');
  const apiDistSecurity = path.join(resolvedRoot, 'goalchain_api/dist/security.js');
  const apiSrcSecurity = path.join(resolvedRoot, 'goalchain_api/src/security.ts');
  const oraclePkgJson = path.join(resolvedRoot, 'goalchain_oracle/package.json');
  const jitoEntry = path.join(resolvedRoot, 'goalchain_oracle/dist/jitoBundle.js');
  const oracleServiceEntry = path.join(resolvedRoot, 'goalchain_oracle/dist/OracleService.js');
  const priorityFeesEntry = path.join(resolvedRoot, 'goalchain_oracle/dist/priorityFees.js');
  const vaultCrankEntry = path.join(resolvedRoot, 'goalchain_oracle/dist/vault_crank.js');
  const rarityYieldEntry = path.join(resolvedRoot, 'goalchain_oracle/dist/economy/rarityYield.js');
  const simEngineEntry = path.join(resolvedRoot, 'goalchain_webapp/src/workers/sim-engine.ts');
  const canonicalConfigPath = path.join(resolvedRoot, 'docs/ECONOMIC_CANONICAL_CONFIG.json');

  const sdk = await import(pathToFileURL(sdkEntry).href);

  let apiSecurity;
  if (fs.existsSync(apiDistSecurity)) {
    const apiReq = createRequire(path.join(resolvedRoot, 'goalchain_api/package.json'));
    apiSecurity = apiReq(apiDistSecurity);
  } else {
    apiSecurity = await import(pathToFileURL(apiSrcSecurity).href);
  }

  const oracleReq = createRequire(oraclePkgJson);
  const web3 = oracleReq('@solana/web3.js');
  const anchor = oracleReq('@coral-xyz/anchor');

  const [jito, oracleService, priorityFees, vaultCrank, rarityYield, simEngineMod] =
    await Promise.all([
      import(pathToFileURL(jitoEntry).href),
      import(pathToFileURL(oracleServiceEntry).href),
      import(pathToFileURL(priorityFeesEntry).href),
      import(pathToFileURL(vaultCrankEntry).href),
      import(pathToFileURL(rarityYieldEntry).href),
      import(pathToFileURL(simEngineEntry).href),
    ]);

  const canonicalConfig = JSON.parse(fs.readFileSync(canonicalConfigPath, 'utf8'));

  return {
    sdk,
    apiSecurity,
    jito,
    oracleService,
    priorityFees,
    vaultCrank,
    rarityYield,
    SimEngine: simEngineMod.SimEngine,
    web3,
    anchor,
    canonicalConfig,
  };
}

function makeScenarioRunner(networkTracker = null) {
  const scenarios = [];
  let totalAssertions = 0;

  async function runScenario(id, title, fn) {
    const start = performance.now();
    const extBefore = networkTracker ? networkTracker.externalCallsAttempted : 0;
    let scenarioAssertions = 0;
    const check = (condition, message) => {
      scenarioAssertions += 1;
      assert.ok(condition, message);
    };
    try {
      const details = (await fn({ check })) ?? {};
      if (scenarioAssertions === 0) {
        throw new Error(`Scenario "${id}" executed 0 assertions (false-green guard)`);
      }
      if (networkTracker && networkTracker.externalCallsAttempted > extBefore) {
        const delta = networkTracker.externalCallsAttempted - extBefore;
        throw new Error(
          `Scenario "${id}" triggered ${delta} unmocked external network attempt(s) (caught/swallowed escape)`,
        );
      }
      const durationMs = Number((performance.now() - start).toFixed(2));
      totalAssertions += scenarioAssertions;
      scenarios.push({
        id,
        title,
        status: 'PASS',
        assertions: scenarioAssertions,
        durationMs,
        details,
      });
    } catch (err) {
      const durationMs = Number((performance.now() - start).toFixed(2));
      totalAssertions += scenarioAssertions;
      scenarios.push({
        id,
        title,
        status: 'FAIL',
        assertions: scenarioAssertions,
        durationMs,
        error: err instanceof Error ? err.message : String(err),
      });
    }
  }

  function finalize(id, name, startMs) {
    const failed = scenarios.filter((s) => s.status !== 'PASS').length;
    return {
      id,
      name,
      status: failed === 0 && scenarios.length > 0 ? 'PASS' : 'FAIL',
      totalScenarios: scenarios.length,
      passedScenarios: scenarios.length - failed,
      failedScenarios: failed,
      assertions: totalAssertions,
      durationMs: Number((performance.now() - startMs).toFixed(2)),
      scenarios,
    };
  }

  return { runScenario, finalize };
}

function makeSimTeam(id, name, baseSpeed) {
  return {
    id,
    name,
    formation: '4-3-3',
    players: [
      {
        playerId: `${id}_1`,
        name: `${name} GK`,
        speed: baseSpeed - 15,
        shotPower: 85,
        stamina: 235,
        nationId: 1,
        isEliminated: false,
        winStreak: 0,
        hasShieldJersey: false,
      },
      {
        playerId: `${id}_9`,
        name: `${name} FWD`,
        speed: baseSpeed,
        shotPower: 215,
        stamina: 240,
        nationId: 1,
        isEliminated: false,
        winStreak: 2,
        hasShieldJersey: false,
      },
      {
        playerId: `${id}_10`,
        name: `${name} MID`,
        speed: baseSpeed + 5,
        shotPower: 190,
        stamina: 245,
        nationId: 1,
        isEliminated: false,
        winStreak: 1,
        hasShieldJersey: true,
      },
    ],
  };
}

/**
 * SUITE 1: Deterministic Fixture Lifecycle Simulation
 */
export async function runFixtureLifecycleSimulation(options = {}) {
  const startMs = performance.now();
  const seed = normalizeSeed(options.seed, DEFAULT_SEED);
  const fuzzTrials = normalizeFuzzTrials(options.fuzzTrials, DEFAULT_FUZZ_TRIALS);
  const mods = options.modules ?? (await loadGoalchainModules(options.rootDir ?? DEFAULT_ROOT));
  const { canonicalConfig, SimEngine, vaultCrank, rarityYield } = mods;
  const runner = makeScenarioRunner(options.networkTracker ?? null);

  const GCH_LAMPORTS = BigInt(canonicalConfig?.core_parameters?.gch_lamports ?? 1_000_000);
  const MAX_FEE_BPS = BigInt(canonicalConfig?.core_parameters?.max_fee_bps ?? 100);

  // Scenario 1.1: Multi-bettor parimutuel happy path + SimEngine deterministic outcome + dust sweep
  await runner.runScenario(
    'fixture-parimutuel-happy-path-and-dust-sweep',
    'Create/bet -> deterministic SimEngine settle -> claim winners -> sweep dust (exact base-unit conservation)',
    async ({ check }) => {
      // Run real webapp SimEngine twice with same seed to verify deterministic match outcome + zero-NaN
      const simConfig = {
        matchDuration: 45,
        tickRate: 1000,
        eventProbability: 30,
        commentaryInterval: 0,
        seed,
      };
      const home = makeSimTeam('home', 'Neo-Citania FC', 200);
      const away = makeSimTeam('away', 'Solaris United', 192);
      const simA = new SimEngine(simConfig, home, away);
      const simB = new SimEngine(simConfig, home, away);

      let steps = 0;
      let reachedFulltime = false;
      for (let i = 0; i < 6000; i++) {
        const outA = simA.step();
        simB.step();
        steps++;
        if (i % 250 === 0) {
          check(Number.isFinite(outA.state.ballPosition.x), 'ballPosition.x finite');
          check(Number.isFinite(outA.state.ballPosition.y), 'ballPosition.y finite');
          check(Number.isFinite(outA.state.minute), 'match minute finite');
        }
        if (outA.event?.type === 'FULLTIME') {
          reachedFulltime = true;
          break;
        }
      }
      check(reachedFulltime, 'SimEngine reached FULLTIME within step budget');
      const digestA = simA.getReplayDigest();
      const digestB = simB.getReplayDigest();
      check(digestA === digestB, 'SimEngine replay digest must be deterministic across identical seeds');

      const finalState = simA.getState();
      const winner =
        finalState.homeScore > finalState.awayScore
          ? 'TeamA'
          : finalState.awayScore > finalState.homeScore
            ? 'TeamB'
            : 'Draw';

      const clock = createMockClock(1_798_000_000_000);
      // 12 bettors with prime/odd base-unit stakes to force integer-division truncation dust
      const betPlan = [
        ['alice', 'TeamA', 3_333_333n],
        ['bob', 'TeamA', 7_777_777n],
        ['carol', 'TeamA', 1_000_007n],
        ['dave', 'TeamA', 1n],
        ['eve', 'TeamB', 5_555_555n],
        ['frank', 'TeamB', 2_222_223n],
        ['grace', 'TeamB', 999_983n],
        ['heidi', 'TeamB', 4_444_449n],
        ['ivan', 'Draw', 6_666_667n],
        ['judy', 'Draw', 1_234_567n],
        ['karl', 'Draw', 8_888_891n],
        ['lara', 'Draw', 333_331n],
      ];

      const initialAccounts = {};
      for (const [user] of betPlan) {
        initialAccounts[user] = 100n * GCH_LAMPORTS;
      }

      const sim = new FixtureLedgerSimulator({
        config: { feeBps: MAX_FEE_BPS, feeBurnBps: 4000, feeJackpotBps: 4000, cutoffBufferSeconds: 300 },
        clock,
        initialAccounts,
      });

      const matchId = 'WC2026-CHAOS-HAPPY-01';
      sim.createFixture({
        matchId,
        teamA: home.name,
        teamB: away.name,
        startTimestamp: clock.unixSeconds() + 3600,
      });

      for (const [user, prediction, amount] of betPlan) {
        sim.placeBet({ matchId, user, prediction, amount });
      }

      // Dust sweep must be rejected while fixture is Upcoming or Live
      let upcomingSweepBlocked = false;
      try {
        sim.sweepFixtureDust({ matchId });
      } catch (err) {
        upcomingSweepBlocked = err.message === 'MatchNotFinished';
      }
      check(upcomingSweepBlocked, 'sweepFixtureDust on Upcoming fixture must fail with MatchNotFinished');

      // Transition to Live and verify betting closes immediately
      sim.updateFixtureStatus({ matchId, status: 'Live', winner: null });
      let lateBetRejected = false;
      try {
        sim.placeBet({ matchId, user: 'late_user', prediction: 'TeamA', amount: 1000n });
      } catch (err) {
        lateBetRejected = err.message === 'BettingClosed';
      }
      check(lateBetRejected, 'Betting after Live transition must fail with BettingClosed');

      let liveSweepBlocked = false;
      try {
        sim.sweepFixtureDust({ matchId });
      } catch (err) {
        liveSweepBlocked = err.message === 'MatchNotFinished';
      }
      check(liveSweepBlocked, 'sweepFixtureDust on Live fixture must fail with MatchNotFinished');

      // Settle Completed with deterministic SimEngine winner
      sim.updateFixtureStatus({ matchId, status: 'Completed', winner });

      // Post-settlement bet on Completed fixture must fail with BettingClosed
      let postSettleBetRejected = false;
      try {
        sim.placeBet({ matchId, user: 'late_user', prediction: 'TeamA', amount: 1000n });
      } catch (err) {
        postSettleBetRejected = err.message === 'BettingClosed';
      }
      check(postSettleBetRejected, 'Post-settlement bet on Completed fixture must fail with BettingClosed');

      // Refund on Completed fixture must fail
      let refundBlocked = false;
      try {
        sim.refundBet({ matchId, user: 'alice' });
      } catch (err) {
        refundBlocked = err.message === 'FixtureNotCancelled';
      }
      check(refundBlocked, 'refundBet on Completed fixture must fail with FixtureNotCancelled');

      let winnersClaimed = 0;
      let losersRejected = 0;
      for (const [user, prediction] of betPlan) {
        if (prediction === winner) {
          const receipt = sim.claimBetPayout({ matchId, user });
          check(
            receipt.burnAmount + receipt.jackpotAmount + receipt.treasuryAmount === receipt.userFee,
            `Fee split conservation for ${user}`,
          );
          check(
            receipt.userNetShare + receipt.userFee === receipt.grossUserShare,
            `Gross/net payout conservation for ${user}`,
          );
          winnersClaimed++;

          // Double-claim must fail
          let doubleClaimBlocked = false;
          try {
            sim.claimBetPayout({ matchId, user });
          } catch (err) {
            doubleClaimBlocked = err.message === 'AlreadyClaimed';
          }
          check(doubleClaimBlocked, `Double claim for ${user} must fail with AlreadyClaimed`);
        } else {
          let loserBlocked = false;
          try {
            sim.claimBetPayout({ matchId, user });
          } catch (err) {
            loserBlocked = err.message === 'NotAWinner';
          }
          check(loserBlocked, `Losing bettor ${user} must fail with NotAWinner`);
          losersRejected++;
        }
      }

      const preSweepVault = sim.fixtures.get(matchId).vaultBalance;
      const { sweptDust } = sim.sweepFixtureDust({ matchId });
      check(sweptDust === preSweepVault, 'Swept dust must equal remaining vault dust');
      check(sim.fixtures.get(matchId).vaultBalance === 0n, 'Vault must be strictly 0 after dust sweep');
      check(sweptDust < BigInt(winnersClaimed), 'Rounding dust must stay strictly below winner count');

      // Post-settlement status flip must be rejected once payouts/sweeps occurred
      let flipAfterClaimBlocked = false;
      try {
        sim.updateFixtureStatus({ matchId, status: 'Cancelled', winner: null });
      } catch (err) {
        flipAfterClaimBlocked = err.message === 'FixtureAlreadySettled';
      }
      check(flipAfterClaimBlocked, 'Post-settlement status change must fail with FixtureAlreadySettled');

      const finalCheck = sim.assertInvariants();
      check(finalCheck.conserved === true, 'Exact base-unit conservation verified');

      return {
        simSteps: steps,
        replayDigest: digestA,
        score: `${finalState.homeScore}-${finalState.awayScore}`,
        winner,
        winnersClaimed,
        losersRejected,
        sweptDustBaseUnits: sweptDust.toString(),
        burnedBaseUnits: sim.burnedSupply.toString(),
        jackpotBaseUnits: sim.jackpotBalance.toString(),
        treasuryBaseUnits: sim.treasuryBalance.toString(),
      };
    },
  );

  // Scenario 1.2: Cancelled fixture full refund path
  await runner.runScenario(
    'fixture-cancelled-full-refund',
    'Create/bet -> cancel -> block claims -> refund all bettors (zero fee skim, exact restoration)',
    async ({ check }) => {
      const clock = createMockClock(1_798_000_000_000);
      const bettors = [
        ['u1', 'TeamA', 12_345_678n],
        ['u2', 'TeamB', 87_654_321n],
        ['u3', 'Draw', 5_000_001n],
        ['u4', 'TeamA', 1n],
      ];
      const initialAccounts = Object.fromEntries(bettors.map(([u]) => [u, 200n * GCH_LAMPORTS]));

      const sim = new FixtureLedgerSimulator({
        config: { feeBps: 100, feeBurnBps: 4000, feeJackpotBps: 4000, cutoffBufferSeconds: 300 },
        clock,
        initialAccounts,
      });

      const matchId = 'WC2026-CHAOS-CANCEL-02';
      sim.createFixture({
        matchId,
        teamA: 'Aether FC',
        teamB: 'Kestrel XI',
        startTimestamp: clock.unixSeconds() + 3600,
      });

      let expectedTotalPool = 0n;
      for (const [user, prediction, amount] of bettors) {
        sim.placeBet({ matchId, user, prediction, amount });
        expectedTotalPool += amount;
      }

      sim.updateFixtureStatus({ matchId, status: 'Cancelled', winner: null });

      // Post-cancellation bet must fail with BettingClosed
      let postCancelBetBlocked = false;
      try {
        sim.placeBet({ matchId, user: 'u_late', prediction: 'TeamA', amount: 100n });
      } catch (err) {
        postCancelBetBlocked = err.message === 'BettingClosed';
      }
      check(postCancelBetBlocked, 'placeBet on Cancelled fixture must fail with BettingClosed');

      // Claiming on cancelled fixture must fail with UseRefundForCancelledFixture
      let claimBlocked = false;
      try {
        sim.claimBetPayout({ matchId, user: 'u1' });
      } catch (err) {
        claimBlocked = err.message === 'UseRefundForCancelledFixture';
      }
      check(claimBlocked, 'claimBetPayout on Cancelled fixture must fail with UseRefundForCancelledFixture');

      for (const [user, , amount] of bettors) {
        const { refundedAmount } = sim.refundBet({ matchId, user });
        check(refundedAmount === amount, `Exact principal refunded to ${user}`);
        check(sim.users.get(user) === initialAccounts[user], `${user} balance restored to initial`);

        // Double refund must fail
        let doubleRefundBlocked = false;
        try {
          sim.refundBet({ matchId, user });
        } catch (err) {
          doubleRefundBlocked = err.message === 'AlreadyClaimed';
        }
        check(doubleRefundBlocked, `Double refund for ${user} must fail with AlreadyClaimed`);
      }

      const fx = sim.fixtures.get(matchId);
      check(fx.vaultBalance === 0n, 'Cancelled vault drained to exactly 0');
      check(fx.totalRefunded === expectedTotalPool, 'totalRefunded matches exact totalPool');
      check(sim.treasuryBalance === 0n && sim.jackpotBalance === 0n && sim.burnedSupply === 0n, 'Zero fees/burn on refund');

      return { refundedBettors: bettors.length, totalRefundedBaseUnits: fx.totalRefunded.toString() };
    },
  );

  // Scenario 1.3: u64::MAX bounds, overflow atomicity, 128-bit parimutuel math, and decimal parser bounds
  await runner.runScenario(
    'fixture-u64-bounds-and-overflow-guards',
    'Solana u64::MAX boundaries, atomic pool overflow rollback, u128 payout safety, and decimal base-unit limits',
    async ({ check }) => {
      // Decimal-to-base-units u64 parser tests
      check(parseDecimalToBaseUnitsU64('1.5', 6) === 1_500_000n, '1.5 GCH == 1_500_000 base units');
      check(parseDecimalToBaseUnitsU64('18446744073709.551615', 6) === MAX_U64, 'Exact u64::MAX decimal accepted');

      const badAmounts = [
        '18446744073709.551616', // u64::MAX + 1
        '99999999999999999999',
        '-1',
        'NaN',
        'Infinity',
        '1e6',
        '0x10',
        '.',
        '',
        'abc',
      ];
      for (const bad of badAmounts) {
        let threw = false;
        try {
          parseDecimalToBaseUnitsU64(bad, 6);
        } catch {
          threw = true;
        }
        check(threw, `parseDecimalToBaseUnitsU64 rejected invalid/overflow input "${bad}"`);
      }

      // Near-u64::MAX parimutuel ledger (far beyond JS Number.MAX_SAFE_INTEGER = 9e15)
      const clock = createMockClock(1_798_000_000_000);
      const whaleA = MAX_U64 / 3n; // ~6.148e18
      const whaleB = MAX_U64 / 3n; // ~6.148e18
      const overflowExtra = MAX_U64 - (whaleA + whaleB) + 1n; // pushes totalPool > MAX_U64

      const sim = new FixtureLedgerSimulator({
        config: { feeBps: 100, feeBurnBps: 4000, feeJackpotBps: 4000, cutoffBufferSeconds: 60 },
        clock,
        initialAccounts: {
          whale1: whaleA,
          whale2: whaleB,
          whale3: overflowExtra - 1n, // fits within initialTotalSupply <= MAX_U64
        },
      });
      const matchId = 'WC2026-CHAOS-U64-03';
      sim.createFixture({
        matchId,
        teamA: 'Titans',
        teamB: 'Colossus',
        startTimestamp: clock.unixSeconds() + 3600,
      });

      sim.placeBet({ matchId, user: 'whale1', prediction: 'TeamA', amount: whaleA });
      sim.placeBet({ matchId, user: 'whale2', prediction: 'TeamB', amount: whaleB });

      // Attempting a bet that exceeds MAX_U64 directly or overflows totalPool must roll back atomically
      const snapshotBeforeOverflow = sim.fixtures.get(matchId).vaultBalance;
      let overflowRejected = false;
      try {
        sim.placeBet({ matchId, user: 'whale3', prediction: 'Draw', amount: MAX_U64 + 1n });
      } catch (err) {
        overflowRejected = err.message === 'MathOverflow';
      }
      check(overflowRejected, 'u64::MAX + 1n bet rejected with MathOverflow');
      check(
        sim.fixtures.get(matchId).vaultBalance === snapshotBeforeOverflow,
        'Failed overflow bet leaves vault balance untouched (atomicity)',
      );

      // Zero and negative BigInt bets rejected
      for (const badAmt of [0n, -1n, Number.NaN, 1.5]) {
        let rejected = false;
        try {
          sim.placeBet({ matchId, user: 'whale3', prediction: 'Draw', amount: badAmt });
        } catch {
          rejected = true;
        }
        check(rejected, `Invalid bet amount ${String(badAmt)} rejected`);
      }

      // Settle whale1 as winner — grossUserShare = (whaleA * (whaleA + whaleB)) / whaleA === whaleA + whaleB (~1.23e19 > MAX_SAFE_INTEGER!)
      sim.updateFixtureStatus({ matchId, status: 'Completed', winner: 'TeamA' });
      const payout = sim.claimBetPayout({ matchId, user: 'whale1' });
      check(payout.grossUserShare === whaleA + whaleB, '128-bit intermediate math yields exact whale payout');
      check(payout.grossUserShare <= MAX_U64, 'Whale payout stays within u64::MAX');
      sim.sweepFixtureDust({ matchId });
      check(sim.fixtures.get(matchId).vaultBalance === 0n, 'Whale vault fully settled to 0');

      const telemetry = sim.computeTelemetry(matchId);
      for (const [k, v] of Object.entries(telemetry)) {
        check(Number.isFinite(v), `High-magnitude telemetry.${k} is finite (no NaN/Infinity)`);
      }

      // Exact u64::MAX totalPool boundary check: verify real nextTotalPool > MAX_U64 overflow rollback
      // AND verify u128 intermediate never overflows u128::MAX
      const MAX_U128 = (1n << 128n) - 1n;
      const edgeSim = new FixtureLedgerSimulator({
        config: { feeBps: 100, feeBurnBps: 4000, feeJackpotBps: 4000, cutoffBufferSeconds: 60 },
        clock,
        initialAccounts: { maxA: MAX_U64 - 1n, maxB: 1n },
      });
      edgeSim.createFixture({
        matchId: 'WC2026-CHAOS-EXACT-U64MAX',
        teamA: 'MaxA',
        teamB: 'MaxB',
        startTimestamp: clock.unixSeconds() + 3600,
      });
      edgeSim.placeBet({ matchId: 'WC2026-CHAOS-EXACT-U64MAX', user: 'maxA', prediction: 'TeamA', amount: MAX_U64 - 1n });
      edgeSim.placeBet({ matchId: 'WC2026-CHAOS-EXACT-U64MAX', user: 'maxB', prediction: 'TeamB', amount: 1n });

      // Valid u64 bet (1n) on a pool already at MAX_U64 MUST hit checked_add MathOverflow and roll back atomically
      const exactVaultBefore = edgeSim.fixtures.get('WC2026-CHAOS-EXACT-U64MAX').vaultBalance;
      let poolOverflowRejected = false;
      try {
        edgeSim.placeBet({ matchId: 'WC2026-CHAOS-EXACT-U64MAX', user: 'maxC', prediction: 'Draw', amount: 1n });
      } catch (err) {
        poolOverflowRejected = err.message === 'MathOverflow';
      }
      check(poolOverflowRejected, 'Valid 1n bet pushing totalPool past u64::MAX rejected with MathOverflow');
      check(
        edgeSim.fixtures.get('WC2026-CHAOS-EXACT-U64MAX').vaultBalance === exactVaultBefore,
        'Pool overflow rollback leaves exact u64::MAX vault untouched',
      );

      // Verify extreme impliedOdds (MAX_U64 / 1n) telemetry remains finite
      const extremeTelemetry = edgeSim.computeTelemetry('WC2026-CHAOS-EXACT-U64MAX');
      for (const [k, v] of Object.entries(extremeTelemetry)) {
        check(Number.isFinite(v) && v >= 0, `Extreme u64::MAX/1n telemetry.${k} finite and non-negative`);
      }

      check((MAX_U64 - 1n) * MAX_U64 <= MAX_U128, 'Exact u64::MAX pool multiplication stays within Rust u128::MAX');
      edgeSim.updateFixtureStatus({ matchId: 'WC2026-CHAOS-EXACT-U64MAX', status: 'Completed', winner: 'TeamA' });
      const maxPayout = edgeSim.claimBetPayout({ matchId: 'WC2026-CHAOS-EXACT-U64MAX', user: 'maxA' });
      check(maxPayout.grossUserShare === MAX_U64, 'Exact u64::MAX gross payout conserved');
      edgeSim.sweepFixtureDust({ matchId: 'WC2026-CHAOS-EXACT-U64MAX' });
      check(edgeSim.fixtures.get('WC2026-CHAOS-EXACT-U64MAX').vaultBalance === 0n, 'Exact u64::MAX vault settled to 0');

      return {
        whaleTotalPoolBaseUnits: (whaleA + whaleB).toString(),
        whaleNetPayoutBaseUnits: payout.userNetShare.toString(),
        whaleFeeBaseUnits: payout.userFee.toString(),
        exactU64MaxNetPayoutBaseUnits: maxPayout.userNetShare.toString(),
      };
    },
  );

  // Scenario 1.4: Cutoff buffer, undeclared winner, and zero-winner fallback
  await runner.runScenario(
    'fixture-zero-winner-and-cutoff-guards',
    'Clock cutoff enforcement, Completed-without-winner rejection, and zero-winner fallback to refund',
    async ({ check }) => {
      const clock = createMockClock(1_798_000_000_000);
      const sim = new FixtureLedgerSimulator({
        config: { feeBps: 50, feeBurnBps: 4000, feeJackpotBps: 4000, cutoffBufferSeconds: 300 },
        clock,
        initialAccounts: { p1: 10n * GCH_LAMPORTS, p2: 10n * GCH_LAMPORTS },
      });

      const matchId = 'WC2026-CHAOS-CUTOFF-04';
      const startTs = clock.unixSeconds() + 1000;
      sim.createFixture({ matchId, teamA: 'Alpha', teamB: 'Omega', startTimestamp: startTs });

      // Allowed right up to startTs - 300
      clock.setMs((startTs - 300) * 1000);
      sim.placeBet({ matchId, user: 'p1', prediction: 'TeamA', amount: 5n * GCH_LAMPORTS });

      // Blocked 1 second after cutoff
      clock.advanceSeconds(1);
      let cutoffBlocked = false;
      try {
        sim.placeBet({ matchId, user: 'p2', prediction: 'TeamB', amount: 5n * GCH_LAMPORTS });
      } catch (err) {
        cutoffBlocked = err.message === 'BettingClosed';
      }
      check(cutoffBlocked, 'Bet 1s past cutoff buffer rejected with BettingClosed');

      // Completed without declared winner must fail
      let noWinnerBlocked = false;
      try {
        sim.updateFixtureStatus({ matchId, status: 'Completed', winner: null });
      } catch (err) {
        noWinnerBlocked = err.message === 'NoWinnerDeclared';
      }
      check(noWinnerBlocked, 'Completed status without winner rejected with NoWinnerDeclared');

      // Zero-winner case: only TeamA bettors exist, match settles Draw (winningPool == 0)
      sim.updateFixtureStatus({ matchId, status: 'Completed', winner: 'Draw' });
      let loserBlocked = false;
      try {
        sim.claimBetPayout({ matchId, user: 'p1' });
      } catch (err) {
        loserBlocked = err.message === 'NotAWinner';
      }
      check(loserBlocked, 'TeamA bettor cannot claim Draw outcome');

      // Recovery path: operator cancels zero-winner fixture so bettors can recover 100% principal
      sim.updateFixtureStatus({ matchId, status: 'Cancelled', winner: null });
      const { refundedAmount } = sim.refundBet({ matchId, user: 'p1' });
      check(refundedAmount === 5n * GCH_LAMPORTS, 'Zero-winner recovery refund restores 100% principal');
      check(sim.fixtures.get(matchId).vaultBalance === 0n, 'Zero-winner vault cleanly drained');

      return { cutoffBufferSeconds: 300, recoveredBaseUnits: refundedAmount.toString() };
    },
  );

  // Scenario 1.5: Deterministic seeded fuzz trials + Oracle economy zero-NaN invariants
  await runner.runScenario(
    'fixture-seeded-fuzz-and-oracle-economy',
    `${fuzzTrials} seeded randomized fixture lifecycles + Oracle vault_crank & rarityYield zero-NaN invariants`,
    async ({ check }) => {
      const rng = createSeededRng((seed ^ 0x9e3779b9) >>> 0);
      const sides = ['TeamA', 'TeamB', 'Draw'];
      let completedTrials = 0;
      let cancelledTrials = 0;
      let totalBetsPlaced = 0;
      let totalDustSwept = 0n;

      for (let t = 0; t < fuzzTrials; t++) {
        const clock = createMockClock(1_798_100_000_000 + t * 86_400_000);
        const feeBps = rng.nextInt(0, 100);
        const feeBurnBps = rng.nextInt(0, 5000);
        const feeJackpotBps = rng.nextInt(0, 10_000 - feeBurnBps);
        const numBettors = rng.nextInt(3, 14);

        const initialAccounts = {};
        const betSpecs = [];
        for (let i = 0; i < numBettors; i++) {
          const user = `u${t}_${i}`;
          const stake = rng.nextBigInt(1n, 50_000_000n);
          initialAccounts[user] = stake + rng.nextBigInt(0n, 10_000_000n);
          // Ensure at least one bettor per side on first 3 bettors so winners exist in most trials
          const prediction = i < 3 ? sides[i] : rng.pick(sides);
          betSpecs.push({ user, prediction, stake });
        }

        const sim = new FixtureLedgerSimulator({
          config: { feeBps, feeBurnBps, feeJackpotBps, cutoffBufferSeconds: 120 },
          clock,
          initialAccounts,
        });

        const matchId = `FUZZ-${t}`;
        sim.createFixture({
          matchId,
          teamA: 'Home',
          teamB: 'Away',
          startTimestamp: clock.unixSeconds() + 3600,
        });

        for (const spec of betSpecs) {
          sim.placeBet({ matchId, user: spec.user, prediction: spec.prediction, amount: spec.stake });
          totalBetsPlaced++;
        }

        const shouldCancel = rng.nextInt(0, 4) === 0;
        if (shouldCancel) {
          sim.updateFixtureStatus({ matchId, status: 'Cancelled', winner: null });
          for (const spec of betSpecs) {
            sim.refundBet({ matchId, user: spec.user });
          }
          check(sim.fixtures.get(matchId).vaultBalance === 0n, `Fuzz trial ${t} cancelled vault == 0`);
          cancelledTrials++;
        } else {
          const winner = rng.pick(sides);
          sim.updateFixtureStatus({ matchId, status: 'Completed', winner });
          for (const spec of betSpecs) {
            if (spec.prediction === winner) {
              sim.claimBetPayout({ matchId, user: spec.user });
            }
          }
          const { sweptDust } = sim.sweepFixtureDust({ matchId });
          totalDustSwept += sweptDust;
          check(sim.fixtures.get(matchId).vaultBalance === 0n, `Fuzz trial ${t} settled vault == 0`);
          completedTrials++;
        }
      }

      check(
        completedTrials + cancelledTrials === fuzzTrials,
        `Executed exact fuzz trial count (${completedTrials + cancelledTrials} === ${fuzzTrials})`,
      );
      check(totalBetsPlaced >= fuzzTrials * 3, `Placed >= ${fuzzTrials * 3} randomized bets (${totalBetsPlaced})`);

      // Cross-check real Oracle vault_crank & rarityYield zero-NaN / conservation invariants
      const crankPlan = vaultCrank.computeVaultCrankSplit({
        principalSol: 5000,
        currentSol: 5012.5,
        minExcessSol: 0.1,
        buybackShare: 0.6,
        jackpotShare: 0.1,
        reinvestShare: 0.3,
        solPriceUsd: 180,
        gchPriceUsd: 0.01,
      });
      check(crankPlan.shouldExecute === true, 'vault_crank split executes above threshold');
      check(
        Math.abs(crankPlan.buybackSol + crankPlan.jackpotSol + crankPlan.reinvestSol - crankPlan.excessSol) < 1e-9,
        'vault_crank split conserves excessSol',
      );
      check(Number.isFinite(crankPlan.estimatedGchBurned), 'vault_crank estimatedGchBurned finite');

      let nanCrankRejected = false;
      try {
        vaultCrank.computeVaultCrankSplit({
          principalSol: Number.NaN,
          currentSol: 5010,
          minExcessSol: 0.1,
          buybackShare: 0.6,
          jackpotShare: 0.1,
          reinvestShare: 0.3,
          solPriceUsd: 180,
          gchPriceUsd: 0.01,
        });
      } catch (err) {
        nanCrankRejected = err instanceof RangeError;
      }
      check(nanCrankRejected, 'vault_crank rejects NaN principalSol with RangeError');

      check(Number.isFinite(rarityYield.tieredPotionBurnGch(Number.NaN)), 'rarityYield NaN burn stays finite');
      check(
        Number.isFinite(rarityYield.calculateDynamicPackPrice([{ rarity: 'mythic' }], Number.NaN)),
        'rarityYield NaN pack price stays finite',
      );

      return {
        fuzzTrials,
        completedTrials,
        cancelledTrials,
        totalBetsPlaced,
        totalDustSweptBaseUnits: totalDustSwept.toString(),
      };
    },
  );

  return runner.finalize('fixture-lifecycle', 'Deterministic Fixture Lifecycle Simulation', startMs);
}

/**
 * SUITE 2: Adversarial RPC & Network Fault-Injection Suite
 */
export async function runAdversarialRpcFaultSuite(options = {}) {
  const startMs = performance.now();
  const mods = options.modules ?? (await loadGoalchainModules(options.rootDir ?? DEFAULT_ROOT));
  const deps = {
    sdk: options.deps?.sdk ?? mods.sdk,
    jito: options.deps?.jito ?? mods.jito,
    oracleService: options.deps?.oracleService ?? mods.oracleService,
    priorityFees: options.deps?.priorityFees ?? mods.priorityFees,
    web3: options.deps?.web3 ?? mods.web3,
    anchor: options.deps?.anchor ?? mods.anchor,
  };
  const tracker = options.networkTracker ?? {
    externalCallsAttempted: 0,
    externalCallsBlocked: 0,
    mockedCallsHandled: 0,
  };

  const runner = makeScenarioRunner(tracker);

  // Scenario 2.1: HTTP 429/503 storm & recovery via fetchWithTimeoutAndRetry
  await runner.runScenario(
    'rpc-http-429-503-storm-and-recovery',
    'HTTP 429/503 transient storms recover cleanly, drain intermediate bodies, and never retry 400/403',
    async ({ check }) => {
      const { fetchWithTimeoutAndRetry } = deps.sdk;
      let calls = 0;
      let cancelledBodies = 0;
      const retryAttempts = [];

      const makeMockResp = (status, bodyText) => ({
        ok: status >= 200 && status < 300,
        status,
        statusText: status === 429 ? 'Too Many Requests' : status === 503 ? 'Service Unavailable' : 'OK',
        body: {
          cancel: async () => {
            cancelledBodies += 1;
          },
        },
        text: async () => bodyText,
        json: async () => JSON.parse(bodyText),
      });

      const res = await withOfflineTransportGuard(
        async (url) => {
          if (url !== 'https://api.devnet.solana.com/chaos-429') return undefined;
          calls += 1;
          if (calls === 1) return makeMockResp(429, '{"error":"rate_limited"}');
          if (calls === 2) return makeMockResp(503, '{"error":"rpc_overloaded"}');
          if (calls === 3) return makeMockResp(503, '{"error":"upstream_timeout"}');
          return makeMockResp(200, '{"jsonrpc":"2.0","result":"ok"}');
        },
        () =>
          fetchWithTimeoutAndRetry(
            'https://api.devnet.solana.com/chaos-429',
            { timeoutMs: 500 },
            {
              maxRetries: 4,
              baseDelayMs: 1,
              maxDelayMs: 4,
              onRetry: (attempt) => retryAttempts.push(attempt),
            },
          ),
        tracker,
      );

      check(res.status === 200, 'Recovered with HTTP 200 after 429 -> 503 -> 503');
      check(calls === 4, `Expected 4 total attempts, got ${calls}`);
      check(retryAttempts.length === 3, `Expected 3 retries logged, got ${retryAttempts.length}`);
      check(cancelledBodies === 3, `All 3 discarded intermediate response bodies cancelled (${cancelledBodies})`);

      // Exhausted 503 storm returns final 503 Response cleanly
      let exhaustedCalls = 0;
      const exhausted = await withOfflineTransportGuard(
        async (url) => {
          if (url !== 'https://api.devnet.solana.com/chaos-exhaust') return undefined;
          exhaustedCalls += 1;
          return makeMockResp(exhaustedCalls === 1 ? 429 : 503, '{"error":"down"}');
        },
        () =>
          fetchWithTimeoutAndRetry(
            'https://api.devnet.solana.com/chaos-exhaust',
            { timeoutMs: 500 },
            { maxRetries: 2, baseDelayMs: 1, maxDelayMs: 3 },
          ),
        tracker,
      );
      check(exhausted.status === 503, 'Exhausted storm preserves final 503 status');
      check(exhaustedCalls === 3, 'Exhausted storm executed 1 initial + 2 retries');

      // Non-retryable 400 fails immediately on attempt 1
      let badReqCalls = 0;
      const badReq = await withOfflineTransportGuard(
        async (url) => {
          if (url !== 'https://api.devnet.solana.com/chaos-400') return undefined;
          badReqCalls += 1;
          return makeMockResp(400, '{"error":"bad_request"}');
        },
        () =>
          fetchWithTimeoutAndRetry(
            'https://api.devnet.solana.com/chaos-400',
            { timeoutMs: 500 },
            { maxRetries: 3, baseDelayMs: 1, maxDelayMs: 4 },
          ),
        tracker,
      );
      check(badReq.status === 400 && badReqCalls === 1, 'HTTP 400 is not retried');

      return { recoveryAttempts: calls, cancelledBodies, exhaustedCalls, badReqCalls };
    },
  );

  // Scenario 2.2: Timeout injection, AbortSignal wakeup, and retry edge cases
  await runner.runScenario(
    'rpc-timeout-abort-and-malformed-retry-faults',
    'Hung-socket timeout -> RequestTimeoutError recovery, AbortSignal cancellation, circular cause & NaN backoff safety',
    async ({ check }) => {
      const {
        fetchWithTimeout,
        fetchWithTimeoutAndRetry,
        RequestTimeoutError,
        isRetryableError,
        computeBackoffDelay,
        retryWithBackoff,
      } = deps.sdk;

      // 1. Hung socket triggers retryable RequestTimeoutError (ETIMEDOUT)
      let timeoutErr = null;
      await withOfflineTransportGuard(
        (url, init) => {
          if (url !== 'https://api.devnet.solana.com/chaos-hang') return undefined;
          return new Promise((_resolve, reject) => {
            init?.signal?.addEventListener('abort', () => {
              reject(init.signal.reason ?? new DOMException('Aborted', 'AbortError'));
            });
          });
        },
        async () => {
          try {
            await fetchWithTimeout('https://api.devnet.solana.com/chaos-hang', { timeoutMs: 20 });
          } catch (err) {
            timeoutErr = err;
          }
        },
        tracker,
      );
      check(timeoutErr instanceof RequestTimeoutError, 'Hung socket throws RequestTimeoutError');
      check(timeoutErr?.code === 'ETIMEDOUT', 'RequestTimeoutError sets ETIMEDOUT');
      check(isRetryableError(timeoutErr) === true, 'RequestTimeoutError is retryable');

      // 2. Transient timeout -> 503 -> 200 full recovery
      let seqCalls = 0;
      const recovered = await withOfflineTransportGuard(
        (url, init) => {
          if (url !== 'https://api.devnet.solana.com/chaos-timeout-recover') return undefined;
          seqCalls += 1;
          if (seqCalls === 1) {
            return new Promise((_resolve, reject) => {
              init?.signal?.addEventListener('abort', () => reject(init.signal.reason));
            });
          }
          if (seqCalls === 2) {
            return Promise.resolve(new Response('overloaded', { status: 503 }));
          }
          return Promise.resolve(new Response(JSON.stringify({ ok: true }), { status: 200 }));
        },
        () =>
          fetchWithTimeoutAndRetry(
            'https://api.devnet.solana.com/chaos-timeout-recover',
            { timeoutMs: 20 },
            { maxRetries: 3, baseDelayMs: 1, maxDelayMs: 4 },
          ),
        tracker,
      );
      check(recovered.status === 200 && seqCalls === 3, 'Recovered after timeout -> 503 -> 200');

      // 3. External AbortSignal wakes up immediately during long backoff
      const ac = new AbortController();
      let abortCaught = null;
      const abortStart = performance.now();
      await withOfflineTransportGuard(
        async (url) => {
          if (url !== 'https://api.devnet.solana.com/chaos-abort') return undefined;
          setTimeout(() => ac.abort(new DOMException('caller cancelled', 'AbortError')), 15);
          return new Response('rate limited', { status: 429 });
        },
        async () => {
          try {
            await fetchWithTimeoutAndRetry(
              'https://api.devnet.solana.com/chaos-abort',
              { timeoutMs: 500, signal: ac.signal },
              { maxRetries: 3, baseDelayMs: 10_000, maxDelayMs: 10_000 },
            );
          } catch (err) {
            abortCaught = err;
          }
        },
        tracker,
      );
      const abortElapsed = performance.now() - abortStart;
      check(abortCaught?.name === 'AbortError', 'External AbortSignal throws AbortError');
      check(isRetryableError(abortCaught) === false, 'AbortError is non-retryable');
      check(abortElapsed < 1000, `Backoff sleep aborted promptly (${abortElapsed.toFixed(1)}ms < 1000ms)`);

      // 4. NaN/negative/overflow delays & circular cause graph & throwing observability hooks
      check(computeBackoffDelay(2000, 0, 1000) === 0, '0 * Infinity does not yield NaN');
      check(Number.isFinite(computeBackoffDelay(0, Number.NaN, 10)), 'NaN baseDelay yields finite delay');
      check(computeBackoffDelay(500, 1000, 5000) <= 5000, 'Overflow attempt clamped to maxDelayMs');

      const cycA = new Error('a');
      const cycB = new Error('b');
      cycA.cause = cycB;
      cycB.cause = cycA;
      check(isRetryableError(cycA) === false, 'Circular error.cause graph does not overflow stack');

      let hookAttempts = 0;
      const hookOk = await retryWithBackoff(
        async () => {
          hookAttempts += 1;
          if (hookAttempts < 2) {
            const err = new Error('transient');
            err.status = 503;
            throw err;
          }
          return 'ok';
        },
        {
          maxRetries: 2,
          baseDelayMs: 1,
          maxDelayMs: 2,
          onRetry: () => {
            throw new Error('metrics sink crash');
          },
        },
      );
      check(hookOk === 'ok' && hookAttempts === 2, 'Throwing onRetry hook does not break retry recovery');

      return { seqCalls, abortElapsedMs: Number(abortElapsed.toFixed(1)), hookAttempts };
    },
  );

  // Scenario 2.3: Spoofed mainnet genesis hash rejection via verifyDevnetConnection
  await runner.runScenario(
    'rpc-spoofed-mainnet-genesis-rejection',
    'Spoofed mainnet-beta genesis behind neutral proxy & loopback tunnel rejected by verifyDevnetConnection, OracleService, and Jito crank',
    async ({ check }) => {
      const {
        SOLANA_GENESIS_HASHES,
        DevnetGuardrailError,
        verifyDevnetConnection,
        assertSandboxGenesisHash,
      } = deps.sdk;
      const { OracleService } = deps.oracleService;
      const { executeVaultCrankBundle } = deps.jito;
      const { Keypair } = deps.web3;
      const anchor = deps.anchor;

      let spoofedVectorsBlocked = 0;

      // 1. Neutral proxy domain spoofing mainnet-beta genesis -> BLOCKED
      let proxyBlocked = false;
      try {
        await verifyDevnetConnection({
          rpcEndpoint: 'https://rpc.neutral-corp.example',
          getGenesisHash: async () => SOLANA_GENESIS_HASHES.mainnetBeta,
        });
      } catch (err) {
        proxyBlocked = err instanceof DevnetGuardrailError;
      }
      check(proxyBlocked, 'Neutral proxy returning mainnet genesis rejected with DevnetGuardrailError');
      if (proxyBlocked) spoofedVectorsBlocked++;

      // 2. Loopback SSH tunnel forwarding mainnet-beta genesis -> BLOCKED
      let tunnelBlocked = false;
      try {
        await verifyDevnetConnection({
          rpcEndpoint: 'http://127.0.0.1:8899',
          getGenesisHash: async () => SOLANA_GENESIS_HASHES.mainnetBeta,
        });
      } catch (err) {
        tunnelBlocked = err instanceof DevnetGuardrailError;
      }
      check(tunnelBlocked, 'Loopback tunnel returning mainnet genesis rejected with DevnetGuardrailError');
      if (tunnelBlocked) spoofedVectorsBlocked++;

      // 3. Remote endpoint with unknown/random genesis -> BLOCKED
      const randomGenesis = '9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin';
      let unknownRemoteBlocked = false;
      try {
        await verifyDevnetConnection({
          rpcEndpoint: 'https://rpc.neutral-corp.example',
          getGenesisHash: async () => randomGenesis,
        });
      } catch (err) {
        unknownRemoteBlocked = err instanceof DevnetGuardrailError;
      }
      check(unknownRemoteBlocked, 'Remote unknown genesis rejected');
      if (unknownRemoteBlocked) spoofedVectorsBlocked++;

      // 4. Malformed genesis hashes -> BLOCKED
      for (const badHash of ['', null, undefined, 'short', '0OIl' + '1'.repeat(35)]) {
        let badBlocked = false;
        try {
          assertSandboxGenesisHash(badHash, 'http://127.0.0.1:8899');
        } catch (err) {
          badBlocked = err instanceof DevnetGuardrailError;
        }
        check(badBlocked, `Malformed genesis hash ${JSON.stringify(badHash)} rejected`);
        if (badBlocked) spoofedVectorsBlocked++;
      }

      // 5. Blocked mainnet URL must reject BEFORE dialing getGenesisHash
      let dialedMainnet = false;
      let preDialBlocked = false;
      try {
        await verifyDevnetConnection({
          rpcEndpoint: 'https://api.mainnet-beta.solana.com',
          getGenesisHash: async () => {
            dialedMainnet = true;
            return SOLANA_GENESIS_HASHES.devnet;
          },
        });
      } catch (err) {
        preDialBlocked = err instanceof DevnetGuardrailError;
      }
      check(preDialBlocked && !dialedMainnet, 'Mainnet URL blocked before calling getGenesisHash');
      if (preDialBlocked && !dialedMainnet) spoofedVectorsBlocked++;

      // 6. OracleService & executeVaultCrankBundle enforce runtime genesis proof before signing
      const payer = Keypair.generate();
      const wallet = new anchor.Wallet(payer);
      const oracle = new OracleService('https://rpc.neutral-corp.example', wallet);
      oracle.connection.getGenesisHash = async () => SOLANA_GENESIS_HASHES.mainnetBeta;

      let oracleBlocked = false;
      try {
        await oracle.ensureDevnetConnection();
      } catch (err) {
        oracleBlocked = err instanceof DevnetGuardrailError;
      }
      check(oracleBlocked, 'OracleService.ensureDevnetConnection blocks spoofed mainnet genesis');
      if (oracleBlocked) spoofedVectorsBlocked++;

      let jitoCrankBlocked = false;
      try {
        await executeVaultCrankBundle(
          {
            rpcEndpoint: 'https://rpc.neutral-corp.example',
            getGenesisHash: async () => SOLANA_GENESIS_HASHES.mainnetBeta,
          },
          payer,
          null,
          null,
          null,
        );
      } catch (err) {
        jitoCrankBlocked = err instanceof DevnetGuardrailError;
      }
      check(jitoCrankBlocked, 'executeVaultCrankBundle blocks spoofed mainnet genesis before fetchTipAccounts');
      if (jitoCrankBlocked) spoofedVectorsBlocked++;

      // 7. Positive controls: devnet, testnet, and loopback random localnet accepted
      const devCluster = await verifyDevnetConnection({
        rpcEndpoint: 'https://rpc.neutral-corp.example',
        getGenesisHash: async () => SOLANA_GENESIS_HASHES.devnet,
      });
      const testCluster = await verifyDevnetConnection({
        rpcEndpoint: 'https://rpc.neutral-corp.example',
        getGenesisHash: async () => SOLANA_GENESIS_HASHES.testnet,
      });
      const localCluster = await verifyDevnetConnection({
        rpcEndpoint: 'http://127.0.0.1:8899',
        getGenesisHash: async () => randomGenesis,
      });
      check(devCluster === 'devnet', 'Valid devnet genesis accepted');
      check(testCluster === 'testnet', 'Valid testnet genesis accepted');
      check(localCluster === 'localnet', 'Valid loopback localnet genesis accepted');

      return {
        spoofedVectorsBlocked,
        positiveControlsAccepted: 3,
      };
    },
  );

  // Scenario 2.4: Jito landed-with-err rejection & tip/bundle chaos
  await runner.runScenario(
    'jito-landed-with-err-and-tip-chaos',
    'Jito waitForBundleConfirmation rejects Landed bundles with on-chain tx err, caps tips, and blocks mainnet engines',
    async ({ check }) => {
      const { DevnetGuardrailError } = deps.sdk;
      const {
        BLOCK_ENGINE_URLS,
        MAX_JITO_TIP_LAMPORTS,
        PriorityTier,
        calculateJitoTip,
        createTipInstruction,
        fetchTipAccounts,
        selectTipAccount,
        waitForBundleConfirmation,
        submitBundle,
      } = deps.jito;
      const { Keypair } = deps.web3;

      const { value: bundleResults } = await withCapturedConsole(async () => {
        // 1. False-positive Landed with on-chain InstructionError MUST fail
        const landedWithErr = await withOfflineTransportGuard(
          async (url) => {
            if (!url.startsWith(`${BLOCK_ENGINE_URLS.devnet}/api/v1/bundles/chaos-err-bundle`)) return undefined;
            return new Response(
              JSON.stringify({
                result: {
                  bundle_id: 'chaos-err-bundle',
                  status: 'Landed',
                  slot: 300_000_001,
                  transactions: ['sig-failed-ix-1', 'sig-failed-ix-2'],
                },
              }),
              { status: 200 },
            );
          },
          () =>
            waitForBundleConfirmation(
              {
                rpcEndpoint: 'https://api.devnet.solana.com',
                getSignatureStatus: async () => ({
                  value: {
                    confirmationStatus: 'confirmed',
                    err: { InstructionError: [0, { Custom: 6001 }] },
                  },
                }),
              },
              'chaos-err-bundle',
              BLOCK_ENGINE_URLS.devnet,
              { maxAttempts: 1, pollIntervalMs: 50 },
            ),
          tracker,
        );

        // 2. Genuine Landed with err === null and confirmed status succeeds
        const landedClean = await withOfflineTransportGuard(
          async (url) => {
            if (!url.startsWith(`${BLOCK_ENGINE_URLS.devnet}/api/v1/bundles/chaos-clean-bundle`)) return undefined;
            return new Response(
              JSON.stringify({
                result: {
                  bundle_id: 'chaos-clean-bundle',
                  status: 'Landed',
                  slot: 300_000_002,
                  transactions: ['sig-ok-1'],
                },
              }),
              { status: 200 },
            );
          },
          () =>
            waitForBundleConfirmation(
              {
                rpcEndpoint: 'https://api.devnet.solana.com',
                getSignatureStatus: async () => ({
                  value: { confirmationStatus: 'confirmed', err: null },
                }),
              },
              'chaos-clean-bundle',
              BLOCK_ENGINE_URLS.devnet,
              { maxAttempts: 1, pollIntervalMs: 50 },
            ),
          tracker,
        );

        // 3. Rejected bundle propagates Rejected immediately
        const rejectedBundle = await withOfflineTransportGuard(
          async (url) => {
            if (!url.startsWith(`${BLOCK_ENGINE_URLS.devnet}/api/v1/bundles/chaos-rej-bundle`)) return undefined;
            return new Response(
              JSON.stringify({
                result: {
                  bundle_id: 'chaos-rej-bundle',
                  status: 'Rejected',
                  error: 'simulation_failed',
                },
              }),
              { status: 200 },
            );
          },
          () =>
            waitForBundleConfirmation(
              { rpcEndpoint: 'https://api.devnet.solana.com', getSignatureStatus: async () => ({ value: null }) },
              'chaos-rej-bundle',
              BLOCK_ENGINE_URLS.devnet,
              { maxAttempts: 1, pollIntervalMs: 50 },
            ),
          tracker,
        );

        // 4. Tip accounts sanitization (mixes malformed + 90 valid pubkeys -> bounded <= 64 valid)
        const manyValid = Array.from({ length: 90 }, () => Keypair.generate().publicKey.toBase58());
        const sanitizedTips = await withOfflineTransportGuard(
          async (url) => {
            if (url !== `${BLOCK_ENGINE_URLS.devnet}/api/v1/tip_accounts`) return undefined;
            return new Response(
              JSON.stringify(['__proto__', 'invalid-key', null, { account: 'bad' }, ...manyValid]),
              { status: 200 },
            );
          },
          () => fetchTipAccounts(BLOCK_ENGINE_URLS.devnet),
          tracker,
        );

        return { landedWithErr, landedClean, rejectedBundle, sanitizedTips };
      });

      check(bundleResults.landedWithErr.status === 'Failed', 'Jito Landed-with-err coerced to Failed');
      check(
        /On-chain transaction error/i.test(bundleResults.landedWithErr.error || ''),
        'Jito Landed-with-err error message identifies on-chain error',
      );
      check(bundleResults.landedClean.status === 'Landed', 'Genuine Jito Landed with err===null succeeds');
      check(bundleResults.rejectedBundle.status === 'Rejected', 'Rejected Jito bundle propagates Rejected');
      check(
        bundleResults.sanitizedTips.length > 0 && bundleResults.sanitizedTips.length <= 64,
        `Tip account list bounded <= 64 (${bundleResults.sanitizedTips.length})`,
      );

      // Tip ceiling & prototype-key safety
      check(calculateJitoTip(1e15, PriorityTier.URGENT) === MAX_JITO_TIP_LAMPORTS, 'Extreme fee capped at MAX_JITO_TIP_LAMPORTS');
      check(calculateJitoTip(1_000_000, '__proto__') === 0, 'Prototype key tier yields 0 tip');
      check(calculateJitoTip(1_000_000, 'constructor') === 0, 'Constructor key tier yields 0 tip');

      const payer = Keypair.generate().publicKey;
      const tipAcc = Keypair.generate().publicKey;
      for (const badTip of [MAX_JITO_TIP_LAMPORTS + 1, 0, -1, Number.NaN, 1.5]) {
        let badTipBlocked = false;
        try {
          createTipInstruction(payer, tipAcc, badTip);
        } catch (err) {
          badTipBlocked = err instanceof RangeError;
        }
        check(badTipBlocked, `createTipInstruction rejects invalid tip ${String(badTip)}`);
      }
      if (typeof selectTipAccount === 'function') {
        check(
          selectTipAccount([{ account: 'not-a-pubkey' }, { account: '__proto__' }]) === null,
          'selectTipAccount returns null when all candidates are malformed',
        );
      }
      const emptyBundleRes = await submitBundle(BLOCK_ENGINE_URLS.devnet, []);
      check(emptyBundleRes.success === false, 'submitBundle rejects 0-transaction bundle on devnet engine');

      // Mainnet / regional Jito block engines blocked
      for (const badEngine of [
        'https://mainnet.block-engine.jito.wtf',
        'https://ny.block-engine.jito.wtf',
        'https://slc.block-engine.jito.wtf',
        'https://frankfurt.block-engine.jito.wtf.',
        'https://eviltestnet.com',
      ]) {
        let engineBlocked = false;
        try {
          await submitBundle(badEngine, []);
        } catch (err) {
          engineBlocked = err instanceof DevnetGuardrailError;
        }
        check(engineBlocked, `Blocked disallowed Jito Block Engine: ${badEngine}`);
      }

      return {
        sanitizedTipCount: bundleResults.sanitizedTips.length,
        maxTipLamports: MAX_JITO_TIP_LAMPORTS,
      };
    },
  );

  // Scenario 2.5: Punycode / IPv6 / wss / invisible Unicode / mainnet URL injection matrix
  await runner.runScenario(
    'url-punycode-ipv6-wss-mainnet-injection',
    '100% rejection of punycode homoglyphs, IPv6/IPv4 raw literals, wss:// mainnet smuggling, Unicode invisibles, and third-party mainnet providers',
    async ({ check }) => {
      const { DevnetGuardrailError, validateDevnetRpcUrl, isMainnetEndpoint } = deps.sdk;

      const maliciousRpcUrls = [
        // Punycode / IDNA homoglyphs
        'https://devn\u0435t.helius-rpc.com/?api-key=demo', // Cyrillic 'е'
        'https://xn--devnet--abc.helius-rpc.com/?api-key=demo',
        'https://xn--api-devnet-9sa.solana.com',
        'https://xn--bcher-kva.example/',
        // Raw IPv6 & IPv4 remote literals
        'https://[2606:4700::1]/',
        'https://[::ffff:139.178.65.155]/',
        'https://[2001:4860:4860::8888]/',
        'https://139.178.65.155/',
        'https://2343715227/',
        'https://0x8bb2419b/',
        'http://0.0.0.0:8899',
        // wss:// and ws:// blocked by default
        'wss://api.mainnet-beta.solana.com',
        'wss://api.devnet.solana.com',
        'ws://127.0.0.1:8900',
        // Invisible Unicode, bidi overrides, BOM, C1 controls, CRLF, backslashes, userinfo
        'https://api.dev\u200Bnet.solana.com',
        'https://api.dev\u00ADnet.solana.com',
        'https://api.\u202Edevnet.solana.com',
        'https://\uFEFFapi.devnet.solana.com',
        'https://api.dev\u0085net.solana.com',
        'https://api.dev\r\nnet.solana.com',
        'https://api.devnet.solana.com\\@api.mainnet-beta.solana.com',
        'https://devnet.solana.com@api.mainnet-beta.solana.com',
        'https://@api.devnet.solana.com',
        // Mainnet & third-party mainnet-by-default providers + trailing dots + percent encoding
        'https://api.mainnet-beta.solana.com',
        'HTTPS://API.MAINNET-BETA.SOLANA.COM.',
        'https://api.solana.com',
        'https://rpc.helius.xyz/?api-key=demo',
        'https://mainnet.helius-rpc.com/?api-key=demo',
        'https://my-node.quiknode.pro/token/',
        'https://solana-mainnet.g.alchemy.com/v2/demo',
        'https://rpc.ankr.com/solana',
        'https://rpc.shyft.to/?api_key=demo',
        'https://ny.block-engine.jito.wtf',
        'https://rpc.example.com/%6d%61%69%6e%6e%65%74',
        'https://rpc.example.com/%256d%2561%2569%256e%256e%2565%2574',
        'https://rpc.example.com/?cluster=%6d%61%69%6e%6e%65%74-beta',
        'https://rpc.example.com/#mainnet-beta',
        // Non-HTTPS remote & bad schemes & empty/non-string inputs
        'http://api.devnet.solana.com',
        'file:///etc/passwd',
        'javascript:alert(1)',
        '',
        '   ',
        null,
        undefined,
        123,
      ];

      let rejectedHttp = 0;
      for (const badUrl of maliciousRpcUrls) {
        let blocked = false;
        try {
          validateDevnetRpcUrl(badUrl);
        } catch (err) {
          blocked = err instanceof DevnetGuardrailError;
        }
        check(blocked, `Expected validateDevnetRpcUrl to reject ${JSON.stringify(badUrl)}`);
        if (blocked) rejectedHttp++;
      }

      // WebSocket opt-in mode MUST still block all mainnet / punycode / IPv6 / insecure ws://
      const maliciousWsUrls = [
        'ws://api.devnet.solana.com',
        'wss://api.mainnet-beta.solana.com',
        'wss://mainnet.helius-rpc.com/?api-key=demo',
        'wss://rpc.helius.xyz/?api-key=demo',
        'wss://solana-mainnet.g.alchemy.com/v2/demo',
        'wss://ny.block-engine.jito.wtf',
        'wss://devn\u0435t.helius-rpc.com/?api-key=demo',
        'wss://[2606:4700::1]/',
      ];
      let rejectedWs = 0;
      for (const badWs of maliciousWsUrls) {
        let blocked = false;
        try {
          validateDevnetRpcUrl(badWs, { allowWebSocket: true });
        } catch (err) {
          blocked = err instanceof DevnetGuardrailError;
        }
        check(blocked, `Expected validateDevnetRpcUrl(allowWebSocket:true) to reject ${JSON.stringify(badWs)}`);
        if (blocked) rejectedWs++;
      }

      // Positive controls: valid devnet HTTPS, devnet WSS, and loopback HTTP/IPv6
      const allowedHttp = [
        'https://api.devnet.solana.com',
        'https://devnet.helius-rpc.com/?api-key=demo',
        'https://solana-devnet.g.alchemy.com/v2/demo',
        'https://rpc.ankr.com/solana_devnet',
        'http://127.0.0.1:8899',
        'http://[::1]:8899',
      ];
      for (const okUrl of allowedHttp) {
        check(validateDevnetRpcUrl(okUrl) === okUrl, `Legitimate devnet/localnet URL allowed: ${okUrl}`);
        check(isMainnetEndpoint(okUrl) === false, `Legitimate URL not flagged as mainnet: ${okUrl}`);
      }
      check(
        validateDevnetRpcUrl('wss://api.devnet.solana.com', { allowWebSocket: true }) === 'wss://api.devnet.solana.com',
        'Devnet wss:// allowed when allowWebSocket:true',
      );
      check(
        validateDevnetRpcUrl('ws://127.0.0.1:8900', { allowWebSocket: true }) === 'ws://127.0.0.1:8900',
        'Loopback ws:// allowed when allowWebSocket:true',
      );

      return {
        maliciousHttpBlocked: rejectedHttp,
        maliciousWsBlocked: rejectedWs,
        positiveControlsPassed: allowedHttp.length + 2,
      };
    },
  );

  return runner.finalize('rpc-fault-injection', 'Adversarial RPC & Network Fault-Injection Suite', startMs);
}

function hasForbiddenOwnKeyRecursive(obj, seen = new Set()) {
  if (!obj || typeof obj !== 'object') return false;
  if (seen.has(obj)) return false;
  seen.add(obj);
  for (const key of Object.getOwnPropertyNames(obj)) {
    if (key === '__proto__' || key === 'constructor' || key === 'prototype') {
      return true;
    }
    const val = obj[key];
    if (val && typeof val === 'object') {
      if (hasForbiddenOwnKeyRecursive(val, seen)) return true;
    }
  }
  return false;
}

/**
 * SUITE 3: API Security Stress Harness
 */
export async function runApiSecurityStressSuite(options = {}) {
  const startMs = performance.now();
  const mods = options.modules ?? (await loadGoalchainModules(options.rootDir ?? DEFAULT_ROOT));
  const sec = options.deps?.apiSecurity ?? mods.apiSecurity;
  const createRateLimiter =
    options.deps?.createRateLimiter ?? sec.createBoundedRateLimiter ?? sec.createRateLimiter;
  const runner = makeScenarioRunner(options.networkTracker ?? null);

  // Scenario 3.1: IPv6 /64 rotation burst + dual-stack collapse + 2,000-key bounded-memory flood
  await runner.runScenario(
    'api-rate-limiter-ipv6-64-and-bounded-memory',
    'Rate limiter collapses 500 IPv6 /64 rotations & dual-stack IPs and holds strict memory cap across 2,000-key flood',
    async ({ check }) => {
      const clock = createMockClock(1_798_200_000_000);
      const maxRequests = 10;
      const maxEntries = 64;

      const limiter = createRateLimiter({
        windowMs: 60_000,
        maxRequests,
        maxEntries,
        trustProxy: false,
        now: () => clock.now(),
      });

      // 1. IPv6 /64 rotation burst (500 distinct host addresses inside same /64 prefix)
      let v6Allowed = 0;
      let v6Blocked = 0;
      for (let i = 1; i <= 500; i++) {
        const suffixHex = i.toString(16);
        const variants = [
          `2001:db8:cafe:0001::${suffixHex}`,
          `[2001:DB8:CAFE:1:dead:beef::${suffixHex}%eth0]`,
          `2001:0db8:cafe:1:0:0:${suffixHex}:ffff`,
        ];
        const ip = variants[i % variants.length];
        const res = limiter.check(ip);
        if (res.allowed) v6Allowed++;
        else v6Blocked++;
      }
      check(v6Allowed === maxRequests, `IPv6 /64 burst allowed exactly ${maxRequests} (got ${v6Allowed})`);
      check(v6Blocked === 500 - maxRequests, `IPv6 /64 burst rejected ${500 - maxRequests} (got ${v6Blocked})`);
      check(limiter.size() === 1, `All 500 IPv6 /64 host variants collapsed to 1 bucket (got ${limiter.size()})`);

      // 2. Dual-stack IPv4 / IPv4-mapped IPv6 collapse
      const dualForms = [
        '198.51.100.77',
        '::ffff:198.51.100.77',
        '::ffff:c633:644d',
        '[::FFFF:198.51.100.77]',
      ];
      let dualAllowed = 0;
      let dualBlocked = 0;
      for (let i = 0; i < 24; i++) {
        const res = limiter.check(dualForms[i % dualForms.length]);
        if (res.allowed) dualAllowed++;
        else dualBlocked++;
      }
      check(dualAllowed === maxRequests, `Dual-stack IPv4/IPv6 shared quota == ${maxRequests} (got ${dualAllowed})`);
      check(dualBlocked === 24 - maxRequests, `Dual-stack excess rejected (${dualBlocked})`);
      check(limiter.size() === 2, `Dual-stack added exactly 1 bucket (total size ${limiter.size()})`);

      // 3. Distributed high-cardinality flood (2,000 unique prefixes) -> strict bounded memory invariant
      let peakSize = limiter.size();
      for (let i = 0; i < 2000; i++) {
        const key = i % 2 === 0
          ? `2001:db8:${(i >> 8).toString(16)}:${(i & 0xff).toString(16)}::1`
          : `198.${(i >> 8) & 0xff}.${i & 0xff}.1`;
        limiter.check(key);
        const curSize = limiter.size();
        if (curSize > peakSize) peakSize = curSize;
        if (curSize > maxEntries) {
          check(false, `Rate limiter exceeded maxEntries (${curSize} > ${maxEntries}) on flood #${i}`);
          break;
        }
      }
      check(peakSize <= maxEntries, `Peak map size (${peakSize}) stayed <= maxEntries (${maxEntries})`);

      // 4. Deterministic MockClock expiry, expired-bucket pruning, LRU eviction & faulty-clock/options resilience
      clock.advanceMs(60_001);
      const afterReset = limiter.check('2001:db8:cafe:1::9999');
      check(afterReset.allowed === true, 'Quota cleanly resets after windowMs elapses on MockClock');
      check(limiter.size() === 1, `Expired buckets pruned when clock advances past windowMs (size=${limiter.size()})`);

      // Verify LRU eviction on saturated small limiter
      const lruLimiter = createRateLimiter({
        windowMs: 60_000,
        maxRequests: 2,
        maxEntries: 2,
        now: () => clock.now(),
      });
      lruLimiter.check('198.51.100.10'); // oldest
      lruLimiter.check('198.51.100.11');
      lruLimiter.check('198.51.100.10'); // refresh .10 -> .11 becomes oldest
      lruLimiter.check('198.51.100.12'); // evicts .11, preserves .10
      check(lruLimiter.size() === 2, 'LRU limiter stays capped at maxEntries=2');
      check(lruLimiter.check('198.51.100.10').allowed === false, 'Recently-used bucket .10 retained across LRU eviction');

      // Verify invalid options (NaN / negative / zero) clamp to safe positive defaults without disabling limits
      const badOptLimiter = createRateLimiter({
        windowMs: Number.NaN,
        maxRequests: -5,
        maxEntries: 0,
        now: () => clock.now(),
      });
      check(badOptLimiter.check('198.51.100.55').allowed === true, 'Invalid-option limiter defaults safely and tracks requests');

      const nanClockLimiter = createRateLimiter({ windowMs: 60_000, maxRequests: 1, now: () => Number.NaN });
      check(nanClockLimiter.check('198.51.100.1').allowed === true, 'NaN-clock limiter allows first req');
      check(nanClockLimiter.check('198.51.100.1').allowed === false, 'NaN-clock limiter still blocks excess');

      const throwingClockLimiter = createRateLimiter({
        windowMs: 60_000,
        maxRequests: 1,
        now: () => {
          throw new Error('clock fault');
        },
      });
      check(throwingClockLimiter.check('198.51.100.2').allowed === true, 'Throwing-clock limiter allows first req');
      check(throwingClockLimiter.check('198.51.100.2').allowed === false, 'Throwing-clock limiter still blocks excess');

      return {
        ipv6BurstTotal: 500,
        ipv6Allowed: v6Allowed,
        ipv6Blocked: v6Blocked,
        floodKeys: 2000,
        peakBucketCount: peakSize,
        maxEntries,
      };
    },
  );

  // Scenario 3.2: Spoofed X-Forwarded-For & Ops Auth header spoofing stress
  await runner.runScenario(
    'api-xff-spoofing-and-ops-auth-assault',
    'Spoofed X-Forwarded-For rotation cannot bypass middleware (trustProxy=false & true); ops auth & HMAC fail closed',
    async ({ check }) => {
      const clock = createMockClock(1_798_300_000_000);
      const invokeMw = (mwLimiter, headers, remoteAddress) => {
        let statusCode = 200;
        let nextCalled = false;
        const setHeaders = {};
        const req = { headers, socket: { remoteAddress } };
        const res = {
          setHeader: (k, v) => {
            setHeaders[k.toLowerCase()] = v;
          },
          status: (code) => {
            statusCode = code;
            return { json: () => {} };
          },
        };
        mwLimiter.middleware(req, res, () => {
          nextCalled = true;
        });
        return { statusCode, nextCalled, setHeaders };
      };

      // 1. trustProxy=false: 50 requests rotating spoofed XFF from single socket IP -> only 5 allowed
      const directLimiter = createRateLimiter({
        windowMs: 60_000,
        maxRequests: 5,
        maxEntries: 32,
        trustProxy: false,
        now: () => clock.now(),
      });
      let directAllowed = 0;
      let direct429 = 0;
      let headerChecksOk = true;
      for (let i = 0; i < 50; i++) {
        const spoofXff = i % 3 === 0
          ? `127.0.0.1, 10.0.0.${i}`
          : i % 3 === 1
            ? [`1.2.3.${i}`, `8.8.8.${i}`]
            : `2001:db8:${i}::1`;
        const out = invokeMw(directLimiter, { 'x-forwarded-for': spoofXff }, '203.0.113.50');
        if (out.setHeaders['x-ratelimit-limit'] !== '5') headerChecksOk = false;
        if (out.nextCalled) {
          directAllowed++;
        } else if (
          out.statusCode === 429 &&
          Number(out.setHeaders['retry-after']) >= 1 &&
          out.setHeaders['x-ratelimit-remaining'] === '0'
        ) {
          direct429++;
        }
      }
      check(headerChecksOk, 'Middleware sets accurate X-RateLimit-Limit header on every response');
      check(directAllowed === 5, `trustProxy=false allowed exactly 5 (got ${directAllowed})`);
      check(direct429 === 45, `trustProxy=false returned 429 + Retry-After + Remaining=0 on 45 spoofed XFF bursts (got ${direct429})`);

      // 2. trustProxy=true: attacker prepends forged left-hand hops (string & array headers) while proxy appends right-most real IP
      const proxyLimiter = createRateLimiter({
        windowMs: 60_000,
        maxRequests: 5,
        maxEntries: 32,
        trustProxy: true,
        now: () => clock.now(),
      });
      let proxyAllowed = 0;
      let proxy429 = 0;
      for (let i = 0; i < 50; i++) {
        const spoofChain =
          i % 2 === 0
            ? `1.1.1.${i}, 127.0.0.1, 198.51.100.99`
            : [`1.1.1.${i}, 2.2.2.${i}`, '198.51.100.99, , '];
        const out = invokeMw(proxyLimiter, { 'x-forwarded-for': spoofChain }, '127.0.0.1');
        if (out.nextCalled) proxyAllowed++;
        else if (out.statusCode === 429) proxy429++;
      }
      check(proxyAllowed === 5, `trustProxy=true right-most hop allowed exactly 5 (got ${proxyAllowed})`);
      check(proxy429 === 45, `trustProxy=true blocked 45 forged left-hop XFF requests (got ${proxy429})`);

      // Missing remoteAddress falls back cleanly to "unknown" bucket without throwing
      const missingAddrOut = invokeMw(directLimiter, {}, undefined);
      check(missingAddrOut.nextCalled === true, 'Missing socket remoteAddress handled cleanly via fallback bucket');

      // 3. Ops auth spoofing: reverse proxy headers, ambiguous/conflicting auth headers, case/whitespace NODE_ENV
      const spoofOpsCases = [
        [{ 'x-forwarded-for': '127.0.0.1' }, '127.0.0.1', { NODE_ENV: 'development' }],
        [{ 'x-real-ip': '203.0.113.9' }, '127.0.0.1', { NODE_ENV: 'development' }],
        [{ forwarded: 'for=127.0.0.1' }, '127.0.0.1', { NODE_ENV: 'development' }],
        [{ 'cf-connecting-ip': '203.0.113.9' }, '127.0.0.1', { NODE_ENV: 'development' }],
        [{ 'true-client-ip': '203.0.113.9' }, '127.0.0.1', { NODE_ENV: 'development' }],
        [{}, '127.0.0.1', { NODE_ENV: '  Production\n' }],
        [{}, '127.0.0.1', { NODE_ENV: 'PROD' }],
        [{ 'x-api-key': ['k1', 'k2'] }, '127.0.0.1', { GOALCHAIN_OPS_API_KEY: 'k1' }],
        [{ 'x-api-key': 'k1', authorization: 'Bearer k2' }, '127.0.0.1', { GOALCHAIN_OPS_API_KEY: 'k1' }],
      ];
      for (const [headers, addr, env] of spoofOpsCases) {
        const verdict = sec.isAuthorizedOpsRequest(headers, addr, env);
        check(verdict.authorized === false, `Expected ops auth denial for ${JSON.stringify(headers)} (${verdict.reason})`);
      }

      // 4. HMAC signature fail-closed & short-signature non-crash
      check(sec.verifyHmacSha256Signature('{"a":1}', 'abc', undefined).valid === false, 'HMAC fails closed when secret unset');
      check(sec.verifyHmacSha256Signature('{"a":1}', 'short', 'secret-val').valid === false, 'Short HMAC sig rejected cleanly');

      return {
        directXffBlocked: direct429,
        proxyXffBlocked: proxy429,
        opsSpoofCasesBlocked: spoofOpsCases.length,
      };
    },
  );

  // Scenario 3.3: Prototype-pollution payload assault + validator hardening
  await runner.runScenario(
    'api-prototype-pollution-and-validator-assault',
    '100% stripping/rejection of JSON prototype-pollution payloads, deep/oversized objects, cyclic JSON, and bad mints/amounts',
    async ({ check }) => {
      const VALID_MINT_A = 'FbDhM4itBS2Cco7c7PbNvC98Fx7Y5HxqXS1JuXdNcBwg';
      const VALID_MINT_B = 'So11111111111111111111111111111111111111112';

      const pollutionPayloads = [
        '{"__proto__":{"isAdmin":true,"polluted":"yes"},"safe":"ok"}',
        '{"constructor":{"prototype":{"pwned":true}},"nested":{"__proto__":{"role":"root"},"ok":1}}',
        '{"prototype":{"injected":1},"deep":{"level2":{"__proto__":{"x":1},"constructor":{"y":2},"val":"clean"}}}',
        '{"userText":"stamina?","context":{"__proto__":{"isAdmin":true},"constructor":{"prototype":{"pwned":1}},"player":"Neymar"}}',
      ];

      for (const raw of pollutionPayloads) {
        const parsed = JSON.parse(raw);
        const sanitized = sec.sanitizePlainObject(parsed, { maxDepth: 4, maxKeys: 16, maxStringLength: 128 });
        check(!hasForbiddenOwnKeyRecursive(sanitized), 'No forbidden prototype keys survive sanitizePlainObject');

        if ('userText' in parsed) {
          const coach = sec.validateCoachChatPayload(parsed);
          check(coach.ok === true, 'Valid coach chat with polluted context strips pollution cleanly');
          check(!hasForbiddenOwnKeyRecursive(coach.value.context), 'Coach chat context contains zero forbidden keys');
        }
      }

      // Verify Object.prototype itself was never polluted
      check(({}).isAdmin === undefined && ({}).polluted === undefined && ({}).pwned === undefined, 'Object.prototype remains 100% clean');

      // Deep nesting (depth=15), wide key flood (200 keys), oversized string (10_000 chars), NaN/Infinity values
      let deepObj = { leaf: 'v' };
      for (let i = 0; i < 15; i++) deepObj = { nested: deepObj };
      const wideObj = { hugeStr: 'A'.repeat(10_000), badNan: Number.NaN, badInf: Number.POSITIVE_INFINITY };
      for (let i = 0; i < 200; i++) wideObj[`k${i}`] = i;

      const boundedDeep = sec.sanitizePlainObject(deepObj, { maxDepth: 3, maxKeys: 16, maxStringLength: 64 });
      const boundedWide = sec.sanitizePlainObject(wideObj, { maxDepth: 3, maxKeys: 16, maxStringLength: 64 });
      check(Object.keys(boundedWide).length <= 16, 'Oversized object capped at maxKeys (16)');
      check(typeof boundedWide.hugeStr === 'string' && boundedWide.hugeStr.length === 64, 'Oversized string truncated to maxStringLength (64)');
      check(!('badNan' in boundedWide) && !('badInf' in boundedWide), 'NaN and Infinity stripped from plain object');
      check(JSON.stringify(boundedDeep).length < 128, 'Deeply nested object truncated at maxDepth');

      // Malicious whitelist / jupiter / path traversal payloads 100% rejected
      const badWhitelists = [
        JSON.parse('{"__proto__":{"wallet":"FbDhM4itBS2Cco7c7PbNvC98Fx7Y5HxqXS1JuXdNcBwg"}}'),
        { wallet: 'invalid-wallet' },
        { wallet: VALID_MINT_A, email: 'not-an-email' },
        [],
        null,
      ];
      for (const bad of badWhitelists) {
        check(sec.validateWhitelistPayload(bad).ok === false, 'Malicious/invalid whitelist payload rejected');
      }

      const badQuotes = [
        { inputMint: VALID_MINT_B, outputMint: VALID_MINT_A, amount: '0x10' },
        { inputMint: VALID_MINT_B, outputMint: VALID_MINT_A, amount: '1e6' },
        { inputMint: VALID_MINT_B, outputMint: VALID_MINT_A, amount: -5 },
        { inputMint: VALID_MINT_B, outputMint: VALID_MINT_A, amount: 0 },
        { inputMint: VALID_MINT_B, outputMint: VALID_MINT_A, amount: Number.MAX_SAFE_INTEGER + 2 },
        { inputMint: VALID_MINT_A, outputMint: VALID_MINT_A, amount: 1000 },
        { inputMint: VALID_MINT_B, outputMint: VALID_MINT_A, amount: 1000, slippageBps: 5001 },
      ];
      for (const bad of badQuotes) {
        check(sec.validateJupiterQuotePayload(bad).ok === false, 'Malicious/out-of-bounds Jupiter quote rejected');
      }

      // Circular JSON rejected cleanly by canonicalJson
      const cyclic = { a: 1 };
      cyclic.self = cyclic;
      let cycleBlocked = false;
      try {
        sec.canonicalJson(cyclic);
      } catch (err) {
        cycleBlocked = err instanceof TypeError;
      }
      check(cycleBlocked, 'canonicalJson rejects circular reference with TypeError');

      // Path traversal defense (sanitizeRunId + resolveSafeChildPath) & CORS origin sanitization
      for (const badId of ['../etc/passwd', '..\\secret', 'run/escape', 'run..id', '']) {
        check(sec.sanitizeRunId(badId) === null, `sanitizeRunId blocked traversal "${badId}"`);
      }
      if (typeof sec.resolveSafeChildPath === 'function') {
        for (const badChild of ['../etc/passwd', '/etc/passwd', 'nested\\escape', 'bad\0file', '']) {
          check(
            sec.resolveSafeChildPath('/tmp/goalchain-logs', badChild) === null,
            `resolveSafeChildPath blocked escape ${JSON.stringify(badChild)}`,
          );
        }
        check(
          sec.resolveSafeChildPath('/tmp/goalchain-logs', 'run-2026.log') === '/tmp/goalchain-logs/run-2026.log',
          'resolveSafeChildPath allows benign child filename',
        );
      }
      if (typeof sec.getAllowedCorsOrigins === 'function') {
        const origins = sec.getAllowedCorsOrigins({
          CORS_ALLOWED_ORIGINS: '*,null,javascript:alert(1),file:///etc/passwd,https://staging.goalworld.fun/path',
        });
        check(!origins.has('*') && !origins.has('null'), 'CORS allowlist rejects wildcard * and null');
        check(origins.has('https://staging.goalworld.fun'), 'CORS allowlist normalizes valid HTTPS origin');
      }

      return {
        pollutionPayloadsTested: pollutionPayloads.length,
        invalidPayloadsRejected: badWhitelists.length + badQuotes.length + 5,
      };
    },
  );

  // Scenario 3.4: Extended SSRF webhook URL attack matrix
  await runner.runScenario(
    'api-ssrf-webhook-attack-matrix',
    '100% rejection of cloud IMDS, RFC1918, TEST-NET, IPv6-mapped/compat/SIIT/NAT64/6to4/ULA, bad scheme, and Unicode SSRF webhook URLs',
    async ({ check }) => {
      const ssrfUrls = [
        // Cloud metadata endpoints (including alternate IPv4 encodings & EC2 alias)
        'http://169.254.169.254/latest/meta-data/',
        'https://169.254.169.254./latest/meta-data/',
        'https://169.254.170.2/v2/credentials',
        'https://instance-data/latest/meta-data/',
        'https://2852039166/latest/meta-data/',
        'https://0xa9.0xfe.0xa9.0xfe/latest/meta-data/',
        'https://0251.0376.0251.0376/latest/meta-data/',
        'https://169.254.43518/latest/meta-data/',
        'https://metadata.google.internal/computeMetadata/v1',
        'https://metadata.google.internal./computeMetadata/v1',
        'https://metadata.goog/computeMetadata/v1',
        'https://metadata.azure.com/metadata/instance',
        'https://100.100.100.200/latest/meta-data/',
        'https://[fd00:ec2::254]/latest/meta-data/',
        // RFC1918, CGNAT, unspecified, multicast, TEST-NET, benchmarking
        'https://10.0.0.1/hook',
        'https://172.16.0.1/hook',
        'https://192.168.1.1/hook',
        'https://100.64.0.1/hook',
        'https://0.0.0.0/hook',
        'https://224.0.0.1/hook',
        'https://192.0.0.1/hook',
        'https://192.0.2.1/hook',
        'https://198.18.0.1/hook',
        'https://198.51.100.1/hook',
        'https://203.0.113.1/hook',
        // IPv6 tunneling / translation / private / multicast / unspecified ranges
        'https://[::ffff:169.254.169.254]/latest/meta-data/',
        'https://[::ffff:a9fe:a9fe]/latest/meta-data/',
        'https://[::169.254.169.254]/latest/meta-data/',
        'https://[::ffff:0:169.254.169.254]/latest/meta-data/',
        'https://[64:ff9b::169.254.169.254]/latest/meta-data/',
        'https://[64:ff9b:1::10.0.0.1]/hook',
        'https://[2002:a9fe:a9fe::1]/latest/meta-data/',
        'https://[2002:0a00:0001::1]/hook',
        'https://[fe80::1]/hook',
        'https://[fc00::1]/hook',
        'https://[ff02::1]/hook',
        'https://[::]/hook',
        'https://[0:0:0:0:0:0:0:0]/hook',
        // Protocol, creds, parser differentials, Unicode invisibles, CRLF, empty/non-string
        'file:///etc/passwd',
        'gopher://127.0.0.1:6379/_INFO',
        'javascript:alert(1)',
        'http://hooks.example.com/alert',
        'https://user:pass@hooks.example.com/alert',
        'https://@hooks.example.com/alert',
        'https://hooks.example.com\\@169.254.169.254/hook',
        'https://hooks.ex\u200Bample.com/alert',
        'https://hooks.\u202Eexample.com/alert',
        'https://hooks.example.com/\r\nhook',
        '',
        '   ',
        null,
        undefined,
        123,
      ];

      let rejectedCount = 0;
      for (const badUrl of ssrfUrls) {
        const res = sec.validateAlertWebhookUrl(badUrl);
        check(res.ok === false, `Expected SSRF webhook URL to be rejected: ${JSON.stringify(badUrl)}`);
        if (!res.ok) rejectedCount++;
      }

      // Positive controls
      const okUrls = ['https://hooks.example.com/devnet-alert', 'http://127.0.0.1:9999/hook'];
      for (const okUrl of okUrls) {
        check(sec.validateAlertWebhookUrl(okUrl).ok === true, `Expected legitimate webhook allowed: ${okUrl}`);
      }

      return {
        ssrfVectorsBlocked: rejectedCount,
        ssrfVectorsTotal: ssrfUrls.length,
        positiveControlsPassed: okUrls.length,
      };
    },
  );

  return runner.finalize('api-security-stress', 'API Security Stress Harness', startMs);
}

/**
 * Computes a deterministic SHA-256 digest over simulation & chaos outputs
 * (excluding wall-clock timestamps and timing durations).
 */
export function computeDeterministicReportDigest(seed, fuzzTrials, suites) {
  const canonicalPayload = {
    seed,
    fuzzTrials,
    suites: suites.map((s) => ({
      id: s.id,
      status: s.status,
      totalScenarios: s.totalScenarios,
      passedScenarios: s.passedScenarios,
      failedScenarios: s.failedScenarios,
      assertions: s.assertions,
      scenarios: s.scenarios.map((sc) => ({
        id: sc.id,
        status: sc.status,
        assertions: sc.assertions,
        details: sc.details
          ? Object.fromEntries(
              Object.entries(sc.details).filter(([k]) => !k.endsWith('ElapsedMs')),
            )
          : undefined,
        error: sc.error,
      })),
    })),
  };
  return crypto.createHash('sha256').update(JSON.stringify(canonicalPayload), 'utf8').digest('hex');
}

/**
 * Runs the entire offline GoalChain Devnet Chaos & Simulation Harness.
 */
export async function runChaosHarness(options = {}) {
  const startMs = performance.now();
  const rootDir = path.resolve(options.rootDir ?? DEFAULT_ROOT);
  const seed = normalizeSeed(options.seed, DEFAULT_SEED);
  const fuzzTrials = normalizeFuzzTrials(options.fuzzTrials, DEFAULT_FUZZ_TRIALS);
  const strict = Boolean(options.strict);

  const networkTracker = {
    externalCallsAttempted: 0,
    externalCallsBlocked: 0,
    mockedCallsHandled: 0,
  };

  // Run the entire harness under strict offline fetch isolation so any accidental network call fails loudly.
  return withOfflineTransportGuard(
    null,
    async () => {
      const modules = options.modules ?? (await loadGoalchainModules(rootDir));

      const suites = [
        await runFixtureLifecycleSimulation({ rootDir, seed, fuzzTrials, modules, deps: options.deps, networkTracker }),
        await runAdversarialRpcFaultSuite({ rootDir, seed, modules, deps: options.deps, networkTracker }),
        await runApiSecurityStressSuite({ rootDir, seed, modules, deps: options.deps, networkTracker }),
      ];

      const totalScenarios = suites.reduce((acc, s) => acc + s.totalScenarios, 0);
      const passedScenarios = suites.reduce((acc, s) => acc + s.passedScenarios, 0);
      const failedScenarios = suites.reduce((acc, s) => acc + s.failedScenarios, 0);
      const totalAssertions = suites.reduce((acc, s) => acc + s.assertions, 0);
      const warnings =
        networkTracker.externalCallsAttempted > 0 || networkTracker.externalCallsBlocked > 0 ? 1 : 0;

      const status =
        totalScenarios > 0 &&
        passedScenarios === totalScenarios &&
        failedScenarios === 0 &&
        totalAssertions > 0 &&
        (!strict || warnings === 0) &&
        networkTracker.externalCallsAttempted === 0 &&
        networkTracker.externalCallsBlocked === 0
          ? 'PASS'
          : 'FAIL';

      const digest = computeDeterministicReportDigest(seed, fuzzTrials, suites);

      return {
        harness: 'goalchain-devnet-chaos-harness',
        version: '1.0.0',
        mode: 'offline-deterministic',
        root: rootDir,
        seed,
        fuzzTrials,
        strict,
        timestamp: new Date().toISOString(),
        digest,
        networkIsolation: { ...networkTracker },
        summary: {
          status,
          totalSuites: suites.length,
          passedSuites: suites.filter((s) => s.status === 'PASS').length,
          totalScenarios,
          passedScenarios,
          failedScenarios,
          warnings,
          totalAssertions,
          durationMs: Number((performance.now() - startMs).toFixed(2)),
        },
        suites,
      };
    },
    networkTracker,
  );
}

export function formatChaosReport(report) {
  const lines = [];
  const bar = '='.repeat(88);
  const sep = '-'.repeat(88);
  lines.push(bar);
  lines.push('  GoalChain Devnet Chaos & Simulation Harness (Offline · Deterministic · Zero Spend)');
  lines.push(bar);
  lines.push(`  Seed: ${report.seed}  |  Fuzz Trials: ${report.fuzzTrials}  |  Strict: ${report.strict}  |  Digest: ${report.digest.slice(0, 16)}`);
  lines.push(`  Network Isolation: ${report.networkIsolation.externalCallsAttempted} external attempted, ${report.networkIsolation.mockedCallsHandled} mocked calls handled`);
  lines.push(sep);

  for (const suite of report.suites) {
    lines.push(
      `  [${suite.status}] ${suite.name} (${suite.passedScenarios}/${suite.totalScenarios} scenarios, ${suite.assertions} assertions, ${suite.durationMs}ms)`,
    );
    for (const sc of suite.scenarios) {
      const icon = sc.status === 'PASS' ? 'PASS' : 'FAIL';
      lines.push(`    - [${icon}] ${sc.id} (${sc.assertions} assertions, ${sc.durationMs}ms)`);
      if (sc.error) {
        lines.push(`             Error: ${sc.error}`);
      }
    }
  }

  lines.push(sep);
  lines.push(
    `  OVERALL: ${report.summary.status}  |  ${report.summary.passedScenarios}/${report.summary.totalScenarios} scenarios  |  ${report.summary.totalAssertions} assertions  |  ${report.summary.durationMs}ms`,
  );
  lines.push(bar);
  return lines.join('\n');
}

export function parseCliArgs(argv) {
  const opts = {
    root: DEFAULT_ROOT,
    strict: false,
    json: false,
    seed: DEFAULT_SEED,
    fuzzTrials: DEFAULT_FUZZ_TRIALS,
    help: false,
  };
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === '--strict') opts.strict = true;
    else if (arg === '--json') opts.json = true;
    else if (arg === '--help' || arg === '-h') opts.help = true;
    else if (arg === '--root') {
      const next = argv[++i];
      if (!next || next.trim().length === 0 || next.startsWith('-')) {
        throw new RangeError('Missing value for --root');
      }
      opts.root = path.resolve(next);
    } else if (arg === '--seed') {
      const raw = argv[++i];
      if (raw === undefined || !/^\d+$/.test(raw) || BigInt(raw) > BigInt(MAX_UINT32)) {
        throw new RangeError(`Invalid --seed value (expected uint32 0..${MAX_UINT32}): "${raw ?? ''}"`);
      }
      opts.seed = Number(raw);
    } else if (arg === '--fuzz-trials') {
      const raw = argv[++i];
      if (raw === undefined || !/^\d+$/.test(raw)) {
        throw new RangeError(`Invalid --fuzz-trials value: "${raw ?? ''}"`);
      }
      const parsed = Number(raw);
      if (!Number.isInteger(parsed) || parsed < 1 || parsed > MAX_FUZZ_TRIALS) {
        throw new RangeError(`Invalid --fuzz-trials value (expected 1..${MAX_FUZZ_TRIALS}): "${raw}"`);
      }
      opts.fuzzTrials = parsed;
    } else {
      throw new RangeError(`Unknown CLI argument: "${arg}"`);
    }
  }
  return opts;
}

const isDirectExecution =
  process.argv[1] && path.resolve(process.argv[1]) === __filename;

if (isDirectExecution) {
  try {
    const opts = parseCliArgs(process.argv.slice(2));
    if (opts.help) {
      console.log(
        [
          'Usage: node scripts/goalchain_devnet_chaos_harness.mjs [options]',
          '',
          'Options:',
          '  --strict             Fail on any failure, warning, or external network attempt',
          '  --json               Emit structured JSON report to stdout',
          '  --seed <uint32>      Deterministic PRNG seed (default: 20261222)',
          '  --fuzz-trials <n>    Number of deterministic fixture fuzz trials (default: 25)',
          '  --root <path>        Repository root path',
          '  --help               Show this help message',
        ].join('\n'),
      );
      process.exit(0);
    }

    const report = await runChaosHarness({
      rootDir: opts.root,
      strict: opts.strict,
      seed: opts.seed,
      fuzzTrials: opts.fuzzTrials,
    });

    if (opts.json) {
      console.log(JSON.stringify(report, null, 2));
    } else {
      console.log(formatChaosReport(report));
    }

    process.exit(report.summary.status === 'PASS' ? 0 : 1);
  } catch (err) {
    console.error(`[goalchain_devnet_chaos_harness] Fatal error: ${err instanceof Error ? err.message : String(err)}`);
    process.exit(1);
  }
}
