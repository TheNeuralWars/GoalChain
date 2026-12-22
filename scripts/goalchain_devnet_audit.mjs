#!/usr/bin/env node
/**
 * GoalChain Devnet Health & Hygiene Audit CLI
 * -------------------------------------------
 * Offline, zero-dependency technical hygiene auditor for the GoalChain monorepo.
 *
 * Checks:
 *   1. Devnet-only network safety guardrails (no mainnet RPC / block engine defaults)
 *   2. Canonical config <-> SDK <-> IDL <-> Anchor.toml <-> Rust constants parity
 *   3. API & Oracle security hygiene regressions (shell exec, path traversal, ms timeout trap, duplicate routes)
 *   4. Package test-suite readiness (no placeholder "No automated tests configured")
 *   5. Zero investment/token-sale/mainnet-deployment language regression check
 *   6. Brand-boundary separation between GoalWorld literary (/book) and GoalChain Play
 *
 * Strictly NEVER reads .env*, config.env, creds/, secrets/, auth.json, or private keys.
 *
 * Usage:
 *   node scripts/goalchain_devnet_audit.mjs [--root <path>] [--strict] [--json]
 */

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const DEFAULT_ROOT = path.resolve(__dirname, '..');

const SECRET_FILE_PATTERNS = [
  /^\.env($|\.)/i,
  /^config\.env$/i,
  /^auth\.json$/i,
  /\.(pem|key|p12|pfx|jks)$/i,
  /^id_(rsa|ed25519|ecdsa)$/i,
];

const IGNORED_DIRS = new Set([
  'node_modules',
  '.git',
  'dist',
  'build',
  'target',
  '.next',
  '__pycache__',
  'creds',
  'secrets',
  '_archive',
  'exp',
  'Talks',
  'hermes_tests',
  'venv_parser',
]);

export function isSecretPath(filePath) {
  const parts = filePath.split(path.sep);
  if (parts.some((p) => p === 'creds' || p === 'secrets' || p === '.keys')) {
    return true;
  }
  const base = path.basename(filePath);
  return SECRET_FILE_PATTERNS.some((rx) => rx.test(base));
}

function walkSourceFiles(dir, extensions = ['.ts', '.tsx', '.js', '.mjs', '.cjs']) {
  const out = [];
  if (!fs.existsSync(dir)) return out;
  const entries = fs.readdirSync(dir, { withFileTypes: true });
  for (const entry of entries) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      if (IGNORED_DIRS.has(entry.name)) continue;
      out.push(...walkSourceFiles(full, extensions));
    } else if (entry.isFile()) {
      if (isSecretPath(full)) continue;
      if (extensions.some((ext) => entry.name.endsWith(ext))) {
        out.push(full);
      }
    }
  }
  return out;
}

function makeFinding(check, severity, file, message, line = null) {
  return { check, severity, file, line, message };
}

/**
 * 1. Devnet-only network hygiene across runtime SDK, API, Oracle, and Webapp client/wallet code.
 */
