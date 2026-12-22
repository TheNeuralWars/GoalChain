import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

import {
  CliUsageError,
  extractPlaceholders,
  findDuplicateJsonKeys,
  isSecretPath,
  parseHtmlOpeningTags,
  parseJsxOpeningTag,
  runWebappAudit,
  scanLocaleValueForPolicyViolations,
} from '../scripts/check_webapp_a11y_i18n_e2e.mjs';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const WEBAPP_ROOT = path.resolve(__dirname, '..');
const CLI_PATH = path.join(WEBAPP_ROOT, 'scripts', 'check_webapp_a11y_i18n_e2e.mjs');

function runCli(args) {
  return spawnSync(process.execPath, [CLI_PATH, ...args], {
    cwd: WEBAPP_ROOT,
    encoding: 'utf8',
    shell: false,
  });
}

function writeFileEnsureDir(filePath, content) {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  fs.writeFileSync(filePath, content, 'utf8');
}

/**
 * Creates a minimal, clean passing webapp fixture inside an OS temp directory
 * so negative regression tests can mutate a single dimension at a time.
 */
function createCleanTempFixture() {
  const rootDir = fs.mkdtempSync(path.join(os.tmpdir(), 'gc-webapp-a11y-'));

  writeFileEnsureDir(
    path.join(rootDir, 'src', 'i18n', 'locales', 'en.json'),
    JSON.stringify(
      {
        welcome_user: 'Welcome, {username}!',
        match_summary: 'Club {{club}} scored {goals} goals on Devnet.',
        action_close: 'Close',
      },
      null,
      2,
    ),
  );
  writeFileEnsureDir(
    path.join(rootDir, 'src', 'i18n', 'locales', 'es.json'),
    JSON.stringify(
      {
        welcome_user: 'Bienvenido, {username}!',
        match_summary: 'El club {{club}} anotó {goals} goles en Devnet.',
        action_close: 'Cerrar',
      },
      null,
      2,
    ),
  );
  writeFileEnsureDir(
    path.join(rootDir, 'src', 'seo', 'routeMeta.json'),
    JSON.stringify({ routes: [{ path: '/' }] }, null, 2),
  );
  writeFileEnsureDir(
    path.join(rootDir, 'src', 'styles', 'theme.css'),
    [
      '@media (prefers-reduced-motion: reduce) { * { animation-duration: 0.01ms !important; } }',
      'button:focus-visible { outline: 2px solid #14f195; }',
    ].join('\n'),
  );
  writeFileEnsureDir(
    path.join(rootDir, 'src', 'ui', 'CleanComponent.tsx'),
    [
      'export function CleanComponent() {',
      '  const go = (url: string) => window.open(url, "_blank", "noopener,noreferrer");',
      '  return (',
      '    <div>',
      '      <img src="/logo.png" alt="GoalChain Logo" />',
      '      <button type="button" onClick={() => 2 > 1} aria-label="Close modal">✕</button>',
      '      <button type="button" onClick={() => go("https://example.com")}>Open</button>',
      '      <a href="https://example.com" target="_blank" rel="noopener noreferrer">Docs</a>',
      '    </div>',
      '  );',
      '}',
    ].join('\n'),
  );
  writeFileEnsureDir(
    path.join(rootDir, 'dist', 'assets', 'app-clean.js'),
    'console.log("devnet-sandbox-ok");\n',
  );
  writeFileEnsureDir(
    path.join(rootDir, 'dist', 'index.html'),
    [
      '<!doctype html>',
      '<html lang="en">',
      '  <head>',
      '    <meta charset="UTF-8" />',
      '    <meta name="viewport" content="width=device-width, initial-scale=1.0" />',
      '    <meta name="description" content="GoalChain Devnet Sandbox" />',
      '    <title>GoalChain Devnet Sandbox</title>',
      '    <script type="module" src="/assets/app-clean.js"></script>',
      '  </head>',
      '  <body>',
      '    <div id="root"></div>',
      '  </body>',
      '</html>',
    ].join('\n'),
  );

  return rootDir;
}

function cleanupTempDir(dir) {
  fs.rmSync(dir, { recursive: true, force: true });
}

