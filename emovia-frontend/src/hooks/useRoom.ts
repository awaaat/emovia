// src/hooks/useRoom.ts
// Room-specific WebSocket hook for chat rooms.
// Wraps useWebSocket with room-specific message types and methods.
// Handles chat messages, receipts, typing indicators, presence, and WebRTC call signaling.
//
// Usage:
//   const { status, messages, sendMessage, startTyping, stopTyping, ... } = useRoom(roomId);
//
//   sendMessage("Hello world");
//   markMessageRead(messageId);
//   initiateCall("video");

import { useEffect, useReducer, useCallback, useRef } from 'react';
import { useWebSocket, WebSocketStatus } from './useWebSocket';

// ============================================================================
// Types (aligned with backend ChatConsumer)
// ============================================================================

export interface MessagePayload {
  id: string;
  room_id: string;
  sender_id: string | null;
  message_type: 'text' | 'image' | 'file' | 'audio';
  content: string;
  media_url?: string;
  media_mime?: string;
  media_size?: number;
  client_id?: string;
  is_deleted: boolean;
  is_edited: boolean;
  created_at: string;
  edited_at: string | null;
}

export interface ReceiptUpdate {
  message_id: string;
  status: 'delivered' | 'read';
  user_id: string;
}

export interface TypingUpdate {
  user_id: string;
  is_typing: boolean;
}

export interface PresenceUpdate {
  user_id: string;
  online: boolean;
}

export interface CallSignal {
  call_id: string;
  signal_type: 'offer' | 'answer' | 'ice' | 'reconnect';
  payload: any;
  sender_id: string;
}

export type CallType = 'audio' | 'video';
export type CallStatus = 'ringing' | 'active' | 'ended' | 'declined';

// ============================================================================
// State Management
// ============================================================================

interface RoomState {
  messages: MessagePayload[];
  typingUsers: Map<string, boolean>;
  onlineUsers: Set<string>;
  call?: {
    id: string;
    type: CallType;
    status: CallStatus;
    initiatorId: string;
  };
  receipts: Map<string, { delivered: Set<string>; read: Set<string> }>;
}

type RoomAction =
  | { type: 'ADD_MESSAGE'; payload: MessagePayload }
  | { type: 'RECEIPT_UPDATE'; payload: ReceiptUpdate }
  | { type: 'TYPING_UPDATE'; payload: TypingUpdate }
  | { type: 'PRESENCE_UPDATE'; payload: PresenceUpdate }
  | { type: 'MESSAGE_EDITED'; payload: { message_id: string; content: string; edited_at: string } }
  | { type: 'MESSAGE_DELETED'; payload: { message_id: string } }
  | { type: 'CALL_INCOMING'; payload: { call_id: string; call_type: CallType; initiator_id: string } }
  | { type: 'CALL_ANSWERED'; payload: { call_id: string } }
  | { type: 'CALL_DECLINED'; payload: { call_id: string } }
  | { type: 'CALL_ENDED'; payload: { call_id: string } }
  | { type: 'ROOM_CLOSED'; payload: { reason: string } }
  | { type: 'SET_MESSAGES'; payload: MessagePayload[] }; // for initial load

