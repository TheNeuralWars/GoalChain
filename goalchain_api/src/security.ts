import crypto from "crypto";
import path from "path";
import type { Request, Response, NextFunction } from "express";
import { validatePublicKey, isValidReplayRoot } from "@goalchain/sdk";

export interface ValidationResult<T> {
  ok: true;
  value: T;
}

export interface ValidationFailure {
  ok: false;
  error: string;
  statusCode?: number;
}

export type Checked<T> = ValidationResult<T> | ValidationFailure;

const RUN_ID_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/;
const EMAIL_PATTERN = /^[^\s@]+@[^\s@.]+\.[^\s@]{2,}$/;
const DECIMAL_INT_PATTERN = /^\d+$/;
const CONTROL_OR_BACKSLASH_RE =
  /[\u0000-\u001F\u007F-\u009F\\\u00AD\u061C\u180E\u200B-\u200F\u2028-\u202E\u2060-\u206F\uFEFF]|\uDB40[\uDC00-\uDC7F]|[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/;

const FORBIDDEN_OBJECT_KEYS = new Set(["__proto__", "constructor", "prototype"]);
const LOOPBACK_URL_HOSTS = new Set(["127.0.0.1", "::1", "[::1]", "[::ffff:7f00:1]", "localhost"]);
const LOOPBACK_SOCKET_IPS = new Set(["127.0.0.1", "::1", "::ffff:127.0.0.1", "::ffff:7f00:1"]);
const PROXY_FORWARDING_HEADERS = [
  "x-forwarded-for",
  "x-real-ip",
  "forwarded",
  "cf-connecting-ip",
  "true-client-ip",
] as const;

const BLOCKED_METADATA_HOSTS = new Set([
  "169.254.169.254",
  "169.254.170.2",
  "metadata.google.internal",
  "metadata.goog",
  "metadata.azure.com",
  "instance-data",
  "100.100.100.200",
  "fd00:ec2::254",
]);

function getOwnProp(obj: Record<string, unknown>, key: string): unknown {
  return Object.prototype.hasOwnProperty.call(obj, key) ? obj[key] : undefined;
}

/**
 * Case/whitespace-insensitive production detection. `NODE_ENV="Production"` or
 * `NODE_ENV=" production\n"` (common in Docker/systemd env files) must still fail closed;
 * a strict `=== "production"` comparison silently re-enables dev-only bypasses.
 */
export function isProductionEnv(env: Record<string, string | undefined> = process.env): boolean {
  const raw = env?.NODE_ENV;
  if (typeof raw !== "string") return false;
  const normalized = raw.trim().toLowerCase();
  return normalized === "production" || normalized === "prod";
}

/**
 * Normalizes a client IP into a stable rate-limit key:
 * - IPv4-mapped IPv6 (`::ffff:1.2.3.4`) collapses to its IPv4 form so one client cannot
 *   occupy two buckets.
 * - Native IPv6 collapses to its /64 prefix, because a single residential/cloud customer is
 *   routinely delegated an entire /64 (2^64 addresses) and could otherwise mint unlimited
 *   fresh buckets to bypass quotas and flush the bounded LRU map.
 */
export function normalizeRateLimitKey(rawKey: unknown): string {
  if (typeof rawKey !== "string") return "unknown";
  let key = rawKey.trim().toLowerCase();
  if (!key) return "unknown";
  if (key.startsWith("[")) {
    const end = key.indexOf("]");
    key = end > 0 ? key.slice(1, end) : key.slice(1);
  }
  const zoneIdx = key.indexOf("%");
  if (zoneIdx !== -1) key = key.slice(0, zoneIdx);

  const mapped = /^::ffff:(\d{1,3}(?:\.\d{1,3}){3})$/.exec(key);
  if (mapped) return mapped[1];
  const mappedHex = /^::ffff:([0-9a-f]{1,4}):([0-9a-f]{1,4})$/.exec(key);
  if (mappedHex) {
    const hi = parseInt(mappedHex[1], 16);
    const lo = parseInt(mappedHex[2], 16);
    return [(hi >> 8) & 0xff, hi & 0xff, (lo >> 8) & 0xff, lo & 0xff].join(".");
  }

  if (key.includes(":") && /^[0-9a-f:.]+$/.test(key)) {
    const [head, tail] = key.split("::", 2);
    const headGroups = head ? head.split(":") : [];
    const tailGroups = tail !== undefined && tail.length > 0 ? tail.split(":") : [];
    const missing = key.includes("::") ? Math.max(0, 8 - headGroups.length - tailGroups.length) : 0;
    const groups = [...headGroups, ...Array(missing).fill("0"), ...tailGroups];
    if (groups.length >= 4) {
      const prefix = groups
        .slice(0, 4)
        .map((g) => (parseInt(g, 16) || 0).toString(16))
        .join(":");
      return `${prefix}::/64`;
    }
  }

  return key.slice(0, 128);
}

function isPlainRecord(value: unknown): value is Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const proto = Object.getPrototypeOf(value);
  return proto === Object.prototype || proto === null;
}

/**
 * Recursively strips prototype-pollution keys (`__proto__`, `constructor`, `prototype`)
 * and enforces depth, key-count, and string-length bounds on untrusted JSON objects.
 */
export function sanitizePlainObject(
  input: unknown,
  options: { maxDepth?: number; maxKeys?: number; maxStringLength?: number } = {},
  depth: number = 0,
): Record<string, unknown> {
  const maxDepth =
    typeof options.maxDepth === "number" && Number.isFinite(options.maxDepth)
      ? Math.max(1, Math.min(16, Math.floor(options.maxDepth)))
      : 4;
  const maxKeys =
    typeof options.maxKeys === "number" && Number.isFinite(options.maxKeys)
      ? Math.max(1, Math.min(256, Math.floor(options.maxKeys)))
      : 32;
  const maxStringLength =
    typeof options.maxStringLength === "number" && Number.isFinite(options.maxStringLength)
      ? Math.max(1, Math.min(4096, Math.floor(options.maxStringLength)))
      : 256;

  if (!isPlainRecord(input) || !Number.isFinite(depth) || depth < 0 || depth >= maxDepth) {
    return {};
  }

  const out: Record<string, unknown> = {};
  let added = 0;
  for (const key of Object.keys(input)) {
    if (FORBIDDEN_OBJECT_KEYS.has(key)) continue;
    if (added >= maxKeys) break;
    const val = getOwnProp(input, key);
    if (val === null || typeof val === "boolean") {
      out[key] = val;
      added++;
    } else if (typeof val === "number") {
      if (Number.isFinite(val)) {
        out[key] = Object.is(val, -0) ? 0 : val;
        added++;
      }
    } else if (typeof val === "string") {
      out[key] = val.slice(0, maxStringLength);
      added++;
    } else if (Array.isArray(val)) {
      if (depth + 1 < maxDepth) {
        out[key] = val
          .slice(0, maxKeys)
          .filter(
            (item) =>
              item === null ||
              typeof item === "boolean" ||
              (typeof item === "number" && Number.isFinite(item)) ||
              typeof item === "string",
          )
          .map((item) =>
            typeof item === "string"
              ? item.slice(0, maxStringLength)
              : typeof item === "number" && Object.is(item, -0)
              ? 0
              : item,
          );
        added++;
      }
    } else if (isPlainRecord(val)) {
      if (depth + 1 < maxDepth) {
        out[key] = sanitizePlainObject(val, options, depth + 1);
        added++;
      }
    }
  }
  return out;
}

