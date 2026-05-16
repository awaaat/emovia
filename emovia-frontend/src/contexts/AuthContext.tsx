// src/contexts/AuthContext.tsx
import React, { createContext, useContext, useState, useEffect, ReactNode } from 'react';
import { authApi, LoginResponse } from '../api/auth';
import { apiClient } from '../api/client';

interface AuthContextType {
  user: LoginResponse | null;
  isLoading: boolean;
  login: (email: string, password: string) => Promise<LoginResponse>;
  logout: () => void;
  isAuthenticated: boolean;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used within an AuthProvider');
  return context;
};

const fetchAndMergeProfile = async (user: LoginResponse): Promise<LoginResponse> => {
  try {
    const accessToken = localStorage.getItem('access_token');
    if (!accessToken) return user;

    const response = await fetch('/api/users/me/client/', {
      headers: { 'Authorization': `Bearer ${accessToken}` },
    });
    if (!response.ok) return user;

    const profile = await response.json();
    return {
      ...user,
      display_name: profile.display_name || undefined,
      full_name: profile.full_name || user.full_name,
    };
  } catch {
    return user;
  }
};

export const AuthProvider: React.FC<{ children: ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<LoginResponse | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  useEffect(() => {
    const init = async () => {
      const storedUser = localStorage.getItem('user');
      if (storedUser) {
        try {
          const parsed: LoginResponse = JSON.parse(storedUser);
          setUser(parsed);

          // Always fetch fresh profile to get display_name and any updated fields
          const merged = await fetchAndMergeProfile(parsed);
          setUser(merged);
          localStorage.setItem('user', JSON.stringify(merged));
        } catch {
          localStorage.removeItem('user');
        }
      }
      setIsLoading(false);
    };
    init();
  }, []);

  const login = async (email: string, password: string): Promise<LoginResponse> => {
    const response = await authApi.login({ email, password });
    localStorage.setItem('access_token', response.access);
    localStorage.setItem('refresh_token', response.refresh);

    // Fetch full profile immediately after login to get display_name
    const merged = await fetchAndMergeProfile(response);
    setUser(merged);
    localStorage.setItem('user', JSON.stringify(merged));
    return merged;
  };

  const logout = () => {
    apiClient.clearTokens();
    setUser(null);
    window.location.href = '/login';
  };

  return (
    <AuthContext.Provider value={{ user, isLoading, login, logout, isAuthenticated: !!user }}>
      {children}
    </AuthContext.Provider>
  );
};