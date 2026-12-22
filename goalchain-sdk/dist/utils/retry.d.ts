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
export declare class RequestTimeoutError extends Error {
    readonly code = "ETIMEDOUT";
    readonly timeoutMs: number;
    constructor(timeoutMs: number);
}
/**
 * Typed HTTP status error allowing retry wrappers to retry transient 429/5xx responses.
 */
export declare class RetryableHttpError extends Error {
    readonly status: number;
    readonly response: Response;
    constructor(response: Response);
}
/**
 * Determines if an error is retryable.
 * Respects custom `retryableStatusCodes` when provided and guards against circular `.cause` graphs.
 */
export declare function isRetryableError(error: unknown, retryableStatusCodes?: readonly number[]): boolean;
/**
 * Computes a guaranteed finite, non-negative backoff delay in `[0, maxDelayMs]`
 * safely handling `NaN`, negative, zero, and exponential-overflow inputs.
 */
export declare function computeBackoffDelay(attempt: number, baseDelayMs: number, maxDelayMs: number, randomFn?: () => number): number;
/**
 * Generic retry wrapper with exponential backoff, proportional jitter,
 * NaN/negative/overflow sanitization, and optional AbortSignal cancellation.
 */
export declare function retryWithBackoff<T>(fn: () => Promise<T>, options?: Partial<RetryOptions>): Promise<T>;
/**
 * Fetch with timeout using AbortController.
 * Properly cleans up external AbortSignal listeners and distinguishes
 * timeout errors (retryable) from caller-triggered cancellations (non-retryable).
 */
export declare function fetchWithTimeout(url: string | URL | Request, options?: RequestInit & FetchTimeoutOptions): Promise<Response>;
/**
 * Fetch with timeout AND retry on retryable HTTP status codes (408/429/5xx) and network/timeout errors.
 * Unlike wrapping raw `fetchWithTimeout` in `retryWithBackoff`, this inspects `response.status`
 * so transient HTTP 429/503 responses are actually retried.
 */
export declare function fetchWithTimeoutAndRetry(url: string | URL | Request, fetchOptions?: RequestInit & FetchTimeoutOptions, retryOptions?: Partial<RetryOptions>): Promise<Response>;
/**
 * Creates a fetch function with default timeout.
 */
export declare function createFetchWithDefaultTimeout(defaultTimeoutMs?: number): (url: string | URL | Request, options?: RequestInit & FetchTimeoutOptions) => Promise<Response>;
/**
 * Retry wrapper specifically for Solana RPC calls.
 */
export declare function retryRpcCall<T>(fn: () => Promise<T>, options?: Partial<RetryOptions>): Promise<T>;
/**
 * Retry wrapper specifically for sendAndConfirmTransaction.
 */
export declare function retrySendAndConfirm<T>(fn: () => Promise<T>, options?: Partial<RetryOptions>): Promise<T>;
