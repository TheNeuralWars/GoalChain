/**
 * Retry and timeout utilities for resilient network/RPC calls.
 */

export interface RetryOptions {
  maxRetries: number;
  baseDelayMs: number;
  maxDelayMs: number;
  retryableStatusCodes?: number[];
  shouldRetry?: (error: unknown) => boolean;
  onRetry?: (attempt: number, error: Error) => void;
  signal?: AbortSignal | null;
}

export interface FetchTimeoutOptions {
  timeoutMs?: number;
  signal?: AbortSignal | null;
}

/**
 * Typed timeout error thrown by `fetchWithTimeout` when the timeout expires.
 * Marked with `code = 'ETIMEDOUT'` so `isRetryableError` treats timeouts as retryable,
 * while external `AbortSignal` cancellations remain non-retryable `AbortError`s.
 */
export class RequestTimeoutError extends Error {
  public readonly code = 'ETIMEDOUT';
  public readonly timeoutMs: number;

  constructor(timeoutMs: number) {
    super(`Request timeout after ${timeoutMs}ms`);
    this.name = 'TimeoutError';
    this.timeoutMs = timeoutMs;
  }
}

/**
 * Typed HTTP status error allowing retry wrappers to retry transient 429/5xx responses.
 */
export class RetryableHttpError extends Error {
  public readonly status: number;
  public readonly response: Response;

  constructor(response: Response) {
    super(`HTTP ${response.status}: ${response.statusText || 'Retryable response'}`);
    this.name = 'RetryableHttpError';
    this.status = response.status;
    this.response = response;
  }
}

const DEFAULT_RETRY_STATUS_CODES: readonly number[] = [408, 429, 500, 502, 503, 504];

const DEFAULT_RETRY_OPTIONS: RetryOptions = {
  maxRetries: 3,
  baseDelayMs: 1000,
  maxDelayMs: 10000,
  retryableStatusCodes: [...DEFAULT_RETRY_STATUS_CODES],
};

const DEFAULT_TIMEOUT_MS = 10000;
const MAX_SAFE_TIMEOUT_MS = 2_147_483_647; // Max 32-bit signed setTimeout delay
const MAX_RETRIES_CAP = 50;

const RETRYABLE_NETWORK_CODES = new Set([
  'ENOTFOUND',
  'ECONNREFUSED',
  'ECONNRESET',
  'ETIMEDOUT',
  'ENETUNREACH',
  'EAI_AGAIN',
  'UND_ERR_CONNECT_TIMEOUT',
  'UND_ERR_HEADERS_TIMEOUT',
]);

function isRetryableErrorInternal(
  error: unknown,
  retryableStatusCodes: readonly number[],
  seen: Set<unknown>,
): boolean {
  if (error && typeof error === 'object') {
    if (seen.has(error)) {
      return false;
    }
    seen.add(error);
  }

  if (error instanceof RequestTimeoutError) {
    return true;
  }
  if (
    (typeof DOMException !== 'undefined' &&
      error instanceof DOMException &&
      error.name === 'AbortError') ||
    (error instanceof Error && error.name === 'AbortError')
  ) {
    // Aborted requests are not retryable (intentional caller cancellation)
    return false;
  }
  if (error instanceof TypeError && error.message.toLowerCase().includes('fetch')) {
    // Network errors (e.g., connection refused, DNS failure)
    return true;
  }
  if (typeof Response !== 'undefined' && error instanceof Response) {
    return retryableStatusCodes.includes(error.status);
  }
  if (error && typeof error === 'object' && 'status' in error) {
    const status = (error as { status: unknown }).status;
    if (typeof status === 'number') {
      return retryableStatusCodes.includes(status);
    }
  }
  if (error && typeof error === 'object' && 'code' in error) {
    const code = (error as { code: unknown }).code;
    if (typeof code === 'string' && RETRYABLE_NETWORK_CODES.has(code)) {
      return true;
    }
  }
  if (error && typeof error === 'object' && 'cause' in error) {
    const cause = (error as { cause: unknown }).cause;
    if (cause && cause !== error) {
      return isRetryableErrorInternal(cause, retryableStatusCodes, seen);
    }
  }
  return false;
}

