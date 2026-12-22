#!/usr/bin/env node
/**
 * GoalChain Webapp E2E / i18n / A11y Hardening & Verification Suite
 * ------------------------------------------------------------------
 * Offline, zero-dependency (Node stdlib only) deterministic verifier for
 * goalchain_webapp/:
 *
 *   1. i18n Completeness & Interpolation Parity
 *      - Duplicate JSON key detection (raw text before JSON.parse)
 *      - Key completeness against canonical base locale (top-level & nested namespaces)
 *      - Non-empty string enforcement & TranslationKeys type parity
 *      - Exact placeholder parity for both {{token}} and {token}
 *      - Zero forbidden investment / token-sale / mainnet-SOL strings
 *
 *   2. Built Route-Shell A11y & Offline E2E Audit
 *      - Every expected route shell in src/seo/routeMeta.json exists in dist/
 *      - Valid <html lang>, non-empty <title>, <meta name="description">, viewport meta
 *      - Root mount element (#root) present on every SPA route shell
 *      - Zero duplicate HTML IDs
 *      - Zero broken local asset references in dist/ & built dist/assets/ bundles
 *      - Zero unresolved template placeholders ({{...}}, %VITE_...%, __VITE_...__)
 *
 *   3. Component Source A11y & Devnet Static Checks
 *      - Balanced JSX parser across src/**\/*.tsx:
 *        * No <img> missing alt
 *        * No empty / icon-only <button> without aria-label / aria-labelledby / title
 *        * No target="_blank" without rel="noopener noreferrer" (and window.open guard)
 *      - CSS invariants across src/**\/*.css: prefers-reduced-motion & :focus-visible
 *      - Zero mainnet RPC / Cluster / deploy command leaks across src/**\/*.{ts,tsx}
 *
 * Strictly offline (zero network calls), zero spend, never reads secrets/.env/keys.
 *
 * Exit codes:
 *   0 — PASS
 *   1 — FAIL (blocking violations, or any warning under --strict)
 *   2 — Invalid CLI arguments or bad/missing path
 *
 * Usage:
 *   node scripts/check_webapp_a11y_i18n_e2e.mjs [--strict] [--json] [--root <dir>] [--dist <dir>] [--src <dir>] [--locales <dir>] [--base-locale <lang>]
 */

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const DEFAULT_WEBAPP_ROOT = path.resolve(__dirname, '..');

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
  'creds',
  'secrets',
  '.keys',
]);

// Standalone HTML pages copied into dist/ that intentionally do not mount #root.
const STANDALONE_HTML_FILES = new Set(['404.html', 'classic-dashboard.html']);

export class CliUsageError extends Error {
  constructor(message) {
    super(message);
    this.name = 'CliUsageError';
    this.exitCode = 2;
  }
}

export function isSecretPath(filePath) {
  const parts = path.normalize(filePath).split(path.sep);
  if (parts.some((p) => p === 'creds' || p === 'secrets' || p === '.keys')) {
    return true;
  }
  const base = path.basename(filePath);
  return SECRET_FILE_PATTERNS.some((rx) => rx.test(base));
}

function walkFiles(dir, extensions) {
  const out = [];
  if (!fs.existsSync(dir)) return out;
  const entries = fs.readdirSync(dir, { withFileTypes: true });
  entries.sort((a, b) => a.name.localeCompare(b.name));
  for (const entry of entries) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      if (IGNORED_DIRS.has(entry.name)) continue;
      out.push(...walkFiles(full, extensions));
    } else if (entry.isFile()) {
      if (isSecretPath(full)) continue;
      if (extensions.some((ext) => entry.name.endsWith(ext))) {
        out.push(full);
      }
    }
  }
  return out;
}

function makeFinding(suite, ruleId, severity, file, message, line = null) {
  return { suite, ruleId, severity, file, line, message };
}

function lineNumberAt(text, index) {
  if (index <= 0) return 1;
  let line = 1;
  for (let i = 0; i < index && i < text.length; i++) {
    if (text.charCodeAt(i) === 10) line++;
  }
  return line;
}

// ============================================================================
// 1. i18n Completeness, Interpolation Parity & Policy Language Audit
// ============================================================================

/**
 * Detects duplicate property keys inside raw JSON text before JSON.parse()
 * silently overwrites earlier occurrences. Supports flat and nested objects.
 */
export function findDuplicateJsonKeys(rawJson) {
  const duplicates = [];
  const stack = []; // { type: 'object'|'array', keys: Map<string, number>, expectingKey: boolean, currentKey: string|null }
  let i = 0;
  let line = 1;
  const n = rawJson.length;

  function skipWs() {
    while (i < n) {
      const ch = rawJson[i];
      if (ch === '\n') { line++; i++; }
      else if (ch === ' ' || ch === '\t' || ch === '\r') { i++; }
      else break;
    }
  }

  function readString() {
    const startLine = line;
    const startIdx = i;
    i++; // opening "
    while (i < n) {
      const ch = rawJson[i];
      if (ch === '\\') {
        if (i + 1 < n) {
          if (rawJson[i + 1] === '\n') line++;
          i += 2;
          continue;
        }
        break;
      }
      if (ch === '"') {
        i++;
        const rawToken = rawJson.slice(startIdx, i);
        let decoded;
        try {
          decoded = JSON.parse(rawToken);
        } catch {
          decoded = rawToken.slice(1, -1);
        }
        return { value: decoded, line: startLine };
      }
      if (ch === '\n') line++;
      i++;
    }
    return { value: rawJson.slice(startIdx + 1, i), line: startLine };
  }

  function currentObjectPrefix() {
    const parts = [];
    for (const frame of stack) {
      if (frame.type === 'object' && frame.currentKey !== null) {
        parts.push(frame.currentKey);
      }
    }
    return parts.join('.');
  }

  while (i < n) {
    skipWs();
    if (i >= n) break;
    const ch = rawJson[i];
    const top = stack[stack.length - 1];

    if (ch === '{') {
      stack.push({ type: 'object', keys: new Map(), expectingKey: true, currentKey: null });
      i++;
    } else if (ch === '[') {
      stack.push({ type: 'array', currentKey: null });
      i++;
    } else if (ch === '}' || ch === ']') {
      stack.pop();
      i++;
    } else if (ch === ',') {
      if (top && top.type === 'object') {
        top.expectingKey = true;
        top.currentKey = null;
      }
      i++;
    } else if (ch === ':') {
      if (top && top.type === 'object') top.expectingKey = false;
      i++;
    } else if (ch === '"') {
      const strTok = readString();
      skipWs();
      if (top && top.type === 'object' && top.expectingKey && rawJson[i] === ':') {
        const keyName = strTok.value;
        const prefix = currentObjectPrefix();
        const keyPath = prefix ? `${prefix}.${keyName}` : keyName;
        if (top.keys.has(keyName)) {
          duplicates.push({
            key: keyName,
            path: keyPath,
            firstLine: top.keys.get(keyName),
            duplicateLine: strTok.line,
          });
        } else {
          top.keys.set(keyName, strTok.line);
        }
        top.currentKey = keyName;
        top.expectingKey = false;
      }
    } else {
      i++;
    }
  }

  return duplicates;
}

/**
 * Extracts interpolation placeholders from a translation string.
 * Captures BOTH mustache-style `{{token}}` and single-brace `{token}` tokens
 * (the webapp's `t()` runtime in src/i18n/index.tsx uses `{token}`).
 * Also detects triple-braces (`{{{token}}}`), empty (`{{}}`, `{}`), spaced
 * single-brace (`{ token }`), and unbalanced/stray brace tokens.
 */
