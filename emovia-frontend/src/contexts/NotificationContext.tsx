// src/contexts/NotificationContext.tsx
// Global notification context providing real-time notifications via WebSocket.
// Integrates useNotifications hook and notificationsApi for REST operations.
// Should be placed high in the component tree (e.g., in App or Dashboard wrapper).

import React, { createContext, useContext, useEffect, useCallback, ReactNode, useRef } from 'react';
import { useNotifications, Notification } from '../hooks/useNotifications';
import { notificationsApi } from '../api/notifications';

// ============================================================================
// Types
// ============================================================================

interface NotificationContextValue {
  // State
  unreadCount: number;
  latestNotifications: Notification[];
  isConnected: boolean;
  status: 'connecting' | 'open' | 'closing' | 'closed' | 'reconnecting';

  // Actions
  markRead: (notificationId: string) => void;
  markAllRead: () => void;
  archive: (notificationId: string) => void;
  refreshUnreadCount: () => Promise<void>;
  fetchNotifications: (params?: { page?: number; page_size?: number }) => Promise<any>;
}

const NotificationContext = createContext<NotificationContextValue | undefined>(undefined);

export const useNotificationContext = () => {
  const context = useContext(NotificationContext);
  if (!context) {
    throw new Error('useNotificationContext must be used within NotificationProvider');
  }
  return context;
};

// ============================================================================
// Provider
// ============================================================================

interface NotificationProviderProps {
  children: ReactNode;
}

// Singleton guard to prevent multiple instances
let globalProviderCount = 0;

export const NotificationProvider: React.FC<NotificationProviderProps> = ({ children }) => {
  const mountedRef = useRef(false);

  // Prevent duplicate provider instances
  useEffect(() => {
    if (mountedRef.current) {
      console.warn('NotificationProvider already mounted, skipping duplicate');
      return;
    }
    mountedRef.current = true;
    globalProviderCount++;
    return () => {
      mountedRef.current = false;
      globalProviderCount--;
    };
  }, []);

  const {
    status,
    unreadCount,
    latestNotifications,
    setUnreadCount,          // direct setter — used for optimistic updates
    setLatestNotifications,  // direct setter — used for optimistic updates
    markRead: wsSendMarkRead,
    markAllRead: wsSendMarkAllRead,
    archive: wsSendArchive,
    isConnected,
  } = useNotifications();

  // ─── Bootstrap ────────────────────────────────────────────────────────────
  // Fetch the real count from REST on mount so the bell is never stuck at 0
  // while the WebSocket is still connecting.
  const refreshUnreadCount = useCallback(async () => {
    try {
      const response = await notificationsApi.getUnreadCount();
      setUnreadCount(response.unread_count);
    } catch (error) {
      console.error('Failed to refresh unread count:', error);
    }
  }, [setUnreadCount]);

  useEffect(() => {
    refreshUnreadCount();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []); // run once on mount only

  // Poll REST every minute while WebSocket is down
  useEffect(() => {
    if (!isConnected) {
      const interval = setInterval(refreshUnreadCount, 60_000);
      return () => clearInterval(interval);
    }
  }, [isConnected, refreshUnreadCount]);

  // ─── Optimistic actions ───────────────────────────────────────────────────
  // Update the badge and local list *immediately* on click, then fire the WS
  // message. When the server echoes back an authoritative count it overwrites
  // the optimistic value automatically (handled in useNotifications onMessage).

  const markRead = useCallback((notificationId: string) => {
    // Optimistically decrement only for notifications that were unread.
    // We read current state via functional updater to avoid stale closure.
    setLatestNotifications(prev => {
      const target = prev.find(n => n.notification_id === notificationId);
      if (target && !target.is_read) {
        setUnreadCount(c => Math.max(0, c - 1));
      }
      return prev.map(n =>
        n.notification_id === notificationId ? { ...n, is_read: true } : n
      );
    });
    // Send to server — it will echo back the real count to reconcile
    wsSendMarkRead(notificationId);
  }, [setLatestNotifications, setUnreadCount, wsSendMarkRead]);

  const markAllRead = useCallback(() => {
    setUnreadCount(0);
    setLatestNotifications(prev => prev.map(n => ({ ...n, is_read: true })));
    wsSendMarkAllRead();
  }, [setUnreadCount, setLatestNotifications, wsSendMarkAllRead]);

  const archive = useCallback((notificationId: string) => {
    setLatestNotifications(prev => {
      const target = prev.find(n => n.notification_id === notificationId);
      if (target && !target.is_read) {
        setUnreadCount(c => Math.max(0, c - 1));
      }
      return prev.filter(n => n.notification_id !== notificationId);
    });
    wsSendArchive(notificationId);
  }, [setLatestNotifications, setUnreadCount, wsSendArchive]);

  // ─── REST fetch helper (used by NotificationsPage) ────────────────────────
  const fetchNotifications = useCallback(async (params?: { page?: number; page_size?: number }) => {
    try {
      return await notificationsApi.getNotifications(params);
    } catch (error) {
      console.error('Failed to fetch notifications:', error);
      return { results: [], next: null, previous: null };
    }
  }, []);

  const value: NotificationContextValue = {
    unreadCount,
    latestNotifications,
    isConnected,
    status,
    markRead,
    markAllRead,
    archive,
    refreshUnreadCount,
    fetchNotifications,
  };

  return (
    <NotificationContext.Provider value={value}>
      {children}
    </NotificationContext.Provider>
  );
};