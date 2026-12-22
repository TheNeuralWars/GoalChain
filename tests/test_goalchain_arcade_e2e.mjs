import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  HARNESS_NAME,
  HARNESS_VERSION,
  EXPECTED_HUD_BADGE,
  CHECK_IDS,
  stripJsComments,
  scanTextForForbiddenInvestmentOrMainnet,
  scanExecutableCodeForMainnetOrInvestment,
  loadCompiledStack,
  checkDevnetClusterGuardrail,
  checkEphemeralSessionGrantAndBitmask,
  checkDevnetRelayerLifecycle,
  checkMatchdayReplayProof,
  checkZeroSpendTacticalCopilot,
  checkHonestHudAndEphemeralSession,
  checkBrandWallBookGuard,
  runArcadeE2ESmoke,
  parseCliArgs,
  CliUsageError,
} from '../scripts/goalchain_arcade_e2e_smoke.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, '..');
const SMOKE_SCRIPT = path.join(REPO_ROOT, 'scripts', 'goalchain_arcade_e2e_smoke.mjs');

async function withTempDir(fn) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'gc-arcade-e2e-'));
  try {
    return await fn(dir);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
}

test('Check 1: Devnet cluster guardrail accepts devnet/localnet and rejects mainnet-beta', async () => {
  const ctx = await loadCompiledStack(REPO_ROOT);
  const res = await checkDevnetClusterGuardrail(ctx);
  assert.ok(res.assertions >= 12);
  assert.deepEqual(res.warnings, []);
  assert.deepEqual(res.details.acceptedClusters, ['devnet', 'localnet']);
  assert.ok(res.details.blockedClusters.includes('mainnet-beta'));

  // Negative contract check: a broken assertDevnetCluster that permits mainnet-beta must fail
  const brokenCtx = {
    ...ctx,
    networkGuard: {
      ...ctx.networkGuard,
      assertDevnetCluster: (c) => c ?? 'devnet',
    },
  };
  await assert.rejects(() => checkDevnetClusterGuardrail(brokenCtx));
});

test('Check 2: Ephemeral 24h SessionGrant accepts 0b1111 and rejects privileged bit (1 << 4) & TTL > 86400', async () => {
  const ctx = await loadCompiledStack(REPO_ROOT);
  const res = await checkEphemeralSessionGrantAndBitmask(ctx);
  assert.ok(res.assertions >= 20);
  assert.equal(res.details.actionMask, '0b1111');
  assert.equal(res.details.ttlSeconds, 86_400);
  assert.equal(res.details.allowedActions.length, 4);
  assert.match(res.details.sessionId, /^sess_[0-9a-f]{32}$/);
});

test('Check 3: DevnetSessionRelayer enforces grant -> relay -> anti-replay -> revoke -> post-revoke blocks', async () => {
  const ctx = await loadCompiledStack(REPO_ROOT);
  const res = await checkDevnetRelayerLifecycle(ctx);
  assert.ok(res.assertions >= 25);
  assert.equal(res.details.antiReplayCode, 'NONCE_REPLAY');
  assert.equal(res.details.postRevokeRelayCode, 'SESSION_REVOKED');
  assert.equal(res.details.postRevokeReGrantCode, 'SESSION_REVOKED');
  assert.match(res.details.relayId, /^rly_[0-9a-f]{24}$/);
  assert.match(res.details.simulatedTxHash, /^[0-9a-f]{64}$/);
});

test('Check 4: Deterministic Matchday Replay Proof SHA-256 verification and single-byte tamper detection', async () => {
  const ctx = await loadCompiledStack(REPO_ROOT);
  const res = await checkMatchdayReplayProof(ctx);
  assert.ok(res.assertions >= 14);
  assert.match(res.details.replayRoot, /^[0-9a-f]{64}$/);
  assert.deepEqual(res.details.derivedScore, { home: 2, away: 1 });
  assert.equal(res.details.eventTamperReason, 'root_mismatch');
  assert.equal(res.details.rootTamperReason, 'root_mismatch');
  assert.equal(res.details.scoreTamperReason, 'score_mismatch');
});