/**
 * Normalizes caller-supplied retryable status codes to a frozen list of integer HTTP codes.
 * Guards against untyped JS callers passing a string (`"429"` would otherwise make
 * `String.prototype.includes` coerce and match `4`, `42`, `29`...), `null`, or junk entries.
 */
function sanitizeStatusCodes(value: unknown): readonly number[] {
  if (value === undefined || value === null) return DEFAULT_RETRY_STATUS_CODES;
  if (!Array.isArray(value)) return DEFAULT_RETRY_STATUS_CODES;
  return Object.freeze(
    value.filter(
      (code): code is number =>
        typeof code === 'number' && Number.isInteger(code) && code >= 100 && code <= 599,
    ),
  );
}

/**
 * Determines if an error is retryable.
 * Respects custom `retryableStatusCodes` when provided and guards against circular `.cause` graphs.
 */
export function isRetryableError(
  error: unknown,
  retryableStatusCodes: readonly number[] = DEFAULT_RETRY_STATUS_CODES,
): boolean {
  return isRetryableErrorInternal(error, sanitizeStatusCodes(retryableStatusCodes), new Set());
}

function sanitizeDelayMs(value: number | undefined, fallback: number): number {
  if (value === undefined || typeof value !== 'number' || !Number.isFinite(value)) {
    return fallback;
  }
  if (value <= 0) return 0;
  return Math.min(value, MAX_SAFE_TIMEOUT_MS);
}

function sanitizeMaxRetries(value: number | undefined, fallback: number): number {
  if (value === undefined) return fallback;
  if (typeof value !== 'number' || !Number.isFinite(value) || value <= 0) {
    return 0;
  }
  return Math.min(Math.floor(value), MAX_RETRIES_CAP);
}

/**
 * Computes a guaranteed finite, non-negative backoff delay in `[0, maxDelayMs]`
 * safely handling `NaN`, negative, zero, and exponential-overflow inputs.
 */
export function computeBackoffDelay(
  attempt: number,
  baseDelayMs: number,
  maxDelayMs: number,
  randomFn: () => number = Math.random,
): number {
  const safeBase = sanitizeDelayMs(baseDelayMs, DEFAULT_RETRY_OPTIONS.baseDelayMs);
  const safeMax = sanitizeDelayMs(
    maxDelayMs,
    Math.max(safeBase, DEFAULT_RETRY_OPTIONS.maxDelayMs),
  );
  const effectiveBase = Math.min(safeBase, safeMax);
  if (effectiveBase === 0 || safeMax === 0) {
    return 0;
  }

  const safeAttempt = Number.isFinite(attempt) && attempt > 0 ? Math.min(Math.floor(attempt), 53) : 0;
  const expDelay = Math.min(safeMax, effectiveBase * Math.pow(2, safeAttempt));
  const jitterCap = Math.min(effectiveBase, 1000);
  const rawRand = randomFn();
  const unitRand = Number.isFinite(rawRand) ? Math.min(1, Math.max(0, rawRand)) : 0;
  return Math.min(expDelay + unitRand * jitterCap, safeMax);
}

function createAbortError(reason?: unknown): Error {
  if (reason instanceof Error) return reason;
  if (typeof DOMException !== 'undefined') {
    return new DOMException(
      typeof reason === 'string' ? reason : 'The operation was aborted.',
      'AbortError',
    );
  }
  const err = new Error(typeof reason === 'string' ? reason : 'The operation was aborted.');
  err.name = 'AbortError';
  return err;
}

/**
 * Abort-aware sleep utility for backoff delays (zero listener/timer leaks).
 */
