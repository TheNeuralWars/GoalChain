import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

import {
  MAX_U64,
  MAX_UINT32,
  MAX_FUZZ_TRIALS,
  OfflineNetworkEscapeError,
  normalizeSeed,
  normalizeFuzzTrials,
  createSeededRng,
  createMockClock,
  withOfflineTransportGuard,
  parseDecimalToBaseUnitsU64,
  assertLedgerInvariants,
  FixtureLedgerSimulator,
  loadGoalchainModules,
  runFixtureLifecycleSimulation,
  runAdversarialRpcFaultSuite,
  runApiSecurityStressSuite,
  runChaosHarness,
  formatChaosReport,
  parseCliArgs as parseChaosArgs,
} from '../scripts/goalchain_devnet_chaos_harness.mjs';

import {
  parseNodeTestCounts,
  parseWebappStaticCounts,
  runCiGate,
  formatSummaryTable,
  parseCliArgs as parseCiArgs,
} from '../scripts/goalchain_ci_gate.mjs';

import {
  scanTextForPolicyViolations,
  checkPolicyLanguageTargets,
} from '../scripts/goalchain_devnet_audit.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, '..');
const CHAOS_CLI = path.join(REPO_ROOT, 'scripts/goalchain_devnet_chaos_harness.mjs');
const CI_GATE_CLI = path.join(REPO_ROOT, 'scripts/goalchain_ci_gate.mjs');
const ARCH_DOC = path.join(REPO_ROOT, 'docs/architecture/DEVNET_CHAOS_HARNESS_20261222.md');

function withTempWorkspace(fn) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'gc-chaos-gate-test-'));
  try {
    return fn(dir);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
}

test('withOfflineTransportGuard blocks unmocked external fetch calls and always restores globalThis.fetch', async () => {
  const originalFetch = globalThis.fetch;
  const tracker = { externalCallsAttempted: 0, externalCallsBlocked: 0, mockedCallsHandled: 0 };

  await assert.rejects(
    () =>
      withOfflineTransportGuard(
        async (url) => {
          if (url === 'https://api.devnet.solana.com/mocked') {
            return new Response('ok', { status: 200 });
          }
          return undefined;
        },
        async () => {
          const okRes = await fetch('https://api.devnet.solana.com/mocked');
          assert.equal(okRes.status, 200);
          // Attempt unmocked external URL -> must throw OfflineNetworkEscapeError
          await fetch('https://api.mainnet-beta.solana.com');
        },
        tracker,
      ),
    (err) =>
      err instanceof OfflineNetworkEscapeError &&
      err.code === 'OFFLINE_NETWORK_ESCAPE' &&
      err.url.includes('mainnet-beta'),
  );

  assert.equal(tracker.mockedCallsHandled, 1);
  assert.equal(tracker.externalCallsAttempted, 1);
  assert.equal(tracker.externalCallsBlocked, 1);
  assert.strictEqual(globalThis.fetch, originalFetch, 'globalThis.fetch must be restored after error');
});

test('createSeededRng and createMockClock are deterministic and reject invalid bounds', () => {
  const rngA = createSeededRng(424242);
  const rngB = createSeededRng(424242);
  const seqA = Array.from({ length: 10 }, () => rngA.nextInt(1, 1000));
  const seqB = Array.from({ length: 10 }, () => rngB.nextInt(1, 1000));
  assert.deepEqual(seqA, seqB);
  assert.equal(rngA.nextBigInt(10n, 1_000_000n), rngB.nextBigInt(10n, 1_000_000n));

  assert.throws(() => rngA.nextInt(10, 5), RangeError);
  assert.throws(() => rngA.nextBigInt(10n, 5n), RangeError);
  assert.throws(() => rngA.pick([]), RangeError);

  const clock = createMockClock(1_798_000_000_000);
  assert.equal(clock.unixSeconds(), 1_798_000_000);
  clock.advanceSeconds(120);
  assert.equal(clock.unixSeconds(), 1_798_000_120);
  assert.throws(() => clock.advanceMs(-1), RangeError);
  assert.throws(() => clock.advanceMs(Number.NaN), RangeError);
  assert.throws(() => clock.setMs(Number.POSITIVE_INFINITY), RangeError);
});

test('parseDecimalToBaseUnitsU64 enforces exact Solana u64::MAX bounds and rejects malformed/NaN inputs', () => {
  assert.equal(parseDecimalToBaseUnitsU64('0', 6), 0n);
  assert.equal(parseDecimalToBaseUnitsU64('1.5', 6), 1_500_000n);
  assert.equal(parseDecimalToBaseUnitsU64('1,25', 6), 1_250_000n);
  assert.equal(parseDecimalToBaseUnitsU64('18446744073709.551615', 6), MAX_U64);

  for (const bad of [
    '18446744073709.551616', // u64::MAX + 1
    '-1',
    'NaN',
    'Infinity',
    '1e6',
    '0x10',
    '.',
    '',
    null,
    123,
  ]) {
    assert.throws(() => parseDecimalToBaseUnitsU64(bad, 6), RangeError);
  }
  assert.throws(() => parseDecimalToBaseUnitsU64('1', -1), RangeError);
  assert.throws(() => parseDecimalToBaseUnitsU64('1', 19), RangeError);
  assert.throws(() => parseDecimalToBaseUnitsU64('1', 1.5), RangeError);
});