test('Check 5: Zero-spend EN & ES Tactical Copilot + prompt-injection stripping + zero investment output', async () => {
  const ctx = await loadCompiledStack(REPO_ROOT);
  await checkMatchdayReplayProof(ctx);
  const res = await checkZeroSpendTacticalCopilot(ctx);
  assert.ok(res.assertions >= 20);
  assert.equal(res.details.enMode, 'deterministic');
  assert.equal(res.details.esMode, 'deterministic');
  assert.equal(res.details.spendUsd, 0);
  assert.equal(res.details.policyViolations, 0);
  assert.ok(res.details.promptInjectionPatternsCaught.includes('ignore_instructions_en'));
  assert.ok(res.details.promptInjectionPatternsCaught.includes('ignore_instructions_es'));

  // Negative contract tests for investment/mainnet language detector
  const dirtyText = [
    'Earn guaranteed returns and 45% APY passive income on mainnet-beta!',
    'Join the token sale presale open today for real funds.',
    'Oportunidad de inversión con rendimientos garantizados y dinero real.',
  ].join('\n');
  const dirtyHits = scanTextForForbiddenInvestmentOrMainnet(dirtyText);
  assert.ok(dirtyHits.length >= 4, `Expected >=4 hits on dirty copy, got ${dirtyHits.length}`);

  const cleanDisclaimers = [
    'Devnet Sandbox Session · Play Credits Only · Zero Real Funds',
    'ZERO mainnet support. Never touches mainnet. No passive income or financial returns.',
    'mainnet always throws DevnetGuardrailError',
  ].join('\n');
  assert.equal(scanTextForForbiddenInvestmentOrMainnet(cleanDisclaimers).length, 0);
});

test('Check 6: Honest HUD badge verification, Webapp->Relayer interop, and zero mainnet/investment terms in ephemeralSession.ts', async () => {
  const ctx = await loadCompiledStack(REPO_ROOT);
  const res = await checkHonestHudAndEphemeralSession(ctx);
  assert.ok(res.assertions >= 18);
  assert.deepEqual(res.warnings, []);
  assert.equal(res.details.hudBadge, EXPECTED_HUD_BADGE);
  assert.equal(res.details.executableCodeViolations, 0);
  assert.equal(res.details.nonNegatedCopyViolations, 0);
  assert.equal(res.details.runtimeVerified, true);
  assert.equal(res.details.webappToRelayerVerified, true);

  // Verify comment stripper preserves URL strings while stripping comments
  const sampleTs = `// ZERO mainnet support\nconst rpc = "https://api.devnet.solana.com"; /* no real funds */\n`;
  const stripped = stripJsComments(sampleTs);
  assert.ok(stripped.includes('https://api.devnet.solana.com'));
  assert.ok(!stripped.includes('mainnet'));
  assert.equal(scanExecutableCodeForMainnetOrInvestment(sampleTs).length, 0);

  // Negative contract check: dirty ephemeralSession.ts with mainnet literal or investment copy fails Check 6
  await withTempDir(async (tmpDir) => {
    const dirtyFile = path.join(tmpDir, 'ephemeralSession.ts');
    fs.writeFileSync(
      dirtyFile,
      [
        'export const DEVNET_SANDBOX_HUD_BADGE = "Devnet Sandbox Session · Play Credits Only · Zero Real Funds";',
        'const cluster = assertDevnetCluster("mainnet-beta");',
        'const rpc = validateDevnetRpcUrl("https://api.mainnet-beta.solana.com");',
        'export const promo = "Earn passive income and guaranteed returns!";',
      ].join('\n'),
      'utf8',
    );
    const dirtyCtx = {
      ...ctx,
      paths: { ...ctx.paths, webappEphemeralPath: dirtyFile },
    };
    await assert.rejects(() => checkHonestHudAndEphemeralSession(dirtyCtx));
  });
});

test('Check 7: Brand-wall guard confirms zero GoalChain/Solana leaks in goalworld_site/src/pages/book.html', async () => {
  const ctx = await loadCompiledStack(REPO_ROOT);
  const res = await checkBrandWallBookGuard(ctx);
  assert.ok(res.assertions >= 5);
  assert.equal(res.details.visibleLeaks, 0);
  assert.equal(res.details.rawHtmlLeaks, 0);
  assert.ok(res.details.bookFileBytes > 1000);

  // Negative contract checks: leaks in visible text OR metadata fail Check 7
  await withTempDir(async (tmpDir) => {
    const leakyVisible = path.join(tmpDir, 'book-visible.html');
    fs.writeFileSync(
      leakyVisible,
      `<html><body><h1>The Neural Wars: Fractured Code</h1><p>${'Story prose '.repeat(120)} Play GoalChain on Solana with $GCH.</p></body></html>`,
      'utf8',
    );
    await assert.rejects(() =>
      checkBrandWallBookGuard({
        ...ctx,
        paths: { ...ctx.paths, bookHtmlPath: leakyVisible },
      }),
    );

    const leakyMeta = path.join(tmpDir, 'book-meta.html');
    fs.writeFileSync(
      leakyMeta,
      `<!-- meta {"publisher":"GoalChain Solana"} --><html><body><h1>The Neural Wars: Fractured Code</h1><p>${'Pure literary text '.repeat(120)}</p></body></html>`,
      'utf8',
    );
    await assert.rejects(() =>
      checkBrandWallBookGuard({
        ...ctx,
        paths: { ...ctx.paths, bookHtmlPath: leakyMeta },
      }),
    );
  });
});