function sleep(ms: number, signal?: AbortSignal | null): Promise<void> {
  if (signal?.aborted) {
    return Promise.reject(createAbortError(signal.reason));
  }
  const safeMs = sanitizeDelayMs(ms, 0);
  if (safeMs <= 0) {
    return Promise.resolve();
  }
  return new Promise((resolve, reject) => {
    const onAbort = () => {
      clearTimeout(timer);
      reject(createAbortError(signal?.reason));
    };
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', onAbort);
      resolve();
    }, safeMs);
    if (signal) {
      signal.addEventListener('abort', onAbort, { once: true });
    }
  });
}

/**
 * Generic retry wrapper with exponential backoff, proportional jitter,
 * NaN/negative/overflow sanitization, and optional AbortSignal cancellation.
 */
export async function retryWithBackoff<T>(
  fn: () => Promise<T>,
  options: Partial<RetryOptions> = {},
): Promise<T> {
  const maxRetries = sanitizeMaxRetries(options.maxRetries, DEFAULT_RETRY_OPTIONS.maxRetries);
  const baseDelayMs = sanitizeDelayMs(options.baseDelayMs, DEFAULT_RETRY_OPTIONS.baseDelayMs);
  const maxDelayMs = sanitizeDelayMs(
    options.maxDelayMs,
    Math.max(baseDelayMs, DEFAULT_RETRY_OPTIONS.maxDelayMs),
  );
  const retryableStatusCodes = sanitizeStatusCodes(options.retryableStatusCodes);
  const shouldRetry =
    typeof options.shouldRetry === 'function'
      ? options.shouldRetry
      : (err: unknown) => isRetryableError(err, retryableStatusCodes);
  const onRetry = typeof options.onRetry === 'function' ? options.onRetry : undefined;
  const signal = options.signal;

  let lastError: unknown;

  for (let attempt = 0; attempt <= maxRetries; attempt++) {
    if (signal?.aborted) {
      throw createAbortError(signal.reason);
    }

    try {
      return await fn();
    } catch (error) {
      lastError = error;

      // Don't retry on the last attempt
      if (attempt === maxRetries) {
        break;
      }

      // Check if error is retryable. A throwing predicate must never mask the original
      // failure: treat it as non-retryable and surface the real error.
      let retryable = false;
      try {
        retryable = Boolean(shouldRetry(error));
      } catch {
        retryable = false;
      }
      if (!retryable) {
        throw error;
      }

      const delay = computeBackoffDelay(attempt, baseDelayMs, maxDelayMs);

      // Observability hook only: a throwing onRetry must not abort the retry loop.
      try {
        onRetry?.(attempt + 1, error instanceof Error ? error : new Error(String(error)));
      } catch {
        /* swallow hook errors */
      }

      await sleep(delay, signal);
    }
  }

  throw lastError;
}

/**
 * Fetch with timeout using AbortController.
 * Properly cleans up external AbortSignal listeners and distinguishes
 * timeout errors (retryable) from caller-triggered cancellations (non-retryable).
 */
export async function fetchWithTimeout(
  url: string | URL | Request,
  options: RequestInit & FetchTimeoutOptions = {},
): Promise<Response> {
  const { timeoutMs = DEFAULT_TIMEOUT_MS, signal, ...fetchOptions } = options;

  if (!Number.isFinite(timeoutMs) || timeoutMs <= 0 || timeoutMs > MAX_SAFE_TIMEOUT_MS) {
    throw new RangeError(
      `timeoutMs must be a positive finite number <= ${MAX_SAFE_TIMEOUT_MS} (got ${timeoutMs})`,
    );
  }

  if (signal?.aborted) {
    throw createAbortError(signal.reason);
  }

  const controller = new AbortController();
  let timedOut = false;

  const timeoutId = setTimeout(() => {
    timedOut = true;
    controller.abort(new RequestTimeoutError(timeoutMs));
  }, timeoutMs);

  const onExternalAbort = () => {
    controller.abort(signal?.reason);
  };

  if (signal) {
    signal.addEventListener('abort', onExternalAbort, { once: true });
  }

  try {
    return await fetch(url, {
      ...fetchOptions,
      signal: controller.signal,
    });
  } catch (error) {
    if (timedOut) {
      throw new RequestTimeoutError(timeoutMs);
    }
    if (signal?.aborted) {
      throw createAbortError(signal.reason);
    }
    throw error;
  } finally {
    clearTimeout(timeoutId);
    if (signal) {
      signal.removeEventListener('abort', onExternalAbort);
    }
  }
}

