// src/types/index.ts
// Central TypeScript types – derived from backend serializers
// Last updated: 2026-05-13 (based on users & matching serializers)

// ============================================================================
// Enums & constants
// ============================================================================

export type UserRole = 'client' | 'peer' | 'admin';

export type AnonymityLevel = 'full' | 'first_name' | 'full_name';

export type PeerStatus = 'applied' | 'screening' | 'training' | 'active' | 'suspended' | 'rejected';

export type MatchType = 'standard' | 'vent' | 'crisis';

export type SessionStatus = 'pending' | 'accepted' | 'active' | 'completed' | 'cancelled' | 'expired';

export type AvailabilitySlot = 'morning' | 'afternoon' | 'evening' | 'late';

// ============================================================================
// Shared user summary (from UserSummarySerializer)
// ============================================================================

export interface UserSummary {
  id: string;
  email: string;
  first_name: string;
  last_name: string;
  full_name: string;
  role: UserRole;
  is_verified: boolean;
  is_social_account: boolean;
  social_provider?: string | null;
  date_joined: string;  // ISO datetime
  last_login?: string | null;
}

// ============================================================================
// Auth
// ============================================================================

export interface LoginCredentials {
  email: string;
  password: string;
}

export interface LoginResponse {
  access: string;
  refresh: string;
  user_id: string;
  email: string;
  role: UserRole;
  full_name: string;
  is_verified: boolean;
  onboarding_done: boolean;
  // peer-specific extras (from backend but safe to include)
  status?: PeerStatus;
  training_done?: boolean;
}

export interface EmailVerificationData {
  token: string;
}

export interface ResendVerificationData {
  email: string;
}

export interface PasswordChangeData {
  current_password: string;
  new_password: string;
  confirm_new_password: string;
}

export interface PasswordResetRequestData {
  email: string;
}

export interface PasswordResetConfirmData {
  token: string;
  new_password: string;
  confirm_password: string;
}

// ============================================================================
// Client Profile
// ============================================================================

export interface ClientProfile {
  user: UserSummary;
  display_name: string;
  anonymity: AnonymityLevel;
  avatar: string | null;
  timezone: string;
  language: string;
  topic_tags: string[];          // from get_topic_tags()
  total_sessions: number;
  sessions_this_month: number;
  last_session_at: string | null;
  onboarding_complete: boolean;
  onboarding_step: number;
  terms_accepted_at?: string;
  privacy_accepted_at?: string;
  created_at: string;
  updated_at: string;
}

export interface ClientProfileUpdate {
  display_name?: string;
  anonymity?: AnonymityLevel;
  avatar?: File;
  timezone?: string;
  language?: string;
  topic_tags_list?: string[];
  onboarding_complete?: boolean;
  onboarding_step?: number;
}

// ============================================================================
// Peer Profile
// ============================================================================

export interface PeerProfile {
  user: UserSummary;
  display_name: string;
  bio: string;
  avatar: string | null;
  experience_tags: string[];          // from get_experience_tags()
  status: PeerStatus;
  training_modules_completed: number;
  training_completed_at: string | null;
  timezone: string;
  language: string;
  availability: AvailabilitySlot[];    // from get_availability_slots()
  max_sessions_per_week: number;
  is_available_now: boolean;
  accepts_vent_sessions: boolean;
  total_sessions: number;
  sessions_this_month: number;
  last_session_at: string | null;
  average_rating: number;
  total_ratings: number;
  onboarding_complete: boolean;
  onboarding_step: number;
  code_of_conduct_accepted_at?: string;
  terms_accepted_at?: string;
  privacy_accepted_at?: string;
  created_at: string;
  updated_at: string;
}

export interface PeerProfileUpdate {
  display_name?: string;
  bio?: string;
  avatar?: File;
  experience_tags_list?: string[];
  timezone?: string;
  language?: string;
  availability_list?: AvailabilitySlot[];
  max_sessions_per_week?: number;
  is_available_now?: boolean;
  accepts_vent_sessions?: boolean;
}

// ============================================================================
// Peer Public Card (shown to clients)
// ============================================================================

export interface PeerPublicCard {
  display_name: string;
  first_name: string;
  bio: string;
  avatar: string | null;
  experience_tags: string[];
  average_rating: number;
  total_sessions: number;
  language: string;
  is_available_now: boolean;
  accepts_vent_sessions: boolean;
}

// ============================================================================
// Matching
// ============================================================================

export interface MatchRequest {
  topic: string;
  match_type?: MatchType;      // default 'standard'
  is_emergency?: boolean;
}

export interface MatchResponse {
  session_id: string;
  peer_id: string;
  peer_name: string;
  peer_rating: number;
  peer_sessions: number;
  experience_tags: string[];
  confidence_score: number;
  expires_at: string;          // ISO datetime
  expires_in_seconds: number;
}

export interface Session {
  id: string;
  status: SessionStatus;
  match_type: MatchType;
  topic: string;
  topic_tags: string[];
  peer_id?: string;
  peer_name?: string;
  client_id?: string;
  client_name?: string;
  created_at: string;
  accepted_at?: string | null;
  started_at?: string | null;
  ended_at?: string | null;
  duration_minutes?: number;
  feedback_given: boolean;
}

export interface FeedbackRequest {
  rating: number;              // 1-5
  feedback?: string;
}

export interface PaginatedResponse<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}

// ============================================================================
// Placeholders for other apps (to be expanded when backends are provided)
// ============================================================================

// Rooms
export interface Message {
  id: string;
  room_id: string;
  sender_id: string;
  content: string;
  sent_at: string;
  read_at?: string | null;
}

export interface Room {
  id: string;
  session_id: string;
  status: 'active' | 'closed';
  created_at: string;
  closed_at?: string | null;
}

export interface CallSession {
  id: string;
  room_id: string;
  started_at: string;
  ended_at?: string | null;
  duration_seconds?: number;
}

// Notifications
export interface Notification {
  id: string;
  type: string;
  title: string;
  body: string;
  data?: Record<string, any>;
  is_read: boolean;
  created_at: string;
}

// Journal
export interface JournalEntry {
  id: string;
  title: string;
  content: string;
  mood?: number;      // 1-5
  tags?: string[];
  created_at: string;
  updated_at: string;
}

export interface MoodTrend {
  date: string;
  mood: number;
}

// Triage
export interface EmergencyContact {
  id: string;
  name: string;
  relationship: string;
  phone: string;
  email?: string;
}

export interface SafetyPlan {
  id: string;
  triggers: string[];
  coping_strategies: string[];
  support_contacts: EmergencyContact[];
  professional_contacts: EmergencyContact[];
  created_at: string;
}

// Gamification
export interface Badge {
  id: string;
  name: string;
  description: string;
  icon_url?: string;
  earned_at?: string;
}

export interface Milestone {
  id: string;
  name: string;
  required_xp: number;
  achieved_at?: string;
}

// Resources
export interface Resource {
  id: string;
  title: string;
  description: string;
  url: string;
  type: 'article' | 'video' | 'tool' | 'exercise';
  tags: string[];
}

// ============================================================================
// Utility type for API error responses
// ============================================================================

export interface APIError {
  detail?: string;
  fields?: Record<string, string[]>;
  code?: string;
}