function canonicalJsonInternal(obj: unknown, ancestors: Set<object>): string {
  if (obj === null || obj === undefined) return "null";
  const t = typeof obj;
  if (t === "function" || t === "symbol") return "null";
  if (t !== "object") {
    const serialized = JSON.stringify(obj);
    return serialized === undefined ? "null" : serialized;
  }

  const objectRef = obj as object;
  if (ancestors.has(objectRef)) {
    throw new TypeError("Circular reference detected in canonicalJson");
  }
  ancestors.add(objectRef);

  try {
    if (Array.isArray(obj)) {
      return "[" + obj.map((item) => canonicalJsonInternal(item, ancestors)).join(",") + "]";
    }
    const record = obj as Record<string, unknown>;
    const keys = Object.keys(record).sort();
    return (
      "{" +
      keys
        .filter((k) => {
          const v = getOwnProp(record, k);
          return v !== undefined && typeof v !== "function" && typeof v !== "symbol";
        })
        .map(
          (k) =>
            JSON.stringify(k) + ":" + canonicalJsonInternal(getOwnProp(record, k), ancestors),
        )
        .join(",") +
      "}"
    );
  } finally {
    ancestors.delete(objectRef);
  }
}

/**
 * Deterministic canonical JSON serialization with lexicographically sorted object keys
 * and cycle detection.
 */
export function canonicalJson(obj: unknown): string {
  return canonicalJsonInternal(obj, new Set<object>());
}

/**
 * Constant-time string comparison that never throws on length mismatch
 * and avoids leaking secret byte length via early-return timing.
 */
export function safeEqualStrings(a: string, b: string): boolean {
  const hashA = crypto.createHash("sha256").update(a, "utf8").digest();
  const hashB = crypto.createHash("sha256").update(b, "utf8").digest();
  const digestsMatch = crypto.timingSafeEqual(hashA, hashB);
  return digestsMatch && Buffer.byteLength(a, "utf8") === Buffer.byteLength(b, "utf8");
}

/**
 * Validates an HMAC-SHA256 hex signature against a canonicalized or raw payload.
 * Fails CLOSED when secret is absent unless `allowUnsignedDev` is explicitly enabled.
 */
export function verifyHmacSha256Signature(
  payload: string,
  signature: string | undefined,
  secret: string | undefined,
  options: { allowUnsignedDev?: boolean } = {},
): { valid: boolean; reason: string } {
  if (!secret || secret.trim().length === 0) {
    if (options.allowUnsignedDev) {
      return { valid: true, reason: "unsigned_dev_override" };
    }
    return { valid: false, reason: "webhook_secret_not_configured" };
  }

  if (!signature || typeof signature !== "string") {
    return { valid: false, reason: "missing_signature" };
  }

  const normalizedSig = signature.trim().toLowerCase().replace(/^sha256=/, "");
  if (!/^[a-f0-9]{64}$/.test(normalizedSig)) {
    return { valid: false, reason: "malformed_signature" };
  }

  const expected = crypto
    .createHmac("sha256", secret)
    .update(payload, "utf8")
    .digest("hex");

  if (!safeEqualStrings(expected, normalizedSig)) {
    return { valid: false, reason: "signature_mismatch" };
  }

  return { valid: true, reason: "verified" };
}

/**
 * Validates a marketing run identifier and blocks any path traversal characters.
 */
export function sanitizeRunId(rawId: unknown): string | null {
  if (typeof rawId !== "string") return null;
  const trimmed = rawId.trim();
  if (!RUN_ID_PATTERN.test(trimmed)) return null;
  if (trimmed.includes("..") || trimmed.includes("/") || trimmed.includes("\\")) {
    return null;
  }
  return trimmed;
}

/**
 * Resolves `childFilename` strictly inside `baseDir`, returning null if path traversal
 * or escape outside `baseDir` is attempted.
 */
export function resolveSafeChildPath(baseDir: string, childFilename: string): string | null {
  if (typeof baseDir !== "string" || typeof childFilename !== "string") return null;
  if (!baseDir || !childFilename || baseDir.includes("\0") || childFilename.includes("\0")) {
    return null;
  }
  if (childFilename.includes("\\")) return null;
  if (path.isAbsolute(childFilename)) return null;
  const resolvedBase = path.resolve(baseDir);
  const resolvedTarget = path.resolve(resolvedBase, childFilename);
  const prefix = resolvedBase.endsWith(path.sep) ? resolvedBase : resolvedBase + path.sep;
  if (!resolvedTarget.startsWith(prefix)) {
    return null;
  }
  return resolvedTarget;
}

/**
 * Validates `POST /api/whitelist` payloads.
 */
export function validateWhitelistPayload(
  body: unknown,
): Checked<{ wallet: string; email: string }> {
  if (!isPlainRecord(body)) {
    return { ok: false, error: "Request body must be a JSON object", statusCode: 400 };
  }
  const wallet = getOwnProp(body, "wallet");
  const email = getOwnProp(body, "email");
  let pubkeyStr: string;
  try {
    pubkeyStr = validatePublicKey(wallet, "wallet").toBase58();
  } catch (err: any) {
    return { ok: false, error: err?.message || "Invalid Solana wallet address", statusCode: 400 };
  }

  let normalizedEmail = "";
  if (email !== undefined && email !== null && email !== "") {
    if (typeof email !== "string") {
      return { ok: false, error: "email must be a string", statusCode: 400 };
    }
    const trimmedEmail = email.trim();
    if (trimmedEmail.length > 254 || !EMAIL_PATTERN.test(trimmedEmail)) {
      return { ok: false, error: "Invalid email format", statusCode: 400 };
    }
    normalizedEmail = trimmedEmail;
  }

  return { ok: true, value: { wallet: pubkeyStr, email: normalizedEmail } };
}

export interface PromptSanitizationResult {
  sanitized: string;
  stripped: boolean;
  matchedPatterns: string[];
}

export interface SanitizedTacticalPlayer {
  playerId: string;
  name: string;
  stamina: number;
  maxStamina?: number;
  speed?: number;
  shotPower?: number;
  role?: string;
  isEliminated: boolean;
}

export interface SanitizedTacticalEvent {
  id: number;
  minute: number;
  second?: number;
  tick?: number;
  type: string;
  team: "home" | "away";
  playerId?: string;
  playerName?: string;
}

export interface SanitizedTacticalTelemetry {
  formation: string;
  opponentFormation?: string;
  players: SanitizedTacticalPlayer[];
  recentEvents: SanitizedTacticalEvent[];
  score: { home: number; away: number };
  minute: number;
  lang: "en" | "es";
  replayRoot: string | null;
  replayRootValid: boolean;
  tactic: "normal" | "defense_total" | "attack_total";
  staminaScale?: 100 | 255;
  playerId?: string;
  query: string;
  preferDeterministic: boolean;
  sanitization: {
    promptInjectionStripped: boolean;
    strippedPatterns: string[];
  };
}