function roomReducer(state: RoomState, action: RoomAction): RoomState {
  switch (action.type) {
    case 'ADD_MESSAGE':
      // Avoid duplicates
      if (state.messages.some(m => m.id === action.payload.id)) return state;
      return { ...state, messages: [...state.messages, action.payload] };

    case 'RECEIPT_UPDATE': {
      const { message_id, status, user_id } = action.payload;
      const existing = state.receipts.get(message_id) || { delivered: new Set(), read: new Set() };
      if (status === 'delivered') existing.delivered.add(user_id);
      if (status === 'read') existing.read.add(user_id);
      const newReceipts = new Map(state.receipts);
      newReceipts.set(message_id, existing);
      return { ...state, receipts: newReceipts };
    }

    case 'TYPING_UPDATE': {
      const newTyping = new Map(state.typingUsers);
      newTyping.set(action.payload.user_id, action.payload.is_typing);
      return { ...state, typingUsers: newTyping };
    }

    case 'PRESENCE_UPDATE': {
      const newOnline = new Set(state.onlineUsers);
      if (action.payload.online) newOnline.add(action.payload.user_id);
      else newOnline.delete(action.payload.user_id);
      return { ...state, onlineUsers: newOnline };
    }

    case 'MESSAGE_EDITED': {
      const { message_id, content, edited_at } = action.payload;
      const updatedMessages = state.messages.map(m =>
        m.id === message_id ? { ...m, content, is_edited: true, edited_at } : m
      );
      return { ...state, messages: updatedMessages };
    }

    case 'MESSAGE_DELETED': {
      const updatedMessages = state.messages.map(m =>
        m.id === action.payload.message_id ? { ...m, content: '', is_deleted: true } : m
      );
      return { ...state, messages: updatedMessages };
    }

    case 'CALL_INCOMING':
      return {
        ...state,
        call: {
          id: action.payload.call_id,
          type: action.payload.call_type,
          status: 'ringing',
          initiatorId: action.payload.initiator_id,
        },
      };

    case 'CALL_ANSWERED':
      if (state.call?.id === action.payload.call_id) {
        return { ...state, call: { ...state.call, status: 'active' } };
      }
      return state;

    case 'CALL_DECLINED':
    case 'CALL_ENDED':
      if (state.call?.id === action.payload.call_id) {
        return { ...state, call: undefined };
      }
      return state;

    case 'ROOM_CLOSED':
      return { ...state, call: undefined };

    case 'SET_MESSAGES':
      return { ...state, messages: action.payload };

    default:
      return state;
  }
}

// ============================================================================
// Hook
// ============================================================================

interface UseRoomReturn {
  status: WebSocketStatus;
  messages: MessagePayload[];
  typingUsers: string[];
  onlineUsers: string[];
  currentCall?: RoomState['call'];
  sendMessage: (content: string, clientId?: string) => void;
  sendMediaMessage: (type: 'image' | 'file' | 'audio', url: string, mime: string, size?: number, clientId?: string) => void;
  markMessagesRead: (messageIds: string[]) => void;
  startTyping: () => void;
  stopTyping: () => void;
  editMessage: (messageId: string, newContent: string) => void;
  deleteMessage: (messageId: string) => void;
  leaveRoom: () => void;
  initiateCall: (callType: CallType) => void;
  answerCall: (callId: string) => void;
  declineCall: (callId: string) => void;
  endCall: (callId: string) => void;
  sendCallSignal: (callId: string, signalType: 'offer' | 'answer' | 'ice' | 'reconnect', payload: any) => void;
  isConnected: boolean;
}