export function checkDevnetNetworkHygiene(rootDir) {
  const findings = [];
  const scanDirs = [
    'goalchain-sdk/src',
    'goalchain_api/src',
    'goalchain_oracle/src',
    'goalchain_webapp/src/lib',
    'goalchain_webapp/src/wallet',
  ];

  // Files whose purpose is explicitly detecting/blocking mainnet patterns
  const guardAllowlist = new Set([
    path.normalize('goalchain-sdk/src/networkGuard.ts'),
  ]);

  const forbiddenPatterns = [
    {
      id: 'mainnet-solana-rpc',
      rx: /(?:https?|wss?):\/\/[^'"`\s]*(?:mainnet(?:-beta)?\.solana\.com|api\.solana\.com|api\.metaplex\.solana\.com)/i,
      msg: 'Hardcoded Solana mainnet RPC/WS URL in runtime code',
    },
    {
      id: 'mainnet-custom-rpc-provider',
      rx: /(?:https?|wss?):\/\/[^'"`\s]*(?:mainnet\.helius-rpc\.com|rpc\.helius\.xyz|solana-mainnet\.quiknode\.pro|solana-mainnet\.g\.alchemy\.com|solana\.g\.alchemy\.com|rpc\.ankr\.com\/solana(?![_-]?devnet)\b|rpc\.shyft\.to|solana-api\.projectserum\.com|solana-rpc\.publicnode\.com|solana\.public-rpc\.com|solana\.llamarpc\.com|ssc-dao\.genesysgo\.net|solana\.drpc\.org)/i,
      msg: 'Hardcoded third-party Solana mainnet RPC/WS provider URL in runtime code',
    },
    {
      id: 'mainnet-jito-engine',
      rx: /(?:https?|wss?):\/\/(?:(?:mainnet|ny|frankfurt|amsterdam|tokyo|slc|london|dublin|singapore)(?:\.mainnet)?\.)?block-engine\.jito\.wtf/i,
      msg: 'Hardcoded Jito mainnet Block Engine URL in runtime code',
    },
    {
      id: 'mainnet-explorer-fallback',
      rx: /\?\s*['"`]devnet['"`]\s*:\s*['"`]mainnet(-beta)?['"`]/i,
      msg: 'Explorer URL helper falls back to mainnet instead of devnet',
    },
    {
      id: 'cluster-allows-mainnet',
      rx: /clusterApiUrl\(\s*['"`]mainnet-beta['"`]\s*\)/i,
      msg: 'Direct clusterApiUrl("mainnet-beta") invocation',
    },
    {
      id: 'wallet-adapter-mainnet',
      rx: /WalletAdapterNetwork\.Mainnet\b/,
      msg: 'Direct WalletAdapterNetwork.Mainnet usage in runtime code',
    },
  ];

  for (const relDir of scanDirs) {
    const absDir = path.join(rootDir, relDir);
    for (const absFile of walkSourceFiles(absDir, ['.ts', '.tsx'])) {
      const relFile = path.relative(rootDir, absFile);
      if (guardAllowlist.has(path.normalize(relFile))) continue;
      const lines = fs.readFileSync(absFile, 'utf8').split(/\r?\n/);
      lines.forEach((lineText, idx) => {
        for (const rule of forbiddenPatterns) {
          if (rule.rx.test(lineText)) {
            findings.push(
              makeFinding('devnet-network', 'block', relFile, `${rule.msg} [${rule.id}]`, idx + 1),
            );
          }
        }
      });
    }
  }

  return findings;
}

/**
 * 2. Canonical economy config & Program ID parity across docs, SDK, IDL, Anchor.toml, and Rust.
 */
export function checkCanonicalConfigConsistency(rootDir) {
  const findings = [];

  const canonicalPath = path.join(rootDir, 'docs/ECONOMIC_CANONICAL_CONFIG.json');
  if (!fs.existsSync(canonicalPath)) {
    findings.push(
      makeFinding('canonical-config', 'block', 'docs/ECONOMIC_CANONICAL_CONFIG.json', 'Canonical config file missing'),
    );
    return findings;
  }

  let canonical;
  try {
    canonical = JSON.parse(fs.readFileSync(canonicalPath, 'utf8'));
  } catch (err) {
    findings.push(
      makeFinding('canonical-config', 'block', 'docs/ECONOMIC_CANONICAL_CONFIG.json', `Invalid JSON: ${err.message}`),
    );
    return findings;
  }

  const canonicalProgramId = canonical?.network_defaults?.program_id;
  const canonicalLamports = canonical?.core_parameters?.gch_lamports;
  const canonicalMaxFeeBps = canonical?.core_parameters?.max_fee_bps;

  if (!canonicalProgramId || typeof canonicalProgramId !== 'string') {
    findings.push(
      makeFinding('canonical-config', 'block', 'docs/ECONOMIC_CANONICAL_CONFIG.json', 'Missing network_defaults.program_id'),
    );
    return findings;
  }

  // Check SDK index.ts PROGRAM_ID
  const sdkIndexPath = path.join(rootDir, 'goalchain-sdk/src/index.ts');
  if (fs.existsSync(sdkIndexPath)) {
    const sdkSrc = fs.readFileSync(sdkIndexPath, 'utf8');
    if (!sdkSrc.includes(canonicalProgramId)) {
      findings.push(
        makeFinding('canonical-config', 'block', 'goalchain-sdk/src/index.ts', `PROGRAM_ID does not match canonical ${canonicalProgramId}`),
      );
    }
  }

  // Check SDK IDL address
  const idlPath = path.join(rootDir, 'goalchain-sdk/src/goalchain_program.json');
  if (fs.existsSync(idlPath)) {
    try {
      const idl = JSON.parse(fs.readFileSync(idlPath, 'utf8'));
      if (idl.address !== canonicalProgramId) {
        findings.push(
          makeFinding('canonical-config', 'block', 'goalchain-sdk/src/goalchain_program.json', `IDL address (${idl.address}) != canonical (${canonicalProgramId})`),
        );
      }
    } catch (err) {
      findings.push(
        makeFinding('canonical-config', 'block', 'goalchain-sdk/src/goalchain_program.json', `Malformed IDL JSON: ${err.message}`),
      );
    }
  } else {
    findings.push(
      makeFinding('canonical-config', 'block', 'goalchain-sdk/src/goalchain_program.json', 'Bundled SDK IDL missing'),
    );
  }

  // Check Anchor.toml devnet program ID
  const anchorTomlPath = path.join(rootDir, 'goalchain_program/Anchor.toml');
  if (fs.existsSync(anchorTomlPath)) {
    const toml = fs.readFileSync(anchorTomlPath, 'utf8');
    const devnetSection = toml.match(/\[programs\.devnet\][\s\S]*?(?=\n\[|$)/);
    if (!devnetSection || !devnetSection[0].includes(canonicalProgramId)) {
      findings.push(
        makeFinding('canonical-config', 'block', 'goalchain_program/Anchor.toml', `[programs.devnet] does not match canonical ${canonicalProgramId}`),
      );
    }
  }

  // Check Rust constants.rs parity
  const rustConstantsPath = path.join(rootDir, 'goalchain_program/programs/goalchain_program/src/constants.rs');
  if (fs.existsSync(rustConstantsPath)) {
    const rs = fs.readFileSync(rustConstantsPath, 'utf8');
    const lamportMatch = rs.match(/pub const GCH_LAMPORTS:\s*u64\s*=\s*([0-9_]+);/);
    const feeMatch = rs.match(/pub const MAX_FEE_BPS:\s*u16\s*=\s*([0-9_]+);/);
    if (lamportMatch) {
      const rsLamports = Number(lamportMatch[1].replace(/_/g, ''));
      if (rsLamports !== canonicalLamports) {
        findings.push(
          makeFinding('canonical-config', 'block', 'goalchain_program/programs/goalchain_program/src/constants.rs', `GCH_LAMPORTS (${rsLamports}) != canonical (${canonicalLamports})`),
        );
      }
    }
    if (feeMatch) {
      const rsMaxFee = Number(feeMatch[1].replace(/_/g, ''));
      if (rsMaxFee !== canonicalMaxFeeBps) {
        findings.push(
          makeFinding('canonical-config', 'block', 'goalchain_program/programs/goalchain_program/src/constants.rs', `MAX_FEE_BPS (${rsMaxFee}) != canonical (${canonicalMaxFeeBps})`),
        );
      }
    }
  }

  return findings;
}

/**
 * 3. Security hygiene regression checks for API & Oracle runtime sources.
 */
export function checkSecurityHygiene(rootDir) {
  const findings = [];

  const apiIndexPath = path.join(rootDir, 'goalchain_api/src/index.ts');
  if (fs.existsSync(apiIndexPath)) {
    const src = fs.readFileSync(apiIndexPath, 'utf8');
    const lines = src.split(/\r?\n/);

    // Duplicate Zealy webhook registration regression
    const zealyRoutes = src.match(/app\.post\(\s*["']\/api\/zealy\/webhook["']/g) || [];
    if (zealyRoutes.length > 1) {
      findings.push(
        makeFinding('security-hygiene', 'block', 'goalchain_api/src/index.ts', `Duplicate POST /api/zealy/webhook route registrations (${zealyRoutes.length})`),
      );
    }

    lines.forEach((lineText, idx) => {
      // Unsanitized shell exec in Express routes
      if (/\bexec\s*\(\s*["'`]/.test(lineText)) {
        findings.push(
          makeFinding('security-hygiene', 'block', 'goalchain_api/src/index.ts', 'Shell exec() call in API server; use execFile() with argument array', idx + 1),
        );
      }
      // Sub-100ms timeout trap in execFileSync
      if (/timeout:\s*([0-9]+)\b/.test(lineText)) {
        const m = lineText.match(/timeout:\s*([0-9]+)\b/);
        if (m && Number(m[1]) > 0 && Number(m[1]) < 100) {
          findings.push(
            makeFinding('security-hygiene', 'block', 'goalchain_api/src/index.ts', `Suspiciously small timeout (${m[1]}ms) — likely seconds vs milliseconds bug`, idx + 1),
          );
        }
      }
      // Direct path.join on req.params id without sanitization
      if (/path\.join\(\s*logsDir\s*,\s*`\$\{id\}\.log`\s*\)/.test(lineText)) {
        findings.push(
          makeFinding('security-hygiene', 'block', 'goalchain_api/src/index.ts', 'Unsanitized req.params.id joined into logsDir (path traversal)', idx + 1),
        );
      }
    });
  }

  const epochHookPath = path.join(rootDir, 'goalchain_oracle/src/contributor_epoch_hook.ts');
  if (fs.existsSync(epochHookPath)) {
    const src = fs.readFileSync(epochHookPath, 'utf8');
    if (/\bexecSync\s*\(\s*`git\s+log/.test(src)) {
      findings.push(
        makeFinding('security-hygiene', 'block', 'goalchain_oracle/src/contributor_epoch_hook.ts', 'Shell-interpolated execSync(git log ...) — use execFileSync("git", [...])'),
      );
    }
  }

  return findings;
}

/**
 * 4. Verifies every active Node/TS GoalChain package has a real test script.
 */
export function checkTestScriptReadiness(rootDir) {
  const findings = [];
  const packages = [
    'goalchain-sdk/package.json',
    'goalchain_api/package.json',
    'goalchain_oracle/package.json',
    'goalchain_webapp/package.json',
  ];

  for (const relPkg of packages) {
    const absPkg = path.join(rootDir, relPkg);
    if (!fs.existsSync(absPkg)) continue;
    try {
      const pkg = JSON.parse(fs.readFileSync(absPkg, 'utf8'));
      const testScript = pkg?.scripts?.test;
      if (!testScript || /No automated tests configured/i.test(testScript)) {
        findings.push(
          makeFinding('test-readiness', 'block', relPkg, 'Package lacks a real automated test script'),
        );
      }
    } catch (err) {
      findings.push(makeFinding('test-readiness', 'block', relPkg, `Invalid package.json: ${err.message}`));
    }
  }

  return findings;
}

/**
 * 5. Investment / token-sale / mainnet-deploy language scanner (negative-disclaimer aware).
 */
const LANGUAGE_RULES = [
  {
    id: 'no-investment-promise',
    rx: /\b(guaranteed returns?|passive income|financial return|investment opportunity|revenue[- ]share|profit[- ]share|roi\s+of\s+\d+%)\b/i,
    allowPrecededBy: /\b(zero|no|never|not|without|prohibit\w*|forbid\w*|ban\w*|block\w*|reject\w*|avoid\w*|eliminat\w*)\b[^.\n]{0,70}$/i,
    msg: 'Disallowed investment / financial-return language',
  },
  {
    id: 'no-token-sale',
    rx: /\b(token[- ]sale|ico launch|ido launch|buy \$?gch now|presale open)\b/i,
    allowPrecededBy: /\b(zero|no|never|not|without|prohibit\w*|forbid\w*|ban\w*|block\w*|reject\w*|remove\w*|retir\w*)\b[^.\n]{0,70}$/i,
    msg: 'Disallowed token-sale / presale promotion language',
  },
  {
    id: 'no-mainnet-deploy-cmd',
    rx: /anchor\s+deploy\s+--provider\.cluster\s+mainnet|solana\s+program\s+deploy[^\n]*mainnet-beta/i,
    allowPrecededBy: /\b(zero|no|never|block\w*|reject\w*|forbid\w*|legacy|example|audit|finding|demo)\b[^.\n]{0,90}$/i,
    msg: 'Mainnet deployment command detected',
  },
];

export function scanTextForPolicyViolations(text, relFile) {
  const findings = [];
  const lines = text.split(/\r?\n/);
  lines.forEach((lineText, idx) => {
    for (const rule of LANGUAGE_RULES) {
      const m = rule.rx.exec(lineText);
      if (!m) continue;
      const before = lineText.slice(Math.max(0, m.index - 90), m.index);
      if (rule.allowPrecededBy && rule.allowPrecededBy.test(before)) {
        continue;
      }
      findings.push(
        makeFinding('policy-language', 'block', relFile, `${rule.msg}: "${m[0]}" [${rule.id}]`, idx + 1),
      );
    }
  });
  return findings;
}

export function checkPolicyLanguageTargets(rootDir, customFiles = null) {
  const targets = customFiles ?? [
    'goalchain-sdk/src/networkGuard.ts',
    'goalchain-sdk/src/goalchain_program_environment.ts',
    'goalchain_api/src/security.ts',
    'docs/architecture/INNOVATION_PROPOSALS_20261221.md',
    'docs/architecture/PEER_REVIEW_20261221.md',
  ];

  const findings = [];
  for (const rel of targets) {
    const abs = path.isAbsolute(rel) ? rel : path.join(rootDir, rel);
    if (!fs.existsSync(abs) || isSecretPath(abs)) continue;
    const text = fs.readFileSync(abs, 'utf8');
    findings.push(...scanTextForPolicyViolations(text, path.relative(rootDir, abs)));
  }
  return findings;
}

/**
 * 6. Brand-boundary separation between GoalWorld literary (/book) and GoalChain Play.
 */
export function checkBrandBoundaryHygiene(rootDir) {
  const findings = [];

  // Hard block: literary book page must not mention GoalChain / Solana / $GCH / betting / staking
  const bookPagePath = path.join(rootDir, 'goalworld_site/src/pages/book.html');
  if (fs.existsSync(bookPagePath)) {
    const html = fs.readFileSync(bookPagePath, 'utf8');
    // Strip script/style tags and HTML comments
    const visible = html
      .replace(/<!--[\s\S]*?-->/g, ' ')
      .replace(/<(script|style)[^>]*>[\s\S]*?<\/\1>/gi, ' ')
      .replace(/<[^>]+>/g, ' ');
    const cryptoTerms = /\b(goalchain|\$gch|solana|parimutuel|staking|vault crank)\b/i;
    const match = cryptoTerms.exec(visible);
    if (match) {
      findings.push(
        makeFinding(
          'brand-boundary',
          'block',
          'goalworld_site/src/pages/book.html',
          `Literary /book funnel contains GoalChain/crypto term "${match[0]}" — violates strict brand separation`,
        ),
      );
    }
  }

  // Advisory: detect legacy book/crypto entanglement inside GoalChain Play webapp UI
  const legacyUniversePath = path.join(rootDir, 'goalchain_webapp/src/ui/TheNeuralWarsUniverse.tsx');
  if (fs.existsSync(legacyUniversePath)) {
    const src = fs.readFileSync(legacyUniversePath, 'utf8');
    if (/Solana Mainnet|propiedad intelectual tokenizada/i.test(src)) {
      findings.push(
        makeFinding(
          'brand-boundary',
          'warn',
          'goalchain_webapp/src/ui/TheNeuralWarsUniverse.tsx',
          'Legacy GoalChain UI mixes The Neural Wars book canon with Solana Mainnet/tokenization (tracked for Feb 8 2027 decoupling)',
        ),
      );
    }
  }

  return findings;
}

/**
 * Runs the complete GoalChain Devnet Health & Hygiene audit suite.
 */
export function runDevnetAudit(rootDir = DEFAULT_ROOT) {
  const resolvedRoot = path.resolve(rootDir);
  const findings = [
    ...checkDevnetNetworkHygiene(resolvedRoot),
    ...checkCanonicalConfigConsistency(resolvedRoot),
    ...checkSecurityHygiene(resolvedRoot),
    ...checkTestScriptReadiness(resolvedRoot),
    ...checkPolicyLanguageTargets(resolvedRoot),
    ...checkBrandBoundaryHygiene(resolvedRoot),
  ];

  const blocks = findings.filter((f) => f.severity === 'block');
  const warns = findings.filter((f) => f.severity === 'warn');

  return {
    root: resolvedRoot,
    timestamp: new Date().toISOString(),
    summary: {
      total: findings.length,
      block: blocks.length,
      warn: warns.length,
      status: blocks.length === 0 ? 'PASS' : 'FAIL',
    },
    findings,
  };
}

function parseArgs(argv) {
  const opts = { root: DEFAULT_ROOT, strict: false, json: false };
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === '--strict') opts.strict = true;
    else if (arg === '--json') opts.json = true;
    else if (arg === '--root' && argv[i + 1]) {
      opts.root = path.resolve(argv[++i]);
    }
  }
  return opts;
}

const isDirectExecution =
  process.argv[1] && path.resolve(process.argv[1]) === __filename;

if (isDirectExecution) {
  const opts = parseArgs(process.argv.slice(2));
  const report = runDevnetAudit(opts.root);

  if (opts.json) {
    console.log(JSON.stringify(report, null, 2));
  } else {
    console.log(`=== GoalChain Devnet Health & Hygiene Audit ===`);
    console.log(`Root:   ${report.root}`);
    console.log(`Status: ${report.summary.status} (${report.summary.block} block, ${report.summary.warn} warn)`);
    for (const f of report.findings) {
      const loc = f.line ? `${f.file}:${f.line}` : f.file;
      console.log(`  [${f.severity.toUpperCase()}] (${f.check}) ${loc} — ${f.message}`);
    }
  }

  if (report.summary.block > 0) {
    process.exit(1);
  }
}