export function extractPlaceholders(value) {
  const doubleTokens = [];
  const singleTokens = [];
  const text = String(value);

  const hasTripleOrExcess = /\{\{\{|\}\}\}/.test(text);

  // Extract strictly double-brace {{token}} (not part of {{{...}}})
  const strippedDouble = text.replace(/(?<!\{)\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}(?!\})/g, (_m, tok) => {
    doubleTokens.push(`{{${tok}}}`);
    return ' ';
  });

  // Extract strictly single-brace {token} (no inner whitespace, not double-brace)
  const remainder = strippedDouble.replace(/(?<!\{)\{([a-zA-Z0-9_.-]+)\}(?!\})/g, (_m, tok) => {
    singleTokens.push(`{${tok}}`);
    return ' ';
  });

  doubleTokens.sort();
  singleTokens.sort();

  // Any leftover brace character indicates unbalanced, empty, spaced, or triple-brace syntax
  const hasMalformedDouble = hasTripleOrExcess || /[{}]/.test(remainder);

  return {
    all: [...doubleTokens, ...singleTokens].sort(),
    doubleTokens,
    singleTokens,
    hasMalformedDouble,
    hasMalformed: hasMalformedDouble,
  };
}

/**
 * Flattens nested JSON objects into dot-delimited leaf entries so nested
 * namespace locale files (e.g. locales/en/translation.json) are checked with
 * the same rigor as flat dictionaries.
 */
function flattenLocaleEntries(obj, prefix = '') {
  const entries = new Map();
  for (const [k, v] of Object.entries(obj)) {
    const fullKey = prefix ? `${prefix}.${k}` : k;
    if (v !== null && typeof v === 'object' && !Array.isArray(v)) {
      for (const [nk, nv] of flattenLocaleEntries(v, fullKey)) {
        entries.set(nk, nv);
      }
    } else {
      entries.set(fullKey, v);
    }
  }
  return entries;
}

const CLAUSE_SPLIT_RX = /(?:[.!?;:—–|\n]|,\s*(?:but|yet|however|pero|aunque|sino)\b)/gi;

const I18N_FORBIDDEN_RULES = [
  {
    id: 'i18n-no-investment-promise',
    rx: /\b(guaranteed\s+(?:returns?|profits?|yields?|roi)|passive\s+income|passive\s+yield|rentabilidad\s+pasiva|yield\s+pasivo|ingresos\s+pasivos|ganancias?\s+pasivas?|rendimientos?\s+pasivos?|rendimiento\s+garantizado|retornos?\s+garantizados?|financial\s+returns?|retornos?\s+financieros?|rendimientos?\s+financieros?|investment\s+opportunit\w*|oportunidad(?:es)?\s+de\s+inversi[oó]n|revenue[- ]shar(?:e|ing)|profit[- ]shar(?:e|ing)|reparto\s+de\s+(?:ingresos|beneficios)|roi\s+of\s+\d+(?:\.\d+)?%|\d+(?:\.\d+)?%\s*roi|high\s+roi|perpetual\s+buying\s+pressure|presi[oó]n\s+de\s+compra\s+infinita|dividends?|dividendos?)\b/gi,
    allowPrecededBy: /\b(zero|no|sin|never|nunca|not|without|prohibit\w*|forbid\w*|ban\w*|block\w*)\b[^.!?;:—–|\n]{0,45}$/i,
    msg: 'Forbidden investment / passive-return / dividend language in locale string',
  },
  {
    id: 'i18n-no-token-sale',
    rx: /\b(official\s+\$?gch\s+presale|preventa\s+oficial|contribute\s+in\s+the\s+presale|contribuir\s+en\s+la\s+preventa|presale\s+allocation|descuento\s+de\s+preventa|presale\s+smart\s+contract|smart\s+contract\s+de\s+preventa|token[- ]sale|token\s+presale|venta\s+de\s+tokens|ico\s+launch|ido\s+launch|presale\s+(?:is\s+)?(?:open|live|now)|join\s+(?:the\s+)?presale|preventa\s+(?:abierta|en\s+vivo)|[uú]nete\s+a\s+la\s+preventa|public\s+token\s+sale|seed\s+sale|private\s+sale|buy\s+\$?gch\s+now|compra(?:r)?\s+\$?gch\s+ahora)\b/gi,
    allowPrecededBy: /\b(zero|no|sin|never|nunca|not|without|prohibit\w*|forbid\w*|ban\w*|block\w*)\b[^.!?;:—–|\n]{0,45}$/i,
    msg: 'Forbidden token-sale / presale language in locale string',
  },
  {
    id: 'i18n-no-apy-guarantee',
    rx: /\b(?:(?:generating|generando|earn(?:ing)?|gana(?:ndo)?|up\s+to|hasta|fixed|fijo|guaranteed|garantizado|get|obt[eé]n)\s+\d+(?:\.\d+)?%\s*(?:apy|apr)|\d+(?:\.\d+)?%\s*(?:apy|apr)\s*(?:guaranteed|garantizado|fixed|fijo)|(?:apy|apr)\s+(?:of|del?)\s+\d+(?:\.\d+)?%)\b/gi,
    allowPrecededBy: /\b(zero|no|sin|simulated|simulada|demo|devnet)\b[^.!?;:—–|\n]{0,40}$/i,
    msg: 'Forbidden live APY/APR return claim in locale string',
  },
  {
    id: 'i18n-no-mainnet-sol',
    rx: /\b(mainnet(?:-beta)?|solana\s+mainnet|live\s+on\s+mainnet|mainnet\s+launch|lanzamiento\s+en\s+mainnet|real[- ]sol\b|sol\s+reales?\b|dinero\s+real|fondos\s+reales|real[- ]funds|real[- ]money|real[- ]capital|capital\s+real|real[- ]rewards|recompensas\s+reales)\b/gi,
    allowPrecededBy: /\b(zero|no|sin|never|nunca|not|without|not\s+using|no\s+se\s+(?:usa|utiliza|requiere)|not\s+required)\b[^.!?;:—–|\n]{0,45}$/i,
    msg: 'Forbidden mainnet / real-SOL / real-funds claim in locale string',
  },
];

/**
 * Scans every occurrence of every policy rule inside a locale value after
 * normalizing inline HTML tags, preventing first-match disclaimer masking and
 * cross-clause negation leakage.
 */
export function scanLocaleValueForPolicyViolations(val) {
  const hits = [];
  const normalized = String(val)
    .replace(/<[^>]+>/g, ' ')
    .replace(/\s+/g, ' ');

  for (const rule of I18N_FORBIDDEN_RULES) {
    const rx = new RegExp(rule.rx.source, 'gi');
    for (const m of normalized.matchAll(rx)) {
      const windowBefore = normalized.slice(Math.max(0, m.index - 65), m.index);
      const clauses = windowBefore.split(CLAUSE_SPLIT_RX);
      const sameClauseBefore = clauses[clauses.length - 1] ?? '';
      if (rule.allowPrecededBy && rule.allowPrecededBy.test(sameClauseBefore)) {
        continue;
      }
      hits.push({ ruleId: rule.id, msg: rule.msg, match: m[0] });
    }
  }
  return hits;
}