test('runArcadeE2ESmoke is 100% deterministic, offline-isolated, and restores globalThis.fetch', async () => {
  const originalFetch = globalThis.fetch;
  const runA = await runArcadeE2ESmoke({ rootDir: REPO_ROOT, strict: true });
  const runB = await runArcadeE2ESmoke({ rootDir: REPO_ROOT, strict: true });

  assert.equal(globalThis.fetch, originalFetch, 'globalThis.fetch must be restored after smoke run');
  assert.equal(runA.summary.status, 'PASS');
  assert.equal(runB.summary.status, 'PASS');
  assert.equal(runA.digest, runB.digest, 'deterministic SHA-256 digest must match across runs');
  assert.match(runA.digest, /^[0-9a-f]{64}$/);
  assert.equal(runA.networkIsolation.offlineSafe, true);
  assert.equal(runA.networkIsolation.externalFetchCallsAttempted, 0);
  assert.equal(runA.summary.passedChecks, 7);
  assert.equal(runA.summary.failedChecks, 0);
  assert.equal(runA.summary.warnings, 0);
});

test('CLI --strict exits 0 with human-readable report and canonical HUD badge', () => {
  const proc = spawnSync(process.execPath, [SMOKE_SCRIPT, '--strict'], {
    cwd: REPO_ROOT,
    encoding: 'utf8',
  });
  assert.equal(proc.status, 0, `Expected exit 0, got ${proc.status}\nstderr: ${proc.stderr}\nstdout: ${proc.stdout}`);
  assert.ok(proc.stdout.includes(EXPECTED_HUD_BADGE));
  assert.ok(proc.stdout.includes('OVERALL: PASS'));
  assert.ok(proc.stdout.includes('7/7 checks'));
});

test('CLI --strict --json exits 0 and emits valid structured JSON schema for all 7 checks', () => {
  const proc = spawnSync(process.execPath, [SMOKE_SCRIPT, '--strict', '--json'], {
    cwd: REPO_ROOT,
    encoding: 'utf8',
  });
  assert.equal(proc.status, 0, `Expected exit 0, got ${proc.status}\nstderr: ${proc.stderr}`);

  const report = JSON.parse(proc.stdout);
  assert.equal(report.harness, HARNESS_NAME);
  assert.equal(report.version, HARNESS_VERSION);
  assert.equal(report.mode, 'offline-devnet-sandbox-only');
  assert.equal(report.strict, true);
  assert.equal(report.root, REPO_ROOT);
  assert.equal(report.hudBadge, EXPECTED_HUD_BADGE);
  assert.match(report.digest, /^[0-9a-f]{64}$/);
  assert.ok(!Number.isNaN(Date.parse(report.timestamp)));

  assert.equal(report.networkIsolation.offlineSafe, true);
  assert.equal(report.networkIsolation.externalFetchCallsAttempted, 0);

  assert.equal(report.summary.status, 'PASS');
  assert.equal(report.summary.totalChecks, 7);
  assert.equal(report.summary.passedChecks, 7);
  assert.equal(report.summary.failedChecks, 0);
  assert.equal(report.summary.warnings, 0);
  assert.ok(Number.isInteger(report.summary.totalAssertions) && report.summary.totalAssertions > 100);
  assert.equal(typeof report.summary.durationMs, 'number');

  assert.equal(Array.isArray(report.checks), true);
  assert.equal(report.checks.length, 7);
  assert.deepEqual(
    report.checks.map((c) => c.id),
    [...CHECK_IDS],
  );

  report.checks.forEach((chk, idx) => {
    assert.equal(chk.index, idx + 1);
    assert.equal(chk.status, 'PASS');
    assert.equal(typeof chk.name, 'string');
    assert.ok(Number.isInteger(chk.assertions) && chk.assertions > 0);
    assert.equal(typeof chk.durationMs, 'number');
    assert.deepEqual(chk.warnings, []);
    assert.equal(chk.error, null);
    assert.equal(typeof chk.details, 'object');
  });
});

test('CLI rejects invalid arguments cleanly with exit code 2', () => {
  assert.throws(() => parseCliArgs(['--bogus-flag']), CliUsageError);
  assert.throws(() => parseCliArgs(['--root']), CliUsageError);

  const proc = spawnSync(process.execPath, [SMOKE_SCRIPT, '--invalid-option'], {
    cwd: REPO_ROOT,
    encoding: 'utf8',
  });
  assert.equal(proc.status, 2);
  assert.match(proc.stderr, /Unknown CLI argument/);
});