test('Positive E2E pass: real built goalchain_webapp dist/ and src/ pass strict verification with 0 findings', () => {
  const report = runWebappAudit({ rootDir: WEBAPP_ROOT, strict: true });

  assert.equal(report.summary.status, 'PASS');
  assert.equal(report.summary.block, 0);
  assert.equal(report.summary.warn, 0);
  assert.equal(report.findings.length, 0);

  // Suite 1: locale parity & policy
  assert.equal(report.suites.i18n.status, 'PASS');
  assert.ok(report.suites.i18n.metrics.localeFilesAudited >= 4);
  assert.ok(report.suites.i18n.metrics.keysChecked >= 1400);
  assert.ok(report.suites.i18n.metrics.placeholderKeysChecked >= 20);

  // Suite 2: built route-shells
  assert.equal(report.suites.routeShells.status, 'PASS');
  assert.ok(report.suites.routeShells.metrics.spaRouteShellsAudited >= 7);
  assert.ok(report.suites.routeShells.metrics.htmlFilesAudited >= 9);
  assert.ok(report.suites.routeShells.metrics.localAssetRefsChecked >= 100);

  // Suite 3: source a11y & devnet static invariants
  assert.equal(report.suites.sourceA11yDevnet.status, 'PASS');
  assert.ok(report.suites.sourceA11yDevnet.metrics.tsxFilesScanned >= 50);
  assert.ok(report.suites.sourceA11yDevnet.metrics.imgTagsChecked > 0);
  assert.ok(report.suites.sourceA11yDevnet.metrics.buttonTagsChecked > 0);
  assert.ok(report.suites.sourceA11yDevnet.metrics.reducedMotionRules > 0);
  assert.ok(report.suites.sourceA11yDevnet.metrics.focusVisibleRules > 0);

  // CLI end-to-end check (--strict --json)
  const cliRes = runCli(['--strict', '--json']);
  assert.equal(cliRes.status, 0, `Expected exit 0, got ${cliRes.status}: ${cliRes.stderr}`);
  const parsed = JSON.parse(cliRes.stdout);
  assert.equal(parsed.summary.status, 'PASS');
  assert.equal(parsed.summary.block, 0);
  assert.equal(parsed.summary.warn, 0);
});

test('Negative regression: locale key drift, duplicate JSON key, placeholder mismatch, and policy copy violations are blocked', () => {
  const dir = createCleanTempFixture();
  try {
    // Baseline clean fixture passes first
    assert.equal(runWebappAudit({ rootDir: dir, strict: true }).summary.status, 'PASS');

    // Inject duplicate key in en.json, key drift, {var} & {{var}} mismatch, and forbidden copy
    const enRaw = [
      '{',
      '  "welcome_user": "Welcome, {username}!",',
      '  "match_summary": "Club {{club}} scored {goals} goals.",',
      '  "only_in_en": "English only",',
      '  "dup_key": "first",',
      '  "dup_key": "second",',
      '  "bad_copy": "Earn guaranteed returns and passive income today"',
      '}',
    ].join('\n');
    const esRaw = [
      '{',
      '  "welcome_user": "Bienvenido, {nombre}!",',
      '  "match_summary": "El club {{equipo}} anotó {goals} goles.",',
      '  "only_in_es": "Solo español",',
      '  "dup_key": "único",',
      '  "bad_copy": "Modo prueba seguro en Devnet"',
      '}',
    ].join('\n');

    fs.writeFileSync(path.join(dir, 'src', 'i18n', 'locales', 'en.json'), enRaw, 'utf8');
    fs.writeFileSync(path.join(dir, 'src', 'i18n', 'locales', 'es.json'), esRaw, 'utf8');

    const report = runWebappAudit({ rootDir: dir, strict: true });
    assert.equal(report.summary.status, 'FAIL');
    const ruleIds = report.findings.map((f) => f.ruleId);

    assert.ok(ruleIds.includes('i18n-duplicate-key'), 'must catch duplicate raw JSON key');
    assert.equal(
      ruleIds.filter((r) => r === 'i18n-duplicate-key').length,
      1,
      'duplicate key in base locale should be reported exactly once',
    );
    assert.ok(ruleIds.includes('i18n-missing-key'), 'must catch key absent in target locale');
    assert.ok(ruleIds.includes('i18n-extra-key'), 'must catch extra orphan key in target locale');
    assert.equal(
      ruleIds.filter((r) => r === 'i18n-placeholder-mismatch').length,
      2,
      'must catch both {single} and {{double}} placeholder mismatches',
    );
    assert.ok(ruleIds.includes('i18n-no-investment-promise'), 'must catch forbidden investment copy');

    const cliRes = runCli(['--root', dir, '--strict']);
    assert.equal(cliRes.status, 1);
  } finally {
    cleanupTempDir(dir);
  }
});

