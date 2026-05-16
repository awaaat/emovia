// src/utils/tokenRefresh.ts
// Centralized token refresh logic extracted from api/client.ts

const TOKEN_REFRESH_URL = '/api/users/auth/token/refresh/';

interface TokenRefreshResponse {
  access: string;
}

/**
 * Attempt to refresh the access token using the stored refresh token.
 * Returns the new access token string, or null if refresh failed.
 */
export async function refreshAccessToken(): Promise<string | null> {
  const refreshToken = localStorage.getItem('refresh_token');
  if (!refreshToken) return null;

  try {
    const response = await fetch(TOKEN_REFRESH_URL, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh: refreshToken }),
    });

    if (response.ok) {
      const data: TokenRefreshResponse = await response.json();
      localStorage.setItem('access_token', data.access);
      return data.access;
    }

    // Refresh token invalid or expired
    clearTokensAndRedirect();
    return null;
  } catch {
    clearTokensAndRedirect();
    return null;
  }
}

/**
 * Clear all auth tokens and redirect to login page.
 * Called when refresh fails or token is invalid.
 */
export function clearTokensAndRedirect(): void {
  localStorage.removeItem('access_token');
  localStorage.removeItem('refresh_token');
  localStorage.removeItem('user');
  window.location.href = '/login';
}

/**
 * Check if access token exists (does not validate expiration).
 */
export function hasAccessToken(): boolean {
  return !!localStorage.getItem('access_token');
}

/**
 * Get current access token from storage.
 */
export function getAccessToken(): string | null {
  return localStorage.getItem('access_token');
}