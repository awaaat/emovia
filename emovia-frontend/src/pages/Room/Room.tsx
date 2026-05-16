// src/pages/Room/Room.tsx
// Full-featured chat room page with messages, typing indicators, read receipts, and WebRTC calling.
// Uses RoomContext for state and WebSocket connection.

import React, { useState, useEffect, useRef, useCallback } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { useRoomContext } from '../../contexts/RoomContext';
import { useAuth } from '../../contexts/AuthContext';
import CallControls from '../../components/chat/CallControls/CallControls';
import TypingIndicator from '../../components/chat/TypingIndicator/TypingIndicator';
import MessageReceipt from '../../components/chat/MessageReceipt/MessageReceipt';
import ReportButton from '../../components/moderation/ReportButton/ReportButton';
import Toast from '../../components/common/Toast/Toast';
import styles from './Room.module.css';

const RoomPage: React.FC = () => {
  const { roomId } = useParams<{ roomId: string }>();
  const navigate = useNavigate();
  const { user } = useAuth();
  const {
    isConnected,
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
    leaveRoom,
    initiateCall,
    answerCall,
    declineCall,
    endCall,
    sendCallSignal,
  } = useRoomContext();

  const [inputValue, setInputValue] = useState('');
  const [editingMessageId, setEditingMessageId] = useState<string | null>(null);
  const [editingContent, setEditingContent] = useState('');
  const [showEmojiPicker, setShowEmojiPicker] = useState(false);
  const [toast, setToast] = useState<{ message: string; type: 'success' | 'error' | 'info' } | null>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const typingTimeoutRef = useRef<NodeJS.Timeout | undefined>(undefined);

  // Auto-scroll to bottom on new messages
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  // Mark messages as read when they become visible
  useEffect(() => {
    if (messages.length > 0 && user) {
      const unreadMessageIds = messages
        .filter(m => m.sender_id !== (user as any).id && !m.is_deleted)
        .map(m => m.id);
      if (unreadMessageIds.length > 0) {
        markMessagesRead(unreadMessageIds);
      }
    }
  }, [messages, user, markMessagesRead]);

  // Handle typing indicator with debounce
  const handleTyping = useCallback(() => {
    if (typingTimeoutRef.current) clearTimeout(typingTimeoutRef.current);
    startTyping();
    typingTimeoutRef.current = setTimeout(() => {
      stopTyping();
    }, 3000);
  }, [startTyping, stopTyping]);

  const handleSendMessage = () => {
    if (!inputValue.trim()) return;
    sendMessage(inputValue.trim());
    setInputValue('');
    stopTyping();
    if (typingTimeoutRef.current) clearTimeout(typingTimeoutRef.current);
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSendMessage();
    }
  };

  const handleEditMessage = (messageId: string, currentContent: string) => {
    setEditingMessageId(messageId);
    setEditingContent(currentContent);
  };

  const saveEdit = () => {
    if (editingMessageId && editingContent.trim()) {
      editMessage(editingMessageId, editingContent.trim());
      setEditingMessageId(null);
      setEditingContent('');
    }
  };

  const handleDeleteMessage = (messageId: string) => {
    if (window.confirm('Delete this message? It will be hidden for everyone.')) {
      deleteMessage(messageId);
    }
  };

  const handleLeaveRoom = () => {
    if (window.confirm('Leave this room? You can rejoin later if the session is still active.')) {
      leaveRoom();
      navigate('/dashboard');
    }
  };

  // Group messages by date
  const groupedMessages: { date: string; messages: typeof messages }[] = [];
  let lastDate = '';
  messages.forEach(msg => {
    const date = new Date(msg.created_at).toLocaleDateString();
    if (date !== lastDate) {
      groupedMessages.push({ date, messages: [] });
      lastDate = date;
    }
    groupedMessages[groupedMessages.length - 1].messages.push(msg);
  });

  // Check if room is still valid (if not connected, show loading)
  if (status === 'connecting') {
    return <div className={styles.loading}>Connecting to room...</div>;
  }

  if (!isConnected && status !== 'reconnecting') {
    return (
      <div className={styles.errorContainer}>
        <div className={styles.errorIcon}>🔌</div>
        <h2>Disconnected</h2>
        <p>Unable to connect to the chat room.</p>
        <button onClick={() => window.location.reload()} className={styles.retryButton}>Retry</button>
        <button onClick={() => navigate('/dashboard')} className={styles.secondaryButton}>Back to Dashboard</button>
      </div>
    );
  }

  return (
    <div className={styles.container}>
      {/* Header */}
      <div className={styles.header}>
        <button onClick={handleLeaveRoom} className={styles.backButton}>← Leave Room</button>
        <div className={styles.headerInfo}>
          <span className={styles.roomStatus}>
            {onlineUsers.length > 0 ? '● Online' : '○ Offline'}
          </span>
          {currentCall && (
            <span className={`${styles.callStatus} ${currentCall.status === 'active' ? styles.callActive : ''}`}>
              {currentCall.status === 'ringing' ? '📞 Incoming call...' : currentCall.status === 'active' ? '🔴 Call in progress' : ''}
            </span>
          )}
        </div>
      </div>

      {/* Call controls (visible when call is active) */}
      {currentCall && (
        <CallControls
          call={currentCall}
          onAnswer={() => answerCall(currentCall.id)}
          onDecline={() => declineCall(currentCall.id)}
          onEnd={() => endCall(currentCall.id)}
          onSignal={(signalType, payload) => sendCallSignal(currentCall.id, signalType, payload)}
        />
      )}

      {/* Messages area */}
      <div className={styles.messagesArea}>
        {groupedMessages.length === 0 ? (
          <div className={styles.emptyState}>
            <div className={styles.emptyIcon}>💬</div>
            <p>No messages yet. Start the conversation!</p>
          </div>
        ) : (
          groupedMessages.map(group => (
            <div key={group.date}>
              <div className={styles.dateDivider}>{group.date}</div>
              {group.messages.map(msg => {
                const isOwn = msg.sender_id === (user as any)?.id;
                return (
                  <div key={msg.id} className={`${styles.messageRow} ${isOwn ? styles.ownMessage : styles.otherMessage}`}>
                    {!isOwn && (
                      <div className={styles.avatar}>
                        {msg.sender_id?.charAt(0).toUpperCase() || 'A'}
                      </div>
                    )}
                    <div className={styles.messageBubble}>
                      {!isOwn && <div className={styles.senderName}>{msg.sender_id?.slice(0, 8)}</div>}
                      {editingMessageId === msg.id ? (
                        <div className={styles.editContainer}>
                          <textarea
                            value={editingContent}
                            onChange={(e) => setEditingContent(e.target.value)}
                            className={styles.editInput}
                            autoFocus
                          />
                          <button onClick={saveEdit} className={styles.saveEditBtn}>Save</button>
                          <button onClick={() => setEditingMessageId(null)} className={styles.cancelEditBtn}>Cancel</button>
                        </div>
                      ) : (
                        <>
                          <div className={styles.messageText}>
                            {msg.is_deleted ? (
                              <em className={styles.deletedMessage}>Message deleted</em>
                            ) : (
                              msg.content
                            )}
                          </div>
                          <div className={styles.messageMeta}>
                            <span className={styles.messageTime}>
                              {new Date(msg.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                            </span>
                            {isOwn && !msg.is_deleted && (
                              <MessageReceipt messageId={msg.id} />
                            )}
                            {isOwn && !msg.is_deleted && (
                              <div className={styles.messageActions}>
                                <button onClick={() => handleEditMessage(msg.id, msg.content)} className={styles.actionBtn}>✏️</button>
                                <button onClick={() => handleDeleteMessage(msg.id)} className={styles.actionBtn}>🗑️</button>
                              </div>
                            )}
                          </div>
                        </>
                      )}
                    </div>
                    {isOwn && <ReportButton targetMessageId={msg.id} targetUserId={msg.sender_id} />}
                  </div>
                );
              })}
            </div>
          ))
        )}
        <div ref={messagesEndRef} />
      </div>

      {/* Typing indicators */}
      {typingUsers.length > 0 && (
        <TypingIndicator users={typingUsers} />
      )}

      {/* Input area */}
      <div className={styles.inputArea}>
        <div className={styles.inputWrapper}>
          <button
            onClick={() => setShowEmojiPicker(!showEmojiPicker)}
            className={styles.emojiButton}
            title="Add emoji"
          >
            😊
          </button>
          <textarea
            ref={inputRef}
            value={inputValue}
            onChange={(e) => {
              setInputValue(e.target.value);
              handleTyping();
            }}
            onKeyDown={handleKeyDown}
            placeholder="Type a message..."
            className={styles.messageInput}
            rows={1}
          />
          <button
            onClick={() => initiateCall('audio')}
            className={styles.callButton}
            title="Start audio call"
          >
            📞
          </button>
          <button
            onClick={() => initiateCall('video')}
            className={styles.callButton}
            title="Start video call"
          >
            📹
          </button>
          <button onClick={handleSendMessage} className={styles.sendButton} disabled={!inputValue.trim()}>
            Send
          </button>
        </div>
      </div>

      {/* Simple emoji picker (expandable) */}
      {showEmojiPicker && (
        <div className={styles.emojiPicker}>
          {['😀', '😊', '😢', '😡', '❤️', '👍', '🙏', '🎉', '💪', '🤗'].map(emoji => (
            <button
              key={emoji}
              onClick={() => {
                setInputValue(prev => prev + emoji);
                setShowEmojiPicker(false);
                inputRef.current?.focus();
              }}
              className={styles.emojiOption}
            >
              {emoji}
            </button>
          ))}
        </div>
      )}

      {toast && <Toast message={toast.message} type={toast.type} onClose={() => setToast(null)} />}
    </div>
  );
};

export default RoomPage;