#!/usr/bin/env node
/**
 * GoalChain Unified CI Quality Gate
 * ---------------------------------
 * Single-command offline orchestrator that validates the entire GoalChain Play
 * Devnet stack with zero external RPC calls, zero spend, and zero secret reads:
 *
 *   1. sdk             — @goalchain/sdk (build + node:test)
 *   2. api             — goalchain_api (build + node:test)
 *   3. oracle          — goalchain_oracle (lint + build + node:test)
 *   4. webapp          — goalchain_webapp (auto-build if dist/ absent + node:test + i18n + warmup + route-meta)
 *   5. devnet-hygiene  — tests/test_goalchain_devnet_hygiene.mjs
 *   6. devnet-audit    — scripts/goalchain_devnet_audit.mjs --strict
 *   7. devnet-chaos    — scripts/goalchain_devnet_chaos_harness.mjs --strict
 *
 * Usage:
 *   node scripts/goalchain_ci_gate.mjs [--json] [--fail-fast] [--only <csv>] [--build-webapp] [--seed <uint32>] [--verbose] [--root <path>]
 */

import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const DEFAULT_ROOT = path.resolve(__dirname, '..');
const DEFAULT_GATE_TIMEOUT_MS = 180_000;
const MAX_OUTPUT_BUFFER = 16 * 1024 * 1024;
const MAX_UINT32 = 0xffff_ffff;
const SCRUBBED_CHILD_ENV_KEYS = [
  'SOLANA_RPC_URL',
  'RPC_URL',
  'MAINNET_RPC_URL',
  'HELIUS_API_KEY',
  'GOALCHAIN_OPS_API_KEY',
  'JITO_BLOCK_ENGINE_URL',
];

function normalizeOptionalSeed(raw) {
  if (raw === undefined) return undefined;
  if (typeof raw !== 'number' || !Number.isInteger(raw) || raw < 0 || raw > MAX_UINT32) {
    throw new RangeError(`Invalid seed: expected uint32 integer in [0, ${MAX_UINT32}] (got ${String(raw)})`);
  }
  return raw;
}

/**
 * Parses and aggregates all `node:test` summary blocks (`ℹ tests N`, `ℹ pass N`, `ℹ fail N`, `ℹ cancelled N`).
 */
