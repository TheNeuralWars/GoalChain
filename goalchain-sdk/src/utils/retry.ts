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

/**
 * Determines if an error is retryable.
 * Respects custom `retryableStatusCodes` when provided.
 */
export function isRetryableError(
  error: unknown,
  retryableStatusCodes: readonly number[] = DEFAULT_RETRY_STATUS_CODES,
): boolean {
  if (error instanceof RequestTimeoutError) {
    return true;
  }
  if (
    (error instanceof DOMException && error.name === 'AbortError') ||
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
      return isRetryableError(cause, retryableStatusCodes);
    }
  }
  return false;
}

/**
 * Sleep utility for backoff delays.
 */
function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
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
 * Generic retry wrapper with exponential backoff and proportional jitter.
 */
export async function retryWithBackoff<T>(
  fn: () => Promise<T>,
  options: Partial<RetryOptions> = {},
): Promise<T> {
  const maxRetries = Math.max(0, Math.floor(options.maxRetries ?? DEFAULT_RETRY_OPTIONS.maxRetries));
  const baseDelayMs = Math.max(0, options.baseDelayMs ?? DEFAULT_RETRY_OPTIONS.baseDelayMs);
  const maxDelayMs = Math.max(baseDelayMs, options.maxDelayMs ?? DEFAULT_RETRY_OPTIONS.maxDelayMs);
  const retryableStatusCodes = options.retryableStatusCodes ?? DEFAULT_RETRY_STATUS_CODES;
  const shouldRetry =
    options.shouldRetry ?? ((err: unknown) => isRetryableError(err, retryableStatusCodes));

  let lastError: unknown;

  for (let attempt = 0; attempt <= maxRetries; attempt++) {
    try {
      return await fn();
    } catch (error) {
      lastError = error;

      // Don't retry on the last attempt
      if (attempt === maxRetries) {
        break;
      }

      // Check if error is retryable
      if (!shouldRetry(error)) {
        throw error;
      }

      // Exponential backoff with proportional jitter (never exceeds maxDelayMs)
      const expDelay = baseDelayMs * Math.pow(2, attempt);
      const jitterCap = Math.min(baseDelayMs, 1000);
      const delay = Math.min(expDelay + Math.random() * jitterCap, maxDelayMs);

      options.onRetry?.(attempt + 1, error instanceof Error ? error : new Error(String(error)));

      await sleep(delay);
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

  if (!Number.isFinite(timeoutMs) || timeoutMs <= 0) {
    throw new RangeError(`timeoutMs must be a positive finite number (got ${timeoutMs})`);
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
  const retryableCodes = retryOptions.retryableStatusCodes ?? DEFAULT_RETRY_STATUS_CODES;

  try {
    return await retryWithBackoff(
      async () => {
        const response = await fetchWithTimeout(url, fetchOptions);
        if (retryableCodes.includes(response.status)) {
          throw new RetryableHttpError(response);
        }
        return response;
      },
      { ...retryOptions, retryableStatusCodes: [...retryableCodes] },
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
