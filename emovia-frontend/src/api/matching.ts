// src/api/matching.ts
import { apiClient } from './client';

export interface MatchRequest { topic: string; }
export interface MatchResponse { session_id: string; peer_id: string; peer_name: string; experience_tags: string[]; }
export interface Session {
  id: string; peer_id?: string; client_id?: string; peer_name?: string; client_name?: string;
  status: 'pending' | 'active' | 'completed' | 'cancelled'; scheduled_at: string;
  duration_minutes: number; topic_tags: string[]; feedback_given: boolean;
}
export interface FeedbackRequest { rating: number; feedback: string; }

export const matchingApi = {
  findMatch: (topic: string): Promise<MatchResponse> =>
    apiClient.post('/api/matching/match/', { topic }),
  acceptMatch: (sessionId: string): Promise<{ detail: string }> =>
    apiClient.post(`/api/sessions/${sessionId}/accept/`),
  getClientSessions: (): Promise<{ upcoming: Session[]; past: Session[] }> =>
    apiClient.get('/api/sessions/client/upcoming/'),
  getPeerSessions: (): Promise<{ upcoming: Session[]; past: Session[] }> =>
    apiClient.get('/api/sessions/peer/upcoming/'),
  submitFeedback: (sessionId: string, data: FeedbackRequest): Promise<{ detail: string }> =>
    apiClient.post(`/api/sessions/${sessionId}/feedback/`, data),
  joinSession: (sessionId: string): Promise<{ room_url: string }> =>
    apiClient.get(`/api/sessions/${sessionId}/join/`),
};
