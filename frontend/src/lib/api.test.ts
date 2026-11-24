import { afterEach, describe, expect, it, vi } from 'vitest';
import { apiUrl } from './api';

describe('apiUrl', () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it('returns relative path mounted under /api/ with trailing slash when VITE_API_BASE_URL is not set', () => {
    vi.stubEnv('VITE_API_BASE_URL', '');
    expect(apiUrl('/api/health/')).toBe('/api/health/');
    expect(apiUrl('/api/livekit-token/')).toBe('/api/livekit-token/');
    expect(apiUrl('/api/tickets/')).toBe('/api/tickets/');
  });

  it('adds /api/ prefix and trailing slash if missing when base is empty', () => {
    vi.stubEnv('VITE_API_BASE_URL', '');
    expect(apiUrl('tickets/')).toBe('/api/tickets/');
    expect(apiUrl('/tickets')).toBe('/api/tickets/');
    expect(apiUrl('tickets')).toBe('/api/tickets/');
    expect(apiUrl('api/health/')).toBe('/api/health/');
  });

  it('prefixes VITE_API_BASE_URL when defined and normalizes path', () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://samvaad-backend-ts32.onrender.com');
    expect(apiUrl('/api/health/')).toBe('https://samvaad-backend-ts32.onrender.com/api/health/');
    expect(apiUrl('/api/calls/')).toBe('https://samvaad-backend-ts32.onrender.com/api/calls/');
    expect(apiUrl('/api/tickets/')).toBe('https://samvaad-backend-ts32.onrender.com/api/tickets/');
    expect(apiUrl('tickets/')).toBe('https://samvaad-backend-ts32.onrender.com/api/tickets/');
    expect(apiUrl('/api/tickets/5/')).toBe('https://samvaad-backend-ts32.onrender.com/api/tickets/5/');
  });

  it('returns already absolute URLs unchanged to prevent double-wrapping', () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://samvaad-backend-ts32.onrender.com');
    const fullUrl = 'https://samvaad-backend-ts32.onrender.com/api/tickets/';
    expect(apiUrl(fullUrl)).toBe(fullUrl);
  });

  it('strips single or multiple trailing slashes from VITE_API_BASE_URL', () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://samvaad-backend-ts32.onrender.com/');
    expect(apiUrl('/api/health/')).toBe('https://samvaad-backend-ts32.onrender.com/api/health/');

    vi.stubEnv('VITE_API_BASE_URL', 'https://samvaad-backend-ts32.onrender.com///');
    expect(apiUrl('/api/health/')).toBe('https://samvaad-backend-ts32.onrender.com/api/health/');
  });

  it('trims leading and trailing spaces from VITE_API_BASE_URL', () => {
    vi.stubEnv('VITE_API_BASE_URL', '   https://samvaad-backend-ts32.onrender.com/   ');
    expect(apiUrl('/api/tickets/')).toBe('https://samvaad-backend-ts32.onrender.com/api/tickets/');
  });

  it('preserves query strings while ensuring trailing slash before query parameters', () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://samvaad-backend-ts32.onrender.com');
    expect(apiUrl('/api/slots/?date=2026-01-01')).toBe(
      'https://samvaad-backend-ts32.onrender.com/api/slots/?date=2026-01-01'
    );
  });
});