export function useRoom(roomId: string): UseRoomReturn {
  const [state, dispatch] = useReducer(roomReducer, {
    messages: [],
    typingUsers: new Map(),
    onlineUsers: new Set<string>(),
    receipts: new Map(),
  });

  const typingTimeoutRef = useRef<NodeJS.Timeout | undefined>(undefined);

  const { status, send, isOpen, disconnect } = useWebSocket({
    path: `/ws/rooms/${roomId}/`,
    onMessage: (data) => {
      switch (data.type) {
        case 'chat.message':
          dispatch({ type: 'ADD_MESSAGE', payload: data.message });
          break;
        case 'receipt.update':
          dispatch({ type: 'RECEIPT_UPDATE', payload: data });
          break;
        case 'typing.update':
          dispatch({ type: 'TYPING_UPDATE', payload: data });
          break;
        case 'presence.update':
          dispatch({ type: 'PRESENCE_UPDATE', payload: data });
          break;
        case 'message.edited':
          dispatch({ type: 'MESSAGE_EDITED', payload: data });
          break;
        case 'message.deleted':
          dispatch({ type: 'MESSAGE_DELETED', payload: data });
          break;
        case 'call.incoming':
          dispatch({ type: 'CALL_INCOMING', payload: data });
          break;
        case 'call.answered':
          dispatch({ type: 'CALL_ANSWERED', payload: data });
          break;
        case 'call.declined':
          dispatch({ type: 'CALL_DECLINED', payload: data });
          break;
        case 'call.ended':
          dispatch({ type: 'CALL_ENDED', payload: data });
          break;
        case 'room.closed':
          dispatch({ type: 'ROOM_CLOSED', payload: { reason: data.reason } });
          disconnect();
          break;
        case 'error':
          console.error('Room WebSocket error:', data.code, data.detail);
          break;
      }
    },
  });

  // Send text message
  const sendMessage = useCallback((content: string, clientId?: string) => {
    if (!content.trim()) return;
    send({
      type: 'chat.message',
      content: content.trim(),
      message_type: 'text',
      client_id: clientId || crypto.randomUUID(),
    });
  }, [send]);

  // Send media message (image, file, audio)
  const sendMediaMessage = useCallback((
    type: 'image' | 'file' | 'audio',
    url: string,
    mime: string,
    size?: number,
    clientId?: string
  ) => {
    send({
      type: 'chat.message',
      message_type: type,
      media_url: url,
      media_mime: mime,
      media_size: size,
      client_id: clientId || crypto.randomUUID(),
    });
  }, [send]);

  // Mark messages as read
  const markMessagesRead = useCallback((messageIds: string[]) => {
    if (!messageIds.length) return;
    send({ type: 'chat.read', message_ids: messageIds });
  }, [send]);

  // Typing indicators with debounce
  const startTyping = useCallback(() => {
    if (typingTimeoutRef.current) clearTimeout(typingTimeoutRef.current);
    send({ type: 'typing.start' });
    typingTimeoutRef.current = setTimeout(() => {
      send({ type: 'typing.stop' });
    }, 3000);
  }, [send]);

  const stopTyping = useCallback(() => {
    if (typingTimeoutRef.current) {
      clearTimeout(typingTimeoutRef.current);
      typingTimeoutRef.current = undefined;
    }
    send({ type: 'typing.stop' });
  }, [send]);

  // Edit/delete messages
  const editMessage = useCallback((messageId: string, newContent: string) => {
    if (!newContent.trim()) return;
    send({ type: 'message.edit', message_id: messageId, content: newContent.trim() });
  }, [send]);

  const deleteMessage = useCallback((messageId: string) => {
    send({ type: 'message.delete', message_id: messageId });
  }, [send]);

  // Leave room
  const leaveRoom = useCallback(() => {
    send({ type: 'room.leave' });
    disconnect();
  }, [send, disconnect]);

  // WebRTC call signaling
  const initiateCall = useCallback((callType: CallType) => {
    send({ type: 'call.initiate', call_type: callType });
  }, [send]);

  const answerCall = useCallback((callId: string) => {
    send({ type: 'call.answer', call_id: callId });
  }, [send]);

  const declineCall = useCallback((callId: string) => {
    send({ type: 'call.decline', call_id: callId });
  }, [send]);

  const endCall = useCallback((callId: string) => {
    send({ type: 'call.end', call_id: callId });
  }, [send]);

  const sendCallSignal = useCallback((
    callId: string,
    signalType: 'offer' | 'answer' | 'ice' | 'reconnect',
    payload: any
  ) => {
    send({ type: 'call.signal', call_id: callId, signal_type: signalType, payload });
  }, [send]);

  // Cleanup typing timeout on unmount
  useEffect(() => {
    return () => {
      if (typingTimeoutRef.current) clearTimeout(typingTimeoutRef.current);
    };
  }, []);

  return {
    status,
    messages: state.messages,
    typingUsers: Array.from(state.typingUsers.entries()).filter(([, v]) => v).map(([u]) => u),
    onlineUsers: Array.from(state.onlineUsers),
    currentCall: state.call,
    sendMessage,
    sendMediaMessage,
    markMessagesRead,
    startTyping,
    stopTyping,
    editMessage,
    deleteMessage,
    leaveRoom,
    initiateCall,
    answerCall,
    declineCall,
    endCall,
    sendCallSignal,
    isConnected: isOpen,
  };
}