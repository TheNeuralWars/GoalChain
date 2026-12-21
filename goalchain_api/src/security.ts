import crypto from "crypto";
import path from "path";
import { validatePublicKey } from "@goalchain/sdk";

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
const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
const LOOPBACK_IPS = new Set(["127.0.0.1", "::1", "::ffff:127.0.0.1", "localhost"]);
const BLOCKED_METADATA_HOSTS = new Set([
  "169.254.169.254",
  "169.254.170.2",
  "metadata.google.internal",
  "metadata.goog",
  "100.100.100.200",
]);

/**
 * Deterministic canonical JSON serialization with lexicographically sorted object keys.
 */
export function canonicalJson(obj: unknown): string {
  if (obj === null || obj === undefined) return "null";
  if (typeof obj !== "object") return JSON.stringify(obj);
  if (Array.isArray(obj)) {
    return "[" + obj.map(canonicalJson).join(",") + "]";
  }
  const record = obj as Record<string, unknown>;
  const keys = Object.keys(record).sort();
  return (
    "{" +
    keys
      .filter((k) => record[k] !== undefined)
      .map((k) => JSON.stringify(k) + ":" + canonicalJson(record[k]))
      .join(",") +
    "}"
  );
}

/**
 * Constant-time string comparison that never throws on length mismatch.
 */
export function safeEqualStrings(a: string, b: string): boolean {
  const bufA = Buffer.from(a, "utf8");
  const bufB = Buffer.from(b, "utf8");
  if (bufA.length !== bufB.length) return false;
  return crypto.timingSafeEqual(bufA, bufB);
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
  if (!childFilename || childFilename.includes("\0")) return null;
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
  if (!body || typeof body !== "object") {
    return { ok: false, error: "Request body must be a JSON object", statusCode: 400 };
  }
  const { wallet, email } = body as Record<string, unknown>;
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

/**
 * Validates `POST /api/coach/chat` payloads.
 */
export function validateCoachChatPayload(
  body: unknown,
): Checked<{ userText: string; context: Record<string, unknown> }> {
  if (!body || typeof body !== "object") {
    return { ok: false, error: "Request body must be a JSON object", statusCode: 400 };
  }
  const { userText, context } = body as Record<string, unknown>;
  if (typeof userText !== "string" || userText.trim().length === 0) {
    return { ok: false, error: "userText must be a non-empty string", statusCode: 400 };
  }
  const safeContext =
    context && typeof context === "object" && !Array.isArray(context)
      ? (context as Record<string, unknown>)
      : {};

  return { ok: true, value: { userText: userText.trim(), context: safeContext } };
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
  if (!body || typeof body !== "object") {
    return { ok: false, error: "Request body must be a JSON object", statusCode: 400 };
  }
  const { inputMint, outputMint, amount, slippageBps = 50 } = body as Record<string, unknown>;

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

  const parsedAmount = typeof amount === "string" ? Number(amount) : amount;
  if (
    typeof parsedAmount !== "number" ||
    !Number.isFinite(parsedAmount) ||
    !Number.isInteger(parsedAmount) ||
    parsedAmount <= 0 ||
    parsedAmount > Number.MAX_SAFE_INTEGER
  ) {
    return {
      ok: false,
      error: "amount must be a positive integer in base units",
      statusCode: 400,
    };
  }

  const parsedSlippage = typeof slippageBps === "string" ? Number(slippageBps) : slippageBps;
  if (
    typeof parsedSlippage !== "number" ||
    !Number.isFinite(parsedSlippage) ||
    !Number.isInteger(parsedSlippage) ||
    parsedSlippage < 1 ||
    parsedSlippage > 5000
  ) {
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

/**
 * Validates outbound alert webhook URLs to prevent SSRF to cloud metadata or non-HTTP schemes.
 */
export function validateAlertWebhookUrl(rawUrl: string): Checked<string> {
  if (typeof rawUrl !== "string" || rawUrl.trim().length === 0) {
    return { ok: false, error: "Webhook URL is empty" };
  }
  const trimmed = rawUrl.trim();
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

  const host = parsed.hostname.toLowerCase();
  if (BLOCKED_METADATA_HOSTS.has(host)) {
    return { ok: false, error: `Blocked metadata host: ${host}` };
  }

  const isLoopback = LOOPBACK_IPS.has(host) || host === "[::1]";
  if (!isLoopback && parsed.protocol !== "https:") {
    return { ok: false, error: "Remote webhook URLs must use https://" };
  }

  return { ok: true, value: trimmed };
}

/**
 * Checks authorization for sensitive state-mutating ops/marketing endpoints.
 * - If `GOALCHAIN_OPS_API_KEY` is configured, requires a constant-time match in
 *   `x-api-key` or `Authorization: Bearer <key>`.
 * - If `GOALCHAIN_OPS_API_KEY` is unset, fails closed in production (`NODE_ENV=production`)
 *   and allows only loopback requests in local development unless explicitly disabled.
 */
export function isAuthorizedOpsRequest(
  headers: Record<string, string | string[] | undefined>,
  remoteAddress: string | undefined,
  env: Record<string, string | undefined> = process.env,
): { authorized: boolean; reason: string } {
  const configuredKey = env.GOALCHAIN_OPS_API_KEY?.trim();

  const rawApiKey = headers["x-api-key"];
  const headerKey = Array.isArray(rawApiKey) ? rawApiKey[0] : rawApiKey;

  const rawAuth = headers["authorization"];
  const authHeader = Array.isArray(rawAuth) ? rawAuth[0] : rawAuth;
  const bearerKey =
    authHeader && /^Bearer\s+(.+)$/i.test(authHeader.trim())
      ? authHeader.trim().replace(/^Bearer\s+/i, "")
      : undefined;

  const suppliedKey = headerKey?.trim() || bearerKey?.trim();

  if (configuredKey) {
    if (!suppliedKey) {
      return { authorized: false, reason: "missing_ops_api_key" };
    }
    if (!safeEqualStrings(suppliedKey, configuredKey)) {
      return { authorized: false, reason: "invalid_ops_api_key" };
    }
    return { authorized: true, reason: "api_key_verified" };
  }

  if (env.NODE_ENV === "production") {
    return { authorized: false, reason: "ops_api_key_required_in_production" };
  }

  const normalizedAddr = (remoteAddress || "").trim().toLowerCase();
  if (LOOPBACK_IPS.has(normalizedAddr)) {
    return { authorized: true, reason: "loopback_dev_allowed" };
  }

  return { authorized: false, reason: "non_loopback_without_ops_key" };
}

/**
 * Parses configured CORS origins with safe GoalChain Play devnet defaults.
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
    .map((o) => o.trim().replace(/\/$/, ""))
    .filter(Boolean);
  return new Set([...defaults, ...extra]);
}