test('Negative regression: missing img alt and unlabeled icon-only button are blocked without false positives', () => {
  const dir = createCleanTempFixture();
  try {
    writeFileEnsureDir(
      path.join(dir, 'src', 'ui', 'BrokenA11y.tsx'),
      [
        'export function BrokenA11y({ open }: { open: boolean }) {',
        '  return (',
        '    <section>',
        '      <img src="/hero.png" />',
        '      <img src="/ok.png" alt="Accessible Hero" />',
        '      <button onClick={() => console.log(1)}>✕</button>',
        '      <button onClick={() => console.log(2)}>{open ? "✕" : "⚙️"}</button>',
        '      <button onClick={() => 3 > 2} aria-label="Dismiss">✕</button>',
        '      <button onClick={() => console.log(3)}>Submit Form</button>',
        '    </section>',
        '  );',
        '}',
      ].join('\n'),
    );

    const report = runWebappAudit({ rootDir: dir, strict: true });
    assert.equal(report.summary.status, 'FAIL');

    const imgFindings = report.findings.filter((f) => f.ruleId === 'a11y-img-missing-alt');
    const btnFindings = report.findings.filter((f) => f.ruleId === 'a11y-button-missing-label');

    assert.equal(imgFindings.length, 1);
    assert.equal(imgFindings[0].line, 4);
    assert.equal(btnFindings.length, 2);
    assert.deepEqual(
      btnFindings.map((f) => f.line),
      [6, 7],
    );
  } finally {
    cleanupTempDir(dir);
  }
});

test('Negative regression: target="_blank" without noopener/noreferrer and unsafe window.open are blocked', () => {
  const dir = createCleanTempFixture();
  try {
    writeFileEnsureDir(
      path.join(dir, 'src', 'ui', 'UnsafeLinks.tsx'),
      [
        'export function UnsafeLinks() {',
        '  const badOpen = () => window.open("https://example.com", "_blank");',
        '  const goodOpen = () => window.open("https://example.com", "_blank", "noopener,noreferrer");',
        '  return (',
        '    <div>',
        '      <a href="https://example.com" target="_blank" rel="noreferrer">Missing noopener</a>',
        '      <a href="https://example.com" target="_blank">Missing rel entirely</a>',
        '      <a href="https://example.com" target="_blank" rel="noopener noreferrer">Safe link</a>',
        '      <button onClick={badOpen}>Bad</button>',
        '      <button onClick={goodOpen}>Good</button>',
        '    </div>',
        '  );',
        '}',
      ].join('\n'),
    );

    const report = runWebappAudit({ rootDir: dir, strict: true });
    assert.equal(report.summary.status, 'FAIL');

    const relFindings = report.findings.filter((f) => f.ruleId === 'security-target-blank-rel');
    const winFindings = report.findings.filter((f) => f.ruleId === 'security-window-open-noopener');

    assert.equal(relFindings.length, 2);
    assert.deepEqual(
      relFindings.map((f) => f.line),
      [6, 7],
    );
    assert.equal(winFindings.length, 1);
    assert.equal(winFindings[0].line, 2);
  } finally {
    cleanupTempDir(dir);
  }
});