test('FixtureLedgerSimulator enforces contract state transitions and assertLedgerInvariants catches ledger corruption', () => {
  // Invalid config rejected
  assert.throws(() => new FixtureLedgerSimulator({ config: { feeBps: 101 } }), /MAX_FEE_BPS/);
  assert.throws(
    () => new FixtureLedgerSimulator({ config: { feeBurnBps: 6000, feeJackpotBps: 5000 } }),
    /exceeds 10_000/,
  );

  const clock = createMockClock(1_798_000_000_000);
  const sim = new FixtureLedgerSimulator({
    config: { feeBps: 100, feeBurnBps: 4000, feeJackpotBps: 4000, cutoffBufferSeconds: 300 },
    clock,
    initialAccounts: { alice: 10_000_000n, bob: 10_000_000n },
  });

  const matchId = 'UNIT-FX-01';
  sim.createFixture({ matchId, teamA: 'A', teamB: 'B', startTimestamp: clock.unixSeconds() + 3600 });
  sim.placeBet({ matchId, user: 'alice', prediction: 'TeamA', amount: 3_000_000n });
  sim.placeBet({ matchId, user: 'bob', prediction: 'TeamB', amount: 7_000_000n });

  // Negative contract transitions
  assert.throws(() => sim.placeBet({ matchId, user: 'alice', prediction: 'TeamA', amount: 1n }), /BetAlreadyExists/);
  assert.throws(() => sim.claimBetPayout({ matchId, user: 'alice' }), /MatchNotFinished/);
  assert.throws(() => sim.refundBet({ matchId, user: 'alice' }), /FixtureNotCancelled/);
  assert.throws(() => sim.updateFixtureStatus({ matchId, status: 'Completed', winner: null }), /NoWinnerDeclared/);

  // Settle & claim
  sim.updateFixtureStatus({ matchId, status: 'Completed', winner: 'TeamA' });
  assert.throws(() => sim.claimBetPayout({ matchId, user: 'bob' }), /NotAWinner/);
  const receipt = sim.claimBetPayout({ matchId, user: 'alice' });
  assert.equal(receipt.grossUserShare, 10_000_000n);
  assert.equal(receipt.userFee, 100_000n);
  assert.equal(receipt.burnAmount, 40_000n);
  assert.equal(receipt.jackpotAmount, 40_000n);
  assert.equal(receipt.treasuryAmount, 20_000n);
  assert.equal(receipt.userNetShare, 9_900_000n);
  assert.throws(() => sim.claimBetPayout({ matchId, user: 'alice' }), /AlreadyClaimed/);

  // Negative invariant verifier tests — prove assertLedgerInvariants catches corruption!
  const cleanSnap = sim.snapshot();
  assert.equal(assertLedgerInvariants(cleanSnap).conserved, true);

  // 1. Base-unit leak (-1 base unit from treasury)
  const leakedSnap = structuredClone(cleanSnap);
  leakedSnap.treasuryBalance -= 1n;
  assert.throws(() => assertLedgerInvariants(leakedSnap), /Base-unit conservation violation/);

  // 2. Vault accounting mismatch
  const badVaultSnap = structuredClone(cleanSnap);
  badVaultSnap.fixtures[matchId].vaultBalance = 5n;
  assert.throws(() => assertLedgerInvariants(badVaultSnap), /vaultBalance .* != expected/);

  // 3. u64::MAX overflow corruption
  const overflowSnap = structuredClone(cleanSnap);
  overflowSnap.fixtures[matchId].poolA = MAX_U64 + 1n;
  assert.throws(() => assertLedgerInvariants(overflowSnap), /outside u64/);

  // 4. NaN telemetry corruption
  const nanSnap = structuredClone(cleanSnap);
  nanSnap.fixtures[matchId].telemetry.impliedOddsA = Number.NaN;
  assert.throws(() => assertLedgerInvariants(nanSnap), /non-finite numeric metric/);

  // 5. totalClaimed > totalPool corruption
  const overClaimSnap = structuredClone(cleanSnap);
  overClaimSnap.fixtures[matchId].totalClaimed = 10_000_001n;
  assert.throws(() => assertLedgerInvariants(overClaimSnap), /totalClaimed .* > totalPool/);
});