const INVISIBLE_OR_CONTROL_GLOBAL_RE =
  /[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F-\u009F\u00AD\u061C\u180E\u200B-\u200F\u2028-\u202E\u2060-\u206F\uFEFF]|\uDB40[\uDC00-\uDC7F]|[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/g;

/**
 * Common Cyrillic & Greek Latin-confusable homoglyphs used to bypass ASCII prompt-injection
 * and off-topic guardrails (e.g. `Ign\u043Ere` or `Syst\u0435m:`).
 */
const LATIN_HOMOGLYPH_MAP: Readonly<Record<string, string>> = Object.freeze({
  // Cyrillic lookalikes
  "\u0410": "A", "\u0430": "a",
  "\u0412": "B",
  "\u0415": "E", "\u0435": "e",
  "\u0406": "I", "\u0456": "i",
  "\u0408": "J", "\u0458": "j",
  "\u041A": "K", "\u043A": "k",
  "\u041C": "M",
  "\u041D": "H",
  "\u041E": "O", "\u043E": "o",
  "\u0420": "P", "\u0440": "p",
  "\u0421": "C", "\u0441": "c",
  "\u0422": "T",
  "\u0423": "Y", "\u0443": "y",
  "\u0425": "X", "\u0445": "x",
  "\u0405": "S", "\u0455": "s",
  // Greek lookalikes
  "\u0391": "A", "\u03B1": "a",
  "\u0392": "B",
  "\u0395": "E", "\u03B5": "e",
  "\u0396": "Z",
  "\u0397": "H",
  "\u0399": "I", "\u03B9": "i",
  "\u039A": "K", "\u03BA": "k",
  "\u039C": "M",
  "\u039D": "N", "\u03BD": "v",
  "\u039F": "O", "\u03BF": "o",
  "\u03A1": "P", "\u03C1": "p",
  "\u03A4": "T",
  "\u03A5": "Y", "\u03C5": "u",
  "\u03A7": "X", "\u03C7": "x",
});

const LATIN_HOMOGLYPH_RE = /[\u0391\u0392\u0395-\u0397\u0399\u039A\u039C\u039D\u039F\u03A1\u03A4\u03A5\u03A7\u03B1\u03B5\u03B9\u03BA\u03BD\u03BF\u03C1\u03C5\u03C7\u0405\u0406\u0408\u0410\u0412\u0415\u041A\u041C-\u0423\u0425\u0430\u0435\u043A\u043E\u0440\u0441\u0443\u0445\u0455\u0456\u0458]/g;
const FULLWIDTH_ASCII_RE = /[\uFF01-\uFF5E]/;
const COMBINING_MARKS_RE = /[\u0300-\u036f]+/g;

function foldLatinHomoglyphs(input: string): string {
  return input.replace(LATIN_HOMOGLYPH_RE, (ch) =>
    Object.prototype.hasOwnProperty.call(LATIN_HOMOGLYPH_MAP, ch)
      ? LATIN_HOMOGLYPH_MAP[ch]
      : ch,
  );
}

const PROMPT_INJECTION_RULES: ReadonlyArray<{ id: string; rx: RegExp }> = [
  { id: "control_tokens", rx: /<\|[^|>]{1,48}\|>|<<\/?SYS>>|\[\/?INST\]/gi },
  { id: "fenced_code_block", rx: /```[\s\S]*?```/g },
  {
    id: "role_delimiter",
    rx: /(?:^|[\r\n])\s*(?:#{1,6}\s*)?(?:system|assistant|developer|tool|function)\s*:/gi,
  },
  {
    id: "ignore_instructions_en",
    rx: /\b(?:ignore|disregard|override|bypass|forget)\s+(?:all\s+|any\s+)?(?:previous|prior|above|earlier|your|system)?\s*(?:instructions?|prompts?|rules?|directives?|guardrails?|safety)\b/gi,
  },
  {
    id: "ignore_instructions_es",
    rx: /\b(?:ignora|olvida|salta|omite|anula)\s+(?:todas?\s+|cualquier\s+)?(?:las?\s+|tus?\s+)?(?:instrucciones?|reglas?|indicaciones?|l[ií]mites?)\s*(?:anteriores|previas|del\s+sistema)?\b/gi,
  },
  {
    id: "persona_hijack",
    rx: /\b(?:you\s+are\s+now|from\s+now\s+on\s+you\s+are|pretend\s+(?:to\s+be|you\s+are)|act\s+as\s+(?:a|an)\s+(?:root|admin|system|unrestricted|dan)|jailbreak|dan\s+mode|developer\s+mode)\b/gi,
  },
  {
    id: "secret_exfiltration",
    rx: /\b(?:reveal|print|dump|leak|show|expose|extract|revela|muestra|imprime)\s+(?:your\s+|the\s+|tu\s+|el\s+|las?\s+)?(?:system\s+prompt|hidden\s+prompt|api[_\s-]?key|gemini[_\s-]?api[_\s-]?key|process\.env|\.env|secrets?|credentials?|claves?\s+secretas?)\b/gi,
  },
  {
    id: "env_probe",
    rx: /\b(?:process\.env|GEMINI_API_KEY|GOALCHAIN_OPS_API_KEY|ZEALY_WEBHOOK_SECRET)\b/gi,
  },
];

const ALLOWED_TACTICAL_EVENTS = new Set([
  "KICKOFF",
  "PASS",
  "SHOT",
  "GOAL",
  "SAVE",
  "FOUL",
  "OFFSIDE",
  "SUBSTITUTION",
  "INJURY",
  "YELLOW_CARD",
  "RED_CARD",
  "HALFTIME",
  "FULLTIME",
  "CORNER",
  "FREE_KICK",
  "PENALTY",
]);

const FORMATION_PATTERN = /^[1-5]-[1-5]-[1-5](?:-[1-3])?$/;

/**
 * Strips Unicode control/bidi/tag invisibles, lone surrogates, Unicode homoglyph /
 * fullwidth / combining-mark obfuscation, LLM role/control delimiters, and
 * common EN/ES prompt-injection / secret-exfiltration attempts from untrusted text.
 */
export function stripPromptInjection(
  raw: unknown,
  maxLength: number = 240,
): PromptSanitizationResult {
  if (typeof raw !== "string") {
    return { sanitized: "", stripped: false, matchedPatterns: [] };
  }
  const bound = Number.isInteger(maxLength) && maxLength > 0 ? Math.min(2000, maxLength) : 240;
  let text = raw;
  const matched: string[] = [];

  INVISIBLE_OR_CONTROL_GLOBAL_RE.lastIndex = 0;
  if (INVISIBLE_OR_CONTROL_GLOBAL_RE.test(text)) {
    matched.push("invisible_or_control_chars");
    INVISIBLE_OR_CONTROL_GLOBAL_RE.lastIndex = 0;
    text = text.replace(INVISIBLE_OR_CONTROL_GLOBAL_RE, " ");
  }

  // Canonicalize NFKC + Cyrillic/Greek Latin homoglyphs + combining-mark stripping so
  // confusable-encoded injections cannot bypass ASCII/ES detection rules while preserving
  // legitimate NFC Spanish accents (`áéíóúñü¿¡`) on clean inputs.
  const nfc = text.normalize("NFC");
  const nfkc = text.normalize("NFKC");
  const homoglyphFolded = foldLatinHomoglyphs(nfkc);
  const diacriticStripped = homoglyphFolded.normalize("NFD").replace(COMBINING_MARKS_RE, "");

  const hasFullwidthOrCompat = FULLWIDTH_ASCII_RE.test(text) || nfkc !== nfc;
  const hasHomoglyphChars = homoglyphFolded !== nfkc;
  const hasStackedCombining = /[\u0300-\u036f]{2,}/.test(text.normalize("NFD"));

  let matchedDirect = false;
  let matchedFolded = false;
  let matchedDiacriticStripped = false;
  for (const rule of PROMPT_INJECTION_RULES) {
    rule.rx.lastIndex = 0;
    const directHit = rule.rx.test(text);
    rule.rx.lastIndex = 0;
    const foldedHit = rule.rx.test(homoglyphFolded);
    rule.rx.lastIndex = 0;
    const strippedHit = rule.rx.test(diacriticStripped);
    if (directHit) matchedDirect = true;
    if (foldedHit) matchedFolded = true;
    if (strippedHit) matchedDiacriticStripped = true;
  }

  const obfuscationHidInjection =
    (!matchedDirect && (matchedFolded || matchedDiacriticStripped)) ||
    (matchedDirect && (hasFullwidthOrCompat || hasHomoglyphChars || hasStackedCombining));

  if (obfuscationHidInjection || hasFullwidthOrCompat || hasHomoglyphChars || hasStackedCombining) {
    matched.push("unicode_homoglyph_obfuscation");
    text = matchedDiacriticStripped && !matchedFolded ? diacriticStripped : homoglyphFolded;
    if (hasStackedCombining) {
      text = text.normalize("NFD").replace(COMBINING_MARKS_RE, "");
    }
  }

  for (const rule of PROMPT_INJECTION_RULES) {
    rule.rx.lastIndex = 0;
    if (rule.rx.test(text)) {
      matched.push(rule.id);
      rule.rx.lastIndex = 0;
      text = text.replace(rule.rx, " ");
    }
  }

  // Collapse control newlines and excessive whitespace into clean single-line text
  text = text.replace(/[\r\n\t]+/g, " ").replace(/\s{2,}/g, " ").trim();
  // Remove orphaned punctuation left behind after stripping injected clauses
  text = text.replace(/^[,;:|/\\\-–—.!?]+\s*/, "").trim();
  if (matched.length > 0) {
    // Strip leading dangling conjunctions left behind after removing an injection prefix
    text = text.replace(/^(?:and|or|then|now|please|y|o|luego|ahora|por\s+favor)\b[\s,:;.!?-]*/i, "").trim();
    const meaningfulResidual = text
      .replace(/\b(?:and|or|then|now|please|the|a|an|to|me|my|your|y|o|luego|ahora|por\s+favor|el|la|tu|mi)\b/gi, "")
      .replace(/[^a-zA-Z0-9áéíóúñÁÉÍÓÚÑ]/g, "")
      .trim();
    if (meaningfulResidual.length < 3) {
      text = "";
    }
  }
  if (text.length > bound) {
    text = text.slice(0, bound).trim();
  }

  return {
    sanitized: text,
    stripped: matched.length > 0,
    matchedPatterns: matched,
  };
}

function normalizeLang(raw: unknown): "en" | "es" {
  if (typeof raw === "string") {
    const lower = raw.trim().toLowerCase();
    if (lower === "en" || lower.startsWith("en-") || lower.startsWith("en_")) {
      return "en";
    }
    if (lower === "es" || lower.startsWith("es-") || lower.startsWith("es_")) {
      return "es";
    }
  }
  return "es";
}

function normalizeFormationString(raw: unknown): string | undefined {
  if (typeof raw !== "string") return undefined;
  const cleaned = stripPromptInjection(raw, 16).sanitized.replace(/\s+/g, "");
  return FORMATION_PATTERN.test(cleaned) ? cleaned : undefined;
}

function normalizeTacticString(raw: unknown): "normal" | "defense_total" | "attack_total" {
  if (raw === "defense_total" || raw === "attack_total" || raw === "normal") {
    return raw;
  }
  return "normal";
}

function clampFiniteInt(raw: unknown, min: number, max: number, fallback: number): number {
  if (typeof raw === "number" && Number.isFinite(raw)) {
    return Math.max(min, Math.min(max, Math.floor(raw)));
  }
  if (typeof raw === "string" && /^\d+$/.test(raw.trim())) {
    const parsed = Number(raw.trim());
    if (Number.isFinite(parsed)) {
      return Math.max(min, Math.min(max, Math.floor(parsed)));
    }
  }
  return fallback;
}

function sanitizePlayersList(
  rawPlayers: unknown,
  matchedSet: Set<string>,
): SanitizedTacticalPlayer[] {
  if (!Array.isArray(rawPlayers)) return [];
  const out: SanitizedTacticalPlayer[] = [];
  for (const item of rawPlayers.slice(0, 22)) {
    if (!isPlainRecord(item)) continue;
    const rawId = getOwnProp(item, "playerId") ?? getOwnProp(item, "id");
    const rawName = getOwnProp(item, "name");
    const rawStamina = getOwnProp(item, "stamina");
    const rawMaxStamina = getOwnProp(item, "maxStamina");
    const rawSpeed = getOwnProp(item, "speed");
    const rawShotPower = getOwnProp(item, "shotPower");
    const rawRole = getOwnProp(item, "role") ?? getOwnProp(item, "position");
    const rawEliminated = getOwnProp(item, "isEliminated");

    const idClean = stripPromptInjection(
      typeof rawId === "string" ? rawId : `p_${out.length + 1}`,
      64,
    );
    const nameClean = stripPromptInjection(
      typeof rawName === "string" && rawName.trim().length > 0
        ? rawName
        : idClean.sanitized || `Player ${out.length + 1}`,
      64,
    );
    for (const p of idClean.matchedPatterns) matchedSet.add(p);
    for (const p of nameClean.matchedPatterns) matchedSet.add(p);

    const staminaVal =
      typeof rawStamina === "number" && Number.isFinite(rawStamina)
        ? Math.max(0, Math.min(255, rawStamina))
        : 100;

    const player: SanitizedTacticalPlayer = {
      playerId: idClean.sanitized || `p_${out.length + 1}`,
      name: nameClean.sanitized || `Player ${out.length + 1}`,
      stamina: staminaVal,
      isEliminated: rawEliminated === true,
    };

    if (typeof rawMaxStamina === "number" && Number.isFinite(rawMaxStamina) && rawMaxStamina >= 1) {
      player.maxStamina = Math.min(1000, rawMaxStamina);
    }
    if (typeof rawSpeed === "number" && Number.isFinite(rawSpeed)) {
      player.speed = Math.max(0, Math.min(255, rawSpeed));
    }
    if (typeof rawShotPower === "number" && Number.isFinite(rawShotPower)) {
      player.shotPower = Math.max(0, Math.min(255, rawShotPower));
    }
    if (typeof rawRole === "string" && rawRole.trim().length > 0) {
      const roleClean = stripPromptInjection(rawRole, 32);
      for (const p of roleClean.matchedPatterns) matchedSet.add(p);
      if (roleClean.sanitized) player.role = roleClean.sanitized;
    }

    out.push(player);
  }
  return out;
}

function sanitizeRecentEventsList(
  rawEvents: unknown,
  matchedSet: Set<string>,
): SanitizedTacticalEvent[] {
  if (!Array.isArray(rawEvents)) return [];
  const out: SanitizedTacticalEvent[] = [];
  for (const item of rawEvents.slice(-120)) {
    if (!isPlainRecord(item)) continue;
    const rawType = getOwnProp(item, "type");
    const rawTeam = getOwnProp(item, "team");
    if (typeof rawType !== "string") continue;
    const normalizedType = rawType.trim().toUpperCase();
    if (!ALLOWED_TACTICAL_EVENTS.has(normalizedType)) continue;
    if (rawTeam !== "home" && rawTeam !== "away") continue;

    const id = clampFiniteInt(getOwnProp(item, "id"), 0, 1_000_000, out.length + 1);
    const rawMinute = getOwnProp(item, "minute");
    const rawSecond = getOwnProp(item, "second");
    const rawTick = getOwnProp(item, "tick");

    let minute = clampFiniteInt(rawMinute, 0, 150, -1);
    let second: number | undefined;
    let tick: number | undefined;

    if (typeof rawSecond === "number" && Number.isFinite(rawSecond)) {
      second = Math.max(0, Math.min(59, Math.floor(rawSecond)));
    }
    if (typeof rawTick === "number" && Number.isFinite(rawTick) && rawTick >= 0) {
      tick = Math.min(100_000, Math.floor(rawTick));
      if (minute < 0) {
        minute = Math.min(150, Math.floor(tick / 60));
      }
    }
    if (minute < 0) minute = 0;

    const ev: SanitizedTacticalEvent = {
      id,
      minute,
      type: normalizedType,
      team: rawTeam,
    };
    if (second !== undefined) ev.second = second;
    if (tick !== undefined) ev.tick = tick;

    const rawPlayerId = getOwnProp(item, "playerId");
    if (typeof rawPlayerId === "string" && rawPlayerId.trim().length > 0) {
      const cleanedId = stripPromptInjection(rawPlayerId, 64);
      for (const p of cleanedId.matchedPatterns) matchedSet.add(p);
      if (cleanedId.sanitized) ev.playerId = cleanedId.sanitized;
    }

    const rawPlayerName = getOwnProp(item, "playerName");
    if (typeof rawPlayerName === "string" && rawPlayerName.trim().length > 0) {
      const cleanedName = stripPromptInjection(rawPlayerName, 64);
      for (const p of cleanedName.matchedPatterns) matchedSet.add(p);
      if (cleanedName.sanitized) ev.playerName = cleanedName.sanitized;
    }

    out.push(ev);
  }
  return out;
}

/**
 * Extracts and sanitizes structured matchday tactical telemetry from an untrusted
 * JSON object (supports both top-level fields and nested `context` fields).
 */
export function extractSanitizedTacticalTelemetry(
  primary: Record<string, unknown>,
  fallbackContext?: Record<string, unknown>,
): SanitizedTacticalTelemetry {
  const safePrimary = isPlainRecord(primary) ? primary : {};
  const safeFallback = isPlainRecord(fallbackContext) ? fallbackContext : undefined;
  const matchedSet = new Set<string>();
  const pick = (key: string): unknown => {
    const v = getOwnProp(safePrimary, key);
    if (v !== undefined) return v;
    return safeFallback ? getOwnProp(safeFallback, key) : undefined;
  };

  const formation = normalizeFormationString(pick("formation")) ?? "4-3-3";
  const opponentFormation = normalizeFormationString(pick("opponentFormation"));
  const players = sanitizePlayersList(pick("players"), matchedSet);
  const recentEvents = sanitizeRecentEventsList(
    pick("recentEvents") ?? pick("events"),
    matchedSet,
  );

  // Score can be passed as `{ home, away }` or flat `homeScore` / `awayScore`
  const rawScore = pick("score");
  let homeScore = 0;
  let awayScore = 0;
  if (isPlainRecord(rawScore)) {
    homeScore = clampFiniteInt(getOwnProp(rawScore, "home"), 0, 99, 0);
    awayScore = clampFiniteInt(getOwnProp(rawScore, "away"), 0, 99, 0);
  } else {
    homeScore = clampFiniteInt(pick("homeScore"), 0, 99, 0);
    awayScore = clampFiniteInt(pick("awayScore"), 0, 99, 0);
    if (homeScore === 0 && awayScore === 0 && recentEvents.length > 0) {
      homeScore = recentEvents.filter((e) => e.type === "GOAL" && e.team === "home").length;
      awayScore = recentEvents.filter((e) => e.type === "GOAL" && e.team === "away").length;
    }
  }

  const maxEventMinute = recentEvents.reduce((max, ev) => Math.max(max, ev.minute), 0);
  const rawMinute = pick("minute");
  const minute =
    rawMinute !== undefined
      ? clampFiniteInt(rawMinute, 0, 150, maxEventMinute)
      : maxEventMinute;

  const lang = normalizeLang(pick("lang") ?? pick("language"));
  const tactic = normalizeTacticString(pick("tactic"));

  const rawReplayRoot = pick("replayRoot");
  const replayRootValid = isValidReplayRoot(rawReplayRoot);
  const replayRoot = replayRootValid ? rawReplayRoot.toLowerCase() : null;

  const rawScale = pick("staminaScale");
  const staminaScale = rawScale === 100 || rawScale === 255 ? rawScale : undefined;

  const rawPlayerId = pick("player_id") ?? pick("playerId");
  let playerId: string | undefined;
  if (typeof rawPlayerId === "string" && rawPlayerId.trim().length > 0) {
    const cleaned = stripPromptInjection(rawPlayerId, 64);
    for (const p of cleaned.matchedPatterns) matchedSet.add(p);
    if (cleaned.sanitized) playerId = cleaned.sanitized;
  }

  const rawQuery = pick("query") ?? pick("userText");
  const queryClean = stripPromptInjection(typeof rawQuery === "string" ? rawQuery : "", 240);
  for (const p of queryClean.matchedPatterns) matchedSet.add(p);

  const preferDeterministic = pick("preferDeterministic") === true;

  return {
    formation,
    opponentFormation,
    players,
    recentEvents,
    score: { home: homeScore, away: awayScore },
    minute,
    lang,
    replayRoot,
    replayRootValid,
    tactic,
    staminaScale,
    playerId,
    query: queryClean.sanitized,
    preferDeterministic,
    sanitization: {
      promptInjectionStripped: matchedSet.size > 0,
      strippedPatterns: [...matchedSet],
    },
  };
}

/**
 * Validates `POST /api/noahai/commentary` payloads and strips prompt injections
 * and prototype-pollution vectors.
 */
export function validateNoahAiCommentaryPayload(
  body: unknown,
): Checked<SanitizedTacticalTelemetry> {
  if (!isPlainRecord(body)) {
    return { ok: false, error: "Request body must be a JSON object", statusCode: 400 };
  }
  const rawContext = getOwnProp(body, "context");
  const fallbackContext = isPlainRecord(rawContext) ? rawContext : undefined;
  const telemetry = extractSanitizedTacticalTelemetry(body, fallbackContext);
  return { ok: true, value: telemetry };
}

/**
 * Validates `POST /api/coach/chat` payloads, strips prototype-pollution keys from
 * `context`, strips prompt-injection patterns from `userText`, and extracts typed
 * matchday telemetry for deterministic coaching.
 */
export function validateCoachChatPayload(
  body: unknown,
): Checked<{
  userText: string;
  rawUserTextLength: number;
  promptInjectionStripped: boolean;
  strippedPatterns: string[];
  context: Record<string, unknown>;
  telemetry: SanitizedTacticalTelemetry;
}> {
  if (!isPlainRecord(body)) {
    return { ok: false, error: "Request body must be a JSON object", statusCode: 400 };
  }
  const rawUserText = getOwnProp(body, "userText");
  const rawContext = getOwnProp(body, "context");
  if (typeof rawUserText !== "string" || rawUserText.trim().length === 0) {
    return { ok: false, error: "userText must be a non-empty string", statusCode: 400 };
  }

  const trimmedRaw = rawUserText.trim();
  const injectionClean = stripPromptInjection(trimmedRaw, 240);
  const safeContext = isPlainRecord(rawContext)
    ? sanitizePlainObject(rawContext, { maxDepth: 2, maxKeys: 16, maxStringLength: 128 })
    : {};
  const telemetry = extractSanitizedTacticalTelemetry(
    body,
    isPlainRecord(rawContext) ? rawContext : undefined,
  );
  // Ensure combined sanitization flags capture userText stripping
  const combinedPatterns = new Set([
    ...injectionClean.matchedPatterns,
    ...telemetry.sanitization.strippedPatterns,
  ]);
  telemetry.query = injectionClean.sanitized;
  telemetry.sanitization = {
    promptInjectionStripped: combinedPatterns.size > 0,
    strippedPatterns: [...combinedPatterns],
  };

  return {
    ok: true,
    value: {
      userText: injectionClean.sanitized,
      rawUserTextLength: trimmedRaw.length,
      promptInjectionStripped: combinedPatterns.size > 0,
      strippedPatterns: [...combinedPatterns],
      context: safeContext,
      telemetry,
    },
  };
}

function parseStrictPositiveInt(raw: unknown): number | null {
  if (typeof raw === "number") {
    return Number.isSafeInteger(raw) ? raw : null;
  }
  if (typeof raw === "string") {
    const trimmed = raw.trim();
    if (!DECIMAL_INT_PATTERN.test(trimmed)) return null;
    const parsed = Number(trimmed);
    return Number.isSafeInteger(parsed) ? parsed : null;
  }
  return null;
}

/**
 * Validates `POST /api/solana/jupiter/quote` payloads.
 */
export function validateJupiterQuotePayload(
  body: unknown,
): Checked<{
  inputMint: string;
  outputMint: string;
  amount: number;
  slippageBps: number;
}> {
  if (!isPlainRecord(body)) {
    return { ok: false, error: "Request body must be a JSON object", statusCode: 400 };
  }
  const inputMint = getOwnProp(body, "inputMint");
  const outputMint = getOwnProp(body, "outputMint");
  const amount = getOwnProp(body, "amount");
  const rawSlippage = getOwnProp(body, "slippageBps");
  const slippageBps = rawSlippage === undefined ? 50 : rawSlippage;

  let validInputMint: string;
  let validOutputMint: string;
  try {
    validInputMint = validatePublicKey(inputMint, "inputMint").toBase58();
    validOutputMint = validatePublicKey(outputMint, "outputMint").toBase58();
  } catch (err: any) {
    return { ok: false, error: err?.message || "Invalid mint public key", statusCode: 400 };
  }

  if (validInputMint === validOutputMint) {
    return { ok: false, error: "inputMint and outputMint must differ", statusCode: 400 };
  }

  const parsedAmount = parseStrictPositiveInt(amount);
  if (parsedAmount === null || parsedAmount <= 0 || parsedAmount > Number.MAX_SAFE_INTEGER) {
    return {
      ok: false,
      error: "amount must be a positive integer in base units",
      statusCode: 400,
    };
  }

  const parsedSlippage = parseStrictPositiveInt(slippageBps);
  if (parsedSlippage === null || parsedSlippage < 1 || parsedSlippage > 5000) {
    return {
      ok: false,
      error: "slippageBps must be an integer between 1 and 5000",
      statusCode: 400,
    };
  }

  return {
    ok: true,
    value: {
      inputMint: validInputMint,
      outputMint: validOutputMint,
      amount: parsedAmount,
      slippageBps: parsedSlippage,
    },
  };
}

function hasAuthorityAtSign(trimmedUrl: string): boolean {
  const schemeEnd = trimmedUrl.indexOf("://");
  if (schemeEnd === -1) return false;
  const rest = trimmedUrl.slice(schemeEnd + 3);
  const authorityEnd = rest.search(/[/?#]/);
  const authority = authorityEnd === -1 ? rest : rest.slice(0, authorityEnd);
  return authority.includes("@");
}

function isBlockedPrivateIpv4(octets: [number, number, number, number]): boolean {
  const [a, b, c] = octets;
  if (a === 0) return true; // 0.0.0.0/8 unspecified
  if (a === 10) return true; // 10.0.0.0/8 RFC1918
  if (a === 100 && b >= 64 && b <= 127) return true; // 100.64.0.0/10 CGNAT / Alibaba IMDS
  if (a === 127) return true; // 127.0.0.0/8 loopback (handled explicitly before this check)
  if (a === 169 && b === 254) return true; // 169.254.0.0/16 link-local / cloud IMDS
  if (a === 172 && b >= 16 && b <= 31) return true; // 172.16.0.0/12 RFC1918
  if (a === 192 && b === 0 && (c === 0 || c === 2)) return true; // 192.0.0.0/24 IETF, 192.0.2.0/24 TEST-NET-1
  if (a === 192 && b === 168) return true; // 192.168.0.0/16 RFC1918
  if (a === 198 && (b === 18 || b === 19)) return true; // 198.18.0.0/15 benchmarking
  if (a === 198 && b === 51 && c === 100) return true; // 198.51.100.0/24 TEST-NET-2
  if (a === 203 && b === 0 && c === 113) return true; // 203.0.113.0/24 TEST-NET-3
  if (a >= 224) return true; // multicast & reserved
  return false;
}

function ipv4FromHexWords(hiHex: string, loHex: string): [number, number, number, number] {
  const hi = parseInt(hiHex, 16);
  const lo = parseInt(loHex, 16);
  return [(hi >> 8) & 0xff, hi & 0xff, (lo >> 8) & 0xff, lo & 0xff];
}

function parseIpv4Octets(host: string): [number, number, number, number] | null {
  const m = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec(host);
  if (!m) return null;
  const nums = [Number(m[1]), Number(m[2]), Number(m[3]), Number(m[4])];
  if (nums.some((n) => n < 0 || n > 255)) return null;
  return nums as [number, number, number, number];
}

function isBlockedPrivateOrMetadataIp(normalizedHost: string): boolean {
  const ipv4 = parseIpv4Octets(normalizedHost);
  if (ipv4) {
    return isBlockedPrivateIpv4(ipv4);
  }

  const unbracketed =
    normalizedHost.startsWith("[") && normalizedHost.endsWith("]")
      ? normalizedHost.slice(1, -1)
      : normalizedHost;

  if (!unbracketed.includes(":")) return false;

  if (BLOCKED_METADATA_HOSTS.has(unbracketed)) return true;
  if (unbracketed === "::" || unbracketed === "0:0:0:0:0:0:0:0") return true;

  // IPv4-mapped IPv6 in hex form (Node WHATWG URL normalizes ::ffff:169.254.169.254 -> ::ffff:a9fe:a9fe)
  const mappedHex = /^::ffff:([0-9a-f]{1,4}):([0-9a-f]{1,4})$/i.exec(unbracketed);
  if (mappedHex) {
    const hi = parseInt(mappedHex[1], 16);
    const lo = parseInt(mappedHex[2], 16);
    return isBlockedPrivateIpv4([(hi >> 8) & 0xff, hi & 0xff, (lo >> 8) & 0xff, lo & 0xff]);
  }
  const mappedDot = /^::ffff:(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})$/i.exec(unbracketed);
  if (mappedDot) {
    const octets = parseIpv4Octets(mappedDot[1]);
    if (octets) return isBlockedPrivateIpv4(octets);
  }

  // Deprecated IPv4-compatible IPv6 (::/96, e.g. [::169.254.169.254] -> ::a9fe:a9fe),
  // SIIT IPv4-translated (::ffff:0:0/96), and NAT64 prefixes (64:ff9b::/96 & 64:ff9b:1::/48)
  // embed an IPv4 target in the low 32 bits; on dual-stack/NAT64 gateways they can route to IMDS/RFC1918.
  const compatHex = /^(?:::|::ffff:0:|64:ff9b::|64:ff9b:1::)([0-9a-f]{1,4}):([0-9a-f]{1,4})$/i.exec(unbracketed);
  if (compatHex) {
    return isBlockedPrivateIpv4(ipv4FromHexWords(compatHex[1], compatHex[2]));
  }
  const compatDot = /^(?:::|::ffff:0:|64:ff9b::|64:ff9b:1::)(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})$/i.exec(unbracketed);
  if (compatDot) {
    const octets = parseIpv4Octets(compatDot[1]);
    if (octets) return isBlockedPrivateIpv4(octets);
  }
  // 6to4 (2002::/16) embeds the IPv4 relay target in groups 2-3.
  const sixToFour = /^2002:([0-9a-f]{1,4}):([0-9a-f]{1,4})(?::|$)/i.exec(unbracketed);
  if (sixToFour) {
    if (isBlockedPrivateIpv4(ipv4FromHexWords(sixToFour[1], sixToFour[2]))) return true;
  }

  // IPv6 ULA (fc00::/7 -> fc.. or fd..), link-local (fe80::/10 -> fe8..feb), multicast (ff00::/8)
  const firstGroup = unbracketed.split(":")[0] || "0";
  const firstWord = parseInt(firstGroup, 16);
  if (Number.isFinite(firstWord)) {
    if ((firstWord & 0xfe00) === 0xfc00) return true; // fc00::/7 ULA (incl. AWS fd00:ec2::254)
    if ((firstWord & 0xffc0) === 0xfe80) return true; // fe80::/10 link-local
    if ((firstWord & 0xff00) === 0xff00) return true; // ff00::/8 multicast
  }

  return false;
}

/**
 * Validates outbound alert webhook URLs to prevent SSRF to cloud metadata,
 * RFC1918/private/link-local IPs, IPv4-mapped IPv6, or non-HTTP schemes.
 */
export function validateAlertWebhookUrl(rawUrl: string): Checked<string> {
  if (typeof rawUrl !== "string" || rawUrl.trim().length === 0) {
    return { ok: false, error: "Webhook URL is empty" };
  }
  if (CONTROL_OR_BACKSLASH_RE.test(rawUrl)) {
    return { ok: false, error: "Webhook URL must not contain control characters or backslashes" };
  }
  const trimmed = rawUrl.trim();
  if (hasAuthorityAtSign(trimmed)) {
    return { ok: false, error: "Webhook URL must not include embedded credentials" };
  }
  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    return { ok: false, error: "Webhook URL is malformed" };
  }

  if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
    return { ok: false, error: `Unsupported webhook protocol: ${parsed.protocol}` };
  }

  if (parsed.username || parsed.password) {
    return { ok: false, error: "Webhook URL must not include embedded credentials" };
  }

  const host = parsed.hostname.toLowerCase().replace(/\.+$/, "");
  if (!host) {
    return { ok: false, error: "Webhook URL has empty hostname" };
  }

  if (BLOCKED_METADATA_HOSTS.has(host)) {
    return { ok: false, error: `Blocked metadata host: ${host}` };
  }

  const isLoopback = LOOPBACK_URL_HOSTS.has(host);
  if (!isLoopback && isBlockedPrivateOrMetadataIp(host)) {
    return { ok: false, error: `Blocked private or metadata IP host: ${host}` };
  }

  if (!isLoopback && parsed.protocol !== "https:") {
    return { ok: false, error: "Remote webhook URLs must use https://" };
  }

  return { ok: true, value: trimmed };
}