function checkLocalePair({ baseLabel, baseFile, targetLabel, targetFile, rootDir, findings, metrics }) {
  const relBase = path.relative(rootDir, baseFile);
  const relTarget = path.relative(rootDir, targetFile);

  const readAndParse = (absFile, relFile, recordFindings = true) => {
    const raw = fs.readFileSync(absFile, 'utf8');
    if (recordFindings) {
      const dups = findDuplicateJsonKeys(raw);
      for (const d of dups) {
        findings.push(
          makeFinding(
            'i18n',
            'i18n-duplicate-key',
            'block',
            relFile,
            `Duplicate JSON key "${d.key}" (first at line ${d.firstLine}, repeated at line ${d.duplicateLine})`,
            d.duplicateLine,
          ),
        );
      }
    }
    try {
      const parsed = JSON.parse(raw);
      if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
        if (recordFindings) {
          findings.push(makeFinding('i18n', 'i18n-invalid-root', 'block', relFile, 'Locale JSON must be a plain object'));
        }
        return null;
      }
      return parsed;
    } catch (err) {
      if (recordFindings) {
        findings.push(
          makeFinding('i18n', 'i18n-invalid-json', 'block', relFile, `Invalid JSON: ${err.message}`),
        );
      }
      return null;
    }
  };

  const isBaseSelfCheck = targetFile === baseFile;
  const baseObj = readAndParse(baseFile, relBase, isBaseSelfCheck);
  const targetObj = isBaseSelfCheck ? baseObj : readAndParse(targetFile, relTarget, true);
  if (!baseObj || !targetObj) return;

  const baseEntries = flattenLocaleEntries(baseObj);
  const targetEntries = flattenLocaleEntries(targetObj);

  // Check values + policy language on target (and on base when baseFile === targetFile)
  for (const [key, val] of targetEntries) {
    metrics.keysChecked += 1;
    if (typeof val !== 'string') {
      findings.push(
        makeFinding('i18n', 'i18n-non-string', 'block', relTarget, `Key "${key}" is ${typeof val}, expected non-empty string`),
      );
      continue;
    }
    if (val.trim().length === 0) {
      findings.push(
        makeFinding('i18n', 'i18n-empty-value', 'block', relTarget, `Key "${key}" has an empty or whitespace-only value`),
      );
      continue;
    }
    const ph = extractPlaceholders(val);
    if (ph.hasMalformedDouble) {
      findings.push(
        makeFinding('i18n', 'i18n-malformed-placeholder', 'block', relTarget, `Key "${key}" contains malformed brace placeholder syntax`),
      );
    }
    for (const hit of scanLocaleValueForPolicyViolations(val)) {
      findings.push(
        makeFinding('i18n', hit.ruleId, 'block', relTarget, `${hit.msg} at key "${key}": "${hit.match}"`),
      );
    }
  }

  if (targetFile === baseFile) return;

  // Missing keys (in base, missing from target)
  for (const [key, baseVal] of baseEntries) {
    if (!targetEntries.has(key)) {
      findings.push(
        makeFinding(
          'i18n',
          'i18n-missing-key',
          'block',
          relTarget,
          `Missing key "${key}" (present in base locale ${baseLabel})`,
        ),
      );
      continue;
    }
    const targetVal = targetEntries.get(key);
    if (typeof baseVal === 'string' && typeof targetVal === 'string') {
      const basePh = extractPlaceholders(baseVal);
      const targetPh = extractPlaceholders(targetVal);
      if (basePh.all.length > 0 || targetPh.all.length > 0) {
        metrics.placeholderKeysChecked += 1;
      }
      if (JSON.stringify(basePh.all) !== JSON.stringify(targetPh.all)) {
        findings.push(
          makeFinding(
            'i18n',
            'i18n-placeholder-mismatch',
            'block',
            relTarget,
            `Placeholder mismatch for key "${key}": ${baseLabel}=${JSON.stringify(basePh.all)} vs ${targetLabel}=${JSON.stringify(targetPh.all)}`,
          ),
        );
      }
    }
  }

  // Extra/orphan keys (in target, missing from base)
  for (const key of targetEntries.keys()) {
    if (!baseEntries.has(key)) {
      findings.push(
        makeFinding(
          'i18n',
          'i18n-extra-key',
          'block',
          relTarget,
          `Extra key "${key}" not present in base locale ${baseLabel}`,
        ),
      );
    }
  }
}

export function auditI18n({ rootDir, localesDir, baseLocale = 'en' }) {
  const findings = [];
  const metrics = {
    baseLocale,
    localeFilesAudited: 0,
    namespacePairsAudited: 0,
    keysChecked: 0,
    placeholderKeysChecked: 0,
  };

  if (!fs.existsSync(localesDir) || !fs.statSync(localesDir).isDirectory()) {
    findings.push(
      makeFinding('i18n', 'i18n-missing-dir', 'block', path.relative(rootDir, localesDir), 'Locales directory not found'),
    );
    return { findings, metrics };
  }

  const baseFileName = baseLocale.endsWith('.json') ? baseLocale : `${baseLocale}.json`;
  const baseCode = baseFileName.replace(/\.json$/i, '');
  const baseFile = path.join(localesDir, baseFileName);

  if (!fs.existsSync(baseFile)) {
    findings.push(
      makeFinding('i18n', 'i18n-missing-base', 'block', path.relative(rootDir, baseFile), `Canonical base locale "${baseFileName}" not found`),
    );
    return { findings, metrics };
  }

  const entries = fs.readdirSync(localesDir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name));
  const topJsonFiles = entries
    .filter((e) => e.isFile() && e.name.endsWith('.json') && !isSecretPath(path.join(localesDir, e.name)))
    .map((e) => path.join(localesDir, e.name));

  // Audit base locale itself first (empty values, duplicate keys, forbidden strings)
  metrics.localeFilesAudited += 1;
  checkLocalePair({
    baseLabel: baseCode,
    baseFile,
    targetLabel: baseCode,
    targetFile: baseFile,
    rootDir,
    findings,
    metrics,
  });

  // Audit every sibling top-level locale file against base
  for (const file of topJsonFiles) {
    if (path.resolve(file) === path.resolve(baseFile)) continue;
    metrics.localeFilesAudited += 1;
    const label = path.basename(file, '.json');
    checkLocalePair({
      baseLabel: baseCode,
      baseFile,
      targetLabel: label,
      targetFile: file,
      rootDir,
      findings,
      metrics,
    });
  }

  // Audit nested locale directories (e.g., locales/en/translation.json vs locales/es/translation.json)
  const baseNsDir = path.join(localesDir, baseCode);
  if (fs.existsSync(baseNsDir) && fs.statSync(baseNsDir).isDirectory()) {
    const baseNsFiles = fs
      .readdirSync(baseNsDir)
      .filter((f) => f.endsWith('.json'))
      .sort();
    const siblingDirs = entries
      .filter((e) => e.isDirectory() && e.name !== baseCode && !IGNORED_DIRS.has(e.name))
      .map((e) => e.name);

    for (const nsFile of baseNsFiles) {
      const absBaseNs = path.join(baseNsDir, nsFile);
      metrics.localeFilesAudited += 1;
      checkLocalePair({
        baseLabel: `${baseCode}/${nsFile}`,
        baseFile: absBaseNs,
        targetLabel: `${baseCode}/${nsFile}`,
        targetFile: absBaseNs,
        rootDir,
        findings,
        metrics,
      });

      for (const langDir of siblingDirs) {
        const absTargetNs = path.join(localesDir, langDir, nsFile);
        metrics.namespacePairsAudited += 1;
        if (!fs.existsSync(absTargetNs)) {
          findings.push(
            makeFinding(
              'i18n',
              'i18n-missing-namespace-file',
              'block',
              path.relative(rootDir, absTargetNs),
              `Missing namespace locale file "${langDir}/${nsFile}" (present in "${baseCode}/${nsFile}")`,
            ),
          );
          continue;
        }
        metrics.localeFilesAudited += 1;
        checkLocalePair({
          baseLabel: `${baseCode}/${nsFile}`,
          baseFile: absBaseNs,
          targetLabel: `${langDir}/${nsFile}`,
          targetFile: absTargetNs,
          rootDir,
          findings,
          metrics,
        });
      }
    }
  }

  // Verify TranslationKeys interface parity if src/i18n/translations.ts exists
  const translationsTsPath = path.join(path.dirname(localesDir), 'translations.ts');
  if (fs.existsSync(translationsTsPath) && !isSecretPath(translationsTsPath)) {
    try {
      const baseObj = JSON.parse(fs.readFileSync(baseFile, 'utf8'));
      const tsSrc = fs.readFileSync(translationsTsPath, 'utf8');
      const typeKeys = new Set(
        [...tsSrc.matchAll(/^\s{2}([a-z0-9_]+):\s*string;/gm)].map((m) => m[1]),
      );
      if (typeKeys.size > 0) {
        const relTs = path.relative(rootDir, translationsTsPath);
        for (const k of Object.keys(baseObj)) {
          if (!typeKeys.has(k)) {
            findings.push(
              makeFinding('i18n', 'i18n-type-missing-key', 'block', relTs, `Key "${k}" in ${baseFileName} missing from TranslationKeys`),
            );
          }
        }
        for (const k of typeKeys) {
          if (!(k in baseObj)) {
            findings.push(
              makeFinding('i18n', 'i18n-type-extra-key', 'block', relTs, `TranslationKeys "${k}" missing from ${baseFileName}`),
            );
          }
        }
      }
    } catch {
      // Base JSON parse error already recorded above
    }
  }

  return { findings, metrics };
}

// ============================================================================
// 2. Built Route-Shell A11y & Offline E2E Audit
// ============================================================================

