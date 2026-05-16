// src/api/gamification.ts
// REST API client for gamification: levels, badges, streaks, milestones, XP history.
// All user endpoints are read-only; write operations happen via internal service layer.

import { apiClient } from './client';
import { PaginatedResponse } from '../types';

// ============================================================================
// Types (aligned with gamification serializers)
// ============================================================================

export type BadgeCategory = string; // defined in backend models, e.g., 'engagement', 'milestone', etc.
export type BadgeRarity = 'common' | 'rare' | 'epic' | 'legendary';
export type StreakType = 'journaling' | 'sessions' | 'check_in';
export type XPEventType = string; // e.g., 'first_journal_entry', 'daily_streak', etc.
export type MilestoneType = string; // e.g., 'total_xp', 'journal_entries', 'sessions_completed'
export type BadgeRole = 'any' | 'client' | 'peer';

// Badge definition (catalogue)
export interface BadgeDefinition {
  badge_key: string;
  name: string;
  description: string;
  category: BadgeCategory;
  rarity: BadgeRarity;
  icon_url?: string;
  icon_emoji?: string;
  color_hex?: string;
  xp_reward: number;
}

// Earned badge instance
export interface UserBadge {
  id: string;
  badge_key: string;
  name: string;
  description: string;
  category: BadgeCategory;
  rarity: BadgeRarity;
  icon_url?: string;
  icon_emoji?: string;
  color_hex?: string;
  xp_reward: number;
  awarded_at: string;
}

// Milestone definition (pending)
export interface MilestoneDefinition {
  milestone_key: string;
  name: string;
  description: string;
  milestone_type: MilestoneType;
  threshold_value: number;
  xp_reward: number;
}

// Reached milestone instance
export interface UserMilestone {
  id: string;
  milestone_key: string;
  name: string;
  description: string;
  milestone_type: MilestoneType;
  threshold_value: number;
  xp_reward: number;
  reached_at: string;
  reached_value: number;
}

// Streak record
export interface UserStreak {
  streak_type: StreakType;
  current_streak: number;
  longest_streak: number;
  is_active: boolean;
  last_activity_date: string | null;
  streak_started_at: string | null;
}

// XP event log entry
export interface XPEvent {
  event_type: XPEventType;
  xp_delta: number;
  description: string;
  occurred_at: string;
}

// User level & XP summary (lightweight)
export interface UserLevel {
  total_xp: number;
  current_level: number;
  level_name: string;
  xp_to_next_level: number | null;
  level_progress: number;   // 0.0 – 1.0
  leveled_up_at: string | null;
}

// Full gamification summary (profile page)
export interface GamificationSummary {
  level: UserLevel;
  badges: {
    earned: UserBadge[];
    earned_count: number;
    available?: BadgeDefinition[];
  };
  streaks: UserStreak[];
  milestones: {
    reached: UserMilestone[];
    pending: MilestoneDefinition[];
  };
  recent_xp: XPEvent[];
}

// ============================================================================
// Helper: build URL with query parameters
// ============================================================================
function buildUrl(base: string, params?: Record<string, any>): string {
  if (!params) return base;
  const searchParams = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') {
      searchParams.append(key, String(value));
    }
  });
  const queryString = searchParams.toString();
  return queryString ? `${base}?${queryString}` : base;
}

// ============================================================================
// API Client
// ============================================================================

export const gamificationApi = {
  // -------------------------------------------------------------------------
  // Summary (full profile)
  // -------------------------------------------------------------------------
  getSummary: (): Promise<GamificationSummary> =>
    apiClient.get('/api/gamification/summary/'),

  // -------------------------------------------------------------------------
  // Level & XP (lightweight, for header)
  // -------------------------------------------------------------------------
  getLevel: (): Promise<UserLevel> =>
    apiClient.get('/api/gamification/level/'),

  // -------------------------------------------------------------------------
  // Badges
  // -------------------------------------------------------------------------
  getBadges: (params?: { category?: BadgeCategory; rarity?: BadgeRarity }): Promise<{
    earned: UserBadge[];
    earned_count: number;
    available: BadgeDefinition[];
  }> =>
    apiClient.get(buildUrl('/api/gamification/badges/', params)),

  getEarnedBadges: (params?: { page?: number; page_size?: number; category?: BadgeCategory; rarity?: BadgeRarity }): Promise<PaginatedResponse<UserBadge>> =>
    apiClient.get(buildUrl('/api/gamification/badges/earned/', params)),

  // -------------------------------------------------------------------------
  // Streaks
  // -------------------------------------------------------------------------
  getStreaks: (): Promise<{ streaks: UserStreak[] }> =>
    apiClient.get('/api/gamification/streaks/'),

  // -------------------------------------------------------------------------
  // Milestones
  // -------------------------------------------------------------------------
  getMilestones: (): Promise<{
    reached: UserMilestone[];
    pending: MilestoneDefinition[];
  }> =>
    apiClient.get('/api/gamification/milestones/'),

  // -------------------------------------------------------------------------
  // XP History (paginated)
  // -------------------------------------------------------------------------
  getXPHistory: (params?: { page?: number; page_size?: number }): Promise<PaginatedResponse<XPEvent>> =>
    apiClient.get(buildUrl('/api/gamification/xp/history/', params)),

  // -------------------------------------------------------------------------
  // Leaderboard (intentionally returns "not available" per backend design)
  // -------------------------------------------------------------------------
  getLeaderboard: (): Promise<{ detail: string }> =>
    apiClient.get('/api/gamification/leaderboard/'),

  // -------------------------------------------------------------------------
  // Admin endpoints (staff only)
  // -------------------------------------------------------------------------
  admin: {
    getAllBadges: (params?: { category?: BadgeCategory }): Promise<{ badges: BadgeDefinition[]; count: number }> =>
      apiClient.get(buildUrl('/api/gamification/admin/badges/', params)),

    awardBadge: (badgeKey: string, userId: string): Promise<{ detail: string; badge_key: string; user_id: string; awarded_at: string }> =>
      apiClient.post(`/api/gamification/admin/badges/${badgeKey}/award/${userId}/`, {}),
  },
};