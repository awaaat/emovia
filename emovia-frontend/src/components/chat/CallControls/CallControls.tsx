// src/components/chat/CallControls/CallControls.tsx
// WebRTC call controls component for audio/video calls.
// Handles local/remote streams, mute, camera toggle, screen share, and call lifecycle.

import React, { useState, useRef, useEffect, useCallback } from 'react';
import styles from './CallControls.module.css';

export interface Call {
  id: string;
  type: 'audio' | 'video';
  status: 'ringing' | 'active' | 'ended' | 'declined';
  initiatorId: string;
}

interface CallControlsProps {
  call: Call;
  onAnswer?: () => void;
  onDecline?: () => void;
  onEnd?: () => void;
  onSignal?: (signalType: 'offer' | 'answer' | 'ice' | 'reconnect', payload: any) => void;
  localStream?: MediaStream | null;
  remoteStream?: MediaStream | null;
  isLocalAudioMuted?: boolean;
  isLocalVideoMuted?: boolean;
  onToggleAudio?: () => void;
  onToggleVideo?: () => void;
  onToggleScreenShare?: () => void;
}

const CallControls: React.FC<CallControlsProps> = ({
  call,
  onAnswer,
  onDecline,
  onEnd,
  localStream,
  remoteStream,
  isLocalAudioMuted = false,
  isLocalVideoMuted = false,
  onToggleAudio,
  onToggleVideo,
  onToggleScreenShare,
}) => {
  const [isScreenSharing, setIsScreenSharing] = useState(false);
  const localVideoRef = useRef<HTMLVideoElement>(null);
  const remoteVideoRef = useRef<HTMLVideoElement>(null);

  // Attach local stream to video element
  useEffect(() => {
    if (localVideoRef.current && localStream) {
      localVideoRef.current.srcObject = localStream;
    }
  }, [localStream]);

  // Attach remote stream to video element
  useEffect(() => {
    if (remoteVideoRef.current && remoteStream) {
      remoteVideoRef.current.srcObject = remoteStream;
    }
  }, [remoteStream]);

  const handleToggleScreenShare = async () => {
    if (onToggleScreenShare) {
      onToggleScreenShare();
      setIsScreenSharing(prev => !prev);
    } else {
      try {
        const displayStream = await navigator.mediaDevices.getDisplayMedia({ video: true });
        console.warn('Screen share not fully implemented in parent');
        setIsScreenSharing(true);
      } catch (err) {
        console.error('Screen share failed:', err);
      }
    }
  };

  const formatDuration = (startTime?: Date) => {
    if (!startTime) return '00:00';
    const diff = Math.floor((Date.now() - startTime.getTime()) / 1000);
    const mins = Math.floor(diff / 60);
    const secs = diff % 60;
    return `${mins.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`;
  };

  const [callDuration, setCallDuration] = useState('00:00');
  useEffect(() => {
    if (call.status === 'active') {
      const startTime = new Date();
      const interval = setInterval(() => {
        setCallDuration(formatDuration(startTime));
      }, 1000);
      return () => clearInterval(interval);
    }
  }, [call.status]);

  return (
    <div className={styles.container}>
      {/* Video streams container */}
      {call.type === 'video' && (
        <div className={styles.videoContainer}>
          <div className={styles.remoteVideoWrapper}>
            <video
              ref={remoteVideoRef}
              autoPlay
              playsInline
              className={styles.remoteVideo}
            />
            {(!remoteStream || remoteStream.getTracks().length === 0) && (
              <div className={styles.remoteVideoPlaceholder}>
                <span>Waiting for remote video...</span>
              </div>
            )}
          </div>
          <div className={styles.localVideoWrapper}>
            <video
              ref={localVideoRef}
              autoPlay
              playsInline
              muted
              className={styles.localVideo}
            />
          </div>
        </div>
      )}

      {/* Audio-only UI */}
      {call.type === 'audio' && (
        <div className={styles.audioContainer}>
          <div className={styles.avatarPlaceholder}>
            <span>🎧</span>
          </div>
          <div className={styles.callDuration}>{callDuration}</div>
        </div>
      )}

      {/* Call controls buttons */}
      <div className={styles.controlsBar}>
        {call.status === 'ringing' && (
          <>
            <button onClick={onAnswer} className={`${styles.controlButton} ${styles.answerButton}`}>
              <span>📞</span> Answer
            </button>
            <button onClick={onDecline} className={`${styles.controlButton} ${styles.declineButton}`}>
              <span>✕</span> Decline
            </button>
          </>
        )}

        {call.status === 'active' && (
          <>
            <button
              onClick={onToggleAudio}
              className={`${styles.controlButton} ${styles.audioButton} ${isLocalAudioMuted ? styles.muted : ''}`}
              title={isLocalAudioMuted ? 'Unmute' : 'Mute'}
            >
              <span>{isLocalAudioMuted ? '🔇' : '🎤'}</span>
            </button>

            {call.type === 'video' && (
              <>
                <button
                  onClick={onToggleVideo}
                  className={`${styles.controlButton} ${styles.videoButton} ${isLocalVideoMuted ? styles.muted : ''}`}
                  title={isLocalVideoMuted ? 'Start video' : 'Stop video'}
                >
                  <span>{isLocalVideoMuted ? '📷❌' : '📷'}</span>
                </button>
                <button
                  onClick={handleToggleScreenShare}
                  className={`${styles.controlButton} ${styles.screenButton} ${isScreenSharing ? styles.active : ''}`}
                  title={isScreenSharing ? 'Stop sharing' : 'Share screen'}
                >
                  <span>🖥️</span>
                </button>
              </>
            )}

            <button onClick={onEnd} className={`${styles.controlButton} ${styles.endButton}`}>
              <span>🔴</span> End call
            </button>

            <div className={styles.callTimer}>{callDuration}</div>
          </>
        )}
      </div>
    </div>
  );
};

export default CallControls;