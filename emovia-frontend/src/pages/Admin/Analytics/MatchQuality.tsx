// src/pages/Admin/Analytics/MatchQuality.tsx
// Match quality analytics: match acceptance rate, session completion rate, user satisfaction by match type.

import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import Toast from '../../../components/common/Toast/Toast';
import styles from './Analytics.module.css';

interface MatchQualityData {
  match_type: string;
  acceptance_rate: number;
  completion_rate: number;
  avg_rating: number;
  total_matches: number;
}

const MatchQuality: React.FC = () => {
  const navigate = useNavigate();
  const [data, setData] = useState<MatchQualityData[]>([]);
  const [loading, setLoading] = useState(true);
  const [range, setRange] = useState<'week' | 'month' | 'quarter'>('month');
  const [toast, setToast] = useState<{ message: string; type: 'success' | 'error' | 'info' } | null>(null);

  useEffect(() => {
    const fetchData = async () => {
      setLoading(true);
      try {
        const response = await fetch(`/api/analytics/match-quality/?range=${range}`, {
          headers: { Authorization: `Bearer ${localStorage.getItem('access_token')}` },
        });
        if (!response.ok) throw new Error('Failed to fetch match quality data');
        const result = await response.json();
        setData(result.match_types || []);
      } catch (err) {
        console.error('Match quality error:', err);
        setToast({ message: 'Failed to load match quality data', type: 'error' });
      } finally {
        setLoading(false);
      }
    };
    fetchData();
  }, [range]);

  if (loading) return <div className={styles.loadingSpinner} />;
  if (data.length === 0) return <div className={styles.errorState}>No match quality data available</div>;

  return (
    <div className={styles.container}>
      {toast && <Toast message={toast.message} type={toast.type} onClose={() => setToast(null)} />}
      
      <div className={styles.header}>
        <button onClick={() => navigate('/admin/analytics')} className={styles.backBtn}>← Back to Analytics</button>
        <h1>Match Quality</h1>
        <div className={styles.rangeTabs}>
          <button className={`${styles.rangeTab} ${range === 'week' ? styles.active : ''}`} onClick={() => setRange('week')}>Week</button>
          <button className={`${styles.rangeTab} ${range === 'month' ? styles.active : ''}`} onClick={() => setRange('month')}>Month</button>
          <button className={`${styles.rangeTab} ${range === 'quarter' ? styles.active : ''}`} onClick={() => setRange('quarter')}>Quarter</button>
        </div>
      </div>

      <div className={styles.matchQualityGrid}>
        {data.map(type => (
          <div key={type.match_type} className={styles.matchQualityCard}>
            <div className={styles.matchTypeHeader}>
              <h3>{type.match_type.toUpperCase()}</h3>
              <span className={styles.matchCount}>{type.total_matches} matches</span>
            </div>
            <div className={styles.metricRow}>
              <div className={styles.metric}>
                <div className={styles.metricValue}>{type.acceptance_rate}%</div>
                <div className={styles.metricLabel}>Acceptance Rate</div>
              </div>
              <div className={styles.metric}>
                <div className={styles.metricValue}>{type.completion_rate}%</div>
                <div className={styles.metricLabel}>Completion Rate</div>
              </div>
              <div className={styles.metric}>
                <div className={styles.metricValue}>{type.avg_rating.toFixed(1)}</div>
                <div className={styles.metricLabel}>Avg Rating</div>
              </div>
            </div>
            <div className={styles.progressBar}>
              <div className={styles.progressFill} style={{ width: `${type.acceptance_rate}%`, backgroundColor: '#4caf50' }} />
            </div>
            <div className={styles.progressBar}>
              <div className={styles.progressFill} style={{ width: `${type.completion_rate}%`, backgroundColor: '#2196f3' }} />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
};

export default MatchQuality;