test('runChaosHarness is 100% offline, deterministic across identical seeds, and varies across distinct seeds', async () => {
  const run1 = await runChaosHarness({ rootDir: REPO_ROOT, strict: true, seed: 20261222, fuzzTrials: 12 });
  const run2 = await runChaosHarness({ rootDir: REPO_ROOT, strict: true, seed: 20261222, fuzzTrials: 12 });
  const run3 = await runChaosHarness({ rootDir: REPO_ROOT, strict: true, seed: 77777777, fuzzTrials: 12 });

  assert.equal(run1.summary.status, 'PASS');
  assert.equal(run1.summary.failedScenarios, 0);
  assert.equal(run1.summary.totalSuites, 3);
  assert.equal(run1.summary.passedSuites, 3);
  assert.equal(run1.networkIsolation.externalCallsAttempted, 0);
  assert.equal(run1.networkIsolation.externalCallsBlocked, 0);
  assert.ok(run1.networkIsolation.mockedCallsHandled > 0);
  assert.equal(run1.digest, run2.digest, 'Identical seed must yield identical SHA-256 simulation digest');
  assert.notEqual(run1.digest, run3.digest, 'Distinct seed must produce distinct digest');

  const formatted = formatChaosReport(run1);
  assert.match(formatted, /OVERALL: PASS/);
  assert.match(formatted, /0 external attempted/);
});

test('Negative regression proof: chaos harness FAILS loudly when RPC genesis, Jito err, rate limiter, or SSRF guards are sabotaged', async () => {
  const mods = await loadGoalchainModules(REPO_ROOT);

  // 1. Sabotage verifyDevnetConnection (permits mainnet genesis) & waitForBundleConfirmation (ignores on-chain err)
  const sabotagedRpcSuite = await runAdversarialRpcFaultSuite({
    rootDir: REPO_ROOT,
    modules: mods,
    deps: {
      sdk: {
        ...mods.sdk,
        verifyDevnetConnection: async () => 'devnet', // BUG: bypasses genesis check
      },
      jito: {
        ...mods.jito,
        waitForBundleConfirmation: async (_conn, bundleId) => ({
          bundle_id: bundleId,
          status: 'Landed', // BUG: ignores txStatus.value.err !== null
        }),
      },
    },
  });
  assert.equal(sabotagedRpcSuite.status, 'FAIL');
  assert.equal(
    sabotagedRpcSuite.scenarios.find((s) => s.id === 'rpc-spoofed-mainnet-genesis-rejection')?.status,
    'FAIL',
  );
  assert.equal(
    sabotagedRpcSuite.scenarios.find((s) => s.id === 'jito-landed-with-err-and-tip-chaos')?.status,
    'FAIL',
  );

  // 2. Sabotage rate limiter (unbounded memory, ignores IPv6 /64) & SSRF validator (always ok)
  const brokenRateLimiter = () => {
    const map = new Map();
    return {
      check: (k) => {
        map.set(k, (map.get(k) || 0) + 1);
        return { allowed: true, remaining: 99, resetAt: Date.now() + 60_000, retryAfterSec: 0 };
      },
      middleware: (_req, _res, next) => next(),
      size: () => map.size,
      clear: () => map.clear(),
    };
  };
  const sabotagedApiSuite = await runApiSecurityStressSuite({
    rootDir: REPO_ROOT,
    modules: mods,
    deps: {
      createRateLimiter: brokenRateLimiter,
      apiSecurity: {
        ...mods.apiSecurity,
        validateAlertWebhookUrl: () => ({ ok: true, value: 'http://169.254.169.254' }),
      },
    },
  });
  assert.equal(sabotagedApiSuite.status, 'FAIL');
  assert.equal(
    sabotagedApiSuite.scenarios.find((s) => s.id === 'api-rate-limiter-ipv6-64-and-bounded-memory')?.status,
    'FAIL',
  );
  assert.equal(
    sabotagedApiSuite.scenarios.find((s) => s.id === 'api-xff-spoofing-and-ops-auth-assault')?.status,
    'FAIL',
  );
  assert.equal(
    sabotagedApiSuite.scenarios.find((s) => s.id === 'api-ssrf-webhook-attack-matrix')?.status,
    'FAIL',
  );
});

test('Chaos harness CLI supports --strict, --json, --seed, --help and exits 1 on invalid flags', () => {
  const jsonOut = execFileSync(
    process.execPath,
    [CHAOS_CLI, '--strict', '--json', '--seed', '20261222', '--fuzz-trials', '10'],
    { encoding: 'utf8' },
  );
  const parsed = JSON.parse(jsonOut);
  assert.equal(parsed.summary.status, 'PASS');
  assert.equal(parsed.summary.failedScenarios, 0);
  assert.equal(parsed.networkIsolation.externalCallsAttempted, 0);
  assert.equal(parsed.strict, true);

  const helpRes = spawnSync(process.execPath, [CHAOS_CLI, '--help'], { encoding: 'utf8' });
  assert.equal(helpRes.status, 0);
  assert.match(helpRes.stdout, /--strict/);

  const badSeed = spawnSync(process.execPath, [CHAOS_CLI, '--seed', 'not-a-seed'], { encoding: 'utf8' });
  assert.equal(badSeed.status, 1);

  const badFlag = spawnSync(process.execPath, [CHAOS_CLI, '--nonexistent-flag'], { encoding: 'utf8' });
  assert.equal(badFlag.status, 1);

  assert.throws(() => parseChaosArgs(['--fuzz-trials', '0']), RangeError);
});

