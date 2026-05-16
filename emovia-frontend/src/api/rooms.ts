// src/api/rooms.ts
// REST API client for rooms, messages, receipts, and call sessions.

import { apiClient } from './client';
import { PaginatedResponse } from '../types';

// Types (same as before)
export type ReceiptStatus = 'sent' | 'delivered' | 'read';
export type RoomStatus = 'pending' | 'active' | 'idle' | 'closed' | 'suspended';
export type MessageType = 'text' | 'image' | 'file' | 'audio' | 'system' | 'call';
export type CallType = 'audio' | 'video';
export type CallStatus = 'ringing' | 'active' | 'ended' | 'missed' | 'declined' | 'failed';
export type SignalType = 'offer' | 'answer' | 'ice' | 'reconnect';

export interface MessageReceipt {
  user_id: string;
  status: ReceiptStatus;
  updated_at: string;
}

export interface Message {
  id: string;
  room_id: string;
  sender_id: string | null;
  message_type: MessageType;
  content: string;
  media_url?: string;
  media_mime?: string;
  media_size?: number;
  client_id?: string;
  is_deleted: boolean;
  is_edited: boolean;
  created_at: string;
  edited_at: string | null;
  receipts?: MessageReceipt[];
}

export interface MessageHistoryItem {
  id: string;
  sender_id: string | null;
  message_type: MessageType;
  content: string;
  media_url?: string;
  media_mime?: string;
  media_size?: number;
  client_id?: string;
  is_deleted: boolean;
  is_edited: boolean;
  created_at: string;
  edited_at: string | null;
  my_receipt: ReceiptStatus | null;
}

export interface Room {
  id: string;
  room_id: string;
  client_id: string;
  peer_id: string;
  status: RoomStatus;
  opened_at: string | null;
  closed_at: string | null;
  created_at: string;
  client_connected: boolean;
  peer_connected: boolean;
  message_count: number;
  session_duration_seconds: number;
  unread_count: number;
}

export interface CallSignal {
  id: string;
  sender_id: string | null;
  signal_type: SignalType;
  payload: any;
  created_at: string;
}

export interface CallSession {
  id: string;
  room_id: string;
  initiator_id: string | null;
  call_type: CallType;
  status: CallStatus;
  started_at: string | null;
  ended_at: string | null;
  created_at: string;
  duration_seconds: number;
  signals?: CallSignal[];
}

// Helper to build URL with query params
function buildUrl(base: string, params?: Record<string, any>): string {
  if (!params) return base;
  const searchParams = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null) {
      searchParams.append(key, String(value));
    }
  });
  const queryString = searchParams.toString();
  return queryString ? `${base}?${queryString}` : base;
}

export const roomsApi = {
  getRoom: (roomId: string): Promise<Room> =>
    apiClient.get(`/api/rooms/${roomId}/`),

  getUserRooms: (params?: { page?: number; page_size?: number; status?: RoomStatus }): Promise<PaginatedResponse<Room>> =>
    apiClient.get(buildUrl('/api/rooms/', params)),

  getMessageHistory: (
    roomId: string,
    params?: { page?: number; page_size?: number; before?: string }
  ): Promise<PaginatedResponse<MessageHistoryItem>> =>
    apiClient.get(buildUrl(`/api/rooms/${roomId}/messages/`, params)),

  getMessage: (roomId: string, messageId: string): Promise<Message> =>
    apiClient.get(`/api/rooms/${roomId}/messages/${messageId}/`),

  getMessageReceipts: (roomId: string, messageId: string): Promise<MessageReceipt[]> =>
    apiClient.get(`/api/rooms/${roomId}/messages/${messageId}/receipts/`),

  markMessagesRead: (roomId: string, messageIds: string[]): Promise<{ updated: string[] }> =>
    apiClient.post(`/api/rooms/${roomId}/read/`, { message_ids: messageIds }),

  getRoomCalls: (roomId: string, params?: { page?: number; page_size?: number }): Promise<PaginatedResponse<CallSession>> =>
    apiClient.get(buildUrl(`/api/rooms/${roomId}/calls/`, params)),

  getCallSession: (roomId: string, callId: string): Promise<CallSession> =>
    apiClient.get(`/api/rooms/${roomId}/calls/${callId}/`),

  getCallSignals: (roomId: string, callId: string): Promise<CallSignal[]> =>
    apiClient.get(`/api/rooms/${roomId}/calls/${callId}/signals/`),

  leaveRoom: (roomId: string): Promise<{ detail: string }> =>
    apiClient.post(`/api/rooms/${roomId}/leave/`),

  getUnreadCounts: (): Promise<{ total: number; rooms: Record<string, number> }> =>
    apiClient.get('/api/rooms/unread/'),
};