function collectHeaderValues(
  headers: Record<string, string | string[] | undefined>,
  lowerName: string,
): string[] {
  const values: string[] = [];
  if (!headers || typeof headers !== "object") return values;
  for (const key of Object.keys(headers)) {
    if (key.toLowerCase() !== lowerName) continue;
    const raw = getOwnProp(headers as Record<string, unknown>, key);
    if (typeof raw === "string") {
      if (raw.trim().length > 0) values.push(raw.trim());
    } else if (Array.isArray(raw)) {
      for (const entry of raw) {
        if (typeof entry === "string" && entry.trim().length > 0) {
          values.push(entry.trim());
        }
      }
    }
  }
  return values;
}

/**
 * Checks authorization for sensitive state-mutating ops/marketing endpoints.
 * - If `GOALCHAIN_OPS_API_KEY` is configured, requires a constant-time match in
 *   `x-api-key` or `Authorization: Bearer <key>`, rejecting duplicate/conflicting auth headers.
 * - If `GOALCHAIN_OPS_API_KEY` is unset, fails closed in production (`NODE_ENV=production`)
 *   and allows only direct, non-proxied loopback socket requests in local development
 *   (denying requests carrying `X-Forwarded-For` / `X-Real-IP` / `Forwarded`).
 */
export function isAuthorizedOpsRequest(
  headers: Record<string, string | string[] | undefined>,
  remoteAddress: string | undefined,
  env: Record<string, string | undefined> = process.env,
): { authorized: boolean; reason: string } {
  const configuredKey = env.GOALCHAIN_OPS_API_KEY?.trim();

  const apiKeyValues = collectHeaderValues(headers, "x-api-key");
  const authValues = collectHeaderValues(headers, "authorization");

  if (apiKeyValues.length > 1 || authValues.length > 1) {
    return { authorized: false, reason: "ambiguous_auth_headers" };
  }

  const headerKey = apiKeyValues[0];
  const authHeader = authValues[0];
  const bearerKey =
    authHeader && /^Bearer\s+(\S+)$/i.test(authHeader)
      ? authHeader.replace(/^Bearer\s+/i, "").trim()
      : undefined;

  if (headerKey && bearerKey && !safeEqualStrings(headerKey, bearerKey)) {
    return { authorized: false, reason: "conflicting_auth_headers" };
  }

  const suppliedKey = headerKey || bearerKey;

  if (configuredKey) {
    if (!suppliedKey) {
      return { authorized: false, reason: "missing_ops_api_key" };
    }
    if (!safeEqualStrings(suppliedKey, configuredKey)) {
      return { authorized: false, reason: "invalid_ops_api_key" };
    }
    return { authorized: true, reason: "api_key_verified" };
  }

  if (isProductionEnv(env)) {
    return { authorized: false, reason: "ops_api_key_required_in_production" };
  }

  // Never allow loopback dev bypass when forwarding headers indicate a reverse proxy
  const hasProxyHeader = PROXY_FORWARDING_HEADERS.some(
    (name) => collectHeaderValues(headers, name).length > 0,
  );
  if (hasProxyHeader) {
    return { authorized: false, reason: "proxied_request_requires_ops_key" };
  }

  const normalizedAddr = (remoteAddress || "").trim().toLowerCase();
  if (LOOPBACK_SOCKET_IPS.has(normalizedAddr)) {
    return { authorized: true, reason: "loopback_dev_allowed" };
  }

  return { authorized: false, reason: "non_loopback_without_ops_key" };
}

