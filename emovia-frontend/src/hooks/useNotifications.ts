// src/hooks/useNotifications.ts
// Notification-specific WebSocket hook.
// Wraps useWebSocket with notification message types and methods.
//
// Usage:
//   const { status, unreadCount, markRead, markAllRead, archive } = useNotifications();
//
//   markRead(notificationId);
//   markAllRead();

import { useState, useCallback } from 'react';
import { useWebSocket, WebSocketStatus } from './useWebSocket';

export interface Notification {
  notification_id: string;
  notification_type: string;
  priority: 'low' | 'medium' | 'high' | 'critical';
  title: string;
  body: string;
  channel_data?: Record<string, any>;
  created_at: string;
  is_read?: boolean;
}

interface UseNotificationsReturn {
  status: WebSocketStatus;
  unreadCount: number;
  latestNotifications: Notification[];
  // Exposes the setter so the context layer can apply optimistic updates
  // without waiting for a server echo that may be slow or never arrive.
  setUnreadCount: React.Dispatch<React.SetStateAction<number>>;
  setLatestNotifications: React.Dispatch<React.SetStateAction<Notification[]>>;
  markRead: (notificationId: string) => void;
  markAllRead: () => void;
  archive: (notificationId: string) => void;
  isConnected: boolean;
}

export function useNotifications(): UseNotificationsReturn {
  const [unreadCount, setUnreadCount] = useState<number>(0);
  const [latestNotifications, setLatestNotifications] = useState<Notification[]>([]);

  const { status, send, isOpen } = useWebSocket({
    path: '/ws/notifications/',
    onMessage: (data) => {
      switch (data.type) {
        case 'notification.new':
          setLatestNotifications(prev => [data, ...prev].slice(0, 20));
          // Always prefer the server-authoritative count when provided
          if (data.unread_count !== undefined) {
            setUnreadCount(data.unread_count);
          } else {
            setUnreadCount(prev => prev + 1);
          }
          break;

        case 'notification.unread_count':
          // Server-pushed authoritative count — always accept it
          setUnreadCount(data.count);
          break;

        case 'notification.read':
          // Server confirmed a read — reconcile with authoritative count
          setUnreadCount(data.unread_count);
          setLatestNotifications(prev =>
            prev.map(n =>
              n.notification_id === data.notification_id ? { ...n, is_read: true } : n
            )
          );
          break;

        case 'notification.read_all':
          setUnreadCount(0);
          setLatestNotifications(prev => prev.map(n => ({ ...n, is_read: true })));
          break;

        case 'notification.archived':
          setUnreadCount(data.unread_count);
          setLatestNotifications(prev =>
            prev.filter(n => n.notification_id !== data.notification_id)
          );
          break;
      }
    },
  });

  const markRead = useCallback((notificationId: string) => {
    send({ type: 'notification.read', notification_id: notificationId });
  }, [send]);

  const markAllRead = useCallback(() => {
    send({ type: 'notification.read_all' });
  }, [send]);

  const archive = useCallback((notificationId: string) => {
    send({ type: 'notification.archive', notification_id: notificationId });
  }, [send]);

  return {
    status,
    unreadCount,
    latestNotifications,
    setUnreadCount,
    setLatestNotifications,
    markRead,
    markAllRead,
    archive,
    isConnected: isOpen,
  };
}