test('Negative regression: broken built asset, missing #root, duplicate ID, missing route shell, and unresolved placeholder are blocked', () => {
  const dir = createCleanTempFixture();
  try {
    writeFileEnsureDir(
      path.join(dir, 'src', 'seo', 'routeMeta.json'),
      JSON.stringify({ routes: [{ path: '/' }, { path: '/missing-shell' }] }, null, 2),
    );
    writeFileEnsureDir(
      path.join(dir, 'dist', 'index.html'),
      [
        '<!doctype html>',
        '<html lang="en">',
        '  <head>',
        '    <meta name="viewport" content="width=device-width, initial-scale=1.0" />',
        '    <meta name="description" content="Desc %VITE_BAD_ENV%" />',
        '    <title>GoalChain {{UNRESOLVED_TITLE}}</title>',
        '    <script type="module" src="/assets/does-not-exist.js"></script>',
        '  </head>',
        '  <body>',
        '    <div id="dup-id">A</div>',
        '    <div id="dup-id">B</div>',
        '  </body>',
        '</html>',
      ].join('\n'),
    );

    const report = runWebappAudit({ rootDir: dir, strict: true });
    assert.equal(report.summary.status, 'FAIL');
    const ruleIds = new Set(report.findings.map((f) => f.ruleId));

    assert.ok(ruleIds.has('route-shell-missing'), 'must detect missing expected route shell');
    assert.ok(ruleIds.has('html-broken-asset'), 'must detect broken built asset reference');
    assert.ok(ruleIds.has('html-missing-root'), 'must detect missing #root mount node');
    assert.ok(ruleIds.has('html-duplicate-id'), 'must detect duplicate HTML id');
    assert.ok(ruleIds.has('html-unresolved-placeholder'), 'must detect unresolved placeholders');

    const cliRes = runCli(['--root', dir, '--strict']);
    assert.equal(cliRes.status, 1);
  } finally {
    cleanupTempDir(dir);
  }
});

test('Negative regression: missing CSS a11y rules and mainnet deploy/cluster leaks are blocked', () => {
  const dir = createCleanTempFixture();
  try {
    writeFileEnsureDir(path.join(dir, 'src', 'styles', 'theme.css'), 'body { color: #fff; }\n');
    writeFileEnsureDir(
      path.join(dir, 'src', 'lib', 'badRpc.ts'),
      [
        "export const ep = clusterApiUrl('mainnet-beta');",
        "export const cmd = 'anchor deploy --provider.cluster mainnet';",
      ].join('\n'),
    );

    const report = runWebappAudit({ rootDir: dir, strict: true });
    assert.equal(report.summary.status, 'FAIL');
    const ruleIds = new Set(report.findings.map((f) => f.ruleId));

    assert.ok(ruleIds.has('a11y-css-missing-reduced-motion'));
    assert.ok(ruleIds.has('a11y-css-missing-focus-visible'));
    assert.ok(ruleIds.has('devnet-cluster-api-mainnet'));
    assert.ok(ruleIds.has('devnet-mainnet-deploy-cmd'));
  } finally {
    cleanupTempDir(dir);
  }
});

test('Negative regression: bad CLI paths and unknown flags exit with status code 2', () => {
  const missingRoot = path.join(os.tmpdir(), 'goalchain-nonexistent-root-20261222');
  const missingDist = path.join(os.tmpdir(), 'goalchain-nonexistent-dist-20261222');
  const missingSrc = path.join(os.tmpdir(), 'goalchain-nonexistent-src-20261222');

  const r1 = runCli(['--root', missingRoot]);
  assert.equal(r1.status, 2, `Expected exit 2 for missing --root, got ${r1.status}`);
  assert.match(r1.stderr, /Argument\/path error/i);

  const r2 = runCli(['--dist', missingDist]);
  assert.equal(r2.status, 2, `Expected exit 2 for missing --dist, got ${r2.status}`);

  const r3 = runCli(['--unknown-option']);
  assert.equal(r3.status, 2, `Expected exit 2 for unknown flag, got ${r3.status}`);

  assert.throws(
    () => runWebappAudit({ rootDir: WEBAPP_ROOT, srcDir: missingSrc }),
    (err) => err instanceof CliUsageError && err.exitCode === 2,
  );
});

test('Unit helpers: balanced JSX parser, placeholder extraction, duplicate JSON detection, and secret path filter', () => {
  const jsx = '<button onClick={() => a > b} aria-label="Next">→</button>';
  const tag = parseJsxOpeningTag(jsx, 0);
  assert.ok(tag);
  assert.equal(tag.tagName, 'button');
  assert.ok(tag.attrs.includes('aria-label="Next"'));

  const ph = extractPlaceholders('Score {{home}} vs {away} ({{home}})');
  assert.deepEqual(ph.doubleTokens, ['{{home}}', '{{home}}']);
  assert.deepEqual(ph.singleTokens, ['{away}']);
  assert.equal(ph.hasMalformedDouble, false);

  const dups = findDuplicateJsonKeys('{\n  "nested": { "a": "1", "a": "2" }\n}');
  assert.equal(dups.length, 1);
  assert.equal(dups[0].key, 'a');
  assert.equal(dups[0].path, 'nested.a');

  assert.equal(isSecretPath('/repo/.env'), true);
  assert.equal(isSecretPath('/repo/.env.production'), true);
  assert.equal(isSecretPath('/repo/creds/wallet.json'), true);
  assert.equal(isSecretPath('/repo/src/i18n/locales/en.json'), false);
});

