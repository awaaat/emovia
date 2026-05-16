// src/contexts/RoomContext.tsx
// Global context for managing the currently active chat room.
// Uses useRoom hook to connect to a specific room and provides state/actions.
// Designed for single active room per user (common case), but can be extended.

import React, { createContext, useContext, useCallback, useMemo, ReactNode } from 'react';
import { useRoom, CallType, MessagePayload } from '../hooks/useRoom';

// ============================================================================
// Types
// ============================================================================

export interface RoomContextValue {
  // Room identification
  roomId: string | null;
  isInRoom: boolean;

  // Connection status
  status: 'connecting' | 'open' | 'closing' | 'closed' | 'reconnecting';
  isConnected: boolean;

  // Room data
  messages: MessagePayload[];
  typingUsers: string[];
  onlineUsers: string[];
  currentCall?: {
    id: string;
    type: CallType;
    status: 'ringing' | 'active' | 'ended' | 'declined';
    initiatorId: string;
  };

  // Actions
  joinRoom: (roomId: string) => void;
  leaveRoom: () => void;

  // Messaging
  sendMessage: (content: string, clientId?: string) => void;
  sendMediaMessage: (type: 'image' | 'file' | 'audio', url: string, mime: string, size?: number, clientId?: string) => void;
  markMessagesRead: (messageIds: string[]) => void;
  editMessage: (messageId: string, newContent: string) => void;
  deleteMessage: (messageId: string) => void;

  // Typing
  startTyping: () => void;
  stopTyping: () => void;

  // Call
  initiateCall: (callType: CallType) => void;
  answerCall: (callId: string) => void;
  declineCall: (callId: string) => void;
  endCall: (callId: string) => void;
  sendCallSignal: (callId: string, signalType: 'offer' | 'answer' | 'ice' | 'reconnect', payload: any) => void;
}

const RoomContext = createContext<RoomContextValue | undefined>(undefined);

export const useRoomContext = () => {
  const context = useContext(RoomContext);
  if (!context) {
    throw new Error('useRoomContext must be used within RoomProvider');
  }
  return context;
};

// ============================================================================
// Provider
// ============================================================================

interface RoomProviderProps {
  children: ReactNode;
}

export const RoomProvider: React.FC<RoomProviderProps> = ({ children }) => {
  const [activeRoomId, setActiveRoomId] = React.useState<string | null>(null);

  const {
    status,
    messages,
    typingUsers,
    onlineUsers,
    currentCall,
    sendMessage,
    sendMediaMessage,
    markMessagesRead,
    startTyping,
    stopTyping,
    editMessage,
    deleteMessage,
    leaveRoom: leaveRoomHook,
    initiateCall,
    answerCall,
    declineCall,
    endCall,
    sendCallSignal,
    isConnected,
  } = useRoom(activeRoomId || '');

  const joinRoom = useCallback((roomId: string) => {
    if (activeRoomId === roomId) return;
    // If already in a room, leave it first
    if (activeRoomId) {
      leaveRoomHook();
    }
    setActiveRoomId(roomId);
  }, [activeRoomId, leaveRoomHook]);

  const leaveRoom = useCallback(() => {
    if (activeRoomId) {
      leaveRoomHook();
      setActiveRoomId(null);
    }
  }, [activeRoomId, leaveRoomHook]);

  // Clean up on unmount
  React.useEffect(() => {
    return () => {
      if (activeRoomId) {
        leaveRoomHook();
      }
    };
  }, [activeRoomId, leaveRoomHook]);

  const value: RoomContextValue = {
    roomId: activeRoomId,
    isInRoom: !!activeRoomId,
    status,
    isConnected,
    messages,
    typingUsers,
    onlineUsers,
    currentCall,
    joinRoom,
    leaveRoom,
    sendMessage,
    sendMediaMessage,
    markMessagesRead,
    startTyping,
    stopTyping,
    editMessage,
    deleteMessage,
    initiateCall,
    answerCall,
    declineCall,
    endCall,
    sendCallSignal,
  };

  return (
    <RoomContext.Provider value={value}>
      {children}
    </RoomContext.Provider>
  );
};