test('CI Gate parsers and summary table accurately format passing and failing gates', () => {
  const sampleNodeOut = `
✔ case 1 (1ms)
ℹ tests 15
ℹ pass 14
ℹ fail 1
ℹ skipped 0
`;
  assert.deepEqual(parseNodeTestCounts(sampleNodeOut), {
    total: 15,
    pass: 14,
    fail: 1,
    cancelled: 0,
    skipped: 0,
  });
  assert.equal(parseNodeTestCounts('no test output'), null);

  const sampleWebappOut = `
check-i18n-keys: OK — 384 used keys all present in en+es
OVERALL: PASS — 33 checks, 0 failed
check-route-meta: 170 passed, 0 failed
`;
  const parsedStatic = parseWebappStaticCounts(sampleWebappOut);
  assert.deepEqual(parsedStatic.warmup, { pass: 33, fail: 0, ok: true });
  assert.deepEqual(parsedStatic.routeMeta, { pass: 170, fail: 0 });
  assert.equal(parsedStatic.i18nOk, true);

  assert.throws(() => parseCiArgs(['--seed', 'abc']), RangeError);
  assert.throws(() => parseCiArgs(['--bad-arg']), RangeError);
});

test('CI Gate failure-path assertions: failing gate, --fail-fast skipping, invalid JSON audit, and unknown --only selector', () => {
  // 1. Failing custom gate without --fail-fast runs all remaining gates and reports FAIL
  const failReport = runCiGate({
    rootDir: REPO_ROOT,
    failFast: false,
    gates: [
      {
        id: 'pass-1',
        label: 'Pass Gate',
        kind: 'custom',
        cwd: REPO_ROOT,
        cmd: process.execPath,
        args: ['-e', 'console.log("ok")'],
      },
      {
        id: 'fail-2',
        label: 'Broken Gate',
        kind: 'custom',
        cwd: REPO_ROOT,
        cmd: process.execPath,
        args: ['-e', 'console.error("simulated_failure"); process.exit(1)'],
      },
      {
        id: 'pass-3',
        label: 'After Fail Gate',
        kind: 'custom',
        cwd: REPO_ROOT,
        cmd: process.execPath,
        args: ['-e', 'console.log("still ran")'],
      },
    ],
  });
  assert.equal(failReport.summary.status, 'FAIL');
  assert.equal(failReport.summary.passedGates, 2);
  assert.equal(failReport.summary.failedGates, 1);
  assert.equal(failReport.summary.skippedGates, 0);
  assert.match(failReport.gates[1].stderrTail, /simulated_failure/);

  const table = formatSummaryTable(failReport);
  assert.match(table, /OVERALL\s+FAIL/);
  assert.match(table, /FAILURE DETAILS/);
  assert.match(table, /simulated_failure/);

  // 2. With --fail-fast, gates after failure are SKIPPED
  const fastFailReport = runCiGate({
    rootDir: REPO_ROOT,
    failFast: true,
    gates: [
      {
        id: 'fail-first',
        label: 'Fail First',
        kind: 'custom',
        cwd: REPO_ROOT,
        cmd: process.execPath,
        args: ['-e', 'process.exit(1)'],
      },
      {
        id: 'never-run',
        label: 'Should Skip',
        kind: 'custom',
        cwd: REPO_ROOT,
        cmd: process.execPath,
        args: ['-e', 'process.exit(0)'],
      },
    ],
  });
  assert.equal(fastFailReport.summary.status, 'FAIL');
  assert.equal(fastFailReport.summary.failedGates, 1);
  assert.equal(fastFailReport.summary.skippedGates, 1);
  assert.equal(fastFailReport.gates[1].status, 'SKIPPED');

  // 3. Malformed JSON output from a devnet-audit gate fails even if child exits 0
  const badJsonReport = runCiGate({
    rootDir: REPO_ROOT,
    gates: [
      {
        id: 'bad-audit',
        label: 'Corrupt Audit',
        kind: 'devnet-audit',
        cwd: REPO_ROOT,
        cmd: process.execPath,
        args: ['-e', 'console.log("not-valid-json")'],
      },
    ],
  });
  assert.equal(badJsonReport.summary.status, 'FAIL');
  assert.match(badJsonReport.gates[0].detail, /Invalid audit JSON/);

  // 4. Unknown --only selector throws RangeError programmatically and exits 1 via CLI
  assert.throws(() => runCiGate({ rootDir: REPO_ROOT, only: ['nonexistent-gate'] }), RangeError);
  const badOnlyCli = spawnSync(process.execPath, [CI_GATE_CLI, '--only', 'nonexistent-gate'], {
    encoding: 'utf8',
  });
  assert.equal(badOnlyCli.status, 1);
});