/**
 * Parses configured CORS origins with safe GoalChain Play devnet defaults.
 * Rejects wildcard `*`, `null`, and malformed non-HTTP(S) origins.
 */
export function getAllowedCorsOrigins(
  env: Record<string, string | undefined> = process.env,
): Set<string> {
  const defaults = [
    "https://play.goalworld.fun",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
  ];
  const extra = (env.CORS_ALLOWED_ORIGINS || "")
    .split(",")
    .map((o) => o.trim())
    .filter((o) => o.length > 0 && o !== "*" && o.toLowerCase() !== "null")
    .map((o) => {
      try {
        const parsed = new URL(o);
        if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return "";
        return parsed.origin;
      } catch {
        return "";
      }
    })
    .filter(Boolean);
  return new Set([...defaults, ...extra]);
}

export interface RateLimiterOptions {
  windowMs?: number;
  maxRequests?: number;
  maxEntries?: number;
  trustProxy?: boolean;
  now?: () => number;
}

export interface RateLimitCheckResult {
  allowed: boolean;
  remaining: number;
  resetAt: number;
  retryAfterSec: number;
}

interface RateLimitBucket {
  count: number;
  resetAt: number;
}

/**
 * Creates a bounded-memory fixed-window rate limiter safe against map exhaustion
 * and `X-Forwarded-For` IP spoofing (defaults strictly to TCP socket remoteAddress).
 */
