import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  WAKEUP_THRESHOLD_MS,
  REQUEST_TIMEOUT_MS,
  WAKEUP_MESSAGE,
  fetchLivekitToken,
  pingHealth,
} from './tokenService';

describe('tokenService constants', () => {
  it('defines correct thresholds and wakeup message', () => {
    expect(WAKEUP_THRESHOLD_MS).toBe(3000);
    expect(REQUEST_TIMEOUT_MS).toBe(90000);
    expect(WAKEUP_MESSAGE).toBe('Waking up the server, this can take up to a minute');
  });
});

describe('pingHealth', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('returns true when health endpoint responds with 200 OK', async () => {
    const mockFetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
    });

    const result = await pingHealth(mockFetch as unknown as typeof fetch);
    expect(result).toBe(true);
    expect(mockFetch).toHaveBeenCalledWith(
      '/api/health/',
      expect.objectContaining({ method: 'GET', mode: 'no-cors' })
    );
  });

  it('returns false when health endpoint returns non-200 status', async () => {
    const mockFetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 503,
    });

    const result = await pingHealth(mockFetch as unknown as typeof fetch);
    expect(result).toBe(false);
  });

  it('silently returns false when network throws without throwing an unhandled rejection', async () => {
    const mockFetch = vi.fn().mockRejectedValue(new Error('Network error'));

    const result = await pingHealth(mockFetch as unknown as typeof fetch);
    expect(result).toBe(false);
  });

  it('returns true when health endpoint responds with opaque response in mode no-cors', async () => {
    const mockFetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 0,
      type: 'opaque',
    });

    const result = await pingHealth(mockFetch as unknown as typeof fetch);
    expect(result).toBe(true);
  });
});