export function parseNodeTestCounts(output) {
  const text = String(output || '');
  const sumMatches = (rx) => {
    const matches = [...text.matchAll(rx)];
    if (matches.length === 0) return null;
    return matches.reduce((acc, m) => acc + Number(m[1]), 0);
  };

  const total = sumMatches(/(?:^|\n)[ℹi#]\s*tests\s+(\d+)/g);
  const pass = sumMatches(/(?:^|\n)[ℹi#]\s*pass\s+(\d+)/g);
  const fail = sumMatches(/(?:^|\n)[ℹi#]\s*fail\s+(\d+)/g);
  const cancelled = sumMatches(/(?:^|\n)[ℹi#]\s*cancelled\s+(\d+)/g);
  const skipped = sumMatches(/(?:^|\n)[ℹi#]\s*skipped\s+(\d+)/g);

  if (total === null && pass === null && fail === null) {
    return null;
  }
  return {
    total: total ?? (pass ?? 0) + (fail ?? 0) + (cancelled ?? 0),
    pass: pass ?? 0,
    fail: fail ?? 0,
    cancelled: cancelled ?? 0,
    skipped: skipped ?? 0,
  };
}

/**
 * Parses webapp static check metrics (`check-wallet-warmup`, `check-route-meta`, `check:i18n`).
 * Strictly requires explicit PASS/OK result markers so echoing command names cannot false-green.
 */
export function parseWebappStaticCounts(output) {
  const text = String(output || '');
  const overallWarmup = text.match(/OVERALL:\s*(PASS|FAIL)\s*[—-]\s*(\d+)\s+checks?,\s*(\d+)\s+failed/i);
  const legacyWarmup = overallWarmup
    ? null
    : text.match(/wallet-warmup:\s*(\d+)\s+passed,\s*(\d+)\s+failed/i);
  const routeMatch = text.match(/check-route-meta:\s*(\d+)\s+passed,\s*(\d+)\s+failed/i);
  const i18nHasOk =
    /(?:check-i18n-keys:\s*OK\b|\bi18n\s+check:[^\n]*\bok\b)/i.test(text);
  const i18nHasFail =
    /(?:check-i18n-keys:\s*FAIL\b|missing i18n|\bi18n\b[^\n]*\bfail\b)/i.test(text);
  const i18nOk = i18nHasOk && !i18nHasFail;

  let warmup = null;
  if (overallWarmup) {
    const pass = Number(overallWarmup[2]);
    const fail = Number(overallWarmup[3]);
    warmup = {
      pass,
      fail,
      ok: overallWarmup[1].toUpperCase() === 'PASS' && pass > 0 && fail === 0,
    };
  } else if (legacyWarmup) {
    const pass = Number(legacyWarmup[1]);
    const fail = Number(legacyWarmup[2]);
    warmup = { pass, fail, ok: pass > 0 && fail === 0 };
  }

  return {
    warmup,
    routeMeta: routeMatch ? { pass: Number(routeMatch[1]), fail: Number(routeMatch[2]) } : null,
    i18nOk,
  };
}

function tailLines(text, maxLines = 25) {
  const lines = String(text || '')
    .split(/\r?\n/)
    .filter((l) => l.trim().length > 0);
  return lines.slice(-maxLines).join('\n');
}

function buildChildEnv() {
  const env = { ...process.env };
  for (const key of SCRUBBED_CHILD_ENV_KEYS) {
    delete env[key];
  }
  env.GOALCHAIN_CLUSTER = 'devnet';
  env.SOLANA_CLUSTER = 'devnet';
  env.NODE_ENV = 'test';
  env.CI = '1';
  return env;
}

/**
 * Builds the canonical 7-gate GoalChain CI definition list.
 */
export function buildDefaultGates(rootDir = DEFAULT_ROOT, opts = {}) {
  const resolvedRoot = path.resolve(rootDir);
  const webappDir = path.join(resolvedRoot, 'goalchain_webapp');
  const webappDistIndex = path.join(webappDir, 'dist', 'index.html');
  const needsWebappBuild = Boolean(opts.buildWebapp) || !fs.existsSync(webappDistIndex);
  const validatedSeed = normalizeOptionalSeed(opts.seed);

  const chaosArgs = [
    path.join(resolvedRoot, 'scripts/goalchain_devnet_chaos_harness.mjs'),
    '--root',
    resolvedRoot,
    '--strict',
    '--json',
  ];
  if (validatedSeed !== undefined) {
    chaosArgs.push('--seed', String(validatedSeed));
  }

  return [
    {
      id: 'sdk',
      label: 'SDK Suite',
      kind: 'node-test',
      cwd: path.join(resolvedRoot, 'goalchain-sdk'),
      cmd: 'npm',
      args: ['test'],
      displayCmd: 'cd goalchain-sdk && npm test',
    },
    {
      id: 'api',
      label: 'API Suite',
      kind: 'node-test',
      cwd: path.join(resolvedRoot, 'goalchain_api'),
      cmd: 'npm',
      args: ['test'],
      displayCmd: 'cd goalchain_api && npm test',
    },
    {
      id: 'oracle',
      label: 'Oracle Suite',
      kind: 'node-test',
      cwd: path.join(resolvedRoot, 'goalchain_oracle'),
      cmd: 'npm',
      args: ['test'],
      displayCmd: 'cd goalchain_oracle && npm test',
    },
    {
      id: 'webapp',
      label: 'Webapp Suite',
      kind: 'webapp-suite',
      cwd: webappDir,
      preCommands: needsWebappBuild ? [{ cmd: 'npm', args: ['run', 'build'] }] : [],
      cmd: 'npm',
      args: ['test'],
      displayCmd: needsWebappBuild
        ? 'cd goalchain_webapp && npm run build && npm test'
        : 'cd goalchain_webapp && npm test',
    },
    {
      id: 'devnet-hygiene',
      label: 'Devnet Hygiene',
      kind: 'node-test',
      cwd: resolvedRoot,
      cmd: process.execPath,
      args: ['--test', path.join(resolvedRoot, 'tests/test_goalchain_devnet_hygiene.mjs')],
      displayCmd: 'node --test tests/test_goalchain_devnet_hygiene.mjs',
    },
    {
      id: 'devnet-audit',
      label: 'Devnet Audit',
      kind: 'devnet-audit',
      cwd: resolvedRoot,
      cmd: process.execPath,
      args: [
        path.join(resolvedRoot, 'scripts/goalchain_devnet_audit.mjs'),
        '--root',
        resolvedRoot,
        '--strict',
        '--json',
      ],
      displayCmd: 'node scripts/goalchain_devnet_audit.mjs --strict',
    },
    {
      id: 'devnet-chaos',
      label: 'Chaos Harness',
      kind: 'devnet-chaos',
      cwd: resolvedRoot,
      cmd: process.execPath,
      args: chaosArgs,
      displayCmd: 'node scripts/goalchain_devnet_chaos_harness.mjs --strict',
    },
  ];
}

/**
 * Executes a single gate via argument-array `spawnSync` (no shell interpolation).
 */
export function runSingleGate(gate, opts = {}) {
  const rawTimeout = opts.timeoutMs ?? DEFAULT_GATE_TIMEOUT_MS;
  if (typeof rawTimeout !== 'number' || !Number.isInteger(rawTimeout) || rawTimeout < 1) {
    throw new RangeError(`Invalid timeoutMs: expected positive integer (got ${String(rawTimeout)})`);
  }
  const timeoutMs = rawTimeout;
  const startMs = performance.now();
  const env = buildChildEnv();

  let combinedStdout = '';
  let combinedStderr = '';
  let exitCode = 0;
  let signal = null;
  let timedOut = false;
  let spawnError = null;

  const stepsToRun = [
    ...(Array.isArray(gate.preCommands) ? gate.preCommands : []),
    { cmd: gate.cmd, args: gate.args },
  ];

  for (const step of stepsToRun) {
    const res = spawnSync(step.cmd, step.args, {
      cwd: gate.cwd,
      encoding: 'utf8',
      env,
      timeout: timeoutMs,
      maxBuffer: MAX_OUTPUT_BUFFER,
      shell: false,
    });

    combinedStdout += res.stdout || '';
    combinedStderr += res.stderr || '';

    if (res.signal) {
      signal = res.signal;
    }
    if (res.error) {
      timedOut = res.error.code === 'ETIMEDOUT';
      spawnError = res.error.message;
      exitCode = 1;
      break;
    }
    if (res.signal) {
      exitCode = 1;
      break;
    }
    exitCode = typeof res.status === 'number' ? res.status : 1;
    if (exitCode !== 0) {
      break;
    }
  }

  const durationMs = Number((performance.now() - startMs).toFixed(2));
  const combinedAll = `${combinedStdout}\n${combinedStderr}`;

  let status = exitCode === 0 && !signal && !spawnError ? 'PASS' : 'FAIL';
  let detail = '';
  let metrics = {};

  if (timedOut) {
    status = 'FAIL';
    detail = `Timed out after ${timeoutMs}ms${signal ? ` (${signal})` : ''}`;
  } else if (spawnError) {
    status = 'FAIL';
    detail = `Spawn error: ${spawnError}`;
  } else if (signal) {
    status = 'FAIL';
    detail = `Terminated by signal ${signal}`;
  } else if (gate.kind === 'node-test') {
    const counts = parseNodeTestCounts(combinedAll);
    if (counts) {
      metrics = { tests: counts };
      if (counts.total <= 0 || counts.pass <= 0 || counts.fail > 0 || counts.cancelled > 0) {
        status = 'FAIL';
      }
      detail = `${counts.pass}/${counts.total} passed` +
        (counts.fail > 0 ? `, ${counts.fail} failed` : '') +
        (counts.cancelled > 0 ? `, ${counts.cancelled} cancelled` : '');
    } else {
      status = 'FAIL';
      detail = exitCode === 0 ? 'Missing node:test summary (0 tests detected)' : `exit ${exitCode}`;
    }
  } else if (gate.kind === 'webapp-suite') {
    const counts = parseNodeTestCounts(combinedAll);
    const staticCounts = parseWebappStaticCounts(combinedAll);
    metrics = { tests: counts, static: staticCounts };
    const missingChecks = [];
    if (!counts || counts.total <= 0 || counts.pass <= 0 || counts.fail > 0 || counts.cancelled > 0) {
      status = 'FAIL';
      if (!counts || counts.total <= 0) missingChecks.push('unit');
    }
    if (!staticCounts.warmup || !staticCounts.warmup.ok) {
      status = 'FAIL';
      if (!staticCounts.warmup) missingChecks.push('warmup');
    }
    if (!staticCounts.routeMeta || staticCounts.routeMeta.pass <= 0 || staticCounts.routeMeta.fail > 0) {
      status = 'FAIL';
      if (!staticCounts.routeMeta) missingChecks.push('route-meta');
    }
    if (!staticCounts.i18nOk) {
      status = 'FAIL';
      missingChecks.push('i18n');
    }

    const parts = [];
    if (counts) parts.push(`${counts.pass}/${counts.total} unit`);
    if (staticCounts.warmup) parts.push(`${staticCounts.warmup.pass} warmup`);
    if (staticCounts.routeMeta) parts.push(`${staticCounts.routeMeta.pass} route-meta`);
    if (staticCounts.i18nOk) parts.push('i18n');
    if (missingChecks.length > 0) parts.push(`missing/failed: ${missingChecks.join(',')}`);
    detail = parts.length > 0 ? parts.join(' · ') : status === 'PASS' ? 'exit 0' : `exit ${exitCode}`;
  } else if (gate.kind === 'devnet-audit') {
    try {
      const parsed = JSON.parse(combinedStdout);
      const rawBlock = parsed?.summary?.block;
      const rawWarn = parsed?.summary?.warn;
      const auditStatus = parsed?.summary?.status;
      if (!Number.isInteger(rawBlock) || !Number.isInteger(rawWarn) || typeof auditStatus !== 'string') {
        status = 'FAIL';
        detail = 'Incomplete audit JSON summary (missing integer block/warn or status)';
      } else {
        metrics = { block: rawBlock, warn: rawWarn, auditStatus };
        if (auditStatus !== 'PASS' || rawBlock !== 0) status = 'FAIL';
        detail = `${rawBlock} block, ${rawWarn} warn (--strict)`;
      }
    } catch (err) {
      status = 'FAIL';
      detail = `Invalid audit JSON output: ${err instanceof Error ? err.message : String(err)}`;
    }
  } else if (gate.kind === 'devnet-chaos') {
    try {
      const parsed = JSON.parse(combinedStdout);
      const passed = parsed?.summary?.passedScenarios;
      const total = parsed?.summary?.totalScenarios;
      const failed = parsed?.summary?.failedScenarios;
      const assertions = parsed?.summary?.totalAssertions;
      const warnings = parsed?.summary?.warnings;
      const extCalls = parsed?.networkIsolation?.externalCallsAttempted;
      const extBlocked = parsed?.networkIsolation?.externalCallsBlocked;
      const digest = parsed?.digest ?? null;
      const validSchema =
        Number.isInteger(passed) &&
        Number.isInteger(total) &&
        Number.isInteger(failed) &&
        Number.isInteger(assertions) &&
        Number.isInteger(warnings) &&
        Number.isInteger(extCalls) &&
        Number.isInteger(extBlocked) &&
        typeof digest === 'string' &&
        /^[0-9a-f]{64}$/.test(digest);

      if (!validSchema) {
        status = 'FAIL';
        detail = 'Incomplete or malformed chaos JSON summary';
      } else {
        metrics = {
          passedScenarios: passed,
          totalScenarios: total,
          failedScenarios: failed,
          assertions,
          warnings,
          externalCallsAttempted: extCalls,
          externalCallsBlocked: extBlocked,
          digest,
        };
        if (
          parsed?.summary?.status !== 'PASS' ||
          total <= 0 ||
          passed !== total ||
          failed !== 0 ||
          assertions <= 0 ||
          warnings !== 0 ||
          extCalls !== 0 ||
          extBlocked !== 0
        ) {
          status = 'FAIL';
        }
        detail = `${passed}/${total} scenarios · ${assertions} assertions · ${extCalls} ext net`;
      }
    } catch (err) {
      status = 'FAIL';
      detail = `Invalid chaos JSON output: ${err instanceof Error ? err.message : String(err)}`;
    }
  } else {
    detail = status === 'PASS' ? 'exit 0' : `exit ${exitCode}`;
  }

  return {
    id: gate.id,
    label: gate.label,
    kind: gate.kind ?? 'custom',
    command: gate.displayCmd ?? `${gate.cmd} ${(gate.args || []).join(' ')}`.trim(),
    status,
    exitCode,
    signal,
    timedOut,
    durationMs,
    detail,
    metrics,
    ...(status !== 'PASS' || opts.verbose
      ? {
          stdoutTail: tailLines(combinedStdout, 25),
          stderrTail: tailLines(combinedStderr, 25),
        }
      : {}),
  };
}

/**
 * Orchestrates the full GoalChain CI Quality Gate.
 */
export function runCiGate(options = {}) {
  const startMs = performance.now();
  const rootDir = path.resolve(options.rootDir ?? DEFAULT_ROOT);
  const failFast = Boolean(options.failFast);
  const validatedSeed = normalizeOptionalSeed(options.seed);
  if (
    options.timeoutMs !== undefined &&
    (typeof options.timeoutMs !== 'number' || !Number.isInteger(options.timeoutMs) || options.timeoutMs < 1)
  ) {
    throw new RangeError(`Invalid timeoutMs: expected positive integer (got ${String(options.timeoutMs)})`);
  }
  const allGates = options.gates ?? buildDefaultGates(rootDir, {
    buildWebapp: options.buildWebapp,
    seed: validatedSeed,
  });

  let selectedGates = allGates;
  if (options.only !== undefined && options.only !== null) {
    if (!Array.isArray(options.only) || options.only.length === 0) {
      throw new RangeError(
        `Empty or invalid --only gate selector. Valid gates: ${allGates.map((g) => g.id).join(', ')}`,
      );
    }
    const normalizedEntries = options.only.map((s) => (typeof s === 'string' ? s.trim().toLowerCase() : ''));
    if (normalizedEntries.some((s) => s.length === 0)) {
      throw new RangeError(
        `--only selector contains an empty gate ID. Valid gates: ${allGates.map((g) => g.id).join(', ')}`,
      );
    }
    const wanted = new Set(normalizedEntries);
    selectedGates = allGates.filter((g) => wanted.has(g.id.toLowerCase()));
    const unknown = [...wanted].filter((id) => !allGates.some((g) => g.id.toLowerCase() === id));
    if (unknown.length > 0 || selectedGates.length === 0) {
      throw new RangeError(
        `Unknown or empty --only gate selector(s): ${unknown.join(', ') || '(none)'}. Valid gates: ${allGates.map((g) => g.id).join(', ')}`,
      );
    }
  }

  const results = [];
  let aborted = false;

  for (const gate of selectedGates) {
    if (aborted) {
      results.push({
        id: gate.id,
        label: gate.label,
        kind: gate.kind ?? 'custom',
        command: gate.displayCmd ?? `${gate.cmd} ${(gate.args || []).join(' ')}`.trim(),
        status: 'SKIPPED',
        exitCode: null,
        durationMs: 0,
        detail: 'skipped (--fail-fast)',
        metrics: {},
      });
      continue;
    }

    const outcome = runSingleGate(gate, {
      timeoutMs: options.timeoutMs,
      verbose: options.verbose,
    });
    results.push(outcome);

    if (outcome.status !== 'PASS' && failFast) {
      aborted = true;
    }
  }

  const passedGates = results.filter((r) => r.status === 'PASS').length;
  const failedGates = results.filter((r) => r.status === 'FAIL').length;
  const skippedGates = results.filter((r) => r.status === 'SKIPPED').length;

  let totalUnitTests = 0;
  let passedUnitTests = 0;
  let failedUnitTests = 0;
  let chaosScenariosPassed = 0;
  let chaosScenariosTotal = 0;
  let chaosAssertions = 0;

  for (const r of results) {
    if (r.metrics?.tests) {
      totalUnitTests += r.metrics.tests.total;
      passedUnitTests += r.metrics.tests.pass;
      failedUnitTests += r.metrics.tests.fail;
    }
    if (r.kind === 'devnet-chaos' && r.metrics?.totalScenarios !== undefined) {
      chaosScenariosPassed += r.metrics.passedScenarios;
      chaosScenariosTotal += r.metrics.totalScenarios;
      chaosAssertions += r.metrics.assertions;
    }
  }

  const overallStatus =
    selectedGates.length > 0 && failedGates === 0 && passedGates === selectedGates.length ? 'PASS' : 'FAIL';

  return {
    gate: 'goalchain-ci-quality-gate',
    version: '1.0.0',
    mode: 'offline-devnet-only',
    root: rootDir,
    failFast,
    timestamp: new Date().toISOString(),
    summary: {
      status: overallStatus,
      totalGates: selectedGates.length,
      passedGates,
      failedGates,
      skippedGates,
      totalUnitTests,
      passedUnitTests,
      failedUnitTests,
      chaosScenariosPassed,
      chaosScenariosTotal,
      chaosAssertions,
      durationMs: Number((performance.now() - startMs).toFixed(2)),
    },
    gates: results,
  };
}

function padRight(str, width) {
  const s = String(str);
  return s.length >= width ? s : s + ' '.repeat(width - s.length);
}

function fmtSec(ms) {
  return `${(ms / 1000).toFixed(2)}s`;
}

/**
 * Formats a clean aligned summary table for terminal output.
 */
export function formatSummaryTable(report) {
  const width = 96;
  const bar = '='.repeat(width);
  const sep = '-'.repeat(width);
  const lines = [];

  lines.push(bar);
  lines.push('  GoalChain Unified CI Quality Gate (Offline · Devnet-Only · Zero Spend)');
  lines.push(bar);
  lines.push(
    `  ${padRight('Gate', 22)} ${padRight('Status', 9)} ${padRight('Tests / Checks', 50)} ${padRight('Duration', 10)}`,
  );
  lines.push(`  ${sep.slice(2)}`);

  report.gates.forEach((g, idx) => {
    const name = `${idx + 1}. ${g.label}`;
    lines.push(
      `  ${padRight(name, 22)} ${padRight(g.status, 9)} ${padRight(g.detail, 50)} ${padRight(fmtSec(g.durationMs), 10)}`,
    );
  });

  lines.push(`  ${sep.slice(2)}`);
  const overallDetail =
    `${report.summary.passedGates}/${report.summary.totalGates} gates passed` +
    ` · ${report.summary.passedUnitTests}/${report.summary.totalUnitTests} unit tests` +
    (report.summary.chaosScenariosTotal > 0
      ? ` · ${report.summary.chaosScenariosPassed}/${report.summary.chaosScenariosTotal} chaos`
      : '');
  lines.push(
    `  ${padRight('OVERALL', 22)} ${padRight(report.summary.status, 9)} ${padRight(overallDetail, 50)} ${padRight(fmtSec(report.summary.durationMs), 10)}`,
  );
  lines.push(bar);

  const failures = report.gates.filter((g) => g.status === 'FAIL');
  if (failures.length > 0) {
    lines.push('');
    lines.push('  FAILURE DETAILS:');
    for (const f of failures) {
      lines.push(`  --- [${f.id}] ${f.label} (exit=${f.exitCode}) ---`);
      lines.push(`  Command: ${f.command}`);
      if (f.stderrTail) {
        lines.push('  stderr (tail):');
        for (const l of f.stderrTail.split('\n')) lines.push(`    ${l}`);
      }
      if (f.stdoutTail) {
        lines.push('  stdout (tail):');
        for (const l of f.stdoutTail.split('\n')) lines.push(`    ${l}`);
      }
    }
  }

  return lines.join('\n');
}

export function parseCliArgs(argv) {
  const opts = {
    root: DEFAULT_ROOT,
    json: false,
    failFast: false,
    buildWebapp: false,
    verbose: false,
    only: null,
    seed: undefined,
    help: false,
  };

  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === '--json') opts.json = true;
    else if (arg === '--fail-fast') opts.failFast = true;
    else if (arg === '--build-webapp') opts.buildWebapp = true;
    else if (arg === '--verbose') opts.verbose = true;
    else if (arg === '--help' || arg === '-h') opts.help = true;
    else if (arg === '--root') {
      const next = argv[++i];
      if (!next || next.trim().length === 0 || next.startsWith('-')) {
        throw new RangeError('Missing value for --root');
      }
      opts.root = path.resolve(next);
    } else if (arg === '--only') {
      const raw = argv[++i];
      if (raw === undefined || raw.trim().length === 0 || raw.startsWith('-')) {
        throw new RangeError(`Missing or empty value for --only: ${JSON.stringify(raw ?? '')}`);
      }
      const parts = raw.split(',').map((s) => s.trim());
      if (parts.length === 0 || parts.some((p) => p.length === 0)) {
        throw new RangeError(`Invalid --only selector (empty gate ID): "${raw}"`);
      }
      opts.only = parts;
    } else if (arg === '--seed') {
      const raw = argv[++i];
      if (raw === undefined || !/^\d+$/.test(raw) || BigInt(raw) > BigInt(MAX_UINT32)) {
        throw new RangeError(`Invalid --seed value (expected uint32 0..${MAX_UINT32}): "${raw ?? ''}"`);
      }
      opts.seed = Number(raw);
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
          'Usage: node scripts/goalchain_ci_gate.mjs [options]',
          '',
          'Runs all 7 GoalChain Devnet quality gates in a single offline command:',
          '  1. sdk             (@goalchain/sdk build + unit tests)',
          '  2. api             (goalchain_api build + unit/integration tests)',
          '  3. oracle          (goalchain_oracle lint + build + unit tests)',
          '  4. webapp          (goalchain_webapp unit tests + i18n + warmup + route-meta)',
          '  5. devnet-hygiene  (tests/test_goalchain_devnet_hygiene.mjs)',
          '  6. devnet-audit    (scripts/goalchain_devnet_audit.mjs --strict)',
          '  7. devnet-chaos    (scripts/goalchain_devnet_chaos_harness.mjs --strict)',
          '',
          'Options:',
          '  --json             Emit structured JSON report to stdout',
          '  --fail-fast        Stop running subsequent gates after first failure',
          '  --only <csv>       Run a subset of gate IDs (e.g. --only devnet-audit,devnet-chaos)',
          '  --build-webapp     Force goalchain_webapp npm run build before webapp tests',
          '  --seed <uint32>    Forward deterministic seed to the chaos harness',
          '  --verbose          Include stdout/stderr tails for passing gates in JSON output',
          '  --root <path>      Repository root path',
          '  --help             Show this help message',
        ].join('\n'),
      );
      process.exit(0);
    }

    const report = runCiGate({
      rootDir: opts.root,
      failFast: opts.failFast,
      buildWebapp: opts.buildWebapp,
      verbose: opts.verbose,
      only: opts.only,
      seed: opts.seed,
    });

    if (opts.json) {
      console.log(JSON.stringify(report, null, 2));
    } else {
      console.log(formatSummaryTable(report));
    }

    process.exit(report.summary.status === 'PASS' ? 0 : 1);
  } catch (err) {
    console.error(`[goalchain_ci_gate] Fatal error: ${err instanceof Error ? err.message : String(err)}`);
    process.exit(1);
  }
}
