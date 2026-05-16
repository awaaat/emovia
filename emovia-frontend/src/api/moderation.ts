// src/api/moderation.ts
// REST API client for moderation: content reports, moderation flags, user restrictions, appeals, admin actions.

import { apiClient } from './client';
import { PaginatedResponse } from '../types';

// ============================================================================
// Types (aligned with moderation serializers)
// ============================================================================

export type ReportCategory = 'harassment' | 'hate_speech' | 'self_harm' | 'suicide' | 'spam' | 'inappropriate' | 'other';
export type ReportStatus = 'pending' | 'dismissed' | 'warned' | 'banned' | 'muted' | 'escalated';
export type FlagSeverity = 'low' | 'medium' | 'high' | 'critical';
export type FlagSource = 'ai_model' | 'keyword' | 'heuristic' | 'user_report';
export type ModerationActionType = 'warning' | 'mute' | 'ban' | 'appeal_granted' | 'appeal_denied';
export type AppealStatus = 'pending' | 'approved' | 'denied';

// ContentReport (user-facing)
export interface ContentReport {
  id: string;
  reporter_name: string;
  reported_user_name: string;
  reported_message_id?: string | null;
  reported_session_id?: string | null;
  category: ReportCategory;
  description?: string;
  snippet?: string;
  status: ReportStatus;
  resolution_note?: string;
  created_at: string;
  updated_at: string;
}

// ContentReport (admin-facing full)
export interface ContentReportAdmin extends ContentReport {
  reporter?: string;
  reported_user?: string;
  reviewed_by?: string | null;
  reviewed_by_email?: string | null;
  duplicate_hash?: string | null;
  reporter_email?: string;
  reported_user_email?: string;
}

// Create report payload
export interface CreateReportPayload {
  reported_user_id?: string | null;
  reported_message_id?: string | null;
  reported_session_id?: string | null;
  category: ReportCategory;
  description?: string;
  snippet?: string;
}

// ModerationFlag
export interface ModerationFlag {
  id: string;
  source: FlagSource;
  severity: FlagSeverity;
  user_email: string;
  message_id?: string | null;
  session_id?: string | null;
  rule_name?: string;
  confidence?: number | null;
  matched_terms: string[];
  metadata?: any;
  auto_hidden: boolean;
  auto_notified_moderator: boolean;
  resolved: boolean;
  resolved_by_email?: string | null;
  resolved_at?: string | null;
  created_at: string;
}

// Resolve flag payload
export interface ResolveFlagPayload {
  resolved?: boolean;
  resolution_note?: string;
}

// UserModerationHistory (user-facing)
export interface UserModerationHistory {
  id: string;
  action_type: ModerationActionType;
  reason_code: string;
  reason_text: string;
  duration_days?: number | null;
  expires_at?: string | null;
  issued_by_email: string;
  issued_at: string;
  is_active: boolean;
  appeal_requested: boolean;
  appeal_resolved?: boolean | null;
}

// UserModerationHistory (admin)
export interface UserModerationHistoryAdmin extends UserModerationHistory {
  user?: string;
  user_email?: string;
  related_report_id?: string | null;
  related_flag_id?: string | null;
  appeal_approved?: boolean | null;
  appeal_decision_note?: string | null;
  appeal_resolved_at?: string | null;
}

// Appeal request payload
export interface AppealRequestPayload {
  reason: string;
}

// Resolve appeal payload (admin)
export interface AppealResolvePayload {
  approved: boolean;
  decision_note?: string;
}

// BlockedContentHash (admin)
export interface BlockedContentHash {
  id: string;
  hash_hex: string;
  content_type: 'message' | 'image_hash' | 'url';
  added_by_email: string;
  added_at: string;
  expires_at?: string | null;
  reason: string;
}

// Create blocked content payload (admin)
export interface BlockContentPayload {
  content_type: 'message' | 'image_hash' | 'url';
  raw_content: string;
  expires_days?: number | null;
  reason: string;
}

// Moderation summary (admin dashboard)
export interface ModerationSummary {
  pending_reports: number;
  pending_flags: number;
  active_bans: number;
  active_mutes: number;
  pending_appeals: number;
  reports_today: number;
  flags_today: number;
  actions_today: number;
}

// Restriction summary for current user
export interface MyRestrictions {
  warnings: UserModerationHistory[];
  mutes: UserModerationHistory[];
  bans: UserModerationHistory[];
  active_restrictions: UserModerationHistory[];
}