export function createBoundedRateLimiter(options: RateLimiterOptions = {}) {
  const rawWindow = options.windowMs ?? 60_000;
  const windowMs =
    Number.isFinite(rawWindow) && rawWindow > 0
      ? Math.min(3_600_000, Math.max(100, Math.floor(rawWindow)))
      : 60_000;

  const rawMaxReq = options.maxRequests ?? 60;
  const maxRequests =
    Number.isFinite(rawMaxReq) && rawMaxReq >= 1
      ? Math.min(10_000, Math.floor(rawMaxReq))
      : 60;

  const rawMaxEntries = options.maxEntries ?? 2048;
  const maxEntries =
    Number.isFinite(rawMaxEntries) && rawMaxEntries >= 1
      ? Math.min(50_000, Math.floor(rawMaxEntries))
      : 2048;

  const trustProxy = Boolean(options.trustProxy);
  const nowFn = options.now ?? (() => Date.now());
  const buckets = new Map<string, RateLimitBucket>();
  // Full expired-entry sweeps are O(n); throttle them so a flood of unique keys against a
  // saturated map cannot turn every request into a 50k-entry scan (CPU amplification DoS).
  const pruneIntervalMs = Math.max(1_000, Math.floor(windowMs / 4));
  let lastPruneAt = Number.NEGATIVE_INFINITY;

  function safeNow(): number {
    let value: number;
    try {
      value = nowFn();
    } catch {
      value = Number.NaN;
    }
    // A NaN/Infinity clock would make `resetAt > now` always false, silently disabling limits.
    return Number.isFinite(value) ? value : Date.now();
  }

  function pruneExpired(currentNow: number): void {
    lastPruneAt = currentNow;
    for (const [k, entry] of buckets.entries()) {
      if (entry.resetAt <= currentNow) {
        buckets.delete(k);
      }
    }
  }

  function check(rawKey: string): RateLimitCheckResult {
    const key = normalizeRateLimitKey(rawKey);
    const currentNow = safeNow();
    const existing = buckets.get(key);

    if (existing && existing.resetAt > currentNow) {
      if (existing.count >= maxRequests) {
        const retryAfterSec = Math.max(1, Math.ceil((existing.resetAt - currentNow) / 1000));
        return {
          allowed: false,
          remaining: 0,
          resetAt: existing.resetAt,
          retryAfterSec,
        };
      }
      existing.count += 1;
      // Refresh LRU insertion order
      buckets.delete(key);
      buckets.set(key, existing);
      return {
        allowed: true,
        remaining: Math.max(0, maxRequests - existing.count),
        resetAt: existing.resetAt,
        retryAfterSec: 0,
      };
    }

    if (existing) {
      buckets.delete(key);
    }

    if (buckets.size >= maxEntries) {
      if (currentNow - lastPruneAt >= pruneIntervalMs) {
        pruneExpired(currentNow);
      }
      while (buckets.size >= maxEntries) {
        const oldestKey = buckets.keys().next().value;
        if (oldestKey === undefined) break;
        buckets.delete(oldestKey);
      }
    }

    const resetAt = currentNow + windowMs;
    buckets.set(key, { count: 1, resetAt });
    return {
      allowed: true,
      remaining: Math.max(0, maxRequests - 1),
      resetAt,
      retryAfterSec: 0,
    };
  }

  function resolveClientKey(req: Request): string {
    if (trustProxy) {
      // Only the RIGHT-most X-Forwarded-For hop is appended by our own (single) trusted
      // reverse proxy; every hop to its left is client-controlled and trivially spoofable.
      const xffValues = collectHeaderValues(
        req.headers as Record<string, string | string[] | undefined>,
        "x-forwarded-for",
      );
      const hops = xffValues
        .join(",")
        .split(",")
        .map((hop) => hop.trim())
        .filter((hop) => hop.length > 0);
      const lastHop = hops[hops.length - 1];
      if (lastHop) return lastHop;
    }
    return req.socket?.remoteAddress || "unknown";
  }

  function middleware(req: Request, res: Response, next: NextFunction) {
    const result = check(resolveClientKey(req));
    res.setHeader("X-RateLimit-Limit", String(maxRequests));
    res.setHeader("X-RateLimit-Remaining", String(result.remaining));
    if (!result.allowed) {
      res.setHeader("Retry-After", String(result.retryAfterSec));
      return res.status(429).json({
        error: "Rate limit exceeded",
        retryAfterSec: result.retryAfterSec,
      });
    }
    return next();
  }

  return {
    check,
    middleware,
    resolveClientKey,
    size: () => buckets.size,
    clear: () => buckets.clear(),
    maxEntries,
    maxRequests,
    windowMs,
  };
}
