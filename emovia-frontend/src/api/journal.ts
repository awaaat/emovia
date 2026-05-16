// src/api/journal.ts
// REST API client for private journaling (client-only).
// All endpoints are scoped to the authenticated client.

import { apiClient } from './client';
import { PaginatedResponse } from '../types';

// ============================================================================
// Enums & Types (aligned with journal serializers/models)
// ============================================================================

export type EntryVisibility = 'private';
export type MoodLabel =
  | 'overwhelmed' | 'very_low' | 'low' | 'unsettled' | 'neutral'
  | 'okay' | 'decent' | 'good' | 'great' | 'thriving';
export type PromptCategory =
  | 'reflection' | 'gratitude' | 'growth' | 'emotion'
  | 'relationship' | 'self_care' | 'goal_setting' | 'crisis';
export type MoodContext =
  | 'morning' | 'after_session' | 'after_journaling' | 'midday' | 'evening' | 'random';

export interface JournalSettings {
  ai_reflection_enabled: boolean;
  reminder_time: string | null;        // HH:MM:SS
  reminder_days: number;               // bitmask 0–127
  reminder_days_list: string[];        // e.g., ['Mon', 'Wed']
  streak_goal: number;                 // 1–365
  default_prompt_category: PromptCategory | '';
  updated_at: string;
}

export interface JournalSettingsUpdate {
  ai_reflection_enabled?: boolean;
  reminder_time?: string | null;
  reminder_days?: number;
  streak_goal?: number;
  default_prompt_category?: PromptCategory;
}

export interface JournalTag {
  id: string;
  name: string;
  color_hex: string;
  is_archived: boolean;
  entry_count: number;
  created_at: string;
}

export interface JournalTagCreate {
  name: string;
  color_hex?: string;   // e.g., "#6C63FF"
}

export interface MoodLog {
  id: string;
  entry_id: string | null;
  mood_score: number;          // 1–10
  mood_label: MoodLabel | '';
  energy_level: number | null; // 1–10
  context: MoodContext;
  note: string;
  logged_at: string;
}

export interface MoodLogCreate {
  mood_score: number;
  mood_label?: MoodLabel;
  energy_level?: number | null;
  context?: MoodContext;
  note?: string;
  logged_at?: string;          // ISO datetime, defaults to now
  entry_id?: string | null;    // link to existing entry
}

export interface JournalPrompt {
  id: string;
  text: string;
  category: PromptCategory;
  is_featured: boolean;
  for_after_session: boolean;
}

// Slim entry for list views
export interface JournalEntryListItem {
  id: string;
  title: string;
  word_count: number;
  tags: Array<{ id: string; name: string; color_hex: string }>;
  mood: { mood_score: number; mood_label: MoodLabel } | null;
  has_reflection: boolean;
  linked_session_id: string | null;
  written_at: string;
  created_at: string;
  updated_at: string;
}

// Full entry detail
export interface JournalEntryDetail {
  id: string;
  title: string;
  body: string;
  ai_reflection: string;
  word_count: number;
  visibility: EntryVisibility;
  tags: Array<{ id: string; name: string; color_hex: string }>;
  mood_logs: MoodLog[];
  prompt: JournalPrompt | null;
  has_reflection: boolean;
  ai_reflection_requested: boolean;
  ai_reflection_at: string | null;
  linked_session_id: string | null;
  written_at: string;
  created_at: string;
  updated_at: string;
}

export interface JournalEntryCreate {
  title?: string;
  body: string;
  tag_ids?: string[];           // UUIDs of existing tags
  mood_score?: number | null;   // 1–10
  mood_label?: MoodLabel;
  energy_level?: number | null;
  prompt_id?: string | null;
  linked_session_id?: string | null;
  written_at?: string;          // ISO datetime, within ±24h
}

export interface JournalEntryUpdate {
  title?: string;
  body?: string;
  tag_ids?: string[];
  mood_score?: number | null;
  mood_label?: MoodLabel;
  energy_level?: number | null;
}

export interface JournalStreak {
  current_streak: number;
  longest_streak: number;
  last_entry_date: string | null;
  streak_started: string | null;
  total_entries: number;
  total_words: number;
  streak_goal: number;
  goal_reached: boolean;
  is_active_today: boolean;
  updated_at: string;
}

// FIX: top_tags shape corrected to match what get_stats() actually returns:
//   { "id": str(row["tag__id"]), "name": row["tag__name"], "color_hex": row["tag__color_hex"], "count": row["count"] }
// Previously typed as { tag_name: string; count: number } which caused tag names to
// silently render as undefined in JournalStats.tsx.
export interface JournalTagStat {
  id: string;
  name: string;
  color_hex: string;
  count: number;
}

