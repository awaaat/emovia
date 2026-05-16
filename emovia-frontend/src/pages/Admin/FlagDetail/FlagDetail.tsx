// src/pages/Admin/FlagDetail/FlagDetail.tsx
// Detailed view of a single moderation flag or report.
// Shows full context, related messages, user history, and allows resolution actions.

import React, { useState, useEffect } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { moderationApi, ContentReportAdmin, ModerationFlag } from '../../../api/moderation';
import Toast from '../../../components/common/Toast/Toast';
import styles from './FlagDetail.module.css';

type FlagType = 'report' | 'flag';

const FlagDetailPage: React.FC = () => {
  const { id, type } = useParams<{ id: string; type: string }>();
  const navigate = useNavigate();
  const [report, setReport] = useState<ContentReportAdmin | null>(null);
  const [flag, setFlag] = useState<ModerationFlag | null>(null);
  const [loading, setLoading] = useState(true);
  const [actionLoading, setActionLoading] = useState(false);
  const [actionNote, setActionNote] = useState('');
  const [toast, setToast] = useState<{ message: string; type: 'success' | 'error' | 'info' } | null>(null);

  useEffect(() => {
    const loadData = async () => {
      if (!id) return;
      setLoading(true);
      try {
        if (type === 'report') {
          const response = await fetch(`/api/moderation/admin/reports/${id}/`, {
            headers: { Authorization: `Bearer ${localStorage.getItem('access_token')}` },
          });
          if (response.ok) {
            const data = await response.json();
            setReport(data);
          }
        } else {
          const response = await fetch(`/api/moderation/admin/flags/${id}/`, {
            headers: { Authorization: `Bearer ${localStorage.getItem('access_token')}` },
          });
          if (response.ok) {
            const data = await response.json();
            setFlag(data);
          }
        }
      } catch (err) {
        console.error('Failed to load flag/report:', err);
        setToast({ message: 'Failed to load details', type: 'error' });
      } finally {
        setLoading(false);
      }
    };
    loadData();
  }, [id, type]);

  const handleResolveReport = async (action: 'dismiss' | 'warn' | 'ban' | 'mute' | 'escalate') => {
    if (!report) return;
    setActionLoading(true);
    try {
      await moderationApi.admin.resolveReport(report.id, action, actionNote);
      setToast({ message: `Report ${action} processed`, type: 'success' });
      setTimeout(() => navigate('/admin/moderation'), 1500);
    } catch (err) {
      setToast({ message: 'Failed to resolve report', type: 'error' });
    } finally {
      setActionLoading(false);
    }
  };

  const handleResolveFlag = async () => {
    if (!flag) return;
    setActionLoading(true);
    try {
      await moderationApi.admin.resolveFlag(flag.id);
      setToast({ message: 'Flag resolved', type: 'success' });
      setTimeout(() => navigate('/admin/moderation'), 1500);
    } catch (err) {
      setToast({ message: 'Failed to resolve flag', type: 'error' });
    } finally {
      setActionLoading(false);
    }
  };

  if (loading) return <div className={styles.loadingSpinner} />;
  if (!report && !flag) return <div className={styles.errorState}>Item not found</div>;

  return (
    <div className={styles.container}>
      {toast && <Toast message={toast.message} type={toast.type} onClose={() => setToast(null)} />}
      
      <div className={styles.header}>
        <button onClick={() => navigate('/admin/moderation')} className={styles.backBtn}>← Back to Queue</button>
        <h1>{type === 'report' ? 'Report Details' : 'Flag Details'}</h1>
      </div>

      {report && (
        <div className={styles.detailCard}>
          <div className={styles.detailRow}>
            <span className={styles.label}>Report ID:</span>
            <span>{report.id}</span>
          </div>
          <div className={styles.detailRow}>
            <span className={styles.label}>Status:</span>
            <span className={styles.statusBadge}>{report.status}</span>
          </div>
          <div className={styles.detailRow}>
            <span className={styles.label}>Category:</span>
            <span>{report.category}</span>
          </div>
          <div className={styles.detailRow}>
            <span className={styles.label}>Reported User:</span>
            <span>{report.reported_user_email} ({report.reported_user})</span>
          </div>
          <div className={styles.detailRow}>
            <span className={styles.label}>Reporter:</span>
            <span>{report.reporter_email} ({report.reporter})</span>
          </div>
          <div className={styles.detailRow}>
            <span className={styles.label}>Created:</span>
            <span>{new Date(report.created_at).toLocaleString()}</span>
          </div>
          <div className={styles.detailSection}>
            <h3>Description</h3>
            <p>{report.description || 'No description provided'}</p>
          </div>
          {report.snippet && (
            <div className={styles.detailSection}>
              <h3>Reported Snippet</h3>
              <blockquote>{report.snippet}</blockquote>
            </div>
          )}
          {report.resolution_note && (
            <div className={styles.detailSection}>
              <h3>Resolution Note</h3>
              <p>{report.resolution_note}</p>
            </div>
          )}
          <div className={styles.actionSection}>
            <h3>Take Action</h3>
            <textarea
              placeholder="Optional note about this action..."
              value={actionNote}
              onChange={(e) => setActionNote(e.target.value)}
              rows={2}
              className={styles.noteInput}
            />
            <div className={styles.actionButtons}>
              <button onClick={() => handleResolveReport('dismiss')} disabled={actionLoading} className={styles.dismissBtn}>Dismiss</button>
              <button onClick={() => handleResolveReport('warn')} disabled={actionLoading} className={styles.warnBtn}>Warn User</button>
              <button onClick={() => handleResolveReport('mute')} disabled={actionLoading} className={styles.muteBtn}>Mute (3d)</button>
              <button onClick={() => handleResolveReport('ban')} disabled={actionLoading} className={styles.banBtn}>Ban (7d)</button>
              <button onClick={() => handleResolveReport('escalate')} disabled={actionLoading} className={styles.escalateBtn}>Escalate</button>
            </div>
          </div>
        </div>
      )}

      {flag && (
        <div className={styles.detailCard}>
          <div className={styles.detailRow}>
            <span className={styles.label}>Flag ID:</span>
            <span>{flag.id}</span>
          </div>
          <div className={styles.detailRow}>
            <span className={styles.label}>Severity:</span>
            <span className={`${styles.severityBadge} ${styles[flag.severity]}`}>{flag.severity}</span>
          </div>
          <div className={styles.detailRow}>
            <span className={styles.label}>Source:</span>
            <span>{flag.source}</span>
          </div>
          <div className={styles.detailRow}>
            <span className={styles.label}>User:</span>
            <span>{flag.user_email}</span>
          </div>
          <div className={styles.detailRow}>
            <span className={styles.label}>Rule Name:</span>
            <span>{flag.rule_name}</span>
          </div>
          <div className={styles.detailRow}>
            <span className={styles.label}>Confidence:</span>
            <span>{(flag.confidence || 0) * 100}%</span>
          </div>
          <div className={styles.detailSection}>
            <h3>Matched Terms</h3>
            <div className={styles.tags}>{flag.matched_terms.map(t => <span key={t} className={styles.tag}>{t}</span>)}</div>
          </div>
          <div className={styles.actionSection}>
            <button onClick={handleResolveFlag} disabled={actionLoading} className={styles.resolveBtn}>
              {actionLoading ? 'Resolving...' : 'Resolve Flag'}
            </button>
          </div>
        </div>
      )}
    </div>
  );
};

export default FlagDetailPage;