test('Hardening regression: escaped duplicate JSON keys with nested paths and strict malformed placeholder detection', () => {
  // Unicode-escaped duplicate key inside nested objects
  const rawEscaped = [
    '{',
    '  "outer": {',
    '    "inner": {',
    '      "dup": "first",',
    '      "\\u0064up": "second"',
    '    }',
    '  }',
    '}',
  ].join('\n');
  const dups = findDuplicateJsonKeys(rawEscaped);
  assert.equal(dups.length, 1);
  assert.equal(dups[0].key, 'dup');
  assert.equal(dups[0].path, 'outer.inner.dup');
  assert.equal(dups[0].firstLine, 4);
  assert.equal(dups[0].duplicateLine, 5);

  // Triple braces, empty braces, spaced single-brace, and stray/unbalanced braces
  for (const bad of ['{{{token}}}', '{{}}', '{}', '{ token }', 'Hi {name', 'Hi name}']) {
    const ph = extractPlaceholders(bad);
    assert.equal(ph.hasMalformed, true, `expected malformed flag for "${bad}"`);
    assert.equal(ph.hasMalformedDouble, true, `expected backward-compat hasMalformedDouble for "${bad}"`);
    assert.equal(ph.all.length, 0, `expected no valid tokens extracted from "${bad}"`);
  }

  // End-to-end fixture enforcement for malformed placeholder + escaped duplicate key
  const dir = createCleanTempFixture();
  try {
    fs.writeFileSync(
      path.join(dir, 'src', 'i18n', 'locales', 'en.json'),
      '{\n  "welcome_user": "Hello {{{username}}}",\n  "action_close": "Close",\n  "\\u0061ction_close": "Close 2"\n}\n',
      'utf8',
    );
    fs.writeFileSync(
      path.join(dir, 'src', 'i18n', 'locales', 'es.json'),
      '{\n  "welcome_user": "Hola { username }",\n  "action_close": "Cerrar"\n}\n',
      'utf8',
    );
    const report = runWebappAudit({ rootDir: dir, strict: true });
    assert.equal(report.summary.status, 'FAIL');
    const ruleIds = report.findings.map((f) => f.ruleId);
    assert.ok(ruleIds.includes('i18n-duplicate-key'), 'must catch Unicode-escaped duplicate key');
    assert.ok(ruleIds.includes('i18n-malformed-placeholder'), 'must catch triple/spaced brace placeholders');
  } finally {
    cleanupTempDir(dir);
  }
});

test('Hardening regression: multi-occurrence, clause-boundary, and inline-HTML policy scanning in locale values', () => {
  // First-match disclaimer masking & cross-clause negation must not hide later violations
  const maskedHits = scanLocaleValueForPolicyViolations(
    'Zero passive income; earn guaranteed returns today.',
  );
  assert.deepEqual(
    maskedHits.map((h) => h.ruleId),
    ['i18n-no-investment-promise'],
  );

  // Same-rule second occurrence after negated first occurrence
  const secondOccHits = scanLocaleValueForPolicyViolations(
    'No passive income. Earn passive income daily!',
  );
  assert.equal(secondOccHits.length, 1);
  assert.equal(secondOccHits[0].ruleId, 'i18n-no-investment-promise');

  // Adversative clause boundaries (", but" / ", pero") break negation scope
  assert.equal(
    scanLocaleValueForPolicyViolations('No fees, but guaranteed profits').length,
    1,
  );
  assert.equal(
    scanLocaleValueForPolicyViolations('Sin tarifas, pero rentabilidad pasiva').length,
    1,
  );

  // Inline HTML tags splitting prohibited phrases must still be detected
  const htmlSplitHits = scanLocaleValueForPolicyViolations(
    'Earn <strong>guaranteed</strong> <em>returns</em> with <span>real funds</span>',
  );
  const htmlRuleIds = new Set(htmlSplitHits.map((h) => h.ruleId));
  assert.ok(htmlRuleIds.has('i18n-no-investment-promise'));
  assert.ok(htmlRuleIds.has('i18n-no-mainnet-sol'));

  // Expanded APY / token-sale / mainnet patterns
  const expandedIds = new Set(
    scanLocaleValueForPolicyViolations('Up to 18% APY in the public token sale live on mainnet').map(
      (h) => h.ruleId,
    ),
  );
  assert.ok(expandedIds.has('i18n-no-apy-guarantee'));
  assert.ok(expandedIds.has('i18n-no-token-sale'));
  assert.ok(expandedIds.has('i18n-no-mainnet-sol'));

  // Legitimate same-clause disclaimers remain 0 false positives
  const safeHits = scanLocaleValueForPolicyViolations(
    'Zero guaranteed returns, no token-sale, simulated 12% APY on Devnet (no real funds).',
  );
  assert.equal(safeHits.length, 0);

  // End-to-end fixture enforcement
  const dir = createCleanTempFixture();
  try {
    writeFileEnsureDir(
      path.join(dir, 'src', 'i18n', 'locales', 'en.json'),
      JSON.stringify({
        welcome_user: 'No fees, but <b>guaranteed</b> returns for {username}',
        match_summary: 'Club {{club}} scored {goals} goals on Devnet.',
        action_close: 'Close',
      }),
    );
    const report = runWebappAudit({ rootDir: dir, strict: true });
    assert.equal(report.summary.status, 'FAIL');
    assert.ok(report.findings.some((f) => f.ruleId === 'i18n-no-investment-promise'));
  } finally {
    cleanupTempDir(dir);
  }
});

