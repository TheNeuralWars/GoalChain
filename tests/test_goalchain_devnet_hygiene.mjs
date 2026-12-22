import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

import {
  isSecretPath,
  checkDevnetNetworkHygiene,
  checkCanonicalConfigConsistency,
  checkSecurityHygiene,
  checkTestScriptReadiness,
  scanTextForPolicyViolations,
  checkBrandBoundaryHygiene,
  runDevnetAudit,
} from '../scripts/goalchain_devnet_audit.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, '..');

function withTempWorkspace(fn) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'gc-hygiene-test-'));
  try {
    return fn(dir);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
}

function writeFixture(root, relPath, content) {
  const abs = path.join(root, relPath);
  fs.mkdirSync(path.dirname(abs), { recursive: true });
  fs.writeFileSync(abs, content, 'utf8');
}

test('isSecretPath strictly skips .env, config.env, creds, secrets, auth.json, and key files', () => {
  assert.equal(isSecretPath('/repo/.env'), true);
  assert.equal(isSecretPath('/repo/.env.local'), true);
  assert.equal(isSecretPath('/repo/config.env'), true);
  assert.equal(isSecretPath('/repo/creds/oracle.json'), true);
  assert.equal(isSecretPath('/repo/secrets/key.txt'), true);
  assert.equal(isSecretPath('/repo/auth.json'), true);
  assert.equal(isSecretPath('/repo/server.pem'), true);
  assert.equal(isSecretPath('/repo/goalchain-sdk/src/index.ts'), false);
});

test('checkDevnetNetworkHygiene catches mainnet RPC/Jito/Explorer leaks and ignores networkGuard', () => {
  withTempWorkspace((tmp) => {
    writeFixture(
      tmp,
      'goalchain_oracle/src/bad.ts',
      'const rpc = "https://api.mainnet-beta.solana.com";\nconst jito = "https://mainnet.block-engine.jito.wtf";\n',
    );
    writeFixture(
      tmp,
      'goalchain_webapp/src/lib/badExplorer.ts',
      "export const c = endpoint.includes('devnet') ? 'devnet' : 'mainnet';\n",
    );
    writeFixture(
      tmp,
      'goalchain-sdk/src/networkGuard.ts',
      '// allowlisted blocklist regexes\nconst x = "https://api.mainnet-beta.solana.com";\n',
    );

    const findings = checkDevnetNetworkHygiene(tmp);
    assert.equal(findings.length, 3);
    assert.ok(findings.every((f) => f.severity === 'block'));
    assert.ok(!findings.some((f) => f.file.endsWith('networkGuard.ts')));
  });
});

test('checkDevnetNetworkHygiene catches wss://, custom mainnet providers, Jito regions, and WalletAdapterNetwork.Mainnet while allowing devnet providers', () => {
  withTempWorkspace((tmp) => {
    writeFixture(
      tmp,
      'goalchain_oracle/src/badProviders.ts',
      [
        'const ws = "wss://api.mainnet-beta.solana.com";',
        'const helius = "https://rpc.helius.xyz/?api-key=demo";',
        'const qn = "https://foo.solana-mainnet.quiknode.pro/abc/";',
        'const alchemy = "https://solana-mainnet.g.alchemy.com/v2/demo";',
        'const ankr = "https://rpc.ankr.com/solana";',
        'const jitoSlc = "https://slc.block-engine.jito.wtf";',
        'const cluster = clusterApiUrl(`mainnet-beta`);',
      ].join('\n'),
    );
    writeFixture(
      tmp,
      'goalchain_webapp/src/wallet/badWallet.tsx',
      'const net = WalletAdapterNetwork.Mainnet;\n',
    );
    writeFixture(
      tmp,
      'goalchain_oracle/src/goodDevnet.ts',
      [
        'const ok1 = "https://devnet.helius-rpc.com/?api-key=demo";',
        'const ok2 = "https://rpc.ankr.com/solana_devnet";',
        'const ok3 = "https://testnet.block-engine.jito.wtf";',
        'const ok4 = "https://api.devnet.solana.com";',
      ].join('\n'),
    );

    const findings = checkDevnetNetworkHygiene(tmp);
    assert.equal(findings.length, 8);
    assert.ok(!findings.some((f) => f.file.endsWith('goodDevnet.ts')));
  });
});

