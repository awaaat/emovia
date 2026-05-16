// src/api/notifications.ts
// REST API client for notifications: inbox, preferences, push tokens.
// WebSocket real-time delivery is handled by useWebSocket/useNotifications.

import { apiClient } from './client';

// ============================================================================
// Types (aligned with notifications serializers)
// ============================================================================

export type NotificationType =
  | 'match_found'
  | 'match_accepted'
  | 'session_reminder'
  | 'session_feedback'
  | 'message_received'
  | 'room_closed'
  | 'crisis_alert'
  | 'safety_plan_reminder'
  | 'journal_prompt'
  | 'streak_milestone'
  | 'badge_earned'
  | 'system_announcement';

export type NotificationPriority = 'low' | 'medium' | 'high' | 'critical';
export type NotificationChannel = 'in_app' | 'email' | 'push';
export type PushPlatform = 'ios' | 'android' | 'web';

export interface Notification {
  id: string;
  notification_type: NotificationType;
  priority: NotificationPriority;
  title: string;
  body: string;
  channel_data?: Record<string, any>;
  is_read: boolean;
  read_at?: string | null;
  is_archived: boolean;
  scheduled_for?: string | null;
  created_at: string;
}

export interface NotificationListItem {
  id: string;
  notification_type: NotificationType;
  priority: NotificationPriority;
  title: string;
  body: string;
  channel_data?: Record<string, any>;
  is_read: boolean;
  created_at: string;
}

export interface NotificationPreference {
  id: string;
  notification_type: NotificationType;
  channel: NotificationChannel;
  enabled: boolean;
  quiet_hours_start?: string | null;
  quiet_hours_end?: string | null;
  updated_at: string;
}

export interface UpdatePreferencePayload {
  notification_type: NotificationType;
  channel: NotificationChannel;
  enabled: boolean;
  quiet_hours_start?: string | null;
  quiet_hours_end?: string | null;
}

export interface BulkUpdatePreferencesPayload {
  enabled: boolean;
  channel?: NotificationChannel;
  notification_types?: NotificationType[];
}

export interface PushToken {
  id: string;
  platform: PushPlatform;
  device_name?: string;
  app_version?: string;
  registered_at: string;
  is_active: boolean;
}

export interface RegisterPushTokenPayload {
  token: string;
  platform: PushPlatform;
  device_name?: string;
  app_version?: string;
}

export interface RemovePushTokenPayload {
  token: string;
}

export interface UnreadCountResponse {
  unread_count: number;
}

export interface MarkReadPayload {
  notification_ids?: string[];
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

export const notificationsApi = {
  // -------------------------------------------------------------------------
  // Inbox (notifications list)
  // -------------------------------------------------------------------------
  getNotifications: (params?: {
    is_read?: boolean;
    archived?: boolean;
    type?: NotificationType;
    page_size?: number;
    cursor?: string;
  }): Promise<{ results: NotificationListItem[]; next: string | null; previous: string | null }> => {
    const queryParams: Record<string, any> = {};
    if (params?.is_read !== undefined) queryParams.is_read = params.is_read;
    if (params?.archived !== undefined) queryParams.archived = params.archived;
    if (params?.type) queryParams.type = params.type;
    if (params?.page_size) queryParams.page_size = params.page_size;
    if (params?.cursor) queryParams.cursor = params.cursor;
    return apiClient.get(buildUrl('/api/notifications/', queryParams));
  },

  getNotificationDetail: (notificationId: string): Promise<Notification> =>
    apiClient.get(`/api/notifications/${notificationId}/`),

  // -------------------------------------------------------------------------
  // Unread Count (badge)
  // -------------------------------------------------------------------------
  getUnreadCount: (): Promise<UnreadCountResponse> =>
    apiClient.get('/api/notifications/unread-count/'),

  // -------------------------------------------------------------------------
  // Mark Read (single, bulk, or all)
  // -------------------------------------------------------------------------
  markRead: (notificationIds?: string[]): Promise<{ detail: string; unread_count: number }> =>
    apiClient.post('/api/notifications/mark-read/', { notification_ids: notificationIds }),

  // -------------------------------------------------------------------------
  // Archive
  // -------------------------------------------------------------------------
  archiveNotification: (notificationId: string): Promise<{ detail: string; unread_count: number }> =>
    apiClient.post(`/api/notifications/${notificationId}/archive/`),

  // -------------------------------------------------------------------------
  // Preferences
  // -------------------------------------------------------------------------
  getPreferences: (): Promise<NotificationPreference[]> =>
    apiClient.get('/api/notifications/preferences/'),

  updatePreference: (data: UpdatePreferencePayload): Promise<NotificationPreference> =>
    apiClient.patch('/api/notifications/preferences/', data),

  bulkUpdatePreferences: (data: BulkUpdatePreferencesPayload): Promise<{ detail: string }> =>
    apiClient.patch('/api/notifications/preferences/bulk/', data),

  // -------------------------------------------------------------------------
  // Push Tokens
  // -------------------------------------------------------------------------
  registerPushToken: (data: RegisterPushTokenPayload): Promise<{ detail: string; token_id: string }> =>
    apiClient.post('/api/notifications/push-tokens/', data),

  // DELETE with body – use the generic request method since delete() doesn't support body
  removePushToken: (data: RemovePushTokenPayload): Promise<{ detail: string }> =>
    apiClient.request('/api/notifications/push-tokens/', {
      method: 'DELETE',
      body: JSON.stringify(data),
      headers: { 'Content-Type': 'application/json' },
    }),
};