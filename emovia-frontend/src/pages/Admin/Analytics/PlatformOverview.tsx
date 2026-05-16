// src/pages/Admin/Analytics/PlatformOverview.tsx
// Platform analytics overview: user growth, session trends, engagement metrics.

import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import Toast from '../../../components/common/Toast/Toast';
import styles from './Analytics.module.css';

interface PlatformStats {
  total_users: { total: number; clients: number; peers: number };
  new_users_last_30d: number;
  total_sessions: number;
  sessions_last_30d: number;
  avg_session_minutes: number;
  completion_rate: number;
  user_growth: Array<{ month: string; clients: number; peers: number }>;
  session_trends: Array<{ date: string; count: number }>;
}

const PlatformOverview: React.FC = () => {
  const navigate = useNavigate();
  const [stats, setStats] = useState<PlatformStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [range, setRange] = useState<'week' | 'month' | 'quarter'>('month');
  const [toast, setToast] = useState<{ message: string; type: 'success' | 'error' | 'info' } | null>(null);

  useEffect(() => {
    const fetchData = async () => {
      setLoading(true);
      try {
        const response = await fetch(`/api/analytics/platform/?range=${range}`, {
          headers: { Authorization: `Bearer ${localStorage.getItem('access_token')}` },
        });
        if (!response.ok) throw new Error('Failed to fetch analytics');
        const data = await response.json();
        setStats(data);
      } catch (err) {
        console.error('Analytics error:', err);
        setToast({ message: 'Failed to load platform analytics', type: 'error' });
      } finally {
        setLoading(false);
      }
    };
    fetchData();
  }, [range]);

  if (loading) return <div className={styles.loadingSpinner} />;
  if (!stats) return <div className={styles.errorState}>No data available</div>;

  const maxSessions = Math.max(...(stats.session_trends?.map(d => d.count) || [0]), 1);
  const maxUserGrowth = Math.max(...(stats.user_growth?.flatMap(m => [m.clients, m.peers]) || [0]), 1);

  return (
    <div className={styles.container}>
      {toast && <Toast message={toast.message} type={toast.type} onClose={() => setToast(null)} />}
      
      <div className={styles.header}>
        <button onClick={() => navigate('/admin/dashboard')} className={styles.backBtn}>← Back to Dashboard</button>
        <h1>Platform Overview</h1>
        <div className={styles.rangeTabs}>
          <button className={`${styles.rangeTab} ${range === 'week' ? styles.active : ''}`} onClick={() => setRange('week')}>Week</button>
          <button className={`${styles.rangeTab} ${range === 'month' ? styles.active : ''}`} onClick={() => setRange('month')}>Month</button>
          <button className={`${styles.rangeTab} ${range === 'quarter' ? styles.active : ''}`} onClick={() => setRange('quarter')}>Quarter</button>
        </div>
      </div>

      <div className={styles.statsGrid}>
        <div className={styles.statCard}>
          <div className={styles.statValue}>{stats.total_users.total.toLocaleString()}</div>
          <div className={styles.statLabel}>Total Users</div>
          <div className={styles.statSub}>Clients: {stats.total_users.clients} | Peers: {stats.total_users.peers}</div>
        </div>
        <div className={styles.statCard}>
          <div className={styles.statValue}>{stats.new_users_last_30d}</div>
          <div className={styles.statLabel}>New Users (30d)</div>
        </div>
        <div className={styles.statCard}>
          <div className={styles.statValue}>{stats.total_sessions.toLocaleString()}</div>
          <div className={styles.statLabel}>Total Sessions</div>
        </div>
        <div className={styles.statCard}>
          <div className={styles.statValue}>{stats.sessions_last_30d}</div>
          <div className={styles.statLabel}>Sessions (30d)</div>
        </div>
        <div className={styles.statCard}>
          <div className={styles.statValue}>{stats.avg_session_minutes}</div>
          <div className={styles.statLabel}>Avg Session (min)</div>
        </div>
        <div className={styles.statCard}>
          <div className={styles.statValue}>{stats.completion_rate}%</div>
          <div className={styles.statLabel}>Completion Rate</div>
        </div>
      </div>

      <div className={styles.chartCard}>
        <h3>User Growth</h3>
        <div className={styles.doubleBarChart}>
          {stats.user_growth.map(month => (
            <div key={month.month} className={styles.doubleBarWrapper}>
              <div className={styles.clientBar} style={{ height: `${(month.clients / maxUserGrowth) * 100}%` }} />
              <div className={styles.peerBar} style={{ height: `${(month.peers / maxUserGrowth) * 100}%` }} />
              <span className={styles.barLabel}>{month.month.slice(0, 3)}</span>
            </div>
          ))}
        </div>
        <div className={styles.legend}>
          <span><span className={styles.clientDot} /> Clients</span>
          <span><span className={styles.peerDot} /> Peers</span>
        </div>
      </div>

      <div className={styles.chartCard}>
        <h3>Session Trends</h3>
        <div className={styles.barChart}>
          {stats.session_trends.map(day => (
            <div key={day.date} className={styles.barWrapper}>
              <div className={styles.bar} style={{ height: `${(day.count / maxSessions) * 100}%` }} />
              <span className={styles.barLabel}>{new Date(day.date).getDate()}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};

export default PlatformOverview;