describe('fetchLivekitToken', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it('returns token data on fast response (<3s) without invoking onSlow', async () => {
    const onSlow = vi.fn();
    const mockFetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({
        token: 'mock-jwt-token',
        url: 'wss://samvaad.livekit.cloud',
        room: 'call-room-123',
      }),
    });

    const promise = fetchLivekitToken({
      fetchFn: mockFetch as unknown as typeof fetch,
      onSlow,
    });

    await expect(promise).resolves.toEqual({
      token: 'mock-jwt-token',
      url: 'wss://samvaad.livekit.cloud',
      room: 'call-room-123',
    });

    expect(onSlow).not.toHaveBeenCalled();
    expect(mockFetch).toHaveBeenCalledWith(
      '/api/livekit-token/',
      expect.objectContaining({
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: 'Web Caller' }),
      })
    );
  });

  it('invokes onSlow when response takes longer than 3 seconds, but succeeds once resolved', async () => {
    const onSlow = vi.fn();
    let resolveResponse: (value: unknown) => void;
    const pendingFetchPromise = new Promise((resolve) => {
      resolveResponse = resolve;
    });

    const mockFetch = vi.fn().mockReturnValue(pendingFetchPromise);

    const tokenPromise = fetchLivekitToken({
      fetchFn: mockFetch as unknown as typeof fetch,
      onSlow,
      slowThresholdMs: 3000,
    });

    // Advance 2 seconds - should not have triggered onSlow yet
    await vi.advanceTimersByTimeAsync(2000);
    expect(onSlow).not.toHaveBeenCalled();

    // Advance 1.5 more seconds (total 3.5s) - slowThresholdMs passed
    await vi.advanceTimersByTimeAsync(1500);
    expect(onSlow).toHaveBeenCalledTimes(1);
    expect(onSlow).toHaveBeenCalledWith(WAKEUP_MESSAGE);

    // Now resolve the server response
    resolveResponse!({
      ok: true,
      status: 200,
      json: async () => ({
        token: 'token-after-wake',
        url: 'wss://samvaad.livekit.cloud',
        room: 'call-wake-1',
      }),
    });

    const result = await tokenPromise;
    expect(result).toEqual({
      token: 'token-after-wake',
      url: 'wss://samvaad.livekit.cloud',
      room: 'call-wake-1',
    });
  });

  it('handles 429 Too Many Requests with expected friendly error message', async () => {
    const mockFetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 429,
    });

    const promise = fetchLivekitToken({
      fetchFn: mockFetch as unknown as typeof fetch,
    });

    await expect(promise).rejects.toThrow(
      'Call limit exceeded (429). Too many requests, please wait a minute before trying again.'
    );
  });

  it('extracts detail from non-ok server response JSON if present', async () => {
    const mockFetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 500,
      json: async () => ({ detail: 'Custom backend failure message' }),
    });

    const promise = fetchLivekitToken({
      fetchFn: mockFetch as unknown as typeof fetch,
    });

    await expect(promise).rejects.toThrow('Custom backend failure message');
  });

  it('falls back to generic status message if server error body has no detail', async () => {
    const mockFetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 502,
      json: async () => ({}),
    });

    const promise = fetchLivekitToken({
      fetchFn: mockFetch as unknown as typeof fetch,
    });

    await expect(promise).rejects.toThrow('Server error (502) when creating call session.');
  });

  it('throws an error if response lacks token or url', async () => {
    const mockFetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ token: null, url: '' }),
    });

    const promise = fetchLivekitToken({
      fetchFn: mockFetch as unknown as typeof fetch,
    });

    await expect(promise).rejects.toThrow('Invalid token response received from server.');
  });

  it('times out and throws friendly error after 90 seconds', async () => {
    const onSlow = vi.fn();
    const mockFetch = vi.fn().mockImplementation((_url: string, init?: RequestInit) => {
      return new Promise((_resolve, reject) => {
        if (init?.signal) {
          init.signal.addEventListener('abort', () => {
            const err = new Error('The operation was aborted');
            err.name = 'AbortError';
            reject(err);
          });
        }
      });
    });

    const tokenPromise = fetchLivekitToken({
      fetchFn: mockFetch as unknown as typeof fetch,
      onSlow,
      slowThresholdMs: 3000,
      timeoutMs: 90000,
    });

    // At 3s, wake-up message shown
    await vi.advanceTimersByTimeAsync(3000);
    expect(onSlow).toHaveBeenCalledWith(WAKEUP_MESSAGE);

    // Advance up to 89.9 seconds - still pending
    await vi.advanceTimersByTimeAsync(86990);

    // Advance past 90 seconds - should trigger abort and friendly timeout error
    const advancePastTimeout = vi.advanceTimersByTimeAsync(200);

    await expect(tokenPromise).rejects.toThrow(
      'Server took too long to respond (timed out after 90 seconds). Please try again.'
    );
    await advancePastTimeout;
  });

  it('cancels request when external AbortSignal aborts', async () => {
    const externalController = new AbortController();

    const mockFetch = vi.fn().mockImplementation((_url: string, init?: RequestInit) => {
      return new Promise((_resolve, reject) => {
        init?.signal?.addEventListener('abort', () => {
          const err = new Error('Aborted');
          err.name = 'AbortError';
          reject(err);
        });
      });
    });

    const tokenPromise = fetchLivekitToken({
      fetchFn: mockFetch as unknown as typeof fetch,
      signal: externalController.signal,
    });

    externalController.abort();

    await expect(tokenPromise).rejects.toThrow('Request was cancelled.');
  });

  it('retries on network error every ~3s, shows WAKEUP_MESSAGE via onSlow, and succeeds when server wakes up', async () => {
    const onSlow = vi.fn();
    const mockFetch = vi
      .fn()
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({
          token: 'woken-token',
          url: 'wss://samvaad.livekit.cloud',
          room: 'call-room-wake',
        }),
      });

    const tokenPromise = fetchLivekitToken({
      fetchFn: mockFetch as unknown as typeof fetch,
      onSlow,
      retryDelayMs: 3000,
    });

    // First attempt immediately failed with network error; onSlow called with WAKEUP_MESSAGE
    await vi.advanceTimersByTimeAsync(0);
    expect(onSlow).toHaveBeenCalledWith(WAKEUP_MESSAGE);
    expect(mockFetch).toHaveBeenCalledTimes(1);

    // Advance 3s for retry 1 (which also fails with network error)
    await vi.advanceTimersByTimeAsync(3000);
    expect(mockFetch).toHaveBeenCalledTimes(2);

    // Advance 3s for retry 2 (which succeeds)
    await vi.advanceTimersByTimeAsync(3000);
    expect(mockFetch).toHaveBeenCalledTimes(3);

    const result = await tokenPromise;
    expect(result).toEqual({
      token: 'woken-token',
      url: 'wss://samvaad.livekit.cloud',
      room: 'call-room-wake',
    });
  });

  it('keeps retrying on persistent network errors and gives up after 90 seconds timeout', async () => {
    const onSlow = vi.fn();
    const mockFetch = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'));

    const tokenPromise = fetchLivekitToken({
      fetchFn: mockFetch as unknown as typeof fetch,
      onSlow,
      timeoutMs: 90000,
      retryDelayMs: 3000,
    });

    const assertionPromise = expect(tokenPromise).rejects.toThrow(
      'Server took too long to respond (timed out after 90 seconds). Please try again.'
    );

    // Advance 90 seconds in 3-second steps
    for (let i = 0; i < 30; i++) {
      await vi.advanceTimersByTimeAsync(3000);
    }

    await assertionPromise;
    expect(onSlow).toHaveBeenCalledWith(WAKEUP_MESSAGE);
  });

  it('does NOT retry on HTTP errors such as 429 or 500', async () => {
    const mockFetch429 = vi.fn().mockResolvedValue({
      ok: false,
      status: 429,
    });

    await expect(
      fetchLivekitToken({ fetchFn: mockFetch429 as unknown as typeof fetch })
    ).rejects.toThrow('Call limit exceeded (429)');
    expect(mockFetch429).toHaveBeenCalledTimes(1);

    const mockFetch500 = vi.fn().mockResolvedValue({
      ok: false,
      status: 500,
      json: async () => ({ detail: 'Internal Database Crash' }),
    });

    await expect(
      fetchLivekitToken({ fetchFn: mockFetch500 as unknown as typeof fetch })
    ).rejects.toThrow('Internal Database Crash');
    expect(mockFetch500).toHaveBeenCalledTimes(1);
  });
});
