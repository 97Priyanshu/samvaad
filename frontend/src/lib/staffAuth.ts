/**
 * Staff authentication and API helpers for Samvaad.
 * Uses sessionStorage (never localStorage) to store the staff token.
 * Never logs credentials or tokens.
 */

import { apiUrl } from './api';
import type { CallData } from './metrics';

const STAFF_TOKEN_STORAGE_KEY = 'samvaad_staff_auth_token';

function getSessionStorage(): Storage | null {
  try {
    if (typeof sessionStorage !== 'undefined') {
      return sessionStorage;
    }
    if (typeof window !== 'undefined' && window.sessionStorage) {
      return window.sessionStorage;
    }
    return null;
  } catch {
    return null;
  }
}

/**
 * Retrieves the stored staff auth token from sessionStorage.
 */
export function getStaffToken(): string | null {
  try {
    const storage = getSessionStorage();
    if (!storage) {
      return null;
    }
    return storage.getItem(STAFF_TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

/**
 * Saves staff auth token to sessionStorage.
 */
export function setStaffToken(token: string): void {
  try {
    const storage = getSessionStorage();
    if (storage) {
      storage.setItem(STAFF_TOKEN_STORAGE_KEY, token);
    }
  } catch {
    // Suppress storage errors
  }
}

/**
 * Removes staff auth token from sessionStorage.
 */
export function clearStaffToken(): void {
  try {
    const storage = getSessionStorage();
    if (storage) {
      storage.removeItem(STAFF_TOKEN_STORAGE_KEY);
    }
  } catch {
    // Suppress storage errors
  }
}

/**
 * Checks whether staff is currently authenticated.
 */
export function isStaffAuthenticated(): boolean {
  return Boolean(getStaffToken());
}

/**
 * Logs in with staff credentials.
 * Never logs username, password, or token.
 */
export async function loginStaff(username: string, password: string): Promise<string> {
  const response = await fetch(apiUrl('/api/auth/token/'), {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ username, password }),
  });

  if (!response.ok) {
    let errorDetail = 'Invalid staff username or password.';
    try {
      const data = await response.json();
      if (Array.isArray(data.non_field_errors) && data.non_field_errors.length > 0) {
        errorDetail = data.non_field_errors.join(' ');
      } else if (typeof data.detail === 'string') {
        errorDetail = data.detail;
      }
    } catch {
      // Use fallback error message
    }
    throw new Error(errorDetail);
  }

  const json = await response.json();
  if (!json || typeof json.token !== 'string' || !json.token.trim()) {
    throw new Error('Server returned an invalid authentication token.');
  }

  setStaffToken(json.token.trim());
  return json.token.trim();
}

/**
 * Logs out staff by clearing the token.
 */
export function logoutStaff(): void {
  clearStaffToken();
}

export type UnauthorizedCallback = () => void;

let globalUnauthorizedHandler: UnauthorizedCallback | null = null;

export function setGlobalUnauthorizedHandler(handler: UnauthorizedCallback | null): void {
  globalUnauthorizedHandler = handler;
}

/**
 * Authenticated fetch for staff endpoints.
 * Automatically attaches `Authorization: Token <key>`.
 * On 401, clears token and triggers unauthorized redirection/callback.
 */
export async function staffFetch(
  input: RequestInfo | URL,
  init?: RequestInit,
  onUnauthorized?: UnauthorizedCallback
): Promise<Response> {
  const token = getStaffToken();
  const headers = new Headers(init?.headers);

  if (token) {
    headers.set('Authorization', `Token ${token}`);
  }

  const resolvedInput = typeof input === 'string' ? apiUrl(input) : input;

  const response = await fetch(resolvedInput, {
    ...init,
    headers,
  });

  if (response.status === 401) {
    clearStaffToken();
    if (onUnauthorized) {
      onUnauthorized();
    } else if (globalUnauthorizedHandler) {
      globalUnauthorizedHandler();
    } else if (typeof window !== 'undefined' && window.location.pathname !== '/staff/login') {
      window.location.href = '/staff/login';
    }
    throw new Error('Your session has expired. Please log in again.');
  }

  return response;
}

/**
 * Fetches all recorded calls from GET /api/calls/.
 */
export async function fetchStaffCalls(onUnauthorized?: UnauthorizedCallback): Promise<CallData[]> {
  const response = await staffFetch(apiUrl('/api/calls/'), undefined, onUnauthorized);
  if (!response.ok) {
    throw new Error(`Failed to load calls (HTTP ${response.status})`);
  }
  return await response.json();
}
