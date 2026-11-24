import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  clearStaffToken,
  getStaffToken,
  isStaffAuthenticated,
  loginStaff,
  logoutStaff,
  setStaffToken,
  staffFetch,
} from './staffAuth';

describe('staffAuth token management', () => {
  const mockStorage: Record<string, string> = {};

  beforeEach(() => {
    Object.keys(mockStorage).forEach((k) => delete mockStorage[k]);

    vi.stubGlobal('sessionStorage', {
      getItem: vi.fn((key: string) => mockStorage[key] ?? null),
      setItem: vi.fn((key: string, value: string) => {
        mockStorage[key] = value;
      }),
      removeItem: vi.fn((key: string) => {
        delete mockStorage[key];
      }),
      clear: vi.fn(() => {
        Object.keys(mockStorage).forEach((k) => delete mockStorage[k]);
      }),
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('stores and retrieves token from sessionStorage', () => {
    expect(isStaffAuthenticated()).toBe(false);
    expect(getStaffToken()).toBeNull();

    setStaffToken('test-token-123');
    expect(getStaffToken()).toBe('test-token-123');
    expect(isStaffAuthenticated()).toBe(true);

    clearStaffToken();
    expect(getStaffToken()).toBeNull();
    expect(isStaffAuthenticated()).toBe(false);
  });

  it('logoutStaff clears the token', () => {
    setStaffToken('active-token');
    expect(isStaffAuthenticated()).toBe(true);

    logoutStaff();
    expect(isStaffAuthenticated()).toBe(false);
  });
});

describe('loginStaff', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('stores token on successful login', async () => {
    const mockFetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ token: 'mock-key-abc' }),
    });
    vi.stubGlobal('fetch', mockFetch);

    const token = await loginStaff('admin', 'password123');
    expect(token).toBe('mock-key-abc');
    expect(mockFetch).toHaveBeenCalledWith(
      '/api/auth/token/',
      expect.objectContaining({
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: 'admin', password: 'password123' }),
      })
    );
  });

  it('throws error with message on failure', async () => {
    const mockFetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 400,
      json: async () => ({ non_field_errors: ['Unable to log in with provided credentials.'] }),
    });
    vi.stubGlobal('fetch', mockFetch);

    await expect(loginStaff('wrong', 'creds')).rejects.toThrow(
      'Unable to log in with provided credentials.'
    );
  });
});

describe('staffFetch', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('attaches Authorization: Token <key> when token exists', async () => {
    setStaffToken('valid-token');

    const mockFetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
    });
    vi.stubGlobal('fetch', mockFetch);

    await staffFetch('/api/calls/');

    expect(mockFetch).toHaveBeenCalledWith(
      '/api/calls/',
      expect.objectContaining({
        headers: expect.any(Headers),
      })
    );

    const calledHeaders = mockFetch.mock.calls[0][1].headers as Headers;
    expect(calledHeaders.get('Authorization')).toBe('Token valid-token');
  });

  it('clears token and triggers callback on 401', async () => {
    setStaffToken('expired-token');

    const mockFetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 401,
    });
    vi.stubGlobal('fetch', mockFetch);

    const onUnauthorized = vi.fn();

    await expect(staffFetch('/api/calls/', undefined, onUnauthorized)).rejects.toThrow();

    expect(getStaffToken()).toBeNull();
    expect(onUnauthorized).toHaveBeenCalled();
  });
});
