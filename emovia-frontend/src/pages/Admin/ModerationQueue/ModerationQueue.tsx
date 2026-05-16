// src/pages/Admin/ModerationQueue/ModerationQueue.tsx
// Moderation queue: view pending reports, flags, and appeals. Resolve/action each.

import React, { useState, useEffect, useCallback } from 'react';
import { Link } from 'react-router-dom';
import { moderationApi, ContentReportAdmin, ModerationFlag } from '../../../api/moderation';
import Toast from '../../../components/common/Toast/Toast';
import styles from './ModerationQueue.module.css';

type QueueTab = 'reports' | 'flags' | 'appeals';

const ModerationQueue: React.FC = () => {
  const [activeTab, setActiveTab] = useState<QueueTab>('reports');
  const [reports, setReports] = useState<ContentReportAdmin[]>([]);
  const [flags, setFlags] = useState<ModerationFlag[]>([]);
  const [appeals, setAppeals] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [actionLoading, setActionLoading] = useState<string | null>(null);
  const [toast, setToast] = useState<{ message: string; type: 'success' | 'error' | 'info' } | null>(null);

  const loadReports = useCallback(async () => {
    try {
      const response = await moderationApi.admin.getAllReports({ page: 1, page_size: 50 });
      setReports(response.results);
    } catch (err) {
      console.error('Failed to load reports:', err);
    }
  }, []);

  const loadFlags = useCallback(async () => {
    try {
      const response = await moderationApi.admin.getAllFlags({ page: 1, page_size: 50, resolved: false });
      setFlags(response.results);
    } catch (err) {
      console.error('Failed to load flags:', err);
    }
  }, []);

  const loadAppeals = useCallback(async () => {
    try {
      const response = await fetch('/api/moderation/admin/appeals/', {
        headers: { Authorization: `Bearer ${localStorage.getItem('access_token')}` },
      });
      if (response.ok) {
        const data = await response.json();
        setAppeals(data.results || []);
      }
    } catch (err) {
      console.error('Failed to load appeals:', err);
    }
  }, []);

  const loadAll = useCallback(async () => {
    setLoading(true);
    await Promise.all([loadReports(), loadFlags(), loadAppeals()]);
    setLoading(false);
  }, [loadReports, loadFlags, loadAppeals]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const handleResolveReport = async (reportId: string, action: 'dismiss' | 'warn' | 'ban' | 'mute' | 'escalate', note?: string) => {
    setActionLoading(reportId);
    try {
      await moderationApi.admin.resolveReport(reportId, action, note);
      setToast({ message: `Report ${action} processed`, type: 'success' });
      await loadReports();
    } catch (err) {
      setToast({ message: 'Failed to resolve report', type: 'error' });
    } finally {
      setActionLoading(null);
    }
  };

  const handleResolveFlag = async (flagId: string) => {
    setActionLoading(flagId);
    try {
      await moderationApi.admin.resolveFlag(flagId);
      setToast({ message: 'Flag resolved', type: 'success' });
      await loadFlags();
    } catch (err) {
      setToast({ message: 'Failed to resolve flag', type: 'error' });
    } finally {
      setActionLoading(null);
    }
  };

  const handleResolveAppeal = async (historyId: string, approved: boolean, decisionNote?: string) => {
    setActionLoading(historyId);
    try {
      await fetch(`/api/moderation/admin/appeals/${historyId}/resolve/`, {
        method: 'POST',
        headers: {
          'Authorization': `Bearer ${localStorage.getItem('access_token')}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ approved, decision_note: decisionNote || '' }),
      });
      setToast({ message: `Appeal ${approved ? 'approved' : 'denied'}`, type: 'success' });
      await loadAppeals();
    } catch (err) {
      setToast({ message: 'Failed to resolve appeal', type: 'error' });
    } finally {
      setActionLoading(null);
    }
  };

  if (loading) return <div className={styles.loadingSpinner} />;

  return (
    <div className={styles.container}>
      {toast && <Toast message={toast.message} type={toast.type} onClose={() => setToast(null)} />}
      
      <div className={styles.header}>
        <h1>Moderation Queue</h1>
        <div className={styles.tabs}>
          <button className={`${styles.tab} ${activeTab === 'reports' ? styles.active : ''}`} onClick={() => setActiveTab('reports')}>
            Reports ({reports.filter(r => r.status === 'pending').length})
          </button>
          <button className={`${styles.tab} ${activeTab === 'flags' ? styles.active : ''}`} onClick={() => setActiveTab('flags')}>
            Flags ({flags.length})
          </button>
          <button className={`${styles.tab} ${activeTab === 'appeals' ? styles.active : ''}`} onClick={() => setActiveTab('appeals')}>
            Appeals ({appeals.length})
          </button>
        </div>
      </div>

      {activeTab === 'reports' && (
        <div className={styles.queueList}>
          {reports.length === 0 ? (
            <div className={styles.emptyState}>No pending reports</div>
          ) : (
            reports.map(report => (
              <div key={report.id} className={styles.queueItem}>
                <div className={styles.itemHeader}>
                  <span className={styles.reportId}>Report #{report.id.slice(0, 8)}</span>
                  <span className={styles.reportCategory}>{report.category}</span>
                  <span className={styles.reportDate}>{new Date(report.created_at).toLocaleString()}</span>
                </div>
                <div className={styles.itemDetails}>
                  <p><strong>Reported user:</strong> {report.reported_user_email}</p>
                  <p><strong>Reporter:</strong> {report.reporter_email}</p>
                  <p><strong>Description:</strong> {report.description || 'No description'}</p>
                  {report.snippet && <p><strong>Snippet:</strong> "{report.snippet}"</p>}
                </div>
                <div className={styles.itemActions}>
                  <button onClick={() => handleResolveReport(report.id, 'dismiss')} disabled={actionLoading === report.id} className={styles.dismissBtn}>Dismiss</button>
                  <button onClick={() => handleResolveReport(report.id, 'warn')} disabled={actionLoading === report.id} className={styles.warnBtn}>Warn</button>
                  <button onClick={() => handleResolveReport(report.id, 'mute')} disabled={actionLoading === report.id} className={styles.muteBtn}>Mute</button>
                  <button onClick={() => handleResolveReport(report.id, 'ban')} disabled={actionLoading === report.id} className={styles.banBtn}>Ban</button>
                  <Link to={`/admin/flag/${report.id}`} className={styles.detailLink}>View Details →</Link>
                </div>
              </div>
            ))
          )}
        </div>
      )}

      {activeTab === 'flags' && (
        <div className={styles.queueList}>
          {flags.length === 0 ? (
            <div className={styles.emptyState}>No unresolved flags</div>
          ) : (
            flags.map(flag => (
              <div key={flag.id} className={styles.queueItem}>
                <div className={styles.itemHeader}>
                  <span className={styles.flagId}>Flag #{flag.id.slice(0, 8)}</span>
                  <span className={`${styles.flagSeverity} ${styles[flag.severity]}`}>{flag.severity}</span>
                  <span className={styles.flagSource}>{flag.source}</span>
                </div>
                <div className={styles.itemDetails}>
                  <p><strong>User:</strong> {flag.user_email}</p>
                  <p><strong>Rule:</strong> {flag.rule_name}</p>
                  <p><strong>Confidence:</strong> {(flag.confidence || 0) * 100}%</p>
                  <p><strong>Matched terms:</strong> {flag.matched_terms.join(', ')}</p>
                </div>
                <div className={styles.itemActions}>
                  <button onClick={() => handleResolveFlag(flag.id)} disabled={actionLoading === flag.id} className={styles.resolveBtn}>Resolve</button>
                  <Link to={`/admin/flag/${flag.id}`} className={styles.detailLink}>View Details →</Link>
                </div>
              </div>
            ))
          )}
        </div>
      )}

      {activeTab === 'appeals' && (
        <div className={styles.queueList}>
          {appeals.length === 0 ? (
            <div className={styles.emptyState}>No pending appeals</div>
          ) : (
            appeals.map(appeal => (
              <div key={appeal.id} className={styles.queueItem}>
                <div className={styles.itemHeader}>
                  <span className={styles.appealId}>Appeal #{appeal.id.slice(0, 8)}</span>
                  <span className={styles.appealFor}>For {appeal.action_type}</span>
                </div>
                <div className={styles.itemDetails}>
                  <p><strong>User:</strong> {appeal.user_email}</p>
                  <p><strong>Reason:</strong> {appeal.appeal_reason}</p>
                  <p><strong>Original action:</strong> {appeal.reason_text}</p>
                </div>
                <div className={styles.itemActions}>
                  <button onClick={() => handleResolveAppeal(appeal.id, true)} disabled={actionLoading === appeal.id} className={styles.approveBtn}>Approve</button>
                  <button onClick={() => handleResolveAppeal(appeal.id, false)} disabled={actionLoading === appeal.id} className={styles.denyBtn}>Deny</button>
                </div>
              </div>
            ))
          )}
        </div>
      )}
    </div>
  );
};

export default ModerationQueue;