export interface JournalStats {
  total_entries: number;
  total_words: number;
  average_words: number;
  current_streak: number;
  longest_streak: number;
  entries_this_week: number;
  entries_this_month: number;
  mood_average_7d: number | null;
  top_tags: JournalTagStat[];   // FIX: was Array<{ tag_name: string; count: number }>
  writing_days: string[];       // ISO dates
}

export interface MoodTrend {
  date: string;                  // YYYY-MM-DD
  avg_score: number;
  log_count: number;
}

export interface EntryFilterParams {
  tag_id?: string;
  start_date?: string;           // YYYY-MM-DD
  end_date?: string;
  search?: string;
  has_mood?: boolean;
  page?: number;
  page_size?: number;
}

export interface MoodFilterParams {
  start_date?: string;
  end_date?: string;
  context?: MoodContext;
  page_size?: number;
}

// Helper to build URL with query params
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

export const journalApi = {
  // -------------------------------------------------------------------------
  // Settings
  // -------------------------------------------------------------------------
  getSettings: (): Promise<JournalSettings> =>
    apiClient.get('/api/journal/settings/'),

  updateSettings: (data: JournalSettingsUpdate): Promise<JournalSettings> =>
    apiClient.patch('/api/journal/settings/', data),

  // -------------------------------------------------------------------------
  // Tags
  // -------------------------------------------------------------------------
  getTags: (params?: { archived?: boolean }): Promise<JournalTag[]> =>
    apiClient.get(buildUrl('/api/journal/tags/', params)),

  createTag: (data: JournalTagCreate): Promise<JournalTag> =>
    apiClient.post('/api/journal/tags/', data),

  updateTag: (
    tagId: string,
    data: { name?: string; color_hex?: string; is_archived?: boolean },
  ): Promise<JournalTag> =>
    apiClient.patch(`/api/journal/tags/${tagId}/`, data),

  deleteTag: (tagId: string): Promise<void> =>
    apiClient.delete(`/api/journal/tags/${tagId}/`),

  // -------------------------------------------------------------------------
  // Mood Logs (standalone)
  // -------------------------------------------------------------------------
  getMoodLogs: (params?: MoodFilterParams): Promise<PaginatedResponse<MoodLog>> =>
    apiClient.get(buildUrl('/api/journal/moods/', params)),

  createMoodLog: (data: MoodLogCreate): Promise<MoodLog> =>
    apiClient.post('/api/journal/moods/', data),

  getMoodTrend: (params?: { start_date?: string; end_date?: string }): Promise<MoodTrend[]> =>
    apiClient.get(buildUrl('/api/journal/moods/trend/', params)),

  // -------------------------------------------------------------------------
  // Prompts
  // -------------------------------------------------------------------------
  getDailyPrompt: (params?: { category?: PromptCategory }): Promise<JournalPrompt> =>
    apiClient.get(buildUrl('/api/journal/prompts/daily/', params)),

  getPrompts: (params?: {
    category?: PromptCategory;
    featured?: boolean;
    after_session?: boolean;
  }): Promise<JournalPrompt[]> =>
    apiClient.get(buildUrl('/api/journal/prompts/', params)),

  // -------------------------------------------------------------------------
  // Journal Entries
  // -------------------------------------------------------------------------
  getEntries: (params?: EntryFilterParams): Promise<PaginatedResponse<JournalEntryListItem>> =>
    apiClient.get(buildUrl('/api/journal/entries/', params)),

  getEntry: (entryId: string): Promise<JournalEntryDetail> =>
    apiClient.get(`/api/journal/entries/${entryId}/`),

  createEntry: (data: JournalEntryCreate): Promise<JournalEntryDetail> =>
    apiClient.post('/api/journal/entries/', data),

  updateEntry: (entryId: string, data: JournalEntryUpdate): Promise<JournalEntryDetail> =>
    apiClient.patch(`/api/journal/entries/${entryId}/`, data),

  deleteEntry: (entryId: string): Promise<void> =>
    apiClient.delete(`/api/journal/entries/${entryId}/`),

  requestAiReflection: (entryId: string): Promise<{ detail: string }> =>
    apiClient.post(`/api/journal/entries/${entryId}/reflect/`, {}),

  // -------------------------------------------------------------------------
  // Stats & Streak
  // -------------------------------------------------------------------------
  getStats: (): Promise<JournalStats> =>
    apiClient.get('/api/journal/stats/'),

  getStreak: (): Promise<JournalStreak> =>
    apiClient.get('/api/journal/streak/'),
};