/**
 * Parses HTML opening tags (skipping comments and <script>/<style> bodies)
 * and extracts tag name + attribute map accurately so inline JS strings inside
 * event handlers (e.g. onerror="this.src='...'") are never confused for HTML
 * attributes.
 */
export function parseHtmlOpeningTags(html) {
  const tags = [];
  let i = 0;
  const n = html.length;

  while (i < n) {
    const lt = html.indexOf('<', i);
    if (lt === -1) break;

    // HTML comment
    if (html.startsWith('<!--', lt)) {
      const endComment = html.indexOf('-->', lt + 4);
      i = endComment === -1 ? n : endComment + 3;
      continue;
    }
    // DOCTYPE or processing instruction
    if (html[lt + 1] === '!' || html[lt + 1] === '?') {
      const gt = html.indexOf('>', lt + 2);
      i = gt === -1 ? n : gt + 1;
      continue;
    }
    // Closing tag
    if (html[lt + 1] === '/') {
      const gt = html.indexOf('>', lt + 2);
      i = gt === -1 ? n : gt + 1;
      continue;
    }

    const nameMatch = /^([a-zA-Z][a-zA-Z0-9:-]*)/.exec(html.slice(lt + 1));
    if (!nameMatch) {
      i = lt + 1;
      continue;
    }
    const tagName = nameMatch[1].toLowerCase();
    let j = lt + 1 + tagName.length;
    if (j < n && !/[\s/>]/.test(html[j])) {
      i = lt + 1;
      continue;
    }

    const attrs = new Map();
    while (j < n) {
      while (j < n && /\s/.test(html[j])) j++;
      if (j >= n) break;
      if (html[j] === '>') { j++; break; }
      if (html[j] === '/' && html[j + 1] === '>') { j += 2; break; }

      const attrMatch = /^([a-zA-Z_:][a-zA-Z0-9_.:-]*)/.exec(html.slice(j));
      if (!attrMatch) { j++; continue; }
      const attrName = attrMatch[1].toLowerCase();
      j += attrMatch[1].length;
      while (j < n && /\s/.test(html[j])) j++;

      let attrVal = '';
      if (html[j] === '=') {
        j++;
        while (j < n && /\s/.test(html[j])) j++;
        if (html[j] === '"' || html[j] === "'") {
          const quote = html[j++];
          const startVal = j;
          while (j < n && html[j] !== quote) j++;
          attrVal = html.slice(startVal, j);
          if (html[j] === quote) j++;
        } else {
          const startVal = j;
          while (j < n && !/[\s>]/.test(html[j]) && !(html[j] === '/' && html[j + 1] === '>')) j++;
          attrVal = html.slice(startVal, j);
        }
      }
      attrs.set(attrName, attrVal);
    }

    tags.push({ tagName, attrs, start: lt, end: j, line: lineNumberAt(html, lt) });

    // Skip raw text content of <script> and <style> elements
    if (tagName === 'script' || tagName === 'style') {
      const closeRx = new RegExp(`<\\/${tagName}\\s*>`, 'i');
      const rest = html.slice(j);
      const m = closeRx.exec(rest);
      i = m ? j + m.index + m[0].length : n;
    } else {
      i = j;
    }
  }

  return tags;
}

const ASSET_EXTENSIONS = new Set([
  '.js', '.mjs', '.cjs', '.css', '.map',
  '.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg', '.ico', '.avif',
  '.woff', '.woff2', '.ttf', '.otf', '.eot',
  '.json', '.xml', '.txt', '.webmanifest',
  '.mp4', '.webm', '.mp3', '.wav', '.ogg', '.wasm', '.pdf',
]);

function isExternalOrSpecialUrl(url) {
  const trimmed = url.trim();
  if (!trimmed || trimmed.startsWith('#')) return true;
  return /^(?:https?:|\/\/|mailto:|tel:|data:|javascript:|blob:)/i.test(trimmed);
}

