// src/api/client.ts
import { API_CONFIG } from '../config';

class ApiClient {
  private baseURL: string;
  private accessToken: string | null = null;
  private refreshToken: string | null = null;

  constructor(baseURL: string) {
    this.baseURL = baseURL;
    this.loadTokens();
  }

  private loadTokens() {
    this.accessToken = localStorage.getItem('access_token');
    this.refreshToken = localStorage.getItem('refresh_token');
  }

  private saveTokens(access: string, refresh: string) {
    this.accessToken = access;
    this.refreshToken = refresh;
    localStorage.setItem('access_token', access);
    localStorage.setItem('refresh_token', refresh);
  }

  clearTokens() {
    this.accessToken = null;
    this.refreshToken = null;
    localStorage.removeItem('access_token');
    localStorage.removeItem('refresh_token');
    localStorage.removeItem('user');
  }

  private async refreshAccessToken(): Promise<string | null> {
    if (!this.refreshToken) return null;
    try {
      const response = await fetch(`${this.baseURL}/api/users/auth/token/refresh/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh: this.refreshToken }),
      });
      if (response.ok) {
        const data = await response.json();
        this.saveTokens(data.access, this.refreshToken);
        return data.access;
      }
      this.clearTokens();
      window.location.href = '/login';
      return null;
    } catch {
      this.clearTokens();
      window.location.href = '/login';
      return null;
    }
  }

  async request<T>(endpoint: string, options: RequestInit = {}): Promise<T> {
    this.loadTokens();

    const makeRequest = async (token?: string): Promise<Response> => {
      const headers: HeadersInit = {
        'Content-Type': 'application/json',
        ...options.headers,
      };
      if (token) {
        headers['Authorization'] = `Bearer ${token}`;
      }
      return fetch(`${this.baseURL}${endpoint}`, { ...options, headers });
    };

    let response = await makeRequest(this.accessToken || undefined);

    // If unauthorized, try to refresh token
    if (response.status === 401 && this.refreshToken) {
      const newToken = await this.refreshAccessToken();
      if (newToken) {
        response = await makeRequest(newToken);
      } else {
        this.clearTokens();
        window.location.href = '/login';
        throw new Error('Session expired');
      }
    }

    // Handle 204 No Content (DELETE success) - return empty object, don't try to parse JSON
    if (response.status === 204) {
      return {} as T;
    }

    // Parse error body and preserve all fields on the thrown error
    if (!response.ok) {
      let errorDetail = 'Request failed';
      let errorData: any = {};
      try {
        errorData = await response.json();
        errorDetail = errorData.detail || errorData.message || JSON.stringify(errorData);
      } catch {
        errorDetail = response.statusText;
      }
      const error: any = new Error(errorDetail);
      error.code = errorData.code;
      error.statusCode = response.status;
      error.data = errorData;
      throw error;
    }

    const data = await response.json();
    return data as T;
  }

  get<T>(endpoint: string): Promise<T> {
    return this.request<T>(endpoint, { method: 'GET' });
  }

  post<T>(endpoint: string, body?: any): Promise<T> {
    return this.request<T>(endpoint, {
      method: 'POST',
      body: body ? JSON.stringify(body) : undefined,
    });
  }

  patch<T>(endpoint: string, body?: any): Promise<T> {
    return this.request<T>(endpoint, {
      method: 'PATCH',
      body: body ? JSON.stringify(body) : undefined,
    });
  }

  delete<T>(endpoint: string): Promise<T> {
    return this.request<T>(endpoint, { method: 'DELETE' });
  }
}

export const apiClient = new ApiClient(process.env.REACT_APP_API_URL || 'http://localhost:8000');