test('CI Gate CLI catches a real mainnet-RPC audit violation in an isolated workspace and exits 1 with valid JSON', () => {
  withTempWorkspace((tmp) => {
    // Copy minimal audit & harness scripts into temp repo root and inject a mainnet RPC leak
    fs.mkdirSync(path.join(tmp, 'scripts'), { recursive: true });
    fs.copyFileSync(
      path.join(REPO_ROOT, 'scripts/goalchain_devnet_audit.mjs'),
      path.join(tmp, 'scripts/goalchain_devnet_audit.mjs'),
    );
    fs.mkdirSync(path.join(tmp, 'goalchain_oracle/src'), { recursive: true });
    fs.writeFileSync(
      path.join(tmp, 'goalchain_oracle/src/bad_mainnet.ts'),
      'export const RPC = "https://api.mainnet-beta.solana.com";\n',
      'utf8',
    );

    const res = spawnSync(
      process.execPath,
      [CI_GATE_CLI, '--root', tmp, '--only', 'devnet-audit', '--json'],
      { encoding: 'utf8' },
    );
    assert.equal(res.status, 1, 'CI gate must exit 1 when devnet-audit reports blocking violations');
    const parsed = JSON.parse(res.stdout);
    assert.equal(parsed.summary.status, 'FAIL');
    assert.equal(parsed.summary.failedGates, 1);
    assert.equal(parsed.gates[0].id, 'devnet-audit');
    assert.equal(parsed.gates[0].status, 'FAIL');
    assert.ok(parsed.gates[0].metrics.block >= 1);
  });
});

test('CI Gate CLI passes --only devnet-audit,devnet-chaos --json cleanly against live repository', () => {
  const out = execFileSync(
    process.execPath,
    [CI_GATE_CLI, '--only', 'devnet-audit,devnet-chaos', '--json'],
    { encoding: 'utf8' },
  );
  const parsed = JSON.parse(out);
  assert.equal(parsed.summary.status, 'PASS');
  assert.equal(parsed.summary.passedGates, 2);
  assert.equal(parsed.summary.failedGates, 0);
  assert.equal(parsed.gates[0].id, 'devnet-audit');
  assert.equal(parsed.gates[0].metrics.block, 0);
  assert.equal(parsed.gates[1].id, 'devnet-chaos');
  assert.equal(parsed.gates[1].metrics.externalCallsAttempted, 0);
});

test('Architecture doc exists and passes goalchain_devnet_audit policy-language scan with zero violations', () => {
  assert.equal(fs.existsSync(ARCH_DOC), true, `Missing architecture doc: ${ARCH_DOC}`);
  const text = fs.readFileSync(ARCH_DOC, 'utf8');

  // Verify key sections exist
  assert.match(text, /Architecture/i);
  assert.match(text, /Threat|Fault Model/i);
  assert.match(text, /goalchain_devnet_chaos_harness\.mjs/);
  assert.match(text, /goalchain_ci_gate\.mjs/);

  // Must pass strict policy-language scanner with 0 findings
  const violations = scanTextForPolicyViolations(text, 'docs/architecture/DEVNET_CHAOS_HARNESS_20261222.md');
  assert.deepEqual(violations, [], `Policy language violations in arch doc: ${JSON.stringify(violations)}`);

  const targetFindings = checkPolicyLanguageTargets(REPO_ROOT, ['docs/architecture/DEVNET_CHAOS_HARNESS_20261222.md']);
  assert.deepEqual(targetFindings, []);
});

