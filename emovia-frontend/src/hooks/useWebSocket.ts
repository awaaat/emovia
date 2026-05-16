// src/hooks/useWebSocket.ts - FIXED VERSION

import { useEffect, useRef, useState, useCallback } from 'react';
import { getAccessToken } from '../utils/tokenRefresh';

export type WebSocketStatus = 'connecting' | 'open' | 'closing' | 'closed' | 'reconnecting';

export interface WebSocketOptions {
  path: string;
  autoReconnect?: boolean;
  maxReconnectAttempts?: number;
  reconnectDelayMs?: number;
  heartbeatIntervalMs?: number;
  heartbeatTimeoutMs?: number;
  onMessage?: (data: any) => void;
  onOpen?: (event: Event) => void;
  onClose?: (event: CloseEvent) => void;
  onError?: (event: Event) => void;
}

export function useWebSocket(options: WebSocketOptions) {
  const {
    path,
    autoReconnect = true,
    maxReconnectAttempts = 10,
    reconnectDelayMs = 1000,
    heartbeatIntervalMs = 30000,
    heartbeatTimeoutMs = 10000,
    onMessage,
    onOpen,
    onClose,
    onError,
  } = options;

  const [status, setStatus] = useState<WebSocketStatus>('connecting');
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectAttemptsRef = useRef(0);
  const reconnectTimeoutRef = useRef<NodeJS.Timeout | undefined>(undefined);
  const heartbeatIntervalRef = useRef<NodeJS.Timeout | undefined>(undefined);
  const heartbeatTimeoutRef = useRef<NodeJS.Timeout | undefined>(undefined);
  const messageQueueRef = useRef<any[]>([]);
  const intentionalCloseRef = useRef(false);
  const isConnectingRef = useRef(false); // ADD THIS - prevent multiple simultaneous connections

  // Build full WebSocket URL with token
  const buildWsUrl = useCallback(() => {
    const token = getAccessToken();
    if (!token) {
      throw new Error('No access token available');
    }
    const baseUrl = process.env.REACT_APP_WS_URL || 'ws://localhost:8000';
    const cleanPath = path.startsWith('/') ? path : `/${path}`;
    const separator = cleanPath.includes('?') ? '&' : '?';
    return `${baseUrl}${cleanPath}${separator}token=${encodeURIComponent(token)}`;
  }, [path]);

  const stopHeartbeat = useCallback(() => {
    if (heartbeatIntervalRef.current) {
      clearInterval(heartbeatIntervalRef.current);
      heartbeatIntervalRef.current = undefined;
    }
    if (heartbeatTimeoutRef.current) {
      clearTimeout(heartbeatTimeoutRef.current);
      heartbeatTimeoutRef.current = undefined;
    }
  }, []);

  const flushQueue = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN && messageQueueRef.current.length) {
      const queue = [...messageQueueRef.current];
      messageQueueRef.current = [];
      queue.forEach(msg => {
        wsRef.current?.send(JSON.stringify(msg));
      });
    }
  }, []);

  const sendHeartbeat = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: 'ping' }));
      if (heartbeatTimeoutRef.current) {
        clearTimeout(heartbeatTimeoutRef.current);
      }
      heartbeatTimeoutRef.current = setTimeout(() => {
        console.warn('WebSocket heartbeat timeout, closing connection');
        wsRef.current?.close(4000, 'Heartbeat timeout');
      }, heartbeatTimeoutMs);
    }
  }, [heartbeatTimeoutMs]);

  const disconnect = useCallback(() => {
    intentionalCloseRef.current = true;
    isConnectingRef.current = false;
    if (reconnectTimeoutRef.current) {
      clearTimeout(reconnectTimeoutRef.current);
      reconnectTimeoutRef.current = undefined;
    }
    stopHeartbeat();
    if (wsRef.current) {
      const ws = wsRef.current;
      wsRef.current = null;
      ws.close();
    }
    setStatus('closed');
  }, [stopHeartbeat]);

  const connect = useCallback(() => {
    // Prevent multiple simultaneous connection attempts
    if (isConnectingRef.current) {
      console.log('WebSocket connection already in progress, skipping');
      return;
    }
    
    if (reconnectAttemptsRef.current >= maxReconnectAttempts && autoReconnect) {
      setStatus('closed');
      return;
    }

    isConnectingRef.current = true;
    setStatus('connecting');

    try {
      const wsUrl = buildWsUrl();
      const ws = new WebSocket(wsUrl);
      wsRef.current = ws;

      ws.onopen = (event) => {
        isConnectingRef.current = false;
        setStatus('open');
        reconnectAttemptsRef.current = 0;
        flushQueue();
        stopHeartbeat();
        heartbeatIntervalRef.current = setInterval(sendHeartbeat, heartbeatIntervalMs);
        onOpen?.(event);
      };

      ws.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);
          if (data.type === 'pong') {
            if (heartbeatTimeoutRef.current) {
              clearTimeout(heartbeatTimeoutRef.current);
              heartbeatTimeoutRef.current = undefined;
            }
            return;
          }
          onMessage?.(data);
        } catch (err) {
          console.error('WebSocket message parse error:', err);
        }
      };

      ws.onclose = (event) => {
        isConnectingRef.current = false;
        wsRef.current = null;
        stopHeartbeat();
        setStatus('closed');
        onClose?.(event);

        if (!intentionalCloseRef.current && autoReconnect) {
          setStatus('reconnecting');
          const delay = Math.min(30000, reconnectDelayMs * Math.pow(2, reconnectAttemptsRef.current));
          reconnectAttemptsRef.current++;
          reconnectTimeoutRef.current = setTimeout(() => {
            connect();
          }, delay);
        } else {
          intentionalCloseRef.current = false;
        }
      };

      ws.onerror = (event) => {
        console.error('WebSocket error:', event);
        onError?.(event);
      };
    } catch (error) {
      console.error('WebSocket connection error:', error);
      isConnectingRef.current = false;
      setStatus('closed');
      if (autoReconnect) {
        setStatus('reconnecting');
        const delay = Math.min(30000, reconnectDelayMs * Math.pow(2, reconnectAttemptsRef.current));
        reconnectAttemptsRef.current++;
        reconnectTimeoutRef.current = setTimeout(() => {
          connect();
        }, delay);
      }
    }
  }, [buildWsUrl, maxReconnectAttempts, autoReconnect, reconnectDelayMs, flushQueue, sendHeartbeat, stopHeartbeat, heartbeatIntervalMs, onOpen, onMessage, onClose, onError]);

  // Send message (queues if socket not open)
  const send = useCallback((data: any) => {
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(data));
    } else {
      messageQueueRef.current.push(data);
    }
  }, []);

  // Auto-connect on mount - ONLY ONCE
  useEffect(() => {
    const token = getAccessToken();
    if (token && !wsRef.current && status === 'connecting') {
      connect();
    } else if (!token) {
      setStatus('closed');
    }

    return () => {
      disconnect();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []); // Empty dependency array - ONLY RUN ONCE

  return { status, send, disconnect, isOpen: status === 'open' };
}