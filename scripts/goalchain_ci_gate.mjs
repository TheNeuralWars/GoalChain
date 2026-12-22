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

/**
 * Parses `node:test` summary lines (`ℹ tests N`, `ℹ pass N`, `ℹ fail N`).
 */
export function parseNodeTestCounts(output) {
  const text = String(output || '');
  const matchLast = (rx) => {
    const matches = [...text.matchAll(rx)];
    if (matches.length === 0) return null;
    return Number(matches[matches.length - 1][1]);
  };

  const total = matchLast(/(?:^|\n)[ℹi#]\s*tests\s+(\d+)/g);
  const pass = matchLast(/(?:^|\n)[ℹi#]\s*pass\s+(\d+)/g);
  const fail = matchLast(/(?:^|\n)[ℹi#]\s*fail\s+(\d+)/g);
  const skipped = matchLast(/(?:^|\n)[ℹi#]\s*skipped\s+(\d+)/g);

  if (total === null && pass === null && fail === null) {
    return null;
  }
  return {
    total: total ?? (pass ?? 0) + (fail ?? 0),
    pass: pass ?? 0,
    fail: fail ?? 0,
    skipped: skipped ?? 0,
  };
}

/**
 * Parses webapp static check metrics (`check-wallet-warmup`, `check-route-meta`, `check:i18n`).
 */
export function parseWebappStaticCounts(output) {
  const text = String(output || '');
  const warmupMatch = text.match(/OVERALL:\s*(?:PASS|FAIL)\s*[—-]\s*(\d+)\s+checks?,\s*(\d+)\s+failed/i)
    ?? text.match(/wallet-warmup:\s*(\d+)\s+passed,\s*(\d+)\s+failed/i);
  const routeMatch = text.match(/check-route-meta:\s*(\d+)\s+passed,\s*(\d+)\s+failed/i);
  const i18nOk = /i18n/i.test(text) && !/missing i18n|i18n.*fail/i.test(text);

  return {
    warmup: warmupMatch ? { pass: Number(warmupMatch[1]), fail: Number(warmupMatch[2]) } : null,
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
  env.GOALCHAIN_CLUSTER = 'devnet';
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

  const chaosArgs = [
    path.join(resolvedRoot, 'scripts/goalchain_devnet_chaos_harness.mjs'),
    '--strict',
    '--json',
  ];
  if (opts.seed !== undefined && opts.seed !== null) {
    chaosArgs.push('--seed', String(opts.seed));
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
  const timeoutMs = opts.timeoutMs ?? DEFAULT_GATE_TIMEOUT_MS;
  const startMs = performance.now();
  const env = buildChildEnv();

  let combinedStdout = '';
  let combinedStderr = '';
  let exitCode = 0;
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

    if (res.error) {
      spawnError = res.error.message;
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

  let status = exitCode === 0 ? 'PASS' : 'FAIL';
  let detail = '';
  let metrics = {};

  if (spawnError) {
    status = 'FAIL';
    detail = `Spawn error: ${spawnError}`;
  } else if (gate.kind === 'node-test') {
    const counts = parseNodeTestCounts(combinedAll);
    if (counts) {
      metrics = { tests: counts };
      if (counts.fail > 0) status = 'FAIL';
      detail = `${counts.pass}/${counts.total} passed${counts.fail > 0 ? `, ${counts.fail} failed` : ''}`;
    } else {
      detail = status === 'PASS' ? 'exit 0' : `exit ${exitCode}`;
    }
  } else if (gate.kind === 'webapp-suite') {
    const counts = parseNodeTestCounts(combinedAll);
    const staticCounts = parseWebappStaticCounts(combinedAll);
    metrics = { tests: counts, static: staticCounts };
    if (counts && counts.fail > 0) status = 'FAIL';
    if (staticCounts.routeMeta && staticCounts.routeMeta.fail > 0) status = 'FAIL';
    if (staticCounts.warmup && staticCounts.warmup.fail > 0) status = 'FAIL';

    const parts = [];
    if (counts) parts.push(`${counts.pass}/${counts.total} unit`);
    if (staticCounts.warmup) parts.push(`${staticCounts.warmup.pass} warmup`);
    if (staticCounts.routeMeta) parts.push(`${staticCounts.routeMeta.pass} route-meta`);
    if (staticCounts.i18nOk) parts.push('i18n');
    detail = parts.length > 0 ? parts.join(' · ') : status === 'PASS' ? 'exit 0' : `exit ${exitCode}`;
  } else if (gate.kind === 'devnet-audit') {
    try {
      const parsed = JSON.parse(combinedStdout);
      const block = Number(parsed?.summary?.block ?? 0);
      const warn = Number(parsed?.summary?.warn ?? 0);
      const auditStatus = parsed?.summary?.status;
      metrics = { block, warn, auditStatus };
      if (auditStatus !== 'PASS' || block > 0) status = 'FAIL';
      detail = `${block} block, ${warn} warn (--strict)`;
    } catch (err) {
      status = 'FAIL';
      detail = `Invalid audit JSON output: ${err instanceof Error ? err.message : String(err)}`;
    }
  } else if (gate.kind === 'devnet-chaos') {
    try {
      const parsed = JSON.parse(combinedStdout);
      const passed = Number(parsed?.summary?.passedScenarios ?? 0);
      const total = Number(parsed?.summary?.totalScenarios ?? 0);
      const failed = Number(parsed?.summary?.failedScenarios ?? 0);
      const assertions = Number(parsed?.summary?.totalAssertions ?? 0);
      const extCalls = Number(parsed?.networkIsolation?.externalCallsAttempted ?? 0);
      const digest = parsed?.digest ?? null;
      metrics = { passedScenarios: passed, totalScenarios: total, failedScenarios: failed, assertions, externalCallsAttempted: extCalls, digest };
      if (parsed?.summary?.status !== 'PASS' || failed > 0 || extCalls > 0) {
        status = 'FAIL';
      }
      detail = `${passed}/${total} scenarios · ${assertions} assertions · ${extCalls} ext net`;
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
  const allGates = options.gates ?? buildDefaultGates(rootDir, {
    buildWebapp: options.buildWebapp,
    seed: options.seed,
  });

  let selectedGates = allGates;
  if (Array.isArray(options.only) && options.only.length > 0) {
    const wanted = new Set(options.only.map((s) => s.trim().toLowerCase()).filter(Boolean));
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

  const overallStatus = failedGates === 0 && passedGates === selectedGates.length ? 'PASS' : 'FAIL';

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
    else if (arg === '--root' && argv[i + 1]) opts.root = path.resolve(argv[++i]);
    else if (arg === '--only' && argv[i + 1]) {
      opts.only = argv[++i].split(',').map((s) => s.trim()).filter(Boolean);
    } else if (arg === '--seed' && argv[i + 1]) {
      const raw = argv[++i];
      if (!/^\d+$/.test(raw)) throw new RangeError(`Invalid --seed value: "${raw}"`);
      opts.seed = Number(raw) >>> 0;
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