test('Peer-review hardening: strict uint32 seed (incl. seed=0 distinctness) and fuzzTrials NaN/bounds rejection', async () => {
  // seed = 0 is valid and produces a distinct stream from seed = 1 and DEFAULT_SEED
  assert.equal(normalizeSeed(0), 0);
  assert.equal(normalizeSeed(MAX_UINT32), MAX_UINT32);
  const rng0 = createSeededRng(0);
  const rng1 = createSeededRng(1);
  const seq0 = Array.from({ length: 8 }, () => rng0.nextInt(0, 1_000_000));
  const seq1 = Array.from({ length: 8 }, () => rng1.nextInt(0, 1_000_000));
  assert.notDeepEqual(seq0, seq1, 'seed=0 must not silently collide with seed=1');

  // Huge BigInt span (> 2^64) works without truncation
  const bigRng = createSeededRng(12345);
  const bigVal = bigRng.nextBigInt(0n, (1n << 80n));
  assert.ok(bigVal >= 0n && bigVal <= (1n << 80n));

  // Invalid / NaN / out-of-range seeds rejected everywhere (never silently coerced)
  for (const badSeed of [Number.NaN, Number.POSITIVE_INFINITY, -1, 1.5, MAX_UINT32 + 1, '20261222', null, {}]) {
    assert.throws(() => normalizeSeed(badSeed), RangeError);
    assert.throws(() => createSeededRng(badSeed), RangeError);
    await assert.rejects(() => runChaosHarness({ rootDir: REPO_ROOT, seed: badSeed }), RangeError);
    await assert.rejects(() => runFixtureLifecycleSimulation({ rootDir: REPO_ROOT, seed: badSeed }), RangeError);
    assert.throws(() => runCiGate({ rootDir: REPO_ROOT, seed: badSeed }), RangeError);
  }

  // Invalid / NaN / out-of-range fuzzTrials rejected (never silently runs 0 trials)
  for (const badTrials of [Number.NaN, 0, -5, 1.5, MAX_FUZZ_TRIALS + 1, '10', null]) {
    assert.throws(() => normalizeFuzzTrials(badTrials), RangeError);
    await assert.rejects(() => runChaosHarness({ rootDir: REPO_ROOT, fuzzTrials: badTrials }), RangeError);
    await assert.rejects(() => runFixtureLifecycleSimulation({ rootDir: REPO_ROOT, fuzzTrials: badTrials }), RangeError);
  }

  // NaN bounds in nextInt & createMockClock rejected
  assert.throws(() => rng0.nextInt(Number.NaN, 10), RangeError);
  assert.throws(() => rng0.nextInt(0, Number.NaN), RangeError);
  assert.throws(() => rng0.nextInt(0.5, 10), RangeError);
  assert.throws(() => createMockClock(Number.NaN), RangeError);
  assert.throws(() => createMockClock(-1), RangeError);

  // CLI rejects uint32 overflow, missing flag values, and out-of-range --fuzz-trials
  for (const badArgs of [
    ['--seed', '4294967296'],
    ['--seed'],
    ['--seed', '--json'],
    ['--fuzz-trials', '501'],
    ['--fuzz-trials'],
    ['--root'],
    ['--root', '--strict'],
  ]) {
    assert.throws(() => parseChaosArgs(badArgs), RangeError);
  }
  const overflowSeedCli = spawnSync(process.execPath, [CHAOS_CLI, '--seed', '4294967296'], { encoding: 'utf8' });
  assert.equal(overflowSeedCli.status, 1);

  // Programmatic seed=0 yields a valid distinct digest from default seed
  const runZero = await runChaosHarness({ rootDir: REPO_ROOT, strict: true, seed: 0, fuzzTrials: 3 });
  const runDefault = await runChaosHarness({ rootDir: REPO_ROOT, strict: true, seed: 20261222, fuzzTrials: 3 });
  assert.equal(runZero.summary.status, 'PASS');
  assert.equal(runZero.seed, 0);
  assert.notEqual(runZero.digest, runDefault.digest);
});

test('Peer-review hardening: FixtureLedgerSimulator blocks post-settlement bets, illegal status flips, pool overflow, and mixed outflows', () => {
  const clock = createMockClock(1_798_000_000_000);
  assert.throws(() => new FixtureLedgerSimulator({ config: { cutoffBufferSeconds: 86_401 } }), /cutoffBufferSeconds/);

  const sim = new FixtureLedgerSimulator({
    config: { feeBps: 100, feeBurnBps: 4000, feeJackpotBps: 4000, cutoffBufferSeconds: 300 },
    clock,
    initialAccounts: { alice: 1_000_000n, bob: 1_000_000n, carol: 1_000_000n },
  });
  const id = 'HARDEN-FX-01';
  sim.createFixture({ matchId: id, teamA: 'A', teamB: 'B', startTimestamp: clock.unixSeconds() + 3600 });
  sim.placeBet({ matchId: id, user: 'alice', prediction: 'TeamA', amount: 500_000n });

  // Zero-bet, empty user, premature dust sweep, unexpected winner on non-Completed status
  assert.throws(() => sim.placeBet({ matchId: id, user: 'bob', prediction: 'TeamB', amount: 0n }), /InvalidBetAmount/);
  assert.throws(() => sim.placeBet({ matchId: id, user: '', prediction: 'TeamB', amount: 10n }), /InvalidUser/);
  assert.throws(() => sim.sweepFixtureDust({ matchId: id }), /MatchNotFinished/);
  assert.throws(() => sim.updateFixtureStatus({ matchId: id, status: 'Live', winner: 'TeamA' }), /UnexpectedWinnerForStatus/);

  // Complete, block post-settlement bet and backward transition to Upcoming/Live
  sim.updateFixtureStatus({ matchId: id, status: 'Completed', winner: 'TeamA' });
  assert.throws(() => sim.placeBet({ matchId: id, user: 'bob', prediction: 'TeamA', amount: 100n }), /BettingClosed/);
  assert.throws(() => sim.updateFixtureStatus({ matchId: id, status: 'Upcoming', winner: null }), /InvalidStatusTransition/);
  assert.throws(() => sim.updateFixtureStatus({ matchId: id, status: 'Live', winner: null }), /InvalidStatusTransition/);

  // After a claim, status cannot even flip to Cancelled
  sim.claimBetPayout({ matchId: id, user: 'alice' });
  assert.throws(() => sim.updateFixtureStatus({ matchId: id, status: 'Cancelled', winner: null }), /FixtureAlreadySettled/);

  // Cancelled fixture cannot revert to Completed or accept bets
  const cancelId = 'HARDEN-FX-02';
  sim.createFixture({ matchId: cancelId, teamA: 'A', teamB: 'B', startTimestamp: clock.unixSeconds() + 3600 });
  sim.placeBet({ matchId: cancelId, user: 'bob', prediction: 'TeamB', amount: 200_000n });
  sim.updateFixtureStatus({ matchId: cancelId, status: 'Cancelled', winner: null });
  assert.throws(() => sim.placeBet({ matchId: cancelId, user: 'carol', prediction: 'TeamA', amount: 100n }), /BettingClosed/);
  assert.throws(() => sim.updateFixtureStatus({ matchId: cancelId, status: 'Completed', winner: 'TeamB' }), /InvalidStatusTransition/);

  // Real u64 pool overflow with valid 1n bet on MAX_U64 pool rolls back atomically
  const fullSim = new FixtureLedgerSimulator({
    clock,
    initialAccounts: { w1: MAX_U64 - 1n, w2: 1n },
  });
  fullSim.createFixture({ matchId: 'FULL', teamA: 'A', teamB: 'B', startTimestamp: clock.unixSeconds() + 3600 });
  fullSim.placeBet({ matchId: 'FULL', user: 'w1', prediction: 'TeamA', amount: MAX_U64 - 1n });
  fullSim.placeBet({ matchId: 'FULL', user: 'w2', prediction: 'TeamB', amount: 1n });
  assert.throws(
    () => fullSim.placeBet({ matchId: 'FULL', user: 'w3', prediction: 'Draw', amount: 1n }),
    /MathOverflow/,
  );
  assert.equal(fullSim.fixtures.get('FULL').vaultBalance, MAX_U64);

  // assertLedgerInvariants catches simultaneous claims+refunds, unsettled outflows, missing winner, and negative telemetry
  const snap = sim.snapshot();
  const mixedOutflow = {
    ...snap,
    fixtures: {
      ...snap.fixtures,
      [id]: { ...snap.fixtures[id], totalClaimed: 250_000n, totalRefunded: 250_000n, vaultBalance: 0n },
    },
  };
  assert.throws(() => assertLedgerInvariants(mixedOutflow), /mutually exclusive outflows/);

  const unsettledOutflow = {
    ...snap,
    fixtures: {
      ...snap.fixtures,
      [id]: { ...snap.fixtures[id], status: 'Upcoming', winner: null },
    },
  };
  assert.throws(() => assertLedgerInvariants(unsettledOutflow), /outflows .* while fixture status is Upcoming/);

  const negTelemetry = {
    ...snap,
    fixtures: {
      ...snap.fixtures,
      [id]: { ...snap.fixtures[id], telemetry: { ...snap.fixtures[id].telemetry, impliedOddsA: -1 } },
    },
  };
  assert.throws(() => assertLedgerInvariants(negTelemetry), /negative numeric metric/);
});