test('checkCanonicalConfigConsistency detects program ID and Rust constant drift', () => {
  withTempWorkspace((tmp) => {
    writeFixture(
      tmp,
      'docs/ECONOMIC_CANONICAL_CONFIG.json',
      JSON.stringify({
        config_version: 'v1.0.0-p0',
        network_defaults: { program_id: 'FbDhM4itBS2Cco7c7PbNvC98Fx7Y5HxqXS1JuXdNcBwg' },
        core_parameters: { gch_lamports: 1000000, max_fee_bps: 100 },
      }),
    );
    writeFixture(
      tmp,
      'goalchain-sdk/src/index.ts',
      'export const PROGRAM_ID = "WRONG_PROGRAM_ID";\n',
    );
    writeFixture(
      tmp,
      'goalchain-sdk/src/goalchain_program.json',
      JSON.stringify({ address: 'FbDhM4itBS2Cco7c7PbNvC98Fx7Y5HxqXS1JuXdNcBwg' }),
    );
    writeFixture(
      tmp,
      'goalchain_program/Anchor.toml',
      '[programs.devnet]\ngoalchain_program = "FbDhM4itBS2Cco7c7PbNvC98Fx7Y5HxqXS1JuXdNcBwg"\n',
    );
    writeFixture(
      tmp,
      'goalchain_program/programs/goalchain_program/src/constants.rs',
      'pub const GCH_LAMPORTS: u64 = 1_000_000;\npub const MAX_FEE_BPS: u16 = 500;\n',
    );

    const findings = checkCanonicalConfigConsistency(tmp);
    assert.equal(findings.length, 2);
    assert.ok(findings.some((f) => f.file.includes('goalchain-sdk/src/index.ts')));
    assert.ok(findings.some((f) => f.file.includes('constants.rs')));
  });
});

test('checkSecurityHygiene catches exec(), sub-100ms timeout, path traversal, and duplicate Zealy routes', () => {
  withTempWorkspace((tmp) => {
    writeFixture(
      tmp,
      'goalchain_api/src/index.ts',
      [
        'app.post("/api/zealy/webhook", () => {});',
        'app.post("/api/zealy/webhook", () => {});',
        'exec("npm run vault-crank");',
        'execFileSync("python3", [script], { timeout: 8 });',
        'const logPath = path.join(logsDir, `${id}.log`);',
      ].join('\n'),
    );
    writeFixture(
      tmp,
      'goalchain_oracle/src/contributor_epoch_hook.ts',
      'const raw = execSync(`git log -n ${windowCommits}`);\n',
    );

    const findings = checkSecurityHygiene(tmp);
    assert.equal(findings.length, 5);
  });
});

test('checkTestScriptReadiness catches stubbed or missing test scripts', () => {
  withTempWorkspace((tmp) => {
    writeFixture(
      tmp,
      'goalchain-sdk/package.json',
      JSON.stringify({ scripts: { test: 'echo "No automated tests configured"' } }),
    );
    writeFixture(
      tmp,
      'goalchain_api/package.json',
      JSON.stringify({ scripts: { test: 'node --test tests/*.test.mjs' } }),
    );

    const findings = checkTestScriptReadiness(tmp);
    assert.equal(findings.length, 1);
    assert.equal(findings[0].file, 'goalchain-sdk/package.json');
  });
});

test('scanTextForPolicyViolations blocks investment/token-sale leaks while permitting explicit negative disclaimers', () => {
  const dirty = [
    'Join now for guaranteed returns and passive income on Solana!',
    'Our token sale and ICO launch start tomorrow.',
    'Run: anchor deploy --provider.cluster mainnet',
  ].join('\n');
  const dirtyHits = scanTextForPolicyViolations(dirty, 'doc.md');
  assert.equal(dirtyHits.length, 3);

  const clean = [
    'GoalChain Play is a devnet sandbox with zero investment opportunity and no revenue-share.',
    'We explicitly prohibit token-sale promotions and forbid guaranteed returns.',
    'Audit finding: legacy demo string `anchor deploy --provider.cluster mainnet` is blocked.',
  ].join('\n');
  const cleanHits = scanTextForPolicyViolations(clean, 'doc.md');
  assert.equal(cleanHits.length, 0);
});

test('checkBrandBoundaryHygiene blocks crypto terms on literary /book page', () => {
  withTempWorkspace((tmp) => {
    writeFixture(
      tmp,
      'goalworld_site/src/pages/book.html',
      '<html><body><h1>The Neural Wars</h1><p>Buy $GCH on Solana now!</p></body></html>',
    );
    const findings = checkBrandBoundaryHygiene(tmp);
    assert.equal(findings.length, 1);
    assert.equal(findings[0].severity, 'block');
  });
});

test('Live repository passes GoalChain Devnet Health & Hygiene Audit with zero blocking issues', () => {
  const report = runDevnetAudit(REPO_ROOT);
  assert.equal(
    report.summary.block,
    0,
    `Expected 0 blocking findings, got:\n${JSON.stringify(report.findings, null, 2)}`,
  );
  assert.equal(report.summary.status, 'PASS');

  // Verify CLI execution with --strict --json exits 0 cleanly
  const out = execFileSync(
    process.execPath,
    [path.join(REPO_ROOT, 'scripts/goalchain_devnet_audit.mjs'), '--strict', '--json'],
    { encoding: 'utf8' },
  );
  const parsed = JSON.parse(out);
  assert.equal(parsed.summary.status, 'PASS');
  assert.equal(parsed.summary.block, 0);
});
