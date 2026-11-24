import { afterEach, describe, expect, it, vi } from 'vitest';
import { apiUrl } from './api';

describe('apiUrl', () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it('returns relative path when VITE_API_BASE_URL is not set', () => {
    vi.stubEnv('VITE_API_BASE_URL', '');
    expect(apiUrl('/api/health/')).toBe('/api/health/');
    expect(apiUrl('/api/livekit-token/')).toBe('/api/livekit-token/');
  });

  it('adds leading slash to path if missing when base is empty', () => {
    vi.stubEnv('VITE_API_BASE_URL', '');
    expect(apiUrl('api/health/')).toBe('/api/health/');
  });

  it('prefixes VITE_API_BASE_URL when defined', () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://samvaad-backend-ts32.onrender.com');
    expect(apiUrl('/api/health/')).toBe('https://samvaad-backend-ts32.onrender.com/api/health/');
    expect(apiUrl('/api/calls/')).toBe('https://samvaad-backend-ts32.onrender.com/api/calls/');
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

  it('handles paths without leading slash when base URL is present', () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://samvaad-backend-ts32.onrender.com');
    expect(apiUrl('api/tickets/')).toBe('https://samvaad-backend-ts32.onrender.com/api/tickets/');
  });
});
