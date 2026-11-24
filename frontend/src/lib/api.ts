/**
 * Resolves full API URL with import.meta.env.VITE_API_BASE_URL prefix if defined.
 * If path is already a full absolute URL (http:// or https://), returns it as-is.
 * If VITE_API_BASE_URL is not set or empty, returns the clean relative path
 * so local development continues to use the Vite proxy.
 * Strips any trailing slashes from the base URL.
 * Automatically ensures the path is mounted under /api/ and has the required trailing slash.
 */
export function apiUrl(path: string): string {
  if (path.startsWith('http://') || path.startsWith('https://')) {
    return path;
  }
  const rawBase = (import.meta.env?.VITE_API_BASE_URL as string | undefined) ?? '';
  const base = rawBase.trim().replace(/\/+$/, '');

  const [rawPathname, search] = path.split('?');
  let pathname = rawPathname.trim();

  if (!pathname.startsWith('/')) {
    pathname = `/${pathname}`;
  }

  // Ensure path starts with /api/
  if (!pathname.startsWith('/api/') && pathname !== '/api') {
    pathname = `/api${pathname}`;
  }

  // Ensure trailing slash for Django REST Framework routing
  if (!pathname.endsWith('/')) {
    pathname = `${pathname}/`;
  }

  const cleanPath = search !== undefined ? `${pathname}?${search}` : pathname;

  if (!base) {
    return cleanPath;
  }
  return `${base}${cleanPath}`;
}
