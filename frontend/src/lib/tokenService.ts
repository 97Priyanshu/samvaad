export const WAKEUP_THRESHOLD_MS = 3000;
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
  onSlow?: (message: string) => void;
  callerName?: string;
  signal?: AbortSignal;
}

/**
 * Fires a silent GET /api/health/ request to wake up the sleeping Render backend.
 * Never throws an error; returns true on 2xx status, false on failure or error.
 */
export async function pingHealth(fetchFn: typeof fetch = fetch): Promise<boolean> {
  try {
    const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
    const timeoutId = controller ? setTimeout(() => controller.abort(), 10000) : null;

    const res = await fetchFn('/api/health/', {
      method: 'GET',
      signal: controller?.signal,
    });

    if (timeoutId) clearTimeout(timeoutId);
    return res.ok;
  } catch {
    return false;
  }
}

/**
 * Requests a LiveKit room token from POST /api/livekit-token/.
 *
 * If the request takes longer than slowThresholdMs (default 3s), calls onSlow
 * with a friendly wake-up message while keeping the request alive.
 * Allows up to timeoutMs (default 90s) for sleeping backends to wake before timing out.
 * Preserves existing error handling for 429 rate limiting and server errors.
 */
export async function fetchLivekitToken(options: FetchTokenOptions = {}): Promise<TokenResponse> {
  const {
    fetchFn = fetch,
    slowThresholdMs = WAKEUP_THRESHOLD_MS,
    timeoutMs = REQUEST_TIMEOUT_MS,
    onSlow,
    callerName = 'Web Caller',
    signal,
  } = options;

  const controller = new AbortController();
  let timedOut = false;

  const slowTimer = setTimeout(() => {
    onSlow?.(WAKEUP_MESSAGE);
  }, slowThresholdMs);

  const timeoutTimer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  let outerSignalCleanup: (() => void) | undefined;
  if (signal) {
    if (signal.aborted) {
      clearTimeout(slowTimer);
      clearTimeout(timeoutTimer);
      throw new Error('Request was cancelled.');
    }
    const onAbort = () => controller.abort();
    signal.addEventListener('abort', onAbort, { once: true });
    outerSignalCleanup = () => signal.removeEventListener('abort', onAbort);
  }

  try {
    const response = await fetchFn('/api/livekit-token/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: callerName }),
      signal: controller.signal,
    });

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
  } catch (err: unknown) {
    if (timedOut) {
      throw new Error('Server took too long to respond (timed out after 90 seconds). Please try again.');
    }
    if (signal?.aborted) {
      throw new Error('Request was cancelled.');
    }
    throw err;
  } finally {
    clearTimeout(slowTimer);
    clearTimeout(timeoutTimer);
    outerSignalCleanup?.();
  }
}
