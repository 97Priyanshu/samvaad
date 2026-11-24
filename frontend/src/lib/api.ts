/**
 * Resolves full API URL with import.meta.env.VITE_API_BASE_URL prefix if defined.
 * If VITE_API_BASE_URL is not set or empty, returns the clean path (relative URL)
 * so local development continues to use the Vite proxy.
 * Strips any trailing slashes from the base URL.
 */
export function apiUrl(path: string): string {
  const rawBase = (import.meta.env?.VITE_API_BASE_URL as string | undefined) ?? '';
  const base = rawBase.trim().replace(/\/+$/, '');
  const cleanPath = path.startsWith('/') ? path : `/${path}`;
  if (!base) {
    return cleanPath;
  }
  return `${base}${cleanPath}`;
}
