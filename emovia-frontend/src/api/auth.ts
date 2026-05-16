// src/api/auth.ts
import { apiClient } from './client';

export interface LoginCredentials { email: string; password: string; }

export interface LoginResponse {
  access: string;
  refresh: string;
  user_id: string;
  email: string;
  role: 'client' | 'peer' | 'admin';
  full_name: string;
  display_name?: string;   // set after onboarding, stored in localStorage
  is_verified: boolean;
  onboarding_done: boolean;
  status?: string;
  training_done?: boolean;
}

export interface ClientRegistrationData {
  email: string; password: string; confirm_password: string;
  terms_accepted: boolean; privacy_accepted: boolean;
}

export interface PeerApplicationData {
  first_name: string; last_name: string; email: string; password: string;
  confirm_password: string; bio: string; experience_tags: string[];
  availability_slots: string[]; max_sessions_per_week: number; timezone: string;
  language: string; motivation: string; referral_source: string; referral_detail?: string;
  terms_accepted: boolean; privacy_accepted: boolean; code_of_conduct_accepted: boolean;
  background_check_consent: boolean;
}

export interface EmailVerificationData { token: string; }
export interface ResendVerificationData { email: string; }
export interface PasswordChangeData { current_password: string; new_password: string; confirm_new_password: string; }
export interface PasswordResetRequestData { email: string; }
export interface PasswordResetConfirmData { token: string; new_password: string; confirm_password: string; }

export const authApi = {
  login: (credentials: LoginCredentials): Promise<LoginResponse> =>
    apiClient.post('/api/users/auth/login/', credentials),

  registerClient: (data: ClientRegistrationData): Promise<{ user_id: string; email: string; role: string; is_verified: boolean; message: string }> =>
    apiClient.post('/api/users/register/client/', data),

  applyPeer: (data: PeerApplicationData): Promise<{ user_id: string; email: string; role: string; is_verified: boolean; message: string }> =>
    apiClient.post('/api/users/register/peer/', data),

  verifyEmail: (data: EmailVerificationData): Promise<{ detail: string; is_verified: boolean; status?: string; role?: string }> =>
    apiClient.post('/api/users/auth/verify-email/', data),

  resendVerification: (data: ResendVerificationData): Promise<{ detail: string }> =>
    apiClient.post('/api/users/auth/resend-verification/', data),

  changePassword: (data: PasswordChangeData): Promise<{ detail: string }> =>
    apiClient.post('/api/users/auth/password/change/', data),

  requestPasswordReset: (data: PasswordResetRequestData): Promise<{ detail: string }> =>
    apiClient.post('/api/users/auth/password/reset/', data),

  confirmPasswordReset: (data: PasswordResetConfirmData): Promise<{ detail: string }> =>
    apiClient.post('/api/users/auth/password/reset/confirm/', data),
};