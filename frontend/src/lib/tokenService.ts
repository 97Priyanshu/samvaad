import { apiUrl } from './api';

export const WAKEUP_THRESHOLD_MS = 3000;
export const RETRY_DELAY_MS = 3000;
export const REQUEST_TIMEOUT_MS = 90000;
export const WAKEUP_MESSAGE = 'Waking up the server, this can take up to a minute';

export interface TokenResponse {
  token: string;
  url: string;
  room?: string;
}

export interface FetchTokenOptions {
  fetchFn?: typeof fetch;
  slowThresholdMs?: number;
  timeoutMs?: number;
  retryDelayMs?: number;
  onSlow?: (message: string) => void;
  callerName?: string;
  signal?: AbortSignal;
}

/**
 * Fires a silent GET /api/health/ request with mode "no-cors" to wake up the sleeping Render backend.
 * Never throws an error; returns true on successful/opaque status, false on failure or error.
 */
export async function pingHealth(fetchFn: typeof fetch = fetch): Promise<boolean> {
  try {
    const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
    const timeoutId = controller ? setTimeout(() => controller.abort(), 10000) : null;

    const res = await fetchFn(apiUrl('/api/health/'), {
      method: 'GET',
      mode: 'no-cors',
      signal: controller?.signal,
    });

    if (timeoutId) clearTimeout(timeoutId);
    return res.ok || res.type === 'opaque';
  } catch {
    return false;
  }
}

/**
 * Requests a LiveKit room token from POST /api/livekit-token/.
 *
 * If the Render backend is sleeping, requests may fail with network errors (due to lack of CORS headers).
 * Network errors are treated as "server still waking up": retries about every 3 seconds,
 * shows the "Waking up the server" message, and times out after 90 seconds.
 * HTTP errors (e.g. 429, 400, 500) are not retried and are thrown immediately.
 */
export async function fetchLivekitToken(options: FetchTokenOptions = {}): Promise<TokenResponse> {
  const {
    fetchFn = fetch,
    slowThresholdMs = WAKEUP_THRESHOLD_MS,
    timeoutMs = REQUEST_TIMEOUT_MS,
    retryDelayMs = RETRY_DELAY_MS,
    onSlow,
    callerName = 'Web Caller',
    signal,
  } = options;

  let timedOut = false;
  let slowNotified = false;

  const notifySlow = () => {
    if (!slowNotified) {
      slowNotified = true;
      onSlow?.(WAKEUP_MESSAGE);
    }
  };

  const slowTimer = setTimeout(() => {
    notifySlow();
  }, slowThresholdMs);

  const overallController = new AbortController();
  const timeoutTimer = setTimeout(() => {
    timedOut = true;
    overallController.abort();
  }, timeoutMs);

  let outerSignalCleanup: (() => void) | undefined;
  if (signal) {
    if (signal.aborted) {
      clearTimeout(slowTimer);
      clearTimeout(timeoutTimer);
      throw new Error('Request was cancelled.');
    }
    const onAbort = () => overallController.abort();
    signal.addEventListener('abort', onAbort, { once: true });
    outerSignalCleanup = () => signal.removeEventListener('abort', onAbort);
  }

  const startTime = Date.now();

  try {
    while (true) {
      if (signal?.aborted) {
        throw new Error('Request was cancelled.');
      }
      if (timedOut) {
        throw new Error('Server took too long to respond (timed out after 90 seconds). Please try again.');
      }

      let response: Response;
      try {
        response = await fetchFn(apiUrl('/api/livekit-token/'), {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ name: callerName }),
          signal: overallController.signal,
        });
      } catch {
        if (timedOut) {
          throw new Error('Server took too long to respond (timed out after 90 seconds). Please try again.');
        }
        if (signal?.aborted) {
          throw new Error('Request was cancelled.');
        }

        // Treat network error as server still waking up: notify user and retry
        notifySlow();

        const elapsed = Date.now() - startTime;
        const remainingMs = timeoutMs - elapsed;
        if (remainingMs <= 0) {
          throw new Error('Server took too long to respond (timed out after 90 seconds). Please try again.');
        }

        const waitDuration = Math.min(retryDelayMs, remainingMs);
        await new Promise<void>((resolve, reject) => {
          const onAbort = () => {
            clearTimeout(timer);
            if (timedOut) {
              reject(new Error('Server took too long to respond (timed out after 90 seconds). Please try again.'));
            } else {
              reject(new Error('Request was cancelled.'));
            }
          };
          const timer = setTimeout(() => {
            overallController.signal.removeEventListener('abort', onAbort);
            resolve();
          }, waitDuration);
          overallController.signal.addEventListener('abort', onAbort, { once: true });
        });

        continue;
      }

      if (response.status === 429) {
        throw new Error('Call limit exceeded (429). Too many requests, please wait a minute before trying again.');
      }

      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error((data as { detail?: string }).detail || `Server error (${response.status}) when creating call session.`);
      }

      const data = await response.json();
      const { token, url, room } = data || {};

      if (!token || !url) {
        throw new Error('Invalid token response received from server.');
      }

      return { token, url, room };
    }
  } finally {
    clearTimeout(slowTimer);
    clearTimeout(timeoutTimer);
    outerSignalCleanup?.();
  }
}