// Internal flag creation payload (for AI/keyword service)
export interface InternalFlagPayload {
  user_id: string;
  source: FlagSource;
  severity: FlagSeverity;
  message_id?: string | null;
  session_id?: string | null;
  rule_name?: string;
  confidence?: number;
  matched_terms?: string[];
  metadata?: any;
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
// API Client (user endpoints)
// ============================================================================

export const moderationApi = {
  // -------------------------------------------------------------------------
  // Reports (user)
  // -------------------------------------------------------------------------
  submitReport: (data: CreateReportPayload): Promise<ContentReport> =>
    apiClient.post('/api/moderation/reports/', data),

  getMyReports: (params?: { page?: number; page_size?: number }): Promise<PaginatedResponse<ContentReport>> =>
    apiClient.get(buildUrl('/api/moderation/reports/', params)),

  getMyReportDetail: (reportId: string): Promise<ContentReport> =>
    apiClient.get(`/api/moderation/reports/${reportId}/`),

  // -------------------------------------------------------------------------
  // My restrictions (active bans/mutes/warnings)
  // -------------------------------------------------------------------------
  getMyRestrictions: (): Promise<MyRestrictions> =>
    apiClient.get('/api/moderation/my-restrictions/'),

  // -------------------------------------------------------------------------
  // Appeals (user)
  // -------------------------------------------------------------------------
  submitAppeal: (historyId: string, data: AppealRequestPayload): Promise<{ detail: string }> =>
    apiClient.post(`/api/moderation/appeals/${historyId}/`, data),

  // -------------------------------------------------------------------------
  // Admin endpoints (will 403 for non-admin)
  // -------------------------------------------------------------------------
  admin: {
    // Reports
    getAllReports: (params?: { page?: number; page_size?: number; status?: ReportStatus }): Promise<PaginatedResponse<ContentReportAdmin>> =>
      apiClient.get(buildUrl('/api/moderation/admin/reports/', params)),

    resolveReport: (reportId: string, action: 'dismiss' | 'warn' | 'ban' | 'mute' | 'escalate', note?: string): Promise<ContentReportAdmin> =>
      apiClient.patch(`/api/moderation/admin/reports/${reportId}/`, { action, note }),

    // Flags
    getAllFlags: (params?: { page?: number; page_size?: number; resolved?: boolean }): Promise<PaginatedResponse<ModerationFlag>> =>
      apiClient.get(buildUrl('/api/moderation/admin/flags/', params)),

    resolveFlag: (flagId: string, data?: ResolveFlagPayload): Promise<ModerationFlag> =>
      apiClient.patch(`/api/moderation/admin/flags/${flagId}/`, data || { resolved: true }),

    // User moderation history
    getUserModerationHistory: (userId: string): Promise<UserModerationHistoryAdmin[]> =>
      apiClient.get(`/api/moderation/admin/user-history/${userId}/`),

    // Issue warnings, bans, mutes
    issueWarning: (userId: string, reasonCode?: string, reasonText?: string, durationDays?: number | null): Promise<UserModerationHistoryAdmin> =>
      apiClient.post('/api/moderation/admin/warn/', {
        user_id: userId,
        reason_code: reasonCode || 'other',
        reason_text: reasonText || '',
        duration_days: durationDays,
      }),

    issueBan: (userId: string, reasonCode?: string, reasonText?: string, durationDays?: number): Promise<UserModerationHistoryAdmin> =>
      apiClient.post('/api/moderation/admin/ban/', {
        user_id: userId,
        reason_code: reasonCode || 'other',
        reason_text: reasonText || '',
        duration_days: durationDays || 7,
      }),

    issueMute: (userId: string, reasonCode?: string, reasonText?: string, durationDays?: number): Promise<UserModerationHistoryAdmin> =>
      apiClient.post('/api/moderation/admin/mute/', {
        user_id: userId,
        reason_code: reasonCode || 'other',
        reason_text: reasonText || '',
        duration_days: durationDays || 3,
      }),

    // Appeals (admin)
    resolveAppeal: (historyId: string, data: AppealResolvePayload): Promise<UserModerationHistoryAdmin> =>
      apiClient.post(`/api/moderation/admin/appeals/${historyId}/resolve/`, data),

    // Block content (admin)
    blockContent: (data: BlockContentPayload): Promise<BlockedContentHash> =>
      apiClient.post('/api/moderation/admin/block-content/', data),

    // Dashboard summary
    getModerationSummary: (): Promise<ModerationSummary> =>
      apiClient.get('/api/moderation/admin/summary/'),
  },

  // -------------------------------------------------------------------------
  // Internal endpoint (for AI/keyword service – admin/internal only)
  // -------------------------------------------------------------------------
  internal: {
    createFlag: (data: InternalFlagPayload): Promise<ModerationFlag> =>
      apiClient.post('/api/moderation/internal/flag/', data),
  },
};