// src/pages/Room/RoomClosed.tsx
// Page shown when a room is closed (session ended).
// Displays session summary, feedback prompt, and navigation options.

import React, { useState, useEffect } from 'react';
import { useParams, useNavigate, Link } from 'react-router-dom';
import { useAuth } from '../../contexts/AuthContext';
import { matchingApi, Session } from '../../api/matching';
import Toast from '../../components/common/Toast/Toast';
import styles from './Room.module.css';

const RoomClosedPage: React.FC = () => {
  const { roomId } = useParams<{ roomId: string }>();
  const navigate = useNavigate();
  const { user } = useAuth();
  
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);
  const [feedbackRating, setFeedbackRating] = useState<number | null>(null);
  const [feedbackText, setFeedbackText] = useState('');
  const [submittingFeedback, setSubmittingFeedback] = useState(false);
  const [feedbackSubmitted, setFeedbackSubmitted] = useState(false);
  const [toast, setToast] = useState<{ message: string; type: 'success' | 'error' | 'info' } | null>(null);

  useEffect(() => {
    const fetchSession = async () => {
      if (!roomId || !user) {
        setLoading(false);
        return;
      }
      try {
        const sessions = user.role === 'client' 
          ? await matchingApi.getClientSessions()
          : await matchingApi.getPeerSessions();
        const allSessions = [...(sessions.upcoming || []), ...(sessions.past || [])];
        const found = allSessions.find(s => s.id === roomId);
        setSession(found || null);
      } catch (err) {
        console.error('Failed to fetch session:', err);
        setToast({ message: 'Could not load session details', type: 'error' });
      } finally {
        setLoading(false);
      }
    };
    fetchSession();
  }, [roomId, user]);

  const handleSubmitFeedback = async () => {
    if (!session) {
      setToast({ message: 'Session not found', type: 'error' });
      return;
    }
    if (feedbackRating === null) {
      setToast({ message: 'Please select a rating', type: 'error' });
      return;
    }
    setSubmittingFeedback(true);
    try {
      await matchingApi.submitFeedback(session.id, {
        rating: feedbackRating,
        feedback: feedbackText,
      });
      setFeedbackSubmitted(true);
      setToast({ message: 'Thank you for your feedback!', type: 'success' });
    } catch (err: any) {
      setToast({ message: err.message || 'Failed to submit feedback', type: 'error' });
    } finally {
      setSubmittingFeedback(false);
    }
  };

  if (loading) return <div className={styles.loading}>Loading session summary...</div>;

  const isPeer = user?.role === 'peer';
  const otherPersonName = isPeer 
    ? session?.client_name || 'Client'
    : session?.peer_name || 'Peer Supporter';

  return (
    <div className={styles.closedContainer}>
      <div className={styles.closedCard}>
        <div className={styles.closedIcon}>🏁</div>
        <h1>Session Ended</h1>
        <p className={styles.subtitle}>
          Your conversation with <strong>{otherPersonName}</strong> has concluded.
        </p>

        {session && (
          <div className={styles.sessionSummary}>
            <div className={styles.summaryRow}>
              <span>Date:</span>
              <span>{new Date((session as any).created_at).toLocaleDateString()}</span>
            </div>
            <div className={styles.summaryRow}>
              <span>Duration:</span>
              <span>{session.duration_minutes ? `${session.duration_minutes} minutes` : 'Not recorded'}</span>
            </div>
            <div className={styles.summaryRow}>
              <span>Topic:</span>
              <span>{(session as any).topic || ((session as any).topic_tags?.length ? (session as any).topic_tags.join(', ') : 'General support')}</span>
            </div>
          </div>
        )}

        {/* Feedback section (only for clients who haven't given feedback yet) */}
        {!feedbackSubmitted && session && !session.feedback_given && user?.role === 'client' && (
          <div className={styles.feedbackSection}>
            <h3>How was your experience?</h3>
            <div className={styles.ratingStars}>
              {[1, 2, 3, 4, 5].map(star => (
                <button
                  key={star}
                  type="button"
                  className={`${styles.star} ${feedbackRating !== null && feedbackRating >= star ? styles.starActive : ''}`}
                  onClick={() => setFeedbackRating(star)}
                >
                  ★
                </button>
              ))}
            </div>
            <textarea
              value={feedbackText}
              onChange={(e) => setFeedbackText(e.target.value)}
              placeholder="Optional: Share more about your experience..."
              className={styles.feedbackInput}
              rows={3}
            />
            <button
              onClick={handleSubmitFeedback}
              disabled={submittingFeedback || feedbackRating === null}
              className={styles.submitFeedbackBtn}
            >
              {submittingFeedback ? 'Submitting...' : 'Submit Feedback'}
            </button>
          </div>
        )}

        {feedbackSubmitted && (
          <div className={styles.thanksMessage}>
            🙏 Thank you for your feedback. It helps us improve.
          </div>
        )}

        <div className={styles.actionButtons}>
          <Link to="/dashboard" className={styles.primaryButton}>
            Go to Dashboard
          </Link>
          <Link to="/dashboard/sessions" className={styles.secondaryButton}>
            View All Sessions
          </Link>
          {!isPeer && (
            <Link to="/dashboard" className={styles.textButton}>
              Start New Session
            </Link>
          )}
        </div>
      </div>

      {toast && <Toast message={toast.message} type={toast.type} onClose={() => setToast(null)} />}
    </div>
  );
};

export default RoomClosedPage;