function collectLocalAssetRefs(tags) {
  const refs = []; // { url, tagName, attr, line }

  const pushUrl = (rawUrl, tagName, attr, line) => {
    const clean = rawUrl.trim().split(/[?#]/)[0];
    if (!clean || isExternalOrSpecialUrl(clean)) return;
    const ext = path.extname(clean).toLowerCase();
    const isAssetPath = clean.startsWith('/assets/') || clean.startsWith('assets/') || ASSET_EXTENSIONS.has(ext);
    if (!isAssetPath) return;
    refs.push({ url: clean, tagName, attr, line });
  };

  for (const t of tags) {
    if (t.tagName === 'script' && t.attrs.has('src')) {
      pushUrl(t.attrs.get('src'), t.tagName, 'src', t.line);
    }
    if (t.tagName === 'link') {
      if (t.attrs.has('href')) pushUrl(t.attrs.get('href'), t.tagName, 'href', t.line);
      if (t.attrs.has('imagesrcset')) {
        for (const candidate of t.attrs.get('imagesrcset').split(',')) {
          const u = candidate.trim().split(/\s+/)[0];
          if (u) pushUrl(u, t.tagName, 'imagesrcset', t.line);
        }
      }
    }
    if ((t.tagName === 'img' || t.tagName === 'source' || t.tagName === 'audio') && t.attrs.has('src')) {
      pushUrl(t.attrs.get('src'), t.tagName, 'src', t.line);
    }
    if ((t.tagName === 'img' || t.tagName === 'source') && t.attrs.has('srcset')) {
      for (const candidate of t.attrs.get('srcset').split(',')) {
        const u = candidate.trim().split(/\s+/)[0];
        if (u) pushUrl(u, t.tagName, 'srcset', t.line);
      }
    }
    if (t.tagName === 'video') {
      if (t.attrs.has('src')) pushUrl(t.attrs.get('src'), t.tagName, 'src', t.line);
      if (t.attrs.has('poster')) pushUrl(t.attrs.get('poster'), t.tagName, 'poster', t.line);
    }
  }

  return refs;
}

export function auditBuiltRouteShells({ rootDir, distDir, routeMetaPath }) {
  const findings = [];
  const metrics = {
    expectedRouteShells: 0,
    htmlFilesAudited: 0,
    spaRouteShellsAudited: 0,
    standaloneHtmlAudited: 0,
    localAssetRefsChecked: 0,
  };

  if (!fs.existsSync(distDir) || !fs.statSync(distDir).isDirectory()) {
    findings.push(
      makeFinding(
        'route-shells',
        'dist-missing',
        'block',
        path.relative(rootDir, distDir),
        'Built dist/ directory not found — run `npm run build` first',
      ),
    );
    return { findings, metrics };
  }

  // Discover expected SPA route shells from src/seo/routeMeta.json (if available)
  const expectedShellFiles = new Set(['index.html']);
  if (routeMetaPath && fs.existsSync(routeMetaPath)) {
    try {
      const routeMeta = JSON.parse(fs.readFileSync(routeMetaPath, 'utf8'));
      if (Array.isArray(routeMeta.routes)) {
        for (const r of routeMeta.routes) {
          if (typeof r?.path !== 'string') continue;
          const fileName = r.path === '/' ? 'index.html' : `${r.path.replace(/^\/+/, '')}.html`;
          expectedShellFiles.add(fileName);
        }
      }
    } catch (err) {
      findings.push(
        makeFinding(
          'route-shells',
          'route-meta-invalid-json',
          'block',
          path.relative(rootDir, routeMetaPath),
          `Invalid routeMeta.json: ${err.message}`,
        ),
      );
    }
  }
  metrics.expectedRouteShells = expectedShellFiles.size;

  for (const shellName of expectedShellFiles) {
    const absShell = path.join(distDir, shellName);
    if (!fs.existsSync(absShell)) {
      findings.push(
        makeFinding(
          'route-shells',
          'route-shell-missing',
          'block',
          path.relative(rootDir, absShell),
          `Expected built route shell "${shellName}" is missing from dist/`,
        ),
      );
    }
  }

  const distHtmlFiles = fs
    .readdirSync(distDir, { withFileTypes: true })
    .filter((e) => e.isFile() && e.name.endsWith('.html'))
    .map((e) => e.name)
    .sort();

  if (distHtmlFiles.length === 0) {
    findings.push(
      makeFinding('route-shells', 'dist-no-html', 'block', path.relative(rootDir, distDir), 'No HTML files found in dist/'),
    );
    return { findings, metrics };
  }

  const resolvedDist = path.resolve(distDir);

  for (const fileName of distHtmlFiles) {
    const absHtml = path.join(distDir, fileName);
    const relHtml = path.relative(rootDir, absHtml);
    const html = fs.readFileSync(absHtml, 'utf8');
    const tags = parseHtmlOpeningTags(html);
    const isStandalone = STANDALONE_HTML_FILES.has(fileName) && !expectedShellFiles.has(fileName);

    metrics.htmlFilesAudited += 1;
    if (isStandalone) metrics.standaloneHtmlAudited += 1;
    else metrics.spaRouteShellsAudited += 1;

    // 1. Valid <html lang="...">
    const htmlTag = tags.find((t) => t.tagName === 'html');
    const langVal = htmlTag?.attrs.get('lang')?.trim() ?? '';
    if (!htmlTag || !langVal || !/^[a-z]{2,3}(?:-[a-zA-Z0-9]{2,8})*$/i.test(langVal)) {
      findings.push(
        makeFinding(
          'route-shells',
          'html-invalid-lang',
          'block',
          relHtml,
          `Missing or invalid <html lang> attribute (got "${langVal}")`,
          htmlTag?.line ?? 1,
        ),
      );
    }

    // 2. Non-empty <title> (ignore HTML comments so commented-out <title> cannot false-green)
    const htmlNoComments = html.replace(/<!--[\s\S]*?-->/g, (m) => m.replace(/[^\n]/g, ' '));
    const titleMatch = /<title\b[^>]*>([\s\S]*?)<\/title>/i.exec(htmlNoComments);
    if (!titleMatch || titleMatch[1].trim().length === 0) {
      findings.push(
        makeFinding('route-shells', 'html-missing-title', 'block', relHtml, 'Missing or empty <title> element'),
      );
    }

    // 3. Non-empty <meta name="description" content="...">
    const descMeta = tags.find(
      (t) => t.tagName === 'meta' && (t.attrs.get('name') || '').toLowerCase() === 'description',
    );
    if (!descMeta || !(descMeta.attrs.get('content') || '').trim()) {
      findings.push(
        makeFinding('route-shells', 'html-missing-description', 'block', relHtml, 'Missing or empty <meta name="description">'),
      );
    }

    // 4. Viewport meta
    const viewportMeta = tags.find(
      (t) => t.tagName === 'meta' && (t.attrs.get('name') || '').toLowerCase() === 'viewport',
    );
    const vpContent = viewportMeta?.attrs.get('content') || '';
    if (!viewportMeta || !/width\s*=\s*device-width/i.test(vpContent)) {
      findings.push(
        makeFinding(
          'route-shells',
          'html-missing-viewport',
          'block',
          relHtml,
          'Missing <meta name="viewport"> containing width=device-width',
        ),
      );
    }

    // 5. Root mount element (#root) on SPA route shells & empty-ID guard
    const idCounts = new Map();
    for (const t of tags) {
      if (t.attrs.has('id')) {
        const idVal = t.attrs.get('id').trim();
        if (!idVal) {
          findings.push(
            makeFinding(
              'route-shells',
              'html-empty-id',
              'block',
              relHtml,
              `Empty HTML id attribute on <${t.tagName}>`,
              t.line,
            ),
          );
        } else {
          const prev = idCounts.get(idVal) || [];
          prev.push(t.line);
          idCounts.set(idVal, prev);
        }
      }
    }

    if (!isStandalone && !idCounts.has('root')) {
      findings.push(
        makeFinding('route-shells', 'html-missing-root', 'block', relHtml, 'Missing root mount element (id="root") in SPA route shell'),
      );
    }

    // 6. Zero duplicate IDs
    for (const [idVal, lines] of idCounts) {
      if (lines.length > 1) {
        findings.push(
          makeFinding(
            'route-shells',
            'html-duplicate-id',
            'block',
            relHtml,
            `Duplicate HTML id="${idVal}" appears ${lines.length} times (lines: ${lines.join(', ')})`,
            lines[1],
          ),
        );
      }
    }

    // 7. Zero broken local asset references in dist/ & built dist/assets/
    const assetRefs = collectLocalAssetRefs(tags);
    let builtAssetBundleCount = 0;

    for (const ref of assetRefs) {
      metrics.localAssetRefsChecked += 1;
      const relAsset = ref.url.replace(/^\/+/, '');
      const resolvedTarget = path.resolve(resolvedDist, relAsset);
      // Path traversal guard
      if (resolvedTarget !== resolvedDist && !resolvedTarget.startsWith(resolvedDist + path.sep)) {
        findings.push(
          makeFinding(
            'route-shells',
            'html-asset-traversal',
            'block',
            relHtml,
            `Local asset reference escapes dist/: "${ref.url}"`,
            ref.line,
          ),
        );
        continue;
      }
      if (!fs.existsSync(resolvedTarget)) {
        findings.push(
          makeFinding(
            'route-shells',
            'html-broken-asset',
            'block',
            relHtml,
            `Broken local asset reference <${ref.tagName} ${ref.attr}="${ref.url}"> (missing in dist/)`,
            ref.line,
          ),
        );
      } else if (ref.url.startsWith('/assets/') && /\.(?:js|mjs|css)$/i.test(ref.url)) {
        builtAssetBundleCount += 1;
      }
    }

    if (!isStandalone && builtAssetBundleCount === 0) {
      findings.push(
        makeFinding(
          'route-shells',
          'html-missing-built-bundle',
          'block',
          relHtml,
          'SPA route shell does not reference any built JS/CSS bundle under /assets/',
        ),
      );
    }

    // 8. Zero unresolved template placeholders
    // Mask inline <script> bodies preserving newlines so valid JS isn't flagged and line numbers stay exact.
    const htmlNoScriptBodies = html.replace(
      /(<script\b[^>]*>)([\s\S]*?)(<\/script>)/gi,
      (_m, open, body, close) => `${open}${body.replace(/[^\n]/g, ' ')}${close}`,
    );
    const placeholderPatterns = [
      { id: 'mustache', rx: /\{\{\s*[a-zA-Z0-9_.-]+\s*\}\}/g },
      { id: 'vite-env', rx: /%(?:VITE_[A-Z0-9_]+|BASE_URL|MODE)%/g },
      { id: 'vite-define', rx: /__(?:VITE|BUILD|APP)_[A-Z0-9_]+__/g },
    ];
    for (const pat of placeholderPatterns) {
      for (const m of htmlNoScriptBodies.matchAll(pat.rx)) {
        findings.push(
          makeFinding(
            'route-shells',
            'html-unresolved-placeholder',
            'block',
            relHtml,
            `Unresolved template placeholder "${m[0]}" in built HTML`,
            lineNumberAt(htmlNoScriptBodies, m.index),
          ),
        );
      }
    }
  }

  return { findings, metrics };
}

// ============================================================================
// 3. Component Source A11y & Devnet Static Checks
// ============================================================================

/**
 * Balanced JSX opening-tag parser starting at an index pointing to `<`.
 * Properly handles quoted strings, template literals, and nested `{...}`
 * expressions containing `=>`, comparisons (`a > b`), or nested JSX.
 */
export function parseJsxOpeningTag(src, startIdx) {
  let i = startIdx + 1;
  const nameMatch = /^([A-Za-z][A-Za-z0-9_.-]*)/.exec(src.slice(i));
  if (!nameMatch) return null;
  const tagName = nameMatch[1];
  i += tagName.length;
  if (i < src.length && !/[\s/>]/.test(src[i])) return null;

  let braceDepth = 0;
  let inQuote = null;
  while (i < src.length) {
    const ch = src[i];
    if (inQuote) {
      if (ch === '\\' && i + 1 < src.length) {
        i += 2;
        continue;
      }
      if (ch === inQuote) {
        inQuote = null;
      }
      i++;
      continue;
    }
    if (ch === '"' || ch === "'" || ch === '`') {
      inQuote = ch;
      i++;
      continue;
    }
    // Line comment inside JSX expression
    if (braceDepth > 0 && ch === '/' && src[i + 1] === '/') {
      const nl = src.indexOf('\n', i + 2);
      i = nl === -1 ? src.length : nl + 1;
      continue;
    }
    // Block comment inside JSX expression
    if (braceDepth > 0 && ch === '/' && src[i + 1] === '*') {
      const endC = src.indexOf('*/', i + 2);
      i = endC === -1 ? src.length : endC + 2;
      continue;
    }
    if (ch === '{') {
      braceDepth++;
      i++;
      continue;
    }
    if (ch === '}') {
      if (braceDepth > 0) braceDepth--;
      i++;
      continue;
    }
    if (braceDepth === 0) {
      if (ch === '/' && src[i + 1] === '>') {
        i += 2;
        return {
          tagName,
          start: startIdx,
          end: i,
          attrs: src.slice(startIdx + 1 + tagName.length, i - 2),
          selfClosing: true,
        };
      }
      if (ch === '>') {
        i += 1;
        return {
          tagName,
          start: startIdx,
          end: i,
          attrs: src.slice(startIdx + 1 + tagName.length, i - 1),
          selfClosing: false,
        };
      }
    }
    i++;
  }
  return null;
}

/**
 * Strips JS/TS comments from TSX source while preserving exact string length
 * and newlines so line numbers remain 100% accurate.
 */
function maskJsCommentsPreservingLines(src) {
  let out = '';
  let i = 0;
  const n = src.length;
  let inQuote = null;
  while (i < n) {
    const ch = src[i];
    if (inQuote) {
      if (ch === '\\' && i + 1 < n) {
        out += ch + src[i + 1];
        i += 2;
        continue;
      }
      if (ch === inQuote) inQuote = null;
      out += ch;
      i++;
      continue;
    }
    if (ch === '"' || ch === "'" || ch === '`') {
      inQuote = ch;
      out += ch;
      i++;
      continue;
    }
    if (ch === '/' && src[i + 1] === '/') {
      while (i < n && src[i] !== '\n') {
        out += ' ';
        i++;
      }
      continue;
    }
    if (ch === '/' && src[i + 1] === '*') {
      out += '  ';
      i += 2;
      while (i < n && !(src[i] === '*' && src[i + 1] === '/')) {
        out += src[i] === '\n' ? '\n' : ' ';
        i++;
      }
      if (i + 1 < n) {
        out += '  ';
        i += 2;
      }
      continue;
    }
    out += ch;
    i++;
  }
  return out;
}

function findJsxTags(src, targetTag) {
  const masked = maskJsCommentsPreservingLines(src);
  const results = [];
  const needle = `<${targetTag}`;
  let pos = 0;
  while ((pos = masked.indexOf(needle, pos)) !== -1) {
    // Reject TypeScript generic calls like `foo<img` (preceded by identifier char)
    if (pos > 0 && /[A-Za-z0-9_$]/.test(masked[pos - 1])) {
      pos += needle.length;
      continue;
    }
    const after = masked[pos + needle.length];
    if (after && !/[\s/>]/.test(after)) {
      pos += needle.length;
      continue;
    }
    const tag = parseJsxOpeningTag(masked, pos);
    if (tag && tag.tagName === targetTag) {
      results.push({ ...tag, line: lineNumberAt(src, tag.start) });
      pos = tag.end;
    } else {
      pos += needle.length;
    }
  }
  return results;
}

function findJsxElementBody(src, openTag) {
  if (openTag.selfClosing) return '';
  const closeNeedle = `</${openTag.tagName}>`;
  let depth = 1;
  let i = openTag.end;
  while (i < src.length && depth > 0) {
    const nextOpen = src.indexOf(`<${openTag.tagName}`, i);
    const nextClose = src.indexOf(closeNeedle, i);
    if (nextClose === -1) return null;
    if (nextOpen !== -1 && nextOpen < nextClose) {
      const after = src[nextOpen + openTag.tagName.length + 1];
      if (!after || /[\s/>]/.test(after)) {
        const sub = parseJsxOpeningTag(src, nextOpen);
        if (sub && !sub.selfClosing) depth++;
        i = sub ? sub.end : nextOpen + 1;
        continue;
      }
      i = nextOpen + 1;
      continue;
    }
    depth--;
    if (depth === 0) return src.slice(openTag.end, nextClose);
    i = nextClose + closeNeedle.length;
  }
  return null;
}

function isMeaningfulVisibleText(str) {
  // Multi-letter word (e.g. "OK", "EN", "MAX", "SOL", "$GCH") or percentage ("25%", "50%")
  // Rejects pure symbols/emojis ("✕", "×", "💬", "⚙️") and single-letter glyphs ("A-", "A+", "X")
  return /[A-Za-z\u00C0-\u024F]{2,}|\d+%/.test(str);
}

function isIconOnlyButtonBody(body) {
  if (body === null) return false;
  const cleaned = body
    .replace(/\{\/\*[\s\S]*?\*\/\}/g, '')
    .replace(/<svg\b[\s\S]*?<\/svg>/gi, '')
    .replace(/<[^>]+>/g, ' ')
    .trim();

  if (cleaned.length === 0) return true;

  const staticText = cleaned.replace(/\{[^}]*\}/g, ' ').trim();
  if (isMeaningfulVisibleText(staticText)) return false;

  const exprMatches = [...cleaned.matchAll(/\{([^}]+)\}/g)].map((m) => m[1].trim());
  if (exprMatches.length === 0) {
    // Pure static text without meaningful words (e.g., "✕", "×", "💬", "A-", "A+")
    return true;
  }

  // If every JSX expression contains only symbol/emoji string literals (e.g. {open ? '✕' : '⚙️'})
  // and no function calls or identifiers rendering dynamic text, flag it as icon-only.
  const allSymbolExpressions = exprMatches.every((expr) => {
    const lits = [...expr.matchAll(/['"]([^'"]*)['"]/g)].map((m) => m[1]);
    if (lits.length === 0) return false;
    // Reject if expression invokes a function like t('...')
    if (/\b[a-zA-Z_$][a-zA-Z0-9_$]*\s*\(/.test(expr)) return false;
    return lits.every((lit) => !isMeaningfulVisibleText(lit));
  });

  return allSymbolExpressions;
}

const DEVNET_MAINNET_LEAK_RULES = [
  {
    id: 'devnet-mainnet-solana-rpc',
    rx: /(?:https?|wss?):\/\/[^'"`\s]*(?:mainnet(?:-beta)?\.solana\.com|api\.solana\.com|api\.metaplex\.solana\.com)/i,
    msg: 'Hardcoded Solana mainnet RPC/WS URL in webapp source',
  },
  {
    id: 'devnet-mainnet-custom-provider',
    rx: /(?:https?|wss?):\/\/[^'"`\s]*(?:mainnet\.helius-rpc\.com|rpc\.helius\.xyz|solana-mainnet\.quiknode\.pro|solana-mainnet\.g\.alchemy\.com|solana\.g\.alchemy\.com|rpc\.ankr\.com\/solana(?![_-]?devnet)\b|rpc\.shyft\.to|solana-api\.projectserum\.com|solana-rpc\.publicnode\.com|solana\.public-rpc\.com|solana\.llamarpc\.com|ssc-dao\.genesysgo\.net|solana\.drpc\.org)/i,
    msg: 'Hardcoded third-party Solana mainnet RPC/WS provider URL in webapp source',
  },
  {
    id: 'devnet-mainnet-jito-engine',
    rx: /(?:https?|wss?):\/\/(?:(?:mainnet|ny|frankfurt|amsterdam|tokyo|slc|london|dublin|singapore)(?:\.mainnet)?\.)?block-engine\.jito\.wtf/i,
    msg: 'Hardcoded Jito mainnet Block Engine URL in webapp source',
  },
  {
    id: 'devnet-cluster-api-mainnet',
    rx: /clusterApiUrl\(\s*['"`]mainnet-beta['"`]\s*\)/i,
    msg: 'Direct clusterApiUrl("mainnet-beta") call in webapp source',
  },
  {
    id: 'devnet-wallet-adapter-mainnet',
    rx: /WalletAdapterNetwork\.Mainnet\b/,
    msg: 'Direct WalletAdapterNetwork.Mainnet usage in webapp source',
  },
  {
    id: 'devnet-mainnet-explorer-cluster',
    rx: /(?:\?\s*['"`]devnet['"`]\s*:\s*['"`]mainnet(?:-beta)?['"`]|\?cluster=mainnet(?:-beta)?\b)/i,
    msg: 'Mainnet Solana Explorer cluster link or fallback in webapp source',
  },
  {
    id: 'devnet-mainnet-deploy-cmd',
    rx: /anchor\s+deploy\s+--provider\.cluster\s+mainnet(?:-beta)?|solana\s+program\s+deploy[^\n]*mainnet(?:-beta)?/i,
    msg: 'Mainnet Anchor/Solana program deploy command in webapp source',
  },
];

export function auditSourceA11yAndDevnet({ rootDir, srcDir }) {
  const findings = [];
  const metrics = {
    tsxFilesScanned: 0,
    tsFilesScanned: 0,
    cssFilesScanned: 0,
    imgTagsChecked: 0,
    buttonTagsChecked: 0,
    blankLinksChecked: 0,
    windowOpensChecked: 0,
    reducedMotionRules: 0,
    focusVisibleRules: 0,
  };

  if (!fs.existsSync(srcDir) || !fs.statSync(srcDir).isDirectory()) {
    findings.push(
      makeFinding('source-a11y-devnet', 'src-missing', 'block', path.relative(rootDir, srcDir), 'Source directory not found'),
    );
    return { findings, metrics };
  }

  const tsxFiles = walkFiles(srcDir, ['.tsx']);
  const tsFiles = walkFiles(srcDir, ['.ts']);
  const cssFiles = walkFiles(srcDir, ['.css']);

  metrics.tsxFilesScanned = tsxFiles.length;
  metrics.tsFilesScanned = tsFiles.length;
  metrics.cssFilesScanned = cssFiles.length;

  // 1. TSX interactive accessibility & safe external link checks
  for (const absFile of tsxFiles) {
    const relFile = path.relative(rootDir, absFile);
    const src = fs.readFileSync(absFile, 'utf8');

    // 1a. No <img missing alt
    for (const imgTag of findJsxTags(src, 'img')) {
      metrics.imgTagsChecked += 1;
      if (!/\balt\s*=/.test(imgTag.attrs)) {
        findings.push(
          makeFinding(
            'source-a11y-devnet',
            'a11y-img-missing-alt',
            'block',
            relFile,
            '<img> element is missing an alt attribute',
            imgTag.line,
          ),
        );
      }
    }

    // 1b. No empty or icon-only <button> without aria-label / aria-labelledby / title
    const maskedSrc = maskJsCommentsPreservingLines(src);
    for (const btnTag of findJsxTags(src, 'button')) {
      metrics.buttonTagsChecked += 1;
      const hasAccessibleName = /\b(?:aria-label|aria-labelledby|title)\s*=/.test(btnTag.attrs);
      if (hasAccessibleName) continue;
      const body = findJsxElementBody(maskedSrc, btnTag);
      if (isIconOnlyButtonBody(body)) {
        const preview = (body ?? '').replace(/\s+/g, ' ').trim().slice(0, 60);
        findings.push(
          makeFinding(
            'source-a11y-devnet',
            'a11y-button-missing-label',
            'block',
            relFile,
            `Empty or icon-only <button> is missing aria-label, aria-labelledby, or title (content: "${preview}")`,
            btnTag.line,
          ),
        );
      }
    }

    // 1c. No target="_blank" without rel="noopener noreferrer" on <a> and <Link>
    for (const tagName of ['a', 'Link']) {
      for (const linkTag of findJsxTags(src, tagName)) {
        const hasBlankTarget = /\btarget\s*=\s*(?:["']_blank["']|\{[^}]*["']_blank["'][^}]*\})/.test(linkTag.attrs);
        if (!hasBlankTarget) continue;
        metrics.blankLinksChecked += 1;
        const relMatch = /\brel\s*=\s*(?:(["'])([^"']*)\1|\{([^}]*)\})/.exec(linkTag.attrs);
        const relText = relMatch ? (relMatch[2] ?? relMatch[3] ?? '') : '';
        const hasNoopener = /\bnoopener\b/i.test(relText);
        const hasNoreferrer = /\bnoreferrer\b/i.test(relText);
        if (!hasNoopener || !hasNoreferrer) {
          findings.push(
            makeFinding(
              'source-a11y-devnet',
              'security-target-blank-rel',
              'block',
              relFile,
              `<${tagName} target="_blank"> must include rel="noopener noreferrer"`,
              linkTag.line,
            ),
          );
        }
      }
    }

    // 1d. window.open(..., '_blank', ...) must include noopener and noreferrer
    for (const m of maskedSrc.matchAll(/\bwindow\.open\s*\(([^;)\n]+)\)/g)) {
      const argsStr = m[1];
      if (!/['"]_blank['"]/.test(argsStr)) continue;
      metrics.windowOpensChecked += 1;
      const hasNoopener = /\bnoopener\b/i.test(argsStr);
      const hasNoreferrer = /\bnoreferrer\b/i.test(argsStr);
      if (!hasNoopener || !hasNoreferrer) {
        findings.push(
          makeFinding(
            'source-a11y-devnet',
            'security-window-open-noopener',
            'block',
            relFile,
            'window.open(..., "_blank") must specify "noopener,noreferrer" features',
            lineNumberAt(src, m.index),
          ),
        );
      }
    }
  }

  // 2. CSS Accessibility Invariants (prefers-reduced-motion & :focus-visible)
  for (const absCss of cssFiles) {
    const css = fs.readFileSync(absCss, 'utf8');
    metrics.reducedMotionRules += (css.match(/prefers-reduced-motion/g) || []).length;
    metrics.focusVisibleRules += (css.match(/:focus-visible/g) || []).length;
  }

  if (cssFiles.length === 0) {
    findings.push(
      makeFinding('source-a11y-devnet', 'a11y-css-missing', 'block', path.relative(rootDir, srcDir), 'No CSS files found under src/'),
    );
  } else {
    if (metrics.reducedMotionRules === 0) {
      findings.push(
        makeFinding(
          'source-a11y-devnet',
          'a11y-css-missing-reduced-motion',
          'block',
          path.relative(rootDir, srcDir),
          'No @media (prefers-reduced-motion) rule found across src/**/*.css',
        ),
      );
    }
    if (metrics.focusVisibleRules === 0) {
      findings.push(
        makeFinding(
          'source-a11y-devnet',
          'a11y-css-missing-focus-visible',
          'block',
          path.relative(rootDir, srcDir),
          'No :focus-visible focus indicator rule found across src/**/*.css',
        ),
      );
    }
  }

  // 3. Devnet-only static scan across all .ts & .tsx files in src/
  for (const absFile of [...tsFiles, ...tsxFiles]) {
    const relFile = path.relative(rootDir, absFile);
    const raw = fs.readFileSync(absFile, 'utf8');
    const masked = maskJsCommentsPreservingLines(raw);
    const lines = masked.split(/\r?\n/);
    lines.forEach((lineText, idx) => {
      for (const rule of DEVNET_MAINNET_LEAK_RULES) {
        if (rule.rx.test(lineText)) {
          findings.push(
            makeFinding(
              'source-a11y-devnet',
              rule.id,
              'block',
              relFile,
              `${rule.msg} [${rule.id}]`,
              idx + 1,
            ),
          );
        }
      }
    });
  }

  return { findings, metrics };
}

// ============================================================================
// 4. Unified Orchestrator & CLI
// ============================================================================

export function runWebappAudit(options = {}) {
  const startMs = performance.now();
  const strict = Boolean(options.strict);
  const rootDir = path.resolve(options.rootDir ?? DEFAULT_WEBAPP_ROOT);

  if (!fs.existsSync(rootDir) || !fs.statSync(rootDir).isDirectory()) {
    throw new CliUsageError(`Webapp root directory does not exist: ${rootDir}`);
  }

  const distDir = options.distDir ? path.resolve(options.distDir) : path.join(rootDir, 'dist');
  const srcDir = options.srcDir ? path.resolve(options.srcDir) : path.join(rootDir, 'src');
  const localesDir = options.localesDir
    ? path.resolve(options.localesDir)
    : path.join(srcDir, 'i18n', 'locales');
  const routeMetaPath = options.routeMetaPath
    ? path.resolve(options.routeMetaPath)
    : path.join(srcDir, 'seo', 'routeMeta.json');

  // Explicit path overrides must exist on disk (exit code 2 on bad path)
  if (options.distDir && (!fs.existsSync(distDir) || !fs.statSync(distDir).isDirectory())) {
    throw new CliUsageError(`Specified --dist directory does not exist: ${distDir}`);
  }
  if (options.srcDir && (!fs.existsSync(srcDir) || !fs.statSync(srcDir).isDirectory())) {
    throw new CliUsageError(`Specified --src directory does not exist: ${srcDir}`);
  }
  if (options.localesDir && (!fs.existsSync(localesDir) || !fs.statSync(localesDir).isDirectory())) {
    throw new CliUsageError(`Specified --locales directory does not exist: ${localesDir}`);
  }

  const i18nRes = auditI18n({
    rootDir,
    localesDir,
    baseLocale: options.baseLocale ?? 'en',
  });
  const routeShellRes = auditBuiltRouteShells({
    rootDir,
    distDir,
    routeMetaPath: fs.existsSync(routeMetaPath) ? routeMetaPath : null,
  });
  const sourceRes = auditSourceA11yAndDevnet({
    rootDir,
    srcDir,
  });

  const findings = [
    ...i18nRes.findings,
    ...routeShellRes.findings,
    ...sourceRes.findings,
  ];
  const blockCount = findings.filter((f) => f.severity === 'block').length;
  const warnCount = findings.filter((f) => f.severity === 'warn').length;
  const passed = blockCount === 0 && (!strict || warnCount === 0);

  return {
    tool: 'goalchain-webapp-a11y-i18n-e2e',
    version: '1.0.0',
    mode: 'offline-devnet-only',
    strict,
    root: rootDir,
    distDir,
    srcDir,
    localesDir,
    timestamp: new Date().toISOString(),
    summary: {
      status: passed ? 'PASS' : 'FAIL',
      block: blockCount,
      warn: warnCount,
      totalFindings: findings.length,
      durationMs: Number((performance.now() - startMs).toFixed(2)),
    },
    suites: {
      i18n: {
        status: i18nRes.findings.length === 0 ? 'PASS' : 'FAIL',
        findings: i18nRes.findings.length,
        metrics: i18nRes.metrics,
      },
      routeShells: {
        status: routeShellRes.findings.length === 0 ? 'PASS' : 'FAIL',
        findings: routeShellRes.findings.length,
        metrics: routeShellRes.metrics,
      },
      sourceA11yDevnet: {
        status: sourceRes.findings.length === 0 ? 'PASS' : 'FAIL',
        findings: sourceRes.findings.length,
        metrics: sourceRes.metrics,
      },
    },
    findings,
  };
}

export function parseCliArgs(argv) {
  const opts = {
    rootDir: DEFAULT_WEBAPP_ROOT,
    distDir: undefined,
    srcDir: undefined,
    localesDir: undefined,
    baseLocale: 'en',
    strict: false,
    json: false,
    help: false,
  };

  const requireVal = (flag, idx) => {
    const val = argv[idx];
    if (val === undefined || val.trim().length === 0 || val.startsWith('-')) {
      throw new CliUsageError(`Missing value for ${flag}`);
    }
    return val;
  };

  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === '--strict') opts.strict = true;
    else if (arg === '--json') opts.json = true;
    else if (arg === '--help' || arg === '-h') opts.help = true;
    else if (arg === '--root' || arg === '--webapp-root') opts.rootDir = path.resolve(requireVal(arg, ++i));
    else if (arg === '--dist') opts.distDir = path.resolve(requireVal(arg, ++i));
    else if (arg === '--src') opts.srcDir = path.resolve(requireVal(arg, ++i));
    else if (arg === '--locales') opts.localesDir = path.resolve(requireVal(arg, ++i));
    else if (arg === '--base-locale') opts.baseLocale = requireVal(arg, ++i);
    else {
      throw new CliUsageError(`Unknown argument: "${arg}"`);
    }
  }

  return opts;
}

export function formatHumanReport(report) {
  const lines = [];
  const { i18n, routeShells, sourceA11yDevnet } = report.suites;

  lines.push('==============================================================================');
  lines.push('  GoalChain Webapp E2E / i18n / A11y Verification Suite (Offline · Devnet)');
  lines.push('==============================================================================');
  lines.push(`  Root:   ${report.root}`);
  lines.push(
    `  Status: ${report.summary.status}` +
      ` (${report.summary.block} block, ${report.summary.warn} warn` +
      `${report.strict ? ', --strict' : ''}, ${report.summary.durationMs}ms)`,
  );
  lines.push('------------------------------------------------------------------------------');
  lines.push(
    `  1. Locale Parity & Policy  [${i18n.status}]  ` +
      `${i18n.metrics.localeFilesAudited} files · ${i18n.metrics.keysChecked} keys · ` +
      `${i18n.metrics.placeholderKeysChecked} interpolated · ${i18n.findings} findings`,
  );
  lines.push(
    `  2. Built Route-Shell E2E   [${routeShells.status}]  ` +
      `${routeShells.metrics.htmlFilesAudited} html (${routeShells.metrics.spaRouteShellsAudited} SPA, ` +
      `${routeShells.metrics.standaloneHtmlAudited} standalone) · ` +
      `${routeShells.metrics.localAssetRefsChecked} asset refs · ${routeShells.findings} findings`,
  );
  lines.push(
    `  3. Source A11y & Devnet    [${sourceA11yDevnet.status}]  ` +
      `${sourceA11yDevnet.metrics.tsxFilesScanned} tsx · ${sourceA11yDevnet.metrics.imgTagsChecked} imgs · ` +
      `${sourceA11yDevnet.metrics.buttonTagsChecked} buttons · ${sourceA11yDevnet.metrics.blankLinksChecked} _blank · ` +
      `motion=${sourceA11yDevnet.metrics.reducedMotionRules} focus=${sourceA11yDevnet.metrics.focusVisibleRules} · ` +
      `${sourceA11yDevnet.findings} findings`,
  );
  lines.push('==============================================================================');

  if (report.findings.length > 0) {
    lines.push('');
    lines.push('  FINDINGS:');
    for (const f of report.findings) {
      const loc = f.line ? `${f.file}:${f.line}` : f.file;
      lines.push(`  [${f.severity.toUpperCase()}] (${f.suite}/${f.ruleId}) ${loc} — ${f.message}`);
    }
  }

  return lines.join('\n');
}

const isDirectExecution =
  process.argv[1] && path.resolve(process.argv[1]) === __filename;

if (isDirectExecution) {
  try {
    const opts = parseCliArgs(process.argv.slice(2));
    if (opts.help) {
      console.log(
        [
          'Usage: node scripts/check_webapp_a11y_i18n_e2e.mjs [options]',
          '',
          'Options:',
          '  --strict              Fail on warnings as well as blocking issues',
          '  --json                Emit structured JSON report to stdout',
          '  --root <path>         Webapp root directory (default: goalchain_webapp/)',
          '  --dist <path>         Built dist directory override',
          '  --src <path>          Source directory override',
          '  --locales <path>      Locales directory override',
          '  --base-locale <lang>  Canonical base locale code (default: en)',
          '  --help, -h            Show this help message',
          '',
          'Exit codes: 0 (pass), 1 (audit fail), 2 (invalid CLI args or bad path)',
        ].join('\n'),
      );
      process.exit(0);
    }

    const report = runWebappAudit(opts);
    if (opts.json) {
      console.log(JSON.stringify(report, null, 2));
    } else {
      console.log(formatHumanReport(report));
    }

    process.exit(report.summary.status === 'PASS' ? 0 : 1);
  } catch (err) {
    if (err instanceof CliUsageError) {
      console.error(`[check_webapp_a11y_i18n_e2e] Argument/path error: ${err.message}`);
      process.exit(2);
    }
    console.error(`[check_webapp_a11y_i18n_e2e] Unexpected error: ${err instanceof Error ? err.message : String(err)}`);
    process.exit(1);
  }
}