test('Peer-review hardening: swallowed unmocked external fetch inside standalone RPC suite still FAILS scenario', async () => {
  const mods = await loadGoalchainModules(REPO_ROOT);
  const tracker = { externalCallsAttempted: 0, externalCallsBlocked: 0, mockedCallsHandled: 0 };

  const suite = await runAdversarialRpcFaultSuite({
    rootDir: REPO_ROOT,
    modules: mods,
    networkTracker: tracker,
    deps: {
      jito: {
        ...mods.jito,
        // Sabotage: attempts unmocked external fetch and swallows OfflineNetworkEscapeError!
        fetchTipAccounts: async () => {
          try {
            await fetch('https://evil-unmocked-mainnet.example/escape');
          } catch {
            // swallowed!
          }
          return [{ account: mods.web3.Keypair.generate().publicKey.toBase58() }];
        },
      },
    },
  });

  assert.equal(suite.status, 'FAIL');
  const jitoScenario = suite.scenarios.find((s) => s.id === 'jito-landed-with-err-and-tip-chaos');
  assert.equal(jitoScenario?.status, 'FAIL');
  assert.match(jitoScenario?.error || '', /unmocked external network attempt/i);
  assert.ok(tracker.externalCallsAttempted >= 1);
});

test('Peer-review hardening: CI Gate blocks false-greens (0 tests, cancelled tests, missing webapp checks, empty chaos/audit JSON, timeouts, and bad --only/--seed)', () => {
  // 1. node-test gate with 0 tests or missing summary or cancelled test MUST FAIL even with exit 0
  for (const script of [
    'console.log("nothing ran")',
    'console.log("ℹ tests 0\\nℹ pass 0\\nℹ fail 0")',
    'console.log("ℹ tests 3\\nℹ pass 2\\nℹ fail 0\\nℹ cancelled 1")',
  ]) {
    const rep = runCiGate({
      rootDir: REPO_ROOT,
      gates: [
        { id: 'nt', label: 'Node Test', kind: 'node-test', cwd: REPO_ROOT, cmd: process.execPath, args: ['-e', script] },
      ],
    });
    assert.equal(rep.summary.status, 'FAIL', `node-test must fail for script: ${script}`);
  }

  // Multi-block node:test summary sums across invocations (catches earlier failure masked by later pass)
  const multiCounts = parseNodeTestCounts(
    'ℹ tests 4\nℹ pass 3\nℹ fail 1\nℹ cancelled 0\nℹ skipped 0\nℹ tests 2\nℹ pass 2\nℹ fail 0\nℹ cancelled 0\nℹ skipped 0\n',
  );
  assert.deepEqual(multiCounts, { total: 6, pass: 5, fail: 1, cancelled: 0, skipped: 0 });

  // 2. webapp-suite echoing "npm run check:i18n" without OK or missing route-meta/warmup MUST FAIL
  const fakeWebapp = runCiGate({
    rootDir: REPO_ROOT,
    gates: [
      {
        id: 'web',
        label: 'Webapp',
        kind: 'webapp-suite',
        cwd: REPO_ROOT,
        cmd: process.execPath,
        args: ['-e', 'console.log("ℹ tests 7\\nℹ pass 7\\nℹ fail 0\\n> npm run check:i18n\\nOVERALL: PASS — 33 checks, 0 failed")'],
      },
    ],
  });
  assert.equal(fakeWebapp.summary.status, 'FAIL');
  assert.equal(fakeWebapp.gates[0].metrics.static.i18nOk, false);

  // 3. devnet-chaos exiting 0 with 0 scenarios or non-numeric failedScenarios MUST FAIL
  for (const payload of [
    { summary: { status: 'PASS', totalScenarios: 0, passedScenarios: 0, failedScenarios: 0, totalAssertions: 0, warnings: 0 }, networkIsolation: { externalCallsAttempted: 0, externalCallsBlocked: 0 }, digest: 'a'.repeat(64) },
    { summary: { status: 'PASS', totalScenarios: 1, passedScenarios: 1, failedScenarios: 'NaN', totalAssertions: 1, warnings: 0 }, networkIsolation: { externalCallsAttempted: 0, externalCallsBlocked: 0 }, digest: 'a'.repeat(64) },
  ]) {
    const rep = runCiGate({
      rootDir: REPO_ROOT,
      gates: [
        {
          id: 'chaos',
          label: 'Chaos',
          kind: 'devnet-chaos',
          cwd: REPO_ROOT,
          cmd: process.execPath,
          args: ['-e', `console.log(${JSON.stringify(JSON.stringify(payload))})`],
        },
      ],
    });
    assert.equal(rep.summary.status, 'FAIL');
  }

  // 4. devnet-audit exiting 0 with missing integer block count, OR exiting 1 while printing PASS JSON -> MUST FAIL
  const badAuditSchema = runCiGate({
    rootDir: REPO_ROOT,
    gates: [
      {
        id: 'aud1',
        label: 'Audit Schema',
        kind: 'devnet-audit',
        cwd: REPO_ROOT,
        cmd: process.execPath,
        args: ['-e', 'console.log(JSON.stringify({ summary: { status: "PASS" } }))'],
      },
      {
        id: 'aud2',
        label: 'Audit NonZero Exit',
        kind: 'devnet-audit',
        cwd: REPO_ROOT,
        cmd: process.execPath,
        args: ['-e', 'console.log(JSON.stringify({ summary: { status: "PASS", block: 0, warn: 0 } })); process.exit(1)'],
      },
    ],
  });
  assert.equal(badAuditSchema.summary.status, 'FAIL');
  assert.equal(badAuditSchema.gates[0].status, 'FAIL');
  assert.equal(badAuditSchema.gates[1].status, 'FAIL');

  // 5. Timeout enforcement surfaces timedOut=true and fails gate
  const timeoutRep = runCiGate({
    rootDir: REPO_ROOT,
    timeoutMs: 120,
    gates: [
      {
        id: 'hang',
        label: 'Hung Gate',
        kind: 'custom',
        cwd: REPO_ROOT,
        cmd: process.execPath,
        args: ['-e', 'setTimeout(() => {}, 10000)'],
      },
    ],
  });
  assert.equal(timeoutRep.summary.status, 'FAIL');
  assert.equal(timeoutRep.gates[0].timedOut, true);
  assert.match(timeoutRep.gates[0].detail, /Timed out/i);

  // 6. Empty gates list, empty/malformed --only, and overflow --seed NEVER silently succeed
  assert.equal(runCiGate({ rootDir: REPO_ROOT, gates: [] }).summary.status, 'FAIL');
  assert.throws(() => runCiGate({ rootDir: REPO_ROOT, only: [] }), RangeError);
  assert.throws(() => runCiGate({ rootDir: REPO_ROOT, only: ['sdk', ''] }), RangeError);
  assert.throws(() => runCiGate({ rootDir: REPO_ROOT, timeoutMs: Number.NaN }), RangeError);
  for (const badCli of [
    ['--only'],
    ['--only', ''],
    ['--only', ',,,'],
    ['--only', 'sdk,,api'],
    ['--only', '--json'],
    ['--seed', '4294967296'],
    ['--seed'],
    ['--root'],
  ]) {
    assert.throws(() => parseCiArgs(badCli), RangeError);
  }
  const emptyOnlyCli = spawnSync(process.execPath, [CI_GATE_CLI, '--only', ',,,'], { encoding: 'utf8' });
  assert.equal(emptyOnlyCli.status, 1);
});