/**
 * Fetch with timeout AND retry on retryable HTTP status codes (408/429/5xx) and network/timeout errors.
 * Unlike wrapping raw `fetchWithTimeout` in `retryWithBackoff`, this inspects `response.status`
 * so transient HTTP 429/503 responses are actually retried.
 */
export async function fetchWithTimeoutAndRetry(
  url: string | URL | Request,
  fetchOptions: RequestInit & FetchTimeoutOptions = {},
  retryOptions: Partial<RetryOptions> = {},
): Promise<Response> {
  const retryableCodes = sanitizeStatusCodes(retryOptions.retryableStatusCodes);
  const userOnRetry =
    typeof retryOptions.onRetry === 'function' ? retryOptions.onRetry : undefined;

  try {
    return await retryWithBackoff(
      async () => {
        const response = await fetchWithTimeout(url, fetchOptions);
        if (retryableCodes.includes(response.status)) {
          throw new RetryableHttpError(response);
        }
        return response;
      },
      {
        ...retryOptions,
        retryableStatusCodes: [...retryableCodes],
        signal: retryOptions.signal ?? fetchOptions.signal,
        onRetry: (attempt, error) => {
          // Drain/cancel discarded intermediate response streams to avoid socket leaks
          if (error instanceof RetryableHttpError) {
            try {
              const cancelled = error.response.body?.cancel?.();
              if (cancelled && typeof (cancelled as Promise<void>).catch === 'function') {
                (cancelled as Promise<void>).catch(() => {});
              }
            } catch {
              /* body already locked/disturbed */
            }
          }
          userOnRetry?.(attempt, error);
        },
      },
    );
  } catch (error) {
    // If retries exhausted on an HTTP error response, return the final Response so callers
    // checking `if (!response.ok)` continue to work seamlessly.
    if (error instanceof RetryableHttpError) {
      return error.response;
    }
    throw error;
  }
}

/**
 * Creates a fetch function with default timeout.
 */
export function createFetchWithDefaultTimeout(defaultTimeoutMs: number = DEFAULT_TIMEOUT_MS) {
  if (
    !Number.isFinite(defaultTimeoutMs) ||
    defaultTimeoutMs <= 0 ||
    defaultTimeoutMs > MAX_SAFE_TIMEOUT_MS
  ) {
    throw new RangeError(
      `defaultTimeoutMs must be a positive finite number <= ${MAX_SAFE_TIMEOUT_MS} (got ${defaultTimeoutMs})`,
    );
  }
  return (url: string | URL | Request, options: RequestInit & FetchTimeoutOptions = {}) =>
    fetchWithTimeout(url, { ...options, timeoutMs: options.timeoutMs ?? defaultTimeoutMs });
}

/**
 * Retry wrapper specifically for Solana RPC calls.
 */
export async function retryRpcCall<T>(
  fn: () => Promise<T>,
  options: Partial<RetryOptions> = {},
): Promise<T> {
  return retryWithBackoff(fn, {
    ...DEFAULT_RETRY_OPTIONS,
    maxRetries: 3,
    baseDelayMs: 500,
    maxDelayMs: 5000,
    ...options,
  });
}

/**
 * Retry wrapper specifically for sendAndConfirmTransaction.
 */
export async function retrySendAndConfirm<T>(
  fn: () => Promise<T>,
  options: Partial<RetryOptions> = {},
): Promise<T> {
  return retryWithBackoff(fn, {
    ...DEFAULT_RETRY_OPTIONS,
    maxRetries: 3,
    baseDelayMs: 1000,
    maxDelayMs: 10000,
    retryableStatusCodes: [...DEFAULT_RETRY_STATUS_CODES],
    ...options,
  });
}
