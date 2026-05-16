// src/api/profiles.ts
import { apiClient } from './client';

export interface ClientProfile {
  user: { id: string; email: string; first_name: string; last_name: string; full_name: string; role: string; is_verified: boolean; };
  display_name: string; anonymity: string; avatar: string | null; timezone: string; language: string;
  topic_tags: string[]; total_sessions: number; sessions_this_month: number; last_session_at: string | null;
  onboarding_complete: boolean; onboarding_step: number; created_at: string; updated_at: string;
}
export interface ClientProfileUpdate {
  display_name?: string; anonymity?: string; avatar?: File; timezone?: string; language?: string; topic_tags_list?: string[];
}
export interface PeerProfile {
  user: { id: string; email: string; first_name: string; last_name: string; full_name: string; role: string; is_verified: boolean;   accepts_vent_sessions?: boolean;
};
  display_name: string; bio: string; avatar: string | null; experience_tags: string[]; status: string;
  training_modules_completed: number; training_completed_at: string | null; timezone: string; language: string;
  availability: string[]; max_sessions_per_week: number; is_available_now: boolean; total_sessions: number;
  sessions_this_month: number; last_session_at: string | null; average_rating: number; total_ratings: number;
  onboarding_complete: boolean; onboarding_step: number; created_at: string; updated_at: string;
}
export interface PeerProfileUpdate {
  display_name?: string; bio?: string; avatar?: File; experience_tags_list?: string[];
  timezone?: string; language?: string; availability_list?: string[]; max_sessions_per_week?: number; is_available_now?: boolean;
  accepts_vent_sessions?: boolean;
}
export interface PeerPublicCard {
  display_name: string; first_name: string; bio: string; avatar: string | null;
  experience_tags: string[]; average_rating: number; total_sessions: number; language: string; is_available_now: boolean;
}
export interface PaginatedResponse<T> { count: number; next: string | null; previous: string | null; results: T[]; }

export const profileApi = {
  getClientProfile: (): Promise<ClientProfile> => apiClient.get('/api/users/me/client/'),
  updateClientProfile: (data: ClientProfileUpdate): Promise<ClientProfile> => apiClient.patch('/api/users/me/client/', data),
  getPeerProfile: (): Promise<PeerProfile> => apiClient.get('/api/users/me/peer/'),
  updatePeerProfile: (data: PeerProfileUpdate): Promise<PeerProfile> => apiClient.patch('/api/users/me/peer/', data),
  togglePeerAvailability: (isAvailableNow: boolean): Promise<{ is_available_now: boolean; detail: string }> =>
    apiClient.patch('/api/users/me/peer/availability/', { is_available_now: isAvailableNow }),
  getAvailablePeers: (params?: { language?: string; experience?: string; page?: number; page_size?: number }): Promise<PaginatedResponse<PeerPublicCard>> =>
    apiClient.get('/api/users/peers/?' + new URLSearchParams(params as any).toString()),
};