test('Hardening regression: HTML unquoted self-closing attrs, commented <title>, empty id, and multiline <script> placeholder line numbers', () => {
  // Unquoted attribute immediately preceding "/>" must not swallow the trailing "/"
  const parsedTags = parseHtmlOpeningTags('<img src=/assets/app-clean.js/><link rel=stylesheet href=/assets/a.css/>');
  assert.equal(parsedTags.length, 2);
  assert.equal(parsedTags[0].attrs.get('src'), '/assets/app-clean.js');
  assert.equal(parsedTags[1].attrs.get('href'), '/assets/a.css');

  const dir = createCleanTempFixture();
  try {
    const htmlLines = [
      '<!doctype html>',
      '<html lang="en">',
      '  <head>',
      '    <meta charset="UTF-8" />',
      '    <meta name="viewport" content="width=device-width, initial-scale=1.0" />',
      '    <meta name="description" content="GoalChain Devnet Sandbox" />',
      '    <!-- <title>Commented Out Title Should Not Pass</title> -->',
      '    <link rel=modulepreload href=/assets/app-clean.js/>',
      '    <script type="module" src="/assets/app-clean.js"></script>',
      '    <script>',
      '      const ok = "{{IGNORED_INSIDE_INLINE_SCRIPT}}";',
      '      const multi = 2;',
      '    </script>',
      '  </head>',
      '  <body>',
      '    <div id="root"></div>',
      '    <div id=""></div>',
      '    <span id="   "></span>',
      '    <p>{{LEAKED_AFTER_SCRIPT}}</p>',
      '  </body>',
      '</html>',
    ];
    writeFileEnsureDir(path.join(dir, 'dist', 'index.html'), htmlLines.join('\n'));

    const report = runWebappAudit({ rootDir: dir, strict: true });
    assert.equal(report.summary.status, 'FAIL');

    // Commented <title> does not satisfy html-missing-title
    assert.ok(report.findings.some((f) => f.ruleId === 'html-missing-title'));

    // Unquoted self-closing <link href=/assets/app-clean.js/> resolves cleanly (0 broken-asset findings)
    assert.equal(
      report.findings.filter((f) => f.ruleId === 'html-broken-asset').length,
      0,
    );

    // Empty / whitespace-only HTML id attributes are caught with exact line numbers
    const emptyIdFindings = report.findings.filter((f) => f.ruleId === 'html-empty-id');
    assert.equal(emptyIdFindings.length, 2);
    assert.deepEqual(
      emptyIdFindings.map((f) => f.line),
      [17, 18],
    );

    // Inline <script> body is masked with preserved newlines so line number stays exact (line 19)
    const phFindings = report.findings.filter((f) => f.ruleId === 'html-unresolved-placeholder');
    assert.equal(phFindings.length, 1);
    assert.equal(phFindings[0].line, 19);
  } finally {
    cleanupTempDir(dir);
  }
});
